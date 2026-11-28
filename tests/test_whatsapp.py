import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from api import app as app_module
from api import whatsapp

ROTA = whatsapp.ROTA

EVENTO_TEXTO = {
    "object": "whatsapp_business_account",
    "entry": [{
        "id": "WABA",
        "changes": [{
            "field": "messages",
            "value": {
                "messaging_product": "whatsapp",
                "metadata": {"phone_number_id": "123"},
                "contacts": [{"wa_id": "5521999990000", "profile": {"name": "Ana"}}],
                "messages": [{"from": "5521999990000", "id": "wamid.1", "type": "text",
                              "text": {"body": "quando passa o 474?"}}],
            },
        }],
    }],
}

EVENTO_STATUS = {
    "entry": [{"changes": [{"field": "messages", "value": {"statuses": [{"status": "delivered"}]}}]}],
}


@pytest.fixture
def cliente(monkeypatch):
    for nome in ("WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET", "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"):
        monkeypatch.delenv(nome, raising=False)
    return TestClient(app_module.app)


@pytest.fixture
def envios(monkeypatch):
    feitos = []
    monkeypatch.setattr(whatsapp, "enviar_texto", lambda para, texto: feitos.append((para, texto)))
    return feitos


def _assinar(corpo: bytes, segredo: str) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_verificacao_devolve_o_challenge_com_o_token_certo(cliente, monkeypatch):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "segredo-nosso")
    r = cliente.get(ROTA, params={"hub.mode": "subscribe", "hub.verify_token": "segredo-nosso",
                                  "hub.challenge": "1158201444"})
    assert r.status_code == 200
    assert r.text == "1158201444"


def test_verificacao_recusa_token_errado(cliente, monkeypatch):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "segredo-nosso")
    r = cliente.get(ROTA, params={"hub.mode": "subscribe", "hub.verify_token": "outro", "hub.challenge": "x"})
    assert r.status_code == 403


def test_verificacao_sem_token_configurado_nao_aceita_nada(cliente):
    r = cliente.get(ROTA, params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "x"})
    assert r.status_code == 503


def test_mensagem_de_texto_gera_resposta_eco(cliente, envios):
    r = cliente.post(ROTA, json=EVENTO_TEXTO)
    assert r.status_code == 200
    assert envios == [("5521999990000", "🚌 Busão recebeu: quando passa o 474?")]


def test_status_de_entrega_nao_gera_resposta(cliente, envios):
    assert cliente.post(ROTA, json=EVENTO_STATUS).status_code == 200
    assert envios == []


def test_com_app_secret_assinatura_errada_e_recusada(cliente, envios, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "abc")
    corpo = json.dumps(EVENTO_TEXTO).encode()
    r = cliente.post(ROTA, content=corpo, headers={"X-Hub-Signature-256": _assinar(corpo, "errado"),
                                                   "Content-Type": "application/json"})
    assert r.status_code == 401
    assert envios == []


def test_com_app_secret_assinatura_certa_e_aceita(cliente, envios, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "abc")
    corpo = json.dumps(EVENTO_TEXTO).encode()
    r = cliente.post(ROTA, content=corpo, headers={"X-Hub-Signature-256": _assinar(corpo, "abc"),
                                                   "Content-Type": "application/json"})
    assert r.status_code == 200
    assert len(envios) == 1


def test_localizacao_vira_texto_legivel():
    evento = json.loads(json.dumps(EVENTO_TEXTO))
    evento["entry"][0]["changes"][0]["value"]["messages"][0] = {
        "from": "5521999990000", "id": "wamid.2", "type": "location",
        "location": {"latitude": -22.9, "longitude": -43.2},
    }
    [msg] = whatsapp.mensagens_recebidas(evento)
    assert msg["texto"] == "[localização -22.9,-43.2]"
    assert msg["nome"] == "Ana"
