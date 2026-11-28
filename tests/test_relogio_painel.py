"""O painel do operador segue o relógio da conversa usada por último."""
from fastapi.testclient import TestClient

from api import agente_passageiro as agente
from api.app import app

from .test_relogio_e_atualizacoes import REAL, conversa_no_dia, mundo  # noqa: F401  (mundo é fixture)


def test_sem_conversa_com_sabado(mundo):
    agente.anotar_atualizacao("wa:5521", "oi")                # conversa sem dia escolhido não conta
    agente._conversa("wa:5521").dia = None
    assert agente.relogio_mais_recente() is None
    assert TestClient(app).get("/v1/relogio/conversa").json() == {"relogio": None}


def test_segue_a_conversa_usada_por_ultimo(mundo):
    a, b = conversa_no_dia("web:a", "2026-01-03"), conversa_no_dia("web:b", "2026-01-10")
    a.ultima, b.ultima = 100.0, 200.0
    r = agente.relogio_mais_recente()
    assert (r["dia"], r["hora"], r["canal"], r["andando"], r["velocidade"]) == ("2026-01-10", "10:05", "simulador",
                                                                              False, 1)
    assert r["em"] == "2026-01-10T13:05:00Z"
    a.ultima = 300.0
    assert agente.relogio_mais_recente()["dia"] == "2026-01-03"


def test_relogio_andando_vem_no_inicio_do_minuto(mundo, monkeypatch):
    c = conversa_no_dia("wa:5521999990000")
    c.ultima = 100.0
    agente.iniciar_relogio("wa:5521999990000", agora_real=REAL)
    agente.mudar_velocidade("wa:5521999990000", 10, agora_real=REAL)
    monkeypatch.setattr(agente.time, "time", lambda: REAL + 13.5)     # 135 s simulados: 10:07:15
    r = agente.relogio_mais_recente()
    assert (r["hora"], r["em"], r["andando"], r["velocidade"], r["canal"]) == (
        "10:07", "2026-01-10T13:07:00Z", True, 10, "WhatsApp")


def test_rota_nao_expoe_a_conversa(mundo):
    c = conversa_no_dia("wa:5521999990000")
    c.ultima = 100.0
    agente.anotar_atualizacao("wa:5521999990000", "🕐 10:05 · mensagem privada")
    corpo = TestClient(app).get("/v1/relogio/conversa").text
    assert "5521999990000" not in corpo and "mensagem privada" not in corpo
    assert set(TestClient(app).get("/v1/relogio/conversa").json()["relogio"]) == {
        "dia", "hora", "em", "andando", "velocidade", "acabou", "canal"}


# ------------------------------------------------ horário simulado nas mensagens

def test_atualizacao_leva_o_horario_simulado_da_previsao(mundo):
    from api import atualizacoes
    conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    agente.mudar_velocidade("web:a", 10, agora_real=REAL)
    atualizacoes.passo(REAL + 12)                             # 10:07
    [m] = [m for m in agente._conversa("web:a").transcricao if m.get("atualizacao")]
    assert m["hora_sim"] == "10:07" and m["texto"].startswith("🕐 10:07")


def test_conversa_e_aviso_levam_o_horario_simulado(mundo, monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    monkeypatch.setattr(agente, "_cliente", NS(beta=NS(messages=NS(
        create=lambda **kw: NS(stop_reason="end_turn", content=[NS(type="text", text="ok")])))))
    agente.responder("web:a", "oi", dia="2026-01-10")
    agente.anotar_aviso("web:a", "⚠️ aviso")
    assert [m["hora_sim"] for m in agente._conversa("web:a").transcricao] == ["10:05", "10:05", "10:05"]


def test_sem_sabado_nao_ha_horario_simulado(mundo):
    agente.anotar_aviso("wa:5521", "⚠️ aviso")
    assert agente._conversa("wa:5521").transcricao[0]["hora_sim"] is None


def test_chat_cai_na_hora_real_sem_horario_simulado(mundo):
    """horaMsg chamando a si mesma travava a página ao desenhar a mensagem que está sendo enviada."""
    pagina = TestClient(app).get("/chat").text
    assert "function horaMsg(m) { return m.hora_sim || hora(m.em); }" in pagina


def test_painel_tem_a_caixa_de_seguir(mundo):
    pagina = TestClient(app).get("/operador").text
    assert 'id="seguir"' in pagina and "/v1/relogio/conversa" in pagina
