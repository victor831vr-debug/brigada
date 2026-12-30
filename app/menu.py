"""Menú lateral estrecho: solo símbolos, y el nombre al pasar el ratón.

Solo en pantallas anchas con ratón. En móvil y tableta no hay forma de «pasar por encima», así que se queda el menú
de siempre, con los nombres a la vista.
"""

import base64
from pathlib import Path

import streamlit as st

_ENLACE = 'a[data-testid="stSidebarNavLink"]'
_ABIERTO = '[data-testid="stSidebar"][data-collapsed="false"]'  # recogido del todo, manda Streamlit


def estilo(pendientes: int, icono: Path) -> str:
    """El CSS del menú. `pendientes` sale como un número sobre la Bandeja; `icono` sustituye al logo ancho."""
    tipo = "image/svg+xml" if icono.suffix == ".svg" else "image/png"
    imagen = base64.b64encode(icono.read_bytes()).decode()
    numero = "99+" if pendientes > 99 else str(pendientes)
    insignia = f"""
  {_ABIERTO} {_ENLACE}[href$="/Bandeja"]::after {{ content:"{numero}"; position:absolute; top:1px; right:0;
      min-width:16px; height:16px; padding:0 2px; line-height:16px; text-align:center; border-radius:8px;
      background:#E8A04A; color:#111; font-size:10px; font-weight:700; }}""" if pendientes else ""
    return f"""<style>
@media (min-width: 768px) and (hover: hover) {{
  {_ABIERTO} {{ width:68px !important; min-width:68px !important; max-width:68px !important; z-index:999991; }}
  /* Sin recortes, para que el nombre pueda salir por fuera de la barra. */
  {_ABIERTO}, {_ABIERTO} > div, {_ABIERTO} [data-testid="stSidebarContent"], {_ABIERTO} [data-testid="stSidebarNav"],
  {_ABIERTO} [data-testid="stSidebarNavItems"] {{ overflow:visible !important; max-height:none !important; }}
  /* Ni tirador para ensanchar ni botón de recoger: la barra ya es estrecha. */
  {_ABIERTO} > div:not([data-testid="stSidebarContent"]), {_ABIERTO} [data-testid="stSidebarCollapseButton"],
  {_ABIERTO} [data-testid="stSidebarUserContent"] {{ display:none !important; }}
  {_ABIERTO} [data-testid="stSidebarHeader"] {{ justify-content:center; padding:14px 0; }}
  {_ABIERTO} [data-testid="stSidebarHeader"] img {{ content:url(data:{tipo};base64,{imagen});
      width:36px !important; height:36px !important; max-width:36px; }}
  {_ABIERTO} [data-testid="stSidebarNavItems"] {{ display:flex; flex-direction:column; align-items:center; gap:8px;
      padding:0 !important; min-height:calc(100vh - 90px); }}
  {_ABIERTO} [data-testid="stSidebarNavItems"] li:has(a[href$="/Ajustes"]) {{ margin-top:auto; }}
  {_ABIERTO} {_ENLACE} {{ position:relative; width:44px; height:44px; margin:0 !important; padding:0 !important;
      justify-content:center; align-items:center; border-radius:10px; }}
  {_ABIERTO} {_ENLACE} > span:first-child {{ margin:0; }}
  {_ABIERTO} {_ENLACE} [data-testid="stIconMaterial"] {{ font-size:22px; }}
  {_ABIERTO} {_ENLACE} > span[label] {{ position:absolute; left:52px; top:50%; transform:translateY(-50%);
      background:#2A2A2A; padding:5px 12px; border-radius:999px; white-space:nowrap; overflow:visible; opacity:0;
      pointer-events:none; box-shadow:0 2px 8px rgba(0,0,0,.25); }}
  {_ABIERTO} {_ENLACE} > span[label] p {{ color:#fff; font-size:13px; }}
  {_ABIERTO} {_ENLACE}:hover > span[label], {_ABIERTO} {_ENLACE}:focus-visible > span[label] {{ opacity:1; }}{insignia}
}}
</style>"""


def estrechar(pendientes: int, icono: Path) -> None:
    st.html(estilo(pendientes, icono))
