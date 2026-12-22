"""De dónde salen los datos de la pantalla Pedidos: el restaurante ficticio o la base de datos.

Las dos fuentes ofrecen lo mismo, así que la pantalla no distingue. La ficticia vive en memoria y
nunca se guarda. Ninguna envía nada: aprobar un pedido solo lo deja listo para el paso siguiente.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from statistics import median
from typing import Protocol

from comanda.compras.escenario import ProductoCompra, cargar_escenario
from comanda.compras.estado import Estado
from comanda.compras.propuesta import Propuesta
from comanda.compras.simulador import simular
from comanda.sinteticos import maestros, precios

DIAS_DEMO = {
    "Un jueves normal": date(2026, 3, 5),
    "Viene un grupo de 20 el sábado": date(2026, 9, 17),
    "El lunes es festivo y no hay reparto": date(2026, 10, 8),
}


@dataclass(frozen=True)
class Referencia:
    """Cómo llama el proveedor al producto y en qué lo vende."""

    nombre: str
    unidad_compra: str
    dias_del_precio: int | None = None      # antigüedad del precio; None si no hay fecha


@dataclass(frozen=True)
class PedidoGuardado:
    id: int
    estado: str                             # aprobado | descartado
    lineas: Mapping[str, int]               # producto -> formatos
    importe: float


@dataclass(frozen=True)
class Conteo:
    """Lo contado frente a lo que se creía, en milésimas."""

    producto: str
    contado: int
    estimado: int


class Fuente(Protocol):
    simulada: bool
    hoy: date
    estado: Estado
    unidades: Mapping[str, str]
    ofertas: Mapping[str, Sequence[ProductoCompra]]
    sin_ficha: Sequence[str]

    def referencia(self, producto: str, proveedor: str) -> Referencia: ...
    def nombre_proveedor(self, proveedor: str) -> str: ...
    def pedido(self, proveedor: str, entrega: date) -> PedidoGuardado | None: ...
    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int]) -> int: ...
    def descartar(self, propuesta: Propuesta, motivo: str) -> None: ...
    def anular(self, pedido_id: int) -> None: ...
    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]: ...


@lru_cache(maxsize=1)
def _escenario():
    return cargar_escenario()


@lru_cache(maxsize=len(DIAS_DEMO))
def _estado_simulado(hoy: date) -> Estado:
    return simular(_escenario(), "reglas", hasta=hoy).estado


def _ofertas_ficticias(productos: Mapping[str, ProductoCompra]) -> dict[str, list[ProductoCompra]]:
    """Las alternativas del distribuidor que ya usa la pantalla Precios, al último precio normal."""
    observaciones, _, nombres = precios.generar()
    codigo = {i: c for i, c in enumerate(dict.fromkeys(a.proveedor for a in maestros.catalogo()), start=1)}
    vistos: dict[tuple[str, str], list[float]] = {}
    for o in observaciones:
        vistos.setdefault((nombres[o.producto_id], codigo[o.proveedor_id]), []).append(o.precio)
    ofertas: dict[str, list[ProductoCompra]] = {}
    for (producto, proveedor), serie in vistos.items():
        x = productos.get(producto)
        if x and proveedor != x.proveedor:
            precio = round(median(serie[-5:]) * x.formato / 1000, 2)
            ofertas.setdefault(producto, []).append(replace(x, proveedor=proveedor, precio_formato=precio))
    return ofertas


@dataclass
class FuenteFicticia:
    hoy: date
    simulada: bool = True
    sin_ficha: Sequence[str] = ()
    estado: Estado = field(init=False)
    _pedidos: dict[tuple[str, date], PedidoGuardado] = field(default_factory=dict)

    def __post_init__(self):
        origen = _estado_simulado(self.hoy)
        # El restaurante no cambia; la existencia sí, porque se corrige en la pantalla.
        self.estado = replace(origen, estimada=copy.deepcopy(origen.estimada, {id(origen.local): origen.local}))
        self.unidades = {n: p.unidad_base for n, p in maestros.productos().items()}
        self.ofertas = _ofertas_ficticias(origen.local.productos)
        self._referencias = {}
        for a in maestros.catalogo():
            self._referencias.setdefault(a.producto, Referencia(a.nombre_en_documento, a.unidad_compra))

    def referencia(self, producto: str, proveedor: str) -> Referencia:
        return self._referencias[producto]

    def nombre_proveedor(self, proveedor: str) -> str:
        return self.estado.local.proveedores[proveedor].nombre

    def pedido(self, proveedor: str, entrega: date) -> PedidoGuardado | None:
        return self._pedidos.get((proveedor, entrega))

    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int]) -> int:
        lineas = {p: n for p, n in formatos.items() if n > 0}
        clave = (propuesta.proveedor, propuesta.entrega.real)
        vivo = self._pedidos.get(clave)
        if vivo and vivo.estado == "aprobado":
            return vivo.id
        importe = sum(n * estado.local.productos[p].precio_formato for p, n in lineas.items())
        nuevo = PedidoGuardado(len(self._pedidos) + 1, "aprobado", lineas, round(importe, 2))
        self._pedidos[clave] = nuevo
        self._rehacer_en_camino(estado)
        return nuevo.id

    def descartar(self, propuesta: Propuesta, motivo: str) -> None:
        self._pedidos[propuesta.proveedor, propuesta.entrega.real] = PedidoGuardado(
            len(self._pedidos) + 1, "descartado", {}, 0.0)

    def anular(self, pedido_id: int) -> None:
        self._pedidos = {k: p for k, p in self._pedidos.items() if p.id != pedido_id}
        self._rehacer_en_camino(self.estado)

    def _rehacer_en_camino(self, estado: Estado) -> None:
        en_camino: dict[str, list[tuple[date, int]]] = {}
        for (_, entrega), pedido in self._pedidos.items():
            for p, n in pedido.lineas.items():
                en_camino.setdefault(p, []).append((entrega, n * estado.local.productos[p].formato))
        self.estado.en_camino = en_camino

    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]:
        conteos = [Conteo(p, c, self.estado.hay(p)) for p, c in cantidades.items()]
        for c in conteos:
            self.estado.estimada.confirmar(c.producto, c.contado, self.hoy)
        return conteos
