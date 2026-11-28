"""O coletor do GPS ao vivo: consulta o GTFS-Realtime da Prefeitura a cada 30 s.

Fica ligado mesmo com a chave no replay, para que, ao ligar o ao vivo, já existam
os 15 minutos de histórico que a previsão usa. São 2 consultas por minuto, com
If-None-Match: quando o feed não mudou, a Prefeitura responde 304 sem corpo.

O que chega vai para servico.aovivo (nucleo.posicoes.PosicoesAoVivo), no formato
dos arquivos da SMTR. A saúde do feed aparece em /v1/fonte e /v1/saude.

Variável de ambiente: COLETOR_AOVIVO=0 desliga o coletor (os testes desligam).
"""
import logging
import os
import threading
import time
from datetime import datetime, timezone

from nucleo import gtfs_rt

from . import config

log = logging.getLogger("uvicorn.error")

INTERVALO_S = 30
GPS_VELHO_S = 180          # o GPS mais novo com mais que isso: o feed está parado
HISTORICO_MIN_S = 15 * 60  # o que a previsão olha para trás


class Coletor:
    def __init__(self, servico, baixar=gtfs_rt.baixar, relogio=time.time, mapa=None):
        self.servico = servico
        self.baixar = baixar
        self.relogio = relogio
        self.mapa = mapa or gtfs_rt.Mapa(config.TABELAS["tracado_pontos"])
        self.etag = None
        self.instante_do_feed = None
        self.inicio = None            # primeira coleta que deu certo
        self.ultimo_sucesso = None
        self.ultimo_erro = None
        self.consultas = self.falhas = 0
        self.onibus = self.sem_linha = self.sem_tracado = 0
        self._parar = threading.Event()
        self._fio = None

    def passo(self) -> None:
        """Uma consulta ao feed."""
        agora = self.relogio()
        self.consultas += 1
        try:
            conteudo, self.etag = self.baixar(etag=self.etag)
            if conteudo is not None:
                instante, registros = gtfs_rt.registros(conteudo, self.mapa)
                # O minuto em que recebemos, como minuto_utc nos arquivos da SMTR.
                self.servico.aovivo.acrescentar(registros, agora - agora % 60)
                self.instante_do_feed = instante
                self.onibus = len(registros)
                self.sem_linha = sum(1 for r in registros if not r["servico"])
                self.sem_tracado = sum(1 for r in registros if r["servico"] and not r["shape_id"])
            self.servico.aovivo.podar(agora)
            self.ultimo_sucesso = agora
            self.inicio = self.inicio or agora
        except Exception as erro:
            self.falhas += 1
            self.ultimo_erro = {"quando": agora, "erro": f"{type(erro).__name__}: {erro}"[:300]}
            log.warning("Coletor ao vivo: a consulta ao GTFS-Realtime falhou: %s", erro)

    def saude(self) -> dict:
        agora = self.relogio()
        frota = self.servico.aovivo.ultimos(agora, recente_s=GPS_VELHO_S)
        mais_novo = self.servico.aovivo.mais_novo()
        idade = None if mais_novo is None else round(agora - mais_novo)
        historico = 0 if self.inicio is None else round(agora - self.inicio)
        if mais_novo is None:
            situacao, aviso = "sem_dados", "Sem GPS ao vivo: o feed da Prefeitura não respondeu ou ainda não houve coleta."
        elif idade > GPS_VELHO_S:
            situacao, aviso = "parado", f"O GPS ao vivo mais novo tem {idade // 60} min: o feed da Prefeitura parou."
        elif historico < HISTORICO_MIN_S:
            situacao, aviso = "aquecendo", (f"Coletando há {historico // 60} min. A previsão fica completa com "
                                            f"{HISTORICO_MIN_S // 60} min de histórico.")
        else:
            situacao, aviso = "ok", None
        return {
            "situacao": situacao, "aviso": aviso, "url": gtfs_rt.URL,
            "gps_mais_novo_utc": _iso(mais_novo), "idade_do_gps_s": idade,
            "onibus_com_gps_recente": len(frota), "onibus_no_ultimo_feed": self.onibus,
            "sem_linha": self.sem_linha, "sem_tracado": self.sem_tracado,
            "historico_s": historico, "registros_em_memoria": self.servico.aovivo.total(),
            "ultima_consulta_ok_utc": _iso(self.ultimo_sucesso), "ultimo_erro": self.ultimo_erro,
            "consultas": self.consultas, "falhas": self.falhas,
        }

    def _rodar(self):
        while not self._parar.is_set():
            inicio = time.time()
            self.passo()
            self._parar.wait(max(1.0, INTERVALO_S - (time.time() - inicio)))

    def iniciar(self):
        if self._fio is None or not self._fio.is_alive():
            self._parar.clear()
            self._fio = threading.Thread(target=self._rodar, name="coletor-aovivo", daemon=True)
            self._fio.start()

    def parar(self):
        self._parar.set()


def _iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_coletor = None
_trava = threading.Lock()


def obter_coletor():
    """O coletor do serviço, criado na primeira vez. Não começa a consultar sozinho: ver iniciar()."""
    global _coletor
    with _trava:
        if _coletor is None:
            from .servico import obter_servico
            _coletor = Coletor(obter_servico())
        return _coletor


def ligado() -> bool:
    return os.environ.get("COLETOR_AOVIVO", "1").strip() not in ("0", "nao", "não", "false")


def iniciar():
    """Sobe o coletor em segundo plano, se não foi desligado. Não segura a subida do app."""
    if not ligado():
        log.info("Coletor ao vivo desligado (COLETOR_AOVIVO=0)")
        return

    def subir():
        try:
            obter_coletor().iniciar()
        except Exception as erro:
            log.warning("Coletor ao vivo não subiu: %s", erro)

    threading.Thread(target=subir, name="coletor-aovivo-subida", daemon=True).start()


def parar():
    if _coletor is not None:
        _coletor.parar()
