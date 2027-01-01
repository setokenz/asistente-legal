"""Motor local de código abierto: WhisperX (Whisper large-v3 + pyannote).

Nada sale del ordenador. A cambio pide instalar `transcriptor-vistas[local]`,
unos 6 GB de modelos la primera vez y, para que no tarde horas, una tarjeta
gráfica NVIDIA. La identificación de hablantes necesita una cuenta gratuita en
Hugging Face: hay que aceptar las condiciones del modelo
pyannote/speaker-diarization-community-1 y crear un token de lectura.
"""

from __future__ import annotations

from pathlib import Path

from ..modelo import Palabra, renumerar

MODELO = "large-v3"


class ErrorLocal(Exception):
    pass


def transcribir(
    audio: Path,
    token_hf: str | None,
    idioma: str = "es",
    modelo: str | None = None,
    hablantes: int | None = None,
    terminos: list[str] | None = None,
):
    """Devuelve (palabras, modelo usado, duración en segundos)."""
    try:
        import torch
        import whisperx
        from whisperx.diarize import DiarizationPipeline, assign_word_speakers
    except ImportError as error:
        raise ErrorLocal(
            'El motor local no está instalado. Ejecuta: pip install "transcriptor-vistas[local]"'
        ) from error
    if not token_hf:
        raise ErrorLocal(
            "Falta el token de Hugging Face (HF_TOKEN) para identificar a los hablantes."
        )

    modelo = modelo or MODELO
    con_gpu = torch.cuda.is_available()
    equipo = "cuda" if con_gpu else "cpu"
    sonido = whisperx.load_audio(str(audio))

    opciones = {"hotwords": ", ".join(terminos)} if terminos else None
    reconocedor = whisperx.load_model(
        modelo, equipo, compute_type="float16" if con_gpu else "int8", language=idioma, asr_options=opciones
    )
    resultado = reconocedor.transcribe(sonido, batch_size=16 if con_gpu else 4, language=idioma)
    del reconocedor

    alineador, metadatos = whisperx.load_align_model(language_code=idioma, device=equipo)
    resultado = whisperx.align(resultado["segments"], alineador, metadatos, sonido, equipo)
    del alineador

    diarizador = DiarizationPipeline(token=token_hf, device=equipo)
    turnos = diarizador(sonido, num_speakers=hablantes)
    resultado = assign_word_speakers(turnos, resultado, fill_nearest=True)

    palabras = interpretar(resultado)
    return palabras, f"whisperx {modelo}", len(sonido) / 16000


def interpretar(resultado: dict) -> list[Palabra]:
    palabras: list[Palabra] = []
    etiquetas: list = []
    ultimo = 0.0
    for segmento in resultado.get("segments", []):
        for p in segmento.get("words", []):
            # Las cifras y algunos signos no se pueden alinear y llegan sin tiempos.
            inicio = float(p.get("start", ultimo))
            fin = float(p.get("end", inicio))
            ultimo = fin
            palabras.append(Palabra(p["word"].strip(), inicio, fin, confianza=p.get("score")))
            etiquetas.append(p.get("speaker") or segmento.get("speaker"))
    renumerar(palabras, etiquetas)
    return palabras
