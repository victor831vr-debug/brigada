"""El mismo formato para los mensajes de todas las pantallas, como la lista de avisos de la Bandeja.

Se cambia el aspecto de `st.success`, `st.info`, `st.warning` y `st.error` en un solo sitio: sin recuadro, entre dos
rayas, con un símbolo redondo y una flecha que quita el mensaje de la pantalla. Los que no se deben poder quitar van
dentro de un contenedor cuya clave empieza por `fijo_`.
"""

from __future__ import annotations

import streamlit as st

_AVISO = '[data-testid="stAlertContainer"]'
_FIJO = '[class*="st-key-fijo_"]'

# La punta de flecha, como imagen de recorte para que tome el color del texto.
_FLECHA = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
           "stroke='black' stroke-width='2.5'%3E%3Cpath d='M6 15l6-6 6 6'/%3E%3C/svg%3E\")")

ESTILO = f"""<style>
  {_AVISO} {{ position:relative; background:transparent !important; color:inherit !important; border:0 !important;
    border-top:2px solid !important; border-bottom:2px solid !important; border-radius:0 !important;
    padding:.65rem 2.75rem .65rem .25rem !important; }}
  {_AVISO} [data-testid="stMarkdownContainer"] :is(p, li, strong, ol) {{ color:inherit !important; }}
  [data-testid^="stAlertContent"] {{ display:flex; align-items:flex-start; gap:.75rem; }}
  [data-testid^="stAlertContent"]::before {{ flex:none; box-sizing:border-box; display:grid; place-items:center;
    width:1.5rem; height:1.5rem; border-radius:50%; font-weight:700; font-size:.85rem; line-height:1; }}
  [data-testid="stAlertContentSuccess"]::before {{ content:"✓"; background:#141414; color:#FFFFFF; }}
  [data-testid="stAlertContentWarning"]::before {{ content:"!"; background:#E8A04A; color:#111111; }}
  [data-testid="stAlertContentError"]::before {{ content:"✕"; background:#B3261E; color:#FFFFFF; }}
  [data-testid="stAlertContentInfo"]::before {{ content:"i"; border:2px solid; }}
  {_AVISO}::after {{ content:""; position:absolute; top:0; bottom:0; right:0; width:2.75rem; cursor:pointer;
    background:currentColor; -webkit-mask:{_FLECHA} center / 1.25rem no-repeat;
    mask:{_FLECHA} center / 1.25rem no-repeat; }}
  {_FIJO} {_AVISO} {{ padding-right:.25rem !important; }}
  {_FIJO} {_AVISO}::after {{ display:none; }}
  [data-aviso-quitado] {{ display:none !important; }}
</style>"""

# La flecha esconde el mensaje. Vuelve si su texto cambia o al pulsar cualquier botón o Enter, para que la respuesta a
# una acción nunca se quede escondida por haber quitado antes otra igual.
_GUION = """<script>(() => {
  if (window._avisosComunes) return;
  window._avisosComunes = true;
  const quitados = new Map();
  const volver = hueco => {
    hueco.removeAttribute("data-aviso-quitado");
    quitados.get(hueco)?.disconnect();
    quitados.delete(hueco);
  };
  const todos = () => [...quitados.keys()].forEach(volver);
  document.addEventListener("click", e => {
    const aviso = e.target.closest?.('[data-testid="stAlertContainer"]');
    if (aviso && !aviso.closest('[class*="st-key-fijo_"]') && e.clientX > aviso.getBoundingClientRect().right - 44) {
      const hueco = aviso.closest('[data-testid="stElementContainer"]') || aviso;
      const vigia = new MutationObserver(() => volver(hueco));
      vigia.observe(hueco, { childList: true, characterData: true, subtree: true });
      hueco.setAttribute("data-aviso-quitado", "");
      quitados.set(hueco, vigia);
    } else if (e.target.closest?.("button")) todos();
  }, true);
  document.addEventListener("keydown", e => { if (e.key === "Enter") todos(); }, true);
})()</script>"""


def dar_formato() -> None:
    st.html(ESTILO)
    st.html(_GUION, unsafe_allow_javascript=True)
