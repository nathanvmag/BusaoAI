"""Passagens por ponto e detector de eventos, no roteiro de brinquedo.

No traçado "reta" os pontos P0 a P5 ficam a cada 1.000 m. Os tempos típicos
acumulados são 0, 120, 360, 540, 720 e 900 s.
"""
import csv

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.servico import Servico, obter_servico
from nucleo import eventos as ev
from nucleo.passagens import passagens, passagens_do_veiculo
from nucleo.posicoes import GpsEmMemoria, gravar_posicoes
from nucleo.tempo import iso

from .conftest import BRUTO, MODELO, RAIZ, T0, montar_roteiro, precisa, registro


def passa_em_p1(t, **extra):
    """Dois registros que fazem o veículo cruzar P1 (1.000 m) exatamente em t."""
    return [registro(t - 30, 500, **extra), registro(t + 30, 1500, **extra)]


# ---------- passagens ----------

def test_instante_da_passagem_e_interpolado_entre_dois_registros(roteiro):
    ps = passagens_do_veiculo(roteiro, "A", [registro(T0, 500), registro(T0 + 60, 1500)])
    assert [(p.stop_id, p.indice) for p in ps] == [("P1", 1)]
    assert ps[0].t == pytest.approx(T0 + 30, abs=0.1)


def test_dois_pontos_entre_dois_registros_ganham_passagem(roteiro):
    ps = passagens_do_veiculo(roteiro, "A", [registro(T0, 800), registro(T0 + 60, 2200)])
    assert [p.stop_id for p in ps] == ["P1", "P2"]
    assert ps[0].t < ps[1].t


def test_intervalo_longo_entre_registros_nao_gera_passagem(roteiro):
    assert passagens_do_veiculo(roteiro, "A", [registro(T0, 500), registro(T0 + 91, 1500)]) == []


def test_salto_grande_demais_nao_gera_passagem(roteiro):
    assert passagens_do_veiculo(roteiro, "A", [registro(T0, 500), registro(T0 + 60, 2100)]) == []


def test_registro_fora_do_tracado_interrompe_a_sequencia(roteiro):
    registros = [registro(T0, 500), registro(T0 + 30, 900, norte_m=200), registro(T0 + 60, 1500)]
    assert passagens_do_veiculo(roteiro, "A", registros) == []


def test_ponto_conta_uma_vez_por_volta(roteiro):
    # Avança, recua 200 m (ruído de GPS) e avança de novo: P1 conta uma vez só.
    registros = [registro(T0, 900), registro(T0 + 20, 1100), registro(T0 + 40, 900), registro(T0 + 60, 1100)]
    assert [p.stop_id for p in passagens_do_veiculo(roteiro, "A", registros)] == ["P1"]


def test_recuo_grande_comeca_outra_volta(roteiro):
    registros = [registro(T0, 900), registro(T0 + 20, 1100), registro(T0 + 40, 500),
                 registro(T0 + 60, 900), registro(T0 + 80, 1100)]
    assert [p.stop_id for p in passagens_do_veiculo(roteiro, "A", registros)] == ["P1", "P1"]


def test_troca_de_tracado_separa_as_sequencias(roteiro):
    registros = [registro(T0, 500), registro(T0 + 40, 1500, shape_id="volta"), registro(T0 + 80, 500, shape_id="volta")]
    ps = passagens_do_veiculo(roteiro, "A", registros)
    assert [(p.shape_id, p.stop_id) for p in ps] == [("volta", "P1")]


def test_tracado_desconhecido_e_ignorado(roteiro):
    assert passagens_do_veiculo(roteiro, "A", [registro(T0, 500, shape_id="xxxx"), registro(T0 + 60, 1500, shape_id="xxxx")]) == []


def test_passagens_de_varios_veiculos_saem_em_ordem_de_horario(roteiro):
    ps = passagens(roteiro, {"B": passa_em_p1(T0 + 500), "A": passa_em_p1(T0 + 100)})
    assert [p.id_veiculo for p in ps] == ["A", "B"]


# ---------- registros de uma linha ----------

def test_registros_da_linha_respeitam_corte_janela_e_linha():
    fonte = GpsEmMemoria({
        "A": [registro(T0 - 4000, 0), registro(T0 - 100, 500, recebido=T0 - 120), registro(T0 - 5, 900, recebido=T0)],
        "B": [registro(T0 - 100, 500, servico="200", recebido=T0 - 120)],
    })
    da_linha = fonte.da_linha("100", T0, 3600)
    assert list(da_linha) == ["A"] and [r.t for r in da_linha["A"]] == [T0 - 100]


# ---------- intervalos, comboio e buraco ----------

def frota(horarios):
    return {f"V{i}": passa_em_p1(T0 + t) for i, t in enumerate(horarios)}


def test_resumo_mede_no_ponto_com_mais_passagens(roteiro):
    r = ev.resumo_de_intervalos(roteiro, "100", frota([0, 600, 1200, 1800]))[0]
    assert (r["stop_id"], r["passagens"], r["mediana_s"]) == ("P1", 4, pytest.approx(600, abs=0.5))
    assert (r["comboios"], r["buracos"]) == (0, 0)


def test_dois_veiculos_com_menos_de_dois_minutos_sao_comboio(roteiro):
    eventos = ev.detectar(roteiro, "100", frota([0, 600, 1200, 1260, 1800]), T0 + 1900)
    comboios = [e for e in eventos if e.tipo == "comboio"]
    assert len(comboios) == 1
    e = comboios[0]
    assert (e.id_veiculo, e.stop_id, e.modelo_detector) == ("V3", "P1", ev.MODELO_INTERVALO)
    assert e.detectado_em == pytest.approx(T0 + 1260, abs=0.5)
    assert "V2" in e.evidencia and "V3" in e.evidencia
    assert e.confianca == pytest.approx(0.55 + 0.30 * 0.5, abs=0.01)


def test_intervalo_exatamente_no_limite_nao_e_comboio(roteiro):
    eventos = ev.detectar(roteiro, "100", frota([0, 600, 1200, 1320, 1800]), T0 + 1900)
    assert [e for e in eventos if e.tipo == "comboio"] == []


def test_intervalo_maior_que_o_dobro_da_mediana_e_buraco(roteiro):
    eventos = ev.detectar(roteiro, "100", frota([0, 300, 600, 900, 2400]), T0 + 2500)
    buracos = [e for e in eventos if e.tipo == "buraco"]
    assert len(buracos) == 1
    e = buracos[0]
    # Fica detectável quando o intervalo passa do dobro da mediana: 900 + 2 x 300.
    assert e.detectado_em == pytest.approx(T0 + 900 + 600, abs=1)
    assert e.id_veiculo == "" and e.stop_id == "P1"
    assert "25 min" in e.descricao and "5,0 min" in e.descricao


def test_buraco_ainda_aberto_e_detectado_sem_esperar_o_proximo_onibus(roteiro):
    carros = frota([0, 300, 600, 900])
    assert [e.tipo for e in ev.detectar(roteiro, "100", carros, T0 + 900 + 500)] == []
    abertos = ev.detectar(roteiro, "100", carros, T0 + 900 + 1000)
    assert [e.tipo for e in abertos] == ["buraco"]
    assert "Nenhum veículo" in abertos[0].descricao
    assert abertos[0].detectado_em <= T0 + 900 + 1000


def test_com_poucas_passagens_nao_ha_evento_de_intervalo(roteiro):
    assert ev.detectar(roteiro, "100", frota([0, 30, 3000]), T0 + 3100) == []


def test_buraco_fechado_e_aberto_do_mesmo_intervalo_nao_duplicam(roteiro):
    eventos = ev.detectar(roteiro, "100", frota([0, 300, 600, 900, 2400]), T0 + 2500)
    assert len({e.id_evento for e in eventos}) == len(eventos)


# ---------- desvio ----------

def fora_do_tracado(inicio, quantos=6, passo=48, norte=500):
    return [registro(inicio + k * passo, 1500 + 50 * k, norte_m=norte) for k in range(quantos)]


def test_veiculo_que_sai_do_tracado_e_volta_e_desvio(roteiro):
    registros = [registro(T0, 1000)] + fora_do_tracado(T0 + 30) + [registro(T0 + 330, 2500)]
    eventos = ev.detectar(roteiro, "100", {"A": registros}, T0 + 400)
    assert [e.tipo for e in eventos] == ["desvio"]
    e = eventos[0]
    assert e.id_veiculo == "A" and e.stop_id == "P2" and e.modelo_detector == ev.MODELO_DESVIO
    assert "voltou ao traçado" in e.descricao and "500 m" in e.descricao
    assert e.detectado_em == pytest.approx(T0 + 30 + ev.DESVIO_MIN_S)
    assert e.confianca == pytest.approx(0.45 + 0.03 * 1 + 0.15, abs=0.01)


def test_desvio_sem_volta_tem_confianca_menor(roteiro):
    registros = [registro(T0, 1000)] + fora_do_tracado(T0 + 30)
    e = ev.detectar(roteiro, "100", {"A": registros}, T0 + 400)[0]
    assert "Não voltou" in e.descricao and e.confianca == pytest.approx(0.48, abs=0.01)


def test_veiculo_que_nunca_esteve_no_tracado_nao_e_desvio(roteiro):
    assert ev.detectar(roteiro, "100", {"A": fora_do_tracado(T0)}, T0 + 400) == []


def test_saida_curta_do_tracado_nao_e_desvio(roteiro):
    registros = [registro(T0, 1000)] + fora_do_tracado(T0 + 30, quantos=4, passo=40) + [registro(T0 + 200, 2000)]
    assert ev.detectar(roteiro, "100", {"A": registros}, T0 + 400) == []


def test_muito_longe_do_tracado_nao_e_tratado_como_desvio(roteiro):
    registros = [registro(T0, 1000)] + fora_do_tracado(T0 + 30, norte=4000)
    assert ev.detectar(roteiro, "100", {"A": registros}, T0 + 400) == []


# ---------- atraso ----------

def test_veiculo_que_leva_o_dobro_do_tipico_esta_atrasado(roteiro):
    # De 1.000 m a 3.000 m o típico é 420 s. Levou 840 s.
    em = T0 + 900
    registros = [registro(em - 850, 1000), registro(em - 430, 2000), registro(em - 10, 3000)]
    eventos = ev.detectar(roteiro, "100", {"A": registros}, em)
    assert [e.tipo for e in eventos] == ["atraso"]
    e = eventos[0]
    assert e.id_veiculo == "A" and e.stop_id == "P4" and e.modelo_detector == ev.MODELO_ATRASO
    assert e.confianca == pytest.approx(0.50 + 0.20 * 0.5, abs=0.01)
    assert "14 min" in e.descricao and "7,0 min" in e.descricao


def test_veiculo_no_ritmo_tipico_nao_esta_atrasado(roteiro):
    em = T0 + 900
    registros = [registro(em - 430, 1000), registro(em - 220, 2000), registro(em - 10, 3000)]
    assert ev.detectar(roteiro, "100", {"A": registros}, em) == []


def test_espera_no_terminal_nao_e_atraso(roteiro):
    em = T0 + 900
    registros = [registro(em - 850, 100), registro(em - 430, 100), registro(em - 10, 1000)]
    assert ev.detectar(roteiro, "100", {"A": registros}, em) == []


def test_veiculo_sem_gps_recente_nao_gera_atraso(roteiro):
    em = T0 + 2000
    registros = [registro(T0, 1000), registro(T0 + 840, 3000)]
    assert ev.detectar(roteiro, "100", {"A": registros}, em) == []


# ---------- identificadores e formato ----------

def test_identificador_e_estavel_e_unico(roteiro):
    carros = frota([0, 600, 1200, 1260, 1800])
    a = ev.detectar(roteiro, "100", carros, T0 + 1900)
    b = ev.detectar(roteiro, "100", carros, T0 + 1900)
    assert [e.id_evento for e in a] == [e.id_evento for e in b]
    assert all(e.id_evento.startswith("ev-") and len(e.id_evento) == 13 for e in a)


def test_eventos_saem_em_ordem_de_deteccao(roteiro):
    eventos = ev.detectar(roteiro, "100", frota([0, 300, 360, 600, 900, 2400]), T0 + 2500)
    tempos = [e.detectado_em for e in eventos]
    assert len(eventos) >= 2 and tempos == sorted(tempos)


def test_linha_do_csv_segue_o_modelo_da_organizacao(roteiro):
    e = ev.detectar(roteiro, "100", frota([0, 600, 1200, 1260, 1800]), T0 + 1900)[0]
    linha = ev.para_csv(e)
    assert len(linha) == len(ev.COLUNAS_CSV) == 10
    assert ev.COLUNAS_CSV == ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id",
                              "descricao", "evidencia", "confianca", "modelo_detector"]
    assert linha[1] == iso(e.detectado_em) and 0.0 <= float(linha[8]) <= 1.0


# ---------- rotas ----------

@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("eventos")
    montar_roteiro(pasta)
    gravar_posicoes(frota([0, 600, 1200, 1260, 1800]), pasta / "posicoes.parquet")
    servico = Servico(pasta / "tracado_pontos.parquet", pasta / "tracado_vertices.parquet",
                      pasta / "tempos_trecho.parquet", pasta / "posicoes.parquet")
    app.dependency_overrides[obter_servico] = lambda: servico
    yield TestClient(app)
    app.dependency_overrides.clear()


EM = iso(T0 + 1900)


def test_rota_de_eventos_devolve_candidatos_com_evidencia(cliente):
    corpo = cliente.get("/v1/eventos", params={"servico": "100", "em": EM}).json()
    assert [e["tipo"] for e in corpo["eventos"]] == ["comboio"]
    e = corpo["eventos"][0]
    assert e["stop_id"] == "P1" and e["evidencia"] and 0 <= e["confianca"] <= 1 and e["shape_id"] == "reta"


def test_rota_de_eventos_so_ve_o_que_ja_tinha_acontecido(cliente):
    corpo = cliente.get("/v1/eventos", params={"servico": "100", "em": iso(T0 + 1250)}).json()
    assert corpo["eventos"] == []


def test_rota_de_eventos_filtra_por_tipo_e_confianca(cliente):
    assert cliente.get("/v1/eventos", params={"servico": "100", "em": EM, "tipo": "buraco"}).json()["eventos"] == []
    assert cliente.get("/v1/eventos", params={"servico": "100", "em": EM, "confianca_min": 0.99}).json()["eventos"] == []


def test_rota_de_eventos_recusa_tipo_e_linha_invalidos(cliente):
    assert cliente.get("/v1/eventos", params={"servico": "100", "em": EM, "tipo": "furacao"}).status_code == 422
    assert cliente.get("/v1/eventos", params={"servico": "999", "em": EM}).status_code == 404
    assert cliente.get("/v1/eventos", params={"em": EM}).status_code == 422


def test_rota_de_intervalos_resume_cada_sentido(cliente):
    corpo = cliente.get("/v1/linhas/100/intervalos", params={"em": EM}).json()
    assert len(corpo["sentidos"]) == 1
    s = corpo["sentidos"][0]
    assert (s["stop_id"], s["passagens"], s["comboios"], s["buracos"]) == ("P1", 5, 1, 0)
    assert s["mediana_s"] == pytest.approx(570, abs=1)


def test_rota_de_passagens_lista_quem_passou_e_o_intervalo(cliente):
    corpo = cliente.get("/v1/pontos/P1/passagens", params={"servico": "100", "em": EM}).json()
    reta = next(s for s in corpo["sentidos"] if s["shape_id"] == "reta")
    assert [p["id_veiculo"] for p in reta["passagens"]] == ["V0", "V1", "V2", "V3", "V4"]
    assert reta["passagens"][0]["intervalo_s"] is None
    assert [p["intervalo_s"] for p in reta["passagens"][1:]] == pytest.approx([600, 600, 60, 540], abs=0.5)


def test_rota_de_passagens_recusa_ponto_fora_da_linha(cliente):
    assert cliente.get("/v1/pontos/L1/passagens", params={"servico": "100", "em": EM}).status_code == 404


# ---------- conferência com os dados da organização ----------

EXEMPLOS = BRUTO / "exemplos"
TRECHOS = MODELO / "tempos_trecho.parquet"


@pytest.fixture(scope="module")
def roteiro_real():
    from nucleo.roteiro import Roteiro
    return Roteiro(MODELO / "tracado_pontos.parquet", MODELO / "tracado_vertices.parquet", TRECHOS)


@precisa(EXEMPLOS / "linha-629" / "gps.jsonl.gz", TRECHOS)
def test_passagens_reproduzem_as_chegadas_observadas_da_organizacao(roteiro_real):
    from collections import defaultdict
    from nucleo.gps import ler_gps
    from nucleo.tempo import epoch
    pasta = EXEMPLOS / "linha-629"
    nossas = passagens(roteiro_real, ler_gps(pasta / "gps.jsonl.gz"))
    oficiais = defaultdict(list)
    with open(pasta / "chegadas-observadas.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            oficiais[(r["id_veiculo"], r["shape_id"], r["stop_id"])].append(epoch(r["chegada_observada"]))
    total = sum(len(v) for v in oficiais.values())
    diferencas, usadas = [], defaultdict(set)
    for p in nossas:
        chave = (p.id_veiculo, p.shape_id, p.stop_id)
        candidatas = [(abs(x - p.t), i) for i, x in enumerate(oficiais.get(chave, [])) if i not in usadas[chave]]
        if candidatas and min(candidatas)[0] <= 60:
            d, i = min(candidatas)
            usadas[chave].add(i)
            diferencas.append(d)
    assert total == 1436
    assert len(diferencas) / total >= 0.985                     # reproduz quase todas
    assert sorted(diferencas)[len(diferencas) // 2] < 1.0       # e no mesmo segundo


# Números publicados nos guias dos exemplos: (linha, destino, ponto, passagens, mediana em min, comboios, buracos).
GUIAS = [
    ("629", "Saens Peña", "José Sombra", 15, 5.4, 0, 0),
    ("557", "Copacabana", "Praça Serzedelo Corrêa", 17, 3.2, 5, 6),
    ("867", "Barra de Guaratiba", "Clínica da Família Agenor de Miranda Araújo Neto", 6, 10.5, 0, 0),
    ("867", "Terminal Campo Grande", "Terminal Mato Alto: Norte :: Sentido Campo Grande", 14, 1.3, 8, 4),
]


@pytest.mark.parametrize("linha,destino,ponto,n,mediana,comboios,buracos", GUIAS)
def test_intervalos_batem_com_o_guia_da_organizacao(roteiro_real, linha, destino, ponto, n, mediana, comboios, buracos):
    from nucleo.gps import ler_gps
    arquivo = EXEMPLOS / f"linha-{linha}" / "gps.jsonl.gz"
    if not arquivo.exists():
        pytest.skip("exemplo ausente")
    resumo = ev.resumo_de_intervalos(roteiro_real, linha, ler_gps(arquivo))
    r = next(x for x in resumo if x["destino"] == destino)
    assert (r["stop_name"], r["passagens"], r["comboios"], r["buracos"]) == (ponto, n, comboios, buracos)
    assert round(r["mediana_s"] / 60, 1) == mediana


@precisa(RAIZ / "entregas" / "eventos.csv")
def test_eventos_entregues_seguem_o_modelo():
    with open(RAIZ / "entregas" / "eventos.csv", newline="", encoding="utf-8") as f:
        leitor = csv.DictReader(f)
        assert leitor.fieldnames == ev.COLUNAS_CSV
        linhas = list(leitor)
    assert len(linhas) > 100
    assert len({l["id_evento"] for l in linhas}) == len(linhas)
    assert {l["tipo"] for l in linhas} <= {"comboio", "buraco", "desvio", "atraso"}
    assert all(0.0 <= float(l["confianca"]) <= 1.0 for l in linhas)
    assert all(l["descricao"] and l["evidencia"] and l["modelo_detector"] for l in linhas)
    assert all(l["detectado_em"].endswith("Z") for l in linhas)
    # Nada detectado depois do instante em que o detector rodou em cada sábado.
    assert all(l["detectado_em"] <= "2026-01-03T14:10:00Z" or "2026-01-10" in l["detectado_em"] for l in linhas)
    assert all(l["detectado_em"] <= "2026-01-10T14:10:00Z" for l in linhas)
