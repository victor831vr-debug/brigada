"""Acierto por campo y por modelo, contra el documento que la persona dejó al aprobar."""

from comanda.captura.metricas import resumir_aciertos
from comanda.modelos import DocumentoLeido, LineaLeida


def _doc(total=121.0, lineas=2):
    ls = [LineaLeida(descripcion=f"Producto {n}", cantidad=n, unidad="kg", precio_unitario=10.0,
                     importe=10.0 * n) for n in range(1, lineas + 1)]
    return DocumentoLeido(tipo="F", proveedor_nombre="Proveedor Demo", numero="F-1", fecha="2026-01-05",
                          base_imponible=30.0, total_iva=3.0, total=total, lineas=ls).model_dump()


def _fila(doc_id, clave, lectura, final):
    return {"documento_id": doc_id, "clave": clave, "lectura": lectura, "final": final}


def test_un_campo_corregido_cuenta_como_fallo_solo_de_ese_modelo():
    final = _doc(total=33.0)
    filas = [_fila(1, "haiku", _doc(total=121.0), final), _fila(1, "sonnet", final, final)]
    r = resumir_aciertos(filas)
    assert r["documentos_comparados"] == 1
    assert r["modelos"]["haiku"]["por_campo"]["total"] == (0, 1)
    assert r["modelos"]["sonnet"]["por_campo"]["total"] == (1, 1)
    assert r["modelos"]["haiku"]["perfectos"] == 0 and r["modelos"]["sonnet"]["perfectos"] == 1


def test_solo_cuentan_los_documentos_leidos_por_todos_los_modelos():
    f = _doc()
    filas = [_fila(1, "haiku", f, f), _fila(2, "haiku", f, f), _fila(1, "sonnet", f, f)]
    r = resumir_aciertos(filas)
    assert r["documentos_comparados"] == 1
    assert r["modelos"]["haiku"]["documentos"] == r["modelos"]["sonnet"]["documentos"] == 1


def test_con_un_solo_modelo_cuentan_todos():
    f = _doc()
    r = resumir_aciertos([_fila(1, "haiku", f, f), _fila(2, "haiku", f, f)])
    assert r["modelos"]["haiku"]["documentos"] == 2


def test_linea_borrada_por_la_persona_no_desplaza_las_demas():
    final = _doc(lineas=2)
    leido = _doc(lineas=3)  # el modelo inventó una tercera línea
    r = resumir_aciertos([_fila(1, "haiku", leido, final)])
    m = r["modelos"]["haiku"]
    assert m["lineas_inventadas"] == 1
    assert m["por_campo"]["linea.cantidad"] == (2, 2)


# --- con Postgres real (se salta sin COMANDA_TEST_DATABASE_URL) ----------------------------------

import os  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_consulta_de_acierto_con_la_base(tmp_path):
    import psycopg
    from psycopg.rows import dict_row

    from comanda.almacen.fotos import AlmacenLocal
    from comanda.captura import metricas, servicio
    from comanda.captura import repositorio as repo
    from comanda.captura.lectores import LectorDemo
    from comanda.lector.extraer import Lectura
    from comanda.sinteticos import facturas

    esquema = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema.read_text(encoding="utf-8"))
    foto = facturas.DIR_DOCS / "imagenes" / "doc01.jpg"
    with psycopg.connect(URL, row_factory=dict_row) as c:
        doc = servicio.registrar_foto(c, foto, LectorDemo(), AlmacenLocal(tmp_path / "f"),
                                      dir_trabajo=tmp_path / "t")
        final = DocumentoLeido.model_validate(repo.cargar(c, doc)["propuesta"])
        final.total = (final.total or 0) + 1  # la persona corrige el total
        pid = repo.crear_proveedor(c, final.proveedor_nombre, final.proveedor_cif)
        # Una relectura antes de aprobar, ya sin el fallo, y otra después (una comparación de modelos).
        releida = Lectura(final, "demo-sonnet", 1, 1, 0.1, 0.0)
        repo.anotar_intento(c, doc, releida, "sonnet")
        c.commit()
        repo.aprobar(c, doc, final, pid)
        c.commit()
        repo.anotar_intento(c, doc, Lectura(final.model_copy(update={"numero": "otro"}), "demo-opus", 1, 1, 0.1, 0.0),
                            "opus")
        c.commit()
        dos = metricas.acierto_primera_y_ultima(c, None, con_demo=True)
        r = metricas.acierto_por_campo(c, None, con_demo=True)
    primera, ultima = dos["lecturas"][metricas.PRIMERA], dos["lecturas"][metricas.ULTIMA]
    assert dos["documentos"] == 1
    assert primera["campos_ok"] == primera["campos_total"] - 1
    assert ultima["campos_ok"] == ultima["campos_total"]
    m = r["modelos"]["haiku"]
    assert r["documentos_comparados"] == 1
    assert m["por_campo"]["total"] == (0, 1)
    assert m["campos_ok"] == m["campos_total"] - 1
