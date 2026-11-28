import pytest

from nucleo.previsao import FOLGA_S, Previsor, casar_pontos
from nucleo.roteiro import REGRA_S_POR_PONTO, em_metros

from .conftest import T0, posicao, registro


# ---------- roteiro ----------

def test_metros_batem_com_a_posicao_de_brinquedo():
    x, y = em_metros(*posicao(1500, 300))
    assert x == pytest.approx(1500, abs=0.01) and y == pytest.approx(300, abs=0.01)


def test_tracados_e_indices_sao_carregados(roteiro):
    assert set(roteiro.tracados) == {"reta", "volta", "laco"}
    assert roteiro.por_servico["100"] == ["reta", "volta"]
    assert set(roteiro.por_ponto["P3"]) == {"reta", "volta"}
    assert roteiro.tracados["laco"].indices["L1"] == [1, 3]


def test_trecho_com_historico_usa_a_mediana(roteiro):
    reta = roteiro.tracados["reta"]
    assert reta.trecho_s[0] == 120 and reta.trecho_origem[0] == "trechos"
    assert reta.trecho_s[1] == 240 and reta.trecho_origem[1] == "trechos"


def test_trecho_sem_historico_usa_o_planejado_corrigido(roteiro):
    # Onde há histórico, o real soma 360 s contra 200 s planejados: razão 1,8.
    reta = roteiro.tracados["reta"]
    assert roteiro.razao_global == pytest.approx(1.8)
    assert reta.trecho_s[2] == pytest.approx(180) and reta.trecho_origem[2] == "planejado"


def test_trecho_com_poucas_amostras_nao_confia_no_historico(roteiro):
    reta = roteiro.tracados["reta"]
    assert reta.trecho_s[3] == pytest.approx(180) and reta.trecho_origem[3] == "planejado"


def test_tracado_sem_nenhum_dado_de_trecho_cai_na_regra_de_bolso(roteiro):
    laco = roteiro.tracados["laco"]
    assert list(laco.trecho_s) == [REGRA_S_POR_PONTO] * 4
    assert set(laco.trecho_origem) == {"regra"}


def test_tempo_acumulado_e_a_soma_dos_trechos(roteiro):
    reta = roteiro.tracados["reta"]
    assert list(reta.acumulado_s) == pytest.approx([0, 120, 360, 540, 720, 900])


def test_projecao_diz_metros_percorridos_e_distancia_ao_tracado(roteiro):
    percorrido, fora = roteiro.tracados["reta"].projetar(*posicao(1250, 40))
    assert percorrido == pytest.approx(1250, abs=0.5) and fora == pytest.approx(40, abs=0.5)


def test_projecao_respeita_o_intervalo_pedido(roteiro):
    percorrido, fora = roteiro.tracados["reta"].projetar(*posicao(1250), d_min=2000, d_max=3000)
    assert percorrido == pytest.approx(2000, abs=0.5) and fora == pytest.approx(750, abs=0.5)


def test_projecao_fora_do_desenho_devolve_none(roteiro):
    assert roteiro.tracados["reta"].projetar(*posicao(1250), d_min=9000, d_max=9500) is None


def test_no_sentido_contrario_a_distancia_cresce_para_o_oeste(roteiro):
    percorrido, _ = roteiro.tracados["volta"].projetar(*posicao(4200))
    assert percorrido == pytest.approx(800, abs=0.5)


# ---------- localizar os pontos pedidos ----------

def test_casa_pontos_em_sequencia(roteiro):
    assert casar_pontos(roteiro.tracados["reta"], ["P2", "P3", "P4"]) == [2, 3, 4]


def test_primeiro_ponto_fora_do_tracado_devolve_none(roteiro):
    assert casar_pontos(roteiro.tracados["reta"], ["X9", "P3"]) is None


def test_ponto_do_meio_desconhecido_fica_sem_posicao(roteiro):
    assert casar_pontos(roteiro.tracados["reta"], ["P1", "X9", "P2"]) == [1, None, 2]


def test_no_laco_escolhe_a_passagem_que_casa_mais_pontos(roteiro):
    laco = roteiro.tracados["laco"]
    assert casar_pontos(laco, ["L1", "L2"]) == [1, 2]
    assert casar_pontos(laco, ["L1", "L3"]) == [3, 4]


def test_no_laco_o_ponto_repetido_nao_volta_no_pedido(roteiro):
    # Os pedidos não repetem ponto: de L0 em diante vêm L1, L2 e L3, sem o segundo L1.
    assert casar_pontos(roteiro.tracados["laco"], ["L1", "L2", "L3"]) == [1, 2, 4]


# ---------- previsão ----------

@pytest.fixture
def previsor(roteiro):
    return Previsor(roteiro)


def test_sem_gps_vale_a_regra_de_bolso(previsor):
    saida = previsor.prever_grupo(T0, [], ["P1", "P2"])
    assert [p.chegada for p in saida] == [T0 + 78, T0 + 156]
    assert {p.origem for p in saida} == {"regra"}


def test_sem_pontos_devolve_lista_vazia(previsor):
    assert previsor.prever_grupo(T0, [registro(T0 - 10, 0)], []) == []


def test_ponto_que_nao_existe_em_nenhum_tracado_vale_a_regra(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500)], ["X9"])
    assert saida[0].origem == "regra" and saida[0].chegada == T0 + 78


def test_onibus_no_meio_do_trecho_leva_metade_do_tempo(previsor):
    # A 500 m de P1, num trecho de 1.000 m que leva 120 s: faltam 60 s.
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500)], ["P1"])
    assert saida[0].chegada == pytest.approx(T0 - 10 + 60, abs=0.1)
    assert saida[0].origem == "trechos"


def test_pontos_seguintes_somam_os_trechos(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500)], ["P1", "P2", "P3"])
    base = T0 - 10 + 60
    assert [p.chegada for p in saida] == pytest.approx([base, base + 240, base + 240 + 180], abs=0.1)
    assert [p.origem for p in saida] == ["trechos", "trechos", "planejado"]


def test_a_conta_parte_do_horario_do_gps_e_nao_do_instante_do_pedido(previsor):
    cedo = previsor.prever_grupo(T0, [registro(T0 - 5, 500)], ["P1", "P2"])
    tarde = previsor.prever_grupo(T0, [registro(T0 - 45, 500, recebido=T0 - 60)], ["P1", "P2"])
    assert cedo[1].chegada - tarde[1].chegada == pytest.approx(40, abs=0.1)


def test_previsao_nunca_fica_antes_do_instante_do_pedido(previsor):
    # GPS de 4 minutos atrás, quase em P1: a conta daria um horário já passado.
    saida = previsor.prever_grupo(T0, [registro(T0 - 240, 990, recebido=T0 - 300)], ["P1"])
    assert saida[0].chegada == T0 + FOLGA_S


def test_gps_longe_do_tracado_assume_meio_do_trecho(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 900, norte_m=400)], ["P1"])
    assert saida[0].chegada == pytest.approx(T0 - 10 + 60, abs=0.1)


def test_antes_do_primeiro_ponto_do_tracado_nao_ha_trecho_medido(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, -250)], ["P0", "P1"])
    assert saida[0].origem == "regra"
    assert saida[0].chegada == T0 + FOLGA_S
    # O trecho P0→P1 leva 120 s, contados a partir do horário do GPS.
    assert saida[1].chegada == pytest.approx(T0 - 10 + 120, abs=0.1)


def test_tracado_errado_no_gps_e_corrigido_pelos_pontos_pedidos(previsor):
    # O veículo diz "reta", mas os pontos pedidos estão em ordem do sentido contrário.
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 3500, shape_id="reta")], ["P3", "P2"])
    assert len(saida) == 2 and saida[1].chegada > saida[0].chegada
    assert saida[0].origem != "trechos"     # o sentido contrário não tem histórico no brinquedo


def test_veiculo_sem_tracado_usa_a_linha_para_achar_o_roteiro(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500, shape_id="")], ["P1", "P2"])
    assert saida[0].chegada == pytest.approx(T0 - 10 + 60, abs=0.1)


def test_veiculo_sem_tracado_e_sem_linha_acha_o_roteiro_pelo_ponto(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500, shape_id="", servico="")], ["P1", "P2"])
    assert saida[1].chegada - saida[0].chegada == pytest.approx(240, abs=0.1)


def test_ponto_desconhecido_no_meio_avanca_pela_regra(previsor):
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 500)], ["P1", "X9", "P2"])
    assert saida[1].chegada - saida[0].chegada == pytest.approx(REGRA_S_POR_PONTO, abs=0.1)
    assert saida[1].origem == "regra"


def test_sempre_ha_uma_previsao_por_ponto_e_em_ordem_crescente(previsor):
    pontos = ["P1", "P2", "P3", "P4", "P5"]
    saida = previsor.prever_grupo(T0, [registro(T0 - 10, 100)], pontos)
    chegadas = [p.chegada for p in saida]
    assert len(saida) == len(pontos) and chegadas == sorted(chegadas)


def test_usa_o_ultimo_registro_e_nao_os_anteriores(previsor):
    registros = [registro(T0 - 120, 100, recebido=T0 - 180), registro(T0 - 10, 750)]
    saida = previsor.prever_grupo(T0, registros, ["P1"])
    assert saida[0].chegada == pytest.approx(T0 - 10 + 30, abs=0.1)
