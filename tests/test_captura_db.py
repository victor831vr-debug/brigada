"""Recorrido foto -> lectura -> bandeja -> aprobación contra un Postgres real.

Se salta sin COMANDA_TEST_DATABASE_URL. Usa una base vacía: la borra y crea el esquema.
"""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from comanda.almacen.fotos import AlmacenLocal
from comanda.captura import repositorio as repo
from comanda.captura import servicio
from comanda.captura.lectores import LectorDemo
from comanda.sinteticos import facturas

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
ESQUEMA = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
FOTO = facturas.DIR_DOCS / "imagenes" / "doc01.jpg"


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(ESQUEMA.read_text(encoding="utf-8"))
    with psycopg.connect(URL, row_factory=dict_row) as c:
        yield c


@pytest.fixture()
def entorno(tmp_path):
    return dict(lector=LectorDemo(), almacen_local=AlmacenLocal(tmp_path / "fotos"),
                dir_trabajo=tmp_path / "trabajo")


def registrar(conn, entorno, foto=FOTO, **extra):
    return servicio.registrar_foto(conn, foto, **{**entorno, **extra})


def final_de(conn, doc_id):
    from comanda.modelos import DocumentoLeido
    return DocumentoLeido.model_validate(repo.cargar(conn, doc_id)["propuesta"])


class NubeFalsa:
    def __init__(self, falla=False):
        self.falla, self.subidos = falla, []

    def guardar(self, ruta_local, carpeta, nombre):
        if self.falla:
            raise ConnectionError("sin red")
        self.subidos.append((carpeta, nombre))
        return "drive-123"


class LectorRoto:
    nombre = "roto"

    def leer(self, *a):
        raise RuntimeError("API caída")


def test_foto_deja_documento_pendiente_con_lineas_y_propuesta(conn, entorno):
    doc_id = registrar(conn, entorno)
    d = repo.cargar(conn, doc_id)
    assert d["estado"] == "pendiente" and d["origen"] == "foto" and d["es_simulado"] is False
    assert d["numero"] and len(d["lineas"]) > 0 and Path(d["foto_ruta"]).exists()
    assert d["propuesta"]["numero"] == d["numero"]
    assert [i["modelo"] for i in d["intentos"]] == ["demo-haiku"] and d["intentos"][0]["resultado"] == "leida"
    assert d["intentos"][0]["es_relectura"] is False and d["intentos"][0]["tipo_detectado"] in ("F", "A")
    assert [p["id"] for p in repo.pendientes(conn)] == [doc_id]


def test_si_la_nube_falla_el_documento_sigue(conn, entorno):
    doc_id = registrar(conn, entorno, almacen_nube=NubeFalsa(falla=True))
    d = repo.cargar(conn, doc_id)
    assert d["foto_drive_id"] is None and d["estado"] == "pendiente" and d["lineas"]


def test_si_la_nube_funciona_se_guarda_su_id(conn, entorno):
    nube = NubeFalsa()
    doc_id = registrar(conn, entorno, almacen_nube=nube)
    assert repo.cargar(conn, doc_id)["foto_drive_id"] == "drive-123"
    assert len(nube.subidos) == 1


def test_si_la_lectura_revienta_entra_en_la_bandeja_vacio(conn, entorno):
    doc_id = registrar(conn, {**entorno, "lector": LectorRoto()})
    d = repo.cargar(conn, doc_id)
    assert d["estado"] == "pendiente" and d["lineas"] == [] and d["propuesta"] == {}
    assert "API caída" in repo.pendientes(conn)[0]["error_lectura"]


def test_relectura_fallida_conserva_lo_leido(conn, entorno):
    doc_id = registrar(conn, entorno)
    antes = repo.cargar(conn, doc_id)
    servicio.releer(conn, doc_id, LectorRoto(), "sonnet", entorno["dir_trabajo"])
    despues = repo.cargar(conn, doc_id)
    assert despues["lineas"] == antes["lineas"] and despues["numero"] == antes["numero"]
    assert [(i["clave"], i["resultado"], i["es_relectura"]) for i in despues["intentos"]] == [
        ("haiku", "leida", False), ("sonnet", "fallo", True)]
    assert "API caída" in despues["intentos"][1]["error"]


def test_relectura_correcta_sustituye_la_propuesta(conn, entorno):
    doc_id = registrar(conn, entorno)
    servicio.releer(conn, doc_id, entorno["lector"], "sonnet", entorno["dir_trabajo"])
    n = conn.execute("select count(*) as n from aprobacion where entidad_id = %s and estado = 'pendiente'",
                     (doc_id,)).fetchone()["n"]
    assert n == 1
    assert [i["es_relectura"] for i in repo.cargar(conn, doc_id)["intentos"]] == [False, True]


def test_proveedor_se_empareja_por_cif(conn, entorno):
    leido = final_de(conn, registrar(conn, entorno))
    prov_id = repo.crear_proveedor(conn, "Nombre distinto en la base", leido.proveedor_cif)
    conn.commit()
    otro = registrar(conn, entorno)
    assert repo.cargar(conn, otro)["proveedor_id"] == prov_id


def test_aprobar_sin_cambios(conn, entorno):
    doc_id = registrar(conn, entorno)
    final = final_de(conn, doc_id)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    assert repo.aprobar(conn, doc_id, final, prov) == []
    conn.commit()
    d = repo.cargar(conn, doc_id)
    assert d["estado"] == "validado" and d["validado_en"] and d["proveedor_id"] == prov
    ap = conn.execute("select * from aprobacion where entidad_id = %s", (doc_id,)).fetchone()
    assert ap["estado"] == "aprobado" and ap["decidido_por"] == "usuario"
    assert repo.pendientes(conn) == []


def test_aprobar_corrigiendo_registra_los_cambios(conn, entorno):
    doc_id = registrar(conn, entorno)
    final = final_de(conn, doc_id)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    final.lineas[0].cantidad += 1
    final.numero = final.numero + "X"
    cambios = repo.aprobar(conn, doc_id, final, prov)
    conn.commit()
    assert set(cambios) == {"numero", "linea 1.cantidad"}
    ap = conn.execute("select * from aprobacion where entidad_id = %s", (doc_id,)).fetchone()
    assert ap["estado"] == "editado" and ap["decision"]["campos_corregidos"] == cambios
    assert ap["propuesta"]["numero"] + "X" == ap["decision"]["documento"]["numero"]
    assert repo.cargar(conn, doc_id)["lineas"][0]["cantidad"] == final.lineas[0].cantidad


def test_numero_duplicado_se_detecta(conn, entorno):
    primero = registrar(conn, entorno)
    final = final_de(conn, primero)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    repo.aprobar(conn, primero, final, prov)
    conn.commit()
    segundo = registrar(conn, entorno)  # la misma foto otra vez
    assert repo.duplicados(conn, prov, final.tipo, final.numero, segundo)
    assert repo.misma_foto(conn, repo.cargar(conn, segundo)["foto_sha256"], segundo) == [
        {"id": primero, "estado": "validado"}]
    with pytest.raises(repo.DocumentoDuplicado):
        repo.aprobar(conn, segundo, final, prov)
    conn.rollback()


def test_rechazar(conn, entorno):
    doc_id = registrar(conn, entorno)
    repo.rechazar(conn, doc_id)
    conn.commit()
    assert repo.pendientes(conn) == []
    ap = conn.execute("select estado from aprobacion where entidad_id = %s", (doc_id,)).fetchone()
    assert ap["estado"] == "rechazado"


def test_no_se_puede_validar_sin_numero(conn, entorno):
    doc_id = registrar(conn, {**entorno, "lector": LectorRoto()})
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("update documento_compra set estado = 'validado' where id = %s", (doc_id,))
    conn.rollback()


def test_origen_email_admitido_y_otro_no(conn):
    conn.execute("insert into documento_compra (origen, correo_id) values ('email', 'msg-1')")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("insert into documento_compra (origen) values ('fax')")
    conn.rollback()


def test_rls_activado_en_todas_las_tablas(conn):
    filas = conn.execute("select tablename from pg_tables where schemaname = 'public' and not rowsecurity").fetchall()
    assert filas == []


# --------------------------------------------------------------------------- Drive en el recorrido

def test_aprobar_y_archivar_en_drive(conn, entorno):
    from test_drive import DriveFalso

    from comanda.almacen.drive import AlmacenGoogleDrive

    drive = DriveFalso()
    nube = AlmacenGoogleDrive(drive)
    doc_id = registrar(conn, entorno, almacen_nube=nube)
    d = repo.cargar(conn, doc_id)
    assert drive.ruta(d["foto_drive_id"]).startswith("Comanda/entrada/")
    final = final_de(conn, doc_id)
    prov = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    repo.aprobar(conn, doc_id, final, prov)
    conn.commit()
    servicio.archivar_en_nube(conn, doc_id, nube)
    ruta = drive.ruta(d["foto_drive_id"])
    assert ruta.startswith(f"Comanda/{final.proveedor_nombre}/{final.fecha[:7]}/")
    assert ruta.endswith(f"{final.tipo}_{final.numero}.jpg")


def test_reintentar_subida_y_foto_local_desde_drive(conn, entorno, tmp_path, monkeypatch):
    from test_drive import DriveFalso

    from comanda.almacen.drive import AlmacenGoogleDrive

    drive = DriveFalso()
    nube = AlmacenGoogleDrive(drive)
    doc_id = registrar(conn, entorno, almacen_nube=NubeFalsa(falla=True))
    assert repo.cargar(conn, doc_id)["foto_drive_id"] is None
    assert servicio.reintentar_subida(conn, doc_id, nube, tmp_path / "cache") is True
    d = repo.cargar(conn, doc_id)
    assert d["foto_drive_id"] and servicio.reintentar_subida(conn, doc_id, nube, tmp_path / "cache") is False

    # en otro equipo no está la copia local: se baja de Drive
    Path(d["foto_ruta"]).unlink()
    bajadas = []

    def descargar(file_id, destino):
        bajadas.append(file_id)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"x")
        return destino
    monkeypatch.setattr(nube, "descargar", descargar)
    ruta = servicio.asegurar_foto_local(d, nube, tmp_path / "cache")
    assert ruta.exists() and bajadas == [d["foto_drive_id"]]
    assert servicio.asegurar_foto_local({**d, "foto_drive_id": None}, nube, tmp_path / "otra") is None


def test_candidatos_duplicado_trae_los_documentos_del_proveedor_con_sus_lineas(conn, entorno):
    from comanda.captura.validacion import avisos_duplicado

    primero = registrar(conn, entorno)
    final = final_de(conn, primero)
    pid = repo.crear_proveedor(conn, final.proveedor_nombre, final.proveedor_cif)
    repo.aprobar(conn, primero, final, pid)
    segundo = registrar(conn, entorno)  # la misma foto: el mismo documento otra vez
    repo.cargar(conn, segundo)
    conn.execute("update documento_compra set proveedor_id = %s where id = %s", (pid, segundo))
    cands = repo.candidatos_duplicado(conn, pid, final.tipo, segundo)
    assert [c["id"] for c in cands] == [primero] and cands[0]["lineas"]
    av = avisos_duplicado(final_de(conn, segundo), cands)
    assert [a.codigo for a in av] == ["V5"] and "las líneas coinciden" in av[0].mensaje
    assert av[0].nivel == "error"  # mismo número exacto ya validado: no se puede guardar dos veces
