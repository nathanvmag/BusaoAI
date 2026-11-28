import zipfile

import duckdb
import pytest

from preparo.gtfs import montar_tracados

TRIPS = """trip_id,route_id,service_id,trip_headsign,trip_short_name,direction_id,shape_id
v-util,R006,U_REG,Centro,006,0,aaaa
v-sab,R006,S_REG,Centro,006,0,aaaa
v-dom,R006,D_REG,Centro,006,0,aaaa
v-volta,R006,S_REG,Bairro,006,1,bbbb
v-sem-tracado,R006,S_REG,Centro,006,0,
"""

CALENDAR = """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
U_REG,1,1,1,1,1,0,0,20220101,20271231
S_REG,0,0,0,0,0,1,0,20220101,20271231
D_REG,0,0,0,0,0,0,1,20220101,20271231
"""

# O sábado (v-sab) leva 120 s por trecho; o dia útil (v-util) leva 60 s.
# A viagem v-sab tem 11 pontos para pegar ordenação numérica (10 depois de 9).
_sab = "".join(
    f"v-sab,{i},P{i:02d},{24 + (3000 + i * 120) // 3600:02d}:{((3000 + i * 120) % 3600) // 60:02d}:00,,{i * 500}.0\n"
    for i in range(11)
)
_util = "".join(f"v-util,{i},P{i:02d},08:{i:02d}:00,,{i * 500}.0\n" for i in range(11))
STOP_TIMES = (
    "trip_id,stop_sequence,stop_id,arrival_time,stop_headsign,shape_dist_traveled\n"
    + _util
    + _sab
    + "v-volta,0,P10,09:00:00,,0.0\nv-volta,1,P00,09:30:00,,5000.0\n"
    + "v-sem-tracado,0,P00,10:00:00,,0.0\n"
)

STOPS = "stop_id,stop_name,stop_lat,stop_lon\n" + "".join(
    f"P{i:02d},Ponto {i},-22.9{i:02d},-43.2{i:02d}\n" for i in range(11)
)

SHAPES = (
    "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon,shape_dist_traveled\n"
    + "".join(f"aaaa,{i},-22.9{i:02d},-43.2{i:02d},{i * 500}\n" for i in (10, 2, 0, 1, 9, 3, 4, 5, 6, 7, 8))
    + "bbbb,0,-22.910,-43.210,0\nbbbb,1,-22.900,-43.200,5000\n"
)


@pytest.fixture(scope="module")
def tabelas(tmp_path_factory):
    """Roda o preparo uma vez num GTFS de brinquedo e devolve o que foi gravado."""
    pasta = tmp_path_factory.mktemp("gtfs")
    caminho = pasta / "gtfs.zip"
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("trips.txt", TRIPS)
        z.writestr("calendar.txt", CALENDAR)
        z.writestr("stop_times.txt", STOP_TIMES)
        z.writestr("stops.txt", STOPS)
        z.writestr("shapes.txt", SHAPES)
    saida = pasta / "modelo"
    resumo = montar_tracados(caminho, saida)
    con = duckdb.connect()
    pontos = con.execute(
        "select shape_id, servico, direction_id, destino, stop_sequence, stop_id, stop_name, dist_m, tempo_planejado_s "
        f"from read_parquet('{saida}/tracado_pontos.parquet')"
    ).fetchall()
    vertices = con.execute(
        f"select shape_id, seq, dist_m from read_parquet('{saida}/tracado_vertices.parquet')"
    ).fetchall()
    con.close()
    return resumo, pontos, vertices


def test_fica_uma_viagem_por_tracado(tabelas):
    resumo, pontos, _ = tabelas
    assert resumo["tracados_com_viagem"] == 2
    assert len([p for p in pontos if p[0] == "aaaa"]) == 11
    assert len([p for p in pontos if p[0] == "bbbb"]) == 2


def test_prefere_a_viagem_de_sabado(tabelas):
    _, pontos, _ = tabelas
    tempos = [p[8] for p in pontos if p[0] == "aaaa"]
    assert tempos[:3] == [0, 120, 240]


def test_horario_depois_da_meia_noite_e_aceito(tabelas):
    _, pontos, _ = tabelas
    assert [p[8] for p in pontos if p[0] == "aaaa"][-1] == 1200


def test_linha_com_zeros_a_esquerda_continua_texto(tabelas):
    _, pontos, _ = tabelas
    assert {p[1] for p in pontos} == {"006"}


def test_pontos_saem_em_ordem_numerica(tabelas):
    _, pontos, _ = tabelas
    assert [p[4] for p in pontos if p[0] == "aaaa"] == list(range(11))
    assert [p[5] for p in pontos if p[0] == "aaaa"][-1] == "P10"


def test_distancia_e_sentido_vem_do_gtfs(tabelas):
    _, pontos, _ = tabelas
    volta = [p for p in pontos if p[0] == "bbbb"]
    assert [p[7] for p in volta] == [0.0, 5000.0]
    assert {p[2] for p in volta} == {1}
    assert {p[3] for p in volta} == {"Bairro"}


def test_vertices_saem_em_ordem_numerica(tabelas):
    _, _, vertices = tabelas
    assert [v[1] for v in vertices if v[0] == "aaaa"] == list(range(11))
    assert [v[2] for v in vertices if v[0] == "aaaa"][-1] == 5000.0


def test_viagem_sem_tracado_fica_de_fora(tabelas):
    resumo, pontos, _ = tabelas
    assert resumo["pontos"] == 13
    assert {p[0] for p in pontos} == {"aaaa", "bbbb"}


def test_gtfs_incompleto_da_erro_claro(tmp_path):
    caminho = tmp_path / "ruim.zip"
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("trips.txt", TRIPS)
    with pytest.raises(ValueError, match="faltam"):
        montar_tracados(caminho, tmp_path / "saida")
