"""Formato común a todos los motores: una lista de palabras con su hablante.

Cada motor devuelve palabras; aquí se agrupan en intervenciones (lo que dice
una persona hasta que toma la palabra otra) y se guardan o recuperan en JSON.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

# Por debajo de esta confianza la palabra se marca para revisarla con el audio.
UMBRAL_DUDOSA = 0.6
# Una intervención larga se parte en párrafos en las pausas de más de estos segundos.
PAUSA_PARRAFO = 1.5
LARGO_PARRAFO = 700
# Tras una pausa así (un receso, un documento que se examina) se abre párrafo nuevo con su hora.
PAUSA_CORTE = 10.0


@dataclass
class Palabra:
    texto: str
    inicio: float
    fin: float
    hablante: int | None = None  # 1, 2, 3… por orden de aparición
    confianza: float | None = None

    @property
    def dudosa(self) -> bool:
        return self.confianza is not None and self.confianza < UMBRAL_DUDOSA


@dataclass
class Intervencion:
    hablante: int | None
    palabras: list[Palabra]

    @property
    def inicio(self) -> float:
        return self.palabras[0].inicio

    @property
    def fin(self) -> float:
        return self.palabras[-1].fin

    @property
    def texto(self) -> str:
        return " ".join(p.texto for p in self.palabras)


@dataclass
class Transcripcion:
    origen: str
    motor: str
    modelo: str
    idioma: str
    duracion: float
    palabras: list[Palabra]
    nombres: dict[str, str] = field(default_factory=dict)

    def nombre(self, hablante: int | None) -> str:
        if hablante is None:
            return "Hablante sin identificar"
        return self.nombres.get(str(hablante)) or f"Hablante {hablante}"

    def intervenciones(self) -> list[Intervencion]:
        return agrupar(self.palabras)

    def hablantes(self) -> list[int]:
        return sorted({p.hablante for p in self.palabras if p.hablante is not None})

    def guardar(self, ruta: Path) -> None:
        datos = asdict(self)
        datos["formato"] = 1
        ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def cargar(cls, ruta: Path) -> "Transcripcion":
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        datos.pop("formato", None)
        datos["palabras"] = [Palabra(**p) for p in datos["palabras"]]
        return cls(**datos)


def renumerar(palabras: list[Palabra], etiquetas: list) -> None:
    """Asigna 1, 2, 3… a los hablantes por orden de aparición.

    `etiquetas` trae, para cada palabra, la etiqueta que le puso el motor
    (un número, «SPEAKER_00»…) o None si no supo a quién atribuirla.
    """
    orden: dict = {}
    for palabra, etiqueta in zip(palabras, etiquetas):
        if etiqueta is None:
            palabra.hablante = None
            continue
        palabra.hablante = orden.setdefault(etiqueta, len(orden) + 1)


def agrupar(palabras: list[Palabra]) -> list[Intervencion]:
    """Corta el texto cada vez que cambia el hablante, y en las pausas si ya es largo."""
    grupos: list[Intervencion] = []
    for palabra in palabras:
        actual = grupos[-1] if grupos else None
        if actual is None or actual.hablante != palabra.hablante:
            grupos.append(Intervencion(palabra.hablante, [palabra]))
            continue
        pausa = palabra.inicio - actual.fin
        termina_frase = actual.palabras[-1].texto.endswith((".", "?", "!"))
        parrafo_largo = pausa > PAUSA_PARRAFO and termina_frase and len(actual.texto) > LARGO_PARRAFO
        if pausa > PAUSA_CORTE or parrafo_largo:
            grupos.append(Intervencion(palabra.hablante, [palabra]))
        else:
            actual.palabras.append(palabra)
    return grupos


def reloj(segundos: float) -> str:
    total = int(segundos)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def segundos(texto: str) -> float:
    """Convierte «1:02:03», «02:03» o «123» (admite decimales: «02:03,5») en segundos."""
    partes = texto.strip().replace(",", ".").split(":")
    if not 1 <= len(partes) <= 3:
        raise ValueError(f"«{texto}» no es una hora válida. Usa hh:mm:ss o mm:ss.")
    try:
        valores = [float(p) for p in partes]
    except ValueError:
        raise ValueError(f"«{texto}» no es una hora válida. Usa hh:mm:ss o mm:ss.") from None
    total = 0.0
    for valor in valores:
        total = total * 60 + valor
    return total


def corregir_tramo(palabras: list[Palabra], inicio: float, fin: float, hablante: int) -> dict:
    """Atribuye a `hablante` las palabras cuyo centro cae entre inicio y fin.

    Devuelve cuántas palabras se han quitado a cada hablante anterior, para poder
    avisar si el tramo abarcaba sin querer la intervención de otra persona.
    """
    if fin <= inicio:
        raise ValueError(f"El tramo {reloj(inicio)}-{reloj(fin)} termina antes de empezar.")
    quitadas: dict = {}
    for palabra in palabras:
        centro = (palabra.inicio + palabra.fin) / 2
        if inicio <= centro <= fin and palabra.hablante != hablante:
            quitadas[palabra.hablante] = quitadas.get(palabra.hablante, 0) + 1
            palabra.hablante = hablante
    return quitadas


def unir_hablantes(palabras: list[Palabra], origen: int, destino: int) -> int:
    """El sistema separó a una persona en dos: todo lo de `origen` pasa a `destino`."""
    cambiadas = 0
    for palabra in palabras:
        if palabra.hablante == origen:
            palabra.hablante = destino
            cambiadas += 1
    return cambiadas
