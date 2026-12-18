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


# --- Ajuste automático de turnos ---------------------------------------------------------
#
# En los interrogatorios, las respuestas breves («Sí.», «No.») quedan a menudo dentro del
# párrafo de quien pregunta: «¿Es usted alcaldesa? Sí. ¿Y en 2019…?». Aquí se devuelven a
# quien responde. Medido sobre una vista real corregida a mano, es la única regla que
# acierta de forma fiable. Mover cambios de turno que caen a mitad de frase se probó y se
# descartó: por el texto no se distingue un corte mal puesto de una interrupción real.

RESPUESTAS_BREVES = {
    "sí", "si", "no", "vale", "correcto", "exacto", "exactamente", "claro", "efectivamente",
    "nunca", "tampoco", "cierto", "afirmativo", "negativo", "desconozco",
}


def cierra_frase(texto: str) -> bool:
    return texto.rstrip("»\"')").endswith((".", "?", "!", "…"))


def abre_frase(texto: str) -> bool:
    return texto.startswith(("¿", "¡"))


def _limpia(texto: str) -> str:
    return texto.strip("¿¡?!.,;:«»\"'()…").lower()


def separar_respuestas(palabras: list[Palabra]) -> int:
    """Devuelve a quien responde los «Sí.» y «No.» que siguen a una pregunta en el mismo párrafo.

    Quien responde es el siguiente hablante distinto o, si no lo hay, el anterior.
    Devuelve cuántas palabras cambian de hablante.
    """
    tramos, inicio = [], 0
    for i in range(1, len(palabras) + 1):
        if i == len(palabras) or palabras[i].hablante != palabras[inicio].hablante:
            tramos.append((inicio, i))
            inicio = i
    cambiadas = 0
    for k, (t0, t1) in enumerate(tramos):
        hablante = palabras[t0].hablante
        otro = palabras[tramos[k + 1][0]].hablante if k + 1 < len(tramos) else None
        if otro is None and k > 0:
            otro = palabras[tramos[k - 1][0]].hablante
        if hablante is None or otro is None:
            continue
        i = t0 + 1
        while i < t1:
            if not palabras[i - 1].texto.endswith("?") or abre_frase(palabras[i].texto):
                i += 1
                continue
            fin = i
            while fin < t1 and fin - i < 3:
                fin += 1
                if cierra_frase(palabras[fin - 1].texto) or (fin < t1 and abre_frase(palabras[fin].texto)):
                    break
            frase = palabras[i:fin]
            completa = cierra_frase(frase[-1].texto) or fin == t1 or abre_frase(palabras[fin].texto)
            if (completa and not frase[-1].texto.endswith("?")
                    and all(_limpia(p.texto) in RESPUESTAS_BREVES for p in frase)):
                for p in frase:
                    p.hablante = otro
                cambiadas += len(frase)
            i = fin
    return cambiadas
