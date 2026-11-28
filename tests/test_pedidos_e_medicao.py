import csv

import pytest

from nucleo.medicao import ler_chegadas, medir
from nucleo.pedidos import COLUNAS_ENTREGA, agrupar, gravar, ler_pedidos, responder
from nucleo.previsao import Previsor
from nucleo.tempo import iso
from scripts.gerar_entregas import conferir

from .conftest import T0, registro

FEITA = iso(T0)


def _pedido(veiculo, stop_id, feita_em=FEITA):
    return {"feita_em": feita_em, "id_veiculo": veiculo, "servico": "100", "stop_id": stop_id,
            "stop_name": "", "chegada_prevista": ""}


# ---------- pedidos ----------

def test_agrupa_por_instante_e_veiculo_mantendo_a_ordem_dos_pontos():
    grupos = agrupar([_pedido("A", "P1"), _pedido("B", "P4"), _pedido("A", "P2"), _pedido("A", "P1", iso(T0 + 600))])
    assert grupos[(FEITA, "A")] == ["P1", "P2"]
    assert grupos[(FEITA, "B")] == ["P4"]
    assert grupos[(iso(T0 + 600), "A")] == ["P1"]


def test_ponto_repetido_no_grupo_entra_uma_vez():
    assert agrupar([_pedido("A", "P1"), _pedido("A", "P2"), _pedido("A", "P1")])[(FEITA, "A")] == ["P1", "P2"]


def test_leitura_mantem_identificadores_como_texto(tmp_path):
    caminho = tmp_path / "pedidos.csv"
    caminho.write_text("feita_em,id_veiculo,servico,stop_id,stop_name,chegada_prevista\n"
                       f"{FEITA},007,006,0012,Ponto,\n", encoding="utf-8")
    pedido = ler_pedidos(caminho)[0]
    assert (pedido["id_veiculo"], pedido["servico"], pedido["stop_id"]) == ("007", "006", "0012")


def test_responde_todo_pedido_na_ordem_do_arquivo(roteiro):
    pedidos = [_pedido("A", "P1"), _pedido("SEM-GPS", "P3"), _pedido("A", "P2")]
    linhas, origens = responder(pedidos, {"A": [registro(T0 - 10, 500)]}, Previsor(roteiro))
    assert [l[:3] for l in linhas] == [[FEITA, "A", "P1"], [FEITA, "SEM-GPS", "P3"], [FEITA, "A", "P2"]]
    assert all(l[3].endswith("Z") for l in linhas)
    assert origens == ["trechos", "regra", "trechos"]


def test_pedido_repetido_gera_uma_linha_so(roteiro):
    linhas, _ = responder([_pedido("A", "P1"), _pedido("A", "P1")], {}, Previsor(roteiro))
    assert len(linhas) == 1


def test_resposta_ignora_gps_que_ainda_nao_existia(roteiro):
    # O segundo registro foi recebido no minuto do pedido: não pode mudar a previsão.
    antes = [registro(T0 - 100, 200, recebido=T0 - 120)]
    depois = antes + [registro(T0 - 5, 900, recebido=T0)]
    previsor = Previsor(roteiro)
    assert responder([_pedido("A", "P1")], {"A": antes}, previsor) == responder([_pedido("A", "P1")], {"A": depois}, previsor)


def test_gravar_produz_o_formato_de_entrega(tmp_path):
    caminho = tmp_path / "saida.csv"
    gravar([[FEITA, "A", "P1", iso(T0 + 90)]], caminho)
    with open(caminho, newline="", encoding="utf-8") as f:
        linhas = list(csv.reader(f))
    assert linhas == [COLUNAS_ENTREGA, [FEITA, "A", "P1", "2026-01-03T14:11:30Z"]]


# ---------- medição ----------

def _linha(veiculo, stop_id, segundos_depois):
    return [FEITA, veiculo, stop_id, iso(T0 + segundos_depois) if segundos_depois is not None else ""]


def test_erro_de_ate_dois_minutos_e_acerto():
    pedidos = [_pedido("A", "P1"), _pedido("A", "P2"), _pedido("A", "P3")]
    chegadas = {("A", "P1"): [T0 + 300], ("A", "P2"): [T0 + 600], ("A", "P3"): [T0 + 900]}
    linhas = [_linha("A", "P1", 300 + 120), _linha("A", "P2", 600 - 121), _linha("A", "P3", 900)]
    m = medir(linhas, pedidos, chegadas)
    assert (m["n"], m["acertos"]) == (3, 2)
    assert m["nota"] == pytest.approx(66.67, abs=0.01)


def test_pedido_sem_chegada_observada_fica_fora_da_conta():
    m = medir([_linha("A", "P1", 100)], [_pedido("A", "P1")], {})
    assert m["n"] == 0 and m["nota"] == 0.0


def test_chegada_depois_de_vinte_minutos_fica_fora_da_conta():
    chegadas = {("A", "P1"): [T0 + 1200], ("A", "P2"): [T0 + 1201]}
    m = medir([_linha("A", "P1", 1200), _linha("A", "P2", 1201)], [_pedido("A", "P1"), _pedido("A", "P2")], chegadas)
    assert m["n"] == 1


def test_vale_a_primeira_chegada_depois_do_pedido():
    # Uma passagem anterior ao pedido e duas depois: conta a de T0+200.
    chegadas = {("A", "P1"): [T0 - 500, T0 + 200, T0 + 1000]}
    assert medir([_linha("A", "P1", 200)], [_pedido("A", "P1")], chegadas)["acertos"] == 1
    assert medir([_linha("A", "P1", 1000)], [_pedido("A", "P1")], chegadas)["acertos"] == 0


def test_chegada_no_instante_exato_do_pedido_nao_conta_como_futura():
    assert medir([_linha("A", "P1", 0)], [_pedido("A", "P1")], {("A", "P1"): [T0]})["n"] == 0


def test_previsao_em_branco_ou_ausente_conta_como_erro():
    pedidos = [_pedido("A", "P1"), _pedido("A", "P2")]
    chegadas = {("A", "P1"): [T0 + 100], ("A", "P2"): [T0 + 200]}
    m = medir([_linha("A", "P1", None)], pedidos, chegadas)
    assert (m["n"], m["acertos"]) == (2, 0)


def test_chave_repetida_na_entrega_vale_a_primeira():
    chegadas = {("A", "P1"): [T0 + 100]}
    m = medir([_linha("A", "P1", 900), _linha("A", "P1", 100)], [_pedido("A", "P1")], chegadas)
    assert m["acertos"] == 0


def test_linha_que_nao_esta_nos_pedidos_e_ignorada():
    chegadas = {("A", "P1"): [T0 + 100], ("Z", "P9"): [T0 + 100]}
    m = medir([_linha("A", "P1", 100), _linha("Z", "P9", 100)], [_pedido("A", "P1")], chegadas)
    assert (m["n"], m["acertos"]) == (1, 1)


def test_le_chegadas_com_e_sem_gzip(tmp_path):
    import gzip
    texto = "id_veiculo,servico,shape_id,direction_id,destino,stop_sequence,stop_id,stop_name,chegada_observada\n" \
            f"A,100,reta,0,Leste,1,P1,Ponto,{iso(T0 + 300)}\nA,100,reta,0,Leste,1,P1,Ponto,{iso(T0 + 100)}\n"
    simples = tmp_path / "c.csv"
    simples.write_text(texto, encoding="utf-8")
    comprimido = tmp_path / "c.csv.gz"
    with gzip.open(comprimido, "wt", encoding="utf-8") as f:
        f.write(texto)
    assert ler_chegadas(simples) == ler_chegadas(comprimido) == {("A", "P1"): [T0 + 100, T0 + 300]}


# ---------- conferência da entrega ----------

def _entrega(tmp_path, linhas, cabecalho=COLUNAS_ENTREGA):
    caminho = tmp_path / "entrega.csv"
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cabecalho)
        w.writerows(linhas)
    return caminho


PEDIDOS = [_pedido("A", "P1"), _pedido("A", "P2")]


def test_entrega_correta_nao_tem_problemas(tmp_path):
    assert conferir(_entrega(tmp_path, [_linha("A", "P1", 60), _linha("A", "P2", 120)]), PEDIDOS) == []


def test_conferencia_acusa_previsao_em_branco(tmp_path):
    problemas = conferir(_entrega(tmp_path, [_linha("A", "P1", 60), _linha("A", "P2", None)]), PEDIDOS)
    assert any("em branco" in p for p in problemas)


def test_conferencia_acusa_pedido_faltando(tmp_path):
    problemas = conferir(_entrega(tmp_path, [_linha("A", "P1", 60)]), PEDIDOS)
    assert any("faltam 1" in p for p in problemas)


def test_conferencia_acusa_linha_que_sobra(tmp_path):
    linhas = [_linha("A", "P1", 60), _linha("A", "P2", 120), _linha("Z", "P9", 60)]
    assert any("sobram 1" in p for p in conferir(_entrega(tmp_path, linhas), PEDIDOS))


def test_conferencia_acusa_previsao_anterior_ao_pedido(tmp_path):
    problemas = conferir(_entrega(tmp_path, [_linha("A", "P1", -30), _linha("A", "P2", 120)]), PEDIDOS)
    assert any("anteriores" in p for p in problemas)


def test_conferencia_acusa_cabecalho_errado(tmp_path):
    caminho = _entrega(tmp_path, [_linha("A", "P1", 60), _linha("A", "P2", 120)],
                       cabecalho=["feita_em", "id_veiculo", "stop_id", "previsao"])
    problemas = conferir(caminho, PEDIDOS)
    assert len(problemas) == 1 and "cabeçalho" in problemas[0]


def test_conferencia_acusa_horario_fora_de_utc(tmp_path):
    linhas = [[FEITA, "A", "P1", "2026-01-03T11:11:00-03:00"], _linha("A", "P2", 120)]
    assert any("UTC" in p for p in conferir(_entrega(tmp_path, linhas), PEDIDOS))
