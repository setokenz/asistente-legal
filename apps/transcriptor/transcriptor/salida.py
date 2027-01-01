"""Escribe la transcripción en Word, texto plano, subtítulos y el archivo para agentes de IA."""

from __future__ import annotations

from datetime import date
from itertools import groupby
from pathlib import Path

from .agentes import escribir_agentes
from .modelo import Transcripcion, agrupar, reloj
from .preguntas import lineas
from .revision import vigentes

FUENTE = "Avenir Next LT Pro Light"
AVISO = (
    "Puede contener palabras mal oídas aunque no "
    "estén resaltadas: el sistema suele equivocarse con seguridad (por ejemplo, «aprobado» "
    "por «probado»). Las resaltadas en amarillo son aquellas en las que además tiene dudas. "
    "Antes de citar un pasaje, cotéjalo con la grabación en el minuto indicado. La "
    "atribución a cada hablante también es automática y falla sobre todo en los cambios "
    "de turno."
)
AVISO_RESPUESTA = (
    "Respuesta de una inteligencia artificial a partir de una transcripción automática. Las frases citadas son "
    "literales de la transcripción; lo demás es interpretación suya y puede estar equivocado o incompleto. "
    "Coteja cada cita con la grabación, en el minuto indicado, antes de usarla."
)


def escribir_todo(t: Transcripcion, carpeta: Path, base: str) -> list[Path]:
    """Guarda la transcripción y sus documentos."""
    carpeta.mkdir(parents=True, exist_ok=True)
    datos = carpeta / f"{base}.json"
    t.guardar(datos)  # primero: si fallan los documentos, la transcripción ya está a salvo
    return [*escribir_documentos(t, carpeta, base), datos]


def escribir_documentos(t: Transcripcion, carpeta: Path, base: str, propuesta: dict | None = None) -> list[Path]:
    """Genera Word, texto, subtítulos y el .ia.json. No toca el .json, que puede estar corrigiéndose."""
    texto, srt = carpeta / f"{base}.txt", carpeta / f"{base}.srt"
    texto.write_text(texto_plano(t), encoding="utf-8")
    srt.write_text(subtitulos(t), encoding="utf-8")
    agentes = escribir_agentes(t, carpeta / f"{base}.ia.json", propuesta)
    return [escribir_docx(t, carpeta / f"{base}.docx", propuesta=propuesta), texto, srt, agentes]


def aviso(t: Transcripcion) -> str:
    n = len(t.correcciones())
    if not n:
        return "Transcripción automática sin revisar. " + AVISO
    return (f"Transcripción automática con {n} " + ("pasaje corregido" if n == 1 else "pasajes corregidos")
            + " a mano. El resto está sin revisar. " + AVISO)


def texto_plano(t: Transcripcion) -> str:
    lineas = [f"Transcripción de {t.origen}", f"Duración: {reloj(t.duracion)}", "", aviso(t), ""]
    for i in t.intervenciones():
        if not i.texto:
            continue
        lineas += [f"[{reloj(i.inicio)}] {t.nombre(i.hablante)}:", i.texto, ""]
    return "\n".join(lineas)


def subtitulos(t: Transcripcion, maximo_palabras: int = 12, maximo_segundos: float = 6.0) -> str:
    def marca(segundos: float) -> str:
        milesimas = int(round(segundos * 1000))
        return f"{reloj(milesimas // 1000)},{milesimas % 1000:03d}"

    bloques: list[str] = []
    for i in t.intervenciones():
        tramo: list = []
        palabras = i.visibles
        for palabra in palabras:
            tramo.append(palabra)
            lleno = len(tramo) >= maximo_palabras or tramo[-1].fin - tramo[0].inicio >= maximo_segundos
            if lleno or palabra is palabras[-1]:
                texto = " ".join(p.texto for p in tramo)
                bloques.append(
                    f"{len(bloques) + 1}\n{marca(tramo[0].inicio)} --> {marca(tramo[-1].fin)}\n"
                    f"{t.nombre(i.hablante)}: {texto}\n"
                )
                tramo = []
    return "\n".join(bloques)


def _documento():
    """Documento de Word vacío con la fuente del despacho."""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    doc = Document()
    for nombre in ("Normal", "Title", "Heading 1", "Heading 2", "List Bullet"):
        estilo = doc.styles[nombre]
        estilo.font.name = FUENTE
        fuentes = estilo.element.get_or_add_rPr().get_or_add_rFonts()
        for atributo in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            fuentes.set(qn(atributo), FUENTE)
        for tema in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            fuentes.attrib.pop(qn(tema), None)
        estilo.font.color.rgb = RGBColor(0, 0, 0)
    doc.styles["Normal"].font.size = Pt(11)
    return doc


def _escribir_palabras(parrafo, palabras: list, puntos: float | None = None) -> None:
    """Añade las palabras al párrafo, con las dudosas resaltadas en amarillo."""
    from docx.enum.text import WD_COLOR_INDEX
    from docx.shared import Pt

    # Se juntan las palabras seguidas con la misma marca para no crear un tramo por palabra.
    for k, (dudoso, tramo) in enumerate(groupby((p for p in palabras if p.texto), key=lambda p: p.dudosa)):
        if k:
            parrafo.add_run(" ")
        run = parrafo.add_run(" ".join(p.texto for p in tramo))
        if dudoso:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        if puntos:
            run.font.size = Pt(puntos)


def _guardar_docx(doc, ruta: Path) -> Path:
    for copia in range(1, 21):
        destino = ruta if copia == 1 else ruta.with_name(f"{ruta.stem} ({copia}){ruta.suffix}")
        try:
            doc.save(str(destino))
            return destino
        except PermissionError:  # en Windows, el Word anterior está abierto: se guarda al lado
            continue
    raise ValueError(f"No se puede guardar «{ruta.name}». Ciérralo en Word y vuelve a intentarlo.")


def escribir_docx(t: Transcripcion, ruta: Path, solo: set[int] | None = None,
                 propuesta: dict | None = None) -> Path:
    """Escribe el Word y devuelve su ruta. Con `solo`, únicamente lo que dicen esos hablantes."""
    from docx.shared import Pt

    # Lo que la IA cambió por su cuenta y nadie ha comprobado se dice en el propio documento.
    sin_comprobar = len(vigentes(t, propuesta)) if propuesta and propuesta.get("aplicada") else 0
    doc = _documento()
    doc.add_heading("Transcripción" if not solo else "Intervenciones de " + ", ".join(t.nombre(h) for h in sorted(solo)), level=0)
    ficha = doc.add_paragraph()
    for etiqueta, valor in (
        ("Grabación", t.origen),
        ("Duración", reloj(t.duracion)),
        ("Hablantes detectados", str(len(t.hablantes()))),
        *([("Contenido", "solo las intervenciones de " + ", ".join(t.nombre(h) for h in sorted(solo)))] if solo else []),
        ("Sistema", f"{t.motor} ({t.modelo})"),
        *([("Fecha de la transcripción", date.fromisoformat(t.fecha).strftime("%d/%m/%Y"))] if t.fecha else []),
        *([("Revisión con IA", f"{sin_comprobar} " + ("frase cambiada" if sin_comprobar == 1 else "frases cambiadas")
            + " de persona automáticamente, sin comprobar")] if sin_comprobar else []),
        ("Documento generado el", date.today().strftime("%d/%m/%Y")),
    ):
        ficha.add_run(f"{etiqueta}: ").bold = True
        ficha.add_run(f"{valor}\n")
    doc.add_paragraph().add_run(aviso(t)).italic = True

    for i in t.intervenciones():
        if not i.texto or (solo and i.hablante not in solo):
            continue
        cabecera = doc.add_paragraph()
        cabecera.paragraph_format.space_before = Pt(10)
        cabecera.paragraph_format.space_after = Pt(0)
        cabecera.paragraph_format.keep_with_next = True
        cabecera.add_run(f"[{reloj(i.inicio)}] {t.nombre(i.hablante)}:").bold = True

        parrafo = doc.add_paragraph()
        _escribir_palabras(parrafo, i.palabras)
    return _guardar_docx(doc, ruta)


def escribir_respuesta(t: Transcripcion, respuesta: dict, ruta: Path, desfasada: bool = False) -> Path:
    """Word con una respuesta de la IA y, bajo cada afirmación, las frases en que se apoya."""
    from docx.shared import Pt

    doc = _documento()
    doc.add_heading(respuesta["titulo"], level=0)
    ficha = doc.add_paragraph()
    for etiqueta, valor in (("Grabación", t.origen), ("Respuesta de", respuesta["modelo"]),
                            ("Fecha", date.fromisoformat(respuesta["fecha"]).strftime("%d/%m/%Y"))):
        ficha.add_run(f"{etiqueta}: ").bold = True
        ficha.add_run(f"{valor}\n")
    advertencia = AVISO_RESPUESTA
    if desfasada:
        advertencia += " Es anterior a las últimas correcciones de la transcripción."
    if respuesta.get("cortada"):
        advertencia += " La respuesta está incompleta."
    doc.add_paragraph().add_run(advertencia).italic = True
    for fila in lineas(respuesta["bloques"]):
        parrafo = (doc.add_heading(level=2) if fila["tipo"] == "titulo" else
                   doc.add_paragraph(style="List Bullet" if fila["tipo"] == "punto" else None))
        parrafo.paragraph_format.space_after = Pt(4)
        for texto, negrita in fila["trozos"]:
            parrafo.add_run(texto).bold = negrita or None
        for desde, hasta in fila["citas"]:
            for turno in agrupar(t.palabras[desde:hasta + 1]):
                if not turno.texto:
                    continue
                cita = doc.add_paragraph()
                cita.paragraph_format.left_indent = Pt(36)
                cita.paragraph_format.space_after = Pt(3)
                cabecera = cita.add_run(f"[{reloj(turno.inicio)}] {t.nombre(turno.hablante)}: «")
                cabecera.bold, cabecera.font.size = True, Pt(9.5)
                _escribir_palabras(cita, turno.palabras, 9.5)
                cita.add_run("»").font.size = Pt(9.5)
    return _guardar_docx(doc, ruta)
