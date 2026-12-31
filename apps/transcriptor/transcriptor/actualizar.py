"""Avisa de que hay una versión nueva del Transcriptor y la instala en su misma carpeta.

Como mucho una vez al día pregunta a GitHub qué versiones hay publicadas. No envía nada: ni
claves, ni transcripciones, ni datos del ordenador. Solo instala si se pide.

Al instalar se descarga el ZIP publicado, se comprueba que es el que GitHub dice que es, se
prueba que arranca en este ordenador y solo entonces se cambian los archivos del programa. Lo
demás que haya en la carpeta no se toca. La versión anterior se guarda hasta que la nueva abre.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__
from .modelo import escribir_atomico, reemplazar
from .proceso import CARPETA_PROGRAMA, carpeta_config

URL_CONSULTA = "https://api.github.com/repos/setokenz/asistente-legal/releases?per_page=100"
PREFIJO_DESCARGA = "https://github.com/setokenz/asistente-legal/releases/download/"
WEB = "https://asistentelegal.si/transcriptor/"
PAQUETE = "Transcriptor.zip"
ARRANQUE = "Abrir Transcriptor.cmd"
IMPRESCINDIBLES = (ARRANQUE, "pyproject.toml", "transcriptor/__init__.py", "transcriptor/web.py")
DIA = 24 * 3600
MAX_PAQUETE = 30_000_000
MAX_DESCOMPRIMIDO = 100_000_000


class ErrorActualizacion(Exception):
    """No se ha podido comprobar o instalar. El programa sigue como estaba."""


# --- Saber si hay una versión nueva -------------------------------------------------------

def orden(numero: str) -> tuple[int, ...]:
    return tuple(int(n) for n in numero.split("."))


def elegir(publicadas: list[dict]) -> dict | None:
    """La versión publicada más alta del Transcriptor (en el repositorio hay también otras aplicaciones)."""
    mejor = None
    for p in publicadas:
        etiqueta = re.fullmatch(r"transcriptor-v(\d+\.\d+\.\d+)", str(p.get("tag_name")))
        if etiqueta is None or p.get("draft"):
            continue
        adjunto = next((a for a in p.get("assets") or [] if a.get("name") == PAQUETE), None)
        url = str(adjunto.get("browser_download_url")) if adjunto else ""
        firma = re.fullmatch(r"sha256:([0-9a-f]{64})", str(adjunto.get("digest"))) if adjunto else None
        # Sin el ZIP o sin su huella no se puede instalar con garantías: es como si no estuviera.
        if firma is None or not url.startswith(PREFIJO_DESCARGA):
            continue
        if mejor is None or orden(etiqueta[1]) > orden(mejor["numero"]):
            mejor = {"numero": etiqueta[1], "url": url, "sha256": firma[1], "cambios": cambios(p.get("body"))}
    return mejor


def cambios(texto: str | None) -> list[str]:
    """Lo nuevo, tomado de las líneas con guion de la nota de publicación."""
    lineas = re.findall(r"^\s*[-*] +(.+?)\s*$", texto or "", re.M)
    return [re.sub(r"\*\*|`|\[([^\]]*)\]\([^)]*\)", lambda m: m[1] or "", l)[:300] for l in lineas[:6]]


def _abrir(url: str, espera: int):
    # GitHub exige un nombre de programa: se envía solo ese.
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Transcriptor"}), timeout=espera)


def _leer() -> dict:
    try:
        datos = json.loads((carpeta_config() / "actualizaciones.json").read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar(datos: dict) -> None:
    carpeta_config().mkdir(parents=True, exist_ok=True)
    escribir_atomico(carpeta_config() / "actualizaciones.json", json.dumps(datos, ensure_ascii=False, indent=1))


def comprobar(ahora: bool = False) -> dict | None:
    """La versión nueva, si la hay. Con `ahora` se pregunta siempre; si no, una vez al día y sin molestar."""
    datos = _leer()
    if not ahora:
        if datos.get("avisar") is False or time.time() < float(datos.get("pospuesta") or 0):
            return None
        if 0 <= time.time() - float(datos.get("comprobada") or 0) < DIA:
            return _posterior(datos.get("nueva"))
    try:
        with _abrir(URL_CONSULTA, 10) as respuesta:
            nueva = elegir(json.load(respuesta))
    except (OSError, ValueError, AttributeError, TypeError):
        if ahora:
            raise ErrorActualizacion("No he podido comprobar si hay una versión nueva. Mira si tienes conexión a internet.") from None
        return None
    try:
        _guardar({**datos, "comprobada": time.time(), "nueva": nueva})
    except OSError:
        pass  # se volverá a preguntar la próxima vez
    return _posterior(nueva)


def _posterior(nueva: dict | None) -> dict | None:
    return nueva if nueva and orden(nueva["numero"]) > orden(__version__) else None


def posponer() -> None:
    """«Más tarde»: no se vuelve a avisar hasta mañana."""
    _guardar({**_leer(), "pospuesta": time.time() + DIA})


# --- Instalarla ---------------------------------------------------------------------------

def instalable(programa: Path = CARPETA_PROGRAMA) -> bool:
    """Solo se cambia el programa descargado en ZIP: ni el instalado con pip ni una copia de desarrollo."""
    return (programa / ARRANQUE).is_file() and (programa / "LICENSE").is_file() and not (programa / "tests").exists()


def descargar(nueva: dict) -> bytes:
    if not nueva["url"].startswith(PREFIJO_DESCARGA):
        raise ErrorActualizacion("La dirección de descarga no es la del Transcriptor.")
    try:
        with _abrir(nueva["url"], 60) as respuesta:
            paquete = respuesta.read(MAX_PAQUETE + 1)
    except OSError:
        raise ErrorActualizacion("Se ha cortado la descarga. Vuelve a intentarlo.") from None
    if hashlib.sha256(paquete).hexdigest() != nueva["sha256"]:
        raise ErrorActualizacion("Lo descargado no coincide con lo publicado, así que no lo he instalado. Vuelve a intentarlo.")
    return paquete


def extraer(paquete: bytes, destino: Path, numero: str) -> None:
    """Descomprime el programa en `destino`, que no existe todavía, comprobando antes todo lo que trae."""
    mal = ErrorActualizacion("El paquete publicado no tiene la forma esperada, así que no lo he instalado.")
    try:
        with zipfile.ZipFile(io.BytesIO(paquete)) as z:
            archivos = {}
            for i in z.infolist():
                partes = i.filename.split("/")
                # Nada que pueda escribirse fuera de la carpeta del programa ni encima de las claves.
                if partes[0] != "Transcriptor" or {"", ".", ".."} & set(partes[:-1]) or re.search(r'[\\:*?"<>|]', i.filename):
                    raise mal
                if partes[-1].lower() in (".", "..", ".env"):
                    raise mal
                if not i.is_dir():
                    archivos["/".join(partes[1:])] = i
            if not set(IMPRESCINDIBLES) <= set(archivos) or sum(i.file_size for i in archivos.values()) > MAX_DESCOMPRIMIDO:
                raise mal
            if f'__version__ = "{numero}"' not in z.read(archivos["transcriptor/__init__.py"]).decode("utf-8"):
                raise mal
            for nombre, i in archivos.items():
                ruta = destino / nombre
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_bytes(z.read(i))
    except (zipfile.BadZipFile, UnicodeDecodeError, NotImplementedError, RuntimeError):
        raise mal from None


def dependencias(carpeta: Path) -> list[str]:
    bloque = re.search(r"^dependencies = \[(.*?)^\]", (carpeta / "pyproject.toml").read_text(encoding="utf-8"), re.S | re.M)
    return re.findall(r'^\s*"([^"]+)"', bloque[1], re.M) if bloque else []


def preparar(carpeta: Path, programa: Path, numero: str) -> None:
    """Instala lo que la versión nueva necesite de más y comprueba que arranca en este ordenador."""
    necesita = dependencias(carpeta)
    if necesita != dependencias(programa):
        r = _python("-m", "pip", "install", "--quiet", "--disable-pip-version-check", *necesita, espera=900)
        if r is None or r.returncode != 0:
            raise ErrorActualizacion("No he podido instalar lo que necesita la versión nueva. Sigues con la que tenías.")
    r = _python("-c", "import transcriptor.web as w; print(w.__version__)", carpeta=carpeta)
    if r is None or r.returncode != 0 or r.stdout.decode("utf-8", "replace").strip() != numero:
        if r is not None:
            print(r.stderr.decode("utf-8", "replace"), file=sys.stderr)
        raise ErrorActualizacion("La versión nueva no arranca en este ordenador, así que no la he instalado. Sigues con la que tenías.")


def _python(*argumentos: str, carpeta: Path | None = None, espera: int = 180):
    entorno = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **({"PYTHONPATH": str(carpeta)} if carpeta else {}))
    try:
        return subprocess.run([sys.executable, *argumentos], cwd=carpeta, env=entorno, capture_output=True, timeout=espera,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


class Cambio:
    """Los archivos del programa cambiados por los nuevos, con lo necesario para volver atrás."""

    def __init__(self, nuevo: Path, programa: Path, copia: Path):
        self.programa, self.copia = programa, copia
        nuevos = _archivos(nuevo)
        propios = {n for n in _archivos(programa / "transcriptor", programa) if "__pycache__" not in n.parts}
        self.antiguos = sorted({n for n in nuevos if (programa / n).exists()} | propios)
        self.anadidos = sorted(nuevos - set(self.antiguos))
        for n in self.antiguos:  # primero la copia entera; después, los cambios
            (copia / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(programa / n, copia / n)
            shutil.copystat(programa / n, copia / n)  # la fecha: Python la usa para saber si algo ha cambiado
        try:
            for n in sorted(nuevos):
                (programa / n).parent.mkdir(parents=True, exist_ok=True)
                self._poner(nuevo / n, programa / n)
            for n in propios - nuevos:  # módulos que la versión nueva ya no tiene
                (programa / n).unlink()
        except OSError:
            self.deshacer()
            raise

    @staticmethod
    def _poner(origen: Path, destino: Path) -> None:
        if destino.exists() and destino.read_bytes() == origen.read_bytes():
            return
        if destino.name != ARRANQUE:
            return reemplazar(origen, destino)
        try:
            os.replace(origen, destino)
        except PermissionError:
            pass  # Windows puede tenerlo bloqueado porque es el que ha abierto el programa: vale el que hay

    def deshacer(self) -> None:
        bien = True
        for n in self.antiguos + self.anadidos:
            try:
                if (self.copia / n).exists():
                    self._poner(self.copia / n, self.programa / n)
                elif n in self.anadidos:
                    (self.programa / n).unlink(missing_ok=True)
            except OSError:
                bien = False  # se siguen recuperando los demás
        if not bien:
            raise ErrorActualizacion(f"El programa ha quedado a medio actualizar. Descárgalo otra vez en {WEB} "
                                     "Tus transcripciones y tus claves están bien: no se han tocado.")


def _archivos(carpeta: Path, raiz: Path | None = None) -> set[Path]:
    return {a.relative_to(raiz or carpeta) for a in carpeta.rglob("*") if a.is_file()}


def instalar(programa: Path = CARPETA_PROGRAMA) -> Cambio | None:
    """Descarga, comprueba e instala la última versión. None si ya es la que hay."""
    if not instalable(programa):
        raise ErrorActualizacion(f"Esta copia no se puede actualizar sola. Descarga la nueva en {WEB}")
    nueva = comprobar(ahora=True)
    if nueva is None:
        return None
    paquete = descargar(nueva)
    limpiar(programa)
    obra = programa / ".actualizacion"  # dentro del programa: cambiar cada archivo es un solo paso
    try:
        extraer(paquete, obra / "nueva", nueva["numero"])
        preparar(obra / "nueva", programa, nueva["numero"])
        return Cambio(obra / "nueva", programa, obra / "anterior")
    except OSError as error:
        limpiar(programa)
        raise ErrorActualizacion(f"No he podido cambiar los archivos del programa ({error.strerror or error}). "
                                 f"Sigues con la versión que tenías. Carpeta: {programa}") from None
    except ErrorActualizacion:
        limpiar(programa)
        raise


def limpiar(programa: Path = CARPETA_PROGRAMA) -> None:
    shutil.rmtree(programa / ".actualizacion", ignore_errors=True)


# --- Acceso directo -----------------------------------------------------------------------

def acceso_directo(programa: Path = CARPETA_PROGRAMA) -> None:
    """Pone «Transcriptor» en el escritorio de Windows, para no tener que buscar la carpeta."""
    guion = ("$ErrorActionPreference = 'Stop'; "
             "$e = [Environment]::GetFolderPath('Desktop'); "  # también si el escritorio está en OneDrive
             "$a = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $e 'Transcriptor.lnk')); "
             "$a.TargetPath = Join-Path $env:TRANSCRIPTOR_PROGRAMA $env:TRANSCRIPTOR_ARRANQUE; "
             "$a.WorkingDirectory = $env:TRANSCRIPTOR_PROGRAMA; "
             "$a.IconLocation = (Join-Path $env:TRANSCRIPTOR_PROGRAMA 'transcriptor\\interfaz\\transcriptor.ico') + ',0'; "
             "$a.Save()")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", guion], capture_output=True,
                           timeout=60, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           env=dict(os.environ, TRANSCRIPTOR_PROGRAMA=str(programa), TRANSCRIPTOR_ARRANQUE=ARRANQUE))
        bien = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        bien = False
    if not bien:
        raise ErrorActualizacion(f"No he podido crear el acceso directo. Hazlo a mano: clic derecho sobre «{ARRANQUE}» → "
                                 "«Enviar a» → «Escritorio (crear acceso directo)».")
