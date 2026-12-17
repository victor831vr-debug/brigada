"""Carga el esquema y los datos ficticios en un Postgres real.

Se salta si no hay COMANDA_TEST_DATABASE_URL. Usa una base vacía: la borra y la rellena.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from comanda.db.semilla import generar_sql

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL or not shutil.which("psql"),
                                reason="sin COMANDA_TEST_DATABASE_URL o sin psql")
ESQUEMA = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"


def psql(sql: str) -> str:
    r = subprocess.run(["psql", URL, "-v", "ON_ERROR_STOP=1", "-qAt", "-c", sql],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def test_esquema_y_cruces(tmp_path):
    psql("drop schema public cascade; create schema public;")
    semilla = tmp_path / "semilla.sql"
    semilla.write_text(generar_sql(), encoding="utf-8")
    subprocess.run(["psql", URL, "-v", "ON_ERROR_STOP=1", "-q", "-f", str(ESQUEMA),
                    "-f", str(semilla)], check=True, capture_output=True)

    assert psql("select count(*) from documento_compra") == "20"
    assert psql("select count(*) from linea where producto_id is null") == "0"
    # Lácteos: albaranes valorados, el importe cuadra.
    assert psql("select diferencia from cruce_factura_albaranes "
                "where factura_numero = 'FM-2026/0011'") == "0.00"
    # Obrador: albaranes sin valorar, se cruza por cantidades.
    assert psql("select sum(abs(diferencia)) from cruce_factura_albaranes_cantidades") == "0.000"
    # Un albarán no puede apuntar a otro albarán ni una factura tener factura.
    with pytest.raises(subprocess.CalledProcessError):
        psql("update documento_compra set factura_id = 1 where tipo = 'F' and id = 11")
