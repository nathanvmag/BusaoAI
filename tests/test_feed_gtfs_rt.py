"""Feed GTFS-realtime sobre o roteiro de brinquedo: posições, chegadas previstas e avisos aprovados."""
import pytest
from fastapi.testclient import TestClient
from google.transit import gtfs_realtime_pb2 as rt

from agente.registro import Registro
from api import feed_gtfs_rt, fonte
from api.app import app
from api.assinaturas import Assinaturas
from api.avisos import Avisos, obter_avisos
from api.servico import Servico, obter_registro, obter_servico
from nucleo.posicoes import PosicoesAoVivo, gravar_posicoes
from nucleo.tempo import epoch, iso

from .conftest import T0, montar_roteiro, registro
from .test_agente import EM as EM_TRIAGEM
from .test_agente import um_evento, uma_triagem
from .test_api import FROTA


@pytest.fixture(scope="module")
def servico(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("feed")
    montar_roteiro(pasta)
    gravar_posicoes(FROTA, pasta / "posicoes.parquet")
    return Servico(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet",
                   pasta / "tempos_trecho.parquet", pasta / "posicoes.parquet")


@pytest.fixture
def estado(tmp_path):
    caminho = tmp_path / "estado" / "busao.sqlite"
    assinaturas = Assinaturas(caminho)
    return Registro(caminho), Avisos(caminho, assinaturas=assinaturas)


@pytest.fixture
def cliente(servico, estado):
    registro_, avisos = estado
    feed_gtfs_rt.cache.limpar()
    app.dependency_overrides[obter_servico] = lambda: servico
    app.dependency_overrides[obter_registro] = lambda: registro_
    app.dependency_overrides[obter_avisos] = lambda: avisos
    yield TestClient(app)
    app.dependency_overrides.clear()
    feed_gtfs_rt.cache.limpar()


def ler(resposta):
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["content-type"] == "application/x-protobuf"
    feed = rt.FeedMessage()
    feed.ParseFromString(resposta.content)
    return feed


def por_id(feed):
    return {e.id: e for e in feed.entity}


# ---------------------------------------------------------------- cabeçalho e passo

def test_instante_do_feed_anda_em_passos_de_30_s():
    assert feed_gtfs_rt.no_passo(T0) == T0
    assert feed_gtfs_rt.no_passo(T0 + 29) == T0
    assert feed_gtfs_rt.no_passo(T0 + 31) == T0 + 30


def test_cabecalho_segue_o_gtfs_realtime_2(cliente):
    feed = ler(cliente.get("/gtfs-rt/vehicle-positions", params={"em": iso(T0 + 12)}))
    assert feed.header.gtfs_realtime_version == "2.0"
    assert feed.header.incrementality == rt.FeedHeader.FULL_DATASET
    assert feed.header.timestamp == int(T0)


# ---------------------------------------------------------------- Vehicle Positions

def test_posicoes_trazem_a_frota_que_existia_no_instante(cliente):
    entidades = por_id(ler(cliente.get("/gtfs-rt/vehicle-positions", params={"em": iso(T0)})))
    # D só tem GPS recebido depois do instante: a regra de corte vale para o feed também.
    assert set(entidades) == {"A", "B", "C", "E", "L"}


def test_posicao_no_tracado_traz_linha_sentido_e_proximo_ponto(cliente):
    a = por_id(ler(cliente.get("/gtfs-rt/vehicle-positions", params={"em": iso(T0)})))["A"].vehicle
    assert a.vehicle.id == "A" and a.timestamp == int(T0 - 10)
    assert a.trip.route_id == "R100" and a.trip.direction_id == 0
    assert not a.trip.trip_id                # o replay não traz trip_id
    assert a.stop_id == "P1" and a.current_stop_sequence == 1
    assert a.current_status == rt.VehiclePosition.IN_TRANSIT_TO


def test_posicao_fora_do_tracado_ainda_diz_a_linha(cliente):
    e = por_id(ler(cliente.get("/gtfs-rt/vehicle-positions", params={"em": iso(T0)})))["E"].vehicle
    assert e.trip.route_id == "R100"
    assert not e.stop_id and not e.HasField("current_status")


# ---------------------------------------------------------------- Trip Updates

def test_chegadas_sao_as_mesmas_da_api_de_previsao(cliente):
    entidades = por_id(ler(cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0)})))
    atualizacao = entidades["A"].trip_update
    assert atualizacao.trip.route_id == "R100" and atualizacao.vehicle.id == "A"
    paradas = [(p.stop_sequence, p.stop_id) for p in atualizacao.stop_time_update]
    assert paradas == [(1, "P1"), (2, "P2"), (3, "P3"), (4, "P4"), (5, "P5")]

    api = cliente.post("/v1/previsoes", json={"feita_em": iso(T0), "id_veiculo": "A",
                                              "stop_ids": [p for _, p in paradas]}).json()
    esperado = [round(epoch(p["chegada_prevista"])) for p in api["previsoes"]]
    assert [p.arrival.time for p in atualizacao.stop_time_update] == esperado


def test_chegadas_nao_ficam_antes_do_instante_e_andam_para_frente(cliente):
    for entidade in ler(cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0)})).entity:
        horarios = [p.arrival.time for p in entidade.trip_update.stop_time_update]
        assert horarios and horarios[0] >= int(T0)
        assert horarios == sorted(horarios)


def test_chegadas_so_para_quem_esta_num_tracado(cliente):
    entidades = por_id(ler(cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0)})))
    assert "A" in entidades and "C" in entidades and "L" in entidades
    assert "E" not in entidades              # longe de qualquer traçado
    assert "D" not in entidades              # GPS ainda não tinha chegado


def test_laco_nao_repete_ponto(cliente):
    laco = por_id(ler(cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0)})))["L"].trip_update
    stop_ids = [p.stop_id for p in laco.stop_time_update]
    assert stop_ids == ["L1", "L2", "L3"]
    assert [p.stop_sequence for p in laco.stop_time_update] == [1, 2, 4]


def test_formato_json_mostra_o_mesmo_feed(cliente):
    corpo = cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0), "formato": "json"}).json()
    assert corpo["header"]["gtfs_realtime_version"] == "2.0"
    assert any(e["id"] == "A" and e["trip_update"]["stop_time_update"][0]["stop_id"] == "P1" for e in corpo["entity"])


def test_formato_invalido_e_recusado(cliente):
    assert cliente.get("/gtfs-rt/trip-updates", params={"em": iso(T0), "formato": "xml"}).status_code == 422


def test_feed_e_montado_uma_vez_por_passo(servico, monkeypatch):
    feed_gtfs_rt.cache.limpar()
    montagens = []
    original = feed_gtfs_rt.chegadas_previstas
    monkeypatch.setattr(feed_gtfs_rt, "chegadas_previstas", lambda s, em: montagens.append(em) or original(s, em))
    primeiro = feed_gtfs_rt.em_cache("chegadas", servico, T0)
    assert feed_gtfs_rt.em_cache("chegadas", servico, T0) is primeiro
    feed_gtfs_rt.em_cache("chegadas", servico, T0 + 30)
    assert montagens == [T0, T0 + 30]
    feed_gtfs_rt.cache.limpar()


# ---------------------------------------------------------------- ao vivo: trip_id do feed da Prefeitura

def test_ao_vivo_repassa_o_trip_id_que_a_prefeitura_informou(servico):
    bruto = {"id_veiculo": "Z", "latitude": registro(T0 - 20, 500).lat, "longitude": registro(T0 - 20, 500).lon,
             "datetime": iso(T0 - 20), "servico": "100", "shape_id": "reta", "trip_id": "O0100AAA0A-1"}
    aovivo = PosicoesAoVivo()
    aovivo.acrescentar([bruto], T0 - 60)
    assert aovivo.viagem("Z", T0) == "O0100AAA0A-1"
    assert aovivo.viagem("Z", T0 - 30) is None         # informado depois do instante
    assert servico.replay.viagem("A", T0) is None


def test_trip_updates_ao_vivo_levam_o_trip_id(servico, monkeypatch):
    aovivo = PosicoesAoVivo()
    for i, leste in enumerate((300, 500)):
        lat, lon = registro(0, leste)[1:3]
        aovivo.acrescentar([{"id_veiculo": "Z", "latitude": lat, "longitude": lon, "datetime": iso(T0 - 130 + i * 120),
                             "servico": "100", "shape_id": "reta", "trip_id": "O0100AAA0A-1"}], T0 - 180 + i * 120)
    monkeypatch.setattr(servico, "gps", lambda em: aovivo)
    z = por_id(feed_gtfs_rt.chegadas_previstas(servico, T0))["Z"].trip_update
    assert z.trip.trip_id == "O0100AAA0A-1" and z.trip.route_id == "R100"
    assert z.stop_time_update[0].stop_id == "P1"


# ---------------------------------------------------------------- Service Alerts

def decidir(estado, decisao="aceitou", texto=None, ident="ev-1", tipo="buraco", linha="100"):
    registro_, avisos = estado
    registro_.gravar_triagem(um_evento(ident, tipo=tipo, linha=linha), EM_TRIAGEM, uma_triagem(), agora=1000.0)
    triagem = registro_.decidir(ident, decisao, "Ana (time)", texto, agora=1060.0)
    avisos.publicar(triagem)
    return EM_TRIAGEM + 60                     # o instante da decisão, no relógio do serviço


def test_sem_decisao_nao_ha_alerta(cliente, estado):
    estado[0].gravar_triagem(um_evento(), EM_TRIAGEM, uma_triagem(), agora=1000.0)
    feed = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(EM_TRIAGEM + 120)}))
    assert len(feed.entity) == 0


def test_aviso_aprovado_vira_alerta_da_linha(cliente, estado):
    decidido = decidir(estado)
    entidades = por_id(ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido + 60)})))
    alerta = entidades["ev-1"].alert
    assert [s.route_id for s in alerta.informed_entity] == ["R100"]
    assert alerta.effect == rt.Alert.SIGNIFICANT_DELAYS
    assert alerta.description_text.translation[0].text == "Linha 100 com intervalo acima do normal."
    assert alerta.description_text.translation[0].language == "pt-BR"
    assert alerta.header_text.translation[0].text == "Linha 100: aviso da operação"
    periodo = alerta.active_period[0]
    assert periodo.start == int(decidido) and periodo.end == int(decidido + feed_gtfs_rt.VALIDADE_DO_ALERTA_S)


def test_alerta_usa_o_texto_ajustado_pelo_operador(cliente, estado):
    decidido = decidir(estado, "ajustou", "Linha 100 com atraso de 25 min no Centro.")
    alerta = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido)})).entity[0].alert
    assert alerta.description_text.translation[0].text == "Linha 100 com atraso de 25 min no Centro."


def test_desvio_vira_efeito_desvio(cliente, estado):
    decidido = decidir(estado, tipo="desvio")
    alerta = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido)})).entity[0].alert
    assert alerta.effect == rt.Alert.DETOUR


def test_rejeitado_nao_vira_alerta(cliente, estado):
    decidido = decidir(estado, "rejeitou")
    assert len(ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido + 60)})).entity) == 0


def test_alerta_so_vale_entre_a_decisao_e_a_validade(cliente, estado):
    decidido = decidir(estado)
    antes = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido - 60)}))
    depois = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido + feed_gtfs_rt.VALIDADE_DO_ALERTA_S + 30)}))
    assert len(antes.entity) == 0 and len(depois.entity) == 0


def test_chave_ao_vivo_nao_quebra_o_feed_de_alertas(cliente, estado):
    decidido = decidir(estado)
    fonte.definir("aovivo", persistir=False)
    feed = ler(cliente.get("/gtfs-rt/alerts", params={"em": iso(decidido + 60)}))
    assert [e.id for e in feed.entity] == ["ev-1"]
