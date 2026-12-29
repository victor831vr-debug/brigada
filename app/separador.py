"""La foto y los campos de la bandeja, uno al lado del otro, con un separador que se arrastra.

Solo en pantalla ancha. Se apoya en nombres internos de Streamlit: si una versión los cambia, se pierde el separador y
las dos columnas quedan con el reparto fijo, sin perder nada más.
"""

import streamlit as st

_FOTO = '[data-testid="stColumn"]:has(.st-key-bandeja_foto)'
_CAMPOS = f'{_FOTO} + [data-testid="stColumn"]'
_ANCHO = "calc(var(--bandeja-foto, 45%) - 1rem)"       # el 45 % es el reparto de partida

# El ancho de la foto es la variable --bandeja-foto (en % de la fila), que el guion cambia al arrastrar. El tirador es
# un pseudoelemento en el hueco entre las columnas: no añade nada a la página que Streamlit pueda redibujar.
_ESTILO = f"""<style>@media (min-width: 641px) {{
  [data-testid="stMainBlockContainer"] {{ padding-left: 2rem; padding-right: 2rem; padding-bottom: 2rem; }}
  {_FOTO} {{ position: sticky; top: 3.75rem; align-self: flex-start; min-width: 0;
    flex: 0 0 {_ANCHO} !important; width: {_ANCHO} !important; }}
  {_CAMPOS} {{ flex: 1 1 0 !important; width: auto !important; min-width: 0; }}
  .st-key-bandeja_foto {{ max-height: calc(100vh - 4.5rem); overflow-y: auto; }}
  {_FOTO}::after {{ content: ""; position: absolute; top: 0; bottom: 0; right: calc(-1rem - 9px); width: 18px;
    cursor: col-resize; touch-action: none; opacity: .4;
    background: linear-gradient(currentColor, currentColor) center / 6px 56px no-repeat,
                linear-gradient(currentColor, currentColor) center / 1px 100% no-repeat; }}
  {_CAMPOS} [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; }}
  {_CAMPOS} [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: min(100%, 11rem); }}
}}</style>"""

# Los límites (25 % y 68 %) dejan siempre sitio para leer la foto y para escribir en los campos.
_GUION = """<script>(() => {
  const CLAVE = "bandeja-foto", raiz = document.documentElement;
  const poner = v => v ? raiz.style.setProperty("--" + CLAVE, v + "%") : raiz.style.removeProperty("--" + CLAVE);
  poner(Number(localStorage.getItem(CLAVE)));
  if (window._separadorBandeja) return;
  window._separadorBandeja = true;
  const tirador = e => e.target.matches?.('[data-testid="stColumn"]') && e.target.querySelector(".st-key-bandeja_foto")
    && e.clientX >= e.target.getBoundingClientRect().right - 1;
  document.addEventListener("pointerdown", e => {
    if (e.button !== 0 || !tirador(e)) return;
    e.preventDefault();
    const fila = e.target.parentElement.getBoundingClientRect();
    const mover = m => {
      const v = Math.min(68, Math.max(25, 100 * (m.clientX - fila.left) / fila.width)).toFixed(1);
      poner(v);
      localStorage.setItem(CLAVE, v);
    };
    const soltar = () => {
      for (const [n, f] of [["pointermove", mover], ["pointerup", soltar], ["pointercancel", soltar]])
        window.removeEventListener(n, f);
      document.body.style.userSelect = "";
    };
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", mover);
    window.addEventListener("pointerup", soltar);
    window.addEventListener("pointercancel", soltar);
  });
  document.addEventListener("dblclick", e => {
    if (!tirador(e)) return;
    localStorage.removeItem(CLAVE);
    poner(0);
  });
})()</script>"""


def estilo() -> None:
    st.html(_ESTILO)


def tirador() -> None:
    st.html(_GUION, unsafe_allow_javascript=True)
