"""Voz do Busão AÍ: ouvir o áudio que chega e falar a resposta, sem chave de API.

- Ouvir: Whisper rodando aqui mesmo (faster-whisper, CPU). Na primeira vez o
  modelo é baixado do Hugging Face para ~/.cache (o "small" tem ~480 MB).
- Falar: edge-tts, as vozes neurais pt-BR da Microsoft. É um serviço não
  oficial e gratuito: se cair, a resposta vai só em texto.
- O áudio de saída é OGG/Opus mono, o formato das notas de voz do WhatsApp. A
  conversão usa o PyAV, que vem com o faster-whisper, então o servidor não
  precisa de ffmpeg instalado.

Variáveis de ambiente:

| Variável            | Para quê                                          |
| ------------------- | ------------------------------------------------- |
| VOZ_WHISPER_MODELO  | Modelo do Whisper (padrão small; base é mais leve) |
| VOZ_TTS             | Voz do edge-tts (padrão pt-BR-AntonioNeural)       |
"""
import asyncio
import io
import logging
import os
import re
import threading

log = logging.getLogger("uvicorn.error")

LIMITE_FALA = 1200          # caracteres; uma resposta do Busão AÍ cabe com folga
_modelo = None
_trava_modelo = threading.Lock()


class ErroDeVoz(Exception):
    pass


def _whisper():
    global _modelo
    with _trava_modelo:
        if _modelo is None:
            from faster_whisper import WhisperModel
            nome = os.environ.get("VOZ_WHISPER_MODELO", "small").strip() or "small"
            log.info("Carregando o Whisper %s (na primeira vez ele é baixado).", nome)
            _modelo = WhisperModel(nome, device="cpu", compute_type="int8")
        return _modelo


def transcrever(audio: bytes) -> str:
    """Áudio em qualquer formato que o WhatsApp manda (ogg/opus, mp4, mp3) vira texto."""
    try:
        trechos, _ = _whisper().transcribe(io.BytesIO(audio), language="pt", beam_size=1, vad_filter=True)
        return " ".join(t.text.strip() for t in trechos).strip()
    except Exception as erro:  # o Whisper e o PyAV soltam erros de vários tipos
        raise ErroDeVoz(f"não consegui transcrever: {erro}") from erro


def texto_para_fala(texto: str) -> str:
    """Tira do texto do WhatsApp o que não se fala: negrito, emojis, setas."""
    t = re.sub(r"[*_~`]", "", texto)
    t = t.replace("→", " sentido ").replace("·", ",")
    t = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" +([,.:])", r"\1", t)
    return re.sub(r"\s*\n\s*", ". ", t).strip(" .")[:LIMITE_FALA]


async def _mp3(texto: str, voz: str) -> bytes:
    import edge_tts
    saida = bytearray()
    async for pedaco in edge_tts.Communicate(texto, voz).stream():
        if pedaco["type"] == "audio":
            saida += pedaco["data"]
    return bytes(saida)


def _para_ogg_opus(audio: bytes) -> bytes:
    import av
    entrada = av.open(io.BytesIO(audio))
    buffer = io.BytesIO()
    saida = av.open(buffer, "w", format="ogg")
    fluxo = saida.add_stream("libopus", rate=48000)
    fluxo.bit_rate = 32000
    fluxo.layout = "mono"
    reamostrar = av.AudioResampler(format="s16", layout="mono", rate=48000)
    for quadro in entrada.decode(audio=0):
        for q in reamostrar.resample(quadro):
            for pacote in fluxo.encode(q):
                saida.mux(pacote)
    for q in reamostrar.resample(None) or []:
        for pacote in fluxo.encode(q):
            saida.mux(pacote)
    for pacote in fluxo.encode(None):
        saida.mux(pacote)
    saida.close()
    entrada.close()
    return buffer.getvalue()


def sintetizar(texto: str) -> bytes:
    """Texto vira nota de voz (OGG/Opus). Roda numa thread sem loop do asyncio, como as tarefas do FastAPI."""
    fala = texto_para_fala(texto)
    if not fala:
        raise ErroDeVoz("nada para falar")
    voz = os.environ.get("VOZ_TTS", "pt-BR-AntonioNeural").strip() or "pt-BR-AntonioNeural"
    try:
        mp3 = asyncio.run(_mp3(fala, voz))
        if not mp3:
            raise ErroDeVoz("o edge-tts não devolveu áudio")
        return _para_ogg_opus(mp3)
    except ErroDeVoz:
        raise
    except Exception as erro:
        raise ErroDeVoz(f"não consegui gerar a fala: {erro}") from erro
