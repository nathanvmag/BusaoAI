"""Registro das triagens do agente e das decisões do operador.

Um arquivo SQLite. É o que precisa sobreviver a um reinício do serviço: quem
recomendou o quê, com quais consultas, e o que a pessoa decidiu.

Nenhum aviso é considerado publicado sem uma decisão humana gravada aqui.
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from nucleo.tempo import iso

DECISOES = ("aceitou", "rejeitou", "ajustou")
COLUNAS_CSV = ["id_evento", "avaliado_em", "modelo_triagem", "confianca_triagem", "recomendacao", "texto_sugerido",
               "justificativa", "decisao_humana", "operador", "decidido_em", "texto_final"]

_ESQUEMA = """
create table if not exists triagens (
    id_evento text primary key,
    servico text not null,
    tipo text not null,
    em real not null,                 -- instante simulado da triagem (epoch, s)
    evento text not null,             -- o evento do detector, em JSON
    modelo_triagem text not null,
    confianca_triagem real not null,
    recomendacao text not null,
    texto_sugerido text not null,
    justificativa text not null,
    precisa_de_atencao integer not null,
    rastro text not null,             -- consultas feitas pelo agente, em JSON
    uso text not null,
    avaliado_real real not null,      -- relógio de parede (epoch, s)
    fonte text not null default 'replay'  -- replay ou aovivo: de onde veio o GPS do evento
);
create table if not exists decisoes (
    id_evento text primary key references triagens(id_evento),
    decisao_humana text not null,
    operador text not null,
    texto_final text not null,
    decidido_real real not null
);
"""


class JaDecidido(Exception):
    pass


class Registro:
    def __init__(self, caminho):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self._memoria = sqlite3.connect(":memory:", check_same_thread=False) if self.caminho == ":memory:" else None
        with self._con() as con:
            con.executescript(_ESQUEMA)
            # Arquivos de antes da chave ao vivo: toda triagem deles é do replay.
            colunas = {c[1] for c in con.execute("pragma table_info(triagens)")}
            if "fonte" not in colunas:
                con.execute("alter table triagens add column fonte text not null default 'replay'")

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

    # ---------- triagens ----------

    def gravar_triagem(self, evento: dict, em: float, triagem, agora: float = None, fonte: str = "replay"):
        with self._con() as con:
            if con.execute("select 1 from decisoes where id_evento = ?", [evento["id_evento"]]).fetchone():
                raise JaDecidido(f"o evento {evento['id_evento']} já foi decidido; a triagem não pode ser refeita")
            con.execute("delete from triagens where id_evento = ?", [evento["id_evento"]])
            con.execute(
                "insert into triagens (id_evento, servico, tipo, em, evento, modelo_triagem, confianca_triagem, "
                "recomendacao, texto_sugerido, justificativa, precisa_de_atencao, rastro, uso, avaliado_real, fonte) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [evento["id_evento"], evento["servico"], evento["tipo"], em, json.dumps(evento, ensure_ascii=False),
                 triagem.modelo_triagem, triagem.confianca_triagem, triagem.recomendacao, triagem.texto_sugerido,
                 triagem.justificativa, int(triagem.precisa_de_atencao), json.dumps(triagem.rastro, ensure_ascii=False),
                 json.dumps(triagem.uso), time.time() if agora is None else agora, fonte])

    def _montar(self, linha):
        d = dict(linha)
        d["evento"], d["rastro"], d["uso"] = json.loads(d["evento"]), json.loads(d["rastro"]), json.loads(d["uso"])
        d["precisa_de_atencao"] = bool(d["precisa_de_atencao"])
        d["avaliado_em"] = iso(d["em"])
        decidida = d.get("decisao_humana") is not None
        d["decisao"] = None if not decidida else {
            "decisao_humana": d["decisao_humana"], "operador": d["operador"], "texto_final": d["texto_final"],
            # No replay, o relógio simulado avança o tempo que a pessoa levou para decidir.
            "decidido_em": iso(d["em"] + max(0.0, d["decidido_real"] - d["avaliado_real"])),
        }
        for chave in ("decisao_humana", "operador", "texto_final", "decidido_real", "avaliado_real", "em"):
            d.pop(chave, None)
        return d

    _SELECAO = ("select t.*, d.decisao_humana, d.operador, d.texto_final, d.decidido_real "
                "from triagens t left join decisoes d using (id_evento) ")

    def triagem(self, id_evento: str):
        with self._con() as con:
            linha = con.execute(self._SELECAO + "where t.id_evento = ?", [id_evento]).fetchone()
        return None if linha is None else self._montar(linha)

    def triagens(self, pendentes: bool = False, servico: str = None, limite: int = 200):
        """As mais urgentes primeiro: as que pedem atenção, depois as de maior confiança."""
        filtro, parametros = [], []
        if pendentes:
            filtro.append("d.id_evento is null")
        if servico:
            filtro.append("t.servico = ?")
            parametros.append(servico)
        onde = ("where " + " and ".join(filtro) + " ") if filtro else ""
        with self._con() as con:
            linhas = con.execute(self._SELECAO + onde + "order by t.precisa_de_atencao desc, t.confianca_triagem desc, "
                                 "t.avaliado_real limit ?", parametros + [limite]).fetchall()
        return [self._montar(l) for l in linhas]

    def triagens_na_ultima_hora(self, agora: float = None) -> int:
        agora = time.time() if agora is None else agora
        with self._con() as con:
            return con.execute("select count(*) from triagens where avaliado_real > ?", [agora - 3600]).fetchone()[0]

    # ---------- decisões ----------

    def decidir(self, id_evento: str, decisao: str, operador: str, texto_final: str = None, agora: float = None):
        """Grava a decisão do operador. Devolve a triagem já com a decisão."""
        if decisao not in DECISOES:
            raise ValueError(f"decisão inválida: {decisao!r}. Use uma de: {', '.join(DECISOES)}")
        operador = (operador or "").strip()
        if not operador:
            raise ValueError("informe quem decidiu")
        atual = self.triagem(id_evento)
        if atual is None:
            raise KeyError(id_evento)
        if atual["decisao"] is not None:
            raise JaDecidido(f"o evento {id_evento} já foi decidido por {atual['decisao']['operador']}")
        texto = (texto_final or "").strip()
        if decisao == "ajustou" and not texto:
            raise ValueError("para ajustar, informe o texto final")
        if decisao == "aceitou":
            # Aceitar é publicar exatamente o que o agente sugeriu, ou não publicar nada.
            texto = atual["texto_sugerido"] if atual["recomendacao"] == "avisar" else ""
        with self._con() as con:
            con.execute("insert into decisoes values (?, ?, ?, ?, ?)",
                        [id_evento, decisao, operador, texto, time.time() if agora is None else agora])
        return self.triagem(id_evento)

    def decisoes_recentes(self, tipo: str = None, limite: int = 6):
        """Resumo curto das últimas decisões, para o agente manter o critério do operador."""
        with self._con() as con:
            linhas = con.execute(
                "select t.tipo, t.servico, t.recomendacao, t.justificativa, d.decisao_humana, d.texto_final "
                "from decisoes d join triagens t using (id_evento) "
                + ("where t.tipo = ? " if tipo else "") + "order by d.decidido_real desc limit ?",
                ([tipo] if tipo else []) + [limite]).fetchall()
        return [{"tipo": l["tipo"], "linha": l["servico"], "agente_recomendou": l["recomendacao"],
                 "justificativa_do_agente": l["justificativa"][:200], "operador": l["decisao_humana"],
                 "texto_publicado": l["texto_final"] or None} for l in linhas]

    def resumo(self):
        """Concordância entre o agente e o operador: a meta da Prefeitura é 85%."""
        decididas = [t for t in self.triagens(limite=100000) if t["decisao"] is not None]
        contagem = {d: sum(1 for t in decididas if t["decisao"]["decisao_humana"] == d) for d in DECISOES}
        total = len(decididas)
        concordam = contagem["aceitou"] + contagem["ajustou"]
        with self._con() as con:
            triadas = con.execute("select count(*) from triagens").fetchone()[0]
            usos = [json.loads(u[0]) for u in con.execute("select uso from triagens").fetchall()]
        entrada = sum(u.get("tokens_entrada", 0) for u in usos)
        saida = sum(u.get("tokens_saida", 0) for u in usos)
        return {"triagens": triadas, "decididas": total, "pendentes": triadas - total, **contagem,
                "tokens_entrada": entrada, "tokens_saida": saida,
                "concordancia": None if total == 0 else round(100 * concordam / total, 1),
                "como_e_calculada": "aceitou e ajustou contam como concordância com a recomendação; rejeitou conta como discordância"}

    def linhas_csv(self):
        """Decisões no formato de referencias/modelo-decisoes.csv, em ordem de avaliação.

        Só as do replay: o arquivo é entrega do desafio, sobre os sábados do histórico.
        """
        decididas = sorted((t for t in self.triagens(limite=100000)
                            if t["decisao"] is not None and t.get("fonte", "replay") == "replay"),
                           key=lambda t: (t["avaliado_em"], t["id_evento"]))
        return [[t["id_evento"], t["avaliado_em"], t["modelo_triagem"], f"{t['confianca_triagem']:.2f}", t["recomendacao"],
                 t["texto_sugerido"], t["justificativa"], t["decisao"]["decisao_humana"], t["decisao"]["operador"],
                 t["decisao"]["decidido_em"], t["decisao"]["texto_final"]] for t in decididas]
