"""Aprende o tempo típico de cada trecho entre dois pontos seguidos de um traçado.

Uso:
    python -m preparo.trechos --chegadas data/bruto/historico/chegadas-observadas-*.csv.gz \
        --pontos data/modelo/tracado_pontos.parquet --saida data/modelo/tempos_trecho.parquet

Entrada: as chegadas observadas do histórico, já calculadas pela organização.
Para cada veículo, olha chegadas seguidas no mesmo traçado. Quando a segunda é
no ponto imediatamente seguinte ao da primeira, a diferença de horário é uma
amostra do tempo daquele trecho. A tabela guarda a mediana por trecho.

Não usa o código do veículo como variável: nos casos de entrega os códigos
foram trocados, então só vale aprender por traçado e trecho.
"""
import argparse
from pathlib import Path

import duckdb

# Diferença entre chegadas seguidas fora desta faixa não é tempo de trecho:
# é veículo parado no terminal, volta nova ou buraco no GPS.
MIN_S, MAX_S = 1, 1800


def _literal(caminho) -> str:
    return "'" + str(caminho).replace("'", "''") + "'"


def aprender(caminhos_chegadas, caminho_pontos, caminho_saida) -> dict:
    """Grava tempos_trecho.parquet e devolve um resumo da cobertura."""
    caminhos = [str(c) for c in caminhos_chegadas]
    if not caminhos:
        raise ValueError("Nenhum arquivo de chegadas foi informado.")
    Path(caminho_saida).parent.mkdir(parents=True, exist_ok=True)
    lista = "[" + ", ".join(_literal(c) for c in caminhos) + "]"

    con = duckdb.connect()
    con.execute(f"""
        create temp table ordem as
        select shape_id, stop_sequence as seq, tempo_planejado_s,
               row_number() over (partition by shape_id order by stop_sequence) as pos
        from read_parquet({_literal(caminho_pontos)})
    """)
    con.execute(f"""
        create temp table chegadas as
        select filename as arquivo, id_veiculo, shape_id,
               cast(stop_sequence as integer) as seq,
               epoch(cast(chegada_observada as timestamptz)) as t
        from read_csv({lista}, header = true, all_varchar = true, filename = true)
        where shape_id is not null and shape_id <> ''
    """)
    con.execute(f"""
        create temp table amostras as
        select c.shape_id, a.seq as seq_de, b.seq as seq_para, c.t - c.t_ant as dt
        from (
            select *, lag(seq) over w as seq_ant, lag(t) over w as t_ant
            from chegadas
            window w as (partition by arquivo, id_veiculo, shape_id order by t, seq)
        ) c
        join ordem a on a.shape_id = c.shape_id and a.seq = c.seq_ant
        join ordem b on b.shape_id = c.shape_id and b.seq = c.seq
        where b.pos = a.pos + 1 and c.t - c.t_ant between {MIN_S} and {MAX_S}
    """)
    con.execute(f"""
        copy (
            select a.shape_id, a.seq as seq_de, b.seq as seq_para,
                   b.tempo_planejado_s - a.tempo_planejado_s as planejado_s,
                   m.mediana_s, m.p25_s, m.p75_s, coalesce(m.n, 0) as n
            from ordem a
            join ordem b on b.shape_id = a.shape_id and b.pos = a.pos + 1
            left join (
                select shape_id, seq_de, seq_para,
                       median(dt) as mediana_s,
                       quantile_cont(dt, 0.25) as p25_s,
                       quantile_cont(dt, 0.75) as p75_s,
                       count(*) as n
                from amostras group by all
            ) m on m.shape_id = a.shape_id and m.seq_de = a.seq and m.seq_para = b.seq
            order by a.shape_id, a.seq
        ) to {_literal(caminho_saida)} (format parquet, compression zstd)
    """)

    t = f"read_parquet({_literal(caminho_saida)})"
    resumo = {
        "arquivos": len(caminhos),
        "chegadas_lidas": con.execute("select count(*) from chegadas").fetchone()[0],
        "amostras_de_trecho": con.execute("select count(*) from amostras").fetchone()[0],
        "trechos_no_roteiro": con.execute(f"select count(*) from {t}").fetchone()[0],
        "trechos_com_historico": con.execute(f"select count(*) from {t} where n > 0").fetchone()[0],
        "trechos_com_3_ou_mais": con.execute(f"select count(*) from {t} where n >= 3").fetchone()[0],
        # Quanto o realizado difere do planejado, onde há os dois. Calibra a reserva.
        "razao_real_sobre_planejado": con.execute(
            f"select round(sum(mediana_s) / sum(planejado_s), 3) from {t} where n >= 3 and planejado_s > 0"
        ).fetchone()[0],
    }
    con.close()
    return resumo


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--chegadas", required=True, nargs="+", help="arquivos de chegadas observadas")
    ap.add_argument("--pontos", default="data/modelo/tracado_pontos.parquet")
    ap.add_argument("--saida", default="data/modelo/tempos_trecho.parquet")
    a = ap.parse_args()
    for chave, valor in aprender(a.chegadas, a.pontos, a.saida).items():
        print(f"{chave}: {valor}")


if __name__ == "__main__":
    main()
