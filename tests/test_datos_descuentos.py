"""Los documentos con descuento en euros tienen que cuadrar por el neto."""

from comanda.evaluacion.metricas import cuadra
from comanda.modelos import Verdad
from comanda.sinteticos import descuentos


def test_la_verdad_guardada_es_la_del_generador_y_cuadra():
    generadas = [v for v, _ in descuentos.construir()]
    for v in generadas:
        ruta = descuentos.DIR_DOCS / "verdad" / f"{v.id}.json"
        assert Verdad.model_validate_json(ruta.read_text(encoding="utf-8")) == v
        assert (descuentos.DIR_DOCS / v.imagen).exists() and cuadra(v), v.id
    assert len(generadas) == descuentos.N_DOCUMENTOS


def test_el_descuento_nunca_es_negativo():
    assert all(d > 0 for _, filas in descuentos.construir() for _, _, d, _ in filas)
