"""Años que no se usaron para ajustar el cálculo y casos difíciles, sobre el mismo restaurante ficticio.

Nada de esto cambia cómo se calcula un pedido: solo cambia lo que ocurre a su alrededor. El azar de
cada dificultad depende del año y no de cómo se pida, así que todas las formas sufren los mismos
retrasos, las mismas faltas y los mismos días raros.

La lista de casos es una PROPUESTA: la decide la persona responsable del proyecto (DECISIONES 029).
"""

from __future__ import annotations

import csv
import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

import numpy as np

from comanda.compras import escenario as esc
from comanda.compras.simulador import Reparto
from comanda.sinteticos import maestros

PANADERIAS = maestros.RAIZ / "datos" / "publicos" / "panaderias" / "demanda.csv"
COMIENZOS_PANADERIAS = (date(2016, 1, 4), date(2017, 1, 2), date(2018, 1, 1))     # lunes
GRUPOS_PANADERIAS = 3
BLOQUE_SEMANAS = 4

# Un número fijo por dificultad, para que cada una tenga su propio azar.
_FESTIVOS, _EVENTOS, _RACHA, _REPARTO = range(1, 5)


@dataclass(frozen=True)
class Caso:
    nombre: str
    explica: str
    retrasos: float = 0.0           # parte de las entregas que llega un día tarde, sin aviso
    faltas: float = 0.0             # parte de las líneas pedidas que no viene con el resto
    reposicion: int | None = None   # días que tarda en llegar lo que faltó; None = no llega nunca
    subida_precios: float = 0.0     # 0.3 = comprar cuesta un 30 % más y la carta no cambia
    festivos_de_mas: int = 0        # apuntados en el calendario: se vende más y no hay reparto
    eventos_sin_apuntar: int = 0    # días que venden como un festivo y nadie lo sabía
    racha: float = 1.0              # ventas durante seis semanas seguidas, sin aviso
    confirmaciones: Mapping[str, object] = field(default_factory=dict)


CASOS = (
    Caso("Normal", "Nada se tuerce."),
    Caso("Entregas con retraso", "Una de cada diez entregas llega un día tarde, sin aviso.", retrasos=0.1),
    Caso("Faltan líneas, llegan después", "Una de cada diez líneas no viene y llega dos días más tarde.",
         faltas=0.1, reposicion=2),
    Caso("Faltan líneas, nadie las repone", "Una de cada diez líneas no viene y nadie la reclama ni la compra fuera.",
         faltas=0.1),
    Caso("Más festivos", "Ocho festivos más en el año, apuntados: se vende más y no hay reparto.", festivos_de_mas=8),
    Caso("Días fuertes sin apuntar", "Ocho días al año venden como un festivo y el calendario no lo dice.",
         eventos_sin_apuntar=8),
    Caso("Subida de precios", "Comprar cuesta un 30 % más y la carta no cambia.", subida_precios=0.3),
    Caso("Racha de ventas", "Seis semanas seguidas vendiendo un 30 % más, sin aviso.", racha=1.3),
    Caso("Bajón de ventas", "Seis semanas seguidas vendiendo un 30 % menos, sin aviso.", racha=0.7),
    Caso("Se cuenta peor", "Al contar se falla hasta un 25 % y se avisa la mitad de veces de «queda poco».",
         confirmaciones={"error_conteo": 0.25, "probabilidad_queda_poco": 0.35}),
    Caso("Sin conteo semanal", "Nadie cuenta el almacén; quedan las preguntas de cada noche y «queda poco».",
         confirmaciones={"conteo_semanal": False}),
    Caso("Todo a la vez", "Retrasos, faltas que llegan después, subida de precios, días sin apuntar y conteo peor.",
         retrasos=0.1, faltas=0.1, reposicion=2, subida_precios=0.3, eventos_sin_apuntar=8,
         confirmaciones={"error_conteo": 0.25, "probabilidad_queda_poco": 0.35}),
)


def anos_recombinados(n: int, parametros: dict) -> list[dict[str, dict[date, float]]]:
    """Años nuevos con las mismas ventas de Stuttgart en otro orden, en bloques de cuatro semanas.

    Son secuencias que el cálculo no ha visto, pero no datos nuevos.
    """
    base = {n_: esc.variacion_publica(c["serie"]) for n_, c in parametros["platos"].items()}
    fechas = sorted(next(iter(base.values())))
    lunes = [f for f in fechas if f.weekday() == 0 and f + timedelta(days=6) <= fechas[-1]]
    dias = 7 * (parametros["semanas_previas"] + parametros["semanas_medidas"] + 4)
    anos = []
    for ano in range(n):
        rng = np.random.default_rng([parametros["semilla"], ano])
        origen: list[date] = []
        while len(origen) < dias:
            primero = int(rng.integers(0, len(lunes) - BLOQUE_SEMANAS + 1))
            origen += [lunes[primero] + timedelta(days=i) for i in range(7 * BLOQUE_SEMANAS)]
        inicio = parametros["inicio_serie_publica"]
        anos.append({plato: {inicio + timedelta(days=i): serie[origen[i]] for i in range(dias)}
                     for plato, serie in base.items()})
    return anos


def anos_de_panaderias(parametros: dict) -> list[tuple[date, dict[str, dict[date, float]]]]:
    """Años con ventas reales de otro negocio y otras fechas: (comienzo de la serie, variación por plato).

    Tres grupos de series por tres comienzos. Los tres grupos comparten fechas.
    """
    with open(PANADERIAS, encoding="utf-8", newline="") as f:
        filas = list(csv.DictReader(f))
    fechas = [date.fromisoformat(r["fecha"]) for r in filas]
    festivos = {f for f, r in zip(fechas, filas, strict=True) if r["festivo"] == "1"}
    series = []
    for columna in list(filas[0])[2:]:
        ventas = {f: float(r[columna]) for f, r in zip(fechas, filas, strict=True)}
        mediana = {k: statistics.median(v for f, v in ventas.items() if f.weekday() == k) for k in range(7)}
        raros = festivos | {f for f, v in ventas.items() if v < 0.4 * mediana[f.weekday()]}
        series.append(esc.variacion_de(ventas, raros))
    platos = list(parametros["platos"])
    return [(comienzo, {plato: series[g * len(platos) + i] for i, plato in enumerate(platos)})
            for g in range(GRUPOS_PANADERIAS) for comienzo in COMIENZOS_PANADERIAS]


def preparar(caso: Caso, parametros: dict, variacion: dict[str, dict[date, float]] | None = None
             ) -> tuple[esc.Escenario, Reparto | None]:
    """El escenario de ese caso y, si los proveedores fallan, cómo llega cada pedido."""
    parametros = {**parametros, "confirmaciones": {**parametros["confirmaciones"], **caso.confirmaciones}}
    semilla = parametros["semilla"]
    calendario = esc.cargar_calendario(parametros["pesos"])
    primero = parametros["inicio"] + timedelta(weeks=parametros["semanas_previas"])
    medidos = [primero + timedelta(days=i) for i in range(7 * parametros["semanas_medidas"])]
    normales = [d for d in medidos if calendario.tipo(d) == "laborable" and d not in calendario.grupos]

    if caso.festivos_de_mas:
        rng = np.random.default_rng([semilla, _FESTIVOS])
        nuevos = {normales[i] for i in rng.choice(len(normales), caso.festivos_de_mas, replace=False)}
        calendario = replace(calendario, festivos=calendario.festivos | nuevos)

    e = esc.cargar_escenario(parametros, calendario, variacion)

    factores: dict[date, float] = {}
    if caso.eventos_sin_apuntar:
        rng = np.random.default_rng([semilla, _EVENTOS])
        pesos = parametros["pesos"]
        for i in rng.choice(len(normales), caso.eventos_sin_apuntar, replace=False):
            factores[normales[i]] = pesos["festivo"] / pesos["laborable"]
    if caso.racha != 1.0:
        rng = np.random.default_rng([semilla, _RACHA])
        comienzo = 7 * int(rng.integers(4, parametros["semanas_medidas"] - 6))
        for d in medidos[comienzo:comienzo + 42]:
            factores[d] = factores.get(d, 1.0) * caso.racha
    if factores:
        e = replace(e, demanda={d: {p: round(n * factores.get(d, 1.0)) for p, n in raciones.items()}
                                for d, raciones in e.demanda.items()})

    if caso.subida_precios:
        productos = {n: replace(x, precio_formato=round(x.precio_formato * (1 + caso.subida_precios), 2))
                     for n, x in e.productos.items()}
        platos = esc._cargar_platos(productos, parametros["iva_venta_pct"])
        e = replace(e, productos=productos, platos=platos,
                    coste_de_faltar=esc.coste_de_faltar(productos, platos, parametros))

    return e, _reparto(e, caso, semilla) if caso.retrasos or caso.faltas else None


def _reparto(e: esc.Escenario, caso: Caso, semilla: int) -> Reparto:
    posicion = {p: i for i, p in enumerate(e.productos)}
    proveedor_n = {p: i for i, p in enumerate(e.proveedores)}

    def llega(proveedor: str, dia: date, pedido: dict[str, int]) -> list[tuple[date, dict[str, int]]]:
        azar = np.random.default_rng([semilla, _REPARTO, proveedor_n[proveedor], dia.toordinal()])
        tarde, viene = azar.random(), azar.random(len(posicion))
        cosas = {p: n if viene[posicion[p]] >= caso.faltas else 0 for p, n in pedido.items()}
        cuando = dia + timedelta(days=1) if tarde < caso.retrasos else dia
        if caso.reposicion is None:
            return [(cuando, cosas)]
        resto = {p: n - cosas[p] for p, n in pedido.items() if n > cosas[p]}
        return [(cuando, cosas), (cuando + timedelta(days=caso.reposicion), resto)]

    return llega
