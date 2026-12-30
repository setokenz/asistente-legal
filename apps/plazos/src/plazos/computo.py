"""Cómputo de plazos: días hábiles, plazos por días y por meses, prórroga y día de gracia."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from . import lugares
from .calendario import ATRIBUCION, Festivo, Fuente
from .reglas import Regimen, cita, regimen

UN_DIA = timedelta(days=1)
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
UNIDADES = ("dias", "meses", "anios")


def texto(d: date) -> str:
    return f"{DIAS[d.weekday()]} {d:%d/%m/%Y}"


def sumar_meses(d: date, meses: int) -> date:
    """Mismo día del mes de destino; si no existe, el último de ese mes."""
    total = d.year * 12 + (d.month - 1) + meses
    anio, mes = divmod(total, 12)
    return date(anio, mes + 1, min(d.day, calendar.monthrange(anio, mes + 1)[1]))


class Contexto:
    """Régimen de inhábiles más los municipios cuyos festivos cuentan."""

    def __init__(self, reg: Regimen, fuente: Fuente, municipios: list[lugares.Municipio]):
        self.reg = reg
        self.fuente = fuente
        self.municipios = municipios
        self.avisos: list[str] = list(reg.avisos)
        self.fuentes: dict[str, str] = {}
        self._anios: set[tuple[str, int]] = set()

    def avisar(self, aviso: str) -> None:
        if aviso not in self.avisos:
            self.avisos.append(aviso)

    def festivos(self, d: date) -> list[tuple[lugares.Municipio, Festivo]]:
        out = []
        for m in self.municipios:
            cal = self.fuente.anual(m.ine, d.year)
            if (m.ine, d.year) not in self._anios:
                self._anios.add((m.ine, d.year))
                for a in cal.avisos:
                    self.avisar(f"{m.nombre}: {a}")
            f = cal.festivos.get(d)
            if f:
                out.append((m, f))
                if f.referencia:
                    self.fuentes[f.referencia] = f.url
        return out

    def motivos(self, d: date) -> list[str]:
        """Por qué un día es inhábil; lista vacía si es hábil."""
        r, out = self.reg, []
        if d.weekday() == 5 and r.sabados:
            out.append("sábado")
        if d.weekday() == 6 and r.domingos:
            out.append("domingo")
        if r.agosto and d.month == 8:
            out.append("agosto")
        if r.navidad and ((d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 6)):
            out.append("periodo del 24 de diciembre al 6 de enero")
        for m, f in self.festivos(d) if r.festivos else []:
            out.append(f"festivo {f.nivel} en {m.nombre}: {f.nombre}")
        return out

    def habil(self, d: date) -> bool:
        return not self.motivos(d)

    def siguiente_habil(self, d: date, excluidos: list | None = None) -> date:
        """Primer día hábil posterior a `d`."""
        d += UN_DIA
        while True:
            motivos = self.motivos(d)
            if not motivos:
                return d
            if excluidos is not None:
                excluidos.append((d, motivos))
            d += UN_DIA


def _agrupar(excluidos: list[tuple[date, list[str]]]) -> list[dict]:
    """Junta en tramos los días seguidos excluidos por el mismo motivo."""
    tramos: list[dict] = []
    for d, motivos in sorted(excluidos):
        m = "; ".join(motivos)
        if tramos and tramos[-1]["_m"] == m and tramos[-1]["_fin"] + UN_DIA == d:
            tramos[-1]["_fin"] = d
        else:
            tramos.append({"_ini": d, "_fin": d, "_m": m})
    return [{"dias": texto(t["_ini"]) if t["_ini"] == t["_fin"] else f"del {texto(t['_ini'])} al {texto(t['_fin'])}",
             "motivo": t["_m"]} for t in tramos]


def preparar(ambito: str, fuente: Fuente, lugar: str, lugar_interesado: str | None = None, *,
             urgente: bool = False, **personalizado) -> tuple[Contexto, dict]:
    """Resuelve el lugar y monta el contexto de cómputo."""
    reg = regimen(ambito, urgente=urgente, **personalizado)
    m = lugares.resolver(lugar)
    info: dict = {}
    if reg.jurisdiccional:
        sede = lugares.sede_de(m)
        ctx = Contexto(reg, fuente, [sede])
        info["festivos_de"] = f"{sede.nombre} (sede del partido judicial n.º {sede.partido} de {sede.provincia})"
        if sede.ine != m.ine:
            ctx.avisar(f"{m.nombre} pertenece al partido judicial de {sede.nombre}: cuento los festivos de "
                       f"{sede.nombre}, que es la sede. Si tu órgano está en otra localidad (Audiencia "
                       "Provincial, TSJ, órgano central), indica esa.")
        if sede.ine in lugares.SEDES_A_VERIFICAR:
            ctx.avisar(lugares.SEDES_A_VERIFICAR[sede.ine])
        ctx.avisar("Cuento los festivos de la localidad sede del órgano (art. 182.1 LOPJ), no los del "
                   "domicilio del profesional.")
    else:
        municipios = [m]
        info["festivos_de"] = f"{m.nombre} (sede del órgano administrativo)"
        if lugar_interesado:
            mi = lugares.resolver(lugar_interesado)
            if mi.ine != m.ine:
                municipios.append(mi)
                info["festivos_de"] += f" y {mi.nombre} (residencia del interesado)"
        ctx = Contexto(reg, fuente, municipios)
        if not lugar_interesado:
            ctx.avisar("No has indicado el municipio del interesado: sus festivos también cuentan "
                       "(art. 30.6 Ley 39/2015). Indícalo si es distinto del de la sede.")
    return ctx, info


def calcular(fecha_notificacion: date, cantidad: int, unidad: str, ctx: Contexto, *,
             notificacion_por_procurador: bool = False, dias_naturales: bool = False) -> dict:
    reg = ctx.reg
    if unidad not in UNIDADES:
        raise ValueError(f"Unidad desconocida: «{unidad}». Usa dias, meses o anios.")
    if not 1 <= cantidad <= (3660 if unidad == "dias" else 240):
        raise ValueError("La duración del plazo está fuera de lo razonable.")
    reglas: list[str] = []
    excluidos: list[tuple[date, list[str]]] = []

    # 1. Fecha en que la notificación surte efectos.
    efectos = fecha_notificacion
    if notificacion_por_procurador:
        if not reg.jurisdiccional:
            raise ValueError("La notificación por el Colegio de Procuradores solo existe en plazos procesales.")
        efectos = ctx.siguiente_habil(fecha_notificacion)
        reglas.append("LEC 151.2")

    # 2. Vencimiento.
    if unidad == "dias":
        reglas.append("LEC 133.1" if reg.jurisdiccional else "LPAC 30.3")
        d, contados = efectos, 0
        while contados < cantidad:
            d += UN_DIA
            motivos = [] if dias_naturales else ctx.motivos(d)
            if motivos:
                excluidos.append((d, motivos))
            else:
                contados += 1
        if dias_naturales:
            ctx.avisar("Plazo en días naturales: cuento todos los días y solo aplico la prórroga si el "
                       "último es inhábil.")
        else:
            reglas.append("LOPJ 185" if reg.jurisdiccional else "LPAC 30.2")
        vencimiento = d
    else:
        meses = cantidad * (12 if unidad == "anios" else 1)
        reglas.append("LEC 133.3" if reg.jurisdiccional else "LPAC 30.4")
        base = efectos
        if reg.agosto_no_corre_en_meses:
            if base.month == 8:
                base = date(base.year, 8, 31)
                ctx.avisar("La notificación es de agosto, mes en que el plazo no corre (art. 128.2 LJCA): "
                           "cuento el plazo como si empezara el 1 de septiembre.")
            extra = 0
            while True:
                vencimiento = sumar_meses(base, meses + extra)
                agostos = sum(1 for a in range(base.year, vencimiento.year + 1)
                              if base < date(a, 8, 31) and date(a, 8, 1) <= vencimiento)
                if agostos == extra:
                    break
                extra = agostos
            if extra:
                reglas.append("LJCA 128.2")
                ctx.avisar(f"El plazo cruza agosto, que no corre (art. 128.2 LJCA): lo he desplazado {extra} "
                           "mes(es). La norma dice que agosto no corre, pero no fija la forma de descontarlo; "
                           "comprueba el criterio de tu tribunal.")
        else:
            vencimiento = sumar_meses(base, meses)
            if reg.jurisdiccional and reg.agosto:
                ctx.avisar("En los plazos por meses no descuento agosto: se computan de fecha a fecha "
                           "(art. 133.3 LEC) y solo se prorrogan si vencen en día inhábil.")

    # 3. Prórroga si el último día es inhábil.
    motivos = ctx.motivos(vencimiento)
    if motivos:
        excluidos.append((vencimiento, motivos))
        vencimiento = ctx.siguiente_habil(vencimiento, excluidos)
        reglas.append("LEC 133.4" if reg.jurisdiccional else "LPAC 30.5")

    resultado = {
        "vencimiento": texto(vencimiento),
        "vencimiento_iso": vencimiento.isoformat(),
        "ambito": reg.ambito,
        "plazo": f"{cantidad} " + {"dias": ("día", "días"), "meses": ("mes", "meses"),
                                   "anios": ("año", "años")}[unidad][cantidad != 1]
                 + (" naturales" if dias_naturales and unidad == "dias" else ""),
        "fecha_notificacion": texto(fecha_notificacion),
    }
    if efectos != fecha_notificacion:
        resultado["notificacion_surte_efectos"] = texto(efectos)
    # En los plazos por días hábiles, el primero que cuenta es el primer hábil, no el siguiente natural.
    primero = ctx.siguiente_habil(efectos) if unidad == "dias" and not dias_naturales else efectos + UN_DIA
    resultado["primer_dia_del_plazo"] = texto(primero)

    # 4. Día de gracia.
    if reg.precepto_gracia:
        gracia = ctx.siguiente_habil(vencimiento)
        resultado["dia_de_gracia"] = f"{texto(gracia)}, hasta las 15:00"
        resultado["dia_de_gracia_iso"] = gracia.isoformat()
        reglas.append(reg.precepto_gracia)

    reglas = list(dict.fromkeys(list(reg.preceptos_inhabiles) + reglas)) if reg.ambito != "personalizado" else reglas
    resultado["dias_excluidos"] = _agrupar(excluidos)
    resultado["reglas_aplicadas"] = [cita(r) for r in reglas]
    resultado["fuentes_de_festivos"] = [{"referencia": k, "enlace": v} for k, v in ctx.fuentes.items()]
    resultado["avisos"] = ctx.avisos
    resultado["atribucion"] = ATRIBUCION
    resultado["advertencia"] = ("Cálculo orientativo: comprueba el vencimiento con la resolución notificada y "
                                "el calendario oficial antes de fiarte de él.")
    return resultado
