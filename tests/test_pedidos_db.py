"""Pedidos y existencias contra un Postgres real. Se salta sin COMANDA_TEST_DATABASE_URL (borra la base)."""

import os
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from comanda.compras import dias
from comanda.compras import repositorio as repo
from comanda.compras.agente import TOPE_DIA_USD, Entendido, entender
from comanda.compras.mensaje import EnvioNoPermitido, Trato
from comanda.compras.propuesta import proponer
from comanda.compras.recepcion import proponer_urgente
from comanda.compras.situaciones import ClienteGuionado
from comanda.db.semilla import generar_sql

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
DB = Path(__file__).resolve().parents[1] / "comanda" / "db"
HUERTA = "Huerta Valle Claro S.L."


@pytest.fixture()
def conn():
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute((DB / "schema.sql").read_text(encoding="utf-8"))
        c.execute(generar_sql())
        c.execute("update producto set vida_util_dias = 5, maximo_almacen = 25, consumo_semana = 34 "
                  "where nombre = 'aguacate'")
        c.execute("update linea set cantidad = cantidad * 20 "
                  "where producto_id = (select id from producto where nombre = 'aguacate')")
    with psycopg.connect(URL, row_factory=dict_row) as c:
        yield c


@pytest.fixture()
def fuente(conn):
    ultima = conn.execute("select max(pc.fecha) as f from precio_compra pc join producto p on p.id = pc.producto_id "
                          "where p.nombre = 'aguacate'").fetchone()["f"]
    jueves = ultima + timedelta(days=(3 - ultima.weekday()) % 7)
    f = repo.FuenteReal(conn, jueves)
    f.confirmar({"aguacate": 3000}, "correccion")
    return f


def _propuesta(f):
    return proponer(f.estado, HUERTA, f.unidades)


def test_la_migracion_se_puede_repetir_y_deja_lo_mismo_que_el_esquema(conn):
    columnas = ("select table_name, column_name, data_type, is_nullable from information_schema.columns "
                "where table_schema = 'public' order by 1, 2")
    antes = conn.execute(columnas).fetchall()
    conn.commit()
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop view pedido_documento; drop table dia_especial, existencia_confirmada; "
                  "drop index pedido_vivo_unico")
        c.execute("alter table producto drop vida_util_dias, drop maximo_almacen, drop consumo_semana, "
                  "drop coste_de_faltar, drop peso_pieza")
        c.execute("alter table pedido_linea drop producto_proveedor_id, drop cantidad_propuesta, drop motivo")
        c.execute("drop table mensaje, pedido_decision, ajuste_producto; "
                  "drop trigger pedido_enviado_con_mensaje on pedido; "
                  "drop function exigir_dos_aprobaciones, exigir_mensaje_enviado, huella_pedido")
        c.execute("drop view proveedor_a_prueba; drop table prueba_producto, oferta_precio, "
                  "peticion_respuesta, peticion_correo, peticion_producto, peticion_precio; "
                  "drop function exigir_peticion_aprobada")
        c.execute("drop table apunte, nota_agente, revision, recepcion; "
                  "alter table pedido drop llega_el, drop repone_a")
        c.execute("alter table proveedor drop contacto, drop saludo, drop despedida, drop texto_fijo, "
                  "drop textos_vistos")
        for _ in range(2):
            for m in ("008_pedidos.sql", "009_mensajes.sql", "010_textos_del_mensaje.sql",
                      "011_notas_del_agente.sql", "013_revision.sql", "014_peso_pieza.sql", "015_recepcion.sql",
                      "016_peticion_de_precio.sql", "017_pedido_de_prueba.sql", "018_documento_de_otro_dia.sql"):
                c.execute((DB / "migraciones" / m).read_text(encoding="utf-8"))
        assert not c.execute("select 1 from pg_tables where schemaname = 'public' and not rowsecurity").fetchall()
    assert conn.execute(columnas).fetchall() == antes


def test_solo_se_calcula_lo_que_tiene_ficha_y_el_resto_se_dice(fuente):
    assert list(fuente.estado.local.productos) == ["aguacate"]
    assert "tomate" in fuente.sin_ficha and "aguacate" not in fuente.sin_ficha
    assert fuente.estado.hay("aguacate") == 3000
    linea = _propuesta(fuente).lineas[0]
    assert linea.producto == "aguacate" and linea.formatos > 0


def test_aprobar_guarda_lo_propuesto_y_lo_decidido_una_sola_vez(conn, fuente):
    p = _propuesta(fuente)
    propuesto = p.lineas[0].formatos
    primero = fuente.aprobar(fuente.estado, p, {"aguacate": propuesto - 2})
    assert fuente.aprobar(fuente.estado, p, {"aguacate": propuesto - 2}) == primero
    with pytest.raises(EnvioNoPermitido):                   # otra cantidad no puede darse por aprobada en silencio
        fuente.aprobar(fuente.estado, p, {"aguacate": propuesto})
    with pytest.raises(EnvioNoPermitido):                   # ni un «no pedir» esconder un pedido vivo
        fuente.descartar(p, "no hace falta")
    pedidos = conn.execute("select * from pedido").fetchall()
    assert [x["estado"] for x in pedidos] == ["aprobado"]
    linea = conn.execute("select * from pedido_linea").fetchone()
    assert (int(linea["cantidad"]), int(linea["cantidad_propuesta"])) == (propuesto - 2, propuesto)
    decision = conn.execute("select * from aprobacion where tipo = 'pedido'").fetchone()
    assert decision["estado"] == "editado" and decision["propuesta"]["lineas"][0]["formatos"] == propuesto
    assert fuente.pedido(HUERTA, p.entrega.real).lineas == {"aguacate": propuesto - 2}


def test_lo_aprobado_cuenta_como_de_camino_y_anular_lo_devuelve(conn, fuente):
    p = _propuesta(fuente)
    pid = fuente.aprobar(fuente.estado, p, {"aguacate": p.lineas[0].formatos})
    assert _propuesta(fuente).lineas == ()
    fuente.anular(pid)
    assert fuente.pedido(HUERTA, p.entrega.real) is None
    assert _propuesta(fuente).lineas[0].formatos == p.lineas[0].formatos
    assert fuente.aprobar(fuente.estado, p, {"aguacate": 5}) != pid


def test_descartar_no_vuelve_a_proponer_hasta_que_se_cambia(fuente):
    p = _propuesta(fuente)
    fuente.descartar(p, "no hace falta")
    guardado = fuente.pedido(HUERTA, p.entrega.real)
    assert guardado.estado == "descartado"
    fuente.anular(guardado.id)
    assert fuente.pedido(HUERTA, p.entrega.real) is None


def test_un_pedido_vacio_no_se_aprueba(fuente):
    with pytest.raises(ValueError):
        fuente.aprobar(fuente.estado, _propuesta(fuente), {"aguacate": 0})


def test_el_conteo_guarda_lo_que_se_estimaba(conn, fuente):
    conteos = fuente.confirmar({"aguacate": 7000}, "conteo")
    assert (conteos[0].contado, conteos[0].estimado) == (7000, 3000)
    fila = conn.execute("select * from existencia_confirmada order by id desc limit 1").fetchone()
    assert (float(fila["cantidad"]), float(fila["estimada"]), fila["origen"]) == (7.0, 3.0, "conteo")
    assert fuente.estado.hay("aguacate") == 7000


def test_avisa_si_las_compras_no_cuadran_con_la_ficha(conn, fuente):
    assert fuente.estado.consumos_dudosos() == []
    conn.execute("update producto set consumo_semana = 500 where nombre = 'aguacate'")
    fuente.recargar()
    producto, aprendido, escrito = fuente.estado.consumos_dudosos()[0]
    assert producto == "aguacate" and escrito == 500_000 and aprendido < 250_000


def test_festivos_y_fichas(conn, fuente):
    viernes = fuente.hoy + timedelta(days=1)
    lunes = viernes + timedelta(days=3)
    dias.cargar_festivos(conn, [(lunes, "Fiesta local")])
    fuente.recargar()
    assert _propuesta(fuente).siguiente.real == lunes + timedelta(days=2)
    dias.quitar_festivos(conn, lunes, lunes)
    assert repo.dias_especiales(conn, date(2000, 1, 1)) == []
    huerta = next(r for r in repo.fichas_proveedor(conn) if r["nombre"] == HUERTA)
    repo.guardar_ficha_proveedor(conn, huerta["id"], ["viernes", "lunes"], 40, "pedidos@huerta.example")
    fuente.recargar()
    assert fuente.estado.local.proveedores[HUERTA].dias_reparto == ("lunes", "viernes")
    with pytest.raises(ValueError):
        repo.guardar_ficha_proveedor(conn, huerta["id"], ["lunez"], 0, None)
    for malo in ("sin arroba", "a@b.example, c@d.example", "a@b.example\nBcc: c@d.example"):
        with pytest.raises(ValueError):
            repo.guardar_ficha_proveedor(conn, huerta["id"], ["lunes"], 0, malo)


# --- Las dos aprobaciones ----------------------------------------------------------------------

def _aprobado(f):
    p = _propuesta(f)
    pid = f.aprobar(f.estado, p, {"aguacate": p.lineas[0].formatos})
    return pid, f.pedido(HUERTA, p.entrega.real)


def _con_mensaje(f):
    pid, pedido = _aprobado(f)
    f.aprobar_mensaje(pid, f.redactar(pedido, nota="Por la puerta de atrás."))
    return pid, f.pedido(HUERTA, pedido.entrega)


def test_con_las_dos_aprobaciones_se_marca_enviado_una_sola_vez(conn, fuente):
    pid, pedido = _con_mensaje(fuente)
    assert pedido.estado == "mensaje_aprobado" and "Por la puerta de atrás." in pedido.mensaje.cuerpo
    assert fuente.enviados() == []
    for _ in range(2):
        fuente.marcar_enviado(pid)
    assert [(e.proveedor, e.mensaje, e.canal) for e in fuente.enviados()] == [(HUERTA, pedido.mensaje, "manual")]
    assert fuente.pedido(HUERTA, pedido.entrega).estado == "enviado"
    fuente.aprobar_mensaje(pid, pedido.mensaje)
    with pytest.raises(EnvioNoPermitido):
        fuente.aprobar_mensaje(pid, replace(pedido.mensaje, destinatario="otro@prov.example"))
    assert conn.execute("select count(*) as n from mensaje").fetchone()["n"] == 1
    with pytest.raises(EnvioNoPermitido):
        fuente.anular(pid)


def test_sin_la_segunda_aprobacion_no_se_envia(fuente):
    pid, _ = _aprobado(fuente)
    with pytest.raises(EnvioNoPermitido):
        fuente.marcar_enviado(pid)


def test_sin_la_primera_no_se_aprueba_el_mensaje(fuente):
    pid, pedido = _aprobado(fuente)
    visto = fuente.redactar(pedido)
    fuente.anular(pid)
    with pytest.raises(EnvioNoPermitido):
        fuente.aprobar_mensaje(pid, visto)


def test_cambiar_despues_del_mensaje_anula_las_dos(conn, fuente):
    pid, pedido = _con_mensaje(fuente)
    fuente.anular(pid)
    with pytest.raises(EnvioNoPermitido):
        fuente.marcar_enviado(pid)
    assert conn.execute("select estado from mensaje").fetchone()["estado"] == "anulado"
    otro, nuevo = _con_mensaje(fuente)
    assert otro != pid and nuevo.estado == "mensaje_aprobado"


def test_solo_vale_el_texto_que_se_vio(conn, fuente):
    pid, pedido = _aprobado(fuente)
    visto = fuente.redactar(pedido)
    with pytest.raises(EnvioNoPermitido):
        fuente.aprobar_mensaje(pid, replace(visto, cuerpo=visto.cuerpo.replace("kg", "cajas")))
    conn.execute("update proveedor set email_pedidos = 'otro@sitio.example' where nombre = %s", (HUERTA,))
    with pytest.raises(EnvioNoPermitido):
        fuente.aprobar_mensaje(pid, visto)


def test_el_saludo_escrito_se_guarda_y_se_puede_recordar(conn, fuente):
    pid, pedido = _aprobado(fuente)
    assert fuente.redactar(pedido).saludo == "Hola, Marta:"
    visto = fuente.redactar(pedido, saludo="Buenos días, Marta:", nota="Gracias.\nHasta luego.", despedida="Un saludo.")
    fuente.aprobar_mensaje(pid, visto)
    assert fuente.pedido(HUERTA, pedido.entrega).mensaje == visto
    assert fuente.redactar(pedido).saludo == "Hola, Marta:"        # solo se recuerda si se pide
    fuente.recordar_textos(HUERTA, {"saludo": visto.saludo, "despedida": visto.despedida})
    assert (fuente.redactar(pedido).saludo, fuente.redactar(pedido).nota) == ("Buenos días, Marta:", "")
    fuente.marcar_enviado(pid)
    assert fuente.enviados()[0].mensaje == visto


def test_la_ficha_guarda_el_contacto_en_una_linea(conn, fuente):
    ficha = next(r for r in repo.fichas_proveedor(conn) if r["nombre"] == HUERTA)
    repo.guardar_ficha_proveedor(conn, ficha["id"], ["lunes"], 0, None, Trato(" Ana\n María ", "", "Gracias. "))
    ficha = next(r for r in repo.fichas_proveedor(conn) if r["nombre"] == HUERTA)
    assert (ficha["contacto"], ficha["saludo"], ficha["despedida"]) == ("Ana María", "", "Gracias.")


def test_si_cambia_una_linea_despues_de_aprobar_hay_que_aprobar_otra_vez(conn, fuente):
    pid, pedido = _aprobado(fuente)
    conn.execute("update pedido_linea set cantidad = cantidad * 10")
    with pytest.raises(EnvioNoPermitido):
        fuente.aprobar_mensaje(pid, fuente.redactar(fuente.pedido(HUERTA, pedido.entrega)))


@pytest.mark.parametrize("trampa", [
    "update pedido set estado = 'enviado'",
    "update mensaje set cuerpo = 'otra cosa', estado = 'enviado'",
    "update mensaje set destinatario = 'otro@sitio.example', estado = 'enviado'",
    "update pedido_linea set cantidad = 99; update mensaje set estado = 'enviado'",
    "delete from aprobacion where tipo = 'pedido'; update mensaje set estado = 'enviado'",
    "delete from aprobacion where tipo = 'correo'; update mensaje set estado = 'enviado'",
    "update aprobacion set decision = null; update mensaje set estado = 'enviado'",
])
def test_la_base_tampoco_deja_saltarse_una_aprobacion(conn, fuente, trampa):
    _con_mensaje(fuente)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(trampa)


def test_lo_enviado_no_se_cambia(conn, fuente):
    pid, _ = _con_mensaje(fuente)
    fuente.marcar_enviado(pid)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update mensaje set cuerpo = 'otra cosa'")


# --- Aprender de los cambios -------------------------------------------------------------------

def _tres_semanas_pidiendo_mas(conn, fuente, motivo=None):
    propuestos = []
    for _ in range(3):
        fuente.confirmar({"aguacate": 3000}, "correccion")
        p = _propuesta(fuente)
        propuestos.append(p.lineas[0].formatos)
        fuente.aprobar(fuente.estado, p, {"aguacate": p.lineas[0].formatos + 4}, {"aguacate": motivo} if motivo else {})
        fuente.hoy += timedelta(days=7)
        fuente.recargar()
    fuente.confirmar({"aguacate": 3000}, "correccion")
    return propuestos


def test_cada_cambio_guarda_lo_propuesto_lo_decidido_y_el_motivo(conn, fuente):
    p = _propuesta(fuente)
    fuente.aprobar(fuente.estado, p, {"aguacate": p.lineas[0].formatos + 2}, {"aguacate": "puntual"})
    d = conn.execute("select * from pedido_decision").fetchone()
    assert (d["decidida"] - d["propuesta"], d["motivo"]) == (2, "puntual")


def test_tres_cambios_seguidos_preguntan_y_la_respuesta_decide(conn, fuente):
    _tres_semanas_pidiendo_mas(conn, fuente)
    antes = _propuesta(fuente).lineas[0]
    s = fuente.sugerencias()["aguacate"]
    assert s.sube and fuente.estado.ajustes == {}
    assert fuente.responder(s, "se_acabo") == s.factor > 1
    assert fuente.sugerencias() == {}
    despues = _propuesta(fuente).lineas[0]
    assert despues.calculo.por_ajuste > 0 and "ajuste que aceptaste" in despues.motivo
    assert despues.formatos >= antes.formatos
    fuente.quitar_ajuste("aguacate")
    assert fuente.sugerencias() == {} and _propuesta(fuente).lineas[0].formatos == antes.formatos


def test_si_no_se_acabo_no_se_aprende_nada_ni_se_repite_la_pregunta(conn, fuente):
    _tres_semanas_pidiendo_mas(conn, fuente)
    assert fuente.responder(fuente.sugerencias()["aguacate"], "otra") == 1.0
    fuente.recargar()
    assert fuente.sugerencias() == {} and fuente.estado.ajustes == {"aguacate": 1.0}


def test_los_cambios_puntuales_no_ensenan(conn, fuente):
    _tres_semanas_pidiendo_mas(conn, fuente, "puntual")
    assert fuente.sugerencias() == {}


# --- Notas para el agente ----------------------------------------------------------------------

def _leer(fuente, nota, *usos):
    return entender(fuente, nota, cliente=ClienteGuionado([[(h, {**d, "frase": nota}) for h, d in usos], "Listo."]))


def test_una_nota_se_guarda_pero_no_cuenta_hasta_confirmarla_y_solo_una_vez(conn, fuente):
    entrega = _propuesta(fuente).entrega.real
    e = _leer(fuente, "Queda 1 kg de aguacate y mañana Marta no viene",
              ("corregir_existencia", {"producto": "aguacate", "cantidad": 1, "unidad": "kg"}),
              ("no_reparte", {"proveedor": HUERTA, "fecha": entrega.isoformat()}))
    assert len(e.apuntes) == 2
    nota = fuente.registrar(e)
    fuente.recargar()
    assert fuente.estado.hay("aguacate") == 3000 and _propuesta(fuente).entrega.real == entrega
    assert [fuente.apuntar(nota, e.apuntes), fuente.apuntar(nota, e.apuntes)] == [True, False]
    assert fuente.estado.hay("aguacate") == 1000 and _propuesta(fuente).entrega.real > entrega
    r = conn.execute("select n.texto, a.frase, a.tipo from apunte a join nota_agente n on n.id = a.nota_id").fetchall()
    assert r == [{"texto": e.nota, "frase": e.nota, "tipo": "sin_reparto"}]
    fuente.quitar_apunte(fuente.apuntes()[0].id)
    assert _propuesta(fuente).entrega.real == entrega and fuente.apuntes() == []


def test_mas_gente_un_cierre_y_no_pedir_tambien_se_guardan(fuente):
    p = _propuesta(fuente)
    sabado = fuente.hoy + timedelta(days=2)
    antes = fuente.estado.consumo.del_dia("aguacate", sabado)
    e = _leer(fuente, "El sábado un 50 % más, el domingo cerramos y no pidas aguacate",
              ("cambia_la_gente", {"fecha": sabado.isoformat(), "cantidad": 50, "en": "porcentaje"}),
              ("cerramos", {"fecha": (sabado + timedelta(days=1)).isoformat()}), ("no_pedir", {"producto": "aguacate"}))
    fuente.apuntar(fuente.registrar(e), e.apuntes)
    assert fuente.estado.consumo.del_dia("aguacate", sabado) == pytest.approx(1.5 * antes, abs=2)
    assert fuente.estado.consumo.del_dia("aguacate", sabado + timedelta(days=1)) == 0
    assert p.lineas and [x.producto for x in _propuesta(fuente).sin_pedir] == ["aguacate"]


def test_con_datos_propios_no_se_sabe_cuanta_gente_viene_y_se_pregunta(fuente):
    e = _leer(fuente, "El sábado viene un grupo de 20", ("cambia_la_gente", {
        "fecha": (fuente.hoy + timedelta(days=2)).isoformat(), "cantidad": 20, "en": "personas"}))
    assert e.apuntes == () and "tanto por ciento" in e.pasos[0]["resultado"]


def test_el_gasto_del_dia_se_suma_y_corta_al_llegar_al_tope(conn, fuente):
    fuente.registrar(Entendido("x", modelo="m", coste_usd=TOPE_DIA_USD - 0.01, error="cortada"))
    assert not _leer(fuente, "Todo bien").error
    fuente.registrar(Entendido("x", modelo="m", coste_usd=0.01))
    assert _leer(fuente, "Todo bien").error == "tope"
    conn.execute("update nota_agente set creado_en = now() - interval '2 days'")
    assert fuente.gastado_hoy() == 0


def test_lo_que_pide_la_nota_va_en_el_correo_y_no_cuenta_como_tocado(conn, fuente):
    e = _leer(fuente, "Que lo dejen por detrás", ("nota_para_proveedor", {
        "proveedor": HUERTA, "texto": "¿Podéis dejarlo por la puerta de atrás?"}))
    fuente.apuntar(fuente.registrar(e), e.apuntes)
    pid, pedido = _aprobado(fuente)
    visto = fuente.redactar(pedido)
    assert "por la puerta de atrás" in visto.cuerpo
    fuente.aprobar_mensaje(pid, visto)
    fuente.marcar_enviado(pid)
    assert fuente.sin_tocar() == (1, 1)


def test_dos_correos_iguales_se_proponen_y_la_propuesta_guarda_el_texto_de_antes(conn, fuente):
    for semana in range(2):
        assert fuente.textos_por_aprender(HUERTA) == {}
        fuente.hoy += timedelta(weeks=semana)
        fuente.recargar()
        pid, pedido = _aprobado(fuente)
        fuente.aprobar_mensaje(pid, fuente.redactar(pedido, nota="En la cámara, por favor."))
        fuente.marcar_enviado(pid)
    r = conn.execute("select propuesta ->> 'cuerpo' as antes, decision ->> 'cuerpo' as despues from aprobacion "
                     "where tipo = 'correo'").fetchall()
    assert all("cámara" in x["despues"] and "cámara" not in x["antes"] for x in r) and len(r) == 2
    assert fuente.sin_tocar() == (0, 2)
    assert fuente.textos_por_aprender(HUERTA) == {"nota": "En la cámara, por favor."}
    fuente.responder_textos(HUERTA, fuente.textos_por_aprender(HUERTA))
    assert fuente.textos_por_aprender(HUERTA) == {} and "cámara" in fuente.redactar(pedido).cuerpo


def test_el_peso_de_una_pieza_sale_de_la_ficha(conn, fuente):
    ficha = next(r for r in repo.fichas_producto(conn) if r["nombre"] == "aguacate")
    valores = {k: ficha[k] for k in ("vida_util_dias", "maximo_almacen", "consumo_semana", "coste_de_faltar")}
    repo.guardar_ficha_producto(conn, ficha["id"], **valores, peso_pieza=0.2)
    fuente.recargar()
    assert fuente.piezas == {"aguacate": 200}
    e = _leer(fuente, "Quedan 10 aguacates",
              ("corregir_existencia", {"producto": "aguacate", "cantidad": 10, "unidad": ""}))
    assert [a.cantidad for a in e.apuntes] == [2000]


# --- Revisión periódica ------------------------------------------------------------------------

def test_la_revision_cuenta_lo_corregido_en_cada_periodo(conn, fuente):
    assert fuente.revision().toca
    _tres_semanas_pidiendo_mas(conn, fuente)             # la última, hace siete días: ya es el periodo anterior
    r = fuente.revision()
    assert (r.ahora.lineas, r.antes.lineas_iguales, r.antes.lineas) == (0, 0, 1)
    p = _propuesta(fuente)
    fuente.aprobar(fuente.estado, p, {"aguacate": p.lineas[0].formatos})
    r = fuente.revision()
    assert (r.ahora.lineas_iguales, r.ahora.lineas) == (1, 1) and not r.cambiadas
    fuente.cerrar_revision(30)
    r = fuente.revision()
    assert (r.ultima, r.cada_dias, r.toca) == (fuente.hoy, 30, False)
    assert "aguacate" not in fuente.sugerencias()        # la última línea se aprobó sin cambiar


def test_la_revision_ve_los_correos_tocados_y_los_textos_por_contestar(conn, fuente):
    for semana in range(2):
        assert fuente.textos_pendientes() == {}
        fuente.hoy += timedelta(days=6 * semana)
        fuente.recargar()
        pid, pedido = _aprobado(fuente)
        fuente.aprobar_mensaje(pid, fuente.redactar(pedido, nota="En la cámara, por favor."))
        fuente.marcar_enviado(pid)
    assert fuente.textos_pendientes() == {HUERTA: {"nota": "En la cámara, por favor."}}
    r = fuente.revision()
    assert (r.ahora.correos_iguales, r.ahora.correos) == (0, 2)


def test_la_revision_ensena_lo_que_falta_en_tres_conteos_seguidos(conn, fuente):
    for _ in range(3):
        assert fuente.revision().desvios == {}
        fuente.hoy += timedelta(days=1)
        fuente.recargar()
        fuente.confirmar({"aguacate": 20000}, "correccion")
        fuente.confirmar({"aguacate": 10000}, "conteo")
        fuente.confirmar({"aguacate": 12000}, "conteo")  # se vuelve a contar: cuenta como uno solo
    assert fuente.revision().desvios == {"aguacate": pytest.approx(-0.4)}


# --- Lo que llegó de cada pedido ---------------------------------------------------------------

@pytest.fixture()
def reparto(conn, fuente):
    """Un pedido enviado y, después, el cierre del viernes en que tocaba. Con una sola visita por semana."""
    conn.execute("update proveedor set dias_reparto = '{viernes}' where nombre = %s", (HUERTA,))
    fuente.recargar()
    pid, pedido = _con_mensaje(fuente)
    fuente.marcar_enviado(pid)
    fuente.hoy = pedido.entrega
    fuente.recargar()
    return pid, pedido.lineas["aguacate"], pedido.entrega


def _documento(conn, dia, kilos, tipo="A"):
    d = conn.execute(
        "insert into documento_compra (tipo, proveedor_id, numero, fecha, estado, base_imponible, total_iva, total) "
        "select %s, id, 'X-' || (select count(*) from documento_compra), %s, 'validado', 1, 0, 1 from proveedor "
        "where nombre = %s returning id",
        (tipo, dia, HUERTA)).fetchone()["id"]
    if kilos:
        conn.execute("insert into linea (documento_id, orden, descripcion_original, producto_id, factor_a_base, "
                     "cantidad, precio_unitario, importe) select %s, 1, 'Aguacate', id, 1, %s, 1, 1 from producto "
                     "where nombre = 'aguacate'", (d, kilos))
    return d


def _recibido(conn, dia):
    return sum(m.cantidad for m in repo._movimientos(conn, dia - timedelta(days=1), dia + timedelta(days=1))
               if m.origen == "recibido" and m.producto == "aguacate") / 1000


def test_un_pedido_enviado_cuenta_como_recibido_hasta_que_se_diga_otra_cosa(conn, fuente, reparto):
    pid, n, dia = reparto
    r, = fuente.recepciones()
    assert (r.pedido_id, r.dia, dict(r.pedidas), r.llegaron) == (pid, dia, {"aguacate": n}, None)
    assert _recibido(conn, dia) == n
    fuente.recibir(pid, {"aguacate": n - 3})
    assert _recibido(conn, dia) == n - 3 and fuente.recepciones()[0].faltan == {"aguacate"}
    fuente.recibir(pid, {"aguacate": 500})                  # nunca más de lo pedido
    assert _recibido(conn, dia) == n
    fuente.corregir_recepcion(pid)
    assert fuente.recepciones()[0].llegaron is None


def test_lo_aprobado_sin_enviar_no_cuenta_como_recibido(conn, fuente):
    _, pedido = _aprobado(fuente)
    fuente.hoy = pedido.entrega
    fuente.recargar()
    assert fuente.recepciones() == [] and _recibido(conn, pedido.entrega) == 0


def test_solo_se_pregunta_tres_dias(fuente, reparto):
    _, _, dia = reparto
    fuente.hoy = dia + timedelta(days=2)
    assert fuente.recepciones()
    fuente.hoy = dia + timedelta(days=3)
    assert not fuente.recepciones()


def test_el_pedido_y_su_albaran_no_cuentan_dos_veces(conn, fuente, reparto):
    _, n, dia = reparto
    _documento(conn, dia + timedelta(days=1), n)            # el albarán puede llevar la fecha de al lado
    assert _recibido(conn, dia) == n
    assert fuente.recepciones() == []                       # trae todo: no hay nada que preguntar


@pytest.mark.parametrize("kilos", [0, 4])
def test_el_albaran_dice_lo_que_falta_y_se_pregunta(conn, fuente, reparto, kilos):
    pid, n, dia = reparto
    _documento(conn, dia, kilos)
    assert fuente.recepciones()[0].segun_documento == {"aguacate": kilos} and _recibido(conn, dia) == kilos
    fuente.recibir(pid, {"aguacate": kilos})
    assert _recibido(conn, dia) == kilos and fuente.recepciones()[0].faltan == {"aguacate"}


def test_si_el_albaran_trae_lo_que_no_llego_manda_la_persona(conn, fuente, reparto):
    pid, n, dia = reparto
    fuente.recibir(pid, {"aguacate": 2})
    _documento(conn, dia, n)
    assert _recibido(conn, dia) == 2
    fuente.recibir(pid, {})
    assert _recibido(conn, dia) == 0


def test_la_factura_del_mes_no_repite_lo_que_ya_conto_el_pedido(conn, fuente, reparto):
    _, n, dia = reparto
    conn.execute("update proveedor set factura_mensual = true where nombre = %s", (HUERTA,))
    _documento(conn, dia, n * 4, tipo="F")
    assert _recibido(conn, dia) == n


@pytest.fixture()
def olvidado(conn, fuente):
    """Un mensaje aprobado que nadie anotó como enviado, el día en que tocaba el reparto."""
    pid, pedido = _con_mensaje(fuente)
    assert fuente.estado.local.productos and repo._en_camino(conn, fuente.hoy)      # hasta entonces está de camino
    fuente.hoy = pedido.entrega
    fuente.recargar()
    return pid, pedido.lineas["aguacate"], pedido.entrega


def test_un_mensaje_aprobado_sin_enviar_no_cuenta_como_recibido(conn, fuente, olvidado):
    pid, n, dia = olvidado
    assert _recibido(conn, dia) == 0 and repo._en_camino(conn, dia) == {}
    r, = fuente.recepciones()
    assert r.sin_enviar and r.pedidas == {"aguacate": n}
    fuente.marcar_enviado(pid)                              # sí se envió: vuelve a contar y se pregunta si llegó
    assert _recibido(conn, dia) == n
    r, = fuente.recepciones()
    assert not r.sin_enviar and r.llegaron is None


def test_si_no_se_envio_se_quita_y_no_se_vuelve_a_preguntar(conn, fuente, olvidado):
    pid, _, dia = olvidado
    fuente.anular(pid)
    assert fuente.recepciones() == [] and _recibido(conn, dia) == 0


def test_sin_enviar_manda_su_albaran_o_lo_que_diga_una_persona(conn, fuente, olvidado):
    pid, n, dia = olvidado
    fuente.recibir(pid, {"aguacate": n - 1})
    assert _recibido(conn, dia) == n - 1 and not fuente.recepciones()[0].sin_enviar
    fuente.corregir_recepcion(pid)
    _documento(conn, dia, n)
    assert _recibido(conn, dia) == n and fuente.recepciones() == []


def test_la_factura_mensual_cuenta_si_el_pedido_no_consta_como_enviado(conn, fuente, olvidado):
    pid, n, dia = olvidado
    conn.execute("update proveedor set factura_mensual = true where nombre = %s", (HUERTA,))
    _documento(conn, dia, n, tipo="F")
    assert _recibido(conn, dia) == n
    fuente.marcar_enviado(pid)
    assert _recibido(conn, dia) == n


def _por_dia(conn, dia):
    """Lo recibido de aguacate desde tres días antes del reparto hasta nueve después, en días contados desde él."""
    salida = {}
    for m in repo._movimientos(conn, dia - timedelta(days=3), dia + timedelta(days=9)):
        if m.origen == "recibido" and m.producto == "aguacate":
            salida[(m.fecha - dia).days] = salida.get((m.fecha - dia).days, 0) + m.cantidad / 1000
    return salida


@pytest.mark.parametrize("dias, tipo, llega", [
    (2, "A", 2), (7, "A", 7),               # un albarán posterior dice cuándo se entregó
    (2, "F", 0), (7, "F", 0),               # una factura posterior, no
    (-1, "A", 0), (-3, "A", 0), (-3, "F", 0)])
def test_el_documento_con_otra_fecha_no_cuenta_dos_veces(conn, fuente, reparto, dias, tipo, llega):
    pid, n, dia = reparto
    conn.execute("update pedido set fecha = %s where id = %s", (dia - timedelta(days=5), pid))
    _documento(conn, dia + timedelta(days=dias), n, tipo)
    assert _por_dia(conn, dia) == {llega: n}
    assert fuente.recepciones() == []


@pytest.mark.parametrize("dias, kilos", [(8, 22), (-4, 22), (-3, 4)])
def test_otra_compra_del_mismo_proveedor_se_suma(conn, fuente, reparto, dias, kilos):
    pid, n, dia = reparto                                   # muy lejos o, antes de tocar, sin todo lo pedido
    conn.execute("update pedido set fecha = %s where id = %s", (dia - timedelta(days=5), pid))
    _documento(conn, dia + timedelta(days=dias), kilos)
    assert _por_dia(conn, dia)[0] == n


def test_lo_que_llego_antes_de_pedir_no_es_el_pedido(conn, fuente, reparto):
    _, n, dia = reparto                                     # se pidió el día anterior al reparto
    _documento(conn, dia - timedelta(days=3), n)
    assert _por_dia(conn, dia) == {-3: n, 0: n}


def test_un_documento_posterior_sin_nada_de_lo_pedido_no_es_el_suyo(conn, fuente, reparto):
    _, n, dia = reparto
    d = _documento(conn, dia + timedelta(days=3), n)
    conn.execute("update linea set producto_id = (select id from producto where nombre = 'tomate') "
                 "where documento_id = %s", (d,))
    assert _por_dia(conn, dia) == {0: n}


def test_un_documento_posterior_con_un_solo_producto_de_tres_no_es_el_suyo(conn, fuente, reparto):
    pid, n, dia = reparto
    conn.execute("insert into pedido_linea (pedido_id, producto_id, cantidad, unidad_compra) "
                 "select %s, id, 1, 'caja' from producto where nombre <> 'aguacate' order by id limit 2", (pid,))
    _documento(conn, dia + timedelta(days=5), 4)
    assert _por_dia(conn, dia) == {0: n, 5: 4}


def test_el_albaran_y_su_factura_de_otros_dias_cuentan_una_vez(conn, fuente, reparto):
    _, n, dia = reparto
    albaran = _documento(conn, dia + timedelta(days=2), n)
    factura = _documento(conn, dia + timedelta(days=3), n, tipo="F")
    conn.execute("update documento_compra set factura_id = %s where id = %s", (factura, albaran))
    assert _por_dia(conn, dia) == {2: n}


def test_con_su_albaran_ya_subido_otro_posterior_es_otra_compra(conn, fuente, reparto):
    _, n, dia = reparto
    _documento(conn, dia, n)
    _documento(conn, dia + timedelta(days=4), 5)
    assert _por_dia(conn, dia) == {0: n, 4: 5}


@pytest.mark.parametrize("dias", [0, 3])
def test_un_abono_resta_pero_no_hace_las_veces_del_albaran(conn, fuente, reparto, dias):
    _, n, dia = reparto
    _documento(conn, dia + timedelta(days=dias), -5, tipo="F")
    assert sum(_por_dia(conn, dia).values()) == n - 5
    assert fuente.recepciones()[0].segun_documento is None


def test_el_documento_es_del_pedido_mas_cercano(conn, fuente, reparto):
    pid, n, dia = reparto
    otro = conn.execute(
        "insert into pedido (proveedor_id, fecha, fecha_entrega_prevista, estado, importe_estimado, es_simulado) "
        "select proveedor_id, fecha, %s, 'correo_aprobado', importe_estimado, false from pedido where id = %s "
        "returning id", (dia + timedelta(days=4), pid)).fetchone()["id"]
    d = _documento(conn, dia + timedelta(days=6), n)
    suyos = conn.execute("select pedido_id from pedido_documento where documento_id = %s", (d,)).fetchall()
    assert suyos == []                                      # el segundo no tiene líneas y para el primero queda lejos
    conn.execute("insert into pedido_linea (pedido_id, producto_id, producto_proveedor_id, cantidad, unidad_compra, "
                 "precio_estimado) select %s, producto_id, producto_proveedor_id, cantidad, unidad_compra, "
                 "precio_estimado from pedido_linea where pedido_id = %s", (otro, pid))
    suyos = conn.execute("select pedido_id from pedido_documento where documento_id = %s", (d,)).fetchall()
    assert [r["pedido_id"] for r in suyos] == [otro]


def test_si_llego_menos_se_resta_el_dia_del_albaran(conn, fuente, reparto):
    pid, n, dia = reparto
    fuente.recibir(pid, {"aguacate": 2})
    _documento(conn, dia + timedelta(days=3), n)
    assert _por_dia(conn, dia) == {3: 2}


def test_si_viene_otro_dia_cuenta_como_de_camino(conn, fuente, reparto):
    pid, n, dia = reparto
    lunes = dia + timedelta(days=3)
    fuente.retrasar(pid, lunes)
    assert _recibido(conn, dia) == 0 and fuente.recepciones() == []
    assert fuente.estado.en_camino["aguacate"] == [(lunes, n * 1000)]
    fuente.hoy = lunes
    fuente.recargar()
    assert fuente.recepciones()[0].dia == lunes and _recibido(conn, lunes) == n


def test_el_pedido_urgente_pasa_por_las_dos_aprobaciones(conn, fuente, reparto):
    pid, _, dia = reparto
    fuente.recibir(pid, {})
    r, = fuente.recepciones()
    urgente = proponer_urgente(fuente.estado, r, fuente.unidades)
    assert urgente.entrega.real == dia + timedelta(days=1) and urgente.repone == (pid, dia)
    formatos = {x.producto: x.formatos + 1 for x in urgente.lineas}
    nuevo = fuente.aprobar(fuente.estado, urgente, formatos)
    guardado = fuente.pedido(HUERTA, urgente.entrega.real)
    assert (guardado.id, guardado.repone) == (nuevo, dia)
    mensaje = fuente.redactar(guardado)
    assert mensaje.asunto.startswith("Pedido urgente") and "no nos llegó" in mensaje.cuerpo
    with pytest.raises(EnvioNoPermitido):                   # primero la aprobación, después corregir lo que llegó
        fuente.corregir_recepcion(pid)
    with pytest.raises(EnvioNoPermitido):
        fuente.marcar_enviado(nuevo)
