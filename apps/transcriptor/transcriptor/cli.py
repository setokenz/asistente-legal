"""Orden `transcriptor`: de un vídeo a un Word con quién dice qué y cuándo."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .audio import ErrorAudio, extraer
from .modelo import Transcripcion, corregir_tramo, reloj, segundos, unir_hablantes
from .motores import MOTORES
from .motores.deepgram import ErrorDeepgram
from .motores.local import ErrorLocal
from .salida import escribir_todo

CARPETA_PROGRAMA = Path(__file__).resolve().parent.parent


def main(argumentos: list[str] | None = None) -> int:
    analizador = argparse.ArgumentParser(
        prog="transcriptor",
        description="Transcribe un vídeo (MP4, MKV…) identificando a cada hablante. "
        "Si se le pasa el .json de una transcripción ya hecha, vuelve a generar "
        "los documentos sin transcribir de nuevo (útil para poner nombres).",
    )
    analizador.add_argument("entradas", type=Path, nargs="+", metavar="entrada",
                            help="uno o varios vídeos o audios, o el .json de una transcripción anterior")
    analizador.add_argument("--motor", choices=MOTORES, default="deepgram",
                            help="deepgram: en la nube. local: código abierto, en este ordenador")
    analizador.add_argument("--servidor", choices=("eu", "us"), default="eu",
                            help="servidor de Deepgram: eu (Unión Europea, por defecto) o us")
    analizador.add_argument("--permitir-mejora", action="store_true",
                            help="no excluir la grabación del programa de mejora de modelos de Deepgram")
    analizador.add_argument("--idioma", default="es", help="idioma de la grabación (por defecto, es)")
    analizador.add_argument("--hablantes", type=int, help="número de personas que hablan, si se sabe (solo motor local)")
    analizador.add_argument("--nombres", default="", help='quién es cada hablante: "1=Magistrada,2=Letrado actor"')
    analizador.add_argument("--corregir", action="append", default=[], metavar="TRAMO=HABLANTE",
                            help='atribuye un tramo a otro hablante: "00:54-01:13=4". Se puede repetir')
    analizador.add_argument("--unir", action="append", default=[], metavar="HABLANTE=HABLANTE",
                            help='el sistema partió a una persona en dos: "5=2" pasa todo lo del 5 al 2')
    analizador.add_argument("--terminos", default="",
                            help='nombres propios y palabras del caso: "Construcciones Levante,Llorens"')
    analizador.add_argument("--realzar", action="store_true",
                            help="nivela el volumen y quita zumbido; puede confundir a dos hablantes, úsalo solo si faltan palabras")
    analizador.add_argument("--modelo", help="modelo del motor, si se quiere otro distinto del habitual")
    analizador.add_argument("--salida", type=Path, help="carpeta de resultados (por defecto, la del vídeo)")
    analizador.add_argument("--version", action="version", version=__version__)
    opciones = analizador.parse_args(argumentos)

    if len(opciones.entradas) > 1 and (opciones.nombres or opciones.corregir or opciones.unir):
        print("Error: --nombres, --corregir y --unir se aplican a una sola transcripción cada vez.", file=sys.stderr)
        return 1
    fallos = 0
    for numero, entrada in enumerate(opciones.entradas, 1):
        if len(opciones.entradas) > 1:
            print(f"\n=== {numero} de {len(opciones.entradas)}: {entrada.name} ===")
        try:
            _ejecutar(entrada, opciones)
        except (ErrorAudio, ErrorDeepgram, ErrorLocal, ValueError) as error:
            print(f"\nError con «{entrada.name}»: {error}", file=sys.stderr)
            fallos += 1
    return 1 if fallos else 0


def _ejecutar(entrada: Path, opciones) -> int:
    if not entrada.is_file():
        raise ValueError(f"No existe el archivo «{entrada}».")
    carpeta = opciones.salida or entrada.parent

    if entrada.suffix.lower() == ".json":
        transcripcion = Transcripcion.cargar(entrada)
        base = entrada.stem
    else:
        transcripcion = _transcribir(entrada, opciones)
        base = entrada.stem + ".transcripcion"

    transcripcion.nombres.update(_leer_nombres(opciones.nombres))
    _aplicar_correcciones(transcripcion, opciones.unir, opciones.corregir)
    rutas = escribir_todo(transcripcion, carpeta, base)

    intervenciones = transcripcion.intervenciones()
    dudosas = sum(p.dudosa for p in transcripcion.palabras)
    print(f"\nHablantes detectados: {len(transcripcion.hablantes())}")
    for hablante in transcripcion.hablantes():
        primera = next(i for i in intervenciones if i.hablante == hablante)
        print(f"  {hablante} = {transcripcion.nombre(hablante)}: «{primera.texto[:70]}…»")
    print(f"Palabras dudosas (resaltadas en el Word): {dudosas} de {len(transcripcion.palabras)}")
    print("\nArchivos creados:")
    for ruta in rutas:
        print(f"  {ruta}")
    if not transcripcion.nombres and transcripcion.hablantes():
        print(f'\nPara poner nombres:  transcriptor "{rutas[-1]}" --nombres "1=Magistrada,2=…"')
    return 0


def _transcribir(entrada: Path, opciones) -> Transcripcion:
    _cargar_env()
    with tempfile.TemporaryDirectory() as temporal:
        print(f"1/2  Extrayendo el sonido de {entrada.name}…")
        audio = extraer(entrada, Path(temporal) / "audio.flac", realzar=opciones.realzar)
        megas = audio.stat().st_size / 1e6
        if opciones.motor == "deepgram":
            from .motores import deepgram

            clave = os.environ.get("DEEPGRAM_API_KEY")
            if not clave:
                raise ValueError(
                    "Falta la clave de Deepgram. Escríbela en un archivo llamado .env, "
                    f"en la carpeta {CARPETA_PROGRAMA}, con esta línea: DEEPGRAM_API_KEY=tu_clave"
                )
            donde = "la UE" if opciones.servidor == "eu" else "EE. UU."
            print(f"2/2  Enviando {megas:.0f} MB a Deepgram ({donde}) y esperando la transcripción…")
            palabras, modelo, duracion = deepgram.transcribir(
                audio, clave, opciones.idioma, opciones.modelo, _lista(opciones.terminos),
                opciones.servidor, not opciones.permitir_mejora,
            )
            modelo += f", servidor {opciones.servidor.upper()}"
            if not opciones.permitir_mejora:
                modelo += ", excluida del programa de mejora"
        else:
            from .motores import local

            print("2/2  Transcribiendo en este ordenador (puede tardar bastante)…")
            palabras, modelo, duracion = local.transcribir(
                audio, os.environ.get("HF_TOKEN"), opciones.idioma, opciones.modelo, opciones.hablantes,
                _lista(opciones.terminos),
            )
    if not palabras:
        raise ValueError("No se ha reconocido ninguna palabra. Comprueba que el vídeo tiene sonido.")
    return Transcripcion(entrada.name, opciones.motor, modelo, opciones.idioma, duracion, palabras)


def _aplicar_correcciones(t: Transcripcion, uniones: list[str], tramos: list[str]) -> None:
    """Las correcciones se guardan en el .json: se aplican una vez y quedan hechas."""
    for orden in uniones:
        origen, igual, destino = orden.partition("=")
        if not igual or not origen.strip().isdigit() or not destino.strip().isdigit():
            raise ValueError(f'No entiendo «{orden}» en --unir. El formato es "5=2".')
        origen_n, destino_n = int(origen), int(destino)
        if origen_n not in t.hablantes():
            raise ValueError(f"En --unir: no hay ningún Hablante {origen_n} en la transcripción.")
        cambiadas = unir_hablantes(t.palabras, origen_n, destino_n)
        print(f"Unido: {t.nombre(origen_n)} pasa a ser {t.nombre(destino_n)} ({cambiadas} palabras).")
        t.nombres.pop(str(origen_n), None)
    for orden in tramos:
        tramo, igual, hablante = orden.rpartition("=")
        desde, guion, hasta = tramo.partition("-")
        if not igual or not guion or not hablante.strip().isdigit():
            raise ValueError(f'No entiendo «{orden}» en --corregir. El formato es "00:54-01:13=4".')
        inicio, fin, numero = segundos(desde), segundos(hasta), int(hablante)
        quitadas = corregir_tramo(t.palabras, inicio, fin, numero)
        print(f"Corregido: {reloj(inicio)}-{reloj(fin)} es de {t.nombre(numero)}.")
        if not quitadas:
            print("  Ninguna palabra cambia: revisa las horas.")
        for anterior, cuantas in quitadas.items():
            print(f"  {cuantas} palabras dejan de ser de {t.nombre(anterior)}.")
        if len(quitadas) > 1:
            print("  Atención: el tramo quita palabras a más de una persona. Comprueba que no "
                  "abarca la intervención de otra; si es así, divídelo en tramos más cortos.")


def _lista(texto: str) -> list[str]:
    return [t.strip() for t in texto.split(",") if t.strip()]


def _leer_nombres(texto: str) -> dict[str, str]:
    nombres: dict[str, str] = {}
    for trozo in filter(None, (t.strip() for t in texto.split(","))):
        numero, igual, nombre = trozo.partition("=")
        if not igual or not numero.strip().isdigit() or not nombre.strip():
            raise ValueError(f'No entiendo «{trozo}» en --nombres. El formato es "1=Magistrada,2=Letrado".')
        nombres[str(int(numero))] = nombre.strip()
    return nombres


def _cargar_env() -> None:
    """Lee las claves de un archivo .env de la carpeta actual o de la del programa."""
    for carpeta in (Path.cwd(), CARPETA_PROGRAMA):
        archivo = carpeta / ".env"
        if not archivo.is_file():
            continue
        for linea in archivo.read_text(encoding="utf-8-sig").splitlines():
            clave, igual, valor = linea.strip().partition("=")
            if igual and clave and not clave.startswith("#"):
                os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))
