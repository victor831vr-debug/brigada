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
    """Devuelve (compras, eventos, nombres de producto por id). Los ids son el orden del catálogo.

    Los precios de la fruta y la verdura fluctúan cada compra (± `ruido_fresco_pct`); el resto de productos
    mantiene su precio de tarifa hasta que ocurre un evento.
    """
    rng = random.Random(semilla)
    cat = maestros.catalogo()
    categoria = {n: p.categoria for n, p in maestros.productos().items()}
    provs = {p: i for i, p in enumerate(dict.fromkeys(c.proveedor for c in cat), start=1)}
    articulos = [(i, c) for i, c in enumerate(cat, start=1)]  # producto_id = nº de artículo (producto×proveedor)
    fin = inicio + timedelta(days=30 * meses)

    # Eventos sobre artículos distintos, con fechas que dejan margen de historial antes y después.
    elegidos = rng.sample(articulos, min(n_eventos, len(articulos)))
    eventos: list[Evento] = []
    for n, (pid, art) in enumerate(elegidos):
        tipo = ("subida", "subida", "oferta", "error_factor")[n % 4]
        f = inicio + timedelta(days=rng.randint(90, 250))
        eventos.append(Evento(tipo, pid, provs[art.proveedor], f,
                              pct={"subida": rng.choice([3.0, 8.0, 18.0]), "oferta": -20.0,
                                   "error_factor": 900.0}[tipo],
                              fecha_fin=f + timedelta(days=30) if tipo == "oferta" else None))
    por_art = {e.producto_id: e for e in eventos}

    compras: list[Observacion] = []
    for pid, art in articulos:
        base = art.precio_ficticio / art.factor_a_base
        d = inicio + timedelta(days=rng.randint(0, 6))
        ev = por_art.get(pid)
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
            ruido = ruido_fresco_pct if categoria[art.producto] == "fruta y verdura" else 0.0
            precio = base * factor * (1 + rng.uniform(-ruido, ruido) / 100)
            compras.append(Observacion(pid, provs[art.proveedor], d, round(precio, 4), oferta=oferta))
            d += timedelta(days=rng.choice([7, 7, 14]))
    return compras, eventos, {pid: art.nombre_en_documento for pid, art in articulos}
