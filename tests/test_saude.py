import importlib

import pytest
from fastapi.testclient import TestClient

from api import app as app_module
from api import config


@pytest.fixture
def cliente():
    return TestClient(app_module.app)


def test_saude_responde_com_os_campos_esperados(cliente):
    resposta = cliente.get("/v1/saude")
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["status"] == "ok"
    assert corpo["fonte"] in config.FONTES_VALIDAS
    assert set(corpo["tabelas"]) == set(config.TABELAS)
    assert corpo["agora_utc"].endswith("Z")


def test_sem_tabelas_o_servico_diz_que_nao_esta_pronto(cliente, tmp_path, monkeypatch):
    vazias = {nome: tmp_path / f"{nome}.parquet" for nome in config.TABELAS}
    monkeypatch.setattr(config, "TABELAS", vazias)
    corpo = cliente.get("/v1/saude").json()
    assert corpo["pronto_para_prever"] is False
    assert all(t["existe"] is False and t["bytes"] == 0 for t in corpo["tabelas"].values())


def test_com_todas_as_tabelas_o_servico_fica_pronto(cliente, tmp_path, monkeypatch):
    cheias = {}
    for nome in config.TABELAS:
        caminho = tmp_path / f"{nome}.parquet"
        caminho.write_bytes(b"dados")
        cheias[nome] = caminho
    monkeypatch.setattr(config, "TABELAS", cheias)
    corpo = cliente.get("/v1/saude").json()
    assert corpo["pronto_para_prever"] is True
    assert all(t["bytes"] == 5 for t in corpo["tabelas"].values())


def test_falta_uma_tabela_e_o_servico_nao_fica_pronto(cliente, tmp_path, monkeypatch):
    tabelas = {}
    for i, nome in enumerate(config.TABELAS):
        caminho = tmp_path / f"{nome}.parquet"
        if i > 0:
            caminho.write_bytes(b"dados")
        tabelas[nome] = caminho
    monkeypatch.setattr(config, "TABELAS", tabelas)
    assert cliente.get("/v1/saude").json()["pronto_para_prever"] is False


def test_pagina_inicial_abre(cliente):
    resposta = cliente.get("/")
    assert resposta.status_code == 200
    assert "/v1/saude" in resposta.text


def test_fonte_invalida_derruba_a_configuracao(monkeypatch):
    monkeypatch.setenv("FONTE", "qualquer")
    with pytest.raises(ValueError, match="FONTE"):
        importlib.reload(config)
    monkeypatch.delenv("FONTE")
    importlib.reload(config)


def test_relogio_inicial_e_lido_em_utc(monkeypatch):
    monkeypatch.setenv("RELOGIO_INICIAL", "2026-01-03T11:10:00-03:00")
    importlib.reload(config)
    assert config.RELOGIO_INICIAL.isoformat() == "2026-01-03T14:10:00+00:00"
    monkeypatch.delenv("RELOGIO_INICIAL")
    importlib.reload(config)


def test_relogio_inicial_invalido_derruba_a_configuracao(monkeypatch):
    monkeypatch.setenv("RELOGIO_INICIAL", "ontem")
    with pytest.raises(ValueError, match="RELOGIO_INICIAL"):
        importlib.reload(config)
    monkeypatch.delenv("RELOGIO_INICIAL")
    importlib.reload(config)
