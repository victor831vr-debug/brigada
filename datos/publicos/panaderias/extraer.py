"""Saca de ddop 0.7.6 las 30 series de panadería que usa eval/probar_ahorro.py.

Uso (con el paquete ya descargado y descomprimido):
    python datos/publicos/panaderias/extraer.py <carpeta>/ddop-0.7.6/ddop/datasets/data

Elige, de forma fija, 30 tiendas y producto entre las que abren casi todos los días.
"""

from __future__ import annotations

import csv
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

PRODUCTOS = ("101", "109", "110")
AQUI = Path(__file__).resolve().parent


def leer(ruta: Path) -> list[dict[str, str]]:
    with open(ruta, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def regular(serie: dict[date, float], festivos: set[date]) -> bool:
    """Pocos días cerrados o casi vacíos y una variación parecida a la de un restaurante."""
    mediana = {k: statistics.median(v for f, v in serie.items() if f.weekday() == k) for k in range(7)}
    raros = 0
    for grupo in (4, 5, 6):      # lunes a viernes, sábados, domingos
        dias = [(f, v) for f, v in serie.items() if max(4, f.weekday()) == grupo]
        buenos = [v for f, v in dias if f not in festivos and v > 0 and v >= 0.4 * mediana[f.weekday()]]
        raros += len(dias) - len(buenos)
        media = statistics.fmean(buenos) if buenos else 0
        if not media or statistics.pstdev(buenos) / media >= 0.6:
            return False
    return raros / len(serie) < 0.08


def main(carpeta: Path) -> None:
    datos, ventas = leer(carpeta / "bakery_data.csv"), leer(carpeta / "bakery_target.csv")
    series: dict[tuple[int, str], dict[date, float]] = defaultdict(dict)
    festivos = set()
    for d, v in zip(datos, ventas, strict=True):
        dia = date.fromisoformat(d["date"])      # la columna weekday del original va un día desplazada
        series[int(d["store"]), d["product"]][dia] = float(v["demand"])
        if d["is_holiday"] != "0":
            festivos.add(dia)
    fechas = sorted(next(iter(series.values())))
    validas = {k for k, s in series.items() if sorted(s) == fechas and regular(s, festivos)}
    tiendas = sorted({t for t, _ in validas})
    elegidas: list[tuple[int, str]] = []
    vuelta = 0
    while len(elegidas) < 30:
        for i, tienda in enumerate(tiendas):
            producto = PRODUCTOS[(i + vuelta) % 3]
            if (tienda, producto) in validas and (tienda, producto) not in elegidas and len(elegidas) < 30:
                elegidas.append((tienda, producto))
        vuelta += 1
    with open(AQUI / "demanda.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["fecha", "festivo", *(f"t{t}_p{p}" for t, p in elegidas)])
        for dia in fechas:
            w.writerow([dia.isoformat(), int(dia in festivos), *(f"{series[k][dia]:g}" for k in elegidas)])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
