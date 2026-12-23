"""Las conexiones se reutilizan sin arrastrar nada de un uso al siguiente."""

import os

import psycopg
import pytest

from comanda.db.reserva import Reserva

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")


@pytest.fixture()
def reserva():
    abiertas = []

    def abrir():
        abiertas.append(psycopg.connect(URL))
        return abiertas[-1]

    yield Reserva(abrir), abiertas
    for c in abiertas:
        c.close()


def test_dos_usos_seguidos_comparten_conexion(reserva):
    r, abiertas = reserva
    for _ in range(2):
        with r.prestar() as conn:
            conn.execute("select 1")
    assert len(abiertas) == 1


def test_dos_usos_a_la_vez_no_comparten(reserva):
    r, abiertas = reserva
    with r.prestar() as una, r.prestar() as otra:
        assert una is not otra


def test_lo_que_queda_a_medias_se_deshace(reserva):
    r, _ = reserva
    with r.prestar() as conn:
        conn.execute("drop table if exists prueba_reserva")
        conn.execute("create table prueba_reserva (n int)")
    with pytest.raises(RuntimeError), r.prestar() as conn:
        conn.execute("insert into prueba_reserva values (1)")
        raise RuntimeError("corte")
    with r.prestar() as conn:
        assert conn.execute("select count(*) from prueba_reserva").fetchone()[0] == 0
        conn.execute("drop table prueba_reserva")


def test_una_conexion_cerrada_o_vieja_no_se_vuelve_a_usar(reserva):
    r, abiertas = reserva
    with r.prestar() as conn:
        conn.close()
    with r.prestar() as conn:
        conn.execute("select 1")
    with r.prestar(caduca=0) as conn:
        conn.execute("select 1")
    assert len(abiertas) == 3
