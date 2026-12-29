"""Seguimiento de precios: alertas de subida, evolución, comparativa de proveedores y petición de precio a otro."""

import altair as alt
import pandas as pd
import streamlit as st
from comun import conexion, configurar, titulo
from pedir_precio import pestana, proponer_desde_alerta

from comanda.precios import pantalla, repositorio
from comanda.textos import literal

configurar("Precios")
titulo("Precios")


@st.cache_data(ttl=60, show_spinner=False)
def reales() -> pantalla.Datos:
    with conexion() as conn:
        return pantalla.cargar_reales(conn)


@st.cache_data(show_spinner=False)
def ficticios() -> pantalla.Datos:
    return pantalla.cargar_ficticios()


datos_reales = reales()
hay_reales = not datos_reales.compras.empty
opciones = ["Mis compras", "Datos ficticios (demo)"]
origen = st.radio("Datos", opciones, index=0 if hay_reales else 1, horizontal=True)
datos = datos_reales if origen == opciones[0] else ficticios()
if origen == opciones[0] and not hay_reales:
    st.info("Todavía no hay compras aprobadas con producto. Aprueba facturas en la **Bandeja** eligiendo el "
            "producto de cada línea y aquí aparecerán. Mientras, mira la demo con datos ficticios.")
    st.stop()
if datos.simulado:
    st.warning("**DATOS FICTICIOS.** Serie simulada de 12 meses (proveedores y precios inventados, con subidas, "
               "ofertas y errores de unidad puestos a propósito). No es ningún negocio real y no se guarda.")
compras, alertas = datos.compras, datos.alertas

tab_alertas, tab_evolucion, tab_comparar, tab_pedir = st.tabs(
    ["Alertas", "Evolución", "Comparar proveedores", "Pedir precio"], key="_precios_pestana", on_change="rerun")

# --- alertas ----------------------------------------------------------------------------
with tab_alertas:
    c1, c2 = st.columns(2)
    periodo = c1.selectbox("Periodo", ["7 días", "30 días", "90 días", "Todo"], index=1)
    estado = c2.selectbox("Estado", ["pendiente", "vista", "descartada", "todas"])
    niveles = st.pills("Nivel", list(pantalla.NIVELES), default=["sospechoso", "critico", "aviso"],
                       selection_mode="multi", format_func=pantalla.NIVELES.get)
    dias = {"7 días": 7, "30 días": 30, "90 días": 90, "Todo": None}[periodo]
    r = pantalla.resumen_alertas(alertas, compras, dias)
    a, b, c, d = st.columns(4)
    a.metric("Alertas", r["alertas"])
    b.metric("Críticas", r["criticas"])
    c.metric("Subida media", f"{r['subida_media']:.1f} %")
    d.metric("Productos vigilados", r["productos"])

    vista = alertas[alertas["nivel"].isin(niveles)]
    if dias and not compras.empty:
        vista = vista[vista["fecha"] >= compras["fecha"].max() - pd.Timedelta(days=dias)]
    if estado != "todas":
        vista = vista[vista["estado"] == estado]
    vista = pantalla.ordenar_alertas(vista)
    if vista.empty:
        st.success("No hay alertas con estos filtros.")
    for _, al in vista.head(50).iterrows():
        with st.container(border=True):
            st.markdown(f"**{pantalla.NIVELES[al['nivel']]}** · {al['producto']} · {al['proveedor']}")
            st.write(literal(al["mensaje"]))
            st.caption(f"{al['fecha']:%d/%m/%Y} · reglas {al['reglas']}"
                       + (f" · descartada: {literal(al['motivo'])}"
                          if al["estado"] == "descartada" and al["motivo"] else ""))
            if al["nivel"] == "critico" and al["variacion_pct"] > 0:
                st.button("Pedir precio a otro proveedor", key=f"pedir{al['id']}", on_click=proponer_desde_alerta,
                          args=(datos.simulado, int(al["id"]), int(al["producto_id"])))
            if not datos.simulado and al["estado"] == "pendiente":
                b1, b2, b3 = st.columns([1, 1, 3])
                if b1.button("Marcar vista", key=f"v{al['id']}"):
                    with conexion() as conn:
                        repositorio.marcar_alerta(conn, int(al["id"]), "vista")
                    reales.clear()
                    st.rerun()
                motivo = b3.text_input("Motivo (p. ej. oferta, prueba, error de lectura)", key=f"m{al['id']}",
                                       label_visibility="collapsed", placeholder="Motivo para descartar")
                if b2.button("Descartar", key=f"d{al['id']}", disabled=not motivo.strip()):
                    with conexion() as conn:
                        repositorio.marcar_alerta(conn, int(al["id"]), "descartada", motivo)
                    reales.clear()
                    st.rerun()
    if len(vista) > 50:
        st.caption(f"Se muestran 50 de {len(vista)}. Acota por periodo o nivel.")

# --- evolución --------------------------------------------------------------------------
with tab_evolucion:
    productos = compras[["producto_id", "producto"]].drop_duplicates().sort_values("producto")
    lista = productos["producto"].tolist()
    recientes = pantalla.ordenar_alertas(alertas[alertas["nivel"].isin(["critico", "sospechoso"])])
    inicial = lista.index(recientes.iloc[0]["producto"]) if not recientes.empty else 0  # el de la alerta más grave
    nombre = st.selectbox("Producto", lista, index=inicial)
    meses = st.selectbox("Desde", [3, 6, 12, None], index=2, format_func=lambda m: "Todo" if m is None
                         else f"{m} meses")
    pid = int(productos[productos["producto"] == nombre]["producto_id"].iloc[0])
    serie = pantalla.serie_producto(compras, pid, meses)
    m = pantalla.metricas_producto(serie)
    if m:
        a, b, c, d = st.columns(4)
        a.metric("Último precio", f"{m['ultimo']:.3f} €/{m['unidad']}")
        b.metric("Variación 30 días", "—" if m["v30"] is None else f"{m['v30']:+.1f} %")
        c.metric("Variación 90 días", "—" if m["v90"] is None else f"{m['v90']:+.1f} %")
        d.metric("Último proveedor", m["proveedor"])
        marcas = alertas[(alertas["producto_id"] == pid) & alertas["nivel"].isin(["aviso", "critico", "sospechoso"])
                         & (alertas["fecha"] >= serie["fecha"].min())]
        serie = serie.assign(tipo=serie["oferta"].map({True: "oferta o prueba", False: "compra"}))
        base = alt.Chart(serie).encode(x=alt.X("fecha:T", title=None, axis=alt.Axis(format="%m/%y")),
                                       y=alt.Y("precio:Q", title=f"€/{m['unidad']}", scale=alt.Scale(zero=False)),
                                       color=alt.Color("proveedor:N", title=None))
        lineas = base.mark_line() + base.mark_point(filled=True, size=40).encode(
            shape=alt.Shape("tipo:N", title=None), tooltip=["fecha:T", "proveedor", "precio", "tipo", "numero"])
        if not marcas.empty:
            lineas += alt.Chart(marcas).mark_point(shape="triangle-up", size=140, color="#c0392b",
                                                   filled=True).encode(x="fecha:T", y="precio_nuevo:Q",
                                                                       tooltip=["fecha:T", "nivel", "mensaje"])
        st.altair_chart(lineas, use_container_width=True)
        st.caption("Triángulos rojos: alertas. Formas distintas: compras normales y precios de oferta o prueba.")
        columnas = ["fecha", "proveedor", "precio", "tipo"] + ([] if datos.simulado else ["numero", "foto_url"])
        tabla = serie[columnas].sort_values("fecha", ascending=False)
        st.dataframe(tabla, hide_index=True, use_container_width=True, column_config={
            "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY"),
            "precio": st.column_config.NumberColumn(f"€/{m['unidad']}", format="%.4f"),
            "numero": "Documento",
            "foto_url": st.column_config.LinkColumn("Foto original", display_text="Abrir foto")})
    st.download_button("Descargar todas las compras (CSV para hoja de cálculo)", pantalla.csv_compras(compras),
                       file_name="precios_ficticios.csv" if datos.simulado else "precios.csv", mime="text/csv")

# --- comparar ---------------------------------------------------------------------------
with tab_comparar:
    st.caption("Último precio de cada proveedor por kg, l o unidad, sin IVA y con el descuento aplicado, de "
               "las compras de los últimos 60 días.")
    solo_varios = st.toggle("Solo productos con más de un proveedor", value=True)
    comp = pantalla.comparativa(compras)
    if datos.simulado:
        comp = comp.drop(columns="foto_url")
    if solo_varios:
        comp = comp[comp.groupby("producto")["proveedor"].transform("nunique") > 1]
    if comp.empty:
        st.info("No hay productos con más de un proveedor en este periodo.")
    else:
        st.dataframe(comp, hide_index=True, use_container_width=True, column_config={
            "producto": "Producto", "unidad": "Unidad", "proveedor": "Proveedor",
            "precio": st.column_config.NumberColumn("Precio", format="%.3f"),
            "vs_mas_barato": st.column_config.NumberColumn("Frente al más barato", format="%+.1f %%"),
            "tendencia": st.column_config.LineChartColumn("Tendencia (últimas compras)"),
            "compras": "Compras", "ultima_compra": st.column_config.DateColumn("Última", format="DD/MM/YYYY"),
            "foto_url": st.column_config.LinkColumn("Foto", display_text="Abrir")})
    st.caption("Para saber si otro proveedor sale mejor, pídele precio en la pestaña **Pedir precio**.")

# --- pedir precio -----------------------------------------------------------------------
with tab_pedir:
    if tab_pedir.open:          # las demás pestañas no la necesitan, y leerla cuesta un viaje a la base
        pestana(datos, reales.clear)
