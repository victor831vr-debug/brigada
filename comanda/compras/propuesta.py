"""La propuesta que ve la persona: qué se pide a cada proveedor, qué no, y por qué.

Aquí no hay ningún modelo. Cada frase se escribe con las cifras del cálculo.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from math import ceil

from comanda.compras.calculo import Calculo, calcular
from comanda.compras.escenario import DIAS_SEMANA, UN_DIA, Entrega, ProductoCompra
from comanda.compras.estado import Estado

AHORRO_MINIMO_PCT = 5.0
AHORRO_MINIMO_EUR = 3.0
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")


@dataclass(frozen=True)
class Linea:
    producto: str
    calculo: Calculo
    dias_sin_confirmar: int
    dias_que_dura: int
    precio_formato: float
    formato: int
    motivo: str

    @property
    def formatos(self) -> int:
        return self.calculo.formatos

    @property
    def confirmar_aparte(self) -> bool:
        return "pasa_del_tope" in self.calculo.avisos


@dataclass(frozen=True)
class Cambio:
    """Otro proveedor conocido que saldría más barato para esta línea."""

    producto: str
    proveedor: str
    ahorro: float
    ahorro_pct: float
    entrega: date


@dataclass(frozen=True)
class Propuesta:
    proveedor: str
    entrega: Entrega
    siguiente: Entrega
    lineas: tuple[Linea, ...]
    sin_pedir: tuple[Linea, ...]
    minimo: float
    repone: tuple[int, date] | None = None      # (pedido, día) que no llegó entero, si es un pedido urgente

    @property
    def importe(self) -> float:
        return round(sum(x.calculo.importe for x in self.lineas), 2)

    @property
    def falta_para_el_minimo(self) -> float:
        return max(0.0, round(self.minimo - self.importe, 2)) if self.lineas else 0.0


def dia_corto(d: date) -> str:
    return f"{DIAS_SEMANA[d.weekday()]} {d.day}"


def dia_largo(d: date) -> str:
    return f"{DIAS_SEMANA[d.weekday()]} {d.day} de {MESES[d.month - 1]}"


def dias(n: int) -> str:
    return "1 día" if n == 1 else f"{n} días"


def cantidad(milesimas: int, unidad: str) -> str:
    """«18 kg», «2,5 l», «120 ud». Las unidades sueltas no llevan decimales."""
    x = milesimas / 1000
    texto = f"{x:.0f}" if unidad == "ud" or x >= 100 or abs(x - round(x)) < 0.05 else f"{x:.1f}"
    return f"{texto.replace('.', ',')} {unidad}"


def compra(n: int, unidad_compra: str, formato: int, unidad: str) -> str:
    """«18 kg», «5 cajas de 15 kg», «36 ud de 125 g». Si se compra en la unidad base no se repite."""
    if unidad_compra == unidad and formato == 1000:
        return f"{n} {unidad}"
    nombre = unidad_compra if n == 1 or unidad_compra in ("ud", "kg", "l") else f"{unidad_compra}s"
    if unidad_compra == "docena" and formato == 12_000:
        return f"{n} {nombre}"
    if unidad != "ud" and formato < 1000:
        return f"{n} {nombre} de {formato} {'g' if unidad == 'kg' else 'ml'}"
    return f"{n} {nombre} de {cantidad(formato, unidad)}"


def motivo(c: Calculo, unidad: str, entrega: Entrega, siguiente: Entrega, dura: int, x: ProductoCompra) -> str:
    def q(n: int) -> str:
        return cantidad(n, unidad)

    ultimo = siguiente.real - UN_DIA
    if not c.formatos and "no_cabe" not in c.avisos:
        return f"Queda para {dias(dura)}: hay {q(c.hay)} y hasta el {dia_corto(ultimo)} se gastarán {q(c.gastara)}."
    tramo = f"el {dia_corto(entrega.real)}" if ultimo == entrega.real else \
        f"del {dia_corto(entrega.real)} al {dia_corto(ultimo)}"
    frases = [f"Hay {q(c.hay)}. Se gastarán {q(c.gastara)} {tramo}, más {q(c.colchon)} de colchón."]
    if c.por_ajuste:
        frases.append(f"Con el ajuste que aceptaste, {q(abs(c.por_ajuste))} {'más' if c.por_ajuste > 0 else 'menos'}.")
    if c.caduca >= 0.1 * c.hay and c.caduca > 0:
        frases.append(f"De lo que hay, {q(c.caduca)} no llegarán a usarse a tiempo.")
    if "no_cabe" in c.avisos:
        frases.append(f"No se pide más porque solo caben {q(x.maximo)}.")
    if "no_aguanta" in c.avisos:
        frases.append(f"Solo aguanta {dias(x.vida_util)}.")
    if c.faltaran > 0 and set(c.avisos) & {"no_cabe", "no_aguanta"}:
        frases.append(f"Pueden faltar unos {q(c.faltaran)} antes del {dia_corto(siguiente.real)}.")
    if "pasa_del_tope" in c.avisos:
        frases.append(f"Es más de lo habitual (hasta {q(c.tope)}): confírmalo aparte.")
    return " ".join(frases)


def proponer(estado: Estado, proveedor: str, unidades: Mapping[str, str]) -> Propuesta | None:
    """La propuesta para la próxima entrega de un proveedor. None si no vuelve a repartir."""
    entregas = estado.proximas(proveedor)
    if len(entregas) < 2:
        return None
    entrega, siguiente = entregas[:2]
    pedir, no_pedir = [], []
    for p, x in estado.local.productos.items():
        if x.proveedor != proveedor:
            continue
        c = calcular(estado.datos(p, entrega, siguiente))
        dura = estado.dias_que_dura(p)
        if (p, entrega.real) in estado.excluidos:
            c = replace(c, formatos=0, cantidad=0, importe=0.0, avisos=())
            texto = f"Has dicho que esta vez no se pide. Queda para {dias(dura)}."
        else:
            texto = motivo(c, unidades[p], entrega, siguiente, dura, x)
        linea = Linea(p, c, estado.dias_sin_confirmar(p), dura, x.precio_formato, x.formato, texto)
        (pedir if c.formatos else no_pedir).append(linea)
    return Propuesta(proveedor, entrega, siguiente, tuple(pedir), tuple(no_pedir),
                     estado.local.proveedores[proveedor].pedido_minimo)


def cambios_de_proveedor(estado: Estado, propuesta: Propuesta,
                         ofertas: Mapping[str, Sequence[ProductoCompra]]) -> list[Cambio]:
    """Líneas que saldrían a cuenta en otro proveedor que ya se conoce.

    Tiene que ahorrar un 5 % y 3 €, llegar antes de que se acabe lo que hay y dejar el pedido actual por
    encima de su mínimo.
    """
    cambios = []
    for linea in propuesta.lineas:
        actual = estado.local.productos[linea.producto]
        for otro in ofertas.get(linea.producto, ()):
            if otro.proveedor == actual.proveedor:
                continue
            llega = next(iter(estado.proximas(otro.proveedor, 1)), None)
            if llega is None or (llega.real - estado.hoy).days - 1 > linea.dias_que_dura:
                continue
            cuesta = ceil(linea.calculo.cantidad / otro.formato) * otro.precio_formato
            ahorro = linea.calculo.importe - cuesta
            pct = 100 * ahorro / linea.calculo.importe
            resto = propuesta.importe - linea.calculo.importe
            if ahorro >= AHORRO_MINIMO_EUR and pct >= AHORRO_MINIMO_PCT and (not resto or resto >= propuesta.minimo):
                cambios.append(Cambio(linea.producto, otro.proveedor, round(ahorro, 2), round(pct, 1), llega.real))
    return cambios


def por_confirmar(estado: Estado, propuestas: Sequence[Propuesta], maximo: int = 5, sin_mirar: int = 7) -> list[str]:
    """Hasta cinco productos que conviene mirar.

    Primero los que cambiarían de pedido si la estimación fallara un 20 %; después, los que llevan más de
    siete días sin confirmar.
    """
    dudosos = []
    for prop in propuestas:
        for linea in (*prop.lineas, *prop.sin_pedir):
            if not linea.dias_sin_confirmar or (linea.producto, prop.entrega.real) in estado.excluidos:
                continue
            d = estado.datos(linea.producto, prop.entrega, prop.siguiente)
            menos, mas = (calcular(replace(d, lotes=[(s, round(c * f)) for s, c in d.lotes])) for f in (0.8, 1.2))
            diferencia = (menos.formatos - mas.formatos) * linea.precio_formato
            viejo = linea.dias_sin_confirmar > sin_mirar
            if diferencia or viejo:
                dudosos.append((-diferencia, not viejo, linea.producto))
    return [p for _, _, p in sorted(dudosos)[:maximo]]
