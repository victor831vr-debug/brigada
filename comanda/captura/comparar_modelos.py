"""Lee con otro modelo los documentos ya aprobados, para compararlo con los mismos documentos.

    python -m comanda.captura.comparar_modelos --modelo sonnet [--limite 20]

Solo guarda el intento (lo que leyó, tiempo y coste); no toca el documento ni sus líneas.
Necesita DATABASE_URL, ANTHROPIC_API_KEY y la foto en este equipo o en Google Drive. Cada lectura cuesta
unos céntimos: con --simular solo cuenta cuántos documentos leería y cuánto costaría de forma aproximada.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from comanda.captura import imagen, repositorio, servicio
from comanda.captura.lectores import LectorClaude
from comanda.db.conexion import conectar
from comanda.lector.extraer import MODELOS

COSTE_APROX_USD = {"haiku": 0.001, "sonnet": 0.016}  # por documento, de la medición de referencia


def pendientes_de_leer(conn, clave: str, limite: int | None) -> list[int]:
    filas = conn.execute(
        "select d.id from documento_compra d where d.estado = 'validado' and d.tipo in ('F', 'A') "
        "and not d.es_simulado and not exists (select 1 from lectura_intento li where li.documento_id = d.id "
        "and li.clave = %s and li.lectura is not null) order by d.validado_en limit %s",
        (clave, limite or 1000)).fetchall()
    return [f["id"] for f in filas]


def _nube(conn):
    from comanda.almacen import google_auth
    from comanda.almacen.drive import AlmacenGoogleDrive, credenciales, servicio_drive

    cliente, token = google_auth.credenciales_cliente(), google_auth.cargar_token(conn)
    if cliente is None or not token:
        return None
    return AlmacenGoogleDrive(servicio_drive(credenciales(cliente[0], cliente[1], token)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelo", choices=sorted(MODELOS), required=True)
    ap.add_argument("--limite", type=int)
    ap.add_argument("--simular", action="store_true", help="solo cuenta, no llama al modelo")
    args = ap.parse_args(argv)

    with conectar() as conn:
        ids = pendientes_de_leer(conn, args.modelo, args.limite)
        print(f"{len(ids)} documento(s) aprobados sin lectura de {args.modelo}. "
              f"Coste aproximado: {len(ids) * COSTE_APROX_USD[args.modelo]:.2f} $")
        if args.simular or not ids:
            return 0
        nube, lector, trabajo = _nube(conn), LectorClaude(), Path(tempfile.mkdtemp(prefix="comanda_comparar_"))
        for n, doc_id in enumerate(ids, start=1):
            doc = repositorio.cargar(conn, doc_id)
            fotos = servicio.asegurar_paginas_locales(doc, nube, trabajo / "cache")
            if len(fotos) < 1 + len(doc["paginas"]):
                print(f"  #{doc_id}: faltan fotos, se omite")
                continue
            orientadas = [imagen.orientar(f, trabajo / "orientadas" / f"{doc_id}_{i}{f.suffix}")
                          for i, f in enumerate(fotos)]
            reducidas = [imagen.reducir(f, trabajo / f"{doc_id}_{i}.reducida.jpg") for i, f in enumerate(orientadas)]
            uno = len(fotos) == 1
            lectura = servicio._leer_seguro(lector, reducidas[0] if uno else reducidas,
                                            orientadas[0] if uno else orientadas, args.modelo)
            repositorio.anotar_intento(conn, doc_id, lectura, args.modelo)
            conn.commit()
            print(f"  [{n}/{len(ids)}] #{doc_id}: {'leído' if lectura.documento else 'fallo'} "
                  f"({lectura.segundos:.1f} s, {lectura.coste_usd:.4f} $)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
