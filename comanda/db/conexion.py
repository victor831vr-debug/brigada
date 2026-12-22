"""Conexión a Postgres (local o Supabase) a partir de DATABASE_URL.

La cadena se separa a mano en usuario, contraseña, servidor, puerto y base en lugar de dejarla a un
analizador de URL estándar. Así una contraseña con símbolos como «/», «?» o «#» sin codificar, que
rompe las URL normales, sigue funcionando. La contraseña puede llevar cualquier carácter salvo que
tenga un «%» que no sea una codificación válida (en ese caso se toma tal cual).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

SIMBOLOS_RESERVADOS = "/?#@:[] "  # rompen una URL estándar si van sin codificar en la contraseña


@dataclass(frozen=True)
class PartesURL:
    usuario: str
    contrasena: str | None
    host: str
    puerto: str | None     # texto, para poder avisar si no es un número
    base: str
    parametros: str        # lo que va detrás de «?» en la base, p. ej. sslmode=require
    contrasena_cruda: str | None = None  # tal como está escrita, antes de decodificar


class CadenaInvalida(ValueError):
    """La cadena no tiene forma de URL de Postgres. El mensaje no incluye ningún valor."""


def _decodificar(contrasena: str) -> str:
    # Un «%» que no va seguido de dos cifras hexadecimales no es una codificación: se toma literal.
    return contrasena if re.search(r"%(?![0-9A-Fa-f]{2})", contrasena) else unquote(contrasena)


def separar(url: str) -> PartesURL:
    """Separa `postgresql://usuario:contraseña@host:puerto/base?parametros`.

    El usuario y la contraseña se separan del servidor por la **última** «@», y la contraseña
    empieza en el primer «:» del usuario. Lanza CadenaInvalida con un mensaje sin valores.
    """
    m = re.match(r"^postgres(?:ql)?://(.*)$", url.strip(), re.S)
    if not m:
        raise CadenaInvalida("no empieza por «postgresql://»")
    resto = m.group(1)
    usuario, contrasena, cruda = "", None, None
    if "@" in resto:
        info, resto = resto.rsplit("@", 1)
        usuario, dos_puntos, cruda = info.partition(":")
        contrasena = _decodificar(cruda) if dos_puntos else None
        cruda = cruda if dos_puntos else None
        usuario = unquote(usuario)
    servidor, barra, ruta = resto.partition("/")
    base, _, parametros = ruta.partition("?")
    host, dos_puntos, puerto = servidor.rpartition(":") if ":" in servidor else (servidor, "", "")
    if not dos_puntos:
        host, puerto = servidor, ""
    return PartesURL(usuario, contrasena, unquote(host), puerto or None, unquote(base) if barra else "",
                     parametros, cruda)


def simbolos_en_contrasena(partes: PartesURL) -> bool:
    """¿La contraseña escrita lleva símbolos que una URL estándar no admite sin codificar?"""
    return bool(partes.contrasena_cruda) and any(c in partes.contrasena_cruda for c in SIMBOLOS_RESERVADOS)


def parametros_psycopg(url: str) -> dict[str, str | int] | None:
    """Argumentos de psycopg.connect equivalentes a la URL, o None si no se puede interpretar."""
    try:
        p = separar(url)
    except CadenaInvalida:
        return None
    if not p.host or not p.base or (p.puerto is not None and not p.puerto.isdigit()):
        return None
    args: dict[str, str | int] = {"host": p.host, "dbname": p.base}
    if p.usuario:
        args["user"] = p.usuario
    if p.contrasena is not None:
        args["password"] = p.contrasena
    if p.puerto:
        args["port"] = int(p.puerto)
    args.update(dict(parse_qsl(p.parametros)))
    return args


def cifrado(args: dict) -> dict[str, str]:
    """Fuera de este equipo la conexión va cifrada o no se abre, salvo que la cadena diga otra cosa.

    Sin esto, el cliente de Postgres acepta seguir sin cifrar si el servidor no lo ofrece.
    """
    host = str(args.get("host") or args.get("hostaddr") or "")
    local = host in ("", "localhost", "127.0.0.1", "::1") or host.startswith("/")
    return {} if local or args.get("sslmode") else {"sslmode": "require"}


def conectar(url: str | None = None, **extra) -> psycopg.Connection:
    """Abre una conexión nueva. Úsala con `with`: confirma al salir bien y deshace si hay error.

    En Supabase, usa la cadena del *Session pooler* (la conexión directa es solo IPv6 y
    muchos entornos, Codespaces incluido, no la alcanzan).
    """
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Falta DATABASE_URL. Mira .env.example y el README.")
    args = parametros_psycopg(url.strip())
    if args is None:
        args = conninfo_to_dict(url.strip())
    return psycopg.connect(row_factory=dict_row, **{**cifrado(args), **args, **extra})
