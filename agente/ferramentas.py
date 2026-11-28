"""As consultas que o agente de triagem pode fazer.

Cada ferramenta chama a mesma função que atende a rota da API. O instante e a
linha vêm do evento em análise, nunca do modelo: o agente não consegue olhar
para depois do instante da triagem nem para outra linha.

As respostas são pequenas de propósito. O agente pede mais se precisar.
"""
import json

from api.servico import NaoEncontrado
from nucleo.tempo import iso
from nucleo.trajeto import localizar

PASSAGENS_MAX = 8
VEICULOS_MAX = 30
TRAJETO_MAX = 10


def _ferramenta(nome, descricao, propriedades):
    return {
        "name": nome, "description": descricao, "strict": True,
        "input_schema": {"type": "object", "properties": propriedades,
                         "required": list(propriedades), "additionalProperties": False},
    }


DEFINICOES = [
    _ferramenta("consultar_intervalos",
                "Resumo dos intervalos da linha na última hora, por sentido: ponto de medição, número de passagens, "
                "mediana do intervalo, maior intervalo, comboios e buracos. Use para saber o que é normal nesta linha.", {}),
    _ferramenta("consultar_passagens",
                "Últimas passagens de veículos da linha por um ponto, com o intervalo entre elas, por sentido. "
                "Use para conferir se um intervalo é anormal naquele ponto.",
                {"stop_id": {"type": "string", "description": "Código do ponto, como aparece no evento"}}),
    _ferramenta("consultar_veiculos",
                "Onde está cada ônibus da linha agora: sentido, próximo ponto e idade do último GPS. "
                "Use para saber se há veículo a caminho.", {}),
    _ferramenta("consultar_previsao",
                "Próximas chegadas previstas num ponto, em minutos, com a origem da conta. "
                "Use para dizer ao passageiro quanto falta para o próximo ônibus.",
                {"stop_id": {"type": "string", "description": "Código do ponto"}}),
    _ferramenta("consultar_trajeto",
                "Últimas posições de um veículo: horário, metros percorridos no traçado e distância até o traçado. "
                "Use para separar desvio real de ruído de GPS, ou para ver se o veículo está parado.",
                {"id_veiculo": {"type": "string", "description": "Código do veículo"}}),
    _ferramenta("consultar_roteiro",
                "Pontos de um traçado ao redor de um ponto, em ordem de trajeto. Use para saber quais pontos um evento afeta.",
                {"shape_id": {"type": "string", "description": "Código do traçado"},
                 "stop_id": {"type": "string", "description": "Ponto de referência; vazio para o início do traçado"}}),
    _ferramenta("consultar_decisoes",
                "Decisões recentes do operador humano em eventos do mesmo tipo: o que o agente recomendou e o que o operador decidiu. "
                "Use para manter o mesmo critério do operador.",
                {"tipo": {"type": "string", "enum": ["comboio", "buraco", "desvio", "atraso"]}}),
]


class Ferramentas:
    def __init__(self, servico, linha: str, em: float, registro=None):
        self.servico, self.linha, self.em, self.registro = servico, linha, em, registro

    def executar(self, nome: str, entrada: dict):
        """Roda uma ferramenta. Devolve (texto para o modelo, se deu erro)."""
        metodo = getattr(self, "_" + nome, None)
        if metodo is None:
            return f"Ferramenta desconhecida: {nome}", True
        try:
            return json.dumps(metodo(**(entrada or {})), ensure_ascii=False), False
        except NaoEncontrado as erro:
            return f"Não encontrado: {erro}", True
        except TypeError as erro:
            return f"Entrada inválida para {nome}: {erro}", True

    def _consultar_intervalos(self):
        resumo = self.servico.intervalos(self.em, self.linha)
        return [{"sentido": s["destino"], "ponto_de_medicao": s["stop_name"], "stop_id": s["stop_id"],
                 "passagens": s["passagens"],
                 "mediana_min": None if s["mediana_s"] is None else round(s["mediana_s"] / 60, 1),
                 "maior_intervalo_min": None if s["maior_s"] is None else round(s["maior_s"] / 60, 1),
                 "comboios": s["comboios"], "buracos": s["buracos"]} for s in resumo["sentidos"]]

    def _consultar_passagens(self, stop_id: str):
        corpo = self.servico.passagens_no_ponto(self.em, stop_id, self.linha)
        return [{"sentido": s["destino"],
                 "mediana_min": None if s["mediana_s"] is None else round(s["mediana_s"] / 60, 1),
                 "minutos_desde_a_ultima": (round((self.em - _epoch(s["passagens"][-1]["horario"])) / 60, 1)
                                            if s["passagens"] else None),
                 "passagens": [{"veiculo": p["id_veiculo"], "horario": p["horario"][11:19],
                                "intervalo_min": None if p["intervalo_s"] is None else round(p["intervalo_s"] / 60, 1)}
                               for p in s["passagens"][-PASSAGENS_MAX:]]} for s in corpo["sentidos"]]

    def _consultar_veiculos(self):
        corpo = self.servico.veiculos(self.em, self.linha)
        saida = []
        for v in corpo["veiculos"][:VEICULOS_MAX]:
            saida.append({"veiculo": v["id_veiculo"], "sentido": v["destino"], "proximo_ponto": v["proximo_ponto"],
                          "km_no_tracado": None if v["percorrido_m"] is None else round(v["percorrido_m"] / 1000, 1),
                          "gps_ha_s": round(self.em - _epoch(v["ultimo_gps"]))})
        return {"total": len(corpo["veiculos"]), "veiculos": saida}

    def _consultar_previsao(self, stop_id: str):
        corpo = self.servico.prever_ponto(self.em, stop_id, self.linha, limite=4)
        return [{"veiculo": c["id_veiculo"], "sentido": c["destino"], "minutos": c["minutos"],
                 "pontos_a_frente": c["pontos_a_frente"], "origem": c["origem"]} for c in corpo["chegadas"]]

    def _consultar_trajeto(self, id_veiculo: str):
        registros = self.servico.gps(self.em).disponiveis(id_veiculo, self.em)
        if not registros:
            raise NaoEncontrado(f"veículo {id_veiculo!r} sem GPS nos últimos 15 minutos")
        saida, posicao = [], None
        for r in registros:
            tracado = self.servico.roteiro.tracados.get(r.shape_id)
            projecao = tracado.projetar_seguindo(r.lat, r.lon, posicao) if tracado is not None else None
            if projecao is not None and projecao[1] <= 60:
                posicao = projecao[0]
            saida.append({"horario": iso(r.t)[11:19], "tracado": r.shape_id or None,
                          "m_no_tracado": None if projecao is None else round(projecao[0]),
                          "m_fora_do_tracado": None if projecao is None else round(projecao[1])})
        passo = max(1, len(saida) // TRAJETO_MAX)
        return {"registros_em_15_min": len(saida), "amostra": (saida[::passo] + saida[-1:])[-TRAJETO_MAX - 1:]}

    def _consultar_roteiro(self, shape_id: str, stop_id: str):
        t = self.servico.roteiro.tracados.get(shape_id)
        if t is None or t.servico != self.linha:
            raise NaoEncontrado(f"traçado {shape_id!r} não existe na linha {self.linha!r}")
        centro = t.indices[stop_id][0] if stop_id in t.indices else 0
        inicio, fim = max(0, centro - 4), min(len(t.stop_ids), centro + 11)
        return {"sentido": t.destino, "total_de_pontos": len(t.stop_ids),
                "pontos": [{"ordem": i, "stop_id": t.stop_ids[i], "nome": t.nomes[i]} for i in range(inicio, fim)]}

    def _consultar_decisoes(self, tipo: str):
        if self.registro is None:
            return []
        return self.registro.decisoes_recentes(tipo=tipo, limite=6)


def _epoch(texto_iso: str) -> float:
    from nucleo.tempo import epoch
    return epoch(texto_iso)
