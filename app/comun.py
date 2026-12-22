"""Piezas compartidas por las pantallas: acceso con PIN, conexión, lector y almacén de fotos."""

from __future__ import annotations

import hmac
import os
import time
from pathlib import Path

import streamlit as st

from comanda.almacen import google_auth
from comanda.almacen.drive import AlmacenGoogleDrive, credenciales, servicio_drive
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
def cliente_agente():
    """El cliente de la API para el agente de compras. None si no hay clave: la demo usa respuestas preparadas."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    return anthropic.Anthropic(timeout=45, max_retries=2)


@st.cache_resource
def almacen_local() -> AlmacenFotos:
    return AlmacenLocal(RAIZ_FOTOS)


def almacen_nube() -> AlmacenFotos | None:
    """Google Drive, si hay cliente OAuth y la persona ya autorizó el acceso (pantalla Ajustes)."""
    cliente = google_auth.credenciales_cliente()
    if cliente is None:
        return None
    with conexion() as conn:
        token = google_auth.cargar_token(conn)
    return _almacen_drive(cliente, token) if token else None


@st.cache_resource(ttl=3000)
def _almacen_drive(cliente: tuple[str, str], token: str) -> AlmacenGoogleDrive:
    return AlmacenGoogleDrive(servicio_drive(credenciales(cliente[0], cliente[1], token)))


@st.cache_data(ttl=300, show_spinner=False)
def estado_drive() -> tuple[str, str]:
    """(estado, explicación) de la conexión con Drive; se consulta a Google como mucho cada 5 minutos."""
    cliente = google_auth.credenciales_cliente()
    with conexion() as conn:
        token = google_auth.cargar_token(conn)
    return google_auth.estado_conexion(cliente, token)


def aviso_drive() -> None:
    """Línea de estado de Drive al principio de la pantalla de captura."""
    estado, texto = estado_drive()
    if estado == "conectado":
        st.caption("☁️ Drive conectado: cada foto se copia a Google Drive.")
    elif estado == "sin_cliente":
        st.caption("☁️ Drive sin configurar: las fotos se guardan solo en este equipo.")
    else:
        accion = "conectes" if estado == "sin_token" else "reconectes"
        st.warning(f"☁️ {texto} Las fotos se guardan solo en este equipo hasta que lo {accion}.")
        st.page_link("pages/2_Ajustes.py", label="Conectar Google Drive", icon="🔗")


def boton_con_bloqueo(etiqueta: str, clave: str, disabled: bool = False, **kwargs) -> bool:
    """Botón que se desactiva en cuanto se pulsa y hasta que la acción termina, para no lanzarla dos veces.

    Funciona en dos pasadas: al pulsar guarda una marca y vuelve a dibujar la pantalla con el botón ya
    desactivado; esa segunda pasada devuelve True y es la que debe hacer el trabajo. Quien llama debe
    llamar a `liberar(clave)` al terminar (en un `finally`).
    """
    marca = f"_ocupado_{clave}"
    ocupado = st.session_state.get(marca, False)
    st.session_state["_ultimo_disabled"] = disabled or ocupado  # para los tests
    if st.button(etiqueta, key=f"btn_{clave}", disabled=disabled or ocupado, **kwargs) and not ocupado:
        st.session_state[marca] = True
        st.rerun()
    return ocupado


def liberar(clave: str) -> None:
    st.session_state[f"_ocupado_{clave}"] = False


def esta_ocupado(clave: str) -> bool:
    return st.session_state.get(f"_ocupado_{clave}", False)


def conexion():
    """Conexión nueva a la base de datos; úsala con `with`."""
    try:
        return conectar()
    except Exception as exc:  # noqa: BLE001
        st.error(f"No se pudo conectar a la base de datos: {exc}")
        st.stop()
