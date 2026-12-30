"""Lógica del emparejamiento en la Bandeja, sin Streamlit, para poder probarla."""

from __future__ import annotations

import math

from comanda.captura.formulario import COLUMNAS_LINEA, _vacio
from comanda.captura.validacion import Aviso
from comanda.precios.emparejar import (
    Alias,
    Emparejamiento,
    ProductoRef,
    precio_base,
    proponer,
    sugerir_factor,
)

FACTOR_MINIMO, FACTOR_MAXIMO = 0.0001, 100_000.0
NUEVO_PRODUCTO = "➕ Producto nuevo"
COLUMNAS_EMPAREJADO = ["producto", "factor", "oferta"]
NIVELES = {"alias": "alias guardado", "texto": "mismo texto", "similitud": "parecido", "ninguno": "sin sugerencia"}


def filas_utiles(filas: list[dict]) -> list[dict]:
    """Las mismas filas que se convierten en líneas: se descartan las totalmente vacías."""
    return [f for f in filas if not all(_vacio(f.get(c)) for c in COLUMNAS_LINEA)]


def _numero(v) -> float | None:
    return None if _vacio(v) else float(v)


def sugerencia(fila: dict, proveedor_id: int | None, alias: list[Alias], productos: list[ProductoRef]):
    """(nombre de producto, factor, propuesta) que se prerrellena para una fila."""
    desc = str(fila.get("descripcion") or "")
    prop = proponer(desc, proveedor_id if proveedor_id is not None else -1, alias, productos)
    if prop.producto_id is None:
        return None, None, prop
    prod = next(p for p in productos if p.id == prop.producto_id)
    factor = prop.factor or sugerir_factor(fila.get("unidad"), desc, prod.unidad_base)
    return prod.nombre, factor, prop


def preparar_filas(filas: list[dict], proveedor_id: int | None, alias: list[Alias],
                   productos: list[ProductoRef]) -> list[dict]:
    """Añade las columnas «producto» y «factor» con la mejor propuesta (que la persona confirma o cambia)."""
    out = []
    for f in filas:
        nombre, factor, _ = sugerencia(f, proveedor_id, alias, productos)
        out.append({**f, "producto": nombre, "factor": factor, "oferta": bool(f.get("oferta"))})
    return out


def emparejamientos(filas: list[dict], proveedor_id: int | None, alias: list[Alias], productos: list[ProductoRef],
                    ids_nuevos: dict[int, int] | None = None) -> tuple[dict[int, Emparejamiento], list[Aviso]]:
    """Lo que la persona dejó en las filas: nº de línea (desde 1) -> Emparejamiento, y avisos.

    `ids_nuevos`: nº de línea -> id del producto recién creado para las filas marcadas como nuevas.
    """
    por_nombre = {p.nombre: p for p in productos}
    out: dict[int, Emparejamiento] = {}
    avisos: list[Aviso] = []
    sin_producto = 0
    for n, f in enumerate(filas_utiles(filas), start=1):
        nombre = None if _vacio(f.get("producto")) else str(f["producto"])
        if nombre is None:
            sin_producto += 1
            continue
        if nombre == NUEVO_PRODUCTO:
            producto_id = (ids_nuevos or {}).get(n)
            if producto_id is None:
                continue
        elif nombre in por_nombre:
            producto_id = por_nombre[nombre].id
        else:
            avisos.append(Aviso("error", f"línea {n}", f"El producto «{nombre}» no existe."))
            continue
        factor = _numero(f.get("factor"))
        if factor is None or math.isnan(factor) or not FACTOR_MINIMO <= factor <= FACTOR_MAXIMO:
            avisos.append(Aviso("error", f"línea {n}", f"{f.get('descripcion')}: falta el factor (cuántos kg, l o "
                                "unidades trae cada unidad comprada) o no es una cifra posible."))
            continue
        _, _, prop = sugerencia(f, proveedor_id, alias, productos)
        out[n] = Emparejamiento(producto_id, str(f.get("unidad") or "ud"), factor, prop.nivel, prop.producto_id,
                                prop.factor, oferta=bool(f.get("oferta")))
    if sin_producto:
        avisos.append(Aviso("info", "cabecera", f"{sin_producto} línea(s) sin producto. Puedes aprobar "
                            "igual y crearlos luego juntos en Pedidos > Fichas."))
    return out, avisos


def precios_base(filas: list[dict], emp: dict[int, Emparejamiento]) -> dict[int, tuple[int, float, bool]]:
    """nº de línea -> (producto, €/unidad base, oferta) para las líneas emparejadas con precio."""
    out = {}
    for n, f in enumerate(filas_utiles(filas), start=1):
        if n in emp:
            p = precio_base(_numero(f.get("precio_unitario")), _numero(f.get("descuento_pct")), emp[n].factor)
            if p is not None:
                out[n] = (emp[n].producto_id, p, emp[n].oferta)
    return out


def avisos_de_alerta(alertas: dict[int, list]) -> list[Aviso]:
    """Alertas de precio -> avisos de la Bandeja (todos informativos: nada bloquea)."""
    etiqueta = {"critico": "", "sospechoso": "REVISAR. ", "aviso": "", "info": ""}
    out = []
    for n, lista in sorted(alertas.items()):
        for a in lista:
            out.append(Aviso("info" if a.nivel == "info" else "aviso", f"línea {n}",
                             etiqueta[a.nivel] + a.mensaje, "P-" + "+".join(a.reglas)))
    return out
