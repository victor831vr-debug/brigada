"""Mide qué cambia si, cuando un proveedor se deja algo, se le pide para el día siguiente.

Uso:
    python eval/probar_urgentes.py                 # escribe eval/resultados/<fecha>_pedidos_urgentes.md
    python eval/probar_urgentes.py --sin-guardar   # solo lo enseña

Usa los mismos años nuevos, casos y márgenes que eval/probar_ahorro.py. No llama a ningún modelo.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "eval"))

from probar_ahorro import (  # noqa: E402
    AGENTE,
    PANADERIAS,
    PARAMETRO,
    RECOMBINADOS,
    REFERENCIAS,
    Tarea,
    _anos,
    elegir_margenes,
)
from simular_compras import eur, num, tabla  # noqa: E402

from comanda.compras import dificiles  # noqa: E402
from comanda.compras.medicion import costes  # noqa: E402
from comanda.compras.simulador import simular  # noqa: E402

FORMAS = (AGENTE, *REFERENCIAS)
CASOS = [i for i, c in enumerate(dificiles.CASOS) if c.faltas]
ATIENDE = (0.0, 0.5, 1.0)       # parte de las veces en que el proveedor puede traerlo al día siguiente
FUENTES = {RECOMBINADOS: "Stuttgart recombinado", PANADERIAS: "Panaderías"}


def medir_una(t: Tarea, atiende: float) -> tuple[float, int]:
    """(coste del año, pedidos urgentes)."""
    parametros, variacion = _anos(t.fuente)[t.ano]
    if t.margen is not None:
        parametros = {**parametros, PARAMETRO[t.forma]: t.margen}
    escenario, reparto = dificiles.preparar(dificiles.CASOS[t.caso], parametros, variacion)
    r = simular(escenario, t.forma, reparto=reparto, urgentes=atiende)
    return float(costes(r).total.sum()), r.urgentes


def medir() -> dict[tuple[str, int, str, float], np.ndarray]:
    """Por cada fuente, caso, forma y parte atendida, una fila por año con el coste y los urgentes."""
    with ProcessPoolExecutor() as procesos:
        margenes = elegir_margenes(procesos)
        claves = [(f, c, forma, a) for f in FUENTES for c in (0, *CASOS) for forma in FORMAS
                  for a in (ATIENDE if c else (0.0,))]
        tareas = [(Tarea(f, y, c, forma, margenes.get(forma)), a) for f, c, forma, a in claves
                  for y in range(len(_anos(f)))]
        medidas = iter(list(procesos.map(medir_una, *zip(*tareas, strict=True), chunksize=8)))
    return {k: np.array([next(medidas) for _ in _anos(k[0])]) for k in claves}


def informe(r: dict) -> str:
    def coste(f: str, c: int, forma: str, a: float) -> float:
        return r[f, c, forma, a][:, 0].mean()

    nadie = next(i for i in CASOS if dificiles.CASOS[i].reposicion is None)
    normal, sin, medias, con = (coste(RECOMBINADOS, *x) for x in (
        (0, AGENTE, 0.0), (nadie, AGENTE, 0.0), (nadie, AGENTE, 0.5), (nadie, AGENTE, 1.0)))
    veces = r[RECOMBINADOS, nadie, AGENTE, 1.0][:, 1].mean() / 52
    lineas = [
        "# Pedir otra vez lo que no llegó",
        "",
        "**Datos simulados**, con los mismos años nuevos y casos difíciles que la",
        "[prueba del ahorro](2026-12-22_ahorro_anos_nuevos.md). Una de cada diez líneas pedidas no viene. Al cerrar",
        "ese día se compara lo que se pidió con lo que llegó y lo que falte se pide al mismo proveedor para el día",
        "siguiente, si es laborable y no le tocaba venir. La cantidad la calcula cada forma de pedir, solo hasta el",
        "reparto siguiente.",
        "",
        "## En resumen",
        "",
        f"- **Si nadie repone lo que falta,** el cálculo pasa de {eur(normal)} a {eur(sin)} al año.",
        f"- **Con el pedido urgente** se queda en {eur(con)}. Si el proveedor solo puede la mitad de las veces, en "
        f"{eur(medias)}.",
        f"- **Sale a {num(veces)} pedidos urgentes por semana,** que hay que aprobar uno a uno.",
        "",
    ]
    for f, nombre in FUENTES.items():
        filas = [[dificiles.CASOS[c].nombre, forma, eur(coste(f, 0, forma, 0.0)),
                  *(eur(coste(f, c, forma, a)) for a in ATIENDE), num(r[f, c, forma, 1.0][:, 1].mean() / 52)]
                 for c in CASOS for forma in FORMAS]
        lineas += [f"## {nombre}, {len(_anos(f))} años", "", "Coste medio al año: lo que se tira más el margen que se "
                   "pierde.", "",
                   *tabla(["Caso", "Forma de pedir", "Año normal", "Sin urgentes", "Lo trae la mitad de las veces",
                           "Lo trae siempre", "Urgentes por semana"], filas)]
    return "\n".join([*lineas,
        "## Límites",
        "",
        "- Que falle una de cada diez líneas es un supuesto, no una medida. Con menos fallos, todo baja.",
        "- Se da por hecho que alguien mira cada entrega y dice lo que falta. Sin eso no hay pedido urgente.",
        "- Que un proveedor venga un día que no le toca depende de cada uno. Por eso está la columna de la mitad.",
        "- No se cuenta lo que pueda cobrar por un viaje aparte ni que no llegue a su pedido mínimo.",
        "- En el caso en que lo que falta llega dos días después, el urgente se suma a lo que llega y puede sobrar.",
        "- Lo que se acaba el mismo día en que tenía que llegar se pierde igual: el urgente llega al día siguiente.",
        "",
    ])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-guardar", action="store_true")
    args = ap.parse_args()
    texto = informe(medir())
    print(texto)
    if not args.sin_guardar:
        ruta = RAIZ / "eval" / "resultados" / f"{date.today():%Y-%m-%d}_pedidos_urgentes.md"
        ruta.write_text(texto, encoding="utf-8")
        print(f"Guardado en {ruta.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
