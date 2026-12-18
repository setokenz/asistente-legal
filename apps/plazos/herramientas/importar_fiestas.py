"""Convierte la resolución anual de fiestas locales de un boletín oficial en filas de fiestas_locales.csv.

Uso, cada año, cuando el boletín publica la resolución:

    pdftotext -layout 2026_38161_es.pdf resolucion.txt
    python herramientas/importar_fiestas.py dogv resolucion.txt 2027 \
        "DOGV n.º 10508, de 04/12/2026 (Resolución de 25/11/2026)" \
        https://dogv.gva.es/datos/2026/12/04/pdf/2026_38161_es.pdf >> src/plazos/datos/fiestas_locales.csv

Formatos: dogv (Comunitat Valenciana), bocm (Madrid), bon (Navarra; admite la página HTML del
anuncio), dogc (Cataluña) y docm (Castilla-La Mancha). Escribe las filas por la salida estándar y, por la de errores, las entradas que no ha
sabido leer con seguridad (se dejan fuera: mejor un hueco avisado que una fecha dudosa).
"""

import csv
import html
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
ALIAS = {("03", "callosa d ensarria"): "03048", ("12", "pobla de tornesa"): "12094",
         ("28", "berzosa de lozoya"): "28020", ("28", "braojos de la sierra"): "28024",
         ("28", "buitrago de lozoya"): "28027"}
_FECHA = re.compile(r"(\d{1,2})(?:\s*(?:,|y|i)\s*(\d{1,2}))?\s*(?:de\s+)?(%s)\b" % "|".join(MESES), re.I)
_ENTIDAD_MENOR = re.compile(r"\.\s+[A-ZÀ-ÜÑÇ·'’\- ,]+,\s*eatim\b.*$", re.I)


def entradas_dogv(lineas):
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


def entradas_bocm(lineas):
    actual = None
    for linea in lineas:
        s = linea.strip()
        m = re.match(r"^—\s*(.+?):\s*(.*)$", s)
        if m:
            actual = ["28", m[1], m[2]]
            yield actual
        elif actual and s and not actual[2].rstrip().endswith(".") and not re.match(r"^(BOCM|B\.O\.C\.M|Pág\.)", s):
            actual[2] += " " + s


def entradas_bon(lineas):
    """Navarra: una línea con la localidad y la siguiente con su única fecha propia."""
    lineas = [l.strip() for l in lineas if l.strip()]
    inicio = next(i for i, l in enumerate(lineas) if l.startswith("FESTIVIDAD"))
    for nombre, fecha in zip(lineas[inicio + 1:], lineas[inicio + 2:]):
        if _FECHA.fullmatch(fecha) and not _FECHA.search(nombre):
            yield ["31", nombre, fecha]


# Provincias en las que tiene municipios cada comarca catalana (algunas se reparten entre dos).
COMARCAS = {
    "08": "ALT PENEDÈS, ANOIA, BAGES, BAIX LLOBREGAT, BARCELONÈS, BERGUEDÀ, GARRAF, LLUÇANÈS, MARESME, MOIANÈS, "
          "OSONA, SELVA, VALLÈS OCCIDENTAL, VALLÈS ORIENTAL",
    "17": "ALT EMPORDÀ, BAIX EMPORDÀ, CERDANYA, GARROTXA, GIRONÈS, OSONA, PLA DE L'ESTANY, RIPOLLÈS, SELVA",
    "25": "ALT URGELL, ALTA RIBAGORÇA, ARÁN, BERGUEDÀ, CERDANYA, GARRIGUES, NOGUERA, PALLARS JUSSÀ, "
          "PALLARS SOBIRÀ, PLA D'URGELL, SEGARRA, SEGRIÀ, SOLSONÈS, URGELL",
    "43": "ALT CAMP, BAIX CAMP, BAIX EBRE, BAIX PENEDÈS, CONCA DE BARBERÀ, MONTSIÀ, PRIORAT, RIBERA D'EBRE, "
          "TARRAGONÈS, TERRA ALTA",
}
PROVINCIAS_DE_COMARCA = {}
for _provincia, _comarcas in COMARCAS.items():
    for _c in _comarcas.split(", "):
        PROVINCIAS_DE_COMARCA.setdefault(_c, []).append(_provincia)


def entradas_dogc(lineas):
    """Cataluña: comarca en mayúsculas y, debajo, «Municipio, 17 de mayo y 24 de septiembre.»."""
    provincias = None
    for linea in lineas:
        s = linea.strip().replace("’", "'")
        if s in PROVINCIAS_DE_COMARCA:
            provincias = tuple(PROVINCIAS_DE_COMARCA[s])
        elif provincias:
            m = re.match(r"^(.+?),\s+(\d{1,2}\s.*|[Pp]ropuesta no .*|[Nn]o .*)$", s)
            if m:
                yield [provincias, m[1], m[2]]


PROVINCIAS_CLM = {"albacete": "02", "ciudad real": "13", "cuenca": "16", "guadalajara": "19", "toledo": "45"}


def entradas_docm(lineas):
    """Castilla-La Mancha: una tabla por provincia con el municipio y, a su derecha, las dos fechas."""
    provincia = None
    for linea in lineas:
        m = re.match(r"^\s*Relación de Fiestas Locales de (.+?)\s*$", linea)
        if m:
            provincia = PROVINCIAS_CLM[m[1].lower()]
            continue
        m = re.match(r"^\s*(\S.*?)\s{2,}(\d{1,2}\s.*|[Nn]o .*)$", linea)
        if provincia and m:
            yield [provincia, m[1], m[2]]


FORMATOS = {"dogv": (entradas_dogv, 2, ()), "bocm": (entradas_bocm, 2, ()), "dogc": (entradas_dogc, 2, ()), "docm": (entradas_docm, 2, ()),
            # En Navarra la segunda fiesta local es común: 3 de diciembre, Día de Navarra.
            "bon": (entradas_bon, 1, ((12, 3, "San Francisco Javier, Día de Navarra"),))}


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
    # «Cierva (La)» es «La Cierva».
    nombre = re.sub(r"^(.*?)\s*\((el|la|los|las|els|les)\)\s*$", r"\2 \1", nombre, flags=re.I)
    for parte in re.sub(r"\(.*?\)", "", nombre).split("/"):
        parte = parte.strip()
        m = re.match(r"^(.*),\s*(EL|LA|LOS|LAS|ELS|LES|ES|SA|SES|L'?|L’)$", parte, re.I)
        if m:
            parte = m[2].rstrip("'’") + " " + m[1]
        claves |= lugares._claves(parte)
    provincias = (provincia,) if isinstance(provincia, str) else provincia
    candidatos = {i for p in provincias for k in claves for i in indice.get((p, k), [])}
    candidatos |= {ALIAS[(p, k)] for p in provincias for k in claves if (p, k) in ALIAS}
    return candidatos.pop() if len(candidatos) == 1 else None


def main():
    formato, ruta, anio, referencia, url = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
    extraer, n_fechas, comunes = FORMATOS[formato]
    texto = Path(ruta).read_text(encoding="utf-8")
    if ruta.endswith((".html", ".htm")):
        texto = html.unescape(re.sub(r"<[^>]+>", "\n", re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", texto)))
    por_ine, _ = lugares._datos()
    indice = {}
    for m in por_ine.values():
        for k in lugares._claves(m.nombre):
            indice.setdefault((m.ine[:2], k), []).append(m.ine)
    filas, repetidos, dudosas, sin_comunicar = {}, set(), 0, []
    todas = list(extraer(texto.split("\n")))
    for provincia, nombre, detalle in todas:
        if re.match(r"(propuesta )?no ", detalle.lower()):
            sin_comunicar.append(nombre)
            continue
        ine = ine_de(provincia, nombre, indice)
        f = fechas(_ENTIDAD_MENOR.sub(".", detalle), anio)
        if ine is None or len(f) != n_fechas:
            dudosas += 1
            if formato in ("dogv", "bocm", "docm"):  # en los demás la lista incluye cientos de núcleos que no son municipios
                print(f"SIN CARGAR: {nombre} ({provincia}): {detalle[:120]}", file=sys.stderr)
            continue
        if ine in filas or ine in repetidos:
            # Dos entradas para el mismo municipio (un núcleo con su mismo nombre): no se carga ninguna.
            repetidos.add(ine)
            filas.pop(ine, None)
            print(f"REPETIDO, SIN CARGAR: {nombre} ({ine})", file=sys.stderr)
            continue
        for mes, dia, descripcion in comunes:
            f.setdefault(date(anio, mes, dia), descripcion)
        filas[ine] = f
    salida = csv.writer(sys.stdout, lineterminator="\n")
    for ine, f in filas.items():
        for d, descripcion in sorted(f.items()):
            salida.writerow((ine, d.isoformat(), descripcion or "Fiesta local", referencia, url))
    vistos = filas
    print(f"{len(todas)} entradas, {len(vistos)} municipios cargados, {dudosas} sin cargar, "
          f"{len(sin_comunicar)} sin comunicar por su ayuntamiento: {', '.join(sin_comunicar)}", file=sys.stderr)


if __name__ == "__main__":
    main()
