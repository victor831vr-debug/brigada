"""El conjunto difícil tiene que ser coherente: si falla aquí, la medición no vale."""

import json
from collections import Counter

from PIL import Image

from comanda.evaluacion.metricas import comparar, cuadra
from comanda.evaluacion.simulado import ClienteSimulado
from comanda.lector.extraer import leer_documento
from comanda.modelos import DocumentoLeido, Verdad
from comanda.sinteticos import dificiles

DIR = dificiles.DIR_DOCS


def _verdades() -> list[Verdad]:
    return [Verdad.model_validate_json(p.read_text(encoding="utf-8"))
            for p in sorted((DIR / "verdad").glob("*.json"))]


def test_40_documentos_con_sus_fotos():
    verdades = _verdades()
    assert Counter(v.variante for v in verdades) == {d: dificiles.POR_DIFICULTAD for d in dificiles.DIFICULTADES}
    for v in verdades:
        for foto in (v.imagen, *v.paginas):
            with Image.open(DIR / foto) as im:
                assert max(im.size) <= dificiles.LADO_MAX, foto
        assert bool(v.paginas) == (v.variante == "varias_paginas"), v.id


def test_la_verdad_guardada_coincide_con_el_generador():
    generadas = {d.verdad.id: d.verdad for d in dificiles.construir()}
    verdades = _verdades()
    assert len(verdades) == len(generadas)
    for v in verdades:
        assert json.loads(generadas[v.id].model_dump_json()) == json.loads(v.model_dump_json()), v.id


def test_cada_documento_cuadra_y_una_lectura_exacta_puntua_el_maximo():
    for v in _verdades():
        assert cuadra(v), v.id
        leido = DocumentoLeido.model_validate(v.model_dump())
        assert comparar(v, leido).perfecto, v.id
        if v.albaranes_referenciados:
            assert {ln.albaran_numero for ln in v.lineas} == set(v.albaranes_referenciados), v.id


def test_la_verdad_no_pide_totales_que_la_foto_no_trae():
    for v in _verdades():
        if v.tipo == "A" and v.plantilla in ("clasica", "ticket"):
            assert v.base_imponible is None, v.id


def test_un_documento_de_varias_paginas_se_lee_como_uno():
    v = next(v for v in _verdades() if v.paginas)
    cliente = ClienteSimulado([v], DIR, prob_error={"claude-haiku-5-5": 0.0})
    lectura = leer_documento([DIR / f for f in (v.imagen, *v.paginas)], "claude-haiku-5-5", cliente)
    assert lectura.error is None
    assert comparar(v, lectura.documento).perfecto
