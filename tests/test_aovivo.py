"""Modo ao vivo: o GPS do GTFS-Realtime, a chave da fonte e o relógio de verdade."""
import sqlite3
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from api import agente_passageiro, aovivo, config, ferramentas, fonte, servidor_mcp
from api.app import app
from api.servico import Servico, obter_servico
from nucleo import gtfs_rt
from nucleo.posicoes import Posicoes, PosicoesAoVivo, gravar_posicoes
from nucleo.tempo import iso

from .conftest import T0, montar_roteiro, posicao, registro

gtfs_realtime_pb2 = pytest.importorskip("google.transit.gtfs_realtime_pb2")

FROTA = {
    "A": [registro(T0 - 130, 300, recebido=T0 - 180), registro(T0 - 10, 500, recebido=T0 - 60)],
    "B": [registro(T0 - 20, 100, recebido=T0 - 60)],
    "C": [registro(T0 - 15, 3500, shape_id="volta", recebido=T0 - 60)],
    "D": [registro(T0 - 5, 2500, recebido=T0)],
    "L": [registro(T0 - 20, 500, norte_m=5000, shape_id="laco", servico="200", recebido=T0 - 60)],
}


def _bruto(veiculo, r):
    return {"id_veiculo": veiculo, "latitude": r.lat, "longitude": r.lon, "shape_id": r.shape_id,
            "servico": r.servico, "datetime": datetime.fromtimestamp(r.t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _encher(store, frota):
    for veiculo, registros in frota.items():
        for r in registros:
            store.acrescentar([_bruto(veiculo, r)], r.recebido)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    p = tmp_path_factory.mktemp("aovivo")
    montar_roteiro(p)
    gravar_posicoes(FROTA, p / "posicoes.parquet")
    return p


@pytest.fixture
def servico(pasta):
    return Servico(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet",
                   pasta / "tempos_trecho.parquet", pasta / "posicoes.parquet")


@pytest.fixture
def cliente(servico):
    app.dependency_overrides[obter_servico] = lambda: servico
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------- o GPS ao vivo em memória responde igual ao Parquet do replay ----------

@pytest.mark.parametrize("em", [T0 - 100, T0, T0 + 60, T0 + 1000])
def test_memoria_ao_vivo_e_parquet_dao_o_mesmo(pasta, em):
    parquet, memoria = Posicoes(pasta / "posicoes.parquet"), PosicoesAoVivo()
    _encher(memoria, FROTA)
    for veiculo in FROTA:
        assert memoria.disponiveis(veiculo, em) == parquet.disponiveis(veiculo, em)
    assert memoria.ultimos(em) == parquet.ultimos(em)
    assert memoria.ultimos(em, servico="100") == parquet.ultimos(em, servico="100")
    assert memoria.ultimos(em, shape_ids=["volta"]) == parquet.ultimos(em, shape_ids=["volta"])
    assert memoria.da_linha("100", em) == parquet.da_linha("100", em)
    assert memoria.linhas_ativas(em) == parquet.linhas_ativas(em)
    assert memoria.em_memoria(FROTA, em - 900, em).por_veiculo == parquet.em_memoria(FROTA, em - 900, em).por_veiculo


def test_mesma_medida_vista_duas_vezes_entra_uma_vez_e_o_velho_sai():
    memoria = PosicoesAoVivo(guardar_s=600)
    r = registro(T0 - 10, 500)
    assert memoria.acrescentar([_bruto("A", r)], T0 - 60) == 1
    assert memoria.acrescentar([_bruto("A", r)], T0) == 0                      # a consulta seguinte repete a medida
    assert memoria.acrescentar([_bruto("A", registro(T0 - 40, 400))], T0) == 1  # chegou atrasada: entra em ordem
    assert [x.t for x in memoria.por_veiculo["A"]] == [T0 - 40, T0 - 10]
    memoria.podar(T0 + 590)
    assert [x.t for x in memoria.por_veiculo["A"]] == [T0 - 10]
    memoria.podar(T0 + 700)
    assert memoria.por_veiculo == {}


# ---------- o coletor ----------

def _feed(instante, *veiculos):
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(instante)
    for id_, leste, t in veiculos:
        e = feed.entity.add()
        e.id = id_
        e.vehicle.vehicle.id = id_
        e.vehicle.trip.route_id = "R200"                       # um traçado só: laco
        e.vehicle.trip.direction_id = 0
        lat, lon = posicao(leste, 5000)
        e.vehicle.position.latitude, e.vehicle.position.longitude = lat, lon
        e.vehicle.timestamp = int(t)
    return feed.SerializeToString()


def test_coletor_enche_a_memoria_e_conta_a_saude(servico, pasta):
    relogio = {"agora": T0 + 30}            # no meio do minuto, como numa consulta de verdade
    respostas = []

    def baixar(etag=None):
        return respostas.pop(0)

    coletor = aovivo.Coletor(servico, baixar=baixar, relogio=lambda: relogio["agora"],
                             mapa=gtfs_rt.Mapa(pasta / "tracado_pontos.parquet"))
    assert coletor.saude()["situacao"] == "sem_dados"

    respostas.append((_feed(T0 + 25, ("X", 500, T0 + 10)), "v1"))
    coletor.passo()
    s = coletor.saude()
    assert s["situacao"] == "aquecendo" and s["onibus_com_gps_recente"] == 1 and coletor.etag == "v1"
    (r,) = servico.aovivo.disponiveis("X", T0 + 60)
    assert (r.servico, r.shape_id, r.recebido) == ("200", "laco", T0)      # o minuto em que recebemos

    relogio["agora"] = T0 + 16 * 60 + 30
    respostas.append((_feed(T0 + 16 * 60 + 25, ("X", 900, T0 + 16 * 60 + 10)), "v2"))
    coletor.passo()
    assert coletor.saude()["situacao"] == "ok"

    relogio["agora"] = T0 + 30 * 60                               # o feed parou de mudar: 304
    respostas.append((None, "v2"))
    coletor.passo()
    s = coletor.saude()
    assert s["situacao"] == "parado" and "parou" in s["aviso"]

    def cai(etag=None):
        raise OSError("sem rede")
    coletor.baixar = cai
    coletor.passo()
    assert coletor.falhas == 1 and "sem rede" in coletor.saude()["ultimo_erro"]["erro"]


# ---------- a chave ----------

def test_chave_comeca_no_replay_e_pede_token(cliente, monkeypatch):
    assert cliente.get("/v1/fonte").json()["fonte"] == "replay"
    monkeypatch.setattr(config, "OPERADOR_TOKEN", "segredo")
    r = cliente.post("/v1/fonte", json={"fonte": "aovivo", "operador": "Ana", "forcar": True})
    assert r.status_code == 401
    assert fonte.atual() == "replay"


def test_chave_nao_liga_sem_gps_ao_vivo_a_nao_ser_forcando(cliente, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CAMINHO_REGISTRO", tmp_path / "estado.sqlite")   # não toca no arquivo do serviço
    r = cliente.post("/v1/fonte", json={"fonte": "aovivo", "operador": "Ana"})
    assert r.status_code == 409 and "não foi ligado" in r.json()["detail"]
    r = cliente.post("/v1/fonte", json={"fonte": "aovivo", "operador": "Ana", "forcar": True})
    assert r.status_code == 200 and r.json()["fonte"] == "aovivo" and r.json()["por"] == "Ana"
    assert cliente.get("/v1/saude").json()["fonte"] == "aovivo"


def test_chave_sobrevive_a_um_reinicio(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CAMINHO_REGISTRO", tmp_path / "estado.sqlite")
    fonte.definir("aovivo", "Ana")
    fonte.esquecer()
    assert fonte.atual() == "aovivo" and fonte.estado()["por"] == "Ana"
    fonte.definir("replay", "Bia")
    fonte.esquecer()
    assert fonte.atual() == "replay"


# ---------- ponta a ponta: a chave troca o GPS e o relógio de tudo ----------

def _ao_vivo_agora(servico):
    agora = time.time()
    agora_min = agora - agora % 60
    _encher(servico.aovivo, {
        "VIVO1": [registro(agora - 150, 1200, recebido=agora_min - 120), registro(agora - 30, 1500, recebido=agora_min - 60)],
        "VIVO2": [registro(agora - 40, 3800, shape_id="volta", recebido=agora_min - 60)],
    })
    fonte.definir("aovivo", "teste", persistir=False)


def test_ao_vivo_as_rotas_usam_o_gps_de_agora_e_o_historico_segue_no_replay(cliente, servico):
    antes = cliente.get("/v1/veiculos", params={"servico": "100", "em": iso(T0)}).json()
    _ao_vivo_agora(servico)
    agora = cliente.get("/v1/veiculos", params={"servico": "100"}).json()
    assert sorted(v["id_veiculo"] for v in agora["veiculos"]) == ["VIVO1", "VIVO2"]
    assert abs(datetime.fromisoformat(agora["em"].replace("Z", "+00:00")).timestamp() - time.time()) < 5
    chegadas = cliente.get("/v1/pontos/P3/previsoes", params={"servico": "100"}).json()["chegadas"]
    # VIVO1 vai para o leste e VIVO2 volta para o oeste: o P3 está à frente dos dois.
    assert sorted(c["id_veiculo"] for c in chegadas) == ["VIVO1", "VIVO2"]
    # O desafio pergunta com instantes do histórico: a resposta não muda com a chave.
    assert cliente.get("/v1/veiculos", params={"servico": "100", "em": iso(T0)}).json() == antes
    assert cliente.get("/v1/metricas").json()["veiculos_ativos"] == 2


def test_ao_vivo_sem_feed_fica_sem_dados_e_nao_volta_ao_replay(cliente, servico):
    fonte.definir("aovivo", "teste", persistir=False)          # memória vazia: o feed caiu
    r = cliente.get("/v1/veiculos", params={"servico": "100"}).json()
    assert r["veiculos"] == []
    assert cliente.get("/v1/metricas").json()["veiculos_ativos"] == 0


def test_de_volta_ao_replay_tudo_como_antes(cliente, servico, monkeypatch):
    monkeypatch.setattr(config, "RELOGIO_INICIAL", datetime.fromtimestamp(T0, timezone.utc))
    antes = cliente.get("/v1/veiculos", params={"servico": "100"}).json()
    _ao_vivo_agora(servico)
    fonte.definir("replay", "teste", persistir=False)
    assert cliente.get("/v1/veiculos", params={"servico": "100"}).json() == antes


def test_ao_vivo_o_relogio_do_agente_e_o_de_verdade(monkeypatch):
    monkeypatch.setattr(config, "RELOGIO_INICIAL", datetime.fromtimestamp(T0, timezone.utc))
    assert ferramentas.agora() == T0
    fonte.definir("aovivo", persistir=False)
    assert abs(ferramentas.agora() - time.time()) < 2
    c = agente_passageiro._Conversa()
    c.dia, c.em, c.fim = "2026-01-03", T0, T0 + 3600
    assert agente_passageiro.instante(c) is None              # o dia do replay fica guardado, mas não vale
    assert agente_passageiro.dia_do_whatsapp() is None
    assert "ao vivo" in agente_passageiro._sobre_os_dados()
    fonte.definir("replay", persistir=False)
    assert agente_passageiro.instante(c) == T0


def test_mcp_diz_de_onde_vem_o_dado():
    assert servidor_mcp.executar("buscar_linhas", {"texto": "371"}).structured_content["dados"] == "replay"
    fonte.definir("aovivo", persistir=False)
    assert servidor_mcp.executar("buscar_linhas", {"texto": "371"}).structured_content["dados"] == "ao vivo"


# ---------- decisoes.csv continua só do replay ----------

def test_triagem_grava_a_fonte_e_o_csv_fica_so_com_o_replay(tmp_path):
    from agente.registro import Registro

    caminho = tmp_path / "antigo.sqlite"
    # Um arquivo de antes da chave, sem a coluna fonte.
    con = sqlite3.connect(caminho)
    con.execute("create table triagens (id_evento text primary key, servico text not null, tipo text not null, "
                "em real not null, evento text not null, modelo_triagem text not null, confianca_triagem real not null, "
                "recomendacao text not null, texto_sugerido text not null, justificativa text not null, "
                "precisa_de_atencao integer not null, rastro text not null, uso text not null, avaliado_real real not null)")
    con.commit()
    con.close()
    registro_ = Registro(caminho)

    class Triagem:
        modelo_triagem, confianca_triagem, recomendacao = "m", 0.9, "avisar"
        texto_sugerido, justificativa, precisa_de_atencao, rastro, uso = "t", "j", False, [], {}

    for id_, f in (("ev-replay", "replay"), ("ev-vivo", "aovivo")):
        registro_.gravar_triagem({"id_evento": id_, "servico": "100", "tipo": "comboio"}, T0, Triagem(), fonte=f)
        registro_.decidir(id_, "aceitou", "Ana")
    assert registro_.triagem("ev-vivo")["fonte"] == "aovivo"
    assert [l[0] for l in registro_.linhas_csv()] == ["ev-replay"]


def test_painel_nao_segue_relogio_de_conversa_ao_vivo(monkeypatch):
    """O painel pode seguir o relógio simulado de uma conversa; ao vivo não existe esse relógio."""
    c = agente_passageiro._conversa("web:seguir-aovivo")
    c.dia, c.em, c.fim = "2026-01-03", T0, T0 + 3600
    c.transcricao = [{"de": "pessoa", "texto": "oi", "em": time.time()}]
    try:
        assert agente_passageiro.relogio_mais_recente() is not None
        fonte.definir("aovivo", persistir=False)
        assert agente_passageiro.relogio_mais_recente() is None
    finally:
        agente_passageiro._conversas.pop("web:seguir-aovivo", None)
