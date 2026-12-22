"""La revisión periódica: lo que se ha corregido y contado, junto y de una vez.

Reúne las preguntas pendientes para no interrumpir el pedido de cada día. Nada se ajusta sin respuesta.
Al cerrarla, la persona dice cuándo toca la siguiente.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean

from comanda.compras.aprender import Decision

FRECUENCIAS = {7: "Cada semana", 30: "Cada mes", 60: "Cada dos meses"}
CONTEOS_SEGUIDOS = 3
DESVIO_MINIMO = 0.15        # por debajo no se avisa: contar tampoco es exacto


@dataclass(frozen=True)
class Conteo:
    """Lo contado frente a lo que se creía, en milésimas."""

    producto: str
    contado: int
    estimado: int

    @property
    def desvio(self) -> float:
        """Entre -1 y 1. -0,2 = había un 20 % menos de lo que se creía."""
        mayor = max(self.contado, self.estimado)
        return (self.contado - self.estimado) / mayor if mayor else 0.0


@dataclass(frozen=True)
class Cifras:
    """Cuántas líneas y cuántos correos se aprobaron tal como se propusieron."""

    lineas_iguales: int = 0
    lineas: int = 0
    correos_iguales: int = 0
    correos: int = 0


@dataclass(frozen=True)
class Revision:
    hoy: date
    ultima: date | None                 # None: todavía no se ha hecho ninguna
    cada_dias: int
    ahora: Cifras
    antes: Cifras                       # el periodo anterior, igual de largo
    cambiadas: Sequence[Decision]       # las líneas corregidas desde la última revisión
    desvios: Mapping[str, float]        # producto -> desvío medio, si siempre va en el mismo sentido

    @property
    def proxima(self) -> date | None:
        return self.ultima + timedelta(days=self.cada_dias) if self.ultima else None

    @property
    def toca(self) -> bool:
        return self.proxima is None or self.hoy >= self.proxima


def periodos(hoy: date, ultima: date | None, cada_dias: int) -> tuple[date, date]:
    """(desde cuándo se mira, desde cuándo se compara). Los dos días quedan fuera de su periodo."""
    desde = ultima or hoy - timedelta(days=cada_dias)
    return desde, desde - max(hoy - desde, timedelta(days=1))


def cifras(decisiones: Sequence[Decision], sin_tocar: Sequence[bool]) -> Cifras:
    return Cifras(sum(d.propuesta == d.decidida for d in decisiones), len(decisiones), sum(sin_tocar), len(sin_tocar))


def desvios(conteos: Mapping[str, Sequence[Conteo]]) -> dict[str, float]:
    """Los productos cuyos últimos conteos se desvían siempre hacia el mismo lado. `conteos`: de viejo a nuevo."""
    salida = {}
    for producto, suyos in conteos.items():
        ultimos = [c.desvio for c in suyos[-CONTEOS_SEGUIDOS:]]
        if len(ultimos) == CONTEOS_SEGUIDOS and (all(d >= DESVIO_MINIMO for d in ultimos)
                                                 or all(d <= -DESVIO_MINIMO for d in ultimos)):
            salida[producto] = mean(ultimos)
    return salida
