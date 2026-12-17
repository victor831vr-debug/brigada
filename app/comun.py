"""Piezas compartidas por las pantallas: acceso con PIN, conexión, lector y almacén de fotos."""

from __future__ import annotations

import hmac
import os
import time
from pathlib import Path

import streamlit as st

from comanda.almacen.fotos import AlmacenFotos, AlmacenLocal
from comanda.captura.lectores import Lector, lector_por_defecto
from comanda.db.conexion import conectar

RAIZ_FOTOS = Path(os.environ.get("COMANDA_FOTOS", "fotos"))


def configurar(titulo: str) -> None:
    st.set_page_config(page_title=f"Comanda · {titulo}", page_icon="🧾", layout="centered")
    _acceso()
    if st.session_state.get("_lector_demo", None) is None:
        st.session_state["_lector_demo"] = lector().nombre == "demo"
    if st.session_state["_lector_demo"]:
        st.warning("**Modo demo.** No se llama a ningún modelo: las lecturas son datos ficticios "
                   "elegidos por la huella de la foto. Con `ANTHROPIC_API_KEY` se activa la lectura real.")


def _acceso() -> None:
    pin = os.environ.get("COMANDA_PIN")
    if not pin:
        st.error("Falta definir `COMANDA_PIN`. Mira el README, sección «Probar desde el móvil».")
        st.stop()
    if st.session_state.get("_autenticado"):
        return
    st.title("Comanda")
    intento = st.text_input("PIN", type="password")
    if intento:
        if hmac.compare_digest(intento.encode(), pin.encode()):
            st.session_state["_autenticado"] = True
            st.rerun()
        time.sleep(1)  # frena el tanteo
        st.error("PIN incorrecto.")
    st.stop()


@st.cache_resource
def lector() -> Lector:
    return lector_por_defecto()


@st.cache_resource
def almacen_local() -> AlmacenFotos:
    return AlmacenLocal(RAIZ_FOTOS)


def almacen_nube() -> AlmacenFotos | None:
    """Google Drive, cuando esté configurado (llega en un PR aparte)."""
    return None


def conexion():
    """Conexión nueva a la base de datos; úsala con `with`."""
    try:
        return conectar()
    except Exception as exc:  # noqa: BLE001
        st.error(f"No se pudo conectar a la base de datos: {exc}")
        st.stop()
