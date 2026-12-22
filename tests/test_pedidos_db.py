"""Pedidos y existencias contra un Postgres real. Se salta sin COMANDA_TEST_DATABASE_URL (borra la base)."""

import os
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from comanda.compras import repositorio as repo
from comanda.compras.agente import TOPE_DIA_USD, Entendido, entender
from comanda.compras.mensaje import EnvioNoPermitido, Trato
from comanda.compras.propuesta import proponer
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
        c.execute("drop table dia_especial, existencia_confirmada; drop index pedido_vivo_unico")
        c.execute("alter table producto drop vida_util_dias, drop maximo_almacen, drop consumo_semana, "
                  "drop coste_de_faltar, drop peso_pieza")
        c.execute("alter table pedido_linea drop producto_proveedor_id, drop cantidad_propuesta, drop motivo")
        c.execute("drop table mensaje, pedido_decision, ajuste_producto; "
                  "drop trigger pedido_enviado_con_mensaje on pedido; "
                  "drop function exigir_dos_aprobaciones, exigir_mensaje_enviado, huella_pedido")
        c.execute("drop table apunte, nota_agente, revision")
        c.execute("alter table proveedor drop contacto, drop saludo, drop despedida, drop texto_fijo, "
                  "drop textos_vistos")
        for _ in range(2):
            for m in ("008_pedidos.sql", "009_mensajes.sql", "010_textos_del_mensaje.sql",
                      "011_notas_del_agente.sql", "013_revision.sql", "014_peso_pieza.sql"):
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
    repo.guardar_dia_especial(conn, lunes, "festivo", "Fiesta local")
    fuente.recargar()
    assert _propuesta(fuente).siguiente.real == lunes + timedelta(days=2)
    repo.borrar_dia_especial(conn, lunes)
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
