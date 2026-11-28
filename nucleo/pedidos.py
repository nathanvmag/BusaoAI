"""Responde um arquivo de pedidos de previsão no formato de entrega do desafio."""
import csv
from collections import defaultdict

from .posicoes import GpsEmMemoria
from .tempo import epoch, iso

COLUNAS_ENTREGA = ["feita_em", "id_veiculo", "stop_id", "chegada_prevista"]


def ler_pedidos(caminho):
    """Devolve os pedidos na ordem do arquivo, como dicionários. Identificadores ficam como texto."""
    with open(caminho, newline="", encoding="utf-8-sig") as arquivo:
        return list(csv.DictReader(arquivo))


def agrupar(pedidos):
    """Agrupa por (feita_em, id_veiculo), mantendo a ordem dos pontos, que é a ordem do trajeto.

    Um ponto repetido no mesmo grupo fica só na primeira vez, como na medição.
    """
    grupos = defaultdict(list)
    for pedido in pedidos:
        pontos = grupos[(pedido["feita_em"], pedido["id_veiculo"])]
        if pedido["stop_id"] not in pontos:
            pontos.append(pedido["stop_id"])
    return grupos


def responder(pedidos, fonte, previsor):
    """Calcula a previsão de cada pedido.

    `fonte` entrega os registros de GPS que existiam em cada instante: um
    GpsEmMemoria, um Posicoes, ou o dicionário devolvido por ler_gps.

    Devolve (linhas, origens): as linhas no formato de entrega, na ordem dos
    pedidos e sem chave repetida, e a origem de cada previsão.
    """
    if isinstance(fonte, dict):
        fonte = GpsEmMemoria(fonte)
    respostas = {}
    for (feita_em, veiculo), pontos in agrupar(pedidos).items():
        instante = epoch(feita_em)
        registros = fonte.disponiveis(veiculo, instante)
        for stop_id, previsao in zip(pontos, previsor.prever_grupo(instante, registros, pontos)):
            respostas[(feita_em, veiculo, stop_id)] = previsao
    linhas, origens, vistas = [], [], set()
    for pedido in pedidos:
        chave = (pedido["feita_em"], pedido["id_veiculo"], pedido["stop_id"])
        if chave in vistas:
            continue
        vistas.add(chave)
        previsao = respostas[chave]
        linhas.append([chave[0], chave[1], chave[2], iso(previsao.chegada)])
        origens.append(previsao.origem)
    return linhas, origens


def gravar(linhas, caminho):
    with open(caminho, "w", newline="", encoding="utf-8") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(COLUNAS_ENTREGA)
        escritor.writerows(linhas)
