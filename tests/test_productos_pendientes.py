"""Crear de una vez los productos de lo que ya está aprobado."""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.db.semilla import generar_sql
from comanda.precios import pendientes

RAIZ = Path(__file__).resolve().parents[1]
URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
con_base = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")


@pytest.mark.parametrize(("descripcion", "unidad", "nombre", "base", "categoria"), [
    ("HUEVO CAT. L 30UD CJA", "caja", "huevo l", "ud", "lácteos"),
    ("Aguacate Hass", "kg", "aguacate hass", "kg", "fruta y verdura"),
    ("Leche entera brik 6x1 L", "caja", "leche entera brik", "l", "lácteos"),
    ("Portes", "", "portes", "ud", "sin categoría"),
])
def test_la_propuesta_sale_del_texto_de_la_linea(descripcion, unidad, nombre, base, categoria):
    assert pendientes.nombre_sugerido(descripcion) == nombre
    assert pendientes.unidad_sugerida(unidad, descripcion) == base
    assert pendientes.categoria_sugerida(nombre) == categoria


@pytest.fixture()
def conn():
    """Los datos ficticios sin ningún producto, como recién aprobados sin emparejar."""
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((RAIZ / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
        c.execute("update linea set producto_id = null, factor_a_base = null")
        for tabla in ("receta_ingrediente", "producto_proveedor", "producto"):
            c.execute(f"delete from {tabla}")
        yield c


def _sin_producto(c):
    return c.execute("select count(*) as n from linea where producto_id is null").fetchone()["n"]


@con_base
def test_se_crean_juntos_y_quedan_recordados(conn):
    lista = pendientes.listar(conn)
    antes = _sin_producto(conn)
    elegidos = [pendientes.Confirmado(p, p.nombre, p.categoria, p.unidad_base, p.factor or 1.0) for p in lista
                if len({q.unidad_base for q in lista if q.nombre == p.nombre}) == 1]
    n, saltados = pendientes.crear(conn, elegidos)
    assert n > 0 and not saltados and _sin_producto(conn) == antes - n
    assert conn.execute("select count(*) as n from producto_proveedor").fetchone()["n"] > 0
    assert len(pendientes.listar(conn)) == len(lista) - len(elegidos)


@con_base
def test_lo_completo_se_crea_y_lo_que_no_queda_pendiente(conn):
    a, b = pendientes.listar(conn)[:2]
    _, saltados = pendientes.crear(conn, [pendientes.Confirmado(a, "uno", "despensa", "ud", 1.0),
                                          pendientes.Confirmado(b, "dos", "despensa", "ud", None)])
    assert saltados == [(b, "falta cuánto trae")]
    assert [f["nombre"] for f in conn.execute("select nombre from producto").fetchall()] == ["uno"]
    assert b.clave in {p.clave for p in pendientes.listar(conn)}


@con_base
def test_desde_fichas_se_crean_y_se_anade_uno_a_mano(conn, monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(RAIZ / "app"))
    app = AppTest.from_file(str(RAIZ / "app" / "pantallas" / "5_Pedidos.py"), default_timeout=60)
    app.session_state["_autenticado"] = True
    app.run()
    app.radio[0].set_value("Mis datos").run()
    assert not app.exception
    antes = _sin_producto(conn)
    next(b for b in app.button if b.label == "Crear los marcados").click().run()
    assert not app.exception and not app.error, [e.value for e in app.error]
    assert _sin_producto(conn) < antes
    next(t for t in app.text_input if t.label == "Nombre del producto").set_value("sal en escamas")
    next(b for b in app.button if b.label == "Añadir").click().run()
    assert conn.execute("select 1 from producto where nombre = 'sal en escamas'").fetchone()
