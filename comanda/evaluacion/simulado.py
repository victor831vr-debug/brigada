"""Cliente falso de Claude para probar la evaluación sin gastar ni tener clave.

Devuelve la verdad con errores deterministas. Sus resultados NO son una
medición: sirven solo para comprobar que el circuito funciona.
"""

from __future__ import annotations

import base64
import hashlib
import random
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from comanda.modelos import DocumentoLeido


@dataclass
class _Uso:
    input_tokens: int
    output_tokens: int


@dataclass
class _Respuesta:
    parsed_output: DocumentoLeido | None
    usage: _Uso
    stop_reason: str = "end_turn"

    @property
    def content(self) -> list:
        return [SimpleNamespace(type="text", text=self.parsed_output.model_dump_json())]


class _Mensajes:
    def __init__(self, padre: ClienteSimulado):
        self.padre = padre

    def parse(self, *, model: str, messages: list, **_) -> _Respuesta:
        datos = next(c for c in messages[0]["content"] if c["type"] == "image")["source"]["data"]
        verdad = self.padre.por_imagen[hashlib.sha256(datos.encode()).hexdigest()]
        semilla = int(hashlib.sha256(f"{model}{verdad.numero}".encode()).hexdigest()[:8], 16)
        rng = random.Random(semilla)
        doc = DocumentoLeido.model_validate(verdad.model_dump(exclude={"id", "imagen", "paginas",
                                                                       "plantilla", "variante", "es_simulado"}))
        prob = self.padre.prob_error.get(model, 0.05)
        for ln in doc.lineas:
            if rng.random() < prob and ln.precio_unitario is not None:
                ln.precio_unitario = round(ln.precio_unitario + 0.1, 2)
            if rng.random() < prob:
                ln.cantidad = ln.cantidad + 1
        if rng.random() < prob * 2:
            doc.fecha_vencimiento = None
        if rng.random() < prob and len(doc.lineas) > 3:
            doc.lineas.pop()
        return _Respuesta(doc, _Uso(1600 + rng.randint(0, 400), 500 + 40 * len(doc.lineas)))

    create = parse


class ClienteSimulado:
    def __init__(self, verdades, dir_docs: Path, prob_error: dict[str, float] | None = None):
        self.messages = _Mensajes(self)
        self.prob_error = prob_error or {"claude-haiku-5-5": 0.08, "claude-sonnet-5-5": 0.03}
        self.por_imagen = {}
        for v in verdades:
            datos = base64.standard_b64encode((dir_docs / v.imagen).read_bytes()).decode("ascii")
            self.por_imagen[hashlib.sha256(datos.encode()).hexdigest()] = v
