import re
from pathlib import Path

import pytest

from comanda.almacen.drive import AlmacenGoogleDrive, _nombre_seguro, _q


class _Ejecutable:
    def __init__(self, valor):
        self.valor = valor

    def execute(self):
        return self.valor


class DriveFalso:
    """Imita lo mínimo de la API de Drive v3 que usa AlmacenGoogleDrive."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.n = 0
        self.llamadas_list = 0

    def files(self):
        return self

    def _nuevo(self, body):
        self.n += 1
        id_ = f"id{self.n}"
        self.items[id_] = {"name": body["name"], "mimeType": body.get("mimeType", "image/jpeg"),
                           "parents": list(body.get("parents", ["root"]))}
        return id_

    def list(self, q, fields, pageSize, spaces):
        self.llamadas_list += 1
        nombre = re.search(r"name = '((?:[^'\\]|\\.)*)'", q).group(1).replace("\\'", "'").replace("\\\\", "\\")
        padre = re.search(r"'([^']+)' in parents", q).group(1)
        return _Ejecutable({"files": [{"id": i} for i, it in self.items.items()
                                      if it["name"] == nombre and padre in it["parents"]
                                      and it["mimeType"] == "application/vnd.google-apps.folder"]})

    def create(self, body, fields, media_body=None):
        return _Ejecutable({"id": self._nuevo(body)})

    def get(self, fileId, fields):
        return _Ejecutable({"parents": self.items[fileId]["parents"]})

    def update(self, fileId, addParents, removeParents, body, fields):
        it = self.items[fileId]
        it["parents"] = [p for p in it["parents"] if p not in removeParents.split(",")] + [addParents]
        it["name"] = body["name"]
        return _Ejecutable({"id": fileId})

    def ruta(self, id_):
        partes = []
        while id_ != "root":
            partes.append(self.items[id_]["name"])
            id_ = self.items[id_]["parents"][0]
        return "/".join(reversed(partes))


@pytest.fixture()
def foto(tmp_path):
    f = tmp_path / "f.jpg"
    f.write_bytes(b"jpg")
    return f


def test_guardar_crea_carpetas_y_las_reutiliza(foto):
    drive = DriveFalso()
    a = AlmacenGoogleDrive(drive)
    id1 = a.guardar(foto, "entrada/2026-12", "uno.jpg")
    id2 = a.guardar(foto, "entrada/2026-12", "dos.jpg")
    assert drive.ruta(id1) == "Comanda/entrada/2026-12/uno.jpg"
    assert drive.ruta(id2) == "Comanda/entrada/2026-12/dos.jpg"
    carpetas = [i for i in drive.items.values() if i["mimeType"].endswith("folder")]
    assert len(carpetas) == 3                      # Comanda, entrada, 2026-12
    # otra instancia (otra sesión) encuentra las carpetas en vez de duplicarlas
    AlmacenGoogleDrive(drive).guardar(foto, "entrada/2026-12", "tres.jpg")
    assert len([i for i in drive.items.values() if i["mimeType"].endswith("folder")]) == 3


def test_archivar_mueve_y_renombra(foto):
    drive = DriveFalso()
    a = AlmacenGoogleDrive(drive)
    id_ = a.guardar(foto, "entrada/2026-12", "x.jpg")
    a.archivar(id_, "Carnes O'Brien S.L./2026-12", "F_A-1.jpg")
    assert drive.ruta(id_) == "Comanda/Carnes O'Brien S.L./2026-12/F_A-1.jpg"
    assert len(drive.items[id_]["parents"]) == 1


def test_escapes():
    assert _q("O'Brien\\x") == "O\\'Brien\\\\x"
    assert _nombre_seguro("a/b\\c\nd") == "a b c d"
    assert _nombre_seguro("  ") == "sin nombre"
    assert len(_nombre_seguro("x" * 500)) == 120


def test_descargar(monkeypatch, tmp_path):
    import googleapiclient.http as http

    class Descarga:
        def __init__(self, fd, peticion):
            self.fd = fd

        def next_chunk(self):
            self.fd.write(b"contenido")
            return None, True

    monkeypatch.setattr(http, "MediaIoBaseDownload", Descarga)

    class S(DriveFalso):
        def get_media(self, fileId):
            return object()

    destino = AlmacenGoogleDrive(S()).descargar("id1", tmp_path / "sub" / "a.jpg")
    assert destino == Path(tmp_path / "sub" / "a.jpg") and destino.read_bytes() == b"contenido"


def test_dos_hilos_no_usan_el_cliente_de_drive_a_la_vez():
    import threading
    import time

    from comanda.almacen.drive import AlmacenGoogleDrive

    en_uso, choques = threading.Lock(), []

    class Peticion:
        def execute(self):
            if not en_uso.acquire(blocking=False):
                choques.append(1)
                return {"files": [{"id": "x"}], "parents": []}
            time.sleep(0.02)
            en_uso.release()
            return {"files": [{"id": "x"}], "parents": []}

    class Archivos:
        def list(self, **_):
            return Peticion()

        get = update = create = list

    class Servicio:
        def files(self):
            return Archivos()

    nube = AlmacenGoogleDrive(Servicio())
    hilos = [threading.Thread(target=nube.archivar, args=("id", f"Proveedor{i}", "foto.jpg")) for i in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert not choques
