"""Repite la medida del ahorro con años que no se usaron para ajustar el cálculo y con casos difíciles.

Uso:
    python eval/probar_ahorro.py                 # escribe eval/resultados/<fecha>_ahorro_anos_nuevos.md
    python eval/probar_ahorro.py --sin-guardar   # solo lo enseña

Nada se reajusta con los años de prueba. El cálculo se usa tal cual y el margen de cada encargado se
elige en los dos años de ajuste. No llama a ningún modelo. Tarda unos minutos y siempre da lo mismo.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "eval"))

from simular_compras import ANOS, CON_MARGEN, MARGENES, eur, num, tabla  # noqa: E402

from comanda.compras import dificiles  # noqa: E402
from comanda.compras.escenario import cargar_parametros  # noqa: E402
from comanda.compras.medicion import costes  # noqa: E402
from comanda.compras.simulador import simular  # noqa: E402

N_RECOMBINADOS = 30
AGENTE = "reglas"
TECHO = "demanda conocida"
REFERENCIAS = ("repetir", "encargado", "encargado cuidadoso", "encargado al día")
FORMAS = (*REFERENCIAS, AGENTE, TECHO)
PARAMETRO = {**CON_MARGEN, "encargado al día": "margen_cuidadoso"}
AJUSTE, RECOMBINADOS, PANADERIAS = "ajuste", "recombinados", "panaderías"
NORMAL = dificiles.CASOS[0]


@dataclass(frozen=True)
class Tarea:
    fuente: str
    ano: int
    caso: int
    forma: str
    margen: float | None = None


@dataclass(frozen=True)
class Medida:
    coste: float
    tirado: float
    perdido: float
    no_servidas: float                       # parte de las raciones pedidas
    tirado_por_producto: dict[str, float]
    dias_agotado: dict[str, int]


@cache
def _anos(fuente: str) -> list[tuple[dict, dict | None]]:
    """(parámetros, variación) de cada año de esa fuente."""
    base = cargar_parametros()
    if fuente == AJUSTE:
        return [({**base, "inicio_serie_publica": d}, None) for d in ANOS.values()]
    if fuente == RECOMBINADOS:
        return [({**base, "semilla": base["semilla"] + 1 + i}, v)
                for i, v in enumerate(dificiles.anos_recombinados(N_RECOMBINADOS, base))]
    return [({**base, "inicio_serie_publica": d, "semilla": base["semilla"] + 101 + i}, v)
            for i, (d, v) in enumerate(dificiles.anos_de_panaderias(base))]


def medir_una(t: Tarea) -> Medida:
    parametros, variacion = _anos(t.fuente)[t.ano]
    if t.margen is not None:
        parametros = {**parametros, PARAMETRO[t.forma]: t.margen}
    escenario, reparto = dificiles.preparar(dificiles.CASOS[t.caso], parametros, variacion)
    r = simular(escenario, t.forma, reparto=reparto)
    c = costes(r)
    tirado: dict[str, float] = defaultdict(float)
    agotado: dict[str, int] = defaultdict(int)
    for d in r.medido:
        for p, n in d.tirado.items():
            tirado[p] += n * escenario.productos[p].coste
        for p in d.agotados:
            agotado[p] += 1
    pedidas = sum(sum(escenario.demanda[d.fecha].values()) for d in r.medido)
    return Medida(float(c.total.sum()), float(c.tirado.sum()), float(c.margen_perdido.sum()),
                  float(c.platos_perdidos.sum() / pedidas), dict(tirado), dict(agotado))


def medir_todas(tareas: list[Tarea], procesos: ProcessPoolExecutor) -> dict[Tarea, Medida]:
    return dict(zip(tareas, procesos.map(medir_una, tareas, chunksize=4), strict=True))


def elegir_margenes(procesos: ProcessPoolExecutor) -> dict[str, float]:
    """El margen que menos cuesta en la suma de los dos años de ajuste."""
    tareas = [Tarea(AJUSTE, a, 0, f, m) for f in PARAMETRO for m in MARGENES for a in range(len(ANOS))]
    medidas = medir_todas(tareas, procesos)
    return {f: min(MARGENES, key=lambda m: sum(medidas[Tarea(AJUSTE, a, 0, f, m)].coste for a in range(len(ANOS))))
            for f in PARAMETRO}


class Resultados:
    def __init__(self, medidas: dict[Tarea, Medida], margenes: dict[str, float]):
        self.medidas, self.margenes = medidas, margenes

    def serie(self, fuente: str, caso: int, forma: str, campo: str = "coste") -> np.ndarray:
        return np.array([getattr(self.medidas[Tarea(fuente, a, caso, forma, self.margenes.get(forma))], campo)
                         for a in range(len(_anos(fuente)))])

    def serie_medidas(self, fuente: str, forma: str) -> list[Medida]:
        return [self.medidas[Tarea(fuente, a, 0, forma, self.margenes.get(forma))] for a in range(len(_anos(fuente)))]

    def ahorro(self, fuente: str, caso: int, referencia: str) -> np.ndarray:
        """Coste de la referencia menos el del cálculo, año a año. En negativo, gana la referencia."""
        return self.serie(fuente, caso, referencia) - self.serie(fuente, caso, AGENTE)


def rango(x: np.ndarray) -> str:
    """Entre qué valores caen nueve de cada diez años; con pocos años, del menor al mayor."""
    bajo, alto = (x.min(), x.max()) if len(x) < 20 else np.percentile(x, [5, 95])
    return f"{eur(bajo)} a {eur(alto)}"


def gana(x: np.ndarray) -> str:
    return f"{int((x > 0).sum())} de {len(x)}"


def tabla_formas(r: Resultados, fuente: str) -> list[str]:
    filas = []
    for forma in FORMAS:
        coste = r.serie(fuente, 0, forma)
        margen = r.margenes.get(forma)
        filas.append([forma + (f" (margen {100 * margen:.0f} %)" if margen is not None else ""),
                      eur(r.serie(fuente, 0, forma, "tirado").mean()),
                      eur(r.serie(fuente, 0, forma, "perdido").mean()),
                      num(100 * r.serie(fuente, 0, forma, "no_servidas").mean()) + " %",
                      f"**{eur(coste.mean())}**", rango(coste)])
    return tabla(["Forma de pedir", "Tirado", "Margen perdido", "Raciones no servidas", "Coste medio",
                  "Coste según el año"], filas)


def tabla_ahorro(r: Resultados) -> list[str]:
    filas = []
    for ref in REFERENCIAS:
        for fuente, nombre in ((AJUSTE, "de ajuste"), (RECOMBINADOS, "Stuttgart recombinado"),
                               (PANADERIAS, "panaderías")):
            x = r.ahorro(fuente, 0, ref)
            filas.append([ref, nombre, eur(x.mean()), rango(x), gana(x)])
    return tabla(["Contra", "Años", "Ahorro medio al año", "Ahorro según el año", "Años en que gana el cálculo"], filas)


def tabla_casos(r: Resultados, fuente: str) -> list[str]:
    filas = []
    for i, caso in enumerate(dificiles.CASOS):
        celdas = []
        for ref in REFERENCIAS:
            x = r.ahorro(fuente, i, ref)
            celdas.append(f"{eur(x.mean())} ({gana(x)})")
        filas.append([caso.nombre, eur(r.serie(fuente, i, AGENTE).mean()),
                      num(100 * r.serie(fuente, i, AGENTE, "no_servidas").mean()) + " %", *celdas])
    return tabla(["Caso", "Coste del cálculo", "Raciones no servidas", *(f"Ahorro contra {x}" for x in REFERENCIAS)],
                 filas)


def tabla_a_medida(r: Resultados, medidas: dict[Tarea, Medida]) -> list[str]:
    """Las referencias con el margen que menos les cuesta en cada año nuevo, como en el informe anterior."""
    filas = []
    for ref in PARAMETRO:
        celdas = []
        for fuente in (RECOMBINADOS, PANADERIAS):
            mejor = np.array([min(medidas[Tarea(fuente, a, 0, ref, m)].coste for m in MARGENES)
                              for a in range(len(_anos(fuente)))])
            x = mejor - r.serie(fuente, 0, AGENTE)
            celdas += [eur(x.mean()), gana(x)]
        filas.append([ref, *celdas])
    return tabla(["Contra", "Ahorro medio, recombinados", "Gana el cálculo", "Ahorro medio, panaderías",
                  "Gana el cálculo "], filas)


def tabla_productos(r: Resultados, cuantos: int = 6) -> list[str]:
    """Dónde pierde el cálculo frente al encargado cuidadoso, producto a producto, en el caso normal."""
    def medias(forma: str, campo: str) -> dict[str, float]:
        anos = [m for f in (RECOMBINADOS, PANADERIAS) for m in r.serie_medidas(f, forma)]
        claves = {k for m in anos for k in getattr(m, campo)}
        return {k: sum(getattr(m, campo).get(k, 0) for m in anos) / len(anos) for k in claves}

    mio, suyo = medias(AGENTE, "tirado_por_producto"), medias("encargado cuidadoso", "tirado_por_producto")
    falta, falta_suyo = medias(AGENTE, "dias_agotado"), medias("encargado cuidadoso", "dias_agotado")
    productos = sorted(set(mio) | set(suyo), key=lambda p: suyo.get(p, 0) - mio.get(p, 0))[:cuantos]
    filas = [[p, eur(mio.get(p, 0)), eur(suyo.get(p, 0)), num(falta.get(p, 0)), num(falta_suyo.get(p, 0))]
             for p in productos]
    return tabla(["Producto", "Tirado, cálculo", "Tirado, cuidadoso", "Días agotado, cálculo",
                  "Días agotado, cuidadoso"], filas)


def resumen(r: Resultados) -> list[str]:
    def medio(fuente: str, ref: str, caso: int = 0) -> str:
        return eur(r.ahorro(fuente, caso, ref).mean())

    nombres = [c.nombre for c in dificiles.CASOS]
    sin_reponer = nombres.index("Faltan líneas, nadie las repone")
    normal, peor = (r.serie(RECOMBINADOS, c, AGENTE).mean() for c in (0, sin_reponer))
    return [
        f"- **Contra repetir el pedido,** el ahorro baja de {medio(AJUSTE, 'repetir')} en los años de ajuste a "
        f"{medio(RECOMBINADOS, 'repetir')} en los recombinados y {medio(PANADERIAS, 'repetir')} en las panaderías.",
        f"- **Contra el encargado de nivel fijo,** de {medio(AJUSTE, 'encargado')} a "
        f"{medio(RECOMBINADOS, 'encargado')} y {medio(PANADERIAS, 'encargado')}.",
        f"- **Contra el encargado cuidadoso el cálculo sigue perdiendo,** y algo más que antes: "
        f"{medio(AJUSTE, 'encargado cuidadoso')} en ajuste, {medio(RECOMBINADOS, 'encargado cuidadoso')} y "
        f"{medio(PANADERIAS, 'encargado cuidadoso')} en los años nuevos.",
        f"- **Lo que más pesa no es cómo se calcula, sino qué se hace cuando algo falla.** Si lo que no trae el "
        f"proveedor no se repone, el coste del cálculo pasa de {eur(normal)} a {eur(peor)} al año.",
    ]


def informe(r: Resultados, medidas: dict[Tarea, Medida]) -> str:
    n_pan = len(_anos(PANADERIAS))
    return "\n".join([
        "# El ahorro, con años que no se usaron para ajustar y casos difíciles",
        "",
        "**Datos simulados.** El restaurante, los platos, los precios y el almacén son ficticios. Solo la variación de",
        "las ventas de un día a otro es real. Los euros sirven para comparar formas de pedir, no para predecir los de",
        "un negocio. «Reglas» es el cálculo del agente, sin modelo y sin ningún reajuste.",
        "",
        "Tres grupos de años:",
        "",
        f"- **De ajuste:** los {len(ANOS)} de siempre. Con ellos se eligieron el colchón del cálculo y, aquí,",
        "  el margen de cada encargado, que después no se toca.",
        f"- **Stuttgart recombinado:** {N_RECOMBINADOS} años con las mismas ventas en otro orden, en bloques de",
        "  cuatro semanas. Secuencias nuevas, datos no.",
        f"- **Panaderías:** {n_pan} años con [ventas de otro negocio](../../datos/publicos/panaderias/README.md),",
        "  de 2016 a 2019. No se habían usado para nada. Solo hay tres periodos distintos, con tres grupos de tiendas",
        "  cada uno.",
        "",
        "«Encargado al día» es como el cuidadoso, pero rehace sus medias con las últimas ocho semanas.",
        "",
        "## En resumen",
        "",
        *resumen(r),
        "",
        "## Cuánto ahorra el cálculo en un año normal",
        "",
        "En negativo, la referencia gana. «Según el año» son los valores entre los que caen nueve de cada diez años",
        "(del menor al mayor cuando hay menos de veinte). Es la variación entre años simulados, no la incertidumbre",
        "sobre un local real, que será mayor.",
        "",
        *tabla_ahorro(r),
        "### Coste de cada forma, Stuttgart recombinado",
        "",
        *tabla_formas(r, RECOMBINADOS),
        "### Coste de cada forma, panaderías",
        "",
        *tabla_formas(r, PANADERIAS),
        "## Casos difíciles (propuestos)",
        "",
        *(f"- **{c.nombre}.** {c.explica}" for c in dificiles.CASOS),
        "",
        "Entre paréntesis, en cuántos años gana el cálculo. Los encargados miran el almacén de verdad, así que los dos",
        "casos sobre contar solo perjudican al cálculo.",
        "",
        "### Stuttgart recombinado",
        "",
        *tabla_casos(r, RECOMBINADOS),
        "### Panaderías",
        "",
        *tabla_casos(r, PANADERIAS),
        "## Si cada encargado acertara su margen cada año",
        "",
        "Referencias más fuertes de lo que nadie podría ser: su margen se elige sabiendo cómo fue el año.",
        "",
        *tabla_a_medida(r, medidas),
        "## Dónde pierde frente al encargado cuidadoso",
        "",
        "Los productos en los que el cálculo tira más que él, en media de todos los años nuevos normales.",
        "",
        *tabla_productos(r),
        "## Límites",
        "",
        "- Los años recombinados repiten las mismas semanas reales: miden la suerte del año, no otro tipo de demanda.",
        "- Las panaderías no son un restaurante y sus ventas son ventas, no demanda.",
        "- El restaurante simulado es el mismo en todas las pruebas: mismos platos, proveedores y caducidades.",
        "  No se ha probado otra carta.",
        "- La subida de precios vale para todo el año. El cálculo solo mira el precio de hoy, así que una subida a",
        "  mitad de año sería lo mismo a partir de ese día.",
        "- Lo retrasado o pendiente no se cuenta como «en camino» al pedir el siguiente, así que puede pedirse dos",
        "  veces a los proveedores que vienen a menudo.",
        "- Los tamaños de las dificultades (una de cada diez, un 30 %) son supuestos, no medidas.",
        "- El tiempo de gestión sigue sin simularse.",
        "",
    ])


def medir() -> tuple[Resultados, dict[Tarea, Medida]]:
    with ProcessPoolExecutor() as procesos:
        margenes = elegir_margenes(procesos)
        tareas = [Tarea(AJUSTE, a, 0, f, margenes.get(f)) for a in range(len(ANOS)) for f in FORMAS]
        for fuente in (RECOMBINADOS, PANADERIAS):
            tareas += [Tarea(fuente, a, c, f, margenes.get(f))
                       for a in range(len(_anos(fuente))) for c in range(len(dificiles.CASOS)) for f in FORMAS]
            tareas += [Tarea(fuente, a, 0, f, m) for a in range(len(_anos(fuente))) for f in PARAMETRO
                       for m in MARGENES if m != margenes[f]]
        medidas = medir_todas(tareas, procesos)
    return Resultados(medidas, margenes), medidas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-guardar", action="store_true")
    args = ap.parse_args()
    texto = informe(*medir())
    print(texto)
    if not args.sin_guardar:
        ruta = RAIZ / "eval" / "resultados" / f"{date.today():%Y-%m-%d}_ahorro_anos_nuevos.md"
        ruta.write_text(texto, encoding="utf-8")
        print(f"Guardado en {ruta.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
