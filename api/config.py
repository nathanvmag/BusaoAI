"""Configuração do serviço, lida das variáveis de ambiente.

Valores inválidos derrubam o serviço na subida, em vez de aparecerem depois
como resposta errada.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

VERSAO = "0.1.0"

RAIZ = Path(__file__).resolve().parent.parent
DIR_MODELO = RAIZ / "data" / "modelo"
DIR_REPLAY = RAIZ / "data" / "replay"

# Tabelas que o serviço precisa para prever. Ver second-brain/infra.md.
TABELAS = {
    "tracado_pontos": DIR_MODELO / "tracado_pontos.parquet",
    "tracado_vertices": DIR_MODELO / "tracado_vertices.parquet",
    "tempos_trecho": DIR_MODELO / "tempos_trecho.parquet",
    "posicoes": DIR_REPLAY / "posicoes.parquet",
}

FONTES_VALIDAS = ("replay", "aovivo")


def _fonte() -> str:
    valor = os.environ.get("FONTE", "replay").strip().lower()
    if valor not in FONTES_VALIDAS:
        raise ValueError(f"FONTE={valor!r} inválida. Use uma de: {', '.join(FONTES_VALIDAS)}.")
    return valor


def _relogio_inicial():
    """Instante simulado inicial do replay, em UTC, ou None se não foi definido."""
    valor = os.environ.get("RELOGIO_INICIAL", "").strip()
    if not valor:
        return None
    try:
        instante = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError as erro:
        raise ValueError(
            f"RELOGIO_INICIAL={valor!r} inválido. Use ISO 8601 em UTC, como 2026-01-03T14:10:00Z."
        ) from erro
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante.astimezone(timezone.utc)


def _commit():
    """Commit publicado, quando a plataforma de deploy informa."""
    for nome in ("GIT_COMMIT", "RAILWAY_GIT_COMMIT_SHA", "RENDER_GIT_COMMIT"):
        valor = os.environ.get(nome, "").strip()
        if valor:
            return valor[:12]
    return None


FONTE = _fonte()
RELOGIO_INICIAL = _relogio_inicial()
COMMIT = _commit()
