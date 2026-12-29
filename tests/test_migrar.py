"""Comando de migraciones. Casi todo va contra un Postgres real y se salta sin COMANDA_TEST_DATABASE_URL."""

import os
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

from comanda import comprobar, migrar  # noqa: E402

URL = os.environ.get("COMANDA_TEST_DATABASE_URL")
con_base = pytest.mark.skipif(not URL, reason="sin COMANDA_TEST_DATABASE_URL")
ESQUEMA = Path(__file__).resolve().parents[1] / "comanda" / "db" / "schema.sql"
NUEVA = ("begin;\ncreate table if not exists prueba_nueva (id int);\n"
         "alter table prueba_nueva enable row level security;\ncommit;\n")


@pytest.fixture()
def base():
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public;")
        c.execute(ESQUEMA.read_text(encoding="utf-8"))
        yield c


def carpeta_con(tmp_path: Path, **nuevas: str) -> Path:
    """Las migraciones anteriores al comando (002 a 009) más las de prueba: las posteriores no influyen."""
    for nombre in migrar.SENALES:
        (tmp_path / nombre).write_text((migrar.CARPETA / nombre).read_text(encoding="utf-8"), encoding="utf-8")
    for nombre, sql in nuevas.items():
        (tmp_path / f"{nombre}.sql").write_text(sql, encoding="utf-8")
    return tmp_path


def correr(carpeta=migrar.CARPETA, respuesta="si"):
    return migrar.main({"DATABASE_URL": URL}, [], carpeta, preguntar=lambda _: respuesta)


def registro(c):
    return dict(c.execute("select nombre, como from migracion_aplicada").fetchall())


def hay(c, tabla):
    return c.execute("select to_regclass(%s) is not null", (tabla,)).fetchone()[0]


@pytest.mark.parametrize("archivo", sorted(migrar.CARPETA.glob("*.sql")), ids=lambda a: a.name)
def test_los_archivos_del_repositorio_se_pueden_ejecutar_en_una_transaccion(archivo):
    sql = migrar.sql_sin_transaccion(archivo)
    assert "\nbegin;" not in sql and "\ncommit;" not in sql


@pytest.mark.parametrize("sql", ["select 1; commit;", "rollback;", "start transaction;\nselect 1;"])
def test_se_rechaza_otro_control_de_transaccion(tmp_path, sql):
    archivo = tmp_path / "010_mala.sql"
    archivo.write_text(sql, encoding="utf-8")
    with pytest.raises(migrar.NoSePuede):
        migrar.sql_sin_transaccion(archivo)


@con_base
def test_lo_pegado_a_mano_se_anota_sin_ejecutarse(base, tmp_path, capsys):
    carpeta = carpeta_con(tmp_path)
    # Si 006 se volviera a ejecutar después de 007, fallaría al recortar la vista de precios.
    assert correr(carpeta) == 0
    como = registro(base)
    assert set(como) == set(migrar.SENALES) and set(como.values()) == {"ya_estaba"}
    assert "PENDIENTE" not in capsys.readouterr().out
    assert correr(carpeta, "no") == 0 and "al día" in capsys.readouterr().out


@con_base
def test_sin_confirmar_no_cambia_nada(base, tmp_path, capsys):
    carpeta = carpeta_con(tmp_path, **{"010_prueba": NUEVA})
    for respuesta in ("no", "", "s"):
        assert correr(carpeta, respuesta) == 1
    assert "create table if not exists prueba_nueva" in capsys.readouterr().out  # enseña el SQL antes
    assert not hay(base, "migracion_aplicada") and not hay(base, "prueba_nueva")


@con_base
def test_aplica_lo_pendiente_una_sola_vez(base, tmp_path):
    carpeta = carpeta_con(tmp_path, **{"010_prueba": NUEVA})
    assert correr(carpeta) == 0
    assert hay(base, "prueba_nueva") and registro(base)["010_prueba.sql"] == "comando"
    fecha = "select aplicada_en from migracion_aplicada where nombre = '010_prueba.sql'"
    antes = base.execute(fecha).fetchone()
    assert correr(carpeta) == 0 and base.execute(fecha).fetchone() == antes


@con_base
def test_una_migracion_que_falla_no_deja_nada_y_para(base, tmp_path, capsys):
    carpeta = carpeta_con(tmp_path, **{
        "010_rota": "begin;\ncreate table a_medias (id int);\nselect * from no_existe;\ncommit;\n",
        "011_prueba": NUEVA})
    assert correr(carpeta) == 1
    assert not hay(base, "a_medias") and not hay(base, "prueba_nueva")
    assert "010_rota.sql" not in registro(base) and "no se ha aplicado nada" in capsys.readouterr().out


@con_base
def test_aplica_las_que_faltan_en_una_base_antigua(base):
    base.execute("drop view pedido_documento; drop table mensaje, pedido_decision, ajuste_producto")
    base.execute("drop trigger pedido_enviado_con_mensaje on pedido")
    assert "009_mensajes.sql" in " ".join(r.texto for r in comprobar.comprobar_base(URL))
    assert correr() == 0
    como = registro(base)
    assert como["009_mensajes.sql"] == "comando" and como["008_pedidos.sql"] == "ya_estaba"
    assert hay(base, "mensaje")
    assert not [r for r in comprobar.comprobar_base(URL) if r.nivel != comprobar.OK and "local" not in r.texto]


@con_base
def test_sin_esquema_inicial_no_hace_nada(base, capsys):
    base.execute("drop schema public cascade; create schema public;")
    assert correr() == 1
    assert "schema.sql" in capsys.readouterr().out and not hay(base, "migracion_aplicada")
