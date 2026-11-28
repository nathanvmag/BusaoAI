"""Leitura e limpeza dos arquivos de GPS da SMTR.

Cada linha do arquivo é um minuto: {"minuto_utc": "...", "registros": [...]}.
`minuto_utc` é quando o servidor recebeu; `datetime` é quando o ônibus mediu.
"""
import gzip
import json
import lzma
from bisect import bisect_left
from collections import defaultdict
from typing import NamedTuple

from .tempo import epoch

# Limites do município do Rio, com folga. Posição fora disso é descartada.
LAT_MIN, LAT_MAX = -23.10, -22.70
LON_MIN, LON_MAX = -43.85, -43.05

# Relógio do veículo: o registro não pode ser muito mais antigo que o minuto
# em que chegou, nem estar no futuro. Mesma tolerância do script da organização.
ATRASO_MAX_S = 600
ADIANTADO_MAX_S = 120


class Registro(NamedTuple):
    t: float            # quando o ônibus mediu (epoch, s)
    lat: float
    lon: float
    shape_id: str       # "" quando o veículo não informou traçado
    servico: str        # "" quando não informou linha
    recebido: float     # início do minuto em que o servidor recebeu (epoch, s)


def abrir(caminho):
    """Abre .jsonl.xz, .jsonl.gz ou .jsonl sem compressão, como texto."""
    caminho = str(caminho)
    if caminho.endswith(".xz"):
        return lzma.open(caminho, "rt", encoding="utf-8")
    if caminho.endswith(".gz"):
        return gzip.open(caminho, "rt", encoding="utf-8")
    return open(caminho, encoding="utf-8")


def registro_valido(bruto: dict, recebido: float):
    """Converte um registro cru em Registro, ou devolve None se ele deve ser descartado."""
    lat, lon, quando = bruto.get("latitude"), bruto.get("longitude"), bruto.get("datetime")
    if lat is None or lon is None or not quando or not bruto.get("id_veiculo"):
        return None
    try:
        lat, lon, t = float(lat), float(lon), epoch(quando)
    except (TypeError, ValueError):
        return None
    if not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
        return None
    if t < recebido - ATRASO_MAX_S or t > recebido + ADIANTADO_MAX_S:
        return None
    return Registro(t, lat, lon, bruto.get("shape_id") or "", bruto.get("servico") or "", recebido)


def ler_gps(caminhos) -> dict:
    """Lê um ou mais arquivos e devolve {id_veiculo: [Registro, ...]} em ordem de horário.

    Aplica a limpeza: sem posição, fora do município, relógio errado e repetidos.
    Para o mesmo veículo e mesmo horário, fica o primeiro registro recebido.
    """
    if isinstance(caminhos, (str, bytes)) or hasattr(caminhos, "__fspath__"):
        caminhos = [caminhos]
    por_veiculo = defaultdict(list)
    for caminho in caminhos:
        with abrir(caminho) as arquivo:
            for linha in arquivo:
                if not linha.strip():
                    continue
                minuto = json.loads(linha)
                recebido = epoch(minuto["minuto_utc"])
                for bruto in minuto.get("registros", ()):
                    registro = registro_valido(bruto, recebido)
                    if registro is not None:
                        por_veiculo[str(bruto["id_veiculo"])].append(registro)
    limpo = {}
    for veiculo, registros in por_veiculo.items():
        registros.sort(key=lambda r: (r.t, r.recebido))
        unicos, ultimo_t = [], None
        for r in registros:
            if r.t != ultimo_t:
                unicos.append(r)
                ultimo_t = r.t
        limpo[veiculo] = unicos
    return limpo


def disponiveis(registros, em: float, janela_s: float = 900.0):
    """Registros que existiam no instante `em`, dentro da janela.

    Regra de corte do desafio: medido antes de `em` e recebido em um minuto
    anterior a `em`. Um registro medido às 11h09 e recebido às 11h12 não
    existia para quem previa às 11h10.
    """
    inicio = bisect_left(registros, em - janela_s, key=lambda r: r.t)
    fim = bisect_left(registros, em, key=lambda r: r.t)
    return [r for r in registros[inicio:fim] if r.recebido < em]
