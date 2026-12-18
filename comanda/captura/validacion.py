"""Validación mínima de un documento leído, para la bandeja.

Son avisos, no bloqueos: un papel puede estar mal sumado de verdad. Solo bloquea
la aprobación lo que impide guardar el documento (falta proveedor, número o fecha).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from comanda.modelos import DocumentoLeido

TOLERANCIA = 0.02  # euros: por redondeos de línea a línea

TIPOS = {"F": "Factura", "A": "Albarán", "P": "Presupuesto", "O": "Otro"}
TIPOS_NO_COMPRA = ("P", "O")  # nunca se validan: no entran en costes ni en precios


@dataclass(frozen=True)
class Aviso:
    nivel: str  # "error" bloquea la aprobación; "aviso" y "info" no (el aviso pide mirar, la info solo informa)
    campo: str  # "cabecera" o "linea N"
    mensaje: str


def _cerca(a: float, b: float, tol: float = TOLERANCIA) -> bool:
    return abs(a - b) <= tol


def validar(doc: DocumentoLeido, hoy: date | None = None, proveedor_conocido: bool = True) -> list[Aviso]:
    hoy = hoy or date.today()
    out: list[Aviso] = []

    if doc.tipo in TIPOS_NO_COMPRA:
        out.append(Aviso("error", "cabecera",
                         f"Está como {TIPOS[doc.tipo].lower()}, que no cuenta como compra. Si es una factura o un "
                         "albarán, cambia el tipo; si no, archívalo."))
    if not proveedor_conocido or not doc.proveedor_nombre.strip():
        out.append(Aviso("error", "cabecera", "Falta elegir el proveedor."))
    if not doc.numero.strip():
        out.append(Aviso("error", "cabecera", "Falta el número del documento."))

    fecha = _fecha(doc.fecha)
    if not doc.fecha.strip():
        out.append(Aviso("error", "cabecera", "Falta la fecha del documento."))
    elif fecha is None:
        out.append(Aviso("error", "cabecera", f"La fecha «{doc.fecha}» no es válida (AAAA-MM-DD)."))
    elif fecha > hoy:
        out.append(Aviso("aviso", "cabecera", f"La fecha {fecha.isoformat()} es futura."))

    if doc.fecha_vencimiento:
        venc = _fecha(doc.fecha_vencimiento)
        if venc is None:
            out.append(Aviso("error", "cabecera", "El vencimiento no es una fecha válida."))
        elif fecha and venc < fecha:
            out.append(Aviso("aviso", "cabecera", "El vencimiento es anterior a la fecha del documento."))

    if not doc.lineas:
        out.append(Aviso("aviso", "cabecera", "El documento no tiene líneas."))

    for n, ln in enumerate(doc.lineas, start=1):
        if ln.cantidad is not None and ln.precio_unitario is not None and ln.importe is not None:
            esperado = ln.cantidad * ln.precio_unitario * (1 - (ln.descuento_pct or 0) / 100)
            if not _cerca(esperado, ln.importe):
                out.append(Aviso(
                    "aviso", f"línea {n}",
                    f"{ln.descripcion}: cantidad × precio da {esperado:.2f} € y el importe es {ln.importe:.2f} €."))

    importes = [ln.importe for ln in doc.lineas]
    if doc.lineas and all(i is not None for i in importes) and doc.base_imponible is not None:
        suma = sum(importes)  # type: ignore[arg-type]
        if not _cerca(suma, doc.base_imponible, TOLERANCIA * max(1, len(importes) // 5)):
            out.append(Aviso(
                "aviso", "cabecera",
                f"Las líneas suman {suma:.2f} € y la base imponible es {doc.base_imponible:.2f} €."))

    faltan = [n for n, v in (("base imponible", doc.base_imponible), ("IVA", doc.total_iva), ("total", doc.total))
              if v is None]
    sin_precios = bool(doc.lineas) and all(ln.precio_unitario is None and ln.importe is None for ln in doc.lineas)
    if len(faltan) == 3 and doc.tipo == "A" and sin_precios:
        out.append(Aviso("info", "cabecera", "Albarán sin importes: no hay totales que comprobar."))
    elif len(faltan) == 3:
        out.append(Aviso("aviso", "cabecera", "No hay totales para comprobar: faltan base imponible, IVA y total. "
                                              "¿La foto cubre todo el documento?"))
    elif faltan:
        out.append(Aviso("aviso", "cabecera", f"Falta {', '.join(faltan)}: no se puede comprobar la suma de "
                                              "los totales."))

    if None not in (doc.base_imponible, doc.total_iva, doc.total):
        if not _cerca(doc.base_imponible + doc.total_iva, doc.total):  # type: ignore[operator]
            out.append(Aviso(
                "aviso", "cabecera",
                f"Base + IVA da {doc.base_imponible + doc.total_iva:.2f} € "  # type: ignore[operator]
                f"y el total es {doc.total:.2f} €."))
    return out


def n_comprobaciones(doc: DocumentoLeido) -> int:
    """Cuántas comprobaciones numéricas se han podido hacer. Con 0, «todo cuadra» no significa nada."""
    n = sum(1 for ln in doc.lineas
            if ln.cantidad is not None and ln.precio_unitario is not None and ln.importe is not None)
    if doc.lineas and all(ln.importe is not None for ln in doc.lineas) and doc.base_imponible is not None:
        n += 1
    if None not in (doc.base_imponible, doc.total_iva, doc.total):
        n += 1
    return n


def hay_errores(avisos: list[Aviso]) -> bool:
    return any(a.nivel == "error" for a in avisos)


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        return None


def campos_corregidos(propuesta: dict, final: dict) -> list[str]:
    """Campos que la persona cambió respecto a lo leído. Alimenta la tasa real de correcciones."""
    cambios = []
    for k, v in final.items():
        if k == "lineas":
            continue
        if propuesta.get(k) != v:
            cambios.append(k)
    pl, fl = propuesta.get("lineas", []), final.get("lineas", [])
    if len(pl) != len(fl):
        cambios.append(f"lineas: {len(pl)} leídas, {len(fl)} finales")
    for n, (a, b) in enumerate(zip(pl, fl, strict=False), start=1):
        for k, v in b.items():
            if a.get(k) != v:
                cambios.append(f"linea {n}.{k}")
    return cambios
