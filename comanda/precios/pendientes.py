"""Líneas ya aprobadas que no tienen producto, y la propuesta para crearlos todos de una vez.

Sin producto, una línea no cuenta para los precios ni para los pedidos. La propuesta sale de reglas sobre el texto
de la línea, sin llamar a ningún modelo, y no se guarda nada hasta que una persona la confirma.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from comanda.evaluacion.metricas import normalizar
from comanda.precios import repositorio
from comanda.precios.bandeja import FACTOR_MAXIMO, FACTOR_MINIMO
from comanda.precios.emparejar import Emparejamiento, proponer, sugerir_factor
from comanda.textos import nombre_propio

CATEGORIAS = {      # palabras que delatan la categoría; la primera que encaje
    "limpieza": "lavavajillas detergente lejia bayeta guante bolsa papel servilleta film aluminio jabon desengrasante "
                "estropajo vaso tapa pajita",
    "lácteos": "leche nata queso yogur mantequilla huevo mozzarella burrata kefir",
    "panadería": "pan hogaza brioche croissant bollo masa bizcocho tarta galleta",
    "charcutería": "jamon bacon beicon chorizo pavo salmon pechuga lomo salchicha carne pollo ternera",
    "bebidas": "agua refresco cerveza vino zumo tonica cola kombucha cava licor",
    "fruta y verdura": "aguacate tomate naranja fresa platano limon lima cebolla lechuga rucula espinaca patata "
                       "zanahoria pepino pimiento mango pina manzana arandano frambuesa kiwi papaya seta champinon "
                       "calabacin berenjena ajo perejil cilantro hierbabuena albahaca",
    "despensa": "cafe te cacao azucar harina arroz aceite aove vinagre sal especia miel avena granola chocolate "
                "mermelada salsa pasta legumbre garbanzo almendra nuez semilla levadura sirope",
}
NO_SON_PRODUCTO = {"porte", "portes", "transporte", "envase", "fianza", "recargo", "descuento", "abono"}
FORMATOS = {"caja", "cajas", "cja", "saco", "cubo", "garrafa", "pack", "bandeja", "bote", "botella", "paquete", "bolsa",
            "docena", "kg", "kgs", "ud", "uds", "unidad", "unidades", "cat", "categoria", "categoría", "cal",
            "calibre"}
_CANTIDADES = re.compile(r"(\d+\s*x\s*)?\d+([.,]\d+)?\s*(kg|gr|g|lt|l|ml|cl|uds|ud|unidades)\b")


@dataclass(frozen=True)
class Pendiente:
    proveedor_id: int
    proveedor: str
    descripcion: str
    unidad: str
    lineas: tuple[tuple[int, int, bool], ...]       # (documento, orden, oferta), de la compra más antigua a la última
    nombre: str
    categoria: str
    unidad_base: str
    factor: float | None
    es_producto: bool                               # False: parece un porte o un cargo

    @property
    def clave(self) -> str:
        documento, orden, _ = self.lineas[0]
        return f"{documento}_{orden}"


@dataclass(frozen=True)
class Confirmado:
    pendiente: Pendiente
    nombre: str
    categoria: str
    unidad_base: str
    factor: float | None


def _palabras(texto: str) -> list[str]:
    return re.findall(r"[a-z]+", "".join(normalizar(c) or " " for c in texto.lower()))


def nombre_sugerido(descripcion: str) -> str:
    """«HUEVO CAT. L 30UD CJA» se queda en «huevo l»."""
    texto = _CANTIDADES.sub(" ", descripcion.lower())
    palabras = [t for t in re.findall(r"[^\W_]+", texto)
                if t not in FORMATOS and not any(c.isdigit() for c in t)]
    while palabras and palabras[-1] in ("de", "con", "en", "x"):
        palabras.pop()
    return nombre_propio(" ".join(palabras) or descripcion.lower())


def categoria_sugerida(nombre: str) -> str:
    palabras = _palabras(nombre)
    singulares = {p.removesuffix("s") for p in palabras} | {p.removesuffix("es") for p in palabras} | set(palabras)
    return next((c for c, claves in CATEGORIAS.items() if singulares & set(claves.split())), "sin categoría")


def unidad_sugerida(unidad: str, descripcion: str) -> str:
    u = normalizar(unidad)
    if u in ("kg", "kgs", "g", "gr"):
        return "kg"
    if u in ("l", "lt", "cl", "ml"):
        return "l"
    m = _CANTIDADES.search(descripcion.lower())
    medida = m.group(3) if m else ""
    return "kg" if medida in ("kg", "g", "gr") else "l" if medida in ("l", "lt", "cl", "ml") else "ud"


def listar(conn) -> list[Pendiente]:
    """Una entrada por proveedor, texto y unidad, aunque se haya comprado muchas veces."""
    filas = conn.execute(
        "select l.documento_id, l.orden, l.descripcion_original as descripcion, coalesce(l.unidad, '') as unidad, "
        "l.es_oferta, d.proveedor_id, p.nombre as proveedor from linea l "
        "join documento_compra d on d.id = l.documento_id join proveedor p on p.id = d.proveedor_id "
        "where d.estado = 'validado' and d.tipo in ('F', 'A') and l.producto_id is null "
        "order by d.fecha nulls first, d.id, l.orden").fetchall()
    grupos: dict[tuple[int, str, str], list[dict]] = {}
    for f in filas:
        grupos.setdefault((f["proveedor_id"], f["descripcion"], normalizar(f["unidad"])), []).append(f)
    productos, alias = repositorio.productos(conn), repositorio.alias(conn)
    por_id = {p.id: p for p in productos}
    salida = []
    for grupo in grupos.values():
        ultima = grupo[-1]
        descripcion, unidad = ultima["descripcion"], ultima["unidad"]
        ya = proponer(descripcion, ultima["proveedor_id"], alias, productos)
        if ya.producto_id is not None:
            p = por_id[ya.producto_id]
            nombre, base = p.nombre, p.unidad_base
            categoria = conn.execute("select categoria from producto where id = %s", (p.id,)).fetchone()["categoria"]
        else:
            nombre = nombre_sugerido(descripcion)
            base, categoria = unidad_sugerida(unidad, descripcion), categoria_sugerida(nombre)
        factor = ya.factor or sugerir_factor(unidad, descripcion, base)
        if factor is None and base == "ud" and normalizar(unidad) in ("", "u"):
            factor = 1.0
        salida.append(Pendiente(
            ultima["proveedor_id"], ultima["proveedor"], descripcion, unidad,
            tuple((f["documento_id"], f["orden"], f["es_oferta"]) for f in grupo), nombre, categoria, base, factor,
            not NO_SON_PRODUCTO & set(_palabras(descripcion))))
    # Primero lo que ya está listo para crear; los portes y cargos, al final.
    return sorted(salida, key=lambda p: (not p.es_producto, p.factor is None, p.proveedor.casefold(),
                                         p.nombre.casefold()))


def que_falta(c: Confirmado) -> str:
    """Lo que impide crearlo, o nada."""
    if not nombre_propio(c.nombre):
        return "falta el nombre"
    if c.factor is None or not FACTOR_MINIMO <= c.factor <= FACTOR_MAXIMO:
        return "falta cuánto trae"
    return ""


def crear(conn, confirmados: Sequence[Confirmado]) -> tuple[int, list[tuple[Pendiente, str]]]:
    """Crea los que están completos, los pone en sus líneas y los recuerda para las próximas.

    Devuelve cuántas líneas tienen ya producto y los que se quedan pendientes, con el motivo.
    """
    bases = {p.nombre.casefold(): p.unidad_base for p in repositorio.productos(conn)}
    listos, saltados = [], []
    for c in confirmados:
        motivo = que_falta(c)
        if not motivo and bases.setdefault(nombre_propio(c.nombre).casefold(), c.unidad_base) != c.unidad_base:
            motivo = "ya hay otro con ese nombre en otra unidad"
        if motivo:
            saltados.append((c.pendiente, motivo))
        else:
            listos.append(c)
    confirmados = listos
    documentos: dict[int, tuple[int, dict[int, Emparejamiento]]] = {}
    for c in confirmados:
        i = repositorio.crear_producto(conn, c.nombre, c.categoria, c.unidad_base)
        for documento, orden, oferta in c.pendiente.lineas:
            documentos.setdefault(documento, (c.pendiente.proveedor_id, {}))[1][orden] = Emparejamiento(
                i, c.pendiente.unidad or "ud", c.factor, oferta=oferta)
    fechas = {r["id"]: (r["fecha"] is not None, r["fecha"], r["id"]) for r in conn.execute(
        "select id, fecha from documento_compra where id = any(%s)", (list(documentos),)).fetchall()}
    for documento in sorted(documentos, key=fechas.get):      # las alertas comparan con lo anterior
        proveedor, emparejamientos = documentos[documento]
        repositorio.guardar_emparejamientos(conn, documento, proveedor, emparejamientos)
        repositorio.generar_alertas(conn, documento)
    return sum(len(e) for _, e in documentos.values()), saltados
