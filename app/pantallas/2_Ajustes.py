"""Ajustes: conexión con Google Drive y métricas de la lectura."""

import time

import streamlit as st
import vista_metricas
from comun import conexion, configurar, estado_drive, titulo

from comanda.almacen import google_auth

configurar("Ajustes")
titulo("Ajustes")


@st.fragment(run_every=5)
def esperar_autorizacion(cliente: tuple[str, str]) -> None:
    """Pregunta a Google cada 5 segundos si ya has autorizado."""
    disp = st.session_state.get("_disp")
    if disp is None:
        return
    st.info(f"1. Abre **{disp['url']}** en el móvil o en cualquier navegador.\n\n"
            f"2. Escribe este código: **{disp['codigo']}**\n\n"
            "3. Elige tu cuenta de Google y acepta. Esta pantalla se actualiza sola.")
    st.link_button("Abrir la página de Google", disp["url"])
    if time.time() > disp["caduca"]:
        st.session_state.pop("_disp")
        st.error("El código ha caducado. Vuelve a empezar.")
        return
    resultado, token = google_auth.sondear(cliente[0], cliente[1], disp["device_code"])
    if resultado == "ok":
        with conexion() as conn:
            google_auth.guardar_token(conn, token)
        st.session_state.pop("_disp")
        estado_drive.clear()
        st.session_state["_mensaje"] = "Drive conectado."
        st.rerun()
    elif resultado in ("denegado", "caducado", "error"):
        st.session_state.pop("_disp")
        st.error({"denegado": "Has rechazado el permiso.", "caducado": "El código ha caducado.",
                  "error": "Google devolvió un error."}[resultado] + " Vuelve a empezar.")


def drive() -> None:
    st.caption("Cada foto se copia a tu Drive, en la carpeta «Comanda». La app solo ve lo que ella misma crea: "
               "no puede leer el resto de tu Drive.")

    cliente = google_auth.credenciales_cliente()
    if cliente is None:
        st.error("Faltan los secretos `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET`. Sigue `docs/google-drive.md`.")
        return

    estado, texto = estado_drive()
    {"conectado": st.success, "error": st.error}.get(estado, st.warning)(texto)

    if st.button("🔗 Conectar con Google" if estado != "conectado" else "🔁 Reconectar", use_container_width=True):
        try:
            d = google_auth.iniciar(cliente[0])
        except RuntimeError as exc:
            st.error(str(exc))
        else:
            st.session_state["_disp"] = {"device_code": d.device_code, "codigo": d.user_code, "url": d.url,
                                         "caduca": time.time() + d.caduca_en}
    esperar_autorizacion(cliente)

    if estado in ("conectado", "caducado"):
        if st.button("Desconectar", use_container_width=True):
            with conexion() as conn:
                token = google_auth.cargar_token(conn)
                if token:
                    google_auth.revocar(token)
                google_auth.borrar_token(conn)
            estado_drive.clear()
            st.session_state["_mensaje"] = "Drive desconectado."
            st.rerun()


if "_mensaje" in st.session_state:
    st.toast(st.session_state.pop("_mensaje"))

# Cada pestaña se calcula solo cuando está abierta: las métricas hacen varias consultas.
pestana_drive, pestana_metricas = st.tabs(["Google Drive", "Métricas"], key="ajustes_pestana", on_change="rerun")
if pestana_drive.open:
    with pestana_drive:
        drive()
if pestana_metricas.open:
    with pestana_metricas:
        vista_metricas.mostrar()
