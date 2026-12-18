"""Pruebas del transcriptor. No llaman a Deepgram: usan un servidor de mentira.

    python -m unittest discover apps/transcriptor/tests
"""

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from docx import Document

from transcriptor import cli
from transcriptor.audio import ErrorAudio, extraer, ruta_ffmpeg
from transcriptor.modelo import Palabra, Transcripcion, agrupar, corregir_tramo, reloj, segundos, separar_respuestas, ajustar_cortes
from transcriptor.motores import deepgram, local
from transcriptor.salida import subtitulos


def palabra_dg(texto, inicio, hablante, confianza=0.99):
    return {"word": texto.lower().strip(".,?"), "punctuated_word": texto, "start": inicio,
            "end": inicio + 0.4, "speaker": hablante, "confidence": confianza}


# El motor numera desde 0 y aquí el primero en hablar es el 3: debe salir como Hablante 1.
RESPUESTA = {
    "metadata": {"duration": 3725.0},
    "results": {"channels": [{"alternatives": [{"words": [
        palabra_dg("Buenos", 1.0, 3), palabra_dg("días.", 1.5, 3),
        palabra_dg("Con", 3.0, 0), palabra_dg("la", 3.4, 0), palabra_dg("venia,", 3.8, 0, 0.31),
        palabra_dg("señoría.", 4.2, 0),
        palabra_dg("Adelante.", 3700.0, 3),
    ]}]}]},
}


class ServidorFalso(BaseHTTPRequestHandler):
    recibido = {}
    codigo = 200

    def do_POST(self):
        cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).recibido = {"ruta": self.path, "cabeceras": dict(self.headers), "bytes": len(cuerpo),
                               "inicio": cuerpo[:4]}
        respuesta = RESPUESTA if self.codigo == 200 else {"err_msg": "Invalid credentials."}
        datos = json.dumps(respuesta).encode()
        self.send_response(self.codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def log_message(self, *_):
        pass


class Pruebas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servidor = HTTPServer(("127.0.0.1", 0), ServidorFalso)
        threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
        os.environ["TRANSCRIPTOR_DEEPGRAM_URL"] = f"http://127.0.0.1:{cls.servidor.server_port}/v1/listen"
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
        os.environ["DEEPGRAM_API_KEY"] = "clave-de-prueba"
        cls.carpeta = Path(tempfile.mkdtemp())
        cls.video = cls.carpeta / "vista.mkv"
        # Vídeo de 3 s con imagen y un tono, para probar que se extrae solo el sonido.
        subprocess.run([ruta_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120",
                        "-f", "lavfi", "-i", "sine=f=440:d=3", "-shortest", str(cls.video)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()

    def setUp(self):
        ServidorFalso.codigo = 200

    def test_extrae_flac_mono(self):
        for realzar in (False, True):
            audio = extraer(self.video, self.carpeta / f"a{realzar}.flac", realzar=realzar)
            self.assertEqual(audio.read_bytes()[:4], b"fLaC")

    def test_archivo_sin_sonido_da_error_claro(self):
        falso = self.carpeta / "roto.mp4"
        falso.write_text("esto no es un vídeo")
        with self.assertRaises(ErrorAudio):
            extraer(falso, self.carpeta / "roto.flac")

    def test_hablantes_por_orden_de_aparicion(self):
        palabras = deepgram.interpretar(RESPUESTA)
        self.assertEqual([p.hablante for p in palabras], [1, 1, 2, 2, 2, 2, 1])
        turnos = agrupar(palabras)
        self.assertEqual([(t.hablante, t.texto) for t in turnos],
                         [(1, "Buenos días."), (2, "Con la venia, señoría."), (1, "Adelante.")])
        self.assertTrue(palabras[4].dudosa)

    def test_reloj_pasa_de_la_hora(self):
        self.assertEqual(reloj(3700.9), "01:01:40")

    def test_vídeo_completo_hasta_el_word(self):
        self.assertEqual(cli.main([str(self.video), "--nombres", "1=Magistrada",
                                   "--terminos", "Construcciones Levante, Llorens"]), 0)
        enviado = ServidorFalso.recibido
        self.assertIn("keyterm=Construcciones+Levante&keyterm=Llorens", enviado["ruta"])
        self.assertEqual(enviado["inicio"], b"fLaC")
        self.assertEqual(enviado["cabeceras"]["Authorization"], "Token clave-de-prueba")
        for parametro in ("model=nova-3", "language=es", "diarize=true", "mip_opt_out=true"):
            self.assertIn(parametro, enviado["ruta"])

        base = lambda ext: self.carpeta / f"vista.transcripcion.{ext}"
        texto = base("txt").read_text(encoding="utf-8")
        self.assertIn("[00:00:01] Magistrada:\nBuenos días.", texto)
        self.assertIn("[00:00:03] Hablante 2:\nCon la venia, señoría.", texto)
        self.assertIn("[01:01:40] Magistrada:", texto)
        self.assertIn("01:01:40,000 --> 01:01:40,400\nMagistrada: Adelante.",
                      base("srt").read_text(encoding="utf-8"))

        doc = Document(str(base("docx")))
        self.assertEqual(doc.styles["Normal"].font.name, "Avenir Next LT Pro Light")
        resaltadas = [r.text.strip() for p in doc.paragraphs for r in p.runs if r.font.highlight_color]
        self.assertEqual(resaltadas, ["venia,"])
        self.assertIn("Con la venia, señoría.", [p.text for p in doc.paragraphs])

    def test_poner_nombres_despues_sin_volver_a_transcribir(self):
        cli.main([str(self.video)])
        self.assertNotIn("keyterm", ServidorFalso.recibido["ruta"])
        ServidorFalso.recibido = {}
        guardado = self.carpeta / "vista.transcripcion.json"
        self.assertEqual(cli.main([str(guardado), "--nombres", "1=Magistrada, 2=Letrado actor"]), 0)
        self.assertEqual(ServidorFalso.recibido, {})
        self.assertIn("Letrado actor:", guardado.with_suffix(".txt").read_text(encoding="utf-8"))
        self.assertEqual(Transcripcion.cargar(guardado).nombres, {"1": "Magistrada", "2": "Letrado actor"})

    def test_servidor_europeo_por_defecto(self):
        self.assertEqual(deepgram.SERVIDORES["eu"], "https://api.eu.deepgram.com/v1/listen")
        url_prueba = os.environ.pop("TRANSCRIPTOR_DEEPGRAM_URL")
        try:
            pedidas = []
            original = deepgram.urllib.request.urlopen
            deepgram.urllib.request.urlopen = lambda peticion, timeout: pedidas.append(peticion.full_url) or 1/0
            with self.assertRaises(ZeroDivisionError):
                deepgram.transcribir(extraer(self.video, self.carpeta / "c.flac"), "x")
            with self.assertRaises(ZeroDivisionError):
                deepgram.transcribir(extraer(self.video, self.carpeta / "c.flac"), "x", servidor="us",
                                     excluir_mejora=False)
        finally:
            deepgram.urllib.request.urlopen = original
            os.environ["TRANSCRIPTOR_DEEPGRAM_URL"] = url_prueba
        self.assertTrue(pedidas[0].startswith("https://api.eu.deepgram.com/v1/listen?"))
        self.assertIn("mip_opt_out=true", pedidas[0])
        self.assertTrue(pedidas[1].startswith("https://api.deepgram.com/v1/listen?"))
        self.assertNotIn("mip_opt_out", pedidas[1])

    def test_varios_videos_de_una_vez(self):
        segundo = self.carpeta / "vista_parte2.mkv"
        segundo.write_bytes(self.video.read_bytes())
        self.assertEqual(cli.main([str(self.video), str(segundo)]), 0)
        self.assertTrue((self.carpeta / "vista_parte2.transcripcion.docx").exists())
        doc = Document(str(self.carpeta / "vista_parte2.transcripcion.docx"))
        self.assertIn("servidor EU, excluida del programa de mejora", "\n".join(p.text for p in doc.paragraphs))
        # Si uno falla, sigue con el resto y lo dice al final.
        roto = self.carpeta / "roto2.mkv"
        roto.write_text("no es un vídeo")
        self.assertEqual(cli.main([str(roto), str(segundo)]), 1)
        self.assertEqual(cli.main([str(self.video), str(segundo), "--nombres", "1=X"]), 1)

    def test_clave_incorrecta_se_explica(self):
        ServidorFalso.codigo = 401
        with self.assertRaisesRegex(deepgram.ErrorDeepgram, "clave de Deepgram no es válida"):
            deepgram.transcribir(extraer(self.video, self.carpeta / "b.flac"), "mala")
        self.assertEqual(cli.main([str(self.video)]), 1)

    def test_corregir_hablantes_sin_volver_a_transcribir(self):
        cli.main([str(self.video)])
        ServidorFalso.recibido = {}
        guardado = self.carpeta / "vista.transcripcion.json"
        # «Con la» (3,0-3,8 s) es de la Magistrada; y el Hablante 2 resulta ser la misma persona que el 1.
        self.assertEqual(cli.main([str(guardado), "--corregir", "00:03-3,7=1", "--nombres", "1=Magistrada"]), 0)
        self.assertEqual(ServidorFalso.recibido, {})
        texto = guardado.with_name("vista.transcripcion.txt").read_text(encoding="utf-8")
        self.assertIn("[00:00:01] Magistrada:\nBuenos días. Con la\n\n[00:00:03] Hablante 2:\nvenia, señoría.", texto)
        # Quedan guardadas en el .json: al volver a generar no hace falta repetirlas.
        self.assertEqual(cli.main([str(guardado), "--unir", "2=1"]), 0)
        recargada = Transcripcion.cargar(guardado)
        self.assertEqual(recargada.hablantes(), [1])
        self.assertEqual(len(recargada.intervenciones()), 2)  # la pausa de una hora abre párrafo con su hora

    def test_correcciones_mal_escritas(self):
        t = Transcripcion("v", "deepgram", "nova-3", "es", 10, [Palabra("hola", 1, 2, 1)])
        for uniones, tramos in ((["9=1"], []), (["a=1"], []), ([], ["00:54=4"]), ([], ["01:13-00:54=4"]),
                                ([], ["xx-00:54=4"])):
            with self.assertRaises(ValueError):
                cli._aplicar_correcciones(t, uniones, tramos)
        self.assertEqual(segundos("1:02:03,5"), 3723.5)

    def test_corregir_informa_de_a_quien_quita_palabras(self):
        palabras = [Palabra("a", 0, 1, 1), Palabra("b", 1, 2, 2), Palabra("c", 2, 3, 3), Palabra("d", 3, 4, 2)]
        self.assertEqual(corregir_tramo(palabras, 0, 4, 2), {1: 1, 3: 1})
        self.assertEqual([p.hablante for p in palabras], [2, 2, 2, 2])

    def test_respuestas_breves_vuelven_a_quien_responde(self):
        texto = ("¿Es usted alcaldesa? Sí. ¿Sí? Y en 2019, ¿pidió la subvención? No, nunca. ¿Seguro? "
                 "No lo sé. ¿De qué la conoce? Del pueblo.")
        palabras = [Palabra(t, n, n + 0.5, 1) for n, t in enumerate(texto.split())]
        palabras.append(Palabra("Era", 99, 99.5, 2))  # quien responde habla después
        self.assertEqual(separar_respuestas(palabras), 3)
        movidas = [p.texto for p in palabras if p.hablante == 2]
        # «¿Sí?» es una pregunta y «No lo sé.» no es breve: se quedan. «Del pueblo.» tampoco se toca.
        self.assertEqual(movidas, ["Sí.", "No,", "nunca.", "Era"])

    def test_cortes_a_mitad_de_frase(self):
        def frase(*tramos):
            palabras = []
            for hablante, texto in tramos:
                palabras += [Palabra(t, 0, 0, hablante) for t in texto.split()]
            return palabras

        # Corte desplazado: la frase sigue en minúscula, el final vuelve a quien hablaba.
        p = frase((1, "Por favor, hable un poco más alto, porque la"), (2, "acústica es horrorosa. Era un contrato temporal."))
        self.assertEqual(ajustar_cortes(p), 3)
        self.assertEqual(" ".join(x.texto for x in p if x.hablante == 1),
                         "Por favor, hable un poco más alto, porque la acústica es horrorosa.")
        # Corte desplazado hacia atrás: el principio de la frase pasa a quien la termina.
        p = frase((1, "¿El fiscal quiere alegar algo? Sí, con la"), (2, "venia, señoría, nos oponemos a la tacha del testigo propuesto por la defensa."))
        ajustar_cortes(p)
        self.assertEqual(" ".join(x.texto for x in p if x.hablante == 1), "¿El fiscal quiere alegar algo?")
        # Interrupción real: la nueva frase empieza en mayúscula y no se toca.
        p = frase((1, "Estando presente la otra letrada"), (2, "Soy su compañera del despacho."))
        self.assertEqual(ajustar_cortes(p), 0)
        # Fragmento ajeno metido en mitad de una frase de la magistrada.
        p = frase((1, "Señora acusada, usted"), (3, "tiene derecho... ¿Conoce los hechos por los que"), (1, "tiene, está usted aquí?"))
        ajustar_cortes(p)
        self.assertEqual({x.hablante for x in p}, {1})

    def test_nombres_mal_escritos(self):
        with self.assertRaises(ValueError):
            cli._leer_nombres("Magistrada")

    def test_subtitulos_parten_intervenciones_largas(self):
        palabras = [Palabra(f"p{n}", n * 0.5, n * 0.5 + 0.4, 1) for n in range(30)]
        t = Transcripcion("v.mp4", "deepgram", "nova-3", "es", 15, palabras)
        self.assertEqual(subtitulos(t).count("-->"), 3)

    def test_motor_local_interpreta_whisperx(self):
        resultado = {"segments": [
            {"speaker": "SPEAKER_01", "words": [
                {"word": " Debo", "start": 0.1, "end": 0.3, "score": 0.9, "speaker": "SPEAKER_01"},
                {"word": "1500"},  # las cifras llegan sin tiempos ni hablante
                {"word": "euros.", "start": 0.9, "end": 1.2, "score": 0.4, "speaker": "SPEAKER_00"}]}]}
        palabras = local.interpretar(resultado)
        self.assertEqual([(p.texto, p.hablante, p.inicio) for p in palabras],
                         [("Debo", 1, 0.1), ("1500", 1, 0.3), ("euros.", 2, 0.9)])


if __name__ == "__main__":
    unittest.main()
