"""A chave da fonte dos dados: replay (padrão) ou ao vivo.

Vale para o serviço inteiro: painel, WhatsApp, MCP e API. No replay, tudo funciona
como sempre: o GPS de sábados do histórico e o relógio simulado. Ao vivo, o GPS
vem do GTFS-Realtime da Prefeitura (ver aovivo.py) e o relógio é o de verdade.

O estado fica no SQLite do serviço, então sobrevive a um reinício. Sem nada gravado,
vale a variável FONTE (padrão replay).
"""
import sqlite3
import threading
import time
from pathlib import Path

from . import config

REPLAY, AO_VIVO = "replay", "aovivo"
FONTES = (REPLAY, AO_VIVO)

_ESQUEMA = """
create table if not exists configuracao (
    chave text primary key,
    valor text not null,
    por text,
    quando real not null
)
"""

_trava = threading.Lock()
_estado = None          # {"fonte", "por", "quando"}, lido do arquivo na primeira consulta


def _con():
    caminho = Path(config.CAMINHO_REGISTRO)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(caminho), timeout=10)
    con.execute(_ESQUEMA)
    return con


def _carregar():
    global _estado
    if _estado is not None:
        return _estado
    with _trava:
        if _estado is None:
            gravado = None
            try:
                con = _con()
                try:
                    gravado = con.execute("select valor, por, quando from configuracao where chave = 'fonte'").fetchone()
                finally:
                    con.close()
            except sqlite3.Error:
                gravado = None
            if gravado and gravado[0] in FONTES:
                _estado = {"fonte": gravado[0], "por": gravado[1], "quando": gravado[2]}
            else:
                _estado = {"fonte": config.FONTE if config.FONTE in FONTES else REPLAY, "por": None, "quando": None}
    return _estado


def atual() -> str:
    return _carregar()["fonte"]


def ao_vivo() -> bool:
    return atual() == AO_VIVO


def estado() -> dict:
    return dict(_carregar())


def definir(fonte: str, por: str = None, persistir: bool = True) -> dict:
    """Troca a fonte. `persistir=False` muda só na memória (testes)."""
    global _estado
    if fonte not in FONTES:
        raise ValueError(f"fonte inválida: {fonte!r}. Use uma de: {', '.join(FONTES)}")
    novo = {"fonte": fonte, "por": por, "quando": time.time()}
    if persistir:
        con = _con()
        try:
            con.execute("insert or replace into configuracao values ('fonte', ?, ?, ?)", [fonte, por, novo["quando"]])
            con.commit()
        finally:
            con.close()
    with _trava:
        _estado = novo
    return dict(novo)


def esquecer() -> None:
    """Relê do arquivo na próxima consulta (testes)."""
    global _estado
    with _trava:
        _estado = None
