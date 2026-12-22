"""Almacén de fotos en Google Drive (OAuth de la cuenta personal, permiso `drive.file`).

Con `drive.file` la app solo ve los archivos y carpetas que ella misma crea, nunca el resto del
Drive. Estructura: `Comanda/entrada/AAAA-MM/` para lo recién subido y `Comanda/<Proveedor>/AAAA-MM/`
cuando el documento se aprueba.
"""

from __future__ import annotations

import mimetypes
import re
import threading
from functools import wraps
from pathlib import Path
from typing import Any

SCOPE = "https://www.googleapis.com/auth/drive.file"
TOKEN_URI = "https://oauth2.googleapis.com/token"
MIME_CARPETA = "application/vnd.google-apps.folder"


def _nombre_seguro(texto: str) -> str:
    """Un nombre válido para Drive: sin barras ni caracteres de control, y no vacío."""
    limpio = re.sub(r"[\x00-\x1f/\\]+", " ", texto).strip()
    return limpio[:120] or "sin nombre"


def _q(texto: str) -> str:
    """Escapa un valor para una consulta de Drive (`name = '...'`)."""
    return texto.replace("\\", "\\\\").replace("'", "\\'")


def credenciales(client_id: str, client_secret: str, refresh_token: str):
    from google.oauth2.credentials import Credentials

    return Credentials(token=None, refresh_token=refresh_token, token_uri=TOKEN_URI,
                       client_id=client_id, client_secret=client_secret, scopes=[SCOPE])


def servicio_drive(creds) -> Any:
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _de_uno_en_uno(metodo):
    """El cliente de Google no es seguro entre hilos, y la app comparte uno entre todas las pantallas abiertas."""
    @wraps(metodo)
    def envuelto(self, *args, **kwargs):
        with self._cerrojo:
            return metodo(self, *args, **kwargs)
    return envuelto


class AlmacenGoogleDrive:
    """Implementa AlmacenFotos. `servicio` es el cliente de la API de Drive v3 (o un doble en los tests)."""

    def __init__(self, servicio: Any, carpeta_raiz: str = "Comanda"):
        self.servicio = servicio
        self.raiz = carpeta_raiz
        self._carpetas: dict[str, str] = {}
        self._cerrojo = threading.Lock()

    # -- carpetas -----------------------------------------------------------------------
    def _carpeta(self, ruta: str) -> str:
        """Id de la carpeta `Comanda/<ruta>`, creándola si no existe."""
        partes = [self.raiz, *[_nombre_seguro(p) for p in ruta.split("/") if p.strip()]]
        padre, acumulada = None, ""
        for nombre in partes:
            acumulada += "/" + nombre
            if acumulada not in self._carpetas:
                self._carpetas[acumulada] = self._buscar_o_crear(nombre, padre)
            padre = self._carpetas[acumulada]
        return padre  # type: ignore[return-value]

    def _buscar_o_crear(self, nombre: str, padre: str | None) -> str:
        consulta = f"name = '{_q(nombre)}' and mimeType = '{MIME_CARPETA}' and trashed = false"
        consulta += f" and '{padre}' in parents" if padre else " and 'root' in parents"
        res = self.servicio.files().list(q=consulta, fields="files(id)", pageSize=1, spaces="drive").execute()
        if res.get("files"):
            return res["files"][0]["id"]
        cuerpo: dict[str, Any] = {"name": nombre, "mimeType": MIME_CARPETA}
        if padre:
            cuerpo["parents"] = [padre]
        return self.servicio.files().create(body=cuerpo, fields="id").execute()["id"]

    # -- operaciones --------------------------------------------------------------------
    @_de_uno_en_uno
    def guardar(self, ruta_local: Path, carpeta: str, nombre: str) -> str:
        """Sube la foto a `Comanda/<carpeta>` y devuelve el id del archivo en Drive."""
        from googleapiclient.http import MediaFileUpload

        ruta_local = Path(ruta_local)
        mime = mimetypes.guess_type(ruta_local.name)[0] or "application/octet-stream"
        media = MediaFileUpload(str(ruta_local), mimetype=mime, resumable=True)
        cuerpo = {"name": _nombre_seguro(nombre), "parents": [self._carpeta(carpeta)]}
        return self.servicio.files().create(body=cuerpo, media_body=media, fields="id").execute()["id"]

    @_de_uno_en_uno
    def archivar(self, file_id: str, carpeta: str, nombre: str) -> None:
        """Mueve el archivo a `Comanda/<carpeta>` y lo renombra (al aprobar el documento)."""
        actual = self.servicio.files().get(fileId=file_id, fields="parents").execute().get("parents", [])
        destino = self._carpeta(carpeta)
        self.servicio.files().update(
            fileId=file_id, addParents=destino, removeParents=",".join(p for p in actual if p != destino),
            body={"name": _nombre_seguro(nombre)}, fields="id").execute()

    @_de_uno_en_uno
    def descargar(self, file_id: str, destino: Path) -> Path:
        """Baja el archivo a `destino`. Sirve para ver la foto en un equipo que no la tiene."""
        from googleapiclient.http import MediaIoBaseDownload

        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with destino.open("wb") as f:
            descarga = MediaIoBaseDownload(f, self.servicio.files().get_media(fileId=file_id))
            hecho = False
            while not hecho:
                _, hecho = descarga.next_chunk()
        return destino
