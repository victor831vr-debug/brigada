"""El simulador de compras: que cuadre, que sea repetible y que nadie vea lo que no debe."""

from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from comanda.compras.escenario import calcular_entregas, cargar_escenario, cargar_parametros
from comanda.compras.existencias import Almacen, ConsumoPrevisto, ExistenciaEstimada
from comanda.compras.formas import (
    DemandaConocida,
    Dia,
    Encargado,
    EncargadoCuidadoso,
    Repetir,
    Situacion,
    VistaNoPermitida,
)
from comanda.compras.medicion import costes, error_por_dias, intervalo
from comanda.compras.simulador import FORMAS, ajustar_pedido, simular


@pytest.fixture(scope="module")
def escenario():
    return cargar_escenario()


@pytest.fixture(scope="module")
def resultados(escenario):
    return {f: simular(escenario, f) for f in FORMAS}


def _situacion(escenario, forma, llega, *, proveedor="HVC", almacen=None, diario=(), pensados=None):
    entregas = escenario.entregas[proveedor]
    i = next(i for i, e in enumerate(entregas) if e.real == llega)
    consumo = ConsumoPrevisto(escenario)
    return Situacion(escenario, llega - timedelta(days=1), proveedor, entregas[i], entregas[i + 1], list(diario),
                     pensados or {}, ExistenciaEstimada(escenario, consumo), consumo, defaultdict(list),
                     almacen or Almacen(escenario.productos), forma.permisos)


# --- El año -----------------------------------------------------------------------------------

def test_el_mismo_ano_da_siempre_el_mismo_resultado(resultados):
    for forma in FORMAS:
        otra = simular(cargar_escenario(), forma)
        assert otra.diario == resultados[forma].diario
        assert otra.errores == resultados[forma].errores
        assert otra.valor_final == resultados[forma].valor_final


def test_todas_las_formas_parten_del_mismo_almacen_y_ven_la_misma_demanda(escenario, resultados):
    previos = {f: [d for d in r.diario if d.fecha < escenario.inicio_medido] for f, r in resultados.items()}
    assert len(previos["encargado"]) == 56
    for forma in FORMAS:
        assert previos[forma] == previos["encargado"]
        assert resultados[forma].valor_inicial == resultados["encargado"].valor_inicial
        assert len(resultados[forma].medido) == 364


@pytest.mark.parametrize("forma", FORMAS)
def test_lo_comprado_se_gasta_se_tira_o_sigue_en_el_almacen(resultados, forma):
    r = resultados[forma]
    c = costes(r)
    assert c.compras.sum() == pytest.approx(
        c.consumido.sum() + c.tirado.sum() + r.valor_final - r.valor_inicial, abs=1e-6)


@pytest.mark.parametrize("forma", FORMAS)
def test_nunca_hay_mas_de_lo_que_cabe_ni_menos_de_cero(escenario, resultados, forma):
    for e in resultados[forma].errores:
        assert 0 <= e.real <= escenario.productos[e.producto].maximo


@pytest.mark.parametrize("forma", FORMAS)
def test_solo_llega_genero_los_dias_de_reparto(escenario, resultados, forma):
    dias = {c: {e.real for e in entregas} for c, entregas in escenario.entregas.items()}
    for d in resultados[forma].diario:
        for p, cantidad in d.recibido.items():
            assert d.fecha in dias[escenario.productos[p].proveedor]
            assert cantidad % escenario.productos[p].formato == 0


@pytest.mark.parametrize("forma", FORMAS)
def test_lo_servido_mas_lo_que_falta_es_lo_que_se_pidio(escenario, resultados, forma):
    for d in resultados[forma].diario:
        servido = {p: n - d.faltan.get(p, 0) for p, n in escenario.demanda[d.fecha].items()}
        assert min(servido.values()) >= 0
        gasto = {p: c for p, c in escenario.gasto(servido).items() if c}
        assert gasto == {p: c for p, c in d.gastado.items() if c}


def test_saber_la_demanda_cuesta_menos_que_cualquier_referencia(resultados):
    total = {f: costes(r).total.sum() for f, r in resultados.items()}
    assert total["demanda conocida"] == min(total.values())
    assert total["encargado cuidadoso"] < total["reglas"] < total["encargado"]


def test_el_conteo_semanal_abarata_el_pedido(resultados):
    p = cargar_parametros()
    p["confirmaciones"] |= {"conteo_semanal": False, "queda_poco": False}
    sin_conteo = simular(cargar_escenario(p), "reglas")
    assert costes(resultados["reglas"]).total.sum() < 0.8 * costes(sin_conteo).total.sum()
    assert max(e.dias_sin_confirmar for e in resultados["reglas"].errores) == 7


def test_preguntar_que_paso_evita_copiar_a_quien_pide_de_mas():
    coste = {}
    for aprender in ("siempre", "preguntando"):
        parametros = {**cargar_parametros(), "correcciones": {"persona": "de más", "aprender": aprender}}
        coste[aprender] = costes(simular(cargar_escenario(parametros), "reglas")).total.sum()
    assert coste["preguntando"] < 0.9 * coste["siempre"]


def test_los_pedidos_llegan_al_minimo_del_proveedor(escenario, resultados):
    for r in resultados.values():
        for d in r.diario:
            importe = defaultdict(float)
            for p, c in d.recibido.items():
                importe[escenario.productos[p].proveedor] += c * escenario.productos[p].coste
            for proveedor, euros in importe.items():
                assert euros >= escenario.proveedores[proveedor].pedido_minimo - 1e-6


# --- Calendario y demanda ----------------------------------------------------------------------

def test_en_festivo_no_hay_reparto_y_quien_viene_un_dia_pasa_al_siguiente(escenario):
    cal = escenario.calendario
    dias = [date(2025, 12, 1) + timedelta(days=i) for i in range(45)]
    huerta = {e.real for e in calcular_entregas(("lunes", "miércoles", "viernes"), dias, cal)}
    assert date(2025, 12, 8) not in huerta and date(2025, 12, 5) in huerta and date(2025, 12, 10) in huerta
    cafe = {e.prevista: e.real for e in calcular_entregas(("jueves",), dias, cal)}
    assert cafe[date(2025, 12, 25)] == date(2025, 12, 26)
    assert cafe[date(2025, 12, 18)] == date(2025, 12, 18)


def test_cerrado_no_vende_y_un_grupo_suma_sus_raciones(escenario):
    assert sum(escenario.demanda[date(2025, 12, 25)].values()) == 0
    grupo = escenario.calendario.grupos[date(2026, 5, 9)]
    assert escenario.gasto_extra(date(2026, 5, 9))["aguacate"] == 30 * 120
    sin_grupos = replace(escenario.calendario, grupos={})
    otro = cargar_escenario(calendario=sin_grupos)
    antes = otro.demanda[date(2026, 5, 9)][grupo.plato]
    assert escenario.demanda[date(2026, 5, 9)][grupo.plato] == antes + 30


def test_el_fin_de_semana_vende_1_75_veces_un_laborable(escenario):
    ventas = {t: [sum(escenario.demanda[d].values()) for d in escenario.fechas if escenario.calendario.tipo(d) == t]
              for t in ("laborable", "fin_de_semana")}
    assert np.mean(ventas["fin_de_semana"]) / np.mean(ventas["laborable"]) == pytest.approx(1.75, rel=0.05)


def test_margen_de_la_tostada_de_aguacate(escenario):
    assert escenario.platos["Tostada de aguacate y huevo"].margen == pytest.approx(8.20, abs=0.01)


# --- Almacén y existencia estimada -------------------------------------------------------------

def test_sale_primero_lo_que_caduca_antes_y_se_tira_al_cerrar_su_ultimo_dia(escenario):
    a = Almacen(escenario.productos)
    lunes = date(2026, 3, 2)
    a.recibir("pan de masa madre", 5000, lunes)                        # vale lunes, martes y miércoles
    a.recibir("pan de masa madre", 4000, lunes + timedelta(days=1))
    assert a.gastar("pan de masa madre", 3000) == 0
    assert a.tirar_caducado(lunes + timedelta(days=1)) == {}
    assert a.tirar_caducado(lunes + timedelta(days=2)) == {"pan de masa madre": 2000}
    assert a.total("pan de masa madre") == 4000
    assert a.gastar("pan de masa madre", 5000) == 1000


def test_lo_que_faltara_cuenta_lo_que_caduca_por_el_camino(escenario):
    a = Almacen(escenario.productos)
    lunes = date(2026, 3, 2)
    a.recibir("pan de masa madre", 10_000, lunes)
    dias = [(lunes + timedelta(days=i), 2000) for i in range(5)]
    assert a.faltara("pan de masa madre", dias) == 4000
    assert a.total("pan de masa madre") == 10_000


def test_existencia_estimada_es_confirmado_mas_recibido_menos_previsto(escenario):
    e = ExistenciaEstimada(escenario, ConsumoPrevisto(escenario))
    martes = date(2026, 3, 3)
    e.confirmar("aguacate", 10_000, martes)
    e.almacen.recibir("aguacate", 12_000, martes + timedelta(days=1))
    e.pasar_dia(martes + timedelta(days=1))
    assert e.almacen.total("aguacate") == 10_000 + 12_000 - 4000       # 34 kg/semana son 4 kg un laborable
    assert e.dias_sin_confirmar("aguacate", martes + timedelta(days=1)) == 1
    e.confirmar("aguacate", 15_000, martes + timedelta(days=1))
    assert e.almacen.total("aguacate") == 15_000


def test_consumo_previsto_por_tipo_de_dia(escenario):
    c = ConsumoPrevisto(escenario)
    assert c.del_dia("aguacate", date(2026, 3, 4)) == 4000
    assert c.del_dia("aguacate", date(2026, 3, 7)) == 7000
    assert c.del_dia("aguacate", date(2026, 10, 12)) == 7000           # lunes festivo
    assert c.del_dia("aguacate", date(2025, 12, 25)) == 0
    assert c.del_dia("aguacate", date(2026, 9, 19)) == 7000 + 20 * 120


def test_el_consumo_se_aprende_de_lo_recibido_tras_cuatro_semanas(escenario):
    c = ConsumoPrevisto(escenario)
    semana = [date(2026, 3, 2) + timedelta(days=i) for i in range(7)]
    for _ in range(3):
        c.cerrar_semana({"aguacate": 17_000}, semana)
    assert c.del_dia("aguacate", semana[0]) == 4000
    c.cerrar_semana({"aguacate": 17_000}, semana)
    assert c.del_dia("aguacate", semana[0]) == 2000


def test_se_preguntan_como_mucho_cinco_y_solo_los_que_llevan_mas_de_una_semana(escenario):
    e = ExistenciaEstimada(escenario, ConsumoPrevisto(escenario))
    hoy = date(2026, 3, 20)
    e.confirmado = {p: hoy - timedelta(days=i) for i, p in enumerate(escenario.productos)}
    preguntas = e.por_confirmar(hoy, 5, 7)
    assert preguntas == list(reversed(escenario.productos))[:5]
    e.confirmado = dict.fromkeys(escenario.productos, hoy - timedelta(days=7))
    assert e.por_confirmar(hoy, 5, 7) == []


def test_el_error_de_la_estimacion_crece_con_los_dias_sin_confirmar():
    p = cargar_parametros()
    p["confirmaciones"] |= {"conteo_semanal": False, "queda_poco": False}
    filas = error_por_dias(simular(cargar_escenario(p), "encargado").errores)
    assert [f["dias"] for f in filas][:3] == ["1 a 3", "4 a 7", "8 a 10"]
    assert filas[0]["error_medio"] < filas[1]["error_medio"] < filas[2]["error_medio"]


# --- Las formas de pedir -----------------------------------------------------------------------

def test_nadie_ve_lo_que_no_le_toca(escenario):
    viernes = date(2026, 3, 6)
    with pytest.raises(VistaNoPermitida):
        _ = _situacion(escenario, Repetir(), viernes).almacen
    with pytest.raises(VistaNoPermitida):
        _situacion(escenario, Encargado({}), viernes).demanda_futura(viernes)
    assert _situacion(escenario, DemandaConocida(), viernes).demanda_futura(viernes)["aguacate"] > 0


def test_encargado_repone_hasta_su_nivel_y_suma_el_grupo(escenario):
    a = Almacen(escenario.productos)
    a.recibir("aguacate", 3000, date(2026, 3, 5))
    forma = Encargado(dict.fromkeys(escenario.productos, 21_000))
    assert forma.pedir(_situacion(escenario, forma, date(2026, 3, 6), almacen=a))["aguacate"] == 18
    con_grupo = forma.pedir(_situacion(escenario, forma, date(2026, 9, 18), almacen=a))   # sábado 19, 20 personas
    assert con_grupo["aguacate"] == 21                                                     # 18 + 2,4 kg


def test_encargado_cuidadoso_distingue_el_viernes_y_el_lunes_sin_reparto(escenario):
    por_dia = {k: dict.fromkeys(escenario.productos, 7000 if k >= 5 else 4000) for k in range(7)}
    forma = EncargadoCuidadoso(por_dia, 0.0)
    assert forma.pedir(_situacion(escenario, forma, date(2026, 3, 4)))["aguacate"] == 8    # miércoles y jueves
    assert forma.pedir(_situacion(escenario, forma, date(2026, 3, 6)))["aguacate"] == 18   # viernes a domingo
    assert forma.pedir(_situacion(escenario, forma, date(2026, 10, 9)))["aguacate"] == 26  # el lunes no reparten


def test_repetir_copia_la_semana_anterior_y_sube_uno_si_se_acabo(escenario):
    viernes = date(2026, 3, 6)
    pensados = {("HVC", viernes - timedelta(weeks=1)): dict.fromkeys(escenario.productos, 10)}
    sabado = Dia(viernes - timedelta(days=6), 0, agotados={"aguacate"})
    martes = Dia(viernes - timedelta(days=3), 0, agotados={"tomate"})     # ya era de otro reparto
    pedido = Repetir().pedir(_situacion(escenario, Repetir(), viernes, diario=[sabado, martes], pensados=pensados))
    assert pedido["aguacate"] == 11
    assert pedido["tomate"] == 10


def test_repetir_salta_la_semana_en_que_fue_festivo(escenario):
    lunes = date(2025, 12, 15)                                            # el 8 no hubo reparto
    pensados = {("HVC", date(2025, 12, 1)): dict.fromkeys(escenario.productos, 7)}
    assert Repetir().pedir(_situacion(escenario, Repetir(), lunes, pensados=pensados))["aguacate"] == 7


def test_no_se_pide_lo_que_no_cabe(escenario):
    a = Almacen(escenario.productos)
    a.recibir("aguacate", 20_500, date(2026, 3, 5))
    pedido, completado = ajustar_pedido(escenario, a, "HVC", {"aguacate": 10, "tomate": 30})
    assert pedido == {"aguacate": 4, "tomate": 30}                        # caben 25 kg
    assert not completado


def test_un_pedido_corto_se_completa_con_lo_que_mas_aguanta(escenario):
    a = Almacen(escenario.productos)
    pedido, completado = ajustar_pedido(escenario, a, "HVC", {"aguacate": 5, "naranja": 0, "cebolla": 0})
    assert completado
    assert pedido["cebolla"] == 12 and pedido["aguacate"] == 5            # la cebolla dura más, y llena su hueco
    assert sum(n * escenario.productos[p].precio_formato for p, n in pedido.items()) >= 60


# --- Medición ----------------------------------------------------------------------------------

def test_el_coste_no_suma_las_compras(resultados):
    c = costes(resultados["encargado"])
    assert c.total.sum() == pytest.approx(c.tirado.sum() + c.margen_perdido.sum())


def test_un_plato_que_falta_pierde_la_mitad_de_su_margen(escenario, resultados):
    r = resultados["encargado"]
    esperado = sum(n * escenario.platos[p].margen for d in r.medido for p, n in d.faltan.items()) / 2
    assert costes(r).margen_perdido.sum() == pytest.approx(esperado)


def test_intervalo_repetible_y_alrededor_del_total():
    semanal = np.random.default_rng(1).normal(100, 20, 52)
    bajo, alto = intervalo(semanal, 7)
    assert (bajo, alto) == intervalo(semanal, 7)
    assert bajo < semanal.sum() < alto
    assert intervalo(np.full(52, 3.0), 7) == (156.0, 156.0)
