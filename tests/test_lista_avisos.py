import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from lista_avisos import resumen  # noqa: E402

from comanda.captura.validacion import Aviso  # noqa: E402


def test_el_rotulo_cuenta_los_avisos_y_cada_fila_lleva_a_su_sitio():
    rotulo, filas = resumen([Aviso("aviso", "línea 2", "Tomate: no cuadra."),
                             Aviso("error", "cabecera", "Falta la fecha del documento.")], ["Total = base + IVA"])
    assert rotulo == "2 avisos" and len(filas) == 2
    assert "Línea 2" in filas[0] and "Ver líneas" in filas[0]
    assert "Cabecera" not in filas[1] and "data-ir" not in filas[1]


def test_si_todo_cuadra_la_lista_trae_las_comprobaciones():
    rotulo, filas = resumen([], ["Total = base + IVA", "Las líneas suman la base"])
    assert rotulo == "Todo cuadra (2 comprobaciones)" and len(filas) == 2
    rotulo, filas = resumen([Aviso("info", "cabecera", "<b>nota</b>")], ["Total = base + IVA"])
    assert rotulo == "1 nota" and "&lt;b&gt;nota&lt;/b&gt;" in filas[0]
    assert "<details><summary>Todo cuadra (1 comprobación)" in filas[1]     # plegadas, para que no ocupen


def test_sin_nada_que_comprobar_se_dice():
    rotulo, filas = resumen([], [])
    assert rotulo == "Sin comprobaciones" and "no hay importes" in filas[0]
