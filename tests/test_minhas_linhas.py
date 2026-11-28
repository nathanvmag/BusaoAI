"""Página "Minhas linhas": desenho das linhas no mapa, busca de linhas e as linhas acompanhadas (as assinaturas reais)."""
import pytest
from fastapi.testclient import TestClient

from api import agente_passageiro, config, minhas_linhas
from api.app import app
from api.assinaturas import Assinaturas
from api.avisos import Avisos

from .conftest import precisa

pytestmark = precisa(config.TABELAS["tracado_pontos"], config.TABELAS["tracado_vertices"])


@pytest.fixture
def cliente(monkeypatch):
    assinaturas = Assinaturas(":memory:")
    acompanhadas = minhas_linhas.Acompanhadas(":memory:", assinaturas)
    avisos = Avisos(":memory:", assinaturas)
    monkeypatch.setattr(minhas_linhas, "obter_acompanhadas", lambda: acompanhadas)
    monkeypatch.setattr(minhas_linhas, "obter_avisos", lambda: avisos)
    cliente = TestClient(app)
    cliente.acompanhadas, cliente.assinaturas, cliente.avisos = acompanhadas, assinaturas, avisos
    return cliente


def test_mapa_traz_desenho_e_pontos_com_coordenadas(cliente):
    r = cliente.get("/v1/linhas/371/mapa")
    assert r.status_code == 200
    tracados = r.json()["tracados"]
    assert len(tracados) >= 1
    for t in tracados:
        assert t["destino"]
        assert len(t["desenho"]) > 10
        assert all(-23.2 < lat < -22.6 and -43.9 < lon < -43.0 for lat, lon in t["desenho"])
        assert t["pontos"] and {"stop_id", "stop_name", "lat", "lon"} <= set(t["pontos"][0])


def test_desenho_simplificado_termina_no_ultimo_vertice(cliente):
    t = cliente.get("/v1/linhas/371/mapa").json()["tracados"][0]
    pares = list(zip(t["desenho"], t["desenho"][1:]))
    assert all(a != b for a, b in pares)


def test_mapas_pedidos_ao_mesmo_tempo_nao_falham(cliente):
    # A página pede o mapa de todas as linhas de uma vez; as consultas não podem disputar a mesma conexão.
    from concurrent.futures import ThreadPoolExecutor
    minhas_linhas._mapa_da_linha.cache_clear()
    with ThreadPoolExecutor(max_workers=6) as pool:
        codigos = list(pool.map(lambda s: cliente.get(f"/v1/linhas/{s}/mapa").status_code, ["371", "629", "006", "007", "010", "371"]))
    assert codigos == [200] * 6


def test_mapa_de_linha_inexistente_da_404(cliente):
    assert cliente.get("/v1/linhas/nao-existe/mapa").status_code == 404


def test_busca_pelo_numero_traz_a_linha_primeiro(cliente):
    linhas = cliente.get("/v1/linhas/busca", params={"q": "371"}).json()["linhas"]
    assert linhas[0]["servico"] == "371"
    assert linhas[0]["sentidos"]


def test_busca_por_lugar_sem_acento_traz_linhas_que_passam_la(cliente):
    resposta = cliente.get("/v1/linhas/busca", params={"q": "praca seca"}).json()
    servicos = [l["servico"] for l in resposta["linhas"]]
    assert "371" in servicos
    assert all(l["passa_por"] for l in resposta["linhas"])


def test_busca_vazia_traz_todas_as_linhas(cliente):
    resposta = cliente.get("/v1/linhas/busca", params={"limite": 600}).json()
    assert resposta["total"] == len(resposta["linhas"]) > 400


def test_busca_sem_resultado(cliente):
    assert cliente.get("/v1/linhas/busca", params={"q": "zzzz"}).json()["total"] == 0


def test_demo_comeca_com_duas_linhas(cliente):
    r = cliente.get("/v1/minhas-linhas/demo").json()
    assert r["linhas"] == ["371", "629"]
    assert r["hora_local"] and r["em"]


def test_adiciona_lista_e_remove(cliente):
    assert cliente.put("/v1/minhas-linhas/abc123/006").json()["linhas"] == ["006"]
    assert cliente.put("/v1/minhas-linhas/abc123/006").json()["linhas"] == ["006"]
    assert cliente.get("/v1/minhas-linhas/abc123").json()["linhas"] == ["006"]
    assert cliente.delete("/v1/minhas-linhas/abc123/006").json()["linhas"] == []


def test_nao_aceita_linha_inexistente(cliente):
    assert cliente.put("/v1/minhas-linhas/demo/nao-existe").status_code == 404
    assert cliente.get("/v1/minhas-linhas/demo").json()["linhas"] == ["371", "629"]


def test_token_invalido_da_404(cliente):
    assert cliente.get("/v1/minhas-linhas/a%20b").status_code == 404
    assert cliente.get("/minhas-linhas/a%20b").status_code == 404


def test_pagina_e_servida(cliente):
    r = cliente.get("/minhas-linhas/demo")
    assert r.status_code == 200
    assert "Minhas linhas" in r.text


# ------------------------------------------------------------------ integração com as assinaturas, o chat e o operador

def test_link_do_agente_abre_as_linhas_da_conversa(cliente):
    cliente.assinaturas.adicionar("wa:5521999990000", "371")
    link = minhas_linhas.link_da_linha("wa:5521999990000", "371")
    assert link.startswith(config.URL_PUBLICA + "/minhas-linhas/") and link.endswith("?linha=371")
    token = link.split("/minhas-linhas/")[1].split("?")[0]
    assert "5521999990000" not in link                      # o telefone nunca vai no link
    assert minhas_linhas.link_da_linha("wa:5521999990000", "629").split("/")[-1].startswith(token)
    r = cliente.get(f"/v1/minhas-linhas/{token}").json()
    assert r["linhas"] == ["371"] and r["canal"] == "wa"


def test_acompanhar_na_pagina_vale_para_o_whatsapp(cliente):
    token = cliente.acompanhadas.token_de("wa:5521999990000")
    cliente.put(f"/v1/minhas-linhas/{token}/629")
    assert [a["servico"] for a in cliente.assinaturas.listar("wa:5521999990000")] == ["629"]
    assert cliente.assinaturas.assinantes("629") == [{"usuario": "wa:5521999990000", "stop_id": None}]
    cliente.delete(f"/v1/minhas-linhas/{token}/629")
    assert cliente.assinaturas.listar("wa:5521999990000") == []


def test_pagina_mostra_o_aviso_que_o_operador_aprovou(cliente):
    token = cliente.acompanhadas.token_de("web:abc")
    cliente.put(f"/v1/minhas-linhas/{token}/371")
    assert cliente.get(f"/v1/minhas-linhas/{token}").json()["avisos"] == []
    cliente.avisos.publicar({"id_evento": "ev1", "servico": "371",
                             "decisao": {"decisao_humana": "aceitou", "texto_final": "Intervalo maior na 371.", "operador": "ana"}})
    cliente.avisos.publicar({"id_evento": "ev2", "servico": "006",
                             "decisao": {"decisao_humana": "aceitou", "texto_final": "Outra linha.", "operador": "ana"}})
    avisos = cliente.get(f"/v1/minhas-linhas/{token}").json()["avisos"]
    assert avisos == [{"id_evento": "ev1", "servico": "371", "texto": "Intervalo maior na 371."}]


def test_pagina_segue_o_relogio_simulado_da_conversa(cliente, monkeypatch):
    token = cliente.acompanhadas.token_de("web:relogio")
    do_servico = cliente.get(f"/v1/minhas-linhas/{token}").json()
    assert do_servico["relogio"]["da_conversa"] is False
    c = agente_passageiro._Conversa()
    c.dia, c.em, c.fim = "2026-11-21", 1795270230.0, 1795280000.0
    monkeypatch.setitem(agente_passageiro._conversas, "web:relogio", c)
    r = cliente.get(f"/v1/minhas-linhas/{token}").json()
    assert r["relogio"] == {"da_conversa": True, "andando": False, "velocidade": 1}
    assert r["em"] == "2026-11-21T14:10:00Z"                 # no começo do minuto, como o agente consulta


def test_operador_ve_quantas_pessoas_acompanham_a_linha(cliente):
    cliente.assinaturas.adicionar("wa:5521999990000", "371")
    cliente.assinaturas.adicionar("web:abc", "371")
    cliente.put("/v1/minhas-linhas/qualquer1/371")
    r = cliente.get("/v1/linhas/371/assinantes").json()
    assert r == {"servico": "371", "total": 3, "por_canal": {"whatsapp": 1, "chat": 1, "pagina": 1}}
    assert "5521999990000" not in str(r)


def test_logo_e_servido(cliente):
    r = cliente.get("/logo.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_viagem_planejada_na_conversa_chega_a_pagina(cliente):
    from api import ferramentas
    pontos = ferramentas._pontos()
    dois = [s for s, p in pontos.items() if "371" in p["linhas"]][:2]
    agente_passageiro._guardar_viagem("wa:5521999990000", [
        {"stop_id": dois[0], "papel": "embarque", "linha": "371"}, {"stop_id": dois[1], "papel": "desembarque"}])
    token = cliente.acompanhadas.token_de("wa:5521999990000")
    r = cliente.get(f"/v1/minhas-linhas/{token}").json()
    viagem = r["viagens"]["371"]
    assert viagem["embarque"]["stop_id"] == dois[0] and viagem["desembarque"]["stop_id"] == dois[1]
    assert viagem["embarque"]["nome"] == pontos[dois[0]]["nome"] and -23.2 < viagem["embarque"]["lat"] < -22.6
    assert r["tarifa"] == config.TARIFA_ONIBUS > 0
    assert cliente.get("/v1/minhas-linhas/outro123").json()["viagens"] == {}      # a viagem é só de quem planejou


def test_pinos_sem_embarque_com_linha_nao_viram_viagem(cliente):
    agente_passageiro._guardar_viagem("wa:5521999990000", [{"stop_id": "x", "papel": "ponto"}])
    assert cliente.acompanhadas.viagens_de("wa:5521999990000") == {}
