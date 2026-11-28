"""Webhook do WhatsApp (Cloud API da Meta).

A Meta chama esta rota de duas formas:

- GET, uma vez, quando a URL é cadastrada no painel do app. Ela manda
  hub.mode=subscribe, hub.verify_token e hub.challenge; respondemos o
  challenge em texto puro se o token bater com WHATSAPP_VERIFY_TOKEN.
- POST, a cada evento (mensagem recebida, status de entrega). O corpo vem
  assinado com o App Secret no cabeçalho X-Hub-Signature-256.

Por enquanto o robô só confirma o recebimento ("eco"), para provar o circuito
de ponta a ponta. A conversa de verdade entra depois.

Variáveis de ambiente (lidas a cada chamada, então os testes podem trocá-las):

| Variável                   | Para quê                                              |
| -------------------------- | ----------------------------------------------------- |
| WHATSAPP_VERIFY_TOKEN      | Texto nosso, o mesmo digitado no painel da Meta       |
| META_APP_SECRET            | Confere a assinatura dos POSTs. Sem ele, não confere  |
| WHATSAPP_TOKEN             | Token de acesso para responder. Sem ele, não responde |
| WHATSAPP_PHONE_NUMBER_ID   | Número que envia as respostas                         |
| WHATSAPP_GRAPH_VERSION     | Versão da Graph API (padrão v25.0)                    |
"""
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.error
import urllib.request
import uuid

from collections import OrderedDict, deque
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from . import agente_passageiro, fonte, voz

# Logger do uvicorn: assim as linhas aparecem no terminal sem configurar nada.
log = logging.getLogger("uvicorn.error")

router = APIRouter(tags=["WhatsApp"])

ROTA = "/webhooks/whatsapp"

# A Meta reenvia o mesmo evento quando demora a receber o 200: guardamos os ids já vistos.
_vistas: "OrderedDict[str, None]" = OrderedDict()
_MAX_VISTAS = 2000


def ja_vista(msg_id: str) -> bool:
    if not msg_id:
        return False
    if msg_id in _vistas:
        return True
    _vistas[msg_id] = None
    while len(_vistas) > _MAX_VISTAS:
        _vistas.popitem(last=False)
    return False


def responder_e_enviar(para: str, texto: str) -> None:
    """Com o agente ligado, ele responde; sem ele, o eco prova que o circuito funciona."""
    if not agente_passageiro.disponivel():
        enviar_texto(para, f"🚌 Busão AÍ recebeu: {texto[:500]}")
        return
    resposta = agente_passageiro.responder(f"wa:{para}", texto)
    if resposta.audio:
        enviar_audio(para, resposta.audio)
    if resposta.pedir_localizacao:
        enviar_pedido_localizacao(para, resposta.texto)
    else:
        enviar_texto(para, resposta.texto)
    for pino in resposta.pinos or []:
        enviar_pino(para, pino)


def _env(nome: str, padrao: str = "") -> str:
    return os.environ.get(nome, padrao).strip()


def _mascara(numero: str) -> str:
    """Mostra só o fim do telefone no log."""
    return f"…{numero[-4:]}" if numero else "?"


def assinatura_valida(corpo: bytes, cabecalho: str, segredo: str) -> bool:
    if not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cabecalho.removeprefix("sha256="), esperado)


def mensagens_recebidas(evento: dict) -> list[dict]:
    """Tira do evento da Meta só as mensagens que chegaram (ignora status de entrega)."""
    saida = []
    for entrada in evento.get("entry", []):
        for mudanca in entrada.get("changes", []):
            if mudanca.get("field") != "messages":
                continue
            valor = mudanca.get("value", {})
            nomes = {c.get("wa_id"): c.get("profile", {}).get("name") for c in valor.get("contacts", [])}
            for msg in valor.get("messages", []):
                tipo = msg.get("type")
                if tipo == "text":
                    texto = msg.get("text", {}).get("body", "")
                elif tipo == "location":
                    loc = msg.get("location", {})
                    texto = f"[localização {loc.get('latitude')},{loc.get('longitude')}]"
                elif tipo == "audio":
                    texto = "[áudio]"
                elif tipo == "interactive":
                    inter = msg.get("interactive", {})
                    escolha = inter.get("button_reply") or inter.get("list_reply") or {}
                    texto = escolha.get("title", "[interativo]")
                else:
                    texto = f"[{tipo}]"
                saida.append({
                    "id": msg.get("id"),
                    "de": msg.get("from", ""),
                    "nome": nomes.get(msg.get("from")),
                    "tipo": tipo,
                    "texto": texto,
                    "phone_number_id": valor.get("metadata", {}).get("phone_number_id"),
                    "midia_id": msg.get("audio", {}).get("id") if tipo == "audio" else None,
                })
    return saida


def enviar_texto(para: str, texto: str) -> bool:
    return _enviar(para, {"type": "text", "text": {"body": texto}})


LIMITE_CORPO_INTERATIVO = 1024


def enviar_pedido_localizacao(para: str, texto: str) -> bool:
    """Manda o texto com o botão 'Enviar localização'. Se a Meta recusar, manda só o texto."""
    if len(texto) > LIMITE_CORPO_INTERATIVO:
        enviar_texto(para, texto)
        texto = "Toque no botão para mandar onde você está:"
    pedido = {
        "type": "interactive",
        "interactive": {"type": "location_request_message", "body": {"text": texto},
                        "action": {"name": "send_location"}},
    }
    return _enviar(para, pedido) or enviar_texto(para, texto)


LIMITE_MIDIA = 16 * 1024 * 1024    # áudio do WhatsApp vai até 16 MB


def _graph(caminho: str) -> str:
    return f"https://graph.facebook.com/{_env('WHATSAPP_GRAPH_VERSION', 'v25.0')}/{caminho}"


def baixar_midia(midia_id: str) -> bytes:
    """A Meta dá primeiro uma URL temporária da mídia; o download também exige o token."""
    cabecalho = {"Authorization": f"Bearer {_env('WHATSAPP_TOKEN')}"}
    with urllib.request.urlopen(urllib.request.Request(_graph(midia_id), headers=cabecalho), timeout=10) as r:
        url = json.load(r)["url"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=cabecalho), timeout=30) as r:
        return r.read(LIMITE_MIDIA + 1)[:LIMITE_MIDIA]


def responder_audio(para: str, midia_id: str) -> None:
    """Áudio que chega: baixa, transcreve e segue como se a pessoa tivesse escrito."""
    if not agente_passageiro.disponivel():
        enviar_texto(para, "🚌 Busão AÍ recebeu seu áudio.")
        return
    try:
        texto = voz.transcrever(baixar_midia(midia_id))
    except (voz.ErroDeVoz, urllib.error.URLError, KeyError, ValueError) as erro:
        log.warning("Áudio de %s não foi transcrito: %s", _mascara(para), erro)
        texto = ""
    if not texto:
        enviar_texto(para, "Não consegui entender o áudio 😕 Pode mandar de novo ou escrever?")
        return
    log.info("Áudio de %s transcrito: %s", _mascara(para), texto[:200])
    responder_e_enviar(para, f"[áudio] {texto}")


def _subir_midia(conteudo: bytes, tipo: str, nome: str) -> str | None:
    """Sobe um arquivo para a Meta e devolve o id da mídia."""
    fronteira = uuid.uuid4().hex
    partes = []
    for campo, valor in (("messaging_product", "whatsapp"), ("type", tipo)):
        partes.append(f'--{fronteira}\r\nContent-Disposition: form-data; name="{campo}"\r\n\r\n{valor}\r\n'.encode())
    partes.append(f'--{fronteira}\r\nContent-Disposition: form-data; name="file"; filename="{nome}"\r\n'
                  f'Content-Type: {tipo}\r\n\r\n'.encode() + conteudo + b"\r\n")
    partes.append(f"--{fronteira}--\r\n".encode())
    pedido = urllib.request.Request(
        _graph(f"{_env('WHATSAPP_PHONE_NUMBER_ID')}/media"), data=b"".join(partes), method="POST",
        headers={"Authorization": f"Bearer {_env('WHATSAPP_TOKEN')}",
                 "Content-Type": f"multipart/form-data; boundary={fronteira}"})
    try:
        with urllib.request.urlopen(pedido, timeout=30) as r:
            return json.load(r)["id"]
    except urllib.error.HTTPError as erro:
        log.warning("Meta recusou a mídia: HTTP %s %s", erro.code, erro.read().decode(errors="replace")[:300])
    except (urllib.error.URLError, KeyError, ValueError) as erro:
        log.warning("Falha ao subir a mídia: %s", erro)
    return None


def enviar_audio(para: str, ogg: bytes) -> bool:
    """Manda uma nota de voz (OGG/Opus). Se a Meta não aceitar como nota de voz, vai como arquivo de áudio."""
    if not _env("WHATSAPP_TOKEN") or not _env("WHATSAPP_PHONE_NUMBER_ID"):
        return False
    midia = _subir_midia(ogg, "audio/ogg", "busao-ai.ogg")
    if not midia:
        return False
    return _enviar(para, {"type": "audio", "audio": {"id": midia, "voice": True}}) \
        or _enviar(para, {"type": "audio", "audio": {"id": midia}})


def enviar_pino(para: str, pino: dict) -> bool:
    """Um ponto como mensagem de localização: no celular abre o mapa com um toque."""
    return _enviar(para, {"type": "location", "location": {
        "latitude": pino["lat"], "longitude": pino["lon"], "name": pino["nome"][:100], "address": pino["endereco"][:100]}})


def _enviar(para: str, conteudo: dict) -> bool:
    """Manda uma mensagem pela Cloud API. Erros vão para o log, não derrubam o webhook."""
    token = _env("WHATSAPP_TOKEN")
    numero_id = _env("WHATSAPP_PHONE_NUMBER_ID")
    if not token or not numero_id:
        log.info("Sem WHATSAPP_TOKEN ou WHATSAPP_PHONE_NUMBER_ID: resposta não enviada.")
        return False
    versao = _env("WHATSAPP_GRAPH_VERSION", "v25.0")
    corpo = json.dumps({"messaging_product": "whatsapp", "recipient_type": "individual", "to": para, **conteudo}).encode()
    pedido = urllib.request.Request(
        f"https://graph.facebook.com/{versao}/{numero_id}/messages",
        data=corpo,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(pedido, timeout=10) as resposta:
            log.info("Resposta (%s) enviada para %s (HTTP %s).", conteudo["type"], _mascara(para), resposta.status)
            return True
    except urllib.error.HTTPError as erro:
        log.warning("Meta recusou o envio (%s) para %s: HTTP %s %s", conteudo["type"],
                    _mascara(para), erro.code, erro.read().decode(errors="replace")[:500])
    except urllib.error.URLError as erro:
        log.warning("Falha de rede ao enviar para %s: %s", _mascara(para), erro.reason)
    return False


@router.get(ROTA, response_class=PlainTextResponse, summary="Verificação da URL pela Meta")
def verificar(request: Request):
    p = request.query_params
    esperado = _env("WHATSAPP_VERIFY_TOKEN")
    if not esperado:
        raise HTTPException(503, "WHATSAPP_VERIFY_TOKEN não configurado.")
    if p.get("hub.mode") == "subscribe" and hmac.compare_digest(p.get("hub.verify_token", ""), esperado):
        return p.get("hub.challenge", "")
    raise HTTPException(403, "Token de verificação não confere.")


@router.post(ROTA, summary="Eventos do WhatsApp enviados pela Meta")
async def receber(request: Request, tarefas: BackgroundTasks):
    corpo = await request.body()
    segredo = _env("META_APP_SECRET")
    if segredo:
        if not assinatura_valida(corpo, request.headers.get("X-Hub-Signature-256", ""), segredo):
            raise HTTPException(401, "Assinatura inválida.")
    else:
        log.warning("META_APP_SECRET vazio: assinatura do webhook NÃO conferida.")

    try:
        evento = json.loads(corpo or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "Corpo não é JSON.")

    for msg in mensagens_recebidas(evento):
        if ja_vista(msg["id"]):
            log.info("WhatsApp %s repetido pela Meta: ignorado.", msg["id"])
            continue
        log.info("WhatsApp de %s (%s): %s", _mascara(msg["de"]), msg["tipo"], msg["texto"][:200])
        if msg["tipo"] == "audio" and msg["midia_id"]:
            tarefas.add_task(responder_audio, msg["de"], msg["midia_id"])
        else:
            tarefas.add_task(responder_e_enviar, msg["de"], msg["texto"])

    # A Meta só precisa do 200 rápido; se demorar, ela reenvia o evento.
    return {"ok": True}


class PerguntaWeb(BaseModel):
    sessao: str = Field(..., min_length=4, max_length=64, description="Id qualquer que identifica a conversa no navegador.")
    mensagem: str = Field(..., min_length=1, max_length=2000)
    dia: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$",
                               description="Sábado do replay para esta conversa (AAAA-MM-DD), de /v1/replay/dias. "
                                           "Sem ele, vale o relógio simulado do serviço.")


# A conversa pela web é pública. O teto por conversa não segura quem abre muitas
# conversas, então há também um teto para a soma de todas, por hora.
_respostas_web: deque = deque()


def _dentro_do_teto_web() -> bool:
    teto = int(os.environ.get("AGENTE_WEB_RESPOSTAS_POR_HORA", "300") or 300)
    agora = time.time()
    while _respostas_web and agora - _respostas_web[0] > 3600:
        _respostas_web.popleft()
    if len(_respostas_web) >= teto:
        return False
    _respostas_web.append(agora)
    return True


@router.post("/v1/agente/conversa", tags=["agente"], summary="Conversa com o agente do passageiro, sem WhatsApp")
def conversar(pergunta: PerguntaWeb):
    """O mesmo agente do WhatsApp, para testar pelo navegador ou por curl."""
    if not agente_passageiro.disponivel():
        raise HTTPException(503, "Agente desligado: falta ANTHROPIC_API_KEY no servidor.")
    if not _dentro_do_teto_web():
        raise HTTPException(429, "Muitas conversas nesta hora. Tente de novo daqui a pouco.")
    try:
        extra = {"dia": pergunta.dia} if pergunta.dia else {}
        r = agente_passageiro.responder(f"web:{pergunta.sessao}", pergunta.mensagem, **extra)
    except ValueError as erro:
        raise HTTPException(422, str(erro))
    # pedir_localizacao: no WhatsApp vira o botão "Enviar localização"; na web, a tela pode pedir a do navegador.
    return {"resposta": r.texto, "pedir_localizacao": r.pedir_localizacao, "audio": r.audio is not None,
            "pinos": r.pinos or []}


class Velocidade(BaseModel):
    sessao: str = Field(..., min_length=4, max_length=64)
    velocidade: int = Field(..., description="1, 2, 5 ou 10")


@router.post("/v1/agente/relogio", tags=["agente"], summary="Velocidade do relógio simulado de uma conversa do simulador")
def velocidade_do_relogio(pedido: Velocidade):
    try:
        agente_passageiro.mudar_velocidade(f"web:{pedido.sessao}", pedido.velocidade)
    except ValueError as erro:
        raise HTTPException(422, str(erro))
    return {"velocidade": pedido.velocidade}


@router.get("/v1/replay/dias", tags=["agente"], summary="Os sábados que o replay tem, para escolher no simulador")
def dias_do_replay():
    """As datas são as dos arquivos da organização, que trocou as datas reais dos casos. Ao vivo, nenhum dia."""
    if fonte.ao_vivo():
        return {"dias": [], "fonte": fonte.atual()}
    return {"dias": agente_passageiro.dias_do_replay(), "fonte": fonte.atual()}


@router.get("/v1/relogio/conversa", tags=["agente"],
            summary="Relógio da conversa usada por último, para o painel do operador seguir")
def relogio_da_conversa():
    """Só o relógio (dia, hora, velocidade e canal): nada da conversa em si, por isso pode ser público."""
    return {"relogio": agente_passageiro.relogio_mais_recente()}


PAGINA_CHAT = Path(__file__).with_name("chat.html")
_LOCAIS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _acesso_local(request: Request) -> bool:
    """Só quem está nesta máquina. Pelo ngrok o pedido também chega de 127.0.0.1, mas com X-Forwarded-For."""
    encaminhado = any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded"))
    return not encaminhado and (request.client.host if request.client else "") in _LOCAIS


def _ve_todas_as_conversas(request: Request) -> bool:
    """Quem está nesta máquina vê tudo. De fora, só com CHAT_MOSTRAR_WHATSAPP=1 no servidor."""
    return _acesso_local(request) or os.environ.get("CHAT_MOSTRAR_WHATSAPP", "").strip() == "1"


@router.get("/chat", response_class=HTMLResponse, include_in_schema=False)
def pagina_chat():
    """Conversa com o agente do passageiro pelo navegador. É pública: é por onde o jurado testa."""
    return PAGINA_CHAT.read_text(encoding="utf-8")


@router.get("/v1/agente/conversas", include_in_schema=False)
def listar_conversas(request: Request, id: Optional[str] = None):
    """As conversas para a tela /chat.

    Quem acessa de fora só recebe a própria conversa do simulador, pelo id que o
    navegador dele criou. As conversas do WhatsApp trazem mensagens e localização
    de outras pessoas, e por isso não saem para a internet.
    """
    todas = _ve_todas_as_conversas(request)
    saida = []
    for c in agente_passageiro.conversas():
        if not todas and not (c["id"].startswith("web:") and c["id"] == id):
            continue
        canal, _, quem = c["id"].partition(":")
        rotulo = f"WhatsApp {_mascara(quem)}" if canal == "wa" else f"Simulador {quem[-4:]}"
        # O id de uma conversa do WhatsApp é o telefone. Para fora desta máquina sai um código no lugar.
        ident = c["id"]
        if canal == "wa" and not _acesso_local(request):
            ident = "wa:" + hashlib.sha256(quem.encode()).hexdigest()[:12]
        saida.append({"id": ident, "canal": canal, "rotulo": rotulo, "dia": c.get("dia"), "relogio": c.get("relogio"),
                      "mensagens": c["mensagens"]})
    return {"conversas": saida}


@router.get("/v1/agente/audios/{audio_id}", include_in_schema=False)
def ouvir_audio(audio_id: str):
    """A nota de voz que o agente mandou, para a tela /chat tocar.

    Pública como a tela: o id é aleatório (128 bits) e só aparece nas conversas que
    quem pede já pode ver em /v1/agente/conversas.
    """
    ogg = agente_passageiro.audio(audio_id)
    if ogg is None:
        raise HTTPException(404, "Áudio não está mais na memória.")
    return Response(ogg, media_type="audio/ogg")
