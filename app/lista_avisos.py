"""Los avisos de un documento como una lista, para que no se confundan con los campos.

Va arriba de los campos, entre dos rayas gruesas y con un símbolo redondo por fila. La flecha la recoge.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

import streamlit as st

from comanda.captura.validacion import Aviso

# Símbolo y nombre (para quien no lo ve) de cada tipo de fila.
_SIMBOLOS = {"error": ("✕", "Error"), "aviso": ("!", "Aviso"), "info": ("i", "Nota"), "ok": ("✓", "Correcto")}

# A qué parte de la pantalla lleva el enlace de una fila: nombre -> (texto, selector dentro de los campos).
_DESTINOS = {
    "lineas": ("Ver líneas", '[data-testid="stDataFrame"]'),
    "totales": ("Ver totales", 'input[aria-label="Total"]'),
    "enlace": ("Ver", '[data-testid="stMultiSelect"]'),
}

_ESTILO = """<style>
  .st-key-avisos [data-testid="stExpander"] > details { border: 0; border-radius: 0; background: transparent;
    border-top: 2px solid; border-bottom: 2px solid; }
  .st-key-avisos summary { font-weight: 700; padding-left: .25rem; padding-right: .25rem; }
  .st-key-avisos [data-testid="stExpanderDetails"] { padding: 0 .25rem; }
  .avisos ul { list-style: none; margin: .4rem 0 0; padding: 0; }
  .avisos ul li { font-size: .9rem; padding: .3rem 0; }
  ul.avisos, .avisos ul { padding-left: 0 !important; }  /* Streamlit sangra las listas */
  .avisos > li:first-child { border-top: 0; }
  .avisos summary { cursor: pointer; list-style: none; }
  .avisos summary::-webkit-details-marker { display: none; }
  .avisos { list-style: none; margin: 0; padding: 0; }
  .avisos li { display: flex; align-items: flex-start; gap: .75rem; margin: 0; padding: .6rem 0;
    border-top: 1px solid color-mix(in srgb, currentColor 15%, transparent); }
  .avisos .simbolo { flex: none; display: grid; place-items: center; width: 1.5rem; height: 1.5rem;
    border-radius: 50%; font-weight: 700; font-size: .85rem; line-height: 1; }
  .avisos .error .simbolo { background: #B3261E; color: #FFFFFF; }
  .avisos .aviso .simbolo { background: #E8A04A; color: #111111; }
  .avisos .info .simbolo { border: 2px solid; }
  .avisos .ok .simbolo { background: currentColor; }
  .avisos .ok .simbolo span { color: #FFFFFF; mix-blend-mode: difference; }
  .avisos .texto { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .avisos button { flex: none; font: inherit; font-weight: 700; color: inherit; background: none; border: 0;
    padding: 0; cursor: pointer; text-decoration: underline; }
</style>"""

_GUION = """<script>(() => {
  if (window._avisosBandeja) return;
  window._avisosBandeja = true;
  document.addEventListener("click", e => {
    const boton = e.target.closest?.("[data-ir]");
    if (!boton) return;
    const campos = boton.closest('[data-testid="stColumn"]');
    campos?.querySelector(boton.dataset.ir)?.scrollIntoView({ block: "center", behavior: "smooth" });
  });
})()</script>"""


def _destino(a: Aviso) -> str | None:
    if a.campo.startswith("línea"):
        return "lineas"
    if a.campo == "albaranes":
        return "enlace"
    if a.mensaje.startswith(("Las líneas suman", "Base imponible", "Falta base", "Falta IVA", "Falta total",
                             "IVA", "Total")):
        return "totales"
    return None


def _fila(nivel: str, texto: str, destino: str | None = None) -> str:
    simbolo, nombre = _SIMBOLOS[nivel]
    enlace = ""
    if destino:
        rotulo, selector = _DESTINOS[destino]
        enlace = f'<button type="button" data-ir="{escape(selector)}">{rotulo}</button>'
    return (f'<li class="{nivel}"><span class="simbolo" role="img" aria-label="{nombre}"><span>{simbolo}</span>'
            f'</span><span class="texto">{texto}</span>{enlace}</li>')


def _cuantas(n: int, una: str, varias: str) -> str:
    return f"1 {una}" if n == 1 else f"{n} {varias}"


def _plegadas(rotulo: str, filas: list[str]) -> str:
    """Una fila de «todo cuadra» que enseña las comprobaciones al pulsarla, sin ocupar sitio hasta entonces."""
    return _fila("ok", f"<details><summary>{rotulo}. <u>Ver</u></summary><ul>{''.join(filas)}</ul></details>")


def resumen(avisos: Sequence[Aviso], hechas: Sequence[str]) -> tuple[str, list[str]]:
    """El rótulo de la lista y sus filas. Lo escrito en el documento se ve como texto, nunca como formato."""
    filas = []
    for a in avisos:
        campo = "" if a.campo == "cabecera" else f"<b>{escape(a.campo.capitalize())}</b>: "
        filas.append(_fila(a.nivel, campo + escape(a.mensaje), _destino(a)))
    if any(a.nivel in ("error", "aviso") for a in avisos):
        return _cuantas(len(avisos), "aviso", "avisos"), filas
    hechas_ok = [_fila("ok", escape(h)) for h in hechas]
    if not hechas:
        if not avisos:
            return "Sin comprobaciones", [_fila("info", "No se ha podido comprobar nada: no hay importes que cuadrar.")]
        return _cuantas(len(avisos), "nota", "notas"), filas
    cuadra = f"Todo cuadra ({_cuantas(len(hechas), 'comprobación', 'comprobaciones')})"
    if not avisos:
        return cuadra, hechas_ok
    return _cuantas(len(avisos), "nota", "notas"), [*filas, _plegadas(cuadra, hechas_ok)]


def mostrar(avisos: Sequence[Aviso], hechas: Sequence[str]) -> None:
    """Abierta si hay algo que mirar; recogida si solo quedan las comprobaciones que han salido bien."""
    rotulo, filas = resumen(avisos, hechas)
    st.html(_ESTILO)
    with st.container(key="avisos"), st.expander(rotulo, expanded=bool(avisos)):
        st.html(f'<ul class="avisos">{"".join(filas)}</ul>')
    st.html(_GUION, unsafe_allow_javascript=True)
