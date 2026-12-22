"""Serie de compras ficticia de 12 meses, con eventos de precio conocidos (la «verdad» de la evaluación).

Todo es simulado: parte de los precios ficticios del catálogo, con ruido pequeño y estos eventos:
- subida: el precio sube un % y se queda (sube de verdad);
- oferta: el precio baja un mes y vuelve al normal (no es una subida real, pero al volver parece una);
- error_factor: una compra con el precio multiplicado por 10 (error de unidad o de lectura).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta

from comanda.precios.reglas import Observacion
from comanda.sinteticos import maestros


@dataclass(frozen=True)
class Evento:
    tipo: str            # subida | oferta | error_factor
    producto_id: int
    proveedor_id: int
    fecha: date          # desde cuándo afecta (en la oferta: el día que vuelve el precio normal es fecha_fin)
    pct: float = 0.0
    fecha_fin: date | None = None


def generar(semilla: int = 7, inicio: date = date(2026, 1, 5), meses: int = 12, n_eventos: int = 12,
            ruido_fresco_pct: float = 4.0) -> tuple[list[Observacion], list[Evento], dict[int, str]]:
    """Devuelve (compras, eventos, nombre de producto por id). Los ids son el orden de productos.csv.

    Los precios de la fruta y la verdura fluctúan cada compra (± `ruido_fresco_pct`); el resto de productos
    mantiene su precio de tarifa hasta que ocurre un evento.
    """
    rng = random.Random(semilla)
    cat = maestros.catalogo()
    prods = maestros.productos()
    ids = {nombre: i for i, nombre in enumerate(prods, start=1)}
    provs = {p: i for i, p in enumerate(dict.fromkeys(c.proveedor for c in cat), start=1)}
    fin = inicio + timedelta(days=30 * meses)

    # Artículos: (producto, proveedor, precio base por unidad base, producto de catálogo). Además de los del
    # catálogo, el distribuidor DAC ofrece como alternativa algunos productos de otros proveedores, a precios
    # algo distintos, para que haya algo que comparar.
    articulos = [(ids[c.producto], provs[c.proveedor], c.precio_ficticio / c.factor_a_base, c.producto) for c in cat]
    for c in [c for c in cat if c.proveedor in ("HVC", "LMA", "OTF")][::3]:
        articulos.append((ids[c.producto], provs["DAC"], c.precio_ficticio / c.factor_a_base * rng.uniform(0.88, 1.18),
                          c.producto))
    categoria = {n: p.categoria for n, p in prods.items()}

    # Eventos sobre artículos distintos, con fechas que dejan margen de historial antes y después.
    elegidos = rng.sample(articulos, min(n_eventos, len(articulos)))
    eventos: list[Evento] = []
    for n, (pid, prov, _, _) in enumerate(elegidos):
        tipo = ("subida", "subida", "oferta", "error_factor")[n % 4]
        f = inicio + timedelta(days=rng.randint(90, 250))
        eventos.append(Evento(tipo, pid, prov, f,
                              pct={"subida": rng.choice([3.0, 8.0, 18.0]), "oferta": -20.0,
                                   "error_factor": 900.0}[tipo],
                              fecha_fin=f + timedelta(days=30) if tipo == "oferta" else None))
    por_art = {(e.producto_id, e.proveedor_id): e for e in eventos}

    compras: list[Observacion] = []
    for pid, prov, base, nombre_producto in articulos:
        d = inicio + timedelta(days=rng.randint(0, 6))
        ev = por_art.get((pid, prov))
        error_hecho = False
        while d < fin:
            factor = 1.0
            oferta = False
            if ev and ev.tipo == "subida" and d >= ev.fecha:
                factor = 1 + ev.pct / 100
            elif ev and ev.tipo == "oferta" and ev.fecha <= d < ev.fecha_fin:
                factor, oferta = 1 + ev.pct / 100, True
            elif ev and ev.tipo == "error_factor" and not error_hecho and d >= ev.fecha:
                factor, error_hecho = 10.0, True
            ruido = ruido_fresco_pct if categoria[nombre_producto] == "fruta y verdura" else 0.0
            precio = base * factor * (1 + rng.uniform(-ruido, ruido) / 100)
            compras.append(Observacion(pid, prov, d, round(precio, 4), oferta=oferta))
            d += timedelta(days=rng.choice([7, 7, 14]))
    return compras, eventos, {i: n for n, i in ids.items()}


def nombres_proveedores() -> dict[int, str]:
    """Nombre (ficticio) de cada proveedor por id, en el orden del catálogo."""
    provs = maestros.proveedores()
    codigos = dict.fromkeys(c.proveedor for c in maestros.catalogo())
    return {i: provs[c].nombre for i, c in enumerate(codigos, start=1)}
