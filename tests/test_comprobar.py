import os

import pytest

from comanda.comprobar import ERROR, OK, analizar_url, comprobar_base, comprobar_variables, main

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
    ("postgresql://postgres.a:pa@ss@h.pooler.supabase.com:5432/postgres", "«@»"),
    ("postgresql://postgres.a:pa/ss@h.pooler.supabase.com:5432/postgres", "/postgres"),
    ("postgresql://postgres.a:pa%zz@h.pooler.supabase.com:5432/postgres", "%"),
    ("mysql://x", "postgresql://"),
])
def test_contrasenas_y_formas_rotas(url, fragmento):
    resultado = analizar_url(url)
    assert ERROR in niveles(resultado) and fragmento in textos(resultado)


def test_contrasena_con_arroba_codificada_vale():
    url = POOLER.replace("Secreta123", "pa%40ss")
    assert ERROR not in niveles(analizar_url(url))


def test_ningun_resultado_contiene_la_contrasena():
    for url in (POOLER, POOLER.replace(":5432", ":6543"), "postgresql://postgres.a:Secreta123@x:99999/postgres"):
        assert "Secreta123" not in textos(analizar_url(url))


def test_variables_ausentes_y_espacios():
    rs = comprobar_variables({"COMANDA_PIN": "123456\n", "DATABASE_URL": POOLER})
    assert niveles(rs).count(ERROR) == 1 and "salto de línea" in textos(rs)
    assert "modo demo" in textos(rs)


def test_variables_completas():
    rs = comprobar_variables({"COMANDA_PIN": "123456", "DATABASE_URL": POOLER, "ANTHROPIC_API_KEY": "sk-ant-xyz"})
    assert niveles(rs) == [OK, OK, OK]


def test_no_imprime_valores(capsys):
    main({"COMANDA_PIN": "pin-secreto-77", "DATABASE_URL": POOLER, "ANTHROPIC_API_KEY": "sk-ant-clave-secreta"})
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
