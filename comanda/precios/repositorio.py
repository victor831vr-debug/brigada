"""Acceso a la base de datos para productos, alias y precios históricos."""

from __future__ import annotations

from datetime import date, timedelta

from comanda.precios.emparejar import Alias, Emparejamiento, ProductoRef
from comanda.precios.reglas import Alerta, Observacion, Umbrales, evaluar

UNIDADES_BASE = ("kg", "l", "ud")


def productos(conn) -> list[ProductoRef]:
    return [ProductoRef(r["id"], r["nombre"], r["unidad_base"])
            for r in conn.execute("select id, nombre, unidad_base from producto order by nombre").fetchall()]


def categorias(conn) -> list[str]:
    return [r["categoria"] for r in conn.execute("select distinct categoria from producto order by 1").fetchall()]


def alias(conn) -> list[Alias]:
    return [Alias(r["producto_id"], r["proveedor_id"], r["nombre_en_documento"], r["unidad_compra"],
                  float(r["factor_a_base"]), r["confirmaciones"])
            for r in conn.execute("select producto_id, proveedor_id, nombre_en_documento, unidad_compra, "
                                  "factor_a_base, confirmaciones from producto_proveedor").fetchall()]


def crear_producto(conn, nombre: str, categoria: str, unidad_base: str) -> int:
    if unidad_base not in UNIDADES_BASE:
        raise ValueError(f"Unidad base desconocida: {unidad_base}")
    fila = conn.execute("select id from producto where lower(nombre) = lower(%s)", (nombre.strip(),)).fetchone()
    if fila:
        return fila["id"]
    return conn.execute("insert into producto (nombre, categoria, unidad_base) values (%s, %s, %s) returning id",
                        (nombre.strip(), categoria.strip() or "sin categoría", unidad_base)).fetchone()["id"]


def guardar_emparejamientos(conn, doc_id: int, proveedor_id: int, emparejamientos: dict[int, Emparejamiento]) -> None:
    """Asigna producto a las líneas del documento (por orden, desde 1) y recuerda el alias del proveedor.

    El alias es la descripción tal como quedó en la línea. Si la persona aceptó la propuesta sin cambios,
    suma una confirmación; si la cambió o es nuevo, queda con una.
    """
    for orden, e in emparejamientos.items():
        fila = conn.execute("select descripcion_original from linea where documento_id = %s and orden = %s",
                            (doc_id, orden)).fetchone()
        if not fila:
            continue
        nivel = "persona" if not e.sin_cambios else e.nivel_propuesto
        conn.execute("update linea set producto_id = %s, emparejado_por = %s where documento_id = %s and orden = %s",
                     (e.producto_id, nivel, doc_id, orden))
        conn.execute(
            "insert into producto_proveedor (producto_id, proveedor_id, nombre_en_documento, unidad_compra, "
            "factor_a_base, confirmaciones) values (%s, %s, %s, %s, %s, 1) "
            "on conflict (proveedor_id, nombre_en_documento) do update set producto_id = excluded.producto_id, "
            "unidad_compra = excluded.unidad_compra, factor_a_base = excluded.factor_a_base, "
            "confirmaciones = case when %s then producto_proveedor.confirmaciones + 1 else 1 end",
            (e.producto_id, proveedor_id, fila["descripcion_original"], e.unidad_compra or "ud", e.factor,
             e.sin_cambios))


def historial(conn, producto_id: int, proveedor_id: int, excluir_documento: int | None = None) -> list[Observacion]:
    return [Observacion(producto_id, proveedor_id, r["fecha"], float(r["precio_unidad_base"]), r["documento_id"])
            for r in conn.execute(
                "select fecha, precio_unidad_base, documento_id from precio_compra "
                "where producto_id = %s and proveedor_id = %s and documento_id is distinct from %s",
                (producto_id, proveedor_id, excluir_documento)).fetchall()]


def otros_proveedores(conn, producto_id: int, proveedor_id: int, hasta: date, dias: int = 60) -> list[Observacion]:
    """Última compra de cada otro proveedor del mismo producto en los últimos `dias`."""
    return [Observacion(producto_id, r["proveedor_id"], r["fecha"], float(r["precio_unidad_base"]), r["documento_id"])
            for r in conn.execute(
                "select distinct on (proveedor_id) proveedor_id, fecha, precio_unidad_base, documento_id "
                "from precio_compra where producto_id = %s and proveedor_id <> %s and fecha between %s and %s "
                "order by proveedor_id, fecha desc", (producto_id, proveedor_id, hasta - timedelta(days=dias),
                                                      hasta)).fetchall()]


def alertas_previas(conn, doc_id: int, proveedor_id: int, fecha: date,
                    precios: dict[int, tuple[int, float]], umbrales: Umbrales | None = None) -> dict[int, list[Alerta]]:
    """Alertas que saltarían al aprobar. `precios`: nº de línea -> (producto_id, € por unidad base)."""
    out: dict[int, list[Alerta]] = {}
    for n, (producto_id, precio) in precios.items():
        nueva = Observacion(producto_id, proveedor_id, fecha, precio, doc_id)
        alertas = evaluar(nueva, historial(conn, producto_id, proveedor_id, doc_id),
                          otros_proveedores(conn, producto_id, proveedor_id, fecha), umbrales)
        if alertas:
            out[n] = alertas
    return out
