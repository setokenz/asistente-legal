"""Interfaz del transcriptor: una página en el navegador servida desde este ordenador.

    python -m transcriptor.web

Escucha solo en 127.0.0.1 y exige en cada petición a /api un código que se
genera al arrancar y va dentro de la página, para que ninguna web ajena pueda
usarla. Cada transcripción se guarda en su propia carpeta dentro de
Documentos/Transcripciones, con el sonido (para escucharlo al corregir) y los
documentos. La copia del vídeo se borra en cuanto se extrae el sonido.
"""

from __future__ import annotations

import errno
import json
import os
import queue
import re
import secrets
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
from .audio import ErrorAudio, extraer
from .modelo import Transcripcion, ajustar_turnos, escribir_atomico
from .motores.deepgram import ErrorDeepgram
from .motores.local import ErrorLocal
from .proceso import carpeta_trabajo, cargar_env, guardar_clave, hay_clave, transcribir_audio
from .revision import NOMBRE_CLAVE_IA, ErrorRevision, aplicar, poner_nombres, revisar
from .salida import escribir_documentos, escribir_docx

ESTATICOS = Path(__file__).resolve().parent / "interfaz"
# Los únicos archivos que se sirven sin código. El tipo va escrito aquí porque Python lo toma del
# registro de Windows, donde algunos programas dejan los .js como texto y la pantalla sale en blanco.
PAGINA = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "estilos.css": "text/css; charset=utf-8",
}
TIPOS = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8", ".srt": "application/x-subrip; charset=utf-8", ".flac": "audio/flac",
}
EXTENSIONES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mts", ".wmv",
               ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma"}
MAX_DESHACER = 100
MAX_RUTA = 255  # Windows no abre rutas de más de 260 caracteres
ESPERADOS = (ValueError, ErrorAudio, ErrorDeepgram, ErrorLocal)  # fallos que ya se explican solos


@dataclass
class Trabajo:
    id: str
    nombre: str
    carpeta: Path
    base: str  # nombre de los documentos, sin extensión
    estado: str = "en cola"  # subiendo, en cola, extrayendo, transcribiendo, lista, error
    mensaje: str = ""
    desde: float = field(default_factory=time.time)
    opciones: dict = field(default_factory=dict)
    historial: list = field(default_factory=list)  # (hablantes, nombres, propuesta de la IA)
    reintentable: bool = False
    revisando: bool = False

    @property
    def json(self) -> Path:
        return self.carpeta / f"{self.base}.json"

    @property
    def audio(self) -> Path:
        return self.carpeta / "audio.flac"

    @property
    def original(self) -> Path | None:
        return next(self.carpeta.glob("original.*"), None)

    @property
    def ficha(self) -> Path:
        """Datos para retomar el trabajo si el programa se cierra antes de terminarlo."""
        return self.carpeta / "trabajo.json"

    def resumen(self) -> dict:
        return {"id": self.id, "nombre": self.nombre, "estado": self.estado, "mensaje": self.mensaje,
                "segundos": round(time.time() - self.desde), "reintentable": self.reintentable}


class Servicio:
    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.trabajos: dict[str, Trabajo] = {}
        self.cerrojo = threading.RLock()  # leer y guardar transcripciones
        self.cerrojo_documentos = threading.Lock()
        self.cola: queue.Queue[Trabajo] = queue.Queue()
        self._cargar_anteriores()
        threading.Thread(target=self._procesar, daemon=True).start()

    # --- Trabajos -----------------------------------------------------------------

    def _cargar_anteriores(self) -> None:
        for carpeta in self.carpeta.iterdir():
            if not carpeta.is_dir():
                continue
            archivo = next(iter(sorted(carpeta.glob("*.transcripcion.json"))), None)
            t = self._interrumpido(carpeta) if archivo is None else self._terminado(carpeta, archivo)
            if t is not None:
                self.trabajos[t.id] = t

    def _terminado(self, carpeta: Path, archivo: Path) -> Trabajo:
        t = Trabajo(carpeta.name, carpeta.name, carpeta, archivo.stem, "lista", desde=archivo.stat().st_mtime)
        try:
            t.nombre = Transcripcion.cargar(archivo).origen
        except Exception:
            # Antes no aparecía en la lista, como si se hubiera borrado.
            t.estado, t.mensaje = "error", "El archivo de la transcripción está dañado."
            t.reintentable = t.audio.exists()
            if t.reintentable:
                t.mensaje += " «Reintentar» vuelve a transcribir el sonido, sin tus correcciones."
        return t

    def _interrumpido(self, carpeta: Path) -> Trabajo | None:
        """Trabajo que se quedó a medias al cerrar el programa, o None si la carpeta no es nuestra."""
        t = Trabajo(carpeta.name, carpeta.name, carpeta, f"{carpeta.name}.transcripcion", "error",
                    desde=carpeta.stat().st_mtime)
        subida, con_ficha = carpeta / "subida.parcial", t.ficha.exists()
        if not (con_ficha or subida.exists() or t.original or t.audio.exists()):
            return None
        try:
            datos = json.loads(t.ficha.read_text(encoding="utf-8")) if con_ficha else {}
            t.nombre, t.base, t.opciones = datos["nombre"], datos["base"], datos["opciones"]
        except (OSError, ValueError, KeyError, TypeError):
            con_ficha = False
        if subida.exists() or not (t.original or t.audio.exists()):
            try:
                self._borrar_archivos(t)  # el vídeo no llegó a copiarse entero: nada que retomar
                return None
            except ValueError as error:
                t.mensaje = str(error)
                return t
        # Sin ficha es de la versión 0.1: si queda el vídeo, no se sabe si está completo.
        t.reintentable = con_ficha or t.original is None
        t.mensaje = ("El programa se cerró antes de terminar." if t.reintentable else
                     "Se quedó a medias en una versión anterior. Elimínalo y vuelve a arrastrar el vídeo.")
        return t

    def nuevo(self, nombre: str, opciones: dict) -> Trabajo:
        nombre = Path(nombre).name or "grabacion"
        raiz = re.sub(r"[^\w.-]+", "_", Path(nombre).stem)[:60].strip("._") or "grabacion"
        with self.cerrojo:
            identificador, n = raiz, 2
            while identificador in self.trabajos or (self.carpeta / identificador).exists():
                identificador, n = f"{raiz}_{n}", n + 1
            carpeta = self.carpeta / identificador
            carpeta.mkdir(parents=True)
            base = (Path(nombre).stem[:80].rstrip(" .") or "grabacion") + ".transcripcion"
            t = Trabajo(identificador, nombre, carpeta, base, "subiendo", opciones=opciones)
            escribir_atomico(t.ficha, json.dumps({"nombre": nombre, "base": base, "opciones": opciones},
                                                 ensure_ascii=False))
            self.trabajos[identificador] = t
        return t

    def encolar(self, t: Trabajo) -> None:
        t.estado, t.mensaje, t.desde, t.reintentable = "en cola", "", time.time(), False
        self.cola.put(t)

    def reintentar(self, t: Trabajo) -> None:
        with self.cerrojo:
            if t.estado != "error" or not t.reintentable:
                raise ValueError("Vuelve a arrastrar el vídeo para intentarlo de nuevo.")
            if t.json.exists():  # dañado: se aparta en lugar de borrarlo
                os.replace(t.json, t.json.with_name(t.json.name + ".dañado"))
            self.encolar(t)

    def _procesar(self) -> None:
        while True:
            t = self.cola.get()
            try:
                self._transcribir(t)
                t.estado, t.mensaje = "lista", ""
            except Exception as error:  # se muestra en la interfaz y se sigue con el siguiente
                if not isinstance(error, ESPERADOS):
                    traceback.print_exc()
                if isinstance(error, ErrorAudio) and t.original:
                    t.original.unlink(missing_ok=True)  # no se puede leer: repetirlo no serviría
                t.reintentable = t.audio.exists() or t.original is not None
                t.estado, t.mensaje = "error", str(error) or error.__class__.__name__

    def _transcribir(self, t: Trabajo) -> None:
        o = t.opciones
        if not t.audio.exists():  # al reintentar, el sonido suele estar ya extraído
            if t.original is None:
                raise ValueError("No se ha recibido el archivo.")
            t.estado, t.mensaje, t.desde = "extrayendo", "Extrayendo el sonido…", time.time()
            extraer(t.original, t.audio, realzar=o.get("realzar", False))
        if t.original:
            t.original.unlink()
        t.estado, t.desde = "transcribiendo", time.time()

        def aviso(texto: str) -> None:
            t.mensaje = texto

        transcripcion = transcribir_audio(
            t.audio, t.nombre, o.get("motor", "deepgram"), o.get("idioma", "es"), None,
            o.get("terminos") or None, o.get("servidor", "eu"), not o.get("permitir_mejora", False),
            o.get("hablantes"), aviso=aviso,
        )
        with self.cerrojo:
            transcripcion.guardar(t.json)
            t.ficha.unlink(missing_ok=True)
        try:
            escribir_documentos(transcripcion, t.carpeta, t.base)
        except Exception:  # la transcripción ya está guardada; el Word se genera al pedirlo
            traceback.print_exc()

    def trabajo(self, identificador: str) -> Trabajo:
        t = self.trabajos.get(identificador)
        if t is None:
            raise LookupError("No existe esa transcripción.")
        return t

    def _archivos(self, t: Trabajo) -> list[Path]:
        """Lo que ha creado el programa en la carpeta del trabajo (y nada más)."""
        nuestros = {"audio.flac", "audio.parcial.flac", "subida.parcial", "trabajo.json", "revision.json"}
        return [a for a in t.carpeta.iterdir() if a.is_file() and (
            a.name.removesuffix(".tmp") in nuestros or a.name.startswith(("original.", t.base)))]

    def _borrar_archivos(self, t: Trabajo) -> bool:
        """Borra los archivos del programa. Devuelve si queda en la carpeta algo que no es suyo."""
        # La transcripción, la última: si algo falla antes, el trabajo sigue en la lista.
        for archivo in sorted(self._archivos(t), key=lambda a: a == t.json):
            for intento in range(5):
                try:
                    archivo.unlink(missing_ok=True)
                    break
                except PermissionError:  # en Windows, abierto en Word o recién oído en la pantalla
                    if intento == 4:
                        raise ValueError(f"«{archivo.name}» está abierto en otro programa. Ciérralo y "
                                         "vuelve a intentarlo.") from None
                    time.sleep(0.2)
        try:
            t.carpeta.rmdir()
        except OSError:
            return True
        return False

    def eliminar(self, t: Trabajo) -> bool:
        with self.cerrojo, self.cerrojo_documentos:
            if t.estado not in ("lista", "error") or t.revisando:
                raise ValueError("Espera a que termine para eliminarla.")
            quedan = self._borrar_archivos(t)
            del self.trabajos[t.id]
        return quedan

    def descartar_subida(self, t: Trabajo) -> None:
        with self.cerrojo:
            self.trabajos.pop(t.id, None)
            self._borrar_archivos(t)

    # --- Edición ------------------------------------------------------------------

    def _leer(self, t: Trabajo) -> Transcripcion:
        with self.cerrojo:
            return Transcripcion.cargar(t.json)

    def vista(self, t: Trabajo) -> dict:
        tr = self._leer(t)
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
            "intervenciones": intervenciones, "deshacer": bool(t.historial), "audio": t.audio.exists(),
        }

    def _anotar(self, t: Trabajo, antes: tuple) -> None:
        t.historial.append(antes)
        del t.historial[:-MAX_DESHACER]

    def editar(self, t: Trabajo, orden: dict) -> dict:
        with self.cerrojo:
            tr = self._leer(t)
            op = orden.get("op")
            if op == "deshacer":
                if not t.historial:
                    raise ValueError("No hay nada que deshacer.")
                hablantes, nombres, propuesta = t.historial[-1]
                for p, h in zip(tr.palabras, hablantes):
                    p.hablante = h
                tr.nombres = dict(nombres)
                tr.guardar(t.json)
                if propuesta is not None:  # se deshace una revisión aplicada: vuelven sus propuestas
                    self._guardar_propuesta(t, propuesta)
                t.historial.pop()
                return self.vista(t)

            propuesta = self.propuesta(t) if op == "revision" else None
            antes = ([p.hablante for p in tr.palabras], dict(tr.nombres), propuesta)
            if op == "asignar":
                desde, hasta = int(orden["desde"]), int(orden["hasta"])
                if not 0 <= desde <= hasta < len(tr.palabras):
                    raise ValueError("Ese tramo no existe.")
                destino = tr.nuevo_hablante() if orden["hablante"] == "nuevo" else int(orden["hablante"])
                for p in tr.palabras[desde:hasta + 1]:
                    p.hablante = destino
            elif op == "ajustar":
                ajustar_turnos(tr.palabras)
            elif op == "revision":
                if propuesta is None:
                    raise ValueError("No hay ninguna revisión pendiente.")
                aplicar(tr, propuesta, [int(x) for x in orden.get("cambios", [])],
                        [int(x) for x in orden.get("nombres", [])])
            elif op == "nombre":
                clave, nombre = str(int(orden["hablante"])), str(orden.get("nombre", "")).strip()
                if nombre:
                    tr.nombres[clave] = nombre[:80]
                else:
                    tr.nombres.pop(clave, None)
            else:
                raise ValueError("Operación desconocida.")
            tr.guardar(t.json)
            self._anotar(t, antes)  # solo si el cambio se ha hecho
            if op == "revision":
                self.descartar_propuesta(t)
            return self.vista(t)

    def propuesta(self, t: Trabajo) -> dict | None:
        archivo = t.carpeta / "revision.json"
        with self.cerrojo:
            try:
                return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None
            except ValueError:  # guardado a medias por una versión anterior: se puede pedir otra
                return None

    def _guardar_propuesta(self, t: Trabajo, propuesta: dict) -> None:
        escribir_atomico(t.carpeta / "revision.json", json.dumps(propuesta, ensure_ascii=False))

    def descartar_propuesta(self, t: Trabajo) -> None:
        with self.cerrojo:
            (t.carpeta / "revision.json").unlink(missing_ok=True)

    def revisar(self, t: Trabajo) -> dict:
        cargar_env()
        clave = os.environ.get(NOMBRE_CLAVE_IA)
        if not clave:
            raise ValueError("Falta la clave de Anthropic. Escríbela en «Claves».")
        with self.cerrojo:
            if t.revisando:
                raise ValueError("Claude ya está revisando esta transcripción. Espera a que termine.")
            t.revisando = True
        try:
            propuesta = revisar(self._leer(t), clave)
            with self.cerrojo:
                # Los nombres de las voces sin nombre se ponen ya (se puede deshacer). Se vuelve a
                # leer: mientras Claude trabajaba has podido seguir corrigiendo.
                tr = self._leer(t)
                antes = ([p.hablante for p in tr.palabras], dict(tr.nombres), None)
                if poner_nombres(tr, propuesta):
                    tr.guardar(t.json)
                    self._anotar(t, antes)
                self._guardar_propuesta(t, propuesta)
            return propuesta
        finally:
            t.revisando = False

    def documentos(self, t: Trabajo, solo: set[int] | None = None) -> Path:
        """Genera los documentos (o el Word solo con unas personas) y devuelve la ruta del Word."""
        tr = self._leer(t)
        with self.cerrojo_documentos:
            if not solo:
                return escribir_documentos(tr, t.carpeta, t.base)[0]
            nombres = "-".join(re.sub(r"[^\w]+", "_", tr.nombre(h)).strip("_") for h in sorted(solo))
            hueco = MAX_RUTA - len(str((t.carpeta / t.base).resolve())) - len(". (20).docx")
            nombres = nombres[:max(0, min(80, hueco))].strip("_-") or "filtrado"
            return escribir_docx(tr, t.carpeta / f"{t.base}.{nombres}.docx", solo)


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
                self.close_connection = True  # queda sin leer lo que enviaba
                return self._error(403, "Acceso no permitido. Abre el Transcriptor desde su ventana.")
            ruta = tuple(partes[1:2])
            s = self.servicio
            if metodo == "GET" and partes[1:] == ["estado"]:
                trabajos = sorted(list(s.trabajos.values()), key=lambda t: t.desde, reverse=True)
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
                if t.estado != "lista":
                    return self._error(409, "Esta transcripción aún no está lista.")
                if metodo == "GET":
                    return self._json(s.propuesta(t) or {"cambios": [], "nombres": [], "pendiente": False})
                try:
                    return self._json(s.revisar(t))
                except ErrorRevision as error:
                    return self._error(502, str(error))
            if metodo == "POST" and ruta == ("documentos",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if t.estado != "lista":
                    return self._error(409, "Esta transcripción aún no está lista.")
                solo = {int(h) for h in self._leer_json().get("hablantes", [])}
                return self._json({"docx": s.documentos(t, solo).name})
            if metodo == "POST" and ruta == ("reintentar",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                s.reintentar(t)
                return self._json(t.resumen())
            if metodo == "POST" and ruta == ("eliminar",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                return self._json({"quedan": s.eliminar(t), "carpeta": str(t.carpeta)})
            if metodo == "POST" and ruta == ("descartar",) and len(partes) == 3:
                s.descartar_propuesta(s.trabajo(partes[2]))
                return self._json({"ok": True})
            if metodo == "POST" and ruta == ("abrir",) and len(partes) == 3:
                _abrir_carpeta(s.trabajo(partes[2]).carpeta)
                return self._json({"ok": True})
            if metodo == "GET" and ruta == ("audio",) and len(partes) == 3:
                return self._archivo(s.trabajo(partes[2]).audio, rango=True)
            if metodo == "GET" and ruta == ("archivo",) and len(partes) == 4:
                t = s.trabajo(partes[2])
                # Solo los documentos de esta transcripción, por su nombre exacto.
                destino = next((a for a in t.carpeta.iterdir() if a.name == partes[3]
                                and a.name.startswith(t.base) and a.suffix in (".docx", ".txt", ".srt")), None)
                if destino is None:
                    return self._error(404, "No existe ese documento.")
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
        parcial = t.carpeta / "subida.parcial"
        restante = int(self.headers.get("Content-Length") or 0)
        try:
            with parcial.open("wb") as salida:
                while restante > 0:
                    bloque = self.rfile.read(min(restante, 1 << 20))
                    if not bloque:
                        raise ConnectionError("La subida se ha interrumpido.")
                    salida.write(bloque)
                    restante -= len(bloque)
            os.replace(parcial, t.carpeta / f"original{Path(nombre).suffix.lower()}")
        except Exception:
            self.close_connection = True
            self.servicio.descartar_subida(t)  # no dejar en el disco medio vídeo de un juicio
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
        nombre = "/".join(partes) or "index.html"
        tipo = PAGINA.get(nombre)
        if tipo is None:
            return self._error(404, "No existe.")
        cuerpo = (ESTATICOS / nombre).read_bytes()
        if nombre == "index.html":
            cuerpo = cuerpo.replace(b"__TOKEN__", self.token.encode())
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
        self.send_response(codigo)
        self.send_header("Content-Type", TIPOS.get(ruta.suffix, "application/octet-stream"))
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
            except ConnectionError:
                self.close_connection = True  # el reproductor cancela peticiones al saltar de minuto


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


def ocupar(carpeta: Path):
    """Reserva la carpeta para este programa. Devuelve None si otra ventana ya la está usando.

    Con dos ventanas a la vez, cada una guardaría encima de las correcciones de la otra. La
    reserva la quita el sistema al cerrar el programa, aunque se cierre de golpe.
    """
    carpeta.mkdir(parents=True, exist_ok=True)
    marca = (carpeta / ".abierto").open("a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            marca.seek(0)
            msvcrt.locking(marca.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(marca, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            marca.close()
            return None
        # La unidad no admite reservas (algunas de red): se sigue sin ella.
    return marca


def main(argumentos: list[str] | None = None) -> int:
    import argparse

    analizador = argparse.ArgumentParser(prog="transcriptor.web", description="Abre la interfaz del transcriptor.")
    analizador.add_argument("--puerto", type=int, default=0, help="puerto local (por defecto, uno libre)")
    analizador.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    opciones = analizador.parse_args(argumentos)

    carpeta = carpeta_trabajo()
    reserva = ocupar(carpeta)
    ultima = carpeta / ".direccion"
    if reserva is None:
        print("El Transcriptor ya está abierto en otra ventana.")
        if ultima.exists() and not opciones.no_abrir:
            webbrowser.open(ultima.read_text(encoding="utf-8"))
        return 0
    servidor, _ = crear_servidor(opciones.puerto, carpeta)
    direccion = f"http://127.0.0.1:{servidor.server_port}/"
    ultima.write_text(direccion, encoding="utf-8")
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
