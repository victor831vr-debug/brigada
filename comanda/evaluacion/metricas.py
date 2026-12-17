"""Comparación campo a campo entre lo leído y la verdad etiquetada.

Criterios:
- Importes y precios: iguales al céntimo. Cantidades: iguales exactas.
- Textos: se comparan sin mayúsculas, tildes, espacios ni puntuación.
- Si la verdad es null, el acierto es devolver null (no inventar datos).
- Las líneas se emparejan por parecido de la descripción; una línea de la verdad
  sin pareja cuenta como fallo en todos sus campos. Las líneas inventadas se
  cuentan aparte.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field

from comanda.modelos import DocumentoLeido, LineaLeida

CAMPOS_CABECERA = ["tipo", "proveedor_nombre", "proveedor_cif", "numero", "fecha",
                   "fecha_vencimiento", "base_imponible", "total_iva", "total",
                   "albaranes_referenciados"]
CAMPOS_LINEA = ["descripcion", "cantidad", "unidad", "precio_unitario", "descuento_pct",
                "iva_pct", "importe", "albaran_numero"]
NUMERICOS = {"base_imponible", "total_iva", "total", "cantidad", "precio_unitario",
             "descuento_pct", "iva_pct", "importe"}
UNIDADES = {"kilo": "kg", "kilos": "kg", "kgs": "kg", "unidad": "ud", "unidades": "ud",
            "uds": "ud", "u": "ud", "un": "ud", "litro": "l", "litros": "l", "lt": "l",
            "cajas": "caja", "docenas": "docena", "dz": "docena"}
UMBRAL_EMPAREJADO = 0.6


def normalizar(texto: str | None) -> str:
    if texto is None:
        return ""
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _unidad(u: str | None) -> str:
    n = normalizar(u)
    return UNIDADES.get(n, n)


def igual(campo: str, verdad, leido) -> bool:
    if campo == "descuento_pct":  # sin descuento y 0 % son lo mismo
        verdad, leido = verdad or 0, leido or 0
    if verdad is None or leido is None:
        return verdad is None and leido is None
    if campo in NUMERICOS:
        return abs(float(verdad) - float(leido)) < 0.005
    if campo == "unidad":
        return _unidad(verdad) == _unidad(leido)
    if campo == "albaranes_referenciados":
        return sorted(map(normalizar, verdad)) == sorted(map(normalizar, leido))
    return normalizar(verdad) == normalizar(leido)


def emparejar(verdad: list[LineaLeida], leidas: list[LineaLeida]) -> list[tuple[int, int]]:
    """Empareja líneas por parecido de descripción (y albarán), de mayor a menor."""
    candidatos = []
    for i, v in enumerate(verdad):
        for j, ll in enumerate(leidas):
            r = difflib.SequenceMatcher(None, normalizar(v.descripcion),
                                        normalizar(ll.descripcion)).ratio()
            if v.albaran_numero and normalizar(v.albaran_numero) == normalizar(ll.albaran_numero):
                r += 0.2
            if abs(v.cantidad - ll.cantidad) < 1e-6:
                r += 0.05
            if r >= UMBRAL_EMPAREJADO:
                candidatos.append((r, i, j))
    usados_v, usados_l, pares = set(), set(), []
    for _, i, j in sorted(candidatos, reverse=True):
        if i not in usados_v and j not in usados_l:
            usados_v.add(i)
            usados_l.add(j)
            pares.append((i, j))
    return sorted(pares)


def cuadra(doc: DocumentoLeido) -> bool:
    """Comprobación que haría la app sin conocer la verdad: suma de líneas y totales."""
    if doc.base_imponible is not None:
        importes = [ln.importe for ln in doc.lineas]
        if any(i is None for i in importes) or abs(sum(importes) - doc.base_imponible) > 0.011:
            return False
    if None not in (doc.base_imponible, doc.total_iva, doc.total):
        if abs(doc.base_imponible + doc.total_iva - doc.total) > 0.011:
            return False
    for ln in doc.lineas:
        if None not in (ln.precio_unitario, ln.importe):
            esperado = ln.cantidad * ln.precio_unitario * (1 - (ln.descuento_pct or 0) / 100)
            if abs(esperado - ln.importe) > 0.011:
                return False
    return True


@dataclass
class ResultadoDocumento:
    id: str
    variante: str
    plantilla: str
    tipo: str
    aciertos: dict[str, int] = field(default_factory=dict)  # campo -> aciertos
    totales: dict[str, int] = field(default_factory=dict)  # campo -> total
    lineas_verdad: int = 0
    lineas_encontradas: int = 0
    lineas_inventadas: int = 0
    cuadra: bool | None = None
    fallos: list[str] = field(default_factory=list)

    @property
    def campos_ok(self) -> int:
        return sum(self.aciertos.values())

    @property
    def campos_total(self) -> int:
        return sum(self.totales.values())

    @property
    def perfecto(self) -> bool:
        return self.campos_ok == self.campos_total and self.lineas_inventadas == 0


def comparar(verdad, leido: DocumentoLeido | None) -> ResultadoDocumento:
    res = ResultadoDocumento(verdad.id, verdad.variante, verdad.plantilla, verdad.tipo,
                             lineas_verdad=len(verdad.lineas))

    def anotar(campo, ok, detalle):
        res.totales[campo] = res.totales.get(campo, 0) + 1
        res.aciertos[campo] = res.aciertos.get(campo, 0) + int(ok)
        if not ok:
            res.fallos.append(detalle)

    for c in CAMPOS_CABECERA:
        vv = getattr(verdad, c)
        vl = getattr(leido, c) if leido else None
        anotar(c, leido is not None and igual(c, vv, vl), f"{c}: esperado {vv!r}, leído {vl!r}")

    leidas = leido.lineas if leido else []
    pares = dict(emparejar(verdad.lineas, leidas))
    res.lineas_encontradas = len(pares)
    res.lineas_inventadas = len(leidas) - len(pares)
    for i, lv in enumerate(verdad.lineas):
        ll = leidas[pares[i]] if i in pares else None
        for c in CAMPOS_LINEA:
            vv = getattr(lv, c)
            vl = getattr(ll, c) if ll else None
            ok = ll is not None and igual(c, vv, vl)
            anotar(f"linea.{c}", ok, f"línea {i + 1} {c}: esperado {vv!r}, leído {vl!r}")
    res.cuadra = cuadra(leido) if leido else None
    return res
