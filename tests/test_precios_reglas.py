"""Reglas de alerta de precio. Casos 1 a 5 y 12 escritos por Victor en DECISIONES."""

from datetime import date, timedelta

from comanda.precios.reglas import Observacion, Umbrales, acumulado_del_mensaje, evaluar, sin_sospechosos
from comanda.precios.reproduccion import reproducir
from comanda.sinteticos.precios import generar

D = date(2026, 6, 1)


def obs(precio, dias=0, prov=1, prod=1, oferta=False):
    return Observacion(prod, prov, D + timedelta(days=dias), precio, oferta=oferta)


def test_caso_1_subida_pequena_avisa_con_precio_anterior_y_porcentaje():
    a = evaluar(obs(0.1583, 30), [obs(0.1542)])
    assert [x.nivel for x in a] == ["aviso"] and a[0].reglas == ("R1",)
    assert "0.1542 → 0.1583" in a[0].mensaje and "+2.7 %" in a[0].mensaje


def test_caso_2_subida_de_16_por_ciento_es_critica():
    a = evaluar(obs(2.15, 30), [obs(1.85)])
    assert a[0].nivel == "critico" and round(a[0].variacion_pct, 1) == 16.2


def test_caso_3_tres_subidas_de_4_por_ciento_en_tres_meses_acaban_en_critico():
    hist = [obs(1.00, 0)]
    niveles = []
    for n, p in enumerate((1.04, 1.0816, 1.1249), start=1):
        niveles.append(evaluar(obs(p, 30 * n), hist)[0].nivel)
        hist.append(obs(p, 30 * n))
    assert niveles == ["aviso", "aviso", "critico"]
    assert "acumulado" in evaluar(obs(1.1249, 90), hist[:-1])[0].mensaje


def test_caso_4_precio_diez_veces_mayor_es_sospechoso_y_no_una_subida():
    a = evaluar(obs(21.50 / 5, 30), [obs(0.43), obs(0.43, 14)])  # garrafa de 5 l leída como litro
    assert [x.nivel for x in a] == ["sospechoso"] and a[0].reglas == ("R4",)
    assert "factor" in a[0].mensaje


def test_caso_5_vuelta_de_una_oferta_avisa_pero_dice_que_el_anterior_era_oferta():
    a = evaluar(obs(1.00, 60), [obs(1.00), obs(0.80, 30, oferta=True)])
    assert a[0].nivel == "critico" and a[0].desde_oferta
    assert "oferta" in a[0].mensaje


def test_caso_12_producto_nuevo_con_una_sola_compra_no_hace_nada():
    assert evaluar(obs(5.0), []) == []


def test_una_bajada_no_avisa():
    a = evaluar(obs(0.9, 30), [obs(1.0)])
    assert [(x.nivel, x.reglas) for x in a] == [("info", ("R5",))] and "Bajada de precio" in a[0].mensaje
    assert evaluar(obs(0.96, 30), [obs(1.0)]) == []          # menos de un 5 % de bajada no dice nada


def test_el_mismo_precio_no_avisa_ni_el_ruido_de_redondeo():
    assert evaluar(obs(1.0, 30), [obs(1.0)]) == []
    assert evaluar(obs(1.0004, 30), [obs(1.0)]) == []


def test_umbral_minimo_configurable():
    u = Umbrales(aviso_pct=5.0)
    assert evaluar(obs(1.03, 30), [obs(1.0)], umbrales=u) == []
    assert evaluar(obs(1.06, 30), [obs(1.0)], umbrales=u)[0].nivel == "aviso"


def test_r3_avisa_si_otro_proveedor_es_mas_barato_un_10_por_ciento():
    a = evaluar(obs(1.20, 30, prov=1), [obs(1.20)], otros=[obs(1.00, 20, prov=2)])
    assert [x.reglas for x in a] == [("R3",)] and a[0].otro_proveedor_id == 2 and a[0].nivel == "info"
    assert evaluar(obs(1.05, 30, prov=1), [obs(1.05)], otros=[obs(1.00, 20, prov=2)]) == []


def test_r3_ignora_ofertas_y_compras_antiguas():
    assert evaluar(obs(1.20, 90), [obs(1.20)], otros=[obs(1.00, 0, prov=2)]) == []
    assert evaluar(obs(1.20, 30), [obs(1.20)], otros=[obs(0.5, 20, prov=2, oferta=True)]) == []


def test_reproducir_no_mete_la_compra_sospechosa_en_el_historial():
    serie = [obs(1.0, 0), obs(10.0, 14), obs(1.0, 28)]
    a = reproducir(serie)
    assert [x.nivel for x in a] == ["sospechoso"]  # la tercera compara con 1,0 y no con 10,0


# --- serie ficticia ---------------------------------------------------------------------------

def test_la_serie_ficticia_es_reproducible_y_trae_sus_eventos():
    c1, e1, _ = generar(semilla=3)
    c2, e2, _ = generar(semilla=3)
    assert c1 == c2 and e1 == e2
    assert {e.tipo for e in e1} == {"subida", "oferta", "error_factor"}


def test_cada_subida_real_y_cada_error_se_detectan():
    compras, eventos, _ = generar()
    alertas = reproducir(compras)
    for e in eventos:
        if e.tipo == "subida" and e.pct >= 8:
            assert any(a.producto_id == e.producto_id and a.proveedor_id == e.proveedor_id
                       and a.nivel in ("aviso", "critico") and 0 <= (a.fecha - e.fecha).days <= 14
                       for a in alertas), e
        if e.tipo == "error_factor":
            assert any(a.producto_id == e.producto_id and a.proveedor_id == e.proveedor_id
                       and a.nivel == "sospechoso" for a in alertas), e


def test_cualquier_subida_avisa_tambien_en_fruta_y_verdura():
    """Decisión de Victor: sin mínimo por categoría. Por defecto avisa desde la primera décima."""
    assert Umbrales().aviso_pct == 0.0
    a = evaluar(obs(1.0101, 7), [obs(1.0000)])  # +1,01 %, como el ruido semanal de la fruta
    assert [x.nivel for x in a] == ["aviso"]


def test_un_nivel_nuevo_repetido_tres_veces_pasa_a_ser_el_precio():
    serie = [obs(p, d) for d, p in ((1, 1.0), (2, 1.0), (3, 4.0), (4, 4.1), (5, 4.0), (6, 4.6))]
    assert [o.precio for o in sin_sospechosos(serie[:4])] == [1.0, 1.0]
    assert [o.precio for o in sin_sospechosos(serie[:5])] == [4.0, 4.1, 4.0]
    assert [a.nivel for a in reproducir(serie)] == ["sospechoso"] * 3 + ["critico"]


def test_dos_errores_sueltos_no_crean_un_nivel_nuevo():
    serie = [obs(p, d) for d, p in ((1, 1.0), (2, 9.0), (3, 1.0), (4, 9.0), (5, 0.1), (6, 9.0), (7, 9.0))]
    assert [o.precio for o in sin_sospechosos(serie)] == [1.0, 1.0]


def test_una_sola_subida_no_es_critica_hasta_el_15_por_ciento():
    a = evaluar(obs(21.0, 30), [obs(18.5)])[0]
    assert a.nivel == "aviso" and a.reglas == ("R1",)
    assert evaluar(obs(21.0, 60), [obs(18.5), obs(21.0, 30)]) == []    # seguir al mismo precio no vuelve a avisar


def test_volver_de_una_oferta_no_cuenta_como_una_subida_mas():
    a = evaluar(obs(1.12, 45), [obs(1.00), obs(1.12, 15), obs(0.90, 30, oferta=True)])[0]
    assert "R2" not in a.reglas


def test_ir_y_volver_entre_dos_precios_es_una_sola_subida():
    hist = [obs(18.5), obs(21.0, 7), obs(18.5, 14), obs(21.0, 21), obs(18.5, 28)]
    a = evaluar(obs(21.0, 35), hist)[0]
    assert a.nivel == "aviso" and a.reglas == ("R1",)


def test_el_tramo_acumulado_se_vuelve_a_leer_del_mensaje():
    a = evaluar(obs(1.12, 60), [obs(1.00), obs(1.06, 30)])[0]
    assert a.nivel == "critico" and acumulado_del_mensaje(a.mensaje) == (1.0, 1.12, 12.0)
    assert acumulado_del_mensaje("Subida de precio: 1.0000 → 1.2000 €/ud base (+20.0 %).") is None
