"""GTFS-Realtime da Prefeitura → registros no formato dos arquivos da SMTR."""
import gzip
import json

import pytest

from nucleo import gtfs_rt
from nucleo.gps import ler_gps
from tests.conftest import montar_roteiro, posicao

gtfs_realtime_pb2 = pytest.importorskip("google.transit.gtfs_realtime_pb2")

T = 1_767_449_400    # 2026-01-03T14:10:00Z


@pytest.fixture(scope="module")
def mapa(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("roteiro_rt")
    montar_roteiro(pasta)
    # No roteiro de brinquedo, R100 sentido 0 tem dois traçados (reta e volta); R200 sentido 0, um só (laco).
    return gtfs_rt.Mapa(pasta / "tracado_pontos.parquet", trips={"viagem-volta": "volta", "viagem-sumida": "xyz"})


def _feed(*veiculos):
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = T
    for id_, route_id, direcao, trip_id, leste in veiculos:
        e = feed.entity.add()
        e.id = id_
        e.vehicle.vehicle.id = id_
        e.vehicle.trip.route_id = route_id
        e.vehicle.trip.trip_id = trip_id
        if direcao is not None:
            e.vehicle.trip.direction_id = direcao
        lat, lon = posicao(leste)
        e.vehicle.position.latitude, e.vehicle.position.longitude = lat, lon
        e.vehicle.position.speed = 10.0
        e.vehicle.timestamp = T - 20
    return feed.SerializeToString()


def test_linha_e_tracado_saem_do_roteiro(mapa):
    instante, regs = gtfs_rt.registros(_feed(
        ("A", "R200", 0, "qualquer", 0),          # um traçado só para o par: laco
        ("B", "R100", 0, "viagem-volta", 1500),   # par ambíguo, resolvido pelo trip_id
        ("C", "R100", 0, "outra", 1500),          # par ambíguo sem trip conhecido: sem traçado
        ("D", "R999", 0, "x", 0),                 # linha que o roteiro não tem
        ("E", "R200", None, "viagem-sumida", 0),  # trip aponta para traçado inexistente e não há sentido
    ), mapa)
    por_id = {r["id_veiculo"]: r for r in regs}
    assert instante == T
    assert (por_id["A"]["servico"], por_id["A"]["shape_id"]) == ("200", "laco")
    assert (por_id["B"]["servico"], por_id["B"]["shape_id"]) == ("100", "volta")
    assert (por_id["C"]["servico"], por_id["C"]["shape_id"]) == ("100", "")
    assert (por_id["D"]["servico"], por_id["D"]["shape_id"]) == ("", "")
    assert por_id["E"]["shape_id"] == ""
    assert por_id["A"]["velocidade"] == 36.0
    assert por_id["A"]["datetime"] == "2026-01-03T14:09:40Z"


def test_registros_passam_pela_mesma_leitura_dos_arquivos(mapa, tmp_path):
    _, regs = gtfs_rt.registros(_feed(("A", "R200", 0, "x", 0)), mapa)
    arquivo = tmp_path / "coleta.jsonl.gz"
    with gzip.open(arquivo, "wt", encoding="utf-8") as f:
        f.write(json.dumps({"minuto_utc": "2026-01-03T14:10:00Z", "registros": regs}) + "\n")
    gps = ler_gps(arquivo)
    (registro,) = gps["A"]
    assert (registro.shape_id, registro.servico, registro.t) == ("laco", "200", T - 20)
