"""Qué albaranes agrupa una factura. Aquí solo se propone: quien enlaza es la persona al aprobar."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from comanda.captura.validacion import normalizar_numero
from comanda.evaluacion.metricas import normalizar


def referencias(albaranes_referenciados: Iterable[str], lineas: Iterable[Mapping]) -> frozenset[str]:
    """Los números de albarán que cita la factura, en su lista o línea a línea."""
    citados = [*albaranes_referenciados, *(ln.get("albaran_numero") for ln in lineas)]
    return frozenset(normalizar_numero(n) for n in citados if n)


def _contenido(lineas: Iterable[Mapping]) -> Counter:
    return Counter((normalizar(ln["descripcion"]), round(float(ln["cantidad"]), 3)) for ln in lineas)


def proponer(fecha: date, citados: frozenset[str], lineas: Sequence[Mapping],
             albaranes: Sequence[Mapping]) -> list[int]:
    """Los ids de los albaranes que parecen de esa factura.

    Si la factura cita números, manda eso. Si no, se propone un albarán anterior cuyas líneas estén todas en
    la factura, sin usar dos veces la misma línea. `albaranes`: dicts con id, numero, fecha y lineas.
    """
    if citados:
        return [a["id"] for a in albaranes if normalizar_numero(a["numero"]) in citados]
    quedan, elegidos = _contenido(lineas), []
    for a in sorted(albaranes, key=lambda a: (a["fecha"], a["id"])):
        suyo = _contenido(a["lineas"])
        if suyo and a["fecha"] <= fecha and suyo <= quedan:
            quedan -= suyo
            elegidos.append(a["id"])
    return elegidos


def incluye(factura: Mapping, albaran: Mapping) -> bool:
    """Si una factura ya aprobada parece incluir este albarán, descontando los que ya tiene enlazados."""
    quedan = _contenido(factura["lineas"]) - _contenido(factura["enlazadas"])
    sueltas = [{"descripcion": d, "cantidad": c} for (d, c), n in quedan.items() for _ in range(n)]
    citados = referencias(factura["citados"], factura["lineas"])
    return bool(proponer(factura["fecha"], citados, sueltas, [albaran]))
