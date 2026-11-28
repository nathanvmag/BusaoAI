"""Gera os dois CSVs de previsão exigidos pelo desafio e confere o formato.

Uso:
    python -m scripts.gerar_entregas

Lê os dados brutos em data/bruto, usa as tabelas de data/modelo e grava em
entregas/. Um pedido nunca fica em branco: sem GPS ou sem traçado, vale a
regra de 1,3 minuto por ponto.
"""
import argparse
import csv
from collections import Counter
from pathlib import Path

from nucleo.gps import ler_gps
from nucleo.pedidos import COLUNAS_ENTREGA, gravar, ler_pedidos, responder
from nucleo.previsao import Previsor
from nucleo.roteiro import Roteiro
from nucleo.tempo import epoch

CASOS = {
    "previsoes-caso-adicional.csv": {
        "pedidos": "caso-adicional/pedidos-de-previsao.csv",
        "gps": ["caso-adicional/gps.jsonl.gz"],
    },
    "previsoes-caso-principal.csv": {
        "pedidos": "caso-principal/pedidos-de-previsao.csv",
        "gps": ["caso-principal/gps-sabado-a.jsonl.xz", "caso-principal/gps-sabado-b.jsonl.xz"],
    },
}


def conferir(caminho_entrega, pedidos):
    """Confere a entrega contra os pedidos. Devolve a lista de problemas, vazia se está tudo certo."""
    problemas = []
    with open(caminho_entrega, newline="", encoding="utf-8") as arquivo:
        leitor = csv.DictReader(arquivo)
        if leitor.fieldnames != COLUNAS_ENTREGA:
            return [f"cabeçalho {leitor.fieldnames}, esperado {COLUNAS_ENTREGA}"]
        linhas = list(leitor)
    esperadas = list(dict.fromkeys((p["feita_em"], p["id_veiculo"], p["stop_id"]) for p in pedidos))
    entregues = [(l["feita_em"], l["id_veiculo"], l["stop_id"]) for l in linhas]
    if entregues != esperadas:
        faltam = len(set(esperadas) - set(entregues))
        sobram = len(set(entregues) - set(esperadas))
        problemas.append(f"chaves diferentes dos pedidos: faltam {faltam}, sobram {sobram}, ou a ordem mudou")
    em_branco = sum(1 for l in linhas if not l["chegada_prevista"].strip())
    if em_branco:
        problemas.append(f"{em_branco} previsões em branco")
    antes = 0
    for l in linhas:
        if l["chegada_prevista"].strip():
            if not l["chegada_prevista"].endswith("Z"):
                problemas.append(f"horário fora de UTC: {l['chegada_prevista']}")
                break
            if epoch(l["chegada_prevista"]) < epoch(l["feita_em"]):
                antes += 1
    if antes:
        problemas.append(f"{antes} previsões anteriores ao instante do pedido")
    return problemas


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bruto", default="data/bruto")
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--saida", default="entregas")
    a = ap.parse_args()

    bruto, modelo, saida = Path(a.bruto), Path(a.modelo), Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)
    roteiro = Roteiro(
        modelo / "tracado_pontos.parquet", modelo / "tracado_vertices.parquet", modelo / "tempos_trecho.parquet"
    )
    previsor = Previsor(roteiro)

    falhou = False
    for nome, caso in CASOS.items():
        pedidos = ler_pedidos(bruto / caso["pedidos"])
        gps = ler_gps([bruto / g for g in caso["gps"]])
        linhas, origens = responder(pedidos, gps, previsor)
        gravar(linhas, saida / nome)
        problemas = conferir(saida / nome, pedidos)
        veiculos = {p["id_veiculo"] for p in pedidos}
        sem_gps = sum(1 for v in veiculos if v not in gps)
        print(f"{nome}: {len(linhas)} previsões para {len(pedidos)} pedidos de {len(veiculos)} veículos")
        print(f"  origem: {dict(sorted(Counter(origens).items()))} | veículos sem GPS: {sem_gps}")
        print("  conferência:", "ok" if not problemas else "; ".join(problemas))
        falhou = falhou or bool(problemas)
    if falhou:
        raise SystemExit("Há problemas nas entregas. Não envie antes de corrigir.")


if __name__ == "__main__":
    main()
