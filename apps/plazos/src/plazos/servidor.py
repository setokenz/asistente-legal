"""Servidor MCP de plazos: expone el cómputo como herramientas para un asistente."""

from __future__ import annotations

import argparse
import re
from datetime import date

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__, computo, lugares
from .calendario import ATRIBUCION, DatosNoDisponibles, FestivosIO
from .reglas import AMBITOS, PRECEPTOS, cita

INSTRUCCIONES = (
    "Calcula plazos procesales y administrativos en España. Úsalo siempre que haya que contar días "
    "hábiles o fijar un vencimiento: no lo calcules de cabeza. Pregunta al usuario lo que falte "
    "(fecha de notificación, órgano o municipio, orden jurisdiccional) en lugar de suponerlo. "
    "Traslada siempre al usuario los avisos y las reglas aplicadas que devuelve cada herramienta. "
    "El resultado es orientativo y no sustituye la comprobación del profesional."
)

servidor = MCPServer(name="plazos", title="Plazos procesales y administrativos (España)",
                     instructions=INSTRUCCIONES, version=__version__)
fuente = FestivosIO()
LECTURA = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)


def _fecha(s: str) -> date:
    s = s.strip()
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    try:
        return date(int(m[3]), int(m[2]), int(m[1])) if m else date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"No entiendo la fecha «{s}». Escríbela como 2027-01-15 o 15/01/2027.") from None


def _error(e: Exception) -> dict:
    return {"error": str(e)}


@servidor.tool(title="Calcular un plazo", annotations=LECTURA)
def calcular_plazo(
    fecha_notificacion: str,
    cantidad: int,
    unidad: str,
    ambito: str,
    lugar: str,
    lugar_interesado: str | None = None,
    notificacion_por_procurador: bool = False,
    urgente: bool = False,
    dias_naturales: bool = False,
    sabados_inhabiles: bool = True,
    festivos_inhabiles: bool = True,
    agosto_inhabil: bool = True,
    navidad_inhabil: bool = True,
) -> dict:
    """Calcula el vencimiento de un plazo y explica cómo se ha contado.

    fecha_notificacion: día de la notificación (2027-01-15 o 15/01/2027).
    cantidad y unidad: duración del plazo; unidad es «dias», «meses» o «anios».
    ambito: «civil», «penal», «social», «contencioso», «administrativo» o «personalizado».
    lugar: municipio (nombre o código INE) del órgano. En plazos procesales se usan los festivos
        de la sede del partido judicial de ese municipio.
    lugar_interesado: solo en «administrativo», municipio donde reside el interesado.
    notificacion_por_procurador: true si la notificación llegó por el servicio del Colegio de
        Procuradores (LexNET al procurador); surte efectos el día hábil siguiente a la recepción.
    urgente: activa la excepción del orden: actuaciones urgentes en civil, modalidades del
        art. 43.4 LRJS en social (despido, etc.) o derechos fundamentales en contencioso.
    dias_naturales: true si la norma fija el plazo en días naturales.
    Los cuatro últimos parámetros solo valen en «personalizado» y dicen qué días no cuentan.

    Devuelve el vencimiento, el día de gracia si lo hay, los días excluidos con su motivo, los
    preceptos aplicados y los avisos. Lee los avisos: indican datos que faltan o criterios dudosos.
    """
    try:
        extra = (dict(sabados=sabados_inhabiles, festivos=festivos_inhabiles, agosto=agosto_inhabil,
                      navidad=navidad_inhabil) if ambito == "personalizado" else {})
        ctx, info = computo.preparar(ambito, fuente, lugar, lugar_interesado, urgente=urgente, **extra)
        resultado = computo.calcular(_fecha(fecha_notificacion), cantidad, unidad, ctx,
                                     notificacion_por_procurador=notificacion_por_procurador,
                                     dias_naturales=dias_naturales)
        return {**resultado, **info}
    except (ValueError, DatosNoDisponibles) as e:
        return _error(e)


@servidor.tool(title="¿Es día hábil?", annotations=LECTURA)
def es_dia_habil(fecha: str, ambito: str, lugar: str, lugar_interesado: str | None = None,
                 urgente: bool = False) -> dict:
    """Dice si una fecha es hábil en un ámbito y lugar, y por qué no lo es en su caso.

    Los parámetros significan lo mismo que en calcular_plazo. El ámbito «personalizado» no se
    admite aquí.
    """
    try:
        if ambito == "personalizado":
            raise ValueError("Para saber si un día es hábil indica un ámbito concreto, no «personalizado».")
        ctx, info = computo.preparar(ambito, fuente, lugar, lugar_interesado, urgente=urgente)
        d = _fecha(fecha)
        motivos = ctx.motivos(d)
        return {"fecha": computo.texto(d), "habil": not motivos, "motivos": motivos, "ambito": ambito, **info,
                "reglas_aplicadas": [cita(r) for r in ctx.reg.preceptos_inhabiles],
                "siguiente_dia_habil": computo.texto(ctx.siguiente_habil(d)) if motivos else None,
                "avisos": ctx.avisos, "atribucion": ATRIBUCION}
    except (ValueError, DatosNoDisponibles) as e:
        return _error(e)


@servidor.tool(title="Festivos de un municipio", annotations=LECTURA)
def festivos(lugar: str, anio: int, sede_judicial: bool = False) -> dict:
    """Lista los festivos nacionales, autonómicos y locales de un municipio en un año.

    lugar: nombre o código INE. Con sede_judicial=true devuelve los de la sede de su partido
    judicial, que son los que cuentan en los plazos procesales.
    """
    try:
        m = lugares.resolver(lugar)
        if sede_judicial:
            m = lugares.sede_de(m)
        cal = fuente.anual(m.ine, anio)
        return {"municipio": m.nombre, "ine": m.ine, "anio": anio,
                "festivos": [{"fecha": computo.texto(f.fecha), "nombre": f.nombre, "nivel": f.nivel,
                              "referencia": f.referencia, "enlace": f.url}
                             for f in sorted(cal.festivos.values(), key=lambda f: f.fecha)],
                "datos_actualizados": cal.actualizado, "avisos": cal.avisos, "atribucion": ATRIBUCION}
    except (ValueError, DatosNoDisponibles) as e:
        return _error(e)


@servidor.tool(title="Buscar municipio o partido judicial", annotations=LECTURA)
def buscar_partido_judicial(texto: str) -> dict:
    """Busca municipios por nombre o código INE y dice a qué partido judicial pertenecen y cuál es su sede."""
    encontrados = lugares.buscar(texto)
    return {"resultados": [lugares.describir(m) for m in encontrados], "fuente": lugares.FUENTE}


@servidor.tool(title="Estado de los datos", annotations=LECTURA)
def estado_datos() -> dict:
    """Informa de la versión, los ámbitos y preceptos que conoce y los calendarios guardados."""
    return {"version": __version__, "ambitos": list(AMBITOS),
            "preceptos": [cita(k) for k in PRECEPTOS], "reglas_contrastadas_con_el_boe": "2026-12-18",
            "festivos": fuente.estado(), "partidos_judiciales": lugares.FUENTE,
            "no_incluye": ["plazos por horas", "catálogo de trámites con su plazo legal",
                           "prescripción y caducidad sustantivas", "calendario propio de cada sede electrónica"]}


def main() -> None:
    p = argparse.ArgumentParser(description="Servidor MCP de plazos")
    p.add_argument("--http", action="store_true", help="servir por HTTP en lugar de por la entrada estándar")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    a = p.parse_args()
    if a.http:
        # Sin sesiones: cada consulta es independiente y el servidor público no acumula conexiones abiertas.
        servidor.run("streamable-http", host=a.host, port=a.port, stateless_http=True)
    else:
        servidor.run("stdio")


if __name__ == "__main__":
    main()
