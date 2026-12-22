"""Arranque de la aplicación: el menú, con un símbolo por apartado, y la pantalla elegida."""

import streamlit as st
from comun import APARTADOS

paginas = [st.Page(archivo, title=nombre, icon=icono, default=nombre == "Subir")
           for nombre, (archivo, icono) in APARTADOS.items()]
st.navigation(paginas, expanded=True).run()
