"""Detector de eventos por regras (Nível 2 do desafio).

Todo evento é um candidato, com evidência e grau de confiança. Os dados não
trazem viagem cancelada nem desvio confirmado pela SMTR, e a falta de passagem
não prova que o ônibus não passou.

Regras, com as definições que a organização usa nos guias dos exemplos:
  comboio   dois veículos passam no mesmo ponto com menos de 2 minutos de diferença
  buraco    intervalo no ponto maior que o dobro da mediana da janela
  desvio    veículo que estava no traçado, saiu e ficou a mais de 300 m dele por 3 minutos ou mais
  atraso    veículo levou bem mais que o tempo típico no pedaço que acabou de percorrer

"Viagem que não saiu" não é detectada: exigiria confirmar uma ausência, e os
dados não permitem.
"""
import hashlib
import statistics
from collections import defaultdict
from typing import NamedTuple

from .passagens import passagens
from .tempo import iso

COMBOIO_MAX_S = 120.0
BURACO_FATOR = 2.0
PASSAGENS_MIN = 4

DESVIO_MIN_M = 300.0
DESVIO_MIN_S = 180.0
DESVIO_MIN_REGISTROS = 4
DESVIO_LONGE_M = 3000.0        # tão longe que parece traçado errado ou garagem

ATRASO_JANELA_S = 900.0
ATRASO_TIPICO_MIN_S = 240.0
ATRASO_MIN_S = 300.0
ATRASO_RAZAO = 1.5
ATRASO_MARGEM_TERMINAL_M = 500.0
ATRASO_AVANCO_MIN_M = 500.0

MODELO_INTERVALO = "regra-intervalo-v1"
MODELO_DESVIO = "regra-distancia-ao-tracado-v1"
MODELO_ATRASO = "regra-ritmo-v1"


class Evento(NamedTuple):
    id_evento: str
    detectado_em: float
    tipo: str
    servico: str
    id_veiculo: str
    stop_id: str
    descricao: str
    evidencia: str
    confianca: float
    modelo_detector: str
    shape_id: str = ""


COLUNAS_CSV = ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id",
               "descricao", "evidencia", "confianca", "modelo_detector"]


def _id(*partes) -> str:
    return "ev-" + hashlib.sha1("|".join(str(p) for p in partes).encode()).hexdigest()[:10]


def _min(segundos: float) -> str:
    return f"{segundos / 60:.0f} min" if segundos >= 600 else f"{segundos / 60:.1f} min".replace(".", ",")


def _hora(t: float) -> str:
    return iso(t)[11:19] + "Z"


def intervalos_no_ponto(passagens_do_tracado, indice):
    """Passagens num ponto, em ordem, com o intervalo desde a anterior."""
    no_ponto = sorted((p for p in passagens_do_tracado if p.indice == indice), key=lambda p: p.t)
    return [(p, None if i == 0 else p.t - no_ponto[i - 1].t) for i, p in enumerate(no_ponto)]


def ponto_de_medicao(passagens_do_tracado):
    """O ponto com mais passagens no traçado; no empate, o primeiro do trajeto."""
    contagem = defaultdict(int)
    for p in passagens_do_tracado:
        contagem[p.indice] += 1
    if not contagem:
        return None
    return min(contagem, key=lambda i: (-contagem[i], i))


def resumo_de_intervalos(roteiro, servico, por_veiculo):
    """Por traçado da linha: ponto de medição, passagens, mediana, comboios e buracos."""
    todas = passagens(roteiro, por_veiculo)
    saida = []
    for shape_id in roteiro.por_servico.get(servico, ()):
        do_tracado = [p for p in todas if p.shape_id == shape_id]
        indice = ponto_de_medicao(do_tracado)
        if indice is None:
            continue
        tracado = roteiro.tracados[shape_id]
        serie = intervalos_no_ponto(do_tracado, indice)
        valores = [h for _, h in serie if h is not None]
        mediana = statistics.median(valores) if valores else None
        saida.append({
            "shape_id": shape_id, "destino": tracado.destino, "indice": indice,
            "stop_id": tracado.stop_ids[indice], "stop_name": tracado.nomes[indice],
            "passagens": len(serie), "mediana_s": mediana,
            "comboios": sum(1 for h in valores if h < COMBOIO_MAX_S),
            "buracos": sum(1 for h in valores if mediana and h > BURACO_FATOR * mediana),
            "maior_s": max(valores) if valores else None,
            "serie": serie,
        })
    return saida


def _eventos_de_intervalo(roteiro, servico, por_veiculo, em):
    eventos = []
    for r in resumo_de_intervalos(roteiro, servico, por_veiculo):
        if r["passagens"] < PASSAGENS_MIN or not r["mediana_s"]:
            continue
        mediana, serie = r["mediana_s"], r["serie"]
        local = f"no ponto {r['stop_name']}, sentido {r['destino']}"
        for k in range(1, len(serie)):
            atual, intervalo = serie[k]
            anterior = serie[k - 1][0]
            if intervalo < COMBOIO_MAX_S and atual.id_veiculo != anterior.id_veiculo:
                eventos.append(Evento(
                    _id("comboio", servico, r["shape_id"], r["stop_id"], atual.id_veiculo, round(atual.t)),
                    atual.t, "comboio", servico, atual.id_veiculo, r["stop_id"],
                    f"Dois veículos da linha {servico} com {intervalo:.0f} s de diferença {local}. "
                    f"A mediana da janela é {_min(mediana)}.",
                    f"passagens de {anterior.id_veiculo} às {_hora(anterior.t)} e de {atual.id_veiculo} às {_hora(atual.t)} neste ponto",
                    round(0.55 + 0.30 * (1 - intervalo / COMBOIO_MAX_S), 2), MODELO_INTERVALO, r["shape_id"]))
            elif intervalo > BURACO_FATOR * mediana:
                eventos.append(Evento(
                    _id("buraco", servico, r["shape_id"], r["stop_id"], round(anterior.t)),
                    anterior.t + BURACO_FATOR * mediana, "buraco", servico, "", r["stop_id"],
                    f"Intervalo de {_min(intervalo)} {local}. A mediana da janela é {_min(mediana)}.",
                    f"passagens de {anterior.id_veiculo} às {_hora(anterior.t)} e de {atual.id_veiculo} às {_hora(atual.t)} neste ponto; "
                    f"{r['passagens']} passagens na janela",
                    _confianca_buraco(intervalo / mediana, r["passagens"]), MODELO_INTERVALO, r["shape_id"]))
        # Buraco ainda aberto: ninguém passou desde a última passagem.
        ultima = serie[-1][0]
        aberto = em - ultima.t
        if aberto > BURACO_FATOR * mediana:
            eventos.append(Evento(
                _id("buraco", servico, r["shape_id"], r["stop_id"], round(ultima.t)),
                ultima.t + BURACO_FATOR * mediana, "buraco", servico, "", r["stop_id"],
                f"Nenhum veículo há {_min(aberto)} {local}. A mediana da janela é {_min(mediana)}.",
                f"última passagem de {ultima.id_veiculo} às {_hora(ultima.t)} neste ponto; {r['passagens']} passagens na janela; "
                f"veículos sem traçado não entram nesta conta",
                _confianca_buraco(aberto / mediana, r["passagens"]), MODELO_INTERVALO, r["shape_id"]))
    return eventos


def _confianca_buraco(razao: float, n_passagens: int) -> float:
    base = 0.45 + min(0.25, 0.10 * (razao - BURACO_FATOR))
    return round(min(0.85, base + min(0.15, 0.015 * n_passagens)), 2)


def _eventos_de_desvio(roteiro, servico, por_veiculo):
    """Veículo que estava no traçado, saiu dele e ficou longe por alguns minutos.

    Quem nunca esteve no traçado na janela fica de fora: costuma ser traçado
    informado errado ou deslocamento de garagem, não desvio de itinerário.
    """
    eventos = []
    for veiculo, registros in por_veiculo.items():
        fora = []                   # sequência atual de registros longe do traçado
        saiu_em = None              # metros no traçado onde o veículo estava antes de sair
        pendente = None             # desvio já longo o bastante, esperando saber se o veículo voltou

        def emitir(voltou: bool):
            nonlocal pendente
            if pendente is None:
                return
            seq, origem = pendente
            distancias = sorted(d for _, d, _ in seq)
            mediana = distancias[len(distancias) // 2]
            duracao = seq[-1][0] - seq[0][0]
            shape_id = seq[0][2]
            tracado = roteiro.tracados[shape_id]
            proximo = next((i for i, d in enumerate(tracado.dist) if d > origem), None)
            confianca = 0.45 + min(0.15, 0.03 * (duracao / 60 - 3)) + (0.15 if voltou else 0.0)
            desfecho = "Depois voltou ao traçado." if voltou else "Não voltou ao traçado até o fim da janela."
            eventos.append(Evento(
                _id("desvio", servico, shape_id, veiculo, round(seq[0][0])),
                seq[0][0] + DESVIO_MIN_S, "desvio", servico, veiculo,
                tracado.stop_ids[proximo] if proximo is not None else "",
                f"Veículo saiu do traçado sentido {tracado.destino} e ficou a {mediana:.0f} m dele por {_min(duracao)}. {desfecho}",
                f"{len(seq)} registros de {veiculo} entre {_hora(seq[0][0])} e {_hora(seq[-1][0])}, todos a mais de "
                f"{DESVIO_MIN_M:.0f} m do traçado {shape_id}; antes disso estava a {origem:.0f} m do início dele",
                round(min(confianca, 0.80), 2), MODELO_DESVIO, shape_id))
            pendente = None

        def fechar(voltou: bool):
            nonlocal fora, pendente
            if (saiu_em is not None and len(fora) >= DESVIO_MIN_REGISTROS
                    and fora[-1][0] - fora[0][0] >= DESVIO_MIN_S
                    and sorted(d for _, d, _ in fora)[len(fora) // 2] < DESVIO_LONGE_M):
                pendente = (fora, saiu_em)
                emitir(voltou)
            fora = []

        posicao = None
        for r in registros:
            tracado = roteiro.tracados.get(r.shape_id)
            if tracado is None or (fora and fora[-1][2] != r.shape_id):
                fechar(False)
                saiu_em, posicao = None, None
                if tracado is None:
                    continue
            projecao = tracado.projetar_seguindo(r.lat, r.lon, posicao)
            if projecao is None:
                continue
            if projecao[1] > DESVIO_MIN_M:
                fora.append((r.t, projecao[1], r.shape_id))
            elif projecao[1] <= 60.0:
                fechar(True)
                saiu_em = posicao = projecao[0]
        fechar(False)
    return eventos


def _eventos_de_atraso(roteiro, servico, por_veiculo, em):
    eventos = []
    for veiculo, registros in por_veiculo.items():
        if not registros or em - registros[-1].t > 300:
            continue
        ultimo = registros[-1]
        tracado = roteiro.tracados.get(ultimo.shape_id)
        if tracado is None:
            continue
        fim = tracado.projetar(ultimo.lat, ultimo.lon)
        if fim is None or fim[1] > 60:
            continue
        for r in registros:
            if ultimo.t - r.t > ATRASO_JANELA_S or r.shape_id != ultimo.shape_id:
                continue
            inicio = tracado.projetar(r.lat, r.lon)
            if inicio is None or inicio[1] > 60 or inicio[0] >= fim[0]:
                break
            # No terminal o ônibus espera a hora de sair: isso não é atraso em rota.
            if inicio[0] < ATRASO_MARGEM_TERMINAL_M or fim[0] - inicio[0] < ATRASO_AVANCO_MIN_M:
                break
            tipico = tracado.tempo_ate(fim[0]) - tracado.tempo_ate(inicio[0])
            levou = ultimo.t - r.t
            if tipico >= ATRASO_TIPICO_MIN_S and levou - tipico >= ATRASO_MIN_S and levou / tipico >= ATRASO_RAZAO:
                proximo = next((i for i, d in enumerate(tracado.dist) if d > fim[0]), None)
                eventos.append(Evento(
                    _id("atraso", servico, ultimo.shape_id, veiculo, round(r.t)),
                    ultimo.t, "atraso", servico, veiculo, tracado.stop_ids[proximo] if proximo is not None else "",
                    f"Veículo levou {_min(levou)} num pedaço de {fim[0] - inicio[0]:.0f} m que costuma levar {_min(tipico)}, "
                    f"sentido {tracado.destino}. Atraso de {_min(levou - tipico)}.",
                    f"registros de {veiculo} às {_hora(r.t)} (a {inicio[0]:.0f} m do início do traçado) e às {_hora(ultimo.t)} (a {fim[0]:.0f} m)",
                    round(min(0.80, 0.50 + 0.20 * (levou / tipico - ATRASO_RAZAO)), 2), MODELO_ATRASO, ultimo.shape_id))
            break
    return eventos


def detectar(roteiro, servico: str, por_veiculo: dict, em: float):
    """Eventos candidatos de uma linha, com o que se sabia no instante `em`.

    `por_veiculo` traz só registros disponíveis em `em`, da linha, na janela escolhida.
    """
    eventos = (_eventos_de_intervalo(roteiro, servico, por_veiculo, em)
               + _eventos_de_desvio(roteiro, servico, por_veiculo)
               + _eventos_de_atraso(roteiro, servico, por_veiculo, em))
    unicos = {}
    for e in eventos:
        unicos.setdefault(e.id_evento, e)
    return sorted(unicos.values(), key=lambda e: (e.detectado_em, e.id_evento))


def para_csv(evento: Evento):
    return [evento.id_evento, iso(evento.detectado_em), evento.tipo, evento.servico, evento.id_veiculo,
            evento.stop_id, evento.descricao, evento.evidencia, f"{evento.confianca:.2f}", evento.modelo_detector]
