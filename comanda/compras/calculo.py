"""Cuánto pedir de un producto. Las mismas cuentas sirven al simulador y a la pantalla.

pedir = lo que falta para llegar a la entrega siguiente + colchón, sin pasar de lo que cabe

El colchón compara lo que cuesta quedarse corto (margen perdido) con lo que cuesta tirar, y crece
con los días que hay que cubrir y con los que lleva la existencia sin que nadie la confirme.
Todas las cantidades van en milésimas de la unidad base.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import ceil, sqrt
from statistics import NormalDist, median

COBERTURA_MAXIMA = 0.98          # ningún colchón intenta cubrir más del 98 % de los casos
RIESGO_SI_AGUANTA = 0.1          # parte del coste que se arriesga si lo que sobra sirve para la próxima vez
VECES_LO_HABITUAL = 1.5
PEDIDOS_DEL_TOPE = 8
PEDIDOS_MINIMOS = 4


@dataclass(frozen=True)
class Datos:
    """Todo lo que entra en la cuenta de un producto."""

    formato: int                     # milésimas por formato de compra
    precio_formato: float
    maximo: int                      # lo que cabe
    lotes: Sequence[tuple[int, int]]  # (días que aún sirve contando desde la entrega, cantidad); 0 = ya no sirve
    consumos: Sequence[int]          # gasto previsto de cada día, de esta entrega a la víspera de la siguiente
    vida_util: int
    dias_hasta_la_segunda: int       # días hasta la entrega de después de la siguiente
    gasto_diario: float              # gasto de un día laborable
    dias_sin_confirmar: int
    coste_de_faltar: float           # euros que se pierden por cada milésima que falta
    en_camino: int = 0
    antes_de_llegar: int = 0         # lo que se gastará desde ahora hasta que llegue la entrega
    variabilidad: float = 0.3        # cuánto se desvía un día de lo previsto
    pedidos_por_dia: Sequence[float] = ()   # cantidad por día cubierto de los pedidos anteriores
    ajuste: float = 1.0              # el que aceptó la persona: 1,1 = llegar a un 10 % más


@dataclass(frozen=True)
class Calculo:
    formatos: int
    cantidad: int                    # milésimas
    importe: float
    hay: int
    caduca: int                      # parte de lo que hay que no llegará a usarse a tiempo
    gastara: int
    colchon: int
    cobertura: float                 # qué parte de los casos cubre el colchón
    faltaran: int                    # lo que quedará sin cubrir aunque se pida
    tope: int | None                 # máximo sin confirmar aparte
    al_llegar: int = 0               # lo que quedará de lo que hay cuando llegue la entrega
    por_ajuste: int = 0              # lo que suma o resta el ajuste aceptado
    avisos: tuple[str, ...] = field(default=())


def cobertura(coste_de_faltar: float, coste_de_tirar: float, lo_que_sobra_se_tira: bool) -> float:
    """Con qué frecuencia conviene tener bastante: lo que cuesta faltar frente a lo que cuesta tirar."""
    riesgo = coste_de_tirar * (1.0 if lo_que_sobra_se_tira else RIESGO_SI_AGUANTA)
    if coste_de_faltar <= 0:
        return 0.5
    return min(COBERTURA_MAXIMA, coste_de_faltar / (coste_de_faltar + riesgo))


def colchon(nivel: float, variabilidad: float, consumos: Sequence[int], gasto_diario: float,
            dias_sin_confirmar: int) -> int:
    """Desviación previsible de los días por cubrir y de los que nadie ha mirado, a ese nivel de cobertura."""
    varianza = sum(c * c for c in consumos) + dias_sin_confirmar * gasto_diario**2
    return max(0, round(NormalDist().inv_cdf(nivel) * variabilidad * sqrt(varianza)))


def tope(pedidos_por_dia: Sequence[float], dias: int, gasto_diario: float, formato: int) -> int:
    """Máximo que se propone sin pedir una confirmación aparte, según lo que se suele pedir."""
    ultimos = [x for x in pedidos_por_dia if x > 0][-PEDIDOS_DEL_TOPE:]
    por_dia = median(ultimos) if len(ultimos) >= PEDIDOS_MINIMOS else gasto_diario
    return max(formato, round(VECES_LO_HABITUAL * por_dia * dias))


def calcular(d: Datos) -> Calculo:
    dias = min(len(d.consumos), d.vida_util)
    consumos = list(d.consumos[:dias])
    sobra_se_tira = d.vida_util < d.dias_hasta_la_segunda
    nivel = cobertura(d.coste_de_faltar, d.precio_formato / d.formato, sobra_se_tira)
    extra = colchon(nivel, d.variabilidad, consumos, d.gasto_diario,
                    min(d.dias_sin_confirmar, d.vida_util))     # lo que ya habría caducado no despista

    por_ajuste = round((d.ajuste - 1) * (sum(consumos) + extra))
    margen = max(extra + por_ajuste, -consumos[-1])

    hay = sum(c for _, c in d.lotes) + d.en_camino
    lotes = _gastar_antes(d.lotes, d.antes_de_llegar)
    if d.en_camino:
        lotes.append([d.vida_util, d.en_camino])
    al_llegar = sum(c for _, c in lotes)
    falta, util = _repartir(lotes, consumos, margen)

    formatos = ceil(falta / d.formato)
    caben = max(0, d.maximo - al_llegar) // d.formato
    avisos = []
    if formatos > caben:
        formatos = caben
        avisos.append("no_cabe")
    if len(d.consumos) > dias:
        avisos.append("no_aguanta")
    cantidad = formatos * d.formato
    sin_colchon, _ = _repartir(lotes, consumos, 0)
    faltaran = max(0, sin_colchon - cantidad) + sum(d.consumos[dias:])
    limite = tope(d.pedidos_por_dia, len(d.consumos), d.gasto_diario, d.formato) if d.gasto_diario else d.formato
    if cantidad > limite:
        avisos.append("pasa_del_tope")
    return Calculo(formatos, cantidad, round(formatos * d.precio_formato, 2), hay, al_llegar - util,
                   sum(d.consumos), extra, nivel, faltaran, limite, al_llegar, por_ajuste, tuple(avisos))


def _gastar_antes(lotes: Sequence[tuple[int, int]], cantidad: int) -> list[list[int]]:
    quedan = []
    for sirve, c in sorted(lotes):
        sale = min(c, cantidad)
        cantidad -= sale
        if sirve > 0 and c > sale:
            quedan.append([sirve, c - sale])
    return quedan


def _repartir(lotes: list[list[int]], consumos: list[int], extra: int) -> tuple[int, int]:
    """(lo que falta para cubrir los días y el colchón, lo que se aprovecha de los lotes)."""
    quedan = [list(lote) for lote in lotes]
    falta = util = 0
    for i, consumo in enumerate(consumos):
        pendiente = consumo + (extra if i == len(consumos) - 1 else 0)
        for lote in quedan:
            if lote[0] > i:
                sale = min(pendiente, lote[1])
                lote[1] -= sale
                pendiente -= sale
                util += sale
        falta += pendiente
    # Lo que sobra pero seguirá sirviendo después del último día no se pierde.
    util += sum(c for sirve, c in quedan if sirve > len(consumos))
    return falta, util
