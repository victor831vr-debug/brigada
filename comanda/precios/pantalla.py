"""Datos y cálculos de la pantalla Precios. Sin Streamlit, para poder probarlos.

Dos orígenes con la misma forma: las compras aprobadas de verdad (`cargar_reales`) o una serie ficticia de
12 meses (`cargar_ficticios`) para ver la pantalla antes de tener facturas. La ficticia nunca se guarda.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from comanda.compras.escenario import cargar_escenario
from comanda.compras.repositorio import recibido_por_semana
from comanda.precios.reglas import Alerta, acumulado_del_mensaje
from comanda.precios.reproduccion import reproducir
from comanda.textos import celda

# Las etiquetas de la pantalla, de lo que antes hay que mirar a lo último: primero un posible error de lectura,
# luego las subidas de más a menos, las bajadas y los avisos de otro proveedor más barato.
TRAMOS = {"revisar": "Revisar", "20": "+20 %", "15": "+15 %", "10": "+10 %", "5": "+5 %", "menos": "Menos de 5 %",
          "bajada": "Bajada", "barato": "Otro más barato"}
ORDEN_TRAMO = {t: i for i, t in enumerate(TRAMOS)}
COLUMNAS_COMPRAS = ["producto_id", "producto", "categoria", "unidad_base", "proveedor_id", "proveedor", "fecha",
                    "precio", "oferta", "documento_id", "numero", "foto_url"]
COLUMNAS_ALERTAS = ["id", "fecha", "nivel", "reglas", "producto_id", "producto", "proveedor_id", "proveedor",
                    "precio_nuevo", "precio_ref", "variacion_pct", "mensaje", "desde_oferta", "estado", "motivo"]


@dataclass
class Datos:
    compras: pd.DataFrame
    alertas: pd.DataFrame
    simulado: bool
    semana: dict[int, float] = field(default_factory=dict)     # cuánto se compra a la semana, en unidad base


def cargar_reales(conn, hoy: date | None = None) -> Datos:
    compras = pd.DataFrame(conn.execute(
        "select pc.producto_id, p.nombre as producto, p.categoria, p.unidad_base, pc.proveedor_id, "
        "       pr.nombre as proveedor, pc.fecha, pc.precio_unidad_base::float as precio, pc.es_oferta as oferta, "
        "       pc.documento_id, pc.numero, pc.foto_url "
        "from precio_compra pc join producto p on p.id = pc.producto_id "
        "join proveedor pr on pr.id = pc.proveedor_id order by pc.fecha").fetchall(), columns=COLUMNAS_COMPRAS)
    alertas = pd.DataFrame(conn.execute(
        "select a.id, a.fecha, a.nivel, a.reglas, a.producto_id, p.nombre as producto, a.proveedor_id, "
        "       pr.nombre as proveedor, a.precio_nuevo::float as precio_nuevo, a.precio_ref::float as precio_ref, "
        "       a.variacion_pct::float as variacion_pct, a.mensaje, a.desde_oferta, a.estado, a.motivo "
        "from alerta_precio a join producto p on p.id = a.producto_id "
        "join proveedor pr on pr.id = a.proveedor_id order by a.fecha desc, a.id desc").fetchall(),
        columns=COLUMNAS_ALERTAS)
    return _tipos(Datos(compras, alertas, False, recibido_por_semana(conn, hoy or date.today())))


def cargar_ficticios(semilla: int = 7) -> Datos:
    from comanda.sinteticos import maestros
    from comanda.sinteticos.precios import generar, nombres_proveedores

    obs, _, nombres = generar(semilla)
    provs = nombres_proveedores()
    meta = {i: maestros.productos()[n] for i, n in nombres.items()}
    compras = pd.DataFrame([{
        "producto_id": o.producto_id, "producto": nombres[o.producto_id].capitalize(),
        "categoria": meta[o.producto_id].categoria, "unidad_base": meta[o.producto_id].unidad_base,
        "proveedor_id": o.proveedor_id, "proveedor": provs[o.proveedor_id], "fecha": o.fecha, "precio": o.precio,
        "oferta": o.oferta, "documento_id": None, "numero": None, "foto_url": None} for o in obs],
        columns=COLUMNAS_COMPRAS)
    alertas = pd.DataFrame([_fila_alerta(i, a, nombres, provs) for i, a in enumerate(reproducir(obs), start=1)],
                           columns=COLUMNAS_ALERTAS)
    return _tipos(Datos(compras, alertas.sort_values("fecha", ascending=False, ignore_index=True), True,
                        _gasto_ficticio(nombres)))


def _gasto_ficticio(nombres: dict[int, str]) -> dict[int, float]:
    productos = cargar_escenario().productos
    return {i: productos[n].consumo_semana_escrito / 1000 for i, n in nombres.items() if n in productos}


def _fila_alerta(i: int, a: Alerta, nombres: dict[int, str], provs: dict[int, str]) -> dict:
    return {"id": i, "fecha": a.fecha, "nivel": a.nivel, "reglas": "+".join(a.reglas), "producto_id": a.producto_id,
            "producto": nombres[a.producto_id].capitalize(), "proveedor_id": a.proveedor_id,
            "proveedor": provs[a.proveedor_id], "precio_nuevo": a.precio_nuevo, "precio_ref": a.precio_ref,
            "variacion_pct": a.variacion_pct, "mensaje": a.mensaje, "desde_oferta": a.desde_oferta,
            "estado": "pendiente", "motivo": None}


def _tipos(d: Datos) -> Datos:
    for df in (d.compras, d.alertas):
        df["fecha"] = pd.to_datetime(df["fecha"])
    d.alertas["tramo"] = pd.Series([tramo(a) for a in d.alertas.to_dict("records")], index=d.alertas.index, dtype=str)
    return d


def _porcentaje_destacado(al) -> tuple[float, tuple[float, float, float] | None]:
    """El porcentaje que manda en la alerta y, si es el de 90 días, ese tramo.

    Es el de esta compra, salvo que la subida acumulada sea mayor.
    """
    acum = None if al["reglas"] in ("R3", "R4", "R5") else acumulado_del_mensaje(al["mensaje"])
    if acum and acum[2] > al["variacion_pct"] + 0.05:
        return acum[2], acum
    return al["variacion_pct"], None


def tramo(al) -> str:
    """La etiqueta de una alerta (una clave de `TRAMOS`), según el porcentaje que se enseña en grande."""
    fijo = {"R3": "barato", "R4": "revisar", "R5": "bajada"}.get(al["reglas"])
    if fijo:
        return fijo
    pct = round(_porcentaje_destacado(al)[0], 1)                # el mismo redondeo con el que se escribe
    return next((t for t in ("20", "15", "10", "5") if pct >= int(t)), "menos")


def resumen_alertas(alertas: pd.DataFrame, compras: pd.DataFrame, dias: int | None = 30) -> dict:
    """Cifras de cabecera. El periodo cuenta hacia atrás desde la última compra, no desde hoy."""
    if dias and not compras.empty:
        desde = compras["fecha"].max() - pd.Timedelta(days=dias)
        alertas = alertas[alertas["fecha"] >= desde]
    subidas = alertas[alertas["reglas"].str.contains("R1|R2", regex=True)]
    return {"alertas": len(alertas), "de_15_o_mas": int(alertas["tramo"].isin(["20", "15"]).sum()),
            "revisar": int((alertas["tramo"] == "revisar").sum()),
            "subida_media": float(subidas["variacion_pct"].mean()) if len(subidas) else 0.0,
            "productos": int(compras["producto_id"].nunique())}


UNIDADES_ESCRITAS = {"kg": "kg", "l": "litro", "ud": "unidad"}


def porcentaje(v: float) -> str:
    return f"{v:+.1f} %".replace(".", ",").replace("-", "−")


def _euros(v: float, otro: float) -> str:
    """Dos decimales, o cuatro si con dos no se vería la diferencia con `otro`."""
    decimales = 4 if v < 0.1 or f"{v:.2f}" == f"{otro:.2f}" else 2
    return f"{v:.{decimales}f}".replace(".", ",")


def resumen_de_alerta(al, unidad: str) -> tuple[str, str, str]:
    """(porcentaje destacado, frente a qué es, el detalle en una frase) de una alerta, para leerlo de un vistazo.

    `al` es una fila de las alertas. El porcentaje es el de esta compra, salvo que la subida acumulada en 90 días
    sea mayor: entonces se destaca esa y se dice.
    """
    u = UNIDADES_ESCRITAS.get(unidad, unidad)
    v, antes, ahora = al["variacion_pct"], al["precio_ref"], al["precio_nuevo"]
    de, a = _euros(antes, ahora), _euros(ahora, antes)
    if al["reglas"] == "R4":
        return porcentaje(v), "sobre lo habitual", (
            f"{a} € por {u}, cuando lo habitual son {de} €. ¿Se ha confundido la unidad o el formato (caja, docena, "
            "garrafa)? Revisa el factor.")
    if al["reglas"] == "R3":
        return porcentaje(v), "sobre el más barato", f"Aquí cuesta {a} € por {u}; otro proveedor lo vende a {de} €."
    _, acum = _porcentaje_destacado(al)
    pct, plazo, frase = porcentaje(v), "", f"De {de} a {a} € por {u} en esta compra."
    if acum:
        partida, actual, total = acum
        cambio = "sin cambios" if abs(v) < 0.05 else porcentaje(v)
        pct, plazo = porcentaje(total), "en 90 días"
        frase = (f"En 90 días: de {_euros(partida, actual)} a {_euros(actual, partida)} € por {u}. "
                 f"En esta compra: {cambio}.")
    if al["desde_oferta"]:
        frase += " El precio anterior estaba marcado como oferta o prueba."
    if "Este precio está marcado" in al["mensaje"]:
        frase += " Este precio está marcado como oferta o prueba."
    return pct, plazo, frase


def ordenar_alertas(alertas: pd.DataFrame) -> pd.DataFrame:
    return alertas.assign(_o=alertas["tramo"].map(ORDEN_TRAMO)).sort_values(
        ["_o", "fecha"], ascending=[True, False]).drop(columns="_o")


def serie_producto(compras: pd.DataFrame, producto_id: int, meses: int | None = 12) -> pd.DataFrame:
    s = compras[compras["producto_id"] == producto_id]
    if meses and not s.empty:
        s = s[s["fecha"] >= s["fecha"].max() - pd.DateOffset(months=meses)]
    return s.sort_values("fecha")


def metricas_producto(serie: pd.DataFrame) -> dict:
    """Último precio y variación a 30 y 90 días del proveedor con la compra más reciente."""
    if serie.empty:
        return {}
    ultima = serie.iloc[-1]
    propia = serie[serie["proveedor_id"] == ultima["proveedor_id"]]

    def variacion(dias: int) -> float | None:
        antes = propia[propia["fecha"] <= ultima["fecha"] - pd.Timedelta(days=dias)]
        return None if antes.empty else (ultima["precio"] / antes.iloc[-1]["precio"] - 1) * 100

    return {"ultimo": float(ultima["precio"]), "proveedor": ultima["proveedor"], "unidad": ultima["unidad_base"],
            "v30": variacion(30), "v90": variacion(90)}


def comparativa(compras: pd.DataFrame, ventana_dias: int = 60) -> pd.DataFrame:
    """Último precio de cada producto y proveedor, frente al más barato, con la tendencia de las últimas compras."""
    filas = []
    for _, grupo in compras.groupby("producto_id"):
        limite = grupo["fecha"].max() - pd.Timedelta(days=ventana_dias)
        ultimas = grupo.sort_values("fecha").groupby("proveedor_id").tail(1)
        ultimas = ultimas[ultimas["fecha"] >= limite]
        if ultimas.empty:
            continue
        mejor = ultimas["precio"].min()
        for _, u in ultimas.iterrows():
            historia = grupo[grupo["proveedor_id"] == u["proveedor_id"]].sort_values("fecha")
            filas.append({"producto": u["producto"], "unidad": f"€/{u['unidad_base']}", "proveedor": u["proveedor"],
                          "precio": float(u["precio"]), "vs_mas_barato": (u["precio"] / mejor - 1) * 100,
                          "tendencia": historia["precio"].tail(8).tolist(), "compras": len(historia),
                          "ultima_compra": u["fecha"], "foto_url": u["foto_url"]})
    out = pd.DataFrame(filas, columns=["producto", "unidad", "proveedor", "precio", "vs_mas_barato", "tendencia",
                                       "compras", "ultima_compra", "foto_url"])
    return out.sort_values(["producto", "precio"], ignore_index=True)


def csv_compras(compras: pd.DataFrame) -> bytes:
    """Todas las compras con el enlace a la foto original, para abrir en una hoja de cálculo."""
    out = compras.drop(columns=["producto_id", "proveedor_id", "documento_id"]).rename(columns={
        "unidad_base": "unidad base", "precio": "precio por unidad base (sin IVA)", "numero": "documento",
        "foto_url": "foto original"})
    out["fecha"] = out["fecha"].dt.strftime("%Y-%m-%d")
    out = out.map(celda)
    return out.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
