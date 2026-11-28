"""Assinaturas: acompanhar, listar, deixar de acompanhar e saber quem acompanha uma linha."""
import pytest

from agente.registro import Registro
from api.assinaturas import MAX_POR_USUARIO, Assinaturas, LimiteDeAssinaturas


@pytest.fixture
def assinaturas():
    return Assinaturas(":memory:")


def test_adicionar_e_listar(assinaturas):
    assert assinaturas.adicionar("wa:1", "371", "P1", agora=1) == {"servico": "371", "stop_id": "P1",
                                                                     "ja_acompanhava": False}
    assinaturas.adicionar("wa:1", "006", agora=2)
    assert assinaturas.listar("wa:1") == [{"servico": "371", "stop_id": "P1"}, {"servico": "006", "stop_id": None}]


def test_linha_fica_como_texto_com_os_zeros(assinaturas):
    assinaturas.adicionar("wa:1", "006")
    assert assinaturas.listar("wa:1")[0]["servico"] == "006"


def test_adicionar_de_novo_nao_duplica_e_atualiza_o_ponto(assinaturas):
    assinaturas.adicionar("wa:1", "371", "P1")
    assert assinaturas.adicionar("wa:1", "371", "P2")["ja_acompanhava"] is True
    assert assinaturas.listar("wa:1") == [{"servico": "371", "stop_id": "P2"}]


def test_adicionar_de_novo_sem_ponto_mantem_o_ponto_que_havia(assinaturas):
    assinaturas.adicionar("wa:1", "371", "P1")
    assert assinaturas.adicionar("wa:1", "371")["stop_id"] == "P1"
    assert assinaturas.listar("wa:1") == [{"servico": "371", "stop_id": "P1"}]


def test_remover(assinaturas):
    assinaturas.adicionar("wa:1", "371")
    assinaturas.adicionar("wa:1", "629")
    assert assinaturas.remover("wa:1", "371") is True
    assert assinaturas.remover("wa:1", "371") is False
    assert assinaturas.listar("wa:1") == [{"servico": "629", "stop_id": None}]


def test_cada_pessoa_tem_a_sua_lista(assinaturas):
    assinaturas.adicionar("wa:1", "371")
    assinaturas.adicionar("web:abc", "629")
    assinaturas.remover("web:abc", "371")          # não mexe na lista do outro
    assert assinaturas.listar("wa:1") == [{"servico": "371", "stop_id": None}]
    assert assinaturas.listar("web:abc") == [{"servico": "629", "stop_id": None}]
    assert assinaturas.listar("web:ninguem") == []


def test_assinantes_de_uma_linha(assinaturas):
    assinaturas.adicionar("wa:1", "371", "P1", agora=1)
    assinaturas.adicionar("web:abc", "371", agora=2)
    assinaturas.adicionar("wa:2", "629", agora=3)
    assert assinaturas.assinantes("371") == [{"usuario": "wa:1", "stop_id": "P1"},
                                             {"usuario": "web:abc", "stop_id": None}]
    assert assinaturas.assinantes("999") == []


def test_espacos_sao_ignorados(assinaturas):
    assinaturas.adicionar(" wa:1 ", " 371 ", " P1 ")
    assert assinaturas.listar("wa:1") == [{"servico": "371", "stop_id": "P1"}]


@pytest.mark.parametrize("usuario, servico", [("", "371"), ("wa:1", ""), (None, "371"), ("wa:1", "  ")])
def test_usuario_e_linha_sao_obrigatorios(assinaturas, usuario, servico):
    with pytest.raises(ValueError):
        assinaturas.adicionar(usuario, servico)


def test_limite_por_pessoa(assinaturas):
    for i in range(MAX_POR_USUARIO):
        assinaturas.adicionar("wa:1", str(i))
    with pytest.raises(LimiteDeAssinaturas):
        assinaturas.adicionar("wa:1", "mais-uma")
    assinaturas.adicionar("wa:1", "0", "P1")       # atualizar uma que já existe continua valendo
    assinaturas.adicionar("wa:2", "371")           # o limite é por pessoa


def test_mesmo_arquivo_do_registro_e_sobrevive_a_reabrir(tmp_path):
    caminho = tmp_path / "estado" / "busao.sqlite"
    Registro(caminho)
    Assinaturas(caminho).adicionar("wa:1", "371", "P1")
    assert Assinaturas(caminho).listar("wa:1") == [{"servico": "371", "stop_id": "P1"}]
    assert Registro(caminho).triagens() == []      # as tabelas do registro continuam lá
