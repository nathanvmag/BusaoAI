"""Agente do passageiro: o laço de ferramentas com um cliente falso e as ferramentas nos dados reais."""
from types import SimpleNamespace as NS

import pytest

from api import agente_passageiro as agente
from api import config, ferramentas

tem_dados = all(c.is_file() for c in config.TABELAS.values())
precisa_dados = pytest.mark.skipif(not tem_dados, reason="tabelas do modelo ausentes")


class ClienteFalso:
    """Devolve as respostas roteirizadas, uma por chamada, e guarda o que recebeu."""

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.pedidos = []
        self.beta = NS(messages=NS(create=self._criar))

    def _criar(self, **kwargs):
        self.pedidos.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.respostas.pop(0)


def _texto(t):
    return NS(type="text", text=t)


def _ferramenta(id_, nome, entrada):
    return NS(type="tool_use", id=id_, name=nome, input=entrada)


@pytest.fixture
def ligado(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    agente._conversas.clear()


def test_laco_executa_a_ferramenta_e_devolve_o_texto_final(ligado, monkeypatch):
    monkeypatch.setitem(ferramentas.FUNCOES, "onibus_da_linha", lambda linha: {"linha": linha, "total_em_circulacao": 26})
    falso = ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "onibus_da_linha", {"linha": "371"})]),
        NS(stop_reason="end_turn", content=[_texto("A *371* tem 26 ônibus rodando.")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)

    resposta = agente.responder("wa:1", "quantos 371 tem rodando?")
    # A resposta termina com o link do mapa da linha, montado pelo código e na página da própria pessoa.
    texto, link = resposta.texto.split("\n🗺️ Veja o *371* no mapa ao vivo: ")
    assert texto == "A *371* tem 26 ônibus rodando."
    assert link.startswith("https://") and link.endswith("?linha=371") and "/minhas-linhas/" in link
    assert not resposta.pedir_localizacao and resposta.fala is None and resposta.pinos is None
    segundo = falso.pedidos[1]["messages"]
    resultado = segundo[-1]["content"][0]
    assert resultado["tool_use_id"] == "t1" and '"total_em_circulacao": 26' in resultado["content"]
    assert resultado["is_error"] is False
    assert falso.pedidos[0]["model"] == "claude-sonnet-5-5"


def test_erro_da_ferramenta_volta_para_o_modelo_como_erro(ligado, monkeypatch):
    falso = ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "ferramenta_que_nao_existe", {})]),
        NS(stop_reason="end_turn", content=[_texto("Não achei.")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)
    assert agente.responder("wa:2", "?").texto == "Não achei."
    assert falso.pedidos[1]["messages"][-1]["content"][0]["is_error"] is True


def test_historico_continua_na_mensagem_seguinte(ligado, monkeypatch):
    falso = ClienteFalso([
        NS(stop_reason="end_turn", content=[_texto("Oi! Sou o Busão AÍ.")]),
        NS(stop_reason="end_turn", content=[_texto("Qual ponto?")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)
    agente.responder("wa:3", "oi")
    agente.responder("wa:3", "quando passa o 474?")
    assert [m["role"] for m in falso.pedidos[1]["messages"]] == ["user", "assistant", "user"]


def test_teto_por_hora(ligado, monkeypatch):
    monkeypatch.setenv("AGENTE_RESPOSTAS_POR_HORA", "1")
    monkeypatch.setattr(agente, "_cliente", ClienteFalso([NS(stop_reason="end_turn", content=[_texto("ok")])]))
    assert agente.responder("wa:4", "a").texto == "ok"
    assert "limite" in agente.responder("wa:4", "b").texto


def test_sem_chave_nao_chama_a_api(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert "desligado" in agente.responder("wa:5", "oi").texto


def test_pedir_localizacao_marca_a_resposta_para_levar_o_botao(ligado, monkeypatch):
    falso = ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "pedir_localizacao", {})]),
        NS(stop_reason="end_turn", content=[_texto("Em que parte de Copacabana você está?")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)
    r = agente.responder("wa:6", "quando passa ônibus em Copacabana?")
    assert r == agente.Resposta("Em que parte de Copacabana você está?", pedir_localizacao=True)
    assert falso.pedidos[1]["messages"][-1]["content"][0]["is_error"] is False
    assert any(t["name"] == "pedir_localizacao" for t in falso.pedidos[0]["tools"])


@precisa_dados
def test_busca_por_nome_ignora_acento_e_caixa():
    pontos = ferramentas.buscar_pontos(texto="CENTRAL do brasil")["pontos"]
    assert pontos and pontos[0]["nome"] == "Central do Brasil"


@precisa_dados
def test_busca_por_coordenada_ordena_pela_distancia():
    pontos = ferramentas.buscar_pontos(lat=-22.9711, lon=-43.1823, limite=5)["pontos"]
    distancias = [p["distancia_m"] for p in pontos]
    assert distancias == sorted(distancias) and distancias[0] < 300


@precisa_dados
def test_linhas_entre_acha_a_linha_que_passa_nos_dois_pontos():
    pontos = ferramentas.obter_servico().tracado(ferramentas.obter_servico().roteiro.por_servico["371"][0])["pontos"]
    origem, destino = pontos[2]["stop_id"], pontos[10]["stop_id"]
    shape_id = ferramentas.obter_servico().roteiro.por_servico["371"][0]
    destino_do_tracado = ferramentas.obter_servico().roteiro.tracados[shape_id].destino
    ida = ferramentas.linhas_entre([origem], [destino])["opcoes"]
    assert any(o["linha"] == "371" and o["destino"] == destino_do_tracado and o["viagem_min"] > 0 for o in ida)
    # No sentido contrário, este traçado não serve: o destino vem antes da origem.
    volta = ferramentas.linhas_entre([destino], [origem])["opcoes"]
    assert not any(o["linha"] == "371" and o["destino"] == destino_do_tracado for o in volta)


@precisa_dados
def test_linhas_entre_considera_os_pontos_ao_redor_do_destino():
    # "Central do Brasil" por nome é um ponto só; a linha 100 para num ponto vizinho.
    copacabana = [p["stop_id"] for p in ferramentas.buscar_pontos(lat=-22.9711, lon=-43.1823, limite=5)["pontos"]]
    central = [p["stop_id"] for p in ferramentas.buscar_pontos(texto="Central do Brasil")["pontos"]]
    opcoes = ferramentas.linhas_entre(copacabana, central)["opcoes"]
    assert any(o["linha"] == "100" for o in opcoes)
    assert all(o["caminhada_m"] <= 2 * ferramentas.RAIO_CAMINHADA_M for o in opcoes)


def test_transcricao_guarda_o_que_a_pessoa_viu(ligado, monkeypatch):
    monkeypatch.setattr(agente, "_cliente", ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "pedir_localizacao", {})]),
        NS(stop_reason="end_turn", content=[_texto("De onde você sai?")]),
    ]))
    agente.responder("wa:7", "como vou pra Central?")
    [conversa] = [c for c in agente.conversas() if c["id"] == "wa:7"]
    assert [(m["de"], m["texto"]) for m in conversa["mensagens"]] == [
        ("pessoa", "como vou pra Central?"), ("busao", "De onde você sai?")]
    assert conversa["mensagens"][1]["botao_localizacao"] is True


def test_pedido_de_audio_gera_a_nota_de_voz_e_guarda_para_a_tela(ligado, monkeypatch):
    falas = []
    monkeypatch.setattr(agente.voz, "sintetizar", lambda fala: falas.append(fala) or b"OggS")
    monkeypatch.setattr(agente, "_cliente", ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "responder_em_audio", {"fala": "Passa às onze e vinte."})]),
        NS(stop_reason="end_turn", content=[_texto("*371* às *11:20*")]),
    ]))
    r = agente.responder("wa:8", "me responde em áudio: quando passa o 371?")
    assert (r.texto, r.fala, r.audio) == ("*371* às *11:20*", "Passa às onze e vinte.", b"OggS")
    assert falas == ["Passa às onze e vinte."]
    [conversa] = [c for c in agente.conversas() if c["id"] == "wa:8"]
    assert agente.audio(conversa["mensagens"][-1]["audio_id"]) == b"OggS"


def test_sem_pedido_de_audio_nao_gera_voz(ligado, monkeypatch):
    monkeypatch.setattr(agente.voz, "sintetizar", lambda fala: pytest.fail("não devia falar"))
    monkeypatch.setattr(agente, "_cliente", ClienteFalso([NS(stop_reason="end_turn", content=[_texto("ok")])]))
    assert agente.responder("wa:9", "oi").audio is None


def test_fala_que_falha_deixa_so_o_texto(ligado, monkeypatch):
    def falha(fala):
        raise agente.voz.ErroDeVoz("edge-tts fora")
    monkeypatch.setattr(agente.voz, "sintetizar", falha)
    monkeypatch.setattr(agente, "_cliente", ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "responder_em_audio", {"fala": "Oi."})]),
        NS(stop_reason="end_turn", content=[_texto("Oi!")]),
    ]))
    r = agente.responder("wa:10", "manda áudio")
    assert r.texto == "Oi!" and r.audio is None


def test_texto_para_fala_tira_o_que_nao_se_fala():
    from api import voz
    assert voz.texto_para_fala("🚏 Ponto X\n*371* → Centro: *11:20* · uns 5 min") == "Ponto X. 371 sentido Centro: 11:20, uns 5 min"


def test_mandar_no_mapa_marca_a_rota_e_nao_manda_pino(ligado, monkeypatch):
    monkeypatch.setattr(agente.ferramentas, "_pontos", lambda: {
        "P1": {"stop_id": "P1", "nome": "Paula Freitas", "lat": -22.97, "lon": -43.18, "linhas": ["100", "415"]}})
    falso = ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "mandar_no_mapa",
                                                         {"pontos": [{"stop_id": "P1", "papel": "embarque", "linha": "100"}]})]),
        NS(stop_reason="end_turn", content=[_texto("Pega o *100*.")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)
    r = agente.responder("wa:11", "como vou pra Central?")
    # A rota aparece no nosso mapa, pelo link no fim da resposta; nenhum pino de localização é enviado.
    assert r.pinos is None
    assert "/minhas-linhas/" in r.texto and r.texto.endswith("?linha=100")
    [conversa] = [c for c in agente.conversas() if c["id"] == "wa:11"]
    assert conversa["mensagens"][-1]["pinos"] == []


def test_pino_de_ponto_que_nao_existe_volta_como_erro(ligado, monkeypatch):
    monkeypatch.setattr(agente.ferramentas, "_pontos", lambda: {})
    falso = ClienteFalso([
        NS(stop_reason="tool_use", content=[_ferramenta("t1", "mandar_no_mapa", {"pontos": [{"stop_id": "X", "papel": "ponto"}]})]),
        NS(stop_reason="end_turn", content=[_texto("Não achei esse ponto.")]),
    ])
    monkeypatch.setattr(agente, "_cliente", falso)
    assert agente.responder("wa:12", "onde fica?").pinos is None
    assert falso.pedidos[1]["messages"][-1]["content"][0]["is_error"] is True


@precisa_dados
def test_planejar_viagem_traz_onibus_que_da_tempo_de_pegar_e_hora_de_chegada(monkeypatch):
    from nucleo.tempo import epoch
    monkeypatch.setattr(ferramentas, "agora", lambda: epoch("2026-01-03T14:10:00Z"))   # dentro do replay
    r = ferramentas.planejar_viagem(-22.9672, -43.1866, -22.9035, -43.1910)   # Copacabana -> Central
    com_onibus = [o for o in r["opcoes"] if o["total_min"] is not None]
    assert com_onibus, r
    assert [o["total_min"] for o in com_onibus] == sorted(o["total_min"] for o in com_onibus)
    for o in com_onibus:
        assert o["embarque"]["caminhada_m"] <= ferramentas.CAMINHADA_MAX_M
        # Dá tempo de chegar a pé ao ponto antes do ônibus (com 1 min de folga).
        assert o["proximo_onibus"]["em_min"] >= o["embarque"]["caminhada_min"] - 1.5
        assert o["total_min"] >= o["viagem_min"]


@precisa_dados
def test_planejar_viagem_sem_ponto_perto_avisa():
    r = ferramentas.planejar_viagem(-23.5, -44.5, -22.9035, -43.1910)          # no meio do mar
    assert r["opcoes"] == [] and "ponto" in r["aviso"]


def test_resposta_sem_linha_nao_leva_link_do_mapa(ligado, monkeypatch):
    falso = ClienteFalso([NS(stop_reason="end_turn", content=[_texto("Só ajudo com ônibus do Rio.")])])
    monkeypatch.setattr(agente, "_cliente", falso)
    assert agente.responder("wa:2", "qual a capital da França?").texto == "Só ajudo com ônibus do Rio."


def test_link_do_mapa_e_o_mesmo_para_a_mesma_pessoa_e_nao_tem_o_telefone():
    primeiro = agente._link_do_mapa("wa:5521999990000", "371")
    assert primeiro == agente._link_do_mapa("wa:5521999990000", "371")
    assert "5521999990000" not in primeiro
    assert primeiro.split("?")[0] != agente._link_do_mapa("wa:5521888880000", "371").split("?")[0]
    assert agente._link_do_mapa("wa:5521999990000", None) == ""
