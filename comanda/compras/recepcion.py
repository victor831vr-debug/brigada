"""Qué hacer cuando un pedido no llega entero: qué falta, si hace falta pedirlo ya y para qué día.

La cantidad sale del mismo cálculo que un pedido normal, contando solo hasta el reparto siguiente. Aquí
no se decide nada: lo que sale es una propuesta con las dos aprobaciones de siempre.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date

from comanda.compras.escenario import UN_DIA
from comanda.compras.estado import Estado
from comanda.compras.propuesta import Propuesta, proponer

DIAS_PARA_PREGUNTAR = 3         # el día en que tocaba y los dos siguientes
CASI_TODO = 0.9                 # el peso nunca es exacto: 4,8 kg de 5 no es que falte
HAY_URGENTE = "Ya hay un pedido urgente aprobado por esto. Para corregirlo, quita antes esa aprobación con «Cambiar»."
PLAZO = 7                       # hasta cuántos días se busca uno en el que pueda venir


@dataclass(frozen=True)
class Recepcion:
    """Un pedido que ya tenía que haber llegado. Las cantidades van en formatos, como en el pedido."""

    pedido_id: int
    proveedor: str
    dia: date                                       # cuándo tocaba, contando si avisó de que venía otro día
    pedidas: Mapping[str, int]
    unidades: Mapping[str, str]                     # en qué se compra cada producto
    segun_documento: Mapping[str, int] | None = None    # lo que dice el albarán aprobado, si lo hay
    llegaron: Mapping[str, int] | None = None       # lo que ha contestado la persona
    sin_enviar: bool = False                        # el mensaje se aprobó, pero no consta que se enviara

    @property
    def faltan(self) -> frozenset[str]:
        """Los productos que no llegaron o llegaron a medias, según la persona."""
        return frozenset() if self.llegaron is None else frozenset(
            p for p, n in self.pedidas.items() if self.llegaron.get(p, 0) < n)


def en_formatos(cantidad: float, formato: float, pedidas: int) -> int:
    """Cuántos de los formatos pedidos trae un documento."""
    if cantidad >= CASI_TODO * pedidas * formato:
        return pedidas
    return max(0, int(cantidad / formato + 1 - CASI_TODO))


def puede_venir(estado: Estado, proveedor: str) -> date | None:
    """El primer día laborable en el que podría hacer un viaje aparte."""
    for n in range(1, PLAZO + 1):
        dia = estado.hoy + n * UN_DIA
        if dia.weekday() != 6 and not estado.local.calendario.sin_reparto(dia) \
                and (proveedor, dia) not in estado.local.anuladas:
            return dia
    return None


def proponer_urgente(estado: Estado, r: Recepcion, unidades: Mapping[str, str]) -> Propuesta | None:
    """Lo que no llegó, para el primer día posible. None si el reparto normal viene antes o ese mismo día."""
    dia = puede_venir(estado, r.proveedor)
    siguiente = next(iter(estado.proximas(r.proveedor, 1)), None)
    if dia is None or siguiente is None or siguiente.real <= dia:
        return None
    con_viaje = replace(estado, local=replace(estado.local, anadidas=estado.local.anadidas | {(r.proveedor, dia)}))
    completa = proponer(con_viaje, r.proveedor, unidades)
    return replace(completa, lineas=_solo(completa.lineas, r.faltan), sin_pedir=_solo(completa.sin_pedir, r.faltan),
                   repone=(r.pedido_id, r.dia))


def _solo(lineas: Iterable, productos: Collection[str]) -> tuple:
    return tuple(x for x in lineas if x.producto in productos)
