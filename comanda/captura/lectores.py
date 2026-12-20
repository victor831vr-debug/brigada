"""Lectores de documentos para la app: Claude de verdad o un lector de demostración."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any, Protocol

from comanda.lector.extraer import MODELOS, Lectura, leer_documento
from comanda.modelos import DocumentoLeido


class Lector(Protocol):
    nombre: str

    def leer(self, reducida: Path | list[Path], original: Path | list[Path], modelo: str) -> Lectura:
        """`modelo` es la clave corta de MODELOS ('haiku', 'sonnet'). Con una lista, son las páginas de un documento."""
        ...


class LectorClaude:
    nombre = "claude"

    def __init__(self, cliente: Any = None, esfuerzo: str | None = None):
        self.cliente = cliente
        self.esfuerzo = esfuerzo

    def leer(self, reducida: Path | list[Path], original: Path | list[Path], modelo: str) -> Lectura:
        return leer_documento(reducida, MODELOS[modelo], cliente=self.cliente, esfuerzo=self.esfuerzo)


class LectorDemo:
    """Devuelve datos ficticios, sin llamar a ningún modelo.

    Si la foto es una de las 20 imágenes ficticias del repositorio devuelve su verdad;
    con cualquier otra foto devuelve una de ellas, elegida por la huella de la imagen.
    Sirve para probar el circuito entero sin clave. NO es una lectura real.
    """

    nombre = "demo"

    def __init__(self) -> None:
        from comanda.sinteticos import facturas

        self.verdades = sorted(facturas.construir_verdades().values(), key=lambda v: v.id)
        self.por_huella = {
            hashlib.sha256((facturas.DIR_DOCS / v.imagen).read_bytes()).hexdigest(): v
            for v in self.verdades
        }

    def leer(self, reducida: Path | list[Path], original: Path | list[Path], modelo: str) -> Lectura:
        if isinstance(original, (list, tuple)):  # la demo solo mira la primera página
            original = original[0]
        retardo = float(os.environ.get("COMANDA_DEMO_RETARDO") or 0)
        if retardo:  # simula la latencia de un modelo real (5-25 s), útil para probar los indicadores de carga
            time.sleep(retardo)
        huella = hashlib.sha256(Path(original).read_bytes()).hexdigest()
        verdad = self.por_huella.get(huella) or self.verdades[int(huella[:8], 16) % len(self.verdades)]
        doc = DocumentoLeido.model_validate(verdad.model_dump(
            exclude={"id", "imagen", "plantilla", "variante", "es_simulado"}))
        return Lectura(doc, f"demo-{modelo}", 0, 0, 0.0, 0.0)


def lector_por_defecto() -> Lector:
    """COMANDA_LECTOR=claude|demo. Sin variable: Claude si hay clave, demo si no."""
    eleccion = os.environ.get("COMANDA_LECTOR") or ("claude" if os.environ.get("ANTHROPIC_API_KEY") else "demo")
    if eleccion == "demo":
        return LectorDemo()
    if eleccion == "claude":
        return LectorClaude()
    raise ValueError(f"COMANDA_LECTOR desconocido: {eleccion!r} (usa 'claude' o 'demo')")
