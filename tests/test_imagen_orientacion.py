"""La orientación EXIF del móvil se aplica de verdad antes de guardar y enviar la foto."""

from PIL import Image

from comanda.captura import imagen


def _foto_con_exif(ruta, orientacion):
    """Foto de 40x20 px (apaisada) con la etiqueta EXIF pedida: con 6 el móvil la vio en vertical."""
    im = Image.new("RGB", (40, 20), "white")
    im.paste((255, 0, 0), (0, 0, 10, 10))  # marca roja arriba a la izquierda
    ex = Image.Exif()
    ex[0x0112] = orientacion
    im.save(ruta, "JPEG", exif=ex)
    return ruta


def test_foto_girada_se_endereza_y_pierde_la_etiqueta(tmp_path):
    origen = _foto_con_exif(tmp_path / "a.jpg", 6)
    assert imagen.necesita_giro(origen)
    destino = imagen.orientar(origen, tmp_path / "sal" / "b.jpg")
    with Image.open(destino) as im:
        assert im.size == (20, 40)  # ahora es vertical de verdad
        assert im.getexif().get(0x0112, 1) == 1
    assert not imagen.necesita_giro(destino)


def test_foto_derecha_se_copia_sin_tocar(tmp_path):
    origen = _foto_con_exif(tmp_path / "a.jpg", 1)
    destino = imagen.orientar(origen, tmp_path / "b.jpg")
    assert destino.read_bytes() == origen.read_bytes()


def test_para_mostrar_endereza_una_foto_antigua(tmp_path):
    origen = _foto_con_exif(tmp_path / "a.jpg", 6)
    assert imagen.para_mostrar(origen).size == (20, 40)
