from dataclasses import replace
from datetime import date, timedelta

import pytest

from comanda.compras import dificiles
from comanda.compras.escenario import cargar_escenario, cargar_parametros
from comanda.compras.simulador import simular

NORMAL = dificiles.CASOS[0]


def caso(**cambios):
    return dificiles.Caso("prueba", "", **cambios)


@pytest.fixture(scope="module")
def base():
    return cargar_escenario()


def test_el_caso_normal_es_el_escenario_de_siempre(base):
    e, reparto = dificiles.preparar(NORMAL, cargar_parametros())
    assert reparto is None
    assert e.demanda == base.demanda and e.productos == base.productos


def test_lo_que_falta_llega_despues_y_no_se_pierde_nada():
    _, reparto = dificiles.preparar(caso(faltas=0.5, reposicion=2), cargar_parametros())
    dia, pedido = date(2026, 3, 3), {"huevo": 4, "granola": 2, "azúcar": 3}
    llegadas = reparto("DAC", dia, pedido)
    assert [d for d, _ in llegadas] == [dia, dia + timedelta(days=2)]
    assert {p: sum(c.get(p, 0) for _, c in llegadas) for p in pedido} == pedido
    assert reparto("DAC", dia, pedido) == llegadas      # no depende de cuántas veces se pregunte


def test_con_retraso_llega_un_dia_tarde():
    _, reparto = dificiles.preparar(caso(retrasos=1.0), cargar_parametros())
    assert reparto("DAC", date(2026, 3, 3), {"huevo": 1}) == [(date(2026, 3, 4), {"huevo": 1})]


def test_si_no_llega_nada_no_se_recibe_nada(base):
    r = simular(base, "reglas", reparto=lambda proveedor, dia, pedido: [])
    assert not any(d.recibido for d in r.diario)


def test_dos_llegadas_el_mismo_dia_se_suman(base):
    entero = simular(base, "reglas")
    partido = simular(base, "reglas", reparto=lambda proveedor, dia, pedido: [
        (dia, {p: n // 2 for p, n in pedido.items()}), (dia, {p: n - n // 2 for p, n in pedido.items()})])
    assert [d.recibido for d in partido.diario] == [d.recibido for d in entero.diario]


def test_los_dias_sin_apuntar_venden_mas_y_el_calendario_no_lo_sabe(base):
    e, _ = dificiles.preparar(caso(eventos_sin_apuntar=8), cargar_parametros())
    distintos = [d for d in base.demanda if e.demanda[d] != base.demanda[d]]
    assert len(distintos) == 8
    assert e.calendario == base.calendario
    assert all(sum(e.demanda[d].values()) > 1.5 * sum(base.demanda[d].values()) for d in distintos)


def test_los_festivos_de_mas_quedan_en_el_calendario(base):
    e, _ = dificiles.preparar(caso(festivos_de_mas=8), cargar_parametros())
    assert len(e.calendario.festivos - base.calendario.festivos) == 8


def test_la_subida_de_precios_encarece_la_compra_y_baja_el_margen(base):
    e, _ = dificiles.preparar(caso(subida_precios=0.3), cargar_parametros())
    assert e.productos["huevo"].precio_formato == pytest.approx(1.3 * base.productos["huevo"].precio_formato, abs=0.01)
    assert all(e.platos[n].margen < x.margen for n, x in base.platos.items())


def test_los_anos_nuevos_cubren_todos_los_dias_del_escenario():
    p = cargar_parametros()
    recombinados = dificiles.anos_recombinados(2, p)
    assert recombinados[0] != recombinados[1]
    assert recombinados == dificiles.anos_recombinados(2, p)
    panaderias = dificiles.anos_de_panaderias(p)
    assert len(panaderias) == 9
    for comienzo, variacion in [(p["inicio_serie_publica"], recombinados[0]), *panaderias]:
        e = cargar_escenario({**p, "inicio_serie_publica": comienzo}, variacion=variacion)
        assert len(e.demanda) == len(cargar_escenario().demanda)


def test_el_encargado_al_dia_se_adapta_a_una_bajada(base):
    """Con la mitad de ventas desde el principio de lo medido, tira menos que quien no rehace sus medias."""
    menos = replace(base, demanda={d: raciones if d < base.inicio_medido else {p: n // 2 for p, n in raciones.items()}
                                   for d, raciones in base.demanda.items()})
    tirado = {forma: sum(c * menos.productos[p].coste for d in simular(menos, forma).medido
                         for p, c in d.tirado.items())
              for forma in ("encargado cuidadoso", "encargado al día")}
    assert tirado["encargado al día"] < tirado["encargado cuidadoso"]
