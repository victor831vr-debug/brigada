"""Reglas de alerta de precio. Funciones puras: sin base de datos, sin IA, sin reloj.

Los precios están siempre en euros por unidad base del producto (kg, l o ud), sin IVA.
Las reglas y sus umbrales iniciales salen de las decisiones de Victor (DECISIONES.md):

- R1 subida puntual: cualquier subida avisa, con el precio nuevo, el anterior y el porcentaje;
  desde un 15 % el aviso es crítico.
- R2 subida acumulada: subida de 10 % o más frente al precio de hace 90 días, hecha en al menos dos escalones
  (crítico). Una sola subida la juzga R1; ir y volver entre dos precios es una sola.
- R5 bajada: el precio baja un 5 % o más frente a la compra anterior (informativo).
- R3 proveedor caro: otro proveedor vende el mismo producto un 10 % más barato (informativo).
- R4 precio sospechoso: a más de 3 veces o menos de un tercio de la mediana (error de unidad o de lectura).
  Una compra así no se usa para comparar las siguientes, salvo que se repita tres veces seguidas: entonces es el
  precio nuevo.
- Si el precio anterior estaba marcado como oferta o prueba, la subida se avisa igualmente pero se dice.
- Un producto sin historial (primera compra) no genera nada.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

Nivel = Literal["info", "aviso", "critico", "sospechoso"]
ORDEN_NIVEL = {"info": 0, "aviso": 1, "critico": 2, "sospechoso": 3}


@dataclass(frozen=True)
class Umbrales:
    aviso_pct: float = 0.0           # R1: subida mínima que avisa; 0 = cualquier subida (decisión de Victor)
    critico_pct: float = 15.0        # R1: subida desde la que el aviso es crítico
    acumulado_pct: float = 10.0      # R2
    ventana_acumulado_dias: int = 90
    subidas_para_acumular: int = 2   # R2: con una sola subida no hay acumulado, decide R1
    caro_pct: float = 10.0           # R3
    bajada_pct: float = 5.0          # R5
    ventana_caro_dias: int = 60
    sospechoso_factor: float = 3.0   # R4
    seguidas_para_creer: int = 3     # R4: compras parecidas seguidas para dar por bueno un nivel de precio nuevo
    ruido_abs: float = 0.001         # € por unidad base: por debajo no es una variación real (redondeos)


@dataclass(frozen=True)
class Observacion:
    producto_id: int
    proveedor_id: int
    fecha: date
    precio: float                    # € por unidad base, sin IVA
    documento_id: int | None = None
    oferta: bool = False             # precio de oferta o de prueba, marcado por la persona


@dataclass(frozen=True)
class Alerta:
    nivel: Nivel
    reglas: tuple[str, ...]
    producto_id: int
    proveedor_id: int
    documento_id: int | None
    fecha: date
    precio_nuevo: float
    precio_ref: float
    variacion_pct: float
    mensaje: str
    desde_oferta: bool = False
    otro_proveedor_id: int | None = None
    detalle: dict = field(default_factory=dict, compare=False)


# Cómo escribe R2 su tramo en el mensaje, para volver a leerlo de una alerta guardada.
_TRAMO_ACUMULADO = re.compile(r"acumulado \d+ días: ([\d.]+) → ([\d.]+) \(\+([\d.]+) %\)")


def acumulado_del_mensaje(mensaje: str) -> tuple[float, float, float] | None:
    """(precio de partida, precio actual, porcentaje) del tramo acumulado de un mensaje, si lo tiene."""
    m = _TRAMO_ACUMULADO.search(mensaje)
    return (float(m[1]), float(m[2]), float(m[3])) if m else None


def _pct(nuevo: float, ref: float) -> float:
    return (nuevo / ref - 1) * 100


def _escalones(precios: list[float], umbrales: Umbrales) -> int:
    """Cuántas veces el precio supera todo lo anterior. Volver a un precio ya visto no suma."""
    maximo, veces = precios[0], 0
    for p in precios[1:]:
        if p - maximo >= umbrales.ruido_abs:
            maximo, veces = p, veces + 1
    return veces


def _raro(precio: float, mediana: float, factor: float) -> bool:
    return precio > mediana * factor or precio < mediana / factor


def sin_sospechosos(serie: list[Observacion], umbrales: Umbrales | None = None) -> list[Observacion]:
    """La serie, en orden de fecha, sin los precios sospechosos (R4) respecto a los anteriores."""
    umbrales = umbrales or Umbrales()
    buenas: list[Observacion] = []
    raras: list[Observacion] = []      # las últimas seguidas que no encajan
    for o in sorted(serie, key=lambda o: o.fecha):
        if not buenas or not _raro(o.precio, statistics.median(b.precio for b in buenas), umbrales.sospechoso_factor):
            buenas.append(o)
            raras = []
            continue
        if raras and _raro(o.precio, statistics.median(r.precio for r in raras), umbrales.sospechoso_factor):
            raras = []
        raras.append(o)
        if len(raras) >= umbrales.seguidas_para_creer:
            buenas, raras = raras, []
    return buenas


def evaluar(nueva: Observacion, historial: list[Observacion], otros: list[Observacion] | None = None,
            umbrales: Umbrales | None = None) -> list[Alerta]:
    """Alertas de una compra nueva.

    `historial`: compras anteriores del MISMO producto y proveedor (en cualquier orden, sin la nueva).
    `otros`: compras recientes del mismo producto en OTROS proveedores (para R3).
    Devuelve como mucho una alerta de subida (R1/R2 juntas, con el nivel más alto), una de proveedor caro
    (R3, informativa) o, en exclusiva, una de precio sospechoso (R4).
    """
    umbrales = umbrales or Umbrales()
    previas = sin_sospechosos([o for o in historial if o.fecha <= nueva.fecha], umbrales)
    if not previas:  # primera compra: no hay con qué comparar
        return []

    mediana = statistics.median(o.precio for o in previas)
    if _raro(nueva.precio, mediana, umbrales.sospechoso_factor):
        return [Alerta(
            "sospechoso", ("R4",), nueva.producto_id, nueva.proveedor_id, nueva.documento_id, nueva.fecha,
            nueva.precio, mediana, _pct(nueva.precio, mediana),
            f"Precio sospechoso: {nueva.precio:.4f} €/ud base frente a {mediana:.4f} € habitual. "
            "¿Se ha confundido la unidad o el formato (caja, docena, garrafa)? Revisa el factor antes de aprobar.")]

    out: list[Alerta] = []
    ultima = previas[-1]
    reglas, nivel, partes = [], "info", []

    v = _pct(nueva.precio, ultima.precio)
    if nueva.precio - ultima.precio >= umbrales.ruido_abs and v >= umbrales.aviso_pct:
        reglas.append("R1")
        nivel = "critico" if v >= umbrales.critico_pct else "aviso"
        partes.append(f"{ultima.precio:.4f} → {nueva.precio:.4f} €/ud base ({v:+.1f} %)")

    ref90 = [o for o in previas if nueva.fecha - timedelta(days=umbrales.ventana_acumulado_dias) <= o.fecha]
    if ref90:
        base = ref90[0]  # la compra más antigua dentro de la ventana
        v90 = _pct(nueva.precio, base.precio)
        if (v90 >= umbrales.acumulado_pct and nueva.precio - base.precio >= umbrales.ruido_abs
                and _escalones([o.precio for o in ref90] + [nueva.precio], umbrales) >= umbrales.subidas_para_acumular):
            reglas.append("R2")
            nivel = "critico"
            partes.append(f"acumulado {umbrales.ventana_acumulado_dias} días: {base.precio:.4f} → "
                          f"{nueva.precio:.4f} ({v90:+.1f} %)")

    if reglas:
        desde_oferta = ultima.oferta and "R1" in reglas
        msg = "Subida de precio: " + "; ".join(partes) + "."
        if desde_oferta:
            msg += " El precio anterior estaba marcado como oferta o prueba."
        if nueva.oferta:
            msg += " Este precio está marcado como oferta o prueba."
        out.append(Alerta(nivel, tuple(reglas), nueva.producto_id, nueva.proveedor_id, nueva.documento_id,
                          nueva.fecha, nueva.precio, ultima.precio, _pct(nueva.precio, ultima.precio), msg,
                          desde_oferta=desde_oferta))
    elif ultima.precio - nueva.precio >= umbrales.ruido_abs and -v >= umbrales.bajada_pct:
        msg = f"Bajada de precio: {ultima.precio:.4f} → {nueva.precio:.4f} €/ud base ({v:+.1f} %)."
        if ultima.oferta:
            msg += " El precio anterior estaba marcado como oferta o prueba."
        if nueva.oferta:
            msg += " Este precio está marcado como oferta o prueba."
        out.append(Alerta("info", ("R5",), nueva.producto_id, nueva.proveedor_id, nueva.documento_id, nueva.fecha,
                          nueva.precio, ultima.precio, v, msg, desde_oferta=ultima.oferta))

    desde = nueva.fecha - timedelta(days=umbrales.ventana_caro_dias)
    baratos = [o for o in (otros or []) if o.producto_id == nueva.producto_id and o.proveedor_id != nueva.proveedor_id
               and desde <= o.fecha <= nueva.fecha and not o.oferta
               and nueva.precio >= o.precio * (1 + umbrales.caro_pct / 100)]
    if baratos:
        mejor = min(baratos, key=lambda o: o.precio)
        out.append(Alerta(
            "info", ("R3",), nueva.producto_id, nueva.proveedor_id, nueva.documento_id, nueva.fecha, nueva.precio,
            mejor.precio, _pct(nueva.precio, mejor.precio),
            f"Otro proveedor lo vende más barato: {mejor.precio:.4f} frente a {nueva.precio:.4f} €/ud base "
            f"({_pct(nueva.precio, mejor.precio):+.1f} %).", otro_proveedor_id=mejor.proveedor_id))
    return out
