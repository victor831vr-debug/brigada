"""Arranca la aplicación web: `python -m comanda.web`.

Si existe `privado/marca`, usa esa marca (logos y tema); si no, la de Comanda. Lo que se escriba detrás se pasa a
Streamlit, por ejemplo `python -m comanda.web --server.port 8600`.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from comanda import marca


def preparar(extra: list[str], entorno: Mapping[str, str]) -> tuple[list[str], dict[str, str]]:
    """La orden de Streamlit y las variables de entorno con las que se ejecuta."""
    entorno = dict(entorno)
    orden = [sys.executable, "-m", "streamlit", "run", str(marca.RAIZ / "app" / "Capturar.py")]
    carpeta = entorno.get(marca.VARIABLE) or (str(marca.PRIVADA) if marca.PRIVADA.is_dir() else "")
    if carpeta:
        ruta = Path(carpeta).resolve()
        marca.cargar(ruta)  # si falta algo, se dice aquí y no en mitad de una pantalla
        entorno[marca.VARIABLE] = str(ruta)
        orden += ["--theme.base", str(ruta / "tema.toml")]
    return orden + extra, entorno


def main() -> None:
    try:
        orden, entorno = preparar(sys.argv[1:], os.environ)
    except (FileNotFoundError, KeyError, ValueError) as e:
        sys.exit(f"No se puede usar la marca: {e}")
    print(f"Marca: {entorno.get(marca.VARIABLE, marca.PUBLICA)}", flush=True)
    os.chdir(marca.RAIZ)  # .streamlit/config.toml se busca en la carpeta desde la que se arranca
    os.execve(orden[0], orden, entorno)


if __name__ == "__main__":
    main()
