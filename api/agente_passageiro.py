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
import uuid
from collections import OrderedDict
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

import anthropic

from nucleo.tempo import epoch, iso

from . import assinaturas, ferramentas, fonte, voz
from .servico import NaoEncontrado, SemDados, obter_servico

log = logging.getLogger("uvicorn.error")

MAX_PASSOS = 8              # chamadas ao modelo por mensagem do passageiro
MAX_MENSAGENS = 60          # depois disso a conversa recomeça do zero
OCIOSA_S = 30 * 60          # conversa parada por mais que isso também recomeça
LIMITE_WHATSAPP = 3500      # o WhatsApp aceita até 4096 caracteres por mensagem


def _modelo() -> str:
    return os.environ.get("AGENTE_MODELO", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5"


def disponivel() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip() or os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip())


def _sobre_os_dados() -> str:
    if fonte.ao_vivo():
        return ("Os dados são o GPS ao vivo dos ônibus, da SMTR, Prefeitura do Rio de Janeiro, com cerca de um minuto "
                "de atraso. A previsão de chegada é nossa. Se um ônibus não aparece, pode ser que o GPS dele não "
                "esteja chegando agora.")
    return ("Os dados são de GPS da SMTR, Prefeitura do Rio de Janeiro, reproduzidos como se fosse agora "
            "(demonstração do hackathon). Fale \"agora\" normalmente; só explique a reprodução se perguntarem.")


def _sistema() -> str:
    em = ferramentas.agora()
    data = datetime.fromtimestamp(em, ferramentas.RIO).strftime("%d/%m/%Y")
    linhas = _LINHAS_DO_DIA.get()
    so_estas = "" if not linhas or fonte.ao_vivo() else (
        f"\nNeste sábado do replay só há GPS das linhas {', '.join(linhas)}. Se a pessoa perguntar por outra linha, "
        f"diga numa linha que este dia da demonstração não tem dados dela e sugira uma dessas linhas ou trocar o "
        f"dia no topo da tela.\n")
    return f"""Você é o Busão AÍ, assistente de ônibus do Rio de Janeiro que conversa pelo WhatsApp. Seu nome é sempre escrito assim: Busão AÍ.

Agora são {ferramentas.hora_local(em)} de {data} no horário do Rio. {_sobre_os_dados()}
{so_estas}
O que você faz, sempre com as ferramentas:
- Quando passa o ônibus num ponto: ache o ponto (buscar_pontos), depois proximos_onibus.
- Onde estão os ônibus de uma linha: onibus_da_linha.
- Como ir de A para B: descubra as coordenadas da origem e do destino e chame planejar_viagem. Ela já procura pontos a até 600 m a pé dos dois lados, o próximo ônibus de cada linha que dá tempo de pegar andando e a hora de chegada. Não precisa de linhas_entre nem de proximos_onibus depois. Depois chame mandar_no_mapa com o embarque e o desembarque da opção que você recomendar.
  Coordenadas: da localização compartilhada; de um lugar com nome, use buscar_pontos(texto=...) e pegue lat/lon do primeiro ponto; de um bairro ou lugar conhecido, use coordenadas aproximadas do centro dele.
  A viagem pode ser de outra pessoa ("minha tia está no Leme e quer vir até mim"): a origem é onde ESSA pessoa está, e o destino é onde ela quer chegar.
  Se a pessoa topar andar mais ("posso andar até outro ponto?"), chame planejar_viagem de novo com caminhada_max_m maior (até 1200).
- Rota no mapa: mandar_no_mapa marca o embarque e o desembarque no mapa ao vivo da pessoa. O link desse mapa vai sozinho no fim da sua resposta: não escreva link nem diga que mandou pino ou localização. Use em toda resposta de rota, sempre com a linha no embarque.
- Já está no ônibus e quer saber a que horas chega: previsao_do_onibus.
- Linhas de um bairro: buscar_linhas.
- Acompanhar linhas ("acompanha o 371 pra mim", "quais linhas eu sigo?", "para de acompanhar o 371"): gerenciar_assinaturas com acao adicionar, listar ou remover. Se nesta conversa a pessoa já falou de um ponto e a linha passa nele, mande o stop_id junto. Se não, acompanhe sem ponto: não pergunte o ponto só para isso.

Regras:
- Todo horário, minuto, número de ônibus ou de paradas da resposta precisa ter vindo de uma ferramenta. Nunca estime de cabeça. Se a ferramenta não trouxe, diga que não há dado agora.
- Áudio: a pessoa pode mandar áudio; ele chega transcrito como "[áudio] texto". A transcrição pode errar números e nomes (ex.: "três sete um" é a linha 371): entenda pelo contexto e, se ficar ambíguo, confirme numa linha.
- Responder em áudio: só quando a pessoa pedir ("me responde em áudio", "manda um áudio", "não consigo ler agora"). Aí chame responder_em_audio por último, depois das consultas, com a fala, e escreva o texto normal também. Se ela pediu para responder sempre em áudio, continue chamando até ela pedir para parar.
- A localização compartilhada chega como "[localização lat,lon]": use essas coordenadas em buscar_pontos. Ela vale para o resto da conversa como "onde a pessoa está".
- Quando pedir a localização: só quando a ORIGEM não foi dita e ainda não há localização nesta conversa. Exemplos: "como vou para a Central?", "quando passa ônibus aqui?", "tem ônibus perto de mim?", "qual ônibus pego pra Copacabana?". Aí chame pedir_localizacao e pergunte numa linha onde a pessoa está (ou que mande a localização pelo botão). Não responda a rota antes disso.
- Quando NÃO pedir: se a pessoa disse os dois lugares ("de Copacabana para a Central", "do Maracanã até a Tijuca") ou o lugar da pergunta ("quando passa o 371 no Maracanã"). Responda direto. Use coordenadas aproximadas que você conheça só para buscar pontos e diga o nome do ponto de embarque escolhido.
- Se a origem dita for um bairro grande (Copacabana, Tijuca, Barra, Centro...), use um ponto central dele, diga qual foi e termine oferecendo refinar numa linha: "Se você estiver em outra parte de Copacabana, me diga a rua ou mande a localização."
- Para o destino, um bairro basta: use o centro dele.
- Se faltar a linha ou o destino, pergunte de forma curta.
- Uma mensagem pode começar com "[aviso que você mandou antes: ...]". É um aviso que o operador aprovou e a pessoa já recebeu. Use-o se ela perguntar sobre a linha, sem repetir o aviso inteiro.
- Se gerenciar_assinaturas trouxer "atualizacoes", diga isso numa linha curta, com suas palavras.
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

Como ir de A para B (com o resultado de planejar_viagem):
Pega o *100* (sentido Central) no ponto Paula Freitas, a 375 m (5 min a pé).
🕐 Passa às *11:14* (em 4 min) · 27 min de viagem
🏁 Desce no Terminal Procópio Ferreira e chega lá por volta de *11:42*
Outra opção: *415* às 11:14, chegando 11:47.

Como ir de A para B quando nenhuma opção tem ônibus a caminho (proximo_onibus null em todas):
O *552* e o *2338* levam até lá, saindo do ponto Ministro Viveiros de Castro (5 min a pé).
Agora nenhum ônibus deles está vindo para esse ponto. Me chama de novo em uns 10 min que eu olho de novo.

Regras da rota: no máximo UMA alternativa; cite no máximo 2 números de linha por resposta (nunca liste outras_linhas_sem_onibus_agora); diga sempre a hora de chegada quando houver; não fale em GPS, diga "nenhum ônibus vindo agora".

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
"Onde estão os ônibus do 474?"
🎤 Pode mandar áudio também. Se preferir ouvir a resposta, é só pedir."""


# As linhas do sábado escolhido, quando o dia é parcial. Vale só durante a resposta àquela conversa.
_LINHAS_DO_DIA: ContextVar = ContextVar("linhas_do_dia", default=None)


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

RESPONDER_EM_AUDIO = {
    "name": "responder_em_audio",
    "description": (
        "Manda a sua resposta também como nota de voz no WhatsApp. Use só quando a pessoa pediu resposta em áudio "
        "(nesta mensagem ou antes, pedindo para ser sempre assim). Chame por último, depois das consultas, e "
        "escreva o texto normal em seguida."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "fala": {
                "type": "string",
                "description": (
                    "A resposta escrita para ser ouvida, no máximo 4 frases: frases completas, sem emojis, "
                    "abreviações nem símbolos. Horários como 'onze e vinte', linhas como 'o três sete um' ou "
                    "'o 371'. Ex.: 'O 371 passa no ponto da Escola Marechal Trompowsky às onze e vinte, daqui a "
                    "onze minutos. Depois tem às onze e vinte e seis.'"
                ),
            },
        },
        "required": ["fala"],
        "additionalProperties": False,
    },
}

MANDAR_NO_MAPA = {
    "name": "mandar_no_mapa",
    "description": (
        "Marca a rota recomendada no mapa ao vivo da pessoa: o trecho entre o embarque e o desembarque. Use em toda "
        "resposta de rota, com o embarque (com a linha) e o desembarque da opção recomendada. O link do mapa vai "
        "sozinho no fim da resposta."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "pontos": {
                "type": "array", "minItems": 1, "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "stop_id": {"type": "string", "description": "stop_id do ponto, vindo de outra ferramenta."},
                        "papel": {"type": "string", "enum": ["embarque", "desembarque", "ponto"]},
                        "linha": {"type": "string", "description": "Linha a pegar ali, se for embarque. Ex.: '100'."},
                    },
                    "required": ["stop_id", "papel"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["pontos"],
        "additionalProperties": False,
    },
}

_ROTULOS = {"embarque": "Pegar o ônibus aqui", "desembarque": "Descer aqui", "ponto": "Ponto de ônibus"}


def _pinos(pedidos: list) -> list[dict]:
    """stop_ids viram pinos com nome, endereço e coordenadas tirados das tabelas, nunca do modelo."""
    todos = ferramentas._pontos()
    pinos = []
    for item in pedidos[:3]:
        p = todos.get(str(item.get("stop_id", "")))
        if p is None:
            raise ValueError(f"stop_id {item.get('stop_id')!r} não existe")
        rotulo = _ROTULOS.get(item.get("papel"), "Ponto de ônibus")
        if item.get("papel") == "embarque" and item.get("linha"):
            rotulo = f"Pegar o {item['linha']} aqui"
        pinos.append({"nome": f"{rotulo}: {p['nome']}", "lat": round(p["lat"], 6), "lon": round(p["lon"], 6),
                      "endereco": "Ponto de ônibus · linhas " + ", ".join(p["linhas"][:6])})
    return pinos


FERRAMENTAS = ferramentas.DEFINICOES + [assinaturas.DEFINICAO, PEDIR_LOCALIZACAO, RESPONDER_EM_AUDIO, MANDAR_NO_MAPA]


@dataclass
class Resposta:
    texto: str
    pedir_localizacao: bool = False
    fala: str | None = None       # o modelo pediu resposta em áudio com esta fala
    audio: bytes | None = None    # a nota de voz pronta (OGG/Opus), quando a fala deu certo
    pinos: list | None = None     # pontos para mandar como localização do WhatsApp


class _Conversa:
    def __init__(self):
        self.mensagens = []
        self.ultima = 0.0
        self.respostas = []          # instantes das respostas, para o teto por hora
        self.transcricao = []        # o que a pessoa viu, para a tela /chat (não volta ao modelo)
        self.avisos = []             # avisos recebidos desde a última mensagem, para o modelo saber deles
        self.dia = None              # o sábado do replay escolhido no simulador; None = relógio do serviço
        self.em = None               # o "agora" desse dia enquanto o relógio está parado (epoch, s)
        self.fim = None              # até quando o replay desse dia tem GPS
        self.relogio = None          # relógio andando: inicio_sim, inicio_real, velocidade, ultima_atualizacao
        self.velocidade = 1          # a escolhida na tela, vale também para quando o relógio começar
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
        saida = assinaturas.gerenciar(conversa_id, **entrada)
        _relogio_conforme_assinaturas(conversa_id, saida)
        return json.dumps(saida, ensure_ascii=False), False
    except (NaoEncontrado, TypeError, ValueError, assinaturas.LimiteDeAssinaturas) as erro:
        return f"Erro: {erro}", True
    except SemDados as erro:
        return f"Serviço sem dados: {erro}", True


def _relogio_conforme_assinaturas(conversa_id: str, saida: dict) -> None:
    """No simulador, acompanhar uma linha num ponto põe o relógio para andar; não acompanhar nada o congela."""
    c = _conversa(conversa_id)
    if not c.dia or fonte.ao_vivo():
        return
    do_dia = linhas_do_dia(c.dia)
    com_ponto = [a for a in saida["acompanhando"] if a.get("stop_id")]
    fora_do_dia = [a["linha"] for a in com_ponto if do_dia is not None and a["linha"] not in do_dia]
    com_ponto = [a for a in com_ponto if a["linha"] not in fora_do_dia]
    if not saida["acompanhando"]:
        parar_relogio(conversa_id)
    elif fora_do_dia and not com_ponto:
        saida["atualizacoes"] = (f"O replay deste sábado não tem GPS da linha {', '.join(fora_do_dia)}, então não há "
                                 f"previsão automática. Ele só tem as linhas {', '.join(do_dia)}. Diga isso e "
                                 f"sugira uma dessas linhas ou trocar o dia no topo da tela.")
    elif com_ponto and conversa_id.startswith("wa:"):
        # No WhatsApp a previsão não vira uma mensagem a cada 2 minutos: ela fica atualizando no mapa da pessoa.
        if iniciar_relogio(conversa_id):
            saida["atualizacoes"] = ("O relógio simulado desta conversa começou a andar. A previsão de chegada no ponto "
                                     "fica atualizando sozinha no mapa ao vivo, pelo link que vai no fim da sua "
                                     "resposta. Diga isso numa linha, sem escrever o link.")
    elif com_ponto:
        if iniciar_relogio(conversa_id):
            saida["atualizacoes"] = (f"Começaram: a cada 2 minutos do relógio simulado a pessoa recebe aqui a "
                                     f"previsão de chegada no ponto. Relógio em {c.velocidade}x; ela muda a "
                                     f"velocidade no topo da tela.")
    else:
        saida["atualizacoes"] = "Sem ponto não há previsão de chegada automática. Se quiser, pergunte qual é o ponto."


# Ferramentas em que a pessoa falou de UMA linha: a resposta leva o link do mapa dessa linha.
_COM_LINHA = ("onibus_da_linha", "proximos_onibus")


def _linha_da_chamada(nome: str, entrada: dict):
    """A linha de que a chamada trata, como está no roteiro, ou None."""
    if nome in _COM_LINHA:
        pedida = entrada.get("linha")
    elif nome == assinaturas.DEFINICAO["name"] and entrada.get("acao") == "adicionar":
        linhas = entrada.get("linhas") or []
        pedida = linhas[0] if isinstance(linhas, list) and linhas else None
    elif nome == MANDAR_NO_MAPA["name"]:
        pedida = next((p.get("linha") for p in entrada.get("pontos") or [] if p.get("papel") == "embarque"), None)
    else:
        return None
    try:
        return assinaturas._normalizar_linha(pedida, assinaturas._linhas_conhecidas()) if pedida else None
    except Exception:                       # sem as tabelas não há link, mas a resposta segue
        return None


def _guardar_viagem(conversa_id: str, pontos: list) -> None:
    """A rota recomendada (embarque com a linha e desembarque) fica guardada para a página do mapa abrir com ela."""
    try:
        embarque = next((p for p in pontos if p.get("papel") == "embarque" and p.get("linha")), None)
        desembarque = next((p for p in pontos if p.get("papel") == "desembarque"), None)
        linha = _linha_da_chamada(MANDAR_NO_MAPA["name"], {"pontos": pontos})
        if embarque and desembarque and linha:
            from . import minhas_linhas
            minhas_linhas.obter_acompanhadas().guardar_viagem(conversa_id, linha, embarque["stop_id"],
                                                              desembarque["stop_id"])
    except Exception:                      # a rota já foi respondida; sem a viagem a página abre só com a linha
        log.exception("Não deu para guardar a viagem de %s", conversa_id[-6:])


def _link_do_mapa(conversa_id: str, linha) -> str:
    """A última linha da resposta: o mapa ao vivo da linha, na página da própria pessoa.

    Quem monta o link é o código, nunca o modelo. A página abre no relógio simulado desta conversa
    e com as linhas que a pessoa acompanha.
    """
    if not linha:
        return ""
    try:
        from . import minhas_linhas
        return f"\n🗺️ Veja o *{linha}* no mapa ao vivo: {minhas_linhas.link_da_linha(conversa_id, linha)}"
    except Exception:
        log.exception("Não deu para montar o link do mapa")
        return ""


def _texto(conteudo) -> str:
    return "\n".join(b.text for b in conteudo if getattr(b, "type", None) == "text").strip()


MAX_TRANSCRICAO = 200
MAX_AUDIOS = 50
_audios: "OrderedDict[str, bytes]" = OrderedDict()   # as últimas notas de voz, para a tela /chat tocar


def audio(audio_id: str) -> bytes | None:
    with _trava_global:
        return _audios.get(audio_id)


_DIAS_SEMANA =["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


AQUECIMENTO_S = 15 * 60        # GPS anterior ao "agora" inicial, para já haver ônibus localizados
VELOCIDADES = (1, 2, 5, 10)


def _minuto(t: float) -> float:
    return t - t % 60


POUCAS_LINHAS = 30            # abaixo disso o dia é parcial e a tela lista as linhas que ele tem


@lru_cache(maxsize=1)
def _linhas_por_dia() -> dict:
    """Linhas com GPS em cada dia do replay, só para os dias parciais. Dia ausente = a rede inteira."""
    import duckdb
    from . import config
    linhas = duckdb.execute(
        "select strftime(to_timestamp(t) at time zone 'UTC', '%Y-%m-%d'), list(distinct servico order by servico) "
        "from read_parquet(?) group by 1", [str(config.TABELAS["posicoes"])]).fetchall()
    return {dia: servicos for dia, servicos in linhas if len(servicos) < POUCAS_LINHAS}


def linhas_do_dia(dia: str):
    """As linhas que o sábado tem, ou None quando ele tem a rede inteira."""
    if not dia:
        return None
    try:
        return _linhas_por_dia().get(dia)
    except Exception:                        # sem a tabela, não restringe nada
        log.warning("Não deu para ler as linhas do dia %s", dia)
        return None


def dias_do_replay() -> list[dict]:
    """Os dias que o replay tem. A conversa começa 15 min depois do início da janela, para sobrar
    GPS à frente quando o relógio andar, e o replay acaba no último minuto com GPS.

    Os instantes caem no início do minuto, porque só vale o GPS recebido num minuto anterior ao da consulta.
    """
    dias = []
    for j in obter_servico().janelas():
        primeiro, ultimo = epoch(j["primeiro_registro"]), epoch(j["ultimo_registro"])
        fim = _minuto(ultimo)
        em = min(_minuto(primeiro + AQUECIMENTO_S), fim)
        local = datetime.fromtimestamp(em, ferramentas.RIO)
        dias.append({"dia": j["dia"], "semana": _DIAS_SEMANA[local.weekday()], "data": local.strftime("%d/%m/%Y"),
                     "de": ferramentas.hora_local(primeiro), "comeca": ferramentas.hora_local(em),
                     "ate": ferramentas.hora_local(fim), "veiculos": j["veiculos"], "em": em, "fim": fim,
                     "linhas": linhas_do_dia(j["dia"])})
    return dias


def _dia(dia: str) -> dict:
    for d in dias_do_replay():
        if d["dia"] == dia:
            return d
    raise ValueError(f"o replay não tem o dia {dia!r}")


def dia_do_whatsapp():
    """O sábado do replay das conversas do WhatsApp: `WHATSAPP_DIA_REPLAY` ou o primeiro com a rede inteira.

    Devolve None fora do replay ou sem dados; aí a conversa segue no relógio do serviço, como antes.
    """
    if fonte.ao_vivo():
        return None
    try:
        dias = dias_do_replay()
    except Exception:
        log.warning("Sem os dias do replay: a conversa do WhatsApp usa o relógio do serviço")
        return None
    pedido = os.environ.get("WHATSAPP_DIA_REPLAY", "").strip()
    for d in dias:
        if d["dia"] == pedido:
            return pedido
    inteiros = [d["dia"] for d in dias if d["linhas"] is None]
    return (inteiros or [d["dia"] for d in dias] or [None])[0]


def _retomar_relogio(conversa_id: str) -> None:
    """Quem já acompanhava uma linha num ponto (o servidor reiniciou) volta com o relógio andando."""
    try:
        if any(a["stop_id"] for a in assinaturas.obter_assinaturas().listar(conversa_id)):
            iniciar_relogio(conversa_id)
    except Exception:
        log.exception("Não deu para retomar o relógio de %s", conversa_id[-6:])


def instante(c: _Conversa, agora_real: float = None):
    """O "agora" da conversa: parado no início do dia até o relógio começar, depois andando na velocidade escolhida.

    Ao vivo, None: a conversa usa o relógio de verdade. O dia escolhido fica guardado para quando voltar ao replay.
    """
    if fonte.ao_vivo():
        return None
    r = c.relogio
    if r is not None:
        agora_real = time.time() if agora_real is None else agora_real
        return min(r["inicio_sim"] + (agora_real - r["inicio_real"]) * r["velocidade"], c.fim)
    return c.em if c.dia else None


def iniciar_relogio(conversa_id: str, agora_real: float = None) -> bool:
    """Põe o relógio da conversa para andar. Só no simulador, com um dia escolhido. Devolve se começou agora."""
    c = _conversa(conversa_id)
    if fonte.ao_vivo():
        return False
    with _trava_global:
        if c.dia is None or c.relogio is not None:
            return False
        c.relogio = {"inicio_sim": c.em, "inicio_real": time.time() if agora_real is None else agora_real,
                     "velocidade": c.velocidade, "ultima_atualizacao": None, "encerrado": False}
    from . import atualizacoes
    atualizacoes.garantir_rodando()
    return True


def parar_relogio(conversa_id: str, agora_real: float = None) -> None:
    """Congela o relógio onde ele está (a pessoa deixou de acompanhar tudo, ou o replay acabou)."""
    c = _conversa(conversa_id)
    with _trava_global:
        if c.relogio is not None:
            c.em, c.relogio = instante(c, agora_real), None


def mudar_velocidade(conversa_id: str, velocidade: int, agora_real: float = None) -> None:
    """Troca a velocidade sem pular no tempo: o relógio continua do instante em que está."""
    if velocidade not in VELOCIDADES:
        raise ValueError(f"velocidade inválida: {velocidade}. Use uma de: {', '.join(map(str, VELOCIDADES))}")
    c = _conversa(conversa_id)
    agora_real = time.time() if agora_real is None else agora_real
    with _trava_global:
        c.velocidade = velocidade
        if c.relogio is not None:
            c.relogio.update(inicio_sim=instante(c, agora_real), inicio_real=agora_real, velocidade=velocidade)


def responder(conversa_id: str, mensagem: str, dia: str = None) -> Resposta:
    """Uma mensagem do passageiro entra, uma resposta pronta para enviar sai.

    `dia` escolhe o sábado do replay (AAAA-MM-DD). Trocar de dia recomeça a conversa,
    porque as respostas anteriores falavam de outro horário.
    """
    c = _conversa(conversa_id)
    retomar = False
    if fonte.ao_vivo():
        dia = None          # ao vivo não há sábado para escolher: vale o relógio de verdade
    elif dia is None and c.dia is None and conversa_id.startswith("wa:"):
        # No WhatsApp não há tela para escolher o dia: cada número ganha o seu relógio na primeira mensagem.
        dia = dia_do_whatsapp()
        retomar = dia is not None
    if dia is not None:
        d = _dia(dia)
        with c.trava:
            if c.dia != dia:
                if c.dia is not None:
                    c.mensagens = []
                c.dia, c.em, c.fim, c.relogio = dia, d["em"], d["fim"], None
    if retomar:
        _retomar_relogio(conversa_id)
    entrou = time.time()
    entrou_sim = _hora_sim(c)
    # Consulta no início do minuto simulado: o GPS chega organizado por minuto, e assim o agente e as
    # atualizações automáticas veem os mesmos ônibus no mesmo minuto.
    em = instante(c)
    marca = ferramentas.INSTANTE_DA_CONVERSA.set(None if em is None else _minuto(em))
    marca_linhas = _LINHAS_DO_DIA.set(None if fonte.ao_vivo() else linhas_do_dia(c.dia))
    try:
        resposta = _responder(conversa_id, mensagem)
    finally:
        ferramentas.INSTANTE_DA_CONVERSA.reset(marca)
        _LINHAS_DO_DIA.reset(marca_linhas)
    audio_id = None
    if resposta.fala:
        try:
            resposta.audio = voz.sintetizar(resposta.fala)
        except voz.ErroDeVoz as erro:
            log.warning("Resposta em áudio falhou, vai só o texto: %s", erro)
    with _trava_global:
        if resposta.audio:
            audio_id = uuid.uuid4().hex
            _audios[audio_id] = resposta.audio
            while len(_audios) > MAX_AUDIOS:
                _audios.popitem(last=False)
        c.transcricao += [
            {"de": "pessoa", "texto": mensagem[:2000], "em": entrou, "hora_sim": entrou_sim},
            {"de": "busao", "texto": resposta.texto, "em": time.time(), "hora_sim": _hora_sim(c),
             "botao_localizacao": resposta.pedir_localizacao, "audio_id": audio_id,
             "pinos": resposta.pinos or []},
        ]
        del c.transcricao[:-MAX_TRANSCRICAO]
    return resposta


def _hora_sim(c: _Conversa, em: float = None):
    """O horário simulado da conversa em "HH:MM" do Rio, para o rodapé das mensagens. None sem sábado escolhido."""
    em = instante(c) if em is None else em
    return None if em is None else ferramentas.hora_local(em)


def anotar_aviso(conversa_id: str, texto: str) -> None:
    """Um aviso aprovado pelo operador entra na conversa: aparece na tela e o modelo fica sabendo dele."""
    c = _conversa(conversa_id)
    with _trava_global:
        c.transcricao.append({"de": "busao", "texto": texto, "em": time.time(), "hora_sim": _hora_sim(c),
                              "aviso": True})
        del c.transcricao[:-MAX_TRANSCRICAO]
        c.avisos = (c.avisos + [texto])[-5:]


def anotar_atualizacao(conversa_id: str, texto: str, em_sim: float = None) -> None:
    """Atualização automática de uma linha acompanhada: só aparece na tela, não vai ao modelo.

    `em_sim` é o instante simulado da previsão, para o rodapé bater com o "🕐" do texto.
    """
    c = _conversa(conversa_id)
    with _trava_global:
        c.transcricao.append({"de": "busao", "texto": texto, "em": time.time(), "hora_sim": _hora_sim(c, em_sim),
                              "atualizacao": True})
        del c.transcricao[:-MAX_TRANSCRICAO]


def _com_avisos(c: _Conversa, mensagem: str) -> str:
    with _trava_global:
        avisos, c.avisos = c.avisos, []
    if not avisos:
        return mensagem
    return "".join(f"[aviso que você mandou antes: {a}]\n" for a in avisos) + mensagem


def _resumo_relogio(c: _Conversa):
    """O relógio como a tela mostra. None quando a conversa usa o relógio do serviço (e sempre ao vivo)."""
    if not c.dia or fonte.ao_vivo():
        return None
    agora = instante(c)
    return {"agora": agora, "hora": ferramentas.hora_local(agora), "velocidade": c.velocidade,
            "andando": c.relogio is not None, "fim": ferramentas.hora_local(c.fim), "acabou": agora >= c.fim}


def relogio_mais_recente():
    """O relógio da conversa com relógio próprio usada por último (simulador ou WhatsApp), para o painel seguir.

    Só o relógio: nada de mensagens, telefone ou id da conversa. None se nenhuma conversa escolheu um sábado,
    e sempre ao vivo, quando não há relógio simulado para seguir.
    """
    if fonte.ao_vivo():
        return None
    with _trava_global:
        candidatas = [(max([c.ultima] + [m["em"] for m in c.transcricao[-1:]]), cid, c)
                      for cid, c in _conversas.items() if c.dia]
        if not candidatas:
            return None
        _, cid, c = max(candidatas, key=lambda x: x[0])
        r = _resumo_relogio(c)
    em = _minuto(r["agora"])
    return {"dia": c.dia, "hora": ferramentas.hora_local(em), "em": iso(em), "andando": r["andando"],
            "velocidade": r["velocidade"], "acabou": r["acabou"],
            "canal": "WhatsApp" if cid.startswith("wa:") else "simulador"}


def conversas() -> list[dict]:
    """As conversas desde que o servidor subiu, a mais recente primeiro."""
    with _trava_global:
        lista = [{"id": cid, "dia": c.dia, "relogio": _resumo_relogio(c), "mensagens": list(c.transcricao)}
                 for cid, c in _conversas.items() if c.transcricao]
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
        fala = None
        pinos = []
        linha_do_mapa = None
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
                    elif p.name == MANDAR_NO_MAPA["name"]:
                        try:
                            pinos = _pinos((p.input or {}).get("pontos", []))
                            _guardar_viagem(conversa_id, (p.input or {}).get("pontos", []))
                            saida, erro = ("Combinado: a rota está marcada no mapa ao vivo. O link vai sozinho no fim "
                                           "da resposta; não escreva link nem fale de pino."), False
                        except ValueError as e:
                            saida, erro = f"Erro: {e}", True
                    elif p.name == RESPONDER_EM_AUDIO["name"]:
                        fala = str((p.input or {}).get("fala", "")).strip() or None
                        saida, erro = ("Combinado: a fala vai como nota de voz. Agora escreva o texto.", False) if fala \
                            else ("Faltou a fala.", True)
                    else:
                        saida, erro = _executar(p.name, p.input or {})
                    if not erro:
                        linha_do_mapa = _linha_da_chamada(p.name, p.input or {}) or linha_do_mapa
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

        texto = texto[:LIMITE_WHATSAPP - 200] + _link_do_mapa(conversa_id, linha_do_mapa)
        # Os pontos não vão mais como pino de localização: a rota aparece no nosso mapa, pelo link acima.
        return Resposta(texto, pedir_local, fala)
