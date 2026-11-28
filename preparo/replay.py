"""Gera data/replay/posicoes.parquet: o GPS limpo que o serviço usa no replay.

Uso:
    python -m preparo.replay

Junta o caso principal (dois sábados), o caso adicional e os cinco exemplos.
É a mesma leitura e a mesma limpeza usadas para gerar os CSVs de entrega, e é
por isso que a API devolve os mesmos números.
"""
import argparse
from pathlib import Path

from nucleo.gps import ler_gps
from nucleo.posicoes import gravar_posicoes

FONTES = [
    "caso-principal/gps-sabado-a.jsonl.xz",
    "caso-principal/gps-sabado-b.jsonl.xz",
    "caso-adicional/gps.jsonl.gz",
    "exemplos/linha-483/gps.jsonl.gz",
    "exemplos/linha-557/gps.jsonl.gz",
    "exemplos/linha-629/gps.jsonl.gz",
    "exemplos/linha-863/gps.jsonl.gz",
    "exemplos/linha-867/gps.jsonl.gz",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bruto", default="data/bruto")
    ap.add_argument("--saida", default="data/replay/posicoes.parquet")
    a = ap.parse_args()
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    gps = ler_gps([Path(a.bruto) / f for f in FONTES])
    total = gravar_posicoes(gps, a.saida)
    print(f"{total} registros de {len(gps)} veículos em {a.saida} ({Path(a.saida).stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
