"""Recorrido por la pantalla Pedidos con el restaurante ficticio, y con la base si la hay."""

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from comanda.compras import agente
from comanda.compras.agente import Entendido
from comanda.compras.escenario import DIAS_SEMANA
from comanda.db.semilla import generar_sql

PANTALLA = Path(__file__).resolve().parents[1] / "app" / "pantallas" / "5_Pedidos.py"


@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(PANTALLA.parents[1]))
    a = AppTest.from_file(str(PANTALLA), default_timeout=30)
    a.session_state["_autenticado"] = True
    a.run()
    assert not a.exception
    return a


def boton(app, etiqueta, n=0):
    return [b for b in app.button if b.label == etiqueta][n]


def test_una_linea_por_encima_de_lo_habitual_bloquea_hasta_confirmarla(app):
    assert boton(app, "Aprobar pedido").disabled
    aparte = next(c for c in app.checkbox if "cebolla" in c.label)
    aparte.check().run()
    assert not boton(app, "Aprobar pedido").disabled


def test_aprobar_ensena_el_mensaje_y_cambiar_quita_la_aprobacion(app):
    n = len([b for b in app.button if b.label == "Aprobar pedido"])
    boton(app, "Aprobar pedido", n - 1).click().run()                  # el obrador, sin líneas altas
    assert not app.exception
    assert "Hogaza masa madre" in app.code[0].value
    assert any("no se ha enviado nada" in s.value for s in app.success)
    boton(app, "Cambiar").click().run()
    assert not app.code
    assert len([b for b in app.button if b.label == "Aprobar pedido"]) == n


def test_enviar_deja_el_mensaje_en_el_buzon_ficticio_y_ya_no_se_puede_cambiar(app):
    n = len([b for b in app.button if b.label == "Aprobar pedido"])
    assert not [b for b in app.button if b.label.startswith("Enviar")]
    boton(app, "Aprobar pedido", n - 1).click().run()
    next(t for t in app.text_area if t.label.startswith("Texto")).set_value("Por la puerta de atrás.").run()
    visto = app.code[0].value
    assert "Por la puerta de atrás." in visto
    boton(app, "Enviar (simulado)").click().run()
    assert not app.exception
    assert [t.value for t in app.text] == [visto]
    assert any("No ha salido ningún correo" in s.value for s in app.success)
    assert not [b for b in app.button if b.label in ("Enviar (simulado)", "Cambiar")]


def test_cambiar_el_saludo_se_ve_antes_de_enviar_y_avisa_de_las_cantidades(app):
    n = len([b for b in app.button if b.label == "Aprobar pedido"])
    boton(app, "Aprobar pedido", n - 1).click().run()
    assert app.code[0].value.startswith("Hola, Nerea:")
    recordar = "Usar este saludo"
    assert not [c for c in app.checkbox if c.label.startswith(recordar)]
    next(t for t in app.text_input if t.label == "Saludo").set_value("Buenos días, Nerea:").run()
    assert app.code[0].value.startswith("Buenos días, Nerea:")
    assert [c for c in app.checkbox if c.label.startswith(recordar)]
    next(t for t in app.text_area if t.label.startswith("Texto")).set_value("Y 2 cajas más").run()
    assert not app.exception
    assert any("No cuenta como pedido" in w.value for w in app.warning)


def test_contestar_que_se_acabo_sube_la_propuesta_y_otra_respuesta_no(app):
    def tomate():
        return next(n for n in app.number_input if n.label == "Pedir tomate (kg)")

    antes = tomate().value
    boton(app, "Nada, o las dos").click().run()
    assert not app.exception and tomate().value == antes
    assert not [b for b in app.button if b.label == "Se acabó"]
    boton(app, "Empezar de nuevo").click().run()
    boton(app, "Se acabó").click().run()
    assert not app.exception
    assert any("se propone un 10 % más" in s.value for s in app.success)
    assert tomate().value > antes


def test_al_cambiar_una_cantidad_se_puede_decir_por_que(app):
    tomate = next(n for n in app.number_input if n.label.startswith("Pedir tomate"))
    assert not [s for s in app.selectbox if s.label == "Por qué cambias tomate"]
    tomate.set_value(tomate.value + 3).run()
    assert next(s for s in app.selectbox if s.label == "Por qué cambias tomate").value is None


def leer(app, trozo):
    notas = next(s for s in app.selectbox if s.label == "Nota")
    notas.select(next(o for o in notas.options if trozo in o)).run()
    boton(app, "Leer la nota").click().run()
    assert not app.exception


def test_la_nota_no_cambia_nada_hasta_que_se_confirma(app):
    def hay_reparto():
        return any(c.value.startswith("Llega el sábado 7") for c in app.caption)

    leer(app, "El obrador no reparte mañana")
    assert any("no reparte el viernes 6" in m.value for m in app.markdown)
    assert not hay_reparto()
    boton(app, "No, déjalo").click().run()
    assert not hay_reparto() and not [b for b in app.button if b.label == "Sí, apúntalo"]
    leer(app, "El obrador no reparte mañana")
    boton(app, "Sí, apúntalo").click().run()
    assert not app.exception and hay_reparto()
    boton(app, "Quitar").click().run()
    assert not app.exception and not hay_reparto()


def test_si_falta_un_dato_pregunta_y_la_respuesta_lo_completa(app):
    leer(app, "dos cajas de leche")
    assert not [b for b in app.button if b.label == "Sí, apúntalo"]
    boton(app, "Contestar «Son 12 litros»").click().run()
    assert not app.exception
    assert any("Leche entera: hay 12 l" in m.value.replace("\\", "") for m in app.markdown)


def test_lo_que_pide_una_nota_sale_en_el_correo_antes_de_aprobarlo(app):
    leer(app, "puerta de atrás")
    boton(app, "Sí, apúntalo").click().run()
    next(c for c in app.checkbox if "cebolla" in c.label).check().run()
    boton(app, "Aprobar pedido").click().run()
    assert not app.exception and "por la puerta de atrás" in app.code[0].value


def test_dos_correos_con_el_mismo_texto_y_se_ofrece_dejarlo_puesto(app):
    next(c for c in app.checkbox if "cebolla" in c.label).check().run()
    boton(app, "Aprobar pedido").click().run()
    assert "en la cámara" not in app.code[0].value
    boton(app, "Sí, siempre").click().run()
    assert not app.exception and "Dejadlo en la cámara, por favor." in app.code[0].value
    boton(app, "Enviar (simulado)").click().run()
    assert [m.value for m in app.metric if m.label == "Correos aprobados sin tocar nada"] == ["1 de 1"]


def test_la_revision_avisa_y_deja_de_avisar_al_darla_por_hecha(app):
    def aviso():
        return [i.value for i in app.info if "Toca revisar" in i.value]

    assert "3 cosas" in aviso()[0]                       # tomate, el correo de la huerta y el conteo de aguacate
    assert any("Aguacate" in m.value and "menos de lo estimado" in m.value for m in app.markdown)
    next(s for s in app.selectbox if s.label == "La siguiente revisión").select(30).run()
    boton(app, "Dar por hecha la revisión").click().run()
    assert not app.exception and not aviso()
    assert next(s for s in app.selectbox if s.label == "La siguiente revisión").value == 30
    assert boton(app, "Se acabó")                        # lo que no se contesta sigue ahí


def test_queda_poco_abre_el_pedido_de_ese_proveedor(app):
    next(s for s in app.selectbox if s.label == "Queda poco de…").select("huevo").run()
    boton(app, "Preparar el pedido").click().run()
    assert not app.exception
    assert any("Borrador listo en Pedidos: huevo" in s.value for s in app.success)
    assert "Distribuciones Almacén Central S.L." in [s.value for s in app.subheader]


def test_el_conteo_no_ensena_la_estimacion_hasta_guardar(app):
    def comparado():
        return [d.value for d in app.dataframe if "Contado" in d.value]

    assert not comparado()
    aguacate = next(n for n in app.number_input if n.label == "Aguacate (kg)")
    assert aguacate.value is None
    aguacate.set_value(2.0)
    boton(app, "Guardar conteo").click().run()
    assert not app.exception
    assert comparado()[0]["Producto"].tolist() == ["Aguacate"]


@pytest.mark.skipif(not os.environ.get("COMANDA_TEST_DATABASE_URL"), reason="sin COMANDA_TEST_DATABASE_URL")
def test_con_datos_propios_explica_que_falta_y_guarda_el_conteo(app, monkeypatch):
    url = os.environ["COMANDA_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((PANTALLA.parents[2] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        app.radio[0].set_value("Mis datos").run()
        assert not app.exception
        assert any("Todavía no hay nada que calcular" in i.value for i in app.info)
        c.execute(generar_sql())
        c.execute("update producto set vida_util_dias = 5, maximo_almacen = 25, consumo_semana = 34 "
                  "where nombre = 'aguacate'")
        app.run()
        assert not app.exception
        assert any("ningún festivo apuntado" in i.value for i in app.info)
        next(n for n in app.number_input if n.label == "Aguacate (kg)").set_value(2.0)
        boton(app, "Guardar conteo").click().run()
        assert not app.exception
        assert c.execute("select cantidad::float, origen from existencia_confirmada").fetchall() == [(2.0, "conteo")]


@pytest.mark.skipif(not os.environ.get("COMANDA_TEST_DATABASE_URL"), reason="sin COMANDA_TEST_DATABASE_URL")
def test_solo_se_aprueba_la_cantidad_y_el_destinatario_que_se_veian(app, monkeypatch):
    url = os.environ["COMANDA_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    hoy = datetime.now(ZoneInfo("Europe/Madrid")).date()
    with psycopg.connect(url, autocommit=True) as c:
        def hay(cuanto):
            c.execute("insert into existencia_confirmada (producto_id, fecha, cantidad, origen) "
                      "select id, %s, %s, 'correccion' from producto where nombre = 'aguacate'", (hoy, cuanto))

        def aprobar():
            for casilla in app.checkbox:
                casilla.check()
            boton(app, "Aprobar pedido").click().run()

        c.execute("drop schema public cascade; create schema public;")
        c.execute((PANTALLA.parents[2] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
        c.execute("update producto set vida_util_dias = 10, maximo_almacen = 300, consumo_semana = 150 "
                  "where nombre = 'aguacate'")
        c.execute("update linea set cantidad = cantidad * 100 where producto_id = "
                  "(select id from producto where nombre = 'aguacate')")
        c.execute("update proveedor set email_pedidos = 'uno@prov.example', dias_reparto = %s",
                  ([DIAS_SEMANA[(hoy.weekday() + d) % 7] for d in (1, 4)],))
        hay(0)
        app.radio[0].set_value("Mis datos").run()
        antes = next(n for n in app.number_input if n.label.startswith("Pedir aguacate")).value
        hay(30)                                             # alguien lo corrige desde otro móvil
        aprobar()
        assert not app.exception and any("vuelve a pulsar" in w.value for w in app.warning)
        assert c.execute("select count(*) from pedido").fetchone() == (0,)
        ahora = next(n for n in app.number_input if n.label.startswith("Pedir aguacate")).value
        assert 0 < ahora < antes
        aprobar()
        assert [int(n) for n, in c.execute("select cantidad from pedido_linea").fetchall()] == [ahora]

        c.execute("update proveedor set email_pedidos = 'dos@prov.example'")
        boton(app, "Aprobar mensaje").click().run()
        assert c.execute("select count(*) from mensaje").fetchone() == (0,)
        assert any("dos@prov.example" in m.value for m in app.markdown)
        boton(app, "Aprobar mensaje").click().run()
        assert not app.exception
        assert c.execute("select destinatario from mensaje").fetchall() == [("dos@prov.example",)]
        assert not [r for r in app.radio if r.label == "¿Llegó todo?"]

        c.execute("update pedido set llega_el = %s", (hoy,))       # como si ese pedido tocara hoy
        app.run()                                                  # y nadie anotó que se enviara
        assert not app.exception and any("¿Enviaste el pedido" in m.value for m in app.markdown)
        assert not [r for r in app.radio if r.label == "¿Llegó todo?"]
        boton(app, "Sí, lo envié").click().run()
        assert not app.exception and c.execute("select estado from pedido").fetchone() == ("enviado",)
        next(r for r in app.radio if r.label == "¿Llegó todo?").set_value("No llegó nada").run()
        boton(app, "Guardar").click().run()
        assert not app.exception
        assert c.execute("select cantidad::int, fecha from recepcion").fetchall() == [(0, hoy)]
        boton(app, "Corregir").click().run()
        assert not app.exception and c.execute("select count(*) from recepcion").fetchone() == (0,)

        c.execute("update pedido set estado = 'correo_aprobado'")
        app.run()
        boton(app, "No, no se envió").click().run()
        assert not app.exception and c.execute("select estado from pedido").fetchone() == ("cancelado",)
        assert not any("¿Enviaste el pedido" in m.value for m in app.markdown)


def test_al_aprobar_se_ve_ese_mensaje_y_se_recuerdan_los_que_quedan_por_enviar(app):
    def recordatorios():
        return [i.value for i in app.info if "por enviar" in i.value]

    def llevan_a_una_tarjeta():
        return [h for h in app.get("html") if "scrollIntoView" in h.proto.body]

    assert not recordatorios() and not llevan_a_una_tarjeta()
    n = len([b for b in app.button if b.label == "Aprobar pedido"])
    boton(app, "Aprobar pedido", n - 1).click().run()
    assert len(llevan_a_una_tarjeta()) == 1
    assert len(recordatorios()) == 2 and all("Queda 1 mensaje por enviar: [Obrador" in r for r in recordatorios())
    app.run()
    assert not llevan_a_una_tarjeta()                    # solo una vez: después la pantalla no se mueve sola
    boton(app, "Enviar (simulado)").click().run()
    assert not app.exception and not recordatorios()


def test_con_clave_la_nota_y_la_respuesta_se_mandan_con_enter_y_se_leen_una_vez(app, monkeypatch):
    import comun

    llamadas = []

    def entender(fuente, nota, aclaraciones=(), **_):
        llamadas.append((nota, tuple(aclaraciones)))
        return Entendido(nota, tuple(aclaraciones), pregunta="" if aclaraciones else "¿Cuántos litros?",
                         respuesta="Anotado." if aclaraciones else "")

    monkeypatch.setattr(comun, "cliente_agente", lambda: object())
    monkeypatch.setattr(agente, "entender", entender)
    app.run()
    assert not [b for b in app.button if b.label == "Leer la nota"]
    app.chat_input[0].set_value("  quedan dos cajas de leche ").run()
    assert not app.exception and llamadas == [("quedan dos cajas de leche", ())]
    assert any("Tu nota: «quedan dos cajas de leche»" in m.value for m in app.markdown)
    app.chat_input[1].set_value("Son 12 litros").run()
    assert not app.exception
    assert llamadas[1:] == [("quedan dos cajas de leche", (("¿Cuántos litros?", "Son 12 litros"),))]
    app.run()
    assert len(llamadas) == 2


def test_si_el_modelo_falla_se_puede_repetir_sin_volver_a_escribir(app, monkeypatch):
    import comun

    llamadas = []

    def entender(fuente, nota, aclaraciones=(), **_):
        llamadas.append(nota)
        return Entendido(nota, error="" if len(llamadas) > 1 else "sin_respuesta", respuesta="Leída.")

    monkeypatch.setattr(comun, "cliente_agente", lambda: object())
    monkeypatch.setattr(agente, "entender", entender)
    app.run()
    app.chat_input[0].set_value("quedan 3 kg de aguacate").run()
    boton(app, "Probar otra vez").click().run()
    assert not app.exception and llamadas == ["quedan 3 kg de aguacate"] * 2
    assert not [b for b in app.button if b.label == "Probar otra vez"]


# --- Lo que tenía que llegar -------------------------------------------------------------------

def radio(app, etiqueta):
    return next(r for r in app.radio if r.label == etiqueta)


def titulos(app):
    return [s.value for s in app.subheader]


def test_si_no_llega_nada_sale_un_pedido_urgente_con_sus_dos_aprobaciones(app):
    assert not any(t.startswith("Urgente") for t in titulos(app))
    normales = len([b for b in app.button if b.label == "Aprobar pedido"])
    radio(app, "¿Llegó todo?").set_value("No llegó nada").run()
    boton(app, "Guardar").click().run()
    assert not app.exception
    assert any(t.startswith("Urgente") for t in titulos(app))
    assert len([b for b in app.button if b.label == "Aprobar pedido"]) == normales + 1
    boton(app, "Aprobar pedido").click().run()
    assert not app.exception
    assert "Es lo que no nos llegó del pedido del jueves 5 de marzo" in app.code[0].value
    assert any("Queda 1 mensaje por enviar" in i.value and "urgente" not in i.value for i in app.info)
    boton(app, "Corregir").click().run()                                # con el urgente aprobado, no deja
    assert any("pedido urgente aprobado" in e.value for e in app.error)
    boton(app, "Enviar (simulado)").click().run()
    assert not app.exception and any("No ha salido ningún correo" in s.value for s in app.success)


def test_corregir_vuelve_a_preguntar_y_quita_el_urgente(app):
    radio(app, "¿Llegó todo?").set_value("Faltó algo").run()
    next(n for n in app.number_input if n.label.startswith("Café en grano (")).set_value(0).run()
    boton(app, "Guardar").click().run()
    assert any(t.startswith("Urgente") for t in titulos(app))
    boton(app, "Corregir").click().run()
    assert not app.exception and radio(app, "¿Llegó todo?")
    assert not any(t.startswith("Urgente") for t in titulos(app))
    radio(app, "¿Llegó todo?").set_value("Sí, todo").run()
    boton(app, "Guardar").click().run()
    assert any("llegó todo" in m.value for m in app.markdown) and not any(t.startswith("Urg") for t in titulos(app))


def test_si_lo_traen_otro_dia_no_hace_falta_un_urgente(app):
    radio(app, "¿Llegó todo?").set_value("No llegó nada").run()
    radio(app, "¿Y cuándo viene?").set_value("Lo traen el viernes 6 de marzo").run()
    boton(app, "Guardar").click().run()
    assert not app.exception and any("viene el viernes 6 de marzo" in s.value for s in app.success)
    assert not any(t.startswith("Urgente") for t in titulos(app))
    assert not [r for r in app.radio if r.label == "¿Llegó todo?"]


@pytest.mark.skipif(not os.environ.get("COMANDA_TEST_DATABASE_URL"), reason="sin COMANDA_TEST_DATABASE_URL")
def test_la_ficha_de_un_producto_se_rellena_en_casillas(app, monkeypatch):
    url = os.environ["COMANDA_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((PANTALLA.parents[2] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
        app.radio[0].set_value("Mis datos").run()

        def casilla(principio):
            return next(n for n in app.number_input if n.label.startswith(principio))

        quien = next(s for s in app.selectbox if s.label == "Producto")
        quien.select_index(1).run()
        casilla("Aguanta").set_value(5)
        casilla("Cabe como mucho").set_value(12.5)
        boton(app, "Guardar").click().run()
        assert not app.exception and any("guardado" in s.value for s in app.success)
        guardado = c.execute("select nombre, vida_util_dias, maximo_almacen::float, consumo_semana "
                             "from producto where vida_util_dias is not null").fetchall()
        assert [f[1:] for f in guardado] == [(5, 12.5, None)]
        quien = next(s for s in app.selectbox if s.label == "Producto")
        assert quien.value is not None and casilla("Aguanta").value == 5      # sigue en el mismo producto
