"""Generador de facturas y albaranes ficticios con su verdad etiquetada.

Uso:
    python -m comanda.sinteticos.facturas            # regenera imágenes y verdad
    python -m comanda.sinteticos.facturas --solo-verdad

Todo es SIMULADO: proveedores, precios y cantidades son inventados.
La verdad (JSON) no depende de las fuentes instaladas; las imágenes sí pueden
variar un poco entre máquinas, por eso se guardan en el repositorio.
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from comanda.modelos import LineaLeida, Verdad
from comanda.sinteticos import maestros

SEMILLA = 20261217
DIR_DOCS = maestros.DIR_SINTETICOS / "documentos"
DIR_IMG = DIR_DOCS / "imagenes"
DIR_VERDAD = DIR_DOCS / "verdad"

CLIENTE = ("Restaurante Demo Comanda", "B00000999", "C/ Ejemplo 1, 00000 Villademo")
DIRECCIONES = {
    "HVC": "Camino de la Vega 12, 00001 Villademo",
    "LMA": "Polígono Monteazul, nave 4, 00002 Villademo",
    "OTF": "C/ Horno 7, 00003 Villademo",
    "TCN": "Av. del Puerto 90, 00004 Villademo",
    "DAC": "Polígono Sur, parcela 21, 00005 Villademo",
}

# Subidas de precio a partir de diciembre, para que el caso 2 tenga algo que detectar.
SUBIDAS_DICIEMBRE = {"aguacate": 0.095, "huevo": 0.086, "café en grano": 0.06, "mantequilla": 0.04}
DESCUENTOS = {"AC-1006": 5.0, "AC-1004": 3.0, "CF-510": 10.0}


# ---------------------------------------------------------------------------
# Plan de documentos
# ---------------------------------------------------------------------------


@dataclass
class Plan:
    id: str
    tipo: str  # F o A
    proveedor: str
    numero: str
    fecha: date
    plantilla: str
    variante: str
    valorado: bool = True
    agrupa: list[str] = field(default_factory=list)  # ids de albaranes que agrupa la factura
    modo_agrupacion: str | None = None  # "por_albaran" o "resumen"
    articulos: list[str] = field(default_factory=list)  # códigos de proveedor a incluir


PLAN: list[Plan] = [
    # Lácteos: albaranes valorados y factura mensual con las líneas de cada albarán.
    Plan("doc01", "A", "LMA", "AL-26-1103", date(2026, 11, 3), "moderna", "limpia",
         articulos=["L-2001", "L-2002", "L-2003", "L-2005"]),
    Plan("doc02", "A", "LMA", "AL-26-1110", date(2026, 11, 10), "moderna", "rotada",
         articulos=["L-2001", "L-2004", "L-2006"]),
    Plan("doc03", "A", "LMA", "AL-26-1117", date(2026, 11, 17), "moderna", "sombra",
         articulos=["L-2001", "L-2002", "L-2005"]),
    Plan("doc04", "A", "LMA", "AL-26-1124", date(2026, 11, 24), "moderna", "sello",
         articulos=["L-2001", "L-2003", "L-2004", "L-2006"]),
    Plan("doc05", "F", "LMA", "FM-2026/0011", date(2026, 11, 30), "clasica", "limpia",
         agrupa=["doc01", "doc02", "doc03", "doc04"], modo_agrupacion="por_albaran"),
    # Obrador: albaranes sin valorar (tique) y factura mensual resumida por producto.
    Plan("doc06", "A", "OTF", "1043", date(2026, 11, 4), "ticket", "limpia", valorado=False,
         articulos=["PM-01", "BR-02", "CR-03"]),
    Plan("doc07", "A", "OTF", "1077", date(2026, 11, 11), "ticket", "perspectiva", valorado=False,
         articulos=["PM-01", "BR-02", "CR-03", "PB-04"]),
    Plan("doc08", "A", "OTF", "1112", date(2026, 11, 18), "ticket", "ruido_jpeg", valorado=False,
         articulos=["PM-01", "CR-03"]),
    Plan("doc09", "A", "OTF", "1149", date(2026, 11, 25), "ticket", "rotada", valorado=False,
         articulos=["PM-01", "BR-02", "CR-03", "PB-04"]),
    Plan("doc10", "F", "OTF", "F26-0112", date(2026, 11, 30), "clasica", "perspectiva",
         agrupa=["doc06", "doc07", "doc08", "doc09"], modo_agrupacion="resumen"),
    # Facturas directas.
    Plan("doc11", "F", "HVC", "HV/2026/1187", date(2026, 11, 6), "clasica", "limpia",
         articulos=["HV-101", "HV-102", "HV-103", "HV-104", "HV-105", "HV-110"]),
    Plan("doc12", "F", "HVC", "HV/2026/1243", date(2026, 11, 20), "clasica", "baja_resolucion",
         articulos=["HV-101", "HV-102", "HV-106", "HV-107", "HV-108", "HV-109"]),
    Plan("doc13", "F", "HVC", "HV/2026/1301", date(2026, 12, 4), "clasica", "sombra",
         articulos=["HV-101", "HV-103", "HV-104", "HV-105", "HV-107", "HV-109", "HV-110"]),
    Plan("doc14", "F", "HVC", "HV/2026/1355", date(2026, 12, 11), "clasica", "rotada",
         articulos=["HV-101", "HV-102", "HV-103", "HV-106", "HV-108"]),
    Plan("doc15", "F", "TCN", "TCN-26-0458", date(2026, 11, 12), "moderna", "limpia",
         articulos=["CF-500", "CF-510", "TE-200", "CA-300"]),
    Plan("doc16", "F", "TCN", "TCN-26-0512", date(2026, 12, 10), "moderna", "ruido_jpeg",
         articulos=["CF-500", "TE-200"]),
    Plan("doc17", "F", "DAC", "DAC 2026-04417", date(2026, 11, 10), "clasica", "sello",
         articulos=["AC-1001", "AC-1002", "AC-1003", "AC-1004", "AC-1005", "AC-1010", "AC-1011"]),
    Plan("doc18", "F", "DAC", "DAC 2026-04702", date(2026, 11, 24), "clasica", "baja_resolucion",
         articulos=["AC-1001", "AC-1006", "AC-1007", "AC-1008", "AC-1009"]),
    Plan("doc19", "F", "DAC", "DAC 2026-04981", date(2026, 12, 8), "moderna", "perspectiva",
         articulos=["AC-1001", "AC-1002", "AC-1005", "AC-1006", "AC-1007", "AC-1010", "AC-1011",
                    "AC-1003", "AC-1009"]),
    Plan("doc20", "F", "DAC", "DAC 2026-05133", date(2026, 12, 15), "clasica", "sombra",
         articulos=["AC-1001", "AC-1004", "AC-1008"]),
]


# ---------------------------------------------------------------------------
# Construcción de la verdad
# ---------------------------------------------------------------------------


def _r2(x: float) -> float:
    return float(round(x + 1e-9, 2))


def _precio(art: maestros.ArticuloCatalogo, fecha: date) -> float:
    subida = SUBIDAS_DICIEMBRE.get(art.producto, 0.0) if fecha >= date(2026, 12, 1) else 0.0
    return _r2(art.precio_ficticio * (1 + subida))


def _cantidad(art: maestros.ArticuloCatalogo, rng: random.Random) -> float:
    if art.unidad_compra == "kg":
        return rng.choice([1, 1.5, 2, 2.5, 3, 4, 5])
    if art.proveedor == "OTF":
        return rng.choice([4, 6, 8, 10, 12, 15, 20, 24, 30])
    if art.unidad_compra == "docena":
        return rng.choice([5, 6, 8, 10])
    return rng.choice([1, 2, 2, 3, 4, 6, 12])


def _linea(art, productos, fecha, cantidad, valorado, albaran=None) -> LineaLeida:
    iva = productos[art.producto].iva_pct
    if not valorado:
        return LineaLeida(descripcion=art.nombre_en_documento, cantidad=cantidad,
                          unidad=art.unidad_compra)
    precio = _precio(art, fecha)
    dto = DESCUENTOS.get(art.codigo_proveedor)
    importe = _r2(cantidad * precio * (1 - (dto or 0) / 100))
    return LineaLeida(descripcion=art.nombre_en_documento, cantidad=cantidad,
                      unidad=art.unidad_compra, precio_unitario=precio, descuento_pct=dto,
                      iva_pct=iva, importe=importe, albaran_numero=albaran)


def _totales(lineas: list[LineaLeida]) -> tuple[float, float, float, dict[float, float]]:
    por_tipo: dict[float, float] = {}
    for ln in lineas:
        por_tipo[ln.iva_pct] = por_tipo.get(ln.iva_pct, 0.0) + (ln.importe or 0.0)
    base = _r2(sum(por_tipo.values()))
    iva = _r2(sum(_r2(b * t / 100) for t, b in por_tipo.items()))
    return base, iva, _r2(base + iva), {t: _r2(b) for t, b in sorted(por_tipo.items())}


def construir_verdades() -> dict[str, Verdad]:
    rng = random.Random(SEMILLA)
    provs = maestros.proveedores()
    prods = maestros.productos()
    cat = {a.codigo_proveedor: a for a in maestros.catalogo()}
    verdades: dict[str, Verdad] = {}
    cantidades: dict[str, dict[str, float]] = {}  # id albarán -> código -> cantidad

    for p in PLAN:
        prov = provs[p.proveedor]
        lineas: list[LineaLeida] = []
        if p.agrupa and p.modo_agrupacion == "por_albaran":
            for alb_id in p.agrupa:
                alb = verdades[alb_id]
                for cod, cant in cantidades[alb_id].items():
                    lineas.append(_linea(cat[cod], prods, alb_fecha(alb), cant, True, alb.numero))
        elif p.agrupa and p.modo_agrupacion == "resumen":
            suma: dict[str, float] = {}
            for alb_id in p.agrupa:
                for cod, cant in cantidades[alb_id].items():
                    suma[cod] = suma.get(cod, 0) + cant
            lineas = [_linea(cat[c], prods, p.fecha, q, True) for c, q in sorted(suma.items())]
        else:
            cantidades[p.id] = {c: _cantidad(cat[c], rng) for c in p.articulos}
            lineas = [_linea(cat[c], prods, p.fecha, q, p.valorado)
                      for c, q in cantidades[p.id].items()]

        if p.valorado:
            base, iva, total, _ = _totales(lineas)
        else:
            base = iva = total = None
        if p.tipo == "A":
            iva = total = None  # los albaranes valorados solo muestran la suma sin IVA
        verdades[p.id] = Verdad(
            id=p.id,
            imagen=f"imagenes/{p.id}.jpg",
            plantilla=p.plantilla,
            variante=p.variante,
            tipo=p.tipo,
            proveedor_nombre=prov.nombre,
            proveedor_cif=prov.cif,
            numero=p.numero,
            fecha=p.fecha.isoformat(),
            fecha_vencimiento=(p.fecha + timedelta(days=prov.dias_pago)).isoformat()
            if p.tipo == "F" else None,
            base_imponible=base,
            total_iva=iva,
            total=total,
            albaranes_referenciados=[verdades[a].numero for a in p.agrupa],
            lineas=lineas,
        )
    return verdades


def alb_fecha(v: Verdad) -> date:
    return date.fromisoformat(v.fecha)


# ---------------------------------------------------------------------------
# Dibujo
# ---------------------------------------------------------------------------

_FUENTES = {
    "sans": ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"],
    "sans_b": ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"],
    "mono": ["DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "Courier New.ttf"],
    "mono_b": ["DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf", "Courier New Bold.ttf"],
    "serif_b": ["DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "Times New Roman Bold.ttf"],
}


def fuente(tipo: str, tam: int) -> ImageFont.FreeTypeFont:
    for nombre in _FUENTES[tipo]:
        try:
            return ImageFont.truetype(nombre, tam)
        except OSError:
            continue
    return ImageFont.load_default(tam)


def num(x: float, dec: int = 2) -> str:
    s = f"{x:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def cant(x: float) -> str:
    return num(x, 0) if float(x).is_integer() else num(x, 3).rstrip("0")


MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def fecha_txt(iso: str, estilo: str) -> str:
    d = date.fromisoformat(iso)
    if estilo == "moderna":
        return f"{d.day} {MESES[d.month - 1]} {d.year}"
    if estilo == "ticket":
        return d.strftime("%d-%m-%y")
    return d.strftime("%d/%m/%Y")


def _der(dr: ImageDraw.ImageDraw, x: int, y: int, txt: str, f) -> None:
    dr.text((x - dr.textlength(txt, font=f), y), txt, fill="black", font=f)


def _pie(dr: ImageDraw.ImageDraw, ancho: int, alto: int) -> None:
    f = fuente("sans", 16)
    t = "Documento ficticio generado para pruebas de Comanda. Datos simulados."
    dr.text(((ancho - dr.textlength(t, font=f)) / 2, alto - 40), t, fill=(120, 120, 120), font=f)


def _cuadro_totales(dr, x_der, y, v: Verdad, f, fb) -> int:
    _, _, _, por_tipo = _totales(v.lineas)
    for tipo, base in por_tipo.items():
        _der(dr, x_der - 260, y, f"Base {num(tipo, 0)}%", f)
        _der(dr, x_der - 130, y, num(base), f)
        _der(dr, x_der, y, f"IVA {num(base * tipo / 100)}", f)
        y += 30
    y += 10
    for etiqueta, valor in (("Base imponible", v.base_imponible), ("Total IVA", v.total_iva)):
        _der(dr, x_der - 180, y, etiqueta, f)
        _der(dr, x_der, y, num(valor) + " €", f)
        y += 32
    dr.line((x_der - 420, y, x_der, y), fill="black", width=2)
    y += 8
    _der(dr, x_der - 180, y, "TOTAL", fb)
    _der(dr, x_der, y, num(v.total) + " €", fb)
    return y + 50


def dibujar_clasica(v: Verdad, prov: maestros.Proveedor, cat_por_desc: dict) -> Image.Image:
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    f, fb, fs = fuente("sans", 22), fuente("sans_b", 22), fuente("sans", 19)
    tam = 36
    while dr.textlength(prov.nombre, font=fuente("serif_b", tam)) > 660:
        tam -= 2
    dr.text((70, 60), prov.nombre, fill="black", font=fuente("serif_b", tam))
    dr.text((70, 110), f"CIF {prov.cif}", fill="black", font=f)
    dr.text((70, 140), DIRECCIONES[prov.codigo], fill="black", font=f)
    dr.text((70, 170), prov.email_pedidos.replace("pedidos@", "administracion@"), fill="black", font=f)

    titulo = "FACTURA" if v.tipo == "F" else "ALBARÁN"
    dr.rectangle((760, 60, 1170, 230), outline="black", width=2)
    dr.text((785, 72), titulo, fill="black", font=fuente("sans_b", 40))
    dr.text((785, 130), f"Nº: {v.numero}", fill="black", font=f)
    dr.text((785, 160), f"Fecha: {fecha_txt(v.fecha, 'clasica')}", fill="black", font=f)
    if v.fecha_vencimiento:
        dr.text((785, 190), f"Vencimiento: {fecha_txt(v.fecha_vencimiento, 'clasica')}",
                fill="black", font=f)

    dr.rectangle((70, 260, 700, 380), outline=(90, 90, 90), width=1)
    dr.text((85, 270), "Cliente", fill=(90, 90, 90), font=fs)
    dr.text((85, 298), CLIENTE[0], fill="black", font=fb)
    dr.text((85, 328), f"CIF {CLIENTE[1]} · {CLIENTE[2]}", fill="black", font=fs)

    cols = [(70, "Código"), (200, "Descripción"), (640, "Cant."), (740, "Ud."), (840, "Precio"),
            (975, "Dto."), (1055, "IVA"), (1170, "Importe")]
    y = 420
    dr.rectangle((60, y - 8, 1180, y + 30), fill=(230, 230, 230))
    for x, t in cols:
        if t in ("Cant.", "Precio", "Importe", "Dto.", "IVA"):
            _der(dr, x + (60 if t in ("Cant.", "Precio") else 0), y, t, fb)
        else:
            dr.text((x, y), t, fill="black", font=fb)
    y += 45
    albaran_actual = None
    for ln in v.lineas:
        if ln.albaran_numero and ln.albaran_numero != albaran_actual:
            albaran_actual = ln.albaran_numero
            dr.text((200, y), f"Albarán {albaran_actual}", fill="black", font=fuente("sans_b", 20))
            y += 32
        art = cat_por_desc[ln.descripcion]
        dr.text((70, y), art.codigo_proveedor, fill="black", font=fs)
        dr.text((200, y), ln.descripcion, fill="black", font=fs)
        _der(dr, 700, y, cant(ln.cantidad), fs)
        dr.text((740, y), ln.unidad or "", fill="black", font=fs)
        if ln.precio_unitario is not None:
            _der(dr, 900, y, num(ln.precio_unitario), fs)
            _der(dr, 975, y, num(ln.descuento_pct, 0) + "%" if ln.descuento_pct else "", fs)
            _der(dr, 1055, y, num(ln.iva_pct, 0) + "%", fs)
            _der(dr, 1170, y, num(ln.importe), fs)
        y += 32
        dr.line((60, y - 4, 1180, y - 4), fill=(210, 210, 210), width=1)
    y += 20
    if v.albaranes_referenciados and not any(ln.albaran_numero for ln in v.lineas):
        dr.text((70, y), "Albaranes: " + ", ".join(v.albaranes_referenciados), fill="black", font=fs)
        y += 40
    if v.base_imponible is not None and v.total is not None:
        _cuadro_totales(dr, 1170, y + 10, v, f, fuente("sans_b", 28))
    dr.text((70, H - 120), f"Forma de pago: transferencia a {prov.dias_pago} días.", fill="black",
            font=fs)
    _pie(dr, W, H)
    return img


def dibujar_moderna(v: Verdad, prov: maestros.Proveedor, cat_por_desc: dict) -> Image.Image:
    W, H = 1240, 1754
    color = {"LMA": (32, 92, 160), "TCN": (110, 62, 40), "DAC": (30, 120, 90)}[prov.codigo]
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    f, fb, fs = fuente("sans", 22), fuente("sans_b", 22), fuente("sans", 20)
    dr.rectangle((0, 0, W, 170), fill=color)
    dr.text((70, 45), prov.nombre.upper(), fill="white", font=fuente("sans_b", 38))
    dr.text((70, 105), f"{DIRECCIONES[prov.codigo]} · NIF {prov.cif}", fill="white", font=f)

    titulo = "Factura" if v.tipo == "F" else "Albarán de entrega"
    dr.text((70, 210), titulo, fill=color, font=fuente("sans_b", 44))
    dr.text((70, 275), f"Número  {v.numero}", fill="black", font=f)
    dr.text((70, 305), f"Fecha  {fecha_txt(v.fecha, 'moderna')}", fill="black", font=f)
    if v.fecha_vencimiento:
        dr.text((70, 335), f"Vence  {fecha_txt(v.fecha_vencimiento, 'moderna')}", fill="black", font=f)
    dr.text((700, 275), "Facturar a", fill=color, font=fb)
    dr.text((700, 305), CLIENTE[0], fill="black", font=f)
    dr.text((700, 335), CLIENTE[2], fill="black", font=fs)

    y = 410
    dr.text((70, y), "Descripción", fill=color, font=fb)
    for x, t in ((690, "Cantidad"), (840, "Precio ud."), (930, "Dto"), (1020, "IVA"), (1170, "Total")):
        _der(dr, x, y, t, fb)
    y += 45
    for i, ln in enumerate(v.lineas):
        if i % 2 == 0:
            dr.rectangle((60, y - 6, 1180, y + 30), fill=(243, 245, 248))
        dr.text((70, y), ln.descripcion, fill="black", font=fs)
        _der(dr, 690, y, f"{cant(ln.cantidad)} {ln.unidad}", fs)
        if ln.precio_unitario is not None:
            _der(dr, 840, y, num(ln.precio_unitario) + " €", fs)
            _der(dr, 930, y, f"-{num(ln.descuento_pct, 0)}%" if ln.descuento_pct else "—", fs)
            _der(dr, 1020, y, num(ln.iva_pct, 0) + "%", fs)
            _der(dr, 1170, y, num(ln.importe) + " €", fs)
        y += 38
    y += 30
    if v.tipo == "A" and v.base_imponible is not None:
        _der(dr, 1000, y, "Total albarán (sin IVA)", fb)
        _der(dr, 1170, y, num(v.base_imponible) + " €", fb)
        dr.text((70, H - 160), "Recibí conforme: ______________________", fill="black", font=f)
    elif v.total is not None:
        _cuadro_totales(dr, 1170, y, v, f, fuente("sans_b", 30))
    _pie(dr, W, H)
    return img


def dibujar_ticket(v: Verdad, prov: maestros.Proveedor, cat_por_desc: dict) -> Image.Image:
    W = 620
    H = 620 + 70 * len(v.lineas)
    img = Image.new("RGB", (W, H), (252, 250, 244))
    dr = ImageDraw.Draw(img)
    f, fb = fuente("mono", 22), fuente("mono_b", 24)

    def centro(y, t, fnt):
        dr.text(((W - dr.textlength(t, font=fnt)) / 2, y), t, fill="black", font=fnt)

    centro(30, prov.nombre.upper(), fb)
    centro(65, DIRECCIONES[prov.codigo], fuente("mono", 16))
    centro(90, f"NIF {prov.cif}", f)
    centro(140, "ALBARAN DE ENTREGA", fb)
    dr.text((30, 190), f"N.ALB: {v.numero}", fill="black", font=f)
    dr.text((30, 220), f"FECHA: {fecha_txt(v.fecha, 'ticket')}", fill="black", font=f)
    dr.text((30, 250), "CLIENTE: " + CLIENTE[0][:24].upper(), fill="black", font=f)
    dr.text((30, 285), "-" * 40, fill="black", font=f)
    y = 320
    for ln in v.lineas:
        dr.text((30, y), ln.descripcion.upper()[:38], fill="black", font=f)
        dr.text((60, y + 30), f"{cant(ln.cantidad):>6} {ln.unidad}", fill="black", font=f)
        y += 70
    dr.text((30, y), "-" * 40, fill="black", font=f)
    unidades = sum(ln.cantidad for ln in v.lineas)
    dr.text((30, y + 35), f"TOTAL BULTOS/UDS: {cant(unidades)}", fill="black", font=fb)
    dr.text((30, y + 100), "RECIBI CONFORME:", fill="black", font=f)
    dr.line((30, y + 190, 400, y + 190), fill="black", width=2)
    centro(H - 50, "Documento ficticio. Datos simulados.", fuente("mono", 15))
    return img


PLANTILLAS = {"clasica": dibujar_clasica, "moderna": dibujar_moderna, "ticket": dibujar_ticket}


# ---------------------------------------------------------------------------
# Degradaciones tipo foto
# ---------------------------------------------------------------------------


def _sobre_mesa(img: Image.Image, rng: random.Random, margen: float = 0.08) -> Image.Image:
    w, h = img.size
    mw, mh = int(w * margen), int(h * margen)
    tono = rng.choice([(118, 92, 70), (150, 150, 145), (95, 80, 70), (170, 160, 140)])
    fondo = Image.new("RGB", (w + 2 * mw, h + 2 * mh), tono)
    fondo.paste(img, (mw, mh))
    return fondo


def _coef_perspectiva(origen, destino):
    m = []
    for (x, y), (u, v) in zip(destino, origen, strict=True):
        m.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        m.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    a = np.array(m, dtype=float)
    b = np.array(origen, dtype=float).reshape(8)
    return np.linalg.solve(a, b).tolist()


def degradar(img: Image.Image, variante: str, rng: random.Random) -> Image.Image:
    if variante == "limpia":
        return img
    if variante == "sello":
        capa = Image.new("RGBA", (520, 170), (0, 0, 0, 0))
        d = ImageDraw.Draw(capa)
        d.rounded_rectangle((5, 5, 515, 165), radius=18, outline=(200, 30, 30, 170), width=8)
        d.text((40, 35), "RECIBIDO", fill=(200, 30, 30, 170), font=fuente("sans_b", 80))
        capa = capa.rotate(rng.uniform(-18, -8), expand=True)
        w, h = img.size
        img = img.convert("RGBA")
        img.alpha_composite(capa, (int(w * 0.35), int(h * 0.3)))
        return img.convert("RGB")
    img = _sobre_mesa(img, rng)
    w, h = img.size
    if variante == "rotada":
        ang = rng.uniform(3, 7) * rng.choice([-1, 1])
        return img.rotate(ang, resample=Image.BICUBIC, expand=True, fillcolor=(110, 90, 72))
    if variante == "perspectiva":
        dx, dy = w * 0.05, h * 0.02
        destino = [(0, 0), (w, 0), (w, h), (0, h)]
        origen = [(dx * rng.uniform(0.5, 1.2), dy), (w - dx * 0.3, 0), (w, h),
                  (dx * 0.4, h - dy * rng.uniform(0.3, 1))]
        coef = _coef_perspectiva(origen, destino)
        return img.transform((w, h), Image.PERSPECTIVE, coef, Image.BICUBIC,
                             fillcolor=(110, 90, 72))
    if variante == "sombra":
        x = np.linspace(0, 1, w)[None, :]
        y = np.linspace(0, 1, h)[:, None]
        mascara = 0.55 + 0.45 * np.clip(x * 0.7 + y * 0.6, 0, 1)
        arr = np.asarray(img, dtype=float) * mascara[..., None]
        return Image.fromarray(arr.clip(0, 255).astype("uint8"))
    if variante == "baja_resolucion":
        pequeña = img.resize((int(w * 0.42), int(h * 0.42)), Image.BILINEAR)
        return pequeña.filter(ImageFilter.GaussianBlur(0.6))
    if variante == "ruido_jpeg":
        arr = np.asarray(img, dtype=float)
        ruido = np.random.default_rng(rng.randint(0, 10**6)).normal(0, 14, arr.shape)
        return Image.fromarray((arr + ruido).clip(0, 255).astype("uint8"))
    raise ValueError(f"Variante desconocida: {variante}")


def calidad_jpeg(variante: str) -> int:
    return {"ruido_jpeg": 30, "baja_resolucion": 60}.get(variante, 88)


# ---------------------------------------------------------------------------
# Programa
# ---------------------------------------------------------------------------


def generar(solo_verdad: bool = False) -> dict[str, Verdad]:
    verdades = construir_verdades()
    DIR_VERDAD.mkdir(parents=True, exist_ok=True)
    DIR_IMG.mkdir(parents=True, exist_ok=True)
    provs = {p.nombre: p for p in maestros.proveedores().values()}
    cat_por_desc = {a.nombre_en_documento: a for a in maestros.catalogo()}
    rng = random.Random(SEMILLA + 1)
    for v in verdades.values():
        (DIR_VERDAD / f"{v.id}.json").write_text(
            json.dumps(v.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if solo_verdad:
            continue
        img = PLANTILLAS[v.plantilla](v, provs[v.proveedor_nombre], cat_por_desc)
        img = degradar(img, v.variante, rng)
        img.save(DIR_DOCS / v.imagen, "JPEG", quality=calidad_jpeg(v.variante), optimize=True)
    return verdades


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--solo-verdad", action="store_true", help="no regenera las imágenes")
    args = ap.parse_args()
    verdades = generar(args.solo_verdad)
    n_f = sum(v.tipo == "F" for v in verdades.values())
    print(f"{len(verdades)} documentos ({n_f} facturas, {len(verdades) - n_f} albaranes) en {DIR_DOCS}")


if __name__ == "__main__":
    main()
