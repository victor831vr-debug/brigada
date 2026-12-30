"""Acceso a la base de datos de la captura. Cada función recibe una conexión abierta."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from comanda.captura.validacion import campos_corregidos
from comanda.lector.extraer import Lectura
from comanda.modelos import DocumentoLeido, LineaLeida
from comanda.textos import nombre_propio, una_linea


class DocumentoYaTratado(Exception):
    """El documento ya no está pendiente (aprobado, archivado o rechazado, p. ej. por una doble pulsación)."""


def _exigir_pendiente(conn, doc_id: int) -> None:
    """Bloquea la fila y comprueba que sigue pendiente, para que dos pulsaciones no se pisen."""
    fila = conn.execute("select estado from documento_compra where id = %s for update", (doc_id,)).fetchone()
    if fila is None or fila["estado"] != "pendiente":
        raise DocumentoYaTratado(f"El documento #{doc_id} ya no está pendiente.")


class DocumentoDuplicado(Exception):
    """Ya existe un documento validado de ese proveedor con el mismo tipo y número."""


class EnlaceNoPosible(Exception):
    """El albarán o la factura que se quería enlazar ha cambiado mientras tanto."""


MARGEN_FACTURA = timedelta(days=100)     # una factura a mes vencido, con holgura


def _norm(texto: str | None) -> str:
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c)).casefold().strip()


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        return None


# --------------------------------------------------------------------------- proveedores

def listar_proveedores(conn) -> list[dict]:
    return conn.execute("select id, nombre, cif from proveedor order by nombre").fetchall()


def buscar_proveedor(conn, nombre: str | None, cif: str | None) -> int | None:
    """Empareja el proveedor leído con uno existente: primero por CIF, luego por nombre."""
    return emparejar_proveedor(listar_proveedores(conn), nombre, cif)


def emparejar_proveedor(provs: list[dict], nombre: str | None, cif: str | None) -> int | None:
    """Lo mismo, sobre una lista de proveedores ya cargada."""
    if cif:
        for p in provs:
            if p["cif"] and _norm(p["cif"]) == _norm(cif):
                return p["id"]
    if nombre:
        for p in provs:
            if _norm(p["nombre"]) == _norm(nombre):
                return p["id"]
    return None


def crear_proveedor(conn, nombre: str, cif: str | None) -> int:
    """Crea el proveedor, o devuelve el que ya tiene ese nombre."""
    fila = conn.execute("select id from proveedor where lower(nombre) = lower(%s)", (nombre_propio(nombre),)).fetchone()
    if fila:
        return fila["id"]
    fila = conn.execute(
        "insert into proveedor (nombre, cif, es_simulado) values (%s, %s, false) returning id",
        (nombre_propio(nombre), una_linea(cif or "", 60) or None)).fetchone()
    return fila["id"]


# --------------------------------------------------------------------------- captura

def crear_captura(conn, *, foto_ruta: str, foto_sha256: str, foto_drive_id: str | None = None,
                  origen: str = "foto") -> int:
    """Crea el documento pendiente en cuanto llega la foto, antes de leerla."""
    fila = conn.execute(
        "insert into documento_compra (estado, origen, foto_ruta, foto_drive_id, foto_sha256, es_simulado) "
        "values ('pendiente', %s, %s, %s, %s, false) returning id",
        (origen, foto_ruta, foto_drive_id, foto_sha256)).fetchone()
    return fila["id"]


def _registrar_intento(conn, doc_id: int, lectura: Lectura, modelo_clave: str) -> None:
    """Guarda el intento de lectura (modelo, tiempo, tokens, coste, resultado) para las métricas."""
    hubo_antes = conn.execute("select 1 from lectura_intento where documento_id = %s limit 1", (doc_id,)).fetchone()
    conn.execute(
        "insert into lectura_intento (documento_id, modelo, clave, es_relectura, segundos, tokens_entrada, "
        "tokens_salida, coste_usd, resultado, error, tipo_detectado, lectura) "
        "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (doc_id, lectura.modelo, modelo_clave, bool(hubo_antes), round(lectura.segundos, 2), lectura.tokens_entrada,
         lectura.tokens_salida, round(lectura.coste_usd, 6), "leida" if lectura.documento else "fallo",
         lectura.error, lectura.documento.tipo if lectura.documento else None,
         Jsonb(lectura.documento.model_dump()) if lectura.documento else None))


def gastado_hoy(conn) -> float:
    """Dólares gastados hoy en leer documentos, según la hora de Madrid."""
    return conn.execute(
        "select coalesce(sum(coste_usd), 0)::float as g from lectura_intento where (creado_en at time zone "
        "'Europe/Madrid')::date = (now() at time zone 'Europe/Madrid')::date").fetchone()["g"]


def intentos(conn, doc_id: int) -> list[dict]:
    return conn.execute(
        "select modelo, clave, es_relectura, segundos, tokens_entrada, tokens_salida, coste_usd, resultado, error, "
        "tipo_detectado, creado_en from lectura_intento where documento_id = %s order by id", (doc_id,)).fetchall()


def guardar_lectura(conn, doc_id: int, lectura: Lectura, modelo_clave: str) -> None:
    """Guarda lo leído como pendiente y deja una propuesta en la bandeja.

    Si ya había una propuesta pendiente (se relee con otro modelo), la sustituye.
    Si la lectura falló, el documento queda igualmente en la bandeja para rellenarlo a mano.
    """
    _registrar_intento(conn, doc_id, lectura, modelo_clave)

    doc = lectura.documento
    conn.execute("delete from linea where documento_id = %s", (doc_id,))
    if doc is None:
        propuesta: dict[str, Any] = {}
    else:
        prov_id = buscar_proveedor(conn, doc.proveedor_nombre, doc.proveedor_cif)
        conn.execute(
            "update documento_compra set tipo = %s, proveedor_id = %s, numero = %s, fecha = %s, "
            "fecha_vencimiento = %s, base_imponible = %s, total_iva = %s, total = %s, "
            "proveedor_leido = %s, cif_leido = %s where id = %s",
            (doc.tipo, prov_id, doc.numero or None, _fecha(doc.fecha),
             _fecha(doc.fecha_vencimiento) if doc.tipo == "F" else None,
             doc.base_imponible, doc.total_iva, doc.total, doc.proveedor_nombre, doc.proveedor_cif, doc_id))
        _insertar_lineas(conn, doc_id, doc.lineas)
        propuesta = doc.model_dump()

    conn.execute("delete from aprobacion where tipo = 'documento' and entidad_id = %s and estado = 'pendiente'",
                 (doc_id,))
    conn.execute("insert into aprobacion (tipo, entidad_id, propuesta) values ('documento', %s, %s)",
                 (doc_id, Jsonb(propuesta)))


def anotar_intento(conn, doc_id: int, lectura: Lectura, modelo_clave: str) -> None:
    """Registra una relectura fallida sin tocar lo que ya había leído."""
    _registrar_intento(conn, doc_id, lectura, modelo_clave)


def _insertar_lineas(conn, doc_id: int, lineas: list[LineaLeida]) -> None:
    for orden, ln in enumerate(lineas, start=1):
        conn.execute(
            "insert into linea (documento_id, orden, descripcion_original, cantidad, unidad, "
            "precio_unitario, descuento_pct, iva_pct, importe, albaran_numero) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (doc_id, orden, ln.descripcion, ln.cantidad, ln.unidad, ln.precio_unitario,
             ln.descuento_pct or 0, ln.iva_pct, ln.importe, ln.albaran_numero))


def anadir_pagina(conn, doc_id: int, orden: int, foto_ruta: str, foto_drive_id: str | None = None) -> None:
    conn.execute(
        "insert into documento_pagina (documento_id, orden, foto_ruta, foto_drive_id) values (%s, %s, %s, %s) "
        "on conflict (documento_id, orden) do update set foto_ruta = excluded.foto_ruta, "
        "foto_drive_id = coalesce(excluded.foto_drive_id, documento_pagina.foto_drive_id)",
        (doc_id, orden, foto_ruta, foto_drive_id))


def marcar_pagina_nube(conn, doc_id: int, orden: int, drive_id: str) -> None:
    conn.execute("update documento_pagina set foto_drive_id = %s where documento_id = %s and orden = %s",
                 (drive_id, doc_id, orden))


def marcar_foto_nube(conn, doc_id: int, drive_id: str) -> None:
    conn.execute("update documento_compra set foto_drive_id = %s where id = %s", (drive_id, doc_id))


# --------------------------------------------------------------------------- bandeja

def cuantos_pendientes(conn) -> int:
    return conn.execute("select count(*) as n from documento_compra where estado = 'pendiente'").fetchone()["n"]


def pendientes(conn) -> list[dict]:
    return conn.execute(
        "select d.id, d.tipo, d.numero, d.fecha, d.creado_en, d.proveedor_leido, p.nombre as proveedor, "
        "       (select li.error from lectura_intento li where li.documento_id = d.id "
        "        order by li.id desc limit 1) as error_lectura "
        "from documento_compra d left join proveedor p on p.id = d.proveedor_id "
        "where d.estado = 'pendiente' order by d.creado_en").fetchall()


def cargar(conn, doc_id: int) -> dict | None:
    """Cabecera, líneas y propuesta original de un documento."""
    cab = conn.execute(
        "select d.*, p.nombre as proveedor from documento_compra d "
        "left join proveedor p on p.id = d.proveedor_id where d.id = %s", (doc_id,)).fetchone()
    if cab is None:
        return None
    cab["lineas"] = conn.execute(
        "select descripcion_original, cantidad, unidad, precio_unitario, descuento_pct, iva_pct, "
        "importe, albaran_numero from linea where documento_id = %s order by orden", (doc_id,)).fetchall()
    ap = conn.execute(
        "select propuesta from aprobacion where tipo = 'documento' and entidad_id = %s "
        "order by id desc limit 1", (doc_id,)).fetchone()
    cab["propuesta"] = ap["propuesta"] if ap else {}
    cab["intentos"] = intentos(conn, doc_id)
    cab["paginas"] = conn.execute(
        "select orden, foto_ruta, foto_drive_id from documento_pagina where documento_id = %s order by orden",
        (doc_id,)).fetchall()
    return cab


def duplicados(conn, proveedor_id: int | None, tipo: str, numero: str, excluir_id: int,
               solo_validados: bool = False) -> list[dict]:
    """Otros documentos con el mismo proveedor, tipo y número.

    Para avisar en la bandeja se cuentan también los pendientes; para bloquear la
    aprobación, solo los ya validados.
    """
    if not proveedor_id or not numero:
        return []
    estados = "= 'validado'" if solo_validados else "<> 'rechazado'"
    return conn.execute(
        "select id, estado, fecha from documento_compra "
        f"where proveedor_id = %s and tipo = %s and numero = %s and id <> %s and estado {estados}",
        (proveedor_id, tipo, numero, excluir_id)).fetchall()


def candidatos_duplicado(conn, proveedor_id: int | None, tipo: str, excluir_id: int) -> list[dict]:
    """Documentos del mismo proveedor y tipo (no rechazados) con sus líneas, para buscar duplicados."""
    if not proveedor_id:
        return []
    docs = conn.execute(
        "select id, estado, numero, fecha::text as fecha, total::float as total from documento_compra "
        "where proveedor_id = %s and tipo = %s and id <> %s and estado in ('pendiente', 'validado') "
        "and numero is not null", (proveedor_id, tipo, excluir_id)).fetchall()
    for d in docs:
        d["lineas"] = conn.execute(
            "select descripcion_original as descripcion, cantidad::float as cantidad, importe::float as importe "
            "from linea where documento_id = %s order by orden", (d["id"],)).fetchall()
    return docs


_LINEAS = ("select descripcion_original as descripcion, cantidad::float as cantidad, albaran_numero from linea "
           "where documento_id = %s order by orden")


def albaranes_sueltos(conn, proveedor_id: int | None, fecha: date | None) -> list[dict]:
    """Albaranes del proveedor, aprobados o pendientes, que podrían ir en una factura de esa fecha."""
    if not proveedor_id or not fecha:
        return []
    docs = conn.execute(
        "select id, numero, fecha, estado from documento_compra where tipo = 'A' and proveedor_id = %s "
        "and factura_id is null and estado in ('validado', 'pendiente') and numero is not null "
        "and fecha between %s and %s order by fecha, id",
        (proveedor_id, fecha - MARGEN_FACTURA, fecha + timedelta(days=7))).fetchall()
    return [{**d, "lineas": conn.execute(_LINEAS, (d["id"],)).fetchall()} for d in docs]


def facturas_posibles(conn, proveedor_id: int | None, fecha: date | None) -> list[dict]:
    """Facturas ya aprobadas que podrían incluir un albarán de esa fecha, sin las líneas de los ya enlazados."""
    if not proveedor_id or not fecha:
        return []
    docs = conn.execute(
        "select d.id, d.numero, d.fecha, (select a.decision -> 'documento' -> 'albaranes_referenciados' "
        "from aprobacion a where a.tipo = 'documento' and a.entidad_id = d.id order by a.id desc limit 1) as citados "
        "from documento_compra d where d.tipo = 'F' and d.proveedor_id = %s and d.estado = 'validado' "
        "and d.fecha between %s and %s order by d.fecha, d.id",
        (proveedor_id, fecha - timedelta(days=7), fecha + MARGEN_FACTURA)).fetchall()
    for d in docs:
        d["citados"] = d["citados"] or []
        d["lineas"] = conn.execute(_LINEAS, (d["id"],)).fetchall()
        d["enlazadas"] = conn.execute(
            "select l.descripcion_original as descripcion, l.cantidad::float as cantidad from linea l "
            "join documento_compra a on a.id = l.documento_id where a.factura_id = %s", (d["id"],)).fetchall()
    return docs


def _enlazar(conn, factura_id: int, albaran_id: int) -> None:
    """Solo entre documentos aprobados del mismo proveedor, y un albarán no cambia de factura sin querer."""
    if conn.execute(
            "update documento_compra a set factura_id = f.id from documento_compra f where f.id = %s and a.id = %s "
            "and f.tipo = 'F' and a.tipo = 'A' and f.estado = 'validado' and a.estado = 'validado' "
            "and a.proveedor_id = f.proveedor_id and a.factura_id is null returning a.id",
            (factura_id, albaran_id)).fetchone() is None:
        raise EnlaceNoPosible("El albarán y la factura ya no se pueden enlazar: uno de los dos ha cambiado. No se ha "
                              "guardado nada; míralo y vuelve a aprobar.")


def misma_foto(conn, sha: str, excluir_id: int) -> list[dict]:
    return conn.execute(
        "select id, estado from documento_compra where foto_sha256 = %s and id <> %s and estado <> 'rechazado'",
        (sha, excluir_id)).fetchall()


def aprobar(conn, doc_id: int, final: DocumentoLeido, proveedor_id: int, decidido_por: str = "usuario",
            emparejamientos: dict | None = None, albaranes: Sequence[int] = (),
            factura_id: int | None = None) -> list[str]:
    """Valida el documento con la versión corregida por la persona. Devuelve los campos que cambió.

    `albaranes`: los que agrupa esta factura. `factura_id`: la que ya incluye este albarán.
    """
    if final.tipo not in ("F", "A"):
        raise ValueError("Solo las facturas y los albaranes pueden aprobarse; el resto se archiva.")
    _exigir_pendiente(conn, doc_id)
    if duplicados(conn, proveedor_id, final.tipo, final.numero, doc_id, solo_validados=True):
        raise DocumentoDuplicado(f"Ya existe la {final.tipo} {final.numero} de ese proveedor.")
    ap = conn.execute(
        "select id, propuesta from aprobacion where tipo = 'documento' and entidad_id = %s "
        "and estado = 'pendiente' order by id desc limit 1", (doc_id,)).fetchone()
    propuesta = ap["propuesta"] if ap else {}
    final_dict = final.model_dump()
    cambios = campos_corregidos(propuesta, final_dict) if propuesta else ["sin lectura previa"]

    try:
        conn.execute(
            "update documento_compra set tipo = %s, proveedor_id = %s, numero = %s, fecha = %s, "
            "fecha_vencimiento = %s, base_imponible = %s, total_iva = %s, total = %s, "
            "estado = 'validado', validado_en = now() where id = %s",
            (final.tipo, proveedor_id, final.numero.strip(), _fecha(final.fecha),
             _fecha(final.fecha_vencimiento) if final.tipo == "F" else None,
             final.base_imponible, final.total_iva, final.total, doc_id))
    except psycopg.errors.UniqueViolation as exc:
        raise DocumentoDuplicado(f"Ya existe la {final.tipo} {final.numero} de ese proveedor.") from exc
    conn.execute("delete from linea where documento_id = %s", (doc_id,))
    _insertar_lineas(conn, doc_id, final.lineas)
    for albaran_id in albaranes:
        _enlazar(conn, doc_id, albaran_id)
    if factura_id is not None:
        _enlazar(conn, factura_id, doc_id)
    if emparejamientos:
        from comanda.precios import repositorio as precios

        precios.guardar_emparejamientos(conn, doc_id, proveedor_id, emparejamientos)
        if final.tipo in ("F", "A"):
            precios.generar_alertas(conn, doc_id)
    if ap:
        conn.execute(
            "update aprobacion set estado = %s, decision = %s, decidido_por = %s, decidido_en = now() "
            "where id = %s",
            ("editado" if cambios else "aprobado", Jsonb({"documento": final_dict, "campos_corregidos": cambios}),
             decidido_por, ap["id"]))
    return cambios


def rechazar(conn, doc_id: int, decidido_por: str = "usuario") -> None:
    _exigir_pendiente(conn, doc_id)
    conn.execute("update documento_compra set estado = 'rechazado' where id = %s", (doc_id,))
    conn.execute(
        "update aprobacion set estado = 'rechazado', decidido_por = %s, decidido_en = now() "
        "where tipo = 'documento' and entidad_id = %s and estado = 'pendiente'", (decidido_por, doc_id))


def archivar(conn, doc_id: int, final: DocumentoLeido, proveedor_id: int | None, decidido_por: str = "usuario") -> None:
    """Guarda un presupuesto u otro documento sin que cuente como compra (estado «archivado»).

    No entra en las vistas de precios ni de costes, que solo leen documentos validados.
    """
    _exigir_pendiente(conn, doc_id)
    conn.execute(
        "update documento_compra set tipo = %s, proveedor_id = %s, numero = %s, fecha = %s, "
        "fecha_vencimiento = null, base_imponible = %s, total_iva = %s, total = %s, estado = 'archivado' "
        "where id = %s",
        (final.tipo, proveedor_id, final.numero.strip() or None, _fecha(final.fecha),
         final.base_imponible, final.total_iva, final.total, doc_id))
    conn.execute("delete from linea where documento_id = %s", (doc_id,))
    _insertar_lineas(conn, doc_id, final.lineas)
    conn.execute(
        "update aprobacion set estado = 'aprobado', decision = %s, decidido_por = %s, decidido_en = now() "
        "where tipo = 'documento' and entidad_id = %s and estado = 'pendiente'",
        (Jsonb({"accion": "archivar", "documento": final.model_dump()}), decidido_por, doc_id))


def archivados(conn) -> list[dict]:
    return conn.execute(
        "select d.id, d.tipo, d.numero, d.creado_en, d.proveedor_leido, p.nombre as proveedor "
        "from documento_compra d left join proveedor p on p.id = d.proveedor_id "
        "where d.estado = 'archivado' order by d.creado_en desc").fetchall()


def devolver_a_la_bandeja(conn, doc_id: int) -> None:
    """Saca un documento archivado y lo vuelve a dejar pendiente, con una nueva propuesta de aprobación."""
    previa = conn.execute(
        "select decision from aprobacion where tipo = 'documento' and entidad_id = %s and decision is not null "
        "order by id desc limit 1", (doc_id,)).fetchone()
    propuesta = (previa["decision"] or {}).get("documento", {}) if previa else {}
    conn.execute("update documento_compra set estado = 'pendiente' where id = %s and estado = 'archivado'", (doc_id,))
    conn.execute("insert into aprobacion (tipo, entidad_id, propuesta) values ('documento', %s, %s)",
                 (doc_id, Jsonb(propuesta)))
