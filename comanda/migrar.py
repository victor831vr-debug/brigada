"""Aplica las migraciones pendientes: `python -m comanda.migrar`.

Enseña el SQL pendiente, pide confirmación y aplica cada archivo de `comanda/db/migraciones` entero o
nada. Lo aplicado queda anotado, con su fecha, en la tabla `migracion_aplicada`.

Las migraciones 002 a 009 pudieron pegarse a mano en Supabase antes de que existiera este comando. Si
lo que crea cada una ya está en la base, se anota como aplicada y no se vuelve a ejecutar. A partir de
la 010 solo cuenta lo anotado, así que cada migración nueva debe poder ejecutarse más de una vez.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from comanda.db.conexion import conectar

CARPETA = Path(__file__).resolve().parent / "db" / "migraciones"
TABLA = "migracion_aplicada"
CERROJO = 724_001  # número cualquiera: impide que dos ejecuciones a la vez apliquen lo mismo


def _tabla(nombre: str) -> str:
    return f"select to_regclass('public.{nombre}') is not null as hay"


def _columna(tabla: str, columna: str) -> str:
    return ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            f"and table_name = '{tabla}' and column_name = '{columna}') as hay")


# Señal de que una migración anterior a este comando ya está en la base. Lista cerrada: no se amplía.
SENALES = {
    "002_credenciales.sql": _tabla("credencial_externa"),
    "003_metricas_y_tipos.sql": _tabla("lectura_intento"),
    "004_lectura_por_intento.sql": _columna("lectura_intento", "lectura"),
    "005_paginas.sql": _tabla("documento_pagina"),
    "006_emparejamiento.sql": _columna("linea", "emparejado_por"),
    "007_alertas_y_ofertas.sql": _tabla("alerta_precio"),
    "008_pedidos.sql": _tabla("existencia_confirmada"),
    "009_mensajes.sql": _tabla("mensaje"),
}


class NoSePuede(Exception):
    """La base o un archivo no están en condiciones de migrar. El mensaje es para la persona."""


@dataclass(frozen=True)
class Estado:
    anotadas: dict          # nombre -> (fecha, como)
    ya_estaban: list[Path]  # están en la base pero sin anotar
    pendientes: list[Path]


def _hay(conn, consulta: str) -> bool:
    return conn.execute(consulta).fetchone()["hay"]


def revisar(conn, carpeta: Path = CARPETA) -> Estado:
    """Solo lee. Reparte los archivos entre anotados, ya presentes y pendientes."""
    if not (_hay(conn, _tabla("proveedor")) and _hay(conn, _columna("documento_compra", "origen"))):
        raise NoSePuede("La base no tiene el esquema inicial. En Supabase, SQL Editor, ejecuta "
                        "comanda/db/schema.sql (guía: docs/supabase.md).")
    anotadas = {}
    if _hay(conn, _tabla(TABLA)):
        anotadas = {f["nombre"]: (f["aplicada_en"], f["como"])
                    for f in conn.execute(f"select nombre, aplicada_en, como from {TABLA}").fetchall()}
    ya_estaban, pendientes = [], []
    for archivo in sorted(carpeta.glob("*.sql")):
        if archivo.name in anotadas:
            continue
        senal = SENALES.get(archivo.name)
        (ya_estaban if senal and _hay(conn, senal) else pendientes).append(archivo)
    return Estado(anotadas, ya_estaban, pendientes)


def sql_sin_transaccion(archivo: Path) -> str:
    """El SQL del archivo sin su `begin;` y `commit;`: la transacción la abre este comando.

    Con ellos, el `commit` del archivo confirmaría los cambios antes de anotarlos. Cualquier otro
    control de transacción se rechaza, porque rompería el «entera o nada».
    """
    sql = re.sub(r"(?im)^[ \t]*(begin|commit)[ \t]*;[ \t]*(--.*)?$", "", archivo.read_text(encoding="utf-8"))
    sin_comentarios = re.sub(r"--[^\n]*|/\*.*?\*/", "", sql, flags=re.S)
    if re.search(r"(?i)(^|;)\s*(begin\s*;|commit\b|rollback\b|abort\b|start\s+transaction\b)", sin_comentarios):
        raise NoSePuede(f"{archivo.name} controla la transacción por su cuenta; no se ejecuta.")
    return sql


def _preparar_registro(conn) -> None:
    conn.execute(f"create table if not exists {TABLA} ("
                 "nombre text primary key, "
                 "aplicada_en timestamptz not null default now(), "
                 "como text not null check (como in ('comando', 'ya_estaba')))")
    conn.execute(f"alter table {TABLA} enable row level security")  # cerrada a la API pública de Supabase


def anotar_presentes(conn, archivos: list[Path]) -> None:
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(%s)", (CERROJO,))
        _preparar_registro(conn)
        for archivo in archivos:
            conn.execute(f"insert into {TABLA} (nombre, como) values (%s, 'ya_estaba') on conflict do nothing",
                         (archivo.name,))


def aplicar(conn, archivo: Path) -> bool:
    """Ejecuta una migración y la anota en la misma transacción. False si otra ejecución se adelantó."""
    sql = sql_sin_transaccion(archivo)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(%s)", (CERROJO,))
        conn.execute("set local lock_timeout = '15s'")  # mejor fallar que quedarse esperando a la app
        _preparar_registro(conn)
        if conn.execute(f"select 1 from {TABLA} where nombre = %s", (archivo.name,)).fetchone():
            return False
        conn.execute(sql)
        conn.execute(f"insert into {TABLA} (nombre, como) values (%s, 'comando')", (archivo.name,))
    return True


def _historial(anotadas: dict) -> None:
    for nombre, (fecha, como) in sorted(anotadas.items()):
        cuando = fecha.astimezone(ZoneInfo("Europe/Madrid")).strftime("%d/%m/%Y %H:%M")
        texto = "aplicada con este comando el" if como == "comando" else "ya estaba; anotada el"
        print(f"  ✅ {nombre}: {texto} {cuando}")


def _confirmar(pregunta: str, preguntar) -> bool:
    try:
        return preguntar(f"\n{pregunta} Escribe «si» y pulsa Intro: ").strip().lower() in ("si", "sí")
    except (EOFError, KeyboardInterrupt):
        return False


def main(env: dict[str, str] | None = None, argv: list[str] | None = None, carpeta: Path = CARPETA,
         preguntar=input) -> int:
    argparse.ArgumentParser(prog="python -m comanda.migrar", description=__doc__.split("\n\n")[0]).parse_args(
        argv if argv is not None else sys.argv[1:])
    env = os.environ if env is None else env
    url = env.get("DATABASE_URL", "").strip()
    if not url:
        print("❌ Falta DATABASE_URL. Ejecuta «python -m comanda.comprobar» para ver qué pasa.")
        return 1
    try:
        conn = conectar(url, connect_timeout=10, autocommit=True)
    except Exception as exc:  # noqa: BLE001 - el mensaje puede llevar datos de la conexión
        print(f"❌ No se pudo conectar ({type(exc).__name__}). "
              "Ejecuta «python -m comanda.comprobar» para ver por qué.")
        return 1

    with conn:
        try:
            estado = revisar(conn, carpeta)
            for archivo in estado.pendientes:
                sql_sin_transaccion(archivo)  # un archivo que no se puede ejecutar se avisa antes de empezar

            if estado.anotadas:
                print("\nAnotadas:")
                _historial(estado.anotadas)
            if estado.ya_estaban:
                print("\nYa están en la base. Solo se anotan, NO se vuelven a ejecutar:")
                for archivo in estado.ya_estaban:
                    print(f"  • {archivo.name}")
            for archivo in estado.pendientes:
                print(f"\n{'=' * 70}\nPENDIENTE: {archivo.name}\n{'=' * 70}")
                print(archivo.read_text(encoding="utf-8").rstrip())

            if not estado.ya_estaban and not estado.pendientes:
                print("\nNo hay nada pendiente. La base está al día.")
                return 0
            if estado.pendientes:
                nombres = ", ".join(a.name for a in estado.pendientes)
                pregunta = f"¿Aplicar en la base {len(estado.pendientes)} migración(es) ({nombres})?"
            else:
                pregunta = "¿Anotarlas como aplicadas?"
            if not _confirmar(pregunta, preguntar):
                print("Cancelado. No se ha cambiado nada.")
                return 1

            if estado.ya_estaban:
                anotar_presentes(conn, estado.ya_estaban)
                print(f"✅ {len(estado.ya_estaban)} anotada(s) sin ejecutar.")
        except NoSePuede as exc:
            print(f"❌ {exc}")
            return 1
        except psycopg.Error as exc:
            print(f"❌ No se ha podido leer o anotar en la base: {exc.diag.message_primary or type(exc).__name__}")
            return 1

        for archivo in estado.pendientes:
            try:
                nueva = aplicar(conn, archivo)
            except psycopg.Error as exc:
                print(f"❌ {archivo.name} ha fallado y no se ha aplicado nada de ella: "
                      f"{exc.diag.message_primary or type(exc).__name__}")
                print("Las siguientes no se han intentado. Copia este mensaje en el proyecto.")
                return 1
            print(f"✅ {archivo.name} " + ("aplicada." if nueva else "ya la había aplicado otra ejecución."))
    print("\nHecho. Comprueba con «python -m comanda.comprobar».")
    return 0


if __name__ == "__main__":
    sys.exit(main())
