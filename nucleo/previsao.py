"""Previsão de chegada: quando um veículo chega a cada um dos próximos pontos.

A mesma função atende o CSV de entrega e a API. Ela recebe só o que existia no
instante da previsão; a regra de corte fica em nucleo.gps.disponiveis.

Como a conta é feita:
  1. Os pontos pedidos são localizados num traçado da linha, na ordem.
  2. O último GPS do veículo é projetado nesse traçado, no trecho antes do
     primeiro ponto pedido. Isso diz quanto do trecho falta.
  3. A chegada ao primeiro ponto é o horário do GPS mais a parte que falta do
     trecho. As seguintes somam o tempo típico de cada trecho.
  4. Sem GPS ou sem traçado que sirva, vale a regra de 1,3 minuto por ponto.
"""
from typing import NamedTuple

from .roteiro import REGRA_S_POR_PONTO, Roteiro

# Quantos pontos do traçado podem ser pulados entre dois pontos pedidos. Os
# pedidos não repetem ponto, então linhas com laço pulam os repetidos.
SALTO_MAX = 4
# GPS mais longe que isso do traçado não serve para dizer quanto do trecho falta.
FORA_MAX_M = 150.0
# A chegada prevista nunca fica antes do instante da previsão.
FOLGA_S = 1.0


class Previsao(NamedTuple):
    chegada: float      # epoch, s
    origem: str         # "trechos", "planejado" ou "regra"


def casar_pontos(tracado, stop_ids):
    """Localiza os pontos pedidos no traçado, em ordem.

    Devolve a lista de posições no traçado, alinhada a stop_ids, com None onde
    o ponto não foi achado na sequência. Devolve None se o primeiro ponto não
    está no traçado. Entre as posições possíveis do primeiro ponto, fica a que
    casa mais pontos e, no empate, a que pula menos pontos do traçado.
    """
    melhor, melhor_n, melhor_vao = None, 0, 0
    for inicio in tracado.indices.get(stop_ids[0], ()):
        posicoes, atual, casados = [inicio], inicio, 1
        for stop_id in stop_ids[1:]:
            achado = None
            for candidata in tracado.indices.get(stop_id, ()):
                if atual < candidata <= atual + SALTO_MAX:
                    achado = candidata
                    break
            posicoes.append(achado)
            if achado is not None:
                atual, casados = achado, casados + 1
        vao = atual - inicio
        if casados > melhor_n or (casados == melhor_n and vao < melhor_vao):
            melhor, melhor_n, melhor_vao = posicoes, casados, vao
    return melhor


class Previsor:
    def __init__(self, roteiro: Roteiro):
        self.roteiro = roteiro

    def _tracados_candidatos(self, registros, stop_ids):
        """Traçados a tentar, do mais provável para o menos."""
        vistos, ordem = set(), []

        def incluir(shape_id):
            if shape_id and shape_id in self.roteiro.tracados and shape_id not in vistos:
                vistos.add(shape_id)
                ordem.append(shape_id)

        for r in reversed(registros):               # o que o veículo informou, do mais recente
            incluir(r.shape_id)
        servicos = {r.servico for r in registros if r.servico}
        for servico in servicos:                    # os outros traçados da mesma linha
            for shape_id in self.roteiro.por_servico.get(servico, ()):
                incluir(shape_id)
        for shape_id in self.roteiro.por_ponto.get(stop_ids[0], ()):   # qualquer um com o ponto
            incluir(shape_id)
        return ordem

    def _escolher_tracado(self, registros, stop_ids):
        melhor = (None, None, 0)
        for shape_id in self._tracados_candidatos(registros, stop_ids):
            tracado = self.roteiro.tracados[shape_id]
            posicoes = casar_pontos(tracado, stop_ids)
            if posicoes is None:
                continue
            casados = sum(p is not None for p in posicoes)
            if casados > melhor[2]:
                melhor = (tracado, posicoes, casados)
            if casados == len(stop_ids):
                break
        return melhor[0], melhor[1]

    def prever_grupo(self, feita_em: float, registros, stop_ids):
        """Prevê a chegada de um veículo a cada ponto de stop_ids, que vêm em ordem de trajeto.

        `registros` são os registros de GPS do veículo disponíveis em `feita_em`,
        em ordem de horário. Sempre devolve uma previsão por ponto.
        """
        if not stop_ids:
            return []
        minimo = feita_em + FOLGA_S
        regra = [Previsao(feita_em + REGRA_S_POR_PONTO * (k + 1), "regra") for k in range(len(stop_ids))]
        if not registros:
            return regra
        tracado, posicoes = self._escolher_tracado(registros, stop_ids)
        if tracado is None:
            return regra

        ultimo = registros[-1]
        i = posicoes[0]
        fim = tracado.dist[i]
        if i > 0:
            comeco, trecho_s, origem = tracado.dist[i - 1], tracado.trecho_s[i - 1], tracado.trecho_origem[i - 1]
        else:
            # Antes do primeiro ponto do traçado não há trecho medido.
            comeco, trecho_s, origem = max(fim - 500.0, 0.0), REGRA_S_POR_PONTO, "regra"
        fracao = 0.5
        if fim > comeco:
            projecao = tracado.projetar(ultimo.lat, ultimo.lon, comeco, fim)
            if projecao is not None and projecao[1] <= FORA_MAX_M:
                fracao = (fim - projecao[0]) / (fim - comeco)
        else:
            fracao = 0.0

        chegada = ultimo.t + fracao * trecho_s
        saida = [Previsao(max(chegada, minimo), origem)]
        anterior = i
        for posicao in posicoes[1:]:
            if posicao is None:
                chegada, origem = chegada + REGRA_S_POR_PONTO, "regra"
            else:
                chegada += tracado.acumulado_s[posicao] - tracado.acumulado_s[anterior]
                origens = set(tracado.trecho_origem[anterior:posicao])
                origem = "trechos" if origens == {"trechos"} else "regra" if "regra" in origens else "planejado"
                anterior = posicao
            saida.append(Previsao(max(chegada, minimo), origem))
        return saida
