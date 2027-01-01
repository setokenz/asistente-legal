"""Motor Deepgram: el sonido se envía a los servidores de Deepgram.

Rápido y sin requisitos de equipo, pero la grabación sale del despacho. Por
defecto se usa el servidor de Deepgram en la Unión Europea y cada petición se
excluye de su programa de mejora de modelos (mip_opt_out), que de otro modo
está activado. Deepgram advierte de que la exclusión puede encarecer el minuto.
"""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..modelo import Palabra, renumerar

SERVIDORES = {
    "eu": "https://api.eu.deepgram.com/v1/listen",
    "us": "https://api.deepgram.com/v1/listen",
}
MODELO = "nova-3"
ESPERA_MAXIMA = 3600  # segundos


class ErrorDeepgram(Exception):
    pass


def transcribir(
    audio: Path,
    clave: str,
    idioma: str = "es",
    modelo: str | None = None,
    terminos: list[str] | None = None,
    servidor: str = "eu",
    excluir_mejora: bool = True,
):
    """Devuelve (palabras, modelo usado, duración en segundos)."""
    modelo = modelo or MODELO
    parametros = {
        "model": modelo,
        "language": idioma,
        "diarize": "true",
        "punctuate": "true",
        "smart_format": "true",
    }
    if excluir_mejora:
        parametros["mip_opt_out"] = "true"
    if terminos:
        # Nombres propios y palabras del caso que el modelo debe esperar oír.
        parametros["keyterm"] = terminos
    url = os.environ.get("TRANSCRIPTOR_DEEPGRAM_URL", SERVIDORES[servidor]) + "?" + urllib.parse.urlencode(parametros, doseq=True)
    with audio.open("rb") as cuerpo:
        peticion = urllib.request.Request(url, data=cuerpo, method="POST")
        peticion.add_header("Authorization", f"Token {clave}")
        peticion.add_header("Content-Type", "audio/flac")
        peticion.add_header("Content-Length", str(audio.stat().st_size))
        try:
            with urllib.request.urlopen(peticion, timeout=ESPERA_MAXIMA) as respuesta:
                datos = json.load(respuesta)
        except urllib.error.HTTPError as error:
            raise ErrorDeepgram(_explicar(error)) from error
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
            raise ErrorDeepgram(f"No se ha podido conectar con Deepgram ({urllib.parse.urlsplit(url).hostname}): {error}") from error
    palabras = interpretar(datos)
    duracion = float(datos.get("metadata", {}).get("duration") or (palabras[-1].fin if palabras else 0))
    return palabras, modelo, duracion


def interpretar(datos: dict) -> list[Palabra]:
    try:
        crudas = datos["results"]["channels"][0]["alternatives"][0].get("words", [])
    except (KeyError, IndexError) as error:
        raise ErrorDeepgram("Deepgram ha devuelto una respuesta que no se entiende.") from error
    palabras = [
        Palabra(
            texto=p.get("punctuated_word") or p["word"],
            inicio=float(p["start"]),
            fin=float(p["end"]),
            confianza=p.get("confidence"),
        )
        for p in crudas
    ]
    renumerar(palabras, [p.get("speaker") for p in crudas])
    return palabras


def _explicar(error: urllib.error.HTTPError) -> str:
    try:
        cuerpo = json.loads(error.read().decode("utf-8", "replace"))
        detalle = cuerpo.get("err_msg") or cuerpo.get("message") or cuerpo.get("reason") or ""
    except Exception:
        detalle = ""
    motivos = {
        401: "la clave de Deepgram no es válida",
        402: "la cuenta de Deepgram no tiene saldo suficiente",
        403: "la clave de Deepgram no tiene permiso para este modelo o para este servidor",
        413: "el archivo es demasiado grande para Deepgram",
        429: "Deepgram está recibiendo demasiadas peticiones; prueba en unos minutos",
    }
    motivo = motivos.get(error.code, f"Deepgram ha respondido con el error {error.code}")
    return f"{motivo[0].upper()}{motivo[1:]}." + (f" Detalle: {detalle}" if detalle else "")
