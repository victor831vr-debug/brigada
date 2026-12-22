"""Pedidos y existencias contra un Postgres real. Se salta sin COMANDA_TEST_DATABASE_URL (borra la base)."""

import os
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from comanda.compras import repositorio as repo
from comanda.compras.propuesta import proponer
from comanda.db.semilla import generar_sql

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
DB = Path(__file__).resolve().parents[1] / "comanda" / "db"
HUERTA = "Huerta Valle Claro S.L."


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((DB / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
        c.execute("update producto set vida_util_dias = 5, maximo_almacen = 25, consumo_semana = 34 "
                  "where nombre = 'aguacate'")
        c.execute("update linea set cantidad = cantidad * 20 "
                  "where producto_id = (select id from producto where nombre = 'aguacate')")
    with psycopg.connect(URL, row_factory=dict_row) as c:
        yield c


@pytest.fixture()
def fuente(conn):
    ultima = conn.execute("select max(pc.fecha) as f from precio_compra pc join producto p on p.id = pc.producto_id "
                          "where p.nombre = 'aguacate'").fetchone()["f"]
    jueves = ultima + timedelta(days=(3 - ultima.weekday()) % 7)
    f = repo.FuenteReal(conn, jueves)
    f.confirmar({"aguacate": 3000}, "correccion")
    return f


def _propuesta(f):
    return proponer(f.estado, HUERTA, f.unidades)


def test_la_migracion_se_puede_repetir_y_deja_lo_mismo_que_el_esquema(conn):
    columnas = ("select table_name, column_name, data_type, is_nullable from information_schema.columns "
                "where table_schema = 'public' order by 1, 2")
    antes = conn.execute(columnas).fetchall()
    conn.commit()
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop table dia_especial, existencia_confirmada; drop index pedido_vivo_unico")
        c.execute("alter table producto drop vida_util_dias, drop maximo_almacen, drop consumo_semana, "
                  "drop coste_de_faltar")
        c.execute("alter table pedido_linea drop producto_proveedor_id, drop cantidad_propuesta, drop motivo")
        for _ in range(2):
            c.execute((DB / "migraciones" / "008_pedidos.sql").read_text(encoding="utf-8"))
    assert conn.execute(columnas).fetchall() == antes


def test_solo_se_calcula_lo_que_tiene_ficha_y_el_resto_se_dice(fuente):
    assert list(fuente.estado.local.productos) == ["aguacate"]
    assert "tomate" in fuente.sin_ficha and "aguacate" not in fuente.sin_ficha
    assert fuente.estado.hay("aguacate") == 3000
    linea = _propuesta(fuente).lineas[0]
    assert linea.producto == "aguacate" and linea.formatos > 0


def test_aprobar_guarda_lo_propuesto_y_lo_decidido_una_sola_vez(conn, fuente):
    p = _propuesta(fuente)
    propuesto = p.lineas[0].formatos
    primero = fuente.aprobar(fuente.estado, p, {"aguacate": propuesto - 2})
    assert fuente.aprobar(fuente.estado, p, {"aguacate": propuesto}) == primero
    pedidos = conn.execute("select * from pedido").fetchall()
    assert [x["estado"] for x in pedidos] == ["aprobado"]
    linea = conn.execute("select * from pedido_linea").fetchone()
    assert (int(linea["cantidad"]), int(linea["cantidad_propuesta"])) == (propuesto - 2, propuesto)
    decision = conn.execute("select * from aprobacion where tipo = 'pedido'").fetchone()
    assert decision["estado"] == "editado" and decision["propuesta"]["lineas"][0]["formatos"] == propuesto
    assert fuente.pedido(HUERTA, p.entrega.real).lineas == {"aguacate": propuesto - 2}


def test_lo_aprobado_cuenta_como_de_camino_y_anular_lo_devuelve(conn, fuente):
    p = _propuesta(fuente)
    pid = fuente.aprobar(fuente.estado, p, {"aguacate": p.lineas[0].formatos})
    assert _propuesta(fuente).lineas == ()
    fuente.anular(pid)
    assert fuente.pedido(HUERTA, p.entrega.real) is None
    assert _propuesta(fuente).lineas[0].formatos == p.lineas[0].formatos
    assert fuente.aprobar(fuente.estado, p, {"aguacate": 5}) != pid


def test_descartar_no_vuelve_a_proponer_hasta_que_se_cambia(fuente):
    p = _propuesta(fuente)
    fuente.descartar(p, "no hace falta")
    guardado = fuente.pedido(HUERTA, p.entrega.real)
    assert guardado.estado == "descartado"
    fuente.anular(guardado.id)
    assert fuente.pedido(HUERTA, p.entrega.real) is None


def test_un_pedido_vacio_no_se_aprueba(fuente):
    with pytest.raises(ValueError):
        fuente.aprobar(fuente.estado, _propuesta(fuente), {"aguacate": 0})


def test_el_conteo_guarda_lo_que_se_estimaba(conn, fuente):
    conteos = fuente.confirmar({"aguacate": 7000}, "conteo")
    assert (conteos[0].contado, conteos[0].estimado) == (7000, 3000)
    fila = conn.execute("select * from existencia_confirmada order by id desc limit 1").fetchone()
    assert (float(fila["cantidad"]), float(fila["estimada"]), fila["origen"]) == (7.0, 3.0, "conteo")
    assert fuente.estado.hay("aguacate") == 7000


def test_avisa_si_las_compras_no_cuadran_con_la_ficha(conn, fuente):
    assert fuente.estado.consumos_dudosos() == []
    conn.execute("update producto set consumo_semana = 500 where nombre = 'aguacate'")
    fuente.recargar()
    producto, aprendido, escrito = fuente.estado.consumos_dudosos()[0]
    assert producto == "aguacate" and escrito == 500_000 and aprendido < 250_000


def test_festivos_y_fichas(conn, fuente):
    viernes = fuente.hoy + timedelta(days=1)
    lunes = viernes + timedelta(days=3)
    repo.guardar_dia_especial(conn, lunes, "festivo", "Fiesta local")
    fuente.recargar()
    assert _propuesta(fuente).siguiente.real == lunes + timedelta(days=2)
    repo.borrar_dia_especial(conn, lunes)
    assert repo.dias_especiales(conn, date(2000, 1, 1)) == []
    huerta = next(r for r in repo.fichas_proveedor(conn) if r["nombre"] == HUERTA)
    repo.guardar_ficha_proveedor(conn, huerta["id"], ["viernes", "lunes"], 40)
    fuente.recargar()
    assert fuente.estado.local.proveedores[HUERTA].dias_reparto == ("lunes", "viernes")
    with pytest.raises(ValueError):
        repo.guardar_ficha_proveedor(conn, huerta["id"], ["lunez"], 0)
