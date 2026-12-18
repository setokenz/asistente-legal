"""Reglas de cómputo de plazos, cada una con el precepto que la sostiene.

Todo lo que hay aquí se ha contrastado con el texto consolidado del BOE
(consulta de 18/12/2026). Si una reforma cambia un precepto, se cambia aquí
y en ningún otro sitio.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

BOE = "https://www.boe.es/buscar/act.php?id="

PRECEPTOS = {
    "LOPJ 182.1": ("Art. 182.1 LOPJ: son inhábiles los sábados y domingos, los días de fiesta nacional "
                   "y los festivos laborales de la comunidad autónoma o localidad.", BOE + "BOE-A-1985-12666#acientoochentaydos"),
    "LOPJ 183": ("Art. 183 LOPJ: son inhábiles agosto y los días del 24 de diciembre al 6 de enero, "
                 "salvo actuaciones urgentes.", BOE + "BOE-A-1985-12666#acientoochentaytres"),
    "LOPJ 184.1": ("Art. 184.1 LOPJ: todos los días y horas son hábiles para la instrucción de las "
                   "causas criminales.", BOE + "BOE-A-1985-12666#acientoochentaycuatro"),
    "LOPJ 185": ("Art. 185 LOPJ: en los plazos por días se excluyen los inhábiles; si el último día "
                 "es inhábil, se prorroga al primer día hábil siguiente.", BOE + "BOE-A-1985-12666#acientoochentaycinco"),
    "LEC 130.2": ("Art. 130.2 LEC: días inhábiles a efectos procesales (sábados, domingos, 24 de "
                  "diciembre a 6 de enero, festivos y agosto).", BOE + "BOE-A-2000-323#a130"),
    "LEC 133.1": ("Art. 133.1 LEC: el plazo corre desde el día siguiente al acto de comunicación y "
                  "se cuenta el día del vencimiento.", BOE + "BOE-A-2000-323#a133"),
    "LEC 133.2": ("Art. 133.2 LEC: en los plazos por días se excluyen los inhábiles; en actuaciones "
                  "urgentes agosto es hábil y solo se excluyen sábados, domingos y festivos.",
                  BOE + "BOE-A-2000-323#a133"),
    "LEC 133.3": ("Art. 133.3 LEC: los plazos por meses o años se computan de fecha a fecha; si no "
                  "hay día equivalente, vencen el último del mes.", BOE + "BOE-A-2000-323#a133"),
    "LEC 133.4": ("Art. 133.4 LEC: el plazo que concluye en día inhábil se prorroga al siguiente hábil.",
                  BOE + "BOE-A-2000-323#a133"),
    "LEC 135.5": ("Art. 135.5 LEC: el escrito sujeto a plazo puede presentarse hasta las 15:00 del "
                  "día hábil siguiente al del vencimiento.", BOE + "BOE-A-2000-323#a135"),
    "LEC 151.2": ("Art. 151.2 LEC: las comunicaciones por el servicio de notificaciones del Colegio "
                  "de Procuradores se tienen por realizadas el día siguiente hábil a su recepción.",
                  BOE + "BOE-A-2000-323#a151"),
    "LRJS 43.4": ("Art. 43.4 LRJS: agosto y el 24 de diciembre a 6 de enero son inhábiles, salvo en "
                  "despido, extinción, movilidad, modificación sustancial, conciliación, vacaciones, "
                  "materia electoral, conflictos colectivos, tutela de derechos fundamentales y las "
                  "demás modalidades que enumera.", BOE + "BOE-A-2011-15936#a43"),
    "LRJS 45.1": ("Art. 45.1 LRJS: el escrito sujeto a plazo puede presentarse hasta las 15:00 del "
                  "día hábil siguiente al del vencimiento.", BOE + "BOE-A-2011-15936#a45"),
    "LJCA 128.2": ("Art. 128.2 LJCA: durante agosto no corre el plazo para interponer el recurso ni "
                   "ningún otro de la Ley, salvo en el procedimiento de derechos fundamentales.",
                   BOE + "BOE-A-1998-16718#a128"),
    "LPAC 30.2": ("Art. 30.2 Ley 39/2015: los plazos por días son hábiles; se excluyen sábados, "
                  "domingos y festivos.", BOE + "BOE-A-2015-10565#a30"),
    "LPAC 30.3": ("Art. 30.3 Ley 39/2015: los plazos por días se cuentan desde el día siguiente a la "
                  "notificación o publicación.", BOE + "BOE-A-2015-10565#a30"),
    "LPAC 30.4": ("Art. 30.4 Ley 39/2015: los plazos por meses o años concluyen el mismo día de la "
                  "notificación en el mes o año de vencimiento; si no hay día equivalente, el último "
                  "del mes.", BOE + "BOE-A-2015-10565#a30"),
    "LPAC 30.5": ("Art. 30.5 Ley 39/2015: si el último día es inhábil, se prorroga al primer día "
                  "hábil siguiente.", BOE + "BOE-A-2015-10565#a30"),
    "LPAC 30.6": ("Art. 30.6 Ley 39/2015: el día inhábil en el municipio o comunidad del interesado "
                  "o en la sede del órgano se considera inhábil en todo caso.", BOE + "BOE-A-2015-10565#a30"),
}


@dataclass(frozen=True)
class Regimen:
    """Qué días son inhábiles en un ámbito y qué preceptos lo dicen."""

    ambito: str
    jurisdiccional: bool
    sabados: bool = True
    domingos: bool = True
    festivos: bool = True
    agosto: bool = False
    navidad: bool = False  # del 24 de diciembre al 6 de enero
    agosto_no_corre_en_meses: bool = False
    preceptos_inhabiles: tuple[str, ...] = ()
    precepto_gracia: str | None = None
    avisos: tuple[str, ...] = ()


AMBITOS = ("civil", "penal", "social", "contencioso", "administrativo", "personalizado")


def regimen(ambito: str, *, urgente: bool = False, sabados: bool = True, festivos: bool = True,
            agosto: bool = True, navidad: bool = True) -> Regimen:
    """Devuelve el régimen de días inhábiles de un ámbito.

    `urgente` activa la excepción propia de cada orden: actuaciones urgentes en
    civil (art. 131.2 LEC), modalidades del art. 43.4 LRJS en social y derechos
    fundamentales en contencioso. Los cuatro últimos parámetros solo se usan en
    el ámbito «personalizado».
    """
    if ambito == "civil":
        r = Regimen("civil", True, agosto=True, navidad=True,
                    preceptos_inhabiles=("LEC 130.2", "LOPJ 182.1", "LOPJ 183"), precepto_gracia="LEC 135.5")
        if urgente:
            r = replace(r, agosto=False, navidad=False, preceptos_inhabiles=("LEC 133.2", "LOPJ 182.1"),
                        avisos=("Actuación urgente: aplico el tenor literal del art. 133.2 LEC, que solo "
                                "excluye sábados, domingos y festivos. Ese texto es anterior a la reforma "
                                "que hizo inhábil el periodo del 24 de diciembre al 6 de enero; si el plazo "
                                "cruza esas fechas, revisa el criterio del tribunal.",))
        return r
    if ambito == "penal":
        return Regimen("penal", True, agosto=True, navidad=True,
                       preceptos_inhabiles=("LOPJ 182.1", "LOPJ 183"), precepto_gracia="LEC 135.5",
                       avisos=("Orden penal: computo con las reglas generales de los arts. 182 y 183 LOPJ. "
                               "El art. 184.1 LOPJ declara hábiles todos los días para la instrucción y esta "
                               "herramienta no decide cómo afecta eso a tu plazo: si la causa está en "
                               "instrucción o hay preso, compruébalo o usa el ámbito «personalizado».",
                               "El día de gracia se indica por la supletoriedad de la LEC (art. 4 LEC); "
                               "confirma que el órgano la aplica."))
    if ambito == "social":
        r = Regimen("social", True, agosto=True, navidad=True,
                    preceptos_inhabiles=("LRJS 43.4", "LOPJ 182.1"), precepto_gracia="LRJS 45.1")
        if urgente:
            r = replace(r, agosto=False, navidad=False,
                        avisos=("Modalidad del art. 43.4 LRJS: agosto y el 24 de diciembre a 6 de enero "
                                "cuentan como hábiles.",))
        return r
    if ambito == "contencioso":
        r = Regimen("contencioso", True, agosto=True, navidad=True, agosto_no_corre_en_meses=True,
                    preceptos_inhabiles=("LJCA 128.2", "LOPJ 182.1", "LOPJ 183"), precepto_gracia="LEC 135.5",
                    avisos=("El día de gracia se indica por la supletoriedad de la LEC (disposición final "
                            "primera LJCA); no rige para todos los trámites, compruébalo.",))
        if urgente:
            r = replace(r, agosto=False, agosto_no_corre_en_meses=False,
                        avisos=r.avisos + ("Procedimiento de derechos fundamentales: agosto es hábil "
                                           "(art. 128.2 LJCA).",))
        return r
    if ambito == "administrativo":
        return Regimen("administrativo", False,
                       preceptos_inhabiles=("LPAC 30.2", "LPAC 30.6"),
                       avisos=("Si presentas por registro electrónico, rige el calendario de días "
                               "inhábiles de esa sede electrónica (art. 31 Ley 39/2015).",))
    if ambito == "personalizado":
        return Regimen("personalizado", True, sabados=sabados, festivos=festivos, agosto=agosto, navidad=navidad,
                       avisos=("Ámbito personalizado: los días inhábiles los has fijado tú, no una norma.",))
    raise ValueError(f"Ámbito desconocido: «{ambito}». Usa uno de: {', '.join(AMBITOS)}.")


def cita(clave: str) -> dict[str, str]:
    texto, url = PRECEPTOS[clave]
    return {"precepto": clave, "regla": texto, "fuente": url}
