"""La Bandeja aprueba el documento que se pulsa, tal como se veía, y ningún otro."""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from streamlit.testing.v1 import AppTest

from comanda.captura import repositorio as repo
from comanda.lector.extraer import Lectura
from comanda.modelos import DocumentoLeido

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
RAIZ = Path(__file__).resolve().parents[1]


def documento(numero, descripcion="Tomate"):
    return DocumentoLeido(tipo="F", proveedor_nombre="Prov Uno", proveedor_cif="B1", numero=numero, fecha="2026-12-20",
                          base_imponible=3, total_iva=0.12, total=3.12, lineas=[
                              {"descripcion": descripcion, "cantidad": 2, "unidad": "kg", "precio_unitario": 1.5,
                               "iva_pct": 4, "importe": 3}])


def guardar(c, doc, doc_id=None):
    doc_id = doc_id or repo.crear_captura(c, foto_ruta="/no-esta.jpg", foto_sha256=doc.numero)
    repo.guardar_lectura(c, doc_id, Lectura(doc, "claude-haiku-5-5", 10, 10, 1.0, 0.001), "haiku")
    return doc_id


@pytest.fixture()
def base():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((RAIZ / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8"))
        repo.crear_proveedor(c, "Prov Uno", "B1")
        yield c


@pytest.fixture()
def abrir(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("COMANDA_PIN", "123456")
    monkeypatch.setenv("COMANDA_LECTOR", "demo")
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.syspath_prepend(str(RAIZ / "app"))

    def _abrir():
        a = AppTest.from_file(str(RAIZ / "app" / "pantallas" / "1_Bandeja.py"), default_timeout=30)
        a.session_state["_autenticado"] = True
        a.run()
        assert not a.exception
        return a
    return _abrir


def estados(c):
    return {r["numero"]: r["estado"] for r in c.execute("select numero, estado from documento_compra").fetchall()}


def boton(app, trozo):
    return next(b for b in app.button if trozo in b.label)


def lista_de_avisos(app):
    return "".join(e.proto.body for e in app.get("html") if 'class="avisos"' in e.proto.body)


def test_tras_aprobar_se_pasa_al_documento_que_venia_despues(base, abrir):
    ids = [guardar(base, documento(f"F-{n}", producto)) for n, producto in enumerate(("Tomate", "Aceite", "Pan"), 1)]
    app = abrir()
    boton(app, "Siguiente").click().run()
    assert app.selectbox[0].value == ids[1]
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert app.selectbox[0].value == ids[2]
    assert any("Documento 2 de 2" in m.value for m in app.markdown)
    boton(app, "Anterior").click().run()
    assert app.selectbox[0].value == ids[0]


def test_aprobar_valida_el_documento_que_se_ve(base, abrir):
    guardar(base, documento("F-1"))
    guardar(base, documento("F-2", "Aceite"))
    app = abrir()
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert estados(base) == {"F-1": "validado", "F-2": "pendiente"}


@pytest.mark.parametrize("accion", ["Aprobar", "Rechazar"])
def test_una_pulsacion_cortada_no_pasa_a_otro_documento(base, abrir, monkeypatch, accion):
    guardar(base, documento("F-1"))
    segundo = guardar(base, documento("F-2", "Aceite"))
    app = abrir()
    import comun

    monkeypatch.setattr(comun, "SEGUNDOS_EN_REPOSO", 0)  # que cada uso abra conexión, para poder cortar una
    real, abiertas = comun.conectar, []
    monkeypatch.setattr(comun, "conectar", lambda **o: abiertas.append(1) or real(**o))
    app.run()
    por_pasada = len(abiertas)
    abiertas.clear()

    def se_corta(**o):
        abiertas.append(1)
        if len(abiertas) > por_pasada:
            raise OSError("corte de red simulado")
        return real(**o)

    monkeypatch.setattr(comun, "conectar", se_corta)       # falla al volver a dibujar, justo después de pulsar
    boton(app, accion).click().run()
    assert any("corte de red" in e.value for e in app.error)
    monkeypatch.setattr(comun, "conectar", real)
    app.run()
    app.selectbox[0].select(segundo).run()
    app.selectbox[0].select(segundo - 1).run()
    assert not app.exception
    assert set(estados(base).values()) == {"pendiente"}


def test_si_el_documento_cambia_antes_de_pulsar_se_ensena_y_no_se_aprueba(base, abrir):
    primero = guardar(base, documento("F-1"))
    app = abrir()
    base.execute("update linea set importe = 300 where documento_id = %s", (primero,))
    boton(app, "Aprobar").click().run()
    assert estados(base) == {"F-1": "pendiente"}
    assert any("vuelve a pulsar" in w.value for w in app.warning)
    boton(app, "Aprobar").click().run()
    assert estados(base) == {"F-1": "validado"}


def test_los_textos_de_la_factura_se_ven_como_texto(base, abrir):
    doc = documento("F-1", "![x](https://malo.example/i.png)\nTomate")
    doc.lineas[0].importe = 999                             # para que salga un aviso con la descripción
    guardar(base, doc)
    app = abrir()
    lista = lista_de_avisos(app)
    assert "![x](https://malo.example/i.png)" in lista and "<img" not in lista   # es texto, no una imagen


def test_la_bandeja_propone_el_albaran_de_la_factura_y_lo_enlaza(base, abrir):
    alb = documento("A-7").model_copy(update={"tipo": "A"})
    guardar(base, alb)
    app = abrir()
    assert not app.multiselect
    boton(app, "Aprobar").click().run()
    guardar(base, documento("F-1"))
    app = abrir()
    campo = next(m for m in app.multiselect if m.label.startswith("Albaranes que ya incluye"))
    assert campo.value == [1]
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert base.execute("select factura_id from documento_compra where numero = 'A-7'").fetchone()["factura_id"] == 2


def test_un_albaran_que_llega_despues_se_enlaza_con_su_factura(base, abrir):
    guardar(base, documento("F-1"))
    guardar(base, documento("A-7").model_copy(update={"tipo": "A"}))
    app = abrir()
    assert "parece de esta factura" in lista_de_avisos(app)
    boton(app, "Aprobar").click().run()
    app = abrir()
    assert next(s for s in app.selectbox if s.label.startswith("Factura que ya incluye")).value == 1
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert base.execute("select factura_id from documento_compra where numero = 'A-7'").fetchone()["factura_id"] == 1


def test_dos_documentos_de_un_proveedor_nuevo_se_aprueban_seguidos(base, abrir):
    """El proveedor se empareja al leer. El segundo documento se leyó cuando aún no existía."""
    for numero in ("N-1", "N-2"):
        guardar(base, documento(numero).model_copy(update={"proveedor_nombre": "Aguas Nuevas, S.A.",
                                                           "proveedor_cif": "A9"}))
    app = abrir()
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert next(s for s in app.selectbox if s.label == "Proveedor").value == "Aguas Nuevas, S.A."
    boton(app, "Aprobar").click().run()
    assert not app.exception
    assert estados(base) == {"N-1": "validado", "N-2": "validado"}
    assert base.execute("select count(*) as n from proveedor where nombre ilike 'aguas%%'").fetchone()["n"] == 1
