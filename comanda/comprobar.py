"""Comprobación de la configuración: `python -m comanda.comprobar`.

Dice en español qué falta o está mal en las variables de entorno, la conexión a la base de datos
y el esquema. No imprime nunca el valor de una variable ni la contraseña.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from urllib.parse import urlparse

OK, AVISO, ERROR = "ok", "aviso", "error"
ICONOS = {OK: "✅", AVISO: "⚠️ ", ERROR: "❌"}

TABLAS_ESPERADAS = ["proveedor", "documento_compra", "linea", "aprobacion"]


@dataclass(frozen=True)
class Resultado:
    nivel: str
    texto: str


def _r(nivel: str, texto: str) -> Resultado:
    return Resultado(nivel, texto)


# --------------------------------------------------------------------------- variables

def comprobar_variables(env: dict[str, str]) -> list[Resultado]:
    out: list[Resultado] = []
    for nombre, obligatoria in (("DATABASE_URL", True), ("COMANDA_PIN", True), ("ANTHROPIC_API_KEY", False)):
        valor = env.get(nombre)
        if not valor:
            if obligatoria:
                out.append(_r(ERROR, f"Falta {nombre}. Créala como secreto de Codespaces y reinicia el Codespace."))
            else:
                out.append(_r(AVISO, "Falta ANTHROPIC_API_KEY: la app funcionará en modo demo, sin leer con Claude."))
            continue
        if valor != valor.strip():
            out.append(_r(ERROR, f"{nombre} tiene espacios o un salto de línea al principio o al final. "
                                 "Vuelve a pegarla sin ellos."))
        else:
            out.append(_r(OK, f"{nombre} existe."))
    pin = env.get("COMANDA_PIN", "")
    if pin and len(pin.strip()) < 4:
        out.append(_r(AVISO, "COMANDA_PIN es muy corto. Mejor de 6 cifras o más."))
    clave = env.get("ANTHROPIC_API_KEY", "").strip()
    if clave and not clave.startswith("sk-ant-"):
        out.append(_r(AVISO, "ANTHROPIC_API_KEY no empieza por «sk-ant-»: revisa que sea una clave de la API."))
    return out


# --------------------------------------------------------------------------- cadena de conexión

def analizar_url(url: str) -> list[Resultado]:
    """Revisa la forma de DATABASE_URL sin conectar y sin devolver ninguna parte secreta."""
    out: list[Resultado] = []
    if not re.match(r"^postgres(ql)?://", url):
        return [_r(ERROR, "DATABASE_URL debe empezar por «postgresql://».")]
    if "[" in url or "]" in url:
        out.append(_r(ERROR, "DATABASE_URL conserva corchetes: sustituye [TU-CONTRASEÑA] por la contraseña, "
                             "sin corchetes."))
    resto = url.split("://", 1)[1]
    if resto.count("@") > 1:
        out.append(_r(ERROR, "La contraseña contiene una «@» sin codificar. Cámbiala por %40 en la cadena "
                             "(o genera otra contraseña sin símbolos)."))
    try:
        p = urlparse(url)
    except ValueError:
        out.append(_r(ERROR, "DATABASE_URL no tiene un formato válido (revisa corchetes y símbolos de la "
                             "contraseña)."))
        return out
    try:
        puerto = p.port
    except ValueError:
        puerto = None
        out.append(_r(ERROR, "El puerto de DATABASE_URL no es un número: suele ser una contraseña con «:» o "
                             "«/» sin codificar."))
    if not p.path or not re.fullmatch(r"/[^/]+", p.path):
        out.append(_r(ERROR, "La cadena no acaba en «/postgres» (nombre de la base). Una «/», «?» o «#» en "
                             "la contraseña la rompe: codifícala o genera otra sin símbolos."))
    if p.password and re.search(r"%(?![0-9A-Fa-f]{2})", p.password):
        out.append(_r(ERROR, "La contraseña contiene un «%» que no es una codificación válida (usa %25)."))
    if p.password is None and p.hostname and p.hostname not in ("localhost", "127.0.0.1", "::1"):
        out.append(_r(ERROR, "La cadena no lleva contraseña."))
    if out and any(r.nivel == ERROR for r in out):
        return out  # el resto de comprobaciones no tendría sentido

    host = p.hostname or ""
    usuario = p.username or ""
    if host.endswith("pooler.supabase.com"):
        out.append(_r(OK, "El servidor es un pooler de Supabase."))
        if puerto == 5432:
            out.append(_r(OK, "Puerto 5432: Session pooler, el que usa la app."))
        elif puerto == 6543:
            out.append(_r(ERROR, "Puerto 6543 es el Transaction pooler. Usa el Session pooler (puerto 5432): "
                                 "en Connect elige «Session pooler»."))
        else:
            out.append(_r(AVISO, f"Puerto {puerto}: lo normal en el Session pooler es 5432."))
        if not usuario.startswith("postgres."):
            out.append(_r(ERROR, "En el pooler el usuario debe ser «postgres.<id-del-proyecto>», no solo "
                                 "«postgres». Copia la cadena del Session pooler tal cual."))
    elif re.match(r"^db\.[a-z0-9]+\.supabase\.co$", host):
        out.append(_r(ERROR, "Es la conexión directa de Supabase (db.xxx.supabase.co), que solo funciona por "
                             "IPv6 y desde Codespaces suele fallar. Usa la del Session pooler."))
    elif host in ("localhost", "127.0.0.1", "::1"):
        out.append(_r(AVISO, "La base es local: vale para probar, pero no para el uso real desde el móvil."))
    else:
        out.append(_r(AVISO, "El servidor no es de Supabase; si es otro Postgres, ignora este aviso."))
    return out


# --------------------------------------------------------------------------- base de datos

PISTAS = [
    ("tenant or user not found", "Supabase no reconoce el usuario o el proyecto: copia de nuevo la cadena del "
                                 "Session pooler (el usuario lleva el id del proyecto)."),
    ("password authentication failed", "La contraseña no es la de la base de datos del proyecto. Si no la "
                                       "recuerdas, restablécela en Supabase (Project Settings → Database) y "
                                       "actualiza el secreto."),
    ("could not translate host name", "No se encuentra el servidor: revisa el host de la cadena."),
    ("name or service not known", "No se encuentra el servidor: revisa el host de la cadena."),
    ("timeout", "La conexión no responde: revisa la región y que el proyecto de Supabase no esté pausado."),
    ("network is unreachable", "El Codespace no alcanza ese servidor (típico de la conexión directa por IPv6). "
                               "Usa el Session pooler."),
]


def _limpiar(mensaje: str, url: str) -> str:
    """Quita del mensaje de error cualquier rastro de la contraseña o de la cadena."""
    p = urlparse(url)
    for secreto in (url, p.password or ""):
        if secreto:
            mensaje = mensaje.replace(secreto, "***")
    return " ".join(mensaje.split())[:300]


def comprobar_base(url: str) -> list[Resultado]:
    import psycopg
    from psycopg.rows import dict_row

    out: list[Resultado] = []
    try:
        conn = psycopg.connect(url, row_factory=dict_row, connect_timeout=10)
    except Exception as exc:  # noqa: BLE001
        msg = _limpiar(str(exc), url)
        pista = next((t for k, t in PISTAS if k in msg.lower()), None)
        out.append(_r(ERROR, f"No se pudo conectar ({type(exc).__name__}): {msg}"))
        if pista:
            out.append(_r(ERROR, f"Pista: {pista}"))
        return out

    with conn:
        version = int(conn.execute("show server_version_num").fetchone()["server_version_num"])
        out.append(_r(OK, "La conexión funciona."))
        if version < 150000:
            out.append(_r(ERROR, f"Postgres {version // 10000} es demasiado antiguo: hace falta 15 o superior."))

        tablas = {f["tablename"] for f in conn.execute(
            "select tablename from pg_tables where schemaname = 'public'").fetchall()}
        faltan = [t for t in TABLAS_ESPERADAS if t not in tablas]
        if faltan:
            out.append(_r(ERROR, "El esquema no está aplicado (faltan: " + ", ".join(faltan) + "). En Supabase: "
                                 "SQL Editor → New query, pega el contenido de comanda/db/schema.sql y pulsa Run."))
            return out
        tiene_origen = conn.execute(
            "select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'documento_compra' and column_name = 'origen'").fetchone()
        if not tiene_origen:
            out.append(_r(ERROR, "Hay un esquema antiguo (de la fase 0): falta la columna documento_compra.origen. "
                                 "Dímelo y preparo una migración que no borre datos."))
            return out
        out.append(_r(OK, "El esquema está aplicado."))

        sin_rls = [f["tablename"] for f in conn.execute(
            "select tablename from pg_tables where schemaname = 'public' and not rowsecurity").fetchall()]
        if sin_rls:
            out.append(_r(AVISO, "Tablas sin seguridad por filas (RLS): " + ", ".join(sin_rls) +
                          ". Supabase las expondría por su API pública: "
                          "vuelve a ejecutar la parte final de schema.sql."))
        else:
            out.append(_r(OK, "Todas las tablas tienen RLS activado (cerradas a la API pública de Supabase)."))
    return out


# --------------------------------------------------------------------------- principal

def main(env: dict[str, str] | None = None) -> int:
    env = dict(os.environ if env is None else env)
    secciones: list[tuple[str, list[Resultado]]] = [("Variables de entorno", comprobar_variables(env))]
    url = env.get("DATABASE_URL", "").strip()
    if url:
        forma = analizar_url(url)
        secciones.append(("Cadena de conexión", forma))
        if not any(r.nivel == ERROR for r in forma):
            secciones.append(("Base de datos", comprobar_base(url)))

    hay_error = False
    for titulo, resultados in secciones:
        print(f"\n{titulo}")
        for r in resultados:
            print(f"  {ICONOS[r.nivel]} {r.texto}")
            hay_error |= r.nivel == ERROR
    print()
    if hay_error:
        print("Hay algo que corregir antes de arrancar la app.")
        return 1
    print("Todo en orden: ya puedes arrancar con «streamlit run app/Capturar.py».")
    return 0


if __name__ == "__main__":
    sys.exit(main())
