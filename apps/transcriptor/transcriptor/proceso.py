"""Pasos comunes a la orden `transcriptor` y a la interfaz: claves, carpetas y transcripción."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Callable

from .modelo import Transcripcion, ajustar_turnos, escribir_atomico

CARPETA_PROGRAMA = Path(__file__).resolve().parent.parent
NOMBRE_CLAVE = "DEEPGRAM_API_KEY"


def carpeta_config() -> Path:
    """Donde se guarda la clave cuando se escribe desde la interfaz (fuera del programa)."""
    if os.environ.get("TRANSCRIPTOR_CONFIG"):
        return Path(os.environ["TRANSCRIPTOR_CONFIG"])
    if os.environ.get("APPDATA"):  # Windows
        return Path(os.environ["APPDATA"]) / "Transcriptor"
    return Path.home() / ".config" / "transcriptor"


def carpeta_trabajo() -> Path:
    """Donde la interfaz guarda cada transcripción, con su sonido y sus documentos."""
    if os.environ.get("TRANSCRIPTOR_CARPETA"):
        return Path(os.environ["TRANSCRIPTOR_CARPETA"])
    return Path.home() / "Documents" / "Transcripciones"


def cargar_env() -> None:
    """Lee las claves de un .env en la carpeta actual, en la del programa o en la de configuración."""
    for archivo in (Path.cwd() / ".env", CARPETA_PROGRAMA / ".env", carpeta_config() / ".env"):
        if not archivo.is_file():
            continue
        for linea in archivo.read_text(encoding="utf-8-sig").splitlines():
            clave, igual, valor = linea.strip().partition("=")
            if igual and clave and not clave.startswith("#") and valor.strip():
                os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))


def guardar_clave(valor: str, nombre: str = NOMBRE_CLAVE) -> Path:
    valor = valor.strip()
    if not valor or any(c.isspace() for c in valor):
        raise ValueError("La clave está vacía o tiene espacios.")
    archivo = carpeta_config() / ".env"
    archivo.parent.mkdir(parents=True, exist_ok=True)
    lineas = archivo.read_text(encoding="utf-8").splitlines() if archivo.exists() else []
    lineas = [l for l in lineas if l.partition("=")[0].strip() != nombre] + [f"{nombre}={valor}"]
    escribir_atomico(archivo, "\n".join(lineas) + "\n")
    os.environ[nombre] = valor
    return archivo


def hay_clave(nombre: str = NOMBRE_CLAVE) -> bool:
    cargar_env()
    return bool(os.environ.get(nombre))


def transcribir_audio(
    audio: Path,
    origen: str,
    motor: str = "deepgram",
    idioma: str = "es",
    modelo: str | None = None,
    terminos: list[str] | None = None,
    servidor: str = "eu",
    excluir_mejora: bool = True,
    hablantes: int | None = None,
    aviso: Callable[[str], None] = print,
) -> Transcripcion:
    cargar_env()
    megas = audio.stat().st_size / 1e6
    if motor == "deepgram":
        from .motores import deepgram

        clave = os.environ.get(NOMBRE_CLAVE)
        if not clave:
            raise ValueError(
                "Falta la clave de Deepgram. Escríbela en la interfaz o en un archivo .env "
                f"con esta línea: {NOMBRE_CLAVE}=tu_clave"
            )
        donde = "la UE" if servidor == "eu" else "EE. UU."
        aviso(f"Enviando {megas:.0f} MB a Deepgram ({donde}) y esperando la transcripción…")
        palabras, modelo, duracion = deepgram.transcribir(
            audio, clave, idioma, modelo, terminos, servidor, excluir_mejora
        )
        modelo += f", servidor {servidor.upper()}"
        if excluir_mejora:
            modelo += ", excluida del programa de mejora"
    else:
        from .motores import local

        aviso("Transcribiendo en este ordenador (puede tardar bastante)…")
        palabras, modelo, duracion = local.transcribir(
            audio, os.environ.get("HF_TOKEN"), idioma, modelo, hablantes, terminos
        )
    if not palabras:
        raise ValueError("No se ha reconocido ninguna palabra. Comprueba que el vídeo tiene sonido.")
    movidas = ajustar_turnos(palabras)
    if movidas:
        aviso(f"Ajuste de turnos: {movidas} palabras atribuidas a otro hablante.")
    return Transcripcion(origen, motor, modelo, idioma, duracion, palabras, fecha=date.today().isoformat())
