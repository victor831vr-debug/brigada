"""Un albarán y su factura cuentan una sola vez, y lo comprado no cambia después."""

import os
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from comanda.captura import enlaces
from comanda.captura import repositorio as repo
from comanda.compras.repositorio import _movimientos
from comanda.lector.extraer import Lectura
from comanda.modelos import DocumentoLeido
from comanda.precios import repositorio as precios
from comanda.precios.emparejar import Emparejamiento

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
con_base = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
DB = Path(__file__).resolve().parents[1] / "comanda" / "db"


def linea(descripcion, cantidad):
    return {"descripcion": descripcion, "cantidad": cantidad}


def albaran(id_, dia, *lineas, numero=None):
    return {"id": id_, "numero": numero or f"A-{id_}", "fecha": date(2026, 12, dia), "lineas": list(lineas)}


def test_si_la_factura_cita_numeros_mandan_ellos():
    docs = [albaran(1, 1, linea("Tomate", 10), numero="ALB-0012"), albaran(2, 2, linea("Tomate", 10), numero="13")]
    citados = enlaces.referencias(["12"], [{"albaran_numero": None}])
    assert enlaces.proponer(date(2026, 12, 31), citados, [linea("Tomate", 10)], docs) == [1]


def test_sin_numeros_se_mira_que_todas_sus_lineas_esten_y_no_se_usan_dos_veces():
    factura = [linea("Tomate", 10), linea("Aceite", 2)]
    docs = [albaran(1, 1, linea("TOMATE", 10)), albaran(2, 2, linea("Tomate", 10)),
            albaran(3, 3, linea("Aceite", 2), linea("Sal", 1)), albaran(4, 30, linea("Aceite", 2)), albaran(5, 1)]
    assert enlaces.proponer(date(2026, 12, 5), frozenset(), factura, docs) == [1]


def test_una_factura_ya_enlazada_no_se_ofrece_para_otro_albaran_igual():
    factura = {"fecha": date(2026, 12, 5), "citados": [], "lineas": [linea("Tomate", 10)], "enlazadas": []}
    assert enlaces.incluye(factura, albaran(1, 1, linea("Tomate", 10)))
    assert not enlaces.incluye({**factura, "enlazadas": [linea("Tomate", 10)]}, albaran(2, 2, linea("Tomate", 10)))


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((DB / "schema.sql").read_text(encoding="utf-8"))
        yield c


@pytest.fixture()
def compra(conn):
    prov = repo.crear_proveedor(conn, "Prov Uno", "B1")
    ids = {n: precios.crear_producto(conn, n, "x", u) for n, u in (("Tomate", "kg"), ("Leche", "l"), ("Huevo", "ud"))}

    def _compra(tipo, numero, dia, *lineas, **enlace):
        """`lineas`: (producto, cantidad, precio, factor)."""
        doc = DocumentoLeido(tipo=tipo, proveedor_nombre="Prov Uno", numero=numero, fecha=dia, lineas=[
            {"descripcion": p, "cantidad": c, "unidad": "ud", "precio_unitario": e} for p, c, e, _ in lineas])
        i = repo.crear_captura(conn, foto_ruta="/x.jpg", foto_sha256=numero)
        repo.guardar_lectura(conn, i, Lectura(doc, "claude-haiku-5-5", 1, 1, 1.0, 0.0), "haiku")
        with conn.transaction():
            repo.aprobar(conn, i, doc, prov, emparejamientos={
                n: Emparejamiento(ids[p], "ud", f) for n, (p, _, _, f) in enumerate(lineas, start=1)}, **enlace)
        return i
    _compra.prov, _compra.ids = prov, ids
    return _compra


def recibido(conn, producto):
    return [m.cantidad / 1000 for m in _movimientos(conn, date(2026, 1, 1), date(2026, 12, 31))
            if m.producto == producto]


def precios_de(conn, compra, producto):
    return [o.precio for o in precios.historial(conn, compra.ids[producto], compra.prov)]


@con_base
@pytest.mark.parametrize("primero", ["albaran", "factura"])
def test_albaran_y_factura_enlazados_cuentan_una_vez(conn, compra, primero):
    tomate = ("Tomate", 10, 1.5, 1)
    if primero == "albaran":
        a = compra("A", "A-1", "2026-12-01", tomate)
        assert [x["id"] for x in repo.albaranes_sueltos(conn, compra.prov, date(2026, 12, 5))] == [a]
        compra("F", "F-1", "2026-12-05", tomate, albaranes=[a])
    else:
        f = compra("F", "F-1", "2026-12-05", tomate)
        assert [x["id"] for x in repo.facturas_posibles(conn, compra.prov, date(2026, 12, 1))] == [f]
        compra("A", "A-1", "2026-12-01", tomate, factura_id=f)
    assert recibido(conn, "Tomate") == [10] and precios_de(conn, compra, "Tomate") == [1.5]
    assert repo.albaranes_sueltos(conn, compra.prov, date(2026, 12, 5)) == []


@con_base
def test_lo_que_no_trae_el_albaran_lo_pone_la_factura(conn, compra):
    a = compra("A", "A-1", "2026-12-01", ("Tomate", 10, None, 1))             # sin valorar
    compra("F", "F-1", "2026-12-05", ("Tomate", 10, 1.5, 1), ("Leche", 6, 1.0, 1), albaranes=[a])
    assert recibido(conn, "Tomate") == [10] and precios_de(conn, compra, "Tomate") == [1.5]
    assert recibido(conn, "Leche") == [6] and precios_de(conn, compra, "Leche") == [1.0]


@con_base
def test_no_se_enlaza_lo_que_ya_tiene_factura_y_no_se_guarda_nada(conn, compra):
    tomate = ("Tomate", 10, 1.5, 1)
    a = compra("A", "A-1", "2026-12-01", tomate)
    compra("F", "F-1", "2026-12-05", tomate, albaranes=[a])
    with pytest.raises(repo.EnlaceNoPosible):
        compra("F", "F-2", "2026-12-06", tomate, albaranes=[a])
    assert conn.execute("select estado from documento_compra where numero = 'F-2'").fetchone()["estado"] == "pendiente"


@con_base
def test_cambiar_el_formato_no_reescribe_lo_ya_comprado(conn, compra):
    compra("A", "A-1", "2026-12-01", ("Leche", 1, 6.0, 6))
    compra("A", "A-2", "2026-12-10", ("Leche", 1, 12.0, 12))
    assert precios_de(conn, compra, "Leche") == [1.0, 1.0] and recibido(conn, "Leche") == [6, 12]


@con_base
def test_un_precio_sospechoso_no_tapa_la_siguiente_subida(conn, compra):
    for n, (dia, precio) in enumerate([("2026-08-01", 0.2), ("2026-08-15", 0.2), ("2026-12-05", 2.4)]):
        compra("A", f"A-{n}", dia, ("Huevo", 30, precio, 1))
    alertas = precios.alertas_previas(conn, 999, compra.prov, date(2026, 12, 10), {1: (compra.ids["Huevo"], 0.3)})
    assert [a.nivel for a in alertas[1]] == ["critico"]


@con_base
def test_un_abono_resta_y_no_es_un_precio(conn, compra):
    compra("A", "A-1", "2026-12-01", ("Tomate", 10, 1.5, 1))
    compra("F", "R-1", "2026-12-02", ("Tomate", -4, 1.2, 1))
    assert recibido(conn, "Tomate") == [10, -4] and precios_de(conn, compra, "Tomate") == [1.5]


@con_base
def test_la_migracion_012_rellena_lo_anterior_y_se_puede_repetir(conn, compra):
    compra("A", "A-1", "2026-12-01", ("Leche", 1, 6.0, 6))
    vista = "select pg_get_viewdef('precio_compra'::regclass) as v"
    nueva = conn.execute(vista).fetchone()
    conn.execute("drop view precio_compra, pedido_documento")                 # como estaba antes: sin factor en la línea
    conn.execute("alter table linea drop column factor_a_base")
    conn.execute((DB / "migraciones" / "007_alertas_y_ofertas.sql").read_text(encoding="utf-8"))
    sql = (DB / "migraciones" / "012_factor_por_linea.sql").read_text(encoding="utf-8")
    conn.execute(sql)
    assert float(conn.execute("select factor_a_base from linea").fetchone()["factor_a_base"]) == 6
    conn.execute("update producto_proveedor set factor_a_base = 12")
    conn.execute(sql)
    assert precios_de(conn, compra, "Leche") == [1.0]
    assert conn.execute(vista).fetchone() == nueva
    assert conn.execute("select reloptions from pg_class where relname = 'precio_compra'").fetchone()[
        "reloptions"] == ["security_invoker=true"]
