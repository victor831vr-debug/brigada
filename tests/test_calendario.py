"""Los festivos y los días especiales del calendario, con fechas inventadas."""

import os
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.compras import dias

RAIZ = Path(__file__).resolve().parents[1]
URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
con_base = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
LUNES, MARTES, MIERCOLES = date(2030, 3, 4), date(2030, 3, 5), date(2030, 3, 6)


def test_el_archivo_de_festivos_se_lee_y_lo_raro_se_rechaza():
    texto = "\ufefffecha,nombre\r\n2030-03-05,Fiesta inventada\r\n\r\n2030-03-04,\n"
    assert dias.leer_festivos(texto) == [(LUNES, "Festivo"), (MARTES, "Fiesta inventada")]
    malos = ("", "dia,cosa\n2030-03-05,x", "fecha,nombre\n05/03/2030,x", "fecha,nombre\n2030-03-05", "fecha,nombre")
    for malo in malos:
        with pytest.raises(ValueError):
            dias.leer_festivos(malo)


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((RAIZ / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        yield c


def _todo(c):
    return {m["fecha"]: (m["tipo"], m["extra_pct"], m["nombre"]) for m in dias.marcas(c)}


@con_base
def test_un_festivo_sigue_siendolo_con_tanto_por_ciento_y_quitar_lo_mio_no_lo_borra(conn):
    dias.marcar(conn, LUNES, MARTES, 20, "Feria")
    dias.cargar_festivos(conn, [(MARTES, "Fiesta inventada")])
    assert _todo(conn) == {LUNES: ("especial", 20.0, "Feria"), MARTES: ("festivo", 20.0, "Fiesta inventada")}
    dias.marcar(conn, MARTES, MIERCOLES, -10, "")
    assert _todo(conn)[MARTES] == ("festivo", -10.0, "Fiesta inventada")
    assert _todo(conn)[MIERCOLES] == ("especial", -10.0, "Día especial")
    dias.quitar(conn, LUNES, MIERCOLES)
    assert _todo(conn) == {MARTES: ("festivo", 0.0, "Fiesta inventada")}
    dias.quitar_festivos(conn, LUNES, MIERCOLES)
    assert _todo(conn) == {}


@con_base
def test_cerrado_se_mantiene_al_volver_a_cargar_y_se_limita_lo_que_llega(conn):
    dias.cerrar(conn, LUNES, LUNES, "")
    dias.cargar_festivos(conn, [(LUNES, "Fiesta inventada")])
    assert _todo(conn)[LUNES] == ("cerrado", 0.0, "Fiesta inventada")
    for args in ((LUNES, date(2030, 12, 1), 10), (MARTES, LUNES, 10), (LUNES, LUNES, 500), (LUNES, LUNES, -100)):
        with pytest.raises(ValueError):
            dias.marcar(conn, *args, "")


@con_base
def test_la_pantalla_abre_y_pide_los_festivos(conn, monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.syspath_prepend(str(RAIZ / "app"))
    app = AppTest.from_file(str(RAIZ / "app" / "pantallas" / "6_Calendario.py"), default_timeout=30)
    app.session_state["_autenticado"] = True
    app.run()
    assert not app.exception and any("ningún festivo" in i.value for i in app.info)


@con_base
def test_varias_notas_en_un_dia_y_se_quitan_de_una_en_una(conn):
    dias.anotar(conn, LUNES, MARTES, "  Viene un grupo\n ")
    dias.anotar(conn, LUNES, LUNES, "Obra en la calle")
    assert [(n["fecha"], n["texto"]) for n in dias.notas(conn)] == [
        (LUNES, "Viene un grupo"), (LUNES, "Obra en la calle"), (MARTES, "Viene un grupo")]
    dias.quitar_nota(conn, dias.notas(conn)[0]["id"])
    assert len(dias.notas(conn)) == 2 and _todo(conn) == {}
    with pytest.raises(ValueError):
        dias.anotar(conn, LUNES, LUNES, "   ")


@con_base
def test_la_migracion_de_las_notas_se_puede_repetir(conn):
    sql = (RAIZ / "comanda" / "db" / "migraciones" / "019_notas_del_dia.sql").read_text(encoding="utf-8")
    conn.execute("drop table dia_nota")
    conn.execute(sql)
    conn.execute(sql)
    dias.anotar(conn, LUNES, LUNES, "x")
