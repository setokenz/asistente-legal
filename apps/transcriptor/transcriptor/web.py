"""Interfaz del transcriptor: una página en el navegador servida desde este ordenador.

    python -m transcriptor.web

Escucha solo en 127.0.0.1 y exige en cada petición a /api un código que se
genera al arrancar y va dentro de la página, para que ninguna web ajena pueda
usarla. Cada transcripción se guarda en su propia carpeta, dentro de
Documentos/Transcripciones o de la que se elija, con el sonido (para escucharlo
al corregir) y los documentos. La copia del vídeo se borra en cuanto se extrae el sonido.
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
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, actualizar
from .agentes import escribir_agentes
from .audio import ErrorAudio, extraer
from .modelo import Transcripcion, ajustar_turnos, escribir_atomico, texto_de
from .motores.deepgram import ErrorDeepgram
from .motores.local import ErrorLocal
from .preguntas import huella, lineas, pasajes, plantear, responder
from .preguntas import situar as situar_citas
from .proceso import CARPETA_PROGRAMA, carpeta_trabajo, cargar_env, guardar_clave, hay_clave, transcribir_audio
from .revision import MODELO, NOMBRE_CLAVE_IA, ErrorRevision, aplicar, poner_nombres, revisar, situar, vigentes
from .salida import escribir_documentos, escribir_docx, escribir_respuesta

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
    ".json": "application/json; charset=utf-8",
}
EXTENSIONES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mts", ".wmv",
               ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma"}
MAX_DESHACER = 100
MAX_RUTA = 255  # Windows no abre rutas de más de 260 caracteres
MODOS_REVISION = ("no", "proponer", "aplicar")  # qué hacer con la IA al terminar de transcribir
ESPERADOS = (ValueError, ErrorAudio, ErrorDeepgram, ErrorLocal, ErrorRevision, actualizar.ErrorActualizacion)  # fallos que ya se explican solos


@dataclass
class Trabajo:
    id: str
    nombre: str
    carpeta: Path
    base: str  # nombre de los documentos, sin extensión
    estado: str = "en cola"  # subiendo, en cola, extrayendo, transcribiendo, revisando, lista, error
    mensaje: str = ""
    nota: str = ""  # lo que queda por hacer en una transcripción lista
    nota_error: bool = False
    desde: float = field(default_factory=time.time)
    opciones: dict = field(default_factory=dict)
    historial: list = field(default_factory=list)  # (hablantes, nombres, propuesta de la IA)
    reintentable: bool = False
    revisando: bool = False
    consulta: dict | None = None  # pregunta que Claude está contestando: titulo, desde, bloques, parada
    fallo: dict | None = None  # última pregunta que no se pudo contestar
    fuera: bool = False  # guardada en una carpeta elegida, no en la habitual
    ausente: bool = False  # esa carpeta no se encuentra (disco o unidad de red sin conectar)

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
                "segundos": round(time.time() - self.desde), "reintentable": self.reintentable,
                "nota": self.nota, "nota_error": self.nota_error, "ausente": self.ausente,
                "carpeta": str(self.carpeta.parent) if self.fuera else ""}


class Servicio:
    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.trabajos: dict[str, Trabajo] = {}
        self.cerrojo = threading.RLock()  # leer y guardar transcripciones
        self.cerrojo_documentos = threading.Lock()
        self.cola: queue.Queue[Trabajo] = queue.Queue()
        self.ajustes = self._leer_ajustes()
        self.peticiones = 0  # órdenes que se están atendiendo ahora
        self.actualizando = False
        self.cambio: actualizar.Cambio | None = None  # versión nueva ya puesta: falta volver a abrir
        self.aviso: dict | None = None  # lo que hay que contar al abrir la página
        self._cargar_anteriores()
        threading.Thread(target=self._procesar, daemon=True).start()

    # --- Ajustes ------------------------------------------------------------------

    def _leer_ajustes(self) -> dict:
        """Última carpeta y modo de revisión elegidos, y dónde está lo guardado fuera de la habitual."""
        archivo = self.carpeta / ".ajustes.json"
        datos: dict = {}
        if archivo.exists():
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
                if not isinstance(datos, dict):
                    raise ValueError
            except ValueError:
                datos = {}
                os.replace(archivo, archivo.with_name(".ajustes.dañado.json"))
        modo = datos.get("revision")
        return {"destino": str(datos.get("destino") or ""), "revision": modo if modo in MODOS_REVISION else "no",
                "fuera": dict(datos.get("fuera") or {})}  # carpeta de la transcripción → nombre del vídeo

    def _guardar_ajustes(self) -> None:
        escribir_atomico(self.carpeta / ".ajustes.json", json.dumps(self.ajustes, ensure_ascii=False, indent=1))

    def elegir_destino(self, texto: str) -> str:
        """Fija dónde se guardan las próximas transcripciones. Vacío: la carpeta habitual."""
        ruta = comprobar_carpeta(texto) if texto.strip() else self.carpeta
        with self.cerrojo:
            self.ajustes["destino"] = "" if _misma(ruta, self.carpeta) else str(ruta)
            self._guardar_ajustes()
        return self.destino

    def elegir_revision(self, modo: str) -> None:
        if modo not in MODOS_REVISION:
            raise ValueError("Opción de revisión desconocida.")
        with self.cerrojo:
            self.ajustes["revision"] = modo
            self._guardar_ajustes()

    @property
    def destino(self) -> str:
        return self.ajustes["destino"] or str(self.carpeta)

    def _olvidar(self, t: Trabajo) -> None:
        if self.ajustes["fuera"].pop(str(t.carpeta), None) is not None:
            self._guardar_ajustes()

    # --- Versión nueva ------------------------------------------------------------

    def version(self, ahora: bool = False) -> dict:
        nueva = actualizar.comprobar(ahora)
        aviso, self.aviso = self.aviso, None
        return {"version": __version__, "aviso": aviso, "web": actualizar.WEB,
                "acceso": sys.platform == "win32" and actualizar.instalable(),
                "nueva": nueva and {"numero": nueva["numero"], "cambios": nueva["cambios"],
                                    "instalable": actualizar.instalable()}}

    def actualizar(self) -> bool:
        """Instala la última versión. Al volver, el programa tiene que cerrarse y abrirse otra vez."""
        with self.cerrojo:
            if self.actualizando:
                raise ValueError("Ya se está actualizando.")
            # La propia orden de actualizar cuenta como una petición.
            if self.peticiones > 1 or any(t.estado not in ("lista", "error") or t.consulta for t in self.trabajos.values()):
                raise ValueError("Hay algo a medias: una subida, una transcripción, una revisión o una pregunta. "
                                 "Actualiza cuando termine.")
            self.actualizando = True  # desde aquí no se admite ninguna orden más
        try:
            self.cambio = actualizar.instalar()
        finally:
            self.actualizando = self.cambio is not None
        return self.actualizando

    # --- Trabajos -----------------------------------------------------------------

    def _cargar_anteriores(self) -> None:
        for carpeta in self.carpeta.iterdir():
            if carpeta.is_dir():
                t = self._cargar(carpeta)
                if t is not None:
                    self.trabajos[t.id] = t
        # De las carpetas elegidas solo se miran las que creó el programa, nunca lo demás que haya.
        for texto, nombre in list(self.ajustes["fuera"].items()):
            carpeta = Path(texto)
            try:
                t = self._cargar(carpeta) if carpeta.is_dir() else self._ausente(carpeta, nombre)
            except OSError:
                t = self._ausente(carpeta, nombre)
            if t is None:
                del self.ajustes["fuera"][texto]
                self._guardar_ajustes()
                continue
            t.fuera = True
            raiz, n = t.id, 2
            while t.id in self.trabajos:
                t.id, n = f"{raiz}_{n}", n + 1
            self.trabajos[t.id] = t

    def _cargar(self, carpeta: Path) -> Trabajo | None:
        archivo = next(iter(sorted(carpeta.glob("*.transcripcion.json"))), None)
        return self._interrumpido(carpeta) if archivo is None else self._terminado(carpeta, archivo)

    def _ausente(self, carpeta: Path, nombre: str) -> Trabajo:
        return Trabajo(carpeta.name, nombre, carpeta, f"{carpeta.name}.transcripcion", "error",
                       f"No encuentro su carpeta: {carpeta}. Si está en un disco o en una unidad de red, conéctalo "
                       "y vuelve a abrir el programa.", desde=0, ausente=True)

    def _terminado(self, carpeta: Path, archivo: Path) -> Trabajo:
        t = Trabajo(carpeta.name, carpeta.name, carpeta, archivo.stem, "lista", desde=archivo.stat().st_mtime)
        try:
            tr = Transcripcion.cargar(archivo)
            t.nombre = tr.origen
            self._poner_nota(t, tr, self.propuesta(t))
        except Exception:
            # Antes no aparecía en la lista, como si se hubiera borrado.
            t.estado, t.mensaje = "error", "El archivo de la transcripción está dañado."
            t.reintentable = t.audio.exists()
            if t.reintentable:
                t.mensaje += " «Reintentar» vuelve a transcribir el sonido, sin tus correcciones."
            return t
        if t.ficha.exists():  # se cerró con la transcripción hecha, durante la revisión automática
            if not (carpeta / "revision.json").exists():
                t.nota, t.nota_error = "Sin la revisión con IA: el programa se cerró antes. Pídela al abrirla.", True
            t.ficha.unlink()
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

    def nuevo(self, nombre: str, opciones: dict, destino: str = "") -> Trabajo:
        nombre = Path(nombre).name or "grabacion"
        padre = comprobar_carpeta(destino) if destino else self.carpeta
        fuera = not _misma(padre, self.carpeta)
        padre = padre if fuera else self.carpeta
        # Lo que cabe para los nombres: el más largo es «carpeta/id_2/nombre.transcripcion.respuesta-999 (20).docx».
        hueco = MAX_RUTA - len(str(padre.resolve())) - len("/_99/.transcripcion.respuesta-999 (20).docx")
        if hueco < 24:
            raise ValueError("La ruta de esa carpeta es demasiado larga para Windows. Elige otra más corta.")
        raiz = re.sub(r"[^\w.-]+", "_", Path(nombre).stem)[:min(60, hueco // 2)].strip("._") or "grabacion"
        with self.cerrojo:
            identificador, n = raiz, 2
            while identificador in self.trabajos or (padre / identificador).exists():
                identificador, n = f"{raiz}_{n}", n + 1
            carpeta = padre / identificador
            carpeta.mkdir(parents=True)
            base = (Path(nombre).stem[:min(80, hueco - len(raiz))].rstrip(" .") or "grabacion") + ".transcripcion"
            t = Trabajo(identificador, nombre, carpeta, base, "subiendo", opciones=opciones, fuera=fuera)
            escribir_atomico(t.ficha, json.dumps({"nombre": nombre, "base": base, "opciones": opciones},
                                                 ensure_ascii=False))
            self.trabajos[identificador] = t
            if fuera:
                self.ajustes["fuera"][str(carpeta)] = nombre
                self._guardar_ajustes()
        return t

    def encolar(self, t: Trabajo) -> None:
        t.estado, t.mensaje, t.desde, t.reintentable = "en cola", "", time.time(), False
        t.nota, t.nota_error = "", False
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
        modo = o.get("revision", "no")
        with self.cerrojo:
            self._guardar(t, transcripcion)
            if modo == "no":
                t.ficha.unlink(missing_ok=True)
        self._documentos_al_terminar(t)  # antes de la revisión: si falla, ya está todo lo demás
        if modo != "no":
            self._revisar_al_terminar(t, modo == "aplicar")
            t.ficha.unlink(missing_ok=True)

    def _documentos_al_terminar(self, t: Trabajo) -> None:
        try:
            self.documentos(t)
        except Exception:  # la transcripción ya está guardada; el Word se genera al pedirlo
            traceback.print_exc()

    def _revisar_al_terminar(self, t: Trabajo, aplicarla: bool) -> None:
        """Revisión con IA pedida antes de transcribir. Si falla, la transcripción queda lista igual."""
        t.estado, t.mensaje, t.desde = "revisando", "Claude revisa quién habla…", time.time()
        try:
            propuesta = self.revisar(t)
            if aplicarla and propuesta["cambios"]:
                self.editar(t, {"op": "revision", "cambios": [c["id"] for c in propuesta["cambios"]]}, automatica=True)
        except Exception as error:
            if not isinstance(error, ESPERADOS):
                traceback.print_exc()
            t.nota, t.nota_error = f"Transcrita, pero sin la revisión con IA. {error}", True
            return
        self._documentos_al_terminar(t)

    def trabajo(self, identificador: str) -> Trabajo:
        t = self.trabajos.get(identificador)
        if t is None:
            raise LookupError("No existe esa transcripción.")
        return t

    def _archivos(self, t: Trabajo) -> list[Path]:
        """Lo que ha creado el programa en la carpeta del trabajo (y nada más)."""
        nuestros = {"audio.flac", "audio.parcial.flac", "subida.parcial", "trabajo.json", "revision.json", "preguntas.json"}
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
            if t.estado not in ("lista", "error") or t.revisando or t.consulta:
                raise ValueError("Espera a que termine para eliminarla.")
            quedan = False if t.ausente else self._borrar_archivos(t)
            del self.trabajos[t.id]
            self._olvidar(t)
        return quedan

    def descartar_subida(self, t: Trabajo) -> None:
        with self.cerrojo:
            self.trabajos.pop(t.id, None)
            self._borrar_archivos(t)
            self._olvidar(t)

    # --- Edición ------------------------------------------------------------------

    def _leer(self, t: Trabajo) -> Transcripcion:
        with self.cerrojo:
            return Transcripcion.cargar(t.json)

    def _guardar(self, t: Trabajo, tr: Transcripcion) -> None:
        tr.guardar(t.json)
        self._al_dia(t, tr)

    def _al_dia(self, t: Trabajo, tr: Transcripcion | None = None) -> None:
        """Pone al día lo que depende de la transcripción: la nota de la lista y el archivo para agentes."""
        with self.cerrojo:
            tr = tr or self._leer(t)
            propuesta = self.propuesta(t, tr)
            self._poner_nota(t, tr, propuesta)
            try:
                escribir_agentes(tr, t.carpeta / f"{t.base}.ia.json", propuesta)
            except OSError:  # abierto en otro programa: la corrección ya está guardada, que es lo que importa
                traceback.print_exc()

    def _poner_nota(self, t: Trabajo, tr: Transcripcion, propuesta: dict | None) -> None:
        n = len(vigentes(tr, propuesta))
        if not n:
            t.nota = ""
        elif propuesta.get("aplicada"):
            t.nota = "1 cambio de la IA sin comprobar" if n == 1 else f"{n} cambios de la IA sin comprobar"
        else:
            t.nota = "1 propuesta de la IA por revisar" if n == 1 else f"{n} propuestas de la IA por revisar"
        t.nota_error = False

    def vista(self, t: Trabajo) -> dict:
        tr = self._leer(t)
        intervenciones, indice = [], 0
        for i in tr.intervenciones():
            n = len(i.palabras)
            intervenciones.append({
                "h": i.hablante, "inicio": i.inicio, "fin": i.fin, "desde": indice,
                # La cuarta casilla, solo en las corregidas, es lo que había puesto el sistema.
                "palabras": [[p.texto, p.dudosa, p.inicio, *([p.original] if p.corregida else [])] for p in i.palabras],
            })
            indice += n
        cuentas: dict = {}
        for p in tr.palabras:
            cuentas[p.hablante] = cuentas.get(p.hablante, 0) + bool(p.texto)
        return {
            "id": t.id, "origen": tr.origen, "duracion": tr.duracion, "modelo": f"{tr.motor} ({tr.modelo})",
            "hablantes": [{"n": n, "nombre": tr.nombre(n), "propio": str(n) in tr.nombres,
                           "palabras": cuentas.get(n, 0)} for n in tr.hablantes()],
            "intervenciones": intervenciones, "version": len(tr.movimientos), "correcciones": len(tr.correcciones()),
            "deshacer": bool(t.historial), "audio": t.audio.exists(),
        }

    def _anotar(self, t: Trabajo, antes: dict) -> None:
        t.historial.append(antes)
        del t.historial[:-MAX_DESHACER]

    def _deshacer(self, t: Trabajo, tr: Transcripcion) -> None:
        if not t.historial:
            raise ValueError("No hay nada que deshacer.")
        antes = t.historial[-1]
        if "palabras" in antes:  # una corrección del texto
            tr.reponer(antes["desde"], antes["cuantas"], antes["palabras"])
        else:
            for p, h in zip(tr.palabras, antes["hablantes"]):
                p.hablante = h
            tr.nombres = dict(antes["nombres"])
            if antes["propuesta"] is not None:  # se deshace una revisión aplicada: vuelven sus propuestas
                self._guardar_propuesta(t, antes["propuesta"])
        self._guardar(t, tr)
        t.historial.pop()

    def _tramo(self, tr: Transcripcion, orden: dict) -> tuple[int, int]:
        """Las palabras que señala la orden. Se eligieron en la pantalla, que puede ir una corrección por detrás."""
        desde, hasta = int(orden["desde"]), int(orden["hasta"])
        tramo = tr.situar(desde, hasta, int(orden.get("version", len(tr.movimientos))))
        if tramo is None or not 0 <= tramo[0] <= tramo[1] < len(tr.palabras):
            raise ValueError("Ese tramo no existe.")
        return tramo

    def _corregir_texto(self, t: Trabajo, tr: Transcripcion, orden: dict) -> None:
        desde, hasta = self._tramo(tr, orden)
        if "antes" in orden and orden["antes"] != texto_de(tr.palabras[desde:hasta + 1]):
            raise ValueError("Esa frase ha cambiado mientras la corregías. Vuelve a abrirla.")
        largo = len(tr.palabras)
        habia = (tr.restaurar_texto(desde, hasta) if orden.get("restaurar") else
                 tr.corregir_texto(desde, hasta, str(orden["texto"])))
        if habia is None:
            return
        tr.guardar(t.json)
        self._anotar(t, {"desde": desde, "cuantas": hasta - desde + 1 + len(tr.palabras) - largo, "palabras": habia})
        self._al_dia(t, tr)

    def editar(self, t: Trabajo, orden: dict, automatica: bool = False) -> dict:
        """Hace un cambio. `automatica`: es la revisión con IA aplicada sola, y se anota para comprobarla."""
        with self.cerrojo:
            tr = self._leer(t)
            op = orden.get("op")
            if op == "deshacer":
                self._deshacer(t, tr)
                return self.vista(t)
            if op == "texto":
                self._corregir_texto(t, tr, orden)
                return self.vista(t)

            propuesta = self.propuesta(t, tr) if op == "revision" else None
            antes = {"hablantes": [p.hablante for p in tr.palabras], "nombres": dict(tr.nombres), "propuesta": propuesta}
            if op == "asignar":
                desde, hasta = self._tramo(tr, orden)
                destino = tr.nuevo_hablante() if orden["hablante"] == "nuevo" else int(orden["hablante"])
                for p in tr.palabras[desde:hasta + 1]:
                    p.hablante = destino
            elif op == "ajustar":
                ajustar_turnos(tr.palabras)
            elif op == "revision":
                if propuesta is None:
                    raise ValueError("No hay ninguna revisión pendiente.")
                hecho = aplicar(tr, propuesta, [int(x) for x in orden.get("cambios", [])],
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
            if op == "revision" and automatica:
                self._guardar_propuesta(t, hecho)
            elif op == "revision":
                (t.carpeta / "revision.json").unlink(missing_ok=True)
            self._al_dia(t, tr)
            return self.vista(t)

    def propuesta(self, t: Trabajo, tr: Transcripcion | None = None) -> dict | None:
        """La revisión con IA guardada, con sus frases donde están ahora."""
        archivo = t.carpeta / "revision.json"
        with self.cerrojo:
            try:
                if not archivo.exists():
                    return None
                return situar(tr or self._leer(t), json.loads(archivo.read_text(encoding="utf-8")))
            except ValueError:  # guardado a medias por una versión anterior: se puede pedir otra
                return None

    def _guardar_propuesta(self, t: Trabajo, propuesta: dict) -> None:
        escribir_atomico(t.carpeta / "revision.json", json.dumps(propuesta, ensure_ascii=False))

    def descartar_propuesta(self, t: Trabajo) -> None:
        with self.cerrojo:
            (t.carpeta / "revision.json").unlink(missing_ok=True)
            self._al_dia(t)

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
                antes = {"hablantes": [p.hablante for p in tr.palabras], "nombres": dict(tr.nombres), "propuesta": None}
                if poner_nombres(tr, propuesta):
                    tr.guardar(t.json)
                    self._anotar(t, antes)
                self._guardar_propuesta(t, propuesta)
                self._al_dia(t, tr)
                return situar(tr, propuesta)
        finally:
            t.revisando = False

    # --- Preguntas ----------------------------------------------------------------

    def _preguntas(self, t: Trabajo) -> dict:
        archivo = t.carpeta / "preguntas.json"
        with self.cerrojo:
            if archivo.exists():
                try:
                    datos = json.loads(archivo.read_text(encoding="utf-8"))
                    return {"ultima": int(datos["ultima"]), "respuestas": list(datos["respuestas"])}
                except (ValueError, KeyError, TypeError):  # se aparta: no debe impedir preguntar de nuevo
                    os.replace(archivo, archivo.with_name("preguntas.dañado.json"))
            return {"ultima": 0, "respuestas": []}

    def _guardar_preguntas(self, t: Trabajo, datos: dict) -> None:
        escribir_atomico(t.carpeta / "preguntas.json", json.dumps(datos, ensure_ascii=False))

    def respuestas(self, t: Trabajo, todas: bool = False) -> dict:
        """Lo preguntado hasta ahora. Mientras se contesta una pregunta, solo cómo va esa (o también las otras, con `todas`).

        `version` dice con qué texto casan las citas: la pantalla no debe leerlas sobre otro.
        """
        with self.cerrojo:
            c, tr = t.consulta, self._leer(t)
            version = len(tr.movimientos)
            hechas = self._preguntas(t)["respuestas"] if c is None or todas else []
        actual = huella(pasajes(tr)) if hechas else ""
        respuestas = [
            {"id": r["id"], "titulo": r["titulo"], "fecha": r["fecha"], "modelo": r["modelo"], "cortada": r["cortada"],
             "desfasada": r["huella"] != actual,
             "filas": lineas(situar_citas(tr, r["bloques"], r.get("movimientos", 0)))} for r in hechas]
        if c is None:
            return {"version": version, "pendiente": None, "fallo": t.fallo, "respuestas": respuestas}
        pendiente = {"titulo": c["titulo"], "segundos": round(time.time() - c["desde"]),
                     "filas": lineas(situar_citas(tr, c["bloques"], c["movimientos"]))}
        return {"version": version, "pendiente": pendiente, **({"respuestas": respuestas} if todas else {})}

    def preguntar(self, t: Trabajo, orden: dict) -> dict:
        """Empieza a contestar una pregunta. La respuesta llega aparte, para poder verla según se escribe."""
        cargar_env()
        clave = os.environ.get(NOMBRE_CLAVE_IA)
        if not clave:
            raise ValueError("Falta la clave de Anthropic. Escríbela en «Claves».")
        with self.cerrojo:
            if t.consulta is not None:
                raise ValueError("Espera a que termine la respuesta anterior.")
            tr = self._leer(t)
            pregunta = plantear(tr, orden)
            c = {"titulo": pregunta["titulo"], "desde": time.time(), "bloques": [], "parada": False, "pregunta": pregunta,
                 "huella": huella(pasajes(tr)), "movimientos": len(tr.movimientos)}
            t.consulta, t.fallo = c, None
        threading.Thread(target=self._contestar, args=(t, tr, c, self._preguntas(t)["respuestas"], clave), daemon=True).start()
        return self.respuestas(t)

    def _contestar(self, t: Trabajo, tr: Transcripcion, c: dict, previas: list[dict], clave: str) -> None:
        def avance(bloques: list[dict]) -> None:
            c["bloques"] = bloques

        try:
            respuesta = responder(tr, c["pregunta"], previas, clave, avance, lambda: c["parada"])
        except Exception as error:
            if not isinstance(error, ESPERADOS):
                traceback.print_exc()
            with self.cerrojo:
                if not c["parada"]:
                    t.consulta = None
                    t.fallo = {"titulo": c["titulo"], "mensaje": str(error) or error.__class__.__name__,
                               "orden": {k: c["pregunta"][k] for k in ("boton", "persona", "texto")}}
            return
        with self.cerrojo:
            if not c["parada"]:  # si se ha parado, ya se guardó lo que hubiera
                self._anotar_respuesta(t, respuesta)

    def _anotar_respuesta(self, t: Trabajo, respuesta: dict) -> None:
        try:
            datos = self._preguntas(t)
            datos["ultima"] += 1  # el número no se reutiliza: es el nombre de su Word
            datos["respuestas"].append({"id": datos["ultima"], "fecha": date.today().isoformat(), **respuesta})
            self._guardar_preguntas(t, datos)
        except OSError as error:
            t.fallo = {"titulo": respuesta["titulo"], "mensaje": f"No se ha podido guardar la respuesta: {error}",
                       "orden": {k: respuesta[k] for k in ("boton", "persona", "texto")}}
        finally:
            t.consulta = None

    def parar_pregunta(self, t: Trabajo) -> None:
        """Deja de esperar la respuesta y guarda lo que ya estuviera escrito."""
        with self.cerrojo:
            c = t.consulta
            if c is None:
                return
            c["parada"] = True
            if any(b["texto"].strip() for b in c["bloques"]):
                self._anotar_respuesta(t, {**c["pregunta"], "modelo": MODELO, "huella": c["huella"], "movimientos": c["movimientos"],
                                           "bloques": c["bloques"], "cortada": True})
            t.consulta = None

    def _respuesta(self, t: Trabajo, numero: int) -> dict:
        r = next((r for r in self._preguntas(t)["respuestas"] if r["id"] == numero), None)
        if r is None:
            raise LookupError("Esa respuesta ya no existe.")
        return r

    def borrar_respuesta(self, t: Trabajo, numero: int | None) -> None:
        with self.cerrojo:
            t.fallo = None
            datos = self._preguntas(t)
            datos["respuestas"] = [r for r in datos["respuestas"] if numero is not None and r["id"] != numero]
            self._guardar_preguntas(t, datos)

    def respuesta_en_word(self, t: Trabajo, numero: int) -> Path:
        with self.cerrojo:
            tr, r = self._leer(t), self._respuesta(t, numero)
            r = {**r, "bloques": situar_citas(tr, r["bloques"], r.get("movimientos", 0))}
        with self.cerrojo_documentos:
            return escribir_respuesta(tr, r, t.carpeta / f"{t.base}.respuesta-{numero}.docx",
                                      r["huella"] != huella(pasajes(tr)))

    def documentos(self, t: Trabajo, solo: set[int] | None = None) -> Path:
        """Genera los documentos (o el Word solo con unas personas) y devuelve la ruta del Word."""
        with self.cerrojo:
            tr = self._leer(t)
            propuesta = self.propuesta(t, tr)
        with self.cerrojo_documentos:
            if not solo:
                return escribir_documentos(tr, t.carpeta, t.base, propuesta)[0]
            nombres = "-".join(re.sub(r"[^\w]+", "_", tr.nombre(h)).strip("_") for h in sorted(solo))
            hueco = MAX_RUTA - len(str((t.carpeta / t.base).resolve())) - len(". (20).docx")
            nombres = nombres[:max(0, min(80, hueco))].strip("_-") or "filtrado"
            return escribir_docx(tr, t.carpeta / f"{t.base}.{nombres}.docx", solo, propuesta)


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
        if self.servicio.actualizando:  # que el navegador no siga hablando con la versión vieja
            self.send_header("Connection", "close")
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
        s = self.servicio
        with s.cerrojo:
            admitida = not s.actualizando
            s.peticiones += admitida
        if not admitida:
            self.close_connection = True  # queda sin leer lo que enviaba
            return self._error(503, "El Transcriptor se está actualizando. Espera unos segundos.")
        try:
            self._atender("POST")
        finally:
            with s.cerrojo:
                s.peticiones -= 1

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
                                   "carpeta": str(s.carpeta), "destino": s.destino,
                                   "revision": s.ajustes["revision"], "version": __version__,
                                   "trabajos": [t.resumen() for t in trabajos]})
            if metodo == "GET" and partes[1:] == ["version"]:
                return self._json(s.version("ahora" in consulta))
            if metodo == "POST" and partes[1:] == ["version"]:
                return self._version(self._leer_json().get("op"))
            if metodo == "POST" and partes[1:] == ["clave"]:
                datos = self._leer_json()
                nombre = NOMBRE_CLAVE_IA if datos.get("servicio") == "anthropic" else "DEEPGRAM_API_KEY"
                guardar_clave(str(datos.get("clave", "")), nombre)
                return self._json({"guardada": nombre})
            if metodo == "POST" and partes[1:] == ["destino"]:
                datos = self._leer_json()
                if datos.get("ventana"):  # abre la ventana de Windows para elegirla
                    elegida = elegir_carpeta(s.destino)
                    return self._json({"destino": s.elegir_destino(elegida) if elegida else None})
                return self._json({"destino": s.elegir_destino(str(datos.get("carpeta", "")))})
            if metodo == "POST" and partes[1:] == ["ajustes"]:
                s.elegir_revision(str(self._leer_json().get("revision", "")))
                return self._json({"ok": True})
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
            if metodo == "POST" and ruta == ("agentes",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if t.estado != "lista":
                    return self._error(409, "Esta transcripción aún no está lista.")
                s._al_dia(t)
                return self._json({"archivo": f"{t.base}.ia.json"})
            if ruta == ("preguntas",) and len(partes) == 3:
                t = s.trabajo(partes[2])
                if t.estado != "lista":
                    return self._error(409, "Esta transcripción aún no está lista.")
                if metodo == "GET":
                    return self._json(s.respuestas(t, "todas" in consulta))
                datos = self._leer_json()
                op = datos.get("op")
                if op == "preguntar":
                    return self._json(s.preguntar(t, datos))
                if op == "word":
                    return self._json({"docx": s.respuesta_en_word(t, int(datos["id"])).name})
                if op == "parar":
                    s.parar_pregunta(t)
                elif op == "borrar":
                    s.borrar_respuesta(t, None if datos.get("id") is None else int(datos["id"]))
                else:
                    raise ValueError("Operación desconocida.")
                return self._json(s.respuestas(t))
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
                                and a.name.startswith(t.base) and a.name.endswith((".docx", ".txt", ".srt", ".ia.json"))),
                               None)
                if destino is None:
                    return self._error(404, "No existe ese documento.")
                nombre = urllib.parse.quote(destino.name)
                return self._archivo(destino, descarga=f"attachment; filename*=UTF-8''{nombre}")
            return self._error(404, "No existe.")
        except (ConnectionError, TimeoutError):
            self.close_connection = True  # el navegador ha cortado; no hay a quién responder
        except SinVentana as error:
            self._error(501, str(error))
        except actualizar.ErrorActualizacion as error:
            self._error(502, str(error))
        except LookupError as error:
            self._error(404, str(error))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._error(400, str(error) or "Petición incorrecta.")
        except Exception as error:
            traceback.print_exc()
            self._error(500, f"Error inesperado: {error}")

    def _version(self, op: str | None) -> None:
        if op == "despues":
            actualizar.posponer()
        elif op == "acceso":
            actualizar.acceso_directo()
        elif op == "instalar":
            if self.servicio.actualizar():
                self._json({"reinicia": True})
                # Primero sale la respuesta; después se cierra el servidor y `main` lo vuelve a abrir.
                return threading.Timer(0.3, self.server.shutdown).start()
            return self._json({"reinicia": False})
        else:
            raise ValueError("Orden desconocida.")
        self._json({"ok": True})

    def _subir(self, consulta: dict) -> None:
        nombre = (consulta.get("nombre") or ["grabacion"])[0]
        if Path(nombre).suffix.lower() not in EXTENSIONES:
            # Se ha leído la petición entera para no dejar el canal a medias.
            self._descartar_cuerpo()
            return self._error(400, f"«{nombre}» no parece un vídeo ni un audio.")
        opciones = json.loads((consulta.get("opciones") or ["{}"])[0])
        destino = str(opciones.get("carpeta") or "")
        opciones = {
            "terminos": [t.strip() for t in str(opciones.get("terminos", "")).replace("\n", ",").split(",")
                         if t.strip()][:100],
            "servidor": "us" if opciones.get("servidor") == "us" else "eu",
            "permitir_mejora": bool(opciones.get("permitir_mejora")),
            "motor": "local" if opciones.get("motor") == "local" else "deepgram",
            "hablantes": int(opciones["hablantes"]) if str(opciones.get("hablantes") or "").isdigit() else None,
            "realzar": bool(opciones.get("realzar")),
            "revision": opciones["revision"] if opciones.get("revision") in MODOS_REVISION else "no",
        }
        try:
            t = self.servicio.nuevo(nombre, opciones, destino)
        except (ValueError, OSError) as error:
            self._descartar_cuerpo()
            return self._error(400, str(error))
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


def _misma(a: Path, b: Path) -> bool:
    return os.path.normcase(a.resolve()) == os.path.normcase(b.resolve())


def comprobar_carpeta(texto: str) -> Path:
    """La carpeta elegida, si existe y se puede escribir en ella."""
    ruta = Path(texto.strip().strip('"')).expanduser()
    if not ruta.is_absolute():
        raise ValueError("Escribe la ruta completa de la carpeta, por ejemplo C:\\Clientes\\Vista.")
    try:
        existe = ruta.is_dir()
    except OSError:
        existe = False
    if not existe:
        raise ValueError(f"No encuentro la carpeta «{ruta}». Comprueba que existe y que su disco está conectado.")
    prueba = ruta / f".transcriptor-{secrets.token_hex(4)}.tmp"
    try:
        prueba.touch()
        prueba.unlink()
    except OSError:
        raise ValueError(f"No tengo permiso para guardar en «{ruta}». Elige otra carpeta.") from None
    return ruta


# Va en un proceso aparte porque la ventana de elegir carpeta no convive bien con el servidor.
VENTANA_CARPETA = """
import sys
try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass
import tkinter
from tkinter import filedialog
raiz = tkinter.Tk()
raiz.withdraw()
raiz.attributes("-topmost", True)
raiz.update()
raiz.focus_force()
elegida = filedialog.askdirectory(parent=raiz, initialdir=sys.argv[1], mustexist=True,
                                  title="Elige dónde guardar las transcripciones")
sys.stdout.buffer.write(str(elegida or "").encode("utf-8"))
"""
_ventana_abierta = threading.Lock()


def elegir_carpeta(inicial: str) -> str:
    """Abre la ventana del sistema para elegir carpeta. Devuelve "" si se cancela."""
    if not _ventana_abierta.acquire(blocking=False):
        raise ValueError("La ventana para elegir carpeta ya está abierta. Mira detrás del navegador.")
    try:
        r = subprocess.run([sys.executable, "-c", VENTANA_CARPETA, inicial], capture_output=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        r = None
    finally:
        _ventana_abierta.release()
    if r is None or r.returncode != 0:
        raise SinVentana("No se ha podido abrir la ventana para elegir carpeta. Escribe aquí su ruta.")
    return r.stdout.decode("utf-8").strip()


class SinVentana(Exception):
    """El sistema no puede mostrar la ventana de elegir carpeta (falta tkinter o no hay pantalla)."""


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


def liberar(marca) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            marca.seek(0)
            msvcrt.locking(marca.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass  # no estaba reservada
    marca.close()


def reabrir(cambio: actualizar.Cambio, puerto: int, ultima: Path) -> int:
    """Abre la versión recién instalada en la misma dirección, para que la página siga valiendo.

    Este proceso se queda esperando porque la ventana negra es suya. Si la nueva no llega a abrirse,
    se vuelve a poner la anterior.
    """
    def abrir(resultado: str) -> int:
        ultima.unlink(missing_ok=True)
        entorno = dict(os.environ, PYTHONPATH=str(CARPETA_PROGRAMA))
        return subprocess.call([sys.executable, "-m", "transcriptor.web", "--puerto", str(puerto), "--no-abrir",
                                "--tras-actualizar", resultado], env=entorno)

    try:
        codigo = abrir("bien")
        if codigo != 0 and not ultima.exists():
            print("La versión nueva no se ha podido abrir. Vuelvo a la anterior.")
            cambio.deshacer()
            codigo = abrir("mal")
        return codigo
    except KeyboardInterrupt:
        return 0
    except actualizar.ErrorActualizacion as error:
        print(error)
        return 1


def main(argumentos: list[str] | None = None) -> int:
    import argparse

    analizador = argparse.ArgumentParser(prog="transcriptor.web", description="Abre la interfaz del transcriptor.")
    analizador.add_argument("--puerto", type=int, default=0, help="puerto local (por defecto, uno libre)")
    analizador.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    analizador.add_argument("--tras-actualizar", choices=("bien", "mal"), help=argparse.SUPPRESS)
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
    if opciones.tras_actualizar:
        actualizar.limpiar()
        bien = opciones.tras_actualizar == "bien"
        texto = (f"Actualizado. Ya tienes la versión {__version__}." if bien else
                 f"La versión nueva no se ha podido abrir en este ordenador. Sigues con la {__version__}.")
        Manejador.servicio.aviso = {"texto": texto, "error": not bien}
        print(f"\n{texto}")
    else:
        print("Transcriptor abierto en el navegador.")
        print(f"Si no se ha abierto solo, copia esta dirección en el navegador: {direccion}")
        print(f"Las transcripciones se guardan en: {Manejador.servicio.carpeta}")
    print("\nNo cierres esta ventana mientras uses el Transcriptor. Para salir, ciérrala.")
    if not opciones.no_abrir:
        threading.Timer(0.5, webbrowser.open, (direccion,)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        return 0
    servidor.server_close()
    liberar(reserva)
    cambio = Manejador.servicio.cambio
    return reabrir(cambio, servidor.server_port, ultima) if cambio else 0


if __name__ == "__main__":
    raise SystemExit(main())
