"""Municipios y partidos judiciales.

Fuente: Nomenclátor de Partidos Judiciales del Ministerio de Justicia
(30/12/2025), cruzado con su fichero de órganos judiciales para saber cuál es
la sede de cada partido. Los nombres son los del INE.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

FUENTE = ("Nomenclátor de Partidos Judiciales, Ministerio de Justicia (30/12/2025): "
          "https://www.mjusticia.gob.es/es/servicio-justicia/organizacion-justicia/servicio-jueces/zona-descargas")

# Partidos cuya sede no quedó identificada de forma inequívoca al cruzar los ficheros.
SEDES_A_VERIFICAR = {"35023": "En este partido figuran órganos judiciales en Santa María de Guía y en Gáldar; "
                              "confirma cuál es la sede de tu órgano."}


class LugarNoEncontrado(ValueError):
    pass


@dataclass(frozen=True)
class Municipio:
    ine: str
    nombre: str
    provincia: str
    ccaa: str
    partido: str
    ine_sede: str


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_ARTICULOS = ("el", "la", "los", "las", "l", "a", "o", "os", "as", "es", "ses", "sa", "els", "les")


def _claves(nombre: str) -> set[str]:
    """Formas de buscar un nombre: cada variante bilingüe y con el artículo delante o detrás."""
    out = set()
    for parte in nombre.split("/"):
        n = _norm(parte)
        if not n:
            continue
        out.add(n)
        palabras = n.split()
        if len(palabras) > 1 and palabras[-1] in _ARTICULOS:
            out.add(" ".join([palabras[-1]] + palabras[:-1]))
        if len(palabras) > 1 and palabras[0] in _ARTICULOS:
            out.add(" ".join(palabras[1:]))
    return out


@lru_cache(maxsize=1)
def _datos() -> tuple[dict[str, Municipio], dict[str, list[str]]]:
    por_ine: dict[str, Municipio] = {}
    por_nombre: dict[str, list[str]] = {}
    with resources.files("plazos").joinpath("datos/partidos_judiciales.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            m = Municipio(r["ine"], r["municipio"], r["provincia"], r["ccaa"], r["partido"], r["ine_sede"])
            por_ine[m.ine] = m
            for k in _claves(m.nombre):
                por_nombre.setdefault(k, []).append(m.ine)
    return por_ine, por_nombre


def municipio(ine: str) -> Municipio:
    por_ine, _ = _datos()
    try:
        return por_ine[ine]
    except KeyError:
        raise LugarNoEncontrado(f"No existe ningún municipio con el código INE {ine}.") from None


def buscar(texto: str, limite: int = 15) -> list[Municipio]:
    """Municipios cuyo nombre coincide con el texto; primero las coincidencias exactas."""
    por_ine, por_nombre = _datos()
    texto = texto.strip()
    if re.fullmatch(r"\d{5}", texto):
        return [por_ine[texto]] if texto in por_ine else []
    q = _norm(texto)
    if not q:
        return []
    exactos = list(dict.fromkeys(por_nombre.get(q, [])))
    if exactos:
        return [por_ine[i] for i in exactos]
    parciales = list(dict.fromkeys(i for k, ines in por_nombre.items() if q in k for i in ines))
    parciales.sort(key=lambda i: (len(por_ine[i].nombre), por_ine[i].nombre))
    return [por_ine[i] for i in parciales[:limite]]


def resolver(texto: str) -> Municipio:
    """Un único municipio a partir de su nombre o código INE; si hay duda, error con las opciones."""
    encontrados = buscar(texto)
    if not encontrados:
        raise LugarNoEncontrado(f"No encuentro ningún municipio que se llame «{texto}». "
                                "Prueba con el código INE de cinco cifras.")
    if len(encontrados) > 1:
        opciones = "; ".join(f"{m.nombre} ({m.provincia}, INE {m.ine})" for m in encontrados[:10])
        raise LugarNoEncontrado(f"«{texto}» puede ser más de un municipio: {opciones}. "
                                "Indica el código INE del que buscas.")
    return encontrados[0]


def sede_de(m: Municipio) -> Municipio:
    return municipio(m.ine_sede)


def describir(m: Municipio) -> dict[str, str]:
    sede = sede_de(m)
    return {"municipio": m.nombre, "ine": m.ine, "provincia": m.provincia, "ccaa": m.ccaa,
            "partido_judicial": f"n.º {m.partido} de {m.provincia}", "sede_del_partido": sede.nombre,
            "ine_sede": sede.ine}
