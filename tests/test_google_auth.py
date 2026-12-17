import os

import pytest

from comanda.almacen import google_auth as ga


def post_falso(respuestas):
    llamadas = []

    def post(url, datos):
        llamadas.append((url, datos))
        return respuestas.pop(0)
    post.llamadas = llamadas
    return post


def test_iniciar_pide_solo_drive_file():
    post = post_falso([(200, {"device_code": "dc", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device",
                              "expires_in": 1800, "interval": 5})])
    d = ga.iniciar("cid", post)
    assert (d.device_code, d.user_code, d.intervalo) == ("dc", "ABCD-EFGH", 5)
    assert post.llamadas[0][1]["scope"] == "https://www.googleapis.com/auth/drive.file"


def test_iniciar_con_cliente_de_tipo_equivocado():
    with pytest.raises(RuntimeError, match="TVs y dispositivos"):
        ga.iniciar("cid", post_falso([(401, {"error": "invalid_client"})]))


@pytest.mark.parametrize("codigo, cuerpo, esperado", [
    (200, {"refresh_token": "rt", "access_token": "at"}, ("ok", "rt")),
    (428, {"error": "authorization_pending"}, ("pendiente", None)),
    (403, {"error": "slow_down"}, ("lento", None)),
    (403, {"error": "access_denied"}, ("denegado", None)),
    (400, {"error": "expired_token"}, ("caducado", None)),
    (500, {"error": "otra"}, ("error", None)),
    (200, {"access_token": "sin refresh"}, ("error", None)),
])
def test_sondear(codigo, cuerpo, esperado):
    post = post_falso([(codigo, cuerpo)])
    assert ga.sondear("cid", "sec", "dc", post) == esperado
    assert post.llamadas[0][1]["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code"


def test_credenciales_cliente():
    assert ga.credenciales_cliente({"GOOGLE_CLIENT_ID": " a ", "GOOGLE_CLIENT_SECRET": "b"}) == ("a", "b")
    assert ga.credenciales_cliente({"GOOGLE_CLIENT_ID": "a"}) is None


def test_estado_sin_red():
    assert ga.estado_conexion(None, "t")[0] == "sin_cliente"
    assert ga.estado_conexion(("a", "b"), None)[0] == "sin_token"


@pytest.mark.parametrize("fallo, esperado", [(None, "conectado"), ("refresh", "caducado"), ("red", "error")])
def test_estado_con_google_simulado(monkeypatch, fallo, esperado):
    from google.auth.exceptions import RefreshError, TransportError
    from google.oauth2.credentials import Credentials

    def refrescar(self, request):
        if fallo == "refresh":
            raise RefreshError("invalid_grant")
        if fallo == "red":
            raise TransportError("sin red")
    monkeypatch.setattr(Credentials, "refresh", refrescar)
    assert ga.estado_conexion(("a", "b"), "tok")[0] == esperado


URL = os.environ.get("COMANDA_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
def test_token_en_la_base():
    from pathlib import Path

    import psycopg
    from psycopg.rows import dict_row

    esquema = (Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(esquema)
        assert ga.cargar_token(c) is None
        ga.guardar_token(c, "uno")
        ga.guardar_token(c, "dos")
        assert ga.cargar_token(c) == "dos"
        assert c.execute("select count(*) as n from credencial_externa").fetchone()["n"] == 1
        assert c.execute("select relrowsecurity from pg_class where relname = 'credencial_externa'"
                         ).fetchone()["relrowsecurity"]
        ga.borrar_token(c)
        assert ga.cargar_token(c) is None
