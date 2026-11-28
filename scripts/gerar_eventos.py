"""Gera entregas/eventos.csv: os eventos candidatos dos dois casos (Nível 2).

Uso:
    python -m scripts.gerar_eventos

Roda o detector por regras em cada linha, com o que se sabia às 11h10 de cada
sábado (14:10 UTC), olhando os 70 minutos anteriores. Cada linha do arquivo é
um candidato, com evidência e grau de confiança. Não existe gabarito de eventos.
"""
import argparse
import csv
from collections import Counter
from pathlib import Path

from nucleo.eventos import COLUNAS_CSV, detectar, para_csv
from nucleo.posicoes import Posicoes
from nucleo.roteiro import Roteiro
from nucleo.tempo import epoch

INSTANTES = ["2026-01-03T14:10:00Z", "2026-01-10T14:10:00Z"]
JANELA_S = 70 * 60.0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--posicoes", default="data/replay/posicoes.parquet")
    ap.add_argument("--saida", default="entregas/eventos.csv")
    ap.add_argument("--confianca-min", type=float, default=0.0)
    a = ap.parse_args()

    modelo = Path(a.modelo)
    roteiro = Roteiro(modelo / "tracado_pontos.parquet", modelo / "tracado_vertices.parquet", modelo / "tempos_trecho.parquet")
    posicoes = Posicoes(a.posicoes)
    todos = []
    for instante in INSTANTES:
        em = epoch(instante)
        linhas = [l for l in posicoes.linhas_ativas(em, JANELA_S) if l in roteiro.por_servico]
        do_dia = []
        for servico in linhas:
            do_dia += detectar(roteiro, servico, posicoes.da_linha(servico, em, JANELA_S), em)
        print(f"{instante}: {len(linhas)} linhas, {len(do_dia)} eventos, {dict(Counter(e.tipo for e in do_dia))}")
        todos += do_dia
    todos = [e for e in todos if e.confianca >= a.confianca_min]
    todos.sort(key=lambda e: (e.detectado_em, e.id_evento))
    ids = Counter(e.id_evento for e in todos)
    repetidos = [i for i, n in ids.items() if n > 1]
    if repetidos:
        raise SystemExit(f"identificadores repetidos: {repetidos[:5]}")
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    with open(a.saida, "w", newline="", encoding="utf-8") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(COLUNAS_CSV)
        escritor.writerows(para_csv(e) for e in todos)
    faixas = Counter("alta (>=0,70)" if e.confianca >= 0.7 else "média (0,50 a 0,69)" if e.confianca >= 0.5 else "baixa (<0,50)" for e in todos)
    print(f"{len(todos)} eventos em {a.saida} | por tipo: {dict(Counter(e.tipo for e in todos))} | por confiança: {dict(faixas)}")


if __name__ == "__main__":
    main()
