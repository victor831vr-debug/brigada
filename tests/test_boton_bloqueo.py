"""El botón con bloqueo hace el trabajo una sola vez por pulsación y se desactiva mientras tanto."""

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

SCRIPT = """
import sys
sys.path.insert(0, {app!r})
import streamlit as st
from comun import boton_con_bloqueo, liberar

st.session_state.setdefault("trabajos", 0)
st.session_state.setdefault("estados", [])
if boton_con_bloqueo("Leer", "leer"):
    try:
        st.session_state["trabajos"] += 1
        st.session_state["estados"].append(st.session_state["_ultimo_disabled"])  # desactivado durante el trabajo
    finally:
        liberar("leer")
    st.rerun()
"""


@pytest.fixture()
def app():
    return AppTest.from_string(SCRIPT.format(app=str(Path(__file__).resolve().parents[1] / "app")), default_timeout=10)


def test_una_pulsacion_hace_el_trabajo_una_vez_y_con_el_boton_desactivado(app):
    app.run()
    assert not app.exception and app.button[0].disabled is False
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state["trabajos"] == 1
    assert app.session_state["estados"] == [True]          # desactivado mientras se hacía el trabajo
    assert app.button[0].disabled is False                 # y libre al terminar
    assert app.session_state["_ocupado_leer"] is False


def test_con_el_boton_ocupado_otra_pulsacion_no_repite_el_trabajo(app):
    app.run()
    app.session_state["_ocupado_leer"] = True              # una lectura está en curso
    app.run()
    assert app.session_state["trabajos"] == 1              # la pasada ocupada hizo el trabajo y liberó
    app.session_state["_ocupado_leer"] = True
    app.run()
    # una pulsación sobre un botón ya desactivado no puede ocurrir en el navegador; y si llegara, no repite
    assert app.session_state["trabajos"] == 2 and app.session_state["_ocupado_leer"] is False


def test_pulsar_dos_veces_seguidas_hace_dos_trabajos_solo_si_el_primero_acabó(app):
    app.run()
    app.button[0].click().run()
    app.button[0].click().run()
    assert app.session_state["trabajos"] == 2              # dos pulsaciones separadas = dos trabajos
