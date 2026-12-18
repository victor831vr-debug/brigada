"""Métricas: cuánto tarda y cuesta leer, cuánto falla y qué se corrige."""

import pandas as pd
import streamlit as st
from comun import conexion, configurar

from comanda.captura import metricas

configurar("Métricas")
st.title("Métricas")

PERIODOS = {"7 días": 7, "30 días": 30, "90 días": 90, "Todo": None}
c1, c2 = st.columns(2)
periodo = c1.selectbox("Periodo", list(PERIODOS), index=1)
con_demo = c2.toggle("Incluir modo demo", value=False)
desde = metricas.desde_hace(PERIODOS[periodo])

with conexion() as conn:
    r = metricas.resumen(conn, desde, con_demo)
    modelos = metricas.por_modelo(conn, desde, con_demo)
    dias = metricas.por_dia(conn, desde, con_demo)
    corr = metricas.correcciones(conn, desde)
    lentas = metricas.mas_lentas(conn, desde, con_demo)

if not r["lecturas"]:
    st.info("Todavía no hay lecturas en este periodo. Haz una foto en **Capturar**."
            + ("" if con_demo else " Las del modo demo no cuentan salvo que actives «Incluir modo demo»."))
    st.stop()

a, b = st.columns(2)
a.metric("Documentos leídos", r["documentos"])
b.metric("Gasto en lectura", f"{r['coste_total']:.4f} $")
a, b = st.columns(2)
a.metric("Lecturas fallidas", f"{r['fallos']} de {r['lecturas']}")
b.metric("Relecturas con otro modelo", r["relecturas"])
if r["no_compras"]:
    st.caption(f"{r['no_compras']} documento(s) detectado(s) como presupuesto u otro: no cuentan como compra.")

st.subheader("Por modelo")
st.dataframe(pd.DataFrame(modelos).rename(columns={
    "modelo": "Modelo", "lecturas": "Lecturas", "fallos": "Fallos", "segundos_media": "Segundos (media)",
    "segundos_p95": "Segundos (p95)", "coste_medio": "$ por lectura", "coste_total": "$ total",
    "tokens_entrada_medio": "Tokens entrada", "tokens_salida_medio": "Tokens salida",
    "tokens_salida_por_s": "Tokens salida/s"}),
    hide_index=True, use_container_width=True)

st.subheader("Lecturas más lentas")
st.caption("El tiempo lo marcan sobre todo los tokens de salida: un documento largo tarda más.")
st.dataframe(pd.DataFrame(lentas).rename(columns={
    "documento_id": "Documento", "modelo": "Modelo", "segundos": "Segundos", "tokens_salida": "Tokens salida",
    "lineas": "Líneas", "creado_en": "Cuándo"}), hide_index=True, use_container_width=True)

st.subheader("Por día")
df = pd.DataFrame(dias).rename(columns={"dia": "Día", "lecturas": "Lecturas",
                                        "segundos_media": "Segundos (media)", "coste": "$"})
st.dataframe(df, hide_index=True, use_container_width=True)
if len(df) > 1:
    st.bar_chart(df.set_index("Día")["$"].astype(float), y_label="$ por día")

st.subheader("Qué se corrige")
if not corr["aprobados"]:
    st.caption("Aún no hay documentos aprobados en este periodo.")
else:
    st.write(f"De **{corr['aprobados']}** documentos aprobados, **{corr['con_correcciones']}** "
             f"({corr['con_correcciones'] / corr['aprobados']:.0%}) necesitaron alguna corrección.")
    if corr["campos"]:
        st.dataframe(pd.DataFrame(corr["campos"], columns=["Campo", "Veces corregido"]),
                     hide_index=True, use_container_width=True)
