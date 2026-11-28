"""Conversão de horários. Tudo no projeto circula em UTC."""
from datetime import datetime, timezone


def epoch(valor) -> float:
    """Aceita ISO 8601 com fuso ('2026-01-03T14:10:00Z') ou epoch em segundos ou milissegundos."""
    try:
        x = float(valor)
        return x / 1000 if x > 1e11 else x
    except (TypeError, ValueError):
        pass
    instante = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante.timestamp()


def iso(t: float) -> str:
    """Epoch em segundos para ISO 8601 em UTC, arredondado ao segundo."""
    return datetime.fromtimestamp(round(t), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
