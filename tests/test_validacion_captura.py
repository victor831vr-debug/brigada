from datetime import date

import pytest

from comanda.captura.validacion import campos_corregidos, hay_errores, n_comprobaciones, validar
from comanda.modelos import DocumentoLeido, LineaLeida

HOY = date(2026, 12, 17)


def doc(**cambios) -> DocumentoLeido:
    base = dict(
        tipo="F", proveedor_nombre="Frutas Demo", numero="F-1", fecha="2026-12-01",
        fecha_vencimiento="2026-12-31", base_imponible=30.0, total_iva=3.0, total=33.0,
        lineas=[LineaLeida(descripcion="Tomate", cantidad=10, unidad="kg", precio_unitario=2.0, importe=20.0),
                LineaLeida(descripcion="Lechuga", cantidad=5, unidad="ud", precio_unitario=2.0,
                           descuento_pct=0, importe=10.0)])
    base.update(cambios)
    return DocumentoLeido(**base)


def mensajes(d, **kw):
    return [a.mensaje for a in validar(d, HOY, **kw)]


def test_documento_que_cuadra_no_avisa():
    assert validar(doc(), HOY) == []


def test_lineas_que_no_suman_la_base():
    assert any("suman" in m for m in mensajes(doc(base_imponible=35.0, total=38.5, total_iva=3.5)))


def test_total_que_no_cuadra():
    assert any("Base + IVA" in m for m in mensajes(doc(total=40.0)))


def test_importe_de_linea_incoherente():
    d = doc()
    d.lineas[0].importe = 25.0
    assert any("cantidad × precio" in m for m in mensajes(d))


def test_descuento_se_tiene_en_cuenta():
    d = doc(base_imponible=28.0, total_iva=2.8, total=30.8)
    d.lineas[0].descuento_pct = 10
    d.lineas[0].importe = 18.0
    assert validar(d, HOY) == []


def test_faltan_datos_bloquean():
    avisos = validar(doc(numero="", fecha=""), HOY, proveedor_conocido=False)
    assert hay_errores(avisos)
    assert {a.mensaje for a in avisos if a.nivel == "error"} >= {
        "Falta elegir el proveedor.", "Falta el número del documento.", "Falta la fecha del documento."}


def test_fecha_futura_y_vencimiento_anterior_solo_avisan():
    avisos = validar(doc(fecha="2027-01-10", fecha_vencimiento="2026-12-01"), HOY)
    assert not hay_errores(avisos)
    assert len(avisos) == 2


def test_fecha_invalida_bloquea():
    assert hay_errores(validar(doc(fecha="17/12/2026"), HOY))


def test_albaran_sin_valorar_no_avisa_de_importes():
    d = doc(tipo="A", fecha_vencimiento=None, base_imponible=None, total_iva=None, total=None)
    for ln in d.lineas:
        ln.precio_unitario = ln.importe = None
    avisos = validar(d, HOY)
    assert [a.nivel for a in avisos] == ["info"] and "Albarán sin importes" in avisos[0].mensaje
    assert n_comprobaciones(d) == 0


def test_campos_corregidos():
    a = doc().model_dump()
    b = doc(numero="F-2").model_dump()
    b["lineas"][1]["cantidad"] = 6
    assert campos_corregidos(a, b) == ["numero", "linea 2.cantidad"]
    assert campos_corregidos(a, a) == []


def test_el_cif_con_otra_puntuacion_no_es_una_correccion():
    assert campos_corregidos({"proveedor_cif": "B-12.345.678"}, {"proveedor_cif": "b12345678"}) == []
    assert campos_corregidos({"proveedor_cif": "B12345678"}, {"proveedor_cif": "B12345679"}) == ["proveedor_cif"]
    assert campos_corregidos({"proveedor_cif": None}, {"proveedor_cif": "B12345678"}) == ["proveedor_cif"]


def test_sin_totales_no_da_el_visto_bueno():
    # Caso real: la foto cubría solo parte del documento y base, IVA y total estaban vacíos.
    d = doc(base_imponible=None, total_iva=None, total=None)
    avisos = validar(d, HOY)
    assert [a.nivel for a in avisos] == ["aviso"]
    assert "No hay totales para comprobar" in avisos[0].mensaje and "foto cubre" in avisos[0].mensaje


def test_factura_con_lineas_sin_importes_ni_totales_avisa():
    d = doc(base_imponible=None, total_iva=None, total=None)
    for ln in d.lineas:
        ln.precio_unitario = ln.importe = None
    assert any(a.nivel == "aviso" for a in validar(d, HOY)) and n_comprobaciones(d) == 0


def test_faltan_solo_algunos_totales():
    avisos = validar(doc(total_iva=None, total=None), HOY)
    assert any("Falta IVA, total" in a.mensaje for a in avisos)


def test_n_comprobaciones():
    assert n_comprobaciones(doc()) == 4          # 2 líneas + suma contra base + base más IVA contra total
    assert n_comprobaciones(doc(total=None)) == 3
    assert n_comprobaciones(doc(base_imponible=None, total_iva=None, total=None)) == 2


@pytest.mark.parametrize("tipo, texto", [("P", "presupuesto"), ("O", "otro")])
def test_presupuesto_u_otro_no_se_puede_aprobar(tipo, texto):
    avisos = validar(doc(tipo=tipo, fecha_vencimiento=None), HOY)
    assert hay_errores(avisos) and texto in " ".join(a.mensaje for a in avisos)


# --- V3, V5, V6, V7: casos escritos por Victor en DECISIONES (casos 8 a 11) ----------------------

from comanda.captura.validacion import avisos_duplicado, normalizar_numero  # noqa: E402


def con_iva(base, iva, total, tipos):
    """Documento con una línea por (importe, tipo de IVA)."""
    lineas = [LineaLeida(descripcion=f"P{i}", cantidad=1, precio_unitario=imp, importe=imp, iva_pct=t)
              for i, (imp, t) in enumerate(tipos)]
    return doc(base_imponible=base, total_iva=iva, total=total, lineas=lineas)


def codigos(avisos):
    return [a.codigo for a in avisos]


def test_caso_10_total_mal_sumado_avisa():
    d = con_iva(100.0, 10.0, 112.0, [(100.0, 10.0)])
    av = validar(d, HOY)
    assert codigos(av) == ["V4"] and av[0].nivel == "aviso"


def test_caso_11_iva_por_tipos_que_no_cuadra_por_tres_centimos_avisa():
    # 4 % de 50 = 2,00; 10 % de 30 = 3,00; 21 % de 20 = 4,20 -> 9,20; el papel pone 9,23
    d = con_iva(100.0, 9.23, 109.23, [(50.0, 4.0), (30.0, 10.0), (20.0, 21.0)])
    av = validar(d, HOY)
    assert codigos(av) == ["V3"] and av[0].nivel == "aviso"


def test_iva_por_tipos_que_cuadra_no_avisa():
    d = con_iva(100.0, 9.20, 109.20, [(50.0, 4.0), (30.0, 10.0), (20.0, 21.0)])
    assert validar(d, HOY) == []


def test_tipo_de_iva_raro_avisa():
    d = con_iva(100.0, 12.0, 112.0, [(100.0, 12.0)])
    assert "V3" in codigos(validar(d, HOY))


def test_documento_antiguo_solo_informa():
    av = validar(doc(fecha="2026-08-01", fecha_vencimiento=None), HOY)
    assert [(a.codigo, a.nivel) for a in av] == [("V7", "info")]


def test_normalizar_numero():
    assert {normalizar_numero(n) for n in ("F-0042", "42", "2026/0042", " f 42 ")} == {"42"}


def cand(id_=7, numero="F-0042", fecha="2026-12-01", total=33.0, estado="validado", lineas=None):
    lineas = lineas if lineas is not None else [
        {"descripcion": "Tomate", "cantidad": 10.0, "importe": 20.0},
        {"descripcion": "Lechuga", "cantidad": 5.0, "importe": 10.0}]
    return dict(id=id_, numero=numero, fecha=fecha, total=total, estado=estado, lineas=lineas)


def test_caso_8_mismo_numero_escrito_distinto_y_mismas_lineas():
    av = avisos_duplicado(doc(numero="42"), [cand()])
    assert codigos(av) == ["V5"] and av[0].nivel == "aviso"
    assert "las líneas coinciden" in av[0].mensaje


def test_caso_8_mismo_numero_y_lineas_distintas_pide_revisar():
    av = avisos_duplicado(doc(numero="42"), [cand(lineas=[{"descripcion": "Pera", "cantidad": 1.0, "importe": 3.0}])])
    assert "no coinciden" in av[0].mensaje


def test_numero_exacto_ya_validado_es_el_unico_error():
    av = avisos_duplicado(doc(numero="F-0042"), [cand()])
    assert av[0].nivel == "error"


def test_caso_9_mismo_total_y_fecha_con_otro_numero_avisa():
    av = avisos_duplicado(doc(numero="F-77"), [cand(numero="F-0042")])
    assert codigos(av) == ["V6"] and av[0].nivel == "aviso"


def test_distinto_total_y_numero_no_avisa():
    assert avisos_duplicado(doc(numero="F-77"), [cand(numero="F-9", total=99.0)]) == []


@pytest.mark.parametrize("tipos,avisos", [((3, 7), 0), ((0, 9.5, 15), 0), ((4, 10, 21), 0), ((3, 7, 21), 1), ((8,), 1)])
def test_igic_no_avisa_y_los_tipos_raros_si(tipos, avisos):
    lineas = [LineaLeida(descripcion=f"p{t}", cantidad=1, iva_pct=t) for t in tipos]
    doc = DocumentoLeido(tipo="F", proveedor_nombre="Proveedor", numero="1", fecha="2026-12-01", lineas=lineas)
    assert len([a for a in validar(doc, hoy=date(2026, 12, 2)) if "tipo habitual" in a.mensaje]) == avisos
