"""Conversión entre lo que muestra el formulario de la bandeja y el modelo de documento."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from comanda.captura.validacion import Aviso
from comanda.modelos import LineaLeida

COLUMNAS_LINEA = ["descripcion", "cantidad", "unidad", "precio_unitario", "descuento_pct", "iva_pct",
                  "importe", "albaran_numero"]


def _vacio(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip())


def _num(v: Any) -> float | None:
    return None if _vacio(v) else float(v)


def _txt(v: Any) -> str | None:
    return None if _vacio(v) else str(v).strip()


def filas_desde_db(lineas: list[dict]) -> list[dict]:
    """Líneas de la base de datos -> filas del editor (números normales, no Decimal)."""
    return [{
        "descripcion": ln["descripcion_original"], "cantidad": _num(ln["cantidad"]), "unidad": ln["unidad"],
        "precio_unitario": _num(ln["precio_unitario"]), "descuento_pct": _num(ln["descuento_pct"]) or None,
        "iva_pct": _num(ln["iva_pct"]), "importe": _num(ln["importe"]), "albaran_numero": ln["albaran_numero"],
    } for ln in lineas]


def lineas_desde_filas(filas: list[dict]) -> tuple[list[LineaLeida], list[Aviso]]:
    """Filas del editor -> líneas. Las filas totalmente vacías se descartan."""
    out: list[LineaLeida] = []
    avisos: list[Aviso] = []
    for n, f in enumerate(filas, start=1):
        if all(_vacio(f.get(c)) for c in COLUMNAS_LINEA):
            continue
        descripcion = _txt(f.get("descripcion")) or ""
        cantidad = _num(f.get("cantidad"))
        if not descripcion:
            avisos.append(Aviso("error", f"línea {n}", "Falta la descripción."))
        if cantidad is None:
            avisos.append(Aviso("error", f"línea {n}", f"{descripcion or 'Línea'}: falta la cantidad."))
        out.append(LineaLeida(
            descripcion=descripcion, cantidad=cantidad or 0.0, unidad=_txt(f.get("unidad")),
            precio_unitario=_num(f.get("precio_unitario")), descuento_pct=_num(f.get("descuento_pct")),
            iva_pct=_num(f.get("iva_pct")), importe=_num(f.get("importe")),
            albaran_numero=_txt(f.get("albaran_numero"))))
    return out, avisos


def fecha_iso(d: date | None) -> str:
    return d.isoformat() if d else ""
