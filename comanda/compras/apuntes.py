"""Lo que se apunta a partir de una nota («quedan 3 kg de aguacate», «mañana no reparte el obrador»).

Un apunte cambia los datos con los que se calcula, nunca el pedido ni el correo directamente. Cada uno
guarda la frase de la que sale. Aquí no hay ningún modelo.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

from comanda.compras.escenario import Calendario
from comanda.compras.estado import Estado
from comanda.compras.propuesta import cantidad, dia_largo, dias

TIPOS = ("existencia", "sin_reparto", "gente", "cerrado", "no_pedir", "nota")


@dataclass(frozen=True)
class Apunte:
    tipo: str                         # uno de TIPOS
    frase: str                        # el trozo de la nota que lo justifica
    producto: str | None = None
    proveedor: str | None = None
    fecha: date | None = None         # el día que cambia, o la entrega a la que afecta
    cantidad: int | None = None       # lo que hay, en milésimas
    porcentaje: float | None = None   # 20 = un 20 % más de gasto ese día
    personas: int | None = None       # si la nota hablaba de personas
    texto: str = ""                   # lo que va en el mensaje
    id: int = 0

    @property
    def clave(self) -> tuple:
        """Dos apuntes con la misma clave dicen algo de lo mismo: vale el último."""
        dia = "dia" if self.tipo in ("gente", "cerrado") else self.tipo
        return dia, self.producto, self.proveedor, self.fecha


def calendario_con(antes: Calendario, apuntes: Sequence[Apunte]) -> Calendario:
    """Los días que se cierra y los que vendrá más o menos gente. Lo apuntado manda sobre lo que hubiera."""
    return replace(antes, cerrados=antes.cerrados | {a.fecha for a in apuntes if a.tipo == "cerrado"},
                   extra={**antes.extra, **{a.fecha: a.porcentaje / 100 for a in apuntes if a.tipo == "gente"}})


def con_apuntes(estado: Estado, apuntes: Sequence[Apunte]) -> Estado:
    """Un estado nuevo con los apuntes aplicados. El original no cambia."""
    if not apuntes:
        return estado
    por_tipo: dict[str, list[Apunte]] = {t: [] for t in TIPOS}
    for a in apuntes:
        por_tipo[a.tipo].append(a)
    local = replace(estado.local, calendario=calendario_con(estado.local.calendario, apuntes),
                    anuladas=estado.local.anuladas | {(a.proveedor, a.fecha) for a in por_tipo["sin_reparto"]})
    consumo = estado.consumo.con_local(local)
    estimada = copy.deepcopy(estado.estimada, {id(estado.estimada.consumo): consumo})
    for a in por_tipo["existencia"]:
        estimada.confirmar(a.producto, a.cantidad, estado.hoy)
    notas = dict(estado.notas)
    for a in por_tipo["nota"]:
        clave = (a.proveedor, a.fecha)
        notas[clave] = "\n".join(x for x in (notas.get(clave, ""), a.texto) if x)
    return replace(estado, local=local, consumo=consumo, estimada=estimada, notas=notas,
                   excluidos=estado.excluidos | {(a.producto, a.fecha) for a in por_tipo["no_pedir"]})


def se_acaban_antes(estado: Estado, proveedor: str) -> list[str]:
    """Los productos de un proveedor que no llegan a su próxima entrega."""
    entrega = next(iter(estado.proximas(proveedor, 1)), None)
    if entrega is None:
        return []
    faltan = (entrega.real - estado.hoy).days - 1
    return [p for p, x in estado.local.productos.items()
            if x.proveedor == proveedor and estado.dias_que_dura(p) < faltan]


def explicar(a: Apunte, antes: Estado, despues: Estado, unidades: Mapping[str, str],
             nombre: Callable[[str], str]) -> str:
    """Una frase con lo entendido y lo que cambia, escrita con las cifras del cálculo."""
    p = (a.producto or "").capitalize()
    if a.tipo == "existencia":
        u = unidades[a.producto]
        return f"{p}: hay {cantidad(a.cantidad, u)}. Creíamos que {cantidad(antes.hay(a.producto), u)}."
    if a.tipo == "no_pedir":
        return f"{p}: no se pide para el {dia_largo(a.fecha)}. Queda para {dias(despues.dias_que_dura(a.producto))}."
    if a.tipo == "nota":
        return f"En el mensaje a {nombre(a.proveedor)} para el {dia_largo(a.fecha)} pondrá: «{a.texto}»"
    if a.tipo == "cerrado":
        return f"El {dia_largo(a.fecha)} está cerrado: no se gasta ni se reparte nada."
    if a.tipo == "gente":
        quien = f"{a.personas} personas más, " if a.personas else ""
        signo = "más" if a.porcentaje >= 0 else "menos"
        return f"El {dia_largo(a.fecha)}: {quien}un {abs(a.porcentaje):.0f} % {signo} de gasto."
    repartos = [e.real for e in despues.proximas(a.proveedor, 8)]
    luego = next((d for d in repartos if d > a.fecha), None)
    frases = [f"{nombre(a.proveedor)} no reparte el {dia_largo(a.fecha)}."]
    if repartos and repartos[0] < a.fecha:
        frases.append(f"El pedido para el {dia_largo(repartos[0])} cuenta ya con que después no vuelve hasta el "
                      f"{dia_largo(luego)}." if luego else "")
    elif luego:
        faltan = se_acaban_antes(despues, a.proveedor)
        frases.append(f"Vuelve el {dia_largo(luego)}. " + (f"Antes se acabará: {', '.join(faltan)}." if faltan else
                                                           "Con lo que hay se llega a ese día."))
    if any(d == a.fecha for q, x in antes.local.productos.items() if x.proveedor == a.proveedor
           for d, _ in antes.en_camino.get(q, ())):
        frases.append("Ya había un pedido aprobado para ese día y ahora no se cuenta con él: habla con el proveedor.")
    return " ".join(frases)
