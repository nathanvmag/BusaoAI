"""Agente de triagem com um modelo simulado: nenhum teste chama a API de verdade.

O modelo simulado devolve respostas roteirizadas, no mesmo formato do SDK:
blocos de conteúdo, motivo de parada e contagem de tokens.
"""
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agente import triagem as ag
from agente.ferramentas import DEFINICOES, Ferramentas
from agente.registro import COLUNAS_CSV, JaDecidido, Registro
from api import config
from api.app import app
from api.servico import Servico, obter_cliente_do_modelo, obter_registro, obter_servico
from nucleo.posicoes import gravar_posicoes
from nucleo.tempo import iso

from .conftest import T0, montar_roteiro, registro as gps
from .test_passagens_e_eventos import frota

EM = T0 + 1900
EM_ISO = iso(EM)


# ---------- modelo simulado ----------

def usa(nome, entrada=None, ident="tu_1"):
    return SimpleNamespace(type="tool_use", name=nome, input=entrada or {}, id=ident)


def texto(**campos):
    base = {"recomendacao": "nao_avisar", "confianca_triagem": 0.8, "texto_sugerido": "",
            "justificativa": "Comboio isolado, sem buraco atrás.", "precisa_de_atencao": False}
    base.update(campos)
    return SimpleNamespace(type="text", text=json.dumps(base, ensure_ascii=False))


def resposta(*blocos, parada=None):
    parada = parada or ("tool_use" if any(b.type == "tool_use" for b in blocos) else "end_turn")
    return SimpleNamespace(content=list(blocos), stop_reason=parada, model="modelo-simulado",
                           usage=SimpleNamespace(input_tokens=100, output_tokens=20))


class ModeloSimulado:
    """Imita client.messages.create e client.beta.messages.create."""

    def __init__(self, *roteiro, sempre=None):
        self.roteiro, self.sempre, self.chamadas = list(roteiro), sempre, []
        self.messages = SimpleNamespace(create=lambda **kw: self._criar("normal", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self._criar("beta", kw)))

    def _criar(self, via, parametros):
        self.chamadas.append((via, parametros))
        if self.sempre is not None:
            return self.sempre()
        return self.roteiro.pop(0)


@pytest.fixture(scope="module")
def servico(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("agente")
    montar_roteiro(pasta)
    carros = frota([0, 600, 1200, 1260, 1800])
    carros["TARDE"] = [gps(EM + 30, 500, recebido=EM + 60), gps(EM + 90, 1500, recebido=EM + 120)]
    gravar_posicoes(carros, pasta / "posicoes.parquet")
    return Servico(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet",
                   pasta / "tempos_trecho.parquet", pasta / "posicoes.parquet")


@pytest.fixture
def evento(servico):
    from api.servico import evento_como_dicionario
    return evento_como_dicionario(servico.detectar_eventos(EM, "100")[0])


@pytest.fixture
def ferramentas(servico):
    return Ferramentas(servico, "100", EM, Registro(":memory:"))


# ---------- ferramentas ----------

def test_toda_ferramenta_tem_esquema_estrito():
    assert len(DEFINICOES) == 7 and len({d["name"] for d in DEFINICOES}) == 7
    for d in DEFINICOES:
        esquema = d["input_schema"]
        assert d["strict"] is True and esquema["additionalProperties"] is False
        assert esquema["required"] == list(esquema["properties"])
        assert len(d["description"]) > 40


def test_intervalos_resumem_a_linha(ferramentas):
    saida, erro = ferramentas.executar("consultar_intervalos", {})
    dados = json.loads(saida)
    assert erro is False
    assert dados[0]["stop_id"] == "P1" and dados[0]["passagens"] == 5 and dados[0]["comboios"] == 1
    assert dados[0]["mediana_min"] == pytest.approx(9.5, abs=0.1)


def test_passagens_dizem_ha_quanto_tempo_ninguem_passa(ferramentas):
    dados = json.loads(ferramentas.executar("consultar_passagens", {"stop_id": "P1"})[0])
    reta = next(s for s in dados if s["sentido"] == "Leste")
    assert len(reta["passagens"]) == 5
    assert reta["minutos_desde_a_ultima"] == pytest.approx((EM - (T0 + 1800)) / 60, abs=0.1)
    assert reta["passagens"][-2]["intervalo_min"] == pytest.approx(1.0, abs=0.05)


def test_veiculos_e_previsao_respondem(ferramentas):
    veiculos = json.loads(ferramentas.executar("consultar_veiculos", {})[0])
    assert veiculos["total"] >= 1 and {"veiculo", "sentido", "proximo_ponto", "gps_ha_s"} <= set(veiculos["veiculos"][0])
    previsao, erro = ferramentas.executar("consultar_previsao", {"stop_id": "P2"})
    assert erro is False and all({"veiculo", "minutos", "origem"} <= set(c) for c in json.loads(previsao))


def test_trajeto_mostra_a_distancia_ao_tracado(ferramentas):
    dados = json.loads(ferramentas.executar("consultar_trajeto", {"id_veiculo": "V4"})[0])
    assert dados["registros_em_15_min"] == 2
    assert dados["amostra"][-1]["m_no_tracado"] == pytest.approx(1500, abs=2)
    assert dados["amostra"][-1]["m_fora_do_tracado"] == 0


def test_roteiro_lista_os_pontos_ao_redor(ferramentas):
    dados = json.loads(ferramentas.executar("consultar_roteiro", {"shape_id": "reta", "stop_id": "P2"})[0])
    assert dados["sentido"] == "Leste" and [p["stop_id"] for p in dados["pontos"]] == ["P0", "P1", "P2", "P3", "P4", "P5"]


def test_ferramenta_nao_enxerga_depois_do_instante_da_triagem(ferramentas):
    # O veículo TARDE só tem GPS depois do instante: não existe para o agente.
    veiculos = json.loads(ferramentas.executar("consultar_veiculos", {})[0])
    assert "TARDE" not in {v["veiculo"] for v in veiculos["veiculos"]}
    assert ferramentas.executar("consultar_trajeto", {"id_veiculo": "TARDE"})[1] is True


def test_ferramenta_nao_sai_da_linha_do_evento(ferramentas):
    saida, erro = ferramentas.executar("consultar_roteiro", {"shape_id": "laco", "stop_id": ""})
    assert erro is True and "não existe na linha" in saida


@pytest.mark.parametrize("nome,entrada", [
    ("consultar_passagens", {"stop_id": "X9"}),
    ("consultar_trajeto", {"id_veiculo": "NAO-EXISTE"}),
    ("apagar_tudo", {}),
    ("consultar_passagens", {"ponto": "P1"}),
])
def test_consulta_invalida_vira_erro_legivel_e_nao_excecao(ferramentas, nome, entrada):
    saida, erro = ferramentas.executar(nome, entrada)
    assert erro is True and isinstance(saida, str) and saida


def test_decisoes_recentes_comecam_vazias(ferramentas):
    assert json.loads(ferramentas.executar("consultar_decisoes", {"tipo": "comboio"})[0]) == []


# ---------- o laço do agente ----------

def test_agente_investiga_confere_e_recomenda(evento, ferramentas):
    modelo = ModeloSimulado(
        resposta(usa("consultar_intervalos", ident="a")),
        resposta(usa("consultar_previsao", {"stop_id": "P1"}, ident="b")),
        resposta(texto()),
    )
    t = ag.triar(evento, EM_ISO, ferramentas, modelo, "modelo-x", usar_fallback=False)
    assert (t.recomendacao, t.confianca_triagem, t.texto_sugerido, t.precisa_de_atencao) == ("nao_avisar", 0.8, "", False)
    assert [r["ferramenta"] for r in t.rastro] == ["consultar_intervalos", "consultar_previsao"]
    assert t.rastro[1]["entrada"] == {"stop_id": "P1"} and t.rastro[0]["erro"] is False and t.rastro[0]["saida"]
    assert t.uso == {"tokens_entrada": 300, "tokens_saida": 60, "chamadas_ao_modelo": 3}
    assert t.modelo_triagem == "modelo-simulado"


def test_resultados_voltam_juntos_e_casados_com_cada_pedido(evento, ferramentas):
    primeira = resposta(usa("consultar_intervalos", ident="a"), usa("consultar_veiculos", ident="b"))
    modelo = ModeloSimulado(primeira, resposta(texto()))
    ag.triar(evento, EM_ISO, ferramentas, modelo, usar_fallback=False)
    mensagens = modelo.chamadas[1][1]["messages"]
    assert [m["role"] for m in mensagens] == ["user", "assistant", "user"]
    assert mensagens[1]["content"] is primeira.content            # o turno do modelo volta inteiro
    assert [r["tool_use_id"] for r in mensagens[2]["content"]] == ["a", "b"]
    assert all(r["type"] == "tool_result" for r in mensagens[2]["content"])


def test_pedido_ao_modelo_leva_evento_ferramentas_e_formato(evento, ferramentas):
    modelo = ModeloSimulado(resposta(usa("consultar_intervalos")), resposta(texto()))
    ag.triar(evento, EM_ISO, ferramentas, modelo, "claude-sonnet-5-5", usar_fallback=False)
    via, p = modelo.chamadas[0]
    assert via == "normal" and p["model"] == "claude-sonnet-5-5" and p["tools"] is DEFINICOES
    assert p["output_config"]["format"]["schema"]["required"] == list(ag.FORMATO["schema"]["properties"])
    assert p["output_config"]["effort"] == "medium" and "betas" not in p and "tool_choice" not in p
    assert evento["id_evento"] in p["messages"][0]["content"] and EM_ISO in p["messages"][0]["content"]
    assert "candidato" in p["system"]


def test_com_substituto_ligado_usa_a_rota_beta(evento, ferramentas):
    modelo = ModeloSimulado(resposta(usa("consultar_intervalos")), resposta(texto()))
    ag.triar(evento, EM_ISO, ferramentas, modelo, usar_fallback=True)
    via, p = modelo.chamadas[0]
    assert via == "beta" and p["betas"] == ["server-side-fallback-2026-07-01"] and p["fallbacks"] == "default"


def test_recomendar_sem_investigar_vai_para_o_topo_da_fila(evento, ferramentas):
    t = ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(resposta(texto())), usar_fallback=False)
    assert t.rastro == [] and t.precisa_de_atencao is True


def test_consulta_que_falha_e_informada_ao_modelo_e_pede_atencao(evento, ferramentas):
    modelo = ModeloSimulado(resposta(usa("consultar_passagens", {"stop_id": "X9"})), resposta(texto()))
    t = ag.triar(evento, EM_ISO, ferramentas, modelo, usar_fallback=False)
    devolvido = modelo.chamadas[1][1]["messages"][2]["content"][0]
    assert devolvido["is_error"] is True and t.rastro[0]["erro"] is True and t.precisa_de_atencao is True


def test_depois_de_oito_consultas_as_seguintes_nao_rodam(evento, ferramentas):
    pedidos = [resposta(usa("consultar_intervalos", ident=f"c{i}")) for i in range(9)]
    t = ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(*pedidos, resposta(texto())), usar_fallback=False)
    assert len(t.rastro) == 9
    assert [r["erro"] for r in t.rastro] == [False] * 8 + [True]
    assert "Limite de consultas" in t.rastro[8]["saida"] and t.precisa_de_atencao is True


def test_modelo_que_nunca_conclui_e_interrompido(evento, ferramentas):
    modelo = ModeloSimulado(sempre=lambda: resposta(usa("consultar_intervalos")))
    with pytest.raises(ag.TriagemFalhou, match="não concluiu"):
        ag.triar(evento, EM_ISO, ferramentas, modelo, usar_fallback=False)
    assert len(modelo.chamadas) == ag.VOLTAS_MAX


def test_pausa_do_modelo_e_retomada(evento, ferramentas):
    pausa = resposta(SimpleNamespace(type="text", text="..."), parada="pause_turn")
    t = ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(pausa, resposta(usa("consultar_intervalos")), resposta(texto())),
                 usar_fallback=False)
    assert t.uso["chamadas_ao_modelo"] == 3 and len(t.rastro) == 1


@pytest.mark.parametrize("ultima,motivo", [
    (resposta(SimpleNamespace(type="text", text=""), parada="refusal"), "recusou"),
    (resposta(SimpleNamespace(type="text", text="{"), parada="max_tokens"), "cortada"),
    (resposta(SimpleNamespace(type="text", text="não é json")), "JSON"),
    (resposta(SimpleNamespace(type="thinking", thinking="")), "sem resposta"),
    (resposta(texto(recomendacao="talvez")), "recomendação inválida"),
    (resposta(texto(recomendacao="avisar", texto_sugerido="")), "sem texto"),
    (resposta(texto(justificativa="")), "justificativa vazia"),
    (resposta(texto(confianca_triagem="alta")), "confiança"),
])
def test_resposta_ruim_do_modelo_nao_vira_decisao(evento, ferramentas, ultima, motivo):
    with pytest.raises(ag.TriagemFalhou, match=motivo):
        ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(resposta(usa("consultar_intervalos")), ultima), usar_fallback=False)


def test_confianca_e_limitada_e_texto_some_quando_nao_avisa(evento, ferramentas):
    final = resposta(texto(confianca_triagem=1.7, texto_sugerido="Linha 100 atrasada."))
    t = ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(resposta(usa("consultar_intervalos")), final), usar_fallback=False)
    assert t.confianca_triagem == 1.0 and t.texto_sugerido == ""


def test_recomendacao_de_avisar_mantem_o_texto(evento, ferramentas):
    final = resposta(texto(recomendacao="avisar", texto_sugerido="Linha 100 sentido Leste com intervalo acima do normal."))
    t = ag.triar(evento, EM_ISO, ferramentas, ModeloSimulado(resposta(usa("consultar_intervalos")), final), usar_fallback=False)
    assert t.recomendacao == "avisar" and t.texto_sugerido.startswith("Linha 100")


# ---------- registro de triagens e decisões ----------

def uma_triagem(recomendacao="avisar", confianca=0.8, atencao=False, texto_aviso="Linha 100 com intervalo acima do normal."):
    return ag.Triagem(recomendacao, confianca, texto_aviso if recomendacao == "avisar" else "", "Conferi os intervalos.",
                      atencao, "claude-sonnet-5-5", [{"ferramenta": "consultar_intervalos", "entrada": {}, "saida": "[]",
                                                      "erro": False, "ms": 3}],
                      {"tokens_entrada": 10, "tokens_saida": 5, "chamadas_ao_modelo": 2})


def um_evento(ident="ev-1", tipo="buraco", linha="100"):
    return {"id_evento": ident, "tipo": tipo, "servico": linha, "descricao": "d", "evidencia": "e"}


@pytest.fixture
def reg(tmp_path):
    return Registro(tmp_path / "estado" / "busao.sqlite")


def test_triagem_gravada_volta_com_evento_e_rastro(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem(), agora=1000.0)
    t = reg.triagem("ev-1")
    assert t["evento"]["tipo"] == "buraco" and t["rastro"][0]["ferramenta"] == "consultar_intervalos"
    assert t["avaliado_em"] == EM_ISO and t["decisao"] is None and t["precisa_de_atencao"] is False
    assert reg.triagem("ev-nao-existe") is None


def test_registro_sobrevive_a_um_reinicio(tmp_path):
    caminho = tmp_path / "busao.sqlite"
    Registro(caminho).gravar_triagem(um_evento(), EM, uma_triagem())
    assert Registro(caminho).triagem("ev-1")["recomendacao"] == "avisar"


def test_fila_poe_na_frente_o_que_pede_atencao(reg):
    reg.gravar_triagem(um_evento("ev-a"), EM, uma_triagem(confianca=0.9))
    reg.gravar_triagem(um_evento("ev-b"), EM, uma_triagem(confianca=0.4, atencao=True))
    reg.gravar_triagem(um_evento("ev-c"), EM, uma_triagem(confianca=0.6))
    assert [t["evento"]["id_evento"] for t in reg.triagens()] == ["ev-b", "ev-a", "ev-c"]


def test_aceitar_publica_exatamente_o_texto_do_agente(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem(), agora=1000.0)
    t = reg.decidir("ev-1", "aceitou", "Ana (time)", texto_final="outro texto", agora=1045.0)
    assert t["decisao"] == {"decisao_humana": "aceitou", "operador": "Ana (time)",
                            "texto_final": "Linha 100 com intervalo acima do normal.", "decidido_em": iso(EM + 45)}


def test_aceitar_um_nao_avisar_nao_publica_nada(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem("nao_avisar"))
    assert reg.decidir("ev-1", "aceitou", "Ana")["decisao"]["texto_final"] == ""


def test_ajustar_exige_o_texto_final(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem())
    with pytest.raises(ValueError, match="texto final"):
        reg.decidir("ev-1", "ajustou", "Ana")
    assert reg.decidir("ev-1", "ajustou", "Ana", "Linha 100 com atraso.")["decisao"]["texto_final"] == "Linha 100 com atraso."


def test_rejeitar_pode_trazer_o_texto_que_a_pessoa_quer_publicar(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem("nao_avisar"))
    assert reg.decidir("ev-1", "rejeitou", "Ana", "Linha 100 com desvio.")["decisao"]["texto_final"] == "Linha 100 com desvio."


@pytest.mark.parametrize("decisao,operador,erro", [("talvez", "Ana", ValueError), ("aceitou", "  ", ValueError)])
def test_decisao_invalida_e_recusada(reg, decisao, operador, erro):
    reg.gravar_triagem(um_evento(), EM, uma_triagem())
    with pytest.raises(erro):
        reg.decidir("ev-1", decisao, operador)


def test_evento_nao_triado_nao_pode_ser_decidido(reg):
    with pytest.raises(KeyError):
        reg.decidir("ev-9", "aceitou", "Ana")


def test_decisao_nao_pode_ser_sobrescrita_nem_a_triagem_refeita(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem())
    reg.decidir("ev-1", "aceitou", "Ana")
    with pytest.raises(JaDecidido):
        reg.decidir("ev-1", "rejeitou", "Bia")
    with pytest.raises(JaDecidido):
        reg.gravar_triagem(um_evento(), EM, uma_triagem("nao_avisar"))
    assert reg.triagem("ev-1")["decisao"]["operador"] == "Ana"


def test_triagem_sem_decisao_pode_ser_refeita(reg):
    reg.gravar_triagem(um_evento(), EM, uma_triagem("avisar"))
    reg.gravar_triagem(um_evento(), EM, uma_triagem("nao_avisar"))
    assert reg.triagem("ev-1")["recomendacao"] == "nao_avisar" and len(reg.triagens()) == 1


def test_concordancia_conta_aceitou_e_ajustou(reg):
    for i, decisao in enumerate(["aceitou", "aceitou", "ajustou", "rejeitou"]):
        reg.gravar_triagem(um_evento(f"ev-{i}"), EM, uma_triagem())
        reg.decidir(f"ev-{i}", decisao, "Ana", "texto" if decisao == "ajustou" else None)
    reg.gravar_triagem(um_evento("ev-pendente"), EM, uma_triagem())
    r = reg.resumo()
    assert (r["triagens"], r["decididas"], r["pendentes"]) == (5, 4, 1)
    assert (r["aceitou"], r["ajustou"], r["rejeitou"], r["concordancia"]) == (2, 1, 1, 75.0)


def test_resumo_sem_decisoes_nao_inventa_concordancia(reg):
    assert reg.resumo()["concordancia"] is None


def test_decisoes_recentes_filtram_por_tipo(reg):
    reg.gravar_triagem(um_evento("ev-b", "buraco"), EM, uma_triagem())
    reg.gravar_triagem(um_evento("ev-c", "comboio"), EM, uma_triagem("nao_avisar"))
    reg.decidir("ev-b", "aceitou", "Ana")
    reg.decidir("ev-c", "rejeitou", "Ana")
    recentes = reg.decisoes_recentes(tipo="comboio")
    assert len(recentes) == 1 and recentes[0]["agente_recomendou"] == "nao_avisar" and recentes[0]["operador"] == "rejeitou"


def test_csv_de_decisoes_segue_o_modelo_da_organizacao(reg):
    assert COLUNAS_CSV == ["id_evento", "avaliado_em", "modelo_triagem", "confianca_triagem", "recomendacao",
                           "texto_sugerido", "justificativa", "decisao_humana", "operador", "decidido_em", "texto_final"]
    reg.gravar_triagem(um_evento(), EM, uma_triagem(), agora=1000.0)
    assert reg.linhas_csv() == []                      # só entra o que uma pessoa decidiu
    reg.decidir("ev-1", "aceitou", "Ana (time)", agora=1030.0)
    linha = reg.linhas_csv()[0]
    assert len(linha) == 11 and linha[:5] == ["ev-1", EM_ISO, "claude-sonnet-5-5", "0.80", "avisar"]
    assert linha[7:10] == ["aceitou", "Ana (time)", iso(EM + 30)]


# ---------- rotas ----------

@pytest.fixture
def api(servico, tmp_path):
    reg = Registro(tmp_path / "busao.sqlite")
    modelo = ModeloSimulado(sempre=lambda: None)
    estado = {"respostas": []}
    modelo.sempre = lambda: estado["respostas"].pop(0)
    app.dependency_overrides[obter_servico] = lambda: servico
    app.dependency_overrides[obter_registro] = lambda: reg
    app.dependency_overrides[obter_cliente_do_modelo] = lambda: modelo
    yield SimpleNamespace(cliente=TestClient(app), modelo=modelo, registro=reg, fila=estado["respostas"])
    app.dependency_overrides.clear()


def roteiro_feliz(fila, **final):
    fila += [resposta(usa("consultar_intervalos")), resposta(usa("consultar_passagens", {"stop_id": "P1"}, ident="b")),
             resposta(texto(**final))]


def pedido(servico, **extra):
    ident = servico.detectar_eventos(EM, "100")[0].id_evento
    return {"servico": "100", "id_evento": ident, "em": EM_ISO, **extra}


def test_rota_de_triagem_roda_o_agente_e_guarda_o_resultado(api, servico):
    roteiro_feliz(api.fila)
    corpo = api.cliente.post("/v1/triagens", json=pedido(servico)).json()
    assert corpo["reaproveitada"] is False and corpo["recomendacao"] == "nao_avisar" and corpo["decisao"] is None
    assert [r["ferramenta"] for r in corpo["rastro"]] == ["consultar_intervalos", "consultar_passagens"]
    assert corpo["evento"]["tipo"] == "comboio" and corpo["avaliado_em"] == EM_ISO
    assert api.cliente.get(f"/v1/triagens/{corpo['evento']['id_evento']}").json()["justificativa"] == corpo["justificativa"]


def test_triagem_repetida_reaproveita_e_nao_gasta_de_novo(api, servico):
    roteiro_feliz(api.fila)
    api.cliente.post("/v1/triagens", json=pedido(servico))
    chamadas = len(api.modelo.chamadas)
    assert api.cliente.post("/v1/triagens", json=pedido(servico)).json()["reaproveitada"] is True
    assert len(api.modelo.chamadas) == chamadas


def test_refazer_roda_o_agente_de_novo_enquanto_nao_houve_decisao(api, servico):
    roteiro_feliz(api.fila)
    api.cliente.post("/v1/triagens", json=pedido(servico))
    roteiro_feliz(api.fila, recomendacao="avisar", texto_sugerido="Linha 100: dois ônibus juntos, próximo em 9 min.")
    assert api.cliente.post("/v1/triagens", json=pedido(servico, refazer=True)).json()["recomendacao"] == "avisar"
    ident = pedido(servico)["id_evento"]
    api.cliente.post(f"/v1/triagens/{ident}/decisao", json={"decisao": "aceitou", "operador": "Ana"})
    depois = api.cliente.post("/v1/triagens", json=pedido(servico, refazer=True)).json()
    assert depois["reaproveitada"] is True and depois["decisao"]["operador"] == "Ana"


def test_evento_inexistente_da_404(api):
    resposta_http = api.cliente.post("/v1/triagens", json={"servico": "100", "id_evento": "ev-0000000000", "em": EM_ISO})
    assert resposta_http.status_code == 404 and api.modelo.chamadas == []


def test_sem_chave_o_agente_fica_indisponivel_mas_o_resto_funciona(api, servico):
    app.dependency_overrides[obter_cliente_do_modelo] = lambda: None
    resposta_http = api.cliente.post("/v1/triagens", json=pedido(servico))
    assert resposta_http.status_code == 503 and "ANTHROPIC_API_KEY" in resposta_http.json()["detail"]
    assert api.cliente.get("/v1/eventos", params={"servico": "100", "em": EM_ISO}).status_code == 200


def test_teto_por_hora_protege_os_creditos(api, servico, monkeypatch):
    monkeypatch.setattr(config, "TRIAGENS_POR_HORA", 0)
    assert api.cliente.post("/v1/triagens", json=pedido(servico)).status_code == 429
    assert api.modelo.chamadas == []


def test_falha_do_agente_vira_502_e_nada_e_gravado(api, servico):
    api.fila.append(resposta(SimpleNamespace(type="text", text=""), parada="refusal"))
    resposta_http = api.cliente.post("/v1/triagens", json=pedido(servico))
    assert resposta_http.status_code == 502 and "recusou" in resposta_http.json()["detail"]
    assert api.registro.triagens() == []


def test_operador_decide_e_a_decisao_aparece_na_fila_e_no_csv(api, servico):
    roteiro_feliz(api.fila, recomendacao="avisar", texto_sugerido="Linha 100: dois ônibus juntos, próximo em 9 min.")
    ident = api.cliente.post("/v1/triagens", json=pedido(servico)).json()["evento"]["id_evento"]
    assert len(api.cliente.get("/v1/triagens", params={"pendentes": True}).json()["triagens"]) == 1
    decisao = api.cliente.post(f"/v1/triagens/{ident}/decisao",
                               json={"decisao": "ajustou", "operador": "Ana (time)", "texto_final": "Linha 100 com ônibus juntos."})
    assert decisao.status_code == 200 and decisao.json()["decisao"]["texto_final"] == "Linha 100 com ônibus juntos."
    assert api.cliente.get("/v1/triagens", params={"pendentes": True}).json()["triagens"] == []
    csv_texto = api.cliente.get("/v1/decisoes.csv").text.strip().split("\r\n")
    assert csv_texto[0].split(",") == COLUNAS_CSV and len(csv_texto) == 2 and ident in csv_texto[1]
    assert api.cliente.get("/v1/decisoes/resumo").json()["concordancia"] == 100.0


@pytest.mark.parametrize("corpo,codigo", [
    ({"decisao": "talvez", "operador": "Ana"}, 422),
    ({"decisao": "ajustou", "operador": "Ana"}, 422),
    ({"decisao": "aceitou", "operador": ""}, 422),
    ({"decisao": "aceitou"}, 422),
])
def test_decisao_malformada_e_recusada(api, servico, corpo, codigo):
    roteiro_feliz(api.fila)
    ident = api.cliente.post("/v1/triagens", json=pedido(servico)).json()["evento"]["id_evento"]
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo).status_code == codigo


def test_decisao_repetida_da_409_e_evento_nao_triado_da_404(api, servico):
    roteiro_feliz(api.fila)
    ident = api.cliente.post("/v1/triagens", json=pedido(servico)).json()["evento"]["id_evento"]
    corpo = {"decisao": "aceitou", "operador": "Ana"}
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo).status_code == 200
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo).status_code == 409
    assert api.cliente.post("/v1/triagens/ev-nada/decisao", json=corpo).status_code == 404
    assert api.cliente.get("/v1/triagens/ev-nada").status_code == 404


def test_com_token_configurado_so_decide_quem_tem_o_token(api, servico, monkeypatch):
    monkeypatch.setattr(config, "OPERADOR_TOKEN", "segredo-de-teste")
    roteiro_feliz(api.fila)
    ident = api.cliente.post("/v1/triagens", json=pedido(servico)).json()["evento"]["id_evento"]
    corpo = {"decisao": "aceitou", "operador": "Ana"}
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo).status_code == 401
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo, headers={"X-Operador-Token": "errado"}).status_code == 401
    assert api.cliente.post(f"/v1/triagens/{ident}/decisao", json=corpo,
                            headers={"X-Operador-Token": "segredo-de-teste"}).status_code == 200


def test_saude_informa_o_agente_sem_expor_a_chave(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-mentira-para-o-teste")
    resposta_http = api.cliente.get("/v1/saude")
    if resposta_http.status_code == 200:
        assert "chave-de-mentira" not in resposta_http.text
        assert resposta_http.json()["agente"]["chave_configurada"] is True


# ---------- painel do operador e rotas de apoio ----------

def test_painel_do_operador_abre_e_usa_as_rotas_da_api(api):
    pagina = api.cliente.get("/operador")
    assert pagina.status_code == 200 and pagina.headers["content-type"].startswith("text/html")
    for rota in ("/v1/metricas", "/v1/eventos", "/v1/triagens", "/v1/decisoes/resumo", "/v1/decisoes.csv", "/intervalos"):
        assert rota in pagina.text
    assert "Horário simulado" in pagina.text          # o replay tem de mostrar o horário simulado
    assert "http://" not in pagina.text and "https://" not in pagina.text      # sem recurso externo


def test_pagina_inicial_aponta_para_o_painel(api):
    assert "/operador" in api.cliente.get("/").text


def test_metricas_contam_a_frota_do_instante(api):
    m = api.cliente.get("/v1/metricas", params={"em": EM_ISO}).json()
    # Só o veículo V4 tem GPS nos 5 minutos antes do instante; o TARDE ainda não existia.
    assert (m["veiculos_ativos"], m["linhas_ativas"], m["veiculos_com_tracado"], m["com_tracado_pct"]) == (1, 1, 1, 100.0)
    assert m["linhas_com_mais_veiculos"] == [{"servico": "100", "veiculos": 1}]
    depois = api.cliente.get("/v1/metricas", params={"em": iso(EM + 200)}).json()
    assert depois["veiculos_ativos"] == 2


def test_metricas_sem_frota_nao_inventam_percentual(api):
    m = api.cliente.get("/v1/metricas", params={"em": iso(T0 - 86400)}).json()
    assert m["veiculos_ativos"] == 0 and m["com_tracado_pct"] is None and m["ultimo_gps"] is None


def test_eventos_recentes_deixam_de_fora_o_que_ja_passou(api):
    todos = api.cliente.get("/v1/eventos", params={"servico": "100", "em": EM_ISO}).json()["eventos"]
    # O comboio foi detectado em T0+1260, 640 s antes do instante.
    recentes = api.cliente.get("/v1/eventos", params={"servico": "100", "em": EM_ISO, "recentes_min": 5}).json()["eventos"]
    ainda = api.cliente.get("/v1/eventos", params={"servico": "100", "em": EM_ISO, "recentes_min": 15}).json()["eventos"]
    assert len(todos) == 1 and recentes == [] and len(ainda) == 1


def test_resumo_soma_os_tokens_gastos(reg):
    reg.gravar_triagem(um_evento("ev-a"), EM, uma_triagem())
    reg.gravar_triagem(um_evento("ev-b"), EM, uma_triagem())
    r = reg.resumo()
    assert (r["tokens_entrada"], r["tokens_saida"]) == (20, 10)
