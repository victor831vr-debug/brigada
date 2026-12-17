import os

import pytest

from comanda.comprobar import ERROR, OK, analizar_url, comprobar_base, comprobar_variables, main
from comanda.db.conexion import parametros_psycopg

POOLER = "postgresql://postgres.abcdefgh:Secreta123@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"


def niveles(rs):
    return [r.nivel for r in rs]


def textos(rs):
    return " ".join(r.texto for r in rs)


def test_session_pooler_correcto():
    assert niveles(analizar_url(POOLER)) == [OK, OK]


def test_transaction_pooler_es_error():
    assert "Transaction pooler" in textos(analizar_url(POOLER.replace(":5432", ":6543")))


def test_conexion_directa_es_error():
    url = "postgresql://postgres:Secreta123@db.abcdefgh.supabase.co:5432/postgres"
    assert "IPv6" in textos(analizar_url(url))


def test_usuario_sin_id_de_proyecto():
    url = POOLER.replace("postgres.abcdefgh", "postgres")
    assert "postgres.<id-del-proyecto>" in textos(analizar_url(url))


@pytest.mark.parametrize("url, fragmento", [
    ("postgresql://postgres.a:[TU-CONTRASEÑA]@h.pooler.supabase.com:5432/postgres", "corchetes"),
    ("postgresql://postgres.a@h.pooler.supabase.com:5432/postgres", "no lleva contraseña"),
    ("postgresql://h.pooler.supabase.com:5432/postgres", "no lleva contraseña"),
    ("postgresql://:clave@h.pooler.supabase.com:5432/postgres", "no lleva usuario"),
    ("postgresql://postgres.a:clave@:5432/postgres", "Falta el servidor"),
    ("postgresql://postgres.a:clave@h.pooler.supabase.com:54x2/postgres", "puerto no es un número"),
    ("postgresql://postgres.a:clave@h.pooler.supabase.com:5432", "nombre de la base"),
    ("postgresql://postgres.a:clave@h.pooler.supabase.com:5432/", "nombre de la base"),
    ("postgresql://postgres.a:clave@h.pooler.supabase.com:5432/postgres/mas", "más «/»"),
    ("mysql://x", "postgresql://"),
])
def test_cada_fallo_dice_que_parte_esta_mal(url, fragmento):
    resultado = analizar_url(url)
    assert ERROR in niveles(resultado) and fragmento in textos(resultado)


@pytest.mark.parametrize("clave", ["ab#cd", "ab/cd", "ab?cd", "ab@cd", "ab cd", "a/b#c?d@e", "ab[cd]ef", "ab:cd"])
def test_simbolos_en_la_contrasena_avisan_pero_no_bloquean(clave):
    # Caso real: con «#», «/» o «?» sin codificar, un analizador de URL estándar daba tres errores a la vez
    # (puerto no numérico, sin «/postgres» y sin contraseña) aunque la cadena parecía correcta.
    url = POOLER.replace("Secreta123", clave)
    resultado = analizar_url(url)
    assert ERROR not in niveles(resultado)
    assert "símbolos reservados" in textos(resultado)
    args = parametros_psycopg(url)
    assert args["password"] == clave and args["port"] == 5432 and args["dbname"] == "postgres"
    assert args["host"] == "aws-0-eu-central-1.pooler.supabase.com" and args["user"] == "postgres.abcdefgh"


def test_porcentaje_valido_se_decodifica_e_invalido_es_literal():
    assert parametros_psycopg(POOLER.replace("Secreta123", "pa%40ss"))["password"] == "pa@ss"
    url = POOLER.replace("Secreta123", "100%zz")
    assert parametros_psycopg(url)["password"] == "100%zz"
    assert "«%»" in textos(analizar_url(url)) and ERROR not in niveles(analizar_url(url))


def test_parametros_de_la_cadena_pasan_a_psycopg():
    assert parametros_psycopg(POOLER + "?sslmode=require")["sslmode"] == "require"


def test_contrasena_con_arroba_codificada_vale():
    url = POOLER.replace("Secreta123", "pa%40ss")
    assert ERROR not in niveles(analizar_url(url)) and "símbolos" not in textos(analizar_url(url))


def test_ningun_resultado_contiene_la_contrasena():
    for url in (POOLER, POOLER.replace(":5432", ":6543"), "postgresql://postgres.a:Secreta123@x:99999/postgres"):
        assert "Secreta123" not in textos(analizar_url(url))


def test_variables_ausentes_y_espacios():
    rs = comprobar_variables({"COMANDA_PIN": "123456\n", "DATABASE_URL": POOLER})
    assert niveles(rs).count(ERROR) == 1 and "salto de línea" in textos(rs)
    assert "modo demo" in textos(rs)


def test_variables_completas():
    rs = comprobar_variables({"COMANDA_PIN": "123456", "DATABASE_URL": POOLER, "ANTHROPIC_API_KEY": "sk-ant-xyz",
                              "GOOGLE_CLIENT_ID": "id-cliente", "GOOGLE_CLIENT_SECRET": "secreto-cliente"})
    assert niveles(rs) == [OK] * 5


def test_google_ausente_solo_avisa():
    rs = comprobar_variables({"COMANDA_PIN": "123456", "DATABASE_URL": POOLER, "ANTHROPIC_API_KEY": "sk-ant-xyz"})
    assert ERROR not in niveles(rs) and "Drive" in textos(rs)


def test_no_imprime_valores(capsys):
    main({"COMANDA_PIN": "pin-secreto-77", "DATABASE_URL": POOLER, "ANTHROPIC_API_KEY": "sk-ant-clave-secreta"}, [])
    salida = capsys.readouterr().out
    for secreto in ("pin-secreto-77", "Secreta123", "clave-secreta"):
        assert secreto not in salida


URL_PRUEBA = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL_PRUEBA, reason="sin COMANDA_TEST_DATABASE_URL")
def test_base_con_esquema_y_base_vacia():
    from pathlib import Path

    import psycopg

    esquema = (Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
    vacia = comprobar_base(URL_PRUEBA)
    assert ERROR in niveles(vacia) and "schema.sql" in textos(vacia)
    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute(esquema)
    lista = comprobar_base(URL_PRUEBA)
    assert ERROR not in niveles(lista) and "RLS" in textos(lista)


def test_error_de_conexion_no_filtra_la_contrasena():
    url = "postgresql://postgres.a:Secreta123@127.0.0.1:1/postgres"
    rs = comprobar_base(url)
    assert ERROR in niveles(rs) and "Secreta123" not in textos(rs)


# --------------------------------------------------------------------------- informe saneado y --guardar

import subprocess  # noqa: E402

from comanda.comprobar import RUTA_INFORME, informe_publico, subir_informe  # noqa: E402

SECRETOS = ["projabcdefgh", "S3cretPass99", "pin-muy-secreto", "sk-ant-api03-LLAVESECRETA", "10.20.30.40", "6543",
            "cliente-123456", "GOCSPX-secretoGoogle"]
ENTORNOS = [
    # conexión rechazada: el mensaje de psycopg lleva host y puerto
    {"DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cretPass99@127.0.0.1:1/postgres"},
    # transaction pooler, con usuario y proyecto reales de aspecto
    {"DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cretPass99@aws-0-eu-central-1.pooler.supabase.com:6543/postgres"},
    # conexión directa
    {"DATABASE_URL": "postgresql://postgres:S3cretPass99@db.projabcdefgh.supabase.co:5432/postgres"},
    # contraseña con @ y host por IP
    {"DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cret@Pass99@10.20.30.40:6543/postgres"},
    # contraseña con símbolos reservados de URL (el caso real que fallaba)
    {"DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cret#Pass/99?x@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"},
    # puerto raro
    {"DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cretPass99@aws-0-eu-central-1.pooler.supabase.com:7777/postgres"},
]


def informe_de(env_extra):
    from comanda.comprobar import ERROR as _E
    from comanda.comprobar import Resultado  # noqa: F401
    env = {"COMANDA_PIN": "pin-muy-secreto", "ANTHROPIC_API_KEY": "sk-ant-api03-LLAVESECRETA",
           "GOOGLE_CLIENT_ID": "cliente-123456.apps.googleusercontent.com",
           "GOOGLE_CLIENT_SECRET": "GOCSPX-secretoGoogle",
           **env_extra}
    secciones = [("Variables de entorno", comprobar_variables(env))]
    url = env["DATABASE_URL"]
    forma = analizar_url(url)
    secciones.append(("Cadena de conexión", forma))
    if not any(r.nivel == _E for r in forma):
        secciones.append(("Base de datos", comprobar_base(url)))
    hay = any(r.nivel == _E for _, rs in secciones for r in rs)
    return informe_publico(secciones, env, hay, "abc1234")


@pytest.mark.parametrize("env", ENTORNOS)
def test_el_informe_nunca_lleva_secretos(env):
    texto = informe_de(env)
    for secreto in SECRETOS + ["127.0.0.1", "projabcdefgh", "S3cret#Pass", "Pass/99", "99?x"]:
        if secreto in ("127.0.0.1",) and "127.0.0.1" not in env["DATABASE_URL"]:
            continue
        assert secreto not in texto, secreto
    assert "Resultado:" in texto and ("✅" in texto or "❌" in texto)


def test_si_un_texto_publico_filtrara_un_secreto_no_se_guarda():
    from comanda.comprobar import Resultado
    malo = [("Base", [Resultado(ERROR, "x", "fallo en host aws-0-eu.pooler.supabase.com")])]
    env = {"DATABASE_URL": "postgresql://postgres.abc12345:Clave@aws-0-eu.pooler.supabase.com:5432/postgres"}
    with pytest.raises(RuntimeError, match="no se guarda"):
        informe_publico(malo, env, True)


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repos(tmp_path):
    remoto = tmp_path / "remoto.git"
    git("init", "--bare", "-q", str(remoto), cwd=tmp_path)
    local = tmp_path / "local"
    git("clone", "-q", str(remoto), str(local), cwd=tmp_path)
    git("config", "user.email", "t@t", cwd=local)
    git("config", "user.name", "t", cwd=local)
    (local / "a.txt").write_text("hola")
    git("add", "a.txt", cwd=local)
    git("commit", "-q", "-m", "inicial", cwd=local)
    git("push", "-q", "origin", "HEAD", cwd=local)
    return remoto, local


def test_subir_informe_crea_y_actualiza_la_rama_sin_tocar_nada(repos):
    remoto, local = repos
    antes = git("status", "--porcelain", cwd=local), git("rev-parse", "HEAD", cwd=local)
    subir_informe("uno\n", local)
    subir_informe("dos\n", local)
    assert git("show", "diagnostico:diagnostico/ultima.txt", cwd=remoto) == "dos"
    assert git("rev-list", "--count", "diagnostico", cwd=remoto) == "2"
    assert git("ls-tree", "-r", "--name-only", "diagnostico", cwd=remoto) == "diagnostico/ultima.txt"
    assert (git("status", "--porcelain", cwd=local), git("rev-parse", "HEAD", cwd=local)) == antes
    assert git("log", "-1", "--format=%an", "diagnostico", cwd=remoto) == "comanda-diagnostico"


def test_main_guardar_escribe_y_sube(repos, capsys):
    remoto, local = repos
    env = {"COMANDA_PIN": "pin-muy-secreto", "ANTHROPIC_API_KEY": "sk-ant-api03-LLAVESECRETA",
           "DATABASE_URL": "postgresql://postgres.projabcdefgh:S3cretPass99@127.0.0.1:1/postgres"}
    assert main(env, ["--guardar"], repo=local) == 1
    salida = capsys.readouterr().out
    assert "Subido a la rama" in salida
    publicado = git("show", "diagnostico:diagnostico/ultima.txt", cwd=remoto)
    assert publicado == (local / RUTA_INFORME).read_text(encoding="utf-8").strip()
    for secreto in SECRETOS:
        assert secreto not in publicado
    assert "No se pudo conectar (OperationalError)." in publicado


def test_main_guardar_sin_remoto_da_el_plan_b(tmp_path, capsys):
    local = tmp_path / "solo"
    local.mkdir()
    git("init", "-q", cwd=local)
    env = {"COMANDA_PIN": "123456", "DATABASE_URL": "postgresql://postgres.abc12345:Clave99@127.0.0.1:1/postgres"}
    main(env, ["--guardar"], repo=local)
    salida = capsys.readouterr().out
    assert "No se pudo subir" in salida and "cat diagnostico/ultima.txt" in salida
    assert (local / RUTA_INFORME).exists()


@pytest.mark.skipif(not URL_PRUEBA, reason="sin COMANDA_TEST_DATABASE_URL")
def test_comprobar_drive(monkeypatch):
    from pathlib import Path

    import psycopg

    from comanda import comprobar
    from comanda.almacen import google_auth

    esquema = (Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8")
    env = {"GOOGLE_CLIENT_ID": "cliente-123456", "GOOGLE_CLIENT_SECRET": "secreto-google"}
    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema)
    assert comprobar.comprobar_drive({}, URL_PRUEBA)[0].nivel == "aviso"            # sin cliente
    assert "Conectar con Google" in textos(comprobar.comprobar_drive(env, URL_PRUEBA))  # sin token

    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute("insert into credencial_externa (servicio, refresh_token) values ('google_drive', 'tok')")
        c.execute("drop table credencial_externa")                                  # base de la versión anterior
    assert "002_credenciales.sql" in textos(comprobar.comprobar_drive(env, URL_PRUEBA))

    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute((Path(__file__).resolve().parents[1] / "comanda/db/migraciones/002_credenciales.sql")
                  .read_text(encoding="utf-8"))
        c.execute("insert into credencial_externa (servicio, refresh_token) values ('google_drive', 'tok')")
    for estado, esperado in (("conectado", OK), ("caducado", "aviso")):
        monkeypatch.setattr(google_auth, "estado_conexion", lambda *a, e=estado: (e, ""))
        assert comprobar.comprobar_drive(env, URL_PRUEBA)[0].nivel == esperado


@pytest.mark.skipif(not URL_PRUEBA, reason="sin COMANDA_TEST_DATABASE_URL")
def test_conectar_con_contrasena_con_simbolos():
    from comanda.db.conexion import conectar, separar

    p = separar(URL_PRUEBA)
    url = f"postgresql://{p.usuario}:ab/c#d?e@{p.host}:{p.puerto}/{p.base}"
    with conectar(url) as c:
        assert c.execute("select 1 as uno").fetchone()["uno"] == 1
    assert "La conexión funciona." in textos(comprobar_base(url))


@pytest.mark.skipif(not URL_PRUEBA, reason="sin COMANDA_TEST_DATABASE_URL")
def test_comprobar_detecta_la_falta_de_la_migracion_003():
    from pathlib import Path

    import psycopg

    esquema = (Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(URL_PRUEBA, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema)
        c.execute("drop table lectura_intento")
    rs = comprobar_base(URL_PRUEBA)
    assert ERROR in niveles(rs) and "003_metricas_y_tipos.sql" in textos(rs)
