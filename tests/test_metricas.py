from comanda.evaluacion.metricas import comparar, emparejar, igual, normalizar
from comanda.modelos import DocumentoLeido, LineaLeida, Verdad


def _verdad() -> Verdad:
    return Verdad(
        id="x", imagen="x.jpg", plantilla="clasica", variante="limpia", tipo="F",
        proveedor_nombre="Huerta Valle Claro S.L.", proveedor_cif="B00000101",
        numero="HV/2026/1", fecha="2026-11-06", fecha_vencimiento="2026-12-06",
        base_imponible=10.5, total_iva=0.42, total=10.92,
        lineas=[
            LineaLeida(descripcion="TOMATE RAMA", cantidad=2, unidad="kg", precio_unitario=2.1,
                       iva_pct=4, importe=4.2),
            LineaLeida(descripcion="LIMON", cantidad=3, unidad="kg", precio_unitario=2.1,
                       iva_pct=4, importe=6.3),
        ],
    )


def _leido(v: Verdad) -> DocumentoLeido:
    return DocumentoLeido.model_validate(v.model_dump(exclude={"id", "imagen", "plantilla",
                                                               "variante", "es_simulado"}))


def test_lectura_perfecta():
    v = _verdad()
    r = comparar(v, _leido(v))
    assert r.perfecto and r.cuadra
    assert r.campos_total == 10 + 2 * 8


def test_normalizacion_de_textos_y_unidades():
    assert normalizar("Limón, S.L.") == "limonsl"
    assert igual("unidad", "kg", "Kilos")
    assert igual("descuento_pct", None, 0)
    assert not igual("fecha_vencimiento", None, "2026-12-01")  # inventar un dato es fallo


def test_errores_y_lineas_perdidas():
    v = _verdad()
    leido = _leido(v)
    leido.lineas[0].precio_unitario = 2.2
    leido.lineas.pop()
    r = comparar(v, leido)
    assert not r.perfecto
    assert r.lineas_encontradas == 1
    assert r.aciertos["linea.precio_unitario"] == 0
    assert r.cuadra is False  # el precio cambiado ya no cuadra con el importe


def test_sin_lectura_todo_falla():
    r = comparar(_verdad(), None)
    assert r.campos_ok == 0


def test_emparejado_ignora_el_orden():
    v = _verdad()
    leido = _leido(v)
    leido.lineas.reverse()
    assert emparejar(v.lineas, leido.lineas) == [(0, 1), (1, 0)]
