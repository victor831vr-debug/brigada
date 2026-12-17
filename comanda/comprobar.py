"""Comprobación de la configuración: `python -m comanda.comprobar`.

Dice en español qué falta o está mal en las variables de entorno, la conexión a la base de datos
y el esquema. No imprime nunca el valor de una variable ni la contraseña.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

OK, AVISO, ERROR = "ok", "aviso", "error"
ICONOS = {OK: "✅", AVISO: "⚠️ ", ERROR: "❌"}

TABLAS_ESPERADAS = ["proveedor", "documento_compra", "linea", "aprobacion"]


@dataclass(frozen=True)
class Resultado:
    nivel: str
    texto: str
    # Versión para el informe que se sube al repositorio. None = el mismo texto, que entonces
    # no puede llevar ningún dato de la configuración (host, usuario, puerto, mensajes del servidor).
    publico: str | None = None


def _r(nivel: str, texto: str, publico: str | None = None) -> Resultado:
    return Resultado(nivel, texto, publico)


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
    for nombre in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        valor = env.get(nombre, "")
        if not valor:
            out.append(_r(AVISO, f"Falta {nombre}: sin ella Drive queda sin configurar y las fotos se guardan "
                                 "solo en local (guía: docs/google-drive.md)."))
        elif valor != valor.strip():
            out.append(_r(ERROR, f"{nombre} tiene espacios o un salto de línea al principio o al final."))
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
            out.append(_r(OK, "Puerto 5432: Session pooler, el que usa la app.",
                          "El puerto es el del Session pooler, el que usa la app."))
        elif puerto == 6543:
            out.append(_r(ERROR, "Puerto 6543 es el Transaction pooler. Usa el Session pooler (puerto 5432): "
                                 "en Connect elige «Session pooler».",
                          "El puerto es el del Transaction pooler; hay que usar el del Session pooler."))
        else:
            out.append(_r(AVISO, f"Puerto {puerto}: lo normal en el Session pooler es 5432.",
                          "El puerto no es el habitual del Session pooler."))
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
        out.append(_r(ERROR, f"No se pudo conectar ({type(exc).__name__}): {msg}",
                      f"No se pudo conectar ({type(exc).__name__})."))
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


def comprobar_drive(env: dict[str, str], url: str) -> list[Resultado]:
    """Estado de la conexión con Google Drive: tabla del token, token guardado y si Google lo acepta."""
    import psycopg
    from psycopg.rows import dict_row

    from comanda.almacen import google_auth

    cliente = google_auth.credenciales_cliente(env)
    if cliente is None:
        return [_r(AVISO, "Drive sin configurar: faltan los secretos del cliente de Google.")]
    try:
        with psycopg.connect(url, row_factory=dict_row, connect_timeout=10) as conn:
            hay_tabla = conn.execute("select to_regclass('public.credencial_externa') as t").fetchone()["t"]
            if not hay_tabla:
                return [_r(AVISO, "Falta la tabla del token de Drive. En Supabase, SQL Editor: ejecuta "
                                  "comanda/db/migraciones/002_credenciales.sql.")]
            token = google_auth.cargar_token(conn)
    except Exception as exc:  # noqa: BLE001
        return [_r(AVISO, f"No se pudo leer el token de Drive ({type(exc).__name__}).")]
    estado, _ = google_auth.estado_conexion(cliente, token)
    return [{
        "conectado": _r(OK, "Drive conectado: Google acepta el permiso."),
        "sin_token": _r(AVISO, "Drive aún no está conectado: en la app, pantalla Ajustes, «Conectar con Google»."),
        "caducado": _r(AVISO, "Google ya no acepta el permiso de Drive (caduca a los 7 días en modo prueba): "
                              "en la app, Ajustes, «Reconectar»."),
        "error": _r(AVISO, "No se pudo comprobar Drive con Google; reinténtalo."),
        "sin_cliente": _r(AVISO, "Drive sin configurar."),
    }[estado]]


# --------------------------------------------------------------------------- informe saneado

RAMA_DIAGNOSTICO = "diagnostico"
RUTA_INFORME = Path("diagnostico") / "ultima.txt"


def valores_secretos(env: dict[str, str]) -> set[str]:
    """Todo lo que no debe aparecer jamás en el informe: valores de variables y partes de la cadena."""
    secretos: set[str] = set()
    for nombre in ("ANTHROPIC_API_KEY", "COMANDA_PIN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        v = env.get(nombre, "").strip()
        if len(v) >= (6 if nombre == "COMANDA_PIN" else 4):
            secretos.add(v)
    url = env.get("DATABASE_URL", "").strip()
    if url:
        secretos.add(url)
        try:
            p = urlparse(url)
            puerto = p.port
        except ValueError:
            p, puerto = None, None
        if p is not None:
            usuario = unquote(p.username or "")
            partes = [p.hostname or "", usuario, unquote(p.password or ""), p.password or "",
                      str(puerto) if puerto else "", p.netloc]
            # Id del proyecto de Supabase: en el usuario del pooler y en el host de la conexión directa.
            candidatos = ((r"^postgres\.(.+)$", usuario), (r"^db\.([a-z0-9]+)\.supabase\.co$", p.hostname or ""))
            for patron, texto in candidatos:
                m = re.match(patron, texto)
                if m:
                    partes.append(m.group(1))
            secretos.update(x for x in partes if len(x) >= 4 and x not in ("postgres", "localhost"))
        # Por si la cadena está mal formada: cada trozo largo entre separadores también cuenta.
        secretos.update(x for x in re.split(r"[/@:?#]", url) if len(x) >= 8 and not x.startswith("postgres"))
    return secretos


def informe_publico(secciones: list[tuple[str, list[Resultado]]], env: dict[str, str], hay_error: bool,
                    version: str = "") -> str:
    """Texto del informe, sin ningún dato de la configuración. Falla si detecta un secreto."""
    ahora = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lineas = [f"Diagnóstico de configuración · {ahora}" + (f" · versión {version}" if version else "")]
    for titulo, resultados in secciones:
        lineas.append("")
        lineas.append(titulo)
        for r in resultados:
            lineas.append(f"  {ICONOS[r.nivel]} {r.publico if r.publico is not None else r.texto}")
    lineas += ["", "Resultado: " + ("hay algo que corregir." if hay_error else "todo en orden.")]
    texto = "\n".join(lineas) + "\n"
    for secreto in valores_secretos(env):
        if secreto in texto:
            raise RuntimeError("El informe contenía un dato de la configuración; no se guarda. "
                               "Avisa del fallo sin pegar nada de la terminal.")
    return texto


def _git(args: list[str], cwd: Path, entrada: str | None = None, env: dict[str, str] | None = None) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, input=entrada, capture_output=True, text=True, env=env,
                       check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git {args[0]} falló: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''}")
    return r.stdout.strip()


def subir_informe(texto: str, repo: Path, remoto: str = "origin") -> str:
    """Sube el informe a la rama `diagnostico` sin tocar la rama actual, el índice ni el árbol de trabajo.

    Construye el commit con comandos de bajo nivel de git: la rama solo contiene diagnostico/ultima.txt
    y cada ejecución añade un commit encima del anterior.
    """
    ident = {**os.environ, "GIT_AUTHOR_NAME": "comanda-diagnostico", "GIT_COMMITTER_NAME": "comanda-diagnostico",
             "GIT_AUTHOR_EMAIL": "diagnostico@users.noreply.github.com",
             "GIT_COMMITTER_EMAIL": "diagnostico@users.noreply.github.com"}
    padre = None
    try:
        _git(["fetch", "--quiet", remoto, RAMA_DIAGNOSTICO], repo)
        padre = _git(["rev-parse", "FETCH_HEAD"], repo)
    except RuntimeError:
        pass  # la rama aún no existe
    blob = _git(["hash-object", "-w", "--stdin"], repo, entrada=texto)
    interior = _git(["mktree"], repo, entrada=f"100644 blob {blob}\t{RUTA_INFORME.name}\n")
    raiz = _git(["mktree"], repo, entrada=f"040000 tree {interior}\t{RUTA_INFORME.parent.name}\n")
    args = ["commit-tree", raiz, "-m", "Diagnóstico de configuración"]
    if padre:
        args += ["-p", padre]
    commit = _git(args, repo, env=ident)
    _git(["push", "--quiet", remoto, f"{commit}:refs/heads/{RAMA_DIAGNOSTICO}"], repo)
    return commit


# --------------------------------------------------------------------------- principal

def main(env: dict[str, str] | None = None, argv: list[str] | None = None, repo: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m comanda.comprobar", description=__doc__.split("\n\n")[0])
    parser.add_argument("--guardar", action="store_true",
                        help=f"guarda un informe sin datos sensibles en {RUTA_INFORME} y lo sube a la rama "
                             f"«{RAMA_DIAGNOSTICO}»")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    env = dict(os.environ if env is None else env)
    repo = repo or Path(__file__).resolve().parents[1]

    secciones: list[tuple[str, list[Resultado]]] = [("Variables de entorno", comprobar_variables(env))]
    url = env.get("DATABASE_URL", "").strip()
    if url:
        forma = analizar_url(url)
        secciones.append(("Cadena de conexión", forma))
        if not any(r.nivel == ERROR for r in forma):
            base = comprobar_base(url)
            secciones.append(("Base de datos", base))
            if not any(r.nivel == ERROR for r in base):
                secciones.append(("Google Drive", comprobar_drive(env, url)))

    hay_error = False
    for titulo, resultados in secciones:
        print(f"\n{titulo}")
        for r in resultados:
            print(f"  {ICONOS[r.nivel]} {r.texto}")
            hay_error |= r.nivel == ERROR
    print()
    print("Hay algo que corregir antes de arrancar la app." if hay_error
          else "Todo en orden: ya puedes arrancar con «streamlit run app/Capturar.py».")

    if args.guardar:
        try:
            version = _git(["rev-parse", "--short", "HEAD"], repo)
        except (RuntimeError, OSError):
            version = ""
        texto = informe_publico(secciones, env, hay_error, version)
        destino = repo / RUTA_INFORME
        destino.parent.mkdir(exist_ok=True)
        destino.write_text(texto, encoding="utf-8")
        print(f"\nInforme sin datos sensibles guardado en {RUTA_INFORME}.")
        try:
            subir_informe(texto, repo)
            print(f"Subido a la rama «{RAMA_DIAGNOSTICO}». Ya se puede leer desde el proyecto.")
        except (RuntimeError, OSError) as exc:
            print(f"No se pudo subir a la rama «{RAMA_DIAGNOSTICO}» ({exc}).")
            print(f"Pega aquí el resultado de:  cat {RUTA_INFORME}   (no lleva ningún dato sensible).")
    return 1 if hay_error else 0


if __name__ == "__main__":
    sys.exit(main())
