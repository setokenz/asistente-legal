"""Pruebas de las preguntas a la transcripción, con un Anthropic de mentira.

    python -m unittest discover apps/transcriptor/tests
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from claude_falso import ClaudeFalso, arrancar

from transcriptor import web
from transcriptor.modelo import Palabra, Transcripcion
from transcriptor.preguntas import BOTONES, lineas, mensajes, ordenar, pasajes, plantear
from transcriptor.revision import ErrorRevision

TURNOS = [(1, "Con la venia. ¿Es cierto que recibió usted los cinco mil euros en marzo?"),
          (2, "Sí."),
          (1, "¿Y que no terminó la obra?"),
          (2, "La obra se terminó en mayo. Había humedades, eso es verdad."),
          (3, "Protesto, señoría."), (4, "Reformule la pregunta.")]
NOMBRES = {"1": "Letrado actor", "2": "Testigo Llorens", "4": "Magistrada"}


def ejemplo():
    palabras, segundo = [], 0.0
    for hablante, texto in TURNOS:
        for p in texto.split():
            palabras.append(Palabra(p, segundo, segundo + 0.4, hablante, 0.3 if p == "humedades," else 0.99))
            segundo += 0.5
    return Transcripcion("vista.mkv", "deepgram", "nova-3", "es", segundo, palabras, dict(NOMBRES), "2026-12-01")


def texto_de(t, cita):
    return " ".join(p.texto for p in t.palabras[cita[0]:cita[1] + 1])


class PruebasPasajes(unittest.TestCase):
    def test_los_pasajes_cubren_todas_las_palabras_una_vez(self):
        t = ejemplo()
        largo = [Palabra(f"palabra{n}", n, n + 0.4, 9) for n in range(1000, 1400)]  # sin un solo punto
        t.palabras += largo
        lista = pasajes(t)
        self.assertEqual([i for p in lista for i in range(p["desde"], p["hasta"] + 1)], list(range(len(t.palabras))))
        for p in lista:
            self.assertEqual(len({t.palabras[i].hablante for i in range(p["desde"], p["hasta"] + 1)}), 1)
            self.assertLess(len(p["texto"]), 700)

    def test_el_pasaje_dice_quien_cuando_y_que_es_dudoso(self):
        lista = pasajes(ejemplo())
        self.assertTrue(lista[0]["texto"].startswith("[00:00:00] Letrado actor: Con la venia."))
        self.assertTrue(any("humedades,(?)" in p["texto"] for p in lista))

    def test_dos_voces_con_el_mismo_nombre_no_se_confunden(self):
        t = ejemplo()
        t.nombres["3"] = "Letrado actor"
        texto = "\n".join(p["texto"] for p in pasajes(t))
        self.assertIn("Letrado actor (voz 1):", texto)
        self.assertIn("Letrado actor (voz 3):", texto)

    def test_transcripcion_vacia(self):
        self.assertEqual(pasajes(Transcripcion("v", "d", "n", "es", 0, [])), [])


class PruebasPlantear(unittest.TestCase):
    def test_todos_los_botones_con_y_sin_persona(self):
        t = ejemplo()
        for boton in BOTONES:
            for persona in (None, 2):
                p = plantear(t, {"boton": boton, "persona": persona, "texto": "los {pagos} de marzo"})
                self.assertTrue(p["titulo"] and p["instruccion"])
                self.assertNotIn("{p}", p["titulo"] + p["instruccion"])
                if persona and boton != "incidencias":
                    self.assertIn("Testigo Llorens", p["titulo"])
                    self.assertIn("«Testigo Llorens»", p["instruccion"])
        p = plantear(t, {"boton": "dice", "persona": 2, "texto": "los {pagos}"})
        self.assertEqual(p["titulo"], "Qué dice Testigo Llorens de «los {pagos}»")

    def test_pregunta_libre_sobre_una_persona(self):
        p = plantear(ejemplo(), {"persona": 2, "texto": " ¿Reconoció las humedades? "})
        self.assertEqual(p["titulo"], "¿Reconoció las humedades?")
        self.assertIn("«Testigo Llorens»", p["instruccion"])

    def test_preguntas_no_validas(self):
        t = ejemplo()
        for orden in ({}, {"texto": "  "}, {"boton": "dice"}, {"boton": "otro"}, {"persona": 99, "texto": "x"},
                      {"texto": "x" * 2001}):
            with self.assertRaises(ValueError):
                plantear(t, orden)


class PruebasRespuesta(unittest.TestCase):
    def test_la_cita_va_con_la_linea_que_sostiene(self):
        filas = lineas([
            {"texto": "### Pagos\n\n- ", "citas": []},
            {"texto": "**Cobró** en marzo", "citas": [[0, 3]]},
            {"texto": ".\n- ", "citas": []},
            {"texto": "Terminó en mayo.\n", "citas": [[5, 8], [5, 8]]},
            {"texto": "\nNo consta nada más.", "citas": []}])
        self.assertEqual([f["tipo"] for f in filas], ["titulo", "punto", "punto", "parrafo"])
        self.assertEqual(filas[1]["trozos"], [["Cobró", True], [" en marzo.", False]])
        self.assertEqual([f["citas"] for f in filas], [[], [[0, 3]], [[5, 8]], []])

    def test_asteriscos_sin_cerrar_se_ven_tal_cual(self):
        self.assertEqual("".join(x for x, _ in lineas([{"texto": "a **b", "citas": []}])[0]["trozos"]), "a b")
        self.assertFalse(any(n for _, n in lineas([{"texto": "a **b", "citas": []}])[0]["trozos"]))

    def test_no_se_muestra_una_cita_a_un_pasaje_que_no_existe(self):
        class C:
            type, cited_text, document_index, document_title = "content_block_location", "x", 0, "t"

            def __init__(self, a, b):
                self.start_block_index, self.end_block_index = a, b

        class B:
            type, text = "text", "Algo"
            citations = [C(0, 1), C(500, 501), C(2, 2), C(-1, 1)]

        bloques = ordenar([B()], pasajes(ejemplo()))
        self.assertEqual(len(bloques[0]["citas"]), 1)
        self.assertEqual(len(bloques[0]["api"]), 1)

    def test_lo_anterior_se_reenvia_sin_citas_si_se_ha_corregido(self):
        t = ejemplo()
        lista = pasajes(t)
        from transcriptor.preguntas import huella
        previa = {"instruccion": "¿Cobró?", "huella": huella(lista), "bloques": [{"texto": "Sí", "citas": [[0, 1]], "api": [{"a": 1}]}]}
        libre = plantear(t, {"texto": "¿Y cuándo?"})
        m = mensajes(t, lista, libre, [previa])
        self.assertEqual([x["role"] for x in m], ["user", "assistant", "user"])
        self.assertEqual(m[0]["content"][0]["type"], "document")
        self.assertIn("citations", m[1]["content"][0])
        t.palabras[-1].hablante = 1
        m = mensajes(t, pasajes(t), libre, [previa])
        self.assertNotIn("citations", m[1]["content"][0])
        # Los botones no arrastran la conversación.
        self.assertEqual(len(mensajes(t, lista, plantear(t, {"boton": "resumen"}), [previa])), 1)


class PruebasServicio(unittest.TestCase):
    def setUp(self):
        self.entorno = dict(os.environ)
        self.raiz = Path(tempfile.mkdtemp())
        self.claude = arrancar()
        os.environ.update(TRANSCRIPTOR_CONFIG=str(self.raiz / "config"), ANTHROPIC_API_KEY="clave-de-prueba",
                          ANTHROPIC_BASE_URL=f"http://127.0.0.1:{self.claude.server_port}", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        ClaudeFalso.peticiones, ClaudeFalso.codigo, ClaudeFalso.motivo, ClaudeFalso.corte = [], 200, "end_turn", False
        ClaudeFalso.seguir.set()
        ClaudeFalso.respuesta = [("Sí, reconoce el cobro", ["Con la venia", "Llorens: Sí"]), (".\n\n- ", []),
                                 ("Admite que había humedades.", ["humedades"])]
        carpeta = self.raiz / "trabajo" / "vista"
        carpeta.mkdir(parents=True)
        ejemplo().guardar(carpeta / "vista.transcripcion.json")
        self.s = web.Servicio(self.raiz / "trabajo")
        self.t = self.s.trabajo("vista")

    def tearDown(self):
        ClaudeFalso.seguir.set()
        self.claude.shutdown()
        self.claude.server_close()
        os.environ.clear()
        os.environ.update(self.entorno)
        shutil.rmtree(self.raiz, ignore_errors=True)

    def esperar(self, condicion=lambda r: not r["pendiente"]):
        for _ in range(500):
            r = self.s.respuestas(self.t)
            if condicion(r):
                return r
            time.sleep(0.01)
        self.fail("No ha contestado")

    def preguntar(self, **orden):
        self.s.preguntar(self.t, orden)
        return self.esperar()

    def test_respuesta_con_citas_que_llevan_a_la_frase_exacta(self):
        r = self.preguntar(texto="¿Cobró?", persona=2)
        self.assertIsNone(r["fallo"])
        filas = r["respuestas"][0]["filas"]
        t = ejemplo()
        self.assertEqual([texto_de(t, c) for c in filas[0]["citas"]], [TURNOS[0][1], "Sí."])
        self.assertIn("humedades,", texto_de(t, filas[1]["citas"][0]))
        p = ClaudeFalso.peticiones[0]
        self.assertIn("clave-de-prueba", " ".join(p["cabeceras"].values()))
        documento = p["messages"][0]["content"][0]
        self.assertTrue(documento["citations"]["enabled"])
        self.assertEqual(documento["cache_control"]["type"], "ephemeral")
        self.assertNotIn("format", p["output_config"])  # incompatible con las citas

    def test_la_transcripcion_se_envia_igual_en_la_pregunta_siguiente(self):
        self.preguntar(texto="¿Cobró?")
        r = self.preguntar(texto="¿Y cuándo?")
        self.assertEqual([x["id"] for x in r["respuestas"]], [1, 2])
        a, b = ClaudeFalso.peticiones
        self.assertEqual(json.dumps(a["messages"][0]), json.dumps(b["messages"][0]))
        self.assertEqual(a["system"], b["system"])
        self.assertEqual(len(b["messages"]), 3)

    def test_se_conservan_al_reabrir_y_avisan_si_se_corrige_despues(self):
        self.preguntar(boton="resumen")
        s = web.Servicio(self.raiz / "trabajo")
        t = s.trabajo("vista")
        self.assertFalse(s.respuestas(t)["respuestas"][0]["desfasada"])
        s.editar(t, {"op": "asignar", "desde": 0, "hasta": 2, "hablante": 4})
        self.assertTrue(s.respuestas(t)["respuestas"][0]["desfasada"])

    def test_sin_clave_no_se_envia_nada(self):
        del os.environ["ANTHROPIC_API_KEY"]
        with self.assertRaisesRegex(ValueError, "Falta la clave"):
            self.s.preguntar(self.t, {"texto": "x"})
        self.assertEqual(ClaudeFalso.peticiones, [])

    def test_fallos_explicados_y_se_puede_repetir(self):
        for codigo, texto in ((401, "no es válida"), (400, "no tiene saldo")):
            ClaudeFalso.codigo = codigo
            r = self.preguntar(boton="dice", texto="pagos", persona=2)
            self.assertIn(texto, r["fallo"]["mensaje"])
            self.assertEqual(r["fallo"]["orden"], {"boton": "dice", "persona": 2, "texto": "pagos"})
        ClaudeFalso.codigo = 200
        r = self.preguntar(**r["fallo"]["orden"])
        self.assertIsNone(r["fallo"])
        self.assertEqual(len(r["respuestas"]), 1)

    def test_conexion_cortada_y_respuesta_rechazada(self):
        ClaudeFalso.motivo = "refusal"
        self.assertIn("declinado", self.preguntar(texto="x")["fallo"]["mensaje"])
        ClaudeFalso.motivo, ClaudeFalso.respuesta = "end_turn", []
        self.assertIn("vacía", self.preguntar(texto="x")["fallo"]["mensaje"])
        ClaudeFalso.motivo, ClaudeFalso.respuesta = "max_tokens", [("A medias", [])]
        self.assertTrue(self.preguntar(texto="x")["respuestas"][0]["cortada"])

    def test_si_se_corta_internet_no_se_guarda_como_completa(self):
        ClaudeFalso.corte = True
        r = self.preguntar(texto="x")
        self.assertTrue(r["fallo"] or r["respuestas"][0]["cortada"], r)

    def test_parar_guarda_lo_escrito_y_deja_preguntar_otra(self):
        ClaudeFalso.seguir.clear()
        self.s.preguntar(self.t, {"texto": "larga"})
        r = self.esperar(lambda r: r["pendiente"] and r["pendiente"]["filas"])
        self.assertIn("reconoce el cobro", r["pendiente"]["filas"][0]["trozos"][0][0])
        with self.assertRaisesRegex(ValueError, "Espera"):
            self.s.preguntar(self.t, {"texto": "otra"})
        with self.assertRaisesRegex(ValueError, "Espera"):
            self.s.eliminar(self.t)
        self.s.parar_pregunta(self.t)
        r = self.s.respuestas(self.t)
        self.assertTrue(r["respuestas"][0]["cortada"])
        ClaudeFalso.seguir.set()
        r = self.preguntar(texto="otra")
        self.assertEqual([x["titulo"] for x in r["respuestas"]], ["larga", "otra"])

    def test_corregir_mientras_contesta_no_estropea_las_citas(self):
        ClaudeFalso.seguir.clear()
        self.s.preguntar(self.t, {"texto": "x"})
        self.esperar(lambda r: r["pendiente"] and r["pendiente"]["filas"])
        self.s.editar(self.t, {"op": "asignar", "desde": 0, "hasta": 2, "hablante": 4})
        ClaudeFalso.seguir.set()
        r = self.esperar()["respuestas"][0]
        self.assertTrue(r["desfasada"])
        self.assertIn("humedades,", texto_de(ejemplo(), r["filas"][1]["citas"][0]))

    def test_corregir_el_texto_mientras_contesta_y_despues(self):
        """Las citas señalan palabras por su posición: tienen que seguir a su frase si se añaden otras delante."""
        def corregir(desde, hasta, texto):
            self.s.editar(self.t, {"op": "texto", "desde": desde, "hasta": hasta, "texto": texto})

        def citado():
            tr = Transcripcion.cargar(self.t.json)
            return [texto_de(tr, c) for f in self.s.respuestas(self.t)["respuestas"][1]["filas"] for c in f["citas"]]

        self.preguntar(texto="anterior")
        ClaudeFalso.seguir.clear()
        self.s.preguntar(self.t, {"texto": "x"})
        self.esperar(lambda r: r["pendiente"] and r["pendiente"]["filas"])
        corregir(0, 2, "Con la venia de su señoría.")
        self.assertNotIn("respuestas", self.s.respuestas(self.t))
        r = self.s.respuestas(self.t, todas=True)  # lo que pide la pantalla al cambiar el texto
        self.assertEqual(r["version"], self.s.vista(self.t)["version"])
        for filas in (r["pendiente"]["filas"], r["respuestas"][0]["filas"]):
            self.assertEqual(texto_de(Transcripcion.cargar(self.t.json), filas[0]["citas"][1]), "Sí.")
        ClaudeFalso.seguir.set()
        self.assertTrue(self.esperar()["respuestas"][1]["desfasada"])
        primera = TURNOS[0][1].replace("venia.", "venia de su señoría.")
        self.assertEqual(citado()[:2], [primera, "Sí."])
        si = Transcripcion.cargar(self.t.json).palabras.index(
            next(p for p in Transcripcion.cargar(self.t.json).palabras if p.texto == "Sí."))
        corregir(si, si, "Sí, los recibí.")
        self.assertEqual(citado()[:2], [primera, "Sí, los recibí."])
        self.assertIn("humedades,", citado()[2])
        from docx import Document
        word = "\n".join(p.text for p in Document(str(self.s.respuesta_en_word(self.t, 2))).paragraphs)
        self.assertIn("Testigo Llorens: «Sí, los recibí.»", word)
        corregir(si, si + 2, "")  # la frase citada se quita entera: no queda cita vacía
        self.assertEqual(len(citado()), 2)

    def test_borrar_no_reutiliza_el_numero_y_eliminar_lo_borra_todo(self):
        self.preguntar(texto="una")
        self.preguntar(texto="dos")
        self.s.borrar_respuesta(self.t, 2)
        r = self.preguntar(texto="tres")
        self.assertEqual([x["id"] for x in r["respuestas"]], [1, 3])
        self.s.respuesta_en_word(self.t, 3)
        with self.assertRaises(LookupError):
            self.s.respuesta_en_word(self.t, 2)
        self.s.borrar_respuesta(self.t, None)
        self.assertEqual(self.s.respuestas(self.t)["respuestas"], [])
        self.assertFalse(self.s.eliminar(self.t))
        self.assertFalse(self.t.carpeta.exists())

    def test_word_con_citas_literales_y_dudas_resaltadas(self):
        from docx import Document
        self.preguntar(texto="¿Cobró?")
        self.s.editar(self.t, {"op": "asignar", "desde": 0, "hasta": 2, "hablante": 4})
        doc = Document(str(self.s.respuesta_en_word(self.t, 1)))
        texto = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("¿Cobró?", texto)
        self.assertIn("Testigo Llorens: «Sí.»", texto)
        self.assertIn("Coteja cada cita", texto)
        self.assertIn("anterior a las últimas correcciones", texto)
        dudosas = [r.text for p in doc.paragraphs for r in p.runs if r.font.highlight_color]
        self.assertEqual(dudosas, ["humedades,"])
        self.assertEqual({doc.styles[e].font.name for e in ("Normal", "Heading 2", "List Bullet")}, {"Avenir Next LT Pro Light"})

    def test_archivo_de_preguntas_danado(self):
        (self.t.carpeta / "preguntas.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.s.respuestas(self.t)["respuestas"], [])
        self.assertEqual(len(self.preguntar(texto="x")["respuestas"]), 1)


if __name__ == "__main__":
    unittest.main()
