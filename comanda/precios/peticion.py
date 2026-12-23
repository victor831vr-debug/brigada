"""Pedir precio a otro proveedor conocido: a quién, qué correo, cuándo insistir y si lo que ofrece compensa.

Aquí no hay ningún modelo ni base de datos. Los precios van en euros por unidad base (kg, l o ud) y sin impuestos,
como en el seguimiento de precios.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from comanda.compras.mensaje import Trato, limpiar
from comanda.compras.propuesta import AHORRO_MINIMO_PCT, cantidad, dia_largo
from comanda.precios.reglas import Umbrales
from comanda.textos import una_linea

LABORABLES_DE_ESPERA = 3        # sin respuesta, se prepara un recordatorio
RECORDATORIOS_MAXIMOS = 2
CUERPO_MAXIMO = 1500
PRECIO_VIEJO_DIAS = 60
CONDICIONES = {"pedido_minimo": "Pedido mínimo", "reparto": "Reparto", "muestra": "Cantidad pequeña para probar",
               "otro_precio": "Otros precios", "validez": "Hasta cuándo vale", "portes": "Portes",
               "pago": "Forma de pago", "pregunta": "Te preguntan"}


@dataclass(frozen=True)
class Pagado:
    """Lo que se paga hoy por un producto: la última compra a cualquier proveedor."""

    producto_id: int
    producto: str
    unidad: str                    # kg, l o ud
    proveedor_id: int
    proveedor: str
    precio: float
    fecha: date
    semana: float | None = None    # cuánto se compra por semana, en unidad base; None si no se sabe


@dataclass(frozen=True)
class Candidato:
    proveedor_id: int
    proveedor: str
    motivo: str


@dataclass(frozen=True)
class Correo:
    destinatario: str | None
    asunto: str
    cuerpo: str


@dataclass(frozen=True)
class CorreoGuardado:
    id: int
    tipo: str                      # peticion | recordatorio
    correo: Correo
    enviado_el: date | None = None      # None: aprobado y sin enviar


@dataclass(frozen=True)
class Oferta:
    """Lo que ofrece por un producto, como lo da el proveedor. `contenido`: kg, l o ud que trae cada `unidad`."""

    producto_id: int
    disponible: bool = True
    precio: float | None = None
    unidad: str = ""
    contenido: float | None = None
    impuestos: str = "no_dice"          # sin | con | no_dice
    impuesto_pct: float = 0.0           # el que hay que quitar si van dentro

    @property
    def completa(self) -> bool:
        return not self.disponible or bool(self.precio and self.contenido
                                           and (self.impuestos != "con" or self.impuesto_pct))

    @property
    def precio_base(self) -> float | None:
        if not (self.disponible and self.completa):
            return None
        neto = self.precio / (1 + self.impuesto_pct / 100) if self.impuestos == "con" else self.precio
        return round(neto / self.contenido, 4)


@dataclass(frozen=True)
class Peticion:
    id: int
    proveedor_id: int
    proveedor: str
    productos: Mapping[int, str]                        # id -> nombre
    correos: tuple[CorreoGuardado, ...]                 # sin los anulados, de viejo a nuevo
    estado: str = "abierta"                             # abierta | respondida | cerrada
    ofertas: tuple[Oferta, ...] = ()
    pagado: Mapping[int, tuple[float, str]] = ()        # lo que se pagaba al guardar la oferta, y a quién
    condiciones: tuple[tuple[str, str], ...] = ()       # (clave de CONDICIONES, frase copiada)
    motivo: str = ""

    @property
    def por_enviar(self) -> CorreoGuardado | None:
        return next((c for c in self.correos if c.enviado_el is None), None)

    @property
    def enviados(self) -> tuple[CorreoGuardado, ...]:
        return tuple(c for c in self.correos if c.enviado_el)

    @property
    def esperando(self) -> bool:
        return self.estado == "abierta" and bool(self.enviados)

    def espera(self, hoy: date, festivos: Collection[date] = ()) -> int:
        """Días laborables desde el último correo."""
        return laborables(self.enviados[-1].enviado_el, hoy, festivos) if self.enviados else 0

    def toca_insistir(self, hoy: date, festivos: Collection[date] = ()) -> bool:
        return (self.esperando and self.por_enviar is None and self.espera(hoy, festivos) >= LABORABLES_DE_ESPERA
                and len(self.enviados) <= RECORDATORIOS_MAXIMOS)

    def sin_respuesta(self, hoy: date, festivos: Collection[date] = ()) -> bool:
        """Se ha insistido todo lo previsto y sigue sin contestar."""
        return (self.esperando and self.por_enviar is None and self.espera(hoy, festivos) >= LABORABLES_DE_ESPERA
                and len(self.enviados) > RECORDATORIOS_MAXIMOS)


@dataclass(frozen=True)
class Comparacion:
    """Una oferta frente a lo que se paga hoy."""

    producto: str
    unidad: str
    ofrece: float
    paga: float
    paga_a: str
    pct: float                          # negativo si es más barato
    semana: float | None                # euros por semana de diferencia; positivo si se ahorra
    veredicto: str                      # mejor | parecido | peor
    avisos: tuple[str, ...] = ()


def laborables(desde: date, hasta: date, festivos: Collection[date] = ()) -> int:
    """Cuántos días de lunes a viernes, sin festivos, han pasado después de `desde` y hasta `hasta`, incluido."""
    dias = (desde + timedelta(days=i) for i in range(1, (hasta - desde).days + 1))
    return sum(d.weekday() < 5 and d not in festivos for d in dias)


# --------------------------------------------------------------------------- a quién

def pagados(compras: pd.DataFrame, semana: Mapping[int, float] | None = None) -> dict[int, Pagado]:
    """La última compra de cada producto. Un precio disparatado no cuenta si el anterior era normal."""
    salida = {}
    for pid, grupo in compras.sort_values("fecha", kind="stable").groupby("producto_id"):
        normal, factor = grupo["precio"].median(), Umbrales().sospechoso_factor
        fiables = grupo[(grupo["precio"] <= normal * factor) & (grupo["precio"] >= normal / factor)]
        u = (fiables if len(fiables) else grupo).iloc[-1]
        salida[int(pid)] = Pagado(int(pid), u["producto"], u["unidad_base"], int(u["proveedor_id"]), u["proveedor"],
                                  float(u["precio"]), u["fecha"].date(), (semana or {}).get(int(pid)))
    return salida


def candidatos(compras: pd.DataFrame, proveedores: Mapping[int, str], producto_id: int) -> list[Candidato]:
    """Los demás proveedores conocidos, los más prometedores primero, y por qué.

    Primero quien ya ha vendido el producto, del más barato al más caro. Después, quien vende otros de su clase.
    """
    suyas = compras[compras["producto_id"] == producto_id].sort_values("fecha", kind="stable")
    if suyas.empty:
        return []
    actual, categoria, unidad = suyas.iloc[-1][["proveedor_id", "categoria", "unidad_base"]]
    ya_vendido = suyas.groupby("proveedor_id").tail(1).set_index("proveedor_id")
    de_su_clase = compras[compras["categoria"] == categoria].groupby("proveedor_id")["producto_id"].nunique()
    filas = []
    for i, nombre in proveedores.items():
        if i == actual:
            continue
        if i in ya_vendido.index:
            u = ya_vendido.loc[i]
            orden = (0, u["precio"])
            motivo = f"ya te lo vendió a {euros(u['precio'], unidad)} el {u['fecha']:%d/%m/%Y}"
        elif n := int(de_su_clase.get(i, 0)):
            orden = (1, -n)
            motivo = f"te vende {'otro producto' if n == 1 else f'otros {n} productos'} de {categoria}"
        else:
            orden, motivo = (2, 0), "no te ha vendido nada parecido"
        filas.append((orden, nombre, Candidato(i, nombre, motivo)))
    return [c for *_, c in sorted(filas, key=lambda f: f[:2])]


# --------------------------------------------------------------------------- los correos

def redactar(proveedor: str, destinatario: str | None, trato: Trato, productos: Sequence[Pagado], *,
             con_cantidades: bool = True) -> Correo:
    """No dice lo que se paga ahora ni a quién: eso le serviría al proveedor para ajustar menos el precio."""
    lineas = [f"- {una_linea(p.producto).capitalize()}"
              + (f" (gastamos unos {cantidad(round(p.semana * 1000), p.unidad)} a la semana)"
                 if con_cantidades and p.semana else "") for p in productos]
    cuerpo = "\n\n".join([
        trato.saludo or trato.general(proveedor),
        f"¿Nos podéis pasar precio de {'este producto' if len(productos) == 1 else 'estos productos'}?",
        "\n".join(lineas),
        "Nos hace falta saber:\n"
        "- El precio sin impuestos, y si es por kilo, por caja o por otro formato, cuánto trae.\n"
        "- El pedido mínimo y qué días repartís.\n"
        "- Si podemos pedir primero una cantidad pequeña para probarlo.",
        "Gracias."])
    return Correo(destinatario or None, f"Petición de precio: {_enumerar([p.producto for p in productos])}", cuerpo)


def redactar_recordatorio(p: Peticion, destinatario: str | None, trato: Trato) -> Correo:
    primero = p.enviados[0]
    cuerpo = "\n\n".join([
        trato.saludo or trato.general(p.proveedor),
        f"El {dia_largo(primero.enviado_el)} os pedimos precio de {_enumerar(list(p.productos.values()))}. "
        "¿Nos lo podéis pasar cuando tengáis un momento? Si no lo trabajáis, decídnoslo y no insistimos.",
        "Gracias."])
    return Correo(destinatario or None, primero.correo.asunto, cuerpo)


def corregido(correo: Correo, cuerpo: str) -> Correo:
    """El mismo correo con el texto que ha escrito la persona."""
    return Correo(correo.destinatario, correo.asunto, limpiar(cuerpo, CUERPO_MAXIMO))


def cuenta_de_mas(cuerpo: str, productos: Sequence[Pagado]) -> bool:
    """Si el texto dice a quién se le compra ahora o lo que se le paga."""
    texto = cuerpo.casefold()
    cifras = {x.replace(".", ",").rstrip("0").rstrip(",") for x in re.findall(r"\d+[.,]\d+", cuerpo)}
    return any(p.proveedor.casefold() in texto or p.proveedor.casefold().split(" s.")[0] in texto
               or f"{p.precio:.2f}".replace(".", ",").rstrip("0").rstrip(",") in cifras for p in productos)


# --------------------------------------------------------------------------- si compensa

def comparar(oferta: Oferta, pagado: Pagado, hoy: date) -> Comparacion | None:
    """None si no lo tiene o falta algún dato."""
    ofrece = oferta.precio_base
    if ofrece is None:
        return None
    pct = 100 * (ofrece / pagado.precio - 1)
    avisos = []
    factor = Umbrales().sospechoso_factor
    if not 1 / factor <= ofrece / pagado.precio <= factor:
        avisos.append("Es muy distinto de lo que pagas. Mira si has puesto bien cuánto trae.")
    if oferta.impuestos == "no_dice":
        avisos.append("No dice si lleva impuestos. Se compara como si no los llevara: confírmalo antes de pedir.")
    if (hoy - pagado.fecha).days > PRECIO_VIEJO_DIAS:
        avisos.append(f"Lo que pagas es de hace {(hoy - pagado.fecha).days} días.")
    return Comparacion(
        pagado.producto, pagado.unidad, ofrece, pagado.precio, pagado.proveedor, round(pct, 1),
        round((pagado.precio - ofrece) * pagado.semana, 2) if pagado.semana else None,
        "mejor" if pct <= -AHORRO_MINIMO_PCT else "peor" if pct >= AHORRO_MINIMO_PCT else "parecido", tuple(avisos))


def euros(x: float, unidad: str = "") -> str:
    """«1,85 €/kg». Un precio de menos de un euro lleva tres decimales: 0,242 € por huevo no es igual que 0,238 €."""
    texto = f"{x:,.{3 if unidad and x < 1 else 2}f}".replace(",", "·").replace(".", ",").replace("·", ".")
    return f"{texto} €{f'/{unidad}' if unidad else ''}"


def _enumerar(nombres: list[str]) -> str:
    nombres = [una_linea(n).casefold() for n in nombres]
    if len(nombres) > 3:
        return f"{len(nombres)} productos"
    return " y ".join([", ".join(nombres[:-1]), nombres[-1]] if len(nombres) > 1 else nombres)
