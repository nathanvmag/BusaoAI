"""Agente de triagem (Nível 3): avalia um evento do detector e recomenda avisar ou não o passageiro.

O detector é feito de regras; a triagem é um modelo de linguagem. São dois
avaliadores diferentes, como a Prefeitura pede.

O agente recebe o evento, escolhe quais consultas fazer, confere a própria
conclusão e devolve uma recomendação estruturada. Nenhum aviso sai sem um
operador humano: isso é resolvido em agente.registro, não aqui.

Cada consulta feita fica no rastro da triagem, com a entrada e a saída.
"""
import json
import time
from typing import NamedTuple

from .ferramentas import DEFINICOES

MODELO_PADRAO = "claude-sonnet-5-5"
CONSULTAS_MAX = 8
VOLTAS_MAX = CONSULTAS_MAX + 4
SAIDA_RASTRO_MAX = 1500

SISTEMA = """Você faz a triagem de alertas do transporte por ônibus do Rio de Janeiro.

Um detector por regras encontrou um evento numa linha. Ele é um candidato, não um fato: os dados de GPS têm ruído, \
parte dos veículos não informa o traçado, e a falta de registro não prova que um ônibus não passou. \
A SMTR não confirma cancelamentos nem desvios nestes dados.

Sua tarefa é decidir se vale avisar o passageiro. A pergunta que decide é: isto muda a espera de quem está no ponto agora?

Como trabalhar:
- Investigue com as ferramentas antes de concluir. Escolha as consultas conforme o tipo do evento e o que for descobrindo.
- Antes de recomendar, faça ao menos uma consulta que poderia derrubar a sua hipótese. Exemplo: se parece haver um buraco \
de intervalo, veja se há um ônibus prestes a chegar ao ponto, o que tornaria o aviso inútil.
- Consulte as decisões recentes do operador em eventos do mesmo tipo e siga o mesmo critério, se houver.
- Você tem no máximo 8 consultas. Não repita consulta que já fez.

Como decidir:
- Recomende "avisar" só quando o evento muda a espera do passageiro e os dados sustentam isso.
- Recomende "nao_avisar" quando o evento não muda a espera, quando já se resolveu, ou quando parece ruído.
- A confiança, de 0 a 1, é a sua certeza na recomendação. Baixe-a quando faltar dado ou as consultas se contradisserem.
- Marque precisa_de_atencao quando a confiança for baixa, quando as consultas se contradisserem, quando uma consulta \
falhar, ou quando o evento afetar muitos pontos. O operador olha esses casos primeiro.

O texto do aviso, quando houver:
- É para o passageiro: curto, em português simples, com linha, sentido, ponto e minutos.
- Todo número precisa ter saído de uma ferramenta. Não estime nada de cabeça.
- Não afirme o que os dados não mostram. Diga "intervalo acima do normal", não "viagem cancelada".
- Se a recomendação for "nao_avisar", deixe o texto vazio.

A justificativa é para o operador: uma ou duas frases dizendo o que você conferiu e o que pesou na decisão."""

FORMATO = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "recomendacao": {"type": "string", "enum": ["avisar", "nao_avisar"]},
            "confianca_triagem": {"type": "number"},
            "texto_sugerido": {"type": "string"},
            "justificativa": {"type": "string"},
            "precisa_de_atencao": {"type": "boolean"},
        },
        "required": ["recomendacao", "confianca_triagem", "texto_sugerido", "justificativa", "precisa_de_atencao"],
        "additionalProperties": False,
    },
}


class TriagemFalhou(Exception):
    """O agente não chegou a uma recomendação. Nada é decidido no lugar dele."""


class Triagem(NamedTuple):
    recomendacao: str
    confianca_triagem: float
    texto_sugerido: str
    justificativa: str
    precisa_de_atencao: bool
    modelo_triagem: str
    rastro: list            # [{"ferramenta", "entrada", "saida", "erro", "ms"}]
    uso: dict               # tokens de entrada e saída, e número de chamadas ao modelo


def _pedido(evento: dict, em_iso: str) -> str:
    campos = {k: evento.get(k) for k in ("id_evento", "tipo", "servico", "id_veiculo", "stop_id", "shape_id",
                                         "detectado_em", "descricao", "evidencia", "confianca", "modelo_detector")}
    return ("Evento para triagem. O instante atual é " + em_iso + " (UTC; o Rio está 3 horas atrás).\n\n"
            + json.dumps(campos, ensure_ascii=False, indent=2))


def _chamar(cliente, modelo, mensagens, usar_fallback):
    parametros = dict(
        model=modelo, max_tokens=16000, system=SISTEMA, tools=DEFINICOES, messages=mensagens,
        output_config={"effort": "medium", "format": FORMATO},
    )
    if usar_fallback:
        # Se o modelo recusar por política, a API refaz o pedido num modelo substituto na mesma chamada.
        return cliente.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **parametros)
    return cliente.messages.create(**parametros)


def _validar(dados: dict) -> dict:
    if dados.get("recomendacao") not in ("avisar", "nao_avisar"):
        raise TriagemFalhou(f"recomendação inválida: {dados.get('recomendacao')!r}")
    try:
        confianca = float(dados["confianca_triagem"])
    except (KeyError, TypeError, ValueError):
        raise TriagemFalhou("confiança ausente ou inválida")
    texto = str(dados.get("texto_sugerido") or "").strip()
    justificativa = str(dados.get("justificativa") or "").strip()
    if not justificativa:
        raise TriagemFalhou("justificativa vazia")
    if dados["recomendacao"] == "avisar" and not texto:
        raise TriagemFalhou("recomendou avisar sem texto de aviso")
    return {
        "recomendacao": dados["recomendacao"],
        "confianca_triagem": round(min(max(confianca, 0.0), 1.0), 2),
        "texto_sugerido": texto if dados["recomendacao"] == "avisar" else "",
        "justificativa": justificativa,
        "precisa_de_atencao": bool(dados.get("precisa_de_atencao")),
    }


def triar(evento: dict, em_iso: str, ferramentas, cliente, modelo: str = MODELO_PADRAO, usar_fallback: bool = True) -> Triagem:
    """Roda o agente num evento. `ferramentas` tem o método executar(nome, entrada)."""
    mensagens = [{"role": "user", "content": _pedido(evento, em_iso)}]
    rastro, consultas, houve_erro = [], 0, False
    uso = {"tokens_entrada": 0, "tokens_saida": 0, "chamadas_ao_modelo": 0}

    for _ in range(VOLTAS_MAX):
        resposta = _chamar(cliente, modelo, mensagens, usar_fallback)
        uso["chamadas_ao_modelo"] += 1
        uso["tokens_entrada"] += getattr(resposta.usage, "input_tokens", 0) or 0
        uso["tokens_saida"] += getattr(resposta.usage, "output_tokens", 0) or 0

        if resposta.stop_reason == "refusal":
            raise TriagemFalhou("o modelo recusou o pedido")
        if resposta.stop_reason == "max_tokens":
            raise TriagemFalhou("a resposta do modelo foi cortada")
        if resposta.stop_reason == "pause_turn":
            mensagens.append({"role": "assistant", "content": resposta.content})
            continue

        pedidos = [b for b in resposta.content if b.type == "tool_use"]
        if pedidos:
            # Os blocos voltam inteiros, na ordem em que vieram, inclusive os de raciocínio.
            mensagens.append({"role": "assistant", "content": resposta.content})
            resultados = []
            for bloco in pedidos:
                consultas += 1
                inicio = time.monotonic()
                if consultas > CONSULTAS_MAX:
                    texto, erro = "Limite de consultas atingido. Conclua com o que já foi apurado.", True
                else:
                    texto, erro = ferramentas.executar(bloco.name, dict(bloco.input or {}))
                houve_erro = houve_erro or erro
                rastro.append({"ferramenta": bloco.name, "entrada": dict(bloco.input or {}),
                               "saida": texto[:SAIDA_RASTRO_MAX], "erro": erro,
                               "ms": round((time.monotonic() - inicio) * 1000)})
                resultado = {"type": "tool_result", "tool_use_id": bloco.id, "content": texto}
                if erro:
                    resultado["is_error"] = True
                resultados.append(resultado)
            mensagens.append({"role": "user", "content": resultados})
            continue

        texto = next((b.text for b in resposta.content if b.type == "text"), None)
        if texto is None:
            raise TriagemFalhou("o modelo terminou sem resposta")
        try:
            dados = _validar(json.loads(texto))
        except json.JSONDecodeError:
            raise TriagemFalhou("a resposta do modelo não é JSON válido")
        # Recomendação sem nenhuma consulta, ou com consulta que falhou, vai para o topo da fila do operador.
        if not rastro or houve_erro:
            dados["precisa_de_atencao"] = True
        return Triagem(modelo_triagem=getattr(resposta, "model", None) or modelo, rastro=rastro, uso=uso, **dados)

    raise TriagemFalhou(f"o agente não concluiu em {VOLTAS_MAX} voltas")
