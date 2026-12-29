"""Los nombres de la lista de documentos: sin número interno y sin dos iguales."""

from datetime import UTC, date, datetime

from comanda.captura.etiquetas import distintas


def doc(doc_id, numero="F-1", fecha=None, minuto=0, proveedor="Frutas Demo", tipo="F", error=None):
    return {"id": doc_id, "tipo": tipo, "numero": numero, "fecha": fecha, "proveedor": proveedor,
            "proveedor_leido": None, "error_lectura": error,
            "creado_en": datetime(2026, 12, 29, 10, minuto, tzinfo=UTC)}


def test_cada_documento_se_llama_por_proveedor_y_numero():
    nombres = distintas([doc(8), doc(13, numero="788880", tipo="O")])
    assert nombres == {8: "Frutas Demo · F-1", 13: "[otro] Frutas Demo · 788880"}


def test_dos_iguales_se_distinguen_por_la_fecha():
    nombres = distintas([doc(1, fecha=date(2026, 12, 1)), doc(2, fecha=date(2026, 12, 3))])
    assert nombres == {1: "Frutas Demo · F-1 · 01/12/2026", 2: "Frutas Demo · F-1 · 03/12/2026"}


def test_sin_fecha_se_distinguen_por_cuando_se_subieron_y_si_no_por_el_orden():
    nombres = distintas([doc(1, numero=None, minuto=5), doc(2, numero=None, minuto=7), doc(3, numero=None, minuto=7)])
    assert len(set(nombres.values())) == 3
    assert nombres[1] == "Frutas Demo · sin número · subido el 29/12 a las 11:05"
    assert nombres[3].endswith("(2)")
