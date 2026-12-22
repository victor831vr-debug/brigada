"""Las formas de pedir que se comparan sobre el mismo año.

Aquí están las dos referencias (encargado y repetir), una tercera más exigente (encargado cuidadoso)
y el techo (demanda conocida). El agente se añadirá con la misma interfaz. Cada forma declara qué
puede mirar, y la situación se niega a enseñarle lo demás: así ninguna gana por ver un dato que no
tendría.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil

from comanda.compras.calculo import Calculo, calcular
from comanda.compras.escenario import DIAS_SEMANA, UN_DIA, Entrega, Escenario
from comanda.compras.estado import Estado
from comanda.compras.existencias import Almacen, ConsumoPrevisto, ExistenciaEstimada


@dataclass
class Dia:
    """Lo que quedó anotado al cerrar un día."""

    fecha: date
    semana: int
    recibido: dict[str, int] = field(default_factory=dict)
    gastado: dict[str, int] = field(default_factory=dict)
    tirado: dict[str, int] = field(default_factory=dict)
    faltan: dict[str, int] = field(default_factory=dict)      # raciones no servidas por plato
    agotados: set[str] = field(default_factory=set)           # productos que las impidieron


class VistaNoPermitida(RuntimeError):
    """Una forma de pedir ha intentado mirar un dato que no tendría."""


@dataclass
class Situacion:
    """Lo que se sabe al cerrar, la noche antes de una entrega."""

    escenario: Escenario
    hoy: date
    proveedor: str
    entrega: Entrega
    siguiente: Entrega
    diario: list[Dia]
    # (proveedor, día previsto) -> formatos que se quisieron pedir, antes de quitar lo que no cabe
    pensados: Mapping[tuple[str, date], dict[str, int]]
    estimada: ExistenciaEstimada
    consumo: ConsumoPrevisto
    por_dia: Mapping[str, list[float]]                       # lo pedido otras veces, por día cubierto
    _almacen: Almacen
    _permisos: frozenset[str]

    @property
    def productos(self) -> list[str]:
        return [p for p, x in self.escenario.productos.items() if x.proveedor == self.proveedor]

    @property
    def dias_a_cubrir(self) -> list[date]:
        """Desde que llega este pedido hasta la víspera del siguiente."""
        n = (self.siguiente.real - self.entrega.real).days
        return [self.entrega.real + i * UN_DIA for i in range(n)]

    @property
    def almacen(self) -> Almacen:
        if "existencia_real" not in self._permisos:
            raise VistaNoPermitida("existencia real")
        return self._almacen

    def demanda_futura(self, dia: date) -> dict[str, int]:
        if "demanda_futura" not in self._permisos:
            raise VistaNoPermitida("demanda futura")
        return self.escenario.consumo[dia]


class Encargado:
    """Mira el almacén y repone cada producto hasta un nivel fijo. Sabe qué grupos hay reservados."""

    nombre = "encargado"
    permisos = frozenset({"existencia_real"})

    def __init__(self, niveles: dict[str, int]):
        self.niveles = niveles

    def pedir(self, s: Situacion) -> dict[str, int]:
        pedido = {}
        for p in s.productos:
            grupos = sum(s.escenario.gasto_extra(d).get(p, 0) for d in s.dias_a_cubrir)
            falta = self.niveles[p] + grupos - s.almacen.total(p)
            pedido[p] = max(0, ceil(falta / s.escenario.productos[p].formato))
        return pedido


class EncargadoCuidadoso:
    """Cuenta el almacén cada noche y calcula, reparto a reparto, lo que hace falta hasta el siguiente.

    Es lo mejor que se puede pedir a una persona con tiempo: distingue el pedido del viernes del de un
    martes y sabe si el proveedor no viene por ser festivo.
    """

    nombre = "encargado cuidadoso"
    permisos = frozenset({"existencia_real"})

    def __init__(self, por_dia_semana: Mapping[int, Mapping[str, float]], margen: float):
        self.por_dia_semana = por_dia_semana
        self.margen = margen

    def pedir(self, s: Situacion) -> dict[str, int]:
        pedido = {}
        for p in s.productos:
            normal = sum(self.por_dia_semana[d.weekday()][p] for d in s.dias_a_cubrir)
            grupos = sum(s.escenario.gasto_extra(d).get(p, 0) for d in s.dias_a_cubrir)
            falta = normal * (1 + self.margen) + grupos - s.almacen.total(p)
            pedido[p] = max(0, ceil(falta / s.escenario.productos[p].formato))
        return pedido


class Repetir:
    """Copia el pedido del mismo reparto de la semana anterior, con el mínimo sentido común.

    Si un producto se acabó antes del reparto siguiente, pide un formato más. No cuenta el almacén ni
    mira el calendario; solo deja de pedir lo que no cabe, sin olvidar la cantidad de costumbre.
    """

    nombre = "repetir"
    permisos = frozenset()

    def pedir(self, s: Situacion) -> dict[str, int]:
        prevista = s.entrega.prevista - timedelta(weeks=1)
        while (s.proveedor, prevista) not in s.pensados:      # la semana pasada fue festivo
            prevista -= timedelta(weeks=1)
        anterior = s.pensados[s.proveedor, prevista]
        hasta = prevista + timedelta(days=len(s.dias_a_cubrir))
        tramo = [d for d in s.diario if prevista <= d.fecha < hasta]
        return {p: anterior[p] + any(p in d.agotados for d in tramo) for p in s.productos}


class Reglas:
    """El cálculo del agente, sin modelo: existencia estimada, consumo previsto, colchón y almacén."""

    nombre = "reglas"
    permisos = frozenset()

    def __init__(self, variabilidad: float):
        self.variabilidad = variabilidad
        self.calculos: list[Calculo] = []

    def pedir(self, s: Situacion) -> dict[str, int]:
        estado = Estado(s.escenario, s.hoy, s.estimada, s.consumo, s.por_dia, self.variabilidad)
        pedido = {}
        for p in s.productos:
            c = calcular(estado.datos(p, s.entrega, s.siguiente))
            self.calculos.append(c)
            pedido[p] = c.formatos
        return pedido


class DemandaConocida:
    """Sabe lo que se venderá. No es una opción real: marca hasta dónde se podría mejorar."""

    nombre = "demanda conocida"
    permisos = frozenset({"existencia_real", "demanda_futura"})

    def pedir(self, s: Situacion) -> dict[str, int]:
        pedido = {}
        for p in s.productos:
            x = s.escenario.productos[p]
            dias = s.dias_a_cubrir[: x.vida_util]
            falta = s.almacen.faltara(p, [(d, s.demanda_futura(d)[p]) for d in dias])
            pedido[p] = ceil(falta / x.formato)
        return pedido


def niveles_fijos(escenario: Escenario, por_dia_semana: Mapping[int, Mapping[str, float]],
                  margen: float) -> dict[str, int]:
    """Un nivel por producto: el mayor consumo entre dos repartos de una semana normal, más un margen."""
    niveles = {}
    for p, x in escenario.productos.items():
        reparto = [DIAS_SEMANA.index(d) for d in escenario.proveedores[x.proveedor].dias_reparto]
        tramos = []
        for i, dia in enumerate(reparto):
            largo = (reparto[(i + 1) % len(reparto)] - dia) % 7 or 7
            tramos.append(sum(por_dia_semana[(dia + k) % 7][p] for k in range(largo)))
        niveles[p] = min(x.maximo, round(max(tramos) * (1 + margen)))
    return niveles
