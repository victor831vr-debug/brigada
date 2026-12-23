"""Aspecto de la aplicación: nombre, logos, icono de la pestaña y tema, cargados de una carpeta.

La del repositorio (`app/marca`) es la de Comanda. Quien quiera verla con su propia marca pone otra carpeta con los
mismos archivos en `privado/marca`, que git ignora, y arranca con `python -m comanda.web`. Junto a cada logo en PNG
puede ir su versión vectorial (`.svg`): si está, se usa, porque se ve nítida a cualquier tamaño.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PUBLICA = RAIZ / "app" / "marca"
PRIVADA = RAIZ / "privado" / "marca"
VARIABLE = "COMANDA_MARCA_DIR"
ARCHIVOS = ("marca.toml", "tema.toml", "favicon.png", "logo_menu.png", "logo_acceso.png", "icono.png")


@dataclass(frozen=True)
class Marca:
    nombre: str
    favicon: Path
    logo_menu: Path     # sobre el fondo oscuro del menú lateral
    logo_acceso: Path   # sobre el fondo claro de la pantalla del PIN
    icono: Path         # arriba a la izquierda cuando el menú está recogido
    css: str            # retoques que el tema no cubre; puede estar vacío


def faltan(carpeta: Path) -> list[str]:
    return [a for a in ARCHIVOS if not (carpeta / a).is_file()]


def _logo(carpeta: Path, nombre: str) -> Path:
    """El vectorial si la marca lo trae; si no, el PNG, que Streamlit encoge al ancho pedido y se ve borroso."""
    vectorial = carpeta / f"{nombre}.svg"
    return vectorial if vectorial.is_file() else carpeta / f"{nombre}.png"


def cargar(carpeta: Path) -> Marca:
    if ausentes := faltan(carpeta):
        raise FileNotFoundError(f"A la marca de {carpeta} le faltan: {', '.join(ausentes)}")
    datos = tomllib.loads((carpeta / "marca.toml").read_text(encoding="utf-8"))
    css = carpeta / "estilo.css"
    return Marca(nombre=datos["nombre"], favicon=carpeta / "favicon.png", logo_menu=_logo(carpeta, "logo_menu"),
                 logo_acceso=_logo(carpeta, "logo_acceso"), icono=_logo(carpeta, "icono"),
                 css=css.read_text(encoding="utf-8") if css.is_file() else "")


def activa() -> Marca:
    """La marca de la carpeta que diga `COMANDA_MARCA_DIR`; sin esa variable, la del repositorio.

    La variable la pone `comanda.web` a la vez que el tema, para que logos y colores no se mezclen.
    """
    return cargar(Path(os.environ.get(VARIABLE) or PUBLICA))
