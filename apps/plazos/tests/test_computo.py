"""Casos contados a mano contra el calendario de València de 2026 y 2027."""

from datetime import date

import pytest

from plazos import computo, lugares
from plazos.calendario import (CalendarioAnual, DatosNoDisponibles, Festivo, fiestas_locales_propias,
                               interpretar)

VALENCIA, GUIA, LLIRIA = "46250", "35023", "46147"

NACIONALES = {
    2026: {"12-08": "Inmaculada Concepción", "12-25": "Natividad del Señor"},
    2027: {"01-01": "Año Nuevo", "01-06": "Epifanía del Señor", "03-19": "San José", "03-26": "Viernes Santo",
           "10-12": "Fiesta Nacional", "11-01": "Todos los Santos", "12-06": "Día de la Constitución",
           "12-08": "Inmaculada Concepción", "12-25": "Natividad del Señor"},
}
LOCALES = {(VALENCIA, 2027): {"01-22": "San Vicente Mártir", "04-05": "San Vicente Ferrer"},
           (LLIRIA, 2027): {"09-29": "Sant Miquel", "02-03": "Sant Blai"}}


class FuenteDePrueba:
    def __init__(self, pendientes=()):
        self.pendientes = set(pendientes)

    def anual(self, ine, anio):
        if anio not in NACIONALES:
            raise DatosNoDisponibles(f"No hay calendario de {anio}.")
        festivos = {}
        for nivel, dias in (("nacional", NACIONALES[anio]), ("local", LOCALES.get((ine, anio), {}))):
            for md, nombre in dias.items():
                d = date.fromisoformat(f"{anio}-{md}")
                festivos[d] = Festivo(d, nombre, nivel, "BOE de prueba", "")
        cal = CalendarioAnual(ine, anio, festivos, ine in self.pendientes, "")
        if cal.local_pendiente:
            cal.avisos.append("Faltan las fiestas locales.")
        return cal


def plazo(notificacion, cantidad, unidad, ambito, lugar=VALENCIA, interesado=None, urgente=False, fuente=None, **kw):
    ctx, _ = computo.preparar(ambito, fuente or FuenteDePrueba(), lugar, interesado, urgente=urgente)
    return computo.calcular(date.fromisoformat(notificacion), cantidad, unidad, ctx, **kw)


def test_civil_20_dias_cruzando_navidad_y_fiesta_local():
    r = plazo("2026-12-18", 20, "dias", "civil")
    assert r["vencimiento_iso"] == "2027-02-01"
    assert r["dia_de_gracia_iso"] == "2027-02-02"
    motivos = " | ".join(t["motivo"] for t in r["dias_excluidos"])
    assert "24 de diciembre al 6 de enero" in motivos and "San Vicente Mártir" in motivos
    assert {c["precepto"] for c in r["reglas_aplicadas"]} >= {"LEC 130.2", "LOPJ 183", "LEC 133.1", "LEC 135.5"}


def test_administrativo_no_excluye_navidad_ni_tiene_dia_de_gracia():
    r = plazo("2026-12-18", 20, "dias", "administrativo", interesado=VALENCIA)
    assert r["vencimiento_iso"] == "2027-01-20"
    assert "dia_de_gracia" not in r


def test_social_urgente_cuenta_navidad():
    assert plazo("2026-12-18", 20, "dias", "social", urgente=True)["vencimiento_iso"] == "2027-01-20"
    assert plazo("2026-12-18", 20, "dias", "social")["vencimiento_iso"] == "2027-02-01"


def test_agosto_es_inhabil_en_civil_salvo_urgente():
    assert plazo("2027-07-28", 5, "dias", "civil")["vencimiento_iso"] == "2027-09-03"
    assert plazo("2027-07-28", 5, "dias", "civil", urgente=True)["vencimiento_iso"] == "2027-08-04"
    assert plazo("2027-07-28", 5, "dias", "administrativo", interesado=VALENCIA)["vencimiento_iso"] == "2027-08-04"


def test_notificacion_por_procurador_surte_efectos_al_dia_habil_siguiente():
    r = plazo("2027-01-08", 5, "dias", "civil", notificacion_por_procurador=True)
    assert r["notificacion_surte_efectos"].endswith("11/01/2027")
    assert r["vencimiento_iso"] == "2027-01-18"


def test_mes_sin_dia_equivalente_y_prorroga():
    r = plazo("2027-01-31", 1, "meses", "civil")  # 28 de febrero es domingo
    assert r["vencimiento_iso"] == "2027-03-01"
    assert any(c["precepto"] == "LEC 133.4" for c in r["reglas_aplicadas"])


def test_mes_administrativo_que_vence_en_festivo():
    assert plazo("2027-02-19", 1, "meses", "administrativo", interesado=VALENCIA)["vencimiento_iso"] == "2027-03-22"


def test_contencioso_descuenta_agosto_en_plazos_por_meses():
    r = plazo("2027-07-15", 2, "meses", "contencioso")
    assert r["vencimiento_iso"] == "2027-10-15"
    assert any("128.2" in a for a in r["avisos"])
    assert plazo("2027-07-15", 2, "meses", "contencioso", urgente=True)["vencimiento_iso"] == "2027-09-15"
    assert plazo("2027-03-15", 2, "meses", "contencioso")["vencimiento_iso"] == "2027-05-17"  # 15 de mayo, sábado


def test_contencioso_notificado_en_agosto():
    # Empieza a contar el 1 de septiembre: vence el 31 de octubre (domingo) y el 1 de noviembre es festivo.
    assert plazo("2027-08-10", 2, "meses", "contencioso")["vencimiento_iso"] == "2027-11-02"


def test_civil_no_descuenta_agosto_en_plazos_por_meses():
    assert plazo("2027-07-15", 2, "meses", "civil")["vencimiento_iso"] == "2027-09-15"


def test_dias_naturales():
    r = plazo("2027-03-10", 10, "dias", "administrativo", interesado=VALENCIA, dias_naturales=True)
    assert r["vencimiento_iso"] == "2027-03-22"  # el 20 es sábado


def test_festivos_del_interesado_tambien_cuentan():
    solo_sede = plazo("2027-09-27", 3, "dias", "administrativo", interesado=VALENCIA)
    con_lliria = plazo("2027-09-27", 3, "dias", "administrativo", interesado=LLIRIA)
    assert solo_sede["vencimiento_iso"] == "2027-09-30"
    assert con_lliria["vencimiento_iso"] == "2027-10-01"
    assert any("30.6" in a for a in plazo("2027-09-27", 3, "dias", "administrativo")["avisos"])


def test_se_usan_los_festivos_de_la_sede_del_partido():
    ctx, info = computo.preparar("civil", FuenteDePrueba(), "Gáldar")
    assert ctx.municipios[0].ine == GUIA
    assert "Santa María de Guía" in info["festivos_de"]
    assert any("sede" in a for a in ctx.avisos)


def test_avisa_si_faltan_fiestas_locales():
    r = plazo("2027-01-08", 5, "dias", "civil", fuente=FuenteDePrueba(pendientes=[VALENCIA]))
    assert any("Faltan las fiestas locales" in a for a in r["avisos"])


def test_sin_calendario_no_se_calcula():
    with pytest.raises(DatosNoDisponibles):
        plazo("2027-12-20", 20, "dias", "civil")  # necesita 2028


def test_penal_avisa_del_articulo_184():
    assert any("184.1" in a for a in plazo("2027-03-01", 5, "dias", "penal")["avisos"])


def test_lugares():
    assert lugares.resolver("valencia").ine == VALENCIA
    assert lugares.resolver("Hospitalet de Llobregat").nombre.startswith("Hospitalet")
    assert lugares.sede_de(lugares.resolver("46102")).nombre == "Quart de Poblet"
    with pytest.raises(lugares.LugarNoEncontrado):
        lugares.resolver("Villanueva")
    with pytest.raises(lugares.LugarNoEncontrado):
        lugares.resolver("Macondo")
    assert len({m.ine_sede for m in map(lugares.municipio, lugares._datos()[0])}) == 431


def test_interpretar_formato_de_festivos_io():
    datos = {"local_status": "pending", "last_updated": "2026-10-17T11:40:59Z", "holidays": [
        {"date": "2027-01-01", "name": {"es": "Año Nuevo"}, "level": "national",
         "source": {"ref": "BOE-A-2026-21254", "url": "https://www.boe.es/diario_boe/txt.php?id=BOE-A-2026-21254"}}]}
    cal = interpretar(datos, VALENCIA, 2027)
    assert cal.festivos[date(2027, 1, 1)].nivel == "nacional"
    assert cal.local_pendiente and cal.avisos


def test_sumar_meses():
    assert computo.sumar_meses(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert computo.sumar_meses(date(2027, 11, 30), 3) == date(2028, 2, 29)


def test_fiestas_locales_propias_cubren_el_hueco_de_festivos_io():
    propias = fiestas_locales_propias(VALENCIA, 2027)
    assert {f.fecha for f in propias} == {date(2027, 1, 22), date(2027, 4, 5)}
    assert "DOGV" in propias[0].referencia
    cal = interpretar({"local_status": "pending", "holidays": []}, VALENCIA, 2027, propias)
    assert not cal.local_pendiente and not cal.avisos
    assert cal.festivos[date(2027, 1, 22)].nivel == "local"


def test_si_festivos_io_discrepa_manda_el_boletin():
    datos = {"holidays": [{"date": "2027-03-18", "name": {"es": "Otra"}, "level": "local", "source": {}}]}
    cal = interpretar(datos, VALENCIA, 2027, fiestas_locales_propias(VALENCIA, 2027))
    assert date(2027, 3, 18) not in cal.festivos
    assert any("no coinciden" in a for a in cal.avisos)


def test_todas_las_sedes_valencianas_tienen_fiestas_locales_de_2027():
    sedes = {m.ine_sede for m in lugares._datos()[0].values() if m.ccaa == "Comunitat Valenciana"}
    assert len(sedes) == 36
    assert all(len(fiestas_locales_propias(s, 2027)) == 2 for s in sedes)


def test_fiestas_locales_de_madrid_y_navarra_2027():
    assert {f.fecha for f in fiestas_locales_propias("28079", 2027)} == {date(2027, 5, 15), date(2027, 11, 9)}
    # En Navarra una fiesta es propia del municipio y la otra, el 3 de diciembre, común a todos.
    assert {f.fecha for f in fiestas_locales_propias("31201", 2027)} == {date(2027, 11, 29), date(2027, 12, 3)}
    assert fiestas_locales_propias("28151", 2027) == []  # Torrelaguna no comunicó sus fiestas


def test_fiestas_locales_de_cataluna_2027():
    assert {f.fecha for f in fiestas_locales_propias("08019", 2027)} == {date(2027, 5, 17), date(2027, 9, 24)}
    assert fiestas_locales_propias("08298", 2027) == []  # Vic no formuló propuesta


def test_ningun_municipio_tiene_mas_de_dos_fiestas_propias():
    from plazos.calendario import _propias
    assert all(len(v) == 2 for v in _propias().values())


def test_fiestas_locales_de_castilla_la_mancha_2027():
    assert {f.fecha for f in fiestas_locales_propias("45168", 2027)} == {date(2027, 3, 19), date(2027, 3, 29)}
    sedes = {m.ine_sede for m in lugares._datos()[0].values() if m.ccaa == "Castilla-La Mancha"}
    assert len(sedes) == 31 and all(len(fiestas_locales_propias(s, 2027)) == 2 for s in sedes)


def test_el_primer_dia_del_plazo_es_el_primer_habil():
    assert plazo("2026-12-18", 20, "dias", "civil")["primer_dia_del_plazo"] == "lunes 21/12/2026"
    assert plazo("2027-01-15", 1, "meses", "civil")["primer_dia_del_plazo"] == "sábado 16/01/2027"
