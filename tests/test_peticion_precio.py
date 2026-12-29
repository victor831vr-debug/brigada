"""Pedir precio a otro proveedor: el correo, la espera, la lectura de lo que contesta y la comparación."""

import io
import json
import os
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
import streamlit as st
from PIL import Image
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.compras.mensaje import EnvioNoPermitido, Trato
from comanda.compras.situaciones import ClienteGuionado
from comanda.db.semilla import generar_sql
from comanda.precios import pantalla
from comanda.precios.peticion import (
    Correo,
    CorreoGuardado,
    Oferta,
    Pagado,
    Peticion,
    comparar,
    corregido,
    cuenta_de_mas,
    euros,
    laborables,
    redactar,
)
from comanda.precios.peticiones import PeticionesFicticias, PeticionesReales
from comanda.precios.respuesta import Lectura, leer, trae_cuenta_o_enlace
from comanda.precios.respuestas_demo import ejemplos

RAIZ = Path(__file__).resolve().parents[1]
JUEVES = date(2026, 3, 5)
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
    st.cache_data.clear()                                            # lo que dejó otra prueba con la misma pantalla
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
