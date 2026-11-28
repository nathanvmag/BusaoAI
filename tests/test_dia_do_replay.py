"""Escolha do sábado do replay por conversa, no simulador."""
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from api import agente_passageiro as agente
from api import config, ferramentas
from api.app import app
from nucleo.tempo import epoch

JANELAS = [
    {"dia": "2026-01-03", "primeiro_registro": "2026-01-03T12:50:01Z", "ultimo_registro": "2026-01-03T14:10:05Z",
     "registros": 10, "veiculos": 4082},
    {"dia": "2026-01-10", "primeiro_registro": "2026-01-10T12:50:01Z", "ultimo_registro": "2026-01-10T14:11:00Z",
     "registros": 10, "veiculos": 4095},
]


class ClienteFalso:
    """Guarda o "agora" que as ferramentas viram e o prompt de cada chamada."""

    def __init__(self):
        self.vistos, self.pedidos = [], []
        self.beta = NS(messages=NS(create=self._criar))

    def _criar(self, **kwargs):
        self.vistos.append(ferramentas.agora())
        self.pedidos.append({"system": kwargs["system"], "messages": list(kwargs["messages"])})
        return NS(stop_reason="end_turn", content=[NS(type="text", text="ok")])


@pytest.fixture
def falso(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    monkeypatch.setattr(agente, "obter_servico", lambda: NS(janelas=lambda: JANELAS))
    agente._conversas.clear()
    f = ClienteFalso()
    monkeypatch.setattr(agente, "_cliente", f)
    return f


INICIO_10 = epoch("2026-01-10T13:05:00Z")      # 15 min depois do primeiro GPS, no início do minuto
INICIO_03 = epoch("2026-01-03T13:05:00Z")


def test_dias_do_replay_comecam_15_min_depois_do_primeiro_gps(falso):
    dias = agente.dias_do_replay()
    assert [(d["dia"], d["semana"], d["data"], d["de"], d["comeca"], d["ate"]) for d in dias] == [
        ("2026-01-03", "sábado", "03/01/2026", "09:50", "10:05", "11:10"),
        ("2026-01-10", "sábado", "10/01/2026", "09:50", "10:05", "11:11")]
    assert dias[1]["em"] == INICIO_10 and dias[1]["fim"] == epoch("2026-01-10T14:11:00Z")


def test_conversa_usa_o_dia_escolhido(falso):
    agente.responder("web:a", "oi", dia="2026-01-10")
    assert falso.vistos == [INICIO_10]
    assert "10/01/2026" in falso.pedidos[0]["system"] and "10:05" in falso.pedidos[0]["system"]
    agente.responder("web:a", "e agora?")                   # sem dia: continua no escolhido
    assert falso.vistos[-1] == INICIO_10


def test_cada_conversa_tem_o_seu_dia_e_o_relogio_volta_ao_normal(falso):
    agente.responder("web:a", "oi", dia="2026-01-10")
    agente.responder("web:b", "oi", dia="2026-01-03")
    agente.responder("wa:5521", "oi")                       # WhatsApp: ganha o seu relógio, no primeiro sábado inteiro
    agente.responder("web:c", "oi")                         # chat sem dia escolhido: relógio do serviço
    padrao = config.RELOGIO_INICIAL.timestamp() if config.RELOGIO_INICIAL else None
    assert falso.vistos[:3] == [INICIO_10, INICIO_03, INICIO_03]
    if padrao is not None:
        assert falso.vistos[3] == padrao
    assert ferramentas.INSTANTE_DA_CONVERSA.get() is None
    assert {c["id"]: c["dia"] for c in agente.conversas()} == {"web:a": "2026-01-10", "web:b": "2026-01-03",
                                                              "wa:5521": "2026-01-03", "web:c": None}


def test_trocar_de_dia_recomeca_a_conversa(falso):
    agente.responder("web:a", "oi", dia="2026-01-03")
    agente.responder("web:a", "tudo bem?", dia="2026-01-03")
    assert len(falso.pedidos[-1]["messages"]) == 3
    agente.responder("web:a", "e no outro sábado?", dia="2026-01-10")
    assert len(falso.pedidos[-1]["messages"]) == 1


def test_dia_que_o_replay_nao_tem(falso):
    with pytest.raises(ValueError):
        agente.responder("web:a", "oi", dia="2026-02-07")


def test_rotas(falso):
    cliente = TestClient(app)
    assert [d["dia"] for d in cliente.get("/v1/replay/dias").json()["dias"]] == ["2026-01-03", "2026-01-10"]
    r = cliente.post("/v1/agente/conversa", json={"sessao": "abcd", "mensagem": "oi", "dia": "2026-01-10"})
    assert r.status_code == 200 and falso.vistos == [INICIO_10]
    assert cliente.post("/v1/agente/conversa", json={"sessao": "abcd", "mensagem": "oi", "dia": "2026-02-07"}).status_code == 422
    assert cliente.post("/v1/agente/conversa", json={"sessao": "abcd", "mensagem": "oi", "dia": "ontem"}).status_code == 422
