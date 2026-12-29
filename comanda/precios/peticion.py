"""Pedir precio a otro proveedor conocido: a quién, qué correo, cuándo insistir, si lo que ofrece compensa y la prueba.

Aquí no hay ningún modelo ni base de datos. Los precios van en euros por unidad base (kg, l o ud) y sin impuestos,
como en el seguimiento de precios.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from comanda.compras.mensaje import NOTA_MAXIMA, Trato, limpiar
from comanda.compras.propuesta import AHORRO_MINIMO_PCT, cantidad, compra, dia_largo
from comanda.precios.reglas import Umbrales
from comanda.textos import una_linea

LABORABLES_DE_ESPERA = 3        # sin respuesta, se prepara un recordatorio
RECORDATORIOS_MAXIMOS = 2
CUERPO_MAXIMO = 1500
PRECIO_VIEJO_DIAS = 60
DIAS_DE_PRUEBA = 2              # para cuántos días se propone la cantidad de prueba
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
    tipo: str                      # peticion | recordatorio | prueba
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
class Prueba:
    """Una cantidad pequeña de un producto. `unidad`, `contenido` y `precio`, como los ofreció el proveedor."""

    correo_id: int
    producto_id: int
    cantidad: int
    unidad: str
    contenido: float
    precio: float
    decision: str | None = None         # si | no | no_llego; None: sin probar todavía
    nota: str = ""


@dataclass(frozen=True)
class Veredicto:
    """Qué se decidió de un proveedor para un producto. Sin decisión: se está probando."""

    decision: str | None = None
    nota: str = ""
    orden: float = 0.0                  # de la más vieja a la más nueva


Veredictos = Mapping[tuple[int, int], Veredicto]        # (producto, proveedor)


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
    pruebas: tuple[Prueba, ...] = ()                    # las de los correos sin anular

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

def habituales(compras: pd.DataFrame, veredictos: Veredictos) -> pd.DataFrame:
    """Las compras que dicen a quién se le compra normalmente.

    Una prueba no convierte a nadie en habitual hasta que se decide que sí. Desde entonces manda ese proveedor,
    aunque lo último que llegó fuera del de antes.
    """
    def de(par: tuple[int, int]) -> pd.Series:
        return (compras["producto_id"] == par[0]) & (compras["proveedor_id"] == par[1])

    cuenta = pd.Series(True, index=compras.index)
    for par in (k for k, v in veredictos.items() if v.decision != "si"):
        otras = (compras["producto_id"] == par[0]) & cuenta & ~de(par)
        if otras.any():                 # si es el único que lo vende, no hay otro habitual
            cuenta &= ~de(par)
    for par in sorted((k for k, v in veredictos.items() if v.decision == "si"), key=lambda k: veredictos[k].orden):
        if de(par).any():
            cuenta = cuenta & (compras["producto_id"] != par[0]) | de(par)
    return compras[cuenta]


def pagados(compras: pd.DataFrame, semana: Mapping[int, float] | None = None,
            veredictos: Veredictos | None = None) -> dict[int, Pagado]:
    """La última compra de cada producto a su proveedor habitual. Un precio disparatado no cuenta si el anterior era
    normal."""
    salida = {}
    for pid, grupo in habituales(compras, veredictos or {}).sort_values("fecha", kind="stable").groupby("producto_id"):
        normal, factor = grupo["precio"].median(), Umbrales().sospechoso_factor
        fiables = grupo[(grupo["precio"] <= normal * factor) & (grupo["precio"] >= normal / factor)]
        u = (fiables if len(fiables) else grupo).iloc[-1]
        salida[int(pid)] = Pagado(int(pid), u["producto"], u["unidad_base"], int(u["proveedor_id"]), u["proveedor"],
                                  float(u["precio"]), u["fecha"].date(), (semana or {}).get(int(pid)))
    return salida


def candidatos(compras: pd.DataFrame, proveedores: Mapping[int, str], producto_id: int,
               veredictos: Veredictos | None = None) -> list[Candidato]:
    """Los demás proveedores conocidos, los más prometedores primero, y por qué.

    Primero quien ya ha vendido el producto, del más barato al más caro. Después, quien vende otros de su clase.
    Al final, a quien ya se probó sin convencer. Al que se está probando no se le vuelve a preguntar.
    """
    suyas = compras[compras["producto_id"] == producto_id].sort_values("fecha", kind="stable")
    if suyas.empty:
        return []
    veredictos = veredictos or {}
    actual, categoria, unidad = habituales(suyas, veredictos).iloc[-1][["proveedor_id", "categoria", "unidad_base"]]
    ya_vendido = suyas.groupby("proveedor_id").tail(1).set_index("proveedor_id")
    de_su_clase = compras[compras["categoria"] == categoria].groupby("proveedor_id")["producto_id"].nunique()
    filas = []
    for i, nombre in proveedores.items():
        probado = veredictos.get((producto_id, i))
        if i == actual or probado and probado.decision is None:
            continue
        if probado and probado.decision == "no":
            orden = (3, 0)
            motivo = "ya lo probaste y no te convenció" + (f": {probado.nota}" if probado.nota else "")
        elif i in ya_vendido.index:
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


def sugerir_prueba(oferta: Oferta, semana: float | None) -> int:
    """Cuántas unidades del proveedor pedir para probar: lo de un par de días, y al menos una."""
    return max(1, round(semana / 7 * DIAS_DE_PRUEBA / oferta.contenido)) if semana else 1


def redactar_prueba(proveedor: str, destinatario: str | None, trato: Trato, ofertas: Sequence[Oferta],
                    productos: Mapping[int, tuple[str, str]], cantidades: Mapping[int, int], nota: str = "") -> Correo:
    """Las líneas salen de lo que ofreció y de las cantidades elegidas. La persona solo añade la `nota`.

    `productos`: id -> (nombre, unidad base).
    """
    pedidas = [o for o in ofertas if cantidades.get(o.producto_id, 0) > 0]
    lineas = [f"- {en_unidades(cantidades[o.producto_id], o.unidad, o.contenido, productos[o.producto_id][1])} · "
              f"{una_linea(productos[o.producto_id][0])}, a {_precio_ofrecido(o, productos[o.producto_id][1])}"
              for o in pedidas]
    duda = "¿Esos precios llevan impuestos? " if any(o.impuestos == "no_dice" for o in pedidas) else ""
    cuerpo = "\n\n".join(x for x in (
        trato.saludo or trato.general(proveedor),
        "Gracias por los precios. Antes de hacer un pedido normal, queremos probar una cantidad pequeña:",
        "\n".join(lineas), limpiar(nota, NOTA_MAXIMA),
        f"{duda}¿Nos lo podéis traer en vuestro próximo reparto? Decidnos qué día llegaría, por favor.",
        "Gracias.") if x)
    nombres = [productos[o.producto_id][0] for o in pedidas]
    return Correo(destinatario or None, f"Pedido de prueba: {_enumerar(nombres)}", cuerpo)


def en_unidades(n: int, unidad: str, contenido: float, base: str) -> str:
    """«2 cajas de 5 kg», o «4 kg» si lo vende suelto."""
    unidad = base if contenido == 1 else una_linea(unidad, 30) or "envase"
    return compra(n, unidad, round(contenido * 1000), base)


def _precio_ofrecido(o: Oferta, base: str) -> str:
    impuestos = {"sin": " sin impuestos", "con": " con impuestos"}.get(o.impuestos, "")
    return (euros(o.precio, base) if o.contenido == 1 else
            f"{euros(o.precio)} cada {una_linea(o.unidad, 30) or 'envase'}") + impuestos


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
