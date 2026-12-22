"""Pruebas de la interfaz (servidor local) con un Deepgram de mentira.

    python -m unittest discover apps/transcriptor/tests
"""

import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.parse
from pathlib import Path

from test_transcriptor import ServidorFalso, HTTPServer

from transcriptor import web
from transcriptor.audio import ruta_ffmpeg
from transcriptor.modelo import Palabra, Transcripcion


class PruebasInterfaz(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.falso = HTTPServer(("127.0.0.1", 0), ServidorFalso)
        threading.Thread(target=cls.falso.serve_forever, daemon=True).start()
        cls.entorno = dict(os.environ)
        os.environ["TRANSCRIPTOR_DEEPGRAM_URL"] = f"http://127.0.0.1:{cls.falso.server_port}/v1/listen"
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
        os.environ.pop("DEEPGRAM_API_KEY", None)
        cls.raiz = Path(tempfile.mkdtemp())
        os.environ["TRANSCRIPTOR_CONFIG"] = str(cls.raiz / "config")
        cls.video = cls.raiz / "vista oral.mkv"
        import subprocess
        subprocess.run([ruta_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120",
                        "-f", "lavfi", "-i", "sine=f=440:d=3", "-shortest", str(cls.video)], check=True)
        cls.servidor, cls.token = web.crear_servidor(0, cls.raiz / "trabajo")
        cls.puerto = cls.servidor.server_port
        threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.falso.shutdown()
        os.environ.clear()
        os.environ.update(cls.entorno)
        shutil.rmtree(cls.raiz, ignore_errors=True)

    def pedir(self, metodo, ruta, cuerpo=None, cabeceras=None, token=True):
        conexion = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        h = {"Host": f"127.0.0.1:{self.puerto}"}
        if token:
            h["X-Token"] = self.token
        h.update(cabeceras or {})
        if isinstance(cuerpo, dict):
            cuerpo = json.dumps(cuerpo).encode()
        conexion.request(metodo, ruta, body=cuerpo, headers=h)
        r = conexion.getresponse()
        datos = r.read()
        conexion.close()
        return r.status, datos, r

    def json(self, *a, **k):
        estado, datos, _ = self.pedir(*a, **k)
        return estado, json.loads(datos)

    def subir_y_esperar(self, opciones=None):
        consulta = urllib.parse.urlencode({"nombre": self.video.name, "opciones": json.dumps(opciones or {})})
        estado, trabajo = self.json("POST", "/api/subir?" + consulta, self.video.read_bytes())
        self.assertEqual(estado, 200, trabajo)
        for _ in range(100):
            _, e = self.json("GET", "/api/estado")
            t = next(x for x in e["trabajos"] if x["id"] == trabajo["id"])
            if t["estado"] in ("lista", "error"):
                return t
            time.sleep(0.1)
        self.fail("No ha terminado")

    def test_1_acceso_protegido(self):
        self.assertEqual(self.pedir("GET", "/api/estado", token=False)[0], 403)
        self.assertEqual(self.pedir("GET", "/api/estado", cabeceras={"X-Token": "otro"})[0], 403)
        # Otra web que apunte su dominio a este ordenador (DNS rebinding) no entra ni con el código.
        self.assertEqual(self.pedir("GET", "/api/estado", cabeceras={"Host": "malo.example:80"})[0], 403)
        estado, pagina, r = self.pedir("GET", "/", token=False)
        self.assertEqual(estado, 200)
        self.assertIn(self.token.encode(), pagina)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        # Sin código solo salen los tres archivos de la pantalla, con su tipo fijo.
        for ruta in ("/../web.py", "/..%2Fweb.py", "/..%5Cweb.py", "/%2Fetc%2Fpasswd", "/C:%5CWindows%5Cwin.ini"):
            self.assertEqual(self.pedir("GET", ruta, token=False)[0], 404, ruta)
        import mimetypes
        mimetypes.add_type("text/plain", ".js")  # como en algunos Windows
        self.addCleanup(mimetypes.init)
        self.assertIn("text/javascript", self.pedir("GET", "/app.js", token=False)[2].getheader("Content-Type"))

    def test_2_sin_clave_da_error_y_se_puede_reintentar(self):
        _, e = self.json("GET", "/api/estado")
        self.assertFalse(e["clave"])
        t = self.subir_y_esperar()
        self.assertEqual(t["estado"], "error")
        self.assertIn("Falta la clave", t["mensaje"])
        self.assertEqual(self.json("POST", "/api/clave", {"clave": "con espacio"})[0], 400)
        self.assertEqual(self.json("POST", "/api/clave", {"clave": "clave-de-prueba"}), (200, {"guardada": "DEEPGRAM_API_KEY"}))
        self.assertIn("DEEPGRAM_API_KEY=clave-de-prueba",
                      (Path(os.environ["TRANSCRIPTOR_CONFIG"]) / ".env").read_text(encoding="utf-8"))
        estado, _ = self.json("POST", f"/api/reintentar/{t['id']}")
        self.assertEqual(estado, 200)
        for _ in range(100):
            _, e = self.json("GET", "/api/estado")
            if next(x for x in e["trabajos"] if x["id"] == t["id"])["estado"] == "lista":
                break
            time.sleep(0.1)
        else:
            self.fail("El reintento no ha terminado")

    def test_3_transcribir_corregir_y_descargar(self):
        os.environ["DEEPGRAM_API_KEY"] = "clave-de-prueba"
        t = self.subir_y_esperar({"terminos": "Construcciones Levante,\nLlorens", "servidor": "eu"})
        self.assertEqual(t["estado"], "lista", t)
        self.assertIn("keyterm=Construcciones+Levante&keyterm=Llorens", ServidorFalso.recibido["ruta"])
        self.assertIn("mip_opt_out=true", ServidorFalso.recibido["ruta"])
        carpeta = self.raiz / "trabajo" / t["id"]
        self.assertFalse(list(carpeta.glob("original.*")), "el vídeo copiado debe borrarse")
        self.assertTrue((carpeta / "audio.flac").exists())

        _, v = self.json("GET", f"/api/transcripcion/{t['id']}")
        self.assertEqual([i["h"] for i in v["intervenciones"]], [1, 2, 1])
        # «Con la» (palabras 2 y 3) son de la hablante 1; «venia, señoría.» de una persona nueva.
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "asignar", "desde": 2, "hasta": 3, "hablante": 1})
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "asignar", "desde": 4, "hasta": 5, "hablante": "nuevo"})
        self.assertEqual([i["h"] for i in v["intervenciones"]], [1, 3, 1])
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "nombre", "hablante": 1, "nombre": "Magistrada"})
        self.assertEqual(v["hablantes"][0]["nombre"], "Magistrada")
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "ajustar"})
        # «Con la | venia, señoría.» estaba partida en minúscula: el ajuste la une a quien la empezó.
        self.assertEqual([i["h"] for i in v["intervenciones"]], [1, 1])
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "deshacer"})
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "deshacer"})
        self.assertEqual(v["hablantes"][0]["nombre"], "Hablante 1")
        self.assertTrue(v["deshacer"])
        self.assertEqual(self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "asignar", "desde": 0, "hasta": 99, "hablante": 1})[0], 400)
        self.assertEqual(self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "borrar"})[0], 400)
        # Lo corregido queda guardado en el .json.
        self.assertEqual(Transcripcion.cargar(carpeta / "vista oral.transcripcion.json").hablantes(), [1, 3])

        # El audio se sirve por tramos para poder saltar de minuto.
        estado, datos, r = self.pedir("GET", f"/api/audio/{t['id']}?t={self.token}", cabeceras={"Range": "bytes=0-3"})
        self.assertEqual((estado, datos, r.getheader("Content-Type")), (206, b"fLaC", "audio/flac"))
        self.assertEqual(self.pedir("GET", f"/api/audio/{t['id']}?t=malo", token=False)[0], 403)

        ruta = f"/api/archivo/{t['id']}/"
        estado, d = self.json("POST", f"/api/documentos/{t['id']}", {})
        self.assertEqual((estado, d["docx"]), (200, "vista oral.transcripcion.docx"))
        estado, datos, r = self.pedir("GET", ruta + urllib.parse.quote(d["docx"]) + f"?t={self.token}", token=False)
        self.assertEqual((estado, datos[:2]), (200, b"PK"))
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        for ajeno in ("vista%20oral.transcripcion.json", "audio.flac", "..%2F..%2Fconfig%2F.env"):
            self.assertEqual(self.pedir("GET", ruta + ajeno + f"?t={self.token}", token=False)[0], 404, ajeno)
        # Word solo con las intervenciones de una persona (el filtro de la pantalla).
        _, d = self.json("POST", f"/api/documentos/{t['id']}", {"hablantes": [3]})
        self.assertIn("Hablante_3", d["docx"])
        estado, datos, r = self.pedir("GET", ruta + urllib.parse.quote(d["docx"]) + f"?t={self.token}", token=False)
        import io
        from docx import Document
        textos = [p.text for p in Document(io.BytesIO(datos)).paragraphs]
        self.assertIn("venia, señoría.", textos)
        self.assertNotIn("Buenos días. Con la", textos)
        self.assertIn("Intervenciones de Hablante 3", textos)

    def test_cortes_del_navegador_no_ensucian_la_ventana(self):
        import contextlib, io
        for error, se_muestra in ((ConnectionAbortedError(10053, "anulada"), False),
                                  (ConnectionResetError(), False), (ValueError("fallo real"), True)):
            salida = io.StringIO()
            with contextlib.redirect_stderr(salida):
                try:
                    raise error
                except Exception:
                    self.servidor.handle_error(None, ("127.0.0.1", 1))
            self.assertEqual(bool(salida.getvalue()), se_muestra, error)

    def test_revision_con_ia(self):
        os.environ["DEEPGRAM_API_KEY"] = "clave-de-prueba"
        os.environ.pop("ANTHROPIC_API_KEY", None)
        t = self.subir_y_esperar()
        ruta = f"/api/revision/{t['id']}"
        estado, datos = self.json("POST", ruta)
        self.assertEqual(estado, 400)
        self.assertIn("Falta la clave de Anthropic", datos["error"])
        self.assertEqual(self.json("POST", "/api/clave", {"servicio": "anthropic", "clave": "sk-prueba"}),
                         (200, {"guardada": "ANTHROPIC_API_KEY"}))
        _, e = self.json("GET", "/api/estado")
        self.assertTrue(e["clave_ia"])

        enviado = {}

        def falso(sistema, texto, clave):
            enviado.update(texto=texto, clave=clave)
            # Fragmentos: 1 «Buenos días.» 2 «Con la venia, señoría.» 3 «Adelante.»
            return json.dumps({"hablantes": [{"hablante": 1, "nombre": "Magistrada", "motivo": "abre la sesión"},
                                             {"hablante": 3, "nombre": "Letrado", "motivo": "pide la venia"}],
                               "cambios": [{"fragmento": 2, "hablante": 3, "motivo": "«con la venia»"},
                                           {"fragmento": 3, "hablante": 1, "motivo": "no cambia nada"},
                                           {"fragmento": 99, "hablante": 1, "motivo": "no existe"}]})

        original = web.revisar
        web.revisar = lambda tr, clave: original(tr, clave, llamar=falso)
        try:
            estado, propuesta = self.json("POST", ruta)
        finally:
            web.revisar = original
        self.assertEqual(estado, 200, propuesta)
        self.assertEqual(enviado["clave"], "sk-prueba")
        self.assertIn("[2] 00:00:03 H2: Con la venia, señoría.", enviado["texto"])
        self.assertEqual([(c["fragmento"], c["de"], c["a"]) for c in propuesta["cambios"]], [(2, 2, 3)])
        self.assertEqual(self.json("GET", ruta)[1]["cambios"][0]["texto"], "Con la venia, señoría.")
        # El nombre de la voz 1, que no tenía, se pone solo; el de la persona nueva espera a sus frases.
        self.assertEqual([(n["hablante"], n["estado"]) for n in propuesta["nombres"]], [(1, "aplicado"), (3, "nuevo")])
        _, v = self.json("GET", f"/api/transcripcion/{t['id']}")
        self.assertEqual([(h["n"], h["nombre"]) for h in v["hablantes"]], [(1, "Magistrada"), (2, "Hablante 2")])
        # Al aceptar la frase, la persona nueva aparece ya con su nombre y la propuesta desaparece.
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "revision", "cambios": [1], "nombres": []})
        self.assertEqual([(h["n"], h["nombre"]) for h in v["hablantes"]], [(1, "Magistrada"), (3, "Letrado")])
        self.assertEqual(self.json("GET", ruta)[1]["cambios"], [])
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "deshacer"})
        self.assertEqual(len(self.json("GET", ruta)[1]["cambios"]), 1)  # al deshacer, vuelve la propuesta
        self.assertEqual(self.json("POST", f"/api/descartar/{t['id']}")[0], 200)
        self.assertEqual(self.json("GET", ruta)[1]["cambios"], [])
        _, v = self.json("POST", f"/api/transcripcion/{t['id']}", {"op": "deshacer"})
        self.assertEqual([(h["n"], h["nombre"]) for h in v["hablantes"]], [(1, "Hablante 1"), (2, "Hablante 2")])

    def test_nombres_de_la_ia_respetan_los_tuyos(self):
        from transcriptor.modelo import Palabra
        from transcriptor.revision import aplicar, poner_nombres
        t = Transcripcion("v", "deepgram", "m", "es", 3, [Palabra("Hola.", 0, 1, 1), Palabra("Sí.", 1, 2, 2)],
                          {"2": "Fiscal (mío)"})
        propuesta = {"cambios": [], "nombres": [{"hablante": 1, "nombre": "Magistrada", "motivo": ""},
                                                {"hablante": 2, "nombre": "Fiscal", "motivo": ""}]}
        self.assertEqual(poner_nombres(t, propuesta), 1)
        self.assertEqual(t.nombres, {"1": "Magistrada", "2": "Fiscal (mío)"})
        aplicar(t, propuesta, [], [2])  # solo si quien revisa lo elige
        self.assertEqual(t.nombres["2"], "Fiscal")

    def test_4_rechaza_lo_que_no_es_video(self):
        consulta = urllib.parse.urlencode({"nombre": "contrato.pdf"})
        estado, datos = self.json("POST", "/api/subir?" + consulta, b"%PDF-1.7")
        self.assertEqual(estado, 400)
        self.assertIn("no parece un vídeo", datos["error"])

    def test_5_recupera_las_anteriores_al_reabrir(self):
        os.environ["DEEPGRAM_API_KEY"] = "clave-de-prueba"
        self.subir_y_esperar()
        otro = web.Servicio(self.raiz / "trabajo")
        self.assertTrue(any(t.estado == "lista" for t in otro.trabajos.values()))


class PruebasGuardado(unittest.TestCase):
    """Que no se pierdan correcciones ni queden restos de un juicio en el disco."""

    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.raiz, True)

    def servicio(self):
        return web.Servicio(self.raiz)

    def crear(self, identificador="vista", **mas):
        palabras = [Palabra(p, i, i + 0.5, h) for i, (p, h) in enumerate(
            [("¿Conoce", 1), ("la", 1), ("obra?", 1), ("Sí.", 2), ("Muy", 1), ("bien.", 1)])]
        carpeta = self.raiz / identificador
        carpeta.mkdir()
        t = Transcripcion(f"{identificador}.mkv", "deepgram", "m", "es", 6, palabras, **mas)
        t.guardar(carpeta / f"{identificador}.transcripcion.json")
        return carpeta

    def test_corregir_mientras_se_genera_el_word(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")
        generando, seguir = threading.Event(), threading.Event()
        original = web.escribir_documentos

        def lento(*a):
            generando.set()
            seguir.wait(5)
            return original(*a)

        with mock.patch.object(web, "escribir_documentos", lento):
            hilo = threading.Thread(target=s.documentos, args=(t,))
            hilo.start()
            generando.wait(5)
            s.editar(t, {"op": "nombre", "hablante": 1, "nombre": "Magistrada"})
            seguir.set()
            hilo.join()
        self.assertEqual(Transcripcion.cargar(t.json).nombre(1), "Magistrada")

    def test_un_corte_al_guardar_conserva_lo_anterior(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")
        antes = t.json.read_text(encoding="utf-8")
        with mock.patch("transcriptor.modelo.os.replace", side_effect=OSError("corte")), self.assertRaises(OSError):
            s.editar(t, {"op": "nombre", "hablante": 1, "nombre": "X"})
        self.assertEqual(t.json.read_text(encoding="utf-8"), antes)
        self.assertEqual(t.historial, [])

    def test_una_transcripcion_danada_se_ve_en_la_lista(self):
        carpeta = self.crear()
        (carpeta / "vista.transcripcion.json").write_text('{"origen": "vis', encoding="utf-8")
        t = self.servicio().trabajo("vista")
        self.assertEqual((t.estado, t.reintentable), ("error", False))
        self.assertIn("dañado", t.mensaje)

    def test_una_persona_nueva_no_hereda_el_nombre_de_otra(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")
        n = max(h["n"] for h in s.editar(t, {"op": "asignar", "desde": 0, "hasta": 0, "hablante": "nuevo"})["hablantes"])
        s.editar(t, {"op": "nombre", "hablante": n, "nombre": "Perito Sr. A"})
        s.editar(t, {"op": "asignar", "desde": 0, "hasta": 0, "hablante": 1})
        s.editar(t, {"op": "nombre", "hablante": n, "nombre": ""})  # ni aunque se borre el nombre
        v = s.editar(t, {"op": "asignar", "desde": 4, "hasta": 4, "hablante": "nuevo"})
        self.assertEqual(v["hablantes"][-1], {"n": n + 1, "nombre": f"Hablante {n + 1}", "propio": False, "palabras": 1})

    def test_una_orden_incorrecta_no_deja_nada_que_deshacer(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")
        for orden in ({"op": "asignar", "desde": 0, "hasta": 99, "hablante": 1}, {"op": "revision"}, {"op": "x"}):
            with self.assertRaises(ValueError):
                s.editar(t, orden)
        self.assertEqual(t.historial, [])

    def test_tu_correccion_manda_sobre_la_propuesta(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")
        propuesta = {"modelo": "m", "existentes": [1, 2], "nombres": [{"hablante": 3, "nombre": "Perito", "estado": "nuevo"}],
                     "cambios": [{"id": 1, "desde": 3, "hasta": 3, "de": 2, "a": 1},
                                 {"id": 2, "desde": 4, "hasta": 5, "de": 1, "a": 3}]}
        s._guardar_propuesta(t, propuesta)
        # Mientras, pones la frase 3 a otra persona, que recibe el número 3 (el que usaba la propuesta).
        s.editar(t, {"op": "asignar", "desde": 3, "hasta": 3, "hablante": "nuevo"})
        s.editar(t, {"op": "nombre", "hablante": 3, "nombre": "Testigo"})
        s.editar(t, {"op": "revision", "cambios": [1, 2]})
        tr = Transcripcion.cargar(t.json)
        self.assertEqual([tr.nombre(p.hablante) for p in tr.palabras[3:]], ["Testigo", "Perito", "Perito"])

    def test_seguir_corrigiendo_mientras_revisa_claude(self):
        self.crear()
        s = self.servicio()
        t = s.trabajo("vista")

        def tarda(tr, clave):
            s.editar(t, {"op": "nombre", "hablante": 1, "nombre": "Presidenta"})
            with self.assertRaisesRegex(ValueError, "ya está revisando"):
                s.revisar(t)
            with self.assertRaisesRegex(ValueError, "Espera a que termine"):
                s.eliminar(t)
            return {"modelo": "m", "existentes": [1, 2], "cambios": [],
                    "nombres": [{"hablante": 1, "nombre": "Magistrada", "motivo": ""}]}

        with mock.patch.dict(os.environ, ANTHROPIC_API_KEY="x"), mock.patch.object(web, "revisar", tarda):
            s.revisar(t)
        self.assertEqual(Transcripcion.cargar(t.json).nombre(1), "Presidenta")
        self.assertFalse(t.revisando)

    def test_trabajos_interrumpidos_al_cerrar_el_programa(self):
        def carpeta(nombre, *archivos, ficha=True):
            c = self.raiz / nombre
            c.mkdir()
            for a in archivos:
                (c / a).write_bytes(b"x")
            if ficha:
                (c / "trabajo.json").write_text(json.dumps(
                    {"nombre": f"{nombre}.mkv", "base": f"{nombre}.transcripcion", "opciones": {"servidor": "eu"}}))
        carpeta("a_medio_subir", "subida.parcial")
        carpeta("a_medio_extraer", "original.mkv", "audio.parcial.flac")
        carpeta("a_medio_transcribir", "audio.flac")
        carpeta("version_vieja", "original.mkv", ficha=False)
        carpeta("cosas_mias", "notas.txt", ficha=False)
        trabajos = self.servicio().trabajos
        self.assertEqual({k: t.reintentable for k, t in trabajos.items()},
                         {"a_medio_extraer": True, "a_medio_transcribir": True, "version_vieja": False})
        self.assertEqual(trabajos["a_medio_extraer"].nombre, "a_medio_extraer.mkv")
        self.assertFalse((self.raiz / "a_medio_subir").exists())
        self.assertTrue((self.raiz / "cosas_mias" / "notas.txt").exists())

    def test_eliminar_borra_lo_del_programa_y_respeta_lo_tuyo(self):
        for nombre in ("vista", "otra"):
            c = self.crear(nombre)
            for a in ("audio.flac", "revision.json", f"{nombre}.transcripcion.docx", f"{nombre}.transcripcion.Fiscal.docx"):
                (c / a).write_bytes(b"x")
        (self.raiz / "otra" / "mis notas.docx").write_bytes(b"x")
        s = self.servicio()
        self.assertFalse(s.eliminar(s.trabajo("vista")))
        self.assertFalse((self.raiz / "vista").exists())
        self.assertTrue(s.eliminar(s.trabajo("otra")))
        self.assertEqual([a.name for a in (self.raiz / "otra").iterdir()], ["mis notas.docx"])
        self.assertEqual(s.trabajos, {})

    def test_fecha_de_transcripcion_y_word_abierto(self):
        from docx import Document
        carpeta = self.crear(fecha="2026-03-05")
        s = self.servicio()
        t = s.trabajo("vista")
        texto = "\n".join(p.text for p in Document(str(s.documentos(t))).paragraphs)
        self.assertIn("Fecha de la transcripción: 05/03/2026", texto)
        # En Windows, un Word abierto no se puede sobrescribir: se guarda otro al lado.
        guardar = type(Document()).save

        def bloqueado(doc, ruta):
            if ruta.endswith("transcripcion.docx"):
                raise PermissionError(13, "abierto")
            guardar(doc, ruta)

        with mock.patch.object(type(Document()), "save", bloqueado):
            self.assertEqual(s.documentos(t).name, "vista.transcripcion (2).docx")
        # Las de la versión anterior no guardaban la fecha: vale la del sonido extraído.
        datos = json.loads(t.json.read_text(encoding="utf-8"))
        del datos["fecha"]
        t.json.write_text(json.dumps(datos), encoding="utf-8")
        (carpeta / "audio.flac").write_bytes(b"x")
        os.utime(carpeta / "audio.flac", (1767600000, 1767600000))
        self.assertEqual(Transcripcion.cargar(t.json).fecha, "2026-01-05")

    def test_nombres_largos_caben_en_windows(self):
        s = self.servicio()
        largo = "1 SECCION Nº 3 DE LA AUD. PROV. DE VALENCIA_0000000_2023_VIDEO_01 " + "x" * 120 + ".mkv"
        t = s.nuevo(largo, {})
        self.assertEqual(t.nombre, largo)  # en pantalla y en el Word sale entero
        self.crear("larga", nombres={"1": "Letrada de la defensa " * 5, "2": "Fiscal " * 12})
        s = self.servicio()
        t2 = s.trabajo("larga")
        t2.base = "y" * 80 + ".transcripcion"
        os.rename(self.raiz / "larga" / "larga.transcripcion.json", t2.json)
        with mock.patch.object(web, "MAX_RUTA", len(str(t2.carpeta.resolve() / t2.base)) + 40):
            self.assertLessEqual(len(str(s.documentos(t2, {1, 2}).resolve())), web.MAX_RUTA)
        self.assertLess(len(t.id) + len(t.base), 160)

    def test_solo_una_ventana_a_la_vez(self):
        primera = web.ocupar(self.raiz)
        self.assertIsNotNone(primera)
        self.assertIsNone(web.ocupar(self.raiz))
        primera.close()
        segunda = web.ocupar(self.raiz)
        self.assertIsNotNone(segunda)
        segunda.close()


if __name__ == "__main__":
    unittest.main()
