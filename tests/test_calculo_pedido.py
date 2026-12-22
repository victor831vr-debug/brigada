"""El cálculo del pedido, la existencia reconstruida y la propuesta que ve la persona."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from comanda.compras.calculo import Datos, calcular, cobertura, colchon, tope
from comanda.compras.escenario import Calendario, Local, ProductoCompra
from comanda.compras.estado import Movimiento, reconstruir
from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia
from comanda.compras.propuesta import (
    borrador,
    cambios_de_proveedor,
    compra,
    por_confirmar,
    proponer,
)

PESOS = {"laborable": 1.0, "fin_de_semana": 1.75, "festivo": 1.75}


def aguacate(consumos, **cambios) -> Datos:
    """Jueves al cierre, quedan 3 kg, la huerta reparte el viernes y caben 25 kg. El colchón sale en 3 kg."""
    base = Datos(formato=1000, precio_formato=4.20, maximo=25_000, lotes=[(3, 3000)], consumos=consumos, vida_util=5,
                 dias_hasta_la_segunda=5, gasto_diario=4000, dias_sin_confirmar=0, coste_de_faltar=0.0342,
                 pedidos_por_dia=[6000] * 8)
    sin_ajustar = calcular(replace(base, **cambios))
    return replace(base, variabilidad=0.3 * 3000 / sin_ajustar.colchon, **cambios)


# --- Los tres casos del documento de diseño ----------------------------------------------------

def test_semana_normal_pide_18_kg():
    c = calcular(aguacate([4000, 7000, 7000]))
    assert (c.colchon, c.formatos, c.importe) == (3000, 18, 75.60)
    assert c.avisos == () and c.faltaran == 0


def test_grupo_de_20_el_sabado_pide_20_kg():
    c = calcular(aguacate([4000, 8400, 7000]))
    assert (c.formatos, c.importe) == (20, 84.00)


def test_lunes_festivo_sin_reparto_llena_el_almacen_y_avisa_de_lo_que_faltara():
    c = calcular(aguacate([4000, 7000, 7000, 7000, 4000], lotes=[(5, 3000)]))
    assert (c.formatos, c.importe) == (22, 92.40)
    assert "no_cabe" in c.avisos and c.faltaran == 4000


# --- Piezas del cálculo ------------------------------------------------------------------------

def test_cobertura_es_lo_que_cuesta_faltar_frente_a_faltar_y_tirar():
    assert cobertura(4.10, 0.50, True) == pytest.approx(0.891, abs=0.001)
    assert cobertura(4.10, 0.50, False) == 0.98                    # si lo que sobra sirve, casi nunca conviene faltar
    assert cobertura(0.0, 0.50, True) == 0.5


def test_el_colchon_crece_con_los_dias_sin_confirmar():
    tramos = [colchon(0.9, 0.3, [4000, 4000], 4000, n) for n in (0, 3, 7)]
    assert tramos[0] < tramos[1] < tramos[2]


def test_no_se_piden_mas_dias_de_los_que_aguanta():
    c = calcular(aguacate([4000] * 5, vida_util=2, lotes=[]))
    assert c.cantidad < 4000 * 5 and "no_aguanta" in c.avisos
    assert c.faltaran == 4000 * 3


def test_lo_que_caduca_antes_de_usarse_no_cuenta():
    fresco = calcular(aguacate([4000, 4000], lotes=[(2, 6000)]))
    viejo = calcular(aguacate([4000, 4000], lotes=[(1, 6000)]))
    assert viejo.formatos == fresco.formatos + 2 and viejo.caduca == 2000


def test_lo_que_ya_viene_de_camino_se_descuenta():
    assert calcular(aguacate([4000, 7000, 7000], en_camino=5000)).formatos == 13


def test_lo_que_se_gasta_antes_de_que_llegue_se_descuenta_de_lo_que_hay():
    assert calcular(aguacate([4000, 7000, 7000], antes_de_llegar=2000)).formatos == 20


def test_tope_sale_de_la_mediana_de_los_ultimos_ocho_pedidos():
    assert tope([6000] * 7 + [60_000], 3, 4000, 1000) == 27_000    # un pedido raro no lo mueve
    assert tope([50_000] * 5 + [6000] * 8, 3, 4000, 1000) == 27_000
    assert tope([6000] * 3, 3, 4000, 1000) == 18_000               # con pocos pedidos, el gasto previsto
    assert tope([], 3, 0, 1000) == 1000                            # sin nada, un formato
    c = calcular(aguacate([4000, 7000, 7000], pedidos_por_dia=[2000] * 8))
    assert "pasa_del_tope" in c.avisos


# --- Reconstruir lo que hay desde los documentos -----------------------------------------------

class Reparte:
    def __init__(self, nombre, dias, minimo=0.0):
        self.nombre, self.dias_reparto, self.pedido_minimo = nombre, dias, minimo


LUNES = date(2026, 3, 2)


@pytest.fixture()
def local():
    productos = {"aguacate": ProductoCompra("aguacate", "Huerta", 1000, 4.2, 10, 60_000, 34_000)}
    return Local(productos, {"Huerta": Reparte("Huerta", ("lunes", "miércoles", "viernes")),
                             "Almacén": Reparte("Almacén", ("martes",))},
                 Calendario(frozenset(), frozenset(), {}, PESOS), {"aguacate": 0.034},
                 [LUNES + timedelta(days=i) for i in range(90)])


def test_reconstruir_suma_lo_recibido_resta_lo_previsto_y_manda_la_persona(local):
    movimientos = [Movimiento(LUNES, "aguacate", 20_000)]
    assert reconstruir(local, movimientos, LUNES, 0.3).hay("aguacate") == 16_000
    martes = LUNES + timedelta(days=1)
    assert reconstruir(local, movimientos, martes, 0.3).hay("aguacate") == 12_000
    corregido = reconstruir(local, [*movimientos, Movimiento(martes, "aguacate", 5000, "queda_poco")], martes, 0.3)
    assert corregido.hay("aguacate") == 5000 and corregido.dias_sin_confirmar("aguacate") == 0


def test_dos_conteos_seguidos_ensenan_cuanto_se_gasta_de_verdad(local):
    """Se reciben 34 kg por semana y se gastan 25: sin contar no se nota; contando, sí."""
    recibido = [Movimiento(LUNES + timedelta(weeks=s), "aguacate", 34_000) for s in range(6)]
    domingos = [LUNES + timedelta(weeks=s, days=6) for s in range(6)]
    conteos = [Movimiento(d, "aguacate", 9000 * (s + 1), "conteo") for s, d in enumerate(domingos)]
    sin_contar = reconstruir(local, recibido, domingos[-1], 0.3)
    contando = reconstruir(local, recibido + conteos, domingos[-1], 0.3)
    assert sin_contar.consumo.laborable("aguacate") == pytest.approx(4000)
    assert contando.consumo.laborable("aguacate") < 0.8 * 4000


def test_un_dia_especial_sube_el_consumo_previsto(local):
    sabado = LUNES + timedelta(days=5)
    con_grupo = replace(local, calendario=replace(local.calendario, extra={sabado: 0.2}))
    estado = reconstruir(con_grupo, [Movimiento(LUNES, "aguacate", 20_000)], LUNES, 0.3)
    assert estado.consumo.del_dia("aguacate", sabado) == 8400


# --- La propuesta ------------------------------------------------------------------------------

def test_cada_producto_del_proveedor_sale_pedido_o_con_su_motivo():
    f = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    p = proponer(f.estado, "HVC", f.unidades)
    todos = {x for x, y in f.estado.local.productos.items() if y.proveedor == "HVC"}
    assert {x.producto for x in (*p.lineas, *p.sin_pedir)} == todos
    assert all(x.motivo for x in (*p.lineas, *p.sin_pedir))
    assert p.entrega.real == f.hoy + timedelta(days=1)


def test_el_lunes_festivo_adelanta_el_pedido():
    f = FuenteFicticia(DIAS_DEMO["El lunes es festivo y no hay reparto"])
    p = proponer(f.estado, "HVC", f.unidades)
    assert p.siguiente.real == date(2026, 10, 14)
    linea = next(x for x in p.lineas if x.producto == "aguacate")
    assert "no_cabe" in linea.calculo.avisos and "Pueden faltar" in linea.motivo


def test_queda_poco_sube_el_pedido_y_lo_ya_aprobado_no_se_repite():
    f = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    antes = {x.producto: x.formatos for x in proponer(f.estado, "DAC", f.unidades).lineas}
    f.confirmar({"huevo": 0}, "queda_poco")
    p = proponer(f.estado, "DAC", f.unidades)
    despues = {x.producto: x.formatos for x in p.lineas}
    assert despues["huevo"] > antes["huevo"]
    f.aprobar(f.estado, p, despues)
    assert proponer(f.estado, "DAC", f.unidades).lineas == ()
    f.anular(f.pedido("DAC", p.entrega.real).id)
    assert {x.producto: x.formatos for x in proponer(f.estado, "DAC", f.unidades).lineas} == despues


def test_dos_demos_no_comparten_correcciones():
    una, otra = (FuenteFicticia(DIAS_DEMO["Un jueves normal"]) for _ in range(2))
    antes = otra.estado.hay("aguacate")
    una.confirmar({"aguacate": 0}, "correccion")
    assert una.estado.hay("aguacate") == 0 and otra.estado.hay("aguacate") == antes


def test_se_pregunta_por_cinco_como_mucho_y_no_por_lo_recien_confirmado():
    f = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    propuestas = [proponer(f.estado, "HVC", f.unidades), proponer(f.estado, "LMA", f.unidades)]
    dudosos = por_confirmar(f.estado, propuestas)
    assert len(dudosos) == 5
    f.confirmar({dudosos[0]: f.estado.hay(dudosos[0])}, "correccion")
    assert dudosos[0] not in por_confirmar(f.estado, propuestas_de(f))


def propuestas_de(f):
    return [proponer(f.estado, c, f.unidades) for c in ("HVC", "LMA")]


@pytest.mark.parametrize(("precio", "sale"), [(3.00, True), (4.10, False)])
def test_otro_proveedor_solo_si_ahorra_y_llega_a_tiempo(local, precio, sale):
    domingo = LUNES + timedelta(days=6)
    estado = reconstruir(local, [Movimiento(domingo, "aguacate", 9000, "conteo")], domingo, 0.3)
    p = proponer(estado, "Huerta", {"aguacate": "kg"})
    otro = replace(local.productos["aguacate"], proveedor="Almacén", precio_formato=precio)
    cambios = cambios_de_proveedor(estado, p, {"aguacate": [otro]})
    assert bool(cambios) is sale
    vacio = reconstruir(local, [Movimiento(domingo, "aguacate", 0, "conteo")], domingo, 0.3)
    assert cambios_de_proveedor(vacio, proponer(vacio, "Huerta", {"aguacate": "kg"}), {"aguacate": [otro]}) == []


def test_textos_de_compra_y_borrador():
    assert compra(18, "kg", 1000, "kg") == "18 kg"
    assert compra(5, "caja", 15_000, "kg") == "5 cajas de 15 kg"
    assert compra(36, "ud", 125, "kg") == "36 ud de 125 g"
    assert compra(1, "docena", 12_000, "ud") == "1 docena"
    texto = borrador("Huerta", date(2026, 3, 6), [("AGUACATE HASS", 18, "kg")])
    assert "viernes 6 de marzo" in texto and "- 18 kg · AGUACATE HASS" in texto
