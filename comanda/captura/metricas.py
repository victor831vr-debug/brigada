"""Métricas de la captura: tiempos, costes, fallos y correcciones, a partir de la base de datos.

Salen de `lectura_intento` (un intento por lectura o relectura) y de `aprobacion` (lo que propuso la IA
frente a lo que decidió la persona). Los intentos del modo demo no cuentan salvo que se pidan.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from comanda.captura.validacion import campos_corregidos

ZONA = "Europe/Madrid"


def _filtro(desde: date | None, con_demo: bool) -> tuple[str, list]:
    cond, params = ["true"], []
    if desde:
        cond.append("li.creado_en >= %s")
        params.append(desde)
    if not con_demo:
        cond.append("li.modelo not like 'demo-%%'")
    return " and ".join(cond), params


def desde_hace(dias: int | None, hoy: date | None = None) -> date | None:
    return None if dias is None else (hoy or date.today()) - timedelta(days=dias)


def resumen(conn, desde: date | None = None, con_demo: bool = False) -> dict:
    """Totales: lecturas, documentos, gasto, relecturas y documentos que no eran compras."""
    where, params = _filtro(desde, con_demo)
    return conn.execute(
        "select count(*) as lecturas, count(distinct li.documento_id) as documentos, "
        "       coalesce(sum(li.coste_usd), 0) as coste_total, "
        "       count(*) filter (where li.resultado = 'fallo') as fallos, "
        "       count(*) filter (where li.es_relectura) as relecturas, "
        "       count(distinct li.documento_id) filter (where li.tipo_detectado in ('P', 'O')) as no_compras "
        f"from lectura_intento li where {where}", params).fetchone()


def por_modelo(conn, desde: date | None = None, con_demo: bool = False) -> list[dict]:
    where, params = _filtro(desde, con_demo)
    return conn.execute(
        "select li.modelo, count(*) as lecturas, count(*) filter (where li.resultado = 'fallo') as fallos, "
        "       round(avg(li.segundos) filter (where li.resultado = 'leida'), 2) as segundos_media, "
        "       round((percentile_cont(0.95) within group (order by li.segundos) "
        "              filter (where li.resultado = 'leida'))::numeric, 2) as segundos_p95, "
        "       round(avg(li.coste_usd), 5) as coste_medio, round(sum(li.coste_usd), 4) as coste_total, "
        "       round(avg(li.tokens_entrada)) as tokens_entrada_medio, "
        "       round(avg(li.tokens_salida)) as tokens_salida_medio, "
        "       round((sum(li.tokens_salida) filter (where li.resultado = 'leida') "
        "              / nullif(sum(li.segundos) filter (where li.resultado = 'leida'), 0))::numeric, 1) "
        "         as tokens_salida_por_s "
        f"from lectura_intento li where {where} group by li.modelo order by lecturas desc", params).fetchall()


def por_dia(conn, desde: date | None = None, con_demo: bool = False) -> list[dict]:
    where, params = _filtro(desde, con_demo)
    return conn.execute(
        f"select (li.creado_en at time zone '{ZONA}')::date as dia, count(*) as lecturas, "
        "       round(avg(li.segundos) filter (where li.resultado = 'leida'), 2) as segundos_media, "
        "       round(sum(li.coste_usd), 4) as coste "
        f"from lectura_intento li where {where} group by 1 order by 1", params).fetchall()


def _campo_general(campo: str) -> str:
    """«linea 3.cantidad» -> «línea.cantidad»; «lineas: 5 leídas, 4 finales» -> «nº de líneas»."""
    if campo.startswith("lineas:"):
        return "nº de líneas"
    m = re.match(r"linea \d+\.(\w+)", campo)
    return f"línea.{m.group(1)}" if m else campo


def correcciones(conn, desde: date | None = None) -> dict:
    """De los documentos aprobados: cuántos se corrigieron y qué campos se corrigen más."""
    cond, params = "d.estado = 'validado' and a.estado in ('aprobado', 'editado')", []
    if desde:
        cond += " and a.decidido_en >= %s"
        params.append(desde)
    filas = conn.execute(
        "select a.propuesta, a.decision->'documento' as final, a.decision->'campos_corregidos' as campos "
        f"from aprobacion a join documento_compra d on d.id = a.entidad_id and a.tipo = 'documento' "
        f"where {cond}", params).fetchall()
    contador: Counter[str] = Counter()
    editados = 0
    for f in filas:
        # Se recalcula con la regla actual, para que las aprobaciones ya guardadas se cuenten igual que las nuevas.
        campos = campos_corregidos(f["propuesta"], f["final"]) if f["propuesta"] and f["final"] else f["campos"] or []
        editados += bool(campos)
        for campo in campos:
            contador[_campo_general(campo)] += 1
    return {"aprobados": len(filas), "con_correcciones": editados,
            "campos": contador.most_common(10)}


def mas_lentas(conn, desde: date | None = None, con_demo: bool = False, limite: int = 5) -> list[dict]:
    """Las lecturas más lentas, con lo que explica el tiempo: tokens de salida y líneas del documento."""
    where, params = _filtro(desde, con_demo)
    return conn.execute(
        "select li.documento_id, li.modelo, li.segundos, li.tokens_salida, "
        "       (select count(*) from linea l where l.documento_id = li.documento_id) as lineas, li.creado_en "
        f"from lectura_intento li where {where} and li.resultado = 'leida' "
        "order by li.segundos desc limit %s", [*params, limite]).fetchall()


# --------------------------------------------------------------------------- acierto por campo

def acierto_por_campo(conn, desde: date | None = None, con_demo: bool = False) -> dict:
    """Acierto de cada modelo campo a campo, contra lo que la persona dejó al aprobar.

    La «verdad» es el documento aprobado (con las correcciones hechas en la Bandeja). Cada intento de
    lectura que guardó su resultado se compara con ella. Si hay más de un modelo, solo cuentan los
    documentos leídos por todos, para que la comparación sea con los mismos documentos.
    """
    cond, params = ["d.estado = 'validado'", "li.resultado = 'leida'", "li.lectura is not null"], []
    if desde:
        cond.append("d.validado_en >= %s")
        params.append(desde)
    if not con_demo:
        cond.append("li.modelo not like 'demo-%%'")
    filas = conn.execute(
        "select distinct on (li.documento_id, li.clave) li.documento_id, li.clave, li.lectura, "
        "  (select a.decision->'documento' from aprobacion a where a.tipo = 'documento' "
        "   and a.entidad_id = d.id and a.decision is not null order by a.id desc limit 1) as final "
        "from lectura_intento li join documento_compra d on d.id = li.documento_id "
        f"where {' and '.join(cond)} order by li.documento_id, li.clave, li.id desc", params).fetchall()
    return resumir_aciertos([f for f in filas if f["final"]])


PRIMERA, ULTIMA = "Primera lectura", "Última antes de aprobar"


def acierto_primera_y_ultima(conn, desde: date | None = None, con_demo: bool = False) -> dict:
    """Acierto del lector en todos los documentos aprobados, lo haya leído el modelo que sea.

    De cada documento se toman la primera lectura que dio resultado y la última anterior a la aprobación. Las
    lecturas hechas después (para comparar modelos) no cuentan.
    """
    cond = ["d.estado = 'validado'", "li.resultado = 'leida'", "li.lectura is not null",
            "li.creado_en <= d.validado_en"]
    params = []
    if desde:
        cond.append("d.validado_en >= %s")
        params.append(desde)
    if not con_demo:
        cond.append("li.modelo not like 'demo-%%'")
    filas = conn.execute(
        "select li.documento_id, li.lectura, "
        "  (select a.decision->'documento' from aprobacion a where a.tipo = 'documento' "
        "   and a.entidad_id = d.id and a.decision is not null order by a.id desc limit 1) as final "
        "from lectura_intento li join documento_compra d on d.id = li.documento_id "
        f"where {' and '.join(cond)} order by li.documento_id, li.id", params).fetchall()
    por_doc: dict[int, list[dict]] = {}
    for f in filas:
        if f["final"]:
            por_doc.setdefault(f["documento_id"], []).append(f)
    elegidas = [{**lecturas[i], "clave": nombre}
                for nombre, i in ((PRIMERA, 0), (ULTIMA, -1)) for lecturas in por_doc.values()]
    res = resumir_aciertos(elegidas)
    return {"documentos": len(por_doc), "lecturas": res["modelos"]}


def resumir_aciertos(filas: list[dict]) -> dict:
    """Agrupa por modelo. `filas`: documento_id, clave, lectura y final (dicts de DocumentoLeido)."""
    from comanda.evaluacion.metricas import comparar
    from comanda.modelos import DocumentoLeido, Verdad

    por_doc: dict[int, set[str]] = {}
    for f in filas:
        por_doc.setdefault(f["documento_id"], set()).add(f["clave"])
    claves = {f["clave"] for f in filas}
    comunes = {d for d, ks in por_doc.items() if ks == claves} if len(claves) > 1 else set(por_doc)

    modelos: dict[str, dict] = {}
    for f in filas:
        if f["documento_id"] not in comunes:
            continue
        final = DocumentoLeido.model_validate(f["final"])
        verdad = Verdad(**final.model_dump(), id=str(f["documento_id"]), imagen="", plantilla="", variante="real",
                        es_simulado=False)
        res = comparar(verdad, DocumentoLeido.model_validate(f["lectura"]))
        m = modelos.setdefault(f["clave"], {"documentos": 0, "perfectos": 0, "campos_ok": 0, "campos_total": 0,
                                            "lineas_inventadas": 0, "por_campo": {}})
        m["documentos"] += 1
        m["perfectos"] += int(res.perfecto)
        m["campos_ok"] += res.campos_ok
        m["campos_total"] += res.campos_total
        m["lineas_inventadas"] += res.lineas_inventadas
        for campo, total in res.totales.items():
            ok, tot = m["por_campo"].get(campo, (0, 0))
            m["por_campo"][campo] = (ok + res.aciertos[campo], tot + total)
    return {"documentos_comparados": len(comunes), "modelos": modelos}
