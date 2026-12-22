"""Emparejar cada línea de factura con un producto del maestro. Funciones puras.

Cascada, de menos a más cara (la IA queda para más adelante):
1. alias: la descripción coincide con una ya confirmada de ese proveedor;
2. texto: coincide tras normalizar (sin tildes, números, formatos ni plurales);
3. similitud: parecido de texto con alias de cualquier proveedor y nombres de producto, con hasta 3
   candidatos. Nunca se acepta sola: una persona confirma.
Solo un alias de nivel 1 con `AUTOMATICO_TRAS` confirmaciones se considera automático.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from comanda.evaluacion.metricas import normalizar

AUTOMATICO_TRAS = 2           # confirmaciones de una persona sin cambios (decisión 016)
UMBRAL_SIMILITUD = 0.6
PALABRAS_DE_FORMATO = {"cja", "caja", "cajas", "ud", "uds", "unidad", "unidades", "kg", "kgs", "g", "gr", "lt",
                       "bandeja", "saco", "cubo", "garrafa", "pack", "cat", "categoria", "cal", "calibre", "de",
                       "la", "el", "los", "las", "x", "con", "sin"}


@dataclass(frozen=True)
class Alias:
    producto_id: int
    proveedor_id: int
    nombre_en_documento: str
    unidad_compra: str
    factor_a_base: float
    confirmaciones: int = 0


@dataclass(frozen=True)
class ProductoRef:
    id: int
    nombre: str
    unidad_base: str  # kg, l, ud


@dataclass(frozen=True)
class Propuesta:
    nivel: str                                  # alias | texto | similitud | ninguno
    producto_id: int | None = None
    factor: float | None = None
    unidad_compra: str | None = None
    puntuacion: float = 0.0
    candidatos: list[tuple[int, float]] = field(default_factory=list)
    automatico: bool = False


def clave_texto(texto: str) -> str:
    """«HUEVO CAT. L 30UD CJA» y «Huevos categoría L» dan «huevo l»."""
    sin_tildes = re.sub(r"[^a-z0-9 ]", " ", re.sub(r"[^\x00-\x7f]", lambda m: normalizar(m.group()) or " ",
                                                    texto.lower()))
    sin_tildes = re.sub(r"\d+\s*(kg|gr|g|lt|l|ml|cl)\b", " ", sin_tildes)  # «1 L», «500 g»: formato, no calibre
    out = []
    for t in sin_tildes.split():
        if any(c.isdigit() for c in t) or t in PALABRAS_DE_FORMATO:
            continue
        out.append(t[:-1] if len(t) > 3 and t.endswith("s") else t)
    return " ".join(out)


def proponer(descripcion: str, proveedor_id: int, alias: list[Alias], productos: list[ProductoRef]) -> Propuesta:
    propios = [a for a in alias if a.proveedor_id == proveedor_id]
    for a in propios:
        if a.nombre_en_documento == descripcion:
            return Propuesta("alias", a.producto_id, a.factor_a_base, a.unidad_compra, 1.0,
                             automatico=a.confirmaciones >= AUTOMATICO_TRAS)
    clave = clave_texto(descripcion)
    if not clave:
        return Propuesta("ninguno")
    for a in propios:
        if clave_texto(a.nombre_en_documento) == clave:
            return Propuesta("texto", a.producto_id, a.factor_a_base, a.unidad_compra, 1.0)

    mejor: dict[int, float] = {}
    por_producto = {p.id: p for p in productos}
    fuentes = [(a.producto_id, clave_texto(a.nombre_en_documento), a) for a in alias]
    fuentes += [(p.id, clave_texto(p.nombre), None) for p in productos]
    for pid, texto, _ in fuentes:
        if texto and pid in por_producto:
            r = difflib.SequenceMatcher(None, clave, texto).ratio()
            mejor[pid] = max(mejor.get(pid, 0.0), r)
    candidatos = sorted(mejor.items(), key=lambda kv: -kv[1])[:3]
    if candidatos and candidatos[0][1] >= UMBRAL_SIMILITUD:
        pid, score = candidatos[0]
        propio = next((a for a in propios if a.producto_id == pid), None)
        return Propuesta("similitud", pid, propio.factor_a_base if propio else None,
                         propio.unidad_compra if propio else None, score,
                         [c for c in candidatos if c[1] >= UMBRAL_SIMILITUD])
    return Propuesta("ninguno", candidatos=[c for c in candidatos if c[1] >= 0.4])


_CANTIDAD = {"kg": ("kg", 1.0), "g": ("kg", 0.001), "gr": ("kg", 0.001), "l": ("l", 1.0), "lt": ("l", 1.0),
             "cl": ("l", 0.01), "ml": ("l", 0.001)}


def sugerir_factor(unidad_compra: str | None, descripcion: str, unidad_base: str) -> float | None:
    """Cuántas unidades base trae una unidad de compra, si se puede deducir; None si no."""
    u = normalizar(unidad_compra)
    if u in ("docena", "dz"):
        return 12.0 if unidad_base == "ud" else None
    if u in _CANTIDAD and _CANTIDAD[u][0] == unidad_base:
        return _CANTIDAD[u][1]
    texto = (descripcion or "").lower().replace(",", ".")
    m = re.search(r"(\d+)\s*x\s*(\d+(?:\.\d+)?)\s*(kg|gr|g|lt|l|ml|cl)\b", texto)
    if m and _CANTIDAD[m.group(3)][0] == unidad_base:
        return round(int(m.group(1)) * float(m.group(2)) * _CANTIDAD[m.group(3)][1], 6)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|gr|g|lt|l|ml|cl)\b", texto)
    if m and _CANTIDAD[m.group(2)][0] == unidad_base:
        return round(float(m.group(1)) * _CANTIDAD[m.group(2)][1], 6)
    m = re.search(r"(\d+)\s*(ud|uds|unidades)\b", texto)
    if m and unidad_base == "ud":
        return float(m.group(1))
    if u in ("ud", "uds", "unidad", "unidades") and unidad_base == "ud":
        return 1.0
    return None


def precio_base(precio_unitario: float | None, descuento_pct: float | None, factor: float | None) -> float | None:
    """€ por unidad base: el precio ya descontado (decisión 014) dividido por el factor."""
    if precio_unitario is None or not factor:
        return None
    return round(precio_unitario * (1 - (descuento_pct or 0) / 100) / factor, 4)


@dataclass(frozen=True)
class Emparejamiento:
    """Lo que la persona dejó para una línea al aprobar."""
    producto_id: int
    unidad_compra: str
    factor: float
    nivel_propuesto: str = "ninguno"          # lo que había propuesto el sistema
    producto_propuesto_id: int | None = None
    factor_propuesto: float | None = None
    oferta: bool = False                      # precio de oferta o de prueba

    @property
    def sin_cambios(self) -> bool:
        """La persona aceptó la propuesta tal cual (producto y factor): cuenta como confirmación."""
        return (self.nivel_propuesto != "ninguno" and self.producto_propuesto_id == self.producto_id
                and self.factor_propuesto == self.factor)
