"""Serviço do BUSÃO: Monitor Inteligente da Mobilidade.

Rotas de previsão de chegada. Toda rota que depende do tempo recebe `em`, o
instante da previsão em UTC, e só enxerga o GPS que existia antes dele.
"""
import csv
import io
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from nucleo.pedidos import COLUNAS_ENTREGA
from nucleo.tempo import epoch, iso

from . import config
from .servico import NaoEncontrado, SemDados, Servico, obter_servico

LOTE_MAX_BYTES = 8 * 1024 * 1024

app = FastAPI(
    title="BUSÃO · Monitor Inteligente da Mobilidade",
    version=config.VERSAO,
    description=(
        "Previsão de chegada de ônibus do Rio a partir do GPS da SMTR e do GTFS planejado. "
        "Toda consulta recebe `em`, o instante da previsão em UTC. Só entra na conta o GPS "
        "medido antes de `em` e recebido em um minuto anterior a `em`."
    ),
)


@app.exception_handler(NaoEncontrado)
def _nao_encontrado(_, erro: NaoEncontrado):
    return JSONResponse(status_code=404, content={"detail": str(erro)})


@app.exception_handler(SemDados)
def _sem_dados(_, erro: SemDados):
    return JSONResponse(status_code=503, content={"detail": f"serviço sem dados para prever: {erro}"})


def instante(em: Optional[str] = Query(
    None, description="Instante da previsão, ISO 8601 em UTC, como 2026-01-03T14:10:00Z. "
                      "Sem ele, vale o relógio simulado do serviço.")) -> float:
    if em is None:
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
        "fonte": config.FONTE,
        "relogio_simulado_utc": _iso(config.RELOGIO_INICIAL),
        "tabelas": tabelas,
        "pronto_para_prever": pronto,
        "janelas_de_dados": obter_servico().janelas() if pronto else [],
    }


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
            em: float = Depends(instante), servico: Servico = Depends(obter_servico)):
    """Detector por regras. Cada evento é um candidato, com evidência e grau de confiança."""
    if tipo is not None and tipo not in TIPOS_DE_EVENTO:
        raise HTTPException(422, f"`tipo` inválido: {tipo!r}. Use um de: {', '.join(TIPOS_DE_EVENTO)}")
    return servico.eventos(em, servico_linha, janela_min * 60.0, tipo, confianca_min)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def inicio():
    relogio = _iso(config.RELOGIO_INICIAL) or "não configurado"
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BUSÃO · Monitor da Mobilidade</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 42rem; margin: 3rem auto; padding: 0 1rem; line-height: 1.5; }}
  code {{ background: #f1f1f1; padding: .1rem .3rem; border-radius: .25rem; }}
</style>
</head>
<body>
<h1>BUSÃO</h1>
<p>Monitor Inteligente da Mobilidade, trilha Prefeitura do Rio do Builders Day.</p>
<p>Relógio simulado do replay: <code>{relogio}</code></p>
<ul>
  <li><a href="/v1/saude">Estado do serviço e janelas de dados</a> (<code>/v1/saude</code>)</li>
  <li><a href="/docs">Documentação e teste das rotas</a> (<code>/docs</code>)</li>
</ul>
</body>
</html>"""
