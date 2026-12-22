"""Lo que se sabe del almacén al cerrar un día: de ahí sale cada propuesta de pedido.

El simulador lo trae hecho. Con datos de verdad se reconstruye pasando los días uno a uno por lo
recibido y lo confirmado (`reconstruir`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from comanda.compras.calculo import Datos
from comanda.compras.escenario import UN_DIA, Entrega, Local, ProductoCompra
from comanda.compras.existencias import ConsumoPrevisto, ExistenciaEstimada


@dataclass(frozen=True)
class Movimiento:
    """Algo recibido (negativo si se devolvió) o confirmado por una persona, en milésimas."""

    fecha: date
    producto: str
    cantidad: int
    origen: str = "recibido"       # recibido | conteo | correccion | queda_poco


@dataclass
class Estado:
    local: Local
    hoy: date                      # ya cerrado
    estimada: ExistenciaEstimada
    consumo: ConsumoPrevisto
    por_dia: Mapping[str, list[float]]                 # lo pedido otras veces, por día cubierto
    variabilidad: float
    en_camino: Mapping[str, list[tuple[date, int]]] = field(default_factory=dict)   # aprobado y sin recibir
    ajustes: Mapping[str, float] = field(default_factory=dict)     # los que ha aceptado la persona
    excluidos: frozenset[tuple[str, date]] = frozenset()           # (producto, entrega) que se ha dicho no pedir
    notas: Mapping[tuple[str, date], str] = field(default_factory=dict)   # (proveedor, entrega) -> texto del mensaje

    def hay(self, producto: str) -> int:
        return self.estimada.almacen.total(producto)

    def dias_sin_confirmar(self, producto: str) -> int:
        return self.estimada.dias_sin_confirmar(producto, self.hoy)

    def proximas(self, proveedor: str, n: int = 3) -> list[Entrega]:
        return [e for e in self.local.entregas[proveedor] if e.real > self.hoy][:n]

    def dias_que_dura(self, producto: str, maximo: int = 60) -> int:
        """Cuántos días completos aguanta lo que hay, contando lo que caduca."""
        for n in range(1, maximo + 1):
            dias = [self.hoy + i * UN_DIA for i in range(1, n + 1)]
            if self.estimada.almacen.faltara(producto, [(d, self.consumo.del_dia(producto, d)) for d in dias]):
                return n - 1
        return maximo

    def consumos_dudosos(self) -> list[tuple[str, int, int]]:
        """(producto, gasto semanal según las compras, el escrito en su ficha) si uno dobla al otro.

        Suele querer decir que faltan albaranes por subir: el cálculo pediría de menos sin avisar.
        """
        dudosos = []
        for p, x in self.local.productos.items():
            aprendido = round(self.consumo.laborable(p) * self.local.calendario.peso_semana)
            escrito = x.consumo_semana_escrito
            if escrito and not 0.5 <= aprendido / escrito <= 2:
                dudosos.append((p, aprendido, escrito))
        return dudosos

    def con_proveedor(self, producto: str, otro: ProductoCompra) -> Estado:
        """El mismo estado, pero comprando ese producto a otro proveedor."""
        local = replace(self.local, productos={**self.local.productos, producto: otro})
        return replace(self, local=local)

    def datos(self, producto: str, entrega: Entrega, siguiente: Entrega) -> Datos:
        x = self.local.productos[producto]
        cubrir = (siguiente.real - entrega.real).days
        segunda = next((e.real for e in self.local.entregas[x.proveedor] if e.real > siguiente.real),
                       siguiente.real + timedelta(days=7))
        antes = (entrega.real - self.hoy).days - 1
        return Datos(
            formato=x.formato,
            precio_formato=x.precio_formato,
            maximo=x.maximo,
            lotes=self.estimada.almacen.lotes(producto, entrega.real),
            consumos=[self.consumo.del_dia(producto, entrega.real + i * UN_DIA) for i in range(cubrir)],
            vida_util=x.vida_util,
            dias_hasta_la_segunda=(segunda - entrega.real).days,
            gasto_diario=self.consumo.laborable(producto),
            dias_sin_confirmar=self.dias_sin_confirmar(producto),
            coste_de_faltar=self.local.coste_de_faltar[producto],
            en_camino=sum(c for d, c in self.en_camino.get(producto, [])
                          if self.hoy < d < siguiente.real and (x.proveedor, d) not in self.local.anuladas),
            antes_de_llegar=sum(self.consumo.del_dia(producto, self.hoy + i * UN_DIA) for i in range(1, antes + 1)),
            variabilidad=self.variabilidad,
            pedidos_por_dia=self.por_dia.get(producto, []),
            ajuste=self.ajustes.get(producto, 1.0),
        )


def reconstruir(local: Local, movimientos: Iterable[Movimiento], hoy: date, variabilidad: float,
                en_camino: Mapping[str, list[tuple[date, int]]] | None = None) -> Estado:
    """Rehace la existencia estimada desde el primer movimiento hasta el cierre de `hoy`.

    Cada día entra lo recibido, sale el consumo previsto, se descarta lo caducado y manda lo que haya
    dicho una persona. Las semanas acaban en domingo; un conteo hecho ese día sirve además para saber
    cuánto se gastó.
    """
    por_fecha: dict[date, list[Movimiento]] = defaultdict(list)
    for m in movimientos:
        if m.producto in local.productos and m.fecha <= hoy:
            por_fecha[m.fecha].append(m)
    consumo = ConsumoPrevisto(local)
    estimada = ExistenciaEstimada(local, consumo)
    primero = min(por_fecha, default=hoy)
    lunes = primero - timedelta(days=primero.weekday())
    estimada.confirmado = dict.fromkeys(local.productos, lunes)
    recibido: dict[str, int] = defaultdict(int)
    por_dia: dict[str, list[float]] = defaultdict(list)
    for i in range((hoy - lunes).days + 1):
        dia = lunes + i * UN_DIA
        conteo = {}
        for m in por_fecha[dia]:
            if m.origen == "recibido":
                recibido[m.producto] += m.cantidad
                if m.cantidad > 0:
                    estimada.almacen.recibir(m.producto, m.cantidad, dia)
                    por_dia[m.producto].append(m.cantidad / _dias_hasta_la_siguiente(local, m.producto, dia))
                else:                  # una devolución: sale del almacén y no es un pedido
                    estimada.almacen.gastar(m.producto, -m.cantidad)
        estimada.pasar_dia(dia)
        for m in por_fecha[dia]:
            if m.origen != "recibido":
                estimada.confirmar(m.producto, m.cantidad, dia)
                if m.origen == "conteo":
                    conteo[m.producto] = m.cantidad
        if dia.weekday() == 6:
            consumo.cerrar_semana(recibido, [dia - j * UN_DIA for j in range(7)], conteo)
            recibido = defaultdict(int)
    return Estado(local, hoy, estimada, consumo, por_dia, variabilidad, en_camino or {})


def _dias_hasta_la_siguiente(local: Local, producto: str, dia: date) -> int:
    entregas = local.entregas.get(local.productos[producto].proveedor, [])
    return next(((e.real - dia).days for e in entregas if e.real > dia), 7)
