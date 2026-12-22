"""De un año simulado a euros: cuánto se tira, cuánto margen se pierde y con qué seguridad.

Coste de pedir mal = valor de lo tirado + margen perdido por los platos que faltan.

Las compras se enseñan aparte y no se suman: lo que se compra o se gasta en platos vendidos (y ya
está descontado en su margen), o se tira (y ya está contado), o sigue en el almacén.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from comanda.compras.simulador import ErrorEstimacion, Resultado

TRAMOS = (("1 a 3", 1, 3), ("4 a 7", 4, 7), ("8 a 10", 8, 10), ("11 o más", 11, 10_000))


@dataclass(frozen=True)
class Costes:
    """Euros por semana medida."""

    compras: np.ndarray
    consumido: np.ndarray
    tirado: np.ndarray
    margen_perdido: np.ndarray
    platos_perdidos: np.ndarray

    @property
    def total(self) -> np.ndarray:
        return self.tirado + self.margen_perdido


def costes(r: Resultado) -> Costes:
    e = r.escenario
    parte = e.parametros["parte_margen_perdida"]
    previas = e.parametros["semanas_previas"]
    tabla = np.zeros((5, e.parametros["semanas_medidas"]))
    for d in r.medido:
        s = d.semana - previas
        for fila, cantidades in enumerate((d.recibido, d.gastado, d.tirado)):
            tabla[fila, s] += sum(c * e.productos[p].coste for p, c in cantidades.items())
        tabla[3, s] += parte * sum(n * e.platos[x].margen for x, n in d.faltan.items())
        tabla[4, s] += sum(d.faltan.values())
    return Costes(*tabla)


def intervalo(semanal: np.ndarray, semilla: int, bloque: int = 4, repeticiones: int = 4000) -> tuple[float, float]:
    """Intervalo del 95 % para la suma del año, remuestreando bloques de semanas seguidas.

    En bloques porque una semana mala arrastra a la siguiente. Con la diferencia semana a semana de
    dos formas de pedir da el intervalo del ahorro.
    """
    n = len(semanal)
    rng = np.random.default_rng(semilla)
    inicios = rng.integers(0, n, size=(repeticiones, -(-n // bloque)))
    indices = (inicios[:, :, None] + np.arange(bloque)) % n
    sumas = semanal[indices.reshape(repeticiones, -1)[:, :n]].sum(axis=1)
    bajo, alto = np.percentile(sumas, [2.5, 97.5])
    return float(bajo), float(alto)


def error_por_dias(errores: list[ErrorEstimacion]) -> list[dict]:
    """Cuánto se separa la existencia estimada de la real según los días sin confirmar.

    Se mide en días de consumo de un laborable: un error de 1 en aguacate son unos 4 kg.
    """
    filas = []
    for nombre, desde, hasta in TRAMOS:
        dias = np.array([(e.estimada - e.real) / e.consumo_diario for e in errores
                         if desde <= e.dias_sin_confirmar <= hasta and e.consumo_diario > 0])
        if len(dias):
            filas.append({"dias": nombre, "casos": len(dias),
                          "error_medio": float(np.abs(dias).mean()),
                          "sesgo": float(dias.mean()),
                          "mas_de_un_dia": float((np.abs(dias) > 1).mean())})
    return filas
