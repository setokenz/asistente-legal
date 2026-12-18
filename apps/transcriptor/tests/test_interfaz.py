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
import urllib.parse
from pathlib import Path

from test_transcriptor import ServidorFalso, HTTPServer

from transcriptor import web
from transcriptor.audio import ruta_ffmpeg
from transcriptor.modelo import Transcripcion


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
        self.assertEqual(self.pedir("GET", "/../web.py", token=False)[0], 404)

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

        self.assertEqual(self.json("POST", f"/api/documentos/{t['id']}")[0], 200)
        estado, datos, r = self.pedir("GET", f"/api/archivo/{t['id']}/docx?t={self.token}", token=False)
        self.assertEqual(estado, 200)
        self.assertEqual(datos[:2], b"PK")
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        self.assertEqual(self.pedir("GET", f"/api/archivo/{t['id']}/json?t={self.token}", token=False)[0], 404)
        # Word solo con las intervenciones de una persona (el filtro de la pantalla).
        estado, datos, r = self.pedir("GET", f"/api/archivo/{t['id']}/docx?t={self.token}&h=3", token=False)
        self.assertEqual(estado, 200)
        self.assertIn("Hablante_3", r.getheader("Content-Disposition"))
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


if __name__ == "__main__":
    unittest.main()
