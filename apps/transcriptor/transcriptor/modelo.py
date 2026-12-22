"""Formato común a todos los motores: una lista de palabras con su hablante.

Cada motor devuelve palabras; aquí se agrupan en intervenciones (lo que dice
una persona hasta que toma la palabra otra) y se guardan o recuperan en JSON.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import date
from pathlib import Path

# Por debajo de esta confianza la palabra se marca para revisarla con el audio.
UMBRAL_DUDOSA = 0.6
# Una intervención larga se parte en párrafos en las pausas de más de estos segundos.
PAUSA_PARRAFO = 1.5
LARGO_PARRAFO = 700
# Tras una pausa así (un receso, un documento que se examina) se abre párrafo nuevo con su hora.
PAUSA_CORTE = 10.0


def escribir_atomico(ruta: Path, texto: str) -> None:
    """Guarda sin dejar nunca el archivo a medias: escribe aparte y lo cambia de una vez.

    Si se va la luz o se cierra el programa, queda la versión anterior completa.
    """
    temporal = ruta.with_name(ruta.name + ".tmp")
    with temporal.open("w", encoding="utf-8") as archivo:
        archivo.write(texto)
        archivo.flush()
        os.fsync(archivo.fileno())
    for intento in range(6):
        try:
            os.replace(temporal, ruta)
            return
        except PermissionError:  # en Windows, un antivirus o la copia en la nube puede tenerlo cogido
            if intento == 5:
                raise
            time.sleep(0.1 * (intento + 1))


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
    fecha: str = ""  # día en que se transcribió (AAAA-MM-DD); vacío si no se sabe
    ultimo_hablante: int = 0  # número más alto usado alguna vez

    def nuevo_hablante(self) -> int:
        """Número para una persona nueva. No se reutiliza ninguno: heredaría el nombre de otra."""
        usados = [self.ultimo_hablante, *self.hablantes(), *(int(n) for n in self.nombres)]
        self.ultimo_hablante = max(usados) + 1
        return self.ultimo_hablante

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
        escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False, indent=1))

    @classmethod
    def cargar(cls, ruta: Path) -> "Transcripcion":
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        conocidos = {f.name for f in fields(cls)}
        datos = {k: v for k, v in datos.items() if k in conocidos}
        datos["palabras"] = [Palabra(**p) for p in datos["palabras"]]
        if not datos.get("fecha"):
            # Las transcripciones de la versión 0.1 no la guardaban: el sonido se extrajo ese día.
            audio = ruta.with_name("audio.flac")
            if audio.exists():
                datos["fecha"] = date.fromtimestamp(audio.stat().st_mtime).isoformat()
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
# Dos errores típicos de la separación de hablantes en interrogatorios, medidos sobre una
# vista real de una hora con sus primeros cinco minutos corregidos a mano:
#
# 1. El cambio de turno cae a mitad de frase: «hable más alto, porque la | acústica es
#    horrorosa». La señal fiable es la minúscula: la puntuación del motor no depende del
#    hablante y sigue la frase en minúscula, mientras que en una interrupción real la
#    nueva frase empieza en mayúscula («La otra letrada | Soy su compañera»). Los tiempos
#    no ayudan: en ambos casos la pausa suele ser nula. Movido así: 22 palabras
#    arregladas y ninguna estropeada. Mover el corte sin mirar la minúscula (como hace
#    whisper-diarization) arreglaba tantas como estropeaba. Son los mismos cinco minutos
#    con los que se diseñó la regla: falta medirla en otra parte de la vista.
# 2. Las respuestas breves («Sí.», «No.») quedan dentro del párrafo de quien pregunta:
#    «¿Es usted alcaldesa? Sí. ¿Y en 2019…?». Se devuelven a quien responde.

MAX_FRAGMENTO = 8      # palabras que se pueden mover de un lado a otro de un corte
MAX_INTERCALADO = 12   # palabras de un tramo ajeno metido en la frase de otro


def _minuscula(texto: str) -> bool:
    return texto[:1].isalpha() and texto[:1].islower()


def ajustar_cortes(palabras: list[Palabra]) -> int:
    """Lleva al final o al principio de la frase los cambios de turno que la parten.

    Solo actúa cuando la frase sigue en minúscula tras el corte. Devuelve cuántas
    palabras cambian de hablante.
    """
    antes = [p.hablante for p in palabras]
    h = antes[:]

    def corte_falso(i: int) -> bool:
        return (0 < i < len(h) and h[i] != h[i - 1] and not cierra_frase(palabras[i - 1].texto)
                and _minuscula(palabras[i].texto))

    # Un tramo corto de otra persona metido en mitad de una frase, partido así por los dos lados.
    tramos, inicio = [], 0
    for i in range(1, len(h) + 1):
        if i == len(h) or h[i] != h[inicio]:
            tramos.append((inicio, i))
            inicio = i
    for k in range(1, len(tramos) - 1):
        (a0, _), (b0, b1), (c0, _) = tramos[k - 1], tramos[k], tramos[k + 1]
        if h[a0] == h[c0] and b1 - b0 <= MAX_INTERCALADO and corte_falso(b0) and corte_falso(b1):
            h[b0:b1] = [h[a0]] * (b1 - b0)

    # Un corte a mitad de frase: se mueve el trozo más corto al otro lado.
    i = 1
    while i < len(h):
        if not corte_falso(i):
            i += 1
            continue
        atras = i
        while (atras > 0 and h[atras - 1] == h[i - 1] and not cierra_frase(palabras[atras - 1].texto)
               and not abre_frase(palabras[atras].texto)):
            atras -= 1
        delante = i
        while delante < len(h) and h[delante] == h[i]:
            delante += 1
            if cierra_frase(palabras[delante - 1].texto) or (delante < len(h) and abre_frase(palabras[delante].texto)):
                break
        n_atras, n_delante = i - atras, delante - i
        if n_delante <= n_atras and n_delante <= MAX_FRAGMENTO:
            h[i:delante] = [h[i - 1]] * n_delante
            i = delante
            continue
        if n_atras < n_delante and n_atras <= MAX_FRAGMENTO:
            h[atras:i] = [h[i]] * n_atras
        i += 1

    for p, nuevo in zip(palabras, h):
        p.hablante = nuevo
    return sum(a != b for a, b in zip(antes, h))


def ajustar_turnos(palabras: list[Palabra]) -> int:
    """Aplica los dos ajustes y devuelve cuántas palabras cambian de hablante."""
    antes = [p.hablante for p in palabras]
    ajustar_cortes(palabras)
    separar_respuestas(palabras)
    return sum(a != p.hablante for a, p in zip(antes, palabras))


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
