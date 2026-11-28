"""Passagens dos veículos pelos pontos, calculadas a partir do GPS.

Segue o método que a organização descreve em CHEGADAS.md:
  1. os registros de um veículo são separados em trechos seguidos com o mesmo traçado;
  2. cada registro é projetado no traçado; a mais de 60 m, é ignorado e interrompe a sequência;
  3. entre dois registros seguidos, até 90 s e até 1.500 m adiante, todo ponto
     que fica entre as duas posições ganha uma passagem, com o instante
     interpolado;
  4. quando o veículo recua mais de 400 m no traçado, começa outra volta.

A passagem é o instante em que o veículo cruzou a posição do ponto. Não diz se
ele parou. Ausência de passagem não prova que o ônibus não passou.
"""
from typing import NamedTuple

import numpy as np

FORA_MAX_M = 60.0
INTERVALO_MAX_S = 90.0
AVANCO_MAX_M = 1500.0
RECUO_NOVA_VOLTA_M = 400.0


class Passagem(NamedTuple):
    t: float            # instante da passagem (epoch, s)
    id_veiculo: str
    shape_id: str
    indice: int         # posição do ponto no traçado
    stop_id: str


def passagens_do_veiculo(roteiro, veiculo: str, registros):
    """Passagens de um veículo, na ordem em que aconteceram."""
    saida = []
    i = 0
    while i < len(registros):
        # Um trecho seguido de registros com o mesmo traçado.
        shape_id, j = registros[i].shape_id, i
        while j < len(registros) and registros[j].shape_id == shape_id:
            j += 1
        trecho, i = registros[i:j], j
        tracado = roteiro.tracados.get(shape_id)
        if tracado is None or len(trecho) < 2:
            continue
        passados = set()            # pontos já contados nesta volta
        posicao = None              # última posição válida no traçado, em metros
        t_ant = d_ant = None        # registro anterior, se serve para interpolar
        for r in trecho:
            projecao = tracado.projetar_seguindo(r.lat, r.lon, posicao)
            if projecao is None or projecao[1] > FORA_MAX_M:
                t_ant = None
                continue
            percorrido = projecao[0]
            if posicao is not None and percorrido < posicao - RECUO_NOVA_VOLTA_M:
                passados, t_ant = set(), None
            if t_ant is not None and 0 < r.t - t_ant <= INTERVALO_MAX_S and 0 < percorrido - d_ant <= AVANCO_MAX_M:
                # Pontos com distância em (d_ant, percorrido].
                inicio = int(np.searchsorted(tracado.dist, d_ant, side="right"))
                fim = int(np.searchsorted(tracado.dist, percorrido, side="right"))
                for k in range(inicio, fim):
                    if k in passados:
                        continue
                    passados.add(k)
                    fracao = (tracado.dist[k] - d_ant) / (percorrido - d_ant)
                    saida.append(Passagem(t_ant + fracao * (r.t - t_ant), veiculo, shape_id, k, tracado.stop_ids[k]))
            posicao, t_ant, d_ant = percorrido, r.t, percorrido
    return saida


def passagens(roteiro, por_veiculo: dict):
    """Passagens de vários veículos, em ordem de horário. `por_veiculo` é {id: [Registro]}."""
    todas = []
    for veiculo, registros in por_veiculo.items():
        todas.extend(passagens_do_veiculo(roteiro, veiculo, registros))
    todas.sort(key=lambda p: p.t)
    return todas
