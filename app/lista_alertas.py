"""Las alertas de precio como una lista: primero, en grande, qué producto, de quién y cuánto ha subido."""

from html import escape

import streamlit as st

from comanda.precios import pantalla

# Símbolo de cada nivel. El nombre del nivel va además escrito en la fila.
_SIMBOLOS = {"critico": "!", "sospechoso": "?", "aviso": "!", "info": "i"}

_ESTILO = """<style>
  [class*="st-key-fila_alerta_"] { border-top: 1px solid color-mix(in srgb, currentColor 15%, transparent);
    padding-top: 1rem; }
  [class*="st-key-acciones_alerta_"] { padding-left: 2.9rem; padding-bottom: .25rem; }
  .alerta { display: flex; gap: .9rem; align-items: flex-start; }
  .alerta .icono { flex: none; width: 2rem; height: 2rem; border-radius: 50%; display: grid; place-items: center;
    font-weight: 700; margin-top: .1rem; }
  .alerta .icono.critico { background: #B3261E; color: #FFFFFF; }
  .alerta .icono.aviso, .alerta .icono.sospechoso { background: #E8A04A; color: #111111; }
  .alerta .icono.info { border: 2px solid; }
  .alerta .cuerpo { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .alerta .uno { display: flex; justify-content: space-between; gap: 1rem; align-items: baseline;
    font-size: 1.35rem; font-weight: 700; line-height: 1.3; }
  .alerta .cifra { font-size: 1.6rem; white-space: nowrap; }
  .alerta .cifra small { font-size: .95rem; font-weight: 400; }
  .alerta .cifra.critico { color: #B3261E; }
  .alerta .dos { opacity: .7; margin-top: .25rem; }
  @media (max-width: 640px) { .alerta .uno { flex-direction: column; gap: 0; align-items: flex-start; } }
</style>"""


def estilo() -> None:
    st.html(_ESTILO)


def fila(al, unidad: str) -> str:
    """El HTML de una alerta. Los nombres y el motivo vienen de fuera: se ven como texto."""
    nivel = al["nivel"]
    cifra, plazo, frase = pantalla.resumen_de_alerta(al, unidad)
    motivo = (f" · Descartada: {al['motivo']}" if al["estado"] == "descartada" and al["motivo"] else "")
    producto = al["producto"][:1].upper() + al["producto"][1:]      # como se guardó, con mayúscula inicial
    detalle = f"{pantalla.NIVELES[nivel].capitalize()} · {al['fecha']:%d/%m/%Y} · {frase}{motivo}"
    return (f'<div class="alerta"><span class="icono {nivel}" aria-hidden="true">{_SIMBOLOS[nivel]}</span>'
            f'<div class="cuerpo"><div class="uno"><span>{escape(producto)} · {escape(al["proveedor"])}</span>'
            f'<span class="cifra {nivel}">{cifra}{f" <small>{plazo}</small>" if plazo else ""}</span></div>'
            f'<div class="dos">{escape(detalle)}</div></div></div>')


def mostrar(al, unidad: str) -> None:
    st.html(fila(al, unidad))
