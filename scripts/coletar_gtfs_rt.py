"""Coleta o GTFS-Realtime de ônibus da Prefeitura e grava no formato dos arquivos da SMTR.

Uso:
    python -m scripts.coletar_gtfs_rt --minutos 32 --saida data/validacao/gtfsrt.jsonl.gz [--gtfs gtfs.zip]

Consulta a cada 30 s, como a Prefeitura pede, e só grava quando o feed muda.
Cada linha é {"minuto_utc": ..., "registros": [...]}, com minuto_utc = o minuto
em que nós recebemos. O arquivo serve para scripts.validar_aovivo --arquivo.
"""
import argparse
import gzip
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from nucleo import gtfs_rt

INTERVALO_S = 30


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--minutos", type=float, default=32)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--modelo", default="data/modelo")
    ap.add_argument("--gtfs", default=None, help="zip do GTFS estático, para achar o traçado pelo trip_id")
    a = ap.parse_args()

    mapa = gtfs_rt.Mapa(Path(a.modelo) / "tracado_pontos.parquet", gtfs_rt.ler_trips(a.gtfs) if a.gtfs else None)
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    fim = time.time() + a.minutos * 60
    ultimo, i = None, 0
    with gzip.open(a.saida, "at", encoding="utf-8") as arquivo:
        while time.time() < fim:
            inicio = time.time()
            i += 1
            try:
                instante, regs = gtfs_rt.registros(gtfs_rt.baixar()[0], mapa)
            except Exception as erro:
                print(f"[{i}] falhou: {erro}", flush=True)
            else:
                agora = datetime.now(timezone.utc)
                if instante == ultimo:
                    print(f"[{i}] feed igual ao anterior; nada gravado", flush=True)
                else:
                    ultimo = instante
                    minuto = agora.replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
                    arquivo.write(json.dumps({"minuto_utc": minuto, "registros": regs}, ensure_ascii=False) + "\n")
                    arquivo.flush()
                    sem = Counter("sem linha" if not r["servico"] else "sem traçado" for r in regs
                                  if not r["servico"] or not r["shape_id"])
                    print(f"[{i}] {agora:%H:%M:%S} feed de {time.time() - instante:.0f}s atrás: {len(regs)} ônibus"
                          f" | {dict(sem)}", flush=True)
            time.sleep(max(0.0, INTERVALO_S - (time.time() - inicio)))


if __name__ == "__main__":
    main()
