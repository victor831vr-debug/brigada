"""Albaranes de entrega en impreso rellenado a mano y documentos «albarán-factura», todos ficticios.

    python -m comanda.sinteticos.albaranes [--solo-verdad]

El impreso trae la lista de artículos ya impresa y solo se escribe la cantidad entregada: sin precios ni total.
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta

from PIL import Image, ImageDraw

from comanda.modelos import LineaLeida, Verdad
from comanda.sinteticos import facturas as base
from comanda.sinteticos import maestros
from comanda.sinteticos.facturas import fecha_txt, fuente, num

SEMILLA = 20261224
DIR_DOCS = maestros.DIR_SINTETICOS / "documentos_albaranes"
EMISOR, CIF = "Manantial Sierra Clara S.A.", "A00000606"
ARTICULOS = {
    "Sierra Clara": ["0,33 L.", "0,5 L. SPORT", "0,5 L.", "1,5 L.", "5 L.", "8 L.", "GAS 0,5 L."],
    "Fuente Demo": ["0,5 L. PREMIUM", "0,5 L.", "1,5 L.", "5 L.", "8 L.", "RET. 10 L", "RET. 18,9 L"],
}
N_A_MANO, N_ALB_FACT = 6, 3
TINTA = (95, 90, 100)


def construir() -> list[Verdad]:
    rng = random.Random(SEMILLA)
    filas = [f"{marca} {art}" for marca, arts in ARTICULOS.items() for art in arts]
    out = []
    for n in range(1, N_A_MANO + 1):
        elegidas = sorted(rng.sample(range(len(filas)), 1 if n <= 4 else 3))
        lineas = [LineaLeida(descripcion=filas[i], cantidad=rng.randint(1, 9), unidad="ud") for i in elegidas]
        out.append(Verdad(
            id=f"alb{n:02d}", imagen=f"imagenes/alb{n:02d}.jpg", plantilla="impreso", variante="a_mano", tipo="A",
            proveedor_nombre=EMISOR, proveedor_cif=CIF, numero=str(410200 + n * 17),
            fecha=(date(2026, 11, 2) + timedelta(days=rng.randint(0, 40))).isoformat(), lineas=lineas))
    provs, prods = maestros.proveedores(), maestros.productos()
    for k in range(N_ALB_FACT):
        n = N_A_MANO + k + 1
        prov = provs["DAC"]
        arts = [a for a in maestros.catalogo() if a.proveedor == prov.codigo]
        fecha = date(2026, 11, 5) + timedelta(days=rng.randint(0, 35))
        lineas = [base._linea(a, prods, fecha, base._cantidad(a, rng), True) for a in rng.sample(arts, 4)]
        base_imp, iva, total, _ = base._totales(lineas)
        out.append(Verdad(
            id=f"alb{n:02d}", imagen=f"imagenes/alb{n:02d}.jpg", plantilla="alb_fact", variante="albaran_factura",
            tipo="F", proveedor_nombre=prov.nombre, proveedor_cif=prov.cif, numero=f"AF-26-{880 + k}",
            fecha=fecha.isoformat(), base_imponible=base_imp, total_iva=iva, total=total, lineas=lineas))
    return out


def dibujar_impreso(v: Verdad, rng: random.Random) -> Image.Image:
    W, H = 820, 1500
    img = Image.new("RGB", (W, H), (233, 196, 212))
    dr = ImageDraw.Draw(img)
    f, fb = fuente("sans", 24), fuente("sans_b", 24)

    def a_mano(x, y, texto, tam=38):
        capa = Image.new("RGBA", (int(dr.textlength(texto, font=fuente("sans", tam))) + 30, tam + 30), (0, 0, 0, 0))
        ImageDraw.Draw(capa).text((12, 10), texto, fill=(*TINTA, 225), font=fuente("sans", tam))
        inclinada = capa.transform(capa.size, Image.AFFINE, (1, 0.25, -8, 0, 1, 0), Image.BICUBIC)
        inclinada = inclinada.rotate(rng.uniform(-6, 6), expand=True, resample=Image.BICUBIC)
        img.paste(inclinada, (int(x), int(y)), inclinada)

    dr.text((40, 40), EMISOR.upper(), fill="black", font=fuente("sans_b", 30))
    dr.text((40, 85), f"C.I.F. {CIF}", fill="black", font=f)
    dr.text((470, 130), "CRÉDITO N.º", fill="black", font=fb)
    dr.text((650, 126), v.numero, fill=(180, 30, 30), font=fuente("mono_b", 30))
    d = date.fromisoformat(v.fecha)
    dr.text((470, 190), "Fecha: ____________", fill="black", font=f)
    a_mano(550, 168, d.strftime("%d / %m / %y"), 30)
    dr.text((40, 250), "Cliente: _______________________", fill="black", font=f)
    a_mano(150, 225, "Restaurante Demo", 34)

    cantidades = {ln.descripcion: ln.cantidad for ln in v.lineas}
    y = 330
    columnas = (40, 200, 430, 540, 660, 780)
    for x, t in zip(columnas, ("MARCA", "ARTÍCULO", "UDES.", "PRECIO", "IMPORTE"), strict=False):
        dr.text((x + 8, y), t, fill="black", font=fb)
    y += 40
    for marca, arts in ARTICULOS.items():
        dr.text((48, y + 20), marca.split()[0], fill="black", font=f)
        dr.text((48, y + 50), marca.split()[1], fill="black", font=f)
        for art in arts:
            dr.rectangle((columnas[1], y, columnas[-1], y + 56), outline="black", width=1)
            dr.text((columnas[1] + 8, y + 14), art, fill="black", font=f)
            cantidad = cantidades.get(f"{marca} {art}")
            if cantidad:
                a_mano(rng.uniform(450, 490), y - 4, num(cantidad, 0))
            y += 56
        dr.line((40, y, columnas[-1], y), fill="black", width=3)
    for x in columnas:
        dr.line((x, 330, x, y), fill="black", width=2)
    dr.text((520, y + 20), "TOTAL €", fill="black", font=fb)
    dr.text((40, H - 50), "Documento ficticio. Datos simulados.", fill="black", font=fuente("sans", 17))
    return img


def dibujar_alb_fact(v: Verdad) -> Image.Image:
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    f, fb = fuente("sans", 22), fuente("sans_b", 22)

    def der(x, y, t, fnt=f):
        dr.text((x - dr.textlength(t, font=fnt), y), t, fill="black", font=fnt)

    dr.text((60, 50), v.proveedor_nombre, fill="black", font=fuente("sans_b", 30))
    dr.text((60, 95), f"CIF {v.proveedor_cif}", fill="black", font=f)
    dr.text((760, 50), "Documento: ALB - FACT", fill="black", font=fb)
    dr.text((760, 90), f"Número {v.numero}", fill="black", font=f)
    dr.text((760, 120), f"Fecha {fecha_txt(v.fecha, 'clasica')}", fill="black", font=f)
    y = 230
    dr.text((60, y), "Descripción", fill="black", font=fb)
    for x, t in ((680, "Cant."), (840, "Precio"), (940, "Dto."), (1030, "IVA"), (1170, "Importe")):
        der(x, y, t, fb)
    y += 45
    for ln in v.lineas:
        dr.text((60, y), ln.descripcion, fill="black", font=f)
        der(680, y, f"{base.cant(ln.cantidad)} {ln.unidad}")
        der(840, y, num(ln.precio_unitario))
        der(940, y, f"{num(ln.descuento_pct, 0)}%" if ln.descuento_pct else "")
        der(1030, y, f"{num(ln.iva_pct, 0)}%")
        der(1170, y, num(ln.importe))
        y += 36
    for i, t in enumerate((f"Base imponible   {num(v.base_imponible)} €", f"Total IVA   {num(v.total_iva)} €",
                           f"TOTAL   {num(v.total)} €")):
        der(1170, y + 30 + i * 36, t, fb)
    base._pie(dr, W, H)
    return img


def generar(solo_verdad: bool = False) -> list[Verdad]:
    (DIR_DOCS / "verdad").mkdir(parents=True, exist_ok=True)
    (DIR_DOCS / "imagenes").mkdir(parents=True, exist_ok=True)
    verdades = construir()
    for i, v in enumerate(verdades):
        (DIR_DOCS / "verdad" / f"{v.id}.json").write_text(
            json.dumps(v.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if solo_verdad:
            continue
        rng = random.Random(SEMILLA + 1 + i)
        img = dibujar_impreso(v, rng) if v.plantilla == "impreso" else dibujar_alb_fact(v)
        img = base._sobre_mesa(img, rng, 0.07)
        img = img.rotate(rng.uniform(-2.5, 2.5), resample=Image.BICUBIC, expand=True, fillcolor=(104, 84, 68))
        img.thumbnail((2000, 2000))
        img.save(DIR_DOCS / v.imagen, "JPEG", quality=75)
    return verdades


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--solo-verdad", action="store_true", help="no regenera las imágenes")
    args = ap.parse_args()
    print(f"{len(generar(args.solo_verdad))} documentos en {DIR_DOCS}")


if __name__ == "__main__":
    main()
