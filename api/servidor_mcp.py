"""Servidor MCP do Busão AÍ: as ferramentas do WhatsApp para qualquer IA usar.

As mesmas seis consultas do agente do passageiro (api/ferramentas.py), sem o
nosso modelo no meio: quem conecta usa a própria IA (Claude, ChatGPT, Cursor...)
e ela decide o que perguntar. Nada aqui grava ou muda dado; toda ferramenta é
só leitura.

Duas formas de conectar:

- Remota, pela URL https://busaoai.digitalnvm.com/mcp (Streamable HTTP), montada no app.
- Local, pelo terminal: `python -m api.servidor_mcp` fala MCP por stdio.
"""
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import mcp_types as tipos
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from . import config, ferramentas, fonte
from .servico import NaoEncontrado, SemDados

log = logging.getLogger("uvicorn.error")

CAMINHO = "/mcp"

INSTRUCOES = """Ônibus municipais do Rio de Janeiro: pontos, linhas, ônibus em circulação e previsão de chegada, \
a partir do GPS da SMTR (Prefeitura do Rio) e do GTFS planejado.

Como usar:
- Quando passa o ônibus num ponto: buscar_pontos (por nome ou lat/lon) para achar o stop_id, depois proximos_onibus.
- Como ir de A para B: buscar_pontos na origem e no destino, depois linhas_entre com 3 a 5 stop_ids de cada lado. \
Combine com proximos_onibus no ponto de embarque da melhor opção.
- Onde estão os ônibus de uma linha: onibus_da_linha.
- Quem já está no ônibus: previsao_do_onibus com o id_veiculo de proximos_onibus ou onibus_da_linha.
- Linhas de um bairro ou pelo número: buscar_linhas.

Todo horário, minuto e número de paradas vem das ferramentas; não estime de cabeça. Os horários são do fuso do Rio. \
O campo "dados" de cada resposta diz de onde veio o GPS: "ao vivo" (o GPS da SMTR agora, com cerca de 1 min de \
atraso) ou "replay" (um dia real reproduzido como se fosse agora, na demonstração). O campo "agora" diz o instante usado. Ainda não há rotas com baldeação."""

TITULOS = {
    "buscar_pontos": "Buscar pontos de ônibus",
    "proximos_onibus": "Próximos ônibus num ponto",
    "onibus_da_linha": "Ônibus de uma linha agora",
    "linhas_entre": "Linhas diretas entre dois lugares",
    "previsao_do_onibus": "Previsão de quem já está no ônibus",
    "buscar_linhas": "Buscar linhas",
}


def _ferramenta(definicao: dict) -> tipos.Tool:
    return tipos.Tool(
        name=definicao["name"],
        title=TITULOS.get(definicao["name"]),
        description=definicao["description"],
        input_schema=definicao["input_schema"],
        annotations=tipos.ToolAnnotations(
            title=TITULOS.get(definicao["name"]), read_only_hint=True, open_world_hint=False,
        ),
    )


FERRAMENTAS = [_ferramenta(d) for d in ferramentas.DEFINICOES]


def executar(nome: str, argumentos: dict | None) -> tipos.CallToolResult:
    """Roda uma ferramenta. Erro de uso volta como resultado com is_error, para a IA corrigir sozinha."""
    funcao = ferramentas.FUNCOES.get(nome)
    if funcao is None:
        return _erro(f"Ferramenta {nome!r} não existe. Use uma de: {', '.join(ferramentas.FUNCOES)}.")
    try:
        saida = funcao(**(argumentos or {}))
    except (NaoEncontrado, TypeError, ValueError) as erro:
        return _erro(f"Erro: {erro}")
    except SemDados as erro:
        return _erro(f"Serviço sem dados agora: {erro}")
    if isinstance(saida, dict):
        saida = {**saida, "dados": "ao vivo" if fonte.ao_vivo() else "replay"}
    return tipos.CallToolResult(
        content=[tipos.TextContent(text=json.dumps(saida, ensure_ascii=False))],
        structured_content=saida,
    )


def _erro(texto: str) -> tipos.CallToolResult:
    return tipos.CallToolResult(content=[tipos.TextContent(text=texto)], is_error=True)


async def _listar(_ctx, _params) -> tipos.ListToolsResult:
    return tipos.ListToolsResult(tools=FERRAMENTAS)


async def _chamar(_ctx, params: tipos.CallToolRequestParams) -> tipos.CallToolResult:
    # As consultas são síncronas (DuckDB, numpy): rodam numa thread para não travar o servidor.
    resultado = await anyio.to_thread.run_sync(executar, params.name, params.arguments)
    log.info("mcp: %s %s%s", params.name, json.dumps(params.arguments or {}, ensure_ascii=False)[:200],
             " (erro)" if resultado.is_error else "")
    return resultado


SITE = "https://busaoai.digitalnvm.com"
# A logo do painel do operador num quadrado com o azul da marca. É também o favicon do site:
# é dali que vários clientes (o Claude, por exemplo) tiram a imagem do conector.
ICONE = Path(__file__).resolve().parent / "painel" / "icone.png"

servidor = Server(
    "busao-ai",
    version=config.VERSAO,
    title="Busão AÍ",
    description="Monitor Inteligente da Mobilidade: pontos, linhas e previsão de chegada dos ônibus do Rio de Janeiro.",
    instructions=INSTRUCOES,
    website_url=SITE,
    icons=[tipos.Icon(src=f"{SITE}/icone.png", mime_type="image/png", sizes=["512x512"])],
    on_list_tools=_listar,
    on_call_tool=_chamar,
)

class _Http:
    """A rota /mcp do app. Sem sessão (cada pedido é independente) e com resposta JSON: funciona
    atrás do nginx e com mais de um processo.

    A biblioteca só deixa um gerente rodar uma vez, então cada subida do app cria o seu.
    A proteção contra DNS rebinding é para servidores locais; este é público e só de leitura,
    então aceita qualquer Host.
    """

    def __init__(self):
        self._asgi = None

    @asynccontextmanager
    async def rodando(self):
        gerente = StreamableHTTPSessionManager(
            app=servidor, json_response=True, stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        async with gerente.run():
            self._asgi = StreamableHTTPASGIApp(gerente)
            try:
                yield
            finally:
                self._asgi = None

    async def __call__(self, scope, receive, send):
        if self._asgi is None:
            raise RuntimeError("servidor MCP fora do ar: o app subiu sem o ciclo de vida")
        resposta = _fora_do_protocolo(Request(scope))
        if resposta is not None:
            await resposta(scope, receive, send)
            return
        await self._asgi(scope, receive, _com_cors(send))


# CORS aberto: o servidor é público e só de leitura, e clientes no navegador (o MCP Inspector,
# por exemplo) precisam disso para chamar /mcp.
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept, Authorization, Mcp-Session-Id, MCP-Protocol-Version, "
                                    "Last-Event-ID",
    "Access-Control-Expose-Headers": "Mcp-Session-Id, MCP-Protocol-Version",
    "Access-Control-Max-Age": "86400",
}


def _com_cors(send):
    async def enviar(mensagem):
        if mensagem["type"] == "http.response.start":
            cabecalhos = list(mensagem.get("headers", []))
            cabecalhos += [(k.lower().encode(), v.encode()) for k, v in CORS.items()]
            mensagem = {**mensagem, "headers": cabecalhos}
        await send(mensagem)
    return enviar


def _fora_do_protocolo(pedido: Request):
    """Responde aqui o que não é uma mensagem MCP, em vez do 405 da biblioteca.

    Sem sessão e no protocolo 2026-07-28 a biblioteca só aceita POST, e devolve 405 para
    OPTIONS, HEAD, DELETE e GET. O Claude recusou o conector por um desses 405 na verificação
    ("pediu login ... status 405"). Então:

    - OPTIONS (pré-voo de CORS) e HEAD: 204 e 200, vazios.
    - DELETE: não há sessão para encerrar; 204.
    - GET: só segue para a biblioteca quando é o fluxo de eventos do protocolo antigo
      (Accept com text/event-stream e sem versão moderna). O resto ganha um JSON que
      descreve o servidor, o que também serve para quem abre a URL no navegador.
    """
    metodo = pedido.method
    if metodo == "POST":
        return None
    if metodo == "OPTIONS":
        return Response(status_code=204, headers=CORS)
    if metodo == "HEAD":
        return Response(status_code=200, headers=CORS)
    if metodo == "DELETE":
        return Response(status_code=204, headers=CORS)
    if metodo == "GET":
        versao = pedido.headers.get("mcp-protocol-version")
        quer_eventos = "text/event-stream" in pedido.headers.get("accept", "")
        if quer_eventos and (versao is None or versao in HANDSHAKE_PROTOCOL_VERSIONS):
            return None
        return JSONResponse({
            "nome": "busao-ai", "versao": config.VERSAO, "transporte": "streamable-http",
            "autenticacao": "nenhuma",
            "como_usar": f"Adicione esta URL como servidor MCP na sua IA. As mensagens MCP vão por POST em {CAMINHO}.",
            "ferramentas": [f.name for f in FERRAMENTAS],
        }, headers=CORS)
    return None


http = _Http()
rota = Route(CAMINHO, endpoint=http)


def _icone(_pedido):
    return FileResponse(ICONE, media_type="image/png", headers={"Cache-Control": "public, max-age=86400", **CORS})


rotas_do_icone = [Route("/icone.png", _icone), Route("/favicon.ico", _icone)]


async def _stdio():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (leitura, escrita):
        await servidor.run(leitura, escrita, servidor.create_initialization_options())


if __name__ == "__main__":
    anyio.run(_stdio)
