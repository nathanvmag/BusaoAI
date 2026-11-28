"""GPS ao vivo pelo GTFS-Realtime da Prefeitura, no formato dos arquivos da SMTR.

O feed de posições (vehicle-positions) traz, para cada ônibus, a posição, o
instante da medida, o trip_id, o route_id e o direction_id. Não traz a linha
(servico) nem o traçado (shape_id), que a previsão precisa. Os dois saem do
nosso próprio roteiro:

- servico: o route_id do feed é o mesmo do GTFS do roteiro (O0371AAA0A → 371).
- shape_id: pelo trip_id, quando ele está no GTFS estático (cerca de 40% dos
  ônibus); senão, pelo par route_id + direction_id, quando o roteiro tem um
  traçado só para ele (cerca de 99%). Quando os dois existem, concordam.

O resultado é uma lista de registros com os mesmos campos dos arquivos da
organização, então ler_gps, a previsão e as passagens não mudam.
"""
import urllib.error
import urllib.request
from datetime import datetime, timezone

import duckdb

URL = "https://dados.mobilidade.rio/gtfs/realtime/onibus/vehicle-positions"


def baixar(url: str = URL, etag: str = None, abrir=urllib.request.urlopen):
    """O feed, ou None quando não mudou desde `etag` (304). Devolve (conteúdo, etag)."""
    cabecalhos = {"User-Agent": "busao-buildersday/0.1"}
    if etag:
        cabecalhos["If-None-Match"] = etag
    pedido = urllib.request.Request(url, headers=cabecalhos)
    try:
        with abrir(pedido, timeout=30) as resposta:
            return resposta.read(), resposta.headers.get("ETag")
    except urllib.error.HTTPError as erro:
        if erro.code == 304:
            return None, etag
        raise


class Mapa:
    """De route_id, direction_id e trip_id do feed para servico e shape_id do roteiro."""

    def __init__(self, caminho_pontos, trips: dict | None = None):
        linhas = duckdb.execute(
            "select distinct route_id, servico, direction_id, shape_id from read_parquet(?)", [str(caminho_pontos)]
        ).fetchall()
        self.servico = {}
        por_sentido = {}
        self.tracados = set()
        for route_id, servico, direcao, shape_id in linhas:
            self.servico[route_id] = servico
            por_sentido.setdefault((route_id, int(direcao)), set()).add(shape_id)
            self.tracados.add(shape_id)
        self.unico = {chave: next(iter(s)) for chave, s in por_sentido.items() if len(s) == 1}
        self.trips = trips or {}

    def shape_id(self, trip_id: str, route_id: str, direcao: int | None) -> str:
        pela_viagem = self.trips.get(trip_id)
        if pela_viagem in self.tracados:
            return pela_viagem
        if direcao is None:
            return ""
        return self.unico.get((route_id, int(direcao)), "")


def ler_trips(caminho_zip) -> dict:
    """trip_id → shape_id do GTFS estático (o zip de dados.mobilidade.rio/gtfs/schedule)."""
    import io
    import zipfile

    with zipfile.ZipFile(caminho_zip) as z, z.open("trips.txt") as f:
        texto = io.TextIOWrapper(f, encoding="utf-8-sig")
        cabecalho = texto.readline().strip().split(",")
        i_trip, i_shape = cabecalho.index("trip_id"), cabecalho.index("shape_id")
        saida = {}
        for linha in texto:
            campos = linha.rstrip("\n").split(",")
            if len(campos) > max(i_trip, i_shape):
                saida[campos[i_trip]] = campos[i_shape]
        return saida


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def registros(conteudo: bytes, mapa: Mapa):
    """Decodifica o feed. Devolve (instante do feed em epoch, registros no formato da SMTR)."""
    from google.transit import gtfs_realtime_pb2

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(conteudo)
    saida = []
    for entidade in feed.entity:
        if not entidade.HasField("vehicle"):
            continue
        v = entidade.vehicle
        if not v.HasField("position") or not v.timestamp:
            continue
        viagem = v.trip
        direcao = viagem.direction_id if viagem.HasField("direction_id") else None
        saida.append({
            "id_veiculo": v.vehicle.id or entidade.id,
            "modo": "onibus",
            "servico": mapa.servico.get(viagem.route_id, ""),
            "sentido": direcao,
            "latitude": v.position.latitude,
            "longitude": v.position.longitude,
            "velocidade": round(v.position.speed * 3.6, 1) if v.position.HasField("speed") else None,  # m/s → km/h
            "route_id": viagem.route_id,
            "trip_id": viagem.trip_id,
            "shape_id": mapa.shape_id(viagem.trip_id, viagem.route_id, direcao),
            "direction_id": direcao,
            "datetime": _iso(v.timestamp),
        })
    return feed.header.timestamp, saida
