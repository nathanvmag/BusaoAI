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
    for nome in ("WHATSAPP_VERIFY_TOKEN", "META_APP_SECRET", "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                 "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(nome, raising=False)
    whatsapp._vistas.clear()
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
    assert envios == [("5521999990000", "🚌 Busão AÍ recebeu: quando passa o 474?")]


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


def test_evento_repetido_pela_meta_responde_uma_vez_so(cliente, envios):
    cliente.post(ROTA, json=EVENTO_TEXTO)
    cliente.post(ROTA, json=EVENTO_TEXTO)
    assert len(envios) == 1


def test_com_chave_a_resposta_vem_do_agente(cliente, envios, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    perguntas = []
    monkeypatch.setattr(whatsapp.agente_passageiro, "responder",
                        lambda conversa, texto: perguntas.append((conversa, texto))
                        or whatsapp.agente_passageiro.Resposta("Passa em *5 min*."))
    cliente.post(ROTA, json=EVENTO_TEXTO)
    assert perguntas == [("wa:5521999990000", "quando passa o 474?")]
    assert envios == [("5521999990000", "Passa em *5 min*.")]


def test_quando_o_agente_pede_localizacao_vai_o_botao(cliente, envios, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    botoes = []
    monkeypatch.setattr(whatsapp, "enviar_pedido_localizacao", lambda para, texto: botoes.append((para, texto)))
    monkeypatch.setattr(whatsapp.agente_passageiro, "responder",
                        lambda conversa, texto: whatsapp.agente_passageiro.Resposta("Onde você está?", True))
    cliente.post(ROTA, json=EVENTO_TEXTO)
    assert botoes == [("5521999990000", "Onde você está?")] and envios == []


def test_botao_de_localizacao_recusado_vira_texto(monkeypatch):
    enviados = []
    monkeypatch.setattr(whatsapp, "_enviar", lambda para, conteudo: enviados.append(conteudo["type"]) or conteudo["type"] == "text")
    assert whatsapp.enviar_pedido_localizacao("55", "Onde você está?") is True
    assert enviados == ["interactive", "text"]


def test_conversa_web_sem_chave_avisa_que_esta_desligado(cliente):
    r = cliente.post("/v1/agente/conversa", json={"sessao": "abcd", "mensagem": "oi"})
    assert r.status_code == 503


DE_FORA = {"X-Forwarded-For": "1.2.3.4"}       # atrás do nginx, todo pedido chega assim


@pytest.fixture
def com_conversas(monkeypatch):
    conversas = [
        {"id": "wa:5521999997593", "mensagens": [{"de": "pessoa", "texto": "[localização -22.9,-43.2]", "em": 3.0}]},
        {"id": "web:aaaa1111", "mensagens": [{"de": "pessoa", "texto": "oi", "em": 2.0}]},
        {"id": "web:bbbb2222", "mensagens": [{"de": "pessoa", "texto": "segredo de outra pessoa", "em": 1.0}]},
    ]
    monkeypatch.setattr(whatsapp.agente_passageiro, "conversas", lambda: conversas)
    monkeypatch.delenv("CHAT_MOSTRAR_WHATSAPP", raising=False)


def test_tela_de_conversa_e_publica(cliente):
    assert cliente.get("/chat").status_code == 200
    assert cliente.get("/chat", headers=DE_FORA).status_code == 200


def test_na_propria_maquina_aparecem_todas_as_conversas(cliente, com_conversas):
    ids = [c["id"] for c in cliente.get("/v1/agente/conversas").json()["conversas"]]
    assert ids == ["wa:5521999997593", "web:aaaa1111", "web:bbbb2222"]


def test_de_fora_sem_dizer_qual_conversa_nao_vem_nenhuma(cliente, com_conversas):
    assert cliente.get("/v1/agente/conversas", headers=DE_FORA).json() == {"conversas": []}


def test_de_fora_so_vem_a_propria_conversa_do_simulador(cliente, com_conversas):
    corpo = cliente.get("/v1/agente/conversas", params={"id": "web:aaaa1111"}, headers=DE_FORA).json()
    assert [c["id"] for c in corpo["conversas"]] == ["web:aaaa1111"]
    assert "segredo" not in json.dumps(corpo) and "localização" not in json.dumps(corpo, ensure_ascii=False)


def test_de_fora_nao_da_para_pedir_uma_conversa_do_whatsapp(cliente, com_conversas):
    corpo = cliente.get("/v1/agente/conversas", params={"id": "wa:5521999997593"}, headers=DE_FORA).json()
    assert corpo == {"conversas": []}


def test_servidor_pode_liberar_tudo_de_proposito(cliente, com_conversas, monkeypatch):
    monkeypatch.setenv("CHAT_MOSTRAR_WHATSAPP", "1")
    ids = [c["id"] for c in cliente.get("/v1/agente/conversas", headers=DE_FORA).json()["conversas"]]
    assert len(ids) == 3
    # Mesmo liberado, o telefone sai mascarado.
    assert "5521999997593" not in cliente.get("/v1/agente/conversas", headers=DE_FORA).text


def test_conversa_pela_web_tem_teto_por_hora(cliente, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-mentira")
    monkeypatch.setenv("AGENTE_WEB_RESPOSTAS_POR_HORA", "2")
    monkeypatch.setattr(whatsapp.agente_passageiro, "responder", lambda cid, msg: whatsapp.agente_passageiro.Resposta("ok"))
    whatsapp._respostas_web.clear()
    pedido = {"sessao": "abcd1234", "mensagem": "oi"}
    assert [cliente.post("/v1/agente/conversa", json=pedido).status_code for _ in range(3)] == [200, 200, 429]
    whatsapp._respostas_web.clear()


def test_tela_de_conversa_mostra_o_horario_simulado_do_replay(cliente):
    pagina = cliente.get("/chat", headers=DE_FORA).text
    assert 'id="replay"' in pagina and "/v1/saude" in pagina and "horário simulado" in pagina
    assert "Só nesta máquina" not in pagina


EVENTO_AUDIO = json.loads(json.dumps(EVENTO_TEXTO))
EVENTO_AUDIO["entry"][0]["changes"][0]["value"]["messages"][0] = {
    "from": "5521999990000", "id": "wamid.audio", "type": "audio",
    "audio": {"id": "midia-123", "mime_type": "audio/ogg; codecs=opus", "voice": True},
}


def test_audio_que_chega_vai_para_a_transcricao(cliente, monkeypatch):
    audios = []
    monkeypatch.setattr(whatsapp, "responder_audio", lambda para, midia: audios.append((para, midia)))
    cliente.post(ROTA, json=EVENTO_AUDIO)
    assert audios == [("5521999990000", "midia-123")]


def test_audio_transcrito_segue_como_mensagem_marcada(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    seguiu = []
    monkeypatch.setattr(whatsapp, "baixar_midia", lambda midia: b"ogg")
    monkeypatch.setattr(whatsapp.voz, "transcrever", lambda audio: "quando passa o 371 no Maracanã")
    monkeypatch.setattr(whatsapp, "responder_e_enviar", lambda para, texto: seguiu.append(texto))
    whatsapp.responder_audio("55", "midia-123")
    assert seguiu == ["[áudio] quando passa o 371 no Maracanã"]


def test_audio_que_nao_transcreve_pede_de_novo(envios, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    monkeypatch.setattr(whatsapp, "baixar_midia", lambda midia: b"ogg")

    def falha(audio):
        raise whatsapp.voz.ErroDeVoz("ruído")
    monkeypatch.setattr(whatsapp.voz, "transcrever", falha)
    whatsapp.responder_audio("55", "midia-123")
    assert len(envios) == 1 and "áudio" in envios[0][1]


def test_resposta_com_audio_manda_a_nota_de_voz_antes_do_texto(cliente, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    ordem = []
    monkeypatch.setattr(whatsapp, "enviar_audio", lambda para, ogg: ordem.append(("audio", ogg)))
    monkeypatch.setattr(whatsapp, "enviar_texto", lambda para, texto: ordem.append(("texto", texto)))
    monkeypatch.setattr(whatsapp.agente_passageiro, "responder",
                        lambda conversa, texto: whatsapp.agente_passageiro.Resposta("*371* às 11:20", fala="onze e vinte",
                                                                                   audio=b"OggS"))
    cliente.post(ROTA, json=EVENTO_TEXTO)
    assert ordem == [("audio", b"OggS"), ("texto", "*371* às 11:20")]


def test_nota_de_voz_recusada_vai_como_arquivo_de_audio(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "t")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1")
    monkeypatch.setattr(whatsapp, "_subir_midia", lambda conteudo, tipo, nome: "midia-9")
    tentativas = []
    monkeypatch.setattr(whatsapp, "_enviar", lambda para, c: tentativas.append(c["audio"]) or "voice" not in c["audio"])
    assert whatsapp.enviar_audio("55", b"OggS") is True
    assert tentativas == [{"id": "midia-9", "voice": True}, {"id": "midia-9"}]


def test_audio_do_agente_toca_pelo_id(cliente, monkeypatch):
    monkeypatch.setitem(whatsapp.agente_passageiro._audios, "abc", b"OggS")
    r = cliente.get("/v1/agente/audios/abc", headers=DE_FORA)
    assert r.status_code == 200 and r.content == b"OggS" and r.headers["content-type"] == "audio/ogg"
    assert cliente.get("/v1/agente/audios/outro").status_code == 404


def test_pinos_vao_depois_do_texto(cliente, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    ordem = []
    monkeypatch.setattr(whatsapp, "enviar_texto", lambda para, texto: ordem.append(("texto", texto)))
    monkeypatch.setattr(whatsapp, "_enviar", lambda para, c: ordem.append((c["type"], c.get("location"))) or True)
    pino = {"nome": "Pegar o 100 aqui: Paula Freitas", "lat": -22.97, "lon": -43.18, "endereco": "Ponto de ônibus · linhas 100"}
    monkeypatch.setattr(whatsapp.agente_passageiro, "responder",
                        lambda conversa, texto: whatsapp.agente_passageiro.Resposta("Pega o *100*.", pinos=[pino]))
    cliente.post(ROTA, json=EVENTO_TEXTO)
    assert ordem == [("texto", "Pega o *100*."),
                     ("location", {"latitude": -22.97, "longitude": -43.18, "name": pino["nome"], "address": pino["endereco"]})]
