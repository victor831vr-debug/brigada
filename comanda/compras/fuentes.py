"""De dónde salen los datos de la pantalla Pedidos: el restaurante ficticio o la base de datos.

Las dos fuentes ofrecen lo mismo, así que la pantalla no distingue. La ficticia vive en memoria y
nunca se guarda. Ninguna envía correos de verdad: la ficticia los deja en un buzón de mentira y la
real anota que la persona ya lo ha enviado por su cuenta.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from functools import lru_cache
from statistics import median
from typing import Protocol
from zoneinfo import ZoneInfo

from comanda.compras.aprender import Decision, Sugerencia, sugerir
from comanda.compras.escenario import ProductoCompra, cargar_escenario
from comanda.compras.estado import Estado
from comanda.compras.mensaje import Enviado, EnvioNoPermitido, Mensaje, Trato, redactar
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
    """Un pedido decidido. Pasa por aprobado, mensaje_aprobado y enviado, o se queda en descartado."""

    id: int
    proveedor: str
    entrega: date
    estado: str
    lineas: Mapping[str, int] = field(default_factory=dict)     # producto -> formatos
    importe: float = 0.0
    filas: tuple[tuple[str, int, str], ...] = ()    # (nombre del proveedor, formatos, unidad): lo que va en el mensaje
    mensaje: Mensaje | None = None                  # el aprobado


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
    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
                motivos: Mapping[str, str] | None = None) -> int: ...
    def descartar(self, propuesta: Propuesta, motivo: str) -> None: ...
    def anular(self, pedido_id: int) -> None: ...
    def redactar(self, pedido: PedidoGuardado, *, saludo: str = "", nota: str = "",
                 despedida: str = "") -> Mensaje: ...
    def recordar_textos(self, proveedor: str, visto: Mensaje) -> None: ...
    def aprobar_mensaje(self, pedido_id: int, visto: Mensaje) -> None: ...
    def marcar_enviado(self, pedido_id: int) -> None: ...
    def enviados(self) -> list[Enviado]: ...
    def sugerencias(self) -> dict[str, Sugerencia]: ...
    def responder(self, sugerencia: Sugerencia, respuesta: str) -> float: ...
    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]: ...


def decisiones(estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
               motivos: Mapping[str, str]) -> list[Decision]:
    """Todas las líneas propuestas, cambiadas o no, y las que añadió la persona."""
    propuestas = {x.producto for x in propuesta.lineas}
    return [Decision(x.producto, x.formatos, formatos.get(x.producto, 0),
                     estado.local.productos[x.producto].formato, x.calculo.al_llegar,
                     motivos.get(x.producto) if formatos.get(x.producto, 0) != x.formatos else None)
            for x in (*propuesta.lineas, *propuesta.sin_pedir)
            if x.producto in propuestas or formatos.get(x.producto, 0)]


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
    _enviados: list[Enviado] = field(default_factory=list)
    _decisiones: dict[int, list[Decision]] = field(default_factory=dict)   # por pedido, de viejo a nuevo
    _contestadas: dict[str, int] = field(default_factory=dict)             # producto -> última decisión ya contestada
    _tratos: dict[str, Trato] = field(default_factory=dict)
    _ultimo_id: int = 0

    def __post_init__(self):
        origen = _estado_simulado(self.hoy)
        # El restaurante no cambia; la existencia sí, porque se corrige en la pantalla.
        self.estado = replace(origen, ajustes={},
                              estimada=copy.deepcopy(origen.estimada, {id(origen.local): origen.local}))
        # Tres pedidos anteriores inventados en los que se pidió más tomate, para que la demo enseñe la pregunta.
        self._decisiones = {-i: [Decision("tomate", 16, n, 1000, 4000, "costumbre", -i)]
                            for i, n in ((3, 18), (2, 19), (1, 18))}
        self._tratos = {c: Trato(p.contacto) for c, p in origen.local.proveedores.items()}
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

    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
                motivos: Mapping[str, str] | None = None) -> int:
        lineas = {p: n for p, n in formatos.items() if n > 0}
        if not lineas:
            raise ValueError("Un pedido sin líneas no se aprueba: descártalo.")
        clave = (propuesta.proveedor, propuesta.entrega.real)
        vivo = self._pedidos.get(clave)
        if vivo and vivo.estado != "descartado":
            return vivo.id
        importe = sum(n * estado.local.productos[p].precio_formato for p, n in lineas.items())
        refs = {p: self.referencia(p, propuesta.proveedor) for p in lineas}
        nuevo = PedidoGuardado(self._id(), *clave, "aprobado", lineas, round(importe, 2),
                               tuple((refs[p].nombre, n, refs[p].unidad_compra) for p, n in lineas.items()))
        self._pedidos[clave] = nuevo
        self._decisiones[nuevo.id] = [replace(d, id=self._id())
                                      for d in decisiones(estado, propuesta, formatos, motivos or {})]
        self._rehacer_en_camino(estado)
        return nuevo.id

    def _id(self) -> int:
        self._ultimo_id += 1
        return self._ultimo_id

    def descartar(self, propuesta: Propuesta, motivo: str) -> None:
        clave = (propuesta.proveedor, propuesta.entrega.real)
        self._pedidos[clave] = PedidoGuardado(self._id(), *clave, "descartado")

    def _buscar(self, pedido_id: int) -> PedidoGuardado:
        pedido = next((p for p in self._pedidos.values() if p.id == pedido_id), None)
        if pedido is None:
            raise EnvioNoPermitido("Ese pedido ya no está aprobado.")
        return pedido

    def anular(self, pedido_id: int) -> None:
        if self._buscar(pedido_id).estado == "enviado":
            raise EnvioNoPermitido("Ya se ha enviado: no se puede quitar la aprobación.")
        self._pedidos = {k: p for k, p in self._pedidos.items() if p.id != pedido_id}
        self._decisiones.pop(pedido_id, None)
        self._rehacer_en_camino(self.estado)

    def redactar(self, pedido: PedidoGuardado, *, saludo: str = "", nota: str = "", despedida: str = "") -> Mensaje:
        proveedor = self.estado.local.proveedores[pedido.proveedor]
        return redactar(proveedor.nombre, proveedor.email_pedidos, pedido.entrega, pedido.filas,
                        self._tratos[pedido.proveedor], saludo=saludo, nota=nota, despedida=despedida)

    def recordar_textos(self, proveedor: str, visto: Mensaje) -> None:
        self._tratos[proveedor] = self._tratos[proveedor].con_textos(self.nombre_proveedor(proveedor), visto.saludo,
                                                                     visto.despedida)

    def aprobar_mensaje(self, pedido_id: int, visto: Mensaje) -> None:
        pedido = self._buscar(pedido_id)
        if pedido.estado in ("mensaje_aprobado", "enviado"):
            return
        if pedido.estado != "aprobado":
            raise EnvioNoPermitido("Falta aprobar el pedido.")
        if visto != self.redactar(pedido, saludo=visto.saludo, nota=visto.nota, despedida=visto.despedida):
            raise EnvioNoPermitido("El mensaje ha cambiado desde que lo viste. Vuelve a leerlo.")
        self._pedidos[pedido.proveedor, pedido.entrega] = replace(pedido, estado="mensaje_aprobado", mensaje=visto)

    def marcar_enviado(self, pedido_id: int) -> None:
        """Deja el mensaje en el buzón ficticio."""
        pedido = self._buscar(pedido_id)
        if pedido.estado == "enviado":
            return
        if pedido.estado != "mensaje_aprobado":
            raise EnvioNoPermitido("Falta aprobar el mensaje.")
        self._pedidos[pedido.proveedor, pedido.entrega] = replace(pedido, estado="enviado")
        self._enviados.append(Enviado(self.nombre_proveedor(pedido.proveedor), pedido.entrega, pedido.mensaje,
                                      "simulado", datetime.now(ZoneInfo("Europe/Madrid"))))

    def enviados(self) -> list[Enviado]:
        return self._enviados[::-1]

    def sugerencias(self) -> dict[str, Sugerencia]:
        salida = {}
        for p in self.estado.local.productos:
            suyas = [d for ds in self._decisiones.values() for d in ds
                     if d.producto == p and (p not in self._contestadas or d.id > self._contestadas[p])]
            s = sugerir(suyas, self.estado.ajustes.get(p, 1.0))
            if s:
                salida[p] = s
        return salida

    def responder(self, sugerencia: Sugerencia, respuesta: str) -> float:
        p, factor = sugerencia.producto, sugerencia.tras(respuesta)
        self._contestadas[p] = sugerencia.decisiones[-1].id
        self.estado.ajustes = {**self.estado.ajustes, p: factor}
        return factor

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
