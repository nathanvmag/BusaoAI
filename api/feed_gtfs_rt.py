"""O feed GTFS-realtime que o Busão AÍ publica: Vehicle Positions, Trip Updates e Service Alerts.

A Prefeitura já publica a posição dos ônibus em GTFS-realtime, mas não publica a
previsão de chegada nem os alertas da operação. O Desafio 10 do Desafio Rio 2025
pede os três componentes, para que aplicativos como Google Maps e Moovit mostrem
o que está acontecendo de verdade. Este módulo monta os três com os mesmos dados
e a mesma conta do resto do serviço:

- Vehicle Positions: o último GPS de cada ônibus, com a linha (route_id), o
  sentido (direction_id) e o próximo ponto, quando ele está num traçado conhecido.
- Trip Updates: para cada ônibus localizado num traçado, a chegada prevista nos
  próximos pontos. É a previsão da API e dos CSVs (Previsor.prever_grupo).
- Service Alerts: só os avisos que um operador aprovou. Nada vai do agente direto
  para o feed.

Posições e chegadas são um retrato do instante `em`, que anda em passos de 30 s,
como pede o desafio, e ficam em cache por passo, porque varrem a frota inteira.
Os alertas não esperam o passo: um aviso aparece assim que o operador decide.

Limite conhecido: o replay não traz trip_id. Ao vivo, o trip_id é o que o feed da
Prefeitura informou para o veículo, repassado como veio. Sem trip_id, a viagem é
identificada pela linha, pelo sentido e pelo veículo.
"""
import threading
from collections import OrderedDict

from google.transit import gtfs_realtime_pb2 as rt

from nucleo.posicoes import JANELA_S
from nucleo.tempo import epoch
from nucleo.trajeto import MARGEM_M, PONTOS_A_FRENTE, localizar

from . import fonte as chave_da_fonte
from .servico import RECENTE_S

PASSO_S = 30
# Um aviso aprovado fica no feed por uma hora a partir da decisão do operador.
VALIDADE_DO_ALERTA_S = 3600

EFEITO = {
    "desvio": rt.Alert.DETOUR,
    "atraso": rt.Alert.SIGNIFICANT_DELAYS,
    "buraco": rt.Alert.SIGNIFICANT_DELAYS,
    "comboio": rt.Alert.OTHER_EFFECT,
}


def no_passo(em: float) -> float:
    """O instante do feed: `em` arredondado para baixo, em passos de 30 s."""
    return em - em % PASSO_S


def _cabecalho(feed, em: float):
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.incrementality = rt.FeedHeader.FULL_DATASET
    feed.header.timestamp = int(em)


def _proximos(tracado, percorrido: float, quantos: int):
    """Posições no traçado dos próximos pontos, sem repetir ponto. São os pontos de trajeto.proximos_pontos."""
    indices, vistos = [], set()
    for i, dist in enumerate(tracado.dist):
        stop_id = tracado.stop_ids[i]
        if dist > percorrido + MARGEM_M and stop_id not in vistos:
            vistos.add(stop_id)
            indices.append(i)
            if len(indices) == quantos:
                break
    return indices


def _viagem(descritor, tracado, trip_id):
    if trip_id:
        descritor.trip_id = trip_id
    if tracado.route_id:
        descritor.route_id = tracado.route_id
    if tracado.direction_id is not None:
        descritor.direction_id = int(tracado.direction_id)


def _route_id(roteiro, servico: str) -> str:
    for shape_id in roteiro.por_servico.get(servico, ()):
        if roteiro.tracados[shape_id].route_id:
            return roteiro.tracados[shape_id].route_id
    return ""


def posicoes_dos_veiculos(servico, em: float):
    """Vehicle Positions: o último GPS de cada ônibus com sinal nos 5 minutos antes de `em`."""
    feed = rt.FeedMessage()
    _cabecalho(feed, em)
    gps = servico.gps(em)
    for veiculo, r in gps.frota_ativa(em, recente_s=RECENTE_S).items():
        entidade = feed.entity.add()
        entidade.id = veiculo
        v = entidade.vehicle
        v.vehicle.id = veiculo
        v.position.latitude = r.lat
        v.position.longitude = r.lon
        v.timestamp = int(r.t)
        local = localizar(servico.roteiro, [r])
        if local is not None:
            tracado, percorrido, _ = local
            _viagem(v.trip, tracado, gps.viagem(veiculo, em))
            proximo = _proximos(tracado, percorrido, 1)
            if proximo:
                v.stop_id = tracado.stop_ids[proximo[0]]
                v.current_stop_sequence = tracado.seqs[proximo[0]]
                v.current_status = rt.VehiclePosition.IN_TRANSIT_TO
        else:
            route_id = _route_id(servico.roteiro, r.servico)
            if route_id:
                v.trip.route_id = route_id
    return feed


def chegadas_previstas(servico, em: float, pontos_a_frente: int = PONTOS_A_FRENTE):
    """Trip Updates: a chegada prevista nos próximos pontos de cada ônibus localizado num traçado."""
    feed = rt.FeedMessage()
    _cabecalho(feed, em)
    gps = servico.gps(em)
    ultimos = gps.frota_ativa(em, recente_s=RECENTE_S)
    candidatos = [v for v, r in ultimos.items() if r.shape_id in servico.roteiro.tracados]
    memoria = gps.em_memoria(candidatos, em - JANELA_S, em)
    for veiculo in candidatos:
        registros = memoria.disponiveis(veiculo, em)
        local = localizar(servico.roteiro, [r for r in registros if em - r.t <= RECENTE_S])
        if local is None:
            continue
        tracado, percorrido, _ = local
        indices = _proximos(tracado, percorrido, pontos_a_frente)
        if not indices:
            continue
        previsoes = servico.previsor.prever_grupo(em, registros, [tracado.stop_ids[i] for i in indices])
        entidade = feed.entity.add()
        entidade.id = veiculo
        atualizacao = entidade.trip_update
        _viagem(atualizacao.trip, tracado, gps.viagem(veiculo, em))
        atualizacao.vehicle.id = veiculo
        atualizacao.timestamp = int(registros[-1].t)
        for i, previsao in zip(indices, previsoes):
            parada = atualizacao.stop_time_update.add()
            parada.stop_sequence = tracado.seqs[i]
            parada.stop_id = tracado.stop_ids[i]
            parada.arrival.time = int(round(previsao.chegada))
    return feed


def alertas(avisos, registro, roteiro, em: float, validade_s: float = VALIDADE_DO_ALERTA_S):
    """Service Alerts: os avisos aprovados por um operador que estão valendo em `em`.

    O aviso passa a valer quando o operador decide, no relógio do serviço (o simulado no
    replay), e vale por `validade_s`.
    """
    feed = rt.FeedMessage()
    _cabecalho(feed, em)
    for aviso in avisos.publicados():
        triagem = registro.triagem(aviso["id_evento"])
        if triagem is None or not triagem.get("decisao"):
            continue
        inicio = epoch(triagem["decisao"]["decidido_em"])
        if not inicio <= em < inicio + validade_s:
            continue
        entidade = feed.entity.add()
        entidade.id = aviso["id_evento"]
        alerta = entidade.alert
        periodo = alerta.active_period.add()
        periodo.start, periodo.end = int(inicio), int(inicio + validade_s)
        selecao = alerta.informed_entity.add()
        route_id = _route_id(roteiro, aviso["servico"])
        if route_id:
            selecao.route_id = route_id
        else:
            selecao.agency_id = "SMTR"
        alerta.cause = rt.Alert.UNKNOWN_CAUSE
        alerta.effect = EFEITO.get(triagem.get("tipo"), rt.Alert.UNKNOWN_EFFECT)
        _texto(alerta.header_text, f"Linha {aviso['servico']}: aviso da operação")
        _texto(alerta.description_text, aviso["texto"])
    return feed


def _texto(traduzido, texto: str):
    traducao = traduzido.translation.add()
    traducao.text = texto
    traducao.language = "pt-BR"


class _Cache:
    """Os últimos feeds montados, por tipo, fonte, serviço e passo. Ao vivo, cada passo é montado uma vez só."""

    def __init__(self, tamanho: int = 16):
        self.tamanho = tamanho
        self._itens = OrderedDict()
        self._trava = threading.Lock()

    def obter(self, chave, montar):
        with self._trava:
            if chave in self._itens:
                self._itens.move_to_end(chave)
                return self._itens[chave]
        feed = montar()
        with self._trava:
            self._itens[chave] = feed
            while len(self._itens) > self.tamanho:
                self._itens.popitem(last=False)
        return feed

    def limpar(self):
        with self._trava:
            self._itens.clear()


cache = _Cache()


def em_cache(tipo: str, servico, em: float):
    """Vehicle Positions ou Trip Updates, montados uma vez por passo."""
    montar = {"posicoes": posicoes_dos_veiculos, "chegadas": chegadas_previstas}[tipo]
    chave = (tipo, chave_da_fonte.atual(), id(servico), em)
    return cache.obter(chave, lambda: montar(servico, em))
