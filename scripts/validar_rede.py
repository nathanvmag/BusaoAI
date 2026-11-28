"""Mede o previsor na rede inteira, num dia do histórico que ficou fora do treino.

Uso:
    python -m scripts.validar_rede --trechos data/validacao/tempos_trecho_sem_2111.parquet

O caso principal cobre 300 linhas e não tem resposta. Os cinco exemplos têm
resposta, mas são só cinco linhas. Este script monta pedidos para todos os
veículos de um sábado do histórico, do jeito descrito em CHEGADAS.md (último
GPS até 5 minutos antes, próximos 15 pontos à frente no traçado), e mede
contra as chegadas observadas daquele dia.

Os pedidos montados aqui são uma aproximação dos oficiais. A opção --conferir
compara com os pedidos oficiais de um exemplo, para saber o quanto se parecem.
"""
import argparse
from collections import Counter
from pathlib import Path

from nucleo.gps import disponiveis, ler_gps
from nucleo.medicao import ler_chegadas, medir
from nucleo.pedidos import ler_pedidos, responder
from nucleo.previsao import Previsor
from nucleo.roteiro import Roteiro
from nucleo.tempo import epoch, iso
from nucleo.trajeto import localizar, proximos_pontos

RECENTE_S = 300


def montar_pedidos(gps, roteiro, instantes):
    pedidos = []
    for instante in instantes:
        feita_em = iso(instante)
        for veiculo, registros in gps.items():
            vistos = disponiveis(registros, instante, RECENTE_S)
            local = localizar(roteiro, vistos)
            if local is None:
                continue
            tracado, percorrido, _ = local
            for stop_id in proximos_pontos(tracado, percorrido):
                pedidos.append({"feita_em": feita_em, "id_veiculo": veiculo,
                                "servico": vistos[-1].servico, "stop_id": stop_id})
    return pedidos


def faixas(erros):
    partes = []
    for nome, lo, hi in (("0-5", 0, 5), ("5-10", 5, 10), ("10-20", 10, 1e9)):
        f = [e for h, e in erros if lo < h <= hi]
        if f:
            partes.append(f"{nome}min {100 * sum(e is not None and e <= 2 for e in f) / len(f):.1f}% ({len(f)})")
    return "  ".join(partes)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--trechos", required=True)
    ap.add_argument("--dia", default="2026-11-21")
    ap.add_argument("--bruto", default="data/bruto")
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--instantes", nargs="+", default=["13:20", "13:30", "13:40", "13:50", "14:00", "14:10"],
                    help="horários em UTC dos pedidos, no dia escolhido")
    ap.add_argument("--conferir", default=None, help="linha de exemplo para comparar pedidos, como 629")
    a = ap.parse_args()

    bruto, modelo = Path(a.bruto), Path(a.modelo)
    roteiro = Roteiro(modelo / "tracado_pontos.parquet", modelo / "tracado_vertices.parquet", a.trechos)
    previsor = Previsor(roteiro)
    gps = ler_gps(bruto / "historico" / f"gps-{a.dia}.jsonl.xz")
    chegadas = ler_chegadas(bruto / "historico" / f"chegadas-observadas-{a.dia}.csv.gz")
    instantes = [epoch(f"{a.dia}T{h}:00Z") for h in a.instantes]
    print(f"dia {a.dia}: {sum(len(r) for r in gps.values())} registros limpos de {len(gps)} veículos")

    pedidos = montar_pedidos(gps, roteiro, instantes)
    if a.conferir:
        oficiais = {(p["feita_em"], p["id_veiculo"], p["stop_id"])
                    for p in ler_pedidos(bruto / "exemplos" / f"linha-{a.conferir}" / "pedidos-de-previsao.csv")}
        nossos = {(p["feita_em"], p["id_veiculo"], p["stop_id"]) for p in pedidos if p["servico"] == a.conferir}
        print(f"pedidos da linha {a.conferir}: oficiais {len(oficiais)}, montados {len(nossos)}, "
              f"em comum {len(oficiais & nossos)} ({100 * len(oficiais & nossos) / len(oficiais):.1f}% dos oficiais)")

    linhas, origens = responder(pedidos, gps, previsor)
    m = medir(linhas, pedidos, chegadas)
    print(f"pedidos montados: {len(linhas)} de {len({p['id_veiculo'] for p in pedidos})} veículos "
          f"em {len({p['servico'] for p in pedidos})} linhas | com resposta conhecida: {m['n']}")
    print(f"NOTA na rede: {m['nota']:.1f}% dentro de 2 minutos   {faixas(m['erros'])}")

    # A nota separada pela origem da previsão mostra onde está a perda.
    por_origem = {}
    chave_origem = {(l[0], l[1], l[2]): o for l, o in zip(linhas, origens)}
    for origem in sorted(set(origens)):
        sub = [l for l in linhas if chave_origem[(l[0], l[1], l[2])] == origem]
        sub_pedidos = [{"feita_em": l[0], "id_veiculo": l[1], "stop_id": l[2]} for l in sub]
        r = medir(sub, sub_pedidos, chegadas)
        por_origem[origem] = r
        print(f"  origem {origem:>9}: {r['nota']:5.1f}% de {r['n']:>6} conhecidos   {faixas(r['erros'])}")
    print("origem das previsões:", dict(sorted(Counter(origens).items())))


if __name__ == "__main__":
    main()
