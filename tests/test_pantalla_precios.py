"""Datos de la pantalla Precios: serie ficticia, resumen, comparativa y alertas guardadas."""

import os
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from comanda.precios import pantalla


@pytest.fixture(scope="module")
def demo():
    return pantalla.cargar_ficticios()


def test_la_serie_ficticia_esta_marcada_y_no_trae_enlaces_a_fotos(demo):
    assert demo.simulado and demo.compras["foto_url"].isna().all()
    assert set(pantalla.COLUMNAS_COMPRAS) == set(demo.compras.columns)
    assert not demo.alertas.empty and demo.alertas["estado"].eq("pendiente").all()


def test_resumen_cuenta_desde_la_ultima_compra(demo):
    r30 = pantalla.resumen_alertas(demo.alertas, demo.compras, 30)
    todo = pantalla.resumen_alertas(demo.alertas, demo.compras, None)
    assert 0 < r30["alertas"] < todo["alertas"] == len(demo.alertas)
    assert r30["productos"] == demo.compras["producto_id"].nunique()


def test_alertas_se_ordenan_por_gravedad_y_fecha(demo):
    o = pantalla.ordenar_alertas(demo.alertas)
    orden = o["tramo"].map(pantalla.ORDEN_TRAMO).tolist()
    assert orden == sorted(orden)


def test_comparativa_marca_el_mas_barato_y_solo_trae_ventana_reciente(demo):
    c = pantalla.comparativa(demo.compras)
    assert (c["vs_mas_barato"] >= 0).all()
    assert (c.groupby("producto")["vs_mas_barato"].min() == 0).all()
    assert c["tendencia"].map(len).between(1, 8).all()
    cafe = c[c["producto"].str.lower().str.contains("café")]
    assert cafe["proveedor"].nunique() >= 1


def _alerta(**cambios):
    return {"reglas": "R1", "variacion_pct": 13.51, "precio_ref": 18.5, "precio_nuevo": 21.0, "desde_oferta": False,
            "mensaje": "Subida de precio: 18.5000 → 21.0000 €/ud base (+13.5 %).", **cambios}


def test_la_alerta_destaca_el_porcentaje_y_lo_cuenta_en_una_frase():
    assert pantalla.resumen_de_alerta(_alerta(), "kg") == (
        "+13,5 %", "", "De 18,50 a 21,00 € por kg en esta compra.")
    mensaje = "Subida de precio: acumulado 90 días: 0.7424 → 0.9346 (+25.9 %)."
    pct, plazo, frase = pantalla.resumen_de_alerta(
        _alerta(reglas="R2", variacion_pct=-1.5, precio_ref=0.949, precio_nuevo=0.9346, mensaje=mensaje), "l")
    assert (pct, plazo) == ("+25,9 %", "en 90 días")
    assert frase == "En 90 días: de 0,74 a 0,93 € por litro. En esta compra: −1,5 %."


def test_la_alerta_con_precios_muy_parecidos_ensena_la_diferencia():
    frase = pantalla.resumen_de_alerta(_alerta(variacion_pct=0.5, precio_ref=1.001, precio_nuevo=1.004), "ud")[2]
    assert frase == "De 1,0010 a 1,0040 € por unidad en esta compra."


@pytest.mark.parametrize("pct, esperado", [(2.0, "menos"), (4.96, "5"), (9.9, "5"), (13.5, "10"), (15.0, "15"),
                                           (34.0, "20")])
def test_la_etiqueta_va_con_el_porcentaje_que_se_ensena(pct, esperado):
    assert pantalla.tramo(_alerta(variacion_pct=pct, mensaje="Subida de precio.")) == esperado


def test_la_etiqueta_usa_la_subida_de_90_dias_si_es_la_mayor_y_distingue_lo_que_no_es_subida():
    mensaje = "Subida de precio: acumulado 90 días: 1.0000 → 1.2500 (+25.0 %)."
    assert pantalla.tramo(_alerta(reglas="R2", variacion_pct=1.0, mensaje=mensaje)) == "20"
    assert [pantalla.tramo(_alerta(reglas=r)) for r in ("R3", "R4", "R5")] == ["barato", "revisar", "bajada"]


def test_metricas_de_un_producto_con_subida():
    s = pd.DataFrame({"fecha": pd.to_datetime(["2026-01-01", "2026-02-15", "2026-04-01"]), "precio": [1.0, 1.0, 1.2],
                      "proveedor_id": 1, "proveedor": "P", "unidad_base": "kg"})
    m = pantalla.metricas_producto(s)
    assert round(m["v30"]) == 20 and round(m["v90"]) == 20 and m["unidad"] == "kg"


def test_csv_lleva_el_enlace_a_la_foto_y_se_abre_en_una_hoja_de_calculo():
    c = pd.DataFrame([{"producto_id": 1, "producto": "Huevos L", "categoria": "x", "unidad_base": "ud",
                       "proveedor_id": 1, "proveedor": "Prov", "fecha": pd.Timestamp("2026-03-01"), "precio": 0.165,
                       "oferta": False, "documento_id": 1, "numero": "F-1",
                       "foto_url": "https://drive.google.com/file/d/x/view"}])
    texto = pantalla.csv_compras(c).decode("utf-8-sig")
    assert texto.splitlines()[0].startswith("producto;categoria;unidad base;proveedor;fecha;")
    assert "0,165" in texto and "https://drive.google.com/file/d/x/view" in texto


URL = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_aprobar_guarda_alertas_y_la_pantalla_las_lee(tmp_path):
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
    foto = facturas.DIR_DOCS / "imagenes" / "doc01.jpg"
    with psycopg.connect(URL, row_factory=dict_row) as c:
        # Primera compra del producto: precio base 1,00 €/kg (marcada como oferta). Sin alerta.
        d1 = servicio.registrar_foto(c, foto, LectorDemo(), AlmacenLocal(tmp_path / "f"), dir_trabajo=tmp_path / "t")
        f1 = DocumentoLeido.model_validate(repo.cargar(c, d1)["propuesta"])
        f1.lineas[0].precio_unitario, f1.lineas[0].descuento_pct = 1.0, None
        f1.fecha = "2026-03-01"
        pid = repo.crear_proveedor(c, f1.proveedor_nombre, f1.proveedor_cif)
        prod = precios.crear_producto(c, "Producto de prueba", "despensa", "kg")
        repo.aprobar(c, d1, f1, pid, emparejamientos={1: Emparejamiento(prod, "kg", 1.0, oferta=True)})
        assert c.execute("select count(*) as n from alerta_precio").fetchone()["n"] == 0
        # Segunda compra, un 30 % más cara que la oferta: alerta crítica que lo indica
        c.commit()
        d2 = servicio.registrar_foto(c, foto, LectorDemo(), AlmacenLocal(tmp_path / "f"), dir_trabajo=tmp_path / "t")
        f2 = DocumentoLeido.model_validate(repo.cargar(c, d2)["propuesta"])
        f2.numero, f2.fecha = "AL-OTRO", "2026-03-15"
        f2.lineas[0].precio_unitario, f2.lineas[0].descuento_pct = 1.3, None
        repo.aprobar(c, d2, f2, pid, emparejamientos={1: Emparejamiento(prod, "kg", 1.0)})
        c.commit()
        a = c.execute("select * from alerta_precio").fetchall()
        assert len(a) == 1 and a[0]["nivel"] == "critico" and a[0]["desde_oferta"] and a[0]["estado"] == "pendiente"
        assert "oferta" in a[0]["mensaje"]

        datos = pantalla.cargar_reales(c)
        assert not datos.simulado and len(datos.compras) == 2 and len(datos.alertas) == 1
        assert datos.compras["oferta"].tolist() == [True, False]
        assert datos.alertas.iloc[0]["producto"] == "Producto de prueba"

        precios.marcar_alerta(c, a[0]["id"], "descartada", "era una promoción")
        assert pantalla.cargar_reales(c).alertas.iloc[0]["estado"] == "descartada"
        # reaprobar/regenerar no duplica ni borra lo ya tratado
        assert precios.generar_alertas(c, d2) == 0
        assert pantalla.cargar_reales(c).alertas.iloc[0]["estado"] == "descartada"
        assert date(2026, 3, 15) == datos.alertas.iloc[0]["fecha"].date()
