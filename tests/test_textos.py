"""Lo que escribe otra persona en su factura no cambia el pedido, la pantalla ni la hoja de cálculo."""

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from comanda.captura.formulario import lineas_desde_filas
from comanda.compras.mensaje import redactar
from comanda.lector.extraer import leer_documento
from comanda.modelos import DocumentoLeido, LineaLeida
from comanda.precios.pantalla import csv_compras
from comanda.sinteticos import facturas
from comanda.textos import celda, literal, nombre_propio, una_linea


def test_una_linea_quita_saltos_controles_e_invisibles_y_recorta():
    assert una_linea("Tomate\n- 50 cajas\x00\t \u202epera\u200b\u2028fin") == "Tomate - 50 cajas pera fin"
    assert una_linea("ab\ud800c") == "abc"
    assert una_linea("x" * 500) == "x" * 200


def test_literal_no_deja_enlaces_ni_imagenes():
    assert literal("![a](https://b.c)") == r"\!\[a\]\(https\://b\.c\)"
    assert literal("Aceite de oliva, 5 l") == "Aceite de oliva, 5 l"


def test_un_nombre_no_lleva_signos_de_formato():
    assert nombre_propio("[Frutas](https://x.y) *Sol* S.L.") == "Frutas (https //x.y) Sol S.L."
    assert nombre_propio("Panadería Ñ & Cía. 24-7") == "Panadería Ñ & Cía. 24-7"


@pytest.mark.parametrize("texto", ['=HYPERLINK("https://x")', "+1", "-2+3", "@SUM(A1)", " =1"])
def test_una_formula_llega_a_la_hoja_como_texto(texto):
    assert celda(texto) == "'" + texto
    fila = dict(producto_id=1, producto=texto, categoria="x", unidad_base="kg", proveedor_id=1, proveedor="P",
                fecha=pd.Timestamp("2026-01-01"), precio=-1.5, oferta=False, documento_id=1, numero=None, foto_url=None)
    csv = csv_compras(pd.DataFrame([fila])).decode("utf-8-sig")
    assert "'" + texto.replace('"', '""') in csv
    assert ";-1,5;" in csv                                 # un número negativo sigue siendo un número


def test_el_documento_se_limpia_venga_de_donde_venga():
    ln = LineaLeida(descripcion="a\x00b\nc", cantidad=1e12, precio_unitario=float("nan"), descuento_pct=1000,
                    importe=float("inf"))
    assert ln.descripcion == "a b c"
    assert (ln.cantidad, ln.precio_unitario, ln.descuento_pct, ln.importe) == (0.0, None, None, None)
    assert LineaLeida(descripcion="abono", cantidad=-2, importe=-3.5).importe == -3.5


def test_una_cifra_imposible_en_el_formulario_bloquea_en_vez_de_borrarse():
    fila = {"descripcion": "Tomate", "cantidad": 2.0, "precio_unitario": 1e12, "descuento_pct": 10.0}
    lineas, avisos = lineas_desde_filas([fila])
    assert lineas[0].precio_unitario is None
    assert [(a.nivel, a.mensaje[:6]) for a in avisos] == [("error", "Precio")]
    assert lineas_desde_filas([{**fila, "precio_unitario": 1.2}])[1] == []


def test_un_nombre_con_saltos_no_anade_lineas_al_pedido():
    m = redactar("Prov\nUno", "a@b.es", date(2026, 12, 28), [("Tomate\n- 50 cajas · Aceite", 2, "kg")])
    assert [x for x in m.cuerpo.splitlines() if x.startswith("- ")] == ["- 2 kg · Tomate - 50 cajas · Aceite"]
    assert m.saludo == "Hola, Prov Uno:"


@pytest.mark.parametrize("texto, motivo, error", [
    ('{"tipo": "F"', "max_tokens", "respuesta cortada por max_tokens"),
    ('{"tipo": "F"', "end_turn", "salida sin estructura válida"),
    ("", "refusal", "rechazo del modelo")])
def test_una_lectura_que_no_sirve_tambien_anota_lo_que_costo(texto, motivo, error):
    respuesta = SimpleNamespace(content=[SimpleNamespace(type="text", text=texto)], stop_reason=motivo,
                                usage=SimpleNamespace(input_tokens=2000, output_tokens=16000))
    cliente = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: respuesta))
    lec = leer_documento(facturas.DIR_DOCS / "imagenes" / "doc01.jpg", "claude-haiku-5-5", cliente)
    assert lec.documento is None and lec.error == error and lec.coste_usd > 0.008


def test_se_pide_la_misma_estructura_que_se_comprueba():
    pedido = {}
    cliente = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: pedido.update(kw) or 1 / 0))
    leer_documento(facturas.DIR_DOCS / "imagenes" / "doc01.jpg", "claude-haiku-5-5", cliente, esfuerzo="low")
    salida = pedido["output_config"]
    assert salida["effort"] == "low" and salida["format"]["type"] == "json_schema"
    assert set(salida["format"]["schema"]["properties"]) == set(DocumentoLeido.model_fields)
