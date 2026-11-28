"""Mede o previsor nos cinco exemplos com resposta conhecida.

Uso:
    python -m scripts.validar --trechos data/validacao/tempos_trecho_sem_2111.parquet

Os exemplos são do sábado 21/11. Para a medição ser honesta, a tabela de
trechos usada aqui tem de ter sido aprendida sem esse dia.
"""
import argparse
from pathlib import Path

from nucleo.gps import ler_gps
from nucleo.medicao import ler_chegadas, medir
from nucleo.pedidos import gravar, ler_pedidos, responder
from nucleo.previsao import Previsor
from nucleo.roteiro import REGRA_S_POR_PONTO, Roteiro
from nucleo.tempo import epoch, iso

LINHAS = ("629", "557", "483", "867", "863")
BASE_ORGANIZACAO = {"629": 45.2, "557": 38.3, "483": 26.1, "867": 46.9, "863": 42.6}


def regra_de_bolso(pedidos):
    """1,3 minuto por ponto à frente, sem olhar o GPS. É a referência a bater."""
    linhas, posicao, vistas = [], {}, set()
    for p in pedidos:
        chave = (p["feita_em"], p["id_veiculo"], p["stop_id"])
        if chave in vistas:
            continue
        vistas.add(chave)
        grupo = chave[:2]
        posicao[grupo] = posicao.get(grupo, 0) + 1
        linhas.append([*chave, iso(epoch(p["feita_em"]) + REGRA_S_POR_PONTO * posicao[grupo])])
    return linhas


def faixas(erros):
    partes = []
    for nome, lo, hi in (("0-5", 0, 5), ("5-10", 5, 10), ("10-20", 10, 1e9)):
        f = [e for h, e in erros if lo < h <= hi]
        if f:
            partes.append(f"{nome}min {100 * sum(e is not None and e <= 2 for e in f) / len(f):.0f}%")
    return "  ".join(partes)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--trechos", required=True)
    ap.add_argument("--exemplos", default="data/bruto/exemplos")
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--saida", default="data/validacao")
    a = ap.parse_args()

    modelo = Path(a.modelo)
    roteiro = Roteiro(modelo / "tracado_pontos.parquet", modelo / "tracado_vertices.parquet", a.trechos)
    previsor = Previsor(roteiro)
    Path(a.saida).mkdir(parents=True, exist_ok=True)

    total = {"n": 0, "acertos": 0, "regra": 0}
    todos_erros, todas_origens = [], {}
    print(f"{'linha':>6} {'pedidos':>8} {'conhec.':>8} {'organiz.':>9} {'regra':>7} {'modelo':>7}   por horizonte")
    for linha in LINHAS:
        pasta = Path(a.exemplos) / f"linha-{linha}"
        pedidos = ler_pedidos(pasta / "pedidos-de-previsao.csv")
        chegadas = ler_chegadas(pasta / "chegadas-observadas.csv")
        gps = ler_gps(pasta / "gps.jsonl.gz")
        linhas, origens = responder(pedidos, gps, previsor)
        gravar(linhas, Path(a.saida) / f"previsoes-linha-{linha}.csv")
        m = medir(linhas, pedidos, chegadas)
        r = medir(regra_de_bolso(pedidos), pedidos, chegadas)
        for o in origens:
            todas_origens[o] = todas_origens.get(o, 0) + 1
        total["n"] += m["n"]; total["acertos"] += m["acertos"]; total["regra"] += r["acertos"]
        todos_erros += m["erros"]
        print(f"{linha:>6} {len(linhas):>8} {m['n']:>8} {BASE_ORGANIZACAO[linha]:>8.1f}% {r['nota']:>6.1f}% {m['nota']:>6.1f}%   {faixas(m['erros'])}")
    n = total["n"]
    print(f"{'TOTAL':>6} {'':>8} {n:>8} {'':>9} {100 * total['regra'] / n:>6.1f}% {100 * total['acertos'] / n:>6.1f}%   {faixas(todos_erros)}")
    validos = sorted(e for _, e in todos_erros if e is not None)
    print(f"erro mediano {validos[len(validos) // 2]:.2f} min | percentil 90 {validos[int(0.9 * len(validos))]:.2f} min")
    print("origem das previsões:", dict(sorted(todas_origens.items())))


if __name__ == "__main__":
    main()
