"""La verdad etiquetada tiene que ser coherente: si falla aquí, la evaluación no vale."""

import json

import pytest

from comanda.evaluacion.metricas import cuadra
from comanda.modelos import Verdad
from comanda.sinteticos import facturas, maestros

DIR = maestros.DIR_SINTETICOS / "documentos"


@pytest.fixture(scope="module")
def verdades() -> dict[str, Verdad]:
    return {
        p.stem: Verdad.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted((DIR / "verdad").glob("*.json"))
    }


def test_hay_20_documentos_con_imagen(verdades):
    assert len(verdades) == 20
    assert sum(v.tipo == "F" for v in verdades.values()) == 12
    for v in verdades.values():
        assert (DIR / v.imagen).exists(), v.imagen
        assert v.es_simulado


def test_la_verdad_guardada_coincide_con_el_generador(verdades):
    generadas = facturas.construir_verdades()
    for id_, v in verdades.items():
        assert json.loads(generadas[id_].model_dump_json()) == json.loads(v.model_dump_json())


def test_cada_documento_cuadra(verdades):
    for v in verdades.values():
        assert cuadra(v), v.id


def test_facturas_mensuales_suman_sus_albaranes(verdades):
    por_numero = {(v.proveedor_nombre, v.numero): v for v in verdades.values()}
    mensuales = [v for v in verdades.values() if v.albaranes_referenciados]
    assert len(mensuales) == 2
    for f in mensuales:
        albaranes = [por_numero[(f.proveedor_nombre, n)] for n in f.albaranes_referenciados]
        cant_f, cant_a = {}, {}
        for ln in f.lineas:
            cant_f[ln.descripcion] = cant_f.get(ln.descripcion, 0) + ln.cantidad
        for a in albaranes:
            for ln in a.lineas:
                cant_a[ln.descripcion] = cant_a.get(ln.descripcion, 0) + ln.cantidad
        assert cant_f == cant_a, f.numero
        if all(a.base_imponible is not None for a in albaranes):
            assert abs(sum(a.base_imponible for a in albaranes) - f.base_imponible) < 0.01


def test_todas_las_lineas_estan_en_el_catalogo(verdades):
    nombres = {a.nombre_en_documento for a in maestros.catalogo()}
    for v in verdades.values():
        for ln in v.lineas:
            assert ln.descripcion in nombres


def test_hay_subidas_de_precio_para_el_caso_2(verdades):
    precios = {}
    for v in verdades.values():
        for ln in v.lineas:
            if ln.descripcion == "AGUACATE HASS CAL.18":
                precios[v.fecha] = ln.precio_unitario
    assert precios[min(precios)] < precios[max(precios)]


def test_recetas():
    recetas = maestros.recetas()
    productos = maestros.productos()
    assert len(recetas) == 10
    for r in recetas:
        assert r["ingredientes"], r["nombre"]
        for i in r["ingredientes"]:
            assert i["producto"] in productos, i["producto"]
            assert i["unidad"] in ("g", "ml", "ud")
            base = productos[i["producto"]].unidad_base
            assert {"kg": "g", "l": "ml", "ud": "ud"}[base] == i["unidad"], (r["nombre"], i)
