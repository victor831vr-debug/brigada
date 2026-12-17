"""Conexión a Postgres (local o Supabase) a partir de DATABASE_URL."""

from __future__ import annotations

import os

import psycopg
from psycopg.rows import dict_row


def conectar(url: str | None = None) -> psycopg.Connection:
    """Abre una conexión nueva. Úsala con `with`: confirma al salir bien y deshace si hay error.

    En Supabase, usa la cadena del *Session pooler* (la conexión directa es solo IPv6 y
    muchos entornos, Codespaces incluido, no la alcanzan).
    """
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Falta DATABASE_URL. Mira .env.example y el README.")
    return psycopg.connect(url, row_factory=dict_row)
