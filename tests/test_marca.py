import shutil

import pytest

pytest.importorskip("streamlit")

from comanda import marca, web


def test_la_marca_del_repositorio_esta_completa(monkeypatch):
    monkeypatch.delenv(marca.VARIABLE, raising=False)
    activa = marca.activa()
    assert activa.nombre == "Comanda"
    assert marca.faltan(marca.PUBLICA) == []


def test_otra_carpeta_cambia_nombre_logos_y_tema(tmp_path, monkeypatch):
    propia = tmp_path / "marca"
    shutil.copytree(marca.PUBLICA, propia)
    (propia / "marca.toml").write_text('nombre = "Bar de prueba"\n', encoding="utf-8")
    (propia / "estilo.css").unlink()
    monkeypatch.setenv(marca.VARIABLE, str(propia))
    activa = marca.activa()
    assert (activa.nombre, activa.css, activa.favicon) == ("Bar de prueba", "", propia / "favicon.png")


def test_si_hay_logo_vectorial_se_usa_en_lugar_del_png(tmp_path):
    propia = tmp_path / "marca"
    shutil.copytree(marca.PUBLICA, propia)
    (propia / "logo_acceso.svg").write_text("<svg/>", encoding="utf-8")
    cargada = marca.cargar(propia)
    assert cargada.logo_acceso == propia / "logo_acceso.svg"
    assert cargada.logo_menu == propia / "logo_menu.png"


def test_una_marca_incompleta_dice_que_falta(tmp_path):
    shutil.copytree(marca.PUBLICA, tmp_path / "marca")
    (tmp_path / "marca" / "icono.png").unlink()
    with pytest.raises(FileNotFoundError, match="icono.png"):
        marca.cargar(tmp_path / "marca")


def test_sin_marca_privada_arranca_con_la_publica(tmp_path, monkeypatch):
    monkeypatch.setattr(marca, "PRIVADA", tmp_path / "no_existe")
    orden, entorno = web.preparar(["--server.port", "8600"], {})
    assert "--theme.base" not in orden and marca.VARIABLE not in entorno
    assert orden[-2:] == ["--server.port", "8600"]


def test_con_marca_privada_el_tema_y_los_logos_salen_de_la_misma_carpeta(tmp_path, monkeypatch):
    propia = tmp_path / "marca"
    shutil.copytree(marca.PUBLICA, propia)
    monkeypatch.setattr(marca, "PRIVADA", propia)
    orden, entorno = web.preparar([], {})
    assert entorno[marca.VARIABLE] == str(propia.resolve())
    assert orden[orden.index("--theme.base") + 1] == str(propia.resolve() / "tema.toml")


def test_la_marca_privada_no_entra_en_git():
    ignorado = (marca.RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "privado/" in ignorado and "marca*.zip" in ignorado
