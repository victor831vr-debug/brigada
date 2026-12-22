"""Carga de los datos maestros ficticios (proveedores, productos, catálogo y recetas)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
DIR_SINTETICOS = RAIZ / "datos" / "sinteticos"


@dataclass(frozen=True)
class Proveedor:
    codigo: str
    nombre: str
    cif: str
    email_pedidos: str
    contacto: str                 # inventado; vacío si no se conoce
    dias_reparto: tuple[str, ...]
    pedido_minimo: float
    dias_pago: int
    factura_mensual: bool


@dataclass(frozen=True)
class Producto:
    nombre: str
    categoria: str
    unidad_base: str
    iva_pct: float
    stock_minimo: float
    alergenos: tuple[str, ...]


@dataclass(frozen=True)
class ArticuloCatalogo:
    proveedor: str
    codigo_proveedor: str
    nombre_en_documento: str
    producto: str
    unidad_compra: str
    factor_a_base: float
    precio_ficticio: float


def _leer_csv(nombre: str) -> list[dict[str, str]]:
    with open(DIR_SINTETICOS / nombre, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def proveedores() -> dict[str, Proveedor]:
    return {
        r["codigo"]: Proveedor(
            codigo=r["codigo"],
            nombre=r["nombre"],
            cif=r["cif"],
            email_pedidos=r["email_pedidos"],
            contacto=r["contacto"],
            dias_reparto=tuple(r["dias_reparto"].split("|")),
            pedido_minimo=float(r["pedido_minimo"]),
            dias_pago=int(r["dias_pago"]),
            factura_mensual=r["factura_mensual"] == "true",
        )
        for r in _leer_csv("proveedores.csv")
    }


def productos() -> dict[str, Producto]:
    return {
        r["nombre"]: Producto(
            nombre=r["nombre"],
            categoria=r["categoria"],
            unidad_base=r["unidad_base"],
            iva_pct=float(r["iva_pct"]),
            stock_minimo=float(r["stock_minimo"]),
            alergenos=tuple(a for a in r["alergenos"].split("|") if a),
        )
        for r in _leer_csv("productos.csv")
    }


def catalogo() -> list[ArticuloCatalogo]:
    return [
        ArticuloCatalogo(
            proveedor=r["proveedor"],
            codigo_proveedor=r["codigo_proveedor"],
            nombre_en_documento=r["nombre_en_documento"],
            producto=r["producto"],
            unidad_compra=r["unidad_compra"],
            factor_a_base=float(r["factor_a_base"]),
            precio_ficticio=float(r["precio_ficticio"]),
        )
        for r in _leer_csv("catalogo.csv")
    ]


def recetas() -> list[dict]:
    with open(DIR_SINTETICOS / "recetas.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["recetas"]
