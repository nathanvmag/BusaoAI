"""A nota de previsão, calculada como no script avaliar_previsao.py da organização.

Regras:
  - entram os pedidos em que o veículo chegou ao ponto em até 20 minutos depois de feita_em;
  - vale a primeira chegada depois de feita_em;
  - pedido sem previsão conta como erro;
  - a nota é a parcela desses pedidos com erro de até 2 minutos.
"""
import csv
import gzip
from bisect import bisect_right
from collections import defaultdict

from .tempo import epoch

HORIZONTE_S = 20 * 60
TOLERANCIA_S = 2 * 60


def ler_chegadas(caminho):
    """{(id_veiculo, stop_id): [chegadas em ordem]} a partir de um CSV, com ou sem gzip."""
    abridor = gzip.open if str(caminho).endswith(".gz") else open
    chegadas = defaultdict(list)
    with abridor(caminho, "rt", newline="", encoding="utf-8-sig") as arquivo:
        for linha in csv.DictReader(arquivo):
            chegadas[(linha["id_veiculo"], linha["stop_id"])].append(epoch(linha["chegada_observada"]))
    for lista in chegadas.values():
        lista.sort()
    return chegadas


def medir(linhas_previsao, pedidos, chegadas):
    """Mede previsões no formato de entrega contra as chegadas observadas.

    Devolve um dicionário com n (pedidos com resposta conhecida), acertos, nota
    em porcentagem, erros (lista de (minutos à frente, erro em minutos ou None)).
    """
    previsto = {}
    for feita_em, veiculo, stop_id, chegada in linhas_previsao:
        chave = (round(epoch(feita_em)), veiculo, stop_id)
        if chave not in previsto:
            previsto[chave] = epoch(chegada) if str(chegada).strip() else None
    erros, vistos = [], set()
    for pedido in pedidos:
        feita_em = round(epoch(pedido["feita_em"]))
        chave = (feita_em, pedido["id_veiculo"], pedido["stop_id"])
        if chave in vistos:
            continue
        vistos.add(chave)
        lista = chegadas.get((chave[1], chave[2]))
        i = bisect_right(lista, feita_em) if lista else 0
        if not lista or i == len(lista) or lista[i] - feita_em > HORIZONTE_S:
            continue
        real, p = lista[i], previsto.get(chave)
        erros.append(((real - feita_em) / 60, None if p is None else abs(p - real) / 60))
    n = len(erros)
    acertos = sum(1 for _, e in erros if e is not None and e * 60 <= TOLERANCIA_S)
    return {"n": n, "acertos": acertos, "nota": 100 * acertos / n if n else 0.0, "erros": erros}
