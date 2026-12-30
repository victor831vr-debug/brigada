"""Lo que no se pierde de vista en la bandeja: el paso de un documento a otro y la barra de decisiones."""

from collections.abc import Sequence

import streamlit as st


def estilo() -> None:
    fondo = st.get_option("theme.backgroundColor") or "#FFFFFF"
    # Se queda pegada abajo mientras se recorren los campos. Usa nombres internos de Streamlit: si una versión los
    # cambia, la barra vuelve a ir al final de los campos.
    st.html(f"""<style>
      [data-testid="stLayoutWrapper"]:has(> .st-key-acciones) {{ position: sticky; bottom: 0; z-index: 20;
        background: {fondo}; }}
      .st-key-acciones {{ padding: .75rem 0; border-top: 1px solid color-mix(in srgb, currentColor 20%, transparent); }}
      @media (max-width: 640px) {{ .st-key-paso button p {{ font-size: 0; }} }}  /* en el móvil, solo las flechas */
    </style>""")


def _ir(documento: int) -> None:
    st.session_state["_documento"] = documento


def paso(ids: Sequence[int], posicion: int) -> None:
    """Dónde se está y cuántos quedan, con los botones para ir al de antes y al de después."""
    with st.container(key="paso", horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
        st.markdown(f"Documento {posicion + 1} de {len(ids)}", width="content")
        st.button("Anterior", icon=":material/chevron_left:", disabled=posicion == 0, key="paso_anterior",
                  on_click=_ir, args=(ids[max(posicion - 1, 0)],))
        st.button("Siguiente", icon=":material/chevron_right:", icon_position="right",
                  disabled=posicion == len(ids) - 1, key="paso_siguiente",
                  on_click=_ir, args=(ids[min(posicion + 1, len(ids) - 1)],))
