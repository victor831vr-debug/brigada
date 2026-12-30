"""Arranque de la aplicación: el menú, con un símbolo por apartado, y la pantalla elegida."""

import streamlit as st
from comun import APARTADOS, cuantos_pendientes, poner_logo
from menu import estrechar

from comanda import marca

# Sin haber puesto el PIN no se consulta nada.
pendientes = cuantos_pendientes() if st.session_state.get("_autenticado") else 0
paginas = [st.Page(archivo, title=f"{nombre} · {pendientes}" if nombre == "Bandeja" and pendientes else nombre,
                   icon=icono, default=nombre == "Subir")
           for nombre, (archivo, icono) in APARTADOS.items()]
pagina = st.navigation(paginas, expanded=True)
poner_logo()
estrechar(pendientes, marca.activa().icono)
pagina.run()
