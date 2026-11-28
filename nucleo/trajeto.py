"""Onde o veículo está no traçado e quais pontos vêm à frente."""
PONTOS_A_FRENTE = 15
# Mais longe que isso do traçado, a posição não diz em que trecho o veículo está.
FORA_MAX_M = 60.0


def localizar(roteiro, registros, fora_max_m: float = FORA_MAX_M):
    """Posição do último registro no traçado que o veículo informou.

    Devolve (tracado, metros percorridos, distância ao traçado), ou None quando
    não há registro, o traçado é desconhecido ou o veículo está fora dele.
    """
    if not registros:
        return None
    ultimo = registros[-1]
    tracado = roteiro.tracados.get(ultimo.shape_id)
    if tracado is None:
        return None
    projecao = tracado.projetar(ultimo.lat, ultimo.lon)
    if projecao is None or projecao[1] > fora_max_m:
        return None
    return tracado, projecao[0], projecao[1]


def proximos_pontos(tracado, percorrido: float, quantos: int = PONTOS_A_FRENTE):
    """Os próximos pontos à frente, em ordem de trajeto e sem repetir ponto."""
    pontos = []
    for i, dist in enumerate(tracado.dist):
        if dist > percorrido and tracado.stop_ids[i] not in pontos:
            pontos.append(tracado.stop_ids[i])
            if len(pontos) == quantos:
                break
    return pontos


def pontos_ate(tracado, percorrido: float, stop_id: str, maximo: int = 80):
    """Os pontos entre a posição do veículo e a próxima passagem por stop_id, inclusive.

    Devolve None se o ponto não está à frente no traçado ou está longe demais.
    """
    for alvo in tracado.indices.get(stop_id, ()):
        if tracado.dist[alvo] > percorrido:
            primeiro = next(i for i, dist in enumerate(tracado.dist) if dist > percorrido)
            if alvo - primeiro + 1 > maximo:
                return None
            return tracado.stop_ids[primeiro:alvo + 1]
    return None
