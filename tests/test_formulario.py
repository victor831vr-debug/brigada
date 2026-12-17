from decimal import Decimal

from comanda.captura.formulario import filas_desde_db, lineas_desde_filas


def test_filas_vacias_se_descartan_y_nan_es_none():
    nan = float("nan")
    filas = [
        {"descripcion": "Tomate", "cantidad": 2.0, "unidad": "kg", "precio_unitario": nan, "importe": None},
        {"descripcion": "", "cantidad": nan, "unidad": None},
    ]
    lineas, avisos = lineas_desde_filas(filas)
    assert [ln.descripcion for ln in lineas] == ["Tomate"] and lineas[0].precio_unitario is None
    assert avisos == []


def test_falta_cantidad_o_descripcion_son_errores():
    _, avisos = lineas_desde_filas([{"descripcion": "Leche", "cantidad": None},
                                    {"descripcion": "", "cantidad": 3}])
    assert [a.nivel for a in avisos] == ["error", "error"]


def test_decimal_de_postgres_pasa_a_float():
    fila = filas_desde_db([{"descripcion_original": "Leche", "cantidad": Decimal("3.000"), "unidad": "l",
                            "precio_unitario": Decimal("0.9500"), "descuento_pct": Decimal("0.00"),
                            "iva_pct": Decimal("10.0"), "importe": Decimal("2.85"), "albaran_numero": None}])[0]
    assert fila["cantidad"] == 3.0 and fila["descuento_pct"] is None and isinstance(fila["importe"], float)
