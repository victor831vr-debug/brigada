"""Respuestas de proveedor inventadas para la demo, con la lectura que daría el modelo escrita a mano.

Los precios salen de los de la propia demo, que también son ficticios.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

from comanda.precios.peticion import Pagado, Peticion, euros

ENVASE = {"kg": ("caja", 5, "kg"), "l": ("caja", 12, "l"), "ud": ("caja", 24, "ud")}


@dataclass(frozen=True)
class Ejemplo:
    titulo: str
    texto: str
    lectura: str                # lo que contestaría el modelo, en JSON


def ejemplos(peticion: Peticion, pagados: Mapping[int, Pagado]) -> list[Ejemplo]:
    productos = [pagados[i] for i in peticion.productos]
    return [_por_unidad(productos), _por_cajas(productos), _no_lo_tiene(productos), _con_pregunta(productos)]


def _leido(p: Pagado, precio: float | None, frase: str, **mas) -> dict:
    return {"producto": p.producto, "disponible": precio is not None, "precio": precio, "unidad": None,
            "envases": None, "medida": None, "medida_unidad": None, "impuestos": "no_dice", "impuesto_pct": None,
            "frase": frase, **mas}


def _ejemplo(titulo: str, texto: str, productos: list[dict], condiciones: list[tuple[str, str]] = ()) -> Ejemplo:
    return Ejemplo(titulo, texto, json.dumps(
        {"transcripcion": "", "productos": productos,
         "condiciones": [{"tipo": t, "frase": f} for t, f in condiciones]}, ensure_ascii=False))


def _por_unidad(productos: list[Pagado]) -> Ejemplo:
    lineas, leidos = [], []
    for p in productos:
        precio = round(p.precio * 0.88, 2 if p.precio >= 1 else 3)
        lineas.append(f"{p.producto} a {euros(precio, p.unidad)}")
        leidos.append(_leido(p, precio, lineas[-1], unidad=p.unidad, impuestos="sin"))
    texto = ("Buenos días:\n\nEstos son nuestros precios, sin impuestos:\n" + "\n".join(lineas)
             + "\n\nEl pedido mínimo son 80 € y repartimos martes y jueves. Para probar os podemos mandar una caja "
               "suelta.\n\nUn saludo")
    return _ejemplo("Da el precio de todo", texto, leidos, [
        ("pedido_minimo", "El pedido mínimo son 80 €"), ("reparto", "repartimos martes y jueves"),
        ("muestra", "Para probar os podemos mandar una caja suelta")])


def _por_cajas(productos: list[Pagado]) -> Ejemplo:
    """El primero no dice cuánto trae la caja: hay que preguntarlo."""
    lineas, leidos = [], []
    for n, p in enumerate(productos):
        envase, trae, unidad = ENVASE[p.unidad]
        precio = round(p.precio * trae * 1.02, 2)
        formato = f"la {envase}" + (f" de {trae} {unidad}" if n else "")
        lineas.append(f"{p.producto}, {euros(precio)} {formato}")
        leidos.append(_leido(p, precio, lineas[-1], unidad=envase, envases=1 if n else None, medida=trae if n else None,
                             medida_unidad=unidad if n else None))
    return _ejemplo("Da el precio por cajas y no lo dice todo",
                    "Hola, os paso:\n" + "\n".join(lineas) + "\nPrecios hasta fin de mes. Gracias", leidos,
                    [("validez", "Precios hasta fin de mes")])


def _no_lo_tiene(productos: list[Pagado]) -> Ejemplo:
    frase = "Ahora mismo no lo trabajamos"
    return _ejemplo("No lo tiene", f"Hola. {frase}. Si entra algo os avisamos. Un saludo",
                    [_leido(p, None, frase) for p in productos])


def _con_pregunta(productos: list[Pagado]) -> Ejemplo:
    frase = "¿Cuántos kilos o cajas pediríais cada vez?"
    return _ejemplo("Contesta con una pregunta", f"Buenas, para daros precio necesito saber una cosa. {frase}", [],
                    [("pregunta", frase)])
