"""Serviço do BUSÃO: Monitor Inteligente da Mobilidade.

Por enquanto expõe só a rota de saúde. As rotas de dados entram conforme
second-brain/api-e-dados.md.
"""
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from . import config

app = FastAPI(
    title="BUSÃO · Monitor Inteligente da Mobilidade",
    version=config.VERSAO,
    description="Previsão de chegada de ônibus, detecção de eventos e triagem de alertas.",
)


def _iso(instante):
    return instante.strftime("%Y-%m-%dT%H:%M:%SZ") if instante else None


def _estado_tabelas():
    """Diz, para cada tabela esperada, se o arquivo existe e quanto pesa."""
    estado = {}
    for nome, caminho in config.TABELAS.items():
        existe = caminho.is_file()
        estado[nome] = {"existe": existe, "bytes": caminho.stat().st_size if existe else 0}
    return estado


@app.get("/v1/saude", summary="Estado do serviço e dos dados carregados")
def saude():
    tabelas = _estado_tabelas()
    return {
        "status": "ok",
        "versao": config.VERSAO,
        "commit": config.COMMIT,
        "agora_utc": _iso(datetime.now(timezone.utc)),
        "fonte": config.FONTE,
        "relogio_simulado_utc": _iso(config.RELOGIO_INICIAL),
        "tabelas": tabelas,
        "pronto_para_prever": all(t["existe"] for t in tabelas.values()),
    }


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def inicio():
    return """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BUSÃO · Monitor da Mobilidade</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem; line-height: 1.5; }
  code { background: #f1f1f1; padding: .1rem .3rem; border-radius: .25rem; }
</style>
</head>
<body>
<h1>BUSÃO</h1>
<p>Monitor Inteligente da Mobilidade, trilha Prefeitura do Rio do Builders Day.</p>
<p>O serviço está no ar. As rotas de previsão ainda não foram publicadas.</p>
<ul>
  <li><a href="/v1/saude">Estado do serviço</a> (<code>/v1/saude</code>)</li>
  <li><a href="/docs">Documentação das rotas</a> (<code>/docs</code>)</li>
</ul>
</body>
</html>"""
