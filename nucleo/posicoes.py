"""De onde vêm os registros de GPS na hora de prever.

Fontes com a mesma interface, `disponiveis(veiculo, em)`:

  GpsEmMemoria    tudo carregado de arquivos brutos (geração dos CSVs, validação)
  Posicoes        tabela Parquet do replay, consultada sob demanda (serviço no ar)
  PosicoesAoVivo  o GPS de agora, que o coletor do GTFS-Realtime acrescenta a cada 30 s

As duas aplicam a mesma regra de corte, então a previsão sai igual por
qualquer uma delas.
"""
import csv
import tempfile
import threading
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from . import gps as _gps
from .gps import Registro

JANELA_S = 900.0
COLUNAS = "id_veiculo, t, lat, lon, shape_id, servico, recebido"


class GpsEmMemoria:
    def __init__(self, por_veiculo: dict):
        self.por_veiculo = por_veiculo

    def disponiveis(self, veiculo: str, em: float, janela_s: float = JANELA_S):
        return _gps.disponiveis(self.por_veiculo.get(veiculo, []), em, janela_s)

    def veiculos(self):
        return set(self.por_veiculo)

    def da_linha(self, servico: str, em: float, janela_s: float = 3600.0) -> dict:
        """Registros de uma linha que existiam em `em`, por veículo, dentro da janela."""
        saida = {}
        for veiculo, registros in self.por_veiculo.items():
            vistos = [r for r in _gps.disponiveis(registros, em, janela_s) if r.servico == servico]
            if vistos:
                saida[veiculo] = vistos
        return saida


def gravar_posicoes(por_veiculo: dict, caminho) -> int:
    """Grava os registros limpos em Parquet, ordenados por veículo e horário. Devolve quantos gravou."""
    total = 0
    with tempfile.TemporaryDirectory() as pasta:
        provisorio = Path(pasta) / "posicoes.csv"
        with open(provisorio, "w", newline="", encoding="utf-8") as arquivo:
            escritor = csv.writer(arquivo)
            escritor.writerow(["id_veiculo", "t", "lat", "lon", "shape_id", "servico", "recebido"])
            for veiculo, registros in por_veiculo.items():
                for r in registros:
                    # repr() preserva o número exato: a API tem de ver o mesmo valor que gerou o CSV.
                    escritor.writerow([veiculo, repr(r.t), repr(r.lat), repr(r.lon), r.shape_id, r.servico, repr(r.recebido)])
                    total += 1
        con = duckdb.connect()
        origem, destino = str(provisorio).replace("'", "''"), str(caminho).replace("'", "''")
        con.execute(
            "copy (select * from read_csv('" + origem + "', header = true, columns = {"
            "'id_veiculo': 'varchar', 't': 'double', 'lat': 'double', 'lon': 'double', "
            "'shape_id': 'varchar', 'servico': 'varchar', 'recebido': 'double'}) "
            "order by id_veiculo, t, recebido) to '" + destino + "' "
            "(format parquet, compression zstd, row_group_size 50000)"
        )
        con.close()
    return total


class Posicoes:
    """Registros de GPS limpos, lidos de um Parquet gerado por preparo.replay."""

    def __init__(self, caminho):
        self.caminho = str(caminho)
        self._con = duckdb.connect()
        self._con.execute(f"create view posicoes as select * from read_parquet('{self.caminho.replace(chr(39), chr(39) * 2)}')")

    def _cursor(self):
        # Um cursor por consulta: o serviço atende requisições em paralelo.
        return self._con.cursor()

    def disponiveis(self, veiculo: str, em: float, janela_s: float = JANELA_S):
        linhas = self._cursor().execute(
            "select t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
            "where id_veiculo = ? and t >= ? and t < ? and recebido < ? order by t",
            [veiculo, em - janela_s, em, em],
        ).fetchall()
        return [Registro(*linha) for linha in linhas]

    def em_memoria(self, veiculos, t_min: float, t_max: float) -> GpsEmMemoria:
        """Carrega de uma vez os registros de vários veículos entre dois instantes."""
        por_veiculo = defaultdict(list)
        veiculos = sorted(set(veiculos))
        if veiculos:
            linhas = self._cursor().execute(
                "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
                "where id_veiculo in (select unnest(?)) and t >= ? and t < ? order by id_veiculo, t",
                [veiculos, t_min, t_max],
            ).fetchall()
            for veiculo, *resto in linhas:
                por_veiculo[veiculo].append(Registro(*resto))
        return GpsEmMemoria(dict(por_veiculo))

    def ultimos(self, em: float, servico: str = None, shape_ids=None, recente_s: float = 300.0):
        """Último registro disponível de cada veículo no instante `em`, filtrando por linha ou traçados."""
        filtro, parametros = "", [em - recente_s, em, em]
        if servico is not None:
            filtro += " and servico = ?"
            parametros.append(servico)
        if shape_ids is not None:
            filtro += " and shape_id in (select unnest(?))"
            parametros.append(sorted(shape_ids))
        linhas = self._cursor().execute(
            "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from ("
            "  select *, row_number() over (partition by id_veiculo order by t desc) as ordem from posicoes"
            f"  where t >= ? and t < ? and recebido < ?{filtro}"
            ") where ordem = 1 order by id_veiculo",
            parametros,
        ).fetchall()
        return {veiculo: Registro(*resto) for veiculo, *resto in linhas}

    def da_linha(self, servico: str, em: float, janela_s: float = 3600.0) -> dict:
        """Registros de uma linha que existiam em `em`, por veículo, dentro da janela."""
        linhas = self._cursor().execute(
            "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
            "where servico = ? and t >= ? and t < ? and recebido < ? order by id_veiculo, t",
            [servico, em - janela_s, em, em],
        ).fetchall()
        saida = defaultdict(list)
        for veiculo, *resto in linhas:
            saida[veiculo].append(Registro(*resto))
        return dict(saida)

    def linhas_ativas(self, em: float, janela_s: float = 3600.0):
        """Linhas com algum registro na janela antes de `em`."""
        return [l[0] for l in self._cursor().execute(
            "select distinct servico from posicoes where servico is not null and servico <> '' "
            "and t >= ? and t < ? and recebido < ? order by 1", [em - janela_s, em, em]).fetchall()]

    def frota_ativa(self, em: float, recente_s: float = 300.0):
        """Último registro de cada veículo com GPS nos últimos minutos antes de `em`."""
        return self.ultimos(em, recente_s=recente_s)

    def viagem(self, veiculo: str, em: float):
        """Os arquivos do replay não trazem trip_id."""
        return None

    def janelas(self):
        """Dias cobertos pela tabela, com o primeiro e o último registro de cada um."""
        return self._cursor().execute(
            "select strftime(to_timestamp(t) at time zone 'UTC', '%Y-%m-%d') as dia, min(t), max(t), "
            "count(*), count(distinct id_veiculo) from posicoes group by 1 order by 1"
        ).fetchall()


class PosicoesAoVivo:
    """Registros de GPS ao vivo, em memória, com a mesma interface e a mesma regra de corte de Posicoes.

    O coletor acrescenta um lote a cada consulta ao feed. Guarda as últimas `guardar_s` (2 h): os
    intervalos e eventos olham até 1 h para trás, e a previsão, 15 min.
    """

    def __init__(self, guardar_s: float = 7200.0):
        self.guardar_s = guardar_s
        self.por_veiculo = {}
        # A viagem (trip_id) que o feed da Prefeitura informou por último para cada veículo: (instante, trip_id).
        # Fica fora do Registro porque só o feed GTFS-realtime que o Busão AÍ publica usa.
        self.viagens = {}
        self._trava = threading.Lock()

    def acrescentar(self, brutos, recebido: float) -> int:
        """Acrescenta registros crus (formato dos arquivos da SMTR) recebidos em `recebido`. Devolve quantos entraram."""
        novos = 0
        with self._trava:
            for bruto in brutos:
                r = _gps.registro_valido(bruto, recebido)
                if r is None:
                    continue
                viagem = bruto.get("trip_id")
                if viagem and r.t >= self.viagens.get(str(bruto["id_veiculo"]), (-1.0, ""))[0]:
                    self.viagens[str(bruto["id_veiculo"])] = (r.t, str(viagem))
                lista = self.por_veiculo.setdefault(str(bruto["id_veiculo"]), [])
                if lista and r.t <= lista[-1].t:
                    # Mesma medida vista em outra consulta: fica a primeira, como na leitura dos arquivos.
                    i = bisect_left(lista, r.t, key=lambda x: x.t)
                    if i < len(lista) and lista[i].t == r.t:
                        continue
                    lista.insert(i, r)
                else:
                    lista.append(r)
                novos += 1
        return novos

    def podar(self, agora: float) -> None:
        limite = agora - self.guardar_s
        with self._trava:
            for veiculo in list(self.por_veiculo):
                lista = self.por_veiculo[veiculo]
                i = bisect_left(lista, limite, key=lambda x: x.t)
                if i >= len(lista):
                    del self.por_veiculo[veiculo]
                    self.viagens.pop(veiculo, None)
                elif i:
                    self.por_veiculo[veiculo] = lista[i:]

    def _copia(self):
        with self._trava:
            return {v: list(l) for v, l in self.por_veiculo.items()}

    def mais_novo(self):
        """O instante da medida mais nova na memória, ou None."""
        with self._trava:
            return max((l[-1].t for l in self.por_veiculo.values() if l), default=None)

    def total(self) -> int:
        with self._trava:
            return sum(len(l) for l in self.por_veiculo.values())

    # ---- a mesma interface de Posicoes ----

    def disponiveis(self, veiculo: str, em: float, janela_s: float = JANELA_S):
        with self._trava:
            lista = list(self.por_veiculo.get(veiculo, ()))
        return _gps.disponiveis(lista, em, janela_s)

    def em_memoria(self, veiculos, t_min: float, t_max: float) -> GpsEmMemoria:
        saida = {}
        with self._trava:
            for veiculo in set(veiculos):
                lista = self.por_veiculo.get(veiculo)
                if lista:
                    trecho = [r for r in lista if t_min <= r.t < t_max]
                    if trecho:
                        saida[veiculo] = trecho
        return GpsEmMemoria(saida)

    def ultimos(self, em: float, servico: str = None, shape_ids=None, recente_s: float = 300.0):
        shapes = None if shape_ids is None else set(shape_ids)
        saida = {}
        for veiculo, lista in self._copia().items():
            fim = bisect_left(lista, em, key=lambda x: x.t)
            for r in reversed(lista[:fim]):
                if r.t < em - recente_s:
                    break
                if r.recebido >= em or (servico is not None and r.servico != servico) \
                        or (shapes is not None and r.shape_id not in shapes):
                    continue
                saida[veiculo] = r
                break
        return dict(sorted(saida.items()))

    def da_linha(self, servico: str, em: float, janela_s: float = 3600.0) -> dict:
        saida = {}
        for veiculo, lista in self._copia().items():
            vistos = [r for r in _gps.disponiveis(lista, em, janela_s) if r.servico == servico]
            if vistos:
                saida[veiculo] = vistos
        return saida

    def linhas_ativas(self, em: float, janela_s: float = 3600.0):
        linhas = set()
        for lista in self._copia().values():
            linhas.update(r.servico for r in _gps.disponiveis(lista, em, janela_s) if r.servico)
        return sorted(linhas)

    def frota_ativa(self, em: float, recente_s: float = 300.0):
        return self.ultimos(em, recente_s=recente_s)

    def viagem(self, veiculo: str, em: float):
        """O trip_id do feed da Prefeitura para o veículo, se foi informado antes de `em`."""
        with self._trava:
            t, trip_id = self.viagens.get(veiculo, (None, None))
        return trip_id if t is not None and t < em else None

    def janelas(self):
        """O que há na memória, no mesmo formato de Posicoes.janelas."""
        todos = [r for l in self._copia().values() for r in l]
        if not todos:
            return []
        inicio, fim = min(r.t for r in todos), max(r.t for r in todos)
        dia = datetime.fromtimestamp(fim, timezone.utc).strftime("%Y-%m-%d")
        return [(dia, inicio, fim, len(todos), len(self.por_veiculo))]
