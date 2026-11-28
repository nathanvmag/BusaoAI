"""A API tem de devolver exatamente o que foi entregue nos CSVs.

Passa pela API todos os pedidos oficiais dos dois casos e compara, linha a
linha, com os arquivos de entregas/. É a prova de que o serviço calcula o
número em cima dos dados, e de que não há uma segunda implementação.

Pulado quando os dados brutos ou as tabelas não estão na máquina.
"""
import csv

import pytest
from fastapi.testclient import TestClient

from api import config
from api.app import app
from api.servico import obter_servico
from nucleo.pedidos import agrupar, ler_pedidos

from .conftest import BRUTO, RAIZ

CASOS = {
    "adicional": (BRUTO / "caso-adicional" / "pedidos-de-previsao.csv", RAIZ / "entregas" / "previsoes-caso-adicional.csv", 226),
    "principal": (BRUTO / "caso-principal" / "pedidos-de-previsao.csv", RAIZ / "entregas" / "previsoes-caso-principal.csv", 42480),
}

pytestmark = pytest.mark.skipif(
    not all(c.is_file() for c in config.TABELAS.values())
    or not all(p.exists() and e.exists() for p, e, _ in CASOS.values()),
    reason="tabelas do serviço, pedidos oficiais ou entregas ausentes",
)


@pytest.fixture(scope="module")
def cliente():
    obter_servico.cache_clear()
    return TestClient(app)


def _entrega(caminho):
    with open(caminho, newline="", encoding="utf-8") as f:
        return [[l["feita_em"], l["id_veiculo"], l["stop_id"], l["chegada_prevista"]] for l in csv.DictReader(f)]


@pytest.mark.parametrize("caso", list(CASOS))
def test_lote_da_api_e_identico_ao_csv_entregue(cliente, caso):
    pedidos, entrega, esperado = CASOS[caso]
    resposta = cliente.post("/v1/previsoes/lote", content=pedidos.read_bytes())
    assert resposta.status_code == 200
    da_api = [l.split(",") for l in resposta.text.strip().split("\r\n")[1:]]
    do_arquivo = _entrega(entrega)
    assert len(da_api) == len(do_arquivo) == esperado
    diferentes = [(a, b) for a, b in zip(da_api, do_arquivo) if a != b]
    assert diferentes == [], f"{len(diferentes)} linhas diferentes; a primeira: {diferentes[0]}"


def test_rota_unitaria_bate_com_o_csv_em_todo_o_caso_adicional(cliente):
    pedidos, entrega, _ = CASOS["adicional"]
    esperado = {(l[0], l[1], l[2]): l[3] for l in _entrega(entrega)}
    conferidos = 0
    for (feita_em, veiculo), pontos in agrupar(ler_pedidos(pedidos)).items():
        corpo = cliente.post("/v1/previsoes", json={"feita_em": feita_em, "id_veiculo": veiculo, "stop_ids": pontos}).json()
        for ponto, previsao in zip(pontos, corpo["previsoes"]):
            assert previsao["chegada_prevista"] == esperado[(feita_em, veiculo, ponto)]
            conferidos += 1
    assert conferidos == 226


def test_rota_unitaria_bate_com_o_csv_numa_amostra_do_caso_principal(cliente):
    pedidos, entrega, _ = CASOS["principal"]
    esperado = {(l[0], l[1], l[2]): l[3] for l in _entrega(entrega)}
    grupos = list(agrupar(ler_pedidos(pedidos)).items())
    conferidos = 0
    for (feita_em, veiculo), pontos in grupos[::11]:      # um a cada 11 veículos: cerca de 300, dos dois sábados
        corpo = cliente.post("/v1/previsoes", json={"feita_em": feita_em, "id_veiculo": veiculo, "stop_ids": pontos}).json()
        for ponto, previsao in zip(pontos, corpo["previsoes"]):
            assert previsao["chegada_prevista"] == esperado[(feita_em, veiculo, ponto)], (veiculo, ponto)
            conferidos += 1
    assert conferidos > 3000


def test_saude_informa_os_dois_sabados_do_caso_principal(cliente):
    corpo = cliente.get("/v1/saude").json()
    assert corpo["pronto_para_prever"] is True
    assert {"2026-01-03", "2026-01-10"} <= {j["dia"] for j in corpo["janelas_de_dados"]}
