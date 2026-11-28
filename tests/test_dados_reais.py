"""Testes com os dados da organização. São pulados quando data/bruto não está na máquina."""
import csv
import importlib.util
import sys

import pytest

from nucleo.gps import ler_gps
from nucleo.medicao import ler_chegadas, medir
from nucleo.pedidos import ler_pedidos, responder
from nucleo.previsao import Previsor
from nucleo.roteiro import Roteiro
from scripts.gerar_entregas import CASOS, conferir

from .conftest import BRUTO, MODELO, RAIZ, precisa

EXEMPLO = BRUTO / "exemplos" / "linha-629"
SCRIPT_ORGANIZACAO = BRUTO / "scripts" / "avaliar_previsao.py"
TRECHOS_SEM_2111 = RAIZ / "data" / "validacao" / "tempos_trecho_sem_2111.parquet"


@pytest.fixture(scope="module")
def exemplo_629():
    roteiro = Roteiro(MODELO / "tracado_pontos.parquet", MODELO / "tracado_vertices.parquet", TRECHOS_SEM_2111)
    pedidos = ler_pedidos(EXEMPLO / "pedidos-de-previsao.csv")
    linhas, _ = responder(pedidos, ler_gps(EXEMPLO / "gps.jsonl.gz"), Previsor(roteiro))
    return pedidos, linhas


@precisa(EXEMPLO, TRECHOS_SEM_2111)
def test_roteiro_real_confere_com_a_linha_629():
    roteiro = Roteiro(MODELO / "tracado_pontos.parquet", MODELO / "tracado_vertices.parquet")
    assert len(roteiro.tracados) == 961 and len(roteiro.por_servico) == 494
    ida = roteiro.tracados["pttw"]
    assert (ida.servico, ida.destino, len(ida.stop_ids)) == ("629", "Saens Peña", 102)
    assert ida.dist[-1] == pytest.approx(30130, abs=20)


@precisa(EXEMPLO, TRECHOS_SEM_2111)
def test_gps_real_da_629_tem_os_veiculos_esperados():
    gps = ler_gps(EXEMPLO / "gps.jsonl.gz")
    assert len(gps) == 35
    assert all(a.t < b.t for registros in gps.values() for a, b in zip(registros, registros[1:]))


@precisa(EXEMPLO, TRECHOS_SEM_2111)
def test_todo_pedido_da_629_recebe_previsao(exemplo_629):
    pedidos, linhas = exemplo_629
    assert len(linhas) == len(pedidos) == 1893
    assert all(l[3] for l in linhas)


@precisa(EXEMPLO, TRECHOS_SEM_2111)
def test_modelo_passa_da_regra_de_bolso_e_da_linha_de_base_na_629(exemplo_629):
    # Linha de base da organização: 45,2%. O modelo, sem ver o dia 21/11, tem de ficar bem acima.
    pedidos, linhas = exemplo_629
    m = medir(linhas, pedidos, ler_chegadas(EXEMPLO / "chegadas-observadas.csv"))
    assert m["n"] == 1158
    assert m["nota"] >= 75.0


@precisa(EXEMPLO, TRECHOS_SEM_2111, SCRIPT_ORGANIZACAO)
def test_nossa_medicao_da_o_mesmo_numero_que_o_script_da_organizacao(exemplo_629, tmp_path):
    pedidos, linhas = exemplo_629
    previsoes = tmp_path / "previsoes.csv"
    with open(previsoes, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["feita_em", "id_veiculo", "stop_id", "chegada_prevista"])
        w.writerows(linhas)
    spec = importlib.util.spec_from_file_location("avaliar_previsao_org", SCRIPT_ORGANIZACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    chegadas = EXEMPLO / "chegadas-observadas.csv"
    res, _, _ = modulo.avalia(str(previsoes), modulo.carrega_chegadas(str(chegadas)), str(EXEMPLO / "pedidos-de-previsao.csv"))
    deles = modulo.resumo(res)
    nosso = medir(linhas, pedidos, ler_chegadas(chegadas))
    assert (nosso["n"], nosso["acertos"]) == (deles["n"], deles["acertos"])
    assert nosso["nota"] == pytest.approx(deles["nota"])


@pytest.mark.parametrize("nome", list(CASOS))
def test_entrega_gravada_confere_com_os_pedidos_oficiais(nome):
    entrega, pedidos = RAIZ / "entregas" / nome, BRUTO / CASOS[nome]["pedidos"]
    if not entrega.exists() or not pedidos.exists():
        pytest.skip("entrega ou pedidos ausentes")
    assert conferir(entrega, ler_pedidos(pedidos)) == []


@pytest.mark.parametrize("nome,esperado", [("previsoes-caso-principal.csv", 42480), ("previsoes-caso-adicional.csv", 226)])
def test_entrega_tem_o_numero_de_pedidos_do_desafio(nome, esperado):
    entrega = RAIZ / "entregas" / nome
    if not entrega.exists():
        pytest.skip("entrega ausente")
    with open(entrega, newline="", encoding="utf-8") as f:
        assert sum(1 for _ in csv.DictReader(f)) == esperado
