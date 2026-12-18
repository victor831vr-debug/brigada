"""Presupuestos y otros documentos, archivado, intentos de lectura y métricas, contra Postgres real."""

from datetime import date
from pathlib import Path

import psycopg
import pytest
from test_captura_db import URL, NubeFalsa, conn, entorno, final_de, registrar  # noqa: F401 - fixtures

from comanda.captura import metricas, servicio
from comanda.captura import repositorio as repo
from comanda.captura.lectores import LectorDemo
from comanda.lector.extraer import Lectura
from comanda.modelos import DocumentoLeido

pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")


class LectorTipo:
    """Devuelve lo de la demo pero con otro tipo de documento (como si fuera un presupuesto)."""

    def __init__(self, tipo, modelo="haiku"):
        self.tipo, self.nombre, self._demo = tipo, "tipo", LectorDemo()

    def leer(self, reducida, original, modelo):
        lectura = self._demo.leer(reducida, original, modelo)
        doc = lectura.documento.model_copy(update={"tipo": self.tipo, "fecha_vencimiento": None})
        return Lectura(doc, "claude-haiku-5-5", 1500, 400, 6.74, 0.0013)


def test_presupuesto_queda_pendiente_y_no_se_aprueba(conn, entorno):  # noqa: F811
    doc_id = registrar(conn, {**entorno, "lector": LectorTipo("P")})
    d = repo.cargar(conn, doc_id)
    assert d["tipo"] == "P" and d["estado"] == "pendiente" and d["intentos"][0]["tipo_detectado"] == "P"
    final = final_de(conn, doc_id)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    with pytest.raises(ValueError, match="archiva"):
        repo.aprobar(conn, doc_id, final, prov)


def test_la_base_impide_validar_un_presupuesto(conn, entorno):  # noqa: F811
    doc_id = registrar(conn, {**entorno, "lector": LectorTipo("P")})
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("update documento_compra set estado = 'validado' where id = %s", (doc_id,))
    conn.rollback()


def test_archivar_y_devolver_a_la_bandeja(conn, entorno):  # noqa: F811
    doc_id = registrar(conn, {**entorno, "lector": LectorTipo("P")})
    final = final_de(conn, doc_id)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    repo.archivar(conn, doc_id, final, prov)
    conn.commit()
    assert repo.pendientes(conn) == [] and [a["id"] for a in repo.archivados(conn)] == [doc_id]
    assert conn.execute("select count(*) as n from precio_compra").fetchone()["n"] == 0
    ap = conn.execute("select estado, decision->>'accion' as accion from aprobacion where entidad_id = %s",
                      (doc_id,)).fetchone()
    assert ap == {"estado": "aprobado", "accion": "archivar"}

    repo.devolver_a_la_bandeja(conn, doc_id)
    conn.commit()
    assert [p["id"] for p in repo.pendientes(conn)] == [doc_id] and repo.archivados(conn) == []
    assert repo.cargar(conn, doc_id)["propuesta"]["numero"] == final.numero


def test_cambiar_el_tipo_a_factura_permite_aprobar(conn, entorno):  # noqa: F811
    doc_id = registrar(conn, {**entorno, "lector": LectorTipo("P")})
    final = final_de(conn, doc_id).model_copy(update={"tipo": "F"})
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    cambios = repo.aprobar(conn, doc_id, final, prov)
    conn.commit()
    assert "tipo" in cambios and repo.cargar(conn, doc_id)["estado"] == "validado"


def test_foto_archivada_va_a_su_carpeta_de_drive(conn, entorno):  # noqa: F811
    from test_drive import DriveFalso

    from comanda.almacen.drive import AlmacenGoogleDrive

    drive = DriveFalso()
    nube = AlmacenGoogleDrive(drive)
    doc_id = registrar(conn, {**entorno, "lector": LectorTipo("P")}, almacen_nube=nube)
    final = final_de(conn, doc_id)
    repo.archivar(conn, doc_id, final, None)
    conn.commit()
    servicio.archivar_en_nube(conn, doc_id, nube)
    d = repo.cargar(conn, doc_id)
    assert drive.ruta(d["foto_drive_id"]).startswith("Comanda/Archivados/")
    assert Path(drive.ruta(d["foto_drive_id"])).name.startswith("Presupuesto_")


# --------------------------------------------------------------------------- métricas

def sembrar(conn):  # noqa: F811
    """Tres documentos con intentos conocidos: dos con Haiku (uno relee con Sonnet) y uno de demo."""
    docs = []
    for _ in range(3):
        docs.append(conn.execute("insert into documento_compra (estado) values ('pendiente') returning id")
                    .fetchone()["id"])
    filas = [
        (docs[0], "claude-haiku-5-5", "haiku", False, 4.0, 0.001, "leida", None, "F"),
        (docs[1], "claude-haiku-5-5", "haiku", False, 6.0, 0.002, "leida", None, "P"),
        (docs[1], "claude-sonnet-5-5", "sonnet", True, 10.0, 0.02, "fallo", "RuntimeError: x", None),
        (docs[2], "demo-haiku", "haiku", False, 0.0, 0.0, "leida", None, "F"),
    ]
    for f in filas:
        conn.execute("insert into lectura_intento (documento_id, modelo, clave, es_relectura, segundos, coste_usd, "
                     "resultado, error, tipo_detectado) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)", f)
    conn.commit()
    return docs


def test_resumen_y_por_modelo_sin_demo(conn):  # noqa: F811
    sembrar(conn)
    r = metricas.resumen(conn)
    assert (r["lecturas"], r["documentos"], r["fallos"], r["relecturas"], r["no_compras"]) == (3, 2, 1, 1, 1)
    assert float(r["coste_total"]) == pytest.approx(0.023)
    por = {m["modelo"]: m for m in metricas.por_modelo(conn)}
    assert set(por) == {"claude-haiku-5-5", "claude-sonnet-5-5"}
    assert float(por["claude-haiku-5-5"]["segundos_media"]) == 5.0
    assert float(por["claude-haiku-5-5"]["coste_medio"]) == pytest.approx(0.0015)
    assert por["claude-sonnet-5-5"]["fallos"] == 1 and por["claude-sonnet-5-5"]["segundos_media"] is None


def test_mas_lentas_y_tokens_por_segundo(conn):  # noqa: F811
    docs = sembrar(conn)
    conn.execute("update lectura_intento set tokens_salida = 600 where documento_id = %s and clave = 'haiku'",
                 (docs[1],))
    conn.commit()
    lentas = metricas.mas_lentas(conn)
    assert [float(x["segundos"]) for x in lentas] == [6.0, 4.0]          # solo lecturas correctas, sin demo
    assert lentas[0]["tokens_salida"] == 600 and lentas[0]["lineas"] == 0
    haiku = next(m for m in metricas.por_modelo(conn) if m["modelo"] == "claude-haiku-5-5")
    assert float(haiku["tokens_salida_por_s"]) == 60.0                   # 600 tokens / 10 s


def test_incluir_demo_y_periodos(conn):  # noqa: F811
    sembrar(conn)
    assert metricas.resumen(conn, con_demo=True)["lecturas"] == 4
    assert metricas.resumen(conn, desde=date(2100, 1, 1))["lecturas"] == 0
    assert metricas.resumen(conn, desde=metricas.desde_hace(7))["lecturas"] == 3
    assert metricas.desde_hace(None) is None and metricas.desde_hace(7, date(2026, 12, 17)) == date(2026, 12, 10)


def test_por_dia(conn):  # noqa: F811
    sembrar(conn)
    dias = metricas.por_dia(conn)
    assert len(dias) == 1 and dias[0]["lecturas"] == 3 and float(dias[0]["coste"]) == pytest.approx(0.023)


def test_correcciones_agrupa_campos_por_tipo(conn, entorno):  # noqa: F811
    d1 = registrar(conn, entorno)
    f1 = final_de(conn, d1)
    prov = repo.crear_proveedor(conn, f1.proveedor_nombre, f1.proveedor_cif)
    repo.aprobar(conn, d1, f1, prov)                       # sin cambios
    d2 = registrar(conn, {**entorno, "lector": LectorDemo()}, foto=Path(__file__).resolve().parents[1]
                   / "datos/sinteticos/documentos/imagenes/doc02.jpg")
    f2 = final_de(conn, d2)
    prov2 = repo.crear_proveedor(conn, f2.proveedor_nombre + " bis", f2.proveedor_cif)
    f2.lineas[0].cantidad += 1
    f2.lineas[1].cantidad += 1
    f2.numero += "X"
    repo.aprobar(conn, d2, f2, prov2)
    conn.commit()
    c = metricas.correcciones(conn)
    assert (c["aprobados"], c["con_correcciones"]) == (2, 1)
    assert dict(c["campos"]) == {"línea.cantidad": 2, "numero": 1}


def test_los_documentos_archivados_no_cuentan_como_aprobados(conn, entorno):  # noqa: F811
    d = registrar(conn, {**entorno, "lector": LectorTipo("P")})
    repo.archivar(conn, d, final_de(conn, d), None)
    conn.commit()
    assert metricas.correcciones(conn)["aprobados"] == 0


# --------------------------------------------------------------------------- migración 003

def test_migracion_recoge_los_intentos_antiguos_y_se_puede_repetir(conn):  # noqa: F811
    migracion = (Path(__file__).resolve().parents[1] / "comanda/db/migraciones/003_metricas_y_tipos.sql"
                 ).read_text(encoding="utf-8")
    doc = conn.execute(
        "insert into documento_compra (estado, lectura) values ('pendiente', %s::jsonb) returning id",
        ['{"intentos": [{"modelo": "claude-haiku-5-5", "clave": "haiku", "tokens_entrada": 1500, '
         '"tokens_salida": 400, "segundos": 6.74, "coste_usd": 0.0013, "error": null}, '
         '{"modelo": "claude-sonnet-5-5", "clave": "sonnet", "segundos": 9.1, "coste_usd": 0.02, "error": "x"}]}']
    ).fetchone()["id"]
    conn.commit()
    conn.autocommit = True
    conn.execute(migracion)
    conn.execute(migracion)
    filas = conn.execute("select clave, es_relectura, resultado, segundos, coste_usd from lectura_intento "
                         "where documento_id = %s order by id", (doc,)).fetchall()
    assert [(f["clave"], f["es_relectura"], f["resultado"]) for f in filas] == [
        ("haiku", False, "leida"), ("sonnet", True, "fallo")]
    assert float(filas[0]["segundos"]) == 6.74 and float(filas[1]["coste_usd"]) == 0.02
    conn.autocommit = False


def test_documento_leido_acepta_los_cuatro_tipos():
    base = dict(proveedor_nombre="x", numero="1", fecha="2026-12-01", lineas=[])
    for t in "FAPO":
        assert DocumentoLeido(tipo=t, **base).tipo == t
    with pytest.raises(ValueError):
        DocumentoLeido(tipo="Z", **base)


def test_doble_pulsacion_no_repite_la_decision(conn, entorno):  # noqa: F811
    d = registrar(conn, entorno)
    final = final_de(conn, d)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    repo.aprobar(conn, d, final, prov)
    conn.commit()
    for accion in (lambda: repo.aprobar(conn, d, final, prov), lambda: repo.rechazar(conn, d),
                   lambda: repo.archivar(conn, d, final.model_copy(update={"tipo": "P"}), prov)):
        with pytest.raises(repo.DocumentoYaTratado):
            accion()
        conn.rollback()
    assert repo.cargar(conn, d)["estado"] == "validado"
    assert conn.execute("select count(*) as n from aprobacion where entidad_id = %s", (d,)).fetchone()["n"] == 1
