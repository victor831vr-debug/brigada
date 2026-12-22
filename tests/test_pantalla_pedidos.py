"""Recorrido por la pantalla Pedidos con el restaurante ficticio, y con la base si la hay."""

import os
from pathlib import Path

import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from comanda.db.semilla import generar_sql

PANTALLA = Path(__file__).resolve().parents[1] / "app" / "pages" / "5_Pedidos.py"


@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(PANTALLA.parents[1]))
    a = AppTest.from_file(str(PANTALLA), default_timeout=30)
    a.session_state["_autenticado"] = True
    a.run()
    assert not a.exception
    return a


def boton(app, etiqueta, n=0):
    return [b for b in app.button if b.label == etiqueta][n]


def test_una_linea_por_encima_de_lo_habitual_bloquea_hasta_confirmarla(app):
    assert boton(app, "Aprobar pedido").disabled
    aparte = next(c for c in app.checkbox if "cebolla" in c.label)
    aparte.check().run()
    assert not boton(app, "Aprobar pedido").disabled


def test_aprobar_ensena_el_borrador_y_cambiar_quita_la_aprobacion(app):
    n = len([b for b in app.button if b.label == "Aprobar pedido"])
    boton(app, "Aprobar pedido", n - 1).click().run()                  # el obrador, sin líneas altas
    assert not app.exception
    assert "Hogaza masa madre" in app.code[0].value
    assert any("No se ha enviado nada" in s.value for s in app.success)
    boton(app, "Cambiar").click().run()
    assert not app.code
    assert len([b for b in app.button if b.label == "Aprobar pedido"]) == n


def test_queda_poco_abre_el_pedido_de_ese_proveedor(app):
    app.selectbox[1].select("huevo").run()
    boton(app, "Preparar el pedido").click().run()
    assert not app.exception
    assert any("Borrador listo en Pedidos: huevo" in s.value for s in app.success)
    assert "Distribuciones Almacén Central S.L." in [s.value for s in app.subheader]


def test_el_conteo_no_ensena_la_estimacion_hasta_guardar(app):
    assert not app.dataframe
    aguacate = next(n for n in app.number_input if n.label == "Aguacate (kg)")
    assert aguacate.value is None
    aguacate.set_value(2.0)
    boton(app, "Guardar conteo").click().run()
    assert not app.exception
    assert app.dataframe[0].value["Producto"].tolist() == ["Aguacate"]


@pytest.mark.skipif(not os.environ.get("COMANDA_TEST_DATABASE_URL"), reason="sin COMANDA_TEST_DATABASE_URL")
def test_con_datos_propios_explica_que_falta_y_guarda_el_conteo(app, monkeypatch):
    url = os.environ["COMANDA_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((PANTALLA.parents[2] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        app.radio[0].set_value("Mis datos").run()
        assert not app.exception
        assert any("Todavía no hay nada que calcular" in i.value for i in app.info)
        c.execute(generar_sql())
        c.execute("update producto set vida_util_dias = 5, maximo_almacen = 25, consumo_semana = 34 "
                  "where nombre = 'aguacate'")
        app.run()
        assert not app.exception
        assert any("ningún festivo apuntado" in i.value for i in app.info)
        next(n for n in app.number_input if n.label == "Aguacate (kg)").set_value(2.0)
        boton(app, "Guardar conteo").click().run()
        assert not app.exception
        assert c.execute("select cantidad::float, origen from existencia_confirmada").fetchall() == [(2.0, "conteo")]
