"""Convierte la resolución anual del DOGV con las fiestas locales en filas de fiestas_locales.csv.

Uso, cada año, cuando el DOGV publica la resolución (finales de noviembre o diciembre):

    pdftotext -layout 2026_38161_es.pdf resolucion.txt
    python herramientas/importar_fiestas_cv.py resolucion.txt 2027 \
        "DOGV n.º 10508, de 04/12/2026 (Resolución de 25/11/2026)" \
        https://dogv.gva.es/datos/2026/12/04/pdf/2026_38161_es.pdf

Escribe las filas por la salida estándar y, por la de errores, las entradas que no ha sabido
leer con seguridad (se dejan fuera: mejor un hueco avisado que una fecha dudosa).
"""

import csv
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from plazos import lugares  # noqa: E402

MESES = {m: i + 1 for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split())}
MESES["setiembre"] = 9
PROVINCIAS = {"Alicante": "03", "Castellón": "12", "Valencia": "46"}
# Nombres que el DOGV escribe de forma distinta al INE.
ALIAS = {("03", "callosa d ensarria"): "03048", ("12", "pobla de tornesa"): "12094"}
_FECHA = re.compile(r"(\d{1,2})(?:\s*(?:,|y|i)\s*(\d{1,2}))?\s*(?:de\s+)?(%s)\b" % "|".join(MESES), re.I)
_ENTIDAD_MENOR = re.compile(r"\.\s+[A-ZÀ-ÜÑÇ·'’\- ,]+,\s*eatim\b.*$", re.I)


def entradas(lineas):
    provincia, actual = None, None
    for linea in lineas:
        s = linea.strip()
        if not s or re.match(r"^Núm\. \d+ /", s) or s.startswith(("CVE", "http")):
            continue
        m = re.match(r"^Provincia de (\w+)", s)
        if m:
            provincia, actual = PROVINCIAS[m[1]], None
            continue
        if not provincia:
            continue
        m = re.match(r"^([A-ZÀ-ÜÑÇ·'’\-\., /()]+?):\s*(.*)$", s)
        if m and len(m[1]) > 2:
            actual = [provincia, m[1].strip(), m[2]]
            yield actual
        elif actual:
            actual[2] += " " + s


def fechas(texto, anio):
    out = {}
    for m in _FECHA.finditer(texto):
        resto = re.split(r"[;.]", texto[m.end():], maxsplit=1)[0].strip(" ,:")
        resto = re.sub(r"^(y|i)\s+\d.*$", "", resto).strip()
        for dia in filter(None, (m[1], m[2])):
            out.setdefault(date(anio, MESES[m[3].lower()], int(dia)), resto[:1].upper() + resto[1:] or "Fiesta local")
    return out


def ine_de(provincia, nombre, indice):
    claves = set()
    for parte in re.sub(r"\(.*?\)", "", nombre).split("/"):
        parte = parte.strip()
        m = re.match(r"^(.*),\s*(EL|LA|LOS|LAS|ELS|LES|L'?|L’)$", parte)
        if m:
            parte = m[2].rstrip("'’") + " " + m[1]
        claves |= lugares._claves(parte)
    candidatos = {i for k in claves for i in indice.get((provincia, k), [])}
    candidatos |= {ALIAS[(provincia, k)] for k in claves if (provincia, k) in ALIAS}
    return candidatos.pop() if len(candidatos) == 1 else None


def main():
    ruta, anio, referencia, url = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    por_ine, _ = lugares._datos()
    indice = {}
    for m in por_ine.values():
        for k in lugares._claves(m.nombre):
            indice.setdefault((m.ine[:2], k), []).append(m.ine)
    salida, vistos, dudosas = csv.writer(sys.stdout, lineterminator="\n"), set(), 0
    todas = list(entradas(Path(ruta).read_text(encoding="utf-8").split("\n")))
    for provincia, nombre, texto in todas:
        ine = ine_de(provincia, nombre, indice)
        f = fechas(_ENTIDAD_MENOR.sub(".", texto), anio)
        if ine is None or len(f) != 2 or ine in vistos:
            dudosas += 1
            print(f"SIN CARGAR: {nombre} ({provincia}): {texto[:120]}", file=sys.stderr)
            continue
        vistos.add(ine)
        for d, descripcion in sorted(f.items()):
            salida.writerow((ine, d.isoformat(), descripcion or "Fiesta local", referencia, url))
    print(f"{len(todas)} entradas, {len(vistos)} municipios cargados, {dudosas} sin cargar", file=sys.stderr)


if __name__ == "__main__":
    main()
