"""Documentos de varias páginas: PDF a imágenes, lector con varias imágenes y registro de un solo documento."""

import os
from pathlib import Path

import pytest
from PIL import Image

from comanda.captura import imagen
from comanda.lector.extraer import leer_documento
from comanda.sinteticos import maestros

DIR = maestros.DIR_SINTETICOS / "documentos"
FOTO = DIR / "imagenes" / "doc01.jpg"


def _pdf(ruta: Path, paginas: int) -> Path:
    imgs = [Image.new("RGB", (300, 400), c) for c in ("white", "lightgray", "gray", "black", "red")[:paginas]]
    imgs[0].save(ruta, "PDF", save_all=True, append_images=imgs[1:])
    return ruta


def test_pdf_se_convierte_en_una_imagen_por_pagina_en_orden(tmp_path):
    out = imagen.paginas_de_pdf(_pdf(tmp_path / "f.pdf", 3), tmp_path / "pags")
    assert [p.name for p in out] == ["f_p1.jpg", "f_p2.jpg", "f_p3.jpg"]
    assert all(Image.open(p).size[0] > 300 for p in out)  # renderizado con escala > 1


def test_pdf_con_demasiadas_paginas_se_rechaza(tmp_path, monkeypatch):
    monkeypatch.setattr(imagen, "MAX_PAGINAS", 2)
    with pytest.raises(ValueError, match="máximo"):
        imagen.paginas_de_pdf(_pdf(tmp_path / "f.pdf", 3), tmp_path / "pags")


def test_el_lector_manda_todas_las_paginas_en_una_sola_peticion():
    visto = {}

    class Falso:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                visto.update(kw)
                raise TimeoutError("basta")

    leer_documento([FOTO, FOTO], "claude-haiku-5-5", Falso())
    contenido = visto["messages"][0]["content"]
    assert sum(1 for c in contenido if c["type"] == "image") == 2
    assert "Página 2 de 2:" in [c.get("text") for c in contenido]
    assert "páginas consecutivas de UN mismo documento" in contenido[-1]["text"]


def test_una_sola_imagen_no_cambia_la_peticion():
    visto = {}

    class Falso:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                visto.update(kw)
                raise TimeoutError("basta")

    leer_documento(FOTO, "claude-haiku-5-5", Falso())
    contenido = visto["messages"][0]["content"]
    assert [c["type"] for c in contenido] == ["image", "text"]
    assert "páginas" not in contenido[-1]["text"]


URL = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_varias_fotos_son_un_solo_documento_con_sus_paginas(tmp_path):
    import psycopg
    from psycopg.rows import dict_row

    from comanda.almacen.fotos import AlmacenLocal
    from comanda.captura import repositorio as repo
    from comanda.captura import servicio
    from comanda.captura.lectores import LectorDemo

    esquema = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema.read_text(encoding="utf-8"))

    class Nube:
        def __init__(self):
            self.subidos, self.movidos = [], []

        def guardar(self, ruta, carpeta, nombre):
            self.subidos.append(nombre)
            return f"drive-{nombre}"

        def archivar(self, file_id, carpeta, nombre):
            self.movidos.append((file_id, carpeta, nombre))

    nube = Nube()
    p2 = tmp_path / "otra.jpg"
    p2.write_bytes(FOTO.read_bytes())
    with psycopg.connect(URL, row_factory=dict_row) as c:
        doc = servicio.registrar_foto(c, [FOTO, p2], LectorDemo(), AlmacenLocal(tmp_path / "f"), nube,
                                      dir_trabajo=tmp_path / "t")
        d = repo.cargar(c, doc)
        assert len(repo.pendientes(c)) == 1 and [p["orden"] for p in d["paginas"]] == [2]
        assert Path(d["foto_ruta"]).exists() and Path(d["paginas"][0]["foto_ruta"]).exists()
        assert len(nube.subidos) == 2 and d["foto_drive_id"] and d["paginas"][0]["foto_drive_id"]
        assert len(servicio.asegurar_paginas_locales(d)) == 2
        assert d["intentos"][-1]["clave"] == "sonnet"  # más de una página: Sonnet, aunque se pida Haiku
        una = servicio.registrar_foto(c, FOTO, LectorDemo(), AlmacenLocal(tmp_path / "f"), dir_trabajo=tmp_path / "t")
        assert repo.cargar(c, una)["intentos"][-1]["clave"] == "haiku"
        # al aprobar, las dos páginas van juntas a la carpeta del proveedor
        final = servicio.repositorio.cargar(c, doc)
        from comanda.modelos import DocumentoLeido
        f = DocumentoLeido.model_validate(final["propuesta"])
        pid = repo.crear_proveedor(c, f.proveedor_nombre, f.proveedor_cif)
        repo.aprobar(c, doc, f, pid)
        servicio.archivar_en_nube(c, doc, nube)
    assert len(nube.movidos) == 2
    assert nube.movidos[0][2].endswith("_p1.jpg") and nube.movidos[1][2].endswith("_p2.jpg")
    assert nube.movidos[0][1] == nube.movidos[1][1]


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_las_paginas_se_suben_de_una_en_una_y_se_puede_reintentar_la_que_falte(tmp_path):
    import threading
    import time

    import psycopg
    from psycopg.rows import dict_row

    from comanda.almacen.fotos import AlmacenLocal
    from comanda.captura import repositorio as repo
    from comanda.captura import servicio
    from comanda.captura.lectores import LectorDemo

    esquema = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema.read_text(encoding="utf-8"))

    class NubeDeUnSoloHilo:
        """Como el cliente real de Drive: falla si dos hilos lo usan a la vez."""

        def __init__(self):
            self.ocupada, self.fallar = threading.Lock(), {"_p2"}

        def guardar(self, ruta, carpeta, nombre):
            assert self.ocupada.acquire(blocking=False), "dos subidas a la vez"
            try:
                time.sleep(0.05)
                if any(marca in nombre for marca in self.fallar):
                    raise TimeoutError("sin red")
                return f"drive-{nombre}"
            finally:
                self.ocupada.release()

    nube = NubeDeUnSoloHilo()
    with psycopg.connect(URL, row_factory=dict_row) as c:
        doc = servicio.registrar_foto(c, [FOTO, FOTO, FOTO], LectorDemo(), AlmacenLocal(tmp_path / "f"), nube,
                                      dir_trabajo=tmp_path / "t")
        d = repo.cargar(c, doc)
        assert d["foto_drive_id"] and [bool(p["foto_drive_id"]) for p in d["paginas"]] == [False, True]
        assert servicio.falta_en_nube(d)
        assert not servicio.reintentar_subida(c, doc, nube)  # sigue sin red para la página 2
        nube.fallar = set()
        assert servicio.reintentar_subida(c, doc, nube)
        assert not servicio.falta_en_nube(repo.cargar(c, doc))
