"""Página "Minhas linhas" do passageiro: mapa das linhas acompanhadas, previsão no ponto mais perto e busca de linhas.

Duas partes:

- Rotas de dados, de verdade: o desenho de uma linha no mapa (`/v1/linhas/{servico}/mapa`) e a busca de
  linhas por número, destino ou lugar por onde passam (`/v1/linhas/busca`).
- Gerenciamento das linhas acompanhadas, em MOCK (`MockAcompanhadas`). O contrato das rotas
  `/v1/minhas-linhas/{token}` é o que a página usa. A implementação real (registro em SQLite e token pessoal
  enviado pelo agente no WhatsApp) entra trocando só a classe de armazenamento.
"""
import threading
from functools import lru_cache
from pathlib import Path

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from nucleo.tempo import iso

from . import config, ferramentas
from .servico import NaoEncontrado, Servico, obter_servico

router = APIRouter()

PAGINA = Path(__file__).resolve().parent / "painel" / "passageiro.html"
PASSO_DESENHO_M = 50.0      # um vértice a cada ~50 m basta para o mapa e corta o peso da resposta
MAX_LUGARES = 3             # quantos lugares que casaram com a busca voltam por linha


# ------------------------------------------------------------------ mapa de uma linha

@lru_cache(maxsize=512)
def _mapa_da_linha(servico: str, shape_ids: tuple) -> dict:
    tabela_pontos = str(config.TABELAS["tracado_pontos"])
    tabela_vertices = str(config.TABELAS["tracado_vertices"])
    lista = list(shape_ids)
    # Conexão própria: as rotas rodam em threads e a conexão padrão do duckdb recusa duas consultas ao mesmo tempo.
    with duckdb.connect() as con:
        pontos = con.execute(
            """
            select shape_id, destino, stop_sequence, stop_id, stop_name, lat, lon
            from read_parquet(?) where shape_id in (select unnest(?)) order by shape_id, stop_sequence
            """,
            [tabela_pontos, lista],
        ).fetchall()
        vertices = con.execute(
            "select shape_id, lat, lon, dist_m from read_parquet(?) where shape_id in (select unnest(?)) order by shape_id, seq",
            [tabela_vertices, lista],
        ).fetchall()

    tracados = {s: {"shape_id": s, "destino": None, "desenho": [], "pontos": []} for s in lista}
    for shape_id, destino, _seq, stop_id, nome, lat, lon in pontos:
        t = tracados[shape_id]
        t["destino"] = destino
        t["pontos"].append({"stop_id": stop_id, "stop_name": nome or "", "lat": round(lat, 6), "lon": round(lon, 6)})

    # Fica um vértice a cada PASSO_DESENHO_M metros do traçado, mais o último, para a linha terminar no lugar certo.
    guardado_em, final = {}, {}
    for shape_id, lat, lon, dist in vertices:
        ponto = [round(lat, 6), round(lon, 6)]
        final[shape_id] = ponto
        if shape_id not in guardado_em or dist - guardado_em[shape_id] >= PASSO_DESENHO_M:
            tracados[shape_id]["desenho"].append(ponto)
            guardado_em[shape_id] = dist
    for shape_id, ponto in final.items():
        desenho = tracados[shape_id]["desenho"]
        if desenho[-1] != ponto:
            desenho.append(ponto)

    return {"servico": servico, "tracados": [tracados[s] for s in lista]}


def _shapes_da_linha(servico: Servico, linha: str) -> tuple:
    shapes = servico.roteiro.por_servico.get(linha)
    if not shapes:
        raise NaoEncontrado(f"linha {linha!r} não existe")
    return tuple(sorted(shapes))


@router.get("/v1/linhas/busca", tags=["passageiro"], summary="Busca linhas por número, destino ou lugar por onde passam")
def buscar_linhas(q: str = Query("", max_length=80, description="Número da linha, bairro, rua ou nome de ponto"),
                  limite: int = Query(50, ge=1, le=600)):
    alvo = ferramentas._norm(q).strip()
    achadas = []
    for item in _indice_de_linhas():
        if not alvo:
            achadas.append((2, item, []))
            continue
        if alvo == item["_numero"]:
            achadas.append((0, item, []))
        elif item["_numero"].startswith(alvo):
            achadas.append((1, item, []))
        else:
            lugares = [nome for chave, nome in item["_lugares"] if alvo in chave]
            if lugares:
                achadas.append((2, item, lugares[:MAX_LUGARES]))
    achadas.sort(key=lambda a: (a[0], a[1]["servico"]))
    return {
        "q": q, "total": len(achadas),
        "linhas": [{"servico": i["servico"], "sentidos": i["sentidos"], "passa_por": lugares}
                   for _, i, lugares in achadas[:limite]],
    }


@lru_cache(maxsize=1)
def _indice_de_linhas() -> list:
    """Uma entrada por linha: sentidos e os lugares (destinos e nomes de ponto) por onde passa, sem acento."""
    with duckdb.connect() as con:
        linhas = con.execute(
            """
            select servico, list(distinct destino order by destino), list(distinct stop_name)
            from read_parquet(?) group by servico order by servico
            """,
            [str(config.TABELAS["tracado_pontos"])],
        ).fetchall()
    indice = []
    for servico, destinos, nomes in linhas:
        lugares, vistos = [], set()
        for nome in [*(destinos or []), *(nomes or [])]:
            chave = ferramentas._norm(nome or "").strip()
            if chave and chave not in vistos:
                vistos.add(chave)
                lugares.append((chave, nome))
        indice.append({"servico": servico, "sentidos": [d for d in (destinos or []) if d],
                       "_numero": ferramentas._norm(servico), "_lugares": lugares})
    return indice


@router.get("/v1/linhas/{servico_linha}/mapa", tags=["passageiro"],
            summary="Desenho da linha no mapa: traçados simplificados e pontos com coordenadas")
def mapa_da_linha(servico_linha: str, servico: Servico = Depends(obter_servico)):
    return _mapa_da_linha(servico_linha, _shapes_da_linha(servico, servico_linha))


# ------------------------------------------------------------------ linhas acompanhadas (MOCK)

class MockAcompanhadas:
    """MOCK: trocar pela implementação real (registro em SQLite e token pessoal enviado pelo WhatsApp).

    Guarda em memória, por token, a lista de linhas acompanhadas. O token `demo` já começa com duas linhas,
    para a página ter o que mostrar. Some quando o servidor reinicia.
    """

    INICIAL = {"demo": ["371", "629"]}

    def __init__(self):
        self._trava = threading.Lock()
        self._linhas = {t: list(ls) for t, ls in self.INICIAL.items()}

    def listar(self, token: str) -> list:
        with self._trava:
            return list(self._linhas.get(token, []))

    def adicionar(self, token: str, servico: str) -> list:
        with self._trava:
            linhas = self._linhas.setdefault(token, [])
            if servico not in linhas:
                linhas.append(servico)
            return list(linhas)

    def remover(self, token: str, servico: str) -> list:
        with self._trava:
            linhas = self._linhas.setdefault(token, [])
            if servico in linhas:
                linhas.remove(servico)
            return list(linhas)


acompanhadas = MockAcompanhadas()


def _resposta(token: str, linhas: list) -> dict:
    em = ferramentas.agora()
    return {"token": token, "linhas": linhas, "em": iso(em), "hora_local": ferramentas.hora_local(em),
            "fonte": config.FONTE}


def _token_valido(token: str) -> str:
    if not (3 <= len(token) <= 64) or not token.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404, "link inválido")
    return token


@router.get("/v1/minhas-linhas/{token}", tags=["passageiro"], summary="Linhas acompanhadas (mock)")
def minhas_linhas(token: str):
    token = _token_valido(token)
    return _resposta(token, acompanhadas.listar(token))


@router.put("/v1/minhas-linhas/{token}/{servico_linha}", tags=["passageiro"], summary="Acompanhar uma linha (mock)")
def acompanhar(token: str, servico_linha: str, servico: Servico = Depends(obter_servico)):
    token = _token_valido(token)
    _shapes_da_linha(servico, servico_linha)
    return _resposta(token, acompanhadas.adicionar(token, servico_linha))


@router.delete("/v1/minhas-linhas/{token}/{servico_linha}", tags=["passageiro"], summary="Deixar de acompanhar (mock)")
def deixar_de_acompanhar(token: str, servico_linha: str):
    token = _token_valido(token)
    return _resposta(token, acompanhadas.remover(token, servico_linha))


@router.get("/minhas-linhas/{token}", response_class=HTMLResponse, include_in_schema=False)
def pagina(token: str):
    _token_valido(token)
    return HTMLResponse(PAGINA.read_text(encoding="utf-8"))
