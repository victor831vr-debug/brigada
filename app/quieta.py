"""Que la pantalla no se vaya a otro sitio al pulsar Enter en una celda o en un campo."""

import streamlit as st

# Durante unos segundos tras el Enter, si la página salta sin que nadie la haya movido, vuelve donde estaba.
# Solo actúa en la bandeja (la única pantalla con la foto al lado) y deja en paz los movimientos pequeños.
_GUION = """<script>(() => {
  if (window._bandejaQuieta) return;
  window._bandejaQuieta = true;
  const pagina = () => document.querySelector('[data-testid="stMain"]');
  let sitio = null, hasta = 0;
  document.addEventListener("keydown", e => {
    const campo = e.target.closest?.('[data-testid="stDataFrame"], #portal, input, textarea');
    const vale = e.key === "Enter" && campo && document.querySelector(".st-key-bandeja_foto");
    sitio = vale ? pagina()?.scrollTop ?? null : null;
    hasta = Date.now() + 3000;
  }, true);
  for (const n of ["wheel", "touchstart", "pointerdown"]) document.addEventListener(n, () => { sitio = null; }, true);
  document.addEventListener("scroll", () => {
    const m = pagina();
    if (sitio !== null && m && Date.now() < hasta && Math.abs(m.scrollTop - sitio) > 200) m.scrollTop = sitio;
  }, true);
})()</script>"""


def vigilar() -> None:
    st.html(_GUION, unsafe_allow_javascript=True)
