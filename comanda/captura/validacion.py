"""Validación mínima de un documento leído, para la bandeja.

Son avisos, no bloqueos: un papel puede estar mal sumado de verdad. Solo bloquea
la aprobación lo que impide guardar el documento (falta proveedor, número o fecha).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from comanda.evaluacion.metricas import normalizar
from comanda.modelos import DocumentoLeido

TOLERANCIA = 0.02  # euros: por redondeos de línea a línea
TIPOS_IVA = (0.0, 4.0, 10.0, 21.0)  # tipos de IVA habituales en compras de hostelería
# Canarias (IGIC), según la Agencia Tributaria Canaria y la Ley 9/2025 (consultado el 22-12-2026). Ver DECISIONES 042.
TIPOS_IGIC = (0.0, 1.0, 3.0, 5.0, 7.0, 9.5, 15.0, 20.0)
DIAS_ANTIGUO = 90

TIPOS = {"F": "Factura", "A": "Albarán", "P": "Presupuesto", "O": "Otro"}
TIPOS_NO_COMPRA = ("P", "O")  # nunca se validan: no entran en costes ni en precios


@dataclass(frozen=True)
class Aviso:
    nivel: str  # "error" bloquea la aprobación; "aviso" y "info" no (el aviso pide mirar, la info solo informa)
    campo: str  # "cabecera" o "linea N"
    mensaje: str
    codigo: str = ""  # V1..V7: permite contar qué avisos saltan y cuáles acierta la evaluación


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
        out.append(Aviso("aviso", "cabecera", f"La fecha {fecha.isoformat()} es futura.", "V7"))
    elif fecha and (hoy - fecha).days > DIAS_ANTIGUO:
        out.append(Aviso("info", "cabecera",
                         f"La fecha {fecha.isoformat()} es de hace más de {DIAS_ANTIGUO} días.", "V7"))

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
                    f"{ln.descripcion}: cantidad × precio da {esperado:.2f} € y el importe es {ln.importe:.2f} €.",
                    "V1"))

    importes = [ln.importe for ln in doc.lineas]
    if doc.lineas and all(i is not None for i in importes) and doc.base_imponible is not None:
        suma = sum(importes)  # type: ignore[arg-type]
        if not _cerca(suma, doc.base_imponible, TOLERANCIA * max(1, len(importes) // 5)):
            out.append(Aviso(
                "aviso", "cabecera",
                f"Las líneas suman {suma:.2f} € y la base imponible es {doc.base_imponible:.2f} €.", "V2"))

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
                f"y el total es {doc.total:.2f} €.", "V4"))
    out += _iva_por_tipo(doc)
    return out


def _iva_por_tipo(doc: DocumentoLeido) -> list[Aviso]:
    """V3: agrupa las líneas por tipo de IVA y compara la cuota calculada con el IVA del papel."""
    out: list[Aviso] = []
    # Un documento lleva IVA o IGIC, no los dos: se toma el que explica más líneas y se avisa del resto.
    usados = [ln.iva_pct for ln in doc.lineas if ln.iva_pct is not None]
    impuesto, tipos = max((("IVA", TIPOS_IVA), ("IGIC", TIPOS_IGIC)), key=lambda f: sum(t in f[1] for t in usados))
    for n, ln in enumerate(doc.lineas, start=1):
        if ln.iva_pct is not None and ln.iva_pct not in tipos:
            out.append(Aviso("aviso", f"línea {n}", f"{ln.descripcion}: el {impuesto} {ln.iva_pct:g} % no es un tipo "
                             f"habitual ({', '.join(f'{t:g}' for t in tipos)} %).", "V3"))
    if doc.total_iva is None or not doc.lineas or any(ln.importe is None or ln.iva_pct is None for ln in doc.lineas):
        return out
    bases: dict[float, float] = {}
    for ln in doc.lineas:
        bases[ln.iva_pct] = bases.get(ln.iva_pct, 0.0) + ln.importe  # type: ignore[index, operator]
    cuota = {t: round(b * t / 100, 2) for t, b in bases.items()}
    esperado = round(sum(cuota.values()), 2)
    if not _cerca(esperado, doc.total_iva):
        detalle = "; ".join(f"{t:g} %: {b:.2f} € → {cuota[t]:.2f} €" for t, b in sorted(bases.items()))
        out.append(Aviso("aviso", "cabecera", f"Por tipos de IVA ({detalle}) la cuota sería {esperado:.2f} € y el "
                         f"papel pone {doc.total_iva:.2f} €.", "V3"))
    return out


def _precio(valor: float) -> str:
    """Con dos decimales, o con hasta cuatro si el precio los tiene."""
    texto = f"{valor:.4f}".rstrip("0")
    return texto if len(texto.split(".")[1]) >= 2 else f"{valor:.2f}"


def comprobaciones(doc: DocumentoLeido) -> list[str]:
    """Las comprobaciones numéricas que se han podido hacer, escritas para leerlas. Si fallan, lo dice `validar`."""
    out = []
    for n, ln in enumerate(doc.lineas, start=1):
        if ln.cantidad is not None and ln.precio_unitario is not None and ln.importe is not None:
            descuento = f" − {ln.descuento_pct:g} %" if ln.descuento_pct else ""
            out.append(f"Línea {n}, {ln.descripcion}: {ln.cantidad:g} × {_precio(ln.precio_unitario)} €{descuento} "
                       f"= {ln.importe:.2f} €")
    if doc.lineas and all(ln.importe is not None for ln in doc.lineas) and doc.base_imponible is not None:
        out.append(f"Las líneas suman la base imponible: {doc.base_imponible:.2f} €")
    if None not in (doc.base_imponible, doc.total_iva, doc.total):
        out.append(f"Base {doc.base_imponible:.2f} € + impuesto {doc.total_iva:.2f} € = total {doc.total:.2f} €")
    return out


def n_comprobaciones(doc: DocumentoLeido) -> int:
    """Cuántas comprobaciones numéricas se han podido hacer. Con 0, «todo cuadra» no significa nada."""
    return len(comprobaciones(doc))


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
        if not _mismo_valor(k, propuesta.get(k), v):
            cambios.append(k)
    pl, fl = propuesta.get("lineas", []), final.get("lineas", [])
    if len(pl) != len(fl):
        cambios.append(f"lineas: {len(pl)} leídas, {len(fl)} finales")
    for n, (a, b) in enumerate(zip(pl, fl, strict=False), start=1):
        for k, v in b.items():
            if a.get(k) != v:
                cambios.append(f"linea {n}.{k}")
    return cambios


def _mismo_valor(campo: str, leido, final) -> bool:
    """Un CIF escrito con puntos, guiones, espacios o minúsculas es el mismo CIF: no es una corrección."""
    if campo == "proveedor_cif" and leido and final:
        return normalizar(leido) == normalizar(final)
    return leido == final


def normalizar_numero(numero: str | None) -> str:
    """Último grupo de cifras sin ceros a la izquierda: «F-0042», «42» y «2026/0042» dan «42»."""
    grupos = re.findall(r"\d+", numero or "")
    return str(int(grupos[-1])) if grupos else re.sub(r"\W", "", (numero or "").upper())


def _huella_lineas(lineas: list[dict]) -> Counter:
    return Counter((normalizar(ln["descripcion"]), round(float(ln["cantidad"]), 3),
                    round(float(ln["importe"]), 2) if ln.get("importe") is not None else None) for ln in lineas)


def avisos_duplicado(doc: DocumentoLeido, candidatos: list[dict]) -> list[Aviso]:
    """V5 y V6: documentos del mismo proveedor y tipo que podrían ser este mismo.

    `candidatos`: dicts con id, estado, numero, fecha (texto AAAA-MM-DD), total y lineas (dicts con
    descripcion, cantidad, importe). Nunca bloquea (solo avisa), salvo el caso que ya impide guardar:
    mismo número exacto ya validado, que la base de datos no admite dos veces.
    """
    out: list[Aviso] = []
    n_doc = normalizar_numero(doc.numero)
    mias = _huella_lineas([ln.model_dump() for ln in doc.lineas])
    for c in candidatos:
        donde = "ya validado" if c["estado"] == "validado" else "pendiente en la bandeja"
        mismo_numero = bool(doc.numero.strip()) and normalizar_numero(c["numero"]) == n_doc
        mismo_importe = (doc.total is not None and c.get("total") is not None and _cerca(doc.total, c["total"], 0.005)
                         and doc.fecha.strip() != "" and doc.fecha == c["fecha"])
        if not (mismo_numero or mismo_importe):
            continue
        if mismo_numero:
            otras = _huella_lineas(c["lineas"])
            comparacion = ("y las líneas coinciden: es el mismo documento" if mias == otras and mias
                           else f"pero las líneas no coinciden ({sum((mias - otras).values())} distintas): "
                                "revisa si son documentos distintos")
            exacto = c["numero"].strip() == doc.numero.strip()
            nivel = "error" if exacto and c["estado"] == "validado" else "aviso"
            out.append(Aviso(nivel, "cabecera", f"El número {doc.numero} ya está en otro documento "
                             f"({c['numero']}, {c['fecha']}, {donde}) {comparacion}.", "V5"))
        else:
            out.append(Aviso("aviso", "cabecera", f"Otro documento ({c['numero']}, {donde}) tiene la "
                             f"misma fecha y el mismo total ({doc.total:.2f} €) con otro número: ¿es el mismo?",
                             "V6"))
    return out
