"""Onde o veículo está no traçado e quais pontos vêm à frente."""
PONTOS_A_FRENTE = 15
# Mais longe que isso do traçado, a posição não diz em que trecho o veículo está.
FORA_MAX_M = 60.0
# Quantos registros recentes acompanhar para firmar a posição.
ACOMPANHAR = 40
# Um ponto só conta como "à frente" se estiver a mais que isso da posição.
MARGEM_M = 30.0


def localizar(roteiro, registros, fora_max_m: float = FORA_MAX_M):
    """Posição do último registro no traçado que o veículo informou.

    Acompanha os últimos registros com o mesmo traçado, para a posição não
    saltar em traçados que se sobrepõem. Devolve (tracado, metros percorridos,
    distância ao traçado), ou None quando não há registro, o traçado é
    desconhecido ou o último registro está fora dele.
    """
    if not registros:
        return None
    shape_id = registros[-1].shape_id
    tracado = roteiro.tracados.get(shape_id)
    if tracado is None:
        return None
    inicio = len(registros)
    while inicio > 0 and registros[inicio - 1].shape_id == shape_id:
        inicio -= 1
    posicao, fora = None, None
    for r in registros[inicio:][-ACOMPANHAR:]:
        projecao = tracado.projetar_seguindo(r.lat, r.lon, posicao, fora_max_m=fora_max_m)
        fora = None if projecao is None else projecao[1]
        if fora is not None and fora <= fora_max_m:
            posicao = projecao[0]
    if posicao is None or fora is None or fora > fora_max_m:
        return None
    return tracado, posicao, fora


def proximos_pontos(tracado, percorrido: float, quantos: int = PONTOS_A_FRENTE):
    """Os próximos pontos à frente, em ordem de trajeto e sem repetir ponto."""
    pontos = []
    for i, dist in enumerate(tracado.dist):
        if dist > percorrido + MARGEM_M and tracado.stop_ids[i] not in pontos:
            pontos.append(tracado.stop_ids[i])
            if len(pontos) == quantos:
                break
    return pontos


def pontos_ate(tracado, percorrido: float, stop_id: str, maximo: int = 80):
    """Os pontos entre a posição do veículo e a próxima passagem por stop_id, inclusive.

    Devolve None se o ponto não está à frente no traçado ou está longe demais.
    """
    for alvo in tracado.indices.get(stop_id, ()):
        if tracado.dist[alvo] > percorrido + MARGEM_M:
            primeiro = next(i for i, dist in enumerate(tracado.dist) if dist > percorrido + MARGEM_M)
            if alvo - primeiro + 1 > maximo:
                return None
            return tracado.stop_ids[primeiro:alvo + 1]
    return None
