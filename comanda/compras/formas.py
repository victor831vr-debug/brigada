"""Las formas de pedir que se comparan sobre el mismo año.

Aquí están las dos referencias (encargado y repetir), una tercera más exigente (encargado cuidadoso)
y el techo (demanda conocida). El agente se añadirá con la misma interfaz. Cada forma declara qué
puede mirar, y la situación se niega a enseñarle lo demás: así ninguna gana por ver un dato que no
tendría.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil

from comanda.compras.aprender import Decision, sugerir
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


class EncargadoAlDia(EncargadoCuidadoso):
    """Como el cuidadoso, pero rehace sus medias cada noche con las últimas ocho semanas.

    Se adapta si el local empieza a vender más o menos, cosa que el cuidadoso no hace.
    """

    nombre = "encargado al día"
    DIAS = 56

    def __init__(self, margen: float):
        super().__init__({}, margen)

    def pedir(self, s: Situacion) -> dict[str, int]:
        recientes = [d for d in s.diario[-self.DIAS:] if not s.escenario.calendario.sin_reparto(d.fecha)]
        for k in {d.weekday() for d in s.dias_a_cubrir}:
            dias = [d for d in recientes if d.fecha.weekday() == k]
            self.por_dia_semana[k] = {p: sum(d.gastado.get(p, 0) for d in dias) / max(1, len(dias))
                                      for p in s.productos}
        return super().pedir(s)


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

    def calcular(self, s: Situacion, ajustes: Mapping[str, float]) -> dict[str, Calculo]:
        estado = Estado(s.escenario, s.hoy, s.estimada, s.consumo, s.por_dia, self.variabilidad, ajustes=ajustes)
        hechos = {p: calcular(estado.datos(p, s.entrega, s.siguiente)) for p in s.productos}
        self.calculos += hechos.values()
        return hechos

    def pedir(self, s: Situacion) -> dict[str, int]:
        return {p: c.formatos for p, c in self.calcular(s, {}).items()}


class ReglasConPersona(Reglas):
    """El cálculo propone y una persona cambia cantidades. Sirve para medir qué pasa al aprender de ella.

    Quien mira el almacén es la persona, no el cálculo: por eso esta forma tiene ese permiso.
    - «mira»: cuenta lo que hay y cambia lo que se aparta más de un 20 % de lo que pediría un encargado cuidadoso.
    - «de más»: añade siempre un 20 %, por si acaso.
    Aprender: «nunca», «siempre» (cualquier costumbre se copia) o «preguntando» (solo si se acabó o se tiró).
    """

    nombre = "reglas con persona"
    permisos = frozenset({"existencia_real"})

    def __init__(self, variabilidad: float, persona: str, aprender: str, cuidadoso: EncargadoCuidadoso):
        super().__init__(variabilidad)
        self.persona, self.aprender, self.cuidadoso = persona, aprender, cuidadoso
        self.ajustes: dict[str, float] = {}
        self.decisiones: dict[str, list[tuple[date, Decision]]] = defaultdict(list)
        self.lineas = self.cambiadas = 0

    def pedir(self, s: Situacion) -> dict[str, int]:
        cuidadoso = self.cuidadoso.pedir(s)
        pedido = {}
        for p, c in self.calcular(s, self.ajustes).items():
            formato = s.escenario.productos[p].formato
            pedido[p] = c.formatos
            if self.persona == "de más":
                pedido[p] = ceil(1.2 * c.formatos)
            elif abs(cuidadoso[p] - c.formatos) * formato > 0.2 * (c.al_llegar + c.cantidad):
                pedido[p] = cuidadoso[p]
            if c.formatos or pedido[p]:
                self.lineas += 1
                self.cambiadas += pedido[p] != c.formatos
                self.decisiones[p].append((s.hoy, Decision(p, c.formatos, pedido[p], formato, c.al_llegar)))
            if self.aprender != "nunca":
                self._aprender(p, s.diario)
        return pedido

    def _aprender(self, p: str, diario: list[Dia]) -> None:
        sugerencia = sugerir([d for _, d in self.decisiones[p]], self.ajustes.get(p, 1.0))
        if sugerencia is None:
            return
        desde = self.decisiones[p][-len(sugerencia.decisiones)][0]
        periodo = [d for d in diario if d.fecha >= desde]
        se_acabo, se_tiro = any(p in d.agotados for d in periodo), any(p in d.tirado for d in periodo)
        respuesta = "otra" if se_acabo == se_tiro else "se_acabo" if se_acabo else "se_tiro"
        self.ajustes[p] = sugerencia.factor if self.aprender == "siempre" else sugerencia.tras(respuesta)
        self.decisiones[p] = []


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
