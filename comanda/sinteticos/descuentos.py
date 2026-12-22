"""Documentos ficticios con el descuento en euros, en filas aparte bajo cada producto.

    python -m comanda.sinteticos.descuentos [--solo-verdad]

Cada producto ocupa cuatro filas: el bruto por cajas, el descuento en euros, un recargo de envase y el neto
por unidades sueltas. La verdad es el neto. Todo es SIMULADO.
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

SEMILLA = 20261223
DIR_DOCS = maestros.DIR_SINTETICOS / "documentos_descuentos"
N_DOCUMENTOS = 6


def construir() -> list[tuple[Verdad, list[tuple[int, float, float, float]]]]:
    """Cada documento y, por línea, (cajas, precio por caja, descuento en euros, recargo)."""
    rng = random.Random(SEMILLA)
    provs, prods = maestros.proveedores(), maestros.productos()
    out = []
    for n in range(1, N_DOCUMENTOS + 1):
        prov = provs[["DAC", "LMA", "OTF"][n % 3]]
        arts = [a for a in maestros.catalogo() if a.proveedor == prov.codigo]
        fecha = date(2026, 11, 3) + timedelta(days=rng.randint(0, 40))
        lineas, filas = [], []
        for art in rng.sample(arts, rng.randint(3, min(6, len(arts)))):
            cajas, por_caja = rng.randint(1, 4), rng.choice([6, 12, 24])
            precio_caja = base._r2(art.precio_ficticio * por_caja)
            neto_ud = base._r2(art.precio_ficticio * rng.uniform(0.55, 0.85))
            unidades = cajas * por_caja
            neto = base._r2(unidades * neto_ud)
            recargo = base._r2(unidades * 0.01)
            descuento = base._r2(cajas * precio_caja + recargo - neto)
            lineas.append(LineaLeida(descripcion=art.nombre_en_documento, cantidad=unidades, unidad="ud",
                                     precio_unitario=neto_ud, importe=neto))
            filas.append((cajas, precio_caja, descuento, recargo))
        cuotas: dict[float, float] = {}
        for ln in lineas:
            iva = next(prods[a.producto].iva_pct for a in arts if a.nombre_en_documento == ln.descripcion)
            cuotas[iva] = cuotas.get(iva, 0.0) + ln.importe
        base_imp = base._r2(sum(ln.importe for ln in lineas))
        total_iva = base._r2(sum(base._r2(b * t / 100) for t, b in cuotas.items()))
        out.append((Verdad(
            id=f"des{n:02d}", imagen=f"imagenes/des{n:02d}.jpg", plantilla="filas", variante="descuento_en_euros",
            tipo="F", proveedor_nombre=prov.nombre, proveedor_cif=prov.cif, numero=f"{prov.codigo}/D/{700 + n}",
            fecha=fecha.isoformat(), fecha_vencimiento=(fecha + timedelta(days=prov.dias_pago)).isoformat(),
            base_imponible=base_imp, total_iva=total_iva, total=base._r2(base_imp + total_iva), lineas=lineas,
        ), filas))
    return out


def dibujar(v: Verdad, filas: list[tuple[int, float, float, float]]) -> Image.Image:
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    f, fb, fs = fuente("sans", 22), fuente("sans_b", 22), fuente("sans", 19)

    def der(x, y, t, fnt=fs):
        dr.text((x - dr.textlength(t, font=fnt), y), t, fill="black", font=fnt)

    dr.text((60, 50), v.proveedor_nombre, fill="black", font=fuente("sans_b", 32))
    dr.text((60, 95), f"CIF {v.proveedor_cif}", fill="black", font=f)
    dr.text((800, 50), "FACTURA", fill="black", font=fuente("sans_b", 32))
    for i, t in enumerate((f"Nº {v.numero}", f"Fecha {fecha_txt(v.fecha, 'clasica')}",
                           f"Vencimiento {fecha_txt(v.fecha_vencimiento, 'clasica')}")):
        dr.text((800, 95 + i * 28), t, fill="black", font=f)
    y = 230
    dr.text((60, y), "Artículo", fill="black", font=fb)
    for x, t in ((720, "Cajas"), (900, "Precio caja"), (1170, "Importe")):
        der(x, y, t, fb)
    y += 45
    for ln, (cajas, precio_caja, descuento, recargo) in zip(v.lineas, filas, strict=True):
        dr.text((60, y), ln.descripcion, fill="black", font=fs)
        der(720, y, str(cajas))
        der(900, y, num(precio_caja))
        der(1170, y, num(cajas * precio_caja))
        dr.text((100, y + 27), "Dto. Base", fill="black", font=fs)
        der(1170, y + 27, f"-{num(descuento)}")
        dr.text((100, y + 54), "Punto Verde", fill="black", font=fs)
        der(1170, y + 54, num(recargo))
        dr.text((100, y + 81), f"Subunidades/neto: {num(ln.cantidad, 0)} ud a {num(ln.precio_unitario)}",
                fill="black", font=fs)
        der(1170, y + 81, num(ln.importe), fb)
        y += 120
        dr.line((50, y - 8, 1190, y - 8), fill=(200, 200, 200), width=1)
    for i, t in enumerate((f"Base imponible   {num(v.base_imponible)} €", f"Total IVA   {num(v.total_iva)} €",
                           f"TOTAL   {num(v.total)} €")):
        der(1170, y + 20 + i * 36, t, fb)
    base._pie(dr, W, H)
    return img


def generar(solo_verdad: bool = False) -> list[Verdad]:
    (DIR_DOCS / "verdad").mkdir(parents=True, exist_ok=True)
    (DIR_DOCS / "imagenes").mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEMILLA + 1)
    docs = construir()
    for v, filas in docs:
        (DIR_DOCS / "verdad" / f"{v.id}.json").write_text(
            json.dumps(v.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not solo_verdad:
            img = base._sobre_mesa(dibujar(v, filas), rng, 0.05)
            img = img.rotate(rng.uniform(-2, 2), resample=Image.BICUBIC, expand=True, fillcolor=(104, 84, 68))
            img.thumbnail((2000, 2000))
            img.save(DIR_DOCS / v.imagen, "JPEG", quality=75)
    return [v for v, _ in docs]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--solo-verdad", action="store_true", help="no regenera las imágenes")
    args = ap.parse_args()
    print(f"{len(generar(args.solo_verdad))} documentos en {DIR_DOCS}")


if __name__ == "__main__":
    main()
