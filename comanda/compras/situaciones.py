"""Las situaciones con las que se prueba el agente, y cómo se corrigen.

La lista está en datos/evaluacion/situaciones.yaml. Las que se comprueban «con código» son pruebas
automáticas; las demás se miden con el modelo de verdad (eval/medir_agente.py). `ClienteGuionado` hace de
modelo con respuestas escritas a mano: sirve para la demo sin clave y para probar el circuito. No mide nada.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from types import SimpleNamespace

import yaml

from comanda.compras.agente import Entendido
from comanda.sinteticos import maestros

RUTA = maestros.RAIZ / "datos" / "evaluacion" / "situaciones.yaml"


@dataclass(frozen=True)
class Situacion:
    n: int
    familia: str
    como: str                       # agente | codigo
    dia: str                        # uno de DIAS_DEMO
    nota: str
    resultado: str
    espera: dict = field(default_factory=dict)
    elegida: bool = True            # False: no entra en la medición
    prueba: str = ""                # la prueba automática que la comprueba, si es «codigo»
    dice: str = ""                  # respuesta escrita a mano para la demo
    contesta: dict = field(default_factory=dict)


@lru_cache(maxsize=1)
def _archivo() -> dict:
    return yaml.safe_load(RUTA.read_text(encoding="utf-8"))


def estado() -> str:
    """«propuesta» hasta que una persona elija y corrija; después, «revisada»."""
    return _archivo()["estado"]


@lru_cache(maxsize=1)
def cargar() -> tuple[Situacion, ...]:
    d = _archivo()
    return tuple(Situacion(**{**s, "dia": d["dias"][s["dia"]]}) for s in d["situaciones"])


def ejemplos(dia: str) -> list[Situacion]:
    """Las que tienen respuesta preparada para la demo."""
    return [s for s in cargar() if s.dice and s.dia == dia]


def _dia(x) -> date:
    return x if isinstance(x, date) else date.fromisoformat(x)


def fallos(espera: dict, e: Entendido) -> list[str]:
    """Qué no coincide con lo esperado. Vacío si acierta. Cualquier cambio que no se esperaba es un fallo."""
    if e.error:
        return [f"falló: {e.error}"]
    gente = {}
    for a in e.apuntes:
        if a.tipo == "gente":
            gente[a.fecha] = {"personas": a.personas} if a.personas else {"porcentaje": round(a.porcentaje)}
    hecho = {
        "existencias": {a.producto: a.cantidad / 1000 for a in e.apuntes if a.tipo == "existencia"},
        "sin_reparto": {(a.proveedor, a.fecha) for a in e.apuntes if a.tipo == "sin_reparto"},
        "gente": gente,
        "cerrado": {a.fecha for a in e.apuntes if a.tipo == "cerrado"},
        "no_pedir": {a.producto for a in e.apuntes if a.tipo == "no_pedir"},
        "nota": {a.proveedor for a in e.apuntes if a.tipo == "nota"},
    }
    esperado = {
        "existencias": {p: float(c) for p, c in espera.get("existencias", {}).items()},
        "sin_reparto": {(p, _dia(d)) for p, d in espera.get("sin_reparto", {}).items()},
        "gente": {_dia(d): v for d, v in espera.get("gente", {}).items()},
        "cerrado": {_dia(d) for d in espera.get("cerrado", ())},
        "no_pedir": set(espera.get("no_pedir", ())),
        "nota": set(espera.get("nota", ())),
    }
    malos = [f"{k}: se esperaba {esperado[k] or 'nada'} y apuntó {hecho[k] or 'nada'}"
             for k in hecho if hecho[k] != esperado[k]]
    if bool(espera.get("pregunta")) != bool(e.pregunta):
        malos.append(f"preguntó «{e.pregunta}» sin hacer falta" if e.pregunta else "no preguntó")
    if e.pregunta and (faltan := [x for x in espera.get("pregunta_por", ()) if x not in e.pregunta.casefold()]):
        malos.append(f"preguntó «{e.pregunta}» sin nombrar: {', '.join(faltan)}")
    if espera.get("avisa") and not e.respuesta:
        malos.append("no avisó")
    return malos


def llamadas(espera: dict, nota: str, dice: str, fuente) -> list[list[tuple[str, dict]] | str]:
    """El guion que cumple lo esperado: tandas de herramientas y, al final, el texto."""
    nombre = fuente.nombre_proveedor
    usos: list[tuple[str, dict]] = [
        *(("corregir_existencia", {"producto": p, "cantidad": c, "unidad": fuente.unidades[p]})
          for p, c in espera.get("existencias", {}).items()),
        *(("no_reparte", {"proveedor": nombre(c), "fecha": str(d)}) for c, d in espera.get("sin_reparto", {}).items()),
        *(("cambia_la_gente", {"fecha": str(d), "cantidad": n, "en": en})
          for d, v in espera.get("gente", {}).items() for en, n in v.items()),
        *(("cerramos", {"fecha": str(d)}) for d in espera.get("cerrado", ())),
        *(("no_pedir", {"producto": p}) for p in espera.get("no_pedir", ())),
        *(("nota_para_proveedor", {"proveedor": nombre(c), "texto": t}) for c, t in espera.get("nota", {}).items()),
    ]
    tandas: list = [[(h, {**d, "frase": nota}) for h, d in usos]] if usos else []
    if calcular := [("calcular_pedido", {"proveedor": nombre(c)}) for c in espera.get("sin_reparto", {})]:
        tandas.append(calcular)
    if espera.get("pregunta"):
        return [*tandas, [("preguntar", {"pregunta": dice or "¿Puedes darme ese dato?"})]]
    return [*tandas, dice or ("Eso no puedo hacerlo yo." if espera.get("avisa") else "Listo.")]


class ClienteGuionado:
    """Se hace pasar por el cliente de la API y contesta siempre lo que dice el guion. No cuesta nada."""

    def __init__(self, guion: list):
        self.guion, self.pedidas = list(guion), []
        self.messages = SimpleNamespace(create=self._crear)

    def _crear(self, **peticion):
        self.pedidas.append(peticion)
        paso = self.guion[min(len(self.pedidas), len(self.guion)) - 1]
        if isinstance(paso, Exception):
            raise paso
        if isinstance(paso, SimpleNamespace):
            return paso
        uso = SimpleNamespace(input_tokens=0, output_tokens=0)
        if isinstance(paso, str):
            return SimpleNamespace(stop_reason="end_turn", usage=uso, content=[SimpleNamespace(type="text", text=paso)])
        return SimpleNamespace(stop_reason="tool_use", usage=uso, content=[
            SimpleNamespace(type="tool_use", id=f"u{len(self.pedidas)}_{i}", name=h, input=d)
            for i, (h, d) in enumerate(paso)])
