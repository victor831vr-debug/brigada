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
    huella = imagen.sha256(ruta_foto)  # de la foto tal como llega, para detectar la misma subida dos veces
    ext = ".jpg" if imagen.necesita_giro(ruta_foto) else (ruta_foto.suffix.lower() or ".jpg")
    nombre = f"{sello}_{uuid.uuid4().hex[:6]}{ext}"
    # Desde aquí se trabaja siempre con la foto ya derecha: copia local, Drive y lector.
    ruta_foto = imagen.orientar(ruta_foto, Path(dir_trabajo) / "orientadas" / nombre)
    reducida = imagen.reducir(ruta_foto, Path(dir_trabajo) / f"{nombre}.reducida.jpg")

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


def asegurar_foto_local(doc: dict, almacen_nube=None, dir_cache: Path = Path("/tmp/comanda/cache")) -> Path | None:
    """Ruta de la foto en este equipo. Si no está (otro Codespace), la baja de Drive. None si no hay forma."""
    if doc.get("foto_ruta") and Path(doc["foto_ruta"]).exists():
        return Path(doc["foto_ruta"])
    if almacen_nube is not None and doc.get("foto_drive_id"):
        sufijo = Path(doc["foto_ruta"] or "foto.jpg").suffix or ".jpg"
        try:
            return almacen_nube.descargar(doc["foto_drive_id"], Path(dir_cache) / f"{doc['id']}{sufijo}")
        except Exception:  # noqa: BLE001 - la bandeja avisa de que no hay foto
            return None
    return None


def archivar_en_nube(conn, doc_id: int, almacen_nube) -> None:
    """Al aprobar: mueve la foto de Drive a `<Proveedor>/<AAAA-MM>/<tipo>_<numero>` y la renombra."""
    doc = repositorio.cargar(conn, doc_id)
    if not doc or not doc["foto_drive_id"]:
        return
    sufijo = Path(doc["foto_ruta"] or "foto.jpg").suffix or ".jpg"
    if doc["estado"] == "archivado":  # presupuestos y otros: aparte, sin mezclarse con las compras
        etiqueta = {"P": "Presupuesto", "O": "Otro"}.get(doc["tipo"], "Otro")
        almacen_nube.archivar(doc["foto_drive_id"], f"Archivados/{doc['creado_en']:%Y-%m}",
                              f"{etiqueta}_{doc['numero'] or doc_id}{sufijo}")
        return
    if not doc["proveedor"] or not doc["fecha"]:
        return
    almacen_nube.archivar(doc["foto_drive_id"], f"{doc['proveedor']}/{doc['fecha']:%Y-%m}",
                          f"{doc['tipo']}_{doc['numero']}{sufijo}")


def reintentar_subida(conn, doc_id: int, almacen_nube, dir_cache: Path = Path("/tmp/comanda/cache")) -> bool:
    """Sube a Drive una foto que no llegó a subirse. Devuelve si lo consiguió."""
    doc = repositorio.cargar(conn, doc_id)
    ruta = asegurar_foto_local(doc, None, dir_cache)
    if not doc or doc["foto_drive_id"] or ruta is None:
        return False
    try:
        drive_id = almacen_nube.guardar(ruta, f"entrada/{doc['creado_en']:%Y-%m}", ruta.name)
    except Exception:  # noqa: BLE001
        return False
    repositorio.marcar_foto_nube(conn, doc_id, drive_id)
    conn.commit()
    return True


def releer(conn, doc_id: int, lector: Lector, modelo: str, dir_trabajo: Path = Path("/tmp/comanda"),
           almacen_nube=None) -> Lectura:
    """Vuelve a leer la foto de un documento pendiente con otro modelo."""
    doc = repositorio.cargar(conn, doc_id)
    original = asegurar_foto_local(doc, almacen_nube, Path(dir_trabajo) / "cache")
    if original is None:
        return Lectura(None, modelo, 0, 0, 0.0, 0.0, error="no se encuentra la foto en este equipo ni en Drive")
    reducida = imagen.reducir(original, Path(dir_trabajo) / f"{original.stem}.reducida.jpg")
    lectura = _leer_seguro(lector, reducida, original, modelo)
    if lectura.documento is None:  # no se pierde lo leído antes
        repositorio.anotar_intento(conn, doc_id, lectura, modelo)
    else:
        repositorio.guardar_lectura(conn, doc_id, lectura, modelo)
    conn.commit()
    return lectura
