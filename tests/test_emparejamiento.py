"""Emparejamiento de líneas con productos: casos 6 y 7 de Victor y la lógica de la Bandeja."""

import os
from datetime import date
from pathlib import Path

import pytest

from comanda.precios import bandeja as emp
from comanda.precios.emparejar import (
    Alias,
    ProductoRef,
    clave_texto,
    precio_base,
    proponer,
    sugerir_factor,
)

PRODS = [ProductoRef(1, "Huevos L", "ud"), ProductoRef(2, "Leche entera", "l"), ProductoRef(3, "Leche semi", "l")]
ALIAS = [Alias(1, 1, "HUEVO CAT L 30UD CJA", "caja", 30.0, confirmaciones=2)]


def test_clave_ignora_formato_numeros_tildes_y_plurales():
    assert clave_texto("HUEVO CAT. L 30UD CJA") == clave_texto("Huevos categoría L") == "huevo l"
    assert clave_texto("Leche entera 1 L") == "leche entera"


def test_nivel_1_alias_exacto_y_automatico_tras_dos_confirmaciones():
    p = proponer("HUEVO CAT L 30UD CJA", 1, ALIAS, PRODS)
    assert (p.nivel, p.producto_id, p.factor, p.automatico) == ("alias", 1, 30.0, True)
    p = proponer("HUEVO CAT L 30UD CJA", 1, [Alias(1, 1, "HUEVO CAT L 30UD CJA", "caja", 30.0, 1)], PRODS)
    assert not p.automatico


def test_nivel_2_mismo_texto_normalizado_nunca_es_automatico():
    p = proponer("Huevos categoría L", 1, ALIAS, PRODS)
    assert (p.nivel, p.producto_id, p.automatico) == ("texto", 1, False)


def test_alias_de_otro_proveedor_no_vale_como_exacto():
    assert proponer("HUEVO CAT L 30UD CJA", 2, ALIAS, PRODS).nivel == "similitud"


def test_caso_7_leche_entera_y_semi_son_productos_distintos():
    assert proponer("Leche entera 1 l", 1, [], PRODS).producto_id == 2
    assert proponer("LECHE SEMI 1L", 1, [], PRODS).producto_id == 3


def test_caso_6_nombres_muy_distintos_no_se_emparejan_solos():
    p = proponer("Huevo gallina grande docena", 2, ALIAS, PRODS)
    assert p.nivel == "ninguno" and p.producto_id is None


def test_sugerir_factor():
    assert sugerir_factor("docena", "HUEVO", "ud") == 12
    assert sugerir_factor("caja", "REFRESCO CAJA 6X1L", "l") == 6
    assert sugerir_factor("caja", "NARANJA ZUMO CAJA 15KG", "kg") == 15
    assert sugerir_factor("ud", "FRESA BANDEJA 500G", "kg") == 0.5
    assert sugerir_factor("ud", "BOMBÓN", "ud") == 1
    assert sugerir_factor("caja", "CAJA SURTIDA", "ud") is None


def test_precio_base_usa_el_precio_ya_descontado():
    assert precio_base(10.0, 10.0, 30) == 0.3
    assert precio_base(10.0, None, 0) is None


def fila(desc="HUEVO CAT L 30UD CJA", producto=None, factor=None, **kw):
    return {"descripcion": desc, "cantidad": 2, "unidad": "caja", "precio_unitario": 5.0, "descuento_pct": None,
            "iva_pct": 10, "importe": 10.0, "albaran_numero": None, "producto": producto, "factor": factor, **kw}


def test_preparar_filas_prerrellena_producto_y_factor():
    f = emp.preparar_filas([fila()], 1, ALIAS, PRODS)[0]
    assert f["producto"] == "Huevos L" and f["factor"] == 30.0


def test_emparejamientos_acepta_la_propuesta_y_avisa_de_lineas_sin_producto():
    filas = [fila(producto="Huevos L", factor=30.0), fila("TRANSPORTE", None, None)]
    out, avisos = emp.emparejamientos(filas, 1, ALIAS, PRODS)
    assert list(out) == [1] and out[1].sin_cambios
    assert [a.nivel for a in avisos] == ["info"] and "1 línea" in avisos[0].mensaje


def test_cambiar_el_factor_ya_no_es_aceptar_la_propuesta():
    out, _ = emp.emparejamientos([fila(producto="Huevos L", factor=12.0)], 1, ALIAS, PRODS)
    assert not out[1].sin_cambios


def test_falta_el_factor_es_un_error_que_bloquea():
    out, avisos = emp.emparejamientos([fila(producto="Huevos L", factor=None)], 2, [], PRODS)
    assert out == {} and avisos[0].nivel == "error"


def test_producto_nuevo_usa_el_id_creado():
    filas = [fila("BOMBON", emp.NUEVO_PRODUCTO, 1.0)]
    sin, _ = emp.emparejamientos(filas, 1, [], PRODS)
    con, _ = emp.emparejamientos(filas, 1, [], PRODS, {1: 9})
    assert sin == {} and con[1].producto_id == 9


# --- con Postgres real -----------------------------------------------------------------------

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_aprobar_con_emparejamiento_guarda_alias_confirmaciones_y_enlace_a_la_foto(tmp_path):
    import psycopg
    from psycopg.rows import dict_row

    from comanda.almacen.fotos import AlmacenLocal
    from comanda.captura import repositorio as repo
    from comanda.captura import servicio
    from comanda.captura.lectores import LectorDemo
    from comanda.modelos import DocumentoLeido
    from comanda.precios import repositorio as precios
    from comanda.precios.emparejar import Emparejamiento
    from comanda.sinteticos import facturas

    esquema = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema.read_text(encoding="utf-8"))

    class Nube:
        def guardar(self, ruta, carpeta, nombre):
            return "drive-abc"

    foto = facturas.DIR_DOCS / "imagenes" / "doc01.jpg"
    with psycopg.connect(URL, row_factory=dict_row) as c:
        doc = servicio.registrar_foto(c, foto, LectorDemo(), AlmacenLocal(tmp_path / "f"), Nube(),
                                      dir_trabajo=tmp_path / "t")
        final = DocumentoLeido.model_validate(repo.cargar(c, doc)["propuesta"])
        pid = repo.crear_proveedor(c, final.proveedor_nombre, final.proveedor_cif)
        prod = precios.crear_producto(c, "Producto de prueba", "despensa", "kg")
        assert precios.crear_producto(c, "producto de PRUEBA", "otra", "kg") == prod  # sin duplicar por mayúsculas
        e = Emparejamiento(prod, "kg", 1.0, "ninguno", None, None)
        repo.aprobar(c, doc, final, pid, emparejamientos={1: e})
        c.commit()

        linea = c.execute("select producto_id, emparejado_por, descripcion_original from linea "
                          "where documento_id = %s and orden = 1", (doc,)).fetchone()
        assert linea["producto_id"] == prod and linea["emparejado_por"] == "persona"
        a = precios.alias(c)
        assert len(a) == 1 and a[0].confirmaciones == 1 and a[0].factor_a_base == 1.0

        # el precio entra en la vista con el enlace a la foto original
        fila_precio = c.execute("select * from precio_compra where documento_id = %s", (doc,)).fetchone()
        assert fila_precio["foto_url"] == "https://drive.google.com/file/d/drive-abc/view"
        assert fila_precio["producto_id"] == prod

        # una segunda aprobación idéntica suma una confirmación
        e2 = Emparejamiento(prod, "kg", 1.0, "alias", prod, 1.0)
        assert e2.sin_cambios
        precios.guardar_emparejamientos(c, doc, pid, {1: e2})
        assert precios.alias(c)[0].confirmaciones == 2
        # y la serie de precios sirve de historial para las alertas
        h = precios.historial(c, prod, pid)
        assert len(h) == 1 and h[0].fecha == date.fromisoformat(final.fecha)
        previas = precios.alertas_previas(c, 999, pid, date(2099, 1, 1), {1: (prod, h[0].precio * 1.2)})
        assert previas[1][0].nivel == "critico"
