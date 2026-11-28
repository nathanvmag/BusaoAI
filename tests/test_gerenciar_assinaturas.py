"""Ferramenta gerenciar_assinaturas: o que o agente do passageiro faz quando pedem para acompanhar uma linha."""
import json
from types import SimpleNamespace as NS

import pytest

from api import agente_passageiro as agente
from api import assinaturas as mod
from api import config, ferramentas
from api.assinaturas import Assinaturas, gerenciar
from api.servico import NaoEncontrado

PONTOS = {
    "P1": {"stop_id": "P1", "nome": "Escola Marechal Trompowsky", "lat": 0.0, "lon": 0.0, "linhas": ["371", "629"]},
    "P2": {"stop_id": "P2", "nome": "Praça Saens Peña", "lat": 0.0, "lon": 0.0, "linhas": ["629"]},
}


@pytest.fixture
def banco(monkeypatch):
    """Roteiro falso (linhas 006, 371 e 629) e assinaturas em memória."""
    a = Assinaturas(":memory:")
    monkeypatch.setattr(mod, "obter_assinaturas", lambda: a)
    monkeypatch.setattr(mod, "_linhas_conhecidas", lambda: {"006", "371", "629"})
    monkeypatch.setattr(ferramentas, "_pontos", lambda: PONTOS)
    return a


def test_adicionar_sem_ponto(banco):
    r = gerenciar("web:abc", "adicionar", ["371"])
    assert r == {"adicionadas": ["371"], "acompanhando": [{"linha": "371"}]}


def test_adicionar_com_ponto_devolve_o_nome_do_ponto(banco):
    r = gerenciar("web:abc", "adicionar", ["371"], stop_id="P1")
    assert r["acompanhando"] == [{"linha": "371", "ponto": "Escola Marechal Trompowsky", "stop_id": "P1"}]


def test_adicionar_varias_e_linha_como_texto_solto(banco):
    gerenciar("web:abc", "adicionar", "371")
    r = gerenciar("web:abc", "adicionar", ["371", "629"])
    assert r["adicionadas"] == ["629"] and r["ja_acompanhava"] == ["371"]
    assert [i["linha"] for i in r["acompanhando"]] == ["371", "629"]


def test_linha_sem_zeros_acha_a_do_roteiro(banco):
    assert gerenciar("web:abc", "adicionar", ["6"])["adicionadas"] == ["006"]


def test_linha_que_nao_existe_nao_e_gravada(banco):
    r = gerenciar("web:abc", "adicionar", ["999", "371"])
    assert r["linhas_que_nao_existem"] == ["999"] and r["adicionadas"] == ["371"]
    assert banco.listar("web:abc") == [{"servico": "371", "stop_id": None}]


def test_linha_que_nao_passa_no_ponto_nao_e_gravada(banco):
    r = gerenciar("web:abc", "adicionar", ["371", "629"], stop_id="P2")
    assert r["nao_passam_no_ponto"] == {"ponto": "Praça Saens Peña", "linhas": ["371"]}
    assert banco.listar("web:abc") == [{"servico": "629", "stop_id": "P2"}]


def test_ponto_que_nao_existe_e_erro(banco):
    with pytest.raises(NaoEncontrado):
        gerenciar("web:abc", "adicionar", ["371"], stop_id="XYZ")


def test_listar_e_remover(banco):
    gerenciar("web:abc", "adicionar", ["371", "629"])
    assert [i["linha"] for i in gerenciar("web:abc", "listar")["acompanhando"]] == ["371", "629"]
    r = gerenciar("web:abc", "remover", ["371", "474"])
    assert r == {"removidas": ["371"], "nao_acompanhava": ["474"], "acompanhando": [{"linha": "629"}]}


def test_lista_vazia(banco):
    assert gerenciar("web:abc", "listar") == {"acompanhando": []}


@pytest.mark.parametrize("acao, linhas", [("adicionar", []), ("remover", None), ("apagar_tudo", ["371"])])
def test_pedidos_incompletos_ou_invalidos(banco, acao, linhas):
    with pytest.raises(ValueError):
        gerenciar("web:abc", acao, linhas)


# ----------------------------------------------------------------- no laço do agente

class ClienteFalso:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.pedidos = []
        self.beta = NS(messages=NS(create=self._criar))

    def _criar(self, **kwargs):
        self.pedidos.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.respostas.pop(0)


def _pede(entrada):
    return NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name="gerenciar_assinaturas", input=entrada)])


def _fim(texto):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=texto)])


@pytest.fixture
def ligado(monkeypatch, banco):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    agente._conversas.clear()
    return banco


def _resultado(falso):
    return falso.pedidos[1]["messages"][-1]["content"][0]


def test_agente_grava_em_nome_de_quem_conversa(ligado, monkeypatch):
    falso = ClienteFalso([_pede({"acao": "adicionar", "linhas": ["371"]}), _fim("Pronto, você acompanha o *371*.")])
    monkeypatch.setattr(agente, "_cliente", falso)

    texto = agente.responder("web:abc", "acompanha o 371 pra mim").texto
    assert texto.startswith("Pronto, você acompanha o *371*.\n🗺️ Veja o *371* no mapa ao vivo: https://")
    assert texto.endswith("?linha=371")
    assert ligado.listar("web:abc") == [{"servico": "371", "stop_id": None}]
    assert ligado.listar("wa:5521999990000") == []
    assert json.loads(_resultado(falso)["content"])["adicionadas"] == ["371"]


def test_whatsapp_e_web_sao_pessoas_diferentes(ligado, monkeypatch):
    falso = ClienteFalso([_pede({"acao": "adicionar", "linhas": ["629"]}), _fim("ok")])
    monkeypatch.setattr(agente, "_cliente", falso)
    agente.responder("wa:5521999990000", "acompanha o 629")
    assert ligado.assinantes("629") == [{"usuario": "wa:5521999990000", "stop_id": None}]


def test_modelo_nao_escolhe_o_usuario(ligado, monkeypatch):
    falso = ClienteFalso([_pede({"acao": "adicionar", "linhas": ["371"], "usuario": "wa:outra-pessoa"}),
                          _fim("Não consegui.")])
    monkeypatch.setattr(agente, "_cliente", falso)
    agente.responder("web:abc", "acompanha o 371")
    assert _resultado(falso)["is_error"] is True
    assert ligado.assinantes("371") == []


def test_erro_da_ferramenta_volta_para_o_modelo(ligado, monkeypatch):
    falso = ClienteFalso([_pede({"acao": "adicionar", "linhas": []}), _fim("Qual linha?")])
    monkeypatch.setattr(agente, "_cliente", falso)
    agente.responder("web:abc", "acompanha")
    r = _resultado(falso)
    assert r["is_error"] is True and "qual linha" in r["content"]


def test_ferramenta_e_prompt_anunciam_o_acompanhamento(ligado, monkeypatch):
    falso = ClienteFalso([_fim("oi")])
    monkeypatch.setattr(agente, "_cliente", falso)
    agente.responder("web:abc", "oi")
    pedido = falso.pedidos[0]
    assert "gerenciar_assinaturas" in [f["name"] for f in pedido["tools"]]
    assert "acompanhar linhas com avisos" not in pedido["system"]
    assert "gerenciar_assinaturas" in pedido["system"]


# ------------------------------------------------------------------ nos dados reais

@pytest.mark.skipif(not all(c.is_file() for c in config.TABELAS.values()), reason="tabelas do modelo ausentes")
def test_dados_reais_371_existe_e_xyz_nao(monkeypatch):
    a = Assinaturas(":memory:")
    r = gerenciar("web:abc", "adicionar", ["371", "XYZ-nao-existe"], assinaturas=a)
    assert r["adicionadas"] == ["371"] and r["linhas_que_nao_existem"] == ["XYZ-nao-existe"]
