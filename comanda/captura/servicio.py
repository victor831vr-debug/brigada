"""Recorrido completo de una foto: guardar copias, leerla y dejarla en la bandeja."""

from __future__ import annotations

import contextlib
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from comanda.almacen.fotos import AlmacenFotos
from comanda.captura import imagen, repositorio
from comanda.captura.lectores import Lector
from comanda.lector.extraer import ERROR_MAXIMO, Lectura
from comanda.textos import una_linea

TOPE_DIA_USD = 1.0      # unas 1.200 lecturas con Haiku o 60 con Sonnet


def _leer_seguro(lector: Lector, reducida: Path, original: Path, modelo: str) -> Lectura:
    """Un fallo del lector (red, clave, cuota) no tumba la captura: queda anotado como error."""
    try:
        return lector.leer(reducida, original, modelo)
    except Exception as exc:  # noqa: BLE001
        return Lectura(None, modelo, 0, 0, 0.0, 0.0, error=una_linea(f"{type(exc).__name__}: {exc}", ERROR_MAXIMO))


def tope_dia_usd() -> float:
    """Lo máximo que se gasta al día en leer. COMANDA_TOPE_DIA_USD lo cambia; si no es un número, vale el normal."""
    try:
        tope = float(os.environ.get("COMANDA_TOPE_DIA_USD", "").replace(",", "."))
    except ValueError:
        return TOPE_DIA_USD
    return tope if 0 <= tope < float("inf") else TOPE_DIA_USD


def _sin_presupuesto(conn, modelo: str) -> Lectura | None:
    """Una lectura fallida si hoy ya se ha gastado el tope. La foto se guarda igual y se puede releer mañana."""
    if repositorio.gastado_hoy(conn) < tope_dia_usd():
        return None
    return Lectura(None, modelo, 0, 0, 0.0, 0.0, error=f"tope de gasto del día ({tope_dia_usd():.2f} $): no se ha "
                                                       "llamado al modelo. Rellénalo a mano o reléelo mañana.")


def registrar_foto(conn, ruta_foto: Path | list[Path], lector: Lector, almacen_local: AlmacenFotos,
                   almacen_nube: AlmacenFotos | None = None, modelo: str = "haiku",
                   dir_trabajo: Path = Path("/tmp/comanda")) -> int:
    """Guarda la foto (o las páginas de un documento) y la lee a la vez. Devuelve el id del documento pendiente.

    Con varias imágenes es UN documento: la primera es la página 1 y las demás se guardan como páginas; el
    lector recibe todas juntas y se leen siempre con Sonnet (DECISIONES 040). Si la nube falla, el documento sigue
    adelante con su copia local: foto_drive_id queda vacío y se puede reintentar. Si la lectura falla, el documento
    entra igualmente en la bandeja para rellenarlo a mano.
    """
    rutas = [Path(r) for r in (ruta_foto if isinstance(ruta_foto, (list, tuple)) else [ruta_foto])]
    if len(rutas) > 1:
        modelo = "sonnet"
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = f"{sello}_{uuid.uuid4().hex[:6]}"
    huella = imagen.sha256(rutas[0])  # de la primera foto tal como llega, para detectar la misma subida dos veces
    carpeta = f"entrada/{datetime.now():%Y-%m}"

    nombres, orientadas, reducidas = [], [], []
    for n, origen in enumerate(rutas, start=1):
        ext = ".jpg" if imagen.necesita_giro(origen) else (origen.suffix.lower() or ".jpg")
        nombre = f"{base}{'' if len(rutas) == 1 else f'_p{n}'}{ext}"
        # Desde aquí se trabaja siempre con la foto ya derecha: copia local, Drive y lector.
        orientada = imagen.orientar(origen, Path(dir_trabajo) / "orientadas" / nombre)
        nombres.append(nombre)
        orientadas.append(orientada)
        reducidas.append(imagen.reducir(orientada, Path(dir_trabajo) / f"{nombre}.reducida.jpg"))

    locales = [almacen_local.guardar(o, carpeta, nom) for o, nom in zip(orientadas, nombres, strict=True)]
    doc_id = repositorio.crear_captura(conn, foto_ruta=locales[0], foto_sha256=huella)
    for n, local in enumerate(locales[1:], start=2):
        repositorio.anadir_pagina(conn, doc_id, n, local)
    conn.commit()  # las fotos ya están registradas aunque falle lo que viene después

    parada = _sin_presupuesto(conn, modelo)
    conn.commit()  # leer tarda unos segundos: que no espere una transacción abierta

    def subir(i: int) -> str | None:
        try:
            return almacen_nube.guardar(orientadas[i], carpeta, nombres[i]) if almacen_nube else None
        except Exception:  # noqa: BLE001 - se reintenta desde la bandeja
            return None

    # Dos hilos: uno lee y otro sube. Las páginas se suben de una en una porque el cliente de Drive no admite
    # que dos hilos lo usen a la vez (httplib2 no es seguro entre hilos).
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_lectura = None if parada else pool.submit(
            _leer_seguro, lector, reducidas if len(rutas) > 1 else reducidas[0],
            orientadas if len(rutas) > 1 else orientadas[0], modelo)
        f_nube = pool.submit(lambda: [subir(i) for i in range(len(rutas))]) if almacen_nube else None
        lectura = parada or f_lectura.result()
        ids = f_nube.result() if f_nube else []

    for n, drive_id in enumerate(ids, start=1):
        if drive_id:
            if n == 1:
                repositorio.marcar_foto_nube(conn, doc_id, drive_id)
            else:
                repositorio.marcar_pagina_nube(conn, doc_id, n, drive_id)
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


def asegurar_paginas_locales(doc: dict, almacen_nube=None, dir_cache: Path = Path("/tmp/comanda/cache")) -> list[Path]:
    """Rutas locales de todas las páginas del documento, en orden (página 1 primero). Omite las que no se encuentran."""
    out = []
    p1 = asegurar_foto_local(doc, almacen_nube, dir_cache)
    if p1:
        out.append(p1)
    for pg in doc.get("paginas", []):
        if pg["foto_ruta"] and Path(pg["foto_ruta"]).exists():
            out.append(Path(pg["foto_ruta"]))
        elif almacen_nube is not None and pg["foto_drive_id"]:
            sufijo = Path(pg["foto_ruta"] or "foto.jpg").suffix or ".jpg"
            with contextlib.suppress(Exception):
                out.append(almacen_nube.descargar(
                    pg["foto_drive_id"], Path(dir_cache) / f"{doc['id']}_p{pg['orden']}{sufijo}"))
    return out


def archivar_en_nube(conn, doc_id: int, almacen_nube) -> None:
    """Al aprobar: mueve la foto de Drive a `<Proveedor>/<AAAA-MM>/<tipo>_<numero>` y la renombra."""
    doc = repositorio.cargar(conn, doc_id)
    if not doc or not doc["foto_drive_id"]:
        return
    sufijo = Path(doc["foto_ruta"] or "foto.jpg").suffix or ".jpg"
    if doc["estado"] == "archivado":  # presupuestos y otros: aparte, sin mezclarse con las compras
        etiqueta = {"P": "Presupuesto", "O": "Otro"}.get(doc["tipo"], "Otro")
        carpeta, nombre = f"Archivados/{doc['creado_en']:%Y-%m}", f"{etiqueta}_{doc['numero'] or doc_id}"
    elif not doc["proveedor"] or not doc["fecha"]:
        return
    else:
        carpeta, nombre = f"{doc['proveedor']}/{doc['fecha']:%Y-%m}", f"{doc['tipo']}_{doc['numero']}"
    almacen_nube.archivar(doc["foto_drive_id"], carpeta, f"{nombre}{'_p1' if doc['paginas'] else ''}{sufijo}")
    for pg in doc["paginas"]:  # el documento queda junto: nombre_p2, nombre_p3...
        if pg["foto_drive_id"]:
            suf = Path(pg["foto_ruta"] or "foto.jpg").suffix or ".jpg"
            almacen_nube.archivar(pg["foto_drive_id"], carpeta, f"{nombre}_p{pg['orden']}{suf}")


def falta_en_nube(doc: dict) -> bool:
    """True si alguna página del documento no tiene copia en Drive."""
    return not doc["foto_drive_id"] or any(not pg["foto_drive_id"] for pg in doc["paginas"])


def reintentar_subida(conn, doc_id: int, almacen_nube, dir_cache: Path = Path("/tmp/comanda/cache")) -> bool:
    """Sube a Drive las páginas que no llegaron a subirse. True si al terminar están todas."""
    doc = repositorio.cargar(conn, doc_id)
    if not doc or not falta_en_nube(doc):
        return False
    carpeta = f"entrada/{doc['creado_en']:%Y-%m}"

    def subir(ruta: Path | None) -> str | None:
        if ruta is None or not ruta.exists():
            return None
        try:
            return almacen_nube.guardar(ruta, carpeta, ruta.name)
        except Exception:  # noqa: BLE001 - se puede volver a intentar
            return None

    completo = True
    if not doc["foto_drive_id"]:
        drive_id = subir(asegurar_foto_local(doc, None, dir_cache))
        if drive_id:
            repositorio.marcar_foto_nube(conn, doc_id, drive_id)
        completo = bool(drive_id)
    for pg in doc["paginas"]:
        if not pg["foto_drive_id"]:
            drive_id = subir(Path(pg["foto_ruta"]) if pg["foto_ruta"] else None)
            if drive_id:
                repositorio.marcar_pagina_nube(conn, doc_id, pg["orden"], drive_id)
            completo = completo and bool(drive_id)
    conn.commit()
    return completo


def releer(conn, doc_id: int, lector: Lector, modelo: str, dir_trabajo: Path = Path("/tmp/comanda"),
           almacen_nube=None) -> Lectura:
    """Vuelve a leer la foto de un documento pendiente con otro modelo."""
    doc = repositorio.cargar(conn, doc_id)
    originales = asegurar_paginas_locales(doc, almacen_nube, Path(dir_trabajo) / "cache")
    if len(originales) < 1 + len(doc["paginas"]):
        return Lectura(None, modelo, 0, 0, 0.0, 0.0, error="faltan fotos en este equipo y en Drive")
    reducidas = [imagen.reducir(o, Path(dir_trabajo) / f"{doc_id}_{i}.reducida.jpg") for i, o in enumerate(originales)]
    uno = len(originales) == 1
    lectura = _sin_presupuesto(conn, modelo) or _leer_seguro(
        lector, reducidas[0] if uno else reducidas, originales[0] if uno else originales, modelo)
    if lectura.documento is None:  # no se pierde lo leído antes
        repositorio.anotar_intento(conn, doc_id, lectura, modelo)
    else:
        repositorio.guardar_lectura(conn, doc_id, lectura, modelo)
    conn.commit()
    return lectura
