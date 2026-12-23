"""Albaranes a mano y albarán-factura: la verdad guardada es la del generador."""

from comanda.evaluacion.metricas import cuadra
from comanda.modelos import Verdad
from comanda.sinteticos import albaranes


def test_la_verdad_guardada_es_la_del_generador_y_cuadra():
    verdades = albaranes.construir()
    assert len(verdades) == albaranes.N_A_MANO + albaranes.N_ALB_FACT
    for v in verdades:
        ruta = albaranes.DIR_DOCS / "verdad" / f"{v.id}.json"
        assert Verdad.model_validate_json(ruta.read_text(encoding="utf-8")) == v
        assert (albaranes.DIR_DOCS / v.imagen).exists() and cuadra(v), v.id


def test_el_impreso_a_mano_no_trae_precios_ni_totales():
    for v in albaranes.construir():
        if v.plantilla == "impreso":
            assert v.tipo == "A" and v.total is None
            assert all(ln.precio_unitario is None and ln.importe is None for ln in v.lineas)
