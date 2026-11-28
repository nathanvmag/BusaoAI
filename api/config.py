"""Configuração do serviço, lida das variáveis de ambiente.

Valores inválidos derrubam o serviço na subida, em vez de aparecerem depois
como resposta errada.
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

VERSAO = "0.1.0"

RAIZ = Path(__file__).resolve().parent.parent


def _carregar_env_local():
    """Lê o arquivo .env da raiz, se existir, sem sobrescrever o que já está no ambiente.

    Facilita rodar na máquina de quem desenvolve. No contêiner o arquivo não
    existe, e as variáveis vêm do Docker. Nos testes ele é ignorado, para o
    resultado não depender da máquina.
    """
    arquivo = RAIZ / ".env"
    if "pytest" in sys.modules or not arquivo.is_file():
        return
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, valor = linha.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        if nome.strip() and valor:
            os.environ.setdefault(nome.strip(), valor)


_carregar_env_local()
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


def _inteiro(nome: str, padrao: int) -> int:
    valor = os.environ.get(nome, "").strip()
    if not valor:
        return padrao
    try:
        numero = int(valor)
    except ValueError as erro:
        raise ValueError(f"{nome}={valor!r} inválido. Use um número inteiro.") from erro
    if numero < 0:
        raise ValueError(f"{nome}={valor!r} inválido. Não pode ser negativo.")
    return numero


FONTE = _fonte()
RELOGIO_INICIAL = _relogio_inicial()
COMMIT = _commit()

# ---------- agente de triagem ----------
MODELO_TRIAGEM = os.environ.get("MODELO_TRIAGEM", "").strip() or "claude-sonnet-5-5"
# Teto de triagens por hora: o deploy fica público, e cada triagem gasta créditos da API.
TRIAGENS_POR_HORA = _inteiro("TRIAGENS_POR_HORA", 60)
# Se definido, a decisão do operador exige este valor no cabeçalho X-Operador-Token.
OPERADOR_TOKEN = os.environ.get("OPERADOR_TOKEN", "").strip() or None
# Arquivo SQLite com as triagens e as decisões. No deploy, aponte para um volume.
CAMINHO_REGISTRO = Path(os.environ.get("CAMINHO_REGISTRO", "").strip() or RAIZ / "data" / "estado" / "busao.sqlite")
# Substituto automático quando o modelo recusa um pedido por política.
TRIAGEM_FALLBACK = os.environ.get("TRIAGEM_FALLBACK", "1").strip() not in ("0", "nao", "não", "false")


# Tarifa do ônibus municipal, em reais. É um valor de referência (não vem dos dados da SMTR): a página
# do mapa mostra como o total da viagem direta. Ajuste aqui quando a tarifa mudar.
TARIFA_ONIBUS = float(os.environ.get("TARIFA_ONIBUS", "").strip().replace(",", ".") or 4.70)

# Endereço público do deploy. Vai nos links que o agente manda para o passageiro abrir o mapa.
URL_PUBLICA = (os.environ.get("URL_PUBLICA", "").strip() or "https://busaoai.digitalnvm.com").rstrip("/")


def tem_chave_do_modelo() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
