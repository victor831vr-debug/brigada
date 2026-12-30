"""Métricas (dentro de Ajustes): cuánto tarda y cuesta leer, cuánto falla y qué se corrige."""

import pandas as pd
import streamlit as st
from comun import conexion

from comanda.captura import metricas

PERIODOS = {"7 días": 7, "30 días": 30, "90 días": 90, "Todo": None}


def tablas(grupos: dict, nombre_columna: str) -> None:
    """Resumen y detalle por campo de cada grupo (una lectura o un modelo)."""
    filas = [{nombre_columna: k, "Documentos": m["documentos"],
              "Campos acertados": f"{m['campos_ok']} de {m['campos_total']}",
              "Acierto": m["campos_ok"] / m["campos_total"] if m["campos_total"] else None,
              "Documentos sin ningún fallo": f"{m['perfectos']} de {m['documentos']}",
              "Líneas inventadas": m["lineas_inventadas"]} for k, m in grupos.items()]
    st.dataframe(pd.DataFrame(filas), hide_index=True, use_container_width=True,
                 column_config={"Acierto": st.column_config.ProgressColumn(format="percent", min_value=0,
                                                                         max_value=1),
                                # Rótulos cortos: con los largos no se leían enteros.
                                "Documentos": st.column_config.NumberColumn("Docs.", help="Documentos."),
                                "Documentos sin ningún fallo": st.column_config.TextColumn(
                                    "Sin fallos", help="Documentos sin ningún campo que corregir."),
                                "Líneas inventadas": st.column_config.NumberColumn(
                                    "Inventadas", help="Líneas leídas que no estaban en el documento.")})
    campos = sorted({c for m in grupos.values() for c in m["por_campo"]})
    tabla = pd.DataFrame({"Campo": campos})
    for k, m in grupos.items():
        tabla[k] = [m["por_campo"][c][0] / m["por_campo"][c][1] if c in m["por_campo"] else None for c in campos]
    st.dataframe(tabla.sort_values(list(grupos)[0]), hide_index=True, use_container_width=True,
                 column_config={k: st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)
                                for k in grupos})


def mostrar() -> None:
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
        acierto = metricas.acierto_primera_y_ultima(conn, desde, con_demo)
        comparacion = metricas.acierto_por_campo(conn, desde, con_demo)

    if not r["lecturas"]:
        st.info("Todavía no hay lecturas en este periodo. Haz una foto en **Subir**."
                + ("" if con_demo else " Las del modo demo no cuentan salvo que actives «Incluir modo demo»."))
        return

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

    st.subheader("Acierto por campo")
    st.caption("Cada campo leído se compara con lo que dejaste al aprobar el documento (tras tus correcciones). "
               "Si no corriges algo que estaba mal, cuenta como acierto: revisa con el papel delante. "
               "La primera lectura es lo que salió al subir el documento; la última incluye las relecturas.")
    if not acierto["documentos"]:
        st.caption("Todavía no hay documentos aprobados con su lectura guardada (las lecturas anteriores a esta "
                   "versión no la guardaron).")
    else:
        st.write(f"Documentos aprobados con lectura: **{acierto['documentos']}**.")
        tablas(acierto["lecturas"], "Lectura")

    st.subheader("Comparación de modelos")
    if len(comparacion["modelos"]) > 1:
        st.caption(f"Solo los **{comparacion['documentos_comparados']}** documentos que han leído todos los modelos.")
        tablas(comparacion["modelos"], "Modelo")
    else:
        st.info("Para comparar modelos hacen falta documentos leídos por los dos: "
                "`python -m comanda.captura.comparar_modelos --modelo sonnet` (en el Codespace).")
