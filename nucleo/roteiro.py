"""O roteiro em memória: traçados, pontos em ordem, desenho e tempo de cada trecho."""
import math
from collections import defaultdict

import duckdb
import numpy as np

# Referência para converter graus em metros na região do Rio.
LAT0, LON0 = -22.9, -43.4
M_POR_GRAU_LAT = 110_540.0
M_POR_GRAU_LON = 111_320.0 * math.cos(math.radians(LAT0))

# Sem histórico e sem tempo planejado, vale a regra de bolso da organização.
REGRA_S_POR_PONTO = 78.0
# Trecho com menos amostras que isso usa o tempo planejado, corrigido.
MIN_AMOSTRAS = 3


def em_metros(lat, lon):
    """Latitude e longitude para um plano local, em metros."""
    return (lon - LON0) * M_POR_GRAU_LON, (lat - LAT0) * M_POR_GRAU_LAT


class Tracado:
    """Um sentido de uma linha: pontos em ordem e o desenho na rua."""

    def __init__(self, shape_id, servico, destino, seqs, stop_ids, nomes, dist, route_id="", direction_id=None):
        self.shape_id = shape_id
        self.servico = servico
        self.destino = destino
        self.route_id = route_id            # route_id e direction_id do GTFS: é como o feed GTFS-realtime identifica a linha
        self.direction_id = direction_id
        self.seqs = seqs                    # stop_sequence de cada ponto
        self.stop_ids = stop_ids
        self.nomes = nomes
        self.dist = np.asarray(dist, dtype=float)   # metros desde o início
        self.trecho_s = np.zeros(max(len(seqs) - 1, 0))     # tempo do ponto i ao i+1
        self.trecho_origem = ["regra"] * max(len(seqs) - 1, 0)
        self.acumulado_s = np.zeros(len(seqs))      # tempo do primeiro ponto até o ponto i
        self.vx = self.vy = self.vdist = np.zeros(0)
        self.indices = defaultdict(list)    # stop_id -> posições em que aparece
        for i, stop_id in enumerate(stop_ids):
            self.indices[stop_id].append(i)

    def tempo_ate(self, percorrido: float) -> float:
        """Tempo típico, em segundos, do início do traçado até `percorrido` metros."""
        return float(np.interp(percorrido, self.dist, self.acumulado_s))

    def projetar_seguindo(self, lat, lon, anterior=None, janela=(-150.0, 2500.0), fora_max_m=60.0):
        """Projeta dando preferência a um ponto perto da posição anterior do veículo.

        Um traçado pode passar duas vezes pela mesma rua, ou começar e terminar
        no mesmo lugar. Procurar primeiro perto de onde o veículo estava evita
        que a posição salte de um trecho para outro. É o método que a
        organização usa para calcular as chegadas observadas.
        """
        if anterior is not None:
            perto = self.projetar(lat, lon, anterior + janela[0], anterior + janela[1])
            if perto is not None and perto[1] <= fora_max_m:
                return perto
        return self.projetar(lat, lon)

    def projetar(self, lat, lon, d_min=-math.inf, d_max=math.inf):
        """Ponto do desenho mais próximo da posição, entre d_min e d_max metros.

        Devolve (metros percorridos no traçado, distância até o traçado), ou
        None se o traçado não tem desenho nesse intervalo.
        """
        if len(self.vdist) < 2:
            return None
        ax, ay, bx, by = self.vx[:-1], self.vy[:-1], self.vx[1:], self.vy[1:]
        ini, fim = self.vdist[:-1], self.vdist[1:]
        dentro = (fim >= d_min) & (ini <= d_max) & (fim > ini)
        if not dentro.any():
            return None
        px, py = em_metros(lat, lon)
        dx, dy = bx - ax, by - ay
        comp2 = dx * dx + dy * dy
        fr = np.clip(((px - ax) * dx + (py - ay) * dy) / np.where(comp2 > 0, comp2, 1.0), 0.0, 1.0)
        # O ponto mais próximo tem de cair dentro do intervalo pedido: um pedaço
        # de rua que só encosta no intervalo não pode responder por fora dele.
        extensao = np.where(fim > ini, fim - ini, 1.0)
        percorrido = np.clip(ini + fr * extensao, d_min, d_max)
        fr = np.clip((percorrido - ini) / extensao, 0.0, 1.0)
        d2 = (px - (ax + fr * dx)) ** 2 + (py - (ay + fr * dy)) ** 2
        d2 = np.where(dentro, d2, np.inf)
        j = int(np.argmin(d2))
        return float(ini[j] + fr[j] * extensao[j]), float(math.sqrt(d2[j]))


class Roteiro:
    """Todos os traçados, com os índices que a previsão usa."""

    def __init__(self, caminho_pontos, caminho_vertices, caminho_trechos=None):
        self.tracados = {}
        self.por_servico = defaultdict(list)
        self.por_ponto = defaultdict(list)      # stop_id -> [shape_id, ...]
        self.razao_global = 1.0
        con = duckdb.connect()
        self._carregar_pontos(con, caminho_pontos)
        self._carregar_vertices(con, caminho_vertices)
        self._carregar_trechos(con, caminho_trechos)
        con.close()

    def _carregar_pontos(self, con, caminho):
        linhas = con.execute(
            "select shape_id, servico, destino, stop_sequence, stop_id, stop_name, dist_m, route_id, direction_id "
            "from read_parquet(?) order by shape_id, stop_sequence", [str(caminho)]
        ).fetchall()
        grupos = defaultdict(list)
        for linha in linhas:
            grupos[linha[0]].append(linha)
        for shape_id, g in grupos.items():
            tracado = Tracado(
                shape_id, g[0][1] or "", g[0][2] or "",
                [x[3] for x in g], [x[4] for x in g], [x[5] or "" for x in g], [x[6] for x in g],
                route_id=g[0][7] or "", direction_id=g[0][8],
            )
            self.tracados[shape_id] = tracado
            self.por_servico[tracado.servico].append(shape_id)
            for stop_id in tracado.indices:
                self.por_ponto[stop_id].append(shape_id)

    def _carregar_vertices(self, con, caminho):
        linhas = con.execute(
            "select shape_id, lat, lon, dist_m from read_parquet(?) order by shape_id, seq", [str(caminho)]
        ).fetchall()
        grupos = defaultdict(list)
        for shape_id, lat, lon, dist in linhas:
            grupos[shape_id].append((lat, lon, dist))
        for shape_id, g in grupos.items():
            tracado = self.tracados.get(shape_id)
            if tracado is None:
                continue
            a = np.asarray(g, dtype=float)
            tracado.vx, tracado.vy = em_metros(a[:, 0], a[:, 1])
            tracado.vdist = a[:, 2]

    def _carregar_trechos(self, con, caminho):
        """Define o tempo de cada trecho: histórico, planejado corrigido ou regra de bolso."""
        tabela = defaultdict(dict)
        if caminho is not None:
            linhas = con.execute(
                "select shape_id, seq_de, planejado_s, mediana_s, n from read_parquet(?)", [str(caminho)]
            ).fetchall()
            soma_real = soma_plan = 0.0
            for shape_id, seq_de, planejado, mediana, n in linhas:
                tabela[shape_id][seq_de] = (planejado, mediana, n)
                if n >= MIN_AMOSTRAS and planejado and planejado > 0:
                    soma_real += mediana
                    soma_plan += planejado
            if soma_plan > 0:
                self.razao_global = soma_real / soma_plan

        for shape_id, tracado in self.tracados.items():
            dados = tabela.get(shape_id, {})
            # Quanto este traçado costuma demorar em relação ao planejado.
            real = sum(m for p, m, n in dados.values() if n >= MIN_AMOSTRAS and p and p > 0)
            plan = sum(p for p, m, n in dados.values() if n >= MIN_AMOSTRAS and p and p > 0)
            com_historico = sum(1 for p, m, n in dados.values() if n >= MIN_AMOSTRAS)
            razao = real / plan if com_historico >= 5 and plan > 0 else self.razao_global
            for i in range(len(tracado.seqs) - 1):
                planejado, mediana, n = dados.get(tracado.seqs[i], (None, None, 0))
                if n >= MIN_AMOSTRAS:
                    tracado.trecho_s[i], tracado.trecho_origem[i] = mediana, "trechos"
                elif planejado and planejado > 0:
                    tracado.trecho_s[i], tracado.trecho_origem[i] = planejado * razao, "planejado"
                else:
                    tracado.trecho_s[i], tracado.trecho_origem[i] = REGRA_S_POR_PONTO, "regra"
            tracado.acumulado_s = np.concatenate(([0.0], np.cumsum(tracado.trecho_s)))
