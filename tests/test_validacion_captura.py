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
