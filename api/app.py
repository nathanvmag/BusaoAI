"""Serviço do Busão AÍ: Monitor Inteligente da Mobilidade.

Rotas de previsão de chegada. Toda rota que depende do tempo recebe `em`, o
instante da previsão em UTC, e só enxerga o GPS que existia antes dele.
"""
import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import hmac
import time

import anthropic
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from nucleo.pedidos import COLUNAS_ENTREGA
from nucleo.tempo import epoch, iso

from agente.ferramentas import Ferramentas
from agente.registro import COLUNAS_CSV as COLUNAS_DECISOES
from agente.registro import DECISOES, JaDecidido
from agente.triagem import TriagemFalhou, triar

from . import aovivo, config, feed_gtfs_rt, fonte, minhas_linhas, servidor_mcp, whatsapp
from .avisos import obter_avisos
from .servico import (NaoEncontrado, SemDados, Servico, evento_como_dicionario, obter_cliente_do_modelo,
                      obter_registro, obter_servico)

LOTE_MAX_BYTES = 8 * 1024 * 1024


@asynccontextmanager
async def _ciclo_de_vida(_app):
    # O coletor do GPS ao vivo roda sempre, para a chave ter histórico quando for ligada.
    aovivo.iniciar()
    # O servidor MCP em /mcp precisa do gerente rodando enquanto o app estiver no ar.
    try:
        async with servidor_mcp.http.rodando():
            yield
    finally:
        aovivo.parar()


app = FastAPI(
    lifespan=_ciclo_de_vida,
    title="Busão AÍ · Monitor Inteligente da Mobilidade",
    version=config.VERSAO,
    description=(
        "Previsão de chegada de ônibus do Rio a partir do GPS da SMTR e do GTFS planejado. "
        "Toda consulta recebe `em`, o instante da previsão em UTC. Só entra na conta o GPS "
        "medido antes de `em` e recebido em um minuto anterior a `em`."
    ),
)
app.include_router(whatsapp.router)
app.include_router(minhas_linhas.router)
app.router.routes.append(servidor_mcp.rota)
app.router.routes.extend(servidor_mcp.rotas_do_icone)


@app.exception_handler(NaoEncontrado)
def _nao_encontrado(_, erro: NaoEncontrado):
    return JSONResponse(status_code=404, content={"detail": str(erro)})


@app.exception_handler(SemDados)
def _sem_dados(_, erro: SemDados):
    return JSONResponse(status_code=503, content={"detail": f"serviço sem dados para prever: {erro}"})


def instante(em: Optional[str] = Query(
    None, description="Instante da previsão, ISO 8601 em UTC, como 2026-01-03T14:10:00Z. "
                      "Sem ele, vale o relógio do serviço: o simulado no replay, o de verdade ao vivo.")) -> float:
    if em is None:
        if fonte.ao_vivo():
            return time.time()
        if config.RELOGIO_INICIAL is None:
            raise HTTPException(422, "informe `em`: o serviço não tem relógio simulado configurado")
        return config.RELOGIO_INICIAL.timestamp()
    try:
        return epoch(em)
    except ValueError:
        raise HTTPException(422, f"`em` inválido: {em!r}. Use ISO 8601 em UTC, como 2026-01-03T14:10:00Z")


def _iso(i):
    return i.strftime("%Y-%m-%dT%H:%M:%SZ") if i else None


def _estado_tabelas():
    estado = {}
    for nome, caminho in config.TABELAS.items():
        existe = caminho.is_file()
        estado[nome] = {"existe": existe, "bytes": caminho.stat().st_size if existe else 0}
    return estado


@app.get("/v1/saude", summary="Estado do serviço e dos dados carregados", tags=["serviço"])
def saude():
    tabelas = _estado_tabelas()
    pronto = all(t["existe"] for t in tabelas.values())
    return {
        "status": "ok",
        "versao": config.VERSAO,
        "commit": config.COMMIT,
        "agora_utc": _iso(datetime.now(timezone.utc)),
        "fonte": fonte.atual(),
        "relogio_simulado_utc": None if fonte.ao_vivo() else _iso(config.RELOGIO_INICIAL),
        "aovivo": _saude_aovivo(),
        "tabelas": tabelas,
        "pronto_para_prever": pronto,
        "janelas_de_dados": obter_servico().janelas() if pronto else [],
        "agente": {"modelo": config.MODELO_TRIAGEM, "chave_configurada": config.tem_chave_do_modelo(),
                   "triagens_por_hora": config.TRIAGENS_POR_HORA, "decisao_exige_token": bool(config.OPERADOR_TOKEN)},
    }


def _saude_aovivo():
    if not aovivo.ligado():
        return {"situacao": "desligado", "aviso": "O coletor do GPS ao vivo está desligado (COLETOR_AOVIVO=0)."}
    try:
        return aovivo.obter_coletor().saude()
    except Exception as erro:          # sem tabelas, por exemplo
        return {"situacao": "sem_dados", "aviso": f"O coletor do GPS ao vivo não subiu: {erro}"}


def _estado_da_fonte():
    return {**fonte.estado(), "aovivo": _saude_aovivo()}


@app.get("/v1/fonte", summary="Replay ou ao vivo: a chave da fonte dos dados e a saúde do feed", tags=["serviço"])
def ver_fonte():
    return _estado_da_fonte()


class TrocaDeFonte(BaseModel):
    fonte: str = Field(..., description="replay ou aovivo", examples=["aovivo"])
    operador: str = Field(..., min_length=1, description="Quem trocou", examples=["Ana (time)"])
    forcar: bool = Field(False, description="Liga o ao vivo mesmo sem GPS recente no feed")


@app.post("/v1/fonte", summary="Troca a fonte dos dados do serviço inteiro (painel, WhatsApp, MCP e API)",
          tags=["serviço"])
def trocar_fonte(corpo: TrocaDeFonte, x_operador_token: Optional[str] = Header(None)):
    """No replay, tudo funciona como sempre. Ao vivo, o GPS vem do GTFS-Realtime da Prefeitura e o relógio é o real.

    Pedidos com `em` de mais de 2 horas atrás continuam respondidos pelo replay, com a chave em qualquer posição.
    """
    if config.OPERADOR_TOKEN and not hmac.compare_digest(x_operador_token or "", config.OPERADOR_TOKEN):
        raise HTTPException(401, "informe o cabeçalho X-Operador-Token")
    if corpo.fonte not in fonte.FONTES:
        raise HTTPException(422, f"`fonte` inválida: {corpo.fonte!r}. Use uma de: {', '.join(fonte.FONTES)}")
    if corpo.fonte == fonte.AO_VIVO and not corpo.forcar:
        saude_aovivo = _saude_aovivo()
        if saude_aovivo["situacao"] in ("sem_dados", "parado", "desligado"):
            raise HTTPException(409, f"o ao vivo não foi ligado: {saude_aovivo['aviso']}")
    fonte.definir(corpo.fonte, corpo.operador.strip()[:80])
    return _estado_da_fonte()


@app.get("/v1/linhas", summary="Linhas e seus traçados", tags=["roteiro"])
def linhas(servico: Servico = Depends(obter_servico)):
    return {"linhas": servico.linhas()}


@app.get("/v1/tracados/{shape_id}/pontos", summary="Pontos de um traçado, em ordem", tags=["roteiro"])
def pontos_do_tracado(shape_id: str, servico: Servico = Depends(obter_servico)):
    return servico.tracado(shape_id)


@app.get("/v1/veiculos", summary="Onde está cada ônibus de uma linha", tags=["frota"])
def veiculos(servico_linha: str = Query(..., alias="servico", description="Linha, como 371 ou 006"),
             em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.veiculos(em, servico_linha)


class PedidoDePrevisao(BaseModel):
    feita_em: str = Field(..., description="Instante da previsão, ISO 8601 em UTC", examples=["2026-01-03T14:10:00Z"])
    id_veiculo: str = Field(..., examples=["SA-00001"])
    stop_ids: List[str] = Field(..., min_length=1, max_length=80,
                                description="Pontos em ordem de trajeto, como no arquivo de pedidos",
                                examples=[["3065O00003C0", "3065O00004C0"]])


@app.post("/v1/previsoes", summary="Quando um veículo chega a cada ponto de uma lista", tags=["previsão"])
def prever(pedido: PedidoDePrevisao, servico: Servico = Depends(obter_servico)):
    """A pergunta do desafio. É a mesma conta que gerou os CSVs de entrega."""
    try:
        em = epoch(pedido.feita_em)
    except ValueError:
        raise HTTPException(422, f"`feita_em` inválido: {pedido.feita_em!r}")
    return servico.prever(em, pedido.id_veiculo, pedido.stop_ids)


@app.post("/v1/previsoes/lote", summary="Responde um CSV de pedidos no formato de entrega",
          tags=["previsão"], response_class=PlainTextResponse)
async def prever_lote(requisicao: Request, servico: Servico = Depends(obter_servico)):
    """Envie no corpo o `pedidos-de-previsao.csv`. Volta o CSV de entrega, com `chegada_prevista` preenchida."""
    corpo = await requisicao.body()
    if len(corpo) > LOTE_MAX_BYTES:
        raise HTTPException(413, f"arquivo acima de {LOTE_MAX_BYTES // (1024 * 1024)} MB")
    leitor = csv.DictReader(io.StringIO(corpo.decode("utf-8-sig")))
    obrigatorias = {"feita_em", "id_veiculo", "stop_id"}
    if not leitor.fieldnames or not obrigatorias <= set(leitor.fieldnames):
        raise HTTPException(422, "o CSV precisa das colunas feita_em, id_veiculo e stop_id")
    pedidos = list(leitor)
    if not pedidos:
        raise HTTPException(422, "o CSV não tem nenhum pedido")
    try:
        linhas_saida = servico.lote(pedidos)
    except ValueError as erro:
        raise HTTPException(422, f"pedido com horário inválido: {erro}")
    saida = io.StringIO()
    escritor = csv.writer(saida, lineterminator="\r\n")
    escritor.writerow(COLUNAS_ENTREGA)
    escritor.writerows(linhas_saida)
    return PlainTextResponse(saida.getvalue(), media_type="text/csv; charset=utf-8")


@app.get("/v1/veiculos/{id_veiculo}/previsoes", summary="Próximos pontos de um veículo", tags=["previsão"])
def previsoes_do_veiculo(id_veiculo: str, quantos: int = Query(15, ge=1, le=40),
                         em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.prever_veiculo(em, id_veiculo, quantos)


@app.get("/v1/pontos/{stop_id}/previsoes", summary="Próximos ônibus a chegar num ponto", tags=["previsão"])
def previsoes_do_ponto(stop_id: str, servico_linha: Optional[str] = Query(None, alias="servico"),
                       limite: int = Query(5, ge=1, le=20),
                       em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.prever_ponto(em, stop_id, servico_linha, limite)


TIPOS_DE_EVENTO = ("comboio", "buraco", "desvio", "atraso")


@app.get("/v1/pontos/{stop_id}/passagens", summary="Quem passou num ponto e com que intervalo", tags=["operação"])
def passagens_no_ponto(stop_id: str, servico_linha: str = Query(..., alias="servico"),
                       janela_min: int = Query(60, ge=5, le=180),
                       em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.passagens_no_ponto(em, stop_id, servico_linha, janela_min * 60.0)


@app.get("/v1/linhas/{servico_linha}/intervalos", summary="Intervalos, comboios e buracos de uma linha", tags=["operação"])
def intervalos(servico_linha: str, janela_min: int = Query(60, ge=5, le=180),
               em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.intervalos(em, servico_linha, janela_min * 60.0)


@app.get("/v1/eventos", summary="Eventos candidatos de uma linha", tags=["operação"])
def eventos(servico_linha: str = Query(..., alias="servico"),
            tipo: Optional[str] = Query(None, description="comboio, buraco, desvio ou atraso"),
            confianca_min: float = Query(0.0, ge=0.0, le=1.0),
            janela_min: int = Query(60, ge=5, le=180),
            recentes_min: Optional[int] = Query(None, ge=1, le=180,
                                                description="Só o que foi detectado nos últimos minutos"),
            em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    """Detector por regras. Cada evento é um candidato, com evidência e grau de confiança."""
    if tipo is not None and tipo not in TIPOS_DE_EVENTO:
        raise HTTPException(422, f"`tipo` inválido: {tipo!r}. Use um de: {', '.join(TIPOS_DE_EVENTO)}")
    return servico.eventos(em, servico_linha, janela_min * 60.0, tipo, confianca_min,
                           None if recentes_min is None else recentes_min * 60.0)


@app.get("/v1/metricas", summary="Retrato da frota num instante", tags=["operação"])
def metricas(em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    return servico.metricas(em)


class PedidoDeTriagem(BaseModel):
    servico: str = Field(..., description="Linha do evento", examples=["371"])
    id_evento: str = Field(..., description="Identificador devolvido por /v1/eventos", examples=["ev-0123456789"])
    em: Optional[str] = Field(None, description="Instante da triagem, ISO 8601 em UTC. Sem ele, vale o relógio simulado.")
    refazer: bool = Field(False, description="Roda o agente de novo, se o evento ainda não foi decidido")


@app.post("/v1/triagens", summary="Roda o agente de triagem num evento", tags=["triagem"])
def triar_evento(pedido: PedidoDeTriagem, servico: Servico = Depends(obter_servico),
                 registro=Depends(obter_registro), cliente=Depends(obter_cliente_do_modelo)):
    """O agente investiga o evento com as ferramentas, confere a conclusão e recomenda avisar ou não.

    A recomendação fica na fila do operador. Nenhum aviso sai sem a decisão de uma pessoa.
    """
    em = instante(pedido.em)
    evento = next((e for e in servico.detectar_eventos(em, pedido.servico) if e.id_evento == pedido.id_evento), None)
    if evento is None:
        raise HTTPException(404, f"evento {pedido.id_evento!r} não existe na linha {pedido.servico!r} em {iso(em)}")
    existente = registro.triagem(pedido.id_evento)
    if existente is not None and (not pedido.refazer or existente["decisao"] is not None):
        return {**existente, "reaproveitada": True}
    if cliente is None:
        raise HTTPException(503, "agente indisponível: a chave ANTHROPIC_API_KEY não está configurada no serviço")
    if registro.triagens_na_ultima_hora() >= config.TRIAGENS_POR_HORA:
        raise HTTPException(429, f"teto de {config.TRIAGENS_POR_HORA} triagens por hora atingido")
    dados = evento_como_dicionario(evento)
    ferramentas = Ferramentas(servico, pedido.servico, em, registro)
    try:
        triagem = triar(dados, iso(em), ferramentas, cliente, config.MODELO_TRIAGEM, config.TRIAGEM_FALLBACK)
    except TriagemFalhou as erro:
        raise HTTPException(502, f"o agente não chegou a uma recomendação: {erro}")
    except anthropic.AuthenticationError:
        raise HTTPException(503, "agente indisponível: a chave da API do modelo foi recusada")
    except anthropic.RateLimitError:
        raise HTTPException(429, "a API do modelo está limitando as chamadas; tente de novo em instantes")
    except anthropic.APIStatusError as erro:
        raise HTTPException(502, f"a API do modelo respondeu com erro {erro.status_code}")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "não foi possível falar com a API do modelo")
    registro.gravar_triagem(dados, em, triagem, fonte="aovivo" if servico.gps(em) is servico.aovivo else "replay")
    return {**registro.triagem(pedido.id_evento), "reaproveitada": False}


@app.get("/v1/triagens", summary="Fila do operador: triagens feitas pelo agente", tags=["triagem"])
def listar_triagens(pendentes: bool = Query(False, description="Só as que ainda esperam decisão"),
                    servico_linha: Optional[str] = Query(None, alias="servico"), registro=Depends(obter_registro)):
    return {"triagens": registro.triagens(pendentes=pendentes, servico=servico_linha)}


@app.get("/v1/triagens/{id_evento}", summary="Uma triagem, com o rastro das consultas do agente", tags=["triagem"])
def ver_triagem(id_evento: str, registro=Depends(obter_registro)):
    triagem = registro.triagem(id_evento)
    if triagem is None:
        raise HTTPException(404, f"o evento {id_evento!r} ainda não foi triado")
    return triagem


class Decisao(BaseModel):
    decisao: str = Field(..., description="aceitou, rejeitou ou ajustou", examples=["aceitou"])
    operador: str = Field(..., min_length=1, description="Quem decidiu", examples=["Ana (time)"])
    texto_final: Optional[str] = Field(None, description="Obrigatório ao ajustar; opcional ao rejeitar")


@app.post("/v1/triagens/{id_evento}/decisao", summary="O operador aceita, rejeita ou ajusta a recomendação", tags=["triagem"])
def decidir(id_evento: str, corpo: Decisao, tarefas: BackgroundTasks, registro=Depends(obter_registro),
            avisos=Depends(obter_avisos), x_operador_token: Optional[str] = Header(None)):
    """Grava a decisão. Se ela libera um texto para o público, o aviso vai a quem acompanha a linha."""
    if config.OPERADOR_TOKEN and not hmac.compare_digest(x_operador_token or "", config.OPERADOR_TOKEN):
        raise HTTPException(401, "informe o cabeçalho X-Operador-Token")
    if corpo.decisao not in DECISOES:
        raise HTTPException(422, f"`decisao` inválida: {corpo.decisao!r}. Use uma de: {', '.join(DECISOES)}")
    try:
        triagem = registro.decidir(id_evento, corpo.decisao, corpo.operador, corpo.texto_final)
    except KeyError:
        raise HTTPException(404, f"o evento {id_evento!r} ainda não foi triado")
    except JaDecidido as erro:
        raise HTTPException(409, str(erro))
    except ValueError as erro:
        raise HTTPException(422, str(erro))
    aviso = avisos.publicar(triagem)
    for destinatario in (aviso or {}).get("destinatarios", []):
        tarefas.add_task(avisos.entregar, aviso, destinatario)
    pessoas = len({d["usuario"] for d in (aviso or {}).get("destinatarios", [])})
    return {**triagem, "aviso": None if aviso is None else {"texto": aviso["texto"], "pessoas": pessoas}}


@app.get("/v1/avisos", summary="Avisos aprovados que chegaram a uma pessoa", tags=["passageiro"])
def avisos_da_pessoa(usuario: str = Query(..., description="wa:<telefone> ou web:<sessão>", examples=["web:abc123"]),
                     avisos=Depends(obter_avisos)):
    """O que a caixa de avisos da tela do passageiro mostra: o mais recente primeiro."""
    if not usuario.startswith("web:"):
        raise HTTPException(404, "só as conversas da web podem ser consultadas por aqui")
    return {"avisos": [{"id_evento": a["id_evento"], "servico": a["servico"], "texto": a["texto"],
                        "publicado_em": iso(a["publicado_real"])} for a in avisos.avisos_de(usuario)]}


@app.get("/v1/avisos/{id_evento}/entregas", summary="Para quem um aviso foi e como terminou", tags=["triagem"])
def entregas_do_aviso(id_evento: str, avisos=Depends(obter_avisos)):
    """O telefone de quem assinou pelo WhatsApp sai mascarado: o deploy é público."""
    def mascarar(usuario):
        canal, _, quem = usuario.partition(":")
        return f"{canal}:{whatsapp._mascara(quem)}" if canal == "wa" else usuario
    return {"entregas": [{"usuario": mascarar(e["usuario"]), "canal": e["canal"], "situacao": e["situacao"],
                          "atualizado_em": iso(e["atualizado_real"])} for e in avisos.entregas(id_evento)]}


@app.get("/v1/decisoes/resumo", summary="Concordância entre o agente e o operador", tags=["triagem"])
def resumo_das_decisoes(registro=Depends(obter_registro)):
    return registro.resumo()


@app.get("/v1/decisoes.csv", summary="Decisões no formato de entrega do desafio", tags=["triagem"],
         response_class=PlainTextResponse)
def decisoes_csv(registro=Depends(obter_registro)):
    saida = io.StringIO()
    escritor = csv.writer(saida, lineterminator="\r\n")
    escritor.writerow(COLUNAS_DECISOES)
    escritor.writerows(registro.linhas_csv())
    return PlainTextResponse(saida.getvalue(), media_type="text/csv; charset=utf-8")


FORMATO_DO_FEED = Query("pb", pattern="^(pb|json)$",
                        description="pb: Protocol Buffers, o formato do GTFS-realtime. json: o mesmo conteúdo, para ler")


def _resposta_do_feed(feed, formato: str):
    if formato == "json":
        from google.protobuf.json_format import MessageToDict
        return JSONResponse(MessageToDict(feed, preserving_proto_field_name=True))
    return Response(feed.SerializeToString(), media_type="application/x-protobuf")


@app.get("/gtfs-rt/vehicle-positions", summary="Feed GTFS-realtime: posição de cada ônibus", tags=["gtfs-realtime"],
         response_class=Response)
def feed_posicoes(formato: str = FORMATO_DO_FEED, em: float = Depends(instante),
                  servico: Servico = Depends(obter_servico)):
    """Último GPS de cada ônibus ativo, com linha (route_id), sentido (direction_id) e próximo ponto."""
    return _resposta_do_feed(feed_gtfs_rt.em_cache("posicoes", servico, feed_gtfs_rt.no_passo(em)), formato)


@app.get("/gtfs-rt/trip-updates", summary="Feed GTFS-realtime: chegada prevista nos próximos pontos",
         tags=["gtfs-realtime"], response_class=Response)
def feed_chegadas(formato: str = FORMATO_DO_FEED, em: float = Depends(instante),
                  servico: Servico = Depends(obter_servico)):
    """A previsão de chegada de cada ônibus localizado num traçado, nos próximos 15 pontos.

    É a mesma previsão da rota `/v1/previsoes` e dos CSVs de entrega.
    """
    return _resposta_do_feed(feed_gtfs_rt.em_cache("chegadas", servico, feed_gtfs_rt.no_passo(em)), formato)


@app.get("/gtfs-rt/alerts", summary="Feed GTFS-realtime: avisos aprovados pelo operador", tags=["gtfs-realtime"],
         response_class=Response)
def feed_alertas(formato: str = FORMATO_DO_FEED, em: float = Depends(instante),
                 servico: Servico = Depends(obter_servico), registro=Depends(obter_registro),
                 avisos=Depends(obter_avisos)):
    """Só entra o que uma pessoa aprovou. O aviso vale por uma hora a partir da decisão do operador.

    Sem cache e sem passo de 30 s: o aviso aparece assim que o operador decide.
    """
    feed = feed_gtfs_rt.alertas(avisos, registro, servico.roteiro, em)
    return _resposta_do_feed(feed, formato)


PAINEL_DO_OPERADOR = Path(__file__).resolve().parent / "painel" / "operador.html"


@app.get("/operador", response_class=HTMLResponse, include_in_schema=False)
def painel_do_operador():
    """Painel do operador: métricas, eventos por linha e a fila de triagem."""
    return HTMLResponse(PAINEL_DO_OPERADOR.read_text(encoding="utf-8"))


PAGINA_INICIAL = Path(__file__).resolve().parent / "painel" / "inicio.html"


# A logo (/logo.png) é servida pelo router de minhas_linhas.
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def inicio():
    """Landing page: o que é o Busão AÍ, os números e a entrada para cada parte do serviço."""
    return HTMLResponse(PAGINA_INICIAL.read_text(encoding="utf-8"))
