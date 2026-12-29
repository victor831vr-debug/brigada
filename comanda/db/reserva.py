"""Conexiones que se reutilizan de una pantalla a otra.

Abrir una conexión con una base remota (red, cifrado y contraseña) cuesta varias veces más que una consulta, y una
pantalla como la Bandeja usa varias en cada carga. Aquí se guardan abiertas un rato.
"""

from __future__ import annotations

import queue
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress

import psycopg
from psycopg.pq import TransactionStatus

SEGUNDOS_EN_REPOSO = 60.0   # pasado este tiempo se abre otra: el servidor o la red pueden haberla cortado
MAXIMO_EN_REPOSO = 3


class Reserva:
    def __init__(self, abrir: Callable[[], psycopg.Connection]) -> None:
        self._abrir = abrir
        self._libres: queue.LifoQueue = queue.LifoQueue()

    @contextmanager
    def prestar(self, caduca: float = SEGUNDOS_EN_REPOSO) -> Iterator[psycopg.Connection]:
        """Como `with conectar()`: confirma al salir bien y deshace si algo corta el bloque."""
        conn = self._sacar(caduca)
        try:
            yield conn
            if not conn.closed:
                conn.commit()
        except BaseException:  # también cuando Streamlit corta la pantalla para volver a dibujarla
            with suppress(Exception):
                conn.rollback()
            raise
        finally:
            self._devolver(conn)

    def _sacar(self, caduca: float) -> psycopg.Connection:
        while True:
            try:
                conn, desde = self._libres.get_nowait()
            except queue.Empty:
                return self._abrir()
            if not conn.closed and time.monotonic() - desde < caduca:
                return conn
            conn.close()

    def _devolver(self, conn: psycopg.Connection) -> None:
        sana = not conn.closed and not conn.broken and conn.info.transaction_status == TransactionStatus.IDLE
        if sana and self._libres.qsize() < MAXIMO_EN_REPOSO:
            self._libres.put((conn, time.monotonic()))
        else:
            conn.close()
