"""Interfaz del transcriptor: una página en el navegador servida desde este ordenador.

    python -m transcriptor.web

Escucha solo en 127.0.0.1 y exige en cada petición a /api un código que se
genera al arrancar y va dentro de la página, para que ninguna web ajena pueda
usarla. Cada transcripción se guarda en su propia carpeta dentro de
Documentos/Transcripciones, con el sonido (para escucharlo al corregir) y los
documentos. El vídeo original no se copia: se extrae el sonido y se descarta.
"""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .audio import extraer
from .modelo import Transcripcion, ajustar_turnos
from .proceso import carpeta_trabajo, cargar_env, guardar_clave, hay_clave, transcribir_audio
from .revision import NOMBRE_CLAVE_IA, ErrorRevision, aplicar, poner_nombres, revisar
from .salida import escribir_docx, escribir_todo

ESTATICOS = Path(__file__).resolve().parent / "interfaz"
EXTENSIONES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mts", ".wmv",
               ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma"}
MAX_DESHACER = 100


@dataclass
class Trabajo:
    id: str
    nombre: str
    carpeta: Path
    estado: str = "en cola"  # subiendo, en cola, extrayendo, transcribiendo, lista, error
    mensaje: str = ""
    desde: float = field(default_factory=time.time)
    opciones: dict = field(default_factory=dict)
    historial: list = field(default_factory=list)

    @property
    def base(self) -> str:
        return Path(self.nombre).stem + ".transcripcion"

    @property
    def json(self) -> Path:
        return self.carpeta / f"{self.base}.json"

    def resumen(self) -> dict:
        return {"id": self.id, "nombre": self.nombre, "estado": self.estado,
                "mensaje": self.mensaje, "segundos": round(time.time() - self.desde)}


class Servicio:
    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.trabajos: dict[str, Trabajo] = {}
        self.cerrojo = threading.Lock()
        self.cola: queue.Queue[Trabajo] = queue.Queue()
        self._cargar_anteriores()
        threading.Thread(target=self._procesar, daemon=True).start()

    # --- Trabajos -----------------------------------------------------------------

    def _cargar_anteriores(self) -> None:
        for carpeta in sorted(self.carpeta.iterdir(), key=lambda c: c.stat().st_mtime):
            for archivo in carpeta.glob("*.transcripcion.json") if carpeta.is_dir() else []:
                try:
                    origen = Transcripcion.cargar(archivo).origen
                except Exception:
                    continue
                t = Trabajo(carpeta.name, origen, carpeta, "lista", desde=archivo.stat().st_mtime)
                self.trabajos[t.id] = t

    def nuevo(self, nombre: str, opciones: dict) -> Trabajo:
        nombre = Path(nombre).name or "grabacion"
        raiz = re.sub(r"[^\w.-]+", "_", Path(nombre).stem, flags=re.UNICODE).strip("._") or "grabacion"
        with self.cerrojo:
            identificador, n = raiz, 2
            while identificador in self.trabajos or (self.carpeta / identificador).exists():
                identificador, n = f"{raiz}_{n}", n + 1
            carpeta = self.carpeta / identificador
            carpeta.mkdir(parents=True)
            t = Trabajo(identificador, nombre, carpeta, "subiendo", opciones=opciones)
            self.trabajos[identificador] = t
        return t

    def encolar(self, t: Trabajo) -> None:
        t.estado, t.mensaje, t.desde = "en cola", "", time.time()
        self.cola.put(t)

    def _procesar(self) -> None:
        while True:
            t = self.cola.get()
            original = next(t.carpeta.glob("original.*"), None)
            try:
                o = t.opciones
                if original is None:
                    raise ValueError("No se ha recibido el archivo.")
                t.estado, t.mensaje, t.desde = "extrayendo", "Extrayendo el sonido…", time.time()
                audio = extraer(original, t.carpeta / "audio.flac", realzar=o.get("realzar", False))
                original.unlink()
                t.estado, t.desde = "transcribiendo", time.time()

                def aviso(texto, t=t):
                    t.mensaje = texto

                transcripcion = transcribir_audio(
                    audio, t.nombre, o.get("motor", "deepgram"), o.get("idioma", "es"), None,
                    o.get("terminos") or None, o.get("servidor", "eu"), not o.get("permitir_mejora", False),
                    o.get("hablantes"), aviso=aviso,
                )
                escribir_todo(transcripcion, t.carpeta, t.base)
                t.estado, t.mensaje = "lista", ""
            except Exception as error:  # se muestra en la interfaz y se sigue con el siguiente
                t.estado, t.mensaje = "error", str(error) or error.__class__.__name__
                if not isinstance(error, (ValueError, OSError)) and "Error" not in type(error).__name__:
                    traceback.print_exc()
                if original is not None and original.exists():
                    original.unlink()

    def trabajo(self, identificador: str) -> Trabajo:
        t = self.trabajos.get(identificador)
        if t is None:
            raise LookupError("No existe esa transcripción.")
        return t

    # --- Edición ------------------------------------------------------------------

    def vista(self, t: Trabajo) -> dict:
        tr = Transcripcion.cargar(t.json)
        intervenciones, indice = [], 0
        for i in tr.intervenciones():
            n = len(i.palabras)
            intervenciones.append({
                "h": i.hablante, "inicio": i.inicio, "fin": i.fin, "desde": indice,
                "palabras": [[p.texto, p.dudosa, p.inicio] for p in i.palabras],
            })
            indice += n
        cuentas: dict = {}
        for p in tr.palabras:
            cuentas[p.hablante] = cuentas.get(p.hablante, 0) + 1
        return {
            "id": t.id, "origen": tr.origen, "duracion": tr.duracion, "modelo": f"{tr.motor} ({tr.modelo})",
            "hablantes": [{"n": n, "nombre": tr.nombre(n), "propio": str(n) in tr.nombres,
                           "palabras": cuentas.get(n, 0)} for n in tr.hablantes()],
            "intervenciones": intervenciones, "deshacer": bool(t.historial),
            "audio": (t.carpeta / "audio.flac").exists(),
        }

    def editar(self, t: Trabajo, orden: dict) -> dict:
        with self.cerrojo:
            tr = Transcripcion.cargar(t.json)
            op = orden.get("op")
            if op == "deshacer":
                if not t.historial:
                    raise ValueError("No hay nada que deshacer.")
                hablantes, nombres = t.historial.pop()
                for p, h in zip(tr.palabras, hablantes):
                    p.hablante = h
                tr.nombres = nombres
            else:
                t.historial.append(([p.hablante for p in tr.palabras], dict(tr.nombres)))
                del t.historial[:-MAX_DESHACER]
                if op == "asignar":
                    desde, hasta = int(orden["desde"]), int(orden["hasta"])
                    if not 0 <= desde <= hasta < len(tr.palabras):
                        raise ValueError("Ese tramo no existe.")
                    destino = orden["hablante"]
                    if destino == "nuevo":
                        destino = max(tr.hablantes() or [0]) + 1
                    for p in tr.palabras[desde:hasta + 1]:
                        p.hablante = int(destino)
                elif op == "ajustar":
                    ajustar_turnos(tr.palabras)
                elif op == "revision":
                    propuesta = self.propuesta(t)
                    if propuesta is None:
                        raise ValueError("No hay ninguna revisión pendiente.")
                    aplicar(tr, propuesta, [int(x) for x in orden.get("cambios", [])],
                            [int(x) for x in orden.get("nombres", [])])
                    (t.carpeta / "revision.json").unlink()
                elif op == "nombre":
                    clave, nombre = str(int(orden["hablante"])), str(orden.get("nombre", "")).strip()
                    if nombre:
                        tr.nombres[clave] = nombre[:80]
                    else:
                        tr.nombres.pop(clave, None)
                else:
                    t.historial.pop()
                    raise ValueError("Operación desconocida.")
            tr.guardar(t.json)
        return self.vista(t)

    def propuesta(self, t: Trabajo) -> dict | None:
        archivo = t.carpeta / "revision.json"
        return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None

    def revisar(self, t: Trabajo) -> dict:
        cargar_env()
        clave = os.environ.get(NOMBRE_CLAVE_IA)
        if not clave:
            raise ValueError("Falta la clave de Anthropic. Escríbela en «Claves».")
        propuesta = revisar(Transcripcion.cargar(t.json), clave)
        with self.cerrojo:
            # Los nombres de las voces sin nombre se ponen ya (se puede deshacer).
            tr = Transcripcion.cargar(t.json)
            t.historial.append(([p.hablante for p in tr.palabras], dict(tr.nombres)))
            if poner_nombres(tr, propuesta):
                tr.guardar(t.json)
            else:
                t.historial.pop()
            (t.carpeta / "revision.json").write_text(json.dumps(propuesta, ensure_ascii=False), encoding="utf-8")
        return propuesta

    def documentos(self, t: Trabajo) -> list[str]:
        rutas = escribir_todo(Transcripcion.cargar(t.json), t.carpeta, t.base)
        return [str(r) for r in rutas]


class Manejador(BaseHTTPRequestHandler):
    servicio: Servicio
    token: str
    puerto: int
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    # --- Utilidades ----------------------------------------------------------------

    def _responder(self, codigo: int, cuerpo: bytes, tipo: str, extra: dict | None = None) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

    def _json(self, datos, codigo: int = 200) -> None:
        self._responder(codigo, json.dumps(datos, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _error(self, codigo: int, mensaje: str) -> None:
        self._json({"error": mensaje}, codigo)

    def _leer_json(self) -> dict:
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > 1_000_000:
            raise ValueError("Petición demasiado grande.")
        return json.loads(self.rfile.read(largo) or b"{}")

    def _autorizado(self, consulta: dict) -> bool:
        anfitrion = self.headers.get("Host", "")
        if anfitrion not in (f"127.0.0.1:{self.puerto}", f"localhost:{self.puerto}"):
            return False
        dado = self.headers.get("X-Token") or (consulta.get("t") or [""])[0]
        return secrets.compare_digest(dado, self.token)

    # --- Rutas ------------------------------------------------------------------------

    def do_GET(self):
        self._atender("GET")

    def do_HEAD(self):
        self._atender("GET")

    def do_POST(self):
        self._atender("POST")

    def _atender(self, metodo: str) -> None:
        url = urllib.parse.urlsplit(self.path)
        consulta = urllib.parse.parse_qs(url.query)
        partes = [urllib.parse.unquote(p) for p in url.path.strip("/").split("/") if p]
        try:
            if not partes or partes[0] != "api":
                return self._estatico(partes)
            if not self._autorizado(consulta):
                return self._error(403, "Acceso no permitido. Abre el Transcriptor desde su ventana.")
            ruta = tuple(partes[1:2])
            s = self.servicio
            if metodo == "GET" and partes[1:] == ["estado"]:
                trabajos = sorted(s.trabajos.values(), key=lambda t: t.desde, reverse=True)
                return self._json({"clave": hay_clave(), "clave_ia": hay_clave(NOMBRE_CLAVE_IA),
                                   "carpeta": str(s.carpeta), "version": __version__,
                                   "trabajos": [t.resumen() for t in trabajos]})
            if metodo == "POST" and partes[1:] == ["clave"]:
                datos = self._leer_json()
                nombre = NOMBRE_CLAVE_IA if datos.get("servicio") == "anthropic" else "DEEPGRAM_API_KEY"
                guardar_clave(str(datos.get("clave", "")), nombre)
                return self._json({"guardada": nombre})
            if metodo == "POST" and partes[1:] == ["subir"]:
                return self._subir(consulta)
            if ruta == ("transcripcion",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if t.estado != "lista":
                    return self._error(409, "Esta transcripción aún no está lista.")
                if metodo == "GET":
                    return self._json(s.vista(t))
                return self._json(s.editar(t, self._leer_json()))
            if ruta == ("revision",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if metodo == "GET":
                    return self._json(s.propuesta(t) or {"cambios": [], "nombres": [], "pendiente": False})
                try:
                    return self._json(s.revisar(t))
                except ErrorRevision as error:
                    return self._error(502, str(error))
            if metodo == "POST" and ruta == ("documentos",) and len(partes) == 3:
                return self._json({"rutas": s.documentos(s.trabajo(partes[2]))})
            if metodo == "POST" and ruta == ("reintentar",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if t.estado != "error" or not next(t.carpeta.glob("audio.flac"), None):
                    return self._error(409, "Vuelve a arrastrar el vídeo para intentarlo de nuevo.")
                return self._reintentar(t)
            if metodo == "POST" and ruta == ("abrir",) and len(partes) == 3:
                _abrir_carpeta(s.trabajo(partes[2]).carpeta)
                return self._json({"ok": True})
            if metodo == "GET" and ruta == ("audio",) and len(partes) == 3:
                return self._archivo(s.trabajo(partes[2]).carpeta / "audio.flac", rango=True)
            if metodo == "GET" and ruta == ("archivo",) and len(partes) == 4 and partes[3] in ("docx", "txt", "srt"):
                t = s.trabajo(partes[2])
                destino = t.carpeta / f"{t.base}.{partes[3]}"
                solo = {int(x) for x in (consulta.get("h") or [""])[0].split(",") if x.strip().isdigit()}
                if solo and partes[3] == "docx":
                    # Word solo con las intervenciones de las personas filtradas.
                    tr = Transcripcion.cargar(t.json)
                    nombres = "-".join(re.sub(r"[^\w]+", "_", tr.nombre(h)).strip("_") for h in sorted(solo))
                    destino = t.carpeta / f"{t.base}.{nombres[:80]}.docx"
                    escribir_docx(tr, destino, solo)
                elif not destino.exists():
                    s.documentos(t)
                nombre = urllib.parse.quote(destino.name)
                return self._archivo(destino, descarga=f"attachment; filename*=UTF-8''{nombre}")
            return self._error(404, "No existe.")
        except (ConnectionError, TimeoutError):
            self.close_connection = True  # el navegador ha cortado; no hay a quién responder
        except LookupError as error:
            self._error(404, str(error))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._error(400, str(error) or "Petición incorrecta.")
        except Exception as error:
            traceback.print_exc()
            self._error(500, f"Error inesperado: {error}")

    def _reintentar(self, t: Trabajo) -> None:
        # El sonido ya está extraído: se vuelve a transcribir directamente.
        audio = t.carpeta / "audio.flac"
        shutil.copyfile(audio, t.carpeta / "original.flac")
        audio.unlink()
        t.opciones = {**t.opciones, "realzar": False}  # el filtro ya se aplicó la primera vez
        self.servicio.encolar(t)
        self._json(t.resumen())

    def _subir(self, consulta: dict) -> None:
        nombre = (consulta.get("nombre") or ["grabacion"])[0]
        if Path(nombre).suffix.lower() not in EXTENSIONES:
            # Se ha leído la petición entera para no dejar el canal a medias.
            self._descartar_cuerpo()
            return self._error(400, f"«{nombre}» no parece un vídeo ni un audio.")
        opciones = json.loads((consulta.get("opciones") or ["{}"])[0])
        opciones = {
            "terminos": [t.strip() for t in str(opciones.get("terminos", "")).replace("\n", ",").split(",")
                         if t.strip()][:100],
            "servidor": "us" if opciones.get("servidor") == "us" else "eu",
            "permitir_mejora": bool(opciones.get("permitir_mejora")),
            "motor": "local" if opciones.get("motor") == "local" else "deepgram",
            "hablantes": int(opciones["hablantes"]) if str(opciones.get("hablantes") or "").isdigit() else None,
            "realzar": bool(opciones.get("realzar")),
        }
        t = self.servicio.nuevo(nombre, opciones)
        destino = t.carpeta / f"original{Path(nombre).suffix.lower()}"
        restante = int(self.headers.get("Content-Length") or 0)
        try:
            with destino.open("wb") as salida:
                while restante > 0:
                    bloque = self.rfile.read(min(restante, 1 << 20))
                    if not bloque:
                        raise ConnectionError("La subida se ha interrumpido.")
                    salida.write(bloque)
                    restante -= len(bloque)
        except Exception as error:
            t.estado, t.mensaje = "error", f"No se ha recibido el archivo completo: {error}"
            destino.unlink(missing_ok=True)
            raise
        self.servicio.encolar(t)
        self._json(t.resumen())

    def _descartar_cuerpo(self) -> None:
        restante = int(self.headers.get("Content-Length") or 0)
        while restante > 0:
            bloque = self.rfile.read(min(restante, 1 << 20))
            if not bloque:
                break
            restante -= len(bloque)

    def _estatico(self, partes: list[str]) -> None:
        if self.headers.get("Host", "") not in (f"127.0.0.1:{self.puerto}", f"localhost:{self.puerto}"):
            return self._error(403, "Acceso no permitido.")
        nombre = partes[0] if partes else "index.html"
        archivo = ESTATICOS / nombre
        if len(partes) > 1 or not archivo.is_file():
            return self._error(404, "No existe.")
        cuerpo = archivo.read_bytes()
        if nombre == "index.html":
            cuerpo = cuerpo.replace(b"__TOKEN__", self.token.encode())
        tipo = mimetypes.guess_type(nombre)[0] or "application/octet-stream"
        if tipo.startswith("text/") or tipo.endswith("javascript"):
            tipo += "; charset=utf-8"
        self._responder(200, cuerpo, tipo, {
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:",
            "X-Frame-Options": "DENY",
        })

    def _archivo(self, ruta: Path, rango: bool = False, descarga: str | None = None) -> None:
        if not ruta.is_file():
            return self._error(404, "No existe el archivo.")
        total = ruta.stat().st_size
        inicio, fin, codigo = 0, total - 1, 200
        cabecera = self.headers.get("Range", "") if rango else ""
        coincidencia = re.fullmatch(r"bytes=(\d*)-(\d*)", cabecera.strip())
        if coincidencia and total:
            a, b = coincidencia.groups()
            if a:
                inicio, fin = int(a), min(int(b), total - 1) if b else total - 1
            elif b:
                inicio = max(total - int(b), 0)
            if inicio > fin or inicio >= total:
                return self._responder(416, b"", "text/plain", {"Content-Range": f"bytes */{total}"})
            codigo = 206
        extra = {"Accept-Ranges": "bytes"}
        if codigo == 206:
            extra["Content-Range"] = f"bytes {inicio}-{fin}/{total}"
        if descarga:
            extra["Content-Disposition"] = descarga
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        if ruta.suffix == ".flac":
            tipo = "audio/flac"
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(fin - inicio + 1))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with ruta.open("rb") as origen:
            origen.seek(inicio)
            restante = fin - inicio + 1
            try:
                while restante > 0:
                    bloque = origen.read(min(restante, 1 << 16))
                    if not bloque:
                        break
                    self.wfile.write(bloque)
                    restante -= len(bloque)
            except (BrokenPipeError, ConnectionResetError):
                pass  # el reproductor cancela peticiones al saltar de minuto


def _abrir_carpeta(carpeta: Path) -> None:
    if sys.platform == "win32":
        os.startfile(carpeta)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(carpeta)])
    else:
        subprocess.Popen(["xdg-open", str(carpeta)])


class ServidorLocal(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # El navegador corta conexiones a menudo (al saltar de minuto en el audio, al cerrar la
        # pestaña…). Windows lo comunica como WinError 10053; no es un fallo y no se muestra.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def crear_servidor(puerto: int = 0, carpeta: Path | None = None) -> tuple[ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)
    servicio = Servicio(carpeta or carpeta_trabajo())
    servidor = ServidorLocal(("127.0.0.1", puerto), Manejador)
    Manejador.servicio, Manejador.token, Manejador.puerto = servicio, token, servidor.server_port
    return servidor, token


def main(argumentos: list[str] | None = None) -> int:
    import argparse

    analizador = argparse.ArgumentParser(prog="transcriptor.web", description="Abre la interfaz del transcriptor.")
    analizador.add_argument("--puerto", type=int, default=0, help="puerto local (por defecto, uno libre)")
    analizador.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    opciones = analizador.parse_args(argumentos)

    servidor, _ = crear_servidor(opciones.puerto)
    direccion = f"http://127.0.0.1:{servidor.server_port}/"
    print("Transcriptor abierto en el navegador.")
    print(f"Si no se ha abierto solo, copia esta dirección en el navegador: {direccion}")
    print(f"Las transcripciones se guardan en: {Manejador.servicio.carpeta}")
    print("\nNo cierres esta ventana mientras uses el Transcriptor. Para salir, ciérrala.")
    if not opciones.no_abrir:
        threading.Timer(0.5, webbrowser.open, (direccion,)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
