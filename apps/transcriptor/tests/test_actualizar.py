"""Pruebas de la actualización, con un GitHub de mentira y el programa en carpetas temporales.

    python -m unittest discover apps/transcriptor/tests
"""

import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import empaquetar  # noqa: E402
from transcriptor import __version__, actualizar, web  # noqa: E402
from transcriptor.actualizar import ErrorActualizacion  # noqa: E402

NUEVA = "99.0.0"


class GitHub(BaseHTTPRequestHandler):
    publicadas: list = []
    paquete = b""
    consultas = 0

    def do_GET(self):
        if self.path.startswith("/repos"):
            type(self).consultas += 1
            cuerpo = json.dumps(self.publicadas).encode()
        else:
            cuerpo = self.paquete
        self.send_response(200)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *_):
        pass


def publicacion(numero, url, sha256, **mas):
    return {"tag_name": f"transcriptor-v{numero}", "draft": False, "prerelease": True, "body": "",
            "assets": [{"name": "Transcriptor.zip", "browser_download_url": url, "digest": f"sha256:{sha256}"}], **mas}


def hacer_zip(archivos: dict) -> bytes:
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, cuerpo in archivos.items():
            z.writestr(nombre, cuerpo)
    return bufer.getvalue()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.github = ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=cls.github.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.github.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.github.shutdown()
        cls.github.server_close()

    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.raiz, ignore_errors=True)
        for parche in (
            mock.patch.dict(os.environ, {"TRANSCRIPTOR_CONFIG": str(self.raiz / "config"), "NO_PROXY": "127.0.0.1",
                                         "no_proxy": "127.0.0.1", "TRANSCRIPTOR_CARPETA": str(self.raiz / "trabajo")}),
            mock.patch.object(actualizar, "URL_CONSULTA", f"{self.url}/repos"),
            mock.patch.object(actualizar, "PREFIJO_DESCARGA", f"{self.url}/descargas/"),
        ):
            parche.start()
            self.addCleanup(parche.stop)
        GitHub.consultas = 0
        self.programa = self.raiz / "Transcriptor"
        self.archivos = empaquetar.contenido()
        self.poner(self.programa, self.archivos)
        # El programa instalado pregunta al GitHub de mentira.
        a = self.programa / "transcriptor/actualizar.py"
        a.write_text(a.read_text("utf-8").replace("https://api.github.com/repos/setokenz/asistente-legal/releases?per_page=100",
                     f"{self.url}/repos").replace("https://github.com/setokenz/asistente-legal/releases/download/",
                     f"{self.url}/descargas/"), "utf-8")
        self.publicar()

    def poner(self, carpeta, archivos):
        for nombre, cuerpo in archivos.items():
            (carpeta / nombre).parent.mkdir(parents=True, exist_ok=True)
            (carpeta / nombre).write_bytes(cuerpo)

    def publicar(self, cambia=None, numero=NUEVA, quita=()):
        """Publica una versión igual que esta, con otro número y los cambios dados."""
        archivos = {n: c for n, c in self.archivos.items() if n not in quita}
        archivos["transcriptor/__init__.py"] = f'__version__ = "{numero}"\n'.encode()
        archivos.update(cambia or {})
        GitHub.paquete = hacer_zip({f"Transcriptor/{n}": c for n, c in archivos.items()})
        GitHub.publicadas = [publicacion(numero, f"{self.url}/descargas/Transcriptor.zip",
                                         hashlib.sha256(GitHub.paquete).hexdigest(), body="- **Algo** nuevo\n- `Otra` cosa")]

    def foto(self):
        return {a.relative_to(self.programa).as_posix(): a.read_bytes() for a in self.programa.rglob("*")
                if a.is_file() and "__pycache__" not in a.parts}


class PruebasConsulta(Base):
    def test_elige_la_mas_alta_del_transcriptor(self):
        bien = "a" * 64
        url = f"{self.url}/descargas/x/Transcriptor.zip"
        elegida = actualizar.elegir([
            {"tag_name": "v100.0", "assets": [{"name": "FastSign-windows-x64.zip"}]},  # otra aplicación
            publicacion("0.9.0", url, bien), publicacion("0.10.0", url, bien), publicacion("0.2.0", url, bien),
            publicacion("50.0.0", url, bien, draft=True),
            publicacion("51.0.0", "https://otra.web/Transcriptor.zip", bien),
            publicacion("52.0.0", url, "corta"),
            {**publicacion("53.0.0", url, bien), "assets": []},
            {**publicacion("54.0.0", url, bien), "assets": [{"name": "Transcriptor.zip", "browser_download_url": url, "digest": None}]},
        ])
        self.assertEqual(elegida["numero"], "0.10.0")
        self.assertIsNone(actualizar.elegir([]))

    def test_pregunta_una_vez_al_dia_y_se_puede_posponer(self):
        self.assertEqual(actualizar.comprobar()["numero"], NUEVA)
        self.assertEqual(actualizar.comprobar()["cambios"], ["Algo nuevo", "Otra cosa"])
        self.assertEqual(GitHub.consultas, 1)
        actualizar.posponer()
        self.assertIsNone(actualizar.comprobar())
        self.assertEqual(actualizar.comprobar(ahora=True)["numero"], NUEVA)  # pedido a mano, sí
        with mock.patch("time.time", return_value=time.time() + 2 * actualizar.DIA):
            self.assertEqual(actualizar.comprobar()["numero"], NUEVA)
        self.assertEqual(GitHub.consultas, 3)

    def test_sin_novedades_sin_conexion_o_desactivado(self):
        self.publicar(numero=__version__)
        self.assertIsNone(actualizar.comprobar(ahora=True))
        with mock.patch.object(actualizar, "URL_CONSULTA", "http://127.0.0.1:9/repos"):
            with self.assertRaises(ErrorActualizacion):
                actualizar.comprobar(ahora=True)
            with mock.patch("time.time", return_value=time.time() + 2 * actualizar.DIA):
                self.assertIsNone(actualizar.comprobar())
        self.publicar()
        (self.raiz / "config/actualizaciones.json").write_text('{"avisar": false}', "utf-8")
        antes = GitHub.consultas
        self.assertIsNone(actualizar.comprobar())
        self.assertEqual(GitHub.consultas, antes)


class PruebasInstalar(Base):
    def test_cambia_el_programa_y_nada_mas(self):
        self.poner(self.programa, {".env": b"DEEPGRAM_API_KEY=x", "mis notas.txt": b"mias", "transcriptor/viejo.py": b"#"})
        self.publicar({"transcriptor/nuevo/cosa.py": b"X = 1\n", "README.md": b"otro"})
        cambio = actualizar.instalar(self.programa)
        foto = self.foto()
        self.assertIn(NUEVA.encode(), foto["transcriptor/__init__.py"])
        self.assertEqual((foto["README.md"], foto["transcriptor/nuevo/cosa.py"]), (b"otro", b"X = 1\n"))
        self.assertEqual((foto[".env"], foto["mis notas.txt"]), (b"DEEPGRAM_API_KEY=x", b"mias"))
        self.assertNotIn("transcriptor/viejo.py", foto)
        cambio.deshacer()
        actualizar.limpiar(self.programa)
        foto = self.foto()
        self.assertIn(__version__.encode(), foto["transcriptor/__init__.py"])
        self.assertEqual((foto["README.md"], foto["transcriptor/viejo.py"]), (self.archivos["README.md"], b"#"))
        self.assertNotIn("transcriptor/nuevo/cosa.py", foto)

    def falla(self, **parches):
        antes = self.foto()
        with mock.patch.multiple(actualizar, **parches) if parches else mock.patch.dict({}):
            with self.assertRaises(ErrorActualizacion) as caso:
                actualizar.instalar(self.programa)
        self.assertEqual(self.foto(), antes)
        return str(caso.exception)

    def test_si_algo_no_cuadra_no_cambia_nada(self):
        GitHub.paquete += b"x"
        self.assertIn("no coincide", self.falla())
        self.publicar({"transcriptor/salida.py": b"import no_existe_este_modulo\n"})
        with mock.patch("sys.stderr"):
            self.assertIn("no arranca", self.falla())
        self.publicar({"pyproject.toml": b'dependencies = [\n    "paquete-que-no-existe-xyz==9",\n]\n'})
        with mock.patch.dict(os.environ, {"PIP_NO_INDEX": "1"}):
            self.assertIn("lo que necesita", self.falla())

    def test_si_falla_a_mitad_vuelve_atras(self):
        original, hechos = actualizar.reemplazar, []

        def reemplazar(nuevo, ruta):
            if "nueva" in Path(nuevo).parts:
                hechos.append(ruta)
                if len(hechos) == 8:
                    raise PermissionError(13, "en uso")
            original(nuevo, ruta)

        self.publicar({n: c + b"\n" for n, c in self.archivos.items() if n.endswith((".py", ".js", ".md")) and "__init__" not in n})
        self.assertIn("en uso", self.falla(reemplazar=reemplazar))
        self.assertEqual(len(hechos), 8)

    def test_si_tampoco_se_puede_volver_atras_lo_dice(self):
        self.publicar({n: c + b"\n" for n, c in self.archivos.items() if n.endswith(".py") and "__init__" not in n})
        cambio = actualizar.instalar(self.programa)
        original = actualizar.reemplazar

        def reemplazar(nuevo, ruta):
            if Path(ruta).name == "audio.py":
                raise PermissionError(13, "en uso")
            original(nuevo, ruta)

        with mock.patch.object(actualizar, "reemplazar", reemplazar), self.assertRaisesRegex(ErrorActualizacion, "a medio"):
            cambio.deshacer()
        self.assertEqual(self.foto()["transcriptor/web.py"], self.archivos["transcriptor/web.py"])  # los demás, sí

    def test_el_arranque_bloqueado_no_impide_actualizar(self):
        """En Windows puede estar bloqueado el .cmd con el que se ha abierto el programa."""
        original = os.replace

        def replace(nuevo, ruta):
            if Path(ruta).name == actualizar.ARRANQUE:
                raise PermissionError(13, "en uso")
            original(nuevo, ruta)

        self.publicar({actualizar.ARRANQUE: b"otro"})
        with mock.patch("os.replace", replace):
            cambio = actualizar.instalar(self.programa)
            self.assertIn(NUEVA.encode(), self.foto()["transcriptor/__init__.py"])
            self.assertEqual(self.foto()[actualizar.ARRANQUE], self.archivos[actualizar.ARRANQUE])
            cambio.deshacer()
        self.assertIn(__version__.encode(), self.foto()["transcriptor/__init__.py"])

    def test_paquetes_que_no_se_aceptan(self):
        base = {f"Transcriptor/{n}": b"" for n in actualizar.IMPRESCINDIBLES}
        base["Transcriptor/transcriptor/__init__.py"] = b'__version__ = "2.0.0"'
        actualizar.extraer(hacer_zip(base), self.raiz / "bien", "2.0.0")
        for n, malo in enumerate([
            {**base, "Transcriptor/../fuera.py": b""}, {**base, "/fuera.py": b""}, {**base, "otra/cosa.py": b""},
            {**base, "Transcriptor/.env": b""}, {**base, "Transcriptor/C:/x.py": b""}, {**base, "Transcriptor//x.py": b""},
            {k: v for k, v in base.items() if not k.endswith("web.py")},
            {**base, "Transcriptor/transcriptor/__init__.py": b'__version__ = "1.0.0"'},
        ]):
            with self.subTest(n), self.assertRaises(ErrorActualizacion):
                actualizar.extraer(hacer_zip(malo), self.raiz / f"mal{n}", "2.0.0")
            self.assertFalse((self.raiz / f"mal{n}").exists())
        with self.assertRaises(ErrorActualizacion):
            actualizar.extraer(b"esto no es un zip", self.raiz / "mal", "2.0.0")

    def test_no_toca_una_copia_de_desarrollo(self):
        self.assertFalse(actualizar.instalable(RAIZ))
        self.assertTrue(actualizar.instalable(self.programa))
        with self.assertRaises(ErrorActualizacion):
            actualizar.instalar(RAIZ)

    def test_el_paquete_que_se_publica_vale(self):
        ruta = empaquetar.empaquetar(self.raiz)
        with zipfile.ZipFile(ruta) as z:
            nombres = z.namelist()
            self.assertIn(b"\r\n", z.read("Transcriptor/Abrir Transcriptor.cmd"))
        self.assertFalse([n for n in nombres if "test" in n or n.endswith((".env", ".pyc"))])


class PruebasServidor(Base):
    def test_no_actualiza_con_algo_a_medias(self):
        servicio = web.Servicio(self.raiz / "trabajo")
        servicio.peticiones = 1
        t = web.Trabajo("a", "a.mkv", self.raiz, "a", "transcribiendo")
        servicio.trabajos["a"] = t
        with mock.patch.object(actualizar, "instalar", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "a medias"):
                servicio.actualizar()
            t.estado, t.consulta = "lista", {"titulo": "x"}
            with self.assertRaisesRegex(ValueError, "a medias"):
                servicio.actualizar()
            t.consulta, servicio.peticiones = None, 2
            with self.assertRaisesRegex(ValueError, "a medias"):
                servicio.actualizar()
        servicio.peticiones = 1
        with mock.patch.object(actualizar, "instalar", side_effect=ErrorActualizacion("no")):
            with self.assertRaises(ErrorActualizacion):
                servicio.actualizar()
        self.assertFalse(servicio.actualizando)  # tras un fallo se puede seguir trabajando


class PruebasCompletas(Base):
    """El programa de verdad, en otro proceso: se actualiza, se cierra y se abre solo."""

    orden = [sys.executable, "-m", "transcriptor.web", "--no-abrir"]
    espera = 60

    def abrir(self):
        self.proceso = subprocess.Popen(
            self.orden, cwd=self.programa, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=dict(os.environ, PYTHONPATH=str(self.programa)), start_new_session=True)
        self.pantalla = b""
        self.lector = threading.Thread(target=self.leer, daemon=True)
        self.lector.start()
        self.addCleanup(self.cerrar)
        ultima = self.raiz / "trabajo/.direccion"
        self.esperar(ultima.exists, self.espera)
        time.sleep(0.1)
        self.puerto = int(re.search(r":(\d+)/", ultima.read_text())[1])

    def leer(self):
        for linea in self.proceso.stdout:
            self.pantalla += linea

    def cerrar(self):
        if os.name == "posix":
            import signal
            try:
                os.killpg(self.proceso.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proceso.pid)], capture_output=True)
        self.proceso.wait(10)
        self.lector.join(10)
        self.proceso.stdin.close()
        self.proceso.stdout.close()

    def esperar(self, condicion, segundos=60):
        fin = time.time() + segundos
        while time.time() < fin:
            try:
                valor = condicion()
            except (OSError, http.client.HTTPException):
                valor = None
            if valor:
                return valor
            time.sleep(0.1)
        self.fail("No ha pasado a tiempo. En la ventana: " + self.pantalla.decode("utf-8", "replace")[-2000:])

    def token(self):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=5)
        try:
            c.request("GET", "/")
            return re.search(r'name="token" content="([^"]+)"', c.getresponse().read().decode())[1]
        finally:
            c.close()

    def api(self, metodo, ruta, datos=None, token=None):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=60)
        try:
            c.request(metodo, "/api/" + ruta, json.dumps(datos) if datos else None, {"X-Token": token or self.token()})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def actualizar(self):
        self.abrir()
        antes = self.token()
        # Una conexión abierta desde antes, como la del navegador, no debe quedarse con la versión vieja.
        self.vieja = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=5)
        self.addCleanup(self.vieja.close)
        self.vieja.request("GET", "/estilos.css")
        self.vieja.getresponse().read()
        self.assertEqual(self.api("POST", "version", {"op": "instalar"}), (200, {"reinicia": True}))
        self.esperar(lambda: self.token() != antes)

    def test_se_actualiza_y_vuelve_a_abrirse(self):
        self.actualizar()
        codigo, v = self.api("GET", "version")
        self.assertEqual((codigo, v["version"], v["nueva"]), (200, NUEVA, None))
        self.assertEqual(v["aviso"], {"texto": f"Actualizado. Ya tienes la versión {NUEVA}.", "error": False})
        self.assertIsNone(self.api("GET", "version")[1]["aviso"])  # se cuenta una vez
        self.assertFalse((self.programa / ".actualizacion").exists())
        self.vieja.request("GET", "/estilos.css")
        self.assertEqual(self.vieja.getresponse().getheader("Connection"), "close")

    def test_si_la_nueva_no_abre_vuelve_la_anterior(self):
        # Se deja importar, así que pasa la comprobación previa, pero falla al abrirse.
        roto = self.archivos["transcriptor/web.py"].replace(b"    carpeta = carpeta_trabajo()\n    reserva", b"    raise SystemExit(3)\n    reserva")
        self.assertNotEqual(roto, self.archivos["transcriptor/web.py"])
        self.publicar({"transcriptor/web.py": roto})
        self.actualizar()
        v = self.api("GET", "version")[1]
        self.assertEqual((v["version"], v["aviso"]["error"]), (__version__, True))
        self.assertIn("Sigues con la", v["aviso"]["texto"])
        self.assertEqual(self.foto()["transcriptor/salida.py"], self.archivos["transcriptor/salida.py"])


@unittest.skipUnless(sys.platform == "win32", "solo en Windows")
class PruebasConElCmd(PruebasCompletas):
    """Lo mismo, abriendo el programa como se abre en Windows: con «Abrir Transcriptor.cmd»."""

    orden = ["cmd", "/c", actualizar.ARRANQUE]
    espera = 300  # la primera vez instala lo que necesita

    def setUp(self):
        super().setUp()
        navegador = mock.patch.dict(os.environ, {"BROWSER": "cmd /c rem %s"})  # que no abra ninguno
        navegador.start()
        self.addCleanup(navegador.stop)

    def ultimo_proceso(self) -> int:
        """El programa que está abierto ahora: el último de la cadena que empieza en la ventana."""
        guion = ("$p = %d; while ($h = Get-CimInstance Win32_Process -Filter \"ParentProcessId=$p\" | "
                 "Where-Object Name -match '^py' | Select-Object -First 1) { $p = $h.ProcessId }; $p" % self.proceso.pid)
        return int(subprocess.run(["powershell", "-NoProfile", "-Command", guion], capture_output=True, timeout=60).stdout)

    def test_el_cmd_cambia_y_la_ventana_no_se_lia(self):
        trampa = b"@echo off\r\n" + b"echo NO_DEBE_SALIR\r\n" * 80
        self.publicar({actualizar.ARRANQUE: trampa})
        self.actualizar()
        self.assertEqual(self.api("GET", "version")[1]["version"], NUEVA)
        print(f"\n  .cmd cambiado mientras estaba abierto: {self.foto()[actualizar.ARRANQUE] == trampa}", file=sys.stderr)
        self.assertNotEqual(self.ultimo_proceso(), self.proceso.pid)
        subprocess.run(["taskkill", "/F", "/PID", str(self.ultimo_proceso())], capture_output=True, check=True)
        self.proceso.stdin.write(b"\r\n" * 3)  # «Presione una tecla para continuar»
        self.proceso.stdin.flush()
        self.proceso.wait(60)
        self.lector.join(10)
        self.assertNotIn(b"NO_DEBE_SALIR", self.pantalla)


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS"), "toca el escritorio: solo en GitHub")
class PruebasAccesoDirecto(Base):
    def test_abre_el_programa_desde_el_escritorio(self):
        programa = self.raiz / "Mis cosas ñ" / "Transcriptor"
        self.poner(programa, self.archivos)
        actualizar.acceso_directo(programa)
        guion = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; $r = Join-Path ([Environment]::GetFolderPath('Desktop')) "
                 "'Transcriptor.lnk'; $a = (New-Object -ComObject WScript.Shell).CreateShortcut($r); "
                 "$r; $a.TargetPath; $a.WorkingDirectory; $a.IconLocation")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", guion], capture_output=True, timeout=60)
        enlace, destino, carpeta, icono = r.stdout.decode("utf-8").split("\r\n")[:4]
        self.addCleanup(Path(enlace).unlink)
        self.assertTrue(Path(enlace).is_file())
        self.assertTrue(os.path.samefile(destino, programa / actualizar.ARRANQUE))
        self.assertTrue(os.path.samefile(carpeta, programa))
        self.assertTrue(os.path.samefile(icono.removesuffix(",0"), programa / "transcriptor/interfaz/transcriptor.ico"))


if __name__ == "__main__":
    unittest.main()
