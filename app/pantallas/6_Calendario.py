"""Calendario: los festivos y los días en los que se espera más o menos gente. El cálculo de pedidos cuenta con ello."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import psycopg
import streamlit as st
from calendario import calendario
from comun import conexion, configurar, titulo

from comanda.compras import dias


def decidir(conn, orden: dict) -> str:
    """Lo que llega del calendario se revisa aquí: viene del navegador."""
    desde, hasta = date.fromisoformat(orden["desde"]), date.fromisoformat(orden["hasta"])
    if orden["accion"] == "marcar":
        dias.marcar(conn, desde, hasta, float(orden["pct"]), str(orden["nombre"]))
    elif orden["accion"] == "cerrar":
        dias.cerrar(conn, desde, hasta, str(orden["nombre"]))
    elif orden["accion"] == "quitar":
        dias.quitar(conn, desde, hasta)
    elif orden["accion"] == "nota":
        dias.anotar(conn, desde, hasta, str(orden["texto"]))
    elif orden["accion"] == "quitar_nota":
        dias.quitar_nota(conn, int(orden["nota"]))
    elif orden["accion"] == "sin_festivo":
        dias.quitar_festivos(conn, desde, hasta)
    else:
        raise ValueError("No sé hacer eso.")
    return "Guardado."


configurar("Calendario", ancho=True)
titulo("Calendario")
hoy = datetime.now(ZoneInfo("Europe/Madrid")).date()
hueco = st.container()
try:
    with conexion() as conn:
        marcas, notas = dias.marcas(conn), dias.notas(conn)
except psycopg.errors.UndefinedTable:
    st.error("Falta actualizar la base de datos: `python -m comanda.migrar`.")
    st.stop()
if orden := calendario(marcas, notas, hoy):
    try:
        with conexion() as conn:
            st.session_state["_calendario_aviso"] = decidir(conn, orden)
    except ValueError as e:
        hueco.error(str(e))
    else:
        st.rerun()
if aviso := st.session_state.pop("_calendario_aviso", None):
    hueco.success(aviso)

sin_festivos = not any(m["tipo"] == "festivo" and m["fecha"] >= hoy for m in marcas)
if sin_festivos:
    hueco.info("No hay ningún festivo apuntado desde hoy. Súbelos abajo, de una vez, con su archivo.")
with st.expander("Cargar festivos de un archivo", expanded=sin_festivos):
    archivo = st.file_uploader("Archivo de festivos (.csv)", type=["csv"])
    if archivo and st.button("Cargar", type="primary"):
        try:
            festivos = dias.leer_festivos(archivo.getvalue().decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            st.error(str(e) if not isinstance(e, UnicodeDecodeError) else "El archivo no es un texto en UTF-8.")
        else:
            with conexion() as conn:
                dias.cargar_festivos(conn, festivos)
            st.session_state["_calendario_aviso"] = f"Cargados {len(festivos)} festivos."
            st.rerun()
