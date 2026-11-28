"""O que as rotas fazem, sem HTTP: liga o roteiro, o previsor e os registros de GPS.

Toda previsão passa por Previsor.prever_grupo, a mesma função que gerou os CSVs
de entrega. As rotas só montam a pergunta e formatam a resposta.
"""
import time
from collections import Counter
from functools import lru_cache

from nucleo import eventos as _eventos
from nucleo.passagens import passagens as _passagens
from nucleo.pedidos import responder
from nucleo.posicoes import Posicoes, PosicoesAoVivo
from nucleo.previsao import Previsor
from nucleo.roteiro import Roteiro
from nucleo.tempo import epoch, iso
from nucleo.trajeto import localizar, pontos_ate, proximos_pontos

from . import config
from . import fonte as chave_da_fonte

RECENTE_S = 300.0


class SemDados(Exception):
    """As tabelas necessárias ainda não foram geradas."""


class NaoEncontrado(Exception):
    """Linha, traçado, ponto ou veículo que não existe nos dados."""


class Servico:
    def __init__(self, caminho_pontos, caminho_vertices, caminho_trechos, caminho_posicoes):
        self.roteiro = Roteiro(caminho_pontos, caminho_vertices, caminho_trechos)
        self.previsor = Previsor(self.roteiro)
        self.replay = Posicoes(caminho_posicoes)
        self.aovivo = PosicoesAoVivo()

    def gps(self, em: float):
        """O GPS que responde pelo instante `em`.

        Com a chave no ao vivo, os instantes recentes (até 2 h atrás) vêm do GTFS-Realtime, mesmo que ele
        esteja vazio porque o feed caiu. Instantes mais antigos continuam no replay: é assim que a API do
        desafio, chamada com instantes do histórico, responde igual com a chave em qualquer posição.
        """
        if chave_da_fonte.ao_vivo() and em >= time.time() - self.aovivo.guardar_s:
            return self.aovivo
        return self.replay

    @property
    def posicoes(self):
        return self.gps(time.time())

    # ---------- roteiro ----------

    def linhas(self):
        saida = []
        for servico in sorted(self.roteiro.por_servico):
            tracados = [self.roteiro.tracados[s] for s in self.roteiro.por_servico[servico]]
            saida.append({
                "servico": servico,
                "tracados": [{"shape_id": t.shape_id, "destino": t.destino, "pontos": len(t.stop_ids)} for t in tracados],
            })
        return saida

    def tracado(self, shape_id: str):
        t = self.roteiro.tracados.get(shape_id)
        if t is None:
            raise NaoEncontrado(f"traçado {shape_id!r} não existe")
        return {
            "shape_id": t.shape_id, "servico": t.servico, "destino": t.destino,
            "extensao_m": round(float(t.dist[-1]), 1),
            "pontos": [
                {"stop_sequence": t.seqs[i], "stop_id": t.stop_ids[i], "stop_name": t.nomes[i], "dist_m": round(float(t.dist[i]), 1)}
                for i in range(len(t.stop_ids))
            ],
        }

    # ---------- previsão ----------

    def _formatar(self, em, stop_id, previsao, tracado=None):
        nome = ""
        if tracado is not None and stop_id in tracado.indices:
            nome = tracado.nomes[tracado.indices[stop_id][0]]
        return {
            "stop_id": stop_id, "stop_name": nome,
            "chegada_prevista": iso(previsao.chegada),
            "minutos": round((previsao.chegada - em) / 60, 1),
            "origem": previsao.origem,
        }

    def prever(self, em: float, veiculo: str, stop_ids):
        """A pergunta do desafio: quando o veículo chega a cada ponto da lista, que vem em ordem de trajeto."""
        registros = self.gps(em).disponiveis(veiculo, em)
        previsoes = self.previsor.prever_grupo(em, registros, list(stop_ids))
        return {
            "feita_em": iso(em), "id_veiculo": veiculo,
            "ultimo_gps": iso(registros[-1].t) if registros else None,
            "previsoes": [self._formatar(em, s, p) for s, p in zip(stop_ids, previsoes)],
        }

    def prever_veiculo(self, em: float, veiculo: str, quantos: int = 15):
        """Os próximos pontos do veículo, descobertos pela posição dele no traçado."""
        registros = self.gps(em).disponiveis(veiculo, em)
        if not registros:
            raise NaoEncontrado(f"veículo {veiculo!r} sem GPS nos 15 minutos antes de {iso(em)}")
        recentes = [r for r in registros if em - r.t <= RECENTE_S]
        local = localizar(self.roteiro, recentes)
        if local is None:
            raise NaoEncontrado(f"veículo {veiculo!r} sem posição recente num traçado conhecido em {iso(em)}")
        tracado, percorrido, fora = local
        pontos = proximos_pontos(tracado, percorrido, quantos)
        previsoes = self.previsor.prever_grupo(em, registros, pontos)
        return {
            "feita_em": iso(em), "id_veiculo": veiculo, "servico": registros[-1].servico,
            "shape_id": tracado.shape_id, "destino": tracado.destino,
            "ultimo_gps": iso(registros[-1].t), "percorrido_m": round(percorrido, 1), "fora_do_tracado_m": round(fora, 1),
            "previsoes": [self._formatar(em, s, p, tracado) for s, p in zip(pontos, previsoes)],
        }

    def prever_ponto(self, em: float, stop_id: str, servico: str = None, limite: int = 5):
        """Os próximos ônibus a chegar num ponto: a pergunta do passageiro."""
        shapes = [s for s in self.roteiro.por_ponto.get(stop_id, ())
                  if servico is None or self.roteiro.tracados[s].servico == servico]
        if not shapes:
            raise NaoEncontrado(f"ponto {stop_id!r} não existe" + (f" na linha {servico!r}" if servico else ""))
        ultimos = self.gps(em).ultimos(em, shape_ids=shapes, recente_s=RECENTE_S)
        fonte = self.gps(em).em_memoria(ultimos, em - 900.0, em)
        chegadas = []
        for veiculo in ultimos:
            registros = fonte.disponiveis(veiculo, em)
            local = localizar(self.roteiro, registros)
            if local is None:
                continue
            tracado, percorrido, _ = local
            pontos = pontos_ate(tracado, percorrido, stop_id)
            if not pontos:
                continue
            previsao = self.previsor.prever_grupo(em, registros, pontos)[-1]
            item = self._formatar(em, stop_id, previsao, tracado)
            item.update({
                "id_veiculo": veiculo, "servico": tracado.servico, "destino": tracado.destino,
                "pontos_a_frente": len(pontos), "ultimo_gps": iso(registros[-1].t),
            })
            chegadas.append(item)
        chegadas.sort(key=lambda c: c["chegada_prevista"])
        return {"em": iso(em), "stop_id": stop_id, "chegadas": chegadas[:limite]}

    def veiculos(self, em: float, servico: str):
        """Onde está cada ônibus da linha no instante `em`."""
        if servico not in self.roteiro.por_servico:
            raise NaoEncontrado(f"linha {servico!r} não existe")
        saida = []
        for veiculo, r in self.gps(em).ultimos(em, servico=servico, recente_s=RECENTE_S).items():
            local = localizar(self.roteiro, [r])
            item = {"id_veiculo": veiculo, "lat": r.lat, "lon": r.lon, "ultimo_gps": iso(r.t),
                    "shape_id": r.shape_id or None, "destino": None, "percorrido_m": None, "proximo_ponto": None}
            if local is not None:
                tracado, percorrido, _ = local
                proximos = proximos_pontos(tracado, percorrido, 1)
                item.update({"destino": tracado.destino, "percorrido_m": round(percorrido, 1),
                             "proximo_ponto": proximos[0] if proximos else None})
            saida.append(item)
        return {"em": iso(em), "servico": servico, "veiculos": saida}

    def lote(self, pedidos):
        """Responde uma lista de pedidos no formato de entrega. É o que gera o CSV."""
        instantes = {p["feita_em"] for p in pedidos}
        tempos = [epoch(i) for i in instantes]
        fonte = self.gps(min(tempos)).em_memoria({p["id_veiculo"] for p in pedidos}, min(tempos) - 900.0, max(tempos))
        linhas, _ = responder(pedidos, fonte, self.previsor)
        return linhas

    # ---- passagens, intervalos e eventos ----

    def _linha(self, servico: str):
        if servico not in self.roteiro.por_servico:
            raise NaoEncontrado(f"linha {servico!r} não existe")

    def passagens_no_ponto(self, em: float, stop_id: str, servico: str, janela_s: float = 3600.0):
        """Quem passou num ponto, e com que intervalo, com o que se sabia em `em`."""
        self._linha(servico)
        shapes = [s for s in self.roteiro.por_servico[servico] if stop_id in self.roteiro.tracados[s].indices]
        if not shapes:
            raise NaoEncontrado(f"ponto {stop_id!r} não existe na linha {servico!r}")
        todas = _passagens(self.roteiro, self.gps(em).da_linha(servico, em, janela_s))
        saida = []
        for shape_id in shapes:
            tracado = self.roteiro.tracados[shape_id]
            no_ponto = sorted((p for p in todas if p.shape_id == shape_id and p.stop_id == stop_id), key=lambda p: p.t)
            intervalos = [b.t - a.t for a, b in zip(no_ponto, no_ponto[1:])]
            saida.append({
                "shape_id": shape_id, "destino": tracado.destino,
                "mediana_s": round(sorted(intervalos)[len(intervalos) // 2], 1) if intervalos else None,
                "passagens": [
                    {"id_veiculo": p.id_veiculo, "horario": iso(p.t),
                     "intervalo_s": None if i == 0 else round(p.t - no_ponto[i - 1].t, 1)}
                    for i, p in enumerate(no_ponto)
                ],
            })
        return {"em": iso(em), "janela_min": round(janela_s / 60), "stop_id": stop_id, "servico": servico, "sentidos": saida}

    def intervalos(self, em: float, servico: str, janela_s: float = 3600.0):
        """Por sentido da linha: ponto de medição, mediana do intervalo, comboios e buracos."""
        self._linha(servico)
        resumo = _eventos.resumo_de_intervalos(self.roteiro, servico, self.gps(em).da_linha(servico, em, janela_s))
        return {"em": iso(em), "janela_min": round(janela_s / 60), "servico": servico, "sentidos": [
            {"shape_id": r["shape_id"], "destino": r["destino"], "stop_id": r["stop_id"], "stop_name": r["stop_name"],
             "passagens": r["passagens"],
             "mediana_s": None if r["mediana_s"] is None else round(r["mediana_s"], 1),
             "maior_s": None if r["maior_s"] is None else round(r["maior_s"], 1),
             "comboios": r["comboios"], "buracos": r["buracos"]}
            for r in resumo]}

    def detectar_eventos(self, em: float, servico: str, janela_s: float = 3600.0):
        """Eventos candidatos de uma linha, como objetos Evento."""
        self._linha(servico)
        return _eventos.detectar(self.roteiro, servico, self.gps(em).da_linha(servico, em, janela_s), em)

    def eventos(self, em: float, servico: str, janela_s: float = 3600.0, tipo: str = None, confianca_min: float = 0.0,
                recentes_s: float = None):
        """`recentes_s` deixa só o que foi detectado nos últimos segundos: é o que ainda importa ao passageiro."""
        encontrados = [e for e in self.detectar_eventos(em, servico, janela_s)
                       if (tipo is None or e.tipo == tipo) and e.confianca >= confianca_min
                       and (recentes_s is None or em - e.detectado_em <= recentes_s)]
        return {"em": iso(em), "janela_min": round(janela_s / 60), "servico": servico,
                "eventos": [evento_como_dicionario(e) for e in encontrados]}

    def metricas(self, em: float):
        """Retrato da frota no instante `em`: quantos veículos, em quantas linhas, e quantos dá para localizar."""
        frota = self.gps(em).frota_ativa(em)
        com_tracado = sum(1 for r in frota.values() if r.shape_id in self.roteiro.tracados)
        # Só linhas que existem no roteiro: a frota traz códigos como "GARAG", que não são linha.
        linhas = Counter(r.servico for r in frota.values() if r.servico in self.roteiro.por_servico)
        return {
            "em": iso(em),
            "veiculos_ativos": len(frota),
            "linhas_ativas": len(linhas),
            "veiculos_com_tracado": com_tracado,
            "com_tracado_pct": round(100 * com_tracado / len(frota), 1) if frota else None,
            "ultimo_gps": iso(max(r.t for r in frota.values())) if frota else None,
            "linhas_com_mais_veiculos": [{"servico": s, "veiculos": n} for s, n in linhas.most_common(12)],
        }

    def janelas(self):
        """Os dias do replay. Não mudam com a chave: são os sábados que o simulador oferece."""
        return [{"dia": dia, "primeiro_registro": iso(inicio), "ultimo_registro": iso(fim),
                 "registros": n, "veiculos": veiculos}
                for dia, inicio, fim, n, veiculos in self.replay.janelas()]


@lru_cache(maxsize=1)
def obter_servico() -> Servico:
    """O serviço carregado uma vez, na primeira requisição que precisa dele."""
    faltando = [nome for nome, caminho in config.TABELAS.items() if not caminho.is_file()]
    if faltando:
        raise SemDados("tabelas ausentes: " + ", ".join(faltando))
    t = config.TABELAS
    return Servico(t["tracado_pontos"], t["tracado_vertices"], t["tempos_trecho"], t["posicoes"])


@lru_cache(maxsize=1)
def obter_registro():
    """O registro de triagens e decisões, aberto uma vez."""
    from agente.registro import Registro
    return Registro(config.CAMINHO_REGISTRO)


@lru_cache(maxsize=1)
def obter_cliente_do_modelo():
    """Cliente da API do Claude, ou None se a chave não foi configurada."""
    if not config.tem_chave_do_modelo():
        return None
    import anthropic
    return anthropic.Anthropic(timeout=120.0)


def evento_como_dicionario(evento) -> dict:
    return {"id_evento": evento.id_evento, "detectado_em": iso(evento.detectado_em), "tipo": evento.tipo,
            "servico": evento.servico, "id_veiculo": evento.id_veiculo or None, "stop_id": evento.stop_id or None,
            "shape_id": evento.shape_id or None, "descricao": evento.descricao, "evidencia": evento.evidencia,
            "confianca": evento.confianca, "modelo_detector": evento.modelo_detector}
