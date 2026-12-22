"""Genera el SQL que carga los datos ficticios en una base con el esquema creado.

Uso:
    python -m comanda.db.semilla > /tmp/semilla.sql
    psql "$DATABASE_URL" -f comanda/db/schema.sql -f /tmp/semilla.sql

Los documentos se cargan como validados, como si una persona ya los hubiera revisado.
"""

from __future__ import annotations

import json

from comanda.sinteticos import facturas, maestros


def q(v) -> str:
    """Literal SQL."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "array[" + ", ".join(q(x) for x in v) + "]::text[]" if v else "'{}'"
    return "'" + str(v).replace("'", "''") + "'"


def generar_sql() -> str:
    provs = maestros.proveedores()
    prods = maestros.productos()
    cat = maestros.catalogo()
    verdades = facturas.construir_verdades()
    plan = {p.id: p for p in facturas.PLAN}
    s = ["-- DATOS SIMULADOS generados por comanda.db.semilla", "begin;"]

    for p in provs.values():
        s.append(
            "insert into proveedor (nombre, cif, email_pedidos, contacto, dias_reparto, pedido_minimo, "
            "dias_pago, factura_mensual) values "
            f"({q(p.nombre)}, {q(p.cif)}, {q(p.email_pedidos)}, {q(p.contacto)}, {q(list(p.dias_reparto))}, "
            f"{q(p.pedido_minimo)}, {q(p.dias_pago)}, {q(p.factura_mensual)});")
    for p in prods.values():
        s.append(
            "insert into producto (nombre, categoria, unidad_base, stock_minimo, alergenos) values "
            f"({q(p.nombre)}, {q(p.categoria)}, {q(p.unidad_base)}, {q(p.stock_minimo)}, "
            f"{q(list(p.alergenos))});")
    for a in cat:
        s.append(
            "insert into producto_proveedor (producto_id, proveedor_id, nombre_en_documento, "
            "codigo_proveedor, unidad_compra, factor_a_base) values ("
            f"(select id from producto where nombre = {q(a.producto)}), "
            f"(select id from proveedor where nombre = {q(provs[a.proveedor].nombre)}), "
            f"{q(a.nombre_en_documento)}, {q(a.codigo_proveedor)}, {q(a.unidad_compra)}, "
            f"{q(a.factor_a_base)});")

    for v in verdades.values():
        prov = f"(select id from proveedor where nombre = {q(v.proveedor_nombre)})"
        lectura = json.dumps({"origen": "verdad etiquetada"}, ensure_ascii=False)
        s.append(
            "insert into documento_compra (tipo, proveedor_id, numero, fecha, fecha_vencimiento, "
            "base_imponible, total_iva, total, estado, foto_ruta, lectura, validado_en) values ("
            f"{q(v.tipo)}, {prov}, {q(v.numero)}, {q(v.fecha)}, {q(v.fecha_vencimiento)}, "
            f"{q(v.base_imponible)}, {q(v.total_iva)}, {q(v.total)}, 'validado', "
            f"{q('datos/sinteticos/documentos/' + v.imagen)}, {q(lectura)}::jsonb, now());")
        doc = (f"(select id from documento_compra where proveedor_id = {prov} "
               f"and tipo = {q(v.tipo)} and numero = {q(v.numero)})")
        for orden, ln in enumerate(v.lineas, start=1):
            producto = ("(select producto_id from producto_proveedor where proveedor_id = "
                        f"{prov} and nombre_en_documento = {q(ln.descripcion)})")
            factor = producto.replace("select producto_id", "select factor_a_base")
            s.append(
                "insert into linea (documento_id, orden, descripcion_original, producto_id, factor_a_base, "
                "cantidad, unidad, precio_unitario, descuento_pct, iva_pct, importe, "
                f"albaran_numero) values ({doc}, {orden}, {q(ln.descripcion)}, {producto}, {factor}, "
                f"{q(ln.cantidad)}, {q(ln.unidad)}, {q(ln.precio_unitario)}, "
                f"{q(ln.descuento_pct or 0)}, {q(ln.iva_pct)}, {q(ln.importe)}, "
                f"{q(ln.albaran_numero)});")

    # Enlace albarán -> factura a mes vencido.
    for p in plan.values():
        for alb_id in p.agrupa:
            alb = verdades[alb_id]
            s.append(
                "update documento_compra a set factura_id = f.id from documento_compra f "
                f"where f.tipo = 'F' and f.numero = {q(verdades[p.id].numero)} "
                f"and a.tipo = 'A' and a.numero = {q(alb.numero)} "
                "and a.proveedor_id = f.proveedor_id;")

    for r in maestros.recetas():
        s.append(
            "insert into receta (nombre, categoria, precio_venta) values "
            f"({q(r['nombre'])}, {q(r['categoria'])}, {q(r['precio_venta'])});")
        for i in r["ingredientes"]:
            s.append(
                "insert into receta_ingrediente (receta_id, producto_id, cantidad, unidad) values ("
                f"(select id from receta where nombre = {q(r['nombre'])}), "
                f"(select id from producto where nombre = {q(i['producto'])}), "
                f"{q(i['cantidad'])}, {q(i['unidad'])});")
    s.append("commit;")
    return "\n".join(s) + "\n"


if __name__ == "__main__":
    print(generar_sql(), end="")
