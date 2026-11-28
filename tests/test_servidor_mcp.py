"""Servidor MCP em /mcp: as mesmas ferramentas do WhatsApp, para a IA de quem conectar."""
import pytest
from fastapi.testclient import TestClient

from api import ferramentas, servidor_mcp
from api.app import app

CABECALHOS = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}


@pytest.fixture
def cliente():
    with TestClient(app) as c:
        yield c


def _rpc(cliente, metodo, params=None, id_=1):
    corpo = {"jsonrpc": "2.0", "id": id_, "method": metodo}
    if params is not None:
        corpo["params"] = params
    r = cliente.post("/mcp", headers=CABECALHOS, json=corpo)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_inicializa_com_instrucoes(cliente):
    r = _rpc(cliente, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "teste", "version": "0"}})
    assert r["serverInfo"]["name"] == "busao-ai"
    assert "tools" in r["capabilities"]
    assert "buscar_pontos" in r["instructions"]


def test_lista_as_mesmas_ferramentas_do_whatsapp(cliente):
    r = _rpc(cliente, "tools/list")
    nomes = [t["name"] for t in r["tools"]]
    assert nomes == [d["name"] for d in ferramentas.DEFINICOES]
    # Só as consultas: os botões e o áudio do WhatsApp ficam de fora.
    assert "pedir_localizacao" not in nomes and "responder_em_audio" not in nomes
    for t in r["tools"]:
        assert t["inputSchema"]["type"] == "object"
        assert t["annotations"]["readOnlyHint"] is True


def test_chamada_devolve_texto_e_estrutura(cliente):
    r = _rpc(cliente, "tools/call", {"name": "buscar_pontos", "arguments": {"texto": "central", "limite": 3}})
    assert not r.get("isError")
    assert len(r["structuredContent"]["pontos"]) == 3
    assert '"pontos"' in r["content"][0]["text"]


def test_erro_da_ferramenta_volta_como_resultado(cliente):
    r = _rpc(cliente, "tools/call", {"name": "proximos_onibus", "arguments": {"stop_id": "nao-existe"}})
    assert r["isError"] is True
    assert "nao-existe" in r["content"][0]["text"]


def test_ferramenta_inexistente_e_argumento_errado():
    assert servidor_mcp.executar("responder_em_audio", {"fala": "oi"}).is_error
    assert servidor_mcp.executar("onibus_da_linha", {"numero": "371"}).is_error


def test_app_sobe_de_novo_com_um_gerente_novo():
    for _ in range(2):
        with TestClient(app) as c:
            assert c.get("/v1/saude").status_code == 200


# O Claude recusou o conector com um 405 na verificação: nada fora do POST pode dar 405.

def test_pre_voo_head_e_delete_nao_dao_405(cliente):
    assert cliente.options("/mcp").status_code == 204
    assert cliente.head("/mcp").status_code == 200
    assert cliente.delete("/mcp").status_code == 204
    assert cliente.options("/mcp").headers["access-control-allow-origin"] == "*"


def test_get_no_protocolo_novo_descreve_o_servidor(cliente):
    for cabecalhos in ({"MCP-Protocol-Version": "2026-07-28", "Accept": "application/json, text/event-stream"},
                       {"Accept": "text/html"}):
        r = cliente.get("/mcp", headers=cabecalhos)
        assert r.status_code == 200
        assert r.json()["autenticacao"] == "nenhuma"
        assert "buscar_pontos" in r.json()["ferramentas"]


def test_post_leva_cors(cliente):
    r = cliente.post("/mcp", headers=CABECALHOS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"


def test_nome_e_logo_do_servidor(cliente):
    r = _rpc(cliente, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                     "clientInfo": {"name": "teste", "version": "0"}})
    assert r["serverInfo"]["title"] == "Busão AÍ"
    assert r["serverInfo"]["icons"][0]["src"].endswith("/icone.png")
    for caminho in ("/icone.png", "/favicon.ico"):
        imagem = cliente.get(caminho)
        assert imagem.status_code == 200
        assert imagem.headers["content-type"] == "image/png"
        assert imagem.content[:8] == b"\x89PNG\r\n\x1a\n"
