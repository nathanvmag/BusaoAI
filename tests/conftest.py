"""Roteiro de brinquedo para os testes: traçados retos, com distâncias redondas.

O traçado "reta" vai para o leste, com um ponto a cada 1.000 m (P0 a P5).
O traçado "volta" é o sentido contrário da mesma linha.
O traçado "laco" passa duas vezes pelo ponto L1.
"""
import os
from pathlib import Path

import duckdb
import pytest

# Os testes não consultam o GTFS-Realtime da Prefeitura: o coletor ao vivo fica desligado.
os.environ.setdefault("COLETOR_AOVIVO", "0")

from nucleo.gps import Registro
from nucleo.roteiro import LAT0, LON0, M_POR_GRAU_LAT, M_POR_GRAU_LON, Roteiro

RAIZ = Path(__file__).resolve().parent.parent
BRUTO = RAIZ / "data" / "bruto"
MODELO = RAIZ / "data" / "modelo"

T0 = 1_767_449_400.0    # 2026-01-03T14:10:00Z


def posicao(leste_m, norte_m=0.0):
    """(lat, lon) de um ponto a tantos metros a leste e ao norte da referência."""
    return LAT0 + norte_m / M_POR_GRAU_LAT, LON0 + leste_m / M_POR_GRAU_LON


def registro(t, leste_m, norte_m=0.0, shape_id="reta", servico="100", recebido=None):
    lat, lon = posicao(leste_m, norte_m)
    return Registro(t, lat, lon, shape_id, servico, t - 30 if recebido is None else recebido)


def _gravar(con, nome, colunas, linhas, caminho):
    con.execute(f"create or replace table {nome} ({colunas})")
    if linhas:
        marcas = ", ".join("?" for _ in linhas[0])
        con.executemany(f"insert into {nome} values ({marcas})", linhas)
    con.execute(f"copy {nome} to '{caminho}' (format parquet)")


def montar_roteiro(pasta, trechos=None):
    """Grava as três tabelas de um roteiro de brinquedo e devolve o Roteiro carregado."""
    pontos, vertices = [], []

    def tracado(shape_id, servico, destino, paradas):
        for seq, (stop_id, leste) in enumerate(paradas):
            lat, lon = posicao(leste)
            pontos.append((shape_id, servico, "R" + servico, 0, destino, seq, stop_id, "Ponto " + stop_id,
                           lat, lon, float(abs(leste - paradas[0][1])), seq * 100))
            vertices.append((shape_id, seq, lat, lon, float(abs(leste - paradas[0][1]))))

    tracado("reta", "100", "Leste", [(f"P{i}", i * 1000) for i in range(6)])
    tracado("volta", "100", "Oeste", [(f"P{i}", i * 1000) for i in range(5, -1, -1)])
    # Laço: L0, L1, L2, L1 de novo, L3. Distância sempre crescente no traçado.
    laco = [("L0", 0), ("L1", 1000), ("L2", 2000), ("L1", 3000), ("L3", 4000)]
    for seq, (stop_id, dist) in enumerate(laco):
        lat, lon = posicao(dist, 5000)
        pontos.append(("laco", "200", "R200", 0, "Laço", seq, stop_id, "Ponto " + stop_id, lat, lon, float(dist), seq * 100))
        vertices.append(("laco", seq, lat, lon, float(dist)))

    if trechos is None:
        # reta: 0→1 e 1→2 com histórico; 2→3 só planejado; 3→4 e 4→5 com pouco histórico.
        trechos = [
            ("reta", 0, 1, 100, 120.0, 100.0, 140.0, 10),
            ("reta", 1, 2, 100, 240.0, 200.0, 260.0, 10),
            ("reta", 2, 3, 100, None, None, None, 0),
            ("reta", 3, 4, 100, 300.0, 300.0, 300.0, 2),
            ("reta", 4, 5, 100, None, None, None, 0),
        ]
    con = duckdb.connect()
    _gravar(con, "pontos",
            "shape_id varchar, servico varchar, route_id varchar, direction_id integer, destino varchar, "
            "stop_sequence integer, stop_id varchar, stop_name varchar, lat double, lon double, dist_m double, "
            "tempo_planejado_s integer", pontos, pasta / "tracado_pontos.parquet")
    _gravar(con, "vertices", "shape_id varchar, seq integer, lat double, lon double, dist_m double",
            vertices, pasta / "tracado_vertices.parquet")
    _gravar(con, "trechos",
            "shape_id varchar, seq_de integer, seq_para integer, planejado_s integer, mediana_s double, "
            "p25_s double, p75_s double, n bigint", trechos, pasta / "tempos_trecho.parquet")
    con.close()
    return Roteiro(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet", pasta / "tempos_trecho.parquet")


@pytest.fixture(scope="session")
def roteiro(tmp_path_factory):
    return montar_roteiro(tmp_path_factory.mktemp("roteiro"))


def precisa(*caminhos):
    """Pula o teste quando os dados brutos da organização não estão na máquina."""
    faltando = [str(c) for c in caminhos if not Path(c).exists()]
    return pytest.mark.skipif(bool(faltando), reason="dados ausentes: " + ", ".join(faltando))


@pytest.fixture(autouse=True)
def _pagina_do_mapa_em_memoria(monkeypatch):
    """Os links do mapa que o agente monta nos testes não gravam no SQLite de verdade."""
    from api import minhas_linhas
    from api.assinaturas import Assinaturas
    acompanhadas = minhas_linhas.Acompanhadas(":memory:", Assinaturas(":memory:"))
    monkeypatch.setattr(minhas_linhas, "obter_acompanhadas", lambda: acompanhadas)


@pytest.fixture(autouse=True)
def _comeca_no_replay():
    """Todo teste começa com a chave no replay, sem tocar no arquivo do serviço."""
    from api import fonte
    fonte.definir("replay", persistir=False)
    yield
    fonte.definir("replay", persistir=False)
