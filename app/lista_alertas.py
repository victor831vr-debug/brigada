"""Las alertas de precio como una lista: primero, en grande, qué producto, de quién y cuánto ha subido."""

from html import escape

import streamlit as st

from comanda.precios import pantalla

# Por etiqueta: símbolo del círculo, su fondo y su letra, y el color de la cifra (más oscuro, para que se lea).
# De amarillo a rojo según la subida; lo que no es una subida va en otro color.
_COLORES = {
    "revisar": ("?", "#141414", "#FFFFFF", "inherit"),
    "20": ("↑", "#8E1610", "#FFFFFF", "#8E1610"),
    "15": ("↑", "#D93A2B", "#FFFFFF", "#C62F22"),
    "10": ("↑", "#EE7D1A", "#111111", "#B35700"),
    "5": ("↑", "#F5C518", "#111111", "#8A6A00"),
    "menos": ("↑", "#E4E4E0", "#111111", "inherit"),
    "bajada": ("↓", "#2E7D4F", "#FFFFFF", "#22683F"),
    "barato": ("i", "#E4E4E0", "#111111", "inherit"),
}
# El mismo código de color en el filtro, donde solo cabe un símbolo de texto.
_PUNTOS = {"revisar": "❓", "20": "🔴", "15": "🔴", "10": "🟠", "5": "🟡", "menos": "⚪", "bajada": "🟢", "barato": "ℹ️"}

_ESTILO = """<style>
  [class*="st-key-fila_alerta_"] { border-top: 1px solid color-mix(in srgb, currentColor 15%, transparent);
    padding-top: 1rem; }
  [class*="st-key-acciones_alerta_"] { padding-left: 2.9rem; padding-bottom: .25rem; }
  .alerta { display: flex; gap: .9rem; align-items: flex-start; }
  .alerta .icono { flex: none; width: 2rem; height: 2rem; border-radius: 50%; display: grid; place-items: center;
    font-weight: 700; margin-top: .1rem; }
  .alerta .etiqueta { display: inline-block; border-radius: 999px; padding: 0 .6rem; margin-right: .5rem;
    font-weight: 700; font-size: .85rem; }
  .alerta .cuerpo { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .alerta .uno { display: flex; justify-content: space-between; gap: 1rem; align-items: baseline;
    font-size: 1.35rem; font-weight: 700; line-height: 1.3; }
  .alerta .cifra { font-size: 1.6rem; white-space: nowrap; }
  .alerta .cifra small { font-size: .95rem; font-weight: 400; }
  .alerta .dos { margin-top: .25rem; }
  .alerta .frase { opacity: .7; }
  @media (max-width: 640px) { .alerta .uno { flex-direction: column; gap: 0; align-items: flex-start; } }
</style>"""


def estilo() -> None:
    st.html(_ESTILO)


def rotulo(tramo: str) -> str:
    """Cómo se ve una etiqueta en el filtro."""
    return f"{_PUNTOS[tramo]} {pantalla.TRAMOS[tramo]}"


def fila(al, unidad: str) -> str:
    """El HTML de una alerta. Los nombres y el motivo vienen de fuera: se ven como texto."""
    tramo = al["tramo"]
    simbolo, fondo, letra, color = _COLORES[tramo]
    pintura = f"background:{fondo};color:{letra}"
    cifra, plazo, frase = pantalla.resumen_de_alerta(al, unidad)
    motivo = (f" · Descartada: {al['motivo']}" if al["estado"] == "descartada" and al["motivo"] else "")
    detalle = f"{al['fecha']:%d/%m/%Y} · {frase}{motivo}"
    producto = al["producto"][:1].upper() + al["producto"][1:]      # como se guardó, con mayúscula inicial
    return (f'<div class="alerta"><span class="icono" style="{pintura}" aria-hidden="true">{simbolo}</span>'
            f'<div class="cuerpo"><div class="uno"><span>{escape(producto)} · {escape(al["proveedor"])}</span>'
            f'<span class="cifra" style="color:{color}">{cifra}{f" <small>{plazo}</small>" if plazo else ""}</span>'
            f'</div><div class="dos"><span class="etiqueta" style="{pintura}">{pantalla.TRAMOS[tramo]}</span>'
            f'<span class="frase">{escape(detalle)}</span></div></div></div>')


def mostrar(al, unidad: str) -> None:
    st.html(fila(al, unidad))
