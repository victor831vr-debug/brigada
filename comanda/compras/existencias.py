"""Lo que hay en el almacén: el de verdad y el que se estima sin contar.

existencia estimada = último dato confirmado + recibido - consumo previsto
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from datetime import date, timedelta

from comanda.compras.escenario import Calendario, Escenario, ProductoCompra


class Almacen:
    """Existencias por lotes, en milésimas. Sale primero lo que caduca antes."""

    def __init__(self, productos: dict[str, ProductoCompra]):
        self.productos = productos
        self._lotes: dict[str, deque[list]] = {p: deque() for p in productos}   # [último día útil, cantidad]

    def total(self, producto: str) -> int:
        return sum(lote[1] for lote in self._lotes[producto])

    def valor(self) -> float:
        return sum(self.total(p) * x.coste for p, x in self.productos.items())

    def recibir(self, producto: str, cantidad: int, dia: date) -> None:
        if cantidad > 0:
            ultimo = dia + timedelta(days=self.productos[producto].vida_util - 1)
            self._lotes[producto].append([ultimo, cantidad])

    def gastar(self, producto: str, cantidad: int) -> int:
        """Saca hasta `cantidad` y devuelve lo que ha faltado."""
        lotes = self._lotes[producto]
        while cantidad > 0 and lotes:
            sale = min(cantidad, lotes[0][1])
            lotes[0][1] -= sale
            cantidad -= sale
            if lotes[0][1] == 0:
                lotes.popleft()
        return cantidad

    def tirar_caducado(self, dia: date) -> dict[str, int]:
        """Al cerrar, retira lo que ya no se podrá usar al día siguiente."""
        tirado = {}
        for producto, lotes in self._lotes.items():
            cantidad = 0
            while lotes and lotes[0][0] <= dia:
                cantidad += lotes.popleft()[1]
            if cantidad:
                tirado[producto] = cantidad
        return tirado

    def ajustar(self, producto: str, cantidad: int, dia: date) -> None:
        """Pone la existencia en lo que dice una persona. Lo que sobra se quita del lote más viejo."""
        diferencia = cantidad - self.total(producto)
        if diferencia < 0:
            self.gastar(producto, -diferencia)
        elif self._lotes[producto]:
            self._lotes[producto][-1][1] += diferencia
        else:
            self.recibir(producto, diferencia, dia)

    def faltara(self, producto: str, consumos: Iterable[tuple[date, int]]) -> int:
        """Cuánto faltará para cubrir esos días si no llega nada, contando lo que caduca por el camino."""
        lotes = [list(lote) for lote in self._lotes[producto]]
        falta = 0
        for dia, cantidad in consumos:
            for lote in lotes:
                if lote[0] >= dia and cantidad:
                    sale = min(cantidad, lote[1])
                    lote[1] -= sale
                    cantidad -= sale
            falta += cantidad
        return falta


class ConsumoPrevisto:
    """Lo que se espera gastar cada día, a partir de lo recibido y del calendario.

    La media semanal recibida se reparte según el tipo de día. Las cuatro primeras semanas usan el
    consumo escrito a mano; después, las últimas ocho semanas completas (o las que haya).
    """

    SEMANAS_MINIMAS = 4
    SEMANAS_VENTANA = 8

    def __init__(self, escenario: Escenario):
        self.escenario = escenario
        self.calendario: Calendario = escenario.calendario
        self._recibido: list[dict[str, int]] = []
        self._pesos: list[float] = []
        self._por_peso = {p: x.consumo_semana_escrito / self.calendario.peso_semana
                          for p, x in escenario.productos.items()}

    def cerrar_semana(self, recibido: dict[str, int], dias: list[date]) -> None:
        self._recibido.append(recibido)
        self._pesos.append(sum(self.calendario.peso(d) for d in dias))
        if len(self._recibido) >= self.SEMANAS_MINIMAS:
            ventana = slice(-self.SEMANAS_VENTANA, None)
            peso = sum(self._pesos[ventana])
            for p in self._por_peso:
                self._por_peso[p] = sum(r.get(p, 0) for r in self._recibido[ventana]) / peso

    def laborable(self, producto: str) -> float:
        return self._por_peso[producto]

    def del_dia(self, producto: str, dia: date) -> int:
        grupo = self.escenario.gasto_grupo(dia).get(producto, 0)
        return round(self._por_peso[producto] * self.calendario.peso(dia)) + grupo


class ExistenciaEstimada:
    """Lleva la cuenta sin mirar el almacén. Una persona la corrige solo cuando no cuadra."""

    def __init__(self, escenario: Escenario, consumo: ConsumoPrevisto):
        self.consumo = consumo
        self.almacen = Almacen(escenario.productos)
        self.confirmado: dict[str, date] = {}

    def confirmar(self, producto: str, cantidad: int, dia: date) -> None:
        self.almacen.ajustar(producto, cantidad, dia)
        self.confirmado[producto] = dia

    def pasar_dia(self, dia: date) -> None:
        for producto in self.almacen.productos:
            self.almacen.gastar(producto, self.consumo.del_dia(producto, dia))
        self.almacen.tirar_caducado(dia)

    def dias_sin_confirmar(self, producto: str, dia: date) -> int:
        return (dia - self.confirmado[producto]).days

    def por_confirmar(self, dia: date, maximo: int, dias: int) -> list[str]:
        """Los productos que más tiempo llevan sin que nadie los mire, como mucho `maximo`."""
        viejos = [p for p in self.almacen.productos if self.dias_sin_confirmar(p, dia) > dias]
        return sorted(viejos, key=lambda p: (self.confirmado[p], p))[:maximo]
