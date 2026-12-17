"""Dónde se guardan las fotos de facturas y albaranes.

Flujo previsto para la app de captura (fase 1):

    foto ──┬── AlmacenFotos.guardar()   -> copia en Google Drive (carpeta proveedor/AAAA-MM)
           └── leer_documento()         -> líneas extraídas, pendientes de validar

Las dos cosas se lanzan a la vez; el id del archivo se guarda en
documento_compra.foto_drive_id para poder abrir el original desde la bandeja.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Protocol


class AlmacenFotos(Protocol):
    def guardar(self, ruta_local: Path, carpeta: str, nombre: str) -> str:
        """Guarda la foto y devuelve una referencia (ruta o id) para la base de datos."""
        ...


class AlmacenLocal:
    """Copia las fotos en una carpeta local. Sirve para desarrollo y pruebas."""

    def __init__(self, raiz: Path):
        self.raiz = Path(raiz)

    def guardar(self, ruta_local: Path, carpeta: str, nombre: str) -> str:
        destino = self.raiz / carpeta / nombre
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ruta_local, destino)
        return str(destino)


class AlmacenGoogleDrive:
    """Pendiente para la fase 1.

    Idea: cuenta de servicio de Google con acceso a una carpeta compartida del
    negocio, subida con la API de Drive v3 y una subcarpeta por proveedor y mes.
    """

    def __init__(self, carpeta_raiz_id: str):
        self.carpeta_raiz_id = carpeta_raiz_id

    def guardar(self, ruta_local: Path, carpeta: str, nombre: str) -> str:
        raise NotImplementedError("La subida a Google Drive se implementa en la fase 1.")
