"""Ferramentas do agente do passageiro: as perguntas do dia a dia respondidas com os dados da API.

Cada função recebe argumentos simples, chama o mesmo Servico das rotas /v1/... e
devolve um dicionário pequeno, pronto para virar texto. Nenhum número sai daqui
sem ter vindo do roteiro, dos trechos aprendidos ou do GPS.
"""
import math
import unicodedata
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import duckdb

from nucleo.tempo import epoch

from . import config
from .servico import NaoEncontrado, obter_servico

RIO = ZoneInfo("America/Sao_Paulo")


# O dia do replay que a conversa escolheu (no simulador). Vale só durante a resposta àquela conversa.
INSTANTE_DA_CONVERSA: ContextVar = ContextVar("instante_da_conversa", default=None)


def agora() -> float:
    """O instante das consultas: o da conversa, o relógio simulado do replay ou, sem eles, o relógio de verdade."""
    da_conversa = INSTANTE_DA_CONVERSA.get()
    if da_conversa is not None:
        return da_conversa
    if config.RELOGIO_INICIAL is not None:
        return config.RELOGIO_INICIAL.timestamp()
    return datetime.now(timezone.utc).timestamp()


def hora_local(t: float) -> str:
    return datetime.fromtimestamp(t, RIO).strftime("%H:%M")


def _norm(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def _distancia_m(lat1, lon1, lat2, lon2) -> float:
    """Distância em linha reta. Na escala de um bairro, a aproximação plana basta."""
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return 6_371_000 * math.hypot(x, y)


@lru_cache(maxsize=1)
def _pontos():
    """Um registro por ponto: nome, posição e as linhas que passam nele."""
    linhas = duckdb.execute(
        """
        select stop_id, any_value(stop_name), avg(lat), avg(lon), list(distinct servico order by servico)
        from read_parquet(?) group by stop_id
        """,
        [str(config.TABELAS["tracado_pontos"])],
    ).fetchall()
    return {
        stop_id: {"stop_id": stop_id, "nome": nome, "lat": lat, "lon": lon, "linhas": servicos, "_busca": _norm(nome)}
        for stop_id, nome, lat, lon, servicos in linhas
    }


def _nome_ponto(stop_id: str) -> str:
    p = _pontos().get(stop_id)
    return p["nome"] if p else stop_id


def _resumo_ponto(p, distancia=None):
    item = {"stop_id": p["stop_id"], "nome": p["nome"], "linhas": p["linhas"][:15]}
    if len(p["linhas"]) > 15:
        item["mais_linhas"] = len(p["linhas"]) - 15
    if distancia is not None:
        item["distancia_m"] = round(distancia)
    return item


# ---------------------------------------------------------------- ferramentas


def buscar_pontos(texto: str = None, lat: float = None, lon: float = None, linha: str = None, limite: int = 6):
    pontos = list(_pontos().values())
    if linha:
        pontos = [p for p in pontos if linha in p["linhas"]]
    if texto:
        palavras = _norm(texto).split()
        pontos = [p for p in pontos if all(w in p["_busca"] for w in palavras)]
    limite = max(1, min(int(limite or 6), 15))
    if lat is not None and lon is not None:
        com_dist = sorted(((_distancia_m(lat, lon, p["lat"], p["lon"]), p) for p in pontos), key=lambda x: x[0])
        achados = [_resumo_ponto(p, d) for d, p in com_dist[:limite]]
    else:
        pontos.sort(key=lambda p: -len(p["linhas"]))
        achados = [_resumo_ponto(p) for p in pontos[:limite]]
    if not achados:
        return {"pontos": [], "aviso": "Nenhum ponto encontrado. Tente outro nome, uma linha ou a localização."}
    return {"pontos": achados}


def proximos_onibus(stop_id: str, linha: str = None):
    em = agora()
    resposta = obter_servico().prever_ponto(em, stop_id, linha or None, limite=6)
    chegadas = []
    for c in resposta["chegadas"]:
        chegadas.append({
            "linha": c["servico"], "destino": c["destino"],
            "chega_em_min": max(0.0, c["minutos"]), "horario": hora_local(epoch(c["chegada_prevista"])),
            "pontos_a_frente": c["pontos_a_frente"],
            "gps_ha_min": round((em - epoch(c["ultimo_gps"])) / 60, 1),
            "id_veiculo": c["id_veiculo"],
        })
    saida = {"ponto": _nome_ponto(stop_id), "stop_id": stop_id, "agora": hora_local(em), "chegadas": chegadas}
    if not chegadas:
        saida["aviso"] = "Nenhum ônibus com GPS recente vindo para este ponto agora."
    return saida


def onibus_da_linha(linha: str):
    em = agora()
    resposta = obter_servico().veiculos(em, linha)
    por_destino = {}
    for v in resposta["veiculos"]:
        destino = v["destino"] or "fora de um traçado conhecido"
        por_destino.setdefault(destino, []).append({
            "id_veiculo": v["id_veiculo"],
            "proximo_ponto": _nome_ponto(v["proximo_ponto"]) if v["proximo_ponto"] else None,
            "gps_ha_min": round((em - epoch(v["ultimo_gps"])) / 60, 1),
        })
    return {
        "linha": linha, "agora": hora_local(em), "total_em_circulacao": len(resposta["veiculos"]),
        "por_sentido": [{"destino": d, "onibus": vs[:8], "quantidade": len(vs)} for d, vs in por_destino.items()],
    }


RAIO_CAMINHADA_M = 400


def _ao_redor(stop_ids, raio_m=RAIO_CAMINHADA_M):
    """Os pontos a até raio_m de algum dos pontos dados, com a distância até o mais perto deles.

    Um lugar como a Central do Brasil tem dezenas de pontos com nomes diferentes; sem isso,
    a busca por nome acha um só e quase nenhuma linha para exatamente nele.
    """
    todos = _pontos()
    base = [todos[s] for s in stop_ids if s in todos]
    perto = {}
    for p in todos.values():
        d = min((_distancia_m(b["lat"], b["lon"], p["lat"], p["lon"]) for b in base), default=math.inf)
        if d <= raio_m:
            perto[p["stop_id"]] = d
    return perto


def linhas_entre(origem_stop_ids: list, destino_stop_ids: list):
    """Linhas diretas (sem baldeação) que passam perto da origem e, depois, perto do destino."""
    roteiro = obter_servico().roteiro
    origens = _ao_redor(origem_stop_ids)
    destinos = _ao_redor(destino_stop_ids)
    melhores = {}
    for origem in origens:
        for shape_id in roteiro.por_ponto.get(origem, ()):
            t = roteiro.tracados[shape_id]
            for i in t.indices.get(origem, ()):
                for d in destinos:
                    for j in t.indices.get(d, ()):
                        if j <= i:
                            continue
                        minutos = float(t.acumulado_s[j] - t.acumulado_s[i]) / 60
                        custo = minutos + (origens[origem] + destinos[d]) / 80    # caminhada a 80 m/min
                        atual = melhores.get(shape_id)
                        if atual is None or custo < atual["_custo"]:
                            melhores[shape_id] = {
                                "linha": t.servico, "destino": t.destino,
                                "embarque": t.nomes[i], "embarque_stop_id": origem,
                                "desembarque": t.nomes[j], "desembarque_stop_id": d,
                                "paradas": j - i, "viagem_min": round(minutos, 1),
                                "caminhada_m": round(origens[origem] + destinos[d]), "_custo": custo,
                            }
    opcoes = sorted(melhores.values(), key=lambda o: o["_custo"])[:6]
    for o in opcoes:
        del o["_custo"]
    if not opcoes:
        return {"opcoes": [], "aviso": "Nenhuma linha direta liga esses lugares. Pode precisar de baldeação."}
    return {"opcoes": opcoes, "nota": (
        f"Considera pontos a até {RAIO_CAMINHADA_M} m dos informados. viagem_min é o tempo típico dentro do ônibus, "
        "aprendido nos dados, sem a espera no ponto. caminhada_m soma a caminhada até o embarque e depois do desembarque.")}


def previsao_do_onibus(id_veiculo: str, ate_stop_id: str = None):
    em = agora()
    resposta = obter_servico().prever_veiculo(em, id_veiculo, quantos=40)
    proximos = [{"ponto": p["stop_name"], "stop_id": p["stop_id"], "chega_em_min": max(0.0, p["minutos"]),
                 "horario": hora_local(epoch(p["chegada_prevista"]))} for p in resposta["previsoes"]]
    if ate_stop_id:
        alvo = [p for p in proximos if p["stop_id"] == ate_stop_id]
        if not alvo:
            raise NaoEncontrado(f"o ponto {ate_stop_id} não está nos próximos 40 pontos deste ônibus")
        proximos = alvo
    return {"linha": resposta["servico"], "destino": resposta["destino"], "agora": hora_local(em),
            "proximos_pontos": proximos[:15]}


def buscar_linhas(texto: str):
    alvo = _norm(texto)
    achadas = []
    for item in obter_servico().linhas():
        if alvo == _norm(item["servico"]) or any(alvo in _norm(t["destino"] or "") for t in item["tracados"]):
            achadas.append({"linha": item["servico"], "sentidos": [t["destino"] for t in item["tracados"]]})
    achadas.sort(key=lambda x: (x["linha"] != texto.strip(), x["linha"]))
    return {"linhas": achadas[:10], "total": len(achadas)}


# ------------------------------------------------------ definição para o Claude

DEFINICOES = [
    {
        "name": "buscar_pontos",
        "description": (
            "Acha pontos de ônibus do Rio por nome (ex.: 'Central do Brasil', 'Barão'), por coordenada "
            "(lat/lon da localização do passageiro, ordena pelos mais próximos) e/ou pela linha que passa "
            "neles. Devolve stop_id, nome, linhas e distância. Use antes de qualquer previsão num ponto."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "texto": {"type": "string", "description": "Parte do nome do ponto."},
                "lat": {"type": "number", "description": "Latitude, ex.: -22.9068"},
                "lon": {"type": "number", "description": "Longitude, ex.: -43.1729"},
                "linha": {"type": "string", "description": "Só pontos onde passa esta linha, ex.: '371'."},
                "limite": {"type": "integer", "description": "Quantos pontos devolver (1 a 15, padrão 6)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "proximos_onibus",
        "description": (
            "Próximos ônibus a chegar num ponto, com minutos e horário previstos pela API de previsão. "
            "É a resposta para 'quando passa o ônibus?'. Filtre por linha quando o passageiro disser qual."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "stop_id": {"type": "string", "description": "stop_id vindo de buscar_pontos."},
                "linha": {"type": "string", "description": "Opcional: só esta linha."},
            },
            "required": ["stop_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onibus_da_linha",
        "description": "Quantos ônibus de uma linha estão rodando agora, em cada sentido, e qual o próximo ponto de cada um.",
        "input_schema": {
            "type": "object",
            "properties": {"linha": {"type": "string", "description": "Número da linha, ex.: '371' ou '006'."}},
            "required": ["linha"],
            "additionalProperties": False,
        },
    },
    {
        "name": "linhas_entre",
        "description": (
            "Linhas diretas (sem baldeação) entre a origem e o destino, com o tempo típico dentro do ônibus e a "
            "caminhada. Passe os stop_ids de buscar_pontos de cada lado; a ferramenta já considera os pontos a até "
            "400 m deles, então 3 a 5 de cada lado bastam."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "origem_stop_ids": {"type": "array", "items": {"type": "string"}},
                "destino_stop_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["origem_stop_ids", "destino_stop_ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "previsao_do_onibus",
        "description": (
            "Para quem já está dentro de um ônibus: os próximos pontos dele e o horário previsto em cada um. "
            "Precisa do id_veiculo (vem de proximos_onibus ou onibus_da_linha). Com ate_stop_id, só aquele ponto."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "id_veiculo": {"type": "string"},
                "ate_stop_id": {"type": "string", "description": "Opcional: o ponto onde a pessoa vai descer."},
            },
            "required": ["id_veiculo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_linhas",
        "description": "Acha linhas pelo número ou por um bairro/destino que aparece no letreiro (ex.: 'Copacabana').",
        "input_schema": {
            "type": "object",
            "properties": {"texto": {"type": "string"}},
            "required": ["texto"],
            "additionalProperties": False,
        },
    },
]

FUNCOES = {
    "buscar_pontos": buscar_pontos,
    "proximos_onibus": proximos_onibus,
    "onibus_da_linha": onibus_da_linha,
    "linhas_entre": linhas_entre,
    "previsao_do_onibus": previsao_do_onibus,
    "buscar_linhas": buscar_linhas,
}
