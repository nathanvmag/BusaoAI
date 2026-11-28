import gzip
import json
import lzma

import pytest

from nucleo.gps import ATRASO_MAX_S, disponiveis, ler_gps, registro_valido
from nucleo.tempo import epoch, iso

from .conftest import T0, posicao, registro


# ---------- horários ----------

def test_epoch_le_iso_com_z():
    assert epoch("2026-01-03T14:10:00Z") == T0


def test_epoch_respeita_o_fuso_informado():
    assert epoch("2026-01-03T11:10:00-03:00") == T0


def test_epoch_sem_fuso_e_tratado_como_utc():
    assert epoch("2026-01-03T14:10:00") == T0


def test_epoch_aceita_segundos_e_milissegundos():
    assert epoch(T0) == T0
    assert epoch(str(int(T0 * 1000))) == T0


def test_iso_devolve_utc_arredondado_ao_segundo():
    assert iso(T0) == "2026-01-03T14:10:00Z"
    assert iso(T0 + 0.6) == "2026-01-03T14:10:01Z"


def test_ida_e_volta_preserva_o_instante():
    assert epoch(iso(T0 + 3725)) == T0 + 3725


# ---------- limpeza de um registro ----------

def _bruto(**mudancas):
    lat, lon = posicao(0)
    base = {"id_veiculo": "A1", "latitude": lat, "longitude": lon, "datetime": iso(T0 - 20),
            "shape_id": "reta", "servico": "006"}
    base.update(mudancas)
    return base


def test_registro_bom_e_aceito_e_mantem_a_linha_como_texto():
    r = registro_valido(_bruto(), T0)
    assert r.t == T0 - 20 and r.servico == "006" and r.shape_id == "reta" and r.recebido == T0


@pytest.mark.parametrize("campo", ["latitude", "longitude", "datetime", "id_veiculo"])
def test_registro_sem_campo_essencial_e_descartado(campo):
    assert registro_valido(_bruto(**{campo: None}), T0) is None


def test_registro_fora_do_municipio_e_descartado():
    assert registro_valido(_bruto(latitude=-23.55, longitude=-46.63), T0) is None    # São Paulo
    assert registro_valido(_bruto(latitude=0.0, longitude=0.0), T0) is None


def test_relogio_com_tres_horas_de_diferenca_e_descartado():
    assert registro_valido(_bruto(datetime=iso(T0 - 3 * 3600)), T0) is None
    assert registro_valido(_bruto(datetime=iso(T0 + 3 * 3600)), T0) is None


def test_registro_antigo_reenviado_e_descartado_no_limite():
    assert registro_valido(_bruto(datetime=iso(T0 - ATRASO_MAX_S)), T0) is not None
    assert registro_valido(_bruto(datetime=iso(T0 - ATRASO_MAX_S - 1)), T0) is None


def test_tracado_e_linha_vazios_viram_texto_vazio():
    r = registro_valido(_bruto(shape_id=None, servico=None), T0)
    assert r.shape_id == "" and r.servico == ""


def test_coordenada_que_nao_e_numero_e_descartada():
    assert registro_valido(_bruto(latitude="abc"), T0) is None


# ---------- leitura de arquivo ----------

def _minuto(recebido, *registros):
    return json.dumps({"minuto_utc": iso(recebido), "registros": list(registros)})


def _arquivo(tmp_path, nome, linhas):
    caminho = tmp_path / nome
    texto = "\n".join(linhas) + "\n"
    if nome.endswith(".gz"):
        with gzip.open(caminho, "wt", encoding="utf-8") as f:
            f.write(texto)
    elif nome.endswith(".xz"):
        with lzma.open(caminho, "wt", encoding="utf-8") as f:
            f.write(texto)
    else:
        caminho.write_text(texto, encoding="utf-8")
    return caminho


@pytest.mark.parametrize("nome", ["gps.jsonl", "gps.jsonl.gz", "gps.jsonl.xz"])
def test_le_os_tres_formatos(tmp_path, nome):
    caminho = _arquivo(tmp_path, nome, [_minuto(T0, _bruto())])
    assert len(ler_gps(caminho)["A1"]) == 1


def test_registros_saem_em_ordem_de_horario_mesmo_chegando_fora_de_ordem(tmp_path):
    caminho = _arquivo(tmp_path, "gps.jsonl", [
        _minuto(T0, _bruto(datetime=iso(T0 - 10)), _bruto(datetime=iso(T0 - 40))),
        _minuto(T0 + 60, _bruto(datetime=iso(T0 - 25))),
    ])
    assert [r.t for r in ler_gps(caminho)["A1"]] == [T0 - 40, T0 - 25, T0 - 10]


def test_mesmo_veiculo_e_mesmo_horario_fica_um_so_o_primeiro_recebido(tmp_path):
    caminho = _arquivo(tmp_path, "gps.jsonl", [
        _minuto(T0 + 60, _bruto(datetime=iso(T0 - 10), shape_id="tarde")),
        _minuto(T0, _bruto(datetime=iso(T0 - 10), shape_id="cedo"), _bruto(datetime=iso(T0 - 10), shape_id="cedo")),
    ])
    registros = ler_gps(caminho)["A1"]
    assert len(registros) == 1 and registros[0].shape_id == "cedo"


def test_junta_varios_arquivos_e_separa_por_veiculo(tmp_path):
    a = _arquivo(tmp_path, "a.jsonl", [_minuto(T0, _bruto(), _bruto(id_veiculo="B2"))])
    b = _arquivo(tmp_path, "b.jsonl", [_minuto(T0 + 60, _bruto(datetime=iso(T0 + 30)))])
    gps = ler_gps([a, b])
    assert len(gps["A1"]) == 2 and len(gps["B2"]) == 1


def test_linha_em_branco_e_minuto_sem_registros_nao_quebram(tmp_path):
    caminho = _arquivo(tmp_path, "gps.jsonl", ["", json.dumps({"minuto_utc": iso(T0), "registros": []}), _minuto(T0, _bruto())])
    assert list(ler_gps(caminho)) == ["A1"]


# ---------- regra de corte ----------

def test_so_vale_o_que_foi_medido_antes_do_instante():
    registros = [registro(T0 - 30, 0), registro(T0, 100, recebido=T0 - 60), registro(T0 + 10, 200, recebido=T0 - 60)]
    assert [r.t for r in disponiveis(registros, T0)] == [T0 - 30]


def test_so_vale_o_que_foi_recebido_em_minuto_anterior():
    # Medido às 14:09:50, mas recebido no minuto 14:10: ninguém tinha às 14:10:00.
    registros = [registro(T0 - 90, 0, recebido=T0 - 120), registro(T0 - 10, 100, recebido=T0)]
    assert [r.t for r in disponiveis(registros, T0)] == [T0 - 90]


def test_registro_recebido_no_minuto_anterior_vale():
    registros = [registro(T0 - 10, 100, recebido=T0 - 60)]
    assert len(disponiveis(registros, T0)) == 1


def test_janela_deixa_de_fora_o_que_e_antigo():
    registros = [registro(T0 - 1000, 0), registro(T0 - 800, 100), registro(T0 - 30, 200)]
    assert [r.t for r in disponiveis(registros, T0, janela_s=900)] == [T0 - 800, T0 - 30]


def test_veiculo_sem_registros_devolve_lista_vazia():
    assert disponiveis([], T0) == []
