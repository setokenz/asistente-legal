"""Festivos de cada municipio, tomados de festivos.io y guardados en copia local.

festivos.io publica, por código INE, los festivos nacionales, autonómicos y
locales con la referencia del boletín oficial (datos CC BY 4.0). Aquí se
descargan, se guardan en disco y se sirven desde esa copia. Si no hay datos de
un año, se dice: nunca se calcula un plazo sin calendario.
"""

from __future__ import annotations

import csv
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Protocol

URL = "https://festivos.io/v1/{anio}/municipio/{ine}.json"
ATRIBUCION = "Festivos: festivos.io (CC BY 4.0), a partir de los boletines oficiales que cita cada fecha."
DIAS_VALIDEZ_COPIA = 7  # la copia local se refresca pasado este tiempo, por si hay correcciones


class DatosNoDisponibles(RuntimeError):
    """No hay calendario de festivos para ese municipio y año."""


@dataclass(frozen=True)
class Festivo:
    fecha: date
    nombre: str
    nivel: str  # nacional, autonómico o local
    referencia: str
    url: str


@dataclass
class CalendarioAnual:
    ine: str
    anio: int
    festivos: dict[date, Festivo]
    local_pendiente: bool
    actualizado: str
    avisos: list[str] = field(default_factory=list)

    @property
    def locales(self) -> list[Festivo]:
        return [f for f in self.festivos.values() if f.nivel == "local"]


class Fuente(Protocol):
    def anual(self, ine: str, anio: int) -> CalendarioAnual: ...


_NIVELES = {"national": "nacional", "regional": "autonómico", "local": "local"}


@lru_cache(maxsize=1)
def _propias() -> dict[tuple[str, int], list[Festivo]]:
    """Fiestas locales cargadas por nosotros desde el boletín oficial (datos/fiestas_locales.csv)."""
    out: dict[tuple[str, int], list[Festivo]] = {}
    with resources.files("plazos").joinpath("datos/fiestas_locales.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = date.fromisoformat(r["fecha"])
            out.setdefault((r["ine"], d.year), []).append(Festivo(d, r["nombre"], "local", r["referencia"], r["url"]))
    return out


def fiestas_locales_propias(ine: str, anio: int) -> list[Festivo]:
    return _propias().get((ine, anio), [])


def interpretar(datos: dict, ine: str, anio: int, propias: list[Festivo] | None = None) -> CalendarioAnual:
    """Convierte la respuesta de festivos.io en un calendario.

    Si hay fiestas locales propias de ese municipio y año, sustituyen a las de festivos.io:
    las hemos leído nosotros del boletín oficial.
    """
    festivos: dict[date, Festivo] = {}
    for h in datos.get("holidays", []):
        d = date.fromisoformat(h["date"])
        nombre = h.get("name") or {}
        nombre = nombre.get("es") or next(iter(nombre.values()), "Festivo") if isinstance(nombre, dict) else str(nombre)
        fuente = h.get("source") or {}
        nivel = _NIVELES.get(h.get("level", ""), h.get("level", ""))
        # Si un día consta dos veces, manda el nivel más alto (nacional sobre local).
        if d not in festivos or nivel == "nacional":
            festivos[d] = Festivo(d, nombre, nivel, fuente.get("ref", ""), fuente.get("url", ""))
    pendiente = datos.get("local_status") == "pending"
    discrepancia = None
    if propias:
        ajenas = {d for d, f in festivos.items() if f.nivel == "local"}
        if ajenas and ajenas != {f.fecha for f in propias}:
            discrepancia = ("Las fiestas locales de festivos.io no coinciden con las del boletín oficial que "
                            f"tengo cargado ({propias[0].referencia}); uso las del boletín.")
        festivos = {d: f for d, f in festivos.items() if f.nivel != "local"}
        for f in propias:
            festivos.setdefault(f.fecha, f)
        pendiente = False
    cal = CalendarioAnual(ine, anio, festivos, pendiente, datos.get("last_updated", ""))
    if discrepancia:
        cal.avisos.append(discrepancia)
    n_locales = len(propias) if propias else len(cal.locales)
    if cal.local_pendiente or n_locales == 0:
        cal.avisos.append(f"Faltan las fiestas locales de {anio} de este municipio (aún no publicadas o no "
                          "incorporadas): el resultado puede variar. Compruébalas en el boletín oficial.")
    elif n_locales != 2:
        consta = "Consta una fiesta local" if n_locales == 1 else f"Constan {n_locales} fiestas locales"
        cal.avisos.append(f"{consta} en {anio} para este municipio en lugar de las dos habituales; "
                          "revísalas en el boletín oficial.")
    return cal


class FestivosIO:
    """Descarga de festivos.io con copia en disco."""

    def __init__(self, carpeta: str | os.PathLike | None = None, sin_red: bool = False):
        carpeta = carpeta or os.environ.get("PLAZOS_DATOS") or Path.home() / ".plazos" / "festivos"
        self.carpeta = Path(carpeta)
        self.sin_red = sin_red or os.environ.get("PLAZOS_SIN_RED") == "1"
        self._memoria: dict[tuple[str, int], CalendarioAnual] = {}

    def _ruta(self, ine: str, anio: int) -> Path:
        return self.carpeta / str(anio) / f"{ine}.json"

    def _descargar(self, ine: str, anio: int) -> dict:
        peticion = urllib.request.Request(URL.format(anio=anio, ine=ine), headers={"User-Agent": "plazos-mcp"})
        with urllib.request.urlopen(peticion, timeout=20) as r:
            return json.load(r)

    def anual(self, ine: str, anio: int) -> CalendarioAnual:
        clave = (ine, anio)
        if clave in self._memoria:
            return self._memoria[clave]
        ruta = self._ruta(ine, anio)
        copia = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else None
        caducada = copia is None or time.time() - ruta.stat().st_mtime > DIAS_VALIDEZ_COPIA * 86400
        aviso = None
        if caducada and not self.sin_red:
            try:
                copia = self._descargar(ine, anio)
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_text(json.dumps(copia, ensure_ascii=False), encoding="utf-8")
            except urllib.error.HTTPError as e:
                if e.code == 404 and copia is None:
                    raise DatosNoDisponibles(
                        f"No hay calendario de festivos de {anio} para el municipio {ine}: festivos.io aún "
                        "no lo publica. No calculo plazos sin calendario.") from None
                aviso = f"No he podido actualizar los festivos de {anio} (error {e.code}); uso la copia guardada."
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                aviso = f"No he podido conectar con festivos.io ({e}); uso la copia guardada de {anio}."
        if copia is None:
            raise DatosNoDisponibles(
                f"No tengo los festivos de {anio} del municipio {ine} y no he podido descargarlos. "
                "No calculo plazos sin calendario.")
        cal = interpretar(copia, ine, anio, fiestas_locales_propias(ine, anio))
        if aviso:
            cal.avisos.append(aviso)
        self._memoria[clave] = cal
        return cal

    def estado(self) -> dict:
        anios: dict[str, int] = {}
        if self.carpeta.exists():
            for d in sorted(self.carpeta.iterdir()):
                if d.is_dir():
                    anios[d.name] = sum(1 for _ in d.glob("*.json"))
        return {"carpeta": str(self.carpeta), "municipios_guardados_por_anio": anios,
                "origen": "https://festivos.io", "licencia": "CC BY 4.0",
                "refresco": f"cada {DIAS_VALIDEZ_COPIA} días al consultarse"}
