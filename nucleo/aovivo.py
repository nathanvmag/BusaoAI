"""Cliente da API de frota da SMTR, a fonte ao vivo dos mesmos dados dos arquivos.

A API devolve um minuto por consulta, em páginas de até 5.000 registros, e
aceita até 5 requisições por segundo. Os registros voltam no mesmo formato dos
arquivos da organização, então a leitura e a limpeza são as mesmas.
"""
import json
import time
import urllib.parse
import urllib.request

URL = "https://its.mobilidade.rio/v1/geolocalizacao/veiculos"
CAMPOS = ("id_veiculo", "modo", "servico", "sentido", "latitude", "longitude", "velocidade",
          "route_id", "trip_id", "shape_id", "direction_id", "datetime")
PAUSA_S = 0.3           # fica bem abaixo do limite de 5 requisições por segundo
PAGINAS_MAX = 40


def _consultar(parametros, tentativas=4, abrir=urllib.request.urlopen):
    alvo = URL + "?" + urllib.parse.urlencode(parametros)
    for i in range(tentativas):
        try:
            requisicao = urllib.request.Request(alvo, headers={"User-Agent": "busao-buildersday/0.1"})
            with abrir(requisicao, timeout=40) as resposta:
                return json.loads(resposta.read().decode("utf-8"))
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(2 * (i + 1))


def baixar_minuto(minuto_utc: str, consultar=_consultar, pausa_s: float = PAUSA_S):
    """Todos os registros recebidos num minuto. Devolve (registros, fornecedores com problema)."""
    registros, cursor, pendentes = [], None, set()
    for _ in range(PAGINAS_MAX):
        parametros = {"minuto_utc": minuto_utc, "limit": 5000}
        if cursor:
            parametros["cursor"] = cursor
        pagina = consultar(parametros)
        registros += [{campo: r.get(campo) for campo in CAMPOS} for r in pagina.get("data", [])]
        pendentes |= {nome for nome, estado in (pagina.get("providers_status") or {}).items() if estado != "ok"}
        cursor = pagina.get("next_cursor")
        if not cursor:
            break
        time.sleep(pausa_s)
    return registros, sorted(pendentes)
