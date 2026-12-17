"""Bandeja de aprobación: revisar, corregir y aprobar lo que se leyó."""

from pathlib import Path

import pandas as pd
import streamlit as st
from comun import almacen_nube, conexion, configurar, lector

from comanda.captura import repositorio, servicio
from comanda.captura.formulario import COLUMNAS_LINEA, fecha_iso, filas_desde_db, lineas_desde_filas
from comanda.captura.validacion import Aviso, hay_errores, validar
from comanda.modelos import DocumentoLeido

configurar("Bandeja")
st.title("Bandeja")
if "_mensaje" in st.session_state:
    st.toast(st.session_state.pop("_mensaje"))

NUEVO = "➕ Proveedor nuevo"

with conexion() as conn:
    pendientes = repositorio.pendientes(conn)
    proveedores = repositorio.listar_proveedores(conn)

if not pendientes:
    st.info("No hay nada pendiente. Haz una foto en **Capturar**.")
    st.stop()


def etiqueta(p: dict) -> str:
    quien = p["proveedor"] or p["proveedor_leido"] or "proveedor ?"
    return f"#{p['id']} · {quien} · {p['numero'] or 'sin número'}" + ("  ⚠️ sin leer" if p["error_lectura"] else "")


por_id = {p["id"]: p for p in pendientes}
elegido = st.selectbox("Documento", list(por_id), format_func=lambda i: etiqueta(por_id[i]))
with conexion() as conn:
    d = repositorio.cargar(conn, elegido)

intentos = (d["lectura"] or {}).get("intentos", [])
ultimo = intentos[-1] if intentos else {}
k = f"d{elegido}_{len(intentos)}_"  # una relectura renueva el formulario

nube = almacen_nube()
ruta = servicio.asegurar_foto_local(d, nube, Path("/tmp/comanda/cache"))
with st.expander("Foto", expanded=True):
    if ruta:
        st.image(str(ruta), use_container_width=True)
    else:
        st.warning("La foto no está en este equipo ni se pudo bajar de Google Drive.")
    if nube is not None:
        if d["foto_drive_id"]:
            st.caption("☁️ Copia en Google Drive.")
        elif ruta and st.button("Subir a Google Drive", key=k + "subir"):
            with conexion() as conn:
                ok = servicio.reintentar_subida(conn, elegido, nube)
            st.session_state["_mensaje"] = "Foto subida a Drive." if ok else "No se pudo subir a Drive."
            st.rerun()

if ultimo:
    if ultimo.get("error"):
        st.error(f"La última lectura falló: {ultimo['error']}")
    else:
        st.caption(f"Leído con {ultimo['modelo']} en {ultimo['segundos']} s · {ultimo['coste_usd']:.4f} $")

# --- cabecera ---------------------------------------------------------------------------
tipo_txt = st.radio("Tipo", ["Factura", "Albarán"], index=1 if d["tipo"] == "A" else 0,
                    horizontal=True, key=k + "tipo")
tipo = "F" if tipo_txt == "Factura" else "A"

nombres = [p["nombre"] for p in proveedores] + [NUEVO]
actual = next((i for i, p in enumerate(proveedores) if p["id"] == d["proveedor_id"]), len(proveedores))
prov_sel = st.selectbox("Proveedor", nombres, index=actual, key=k + "prov")
prov_id = next((p["id"] for p in proveedores if p["nombre"] == prov_sel), None)
if prov_sel == NUEVO:
    c1, c2 = st.columns(2)
    nombre_nuevo = c1.text_input("Nombre del proveedor", d["proveedor_leido"] or "", key=k + "pnom")
    cif_nuevo = c2.text_input("CIF", d["cif_leido"] or "", key=k + "pcif")
else:
    nombre_nuevo, cif_nuevo = prov_sel, next(p["cif"] for p in proveedores if p["nombre"] == prov_sel)

c1, c2 = st.columns(2)
numero = c1.text_input("Número", d["numero"] or "", key=k + "num")
fecha = c2.date_input("Fecha", d["fecha"], format="DD/MM/YYYY", key=k + "fecha")
vencimiento = None
if tipo == "F":
    vencimiento = st.date_input("Vencimiento", d["fecha_vencimiento"], format="DD/MM/YYYY", key=k + "venc")


def importe(etiqueta_: str, valor, clave_: str):
    return st.number_input(etiqueta_, value=float(valor) if valor is not None else None,
                           step=0.01, format="%.2f", key=k + clave_)


c1, c2, c3 = st.columns(3)
with c1:
    base = importe("Base imponible", d["base_imponible"], "base")
with c2:
    iva = importe("IVA", d["total_iva"], "iva")
with c3:
    total = importe("Total", d["total"], "total")

# --- líneas -----------------------------------------------------------------------------
st.subheader("Líneas")
tabla = pd.DataFrame(filas_desde_db(d["lineas"]), columns=COLUMNAS_LINEA)
editada = st.data_editor(
    tabla, num_rows="dynamic", use_container_width=True, key=k + "lineas",
    column_config={
        "descripcion": st.column_config.TextColumn("Descripción", required=True),
        "cantidad": st.column_config.NumberColumn("Cant.", format="%.3f"),
        "unidad": st.column_config.TextColumn("Ud."),
        "precio_unitario": st.column_config.NumberColumn("Precio", format="%.4f"),
        "descuento_pct": st.column_config.NumberColumn("Dto %", format="%.2f"),
        "iva_pct": st.column_config.NumberColumn("IVA %", format="%.1f"),
        "importe": st.column_config.NumberColumn("Importe", format="%.2f"),
        "albaran_numero": st.column_config.TextColumn("Albarán"),
    })

# --- avisos ------------------------------------------------------------------------------
lineas, avisos = lineas_desde_filas(editada.to_dict("records"))
final = DocumentoLeido(
    tipo=tipo, proveedor_nombre=nombre_nuevo or "", proveedor_cif=cif_nuevo or None, numero=numero,
    fecha=fecha_iso(fecha), fecha_vencimiento=fecha_iso(vencimiento) or None, base_imponible=base,
    total_iva=iva, total=total, albaranes_referenciados=(d["propuesta"] or {}).get("albaranes_referenciados", []),
    lineas=lineas)
avisos += validar(final, proveedor_conocido=bool(nombre_nuevo and nombre_nuevo.strip()))
with conexion() as conn:
    for dup in repositorio.duplicados(conn, prov_id, tipo, numero, elegido):
        txt = "ya validado" if dup["estado"] == "validado" else "pendiente en la bandeja"
        avisos.append(Aviso("error" if dup["estado"] == "validado" else "aviso", "cabecera",
                            f"Ya existe esta {tipo} {numero} de este proveedor (#{dup['id']}, {txt})."))
    for rep in repositorio.misma_foto(conn, d["foto_sha256"], elegido):
        avisos.append(Aviso("aviso", "cabecera", f"Esta misma foto ya estaba en el documento #{rep['id']}."))

for a in avisos:
    (st.error if a.nivel == "error" else st.warning)(f"**{a.campo.capitalize()}**: {a.mensaje}")
if not avisos:
    st.success("Todo cuadra.")

# --- decisiones --------------------------------------------------------------------------
if st.button("✅ Aprobar", type="primary", disabled=hay_errores(avisos), use_container_width=True):
    try:
        with conexion() as conn:
            pid = prov_id if prov_id is not None else repositorio.crear_proveedor(conn, nombre_nuevo, cif_nuevo)
            cambios = repositorio.aprobar(conn, elegido, final, pid)
        mensaje = (f"Documento #{elegido} aprobado"
                   + (f" con {len(cambios)} corrección(es)." if cambios else " sin cambios."))
        if nube is not None and d["foto_drive_id"]:
            try:
                with conexion() as conn:
                    servicio.archivar_en_nube(conn, elegido, nube)
            except Exception:  # noqa: BLE001 - la aprobación ya está hecha; la foto queda en «entrada»
                mensaje += " No se pudo mover la foto a su carpeta de Drive."
        st.session_state["_mensaje"] = mensaje
        st.rerun()
    except repositorio.DocumentoDuplicado as exc:
        st.error(str(exc))

c1, c2 = st.columns(2)
if c1.button("🔁 Releer con Sonnet", use_container_width=True):
    with st.spinner("Leyendo con Sonnet…"), conexion() as conn:
        res = servicio.releer(conn, elegido, lector(), "sonnet", almacen_nube=nube)
    st.session_state["_mensaje"] = "Relectura terminada." if not res.error else f"La relectura falló: {res.error}"
    st.rerun()
if c2.button("🗑️ Rechazar", use_container_width=True):
    with conexion() as conn:
        repositorio.rechazar(conn, elegido)
    st.session_state["_mensaje"] = f"Documento #{elegido} rechazado."
    st.rerun()

