from comanda.evaluacion.simulado import ClienteSimulado
from comanda.lector.extraer import coste_usd, leer_documento
from comanda.modelos import Verdad
from comanda.sinteticos import maestros

DIR = maestros.DIR_SINTETICOS / "documentos"


def test_lector_con_cliente_simulado():
    v = Verdad.model_validate_json((DIR / "verdad" / "doc01.json").read_text(encoding="utf-8"))
    cliente = ClienteSimulado([v], DIR, prob_error={"claude-haiku-5-5": 0.0})
    lec = leer_documento(DIR / v.imagen, "claude-haiku-5-5", cliente)
    assert lec.error is None
    assert lec.documento.numero == v.numero
    assert lec.coste_usd > 0


def test_fallo_de_llamada_se_registra():
    class Roto:
        class messages:  # noqa: N801
            @staticmethod
            def create(**_):
                raise TimeoutError("sin red")

    lec = leer_documento(DIR / "imagenes" / "doc01.jpg", "claude-haiku-5-5", Roto())
    assert lec.documento is None and "sin red" in lec.error


def test_coste():
    assert abs(coste_usd("claude-sonnet-5-5", 1_000_000, 100_000) - 3.0) < 1e-9
