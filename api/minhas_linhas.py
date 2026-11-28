"""Página "Minhas linhas" do passageiro: mapa das linhas acompanhadas, previsão no ponto mais perto e busca de linhas.

Duas partes:

- Rotas de dados, de verdade: o desenho de uma linha no mapa (`/v1/linhas/{servico}/mapa`) e a busca de
  linhas por número, destino ou lugar por onde passam (`/v1/linhas/busca`).
- Linhas acompanhadas (`Acompanhadas`): as mesmas assinaturas do WhatsApp e do chat, no SQLite. O agente
  manda o link `/minhas-linhas/<token>?linha=371` e a página abre nas linhas daquela conversa, no relógio
  simulado dela, com os avisos que o operador aprovou.
"""
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from nucleo.tempo import iso

from . import config, ferramentas
from .assinaturas import Assinaturas, LimiteDeAssinaturas, obter_assinaturas
from .avisos import obter_avisos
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


# ------------------------------------------------------------------ linhas acompanhadas

_ESQUEMA = """
create table if not exists paginas (
    token text primary key,           -- o que vai no link /minhas-linhas/<token>
    usuario text not null unique,     -- wa:<telefone>, web:<sessão> ou pagina:<token>
    criado_real real not null
);
create table if not exists viagens (
    usuario text not null,            -- quem planejou a viagem na conversa
    servico text not null,            -- a linha recomendada
    embarque text not null,           -- stop_id onde pegar o ônibus
    desembarque text not null,        -- stop_id onde descer
    criado_real real not null,
    primary key (usuario, servico)
);
"""


class Acompanhadas:
    """As linhas acompanhadas de quem abre a página. São as mesmas assinaturas do WhatsApp e do chat.

    Cada conversa ganha um token sem relação com o telefone (`token_de`), que o agente manda no link.
    Quem abre a página com esse token vê e muda as assinaturas daquela conversa, então o que muda
    aqui o WhatsApp já sabe, e os avisos aprovados pelo operador chegam a quem acompanha por aqui.
    Um token que nenhuma conversa recebeu vale como uma pessoa nova, só da página.
    """

    DEMO = {"demo": ["371", "629"]}     # o link de demonstração sempre tem o que mostrar

    def __init__(self, caminho, assinaturas: Assinaturas = None):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self._memoria = sqlite3.connect(":memory:", check_same_thread=False) if self.caminho == ":memory:" else None
        self._assinaturas = assinaturas
        self._trava = threading.Lock()
        with self._con() as con:
            con.executescript(_ESQUEMA)

    @property
    def assinaturas(self) -> Assinaturas:
        return self._assinaturas or obter_assinaturas()

    @contextmanager
    def _con(self):
        con = self._memoria or sqlite3.connect(self.caminho, timeout=10)
        try:
            yield con
            con.commit()
        finally:
            if self._memoria is None:
                con.close()

    def token_de(self, usuario: str) -> str:
        """O token da página de uma conversa. Criado na primeira vez e sempre o mesmo depois."""
        with self._trava, self._con() as con:
            linha = con.execute("select token from paginas where usuario = ?", [usuario]).fetchone()
            if linha:
                return linha[0]
            token = secrets.token_hex(8)
            con.execute("insert into paginas values (?, ?, ?)", [token, usuario, time.time()])
            return token

    def usuario_de(self, token: str) -> str:
        with self._con() as con:
            linha = con.execute("select usuario from paginas where token = ?", [token]).fetchone()
        return linha[0] if linha else f"pagina:{token}"

    def guardar_viagem(self, usuario: str, servico: str, embarque: str, desembarque: str) -> None:
        """A viagem que o agente recomendou na conversa: a página abre com o trajeto dela pronto."""
        with self._con() as con:
            con.execute("insert or replace into viagens values (?, ?, ?, ?, ?)",
                        [usuario, str(servico), str(embarque), str(desembarque), time.time()])

    def viagens_de(self, usuario: str) -> dict:
        with self._con() as con:
            linhas = con.execute("select servico, embarque, desembarque from viagens where usuario = ? "
                                 "order by criado_real", [usuario]).fetchall()
        return {s: {"embarque": e, "desembarque": d} for s, e, d in linhas}

    def listar(self, token: str) -> list:
        usuario = self.usuario_de(token)
        linhas = [a["servico"] for a in self.assinaturas.listar(usuario)]
        if not linhas and token in self.DEMO:
            for servico in self.DEMO[token]:
                self.assinaturas.adicionar(usuario, servico)
            linhas = list(self.DEMO[token])
        return linhas

    def adicionar(self, token: str, servico: str) -> list:
        self.assinaturas.adicionar(self.usuario_de(token), servico)
        return self.listar(token)

    def remover(self, token: str, servico: str) -> list:
        self.assinaturas.remover(self.usuario_de(token), servico)
        return self.listar(token)


@lru_cache(maxsize=1)
def obter_acompanhadas() -> Acompanhadas:
    """No mesmo arquivo SQLite das assinaturas, das triagens e dos avisos."""
    return Acompanhadas(config.CAMINHO_REGISTRO)


def link_da_linha(usuario: str, linha: str) -> str:
    """O link que o agente manda: a página da pessoa, já aberta na linha."""
    return f"{config.URL_PUBLICA}/minhas-linhas/{obter_acompanhadas().token_de(usuario)}?linha={quote(str(linha))}"


def _relogio_de(usuario: str):
    """O "agora" da página: o relógio simulado da conversa da pessoa, quando ela tem um; senão, o do serviço."""
    from . import agente_passageiro
    c = agente_passageiro._conversas.get(usuario)
    em = agente_passageiro.instante(c) if c is not None else None
    if em is None:
        return ferramentas.agora(), {"da_conversa": False, "andando": False, "velocidade": 1}
    return em - em % 60, {"da_conversa": True, "andando": c.relogio is not None, "velocidade": c.velocidade}


def _viagens(usuario: str) -> dict:
    """As viagens planejadas na conversa, com nome e coordenadas dos pontos tirados do roteiro."""
    todos = ferramentas._pontos()
    saida = {}
    for servico, v in obter_acompanhadas().viagens_de(usuario).items():
        embarque, desembarque = todos.get(v["embarque"]), todos.get(v["desembarque"])
        if embarque and desembarque:
            saida[servico] = {papel: {"stop_id": p["stop_id"], "nome": p["nome"], "lat": round(p["lat"], 6),
                                      "lon": round(p["lon"], 6)}
                              for papel, p in (("embarque", embarque), ("desembarque", desembarque))}
    return saida


def _resposta(token: str, linhas: list) -> dict:
    acompanhadas = obter_acompanhadas()
    usuario = acompanhadas.usuario_de(token)
    em, relogio = _relogio_de(usuario)
    pontos = {a["servico"]: a["stop_id"] for a in acompanhadas.assinaturas.listar(usuario) if a["stop_id"]}
    avisos = [{"id_evento": a["id_evento"], "servico": a["servico"], "texto": a["texto"]}
              for a in obter_avisos().das_linhas(linhas)]
    return {"token": token, "linhas": linhas, "pontos": pontos, "avisos": avisos, "viagens": _viagens(usuario),
            "tarifa": config.TARIFA_ONIBUS, "em": iso(em),
            "hora_local": ferramentas.hora_local(em), "fonte": config.FONTE, "relogio": relogio,
            "canal": usuario.partition(":")[0]}


def _token_valido(token: str) -> str:
    if not (3 <= len(token) <= 64) or not token.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404, "link inválido")
    return token


@router.get("/v1/minhas-linhas/{token}", tags=["passageiro"],
            summary="Linhas acompanhadas, avisos aprovados delas e o relógio da pessoa")
def minhas_linhas(token: str):
    token = _token_valido(token)
    return _resposta(token, obter_acompanhadas().listar(token))


@router.put("/v1/minhas-linhas/{token}/{servico_linha}", tags=["passageiro"], summary="Acompanhar uma linha")
def acompanhar(token: str, servico_linha: str, servico: Servico = Depends(obter_servico)):
    token = _token_valido(token)
    _shapes_da_linha(servico, servico_linha)
    try:
        return _resposta(token, obter_acompanhadas().adicionar(token, servico_linha))
    except LimiteDeAssinaturas as erro:
        raise HTTPException(409, str(erro))


@router.delete("/v1/minhas-linhas/{token}/{servico_linha}", tags=["passageiro"], summary="Deixar de acompanhar")
def deixar_de_acompanhar(token: str, servico_linha: str):
    token = _token_valido(token)
    return _resposta(token, obter_acompanhadas().remover(token, servico_linha))


@router.get("/v1/linhas/{servico_linha}/assinantes", tags=["operação"],
            summary="Quantas pessoas acompanham a linha, por canal")
def assinantes_da_linha(servico_linha: str):
    """O painel do operador mostra isto ao lado do alerta: quem recebe o aviso se ele for aprovado."""
    canais = {}
    for a in obter_acompanhadas().assinaturas.assinantes(servico_linha):
        canal = {"wa": "whatsapp", "web": "chat"}.get(a["usuario"].partition(":")[0], "pagina")
        canais[canal] = canais.get(canal, 0) + 1
    return {"servico": servico_linha, "total": sum(canais.values()), "por_canal": canais}


@router.get("/minhas-linhas/{token}", response_class=HTMLResponse, include_in_schema=False)
def pagina(token: str):
    _token_valido(token)
    return HTMLResponse(PAGINA.read_text(encoding="utf-8"))


LOGO = Path(__file__).resolve().parent / "painel" / "logo.png"


@router.get("/logo.png", include_in_schema=False)
def logo():
    return FileResponse(LOGO, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})
