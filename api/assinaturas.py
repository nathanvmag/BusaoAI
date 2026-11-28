"""Assinaturas: quem acompanha qual linha, e opcionalmente em qual ponto.

Fica no mesmo arquivo SQLite das triagens e decisões. A pessoa é identificada
pela conversa: `wa:<telefone>` no WhatsApp e `web:<sessão>` na página.

Este módulo só guarda. Conferir se a linha e o ponto existem é papel de quem
chama (a ferramenta do agente e as rotas), que têm o roteiro à mão.

`assinantes(servico)` é o ponto de encaixe do aviso aprovado: quem decide
mandar um aviso da linha 371 pergunta aqui quem acompanha a 371.
"""
import sqlite3
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from . import config

MAX_POR_USUARIO = 20     # deploy público: evita que uma conversa assine a rede inteira

_ESQUEMA = """
create table if not exists assinaturas (
    usuario text not null,            -- wa:<telefone> ou web:<sessão>
    servico text not null,            -- a linha, sempre texto ('006' mantém os zeros)
    stop_id text,                     -- opcional: o ponto onde a pessoa pega a linha
    criado_real real not null,        -- relógio de parede (epoch, s)
    primary key (usuario, servico)
);
create index if not exists assinaturas_por_servico on assinaturas (servico);
"""


class LimiteDeAssinaturas(Exception):
    pass


def _texto(valor, nome: str) -> str:
    valor = str(valor or "").strip()
    if not valor:
        raise ValueError(f"informe {nome}")
    return valor


class Assinaturas:
    def __init__(self, caminho):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self._memoria = sqlite3.connect(":memory:", check_same_thread=False) if self.caminho == ":memory:" else None
        with self._con() as con:
            con.executescript(_ESQUEMA)

    @contextmanager
    def _con(self):
        con = self._memoria or sqlite3.connect(self.caminho, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            if self._memoria is None:
                con.close()

    def adicionar(self, usuario: str, servico: str, stop_id: str = None, agora: float = None) -> dict:
        """Passa a acompanhar a linha. Se já acompanhava, atualiza o ponto quando um novo é informado."""
        usuario, servico = _texto(usuario, "quem acompanha"), _texto(servico, "a linha")
        stop_id = str(stop_id).strip() if stop_id else None
        with self._con() as con:
            atual = con.execute("select stop_id from assinaturas where usuario = ? and servico = ?",
                                [usuario, servico]).fetchone()
            if atual is not None:
                if stop_id and stop_id != atual["stop_id"]:
                    con.execute("update assinaturas set stop_id = ? where usuario = ? and servico = ?",
                                [stop_id, usuario, servico])
                return {"servico": servico, "stop_id": stop_id or atual["stop_id"], "ja_acompanhava": True}
            total = con.execute("select count(*) from assinaturas where usuario = ?", [usuario]).fetchone()[0]
            if total >= MAX_POR_USUARIO:
                raise LimiteDeAssinaturas(f"limite de {MAX_POR_USUARIO} linhas acompanhadas atingido")
            con.execute("insert into assinaturas values (?, ?, ?, ?)",
                        [usuario, servico, stop_id, time.time() if agora is None else agora])
        return {"servico": servico, "stop_id": stop_id, "ja_acompanhava": False}

    def remover(self, usuario: str, servico: str) -> bool:
        """Deixa de acompanhar a linha. Devolve False se a pessoa não acompanhava."""
        usuario, servico = _texto(usuario, "quem acompanha"), _texto(servico, "a linha")
        with self._con() as con:
            return con.execute("delete from assinaturas where usuario = ? and servico = ?",
                               [usuario, servico]).rowcount > 0

    def listar(self, usuario: str) -> list:
        """As linhas que a pessoa acompanha, na ordem em que começou a acompanhar."""
        usuario = _texto(usuario, "quem acompanha")
        with self._con() as con:
            linhas = con.execute("select servico, stop_id from assinaturas where usuario = ? "
                                 "order by criado_real, servico", [usuario]).fetchall()
        return [{"servico": l["servico"], "stop_id": l["stop_id"]} for l in linhas]

    def assinantes(self, servico: str) -> list:
        """Quem acompanha a linha. É o que o aviso aprovado consulta para saber a quem mandar."""
        servico = _texto(servico, "a linha")
        with self._con() as con:
            linhas = con.execute("select usuario, stop_id from assinaturas where servico = ? "
                                 "order by criado_real, usuario", [servico]).fetchall()
        return [{"usuario": l["usuario"], "stop_id": l["stop_id"]} for l in linhas]


@lru_cache(maxsize=1)
def obter_assinaturas() -> Assinaturas:
    """As assinaturas, abertas uma vez, no mesmo arquivo do registro de decisões."""
    return Assinaturas(config.CAMINHO_REGISTRO)


# ------------------------------------------------- ferramenta do agente do passageiro

ACOES = ("adicionar", "remover", "listar")

DEFINICAO = {
    "name": "gerenciar_assinaturas",
    "description": (
        "Acompanhar linhas de ônibus em nome de quem está conversando. acao='adicionar' passa a acompanhar as linhas "
        "('acompanha o 371 pra mim'), acao='remover' deixa de acompanhar ('para de acompanhar o 371') e "
        "acao='listar' diz quais linhas a pessoa acompanha. Devolve sempre a lista atualizada. "
        "Quem é a pessoa a ferramenta já sabe: não pergunte telefone nem nome."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "acao": {"type": "string", "enum": list(ACOES)},
            "linhas": {"type": "array", "items": {"type": "string"},
                       "description": "Números das linhas, ex.: ['371'] ou ['371', '629']. Não precisa ao listar."},
            "stop_id": {"type": "string",
                        "description": "Opcional, só ao adicionar: o ponto onde a pessoa pega a linha, se ela já "
                                       "falou de um ponto nesta conversa (stop_id vindo de buscar_pontos)."},
        },
        "required": ["acao"],
        "additionalProperties": False,
    },
}


def _linhas_conhecidas() -> set:
    from .servico import obter_servico
    return {item["servico"] for item in obter_servico().linhas()}


def _normalizar_linha(linha: str, conhecidas: set):
    """A linha como está no roteiro, ou None. '6' vira '006' quando é assim que ela existe."""
    linha = str(linha or "").strip().upper()
    if linha in conhecidas:
        return linha
    if linha.isdigit() and linha.zfill(3) in conhecidas:
        return linha.zfill(3)
    return None


def _com_nome_do_ponto(itens: list) -> list:
    from .ferramentas import _nome_ponto
    return [{"linha": i["servico"], **({"ponto": _nome_ponto(i["stop_id"]), "stop_id": i["stop_id"]}
                                       if i["stop_id"] else {})} for i in itens]


def gerenciar(usuario: str, acao: str, linhas: list = None, stop_id: str = None,
              assinaturas: Assinaturas = None) -> dict:
    """O que a ferramenta `gerenciar_assinaturas` faz. Confere linha e ponto no roteiro antes de gravar."""
    from .ferramentas import _pontos
    from .servico import NaoEncontrado

    a = assinaturas or obter_assinaturas()
    if acao not in ACOES:
        raise ValueError(f"acao inválida: {acao!r}. Use uma de: {', '.join(ACOES)}")
    if isinstance(linhas, str):
        linhas = [linhas]
    linhas = [str(l).strip() for l in (linhas or []) if str(l).strip()]
    saida = {}

    if acao == "adicionar":
        if not linhas:
            raise ValueError("diga qual linha acompanhar")
        ponto = None
        if stop_id:
            ponto = _pontos().get(str(stop_id).strip())
            if ponto is None:
                raise NaoEncontrado(f"o ponto {stop_id} não existe; use um stop_id de buscar_pontos")
        conhecidas = _linhas_conhecidas()
        adicionadas, ja_acompanhava, nao_existem, nao_passam = [], [], [], []
        for pedida in linhas:
            linha = _normalizar_linha(pedida, conhecidas)
            if linha is None:
                nao_existem.append(pedida)
                continue
            if ponto is not None and linha not in ponto["linhas"]:
                nao_passam.append(linha)
                continue
            r = a.adicionar(usuario, linha, ponto["stop_id"] if ponto else None)
            (ja_acompanhava if r["ja_acompanhava"] else adicionadas).append(linha)
        saida.update({k: v for k, v in [("adicionadas", adicionadas), ("ja_acompanhava", ja_acompanhava),
                                        ("linhas_que_nao_existem", nao_existem)] if v})
        if nao_passam:
            saida["nao_passam_no_ponto"] = {"ponto": ponto["nome"], "linhas": nao_passam}

    elif acao == "remover":
        if not linhas:
            raise ValueError("diga qual linha deixar de acompanhar")
        conhecidas = _linhas_conhecidas()
        removidas, nao_acompanhava = [], []
        for pedida in linhas:
            linha = _normalizar_linha(pedida, conhecidas) or pedida
            (removidas if a.remover(usuario, linha) else nao_acompanhava).append(linha)
        saida.update({k: v for k, v in [("removidas", removidas), ("nao_acompanhava", nao_acompanhava)] if v})

    saida["acompanhando"] = _com_nome_do_ponto(a.listar(usuario))
    return saida
