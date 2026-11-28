"""Atualizações automáticas das linhas acompanhadas num ponto, no simulador.

Quando a conversa passa a acompanhar uma linha num ponto, o relógio simulado dela
começa a andar (1x, 2x, 5x ou 10x). A cada 2 minutos desse relógio, a pessoa recebe
a previsão de chegada da linha no ponto.

É informação, como a resposta a "quando passa?": não passa pelo operador e não usa
o modelo de linguagem. O texto sai direto da previsão. Alertas de problema na linha
continuam passando pelo operador (ver avisos.py).

As mensagens automáticas só valem para o simulador, onde a pessoa escolhe o sábado e a velocidade.
No WhatsApp, o relógio da conversa anda do mesmo jeito, mas a previsão não vira mensagem
(uma a cada 2 minutos seria spam): ela fica atualizando na página do mapa da pessoa.
"""
import logging
import threading
import time

from . import agente_passageiro, assinaturas, ferramentas, fonte

log = logging.getLogger("uvicorn.error")

INTERVALO_SIM_S = 120          # de quanto em quanto tempo simulado sai uma atualização
PASSO_REAL_S = 1.0             # de quanto em quanto tempo de verdade o laço confere

_laco = None
_trava = threading.Lock()


def _mais_recentes(chegadas):
    vistos, saida = set(), []
    for c in chegadas:
        if c["horario"] not in vistos:
            vistos.add(c["horario"])
            saida.append(c)
    return saida


def texto_da_previsao(linha: str, stop_id: str, em: float) -> str:
    """Uma linha de texto com a próxima chegada, calculada no início do minuto simulado de `em`.

    O início do minuto é o mesmo instante que o agente usa: o GPS recebido no próprio minuto
    só passa a valer no minuto seguinte, e os dois veem os mesmos ônibus.
    """
    em = em - em % 60
    marca = ferramentas.INSTANTE_DA_CONVERSA.set(em)
    try:
        r = ferramentas.proximos_onibus(stop_id, linha)
    finally:
        ferramentas.INSTANTE_DA_CONVERSA.reset(marca)
    hora = ferramentas.hora_local(em)
    chegadas = _mais_recentes(r["chegadas"])
    if not chegadas:
        return f"🕐 {hora} · *{linha}* no ponto {r['ponto']}: nenhum ônibus a caminho agora."
    primeira = chegadas[0]
    minutos = round(primeira["chega_em_min"])
    quando = "chegando agora" if minutos <= 0 else f"*{primeira['horario']}* (em {minutos} min)"
    depois = ", depois " + " e ".join(c["horario"] for c in chegadas[1:3]) if len(chegadas) > 1 else ""
    return f"🕐 {hora} · *{linha}* no ponto {r['ponto']}: {quando}{depois}"


def passo(agora_real: float = None) -> int:
    """Uma rodada: manda as atualizações que venceram. Devolve quantas mandou."""
    if fonte.ao_vivo():
        return 0                               # ao vivo não há relógio simulado andando
    agora_real = time.time() if agora_real is None else agora_real
    enviadas = 0
    with agente_passageiro._trava_global:
        andando = [(cid, c) for cid, c in agente_passageiro._conversas.items() if c.relogio is not None]
    for cid, c in andando:
        r = c.relogio
        if r is None or c.trava.locked():      # o agente ainda está respondendo: a atualização vem depois da resposta
            continue
        agora_sim = agente_passageiro.instante(c, agora_real)
        no_whatsapp = cid.startswith("wa:")
        if agora_sim >= c.fim:
            agente_passageiro.parar_relogio(cid, agora_real)
            if no_whatsapp:
                continue
            agente_passageiro.anotar_atualizacao(
                cid, f"🏁 {ferramentas.hora_local(c.fim)} · Acabou o GPS deste sábado no replay. "
                     "Para continuar, abra uma conversa nova e escolha um dia.")
            continue
        if r["ultima_atualizacao"] is not None and agora_sim - r["ultima_atualizacao"] < INTERVALO_SIM_S:
            continue
        r["ultima_atualizacao"] = agora_sim
        if no_whatsapp:
            continue                           # no WhatsApp a previsão aparece no mapa, não em mensagem
        do_dia = agente_passageiro.linhas_do_dia(c.dia)
        for a in assinaturas.obter_assinaturas().listar(cid):
            if not a["stop_id"] or (do_dia is not None and a["servico"] not in do_dia):
                continue                       # sem ponto, ou linha que este sábado do replay não tem
            try:
                texto = texto_da_previsao(a["servico"], a["stop_id"], agora_sim)
            except Exception:                  # uma linha com problema não para as outras
                log.exception("Falha na atualização da linha %s para %s", a["servico"], cid[-6:])
                continue
            agente_passageiro.anotar_atualizacao(cid, texto, em_sim=agora_sim)
            enviadas += 1
    return enviadas


def _rodar():
    while True:
        try:
            passo()
        except Exception:
            log.exception("Falha no laço de atualizações")
        time.sleep(PASSO_REAL_S)


def garantir_rodando() -> None:
    """Sobe o laço em segundo plano na primeira vez que um relógio começa a andar."""
    global _laco
    with _trava:
        if _laco is None or not _laco.is_alive():
            _laco = threading.Thread(target=_rodar, name="atualizacoes", daemon=True)
            _laco.start()
