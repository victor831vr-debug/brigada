"""Preparación de la foto antes de enviarla al lector."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from PIL import Image, ImageOps

LADO_MAX = 2000  # px. Basta para leer un albarán y deja la imagen muy por debajo del límite de la API.


def sha256(ruta: Path) -> str:
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def reducir(origen: Path, destino: Path, lado_max: int = LADO_MAX) -> Path:
    """Corrige la rotación guardada por el móvil (EXIF), reduce y guarda como JPEG.

    El original no se toca: es el que va a Drive.
    """
    with Image.open(origen) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((lado_max, lado_max))
        destino.parent.mkdir(parents=True, exist_ok=True)
        im.convert("RGB").save(destino, "JPEG", quality=85)
    return destino


def necesita_giro(origen: Path) -> bool:
    """True si la foto lleva una orientación EXIF distinta de la normal."""
    with Image.open(origen) as im:
        return im.getexif().get(0x0112, 1) not in (0, 1)


def orientar(origen: Path, destino: Path) -> Path:
    """Copia la foto con la rotación del móvil aplicada de verdad y sin la etiqueta EXIF.

    Los móviles guardan los píxeles sin girar y anotan en EXIF cómo girarlos; algunos visores
    (Streamlit, Drive en vista previa) no la respetan y la foto sale de lado. Si la foto ya está
    derecha se copia tal cual, sin recomprimir. Para girar se guarda en JPEG con calidad alta.
    """
    destino.parent.mkdir(parents=True, exist_ok=True)
    if not necesita_giro(origen):
        shutil.copy2(origen, destino)
        return destino
    with Image.open(origen) as im:
        giro = ImageOps.exif_transpose(im)
        giro.convert("RGB").save(destino, "JPEG", quality=95)
    return destino


def para_mostrar(ruta: Path) -> Image.Image:
    """Imagen lista para enseñar en pantalla, también si la foto guardada aún lleva EXIF."""
    with Image.open(ruta) as im:
        return ImageOps.exif_transpose(im).copy()


MAX_PAGINAS = 8


def paginas_de_pdf(pdf: Path, destino: Path, escala: float = 2.5) -> list[Path]:
    """Convierte cada página de un PDF en una imagen JPEG (en orden). Máximo MAX_PAGINAS."""
    import pypdfium2 as pdfium

    destino.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf))
    try:
        if len(doc) > MAX_PAGINAS:
            raise ValueError(f"El PDF tiene {len(doc)} páginas; el máximo es {MAX_PAGINAS}.")
        salida = []
        for i in range(len(doc)):
            ruta = destino / f"{Path(pdf).stem}_p{i + 1}.jpg"
            doc[i].render(scale=escala).to_pil().convert("RGB").save(ruta, "JPEG", quality=90)
            salida.append(ruta)
        return salida
    finally:
        doc.close()
