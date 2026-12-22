"""La revisión periódica: cuándo toca, qué se cuenta y qué desvíos se enseñan."""

from datetime import date, timedelta

import pytest

from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia
from comanda.compras.revision import Cifras, Conteo, Revision, desvios, periodos

HOY = date(2026, 3, 5)


@pytest.mark.parametrize(("hace", "cada", "toca"), [(None, 7, True), (6, 7, False), (7, 7, True), (29, 30, False)])
def test_toca_segun_la_frecuencia_elegida(hace, cada, toca):
    ultima = None if hace is None else HOY - timedelta(days=hace)
    assert Revision(HOY, ultima, cada, Cifras(), Cifras(), [], {}).toca is toca


def test_se_compara_con_un_periodo_igual_de_largo():
    assert periodos(HOY, None, 7) == (HOY - timedelta(days=7), HOY - timedelta(days=14))
    assert periodos(HOY, HOY - timedelta(days=10), 7) == (HOY - timedelta(days=10), HOY - timedelta(days=20))


def _conteos(*pares):
    return {"tomate": [Conteo("tomate", contado, estimado) for contado, estimado in pares]}


def test_solo_avisa_de_un_desvio_repetido_hacia_el_mismo_lado():
    assert desvios(_conteos((800, 1000), (700, 1000), (600, 1000)))["tomate"] == pytest.approx(-0.3)
    assert desvios(_conteos((1000, 800), (1000, 600), (1000, 0)))["tomate"] > 0
    assert desvios(_conteos((800, 1000), (700, 1000))) == {}                    # faltan conteos
    assert desvios(_conteos((800, 1000), (1000, 700), (600, 1000))) == {}       # unas veces falta y otras sobra
    assert desvios(_conteos((800, 1000), (900, 1000), (600, 1000))) == {}       # uno casi cuadra
    assert desvios(_conteos((800, 1000), (700, 1000), (600, 1000), (1000, 1000))) == {}     # el último ya cuadra
    assert desvios(_conteos((0, 0), (0, 0), (0, 0))) == {}


def test_la_demo_reune_las_preguntas_y_al_cerrarla_deja_de_tocar():
    demo = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    r = demo.revision()
    assert r.toca and list(r.desvios) == ["aguacate"] and {d.producto for d in r.cambiadas} == {"tomate"}
    assert list(demo.sugerencias()) == ["tomate"] and list(demo.textos_pendientes()) == ["HVC"]
    demo.cerrar_revision(30)
    r = demo.revision()
    assert not r.toca and r.proxima == demo.hoy + timedelta(days=30)
    assert list(demo.sugerencias()) == ["tomate"]        # cerrar no contesta por la persona


def test_contar_dos_veces_el_mismo_dia_es_un_solo_conteo():
    demo = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    creido = demo.estado.hay("aguacate")
    demo.confirmar({"aguacate": creido + 9000}, "conteo")
    demo.confirmar({"aguacate": creido}, "conteo")
    assert demo._conteos["aguacate"][demo.hoy] == Conteo("aguacate", creido, creido)
    assert demo.revision().desvios == {}
