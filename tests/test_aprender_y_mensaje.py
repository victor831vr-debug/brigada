"""Lo que se aprende de los cambios y el mensaje al proveedor, sin base de datos."""

from dataclasses import replace
from datetime import date

import pytest

from comanda.compras.aprender import Decision, sugerir
from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia
from comanda.compras.mensaje import NOTA_MAXIMA, EnvioNoPermitido, Trato, parece_una_cantidad, redactar
from comanda.compras.propuesta import proponer

HUERTA = "HVC"


def cambios(*decididas, propuesta=10, motivo=None):
    return [Decision("tomate", propuesta, n, 1000, 0, motivo, i) for i, n in enumerate(decididas, start=1)]


# --- Aprender ----------------------------------------------------------------------------------

def test_hacen_falta_tres_cambios_seguidos_en_el_mismo_sentido():
    assert sugerir(cambios(12, 12)) is None
    assert sugerir(cambios(12, 8, 12)) is None
    assert sugerir(cambios(12, 12, 10)) is None                    # aceptarlo sin tocar rompe la racha
    assert sugerir(cambios(12, 12, 12)).factor == 1.1
    assert sugerir(cambios(8, 8, 8)).factor == 0.9


def test_un_cambio_puntual_ni_suma_ni_rompe_la_racha():
    puntual = cambios(20, motivo="puntual")
    assert sugerir([*cambios(12, 12), *puntual]) is None
    assert sugerir([*cambios(12, 12), *puntual, *cambios(12)]).factor == 1.1


def test_se_mide_sobre_lo_que_habra_y_no_sobre_el_pedido():
    poco = [Decision("harina", 1, 2, 1000, 30_000, id=i) for i in range(3)]
    assert sugerir(poco) is None                                   # de 31 a 32 kg


def test_el_ajuste_va_por_pasos_y_tiene_limite():
    assert sugerir(cambios(30, 30, 30), 1.0).factor == 1.1
    assert sugerir(cambios(30, 30, 30), 1.25).factor == 1.3
    assert sugerir(cambios(30, 30, 30), 1.3) is None
    assert sugerir(cambios(0, 0, 0), 0.75).factor == 0.7


def test_solo_se_ajusta_si_lo_que_paso_encaja():
    sube, baja = sugerir(cambios(12, 12, 12)), sugerir(cambios(8, 8, 8))
    assert [sube.tras(r) for r in ("se_acabo", "se_tiro", "otra")] == [1.1, 1.0, 1.0]
    assert [baja.tras(r) for r in ("se_acabo", "se_tiro", "otra")] == [1.0, 0.9, 1.0]


# --- Mensaje -----------------------------------------------------------------------------------

def test_el_mensaje_lleva_las_lineas_aprobadas_y_la_nota():
    m = redactar("Huerta", "a@huerta.example", date(2026, 3, 6), [("AGUACATE HASS", 18, "kg"), ("NARANJA", 2, "caja")],
                 nota="  Por la   puerta de atrás. ")
    assert m.asunto == "Pedido para el viernes 6 de marzo"
    assert "- 18 kg · AGUACATE HASS\n- 2 cajas · NARANJA\n\nPor la puerta de atrás.\n\n" in m.cuerpo
    assert len(redactar("H", None, date(2026, 3, 6), [], nota="x" * 900).nota) == NOTA_MAXIMA


def test_el_saludo_sale_de_lo_escrito_de_la_ficha_o_del_general():
    def saludo(trato=None, **textos):
        return redactar("Huerta", None, date(2026, 3, 6), [], trato, **textos).cuerpo.split("\n")[0]

    assert saludo() == "Hola, Huerta:"
    assert saludo(Trato("Marta")) == "Hola, Marta:"
    assert saludo(Trato("Marta", "Buenos días, Marta:")) == "Buenos días, Marta:"
    assert saludo(Trato("Marta", "Buenos días, Marta:"), saludo=" Buenas,\nMarta: ") == "Buenas, Marta:"
    assert saludo(Trato("Marta"), saludo="  ") == "Hola, Marta:"


def test_escribir_alrededor_no_cambia_la_fecha_ni_las_lineas():
    pedido = ("Huerta", None, date(2026, 3, 6), [("NARANJA", 2, "caja")])
    fijo = "Para la entrega del viernes 6 de marzo necesitamos:\n\n- 2 cajas · NARANJA"
    m = redactar(*pedido, saludo="Buenas:", nota="Gracias por lo de ayer.\n\n\n\nUn saludo.", despedida="Adiós.")
    assert m.cuerpo == f"Buenas:\n\n{fijo}\n\nGracias por lo de ayer.\n\nUn saludo.\n\nAdiós."
    assert redactar(*pedido, saludo=m.saludo, nota=m.nota, despedida=m.despedida) == m     # repetirlo no cambia nada


def test_recordar_no_guarda_los_textos_generales():
    trato = Trato("Marta").con_textos("Huerta", saludo="Hola, Marta:", despedida="Un abrazo.")
    assert trato == Trato("Marta", "", "Un abrazo.")


@pytest.mark.parametrize(("texto", "avisa"), [
    ("Añade 2 cajas más", True), ("y 1,5kg de tomate", True), ("Llamad al 600 000 000", False),
    ("Antes de las 10, por favor", False), ("", False)])
def test_avisa_si_en_el_texto_parece_haber_una_cantidad(texto, avisa):
    assert parece_una_cantidad(texto) is avisa


@pytest.fixture()
def demo():
    f = FuenteFicticia(DIAS_DEMO["Un jueves normal"])
    p = proponer(f.estado, HUERTA, f.unidades)
    pid = f.aprobar(f.estado, p, {x.producto: x.formatos for x in p.lineas})
    return f, pid, f.pedido(HUERTA, p.entrega.real)


def test_la_demo_tampoco_envia_sin_las_dos_aprobaciones(demo):
    f, pid, pedido = demo
    with pytest.raises(EnvioNoPermitido):
        f.marcar_enviado(pid)
    visto = f.redactar(pedido)
    with pytest.raises(EnvioNoPermitido):
        f.aprobar_mensaje(pid, replace(visto, destinatario="otro@sitio.example"))
    f.aprobar_mensaje(pid, visto)
    f.anular(pid)
    with pytest.raises(EnvioNoPermitido):
        f.marcar_enviado(pid)
    assert f.enviados() == []


def test_la_demo_recuerda_el_saludo_para_la_proxima_vez(demo):
    f, pid, pedido = demo
    assert f.redactar(pedido).saludo == "Hola, Marta:"
    visto = f.redactar(pedido, saludo="Buenos días, Marta:", nota="Solo hoy.")
    f.aprobar_mensaje(pid, visto)
    f.recordar_textos(pedido.proveedor, {"saludo": visto.saludo, "despedida": visto.despedida})
    siguiente = f.redactar(pedido)
    assert siguiente.saludo == "Buenos días, Marta:" and siguiente.nota == ""


def test_la_demo_envia_una_sola_vez(demo):
    f, pid, pedido = demo
    f.aprobar_mensaje(pid, f.redactar(pedido))
    f.marcar_enviado(pid)
    f.marcar_enviado(pid)
    assert [e.canal for e in f.enviados()] == ["simulado"]
    with pytest.raises(EnvioNoPermitido):
        f.anular(pid)
