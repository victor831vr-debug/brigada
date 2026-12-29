"""Cómo se llama cada documento en las listas: proveedor y número, sin el número interno de la base."""

from __future__ import annotations

from collections import Counter
from zoneinfo import ZoneInfo

from comanda.captura.validacion import TIPOS, TIPOS_NO_COMPRA


def nombre(d: dict) -> str:
    quien = d.get("proveedor") or d.get("proveedor_leido") or "proveedor ?"
    marca = f"[{TIPOS[d['tipo']].lower()}] " if d.get("tipo") in TIPOS_NO_COMPRA else ""
    return f"{marca}{quien} · {d.get('numero') or 'sin número'}" + ("  ⚠️ sin leer" if d.get("error_lectura") else "")


def _fecha(d: dict) -> str:
    return f"{d['fecha']:%d/%m/%Y}" if d.get("fecha") else ""


def _subida(d: dict) -> str:
    if not d.get("creado_en"):
        return ""
    return f"subido el {d['creado_en'].astimezone(ZoneInfo('Europe/Madrid')):%d/%m a las %H:%M}"


def distintas(docs: list[dict]) -> dict[int, str]:
    """Una etiqueta por documento, todas distintas: la lista desplegable elige por el texto.

    Si dos se llaman igual se añade la fecha del documento; si aún coinciden, cuándo se subió, y después un orden.
    """
    nombres = {d["id"]: nombre(d) for d in docs}
    for dato in (_fecha, _subida):
        veces = Counter(nombres.values())
        for d in docs:
            if veces[nombres[d["id"]]] > 1 and (texto := dato(d)):
                nombres[d["id"]] += f" · {texto}"
    usados: set[str] = set()
    for doc_id, base in nombres.items():
        propio, n = base, 1
        while propio in usados:
            n += 1
            propio = f"{base} ({n})"
        usados.add(propio)
        nombres[doc_id] = propio
    return nombres
