"""Transforma o GTFS planejado nas duas tabelas de roteiro do projeto.

    tracado_pontos    um ponto de ônibus por linha, em ordem, para cada traçado
    tracado_vertices  o desenho de cada traçado na rua

Uso:
    python -m preparo.gtfs --gtfs data/bruto/gtfs_schedule.zip --saida data/modelo

O GTFS repete a lista de pontos para cada viagem. Aqui fica uma viagem por
traçado (shape_id), de preferência uma que rode aos sábados, que é o dia dos
dados do desafio. Todo identificador é tratado como texto: a linha "006" não
pode virar 6.
"""
import argparse
import tempfile
import zipfile
from pathlib import Path

import duckdb

ARQUIVOS = ("trips.txt", "calendar.txt", "stop_times.txt", "stops.txt", "shapes.txt")

# "25:10:00" é válido no GTFS: viagem que passa da meia-noite.
_SEGUNDOS = """(
    try_cast(split_part({c}, ':', 1) as integer) * 3600
  + try_cast(split_part({c}, ':', 2) as integer) * 60
  + try_cast(split_part({c}, ':', 3) as integer)
)"""


def _literal(caminho) -> str:
    return "'" + str(caminho).replace("'", "''") + "'"


def _csv(pasta: Path, nome: str) -> str:
    return f"read_csv({_literal(pasta / nome)}, header = true, all_varchar = true)"


def montar_tracados(caminho_zip, dir_saida) -> dict:
    """Gera tracado_pontos.parquet e tracado_vertices.parquet. Devolve um resumo."""
    caminho_zip, dir_saida = Path(caminho_zip), Path(dir_saida)
    dir_saida.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(caminho_zip) as z:
        pasta = Path(tmp)
        faltando = [n for n in ARQUIVOS if n not in z.namelist()]
        if faltando:
            raise ValueError(f"GTFS incompleto: faltam {', '.join(faltando)} em {caminho_zip.name}.")
        for nome in ARQUIVOS:
            z.extract(nome, pasta)

        con = duckdb.connect()

        con.execute(f"""
            create temp table viagem as
            select shape_id, trip_id, route_id, trip_short_name as servico,
                   try_cast(direction_id as integer) as direction_id, trip_headsign as destino
            from (
                select t.*, row_number() over (
                    partition by t.shape_id
                    order by coalesce(c.saturday, '0') desc, t.trip_id
                ) as ordem
                from {_csv(pasta, 'trips.txt')} t
                left join {_csv(pasta, 'calendar.txt')} c using (service_id)
                where t.shape_id is not null and t.shape_id <> ''
            )
            where ordem = 1
        """)

        con.execute(f"""
            create temp table pontos as
            select v.shape_id, v.servico, v.route_id, v.direction_id, v.destino,
                   cast(st.stop_sequence as integer) as stop_sequence,
                   st.stop_id, s.stop_name,
                   cast(s.stop_lat as double) as lat,
                   cast(s.stop_lon as double) as lon,
                   try_cast(st.shape_dist_traveled as double) as dist_m,
                   {_SEGUNDOS.format(c='st.arrival_time')} as _chegada_s
            from {_csv(pasta, 'stop_times.txt')} st
            join viagem v using (trip_id)
            join {_csv(pasta, 'stops.txt')} s using (stop_id)
        """)

        con.execute(f"""
            copy (
                select * exclude (_chegada_s),
                       _chegada_s - min(_chegada_s) over (partition by shape_id) as tempo_planejado_s
                from pontos
                order by shape_id, stop_sequence
            ) to {_literal(dir_saida / 'tracado_pontos.parquet')} (format parquet, compression zstd)
        """)

        con.execute(f"""
            create temp table vertices as
            select shape_id,
                   cast(shape_pt_sequence as integer) as seq,
                   cast(shape_pt_lat as double) as lat,
                   cast(shape_pt_lon as double) as lon,
                   try_cast(shape_dist_traveled as double) as dist_m
            from {_csv(pasta, 'shapes.txt')}
            where shape_id is not null and shape_id <> ''
        """)
        con.execute(f"""
            copy (select * from vertices order by shape_id, seq)
            to {_literal(dir_saida / 'tracado_vertices.parquet')} (format parquet, compression zstd)
        """)

        resumo = {
            "tracados_com_viagem": con.execute("select count(*) from viagem").fetchone()[0],
            "tracados_com_pontos": con.execute("select count(distinct shape_id) from pontos").fetchone()[0],
            "tracados_com_desenho": con.execute("select count(distinct shape_id) from vertices").fetchone()[0],
            "linhas": con.execute("select count(distinct servico) from pontos").fetchone()[0],
            "pontos": con.execute("select count(*) from pontos").fetchone()[0],
            "pontos_sem_distancia": con.execute("select count(*) from pontos where dist_m is null").fetchone()[0],
            "vertices": con.execute("select count(*) from vertices").fetchone()[0],
        }
        con.close()

    if resumo["pontos"] == 0:
        raise ValueError("Nenhum ponto foi gerado: confira se trips.txt traz shape_id.")
    return resumo


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gtfs", required=True, help="caminho do gtfs_schedule.zip")
    ap.add_argument("--saida", default="data/modelo", help="pasta onde gravar os Parquet")
    a = ap.parse_args()
    for chave, valor in montar_tracados(a.gtfs, a.saida).items():
        print(f"{chave}: {valor}")


if __name__ == "__main__":
    main()
