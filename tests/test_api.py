"""Rotas da API sobre o roteiro de brinquedo: três ônibus na linha 100, um no laço."""
import pytest
from fastapi.testclient import TestClient

from api import config
from api.app import app
from api.servico import SemDados, Servico, obter_servico
from nucleo.pedidos import responder
from nucleo.posicoes import GpsEmMemoria, Posicoes, gravar_posicoes
from nucleo.previsao import Previsor
from nucleo.tempo import iso

from .conftest import T0, montar_roteiro, registro

EM = iso(T0)

FROTA = {
    # A: a 500 m de P1, andando. B: mais atrás, a 100 m do início. C: sentido contrário.
    "A": [registro(T0 - 130, 300, recebido=T0 - 180), registro(T0 - 10, 500, recebido=T0 - 60)],
    "B": [registro(T0 - 20, 100, recebido=T0 - 60)],
    "C": [registro(T0 - 15, 3500, shape_id="volta", recebido=T0 - 60)],
    # D só tem GPS recebido depois do instante: não existe para quem prevê em T0.
    "D": [registro(T0 - 5, 2500, recebido=T0)],
    # E está longe de qualquer traçado.
    "E": [registro(T0 - 20, 2500, norte_m=900, recebido=T0 - 60)],
    "L": [registro(T0 - 20, 500, norte_m=5000, shape_id="laco", servico="200", recebido=T0 - 60)],
}


@pytest.fixture(scope="module")
def servico(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("api")
    montar_roteiro(pasta)
    gravar_posicoes(FROTA, pasta / "posicoes.parquet")
    return Servico(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet",
                   pasta / "tempos_trecho.parquet", pasta / "posicoes.parquet")


@pytest.fixture
def cliente(servico):
    app.dependency_overrides[obter_servico] = lambda: servico
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------- as duas fontes de GPS dão o mesmo ----------

def test_parquet_e_memoria_devolvem_os_mesmos_registros(servico):
    memoria = GpsEmMemoria(FROTA)
    for veiculo in FROTA:
        assert servico.posicoes.disponiveis(veiculo, T0) == memoria.disponiveis(veiculo, T0)


def test_parquet_aplica_a_regra_de_corte(servico):
    assert servico.posicoes.disponiveis("D", T0) == []
    assert len(servico.posicoes.disponiveis("D", T0 + 60)) == 1


def test_tracado_e_linha_vazios_sobrevivem_ao_parquet(tmp_path):
    gravar_posicoes({"X": [registro(T0 - 10, 500, shape_id="", servico="")]}, tmp_path / "p.parquet")
    r = Posicoes(tmp_path / "p.parquet").disponiveis("X", T0)[0]
    assert r.shape_id == "" and r.servico == ""


def test_ultimos_traz_um_registro_por_veiculo_da_linha(servico):
    ultimos = servico.posicoes.ultimos(T0, servico="100")
    assert set(ultimos) == {"A", "B", "C", "E"}
    assert ultimos["A"].t == T0 - 10


def test_carga_em_lote_e_igual_a_consulta_por_veiculo(servico):
    lote = servico.posicoes.em_memoria(["A", "B", "Z"], T0 - 900, T0)
    assert lote.disponiveis("A", T0) == servico.posicoes.disponiveis("A", T0)
    assert lote.disponiveis("Z", T0) == []


# ---------- roteiro ----------

def test_lista_as_linhas_com_seus_tracados(cliente):
    linhas = {l["servico"]: l for l in cliente.get("/v1/linhas").json()["linhas"]}
    assert set(linhas) == {"100", "200"}
    assert [t["shape_id"] for t in linhas["100"]["tracados"]] == ["reta", "volta"]


def test_pontos_do_tracado_vem_em_ordem(cliente):
    corpo = cliente.get("/v1/tracados/reta/pontos").json()
    assert [p["stop_id"] for p in corpo["pontos"]] == ["P0", "P1", "P2", "P3", "P4", "P5"]
    assert corpo["extensao_m"] == 5000.0 and corpo["destino"] == "Leste"


def test_tracado_inexistente_da_404(cliente):
    resposta = cliente.get("/v1/tracados/nada/pontos")
    assert resposta.status_code == 404 and "nada" in resposta.json()["detail"]


# ---------- frota ----------

def test_veiculos_da_linha_com_posicao_no_tracado(cliente):
    corpo = cliente.get("/v1/veiculos", params={"servico": "100", "em": EM}).json()
    por_id = {v["id_veiculo"]: v for v in corpo["veiculos"]}
    assert set(por_id) == {"A", "B", "C", "E"}
    assert por_id["A"]["percorrido_m"] == pytest.approx(500, abs=1) and por_id["A"]["proximo_ponto"] == "P1"
    assert por_id["C"]["destino"] == "Oeste" and por_id["C"]["proximo_ponto"] == "P3"
    assert por_id["E"]["percorrido_m"] is None       # fora do traçado: aparece, sem posição no roteiro


def test_veiculo_que_ainda_nao_tinha_gps_nao_aparece(cliente):
    antes = cliente.get("/v1/veiculos", params={"servico": "100", "em": EM}).json()
    depois = cliente.get("/v1/veiculos", params={"servico": "100", "em": iso(T0 + 60)}).json()
    assert "D" not in {v["id_veiculo"] for v in antes["veiculos"]}
    assert "D" in {v["id_veiculo"] for v in depois["veiculos"]}


def test_linha_inexistente_da_404(cliente):
    assert cliente.get("/v1/veiculos", params={"servico": "999", "em": EM}).status_code == 404


def test_linha_e_obrigatoria_para_listar_veiculos(cliente):
    assert cliente.get("/v1/veiculos", params={"em": EM}).status_code == 422


# ---------- previsão: a pergunta do desafio ----------

def test_previsao_da_api_e_a_mesma_do_previsor(cliente, servico):
    corpo = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "A", "stop_ids": ["P1", "P2", "P3"]}).json()
    direto = Previsor(servico.roteiro).prever_grupo(T0, FROTA["A"], ["P1", "P2", "P3"])
    assert [p["chegada_prevista"] for p in corpo["previsoes"]] == [iso(p.chegada) for p in direto]
    assert [p["origem"] for p in corpo["previsoes"]] == [p.origem for p in direto]
    assert corpo["ultimo_gps"] == iso(T0 - 10)


def test_previsao_traz_os_minutos_ate_a_chegada(cliente):
    corpo = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "A", "stop_ids": ["P1"]}).json()
    assert corpo["previsoes"][0]["minutos"] == pytest.approx(50 / 60, abs=0.06)


def test_veiculo_sem_gps_recebe_a_regra_de_bolso_e_nunca_fica_sem_resposta(cliente):
    corpo = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "NAO-EXISTE", "stop_ids": ["P1", "P2"]}).json()
    assert corpo["ultimo_gps"] is None
    assert [p["chegada_prevista"] for p in corpo["previsoes"]] == [iso(T0 + 78), iso(T0 + 156)]
    assert {p["origem"] for p in corpo["previsoes"]} == {"regra"}


def test_previsao_respeita_a_regra_de_corte(cliente):
    # Em T0 o veículo D não tinha GPS; um minuto depois, tinha.
    antes = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "D", "stop_ids": ["P3"]}).json()
    depois = cliente.post("/v1/previsoes", json={"feita_em": iso(T0 + 60), "id_veiculo": "D", "stop_ids": ["P3"]}).json()
    assert antes["previsoes"][0]["origem"] == "regra" and antes["ultimo_gps"] is None
    assert depois["ultimo_gps"] == iso(T0 - 5)


@pytest.mark.parametrize("corpo", [
    {"feita_em": EM, "id_veiculo": "A", "stop_ids": []},
    {"feita_em": EM, "id_veiculo": "A"},
    {"feita_em": EM, "stop_ids": ["P1"]},
    {"feita_em": "ontem", "id_veiculo": "A", "stop_ids": ["P1"]},
    {"feita_em": EM, "id_veiculo": "A", "stop_ids": ["P1"] * 81},
])
def test_pedido_malformado_da_422(cliente, corpo):
    assert cliente.post("/v1/previsoes", json=corpo).status_code == 422


# ---------- previsão em lote ----------

PEDIDOS_CSV = (
    "feita_em,id_veiculo,servico,stop_id,stop_name,chegada_prevista\r\n"
    f"{EM},A,100,P1,Ponto P1,\r\n{EM},B,100,P1,Ponto P1,\r\n{EM},A,100,P2,Ponto P2,\r\n{EM},SEM-GPS,100,P4,Ponto P4,\r\n"
)


def test_lote_devolve_o_csv_de_entrega_na_ordem_dos_pedidos(cliente, servico):
    resposta = cliente.post("/v1/previsoes/lote", content=PEDIDOS_CSV.encode())
    assert resposta.status_code == 200 and resposta.headers["content-type"].startswith("text/csv")
    linhas = [l.split(",") for l in resposta.text.strip().split("\r\n")]
    assert linhas[0] == ["feita_em", "id_veiculo", "stop_id", "chegada_prevista"]
    assert [l[1:3] for l in linhas[1:]] == [["A", "P1"], ["B", "P1"], ["A", "P2"], ["SEM-GPS", "P4"]]
    assert all(l[3].endswith("Z") for l in linhas[1:])


def test_lote_da_o_mesmo_resultado_que_a_geracao_do_csv(cliente, servico):
    pedidos = [{"feita_em": EM, "id_veiculo": v, "stop_id": s}
               for v, s in (("A", "P1"), ("B", "P1"), ("A", "P2"), ("SEM-GPS", "P4"))]
    esperado, _ = responder(pedidos, FROTA, Previsor(servico.roteiro))
    resposta = cliente.post("/v1/previsoes/lote", content=PEDIDOS_CSV.encode())
    assert [l.split(",") for l in resposta.text.strip().split("\r\n")[1:]] == esperado


def test_lote_e_a_rota_unitaria_dao_a_mesma_previsao(cliente):
    lote = cliente.post("/v1/previsoes/lote", content=PEDIDOS_CSV.encode()).text.strip().split("\r\n")[1:]
    unitario = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "A", "stop_ids": ["P1", "P2"]}).json()
    do_lote = [l.split(",")[3] for l in lote if l.split(",")[1] == "A"]
    assert do_lote == [p["chegada_prevista"] for p in unitario["previsoes"]]


def test_lote_aceita_arquivo_com_marca_de_ordem_de_bytes(cliente):
    assert cliente.post("/v1/previsoes/lote", content=b"\xef\xbb\xbf" + PEDIDOS_CSV.encode()).status_code == 200


@pytest.mark.parametrize("corpo", [b"", b"a,b,c\r\n1,2,3\r\n", b"feita_em,id_veiculo,stop_id\r\n",
                                   b"feita_em,id_veiculo,stop_id\r\nontem,A,P1\r\n"])
def test_lote_malformado_da_422(cliente, corpo):
    assert cliente.post("/v1/previsoes/lote", content=corpo).status_code == 422


# ---------- previsão por veículo e por ponto ----------

def test_proximos_pontos_do_veiculo_saem_da_posicao_dele(cliente):
    corpo = cliente.get("/v1/veiculos/A/previsoes", params={"em": EM}).json()
    assert corpo["shape_id"] == "reta" and corpo["percorrido_m"] == pytest.approx(500, abs=1)
    assert [p["stop_id"] for p in corpo["previsoes"]] == ["P1", "P2", "P3", "P4", "P5"]
    assert corpo["previsoes"][0]["stop_name"] == "Ponto P1"


def test_previsao_por_veiculo_bate_com_a_pergunta_do_desafio(cliente):
    por_veiculo = cliente.get("/v1/veiculos/A/previsoes", params={"em": EM}).json()["previsoes"]
    explicita = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "A",
                                                    "stop_ids": ["P1", "P2", "P3", "P4", "P5"]}).json()["previsoes"]
    assert [p["chegada_prevista"] for p in por_veiculo] == [p["chegada_prevista"] for p in explicita]


def test_quantos_limita_os_pontos_do_veiculo(cliente):
    corpo = cliente.get("/v1/veiculos/A/previsoes", params={"em": EM, "quantos": 2}).json()
    assert [p["stop_id"] for p in corpo["previsoes"]] == ["P1", "P2"]


def test_no_laco_o_ponto_repetido_aparece_uma_vez(cliente):
    corpo = cliente.get("/v1/veiculos/L/previsoes", params={"em": EM}).json()
    assert [p["stop_id"] for p in corpo["previsoes"]] == ["L1", "L2", "L3"]


@pytest.mark.parametrize("veiculo", ["NAO-EXISTE", "D", "E"])
def test_veiculo_sem_posicao_no_tracado_da_404(cliente, veiculo):
    assert cliente.get(f"/v1/veiculos/{veiculo}/previsoes", params={"em": EM}).status_code == 404


def test_ponto_mostra_os_onibus_a_caminho_em_ordem_de_chegada(cliente):
    corpo = cliente.get("/v1/pontos/P2/previsoes", params={"em": EM}).json()
    # C vem do outro sentido e está a 500 m; A está a 1.500 m; B, a 1.900 m.
    assert [c["id_veiculo"] for c in corpo["chegadas"]] == ["C", "A", "B"]
    chegadas = [c["chegada_prevista"] for c in corpo["chegadas"]]
    assert chegadas == sorted(chegadas)


def test_ponto_filtrado_por_linha_e_sentido_do_tracado(cliente):
    corpo = cliente.get("/v1/pontos/P2/previsoes", params={"em": EM, "servico": "100"}).json()
    por_id = {c["id_veiculo"]: c for c in corpo["chegadas"]}
    assert por_id["A"]["destino"] == "Leste" and por_id["A"]["pontos_a_frente"] == 2
    assert por_id["C"]["destino"] == "Oeste" and por_id["C"]["pontos_a_frente"] == 2


def test_previsao_no_ponto_bate_com_a_pergunta_do_desafio(cliente):
    no_ponto = {c["id_veiculo"]: c["chegada_prevista"]
                for c in cliente.get("/v1/pontos/P2/previsoes", params={"em": EM}).json()["chegadas"]}
    explicita = cliente.post("/v1/previsoes", json={"feita_em": EM, "id_veiculo": "A", "stop_ids": ["P1", "P2"]}).json()
    assert no_ponto["A"] == explicita["previsoes"][1]["chegada_prevista"]


def test_onibus_que_ja_passou_do_ponto_nao_aparece(cliente):
    corpo = cliente.get("/v1/pontos/P0/previsoes", params={"em": EM}).json()
    assert "A" not in {c["id_veiculo"] for c in corpo["chegadas"]}


def test_limite_corta_a_lista_de_chegadas(cliente):
    assert len(cliente.get("/v1/pontos/P2/previsoes", params={"em": EM, "limite": 1}).json()["chegadas"]) == 1


def test_ponto_inexistente_ou_fora_da_linha_da_404(cliente):
    assert cliente.get("/v1/pontos/X9/previsoes", params={"em": EM}).status_code == 404
    assert cliente.get("/v1/pontos/P2/previsoes", params={"em": EM, "servico": "200"}).status_code == 404


# ---------- instante da previsão ----------

def test_em_invalido_da_422_com_explicacao(cliente):
    resposta = cliente.get("/v1/veiculos", params={"servico": "100", "em": "ontem"})
    assert resposta.status_code == 422 and "ISO 8601" in resposta.json()["detail"]


def test_sem_em_e_sem_relogio_simulado_da_422(cliente, monkeypatch):
    monkeypatch.setattr(config, "RELOGIO_INICIAL", None)
    assert cliente.get("/v1/veiculos", params={"servico": "100"}).status_code == 422


def test_sem_em_vale_o_relogio_simulado(cliente, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(config, "RELOGIO_INICIAL", datetime.fromtimestamp(T0, timezone.utc))
    assert cliente.get("/v1/veiculos", params={"servico": "100"}).json()["em"] == EM


def test_em_com_fuso_e_convertido_para_utc(cliente):
    corpo = cliente.get("/v1/veiculos", params={"servico": "100", "em": "2026-01-03T11:10:00-03:00"}).json()
    assert corpo["em"] == EM


# ---------- serviço sem dados ----------

def test_sem_tabelas_as_rotas_de_dados_dao_503():
    def sem_dados():
        raise SemDados("tabelas ausentes: posicoes")
    app.dependency_overrides[obter_servico] = sem_dados
    try:
        resposta = TestClient(app).get("/v1/linhas")
        assert resposta.status_code == 503 and "posicoes" in resposta.json()["detail"]
    finally:
        app.dependency_overrides.clear()
