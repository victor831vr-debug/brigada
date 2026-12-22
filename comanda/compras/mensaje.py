"""El mensaje al proveedor. Las líneas las pone el código a partir del pedido aprobado.

La persona escribe alrededor (saludo, texto y despedida), pero no puede tocar la fecha ni las líneas. Aquí
no hay ninguna forma de enviar un correo de verdad.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime

from comanda.compras.propuesta import dia_largo
from comanda.textos import una_linea

SALUDO_MAXIMO = 100
NOTA_MAXIMA = 500
DESPEDIDA_MAXIMA = 300
DESPEDIDA = "¿Nos confirmáis que os llega bien?\n\nGracias."
_NUMERO = r"(\d|\b(dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce|quince|veinte|media))"
_UNIDAD = (r"(kg|kilos?|g|gramos?|l|litros?|uds?|unidad(es)?|cajas?|sacos?|botes?|botellas?|bolsas?|bandejas?|barras?|"
           r"docenas?|packs?|garrafas?|piezas?)")
_CANTIDAD = re.compile(rf"{_NUMERO}\s*{_UNIDAD}\b", re.IGNORECASE)


class EnvioNoPermitido(RuntimeError):
    """Falta una aprobación, o lo aprobado ya no es lo que se quiere enviar."""


@dataclass(frozen=True)
class Mensaje:
    destinatario: str | None
    asunto: str
    cuerpo: str
    nota: str = ""
    saludo: str = ""
    despedida: str = ""


@dataclass(frozen=True)
class Trato:
    """Cómo se escribe a un proveedor, según su ficha. Lo que está vacío usa el texto general."""

    contacto: str = ""
    saludo: str = ""
    despedida: str = ""
    texto: str = ""               # lo que va siempre después del pedido

    def general(self, proveedor: str) -> str:
        return f"Hola, {una_linea(self.contacto or proveedor)}:"

    def con_textos(self, proveedor: str, *, saludo: str | None = None, nota: str | None = None,
                   despedida: str | None = None) -> Trato:
        """Recuerda los textos que se le dan. Los generales no se guardan: así siguen al contacto si cambia."""
        nuevo = self
        if saludo is not None:
            saludo = limpiar(saludo, SALUDO_MAXIMO, lineas=False)
            nuevo = replace(nuevo, saludo="" if saludo == self.general(proveedor) else saludo)
        if nota is not None:
            nuevo = replace(nuevo, texto=limpiar(nota, NOTA_MAXIMA))
        if despedida is not None:
            despedida = limpiar(despedida, DESPEDIDA_MAXIMA)
            nuevo = replace(nuevo, despedida="" if despedida == DESPEDIDA else despedida)
        return nuevo


@dataclass(frozen=True)
class Enviado:
    proveedor: str
    entrega: date
    mensaje: Mensaje
    canal: str                    # simulado | manual
    cuando: datetime
    sin_tocar: bool | None = None   # se aprobó tal como se propuso; None si no se anotó


def redactar(proveedor: str, destinatario: str | None, entrega: date, lineas: Sequence[tuple[str, int, str]],
             trato: Trato | None = None, *, saludo: str = "", nota: str | None = None, despedida: str = "",
             apuntado: str = "", repone: date | None = None) -> Mensaje:
    """`lineas`: (nombre en los documentos del proveedor, formatos, unidad de compra).

    Un saludo o una despedida vacíos salen de la ficha y, si tampoco están ahí, del texto general. Sin `nota`
    va el texto fijo de la ficha y lo `apuntado` para esta entrega; una nota vacía los quita. `repone` es el día
    del pedido que no llegó entero, si este es urgente.
    """
    trato = trato or Trato()
    saludo = limpiar(saludo, SALUDO_MAXIMO, lineas=False) or trato.saludo or trato.general(proveedor)
    despedida = limpiar(despedida, DESPEDIDA_MAXIMA) or trato.despedida or DESPEDIDA
    falta = f"Es lo que no nos llegó del pedido del {dia_largo(repone)}. Si no podéis traerlo ese día, " \
            "decídnoslo, por favor." if repone else ""
    nota = limpiar("\n".join(x for x in (falta, trato.texto, apuntado) if x) if nota is None else nota, NOTA_MAXIMA)
    tipo = "Pedido urgente" if repone else "Pedido"
    # El nombre viene de la factura del proveedor: en una sola línea, para que no pueda añadir otra al pedido.
    filas = "\n".join(f"- {n} {_plural(una_linea(unidad, 30), n)} · {una_linea(nombre)}"
                      for nombre, n, unidad in lineas)
    partes = [saludo, f"Para la entrega del {dia_largo(entrega)} necesitamos:", filas, *([nota] if nota else []),
              despedida]
    return Mensaje(destinatario or None, f"{tipo} para el {dia_largo(entrega)}", "\n\n".join(partes), nota, saludo,
                   despedida)


def limpiar(texto: str, maximo: int, *, lineas: bool = True) -> str:
    """Quita espacios de más y recorta. Con `lineas=False` lo deja en una sola línea."""
    if not lineas:
        return una_linea(texto, maximo)
    junto = "\n".join(una_linea(x, maximo) for x in texto.splitlines())
    return re.sub(r"\n{3,}", "\n\n", junto).strip()[:maximo].rstrip()


def parece_una_cantidad(texto: str) -> bool:
    """Una ayuda para avisar («añade 2 cajas»). No lo ve todo: «otra caja» se le escapa."""
    return bool(_CANTIDAD.search(texto))


def _plural(unidad: str, n: int) -> str:
    return unidad if n == 1 or unidad in ("ud", "kg", "l") else f"{unidad}s"
