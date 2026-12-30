"""La foto del documento con lupa: se amplía con botones o doble clic y se recorre arrastrando.

Sustituye al botón de pantalla completa, que quedaba tapado por los campos y no tenía forma de volver.
"""

from collections.abc import Sequence

import streamlit as st
from PIL import Image

_LIENZO = '[class*="st-key-lienzo_"]'
_VISOR = '[class*="st-key-visor_"]'

# El aumento es la variable --zoom del recuadro. La foto crece con ella y el recuadro se desplaza.
_ESTILO = f"""<style>
  {_LIENZO} {{ max-height: calc(100vh - 15rem); overflow: auto; }}
  {_LIENZO} > * {{ flex-shrink: 0; }}
  {_LIENZO} img {{ width: calc(100% * var(--zoom, 1)) !important; max-width: none !important; }}
  {_LIENZO}[data-ampliada] img {{ cursor: grab; }}
  {_LIENZO} [data-testid="stElementToolbar"] {{ display: none; }}
  .lupa {{ display: flex; flex-wrap: wrap; gap: .5rem; }}
  .lupa button {{ font: inherit; color: inherit; background: transparent; cursor: pointer; border-radius: 999px;
    border: 1px solid color-mix(in srgb, currentColor 25%, transparent); padding: .3rem .9rem; }}
  @media (max-width: 640px) {{ {_LIENZO} {{ max-height: 75vh; }} }}
</style>"""

_BOTONES = """<div class="lupa">
  <button type="button" data-lupa="1">🔍 Ampliar</button>
  <button type="button" data-lupa="-1">➖ Reducir</button>
  <button type="button" data-lupa="0">Ajustar</button>
</div>"""

# Con el dedo no hace falta guion: el recuadro ya se desplaza solo.
_GUION = f"""<script>(() => {{
  if (window._visorBandeja) return;
  window._visorBandeja = true;
  const PASOS = [1, 1.6, 2.4, 3.4];
  const zoomDe = l => Number(l.style.getPropertyValue("--zoom")) || 1;
  // Cambia el aumento sin mover de sitio el punto (x, y) del recuadro.
  const poner = (l, z, x = l.clientWidth / 2, y = l.clientHeight / 2) => {{
    const r = z / zoomDe(l), izquierda = (l.scrollLeft + x) * r - x, arriba = (l.scrollTop + y) * r - y;
    l.style.setProperty("--zoom", z);
    l.toggleAttribute("data-ampliada", z > 1);
    l.scrollLeft = z > 1 ? izquierda : 0;
    l.scrollTop = z > 1 ? arriba : 0;
  }};
  document.addEventListener("click", e => {{
    const boton = e.target.closest?.("[data-lupa]");
    const l = boton?.closest('{_VISOR}')?.querySelector('{_LIENZO}');
    if (!l) return;
    const paso = Number(boton.dataset.lupa), i = PASOS.indexOf(zoomDe(l));
    poner(l, paso === 0 ? 1 : PASOS[Math.min(PASOS.length - 1, Math.max(0, i + paso))]);
  }});
  document.addEventListener("dblclick", e => {{
    const l = e.target.tagName === "IMG" && e.target.closest('{_LIENZO}');
    if (!l) return;
    const caja = l.getBoundingClientRect();
    poner(l, zoomDe(l) > 1 ? 1 : PASOS[2], e.clientX - caja.left, e.clientY - caja.top);
  }});
  document.addEventListener("pointerdown", e => {{
    const l = e.target.tagName === "IMG" && e.target.closest('{_LIENZO}[data-ampliada]');
    if (!l || e.pointerType !== "mouse" || e.button !== 0) return;
    e.preventDefault();
    const x = e.clientX, y = e.clientY, izquierda = l.scrollLeft, arriba = l.scrollTop;
    const mover = m => {{ l.scrollLeft = izquierda - (m.clientX - x); l.scrollTop = arriba - (m.clientY - y); }};
    const soltar = () => {{
      for (const [n, f] of [["pointermove", mover], ["pointerup", soltar], ["pointercancel", soltar]])
        window.removeEventListener(n, f);
    }};
    window.addEventListener("pointermove", mover);
    window.addEventListener("pointerup", soltar);
    window.addEventListener("pointercancel", soltar);
  }});
}})()</script>"""


def mostrar(clave: str, paginas: Sequence[Image.Image], total: int) -> None:
    """Enseña las páginas. `clave` cambia con cada documento, para que la lupa empiece sin ampliar."""
    st.html(_ESTILO)
    with st.container(key=f"visor_{clave}"):
        st.html(_BOTONES)
        with st.container(key=f"lienzo_{clave}"):
            for n, pagina in enumerate(paginas, start=1):
                if total > 1:
                    st.caption(f"Página {n} de {total}")
                st.image(pagina, use_container_width=True)
    st.html(_GUION, unsafe_allow_javascript=True)
