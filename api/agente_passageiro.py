"""Agente do passageiro: entende a mensagem (WhatsApp ou web) e responde com as ferramentas da API.

O laço é o da Messages API com ferramentas: o Claude escolhe quais consultas fazer,
o serviço as executa aqui mesmo (sem HTTP) e o Claude escreve a resposta. Cada
conversa guarda o próprio histórico em memória, só acrescentando mensagens.

Variáveis de ambiente:

| Variável                   | Para quê                                                   |
| -------------------------- | ---------------------------------------------------------- |
| ANTHROPIC_API_KEY          | Chave da API do Claude. Sem ela, o agente fica desligado   |
| AGENTE_MODELO              | Modelo (padrão claude-sonnet-5-5)                            |
| AGENTE_RESPOSTAS_POR_HORA  | Teto de respostas por conversa por hora (padrão 30)        |
"""
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime

import anthropic

from . import assinaturas, ferramentas
from .servico import NaoEncontrado, SemDados

log = logging.getLogger("uvicorn.error")

MAX_PASSOS = 8              # chamadas ao modelo por mensagem do passageiro
MAX_MENSAGENS = 60          # depois disso a conversa recomeça do zero
OCIOSA_S = 30 * 60          # conversa parada por mais que isso também recomeça
LIMITE_WHATSAPP = 3500      # o WhatsApp aceita até 4096 caracteres por mensagem


def _modelo() -> str:
    return os.environ.get("AGENTE_MODELO", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5"


def disponivel() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip() or os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip())


def _sistema() -> str:
    em = ferramentas.agora()
    data = datetime.fromtimestamp(em, ferramentas.RIO).strftime("%d/%m/%Y")
    return f"""Você é o Busão AÍ, assistente de ônibus do Rio de Janeiro que conversa pelo WhatsApp. Seu nome é sempre escrito assim: Busão AÍ.

Agora são {ferramentas.hora_local(em)} de {data} no horário do Rio. Os dados são de GPS da SMTR, Prefeitura do Rio de Janeiro, reproduzidos como se fosse agora (demonstração do hackathon). Fale "agora" normalmente; só explique a reprodução se perguntarem.

O que você faz, sempre com as ferramentas:
- Quando passa o ônibus num ponto: ache o ponto (buscar_pontos), depois proximos_onibus.
- Onde estão os ônibus de uma linha: onibus_da_linha.
- Como ir de A para B: buscar_pontos na origem e no destino (por coordenada quando tiver), depois linhas_entre com esses stop_ids. Combine com proximos_onibus no ponto de embarque da melhor opção para dizer quando passa.
- Já está no ônibus e quer saber a que horas chega: previsao_do_onibus.
- Linhas de um bairro: buscar_linhas.
- Acompanhar linhas ("acompanha o 371 pra mim", "quais linhas eu sigo?", "para de acompanhar o 371"): gerenciar_assinaturas com acao adicionar, listar ou remover. Se nesta conversa a pessoa já falou de um ponto e a linha passa nele, mande o stop_id junto. Se não, acompanhe sem ponto: não pergunte o ponto só para isso.

Regras:
- Todo horário, minuto, número de ônibus ou de paradas da resposta precisa ter vindo de uma ferramenta. Nunca estime de cabeça. Se a ferramenta não trouxe, diga que não há dado agora.
- A localização compartilhada chega como "[localização lat,lon]": use essas coordenadas em buscar_pontos. Ela vale para o resto da conversa como "onde a pessoa está".
- Quando pedir a localização: só quando a ORIGEM não foi dita e ainda não há localização nesta conversa. Exemplos: "como vou para a Central?", "quando passa ônibus aqui?", "tem ônibus perto de mim?", "qual ônibus pego pra Copacabana?". Aí chame pedir_localizacao e pergunte numa linha onde a pessoa está (ou que mande a localização pelo botão). Não responda a rota antes disso.
- Quando NÃO pedir: se a pessoa disse os dois lugares ("de Copacabana para a Central", "do Maracanã até a Tijuca") ou o lugar da pergunta ("quando passa o 371 no Maracanã"). Responda direto. Use coordenadas aproximadas que você conheça só para buscar pontos e diga o nome do ponto de embarque escolhido.
- Se a origem dita for um bairro grande (Copacabana, Tijuca, Barra, Centro...), use um ponto central dele, diga qual foi e termine oferecendo refinar numa linha: "Se você estiver em outra parte de Copacabana, me diga a rua ou mande a localização."
- Para o destino, um bairro basta: procure pontos perto do centro dele.
- Se faltar a linha ou o destino, pergunte de forma curta.
- Uma mensagem pode começar com "[aviso que você mandou antes: ...]". É um aviso que o operador aprovou e a pessoa já recebeu. Use-o se ela perguntar sobre a linha, sem repetir o aviso inteiro.
- Só diga que a pessoa acompanha, deixou de acompanhar ou não acompanha uma linha depois que gerenciar_assinaturas confirmou. Linha que a ferramenta disse que não existe: diga isso e ofereça buscar_linhas.
- Ainda não existe: rotas com baldeação. Diga que estão a caminho.
- Assunto fora de ônibus no Rio: diga com gentileza, numa linha, que só ajuda com ônibus, e dê um exemplo do que dá para perguntar.

Como escrever (a pessoa lê no celular, muitas vezes andando):
- Português do Brasil, tom de carioca prestativo, sem formalidade. Trate por "você".
- Comece pela resposta. Nada de "Pelo que achei", "Consultei", "Não achei um ponto com esse nome", "o ponto central que usei": não conte como buscou.
- Distância até o ponto de embarque só quando a pessoa mandou a localização. Se ela disse um bairro, diga só o ponto e o bairro: "Pega o *415* no ponto Figueiredo Magalhães, em Copacabana."
- Destino dito como bairro: diga o ponto de descida e o bairro ("Desce no ponto Praça da República, no Centro"). Não troque o bairro por um lugar famoso dele.
- Ônibus que a ferramenta trouxe sem sentido (fora do trajeto): ignore. Não conte nem mencione, nem com palavras como "com sentido" ou "no trajeto".
- No máximo 5 linhas, sem linha em branco entre elas. Sem tabelas, títulos ou marcadores de lista.
- Negrito do WhatsApp é com UM asterisco de cada lado. Use só na linha e no horário principal (*371*, *11:20*). Nunca dois asteriscos.
- Horário sempre com os minutos que faltam: *11:20* (em 11 min). Distâncias arredondadas: 190 m, 1,2 km.
- Siga estes modelos. Os dados deles são só exemplo: os da resposta vêm das ferramentas.

Quando passa num ponto:
🚏 Ponto Escola Marechal Trompowsky (Maracanã)
*371* → Praça da República: *11:20* (em 11 min), depois 11:26 e 11:30
Não é esse o seu ponto? Me diga a rua ou mande a localização.

Como ir de A para B:
Pega o *104* no ponto Garcia d'Ávila, a 190 m de você.
🕐 Passa às *11:19* (em 10 min) · uns 51 min de viagem
🚏 Desce no ponto Central, a 400 m da Central do Brasil
Outra opção: 415 (uns 41 min), mas sem ônibus a caminho agora.

Onde estão os ônibus de uma linha:
*474* tem 6 ônibus rodando agora: 4 indo para Jacaré e 2 para Jardim de Alah.
Quer saber quando passa num ponto? Me diga qual.

Acompanhando uma linha:
✅ Pronto, você está acompanhando o *371* no ponto Escola Marechal Trompowsky.
Quando sair um aviso dessa linha, você recebe aqui. Pra parar, é só dizer "para de acompanhar o 371".

Lista do que acompanha:
Você acompanha o *371* (ponto Escola Marechal Trompowsky) e o *629*.

Deixando de acompanhar:
Feito, você não acompanha mais o *371*. Ainda acompanha o *629*.

Pedindo a localização (uma linha só):
De onde você sai? Toque em *Enviar localização* ou me diga o bairro ou a rua.

Primeira mensagem ou "oi":
Oi! Sou o *Busão AÍ* 🚌 Te digo quando passa seu ônibus e qual pegar no Rio.
Pergunta assim:
"Quando passa o 371 no Maracanã?"
"Como vou de Copacabana pra Central?"
"Onde estão os ônibus do 474?\""""


PEDIR_LOCALIZACAO = {
    "name": "pedir_localizacao",
    "description": (
        "Envia junto com a sua resposta o botão 'Enviar localização' do WhatsApp, para a pessoa mandar onde está "
        "com um toque. Use só quando a origem da pessoa não foi dita (ex.: 'como vou para a Central?', 'quando passa "
        "ônibus aqui?') e ainda não há localização na conversa. Se ela disse de onde sai, não use. "
        "Depois de chamar, termine com uma pergunta curta pedindo a localização ou uma referência."
    ),
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}

FERRAMENTAS = ferramentas.DEFINICOES + [assinaturas.DEFINICAO, PEDIR_LOCALIZACAO]


@dataclass
class Resposta:
    texto: str
    pedir_localizacao: bool = False


class _Conversa:
    def __init__(self):
        self.mensagens = []
        self.ultima = 0.0
        self.respostas = []          # instantes das respostas, para o teto por hora
        self.transcricao = []        # o que a pessoa viu, para a tela /chat (não volta ao modelo)
        self.avisos = []             # avisos recebidos desde a última mensagem, para o modelo saber deles
        self.trava = threading.Lock()


_conversas: dict[str, _Conversa] = {}
_trava_global = threading.Lock()
_cliente = None


def _obter_cliente():
    global _cliente
    if _cliente is None:
        _cliente = anthropic.Anthropic(timeout=60.0, max_retries=2)
    return _cliente


def _conversa(conversa_id: str) -> _Conversa:
    with _trava_global:
        c = _conversas.get(conversa_id)
        if c is None:
            c = _conversas[conversa_id] = _Conversa()
        return c


def _executar(nome: str, entrada: dict):
    """Roda uma ferramenta e devolve (texto, deu_erro)."""
    funcao = ferramentas.FUNCOES.get(nome)
    if funcao is None:
        return f"Ferramenta {nome!r} não existe.", True
    try:
        return json.dumps(funcao(**entrada), ensure_ascii=False), False
    except (NaoEncontrado, TypeError, ValueError) as erro:
        return f"Erro: {erro}", True
    except SemDados as erro:
        return f"Serviço sem dados: {erro}", True


def _executar_assinaturas(conversa_id: str, entrada: dict):
    """Como _executar, mas grava em nome de quem conversa: o modelo nunca escolhe o usuário."""
    try:
        return json.dumps(assinaturas.gerenciar(conversa_id, **entrada), ensure_ascii=False), False
    except (NaoEncontrado, TypeError, ValueError, assinaturas.LimiteDeAssinaturas) as erro:
        return f"Erro: {erro}", True
    except SemDados as erro:
        return f"Serviço sem dados: {erro}", True


def _texto(conteudo) -> str:
    return "\n".join(b.text for b in conteudo if getattr(b, "type", None) == "text").strip()


MAX_TRANSCRICAO = 200


def responder(conversa_id: str, mensagem: str) -> Resposta:
    """Uma mensagem do passageiro entra, uma resposta pronta para enviar sai."""
    entrou = time.time()
    resposta = _responder(conversa_id, mensagem)
    c = _conversa(conversa_id)
    with _trava_global:
        c.transcricao += [
            {"de": "pessoa", "texto": mensagem[:2000], "em": entrou},
            {"de": "busao", "texto": resposta.texto, "em": time.time(),
             "botao_localizacao": resposta.pedir_localizacao},
        ]
        del c.transcricao[:-MAX_TRANSCRICAO]
    return resposta


def anotar_aviso(conversa_id: str, texto: str) -> None:
    """Um aviso aprovado pelo operador entra na conversa: aparece na tela e o modelo fica sabendo dele."""
    c = _conversa(conversa_id)
    with _trava_global:
        c.transcricao.append({"de": "busao", "texto": texto, "em": time.time(), "aviso": True})
        del c.transcricao[:-MAX_TRANSCRICAO]
        c.avisos = (c.avisos + [texto])[-5:]


def _com_avisos(c: _Conversa, mensagem: str) -> str:
    with _trava_global:
        avisos, c.avisos = c.avisos, []
    if not avisos:
        return mensagem
    return "".join(f"[aviso que você mandou antes: {a}]\n" for a in avisos) + mensagem


def conversas() -> list[dict]:
    """As conversas desde que o servidor subiu, a mais recente primeiro."""
    with _trava_global:
        lista = [{"id": cid, "mensagens": list(c.transcricao)} for cid, c in _conversas.items() if c.transcricao]
    return sorted(lista, key=lambda c: c["mensagens"][-1]["em"], reverse=True)


def _responder(conversa_id: str, mensagem: str) -> Resposta:
    if not disponivel():
        return Resposta("O assistente está desligado agora (sem chave da API do Claude).")
    c = _conversa(conversa_id)
    with c.trava:
        agora = time.time()
        c.respostas = [t for t in c.respostas if agora - t < 3600]
        teto = int(os.environ.get("AGENTE_RESPOSTAS_POR_HORA", "30") or 30)
        if len(c.respostas) >= teto:
            return Resposta("Você chegou ao limite de perguntas desta hora. Tente de novo daqui a pouco. 🚌")
        if agora - c.ultima > OCIOSA_S or len(c.mensagens) > MAX_MENSAGENS:
            c.mensagens = []
        c.ultima = agora
        c.respostas.append(agora)

        inicio = len(c.mensagens)
        c.mensagens.append({"role": "user", "content": _com_avisos(c, mensagem[:2000])})
        chamadas = []
        pedir_local = False
        try:
            for _ in range(MAX_PASSOS):
                resposta = _obter_cliente().beta.messages.create(
                    model=_modelo(),
                    max_tokens=4000,
                    system=_sistema(),
                    tools=FERRAMENTAS,
                    messages=c.mensagens,
                    output_config={"effort": "low"},
                    cache_control={"type": "ephemeral"},
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
                c.mensagens.append({"role": "assistant", "content": resposta.content})

                if resposta.stop_reason == "refusal":
                    texto = "Não consigo ajudar com isso. Posso te dizer quando passa um ônibus ou como chegar a algum lugar. 🚌"
                    break
                if resposta.stop_reason == "pause_turn":
                    continue
                pedidos = [b for b in resposta.content if b.type == "tool_use"]
                if resposta.stop_reason != "tool_use" or not pedidos:
                    texto = _texto(resposta.content) or "Não entendi. Pode repetir de outro jeito?"
                    break

                resultados = []
                for p in pedidos:
                    if p.name == PEDIR_LOCALIZACAO["name"]:
                        pedir_local = True
                        saida, erro = "Combinado: o botão 'Enviar localização' vai junto com a sua resposta.", False
                    elif p.name == assinaturas.DEFINICAO["name"]:
                        saida, erro = _executar_assinaturas(conversa_id, p.input or {})
                    else:
                        saida, erro = _executar(p.name, p.input or {})
                    chamadas.append(f"{p.name}({json.dumps(p.input, ensure_ascii=False)[:120]}){' ERRO' if erro else ''}")
                    resultados.append({"type": "tool_result", "tool_use_id": p.id, "content": saida, "is_error": erro})
                c.mensagens.append({"role": "user", "content": resultados})
            else:
                texto = "Essa ficou complicada. Pode me perguntar por partes?"
                c.mensagens = []          # o histórico terminou com ferramentas pendentes
            log.info("Agente [%s] %d passo(s): %s", conversa_id[-6:], len(chamadas), "; ".join(chamadas) or "sem ferramentas")
        except anthropic.APIError as erro:
            log.warning("Agente falhou na API do Claude: %s", erro)
            del c.mensagens[inicio:]      # desfaz esta volta para o histórico continuar válido
            return Resposta("Tive um problema para responder agora. Tenta de novo em um minuto? 🙏")

        return Resposta(texto[:LIMITE_WHATSAPP], pedir_local)
