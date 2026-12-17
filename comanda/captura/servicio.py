"""Recorrido completo de una foto: guardar copias, leerla y dejarla en la bandeja."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from comanda.almacen.fotos import AlmacenFotos
from comanda.captura import imagen, repositorio
from comanda.captura.lectores import Lector
from comanda.lector.extraer import Lectura


def _leer_seguro(lector: Lector, reducida: Path, original: Path, modelo: str) -> Lectura:
    """Un fallo del lector (red, clave, cuota) no tumba la captura: queda anotado como error."""
    try:
        return lector.leer(reducida, original, modelo)
    except Exception as exc:  # noqa: BLE001
        return Lectura(None, modelo, 0, 0, 0.0, 0.0, error=f"{type(exc).__name__}: {exc}")


def registrar_foto(conn, ruta_foto: Path, lector: Lector, almacen_local: AlmacenFotos,
                   almacen_nube: AlmacenFotos | None = None, modelo: str = "haiku",
                   dir_trabajo: Path = Path("/tmp/comanda")) -> int:
    """Guarda la foto y la lee a la vez. Devuelve el id del documento pendiente.

    Si la nube falla, el documento sigue adelante con su copia local: foto_drive_id queda
    vacío y se puede reintentar. Si la lectura falla, el documento entra igualmente en la
    bandeja para rellenarlo a mano.
    """
    ruta_foto = Path(ruta_foto)
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    nombre = f"{sello}_{uuid.uuid4().hex[:6]}{ruta_foto.suffix.lower() or '.jpg'}"
    reducida = imagen.reducir(ruta_foto, Path(dir_trabajo) / f"{nombre}.reducida.jpg")
    huella = imagen.sha256(ruta_foto)

    carpeta = f"entrada/{datetime.now():%Y-%m}"
    foto_ruta = almacen_local.guardar(ruta_foto, carpeta, nombre)
    doc_id = repositorio.crear_captura(conn, foto_ruta=foto_ruta, foto_sha256=huella)
    conn.commit()  # la foto ya está registrada aunque falle lo que viene después

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_lectura = pool.submit(_leer_seguro, lector, reducida, ruta_foto, modelo)
        f_nube = pool.submit(almacen_nube.guardar, ruta_foto, carpeta, nombre) if almacen_nube else None
        lectura = f_lectura.result()
        drive_id = None
        if f_nube:
            try:
                drive_id = f_nube.result()
            except Exception:  # noqa: BLE001 - se reintenta desde la bandeja
                drive_id = None

    if drive_id:
        repositorio.marcar_foto_nube(conn, doc_id, drive_id)
    repositorio.guardar_lectura(conn, doc_id, lectura, modelo)
    conn.commit()
    return doc_id


def releer(conn, doc_id: int, lector: Lector, modelo: str, dir_trabajo: Path = Path("/tmp/comanda")) -> Lectura:
    """Vuelve a leer la foto de un documento pendiente con otro modelo."""
    doc = repositorio.cargar(conn, doc_id)
    original = Path(doc["foto_ruta"])
    reducida = imagen.reducir(original, Path(dir_trabajo) / f"{original.stem}.reducida.jpg")
    lectura = _leer_seguro(lector, reducida, original, modelo)
    if lectura.documento is None:  # no se pierde lo leído antes
        repositorio.anotar_intento(conn, doc_id, lectura, modelo)
    else:
        repositorio.guardar_lectura(conn, doc_id, lectura, modelo)
    conn.commit()
    return lectura
