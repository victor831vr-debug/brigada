"""Lo que llegó de cada pedido y el pedido urgente, con el restaurante ficticio y en el simulador."""

from datetime import timedelta

import numpy as np
import pytest

from comanda.compras.apuntes import Apunte, con_apuntes
from comanda.compras.escenario import cargar_escenario
from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia
from comanda.compras.medicion import costes
from comanda.compras.mensaje import EnvioNoPermitido
from comanda.compras.recepcion import Recepcion, en_formatos, proponer_urgente, puede_venir
from comanda.compras.simulador import simular

CAFE = "café en grano"
JUEVES = DIAS_DEMO["Un jueves normal"]
VIERNES = JUEVES + timedelta(days=1)


@pytest.fixture()
def fuente():
    return FuenteFicticia(JUEVES)


def _urgente(f):
    return proponer_urgente(f.estado, f.recepciones()[0], f.unidades)


@pytest.mark.parametrize("cantidad, formato, pedidas, trae", [
    (4.8, 1, 5, 5), (4.4, 1, 5, 4), (0, 1, 5, 0), (30, 15, 3, 2), (28, 15, 3, 1), (99, 1, 5, 5)])
def test_el_peso_no_es_exacto_pero_media_caja_no_es_una_caja(cantidad, formato, pedidas, trae):
    assert en_formatos(cantidad, formato, pedidas) == trae


def test_si_no_llega_nada_se_descuenta_y_se_propone_para_el_primer_dia_posible(fuente):
    r, = fuente.recepciones()
    antes = fuente.estado.hay(CAFE)
    fuente.recibir(r.pedido_id, {})
    assert fuente.estado.hay(CAFE) == antes - r.pedidas[CAFE] * fuente.estado.local.productos[CAFE].formato
    u = _urgente(fuente)
    assert (u.entrega.real, u.repone) == (VIERNES, (r.pedido_id, JUEVES))
    assert [x.producto for x in u.lineas] == [CAFE]
    fuente.corregir_recepcion(r.pedido_id)
    assert fuente.estado.hay(CAFE) == antes


def test_si_con_lo_que_hay_se_llega_no_hay_nada_urgente(fuente):
    r, = fuente.recepciones()
    fuente.recibir(r.pedido_id, {CAFE: r.pedidas[CAFE] - 1})
    fuente.confirmar({CAFE: 15_000}, "correccion")
    assert _urgente(fuente).lineas == ()


def test_si_ese_dia_no_reparte_se_busca_el_siguiente_y_si_vuelve_antes_no_hay_urgente(fuente):
    r, = fuente.recepciones()
    fuente.recibir(r.pedido_id, {})
    sabado = VIERNES + timedelta(days=1)
    avisado = con_apuntes(fuente.estado, [Apunte("sin_reparto", "mañana no viene", proveedor="TCN", fecha=VIERNES)])
    assert puede_venir(avisado, "TCN") == sabado
    assert proponer_urgente(avisado, fuente.recepciones()[0], fuente.unidades).entrega.real == sabado
    huerta = Recepcion(1, "HVC", JUEVES, {"tomate": 2}, {"tomate": "kg"}, llegaron={})
    assert proponer_urgente(fuente.estado, huerta, fuente.unidades) is None       # ya viene el viernes


def test_si_lo_traen_otro_dia_cuenta_como_de_camino(fuente):
    r, = fuente.recepciones()
    fuente.retrasar(r.pedido_id, VIERNES)
    assert fuente.recepciones() == []
    assert (VIERNES, r.pedidas[CAFE] * fuente.estado.local.productos[CAFE].formato) in fuente.estado.en_camino[CAFE]


def test_no_se_corrige_lo_que_llego_con_un_urgente_aprobado(fuente):
    r, = fuente.recepciones()
    fuente.recibir(r.pedido_id, {})
    u = _urgente(fuente)
    pid = fuente.aprobar(fuente.estado, u, {x.producto: x.formatos for x in u.lineas})
    pedido = fuente.pedido("TCN", VIERNES)
    mensaje = fuente.redactar(pedido)
    assert mensaje.asunto.startswith("Pedido urgente") and "jueves" in mensaje.cuerpo
    with pytest.raises(EnvioNoPermitido):
        fuente.corregir_recepcion(r.pedido_id)
    fuente.anular(pid)
    fuente.corregir_recepcion(r.pedido_id)
    assert fuente.recepciones()[0].llegaron is None


def test_en_el_simulador_reponer_lo_que_no_llega_cuesta_menos():
    def falla_uno_de_cada_diez():
        azar = np.random.default_rng(3)
        return lambda proveedor, dia, pedido: [(dia, {p: n for p, n in pedido.items() if azar.random() >= 0.1})]

    escenario = cargar_escenario()
    sin, con = (simular(escenario, "reglas", reparto=falla_uno_de_cada_diez(), urgentes=u) for u in (0.0, 1.0))
    assert sin.urgentes == 0 < con.urgentes
    assert costes(con).total.sum() < costes(sin).total.sum()
