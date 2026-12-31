"""Revisión con IA: Claude lee la transcripción como lo haría un abogado y propone correcciones.

En un juicio oral quien preside va ordenando los turnos de viva voz (da la palabra al
fiscal, a las defensas, llama al acusado o a un testigo…). Un modelo de lenguaje puede usar
esas fórmulas, junto con la estructura pregunta-respuesta, para decir quién es cada voz y
detectar los fragmentos mal atribuidos por la separación automática de hablantes.

Solo se envía el texto (nunca el audio). El resultado son propuestas: nada se aplica
sin que la persona que revisa las acepte.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Callable

from .modelo import Palabra, Transcripcion, abre_frase, cierra_frase, reloj, texto_de

MODELO = "claude-opus-5-5"
NOMBRE_CLAVE_IA = "ANTHROPIC_API_KEY"
MAX_NUEVOS = 10  # hablantes nuevos que puede proponer (personas que el sistema no separó)

SISTEMA = """Eres un asistente para abogados españoles. Revisas la transcripción automática de una vista o juicio oral grabado en vídeo.

La transcripción viene dividida en fragmentos numerados. Cada fragmento lleva el número de hablante que le asignó un sistema automático de separación de voces. Ese sistema se equivoca a menudo:
- confunde voces parecidas (por ejemplo, la magistrada y una acusada, o el fiscal y una letrada);
- deja las respuestas breves del interrogado («Sí.», «No.», «Estoy segura.») dentro del turno de quien pregunta, y las repreguntas breves («¿Sí?», «¿No?») dentro del turno de quien responde;
- atribuye a quien está declarando las intervenciones de quien preside (llamadas al orden, «hable más alto»).

Tu tarea es decir quién dice realmente cada fragmento, razonando como un abogado que conoce el desarrollo de un juicio:
- Quien preside abre la sesión, da la palabra («tiene la palabra el ministerio fiscal»), pregunta por cuestiones previas, informa de sus derechos al acusado, llama a testigos y peritos y resuelve protestas. Esas fórmulas identifican tanto a quien preside como a la persona a la que se da la palabra.
- Fiscal, acusaciones y defensas preguntan; quien declara responde en primera persona. «Con la venia» lo dicen los letrados y el fiscal.
- El trato y el contenido («señor letrado», «señoría», «usted es alcaldesa») indican quién habla y a quién.

Reglas:
1. Propón un cambio solo cuando el texto lo indique con claridad. Si dudas, no lo propongas.
2. No inventes nombres. Pon a cada hablante su papel en la vista («Magistrada», «Fiscal», «Letrado de la defensa», «Acusada», «Testigo», «Perito»…) y añade su nombre solo si se dice en la sala (por ejemplo, «Testigo D. Juan Pérez»).
3. Si una persona no tiene número propio porque el sistema la mezcló con otra, asígnale un número nuevo, mayor que los existentes, y dale nombre en «hablantes».
4. En «hablantes» incluye todos los números que aparezcan tras tu revisión.
5. Cada «motivo» en una frase breve en español, citando la pista que lo justifica.
"""

ESQUEMA = {
    "type": "object",
    "properties": {
        "hablantes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "hablante": {"type": "integer"},
                    "nombre": {"type": "string"},
                    "motivo": {"type": "string"},
                },
                "required": ["hablante", "nombre", "motivo"],
                "additionalProperties": False,
            },
        },
        "cambios": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "fragmento": {"type": "integer"},
                    "hablante": {"type": "integer"},
                    "motivo": {"type": "string"},
                },
                "required": ["fragmento", "hablante", "motivo"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["hablantes", "cambios"],
    "additionalProperties": False,
}


class ErrorRevision(Exception):
    pass


def fragmentos(palabras: list[Palabra]) -> list[dict]:
    """Divide la transcripción en frases, cortando también donde cambia el hablante."""
    trozos: list[dict] = []
    posiciones = [i for i, p in enumerate(palabras) if p.texto]  # sin las quitadas al corregir
    palabras = [palabras[i] for i in posiciones]
    inicio = 0
    for i in range(1, len(palabras) + 1):
        corte = (
            i == len(palabras)
            or palabras[i].hablante != palabras[i - 1].hablante
            or cierra_frase(palabras[i - 1].texto)
            or abre_frase(palabras[i].texto)
        )
        if corte:
            trozos.append({
                "id": len(trozos) + 1,
                "desde": posiciones[inicio],
                "hasta": posiciones[i - 1],
                "hablante": palabras[inicio].hablante,
                "inicio": palabras[inicio].inicio,
                "texto": texto_de(palabras[inicio:i]),
            })
            inicio = i
    return trozos


def mensaje(t: Transcripcion, trozos: list[dict]) -> str:
    nombres = ", ".join(f"{h} = {t.nombre(h)}" for h in t.hablantes())
    lineas = [
        f"Grabación: {t.origen}. Duración: {reloj(t.duracion)}.",
        f"Hablantes según el sistema automático: {nombres}.",
        "",
        "Fragmentos (número, minuto, hablante asignado y texto):",
    ]
    for f in trozos:
        lineas.append(f"[{f['id']}] {reloj(f['inicio'])} H{f['hablante']}: {f['texto']}")
    return "\n".join(lineas)


def cliente_claude(clave: str):
    try:
        import anthropic
    except ImportError as error:
        raise ErrorRevision('Falta un componente. Ejecuta: py -m pip install anthropic') from error
    return anthropic.Anthropic(api_key=clave)


@contextmanager
def errores_claude():
    """Explica en español los fallos al hablar con Anthropic."""
    import anthropic

    try:
        yield
    except anthropic.AuthenticationError as error:
        raise ErrorRevision("La clave de Anthropic no es válida.") from error
    except anthropic.PermissionDeniedError as error:
        raise ErrorRevision("La clave de Anthropic no tiene permiso para usar este modelo.") from error
    except anthropic.RateLimitError as error:
        raise ErrorRevision("Anthropic está recibiendo demasiadas peticiones; prueba en unos minutos.") from error
    except anthropic.APIStatusError as error:
        if "credit balance" in str(error.message).lower():
            raise ErrorRevision("Tu cuenta de Anthropic no tiene saldo. Añádelo en platform.claude.com, en «Billing».") from error
        raise ErrorRevision(f"Anthropic ha respondido con el error {error.status_code}: {error.message}") from error
    except anthropic.APIConnectionError as error:
        raise ErrorRevision("No se ha podido conectar con Anthropic. Comprueba la conexión a internet.") from error
    except anthropic.APIError as error:
        raise ErrorRevision(f"Anthropic ha interrumpido la respuesta: {error.message}") from error
    except Exception as error:
        if type(error).__module__.startswith("httpx"):  # se corta internet a mitad de respuesta
            raise ErrorRevision("Se ha cortado la conexión con Anthropic. Vuelve a intentarlo.") from error
        raise


def llamar_claude(sistema: str, texto: str, clave: str) -> str:
    """Pide la revisión a Claude y devuelve el JSON de respuesta como texto."""
    cliente = cliente_claude(clave)
    with errores_claude():
        # Si el modelo rechaza la petición, el servidor la reintenta con otro modelo (fallbacks).
        with cliente.beta.messages.stream(
            model=MODELO,
            max_tokens=64000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": ESQUEMA}},
            system=sistema,
            messages=[{"role": "user", "content": texto}],
        ) as flujo:
            respuesta = flujo.get_final_message()

    if respuesta.stop_reason == "refusal":
        raise ErrorRevision("El modelo ha declinado revisar esta transcripción.")
    if respuesta.stop_reason == "max_tokens":
        raise ErrorRevision("La transcripción es demasiado larga para revisarla de una vez.")
    texto_respuesta = next((b.text for b in respuesta.content if b.type == "text"), "")
    if not texto_respuesta:
        raise ErrorRevision("La respuesta de Claude ha llegado vacía.")
    return texto_respuesta


def revisar(t: Transcripcion, clave: str, llamar: Callable[[str, str, str], str] = llamar_claude) -> dict:
    """Devuelve las propuestas de la IA, ya comprobadas, listas para mostrarlas y aplicarlas."""
    trozos = fragmentos(t.palabras)
    if not trozos:
        raise ErrorRevision("La transcripción está vacía.")
    bruto = llamar(SISTEMA, mensaje(t, trozos), clave)
    try:
        datos = json.loads(bruto)
    except json.JSONDecodeError as error:
        raise ErrorRevision("La respuesta de Claude no se entiende.") from error
    return validar(datos, trozos, t)


def validar(datos: dict, trozos: list[dict], t: Transcripcion) -> dict:
    """Descarta lo que no tenga sentido: fragmentos inexistentes, cambios que no cambian nada…"""
    existentes = set(t.hablantes())
    maximo = max(existentes or {0}) + MAX_NUEVOS
    por_id = {f["id"]: f for f in trozos}
    cambios = []
    vistos = set()
    for c in datos.get("cambios", []):
        f = por_id.get(c.get("fragmento"))
        destino = c.get("hablante")
        if (f is None or not isinstance(destino, int) or not 1 <= destino <= maximo
                or destino == f["hablante"] or f["id"] in vistos):
            continue
        vistos.add(f["id"])
        cambios.append({
            "id": len(cambios) + 1, "fragmento": f["id"], "desde": f["desde"], "hasta": f["hasta"],
            "de": f["hablante"], "a": destino, "inicio": f["inicio"], "texto": f["texto"],
            "motivo": str(c.get("motivo", ""))[:300],
        })
    usados = existentes | {c["a"] for c in cambios}
    nombres = []
    for h in datos.get("hablantes", []):
        numero, nombre = h.get("hablante"), str(h.get("nombre", "")).strip()[:80]
        if numero in usados and nombre and nombre != t.nombres.get(str(numero)):
            nombres.append({"hablante": numero, "nombre": nombre, "motivo": str(h.get("motivo", ""))[:300]})
    return {"modelo": MODELO, "cambios": cambios, "nombres": nombres, "existentes": sorted(existentes),
            "movimientos": len(t.movimientos)}


def situar(t: Transcripcion, propuesta: dict | None) -> dict | None:
    """La propuesta con cada frase donde está y como dice ahora, por si se ha corregido el texto desde entonces."""
    if not propuesta:
        return propuesta
    cambios = []
    for c in propuesta.get("cambios", []):
        tramo = t.situar(c["desde"], c["hasta"], propuesta.get("movimientos", 0))
        texto = texto_de(t.palabras[tramo[0]:tramo[1] + 1]) if tramo else ""
        if texto:  # si quien revisa ha quitado la frase, no queda nada que proponer
            cambios.append({**c, "desde": tramo[0], "hasta": tramo[1], "texto": texto})
    return {**propuesta, "cambios": cambios, "movimientos": len(t.movimientos)}


def poner_nombres(t: Transcripcion, propuesta: dict) -> int:
    """Pone directamente los nombres que propone la IA a las voces que aún no tienen nombre.

    Marca cada propuesta de nombre con su estado: «aplicado» (puesto ahora), «nuevo» (para
    una persona que solo existirá si se aceptan sus frases) o «conflicto» (la voz ya tenía
    un nombre escrito por quien revisa: se respeta y la propuesta queda para que decida).
    """
    existentes = set(t.hablantes())
    puestos = 0
    for n in propuesta.get("nombres", []):
        clave = str(n["hablante"])
        if n["hablante"] not in existentes:
            n["estado"] = "nuevo"
        elif clave in t.nombres:
            n["estado"] = "conflicto"
        else:
            t.nombres[clave] = n["nombre"]
            n["estado"] = "aplicado"
            puestos += 1
    return puestos


def vigentes(t: Transcripcion, propuesta: dict | None) -> list[dict]:
    """Cambios que quedan por comprobar: los que quien revisa no ha tocado por su cuenta. La propuesta, ya situada.

    Si la revisión ya se aplicó sola, son las frases que siguen donde las puso la IA; si está
    pendiente, las que siguen donde estaban cuando hizo la propuesta.
    """
    if not propuesta:
        return []
    lado = "a" if propuesta.get("aplicada") else "de"
    return [c for c in propuesta.get("cambios", [])
            if all(p.hablante == c[lado] for p in t.palabras[c["desde"]:c["hasta"] + 1] if p.texto)]


def aplicar(t: Transcripcion, propuesta: dict, cambios: list[int], nombres: list[int]) -> dict:
    """Aplica las propuestas elegidas (ya situadas) y devuelve lo que se ha cambiado, con los números definitivos.

    Una frase que quien revisa ya ha cambiado desde la propuesta se deja como está: su
    corrección manda. Las personas nuevas reciben un número libre y el nombre propuesto en
    cuanto se acepta alguna de sus frases.
    """
    elegidos = set(cambios)
    existentes = set(propuesta["existentes"]) if "existentes" in propuesta else (
        {c["de"] for c in propuesta["cambios"]} | {c["a"] for c in propuesta["cambios"]}
        | set(t.hablantes())) - {n["hablante"] for n in propuesta["nombres"] if n.get("estado") == "nuevo"}
    numeros: dict[int, int] = {}  # número que propuso la IA para una persona nueva → el definitivo
    hechos = []
    for c in propuesta.get("cambios", []):
        tramo = t.palabras[c["desde"]:c["hasta"] + 1]
        if c["id"] not in elegidos or any(p.hablante != c["de"] for p in tramo if p.texto):
            continue
        destino = c["a"]
        if destino not in existentes:
            if destino not in numeros:
                numeros[destino] = t.nuevo_hablante()
            destino = numeros[destino]
        for p in tramo:
            p.hablante = destino
        hechos.append({**c, "a": destino})
    puestos = [n for n in propuesta.get("nombres", []) if n.get("estado") == "aplicado"]
    for n in propuesta.get("nombres", []):
        if n["hablante"] in numeros:
            t.nombres[str(numeros[n["hablante"]])] = n["nombre"]
            puestos.append({**n, "hablante": numeros[n["hablante"]], "estado": "aplicado"})
        elif n["hablante"] in nombres and n["hablante"] in existentes:
            t.nombres[str(n["hablante"])] = n["nombre"]
    return {"modelo": propuesta.get("modelo", ""), "aplicada": True, "cambios": hechos, "nombres": puestos,
            "existentes": t.hablantes(), "movimientos": len(t.movimientos)}
