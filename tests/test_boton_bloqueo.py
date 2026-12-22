"""El botón con bloqueo hace el trabajo una sola vez por pulsación y se desactiva mientras tanto."""

import hashlib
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

VACIO = hashlib.sha256(b"None").hexdigest()

DECISION = """
import sys
sys.path.insert(0, {app!r})
import streamlit as st
from comun import boton_con_bloqueo, liberar

e = st.session_state
e.setdefault("hechos", [])
e["_pasada"] = e.get("_pasada", 0) + 1                     # en las pantallas lo hace configurar()
if e.get("corte") == e["_pasada"]:
    st.stop()                                              # sin conexión: no se llega al botón
if boton_con_bloqueo("Aprobar", "aprobar", disabled=e.get("errores", False), visto=e.get("visto", 0),
                     escrito=e.get("escrito", 0)):
    e["hechos"].append((e.get("visto", 0), e.get("escrito", 0)))
    liberar("aprobar")
    st.rerun()
"""


@pytest.fixture()
def decision():
    a = AppTest.from_string(DECISION.format(app=str(Path(__file__).resolve().parents[1] / "app")), default_timeout=10)
    return a.run()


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
    assert "_ocupado_leer" not in app.session_state


def test_con_el_boton_ocupado_otra_pulsacion_no_repite_el_trabajo(app):
    app.run()
    app.session_state["_ocupado_leer"] = (0, (VACIO, VACIO))   # una lectura está en curso
    # una pulsación sobre un botón ya desactivado no puede ocurrir en el navegador; y si llegara, no repite
    app.button[0].click().run()
    assert app.session_state["trabajos"] == 1 and "_ocupado_leer" not in app.session_state


def test_pulsar_dos_veces_seguidas_hace_dos_trabajos_solo_si_el_primero_acabó(app):
    app.run()
    app.button[0].click().run()
    app.button[0].click().run()
    assert app.session_state["trabajos"] == 2              # dos pulsaciones separadas = dos trabajos


def test_si_cambia_lo_que_se_veia_la_pulsacion_no_vale_y_se_puede_repetir(decision):
    decision.session_state["visto"] = "otra cosa"
    decision.button[0].click().run()
    assert decision.session_state["hechos"] == []
    assert "Míralo y vuelve a pulsar" in decision.warning[0].value
    decision.button[0].click().run()                       # ahora ya se ha visto lo nuevo
    assert decision.session_state["hechos"] == [("otra cosa", 0)]


def test_una_pulsacion_cortada_no_se_aplica_mas_tarde(decision):
    decision.session_state["corte"] = 3                    # la pasada 2 anota la pulsación; la 3 no llega al botón
    decision.button[0].click().run()
    decision.run()
    assert not decision.exception and decision.session_state["hechos"] == []
    assert decision.button[0].disabled is False


@pytest.mark.parametrize("cambio", [("errores", True), ("visto", 1), ("escrito", 1)])
def test_entre_la_pulsacion_y_el_trabajo_no_puede_cambiar_nada(decision, cambio):
    marca = (1, (hashlib.sha256(b"0").hexdigest(),) * 2)
    decision.session_state["_ocupado_aprobar"] = marca
    decision.session_state[cambio[0]] = cambio[1]
    decision.run()
    assert decision.session_state["hechos"] == [] and len(decision.warning) == 1
