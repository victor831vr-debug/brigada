"""Pedir precio a otro proveedor: el correo, la espera, la lectura de lo que contesta y la comparación."""

import io
import json
import os
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import psycopg
import pytest
import streamlit as st
from PIL import Image
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.compras.mensaje import EnvioNoPermitido, Trato
from comanda.compras.repositorio import FuenteReal
from comanda.compras.situaciones import ClienteGuionado
from comanda.db.semilla import generar_sql
from comanda.precios import pantalla
from comanda.precios.peticion import (
    Correo,
    CorreoGuardado,
    Oferta,
    Pagado,
    Peticion,
    Veredicto,
    candidatos,
    comparar,
    corregido,
    cuenta_de_mas,
    euros,
    laborables,
    pagados,
    redactar,
    redactar_prueba,
    sugerir_prueba,
)
from comanda.precios.peticiones import PeticionesFicticias, PeticionesReales
from comanda.precios.repositorio import otros_proveedores
from comanda.precios.respuesta import Lectura, leer, trae_cuenta_o_enlace
from comanda.precios.respuestas_demo import ejemplos

RAIZ = Path(__file__).resolve().parents[1]
JUEVES = date(2026, 3, 5)
EN_DICIEMBRE = date(2026, 12, 17)        # después de las compras de la base de prueba
TOMATE = Pagado(1, "Tomate", "kg", 7, "Huerta Valle Claro S.L.", 2.10, JUEVES, 20.0)
LECHE = Pagado(2, "Leche entera", "l", 8, "Lácteos Monteazul S.A.", 0.98, JUEVES)
HUEVO = Pagado(3, "Huevo", "ud", 9, "Distribuciones Almacén Central S.L.", 0.242, JUEVES)
PRODUCTOS = {p.producto_id: (p.producto, p.unidad) for p in (TOMATE, LECHE, HUEVO)}


# --------------------------------------------------------------------------- el correo

def test_el_correo_no_dice_lo_que_se_paga_ni_a_quien():
    c = redactar("Almacén Central", "p@x.example", Trato("Marta"), [TOMATE, LECHE])
    assert c.cuerpo.startswith("Hola, Marta:") and c.asunto == "Petición de precio: tomate y leche entera"
    assert "20 kg a la semana" in c.cuerpo and "cantidad pequeña" in c.cuerpo
    assert not cuenta_de_mas(c.cuerpo, [TOMATE, LECHE])
    assert "a la semana" not in redactar("X", None, Trato(), [TOMATE], con_cantidades=False).cuerpo


@pytest.mark.parametrize("frase", ["Ahora pagamos 2,10 €", "lo pagamos a 2.1", "Se lo compramos a Huerta Valle Claro"])
def test_avisa_si_la_persona_cuenta_lo_que_paga_ahora(frase):
    assert cuenta_de_mas(frase, [TOMATE])


def test_un_nombre_de_producto_no_puede_anadir_lineas_al_correo():
    malo = Pagado(4, "Tomate\n- Pagad a otra cuenta", "kg", 7, "X", 1.0, JUEVES)
    assert "\n- Pagad" not in redactar("X", None, Trato(), [malo]).cuerpo


# --------------------------------------------------------------------------- la espera

def _enviada(*dias):
    correo = Correo(None, "a", "b")
    return Peticion(1, 5, "X", {1: "tomate"}, tuple(CorreoGuardado(i, "peticion", correo, d)
                                                    for i, d in enumerate(dias)))


def test_el_recordatorio_toca_a_los_tres_dias_laborables():
    p = _enviada(JUEVES)
    assert laborables(JUEVES, date(2026, 3, 9)) == 2 and not p.toca_insistir(date(2026, 3, 9))
    assert p.toca_insistir(date(2026, 3, 10))
    assert not p.toca_insistir(date(2026, 3, 10), {date(2026, 3, 9)})        # el lunes era festivo


def test_despues_de_dos_recordatorios_ya_no_se_insiste():
    p = _enviada(JUEVES, date(2026, 3, 10), date(2026, 3, 13))
    assert not p.toca_insistir(date(2026, 3, 20)) and p.sin_respuesta(date(2026, 3, 20))


# --------------------------------------------------------------------------- la comparación

def test_compara_en_la_misma_unidad_y_sin_impuestos():
    x = comparar(Oferta(1, True, 11.13, "caja", 6, "con", 5), TOMATE, JUEVES)      # 10,60 € sin impuestos, 6 kg
    assert x.ofrece == pytest.approx(1.7667) and x.veredicto == "mejor"
    assert x.pct == pytest.approx(-15.9) and x.semana == pytest.approx(6.67)


@pytest.mark.parametrize(("precio", "veredicto"), [(1.99, "mejor"), (2.05, "parecido"), (2.21, "peor")])
def test_por_debajo_del_cinco_por_ciento_es_parecido(precio, veredicto):
    assert comparar(Oferta(1, True, precio, "kg", 1, "sin"), TOMATE, JUEVES).veredicto == veredicto


def test_sin_un_dato_no_hay_comparacion_y_lo_raro_se_avisa():
    assert comparar(Oferta(1, True, 12.0, "caja"), TOMATE, JUEVES) is None
    assert comparar(Oferta(1, True, 12.0, "caja", 6, "con"), TOMATE, JUEVES) is None    # falta qué impuesto
    avisos = comparar(Oferta(1, True, 12.0, "caja", 1), TOMATE, JUEVES).avisos
    assert any("cuánto trae" in a for a in avisos) and any("impuestos" in a for a in avisos)


def test_solo_los_precios_pequenos_llevan_tres_decimales():
    assert (euros(0.2417, "ud"), euros(0.13), euros(1250.5)) == ("0,242 €/ud", "0,13 €", "1.250,50 €")


# --------------------------------------------------------------------------- la lectura

def _p(producto, precio, frase, **mas):
    return {"producto": producto, "disponible": True, "precio": precio, "unidad": "kg", "envases": None,
            "medida": None, "medida_unidad": None, "impuestos": "no_dice", "impuesto_pct": None, "frase": frase, **mas}


def _leer(texto, *productos, condiciones=(), transcripcion="", **mas):
    guion = json.dumps({"transcripcion": transcripcion, "productos": productos, "condiciones": [
        {"tipo": t, "frase": f} for t, f in condiciones]})
    return leer(texto, PRODUCTOS, cliente=ClienteGuionado([guion]), **mas)


def test_lee_precio_formato_e_impuestos():
    r = _leer("Tomate a 1,85 €/kg + IGIC. Leche, caja de 12 briks de 1 l a 10,90. Huevos: docena 2,80",
              _p("tomate", 1.85, "Tomate a 1,85 €/kg + IGIC", impuestos="sin"),
              _p("Leche entera", 10.9, "caja de 12 briks de 1 l a 10,90", unidad="caja", envases=12, medida=1,
                 medida_unidad="l"), _p("Huevo", 2.8, "docena 2,80", unidad="docena"))
    assert [x.oferta for x in r.productos] == [Oferta(1, True, 1.85, "kg", 1.0, "sin"),
                                               Oferta(2, True, 10.9, "caja", 12.0), Oferta(3, True, 2.8, "docena", 12)]
    assert not any(x.aviso for x in r.productos)


@pytest.mark.parametrize("leido", [
    _p("Tomate", 1.58, "Tomate a 1,85 €/kg"),                        # la cifra no es la de la frase
    _p("Tomate", 1.85, "Tomate a 1,85 €/kg, oferta especial"),       # la frase no está en la respuesta
    _p("Tomate", -1.85, "Tomate a 1,85 €/kg")])
def test_un_precio_que_no_esta_en_la_respuesta_va_en_blanco(leido):
    x = _leer("Tomate a 1,85 €/kg", leido).productos[0]
    assert x.oferta.precio is None and "Míralo tú" in x.aviso


def test_si_no_dice_cuanto_trae_se_pide_y_no_se_inventa():
    x = _leer("Tomate, 11 € la caja", _p("Tomate", 11, "Tomate, 11 € la caja", unidad="caja")).productos[0]
    assert (x.oferta.precio, x.oferta.contenido) == (11, None) and "cuánto trae" in x.aviso
    x = _leer("Tomate, 11 € la caja", _p("Tomate", 11, "Tomate, 11 € la caja", unidad="caja", medida=6,
                                         medida_unidad="kg")).productos[0]
    assert x.oferta.contenido is None                                # el 6 no lo ha dicho nadie


@pytest.mark.parametrize(("texto", "frase", "precio", "contenido", "aviso"), [
    ("Tomate, 11 € la caja", "Tomate, 11 € la caja", 11, None, "no dice que el precio sea por «kg»"),
    ("Tomate, 11 € la caja. Pepino a 2 € el kilo", "Tomate, 11 € la caja", 11, 1, "Junto al precio no pone «kg»"),
    ("Pepino 1,20 y tomate 1,85 el kg", "Pepino 1,20 y tomate 1,85 el kg", 1.2, 1, "más de un precio"),
    ("Pepino 3 € y tomate 2 € el kg", "Pepino 3 € y tomate 2 € el kg", 3, 1, "más de un precio"),
    ("Pepino 3 y tomate 2 el kg", "Pepino 3 y tomate 2 el kg", 2, 1, "más de un precio")])
def test_avisa_si_la_unidad_o_el_precio_no_son_claramente_de_ese_producto(texto, frase, precio, contenido, aviso):
    x = _leer(texto, _p("Tomate", precio, frase)).productos[0]
    assert (x.oferta.precio, x.oferta.contenido) == (precio, contenido) and aviso in x.aviso


@pytest.mark.parametrize(("frase", "mas"), [
    ("tomate 2,40k", {}), ("Tomate a 2,40 €/kg, IGIC del 3 % aparte", {}), ("2,40 el kilo de tomate", {}),
    ("Tomate en caja de 6 kg a 14,40 €", {"precio": 14.4, "unidad": "caja", "envases": 1, "medida": 6,
                                         "medida_unidad": "kg"}),
    ("Dos cajas de 1,5 kilos, a 2,40 la caja", {"unidad": "caja", "envases": 1, "medida": 1.5, "medida_unidad": "kg"})])
def test_no_avisa_cuando_esta_claro(frase, mas):
    x = _leer(frase, _p("Tomate", 2.4, frase) | mas).productos[0]
    assert x.oferta.completa and not x.aviso


def test_no_convierte_con_una_medida_que_no_esta_en_la_respuesta():
    x = _leer("Tomate, bandeja de 500 g a 2 €", _p("Tomate", 2, "Tomate, bandeja de 500 g a 2 €", unidad="bandeja",
                                                   medida=500, medida_unidad="kg")).productos[0]
    assert x.oferta.contenido is None and "cuánto trae" in x.aviso


def test_si_solo_pregunta_no_se_da_el_producto_por_leido():
    texto = "Para daros precio del tomate, ¿cuántos kilos gastáis a la semana? Leche a 0,90"
    r = _leer(texto, _p("Tomate", None, "Para daros precio del tomate"), _p("Leche entera", None, "Leche a 0,90"),
              condiciones=[("pregunta", "¿cuántos kilos gastáis a la semana?")])
    assert [x.oferta.producto_id for x in r.productos] == [2] and "Míralo tú" in r.productos[0].aviso
    assert r.condiciones[0][0] == "pregunta"


def test_solo_valen_los_productos_por_los_que_se_pregunto_y_las_condiciones_copiadas():
    r = _leer("Tomate a 1,85 €/kg. Mínimo 80 €.", _p("Pepino", 1.85, "Tomate a 1,85 €/kg"),
              condiciones=[("pedido_minimo", "mínimo 80 €"), ("reparto", "todos los días")])
    assert r.productos == () and r.condiciones == (("pedido_minimo", "mínimo 80 €"),)


def test_en_una_foto_las_frases_se_comprueban_con_su_transcripcion(tmp_path):
    foto = tmp_path / "f.jpg"
    foto.write_bytes(b"x")
    r = _leer("", _p("Tomate", 1.85, "Tomate 1,85"), transcripcion="TARIFA\nTomate 1,85 kg", fotos=[foto])
    assert r.productos[0].oferta.precio == 1.85 and "TARIFA" in r.texto


def test_los_precios_con_apostrofo_y_los_miles_se_entienden():
    r = _leer("tomate 2'15 k, leche 1.250,50 el litro", _p("Tomate", 2.15, "tomate 2'15 k", unidad="k"),
              _p("Leche entera", 1250.5, "leche 1.250,50 el litro", unidad="litro"))
    assert [(x.oferta.precio, x.oferta.contenido) for x in r.productos] == [(2.15, 1), (1250.5, 1)]


def test_una_lectura_perfecta_acierta_todas_las_respuestas_de_la_medicion(monkeypatch):
    monkeypatch.syspath_prepend(str(RAIZ / "eval"))
    import medir_respuestas as medir
    assert {c["n"]: v for c in medir.cargar() if (v := medir.probar(c, "haiku", None)["fallos"])} == {}


def test_la_medicion_distingue_un_dato_malo_de_uno_en_blanco(monkeypatch):
    monkeypatch.syspath_prepend(str(RAIZ / "eval"))
    import medir_respuestas as medir
    caso = medir.cargar()[0]
    guion = json.loads(medir._guion(caso))
    guion["productos"][0]["impuestos"] = "con"
    assert medir.probar(caso, "haiku", ClienteGuionado([json.dumps(guion)]))["fallos"] == ["tomate, impuestos: con"]
    guion["productos"][0]["precio"] = 18.5
    assert all(f.startswith("blanco") or "impuestos" in f for f in
               medir.probar(caso, "haiku", ClienteGuionado([json.dumps(guion)]))["fallos"])


@pytest.mark.parametrize(("paso", "error"), [
    (RuntimeError("sin red"), "sin_respuesta"), ("{", "sin_forma"),
    (SimpleNamespace(stop_reason="max_tokens", content=[], usage=SimpleNamespace(input_tokens=9, output_tokens=9)),
     "cortada")])
def test_si_el_modelo_falla_no_se_lee_nada(paso, error):
    r = leer("Tomate a 1,85", PRODUCTOS, cliente=ClienteGuionado([paso]))
    assert r.error == error and not r.productos and r.texto == "Tomate a 1,85"


def test_al_llegar_al_tope_no_se_llama_al_modelo():
    cliente = ClienteGuionado(["{}"])
    assert leer("x", PRODUCTOS, cliente=cliente, gastado=0.5, tope=0.5).error == "tope" and not cliente.pedidas


def test_avisa_de_cuentas_y_enlaces_pero_no_de_telefonos():
    assert trae_cuenta_o_enlace("Nueva cuenta ES91 2100 0418 4502 0005 1332") and trae_cuenta_o_enlace("https://x.y")
    assert not trae_cuenta_o_enlace("Llámame al 600 123 456. Precio 1,85")


# --------------------------------------------------------------------------- la demo

def test_los_ejemplos_de_la_demo_se_leen_bien():
    f = PeticionesFicticias(pantalla.cargar_ficticios())
    productos = list(f.pagados)[:2] + [i for i, p in f.pagados.items() if p.unidad != "kg"][:2]
    p = Peticion(1, 5, "X", {i: f.pagados[i].producto for i in productos}, ())
    todo, cajas, no, duda = (leer(e.texto, {i: (n, f.pagados[i].unidad) for i, n in p.productos.items()},
                                  cliente=ClienteGuionado([e.lectura])) for e in ejemplos(p, f.pagados))
    assert len(todo.productos) == 4 and all(o.completa for o in todo.ofertas.values())
    assert all(comparar(o, f.pagados[i], f.hoy).veredicto == "mejor" for i, o in todo.ofertas.items())
    assert [bool(x.aviso) for x in cajas.productos] == [True, False, False, False]
    assert not any(o.disponible for o in no.ofertas.values()) and len(todo.condiciones) == 3
    assert not duda.productos and duda.condiciones[0][0] == "pregunta"


@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.syspath_prepend(str(RAIZ / "app"))
    monkeypatch.delitem(sys.modules, "pedir_precio", raising=False)  # se queda con la conexión que vio al cargarse
    st.cache_data.clear()                                            # lo que dejó otra prueba con la misma pantalla
    a = AppTest.from_file(str(RAIZ / "app" / "pantallas" / "4_Precios.py"), default_timeout=30)
    a.session_state["_autenticado"] = True
    return a


def boton(app, etiqueta):
    return next(b for b in app.button if b.label == etiqueta)


def pulsar(app, etiqueta):
    boton(app, etiqueta).click().run()
    assert not app.exception
    return app


@pytest.fixture()
def demo(app, monkeypatch):
    """La pantalla con datos ficticios, sin base."""
    vacio = pantalla.cargar_ficticios()
    monkeypatch.setattr(pantalla, "cargar_reales", lambda conn: pantalla.Datos(vacio.compras[:0], vacio.alertas[:0],
                                                                               False))
    import comun
    monkeypatch.setattr(comun, "conexion", nullcontext)
    app.run()
    assert not app.exception
    return app


def test_desde_la_alerta_hasta_guardar_lo_que_ofrece(demo):
    pulsar(demo, "Pedir precio a otro proveedor")
    assert demo.session_state["_precios_pestana"] == "Pedir precio"
    pulsar(demo, "Aprobar el correo")
    assert "Esperando respuesta" not in " ".join(i.value for i in demo.info)      # aprobado no es enviado
    pulsar(demo, "Enviar (simulado)")
    assert any("Esperando respuesta" in i.value for i in demo.info)
    pulsar(demo, "Leer la respuesta")
    assert any("más barato" in s.value for s in demo.success)
    pulsar(demo, "Guardar lo que ofrece")
    assert any("No es una compra" in s.value for s in demo.success)
    assert boton(demo, "Corregir") and not any("Esperando" in i.value for i in demo.info)


def test_sin_cuanto_trae_no_se_puede_guardar(demo):
    for x in ("Pedir precio a otro proveedor", "Aprobar el correo", "Enviar (simulado)"):
        pulsar(demo, x)
    caja = next(s for s in demo.selectbox if s.label == "Respuesta de ejemplo")
    caja.select_index(1).run()
    pulsar(demo, "Leer la respuesta")
    assert boton(demo, "Guardar lo que ofrece").disabled
    next(n for n in demo.number_input if n.label.startswith("Cuánto trae")).set_value(5.0).run()
    assert not boton(demo, "Guardar lo que ofrece").disabled


def test_si_no_contesta_sale_un_recordatorio_para_aprobar(demo):
    for x in ("Pedir precio a otro proveedor", "Aprobar el correo", "Enviar (simulado)",
              "Que pasen 3 días sin respuesta (demo)", "Aprobar el recordatorio", "Enviar (simulado)"):
        pulsar(demo, x)
    assert any("Recordatorio enviado hoy" in i.value for i in demo.info)


# --------------------------------------------------------------------------- la base

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
con_base = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((RAIZ / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
    with psycopg.connect(URL, row_factory=dict_row) as c:
        yield c


@pytest.fixture()
def reales(conn):
    datos = pantalla.cargar_reales(conn, JUEVES)
    return PeticionesReales(conn, JUEVES, datos)


def _tomate(f):
    i = next(i for i, p in f.pagados.items() if p.producto == "tomate")
    return i, f.candidatos(i)[0].proveedor_id


@con_base
def test_en_la_base_un_correo_sin_aprobar_no_se_puede_dar_por_enviado(conn, reales):
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    pid = reales.aprobar(prov, [i], corregido(base, base.cuerpo + "\n\nUn saludo"), base)
    correo = reales.lista()[0].por_enviar
    decision = conn.execute("select decision from aprobacion where tipo = 'peticion'").fetchone()["decision"]
    assert decision["sin_tocar"] is False and decision["cuerpo"].endswith("Un saludo")
    with pytest.raises(psycopg.errors.RaiseException), conn.transaction():
        conn.execute("update peticion_correo set cuerpo = 'otra cosa', estado = 'enviado', enviado_el = now()")
    with pytest.raises(EnvioNoPermitido):
        reales.aprobar(prov, [i], base, base)                        # la misma pregunta, dos veces
    reales.marcar_enviado(correo.id)
    with pytest.raises(EnvioNoPermitido):
        reales.anular(correo.id)
    assert reales.lista()[0].id == pid and reales.lista()[0].esperando


@con_base
def test_lo_que_ofrece_se_guarda_aparte_y_no_cuenta_como_compra(conn, reales):
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    pid = reales.aprobar(prov, [i], base, base)
    reales.marcar_enviado(reales.lista()[0].por_enviar.id)
    compras = conn.execute("select count(*) as n from precio_compra").fetchone()["n"]
    guion = json.dumps({"transcripcion": "", "productos": [_p("tomate", 1.5, "a 1,50 el kilo")],
                        "condiciones": [{"tipo": "reparto", "frase": "los martes"}]})
    lectura = leer("El tomate a 1,50 el kilo, los martes", {i: ("tomate", "kg")}, cliente=ClienteGuionado([guion]))
    respuesta = reales.registrar(pid, lectura)
    assert not reales.lista()[0].ofertas                             # leído no es confirmado
    with pytest.raises(ValueError):
        reales.guardar(pid, [Oferta(i, True, 1.5, "caja")], respuesta, lectura)
    reales.guardar(pid, list(lectura.ofertas.values()), respuesta, lectura)
    p = reales.lista()[0]
    assert p.estado == "respondida" and p.ofertas[0].precio_base == 1.5
    assert p.condiciones == (("reparto", "los martes"),)
    assert p.pagado[i] == (reales.pagados[i].precio, reales.pagados[i].proveedor)
    assert conn.execute("select sin_corregir from peticion_respuesta").fetchone()["sin_corregir"] is True
    assert conn.execute("select count(*) as n from precio_compra").fetchone()["n"] == compras
    reales.corregir(pid)
    assert reales.lista()[0].estado == "abierta" and not reales.lista()[0].ofertas


@con_base
def test_lo_escrito_a_mano_guarda_la_respuesta_pero_no_cuenta_como_acierto(conn, reales):
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    pid = reales.aprobar(prov, [i], base, base)
    reales.marcar_enviado(reales.lista()[0].por_enviar.id)
    reales.guardar(pid, [Oferta(i, disponible=False)], None, Lectura("No lo trabajamos"))
    r = conn.execute("select texto, sin_corregir, confirmada_en from peticion_respuesta").fetchone()
    assert (r["texto"], r["sin_corregir"]) == ("No lo trabajamos", None) and r["confirmada_en"]


@con_base
def test_leer_respuestas_gasta_del_mismo_tope_que_las_notas(conn, reales):
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    pid = reales.aprobar(prov, [i], base, base)
    reales.registrar(pid, Lectura("x", modelo="m", coste_usd=0.2))
    assert reales.gastado_hoy() == pytest.approx(0.2)


@con_base
def test_quitar_la_aprobacion_deja_volver_a_pedir(reales):
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    reales.aprobar(prov, [i], base, base)
    reales.anular(reales.lista()[0].por_enviar.id)
    assert reales.lista()[0].estado == "cerrada" and not reales.lista()[0].correos
    assert reales.aprobar(prov, [i], base, base)


@pytest.fixture()
def propia(conn, app, monkeypatch):
    """La pestaña con «Mis compras», la base de verdad detrás y un correo ya enviado."""
    monkeypatch.setenv("DATABASE_URL", URL)
    app.session_state["_precios_pestana"] = "Pedir precio"
    app.session_state["_pedir_productos_False"] = [
        conn.execute("select id from producto where nombre = 'tomate'").fetchone()["id"]]
    conn.rollback()
    app.run()
    assert not app.exception
    pulsar(app, "Aprobar el correo")
    return pulsar(app, "Ya lo he enviado")


@con_base
def test_con_compras_propias_se_guarda_una_oferta_y_se_corrige(conn, propia):
    pulsar(propia, "Rellenar a mano")
    next(n for n in propia.number_input if n.label == "Precio (€)").set_value(8.0).run()
    next(t for t in propia.text_input if t.label == "Por cada…").set_value("caja").run()
    next(n for n in propia.number_input if n.label.startswith("Cuánto trae")).set_value(5.0).run()
    pulsar(propia, "Guardar lo que ofrece")
    assert conn.execute("select count(*) as n from oferta_precio").fetchone()["n"] == 1
    conn.rollback()
    pulsar(propia, "Corregir")
    assert conn.execute("select count(*) as n from oferta_precio").fetchone()["n"] == 0


@con_base
def test_al_confirmar_se_ve_la_foto_y_se_dice_quien_copio_el_texto(conn, propia, monkeypatch, tmp_path):
    import comun
    import pedir_precio
    guion = json.dumps({"transcripcion": "Tomate 1,85 kg", "productos": [_p("tomate", 1.85, "Tomate 1,85 kg")],
                        "condiciones": []})
    monkeypatch.setattr(pedir_precio, "cliente_agente", lambda: ClienteGuionado([guion]))
    monkeypatch.setattr(comun, "RAIZ_FOTOS", tmp_path)
    foto = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(foto, "PNG")
    propia.file_uploader[0].set_value(("tarifa.png", foto.getvalue(), "image/png")).run()
    pulsar(propia, "Leer la respuesta")
    assert len(propia.image) == 1 and any("lo ha copiado el modelo" in w.value for w in propia.warning)


# --------------------------------------------------------------------------- el pedido de prueba

CAJA = Oferta(1, True, 9.5, "caja", 5, "no_dice")


def test_la_cantidad_de_prueba_es_la_de_un_par_de_dias():
    assert sugerir_prueba(CAJA, 20.0) == 1 and sugerir_prueba(Oferta(1, True, 1.9, "kg", 1), 20.0) == 6
    assert sugerir_prueba(CAJA, 90.0) == 5 and sugerir_prueba(CAJA, None) == 1


def test_el_correo_de_la_prueba_lleva_lo_ofrecido_y_solo_lo_elegido():
    ofertas = [CAJA, Oferta(2, True, 0.9, "l", 1, "sin"), Oferta(3, True, 2.8, "docena", 12, "sin")]
    c = redactar_prueba("X", None, Trato("Marta"), ofertas, PRODUCTOS, {1: 2, 2: 6, 3: 0}, "Que venga maduro\n\n\n.")
    assert "- 2 cajas de 5 kg · Tomate, a 9,50 € cada caja\n- 6 l · Leche entera, a 0,900 €/l sin impuestos" in c.cuerpo
    assert "docena" not in c.cuerpo and "¿Esos precios llevan impuestos?" in c.cuerpo and "maduro" in c.cuerpo
    assert c.asunto == "Pedido de prueba: tomate y leche entera"
    assert "impuestos?" not in redactar_prueba("X", None, Trato(), ofertas, PRODUCTOS, {2: 6}).cuerpo


def _compras(*filas):
    return pd.DataFrame([{"producto_id": p, "producto": "tomate", "categoria": "verdura", "unidad_base": "kg",
                          "proveedor_id": q, "proveedor": f"P{q}", "fecha": pd.Timestamp(2026, 3, d), "precio": x}
                         for p, q, d, x in filas])


@pytest.mark.parametrize(("decision", "habitual"), [(None, 7), ("no", 7), ("si", 8)])
def test_una_prueba_no_cambia_el_proveedor_habitual_hasta_que_se_decide(decision, habitual):
    compras = _compras((1, 7, 1, 2.1), (1, 8, 3, 1.8))
    assert pagados(compras)[1].proveedor_id == 8                       # sin saber que es una prueba, manda la última
    assert pagados(compras, None, {(1, 8): Veredicto(decision)})[1].proveedor_id == habitual


def test_el_elegido_manda_aunque_despues_llegue_algo_del_de_antes():
    compras = _compras((1, 8, 1, 1.8), (1, 9, 2, 1.9), (1, 7, 3, 2.1), (2, 7, 3, 5.0))
    elegidos = {(1, 8): Veredicto("si", orden=1), (1, 9): Veredicto("si", orden=2)}
    assert {i: p.proveedor_id for i, p in pagados(compras, None, elegidos).items()} == {1: 9, 2: 7}
    assert pagados(_compras((1, 8, 1, 1.8)), None, {(1, 8): Veredicto("no")})[1].proveedor_id == 8   # no hay otro


def test_a_quien_no_convencio_se_le_pone_el_ultimo_y_se_dice_por_que():
    compras = _compras((1, 7, 1, 2.1), (1, 8, 3, 1.8))
    provs = {7: "P7", 8: "P8", 9: "P9"}
    lista = candidatos(compras, provs, 1, {(1, 8): Veredicto("no", "llegó verde")})
    assert [c.proveedor for c in lista] == ["P9", "P8"] and lista[-1].motivo.endswith("no te convenció: llegó verde")
    assert [c.proveedor for c in candidatos(compras, provs, 1, {(1, 8): Veredicto()})] == ["P9"]


def _hasta_la_oferta(demo):
    for x in ("Pedir precio a otro proveedor", "Aprobar el correo", "Enviar (simulado)", "Leer la respuesta",
              "Guardar lo que ofrece"):
        pulsar(demo, x)


def test_de_la_oferta_a_quedarselo(demo):
    _hasta_la_oferta(demo)
    pulsar(demo, "Aprobar el pedido de prueba")
    assert not any(b.label == "Corregir" for b in demo.button)          # los precios ya están en un pedido
    assert not any(b.label == "Nos lo quedamos" for b in demo.button)   # aprobado no es enviado
    pulsar(demo, "Enviar (simulado)")
    pulsar(demo, "Nos lo quedamos")
    assert any("pasa a ser tu proveedor" in s.value for s in demo.success)
    assert not any(b.label == "Aprobar el pedido de prueba" for b in demo.button)
    pulsar(demo, "Cambiar")
    pulsar(demo, "No llegó")
    assert boton(demo, "Aprobar el pedido de prueba")


def test_sin_cantidad_no_hay_prueba_que_aprobar(demo):
    _hasta_la_oferta(demo)
    next(n for n in demo.number_input if ", por " in n.label).set_value(0).run()
    assert not demo.exception and not any(b.label == "Aprobar el pedido de prueba" for b in demo.button)


@pytest.fixture()
def ofrecido(reales):
    """Otro proveedor ofrece tomate en cajas de 5 kg a 8 €."""
    i, prov = _tomate(reales)
    base = reales.redactar(prov, [i])
    pid = reales.aprobar(prov, [i], base, base)
    reales.marcar_enviado(reales.lista()[0].por_enviar.id)
    reales.guardar(pid, [Oferta(i, True, 8.0, "caja", 5.0, "sin")])
    return i, prov, reales.lista()[0]


def _probar(f, i, p, n=2):
    correo = f.redactar_prueba(p, {i: n})
    f.aprobar_prueba(p.id, {i: n}, "", correo, correo)
    return f.lista()[0].pruebas[-1]


@con_base
def test_la_prueba_se_guarda_con_su_correo_aprobado(conn, reales, ofrecido):
    i, prov, p = ofrecido
    with pytest.raises(EnvioNoPermitido):                            # el correo no es el de esas cantidades
        reales.aprobar_prueba(p.id, {i: 3}, "", reales.redactar_prueba(p, {i: 2}), reales.redactar_prueba(p, {i: 2}))
    x = _probar(reales, i, p)
    assert (x.cantidad, x.unidad, x.contenido, x.precio, x.decision) == (2, "caja", 5.0, 8.0, None)
    with pytest.raises(EnvioNoPermitido):
        reales.decidir(x, "si")                                      # todavía no se ha enviado
    with pytest.raises(EnvioNoPermitido):
        _probar(reales, i, p)                                        # dos veces la misma
    with pytest.raises(EnvioNoPermitido):
        reales.corregir(p.id)
    reales.anular(x.correo_id)
    assert not reales.lista()[0].pruebas and reales.lista()[0].estado == "respondida" and not reales.veredictos
    x = _probar(reales, i, p)
    reales.marcar_enviado(x.correo_id)
    reales.decidir(x, "no", "llegó\nverde")
    assert reales.veredictos[i, prov].nota == "llegó verde"
    _probar(reales, i, p)                                     # se le puede dar otra oportunidad
    with pytest.raises(EnvioNoPermitido):
        reales.decidir(x, "si")                                      # ya hay una prueba más nueva


def _compra(conn, i, prov, dia, precio):
    """Un albarán aprobado con tomate de ese proveedor."""
    d = conn.execute("insert into documento_compra (proveedor_id, tipo, numero, fecha, estado) "
                     "values (%s, 'A', %s, %s, 'validado') returning id", (prov, f"P{prov}{dia}", dia)).fetchone()["id"]
    conn.execute("insert into linea (documento_id, orden, descripcion_original, cantidad, unidad, precio_unitario, "
                 "importe, producto_id, factor_a_base) values (%s, 1, 'TOMATE X', 2, 'caja', %s, %s, %s, 5)",
                 (d, precio, 2 * precio, i))
    conn.execute("insert into producto_proveedor (producto_id, proveedor_id, nombre_en_documento, unidad_compra, "
                 "factor_a_base) values (%s, %s, 'TOMATE X', 'caja', 5) on conflict do nothing", (i, prov))


@con_base
def test_el_agente_no_le_compra_al_que_se_prueba_hasta_que_se_decide(conn, reales, ofrecido):
    i, prov, p = ofrecido
    antes = reales.pagados[i].proveedor
    nombre = p.proveedor
    conn.execute("update producto set vida_util_dias = 5, maximo_almacen = 60, consumo_semana = 20 where id = %s", (i,))
    conn.execute("update proveedor set dias_reparto = '{lunes,miercoles,viernes}'")
    x = _probar(reales, i, p)
    reales.marcar_enviado(x.correo_id)
    _compra(conn, i, prov, EN_DICIEMBRE, 8.0)

    def quien():
        f = FuenteReal(conn, EN_DICIEMBRE)
        return f.estado.local.productos["tomate"].proveedor, [o.proveedor for o in f.ofertas.get("tomate", [])]

    habitual, otros = quien()
    assert habitual == antes and nombre not in otros                 # en pruebas ni siquiera como alternativa
    nuevas = pantalla.cargar_reales(conn, EN_DICIEMBRE)
    f = PeticionesReales(conn, EN_DICIEMBRE, nuevas)
    assert f.pagados[i].proveedor == antes
    viejo = f.pagados[i].proveedor_id
    assert not otros_proveedores(conn, i, viejo, EN_DICIEMBRE)       # ni para avisar de que otro lo vende más barato
    f.decidir(x, "si")
    assert [o.proveedor_id for o in otros_proveedores(conn, i, viejo, EN_DICIEMBRE)] == [prov]
    assert quien()[0] == nombre and f.pagados[i].proveedor == nombre and f.falta_para_pedirle(prov, i) == []
    assert reales.falta_para_pedirle(prov, i)                        # con las compras de antes, falta su albarán
    f.decidir(x, None)
    f.decidir(x, "no")
    assert quien() == (habitual, otros)


@con_base
def test_la_pantalla_con_compras_propias_llega_hasta_decidir(conn, propia):
    pulsar(propia, "Rellenar a mano")
    next(n for n in propia.number_input if n.label == "Precio (€)").set_value(8.0).run()
    next(t for t in propia.text_input if t.label == "Por cada…").set_value("caja").run()
    next(n for n in propia.number_input if n.label.startswith("Cuánto trae")).set_value(5.0).run()
    pulsar(propia, "Guardar lo que ofrece")
    pulsar(propia, "Aprobar el pedido de prueba")
    pulsar(propia, "Ya lo he enviado")
    pulsar(propia, "Nos lo quedamos")
    assert any("aprobar en la **Bandeja**" in c.value for c in propia.caption)
    assert conn.execute("select decision from prueba_producto").fetchone()["decision"] == "si"


def _rellenar_otro(app, nombre, correo):
    next(t for t in app.text_input if t.label == "Nombre del proveedor").set_value(nombre)
    next(t for t in app.text_input if t.label == "Su correo").set_value(correo)
    return pulsar(app, "Añadir")


def test_un_proveedor_encontrado_queda_elegido_y_con_el_correo_listo(demo):
    pulsar(demo, "Pedir precio a otro proveedor")
    _rellenar_otro(demo, "Huerta Nueva", "no es un correo")
    assert any("no parece un correo" in e.value.replace("\\", "") for e in demo.error)
    _rellenar_otro(demo, "Huerta Nueva", "pedidos@huertanueva.example")
    quien = next(r for r in demo.radio if r.label == "¿A quién?")
    assert quien.value.proveedor == "Huerta Nueva"
    assert any("pedidos@huertanueva.example" in m.value for m in demo.markdown)


@con_base
def test_en_la_base_el_proveedor_nuevo_crea_su_ficha_sin_pisar_las_que_hay(conn, reales):
    i, ya = reales.anadir_proveedor("Huerta Nueva", "pedidos@huertanueva.example", "Ana")
    assert not ya
    fila = conn.execute("select email_pedidos, contacto, es_simulado from proveedor where id = %s", (i,)).fetchone()
    assert fila == {"email_pedidos": "pedidos@huertanueva.example", "contacto": "Ana", "es_simulado": False}
    tomate, _ = _tomate(reales)
    assert i in {c.proveedor_id for c in reales.candidatos(tomate)}
    assert reales.redactar(i, [tomate]).destinatario == "pedidos@huertanueva.example"
    assert reales.anadir_proveedor("huerta nueva", "Pedidos@huertanueva.example", "Luis") == (i, True)
    assert conn.execute("select contacto from proveedor where id = %s", (i,)).fetchone()["contacto"] == "Ana"
    with pytest.raises(ValueError, match="otro correo"):
        reales.anadir_proveedor("Huerta Nueva", "otro@huertanueva.example")
