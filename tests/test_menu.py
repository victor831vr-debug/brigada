import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from menu import estilo  # noqa: E402


def test_la_bandeja_solo_lleva_numero_si_hay_pendientes(tmp_path):
    icono = tmp_path / "icono.png"
    icono.write_bytes(b"png")
    assert 'content:"4"' in estilo(4, icono) and 'content:"99+"' in estilo(150, icono)
    assert "/Bandeja" not in estilo(0, icono)


def test_el_icono_pequeno_va_con_su_tipo_de_imagen(tmp_path):
    for nombre, tipo in (("icono.png", "image/png"), ("icono.svg", "image/svg+xml")):
        (tmp_path / nombre).write_bytes(nombre.encode())
        assert f"data:{tipo};base64,{base64.b64encode(nombre.encode()).decode()}" in estilo(0, tmp_path / nombre)
