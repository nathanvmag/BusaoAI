"""Avisos aprovados: o texto que o operador liberou chega a quem acompanha a linha.

Quando o operador aceita ou ajusta um alerta e a decisão tem texto para o
público, o aviso é gravado e entregue a cada assinante da linha:

- na conversa da pessoa (web ou WhatsApp), que a tela /chat mostra em poucos segundos;
- no WhatsApp, como mensagem, para quem assinou por lá.

Fica registrado qual aviso foi para quem, por qual canal e quando. Nenhum aviso
sai sem uma decisão humana: este módulo só é chamado depois de `Registro.decidir`.
"""
import logging
import sqlite3
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from . import config
from .assinaturas import Assinaturas, obter_assinaturas

log = logging.getLogger("uvicorn.error")

_ESQUEMA = """
create table if not exists avisos (
    id_evento text primary key,       -- o alerta decidido pelo operador
    servico text not null,
    texto text not null,              -- o texto final aprovado, sem enfeites
    decisao_humana text not null,     -- aceitou ou ajustou
    operador text not null,
    publicado_real real not null      -- relógio de parede (epoch, s)
);
create table if not exists entregas (
    id_evento text not null references avisos(id_evento),
    usuario text not null,            -- wa:<telefone> ou web:<sessão>
    canal text not null,              -- conversa ou whatsapp
    situacao text not null,           -- pendente, entregue ou falhou
    atualizado_real real not null,
    primary key (id_evento, usuario, canal)
);
"""


def mensagem(servico: str, texto: str) -> str:
    """O aviso como o passageiro lê."""
    return (f"⚠️ Aviso da linha *{servico}*\n{texto.strip()}\n"
            f"Pra parar de receber, diga \"para de acompanhar o {servico}\".")


class Avisos:
    def __init__(self, caminho, assinaturas: Assinaturas = None):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self._memoria = sqlite3.connect(":memory:", check_same_thread=False) if self.caminho == ":memory:" else None
        self._assinaturas = assinaturas
        with self._con() as con:
            con.executescript(_ESQUEMA)

    @property
    def assinaturas(self) -> Assinaturas:
        return self._assinaturas or obter_assinaturas()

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

    def publicar(self, triagem: dict, agora: float = None):
        """Grava o aviso de uma triagem decidida e as entregas pendentes. Devolve o aviso, ou None se não há o que avisar.

        Vira aviso quando o operador aceitou ou ajustou e sobrou texto para o público.
        Aceitar uma recomendação de não avisar não gera texto, então não gera aviso.
        """
        decisao = triagem.get("decisao") or {}
        texto = (decisao.get("texto_final") or "").strip()
        if decisao.get("decisao_humana") not in ("aceitou", "ajustou") or not texto:
            return None
        agora = time.time() if agora is None else agora
        servico, id_evento = triagem["servico"], triagem["id_evento"]
        destinatarios = []
        for a in self.assinaturas.assinantes(servico):
            destinatarios.append({"usuario": a["usuario"], "canal": "conversa"})
            if a["usuario"].startswith("wa:"):
                destinatarios.append({"usuario": a["usuario"], "canal": "whatsapp"})
        with self._con() as con:
            if con.execute("select 1 from avisos where id_evento = ?", [id_evento]).fetchone():
                return None          # já publicado: uma decisão gera no máximo um aviso
            con.execute("insert into avisos values (?, ?, ?, ?, ?, ?)",
                        [id_evento, servico, texto, decisao["decisao_humana"], decisao.get("operador", ""), agora])
            con.executemany("insert into entregas values (?, ?, ?, 'pendente', ?)",
                            [[id_evento, d["usuario"], d["canal"], agora] for d in destinatarios])
        return {"id_evento": id_evento, "servico": servico, "texto": texto,
                "mensagem": mensagem(servico, texto), "destinatarios": destinatarios}

    def marcar(self, id_evento: str, usuario: str, canal: str, situacao: str, agora: float = None):
        with self._con() as con:
            con.execute("update entregas set situacao = ?, atualizado_real = ? "
                        "where id_evento = ? and usuario = ? and canal = ?",
                        [situacao, time.time() if agora is None else agora, id_evento, usuario, canal])

    def entregar(self, aviso: dict, destinatario: dict):
        """Entrega a um destinatário e registra se deu certo. Roda depois da resposta ao operador."""
        usuario, canal = destinatario["usuario"], destinatario["canal"]
        try:
            if canal == "conversa":
                from . import agente_passageiro
                agente_passageiro.anotar_aviso(usuario, aviso["mensagem"])
                ok = True
            else:
                from . import whatsapp
                ok = whatsapp.enviar_texto(usuario.partition(":")[2], aviso["mensagem"])
        except Exception:                      # uma entrega que falha não derruba as outras
            log.exception("Falha ao entregar o aviso %s por %s", aviso["id_evento"], canal)
            ok = False
        self.marcar(aviso["id_evento"], usuario, canal, "entregue" if ok else "falhou")

    def avisos_de(self, usuario: str, limite: int = 20) -> list:
        """Os avisos que chegaram a uma pessoa, o mais recente primeiro."""
        with self._con() as con:
            linhas = con.execute(
                "select a.id_evento, a.servico, a.texto, a.publicado_real, e.situacao "
                "from entregas e join avisos a using (id_evento) "
                "where e.usuario = ? and e.canal = 'conversa' order by a.publicado_real desc limit ?",
                [usuario, limite]).fetchall()
        return [dict(l) for l in linhas]

    def das_linhas(self, servicos: list, limite: int = 10) -> list:
        """Os avisos aprovados de um conjunto de linhas, o mais recente primeiro. É o que a página do mapa mostra."""
        servicos = [str(s) for s in servicos]
        if not servicos:
            return []
        marcas = ", ".join("?" * len(servicos))
        with self._con() as con:
            linhas = con.execute(
                f"select id_evento, servico, texto, publicado_real from avisos where servico in ({marcas}) "
                f"order by publicado_real desc limit ?", [*servicos, limite]).fetchall()
        return [dict(l) for l in linhas]

    def publicados(self, limite: int = 200) -> list:
        """Todos os avisos aprovados, o mais recente primeiro. É de onde saem os Service Alerts do feed."""
        with self._con() as con:
            linhas = con.execute("select id_evento, servico, texto, publicado_real from avisos "
                                 "order by publicado_real desc limit ?", [limite]).fetchall()
        return [dict(l) for l in linhas]

    def entregas(self, id_evento: str) -> list:
        """Para quem um aviso foi, por qual canal e como terminou."""
        with self._con() as con:
            linhas = con.execute("select usuario, canal, situacao, atualizado_real from entregas "
                                 "where id_evento = ? order by usuario, canal", [id_evento]).fetchall()
        return [dict(l) for l in linhas]


@lru_cache(maxsize=1)
def obter_avisos() -> Avisos:
    """Os avisos, no mesmo arquivo do registro de decisões e das assinaturas."""
    return Avisos(config.CAMINHO_REGISTRO)
