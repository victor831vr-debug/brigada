"""El calendario en el que se pulsa un día, o un rango, para decir cuánto más o menos se espera."""

from datetime import date
from pathlib import Path

import streamlit as st

_JS = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
_CSS = """
.marco { container-type: inline-size; }
.cal { color: var(--st-text-color); font-family: var(--st-font); display: grid; gap: .8rem; align-items: start; }
@container (min-width: 700px) { .cal { grid-template-columns: minmax(0, 1fr) 20rem; } }
button, input { font: inherit; color: inherit; border: 1px solid var(--st-border-color); border-radius: .4rem; }
button { background: transparent; padding: .4rem .75rem; cursor: pointer; }
button.si { background: var(--st-text-color); color: var(--st-background-color); border-color: var(--st-text-color); }
input { background: var(--st-secondary-background-color); padding: .4rem .6rem; }
input[type=number] { width: 5.5rem; }
input.nom { flex: 1; min-width: 11rem; }
.nav { display: flex; align-items: center; justify-content: space-between; margin-bottom: .5rem; }
.nav b { font-size: 1.2rem; }
.nav b::first-letter { text-transform: uppercase; }
.rej { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 4px; }
.cab { text-align: center; font-size: .75rem; opacity: .6; }
.dia { height: 4.4rem; padding: 4px; display: flex; flex-direction: column; align-items: flex-start; overflow: hidden;
       text-align: left; }
.dia small { font-size: .65rem; line-height: 1.15; overflow: hidden; }
.pct { font-weight: 700; font-size: .85rem; }
.dom { color: color-mix(in srgb, var(--st-text-color) 50%, transparent); }
.hoy > span:first-child { text-decoration: underline; font-weight: 700; }
.festivo { background: #FBE9E7; border-color: #E9B8B3; }
.especial { background: #FDF1DD; border-color: #E8A04A; }
.cerrado { background: repeating-linear-gradient(45deg, #e4e4e4, #e4e4e4 5px, #fff 5px, #fff 10px); }
.dia.sel { outline: 3px solid var(--st-text-color); outline-offset: -2px; }
.ley { display: flex; flex-wrap: wrap; gap: .9rem; font-size: .75rem; margin: .6rem 0; }
.ley i { display: inline-block; width: .7rem; height: .7rem; border-radius: 3px; margin-right: .3rem;
         border: 1px solid #0002; }
.panel { border: 1px solid var(--st-border-color); border-radius: .6rem; padding: .9rem; }
.volver { display: none; }
.hasta { display: block; margin-top: .5rem; font-size: .85rem; }
.titulo { display: block; margin-top: 1rem; }
.apunte { display: flex; align-items: center; justify-content: space-between; gap: .5rem; margin-top: .4rem; }
.apunte button { padding: .1rem .55rem; }
.puntos { font-size: .9rem; line-height: .6; letter-spacing: 1px; }
.fila { display: flex; flex-wrap: wrap; gap: .4rem; margin-top: .6rem; }
.nota { font-size: .8rem; opacity: .7; }
@media (max-width: 640px) {       /* en el móvil, el día pulsado ocupa la pantalla entera */
  .dia small { display: none; }
  .dia { height: 3.6rem; }
  .panel:not(.abierto) { font-size: .85rem; }
  .panel.abierto { position: fixed; inset: 0; z-index: 1000000; overflow: auto; border: 0; border-radius: 0;
                   background: var(--st-background-color); padding: 1rem 1rem 3rem; }
  .volver { display: inline-block; margin-bottom: .8rem; }
  .panel.abierto > b:first-of-type { display: block; font-size: 1.2rem; }
}
"""


def calendario(marcas: list[dict], notas: list[dict], hoy: date) -> dict | None:
    """Dibuja el mes y devuelve lo que la persona acaba de decidir, una sola vez."""
    componente = st.components.v2.component(
        "comanda_calendario", html='<div class="marco"><div class="cal"></div></div>', css=_CSS, js=_JS)
    datos = {"hoy": hoy.isoformat(), **{clave: [{**x, "fecha": x["fecha"].isoformat()} for x in lista]
                                       for clave, lista in (("marcas", marcas), ("notas", notas))}}
    return componente(key="calendario", data=datos, on_orden_change=lambda: None).get("orden")
