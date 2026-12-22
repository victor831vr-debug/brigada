"""Botón para dictar en un cuadro de texto, con el reconocimiento de voz del propio navegador."""

from pathlib import Path

import streamlit as st

_JS = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
_CSS = """
button { font: inherit; padding: .35rem .8rem; border-radius: .5rem; cursor: pointer; color: var(--st-text-color);
         background: transparent; border: 1px solid var(--st-border-color); }
button:hover, button[aria-pressed="true"] { color: var(--st-primary-color); border-color: var(--st-primary-color); }
span { margin-left: .75rem; font-size: .875rem; }
"""


def boton_de_dictar(cuadro: str, maximo: int, idioma: str = "es-ES") -> None:
    """Escribe lo dictado en el `st.chat_input` con esa clave y no lo envía."""
    componente = st.components.v2.component(
        "comanda_dictado", html='<button type="button">🎙️ Dictar</button><span role="status"></span>', css=_CSS, js=_JS)
    componente(key=f"dictar_{cuadro}".replace("__", "_"), data={"cuadro": cuadro, "maximo": maximo, "idioma": idioma})
