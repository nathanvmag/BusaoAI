"""Relógio simulado que anda e atualizações automáticas das linhas acompanhadas num ponto."""
import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from api import agente_passageiro as agente
from api import assinaturas as mod_assinaturas
from api import atualizacoes, ferramentas
from api.app import app
from api.assinaturas import Assinaturas
from nucleo.tempo import epoch

from .test_dia_do_replay import INICIO_10, JANELAS

FIM_10 = epoch("2026-01-10T14:11:00Z")
REAL = 1_000_000.0                     # relógio de verdade, controlado pelo teste


@pytest.fixture
def mundo(monkeypatch):
    """Dias do replay falsos, assinaturas em memória, previsão falsa e nenhum laço em segundo plano."""
    monkeypatch.setattr(agente, "obter_servico", lambda: NS(janelas=lambda: JANELAS))
    monkeypatch.setattr(atualizacoes, "garantir_rodando", lambda: None)
    agente._conversas.clear()
    a = Assinaturas(":memory:")
    monkeypatch.setattr(mod_assinaturas, "obter_assinaturas", lambda: a)
    monkeypatch.setattr(mod_assinaturas, "_linhas_conhecidas", lambda: {"371", "629"})
    monkeypatch.setattr(ferramentas, "_pontos", lambda: {
        "P1": {"stop_id": "P1", "nome": "Escola Marechal Trompowsky", "lat": 0, "lon": 0, "linhas": ["371"]}})
    consultas = []

    def proximos(stop_id, linha=None):
        em = ferramentas.agora()
        consultas.append((stop_id, linha, em))
        return {"ponto": "Escola Marechal Trompowsky", "chegadas": [
            {"horario": ferramentas.hora_local(em + 360), "chega_em_min": 6.0},
            {"horario": ferramentas.hora_local(em + 360), "chega_em_min": 6.1},     # mesmo horário: aparece uma vez
            {"horario": ferramentas.hora_local(em + 720), "chega_em_min": 12.0}]}
    monkeypatch.setattr(ferramentas, "proximos_onibus", proximos)
    return NS(assinaturas=a, consultas=consultas)


def conversa_no_dia(cid="web:a", dia="2026-01-10"):
    c = agente._conversa(cid)
    d = agente._dia(dia)
    c.dia, c.em, c.fim = dia, d["em"], d["fim"]
    return c


def acompanhar(cid, linhas, stop_id=None):
    entrada = {"acao": "adicionar", "linhas": linhas, **({"stop_id": stop_id} if stop_id else {})}
    texto, erro = agente._executar_assinaturas(cid, entrada)
    assert not erro
    return json.loads(texto)


def textos(cid):
    return [m["texto"] for m in agente._conversa(cid).transcricao if m.get("atualizacao")]


# ------------------------------------------------------------------------ relógio

def test_relogio_parado_ate_acompanhar_com_ponto(mundo):
    c = conversa_no_dia()
    assert agente.instante(c, REAL + 999) == INICIO_10
    saida = acompanhar("web:a", ["629"])                     # sem ponto: não anda
    assert c.relogio is None and "Sem ponto" in saida["atualizacoes"]
    saida = acompanhar("web:a", ["371"], "P1")               # com ponto: anda
    assert c.relogio is not None and saida["atualizacoes"].startswith("Começaram")


def test_relogio_anda_na_velocidade_e_troca_sem_pular(mundo):
    c = conversa_no_dia()
    agente.iniciar_relogio("web:a", agora_real=REAL)
    assert agente.instante(c, REAL + 30) == INICIO_10 + 30
    agente.mudar_velocidade("web:a", 10, agora_real=REAL + 30)
    assert agente.instante(c, REAL + 30) == INICIO_10 + 30
    assert agente.instante(c, REAL + 42) == INICIO_10 + 30 + 120
    assert agente.instante(c, REAL + 99999) == FIM_10        # não passa do fim do GPS


def test_velocidade_escolhida_antes_vale_quando_o_relogio_comeca(mundo):
    c = conversa_no_dia()
    agente.mudar_velocidade("web:a", 5)
    agente.iniciar_relogio("web:a", agora_real=REAL)
    assert agente.instante(c, REAL + 10) == INICIO_10 + 50


def test_velocidade_invalida(mundo):
    with pytest.raises(ValueError):
        agente.mudar_velocidade("web:a", 3)


def test_whatsapp_nao_tem_relogio_andando(mundo):
    acompanhar("wa:5521", ["371"], "P1")
    assert agente._conversa("wa:5521").relogio is None


def test_deixar_de_acompanhar_tudo_congela_o_relogio(mundo):
    c = conversa_no_dia()
    acompanhar("web:a", ["371"], "P1")
    agente._executar_assinaturas("web:a", {"acao": "remover", "linhas": ["371"]})
    assert c.relogio is None


# ------------------------------------------------------------------ atualizações

def test_atualizacao_logo_ao_comecar_e_a_cada_2_minutos_simulados(mundo):
    conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    mundo.assinaturas.adicionar("web:a", "629")              # sem ponto: sem atualização
    agente.iniciar_relogio("web:a", agora_real=REAL)
    agente.mudar_velocidade("web:a", 10, agora_real=REAL)

    assert atualizacoes.passo(REAL) == 1                     # logo ao começar
    assert atualizacoes.passo(REAL + 6) == 0                 # 1 min simulado: ainda não
    assert atualizacoes.passo(REAL + 12) == 1                # 2 min simulados
    assert [em for _, _, em in mundo.consultas] == [INICIO_10, INICIO_10 + 120]
    assert textos("web:a") == [
        "🕐 10:05 · *371* no ponto Escola Marechal Trompowsky: *10:11* (em 6 min), depois 10:17",
        "🕐 10:07 · *371* no ponto Escola Marechal Trompowsky: *10:13* (em 6 min), depois 10:19"]


def test_atualizacao_nao_vai_ao_modelo(mundo):
    conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    atualizacoes.passo(REAL)
    assert agente._conversa("web:a").avisos == []


def test_fim_do_replay_para_o_relogio_e_avisa(mundo):
    c = conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    atualizacoes.passo(REAL + 99999)
    assert c.relogio is None and agente.instante(c) == FIM_10
    assert textos("web:a")[-1].startswith("🏁 11:11 · Acabou o GPS deste sábado")


def test_consulta_no_inicio_do_minuto_simulado(mundo):
    """Com o relógio a 10x, o laço roda em instantes quebrados; a previsão sai sempre do início do minuto."""
    conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    agente.mudar_velocidade("web:a", 10, agora_real=REAL)
    atualizacoes.passo(REAL + 0.07)                          # 0,7 s simulados depois de 10:05
    assert [em for _, _, em in mundo.consultas] == [INICIO_10]


def test_espera_o_agente_terminar_de_responder(mundo):
    c = conversa_no_dia()
    mundo.assinaturas.adicionar("web:a", "371", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    with c.trava:                                            # como durante uma resposta do agente
        assert atualizacoes.passo(REAL) == 0
    assert atualizacoes.passo(REAL) == 1


# ------------------------------------------------------- sábado com poucas linhas

@pytest.fixture
def dia_parcial(mundo, monkeypatch):
    """O 10/01 passa a ter só a linha 629, como o 21/11 real só tem as linhas dos exemplos."""
    monkeypatch.setattr(agente, "_linhas_por_dia", lambda: {"2026-01-10": ["629"]})
    return mundo


def test_dias_trazem_as_linhas_do_dia_parcial(dia_parcial):
    assert {d["dia"]: d["linhas"] for d in agente.dias_do_replay()} == {"2026-01-03": None, "2026-01-10": ["629"]}


def test_linha_que_o_dia_nao_tem_nao_liga_o_relogio_e_explica(dia_parcial):
    c = conversa_no_dia()
    saida = acompanhar("web:a", ["371"], "P1")
    assert c.relogio is None
    assert "não tem GPS da linha 371" in saida["atualizacoes"] and "629" in saida["atualizacoes"]


def test_atualizacao_pula_a_linha_que_o_dia_nao_tem(dia_parcial):
    conversa_no_dia()
    dia_parcial.assinaturas.adicionar("web:a", "371", "P1")
    dia_parcial.assinaturas.adicionar("web:a", "629", "P1")
    agente.iniciar_relogio("web:a", agora_real=REAL)
    assert atualizacoes.passo(REAL) == 1 and [l for _, l, _ in dia_parcial.consultas] == ["629"]


def test_agente_sabe_as_linhas_do_dia(dia_parcial, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    sistemas = []

    def criar(**kw):
        sistemas.append(kw["system"])
        return NS(stop_reason="end_turn", content=[NS(type="text", text="ok")])
    monkeypatch.setattr(agente, "_cliente", NS(beta=NS(messages=NS(create=criar))))
    agente.responder("web:a", "quando passa o 371?", dia="2026-01-10")
    agente.responder("web:b", "quando passa o 371?", dia="2026-01-03")
    assert "só há GPS das linhas 629" in sistemas[0]
    assert "só há GPS das linhas" not in sistemas[1]


def test_sem_onibus_a_caminho(mundo, monkeypatch):
    monkeypatch.setattr(ferramentas, "proximos_onibus", lambda stop_id, linha=None: {"ponto": "X", "chegadas": []})
    assert atualizacoes.texto_da_previsao("371", "P1", INICIO_10) == "🕐 10:05 · *371* no ponto X: nenhum ônibus a caminho agora."


def test_agente_responde_no_horario_do_relogio_andando(mundo, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    vistos = []

    def criar(**kw):
        vistos.append(ferramentas.agora())
        return NS(stop_reason="end_turn", content=[NS(type="text", text="ok")])
    monkeypatch.setattr(agente, "_cliente", NS(beta=NS(messages=NS(create=criar))))
    conversa_no_dia()
    agente.iniciar_relogio("web:a", agora_real=REAL)
    monkeypatch.setattr(agente.time, "time", lambda: REAL + 75)
    agente.responder("web:a", "quando passa?")
    assert vistos == [INICIO_10 + 60]                        # 10:06:15 consulta como 10:06:00


def test_rota_de_velocidade_e_relogio_na_lista(mundo, monkeypatch):
    monkeypatch.setattr("api.whatsapp._acesso_local", lambda request: True)
    c = conversa_no_dia("web:abcd")
    agente.anotar_atualizacao("web:abcd", "teste")
    cliente = TestClient(app)
    assert cliente.post("/v1/agente/relogio", json={"sessao": "abcd", "velocidade": 5}).status_code == 200
    assert c.velocidade == 5
    assert cliente.post("/v1/agente/relogio", json={"sessao": "abcd", "velocidade": 7}).status_code == 422
    [conv] = cliente.get("/v1/agente/conversas").json()["conversas"]
    assert conv["relogio"] == {"agora": INICIO_10, "hora": "10:05", "velocidade": 5, "andando": False,
                               "fim": "11:11", "acabou": False}


# ------------------------------------------------------------------------ WhatsApp: um relógio por conversa

def _responder_sem_modelo(monkeypatch):
    monkeypatch.setattr(agente, "_responder", lambda cid, mensagem: agente.Resposta("ok"))


def test_cada_conversa_do_whatsapp_tem_o_seu_relogio(mundo, monkeypatch):
    _responder_sem_modelo(monkeypatch)
    agente.responder("wa:5521111110000", "oi")
    agente.responder("wa:5521222220000", "oi")
    a, b = agente._conversa("wa:5521111110000"), agente._conversa("wa:5521222220000")
    assert a.dia == b.dia == agente.dia_do_whatsapp() and a.relogio is None and b.relogio is None
    inicio = agente.instante(a)
    saida = acompanhar("wa:5521111110000", ["371"], "P1")     # só quem acompanha num ponto vê o relógio andar
    assert a.relogio is not None and b.relogio is None
    assert "mapa ao vivo" in saida["atualizacoes"] and "topo da tela" not in saida["atualizacoes"]
    real = a.relogio["inicio_real"]
    assert agente.instante(a, real + 300) == inicio + 300
    assert agente.instante(b, real + 300) == inicio


def test_whatsapp_nao_troca_o_dia_no_meio_da_conversa(mundo, monkeypatch):
    _responder_sem_modelo(monkeypatch)
    agente.responder("wa:5521111110000", "oi")
    c = agente._conversa("wa:5521111110000")
    c.mensagens = [{"role": "user", "content": "oi"}]
    acompanhar("wa:5521111110000", ["371"], "P1")
    relogio = c.relogio
    agente.responder("wa:5521111110000", "e agora?")
    assert c.relogio is relogio and c.mensagens                # o relógio segue andando e a conversa não recomeça


def test_whatsapp_nao_recebe_mensagem_automatica(mundo, monkeypatch):
    _responder_sem_modelo(monkeypatch)
    agente.responder("wa:5521111110000", "oi")
    acompanhar("wa:5521111110000", ["371"], "P1")
    c = agente._conversa("wa:5521111110000")
    atualizacoes.passo(c.relogio["inicio_real"] + 600)
    assert textos("wa:5521111110000") == []
    assert c.relogio is not None                               # o relógio continua, para o mapa seguir


def test_whatsapp_retoma_o_relogio_de_quem_ja_acompanhava_num_ponto(mundo, monkeypatch):
    _responder_sem_modelo(monkeypatch)
    mundo.assinaturas.adicionar("wa:5521333330000", "371", "P1")   # assinatura de antes de o servidor reiniciar
    agente.responder("wa:5521333330000", "oi")
    assert agente._conversa("wa:5521333330000").relogio is not None


def test_chat_sem_dia_continua_no_relogio_do_servico(mundo, monkeypatch):
    _responder_sem_modelo(monkeypatch)
    agente.responder("web:semdia", "oi")
    assert agente._conversa("web:semdia").dia is None
