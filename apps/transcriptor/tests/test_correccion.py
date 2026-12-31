"""Pruebas de la corrección a mano de lo que se dijo.

    python -m unittest discover apps/transcriptor/tests
"""

import json
import os
import random
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docx import Document

from transcriptor import web
from transcriptor.agentes import para_agentes
from transcriptor.modelo import Palabra, Transcripcion, ajustar_turnos, originales, texto_de
from transcriptor.preguntas import pasajes
from transcriptor.revision import fragmentos
from transcriptor.salida import escribir_docx, subtitulos, texto_plano

# (hablante, lo que creyó oír el sistema). El 0,3 marca las dudosas.
TURNOS = [(1, "Señor Llorens, ¿cobró usted la obra?"),
          (2, "No se han parado los 18400 euros. Yo fui el encargado."),
          (3, "Protesto, eso no está aprobado.")]


def ejemplo():
    palabras = []
    for hablante, texto in TURNOS:
        for p in texto.split():
            n = len(palabras)
            palabras.append(Palabra(p, n, n + 0.6, hablante, 0.3 if p == "parado" else 0.99))
    return Transcripcion("vista.mkv", "deepgram", "nova-3", "es", len(palabras), palabras, {"2": "Testigo"}, "2026-12-01")


def buscar(t, texto):
    """[desde, hasta] de unas palabras seguidas."""
    trozos = texto.split()
    for i in range(len(t.palabras)):
        if [p.texto for p in t.palabras[i:i + len(trozos)]] == trozos:
            return i, i + len(trozos) - 1
    raise AssertionError(f"No está: {texto}")


def dice(t, tramo):
    return texto_de(t.palabras[tramo[0]:tramo[1] + 1])


class PruebasModelo(unittest.TestCase):
    def setUp(self):
        self.t = ejemplo()
        self.inicial = ejemplo().palabras

    def corregir(self, frase, nuevo):
        return self.t.corregir_texto(*buscar(self.t, frase), nuevo)

    def test_cambiar_una_palabra_conserva_lo_que_puso_el_sistema(self):
        self.corregir("No se han parado los 18400 euros.", "No se han pagado los 18.400 euros.")
        self.assertEqual([(c["sistema"], c["ahora"]) for c in self.t.correcciones()],
                         [("parado", "pagado"), ("18400", "18.400")])
        self.assertEqual(len(self.t.palabras), len(self.inicial))
        self.assertEqual([(p.inicio, p.fin) for p in self.t.palabras], [(p.inicio, p.fin) for p in self.inicial])
        self.assertFalse(any(p.dudosa for p in self.t.palabras))  # la frase la ha oído una persona

    def test_guardar_sin_cambios_la_da_por_comprobada(self):
        self.assertTrue(self.inicial[buscar(self.t, "parado")[0]].dudosa)
        self.assertIsNotNone(self.corregir("No se han parado los 18400 euros.", "No se han parado los 18400 euros."))
        self.assertFalse(any(p.dudosa for p in self.t.palabras))
        self.assertEqual(self.t.correcciones(), [])
        self.assertIsNone(self.corregir("No se han parado los 18400 euros.", "No se han parado los 18400 euros."))

    def test_mas_palabras_y_menos_palabras(self):
        self.corregir("No se han parado los 18400 euros.", "No, no se me han pagado nunca los 18.400 euros.")
        self.assertEqual(texto_de(self.t.palabras[6:17]), "No, no se me han pagado nunca los 18.400 euros. Yo")
        inicios = [p.inicio for p in self.t.palabras]
        self.assertEqual(inicios, sorted(inicios))
        self.corregir("No, no se me han pagado nunca los 18.400 euros.", "No.")
        self.assertIn("Testigo:\nNo. Yo fui el encargado.", texto_plano(self.t))
        self.assertEqual(originales(self.t.palabras), self.inicial)

    def test_volver_a_escribir_el_original_no_deja_correcciones(self):
        self.corregir("Yo fui el encargado.", "Yo no fui nunca el encargado de la obra.")
        self.corregir("Yo no fui nunca el encargado de la obra.", "Yo fui el encargado.")
        self.assertEqual(self.t.correcciones(), [])
        self.assertEqual(len(self.t.palabras), len(self.inicial))

    def test_quitar_una_frase_que_nadie_dijo_y_recuperarla(self):
        desde, hasta = buscar(self.t, "Yo fui el encargado.")
        self.t.corregir_texto(desde, hasta, "   ")
        self.assertNotIn("encargado", texto_plano(self.t))
        self.assertEqual(self.t.correcciones()[0]["sistema"], "Yo fui el encargado.")
        self.t.restaurar_texto(desde, hasta)
        self.assertEqual(self.t.palabras, self.inicial)

    def test_quitar_todo_lo_de_una_persona(self):
        self.t.corregir_texto(*buscar(self.t, "Protesto, eso no está aprobado."), "")
        self.assertEqual(self.t.hablantes(), [1, 2])
        self.assertNotIn("Hablante 3", texto_plano(self.t))
        self.assertEqual(self.t.nuevo_hablante(), 4)  # el 3 sigue ocupado: puede volver
        self.assertEqual(sum(len(i.palabras) for i in self.t.intervenciones()), len(self.t.palabras))

    def test_no_mezcla_a_dos_personas(self):
        with self.assertRaisesRegex(ValueError, "más de una persona"):
            self.t.corregir_texto(3, 8, "x")
        self.assertEqual(self.t.palabras, self.inicial)

    def test_lo_pegado_se_limpia(self):
        self.corregir("Yo fui el encargado.", "Yo\u200b fui\r\n el \t encargado\x07\ud800 general.")
        self.assertIn("Yo fui el encargado general.", texto_plano(self.t))
        with self.assertRaisesRegex(ValueError, "demasiado larga"):
            self.corregir("Protesto,", "x" * 5001)

    def test_se_guarda_y_se_abre_igual(self):
        self.corregir("Yo fui el encargado.", "Yo fui el encargado general de obra.")
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "t.json"
            self.t.guardar(ruta)
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertNotIn("original", datos["palabras"][0])  # solo en las que ha tocado alguien
            self.assertEqual(Transcripcion.cargar(ruta), self.t)
            # Una de antes de poder corregir, y una de una versión posterior.
            del datos["movimientos"]
            datos["palabras"][0]["nuevo"] = 1
            ruta.write_text(json.dumps(datos), encoding="utf-8")
            self.assertEqual(Transcripcion.cargar(ruta).palabras, self.t.palabras)

    def test_las_citas_siguen_en_su_frase(self):
        version = len(self.t.movimientos)
        citas = {f: buscar(self.t, f) for f in ("Señor Llorens,", "fui el", "Yo fui el encargado.", "Protesto, eso no está aprobado.")}
        self.corregir("No se han parado los 18400 euros.", "No, a mí no me han pagado todavía los 18.400 euros.")
        self.corregir("Yo fui el encargado.", "Pero yo fui el único encargado de todo.")
        ahora = {f: dice(self.t, self.t.situar(*c, version)) for f, c in citas.items()}
        self.assertEqual(ahora, {"Señor Llorens,": "Señor Llorens,", "fui el": "fui el",
                                 "Yo fui el encargado.": "Pero yo fui el único encargado de todo.",
                                 "Protesto, eso no está aprobado.": "Protesto, eso no está aprobado."})

    def test_cita_a_unas_palabras_que_se_retiran(self):
        self.corregir("Yo fui el encargado.", "Yo fui el encargado. Lo juro.")
        version, cita = len(self.t.movimientos), buscar(self.t, "Lo juro.")
        self.t.corregir_texto(*cita, "")
        self.assertIsNone(self.t.situar(*cita, version))

    def test_el_ajuste_automatico_no_tropieza_con_lo_quitado(self):
        self.corregir("Yo fui el encargado.", "")
        ajustar_turnos(self.t.palabras)
        self.assertEqual(self.t.hablantes(), [1, 2, 3])

    def test_correcciones_al_azar(self):
        """Pase lo que pase: no se pierde el original, los tiempos van en orden, las citas no se mueven y se puede deshacer."""
        for semilla in range(250):
            azar = random.Random(semilla)
            t, hechas, citas = ejemplo(), [], []
            for _ in range(azar.randint(1, 8)):
                indice, tramos = 0, []
                for i in t.intervenciones():
                    tramos.append((indice, indice + len(i.palabras) - 1))
                    indice += len(i.palabras)
                self.assertEqual(indice, len(t.palabras))
                a, b = azar.choice(tramos)
                a = azar.randint(a, b)
                b = azar.randint(a, b)
                citas.append((a, b, len(t.movimientos), [p.inicio for p in t.palabras[a:b + 1] if p.original != ""]))
                palabras = [p.texto for p in t.palabras[a:b + 1] if p.texto]
                for _ in range(azar.randint(0, 4)):
                    if palabras and azar.random() < 0.5:
                        palabras.pop(azar.randrange(len(palabras)))
                    else:
                        palabras.insert(azar.randint(0, len(palabras)), azar.choice(["no", "Sí.", "¿eh?", "obra"]))
                largo = len(t.palabras)
                habia = t.corregir_texto(a, b, " ".join(palabras))
                cuantas = b - a + 1 + len(t.palabras) - largo
                self.assertEqual(texto_de(t.palabras[a:a + cuantas]), " ".join(palabras))
                if habia is not None:
                    hechas.append((a, cuantas, habia))
                self.assertEqual(originales(t.palabras), self.inicial)
                inicios = [p.inicio for p in t.palabras]
                self.assertEqual(inicios, sorted(inicios))
                for desde, hasta, version, suyas in citas:
                    s = t.situar(desde, hasta, version)
                    self.assertEqual([p.inicio for p in t.palabras[s[0]:s[1] + 1] if p.original != ""] if s else [], suyas)
                for trozos in (fragmentos(t.palabras), pasajes(t)):  # lo que lee la IA es lo que se ve
                    self.assertEqual(" ".join(x for f in trozos if (x := dice(t, (f["desde"], f["hasta"])))), texto_de(t.palabras))
            while hechas:
                t.reponer(*hechas.pop())
            self.assertEqual(t.palabras, self.inicial)


class PruebasDocumentos(unittest.TestCase):
    def setUp(self):
        self.t = ejemplo()
        self.t.corregir_texto(*buscar(self.t, "No se han parado los 18400 euros."), "No se han pagado los 18400 euros.")
        self.t.corregir_texto(*buscar(self.t, "Protesto, eso no está aprobado."), "")

    def test_word_texto_y_subtitulos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            escribir_docx(self.t, Path(carpeta) / "t.docx")
            doc = Document(Path(carpeta) / "t.docx")
        word = "\n".join(p.text for p in doc.paragraphs)
        for texto in (word, texto_plano(self.t)):
            self.assertIn("No se han pagado los 18400 euros. Yo fui el encargado.", texto)
            self.assertIn("Transcripción automática con 2 pasajes corregidos a mano. El resto está sin revisar.", texto)
            self.assertNotIn("parado", texto)
            self.assertNotIn("Hablante 3", texto)
        self.assertFalse([r.text for p in doc.paragraphs for r in p.runs if r.font.highlight_color])
        self.assertIn("pagado", subtitulos(self.t))
        self.assertNotIn("Hablante 3", subtitulos(self.t))
        self.assertIn("Transcripción automática sin revisar.", texto_plano(ejemplo()))

    def test_archivo_para_agentes(self):
        ia = para_agentes(self.t)
        self.assertEqual(ia["corregido_a_mano"], [
            {"inicio": "00:00:09", "ahora": "pagado", "sistema": "parado"},
            {"inicio": "00:00:17", "ahora": "", "sistema": "Protesto, eso no está aprobado."}])
        self.assertEqual([i["texto"] for i in ia["intervenciones"]],
                         ["Señor Llorens, ¿cobró usted la obra?", "No se han pagado los 18400 euros. Yo fui el encargado."])


class PruebasServicio(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.raiz, True)
        carpeta = self.raiz / "vista"
        carpeta.mkdir()
        ejemplo().guardar(carpeta / "vista.transcripcion.json")
        self.s = web.Servicio(self.raiz)
        self.t = self.s.trabajo("vista")

    @property
    def tr(self):
        return Transcripcion.cargar(self.t.json)

    def corregir(self, frase, nuevo, **mas):
        desde, hasta = buscar(self.tr, frase)
        return self.s.editar(self.t, {"op": "texto", "desde": desde, "hasta": hasta, "texto": nuevo, **mas})

    def test_corregir_deshacer_y_dejar_como_estaba(self):
        vista = self.corregir("No se han parado", "Nunca me han pagado", antes="No se han parado")
        self.assertEqual(vista["correcciones"], 2)
        self.assertEqual([p[3:] for p in vista["intervenciones"][1]["palabras"][:4]], [["No"], ["se"], [], ["parado"]])
        self.assertIn("Nunca me han pagado", (self.t.json.parent / "vista.transcripcion.ia.json").read_text(encoding="utf-8"))
        self.s.editar(self.t, {"op": "deshacer"})
        self.assertEqual(self.tr.palabras, ejemplo().palabras)
        self.corregir("No se han parado", "Nada")
        desde, _ = buscar(self.tr, "Nada")
        self.s.editar(self.t, {"op": "texto", "desde": desde, "hasta": desde + 3, "restaurar": True})
        self.assertEqual(self.tr.palabras, ejemplo().palabras)

    def test_deshacer_mezclando_texto_y_personas(self):
        self.corregir("Yo fui el encargado.", "Yo fui el encargado de todo. Sí.")
        a, b = buscar(self.tr, "Sí.")
        self.s.editar(self.t, {"op": "asignar", "desde": a, "hasta": b, "hablante": 1})
        self.corregir("Protesto,", "Protesto, señoría,")
        self.assertEqual([i.texto for i in self.tr.intervenciones()][1:],
                         ["No se han parado los 18400 euros. Yo fui el encargado de todo.", "Sí.",
                          "Protesto, señoría, eso no está aprobado."])
        for _ in range(3):
            self.s.editar(self.t, {"op": "deshacer"})
        self.assertEqual(self.tr.palabras, ejemplo().palabras)
        self.assertFalse(self.s.vista(self.t)["deshacer"])

    def test_orden_de_una_pantalla_atrasada(self):
        version = self.s.vista(self.t)["version"]
        desde, hasta = buscar(self.tr, "Protesto, eso no está aprobado.")
        self.corregir("Yo fui el encargado.", "Yo fui, en realidad, el encargado de todo.")
        self.s.editar(self.t, {"op": "asignar", "desde": desde, "hasta": hasta, "version": version, "hablante": 1})
        self.assertEqual(self.tr.intervenciones()[-1].hablante, 1)
        self.assertEqual(self.tr.intervenciones()[-1].texto, "Protesto, eso no está aprobado.")
        with self.assertRaisesRegex(ValueError, "ha cambiado"):
            self.corregir("Protesto, eso", "x", antes="Protesto, esto")
        with self.assertRaisesRegex(ValueError, "no existe"):
            self.s.editar(self.t, {"op": "texto", "desde": 5, "hasta": 500, "texto": "x"})

    def test_propuestas_de_la_ia_despues_de_corregir(self):
        tr = self.tr
        cambios = [{"id": n, "desde": a, "hasta": b, "de": tr.palabras[a].hablante, "a": 1, "texto": dice(tr, (a, b)),
                    "inicio": tr.palabras[a].inicio, "motivo": ""}
                   for n, (a, b) in enumerate((buscar(tr, f) for f in ("Yo fui el encargado.", "Protesto, eso no está aprobado.")), 1)]
        self.s._guardar_propuesta(self.t, {"modelo": "m", "existentes": [1, 2, 3], "nombres": [], "cambios": cambios})
        self.corregir("No se han parado los 18400 euros.", "No se me han pagado todavía los 18.400 euros.")
        self.corregir("Protesto, eso no está aprobado.", "Protesto, señoría, eso no está probado.")
        propuesta = self.s.propuesta(self.t)
        self.assertEqual([c["texto"] for c in propuesta["cambios"]],
                         ["Yo fui el encargado.", "Protesto, señoría, eso no está probado."])
        self.s.editar(self.t, {"op": "revision", "cambios": [1, 2]})
        self.assertEqual([(i.hablante, i.texto) for i in self.tr.intervenciones()][1:],
                         [(2, "No se me han pagado todavía los 18.400 euros."),
                          (1, "Yo fui el encargado. Protesto, señoría, eso no está probado.")])
        # Al deshacerla, las propuestas vuelven a su sitio, también si después se deshace la corrección.
        self.s.editar(self.t, {"op": "deshacer"})
        self.s.editar(self.t, {"op": "deshacer"})
        self.assertEqual([c["texto"] for c in self.s.propuesta(self.t)["cambios"]],
                         ["Yo fui el encargado.", "Protesto, eso no está aprobado."])
        self.corregir("Yo fui el encargado.", "")
        self.assertEqual([c["id"] for c in self.s.propuesta(self.t)["cambios"]], [2])

    def test_corregir_mientras_revisa_claude(self):
        def tarda(tr, clave):
            a, b = buscar(tr, "Protesto, eso no está aprobado.")
            self.corregir("Yo fui el encargado.", "Yo fui, señoría, el encargado de todo.")
            return {"modelo": "m", "existentes": [1, 2, 3], "nombres": [], "movimientos": len(tr.movimientos),
                    "cambios": [{"id": 1, "desde": a, "hasta": b, "de": 3, "a": 1, "texto": dice(tr, (a, b)), "motivo": ""}]}

        with mock.patch.dict(os.environ, ANTHROPIC_API_KEY="x"), mock.patch.object(web, "revisar", tarda):
            propuesta = self.s.revisar(self.t)
        self.assertEqual([dice(self.tr, (c["desde"], c["hasta"])) for c in propuesta["cambios"]],
                         ["Protesto, eso no está aprobado."])


if __name__ == "__main__":
    unittest.main()
