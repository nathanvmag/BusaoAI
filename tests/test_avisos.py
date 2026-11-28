"""Aviso aprovado chega a quem acompanha a linha (item 5): publicação, entrega e registro."""
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from agente.registro import Registro
from api import agente_passageiro, whatsapp
from api.app import app
from api.assinaturas import Assinaturas
from api.avisos import Avisos, mensagem, obter_avisos
from api.servico import obter_registro

from .test_agente import EM, um_evento, uma_triagem

TEXTO = "Linha 100 com intervalo acima do normal."


@pytest.fixture
def estado(tmp_path, monkeypatch):
    """Registro, assinaturas e avisos no mesmo arquivo, como no serviço. WhatsApp e conversas falsos."""
    caminho = tmp_path / "estado" / "busao.sqlite"
    reg, assin = Registro(caminho), Assinaturas(caminho)
    avisos = Avisos(caminho, assinaturas=assin)
    enviados, anotados = [], []
    monkeypatch.setattr(whatsapp, "enviar_texto", lambda para, texto: enviados.append((para, texto)) or True)
    monkeypatch.setattr(agente_passageiro, "anotar_aviso", lambda cid, texto: anotados.append((cid, texto)))
    return NS(reg=reg, assin=assin, avisos=avisos, enviados=enviados, anotados=anotados)


def decidida(estado, decisao="aceitou", recomendacao="avisar", texto=None, ident="ev-1", linha="100"):
    estado.reg.gravar_triagem(um_evento(ident, linha=linha), EM, uma_triagem(recomendacao))
    return estado.reg.decidir(ident, decisao, "Ana (time)", texto)


# ---------------------------------------------------------------- publicar

def test_aceitar_aviso_publica_para_quem_acompanha(estado):
    estado.assin.adicionar("web:abc", "100")
    estado.assin.adicionar("wa:5521999990000", "100", "P1")
    estado.assin.adicionar("web:outra-linha", "200")
    aviso = estado.avisos.publicar(decidida(estado))
    assert aviso["texto"] == TEXTO and aviso["mensagem"] == mensagem("100", TEXTO)
    assert aviso["destinatarios"] == [{"usuario": "web:abc", "canal": "conversa"},
                                      {"usuario": "wa:5521999990000", "canal": "conversa"},
                                      {"usuario": "wa:5521999990000", "canal": "whatsapp"}]


def test_ajustar_publica_o_texto_do_operador(estado):
    estado.assin.adicionar("web:abc", "100")
    aviso = estado.avisos.publicar(decidida(estado, "ajustou", texto="Linha 100: próximo ônibus em 12 min."))
    assert aviso["texto"] == "Linha 100: próximo ônibus em 12 min."


@pytest.mark.parametrize("decisao, recomendacao", [("rejeitou", "avisar"), ("aceitou", "nao_avisar")])
def test_sem_texto_para_o_publico_nao_ha_aviso(estado, decisao, recomendacao):
    estado.assin.adicionar("web:abc", "100")
    assert estado.avisos.publicar(decidida(estado, decisao, recomendacao)) is None


def test_rejeitar_com_texto_nao_publica(estado):
    """Rejeitar guarda o texto do operador no registro, mas não manda nada a ninguém."""
    estado.assin.adicionar("web:abc", "100")
    assert estado.avisos.publicar(decidida(estado, "rejeitou", texto="Linha 100 com desvio.")) is None


def test_linha_sem_assinantes_grava_aviso_sem_destinatarios(estado):
    aviso = estado.avisos.publicar(decidida(estado))
    assert aviso["destinatarios"] == [] and estado.avisos.entregas("ev-1") == []


def test_mesma_decisao_nao_publica_duas_vezes(estado):
    estado.assin.adicionar("web:abc", "100")
    triagem = decidida(estado)
    assert estado.avisos.publicar(triagem) is not None
    assert estado.avisos.publicar(triagem) is None


# ---------------------------------------------------------------- entregar

def test_entrega_e_registro_por_canal(estado):
    estado.assin.adicionar("web:abc", "100")
    estado.assin.adicionar("wa:5521999990000", "100")
    aviso = estado.avisos.publicar(decidida(estado))
    assert {e["situacao"] for e in estado.avisos.entregas("ev-1")} == {"pendente"}
    for d in aviso["destinatarios"]:
        estado.avisos.entregar(aviso, d)
    assert estado.anotados == [("web:abc", aviso["mensagem"]), ("wa:5521999990000", aviso["mensagem"])]
    assert estado.enviados == [("5521999990000", aviso["mensagem"])]
    assert [(e["usuario"], e["canal"], e["situacao"]) for e in estado.avisos.entregas("ev-1")] == [
        ("wa:5521999990000", "conversa", "entregue"), ("wa:5521999990000", "whatsapp", "entregue"),
        ("web:abc", "conversa", "entregue")]


def test_falha_no_whatsapp_fica_registrada_e_nao_para_as_outras(estado, monkeypatch):
    estado.assin.adicionar("wa:5521999990000", "100")
    estado.assin.adicionar("web:abc", "100")
    monkeypatch.setattr(whatsapp, "enviar_texto", lambda para, texto: False)
    aviso = estado.avisos.publicar(decidida(estado))
    for d in aviso["destinatarios"]:
        estado.avisos.entregar(aviso, d)
    situacao = {(e["usuario"], e["canal"]): e["situacao"] for e in estado.avisos.entregas("ev-1")}
    assert situacao[("wa:5521999990000", "whatsapp")] == "falhou"
    assert situacao[("web:abc", "conversa")] == "entregue"


def test_erro_inesperado_na_entrega_vira_falhou(estado, monkeypatch):
    estado.assin.adicionar("web:abc", "100")
    monkeypatch.setattr(agente_passageiro, "anotar_aviso", lambda cid, texto: 1 / 0)
    aviso = estado.avisos.publicar(decidida(estado))
    estado.avisos.entregar(aviso, aviso["destinatarios"][0])
    assert estado.avisos.entregas("ev-1")[0]["situacao"] == "falhou"


def test_avisos_de_uma_pessoa_mais_recente_primeiro(estado):
    estado.assin.adicionar("web:abc", "100")
    for i, ident in enumerate(["ev-1", "ev-2"]):
        estado.reg.gravar_triagem(um_evento(ident), EM, uma_triagem())
        estado.avisos.publicar(estado.reg.decidir(ident, "aceitou", "Ana"), agora=1000.0 + i)
    assert [a["id_evento"] for a in estado.avisos.avisos_de("web:abc")] == ["ev-2", "ev-1"]
    assert estado.avisos.avisos_de("web:ninguem") == []


# --------------------------------------------------------- aviso dentro da conversa

class ClienteFalso:
    def __init__(self):
        self.pedidos = []
        self.beta = NS(messages=NS(create=self._criar))

    def _criar(self, **kwargs):
        self.pedidos.append(list(kwargs["messages"]))
        return NS(stop_reason="end_turn", content=[NS(type="text", text="ok")])


def test_aviso_aparece_na_conversa_e_o_modelo_fica_sabendo(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    agente_passageiro._conversas.clear()
    falso = ClienteFalso()
    monkeypatch.setattr(agente_passageiro, "_cliente", falso)

    agente_passageiro.anotar_aviso("web:abc", "⚠️ Aviso da linha *371*\nIntervalo acima do normal.")
    [conversa] = agente_passageiro.conversas()
    assert conversa["mensagens"][-1]["aviso"] is True and conversa["mensagens"][-1]["de"] == "busao"

    agente_passageiro.responder("web:abc", "o que houve com o 371?")
    primeira = falso.pedidos[0][0]["content"]
    assert primeira.startswith("[aviso que você mandou antes: ⚠️ Aviso da linha *371*")
    assert primeira.endswith("o que houve com o 371?")
    agente_passageiro.responder("web:abc", "obrigado")
    assert falso.pedidos[1][-1]["content"] == "obrigado"       # o aviso vai uma vez só


# ----------------------------------------------------------------------- pela API

@pytest.fixture
def api(estado):
    app.dependency_overrides[obter_registro] = lambda: estado.reg
    app.dependency_overrides[obter_avisos] = lambda: estado.avisos
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_operador_aprova_e_o_aviso_chega(api, estado):
    estado.assin.adicionar("web:abc", "100")
    estado.assin.adicionar("wa:5521999990000", "100")
    estado.reg.gravar_triagem(um_evento(), EM, uma_triagem())

    r = api.post("/v1/triagens/ev-1/decisao", json={"decisao": "aceitou", "operador": "Ana (time)"})
    assert r.status_code == 200 and r.json()["aviso"] == {"texto": TEXTO, "pessoas": 2}
    assert r.json()["decisao"]["decisao_humana"] == "aceitou"
    assert ("web:abc", mensagem("100", TEXTO)) in estado.anotados
    assert estado.enviados == [("5521999990000", mensagem("100", TEXTO))]

    avisos = api.get("/v1/avisos", params={"usuario": "web:abc"}).json()["avisos"]
    assert [(a["id_evento"], a["servico"], a["texto"]) for a in avisos] == [("ev-1", "100", TEXTO)]
    assert set(avisos[0]) == {"id_evento", "servico", "texto", "publicado_em"}

    entregas = api.get("/v1/avisos/ev-1/entregas").json()["entregas"]
    assert {e["usuario"] for e in entregas} == {"web:abc", "wa:…0000"}      # telefone mascarado
    assert {e["situacao"] for e in entregas} == {"entregue"}


def test_rejeitar_pela_api_nao_manda_nada(api, estado):
    estado.assin.adicionar("wa:5521999990000", "100")
    estado.reg.gravar_triagem(um_evento(), EM, uma_triagem())
    r = api.post("/v1/triagens/ev-1/decisao", json={"decisao": "rejeitou", "operador": "Ana"})
    assert r.status_code == 200 and r.json()["aviso"] is None
    assert estado.enviados == [] and estado.anotados == []


def test_avisos_de_whatsapp_nao_saem_pela_api(api):
    assert api.get("/v1/avisos", params={"usuario": "wa:5521999990000"}).status_code == 404
