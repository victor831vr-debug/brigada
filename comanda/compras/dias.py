"""Los festivos y los días especiales que se marcan en el calendario.

Cada día tiene una sola marca. Un festivo sigue siéndolo aunque se le apunte que se espera más o menos gente: ese día
no hay reparto. Los festivos se cargan de un archivo que sube la persona, porque los de cada municipio dirían dónde
está el local y no pueden ir en el repositorio.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from datetime import date, timedelta

from comanda.textos import una_linea

MARGEN = (-90.0, 300.0)         # cuánto menos o cuánto más se puede esperar un día, en tanto por ciento
MAXIMO_DIAS = 62                # de una vez
MAXIMO_FILAS = 400              # de un archivo
NOMBRE_MAXIMO = 60
NOTA_MAXIMA = 200


def leer_festivos(texto: str) -> list[tuple[date, str]]:
    """Un archivo con la cabecera `fecha,nombre` y las fechas como 2027-01-01."""
    filas = list(csv.reader(texto.lstrip("\ufeff").splitlines()))
    if not filas or [x.strip().lower() for x in filas[0]] != ["fecha", "nombre"]:
        raise ValueError("La primera línea del archivo tiene que ser «fecha,nombre».")
    salida = {}
    for n, fila in enumerate(filas[1:], start=2):
        if not any(x.strip() for x in fila):
            continue
        try:
            fecha, nombre = fila
            dia = date.fromisoformat(fecha.strip())
        except ValueError:
            raise ValueError(f"La línea {n} no se entiende. Cada una es una fecha como 2027-01-01, una coma y el "
                             "nombre.") from None
        salida[dia] = una_linea(nombre, NOMBRE_MAXIMO) or "Festivo"
    if not salida or len(salida) > MAXIMO_FILAS:
        raise ValueError(f"El archivo tiene que traer entre 1 y {MAXIMO_FILAS} días.")
    return sorted(salida.items())


def marcas(conn) -> list[dict]:
    return conn.execute("select fecha, tipo, nombre, extra_pct::float from dia_especial order by fecha").fetchall()


def cargar_festivos(conn, festivos: Sequence[tuple[date, str]]) -> None:
    """Lo que ya estuviera apuntado esos días se conserva: el tanto por ciento, y si ese día se cierra."""
    for dia, nombre in festivos:
        conn.execute("insert into dia_especial (fecha, tipo, nombre) values (%s, 'festivo', %s) on conflict (fecha) "
                     "do update set nombre = excluded.nombre, "
                     "tipo = case when dia_especial.tipo = 'cerrado' then 'cerrado' else 'festivo' end",
                     (dia, nombre))


def notas(conn) -> list[dict]:
    return conn.execute("select id, fecha, texto from dia_nota order by fecha, id").fetchall()


def anotar(conn, desde: date, hasta: date, texto: str) -> None:
    """Una nota en cada día elegido. Es solo para quien la lee: el cálculo de pedidos no la usa."""
    texto = una_linea(texto, NOTA_MAXIMA)
    if not texto:
        raise ValueError("Escribe la nota.")
    for dia in _dias(desde, hasta):
        conn.execute("insert into dia_nota (fecha, texto) values (%s, %s)", (dia, texto))


def quitar_nota(conn, nota_id: int) -> None:
    conn.execute("delete from dia_nota where id = %s", (nota_id,))


def _dias(desde: date, hasta: date) -> list[date]:
    n = (hasta - desde).days + 1
    if not 1 <= n <= MAXIMO_DIAS:
        raise ValueError(f"Elige como mucho {MAXIMO_DIAS} días de una vez.")
    return [desde + timedelta(days=i) for i in range(n)]


def marcar(conn, desde: date, hasta: date, pct: float, nombre: str) -> None:
    """Cuánto más (o menos) se espera. Sin tanto por ciento ni nombre, los días vuelven a ser normales."""
    if not MARGEN[0] <= pct <= MARGEN[1]:
        raise ValueError(f"El tanto por ciento va de {MARGEN[0]:.0f} a {MARGEN[1]:.0f}.")
    nombre = una_linea(nombre, NOMBRE_MAXIMO)
    for dia in _dias(desde, hasta):
        if not pct and not nombre:
            quitar(conn, dia, dia)
            continue
        conn.execute("insert into dia_especial (fecha, tipo, nombre, extra_pct) values (%s, 'especial', %s, %s) "
                     "on conflict (fecha) do update set extra_pct = excluded.extra_pct, "
                     "tipo = case when dia_especial.tipo = 'festivo' then 'festivo' else 'especial' end, "
                     "nombre = case when %s then dia_especial.nombre else excluded.nombre end",
                     (dia, nombre or "Día especial", pct, not nombre))


def cerrar(conn, desde: date, hasta: date, nombre: str) -> None:
    for dia in _dias(desde, hasta):
        conn.execute("insert into dia_especial (fecha, tipo, nombre) values (%s, 'cerrado', %s) on conflict (fecha) "
                     "do update set tipo = 'cerrado', extra_pct = 0",
                     (dia, una_linea(nombre, NOMBRE_MAXIMO) or "Cerrado"))


def quitar(conn, desde: date, hasta: date) -> None:
    """Quita lo apuntado. Los festivos se quedan, sin tanto por ciento."""
    dias = _dias(desde, hasta)
    conn.execute("update dia_especial set extra_pct = 0 where fecha = any(%s) and tipo = 'festivo'", (dias,))
    conn.execute("delete from dia_especial where fecha = any(%s) and tipo <> 'festivo'", (dias,))


def quitar_festivos(conn, desde: date, hasta: date) -> None:
    conn.execute("delete from dia_especial where fecha = any(%s) and tipo = 'festivo'", (_dias(desde, hasta),))
