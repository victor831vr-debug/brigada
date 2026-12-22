"""Entrada con PIN, tope de gasto y conexión cifrada."""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.acceso import PuertaPin
from comanda.almacen.fotos import AlmacenLocal
from comanda.captura import repositorio as repo
from comanda.captura import servicio
from comanda.db import conexion
from comanda.lector.extraer import Lectura
from comanda.sinteticos import facturas

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
RAIZ = Path(__file__).resolve().parents[1]


class Reloj:
    ahora = 1000.0

    def __call__(self):
        return self.ahora


def test_cinco_fallos_cierran_y_ni_el_bueno_entra_hasta_que_pasa_la_espera():
    reloj = Reloj()
    puerta = PuertaPin(reloj)
    assert [puerta.probar("0", "123456") for _ in range(5)] == [False] * 5
    assert puerta.espera() == 60 and not puerta.probar("123456", "123456")
    reloj.ahora += 60
    assert puerta.probar("123456", "123456") and puerta.espera() == 0
    assert not puerta.probar("0", "123456") and puerta.espera() == 0        # acertar pone la cuenta a cero


def test_cada_fallo_mas_dobla_la_espera_hasta_una_hora():
    reloj = Reloj()
    puerta, esperas = PuertaPin(reloj), []
    for _ in range(14):
        puerta.probar("ñ", "123456")
        esperas.append(puerta.espera())
        reloj.ahora += puerta.espera()
    assert esperas[3:8] == [0, 60, 120, 240, 480] and esperas[-1] == 3600


def test_abrir_otra_pestana_no_da_mas_intentos(monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.syspath_prepend(str(RAIZ / "app"))
    import comun

    comun._puerta.clear()

    def probar(pin):
        a = AppTest.from_file(str(RAIZ / "app" / "pantallas" / "5_Pedidos.py"), default_timeout=30).run()
        a.text_input[0].set_value(pin)
        return a.button[0].click().run()

    for _ in range(5):
        a = probar("000000")
    assert "Demasiados intentos" in a.error[0].value
    a = probar("123456")
    assert "Demasiados intentos" in a.error[0].value and "_autenticado" not in a.session_state
    comun._puerta.clear()
    a = probar("123456")
    assert not a.exception and a.session_state["_autenticado"] and a.title[0].value.endswith("Pedidos")


@pytest.mark.parametrize("url, sslmode", [
    ("postgresql://u:p@db.example.com:5432/postgres", "require"),
    ("postgresql://u:p@db.example.com:5432/postgres?sslmode=verify-full", "verify-full"),
    ("host=db.example.com dbname=x user=u", "require"),
    ("postgresql://u:p@localhost:5432/x", None),
    ("postgresql:///x", None)])
def test_fuera_de_este_equipo_la_conexion_va_cifrada(monkeypatch, url, sslmode):
    visto = {}
    monkeypatch.setattr(conexion.psycopg, "connect", lambda **kw: visto.update(kw))
    conexion.conectar(url)
    assert visto.get("sslmode") == sslmode


@pytest.mark.parametrize("valor, tope", [("", 1.0), ("0,5", 0.5), ("0", 0.0), ("mucho", 1.0), ("-3", 1.0),
                                         ("nan", 1.0)])
def test_tope_de_gasto_configurable(monkeypatch, valor, tope):
    monkeypatch.setenv("COMANDA_TOPE_DIA_USD", valor)
    assert servicio.tope_dia_usd() == tope


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_al_llegar_al_tope_se_guarda_la_foto_y_no_se_llama_al_modelo(tmp_path, monkeypatch):
    monkeypatch.setenv("COMANDA_TOPE_DIA_USD", "0.02")
    llamadas = []

    class Caro:
        def leer(self, *_):
            llamadas.append(1)
            return Lectura(None, "claude-sonnet-5-5", 1, 1, 1.0, 0.015, error="ilegible")

    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((RAIZ / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
    with psycopg.connect(URL, row_factory=dict_row) as c:
        ids = [servicio.registrar_foto(c, facturas.DIR_DOCS / "imagenes" / "doc01.jpg", Caro(),
                                       AlmacenLocal(tmp_path / "fotos"), dir_trabajo=tmp_path) for _ in range(3)]
        assert len(llamadas) == 2
        ultimo = repo.cargar(c, ids[-1])
        assert ultimo["estado"] == "pendiente" and Path(ultimo["foto_ruta"]).exists()
        assert "tope de gasto" in ultimo["intentos"][-1]["error"]
        assert "tope de gasto" in servicio.releer(c, ids[0], Caro(), "sonnet", tmp_path).error
        assert len(llamadas) == 2
        c.execute("update lectura_intento set creado_en = now() - interval '2 days'")
        servicio.releer(c, ids[0], Caro(), "sonnet", tmp_path)
        assert len(llamadas) == 3
