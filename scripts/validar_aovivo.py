"""Valida a previsão com dados ao vivo da API da SMTR.

Uso:
    python -m scripts.validar_aovivo --minutos 26

Baixa os últimos minutos da API de frota, finge que o instante da previsão foi
20 minutos atrás, prevê só com o que existia até ali e mede contra o que os
ônibus fizeram depois. O gabarito são as passagens calculadas do próprio GPS,
pelo mesmo método das chegadas observadas da organização.

Serve para saber se o que foi medido nos sábados do histórico vale para hoje.
"""
import argparse
import datetime as dt
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from nucleo.aovivo import baixar_minuto
from nucleo.gps import ler_gps
from nucleo.medicao import medir
from nucleo.passagens import passagens
from nucleo.pedidos import responder
from nucleo.previsao import Previsor
from nucleo.roteiro import REGRA_S_POR_PONTO, Roteiro
from nucleo.tempo import epoch, iso
from scripts.validar_rede import faixas, montar_pedidos

HORIZONTE_MIN = 20


def baixar(minutos: int, destino: Path):
    fim = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0) - dt.timedelta(minutes=2)
    inicio = fim - dt.timedelta(minutes=minutos)
    total = falhas = 0
    with gzip.open(destino, "wt", encoding="utf-8") as arquivo:
        for i in range(minutos):
            minuto = (inicio + dt.timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
            try:
                registros, pendentes = baixar_minuto(minuto)
            except Exception as erro:
                # A API falha de vez em quando. Um minuto perdido não invalida a janela.
                falhas += 1
                print(f"[{i + 1}/{minutos}] {minuto}: falhou ({erro}); minuto pulado", flush=True)
                continue
            arquivo.write(json.dumps({"minuto_utc": minuto, "registros": registros}, ensure_ascii=False) + "\n")
            arquivo.flush()
            total += len(registros)
            aviso = f" | fornecedores com problema: {', '.join(pendentes)}" if pendentes else ""
            print(f"[{i + 1}/{minutos}] {minuto}: {len(registros)} registros{aviso}", flush=True)
    if falhas:
        print(f"minutos que falharam: {falhas} de {minutos}", flush=True)
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--minutos", type=int, default=26, help="quantos minutos baixar; os últimos 20 viram gabarito")
    ap.add_argument("--arquivo", default=None, help="usa um arquivo já baixado em vez de chamar a API")
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--saida", default="data/validacao")
    a = ap.parse_args()

    if a.arquivo:
        arquivo = Path(a.arquivo)
    else:
        Path(a.saida).mkdir(parents=True, exist_ok=True)
        arquivo = Path(a.saida) / f"aovivo-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%MZ')}.jsonl.gz"
        baixar(a.minutos, arquivo)

    with gzip.open(arquivo, "rt", encoding="utf-8") as f:
        minutos = [json.loads(l) for l in f if l.strip()]
    brutos = [r for m in minutos for r in m["registros"]]
    modelo = Path(a.modelo)
    roteiro = Roteiro(modelo / "tracado_pontos.parquet", modelo / "tracado_vertices.parquet", modelo / "tempos_trecho.parquet")
    gps = ler_gps(arquivo)
    limpos = sum(len(r) for r in gps.values())
    com_tracado = sum(1 for registros in gps.values() for r in registros if r.shape_id in roteiro.tracados)
    print(f"\njanela: {minutos[0]['minuto_utc']} a {minutos[-1]['minuto_utc']}")
    print(f"registros: {len(brutos)} brutos, {limpos} depois da limpeza ({100 * limpos / max(len(brutos), 1):.1f}%), de {len(gps)} veículos")
    print(f"com traçado que existe no GTFS: {100 * com_tracado / max(limpos, 1):.1f}% dos registros limpos")
    print("modos:", dict(Counter(r.get("modo") for r in brutos)))

    feita_em = epoch(minutos[-1]["minuto_utc"]) + 60 - HORIZONTE_MIN * 60
    pedidos = montar_pedidos(gps, roteiro, [feita_em])
    linhas, origens = responder(pedidos, gps, Previsor(roteiro))

    chegadas = defaultdict(list)
    for p in passagens(roteiro, gps):
        chegadas[(p.id_veiculo, p.stop_id)].append(p.t)
    for lista in chegadas.values():
        lista.sort()

    regra, posicao = [], {}
    for l in linhas:
        grupo = (l[0], l[1])
        posicao[grupo] = posicao.get(grupo, 0) + 1
        regra.append([l[0], l[1], l[2], iso(feita_em + REGRA_S_POR_PONTO * posicao[grupo])])
    m, r = medir(linhas, pedidos, chegadas), medir(regra, pedidos, chegadas)

    print(f"\nprevisão feita em {iso(feita_em)} ({(dt.datetime.fromtimestamp(feita_em, dt.timezone.utc) - dt.timedelta(hours=3)).strftime('%Hh%M')} no Rio)")
    print(f"pedidos: {len(linhas)} de {len({p['id_veiculo'] for p in pedidos})} veículos em {len({p['servico'] for p in pedidos})} linhas | com resposta conhecida: {m['n']}")
    print(f"origem das previsões: {dict(sorted(Counter(origens).items()))}")
    if m["n"] == 0:
        # Sem pedido com resposta não há nota. Zero aqui seria um número falso.
        raise SystemExit("\nSEM RESULTADO: a janela baixada não cobre os 20 minutos antes e depois da previsão. "
                         "A API pode ter falhado em vários minutos; rode de novo.")
    print(f"regra de bolso : {r['nota']:.1f}% dentro de 2 minutos")
    print(f"NOTA AO VIVO   : {m['nota']:.1f}% dentro de 2 minutos   {faixas(m['erros'])}")


if __name__ == "__main__":
    main()
