"""Textos que escribió otra persona: el proveedor en su factura o quien rellena una ficha.

Llegan a la base, a la pantalla, al correo del pedido y a una hoja de cálculo. Aquí se deja cada texto en una
sola línea, con un largo razonable, y se escribe de forma que en pantalla sea siempre texto.
"""

from __future__ import annotations

import re
import unicodedata


def una_linea(texto: str, maximo: int = 200) -> str:
    """Sin saltos de línea, caracteres de control ni caracteres invisibles, y recortado."""
    visibles = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in texto
                       if unicodedata.category(c) not in ("Cf", "Cs", "Co", "Cn"))
    return " ".join(visibles.split())[:maximo].rstrip()


def literal(texto: str) -> str:
    """El mismo texto para Markdown, sin que salgan enlaces, imágenes ni formatos."""
    return re.sub(r"([\\`*_{}\[\]()#+.!|<>$~:@-])", r"\\\1", texto)


def nombre_propio(texto: str) -> str:
    """El nombre de un proveedor o de un producto: sale en títulos y botones, así que no lleva signos de formato."""
    return una_linea(re.sub(r"[\\`*_{}\[\]|<>$~:]", " ", texto), 120)


def celda(texto):
    """Para una hoja de cálculo: un texto que empieza como una fórmula lleva delante un apóstrofo."""
    if isinstance(texto, str) and texto.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + texto
    return texto
