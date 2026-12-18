"""Extrae la pista de sonido del vídeo con ffmpeg.

Se convierte a FLAC mono de 16 kHz: no pierde calidad para la voz, ocupa unos
50 MB por hora y es lo que esperan los motores de transcripción.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

# Para grabaciones de sala con voces lejanas o muy desiguales: quita el
# zumbido grave y nivela el volumen entre quien habla cerca y lejos del micro.
FILTRO_REALCE = "highpass=f=80,dynaudnorm=f=250:g=15:p=0.9"


class ErrorAudio(Exception):
    pass


def ruta_ffmpeg() -> str:
    instalado = shutil.which("ffmpeg")
    if instalado:
        return instalado
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as error:  # sin ffmpeg en el sistema ni empaquetado
        raise ErrorAudio(
            "No se encuentra ffmpeg. Instálalo o ejecuta: pip install imageio-ffmpeg"
        ) from error


def extraer(video: Path, destino: Path, realzar: bool = False) -> Path:
    orden = [ruta_ffmpeg(), "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000"]
    if realzar:
        orden += ["-af", FILTRO_REALCE]
    orden += ["-c:a", "flac", str(destino)]
    resultado = subprocess.run(orden, capture_output=True, text=True, errors="replace")
    if resultado.returncode != 0 or not destino.exists() or destino.stat().st_size == 0:
        detalle = resultado.stderr.strip().splitlines()[-1:] or ["sin detalle"]
        raise ErrorAudio(f"No se ha podido extraer el sonido de «{video.name}»: {detalle[0]}")
    return destino
