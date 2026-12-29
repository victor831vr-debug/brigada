"""Acceso a la base de datos para productos, alias y precios históricos."""

from __future__ import annotations

from datetime import date, timedelta

from comanda.precios.emparejar import Alias, Emparejamiento, ProductoRef
from comanda.precios.reglas import Alerta, Observacion, Umbrales, evaluar, sin_sospechosos
from comanda.textos import nombre_propio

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
    nombre = nombre_propio(nombre)
    if not nombre:
        raise ValueError("Falta el nombre del producto.")
    fila = conn.execute("select id from producto where lower(nombre) = lower(%s)", (nombre,)).fetchone()
    if fila:
        return fila["id"]
    return conn.execute("insert into producto (nombre, categoria, unidad_base) values (%s, %s, %s) returning id",
                        (nombre, nombre_propio(categoria) or "sin categoría", unidad_base)).fetchone()["id"]


def guardar_emparejamientos(conn, doc_id: int, proveedor_id: int, emparejamientos: dict[int, Emparejamiento]) -> None:
    """Asigna producto a las líneas del documento (por orden, desde 1) y recuerda el alias del proveedor.

    El alias es la descripción tal como quedó en la línea. Si la persona aceptó la propuesta sin cambios,
    suma una confirmación; si la cambió o es nuevo, queda con una. El factor se guarda también en la línea:
    cambiar mañana el del alias no reescribe lo que se compró hoy.
    """
    for orden, e in emparejamientos.items():
        fila = conn.execute("select descripcion_original from linea where documento_id = %s and orden = %s",
                            (doc_id, orden)).fetchone()
        if not fila:
            continue
        nivel = "persona" if not e.sin_cambios else e.nivel_propuesto
        conn.execute("update linea set producto_id = %s, factor_a_base = %s, emparejado_por = %s, es_oferta = %s "
                     "where documento_id = %s and orden = %s",
                     (e.producto_id, e.factor, nivel, e.oferta, doc_id, orden))
        conn.execute(
            "insert into producto_proveedor (producto_id, proveedor_id, nombre_en_documento, unidad_compra, "
            "factor_a_base, confirmaciones) values (%s, %s, %s, %s, %s, 1) "
            "on conflict (proveedor_id, nombre_en_documento) do update set producto_id = excluded.producto_id, "
            "unidad_compra = excluded.unidad_compra, factor_a_base = excluded.factor_a_base, "
            "confirmaciones = case when %s then producto_proveedor.confirmaciones + 1 else 1 end",
            (e.producto_id, proveedor_id, fila["descripcion_original"], e.unidad_compra or "ud", e.factor,
             e.sin_cambios))


def historial(conn, producto_id: int, proveedor_id: int, excluir_documento: int | None = None) -> list[Observacion]:
    return [Observacion(producto_id, proveedor_id, r["fecha"], float(r["precio_unidad_base"]), r["documento_id"],
                        r["es_oferta"])
            for r in conn.execute(
                "select fecha, precio_unidad_base, documento_id, es_oferta from precio_compra "
                "where producto_id = %s and proveedor_id = %s and documento_id is distinct from %s "
                "order by fecha, documento_id, linea_orden",
                (producto_id, proveedor_id, excluir_documento)).fetchall()]


def otros_proveedores(conn, producto_id: int, proveedor_id: int, hasta: date, dias: int = 60) -> list[Observacion]:
    """Última compra fiable de cada otro proveedor del mismo producto en los últimos `dias`.

    No cuentan los que se están probando ni los que se probaron sin convencer.
    """
    por_proveedor: dict[int, list[Observacion]] = {}
    for r in conn.execute(
            "select proveedor_id, fecha, precio_unidad_base, documento_id, es_oferta from precio_compra "
            "where producto_id = %s and proveedor_id <> %s and fecha <= %s and not exists (select 1 "
            "from proveedor_a_prueba t where t.producto_id = precio_compra.producto_id "
            "and t.proveedor_id = precio_compra.proveedor_id and t.decision is distinct from 'si') "
            "order by fecha, documento_id, linea_orden",
            (producto_id, proveedor_id, hasta)).fetchall():
        por_proveedor.setdefault(r["proveedor_id"], []).append(Observacion(
            producto_id, r["proveedor_id"], r["fecha"], float(r["precio_unidad_base"]), r["documento_id"],
            r["es_oferta"]))
    ultimas = [fiables[-1] for serie in por_proveedor.values() if (fiables := sin_sospechosos(serie))]
    return [o for o in ultimas if o.fecha >= hasta - timedelta(days=dias)]


def alertas_previas(conn, doc_id: int, proveedor_id: int, fecha: date,
                    precios: dict[int, tuple], umbrales: Umbrales | None = None) -> dict[int, list[Alerta]]:
    """Alertas que saltarían al aprobar. `precios`: nº de línea -> (producto_id, € por unidad base[, oferta])."""
    out: dict[int, list[Alerta]] = {}
    for n, (producto_id, precio, *resto) in precios.items():
        nueva = Observacion(producto_id, proveedor_id, fecha, precio, doc_id, bool(resto and resto[0]))
        alertas = evaluar(nueva, historial(conn, producto_id, proveedor_id, doc_id),
                          otros_proveedores(conn, producto_id, proveedor_id, fecha), umbrales)
        if alertas:
            out[n] = alertas
    return out


def generar_alertas(conn, doc_id: int, umbrales: Umbrales | None = None) -> int:
    """Calcula y guarda las alertas de un documento ya validado. Sustituye las pendientes que tuviera."""
    conn.execute("delete from alerta_precio where documento_id = %s and estado = 'pendiente'", (doc_id,))
    n = 0
    for r in conn.execute("select * from precio_compra where documento_id = %s order by linea_orden",
                          (doc_id,)).fetchall():
        nueva = Observacion(r["producto_id"], r["proveedor_id"], r["fecha"], float(r["precio_unidad_base"]), doc_id,
                            r["es_oferta"])
        for a in evaluar(nueva, historial(conn, r["producto_id"], r["proveedor_id"], doc_id),
                         otros_proveedores(conn, r["producto_id"], r["proveedor_id"], r["fecha"]), umbrales):
            cur = conn.execute(
                "insert into alerta_precio (documento_id, linea_orden, producto_id, proveedor_id, fecha, nivel, "
                "reglas, precio_nuevo, precio_ref, variacion_pct, mensaje, desde_oferta, otro_proveedor_id) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "on conflict (documento_id, linea_orden, reglas) do nothing",
                (doc_id, r["linea_orden"], a.producto_id, a.proveedor_id, a.fecha, a.nivel, "+".join(a.reglas),
                 a.precio_nuevo, a.precio_ref, round(a.variacion_pct, 2), a.mensaje, a.desde_oferta,
                 a.otro_proveedor_id))
            n += cur.rowcount
    return n


def marcar_alerta(conn, alerta_id: int, estado: str, motivo: str | None = None) -> None:
    if estado not in ("pendiente", "vista", "descartada"):
        raise ValueError(f"Estado desconocido: {estado}")
    conn.execute("update alerta_precio set estado = %s, motivo = %s where id = %s",
                 (estado, (motivo or "").strip() or None, alerta_id))
