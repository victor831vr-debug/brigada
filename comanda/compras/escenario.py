"""El restaurante simulado: qué se vende cada día, qué gasta cada plato y cuándo se reparte.

La variación de un día a otro sale de ventas reales publicadas (datos/publicos/yaz). Lo demás
(platos, recetas, proveedores, precios, caducidades y almacén) es ficticio.

Las cantidades van en milésimas enteras de la unidad base (gramos, mililitros o milésimas de
unidad): así el almacén cuadra exactamente, sin errores de redondeo.
"""

from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path
from typing import Protocol

import yaml

from comanda.sinteticos import maestros

DIR_YAZ = maestros.RAIZ / "datos" / "publicos" / "yaz"
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
UN_DIA = timedelta(days=1)


@dataclass(frozen=True)
class ProductoCompra:
    nombre: str
    proveedor: str
    formato: int                 # milésimas que trae cada formato de compra
    precio_formato: float
    vida_util: int               # días que se puede usar, contando el de llegada
    maximo: int                  # lo que cabe en el almacén
    consumo_semana_escrito: int  # lo que una persona diría que se gasta en una semana normal

    @property
    def coste(self) -> float:
        """Euros por milésima."""
        return self.precio_formato / self.formato


@dataclass(frozen=True)
class Plato:
    nombre: str
    receta: tuple[tuple[str, int], ...]
    margen: float                # precio sin IVA menos ingredientes


@dataclass(frozen=True)
class Grupo:
    comensales: int
    plato: str


@dataclass(frozen=True)
class Entrega:
    prevista: date               # el día de reparto habitual
    real: date                   # el día en que llega, si un festivo la mueve


class Reparto(Protocol):
    """Lo que se necesita de un proveedor. Lo cumplen la ficha ficticia y la de la base de datos."""

    nombre: str
    dias_reparto: tuple[str, ...]
    pedido_minimo: float


@dataclass(frozen=True)
class Calendario:
    festivos: frozenset[date]
    cerrados: frozenset[date]
    grupos: dict[date, Grupo]
    pesos: dict[str, float]
    extra: dict[date, float] = field(default_factory=dict)   # 0.2 = se espera un 20 % más ese día

    def tipo(self, dia: date) -> str:
        if dia in self.cerrados:
            return "cerrado"
        if dia in self.festivos:
            return "festivo"
        return "fin_de_semana" if dia.weekday() >= 5 else "laborable"

    def peso(self, dia: date) -> float:
        return self.pesos.get(self.tipo(dia), 0.0) * (1 + self.extra.get(dia, 0.0))

    def sin_reparto(self, dia: date) -> bool:
        return dia in self.festivos or dia in self.cerrados

    @property
    def peso_semana(self) -> float:
        return 5 * self.pesos["laborable"] + 2 * self.pesos["fin_de_semana"]


@dataclass(frozen=True)
class Local:
    """Lo que hace falta saber de un restaurante para calcular sus pedidos, sea simulado o no."""

    productos: dict[str, ProductoCompra]
    proveedores: dict[str, Reparto]
    calendario: Calendario
    coste_de_faltar: dict[str, float]       # euros que se pierden por cada milésima que falta
    horizonte: list[date]                   # días para los que se calculan entregas
    anuladas: frozenset[tuple[str, date]] = field(default=frozenset(), kw_only=True)   # (proveedor, día) sin reparto
    anadidas: frozenset[tuple[str, date]] = field(default=frozenset(), kw_only=True)   # viajes aparte

    @cached_property
    def entregas(self) -> dict[str, list[Entrega]]:
        aparte = {c: [Entrega(d, d) for x, d in self.anadidas if x == c] for c in self.proveedores}
        return {c: sorted([*aparte[c], *(e for e in calcular_entregas(p.dias_reparto, self.horizonte, self.calendario)
                                         if (c, e.real) not in self.anuladas)], key=lambda e: e.real)
                for c, p in self.proveedores.items()}

    def comensales(self, dia: date) -> float | None:
        """Cuánta gente suele venir un día así. None si no se sabe."""
        return None

    def gasto_extra(self, dia: date) -> dict[str, int]:
        """Lo que se sabe de antemano que se gastará de más ese día, producto a producto."""
        return {}


@dataclass(frozen=True)
class Escenario(Local):
    platos: dict[str, Plato]
    demanda: dict[date, dict[str, int]]     # raciones que se pedirían, se puedan servir o no
    parametros: dict

    @cached_property
    def fechas(self) -> list[date]:
        """Los días que se simulan. La demanda llega algo más allá para poder mirar la entrega siguiente."""
        n = 7 * (self.parametros["semanas_previas"] + self.parametros["semanas_medidas"])
        return [self.parametros["inicio"] + i * UN_DIA for i in range(n)]

    @cached_property
    def inicio_medido(self) -> date:
        return self.parametros["inicio"] + timedelta(weeks=self.parametros["semanas_previas"])

    @cached_property
    def consumo(self) -> dict[date, dict[str, int]]:
        """Lo que gastaría cada día si no faltara nada."""
        return {d: self.gasto(raciones) for d, raciones in self.demanda.items()}

    def gasto(self, raciones: dict[str, int]) -> dict[str, int]:
        total = dict.fromkeys(self.productos, 0)
        for plato, n in raciones.items():
            for producto, cantidad in self.platos[plato].receta:
                total[producto] += n * cantidad
        return total

    def comensales(self, dia: date) -> float | None:
        return self.parametros["comensales"] * self.calendario.pesos.get(self.calendario.tipo(dia), 0.0)

    def gasto_extra(self, dia: date) -> dict[str, int]:
        grupo = self.calendario.grupos.get(dia)
        return self.gasto({grupo.plato: grupo.comensales}) if grupo else {}


def calcular_entregas(dias_reparto: tuple[str, ...], dias: list[date], calendario: Calendario) -> list[Entrega]:
    """Los festivos no hay reparto. Quien solo viene un día por semana pasa al siguiente día hábil."""
    entregas = []
    for dia in dias:
        if DIAS_SEMANA[dia.weekday()] not in dias_reparto:
            continue
        real = dia
        if calendario.sin_reparto(dia):
            if len(dias_reparto) > 1:
                continue
            while calendario.sin_reparto(real) or real.weekday() == 6:
                real += UN_DIA
        entregas.append(Entrega(dia, real))
    return entregas


def _leer(ruta: Path) -> list[dict[str, str]]:
    with open(ruta, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def variacion_publica(series: list[str]) -> dict[date, float]:
    """Cuánto se separa cada día de la media de su grupo (lunes a viernes, sábados o domingos).

    Se conserva la diferencia entre un lunes y un viernes. Los domingos se comparan entre sí porque
    en el local de origen son el día más flojo y en un brunch no. Los días cerrados, festivos o casi
    vacíos (menos del 40 % de lo normal) toman el valor del mismo día de la semana anterior: aquí
    los festivos los pone el calendario ficticio.
    """
    filas = list(zip(_leer(DIR_YAZ / "yaz_data.csv"), _leer(DIR_YAZ / "yaz_target.csv"), strict=True))
    fechas = [date.fromisoformat(d["date"]) for d, _ in filas]
    total = {f: sum(float(v) for v in t.values()) for f, (_, t) in zip(fechas, filas, strict=True)}
    mediana = {k: statistics.median(total[f] for f in fechas if f.weekday() == k) for k in range(7)}
    raros = {f for f, (d, _) in zip(fechas, filas, strict=True)
             if d["is_closed"] != "0" or d["is_holiday"] != "0" or total[f] < 0.4 * mediana[f.weekday()]}
    ventas = {f: sum(float(t[s]) for s in series) for f, (_, t) in zip(fechas, filas, strict=True)}
    return variacion_de(ventas, raros)


def variacion_de(ventas: dict[date, float], raros: set[date]) -> dict[date, float]:
    """La misma cuenta para cualquier serie diaria seguida. `raros`: días que no cuentan como normales."""

    def grupo(f: date) -> int:
        return max(4, f.weekday())

    media = {g: statistics.fmean(v for f, v in ventas.items() if grupo(f) == g and f not in raros)
             for g in (4, 5, 6)}
    variacion: dict[date, float] = {}
    for f in ventas:
        if f in raros:
            variacion[f] = variacion.get(f - timedelta(weeks=1), 1.0)
        else:
            variacion[f] = ventas[f] / media[grupo(f)]
    return variacion


def cargar_calendario(pesos: dict[str, float]) -> Calendario:
    filas = _leer(maestros.DIR_SINTETICOS / "calendario.csv")
    dias = {t: frozenset(date.fromisoformat(r["fecha"]) for r in filas if r["tipo"] == t)
            for t in ("festivo", "cerrado")}
    grupos = {date.fromisoformat(r["fecha"]): Grupo(int(r["comensales"]), r["plato"])
              for r in filas if r["tipo"] == "grupo"}
    return Calendario(dias["festivo"], dias["cerrado"], grupos, pesos)


def _cargar_productos() -> dict[str, ProductoCompra]:
    # Si un producto tiene dos referencias (café normal y descafeinado), se compra la primera.
    articulos: dict[str, maestros.ArticuloCatalogo] = {}
    for a in maestros.catalogo():
        articulos.setdefault(a.producto, a)
    productos = {}
    for r in _leer(maestros.DIR_SINTETICOS / "compras.csv"):
        a = articulos[r["producto"]]
        productos[a.producto] = ProductoCompra(
            nombre=a.producto,
            proveedor=a.proveedor,
            formato=round(a.factor_a_base * 1000),
            precio_formato=a.precio_ficticio,
            vida_util=int(r["vida_util_dias"]),
            maximo=round(float(r["maximo_almacen"]) * 1000),
            consumo_semana_escrito=round(float(r["consumo_semana_escrito"]) * 1000),
        )
    return productos


def _cargar_platos(productos: dict[str, ProductoCompra], iva_pct: float) -> dict[str, Plato]:
    platos = {}
    for r in maestros.recetas():
        # 1 g o 1 ml es una milésima de kilo o litro; una unidad son mil milésimas.
        receta = tuple((i["producto"], round(i["cantidad"] * (1000 if i["unidad"] == "ud" else 1)))
                       for i in r["ingredientes"])
        coste = sum(productos[p].coste * c for p, c in receta)
        platos[r["nombre"]] = Plato(r["nombre"], receta, r["precio_venta"] / (1 + iva_pct / 100) - coste)
    return platos


def cargar_parametros() -> dict:
    with open(maestros.DIR_SINTETICOS / "compras.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def coste_de_faltar(productos: dict[str, ProductoCompra], platos: dict[str, Plato], parametros: dict
                    ) -> dict[str, float]:
    """Margen que se pierde por cada milésima que falta, según lo que se vende de cada plato."""
    perdido, usado = dict.fromkeys(productos, 0.0), dict.fromkeys(productos, 0.0)
    for nombre, plato in platos.items():
        raciones = parametros["platos"][nombre]["raciones"]
        for producto, cantidad in plato.receta:
            perdido[producto] += raciones * plato.margen * parametros["parte_margen_perdida"]
            usado[producto] += raciones * cantidad
    return {p: perdido[p] / usado[p] if usado[p] else 0.0 for p in productos}


def cargar_escenario(parametros: dict | None = None, calendario: Calendario | None = None,
                     variacion: dict[str, dict[date, float]] | None = None) -> Escenario:
    """`variacion`: cuánto se separa cada plato de su media, por fecha de la serie de origen."""
    p = parametros or cargar_parametros()
    calendario = calendario or cargar_calendario(p["pesos"])
    productos = _cargar_productos()
    platos = _cargar_platos(productos, p["iva_venta_pct"])
    variacion = variacion or {n: variacion_publica(c["serie"]) for n, c in p["platos"].items()}

    dias = 7 * (p["semanas_previas"] + p["semanas_medidas"] + 4)
    demanda = {}
    for i in range(dias):
        dia = p["inicio"] + i * UN_DIA
        origen = p["inicio_serie_publica"] + i * UN_DIA
        raciones = {n: round(c["raciones"] * calendario.peso(dia) * variacion[n][origen])
                    for n, c in p["platos"].items()}
        if grupo := calendario.grupos.get(dia):
            raciones[grupo.plato] += grupo.comensales
        demanda[dia] = raciones
    usados = {x.proveedor for x in productos.values()}
    proveedores = {c: v for c, v in maestros.proveedores().items() if c in usados}
    return Escenario(productos, proveedores, calendario, coste_de_faltar(productos, platos, p), list(demanda),
                     platos, demanda, p)
