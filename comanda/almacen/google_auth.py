"""Autorización de Google Drive con el flujo de dispositivo (OAuth 2.0 para dispositivos de entrada limitada).

Pensado para usarse desde el móvil: la app muestra un enlace y un código, la persona autoriza en la
página de Google y la app recoge el token. No hace falta un navegador local ni abrir puertos.
El cliente OAuth debe ser de tipo «TVs y dispositivos de entrada limitada». El permiso es `drive.file`.

El refresh token se guarda en la tabla `credencial_externa` (privada), no en el repositorio.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from comanda.almacen.drive import SCOPE

URL_CODIGO = "https://oauth2.googleapis.com/device/code"
URL_TOKEN = "https://oauth2.googleapis.com/token"
URL_REVOCAR = "https://oauth2.googleapis.com/revoke"
SERVICIO = "google_drive"

# post(url, datos) -> (código HTTP, JSON). Se sustituye en los tests.
Post = Callable[[str, dict], tuple[int, dict]]


def _post(url: str, datos: dict) -> tuple[int, dict]:
    peticion = urllib.request.Request(url, data=urllib.parse.urlencode(datos).encode(), method="POST")
    try:
        with urllib.request.urlopen(peticion, timeout=15) as r:  # noqa: S310 - URL fija de Google
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {"error": "respuesta_no_valida"}


@dataclass(frozen=True)
class Dispositivo:
    device_code: str
    user_code: str
    url: str
    caduca_en: int
    intervalo: int


def credenciales_cliente(env: dict[str, str] | None = None) -> tuple[str, str] | None:
    env = os.environ if env is None else env
    cid, secreto = env.get("GOOGLE_CLIENT_ID", "").strip(), env.get("GOOGLE_CLIENT_SECRET", "").strip()
    return (cid, secreto) if cid and secreto else None


def iniciar(client_id: str, post: Post = _post) -> Dispositivo:
    codigo, r = post(URL_CODIGO, {"client_id": client_id, "scope": SCOPE})
    if codigo != 200 or "device_code" not in r:
        raise RuntimeError(f"Google rechazó la solicitud ({r.get('error', codigo)}). "
                           "Revisa que el cliente sea de tipo «TVs y dispositivos de entrada limitada».")
    return Dispositivo(r["device_code"], r["user_code"], r.get("verification_url", "https://www.google.com/device"),
                       int(r.get("expires_in", 1800)), int(r.get("interval", 5)))


def sondear(client_id: str, client_secret: str, device_code: str, post: Post = _post) -> tuple[str, str | None]:
    """Un intento de recoger el token. Devuelve (estado, refresh_token).

    Estados: «ok», «pendiente», «lento» (espera más entre intentos), «denegado», «caducado» y «error».
    """
    codigo, r = post(URL_TOKEN, {
        "client_id": client_id, "client_secret": client_secret, "device_code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    if codigo == 200 and r.get("refresh_token"):
        return "ok", r["refresh_token"]
    return {"authorization_pending": "pendiente", "slow_down": "lento", "access_denied": "denegado",
            "expired_token": "caducado"}.get(r.get("error", ""), "error"), None


def revocar(refresh_token: str, post: Post = _post) -> None:
    post(URL_REVOCAR, {"token": refresh_token})


# --------------------------------------------------------------------------- token en la base

def guardar_token(conn, refresh_token: str) -> None:
    conn.execute(
        "insert into credencial_externa (servicio, refresh_token) values (%s, %s) "
        "on conflict (servicio) do update set refresh_token = excluded.refresh_token, actualizado_en = now()",
        (SERVICIO, refresh_token))


def cargar_token(conn) -> str | None:
    fila = conn.execute("select refresh_token from credencial_externa where servicio = %s", (SERVICIO,)).fetchone()
    return fila["refresh_token"] if fila else None


def borrar_token(conn) -> None:
    conn.execute("delete from credencial_externa where servicio = %s", (SERVICIO,))


def estado_conexion(client: tuple[str, str] | None, refresh_token: str | None) -> tuple[str, str]:
    """Comprueba con Google si el token sigue valiendo. Devuelve (estado, explicación).

    Estados: «sin_cliente», «sin_token», «conectado», «caducado» y «error».
    """
    if client is None:
        return "sin_cliente", "Faltan GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET."
    if not refresh_token:
        return "sin_token", "Drive no está conectado todavía."
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request

    from comanda.almacen.drive import credenciales

    creds = credenciales(client[0], client[1], refresh_token)
    try:
        creds.refresh(Request())
    except RefreshError:
        return "caducado", "Google ya no acepta el permiso (caduca a los 7 días si la app está en modo prueba)."
    except (TransportError, OSError) as exc:
        return "error", f"No se pudo hablar con Google ({type(exc).__name__})."
    return "conectado", "Drive conectado."
