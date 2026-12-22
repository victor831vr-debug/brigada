"""El mensaje al proveedor. Las líneas las pone el código a partir del pedido aprobado.

La persona solo puede añadir una nota: así el texto no puede decir otra cosa que lo aprobado. Aquí no
hay ninguna forma de enviar un correo de verdad.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from comanda.compras.propuesta import dia_largo

NOTA_MAXIMA = 200


class EnvioNoPermitido(RuntimeError):
    """Falta una aprobación, o lo aprobado ya no es lo que se quiere enviar."""


@dataclass(frozen=True)
class Mensaje:
    destinatario: str | None
    asunto: str
    cuerpo: str
    nota: str = ""


@dataclass(frozen=True)
class Enviado:
    proveedor: str
    entrega: date
    mensaje: Mensaje
    canal: str                    # simulado | manual
    cuando: datetime


def redactar(proveedor: str, destinatario: str | None, entrega: date, lineas: Sequence[tuple[str, int, str]],
             nota: str = "") -> Mensaje:
    """Plantilla fija. `lineas`: (nombre en los documentos del proveedor, formatos, unidad de compra)."""
    nota = " ".join(nota.split())[:NOTA_MAXIMA]
    filas = "\n".join(f"- {n} {_plural(unidad, n)} · {nombre}" for nombre, n, unidad in lineas)
    partes = [f"Hola, {proveedor}:", f"Para la entrega del {dia_largo(entrega)} necesitamos:", filas,
              *([nota] if nota else []), "¿Nos confirmáis que os llega bien?", "Gracias."]
    return Mensaje(destinatario or None, f"Pedido para el {dia_largo(entrega)}", "\n\n".join(partes), nota)


def _plural(unidad: str, n: int) -> str:
    return unidad if n == 1 or unidad in ("ud", "kg", "l") else f"{unidad}s"
