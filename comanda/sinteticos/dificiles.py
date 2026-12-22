"""Segundo conjunto de documentos ficticios, pensado para que la lectura falle más.

Uso:
    python -m comanda.sinteticos.dificiles              # regenera imágenes y verdad
    python -m comanda.sinteticos.dificiles --solo-verdad

40 documentos, 5 por cada dificultad. Todo es SIMULADO, igual que en `facturas.py`,
que se deja como está para poder comparar con las mediciones anteriores.

Regla para cada imagen: una persona que la mire con calma tiene que poder leer todos
los datos de la verdad. Si no se puede leer, no se mide al lector, se mide la suerte.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from comanda.modelos import LineaLeida, Verdad
from comanda.sinteticos import facturas as base
from comanda.sinteticos import maestros
from comanda.sinteticos.facturas import cant, fecha_txt, fuente, num

SEMILLA = 20261222
DIR_DOCS = maestros.DIR_SINTETICOS / "documentos_dificiles"
LADO_MAX = 2000  # el mismo límite al que la app reduce las fotos antes de leerlas

# Lista propuesta de dificultades. El orden fija los ids (dif01..dif40).
DIFICULTADES = {
    "torcida": "Foto muy girada y en ángulo, con otro papel asomando",
    "arrugada": "Papel arrugado y con dobleces",
    "varias_paginas": "Dos o tres páginas; los totales solo en la última",
    "mala_luz": "Poca luz, sombra del móvil y reflejo",
    "movida": "Foto movida o algo desenfocada",
    "anotada": "Marcas de bolígrafo, firma y sello encima de las cifras",
    "termico": "Tique de papel térmico descolorido",
    "enganosa": "Columnas y cifras que confunden: lote, bultos, saldo anterior, envases devueltos",
}
POR_DIFICULTAD = 5
# Líneas de cada documento de varias páginas.
LINEAS_LARGAS = [34, 42, 51, 60, 74]
LINEAS_POR_PAGINA = 30


@dataclass
class Documento:
    verdad: Verdad
    plantilla: str
    lotes: list[tuple[str, str, str]]  # (lote, caducidad, bultos) de cada línea
    saldo_anterior: float = 0.0
    numero_pedido: str = ""


def _numero(codigo: str, tipo: str, n: int) -> str:
    if tipo == "A":
        return f"{codigo}-A{26000 + n * 7}"
    return f"{codigo}/26/{4100 + n * 13}"


def _lineas(codigo: str, cuantas: int, fecha: date, valorado: bool, rng: random.Random,
            albaranes: list[str]) -> list[LineaLeida]:
    arts = [a for a in maestros.catalogo() if a.proveedor == codigo]
    prods = maestros.productos()
    out: list[LineaLeida] = []
    if albaranes:  # factura mensual: los mismos artículos se repiten en varios albaranes
        por_albaran = math.ceil(cuantas / len(albaranes))
        for numero in albaranes:
            n = min(por_albaran, len(arts), cuantas - len(out))
            out += [base._linea(a, prods, fecha, base._cantidad(a, rng), valorado, numero)
                    for a in rng.sample(arts, n)]
        return out
    elegidos = rng.sample(arts, min(cuantas, len(arts)))
    return [base._linea(a, prods, fecha, base._cantidad(a, rng), valorado) for a in elegidos]


def construir() -> list[Documento]:
    rng = random.Random(SEMILLA)
    provs = maestros.proveedores()
    docs: list[Documento] = []
    n = 0
    for dificultad in DIFICULTADES:
        for k in range(POR_DIFICULTAD):
            n += 1
            tipo, valorado = ("A" if k in (1, 3) else "F"), True
            codigo = ["DAC", "HVC", "LMA", "TCN", "DAC"][k]
            cuantas = rng.randint(4, 9)
            plantilla = rng.choice(["clasica", "moderna"])
            albaranes: list[str] = []
            if dificultad == "termico":
                codigo, tipo, plantilla = "OTF", "A", "ticket"
                valorado = False
                cuantas = 4
            elif dificultad == "varias_paginas":
                tipo, plantilla = "F", "densa"
                codigo = ["DAC", "HVC", "DAC", "HVC", "DAC"][k]
                cuantas = LINEAS_LARGAS[k]
                albaranes = [f"{codigo}-A{27000 + n * 10 + i}" for i in range(math.ceil(cuantas / 10))]
            elif dificultad == "enganosa":
                plantilla = "densa"
            if codigo == "HVC" and plantilla == "moderna":  # la plantilla moderna no tiene color para HVC
                plantilla = "clasica"
            fecha = date(2026, 11, 2) + timedelta(days=rng.randint(0, 45))
            prov = provs[codigo]
            lineas = _lineas(codigo, cuantas, fecha, valorado, rng, albaranes)
            if dificultad == "enganosa" and k in (0, 2, 4):  # envases devueltos: línea en negativo
                unidades = float(rng.randint(2, 5))
                lineas.append(LineaLeida(descripcion="CAJA PLASTICO DEVUELTA", cantidad=-unidades, unidad="ud",
                                         precio_unitario=3.0, iva_pct=21.0, importe=base._r2(-unidades * 3.0)))
            if valorado:
                base_imp, iva, total, _ = base._totales(lineas)
            else:
                base_imp = iva = total = None
            if tipo == "A":
                iva = total = None
                if plantilla == "clasica":  # esta plantilla no imprime la suma en los albaranes
                    base_imp = None
            verdad = Verdad(
                id=f"dif{n:02d}",
                imagen=f"imagenes/dif{n:02d}.jpg",
                plantilla=plantilla,
                variante=dificultad,
                tipo=tipo,
                proveedor_nombre=prov.nombre,
                proveedor_cif=prov.cif,
                numero=_numero(codigo, tipo, n),
                fecha=fecha.isoformat(),
                fecha_vencimiento=(fecha + timedelta(days=prov.dias_pago)).isoformat() if tipo == "F" else None,
                base_imponible=base_imp,
                total_iva=iva,
                total=total,
                albaranes_referenciados=albaranes,
                lineas=lineas,
            )
            if plantilla == "densa":
                paginas = math.ceil(len(lineas) / LINEAS_POR_PAGINA)
                verdad.paginas = [f"imagenes/dif{n:02d}_p{i}.jpg" for i in range(2, paginas + 1)]
            lotes = [(f"L{rng.randint(10000, 99999)}",
                      (fecha + timedelta(days=rng.randint(10, 200))).strftime("%d/%m/%y"),
                      str(rng.randint(1, 4))) for _ in lineas]
            docs.append(Documento(verdad, plantilla, lotes,
                                  saldo_anterior=base._r2(rng.uniform(80, 900)),
                                  numero_pedido=f"PED-{rng.randint(1000, 9999)}"))
    return docs


# ---------------------------------------------------------------------------
# Plantilla densa: letra pequeña, muchas columnas y varias páginas
# ---------------------------------------------------------------------------


def dibujar_densa(d: Documento, prov: maestros.Proveedor, cat_por_desc: dict) -> list[Image.Image]:
    v = d.verdad
    W, H = 1240, 1754
    f, fb, fs, fsb = fuente("sans", 19), fuente("sans_b", 19), fuente("sans", 16), fuente("sans_b", 16)
    trozos = [v.lineas[i:i + LINEAS_POR_PAGINA] for i in range(0, len(v.lineas), LINEAS_POR_PAGINA)]
    paginas, indice, albaran_actual = [], 0, None
    for n_pag, trozo in enumerate(trozos, start=1):
        img = Image.new("RGB", (W, H), "white")
        dr = ImageDraw.Draw(img)

        def der(x, y, t, fnt=fs, dr=dr):
            dr.text((x - dr.textlength(t, font=fnt), y), t, fill="black", font=fnt)

        dr.text((50, 40), prov.nombre, fill="black", font=fuente("sans_b", 30))
        dr.text((50, 82), f"CIF {prov.cif} · {base.DIRECCIONES[prov.codigo]}", fill="black", font=fs)
        dr.text((50, 110), f"Cliente: {base.CLIENTE[0]} · CIF {base.CLIENTE[1]}", fill="black", font=fs)
        dr.text((820, 40), "FACTURA" if v.tipo == "F" else "ALBARÁN", fill="black", font=fuente("sans_b", 30))
        etiqueta = "Factura nº" if v.tipo == "F" else "Albarán nº"
        cabecera = [f"{etiqueta} {v.numero}", f"Fecha {fecha_txt(v.fecha, 'clasica')}",
                    f"Su pedido {d.numero_pedido}",
                    f"Fecha pedido {(date.fromisoformat(v.fecha) - timedelta(days=3)).strftime('%d/%m/%Y')}"]
        if v.fecha_vencimiento:
            cabecera.append(f"Vencimiento {fecha_txt(v.fecha_vencimiento, 'clasica')}")
        for i, texto in enumerate(cabecera):
            dr.text((820, 82 + i * 24), texto, fill="black", font=f)
        dr.text((50, 138), f"Página {n_pag} de {len(trozos)}", fill="black", font=fsb)

        y = 220
        dr.rectangle((40, y - 6, 1200, y + 26), fill=(228, 228, 228))
        for x, t in ((50, "Código"), (135, "Descripción"), (488, "Lote"), (562, "Caduca")):
            dr.text((x, y), t, fill="black", font=fsb)
        for x, t in ((704, "Bultos"), (790, "Cantidad"), (940, "Precio"), (1005, "Dto"), (1065, "IVA"),
                     (1190, "Importe")):
            der(x, y, t, fsb)
        dr.text((805, y), "Ud.", fill="black", font=fsb)
        y += 38
        for ln in trozo:
            if ln.albaran_numero and ln.albaran_numero != albaran_actual:
                albaran_actual = ln.albaran_numero
                dr.text((135, y), f"Albarán {albaran_actual}", fill="black", font=fsb)
                y += 28
            art = cat_por_desc.get(ln.descripcion)
            lote, caduca, bultos = d.lotes[indice]
            indice += 1
            dr.text((50, y), art.codigo_proveedor if art else "ENV", fill="black", font=fs)
            dr.text((135, y), ln.descripcion, fill="black", font=fs)
            dr.text((488, y), lote, fill="black", font=fs)
            dr.text((562, y), caduca, fill="black", font=fs)
            der(696, y, bultos)
            der(790, y, cant(ln.cantidad))
            dr.text((805, y), ln.unidad or "", fill="black", font=fs)
            if ln.precio_unitario is not None:
                der(940, y, num(ln.precio_unitario))
                der(1005, y, num(ln.descuento_pct, 0) if ln.descuento_pct else "")
                der(1065, y, num(ln.iva_pct, 0))
                der(1190, y, num(ln.importe))
            y += 29
            dr.line((40, y - 4, 1200, y - 4), fill=(215, 215, 215), width=1)

        if n_pag < len(trozos):
            dr.text((900, y + 16), "Suma y sigue…", fill="black", font=fb)
        elif v.tipo == "A":
            der(1190, y + 20, f"Total albarán (sin IVA)   {num(v.base_imponible)} €", fuente("sans_b", 24))
        else:
            _, _, _, por_tipo = base._totales(v.lineas)
            y += 20
            for tipo_iva, b in por_tipo.items():
                der(1190, y, f"Base {num(tipo_iva, 0)}%: {num(b)}    Cuota: {num(b * tipo_iva / 100)}", f)
                y += 26
            y += 8
            for texto in (f"Base imponible   {num(v.base_imponible)} €", f"Total IVA   {num(v.total_iva)} €",
                          f"TOTAL FACTURA   {num(v.total)} €"):
                der(1190, y, texto, fuente("sans_b", 22))
                y += 32
            # Cifras de otra cosa, para ver si el lector las confunde con las de la factura.
            y += 16
            der(1190, y, f"Saldo anterior pendiente   {num(d.saldo_anterior)} €", f)
            der(1190, y + 26, f"Total a pagar con saldo anterior   {num(v.total + d.saldo_anterior)} €", f)
        base._pie(dr, W, H)
        paginas.append(img)
    return paginas


# ---------------------------------------------------------------------------
# Dificultades de foto
# ---------------------------------------------------------------------------

MESA = (104, 84, 68)


def _ajustar(img: Image.Image, lado: int = LADO_MAX) -> Image.Image:
    img = img.copy()
    img.thumbnail((lado, lado), Image.LANCZOS)
    return img


def _torcida(img: Image.Image, rng: random.Random) -> Image.Image:
    w, h = img.size
    fondo = Image.new("RGB", (int(w * 1.16), int(h * 1.1)), MESA)
    # Esquina de otro papel, con renglones que no son de este documento.
    otro = Image.new("RGB", (int(w * 0.5), int(h * 0.5)), (236, 232, 222))
    dr = ImageDraw.Draw(otro)
    for i in range(14):
        dr.text((30, 30 + i * 40), f"PEDIDO {4400 + i}   {num(rng.uniform(5, 90))}", fill=(40, 40, 40),
                font=fuente("mono", 22))
    fondo.paste(otro.rotate(rng.uniform(-30, 30), expand=True, fillcolor=MESA), (fondo.width - int(w * 0.3), 0))
    fondo.paste(img, (int(w * 0.08), int(h * 0.05)))
    w, h = fondo.size
    destino = [(0, 0), (w, 0), (w, h), (0, h)]
    origen = [(-w * rng.uniform(0.05, 0.09), 0), (w * rng.uniform(1.0, 1.02), -h * 0.02), (w, h), (0, h * 1.01)]
    fondo = fondo.transform((w, h), Image.PERSPECTIVE, base._coef_perspectiva(origen, destino), Image.BICUBIC,
                            fillcolor=MESA)
    angulo = rng.uniform(11, 22) * rng.choice([-1, 1])
    return fondo.rotate(angulo, resample=Image.BICUBIC, expand=True, fillcolor=MESA)


def _ruido_suave(w: int, h: int, celda: int, gen: np.random.Generator) -> np.ndarray:
    """Relieve aleatorio entre -1 y 1, con bultos del tamaño de `celda` píxeles."""
    chico = gen.uniform(0, 255, (h // celda + 2, w // celda + 2)).astype(np.uint8)
    grande = Image.fromarray(chico).resize((w, h), Image.BICUBIC)
    return np.asarray(grande, dtype=np.float32) / 127.5 - 1


def _arrugada(img: Image.Image, rng: random.Random) -> Image.Image:
    img = base._sobre_mesa(img, rng, 0.06)
    w, h = img.size
    gen = np.random.default_rng(rng.randint(0, 10**6))
    origen = np.asarray(img)
    yy, xx = np.mgrid[0:h, 0:w]
    dx = _ruido_suave(w, h, 150, gen) * 9 + _ruido_suave(w, h, 55, gen) * 2
    dy = _ruido_suave(w, h, 150, gen) * 9 + _ruido_suave(w, h, 55, gen) * 2
    xs = np.clip(np.rint(xx + dx), 0, w - 1).astype(np.intp)
    ys = np.clip(np.rint(yy + dy), 0, h - 1).astype(np.intp)
    deformada = origen[ys, xs]
    # La luz rasante sobre el relieve: cada arruga tiene un lado claro y otro oscuro.
    relieve = _ruido_suave(w, h, 170, gen) + 0.4 * _ruido_suave(w, h, 70, gen)
    gy, gx = np.gradient(relieve)
    sombra = gx + gy
    sombra = np.clip(1 + 0.2 * sombra / (np.abs(sombra).max() or 1) * 1.6, 0.68, 1.12)
    for _ in range(3):  # dobleces rectos
        ang = rng.uniform(0, math.pi)
        cx, cy = rng.uniform(0.25, 0.75) * w, rng.uniform(0.25, 0.75) * h
        dist = (xx - cx) * math.sin(ang) - (yy - cy) * math.cos(ang)
        sombra = sombra * (1 - 0.24 * np.exp(-((dist / 7.0) ** 2)) + 0.1 * np.exp(-(((dist - 14) / 9.0) ** 2)))
    out = np.clip(deformada * sombra[..., None].astype(np.float32), 0, 255)
    return Image.fromarray(out.astype(np.uint8))


def _mala_luz(img: Image.Image, rng: random.Random) -> Image.Image:
    img = base._sobre_mesa(img, rng)
    w, h = img.size
    mascara = Image.linear_gradient("L").rotate(rng.choice([35, 145, 215, 325]), resample=Image.BILINEAR)
    mascara = mascara.resize((w, h)).point(lambda p: int(75 + p * 0.45))
    movil = Image.new("L", (w // 4, h // 4), 255)
    dr = ImageDraw.Draw(movil)
    x = rng.uniform(0.15, 0.55) * movil.width
    dr.rounded_rectangle((x, movil.height * 0.45, x + movil.width * 0.4, movil.height * 1.2), radius=30, fill=165)
    movil = movil.filter(ImageFilter.GaussianBlur(8)).resize((w, h))
    mascara = ImageChops.multiply(mascara, movil)
    calida = Image.merge("RGB", (mascara, mascara.point(lambda p: int(p * 0.92)),
                                 mascara.point(lambda p: int(p * 0.76))))
    img = ImageChops.multiply(img, calida)
    brillo = Image.new("L", (w // 4, h // 4), 0)
    cx, cy = rng.uniform(0.55, 0.8) * brillo.width, rng.uniform(0.12, 0.35) * brillo.height
    ImageDraw.Draw(brillo).ellipse((cx - 45, cy - 30, cx + 45, cy + 30), fill=120)
    brillo = brillo.filter(ImageFilter.GaussianBlur(16)).resize((w, h))
    img = ImageChops.screen(img, Image.merge("RGB", (brillo, brillo, brillo)))
    gen = np.random.default_rng(rng.randint(0, 10**6))
    ruido = gen.normal(0, 6, (h, w, 1)).astype(np.float32)
    return Image.fromarray(np.clip(np.asarray(img) + ruido, 0, 255).astype(np.uint8))


def _movida(img: Image.Image, rng: random.Random) -> Image.Image:
    img = _ajustar(base._sobre_mesa(img, rng), 1650)
    ang = rng.uniform(0, math.pi)
    largo = rng.uniform(6.0, 8.0)
    acumulada = None
    for i in range(1, 8):  # media de copias desplazadas: trepidación en una dirección
        t = (i - 4) / 7 * largo
        copia = ImageChops.offset(img, round(t * math.cos(ang)), round(t * math.sin(ang)))
        acumulada = copia if acumulada is None else Image.blend(acumulada, copia, 1 / i)
    return acumulada.filter(ImageFilter.GaussianBlur(1.0))


def _garabato(dr: ImageDraw.ImageDraw, x: float, y: float, ancho: float, rng: random.Random, color) -> None:
    puntos = [(x + ancho * i / 40, y + math.sin(i * rng.uniform(0.5, 1.4)) * rng.uniform(8, 30))
              for i in range(41)]
    dr.line(puntos, fill=color, width=4, joint="curve")


def _anotada(img: Image.Image, rng: random.Random) -> Image.Image:
    w, h = img.size
    capa = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(capa)
    azul = (25, 50, 160, 190)
    for i in range(9):  # marcas de repaso junto a las líneas
        y = h * 0.25 + i * h * 0.028
        x = w * rng.choice([0.03, 0.9, 0.62])
        dr.line([(x, y), (x + 14, y + 18), (x + 46, y - 22)], fill=azul, width=4)
    for _ in range(3):  # círculos alrededor de cifras
        x, y = w * rng.uniform(0.55, 0.82), h * rng.uniform(0.26, 0.55)
        dr.ellipse((x, y, x + w * 0.11, y + h * 0.028), outline=azul, width=3)
    _garabato(dr, w * 0.12, h * 0.6, w * 0.3, rng, azul)
    dr.text((w * 0.12, h * 0.63), "recibido ok  M.R.", fill=azul, font=fuente("sans", 30))
    sello = Image.new("RGBA", (520, 170), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sello)
    ds.rounded_rectangle((5, 5, 515, 165), radius=18, outline=(190, 30, 40, 150), width=9)
    ds.text((45, 40), "PAGADO", fill=(190, 30, 40, 150), font=fuente("sans_b", 84))
    sello = sello.rotate(rng.uniform(8, 20), expand=True, resample=Image.BICUBIC)
    capa.alpha_composite(sello, (int(w * rng.uniform(0.45, 0.55)), int(h * rng.uniform(0.36, 0.5))))
    junto = Image.alpha_composite(img.convert("RGBA"), capa).convert("RGB")
    junto = base._sobre_mesa(junto, rng)
    return junto.rotate(rng.uniform(-4, 4), resample=Image.BICUBIC, expand=True, fillcolor=MESA)


def _termico(img: Image.Image, rng: random.Random) -> Image.Image:
    w, h = img.size
    gen = np.random.default_rng(rng.randint(0, 10**6))
    gris = np.asarray(img.convert("L"), dtype=np.float32)
    papel = 228.0
    # Cuánto queda de la tinta: poco, y menos en algunas franjas verticales.
    franjas = 0.33 + 0.09 * _ruido_suave(w, 1, 60, gen)[0]
    for _ in range(2):
        x = rng.randint(w // 5, 4 * w // 5)
        franjas[x - 12:x + 12] *= 0.72
    tinta = (papel - np.minimum(gris, papel)) * franjas[None, :]
    out = papel - tinta + gen.normal(0, 4, gris.shape).astype(np.float32)
    gris_img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    tique = Image.merge("RGB", (gris_img, gris_img, gris_img.point(lambda p: int(p * 0.94))))
    tique = base._sobre_mesa(tique, rng, 0.18)
    return tique.rotate(rng.uniform(-6, 6), resample=Image.BICUBIC, expand=True, fillcolor=MESA)


def _leve(img: Image.Image, rng: random.Random) -> Image.Image:
    img = base._sobre_mesa(img, rng, 0.05)
    return img.rotate(rng.uniform(-2.5, 2.5), resample=Image.BICUBIC, expand=True, fillcolor=MESA)


DEGRADACIONES = {
    "torcida": _torcida,
    "arrugada": _arrugada,
    "varias_paginas": _leve,
    "mala_luz": _mala_luz,
    "movida": _movida,
    "anotada": _anotada,
    "termico": _termico,
    "enganosa": _leve,
}


# ---------------------------------------------------------------------------
# Programa
# ---------------------------------------------------------------------------


def imagenes_de(d: Documento, rng: random.Random) -> list[Image.Image]:
    v = d.verdad
    prov = next(p for p in maestros.proveedores().values() if p.nombre == v.proveedor_nombre)
    catalogo = {a.nombre_en_documento: a for a in maestros.catalogo()}
    if d.plantilla == "densa":
        paginas = dibujar_densa(d, prov, catalogo)
    else:
        paginas = [base.PLANTILLAS[d.plantilla](v, prov, catalogo)]
    return [_ajustar(DEGRADACIONES[v.variante](p, rng)) for p in paginas]


def generar(solo_verdad: bool = False) -> list[Verdad]:
    docs = construir()
    (DIR_DOCS / "verdad").mkdir(parents=True, exist_ok=True)
    (DIR_DOCS / "imagenes").mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(docs):
        v = d.verdad
        (DIR_DOCS / "verdad" / f"{v.id}.json").write_text(
            json.dumps(v.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if solo_verdad:
            continue
        # Una semilla por documento: cambiar un documento no cambia las fotos de los demás.
        imagenes = imagenes_de(d, random.Random(SEMILLA + 100 + i))
        for ruta, img in zip([v.imagen, *v.paginas], imagenes, strict=True):
            img.save(DIR_DOCS / ruta, "JPEG", quality=72)
    return [d.verdad for d in docs]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--solo-verdad", action="store_true", help="no regenera las imágenes")
    args = ap.parse_args()
    verdades = generar(args.solo_verdad)
    fotos = sum(1 + len(v.paginas) for v in verdades)
    print(f"{len(verdades)} documentos ({fotos} fotos) en {DIR_DOCS}")


if __name__ == "__main__":
    main()
