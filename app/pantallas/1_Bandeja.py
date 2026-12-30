"""Bandeja de aprobación: revisar, corregir y aprobar lo que se leyó."""

from pathlib import Path

import barra
import lista_avisos
import pandas as pd
import quieta
import separador
import streamlit as st
import visor
from comun import (
    almacen_nube,
    boton_con_bloqueo,
    conexion,
    configurar,
    esta_ocupado,
    lector,
    liberar,
    parte_redibujada,
    titulo,
)

from comanda.captura import enlaces, etiquetas, imagen, repositorio, servicio
from comanda.captura.formulario import COLUMNAS_LINEA, fecha_iso, filas_desde_db, imposibles, lineas_desde_filas
from comanda.captura.validacion import (
    TIPOS,
    TIPOS_NO_COMPRA,
    Aviso,
    avisos_duplicado,
    comprobaciones,
    hay_errores,
    validar,
)
from comanda.modelos import DocumentoLeido
from comanda.precios import bandeja as emp
from comanda.precios import repositorio as precios
from comanda.textos import literal

configurar("Bandeja", ancho=True)
if st.session_state.pop("_arriba", False):
    # Al pasar a otro documento, la pantalla vuelve arriba. El número de pasada hace que se ejecute cada vez.
    st.html(f"""<script>/* {st.session_state["_pasada"]} */
    const subir = () => document.querySelector('[data-testid="stMain"]')?.scrollTo({{top: 0}});
    subir(); setTimeout(subir, 300);</script>""", unsafe_allow_javascript=True)
# En pantalla ancha, la foto se queda a la vista a la izquierda mientras se revisa a la derecha.
separador.estilo()
barra.estilo()
cabecera_titulo, cabecera_paso = st.columns([2, 3], vertical_alignment="bottom")
with cabecera_titulo:
    titulo("Bandeja")
if "_mensaje" in st.session_state:
    st.toast(st.session_state.pop("_mensaje"))
if "_error" in st.session_state:
    st.error(st.session_state.pop("_error"))

NUEVO = "➕ Proveedor nuevo"

with conexion() as conn:
    pendientes = repositorio.pendientes(conn)
    proveedores = repositorio.listar_proveedores(conn)



def mostrar_archivados() -> None:
    """Presupuestos y otros documentos guardados aparte; se pueden devolver a la bandeja."""
    with conexion() as conn:
        archivados = repositorio.archivados(conn)
    if not archivados:
        return
    with st.expander(f"Archivados ({len(archivados)})"):
        st.caption("No cuentan como compra: no entran en costes ni en precios.")
        for a in archivados:
            c1, c2 = st.columns([3, 2])
            c1.write(literal(f"{TIPOS.get(a['tipo'], 'Otro')} · {a['proveedor'] or a['proveedor_leido'] or '?'} · "
                             f"{a['numero'] or 'sin número'} · subido el {a['creado_en']:%d/%m}"))
            if c2.button("Devolver a la bandeja", key=f"devolver_{a['id']}"):
                with conexion() as conn:
                    repositorio.devolver_a_la_bandeja(conn, a["id"])
                st.rerun()


if not pendientes:
    st.info("No hay nada pendiente. Haz una foto en **Subir**.")
    mostrar_archivados()
    st.stop()


por_id = {p["id"]: p for p in pendientes}
nombres_lista = etiquetas.distintas(pendientes)
ids = list(por_id)
# El documento elegido va en la sesión, para poder pasar al anterior, al siguiente o al que toque tras decidir.
if "_ir_a" in st.session_state:
    st.session_state["_documento"] = st.session_state.pop("_ir_a")
if st.session_state.get("_documento") not in por_id:
    st.session_state.pop("_documento", None)
elegido = st.selectbox("Documento", ids, format_func=nombres_lista.get, key="_documento")
posicion = ids.index(elegido)
with cabecera_paso:
    barra.paso(ids, posicion)
with conexion() as conn:
    d = repositorio.cargar(conn, elegido)

intentos = d["intentos"]
ultimo = intentos[-1] if intentos else {}
k = f"d{elegido}_{len(intentos)}_"  # una relectura renueva el formulario

nube = almacen_nube()
paginas = servicio.asegurar_paginas_locales(d, nube, Path("/tmp/comanda/cache"))
ruta = paginas[0] if paginas else None
izquierda, derecha = st.columns(2, gap="medium")            # el reparto lo pone separador.py
with izquierda, st.container(key="bandeja_foto"):
    with st.expander(f"Foto{'s' if d['paginas'] else ''}", expanded=True):
        if ruta:
            visor.mostrar(str(elegido), [imagen.para_mostrar(p) for p in paginas], 1 + len(d["paginas"]))
            if len(paginas) < 1 + len(d["paginas"]):
                st.warning("Falta alguna página: no está en este equipo ni se pudo bajar de Drive.")
        else:
            st.warning("La foto no está en este equipo ni se pudo bajar de Google Drive.")
        if nube is not None:
            if not servicio.falta_en_nube(d):
                st.caption("☁️ Copia en Google Drive.")
            elif ruta and st.button("Subir a Google Drive", key=k + "subir"):
                with conexion() as conn:
                    ok = servicio.reintentar_subida(conn, elegido, nube)
                st.session_state["_mensaje"] = "Foto subida a Drive." if ok else "No se pudo subir todo a Drive."
                st.rerun()
    # Los guiones van al final: aunque no se ven, ocupan un hueco y bajarían la foto respecto de los avisos.
    separador.tirador()
    quieta.vigilar()


@st.fragment
def revisar() -> None:
    """Los campos, los avisos y las decisiones. Al corregir algo se redibuja solo esto, sin volver a la foto."""
    parte_redibujada()
    hueco_avisos = st.container()
    if ultimo:
        if ultimo.get("error"):
            st.error(f"La última lectura falló: {literal(ultimo['error'])}")
        else:
            st.caption(f"Leído con {ultimo['modelo']} en {float(ultimo['segundos'])} s · "
                       f"{float(ultimo['coste_usd']):.4f} $")

    # --- cabecera ---------------------------------------------------------------------------
    CLAVES_TIPO = list(TIPOS)  # F, A, P, O
    tipo = st.radio("Tipo", CLAVES_TIPO, index=CLAVES_TIPO.index(d["tipo"]) if d["tipo"] in TIPOS else 0,
                    format_func=TIPOS.get, horizontal=True, key=k + "tipo")
    if tipo in TIPOS_NO_COMPRA:
        st.warning("Este documento no cuenta como compra: no entra en costes ni en precios. "
                   "Si en realidad es una factura o un albarán, cámbialo arriba.")

    nombres = [p["nombre"] for p in proveedores] + [NUEVO]
    # Se emparejó al leer. Si el proveedor se dio de alta después (al aprobar otro documento suyo), se busca ahora.
    suyo = d["proveedor_id"] or repositorio.emparejar_proveedor(proveedores, d["proveedor_leido"], d["cif_leido"])
    actual = next((i for i, p in enumerate(proveedores) if p["id"] == suyo), len(proveedores))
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


    # --- líneas -----------------------------------------------------------------------------
    st.subheader("Líneas")
    with conexion() as conn:
        productos_db, alias_db, categorias_db = precios.productos(conn), precios.alias(conn), precios.categorias(conn)
    tabla = pd.DataFrame(emp.preparar_filas(filas_desde_db(d["lineas"]), prov_id, alias_db, productos_db),
                         columns=COLUMNAS_LINEA + emp.COLUMNAS_EMPAREJADO)
    st.caption("Producto y factor: con qué producto de tu lista se corresponde cada línea y cuántos kg, l o "
               "unidades trae lo que compras (una caja de 6 botellas de 1 l: factor 6). Se sugieren por lo que ya "
               "confirmaste; así sale el precio por kg, l o unidad en el seguimiento de precios.")
    editada = st.data_editor(
        tabla, num_rows="dynamic", use_container_width=True, key=f"{k}lineas{prov_id}",
        column_config={
            "descripcion": st.column_config.TextColumn("Descripción", required=True, width=170),
            "cantidad": st.column_config.NumberColumn("Cant.", format="%.3f", width=65),
            "unidad": st.column_config.TextColumn("Ud.", width=45),
            "precio_unitario": st.column_config.NumberColumn("Precio", format="%.4f", width=75),
            "descuento_pct": st.column_config.NumberColumn("Dto %", format="%.2f", width=60),
            "iva_pct": st.column_config.NumberColumn("IVA %", format="%.1f", width=60),
            "importe": st.column_config.NumberColumn("Importe", format="%.2f", width=70),
            "albaran_numero": st.column_config.TextColumn("Albarán"),
            "producto": st.column_config.SelectboxColumn(
                "Producto", options=[p.nombre for p in productos_db] + [emp.NUEVO_PRODUCTO]),
            "factor": st.column_config.NumberColumn("Factor", format="%.4f", min_value=0.0),
            "oferta": st.column_config.CheckboxColumn("Oferta", help="Marca un precio de oferta o de prueba: "
                                                      "las subidas posteriores avisan y lo indican."),
        })
    filas_editadas = editada.to_dict("records")

    # Productos nuevos: se crean al aprobar, con los datos que se piden aquí.
    nuevos: dict[int, tuple[str, str, str]] = {}
    for n, fila in enumerate(emp.filas_utiles(filas_editadas), start=1):
        if fila.get("producto") == emp.NUEVO_PRODUCTO:
            with st.container(border=True):
                st.markdown(f"**Producto nuevo (línea {n}): {literal(str(fila.get('descripcion')))}**")
                c1, c2, c3 = st.columns(3)
                nombre_p = c1.text_input("Nombre", str(fila.get("descripcion") or "").title(), key=f"{k}pn{n}")
                categoria_p = c2.text_input("Categoría", (categorias_db or ["sin categoría"])[0], key=f"{k}pc{n}",
                                            help="Existentes: " + (", ".join(categorias_db) or "ninguna todavía"))
                base_p = c3.selectbox("Unidad base", list(precios.UNIDADES_BASE), key=f"{k}pb{n}",
                                      help="kg para lo que se pesa, l para líquidos, ud para lo que se cuenta.")
                nuevos[n] = (nombre_p, categoria_p or "sin categoría", base_p)

    # --- totales ----------------------------------------------------------------------------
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

    # --- albarán y factura ---------------------------------------------------------------------
    def enlace(lineas_doc: list) -> tuple[list[int], int | None, list, list[Aviso]]:
        """Lo que la persona enlaza: (albaranes de esta factura, factura de este albarán), lo ofrecido y los avisos."""
        filas = [ln.model_dump() for ln in lineas_doc]
        clave_ = f"{k}enlace{prov_id}_{fecha}_"
        with conexion() as conn:
            buscar = repositorio.albaranes_sueltos if tipo == "F" else repositorio.facturas_posibles
            otros = buscar(conn, prov_id, fecha)
        nombre = {o["id"]: f"{o['numero']} · {o['fecha']:%d/%m/%Y}" for o in otros}
        if tipo == "F":
            citados = enlaces.referencias((d["propuesta"] or {}).get("albaranes_referenciados", []), filas)
            suyos = enlaces.proponer(fecha, citados, filas, otros) if otros else []
            listos = [o["id"] for o in otros if o["estado"] == "validado"]
            espera = [Aviso("aviso", "albaranes", f"El albarán {nombre[i]} parece de esta factura y sigue "
                            "pendiente. Cuando lo apruebes, enlázalo con ella para que no cuente dos veces.")
                      for i in suyos if i not in listos]
            if not listos:
                return [], None, otros, espera
            previos = [i for i in suyos if i in listos]
            return st.multiselect(
                "Albaranes que ya incluye esta factura", listos, default=previos, format_func=nombre.get,
                key=f"{clave_}{previos}", placeholder="Elige los albaranes",
                help="Lo que trae un albarán enlazado ya está contado: la factura no lo vuelve a sumar en compras "
                     "ni en precios."), None, otros, espera
        if not otros:
            return [], None, [], []
        este = {"id": elegido, "numero": numero, "fecha": fecha, "lineas": filas}
        probable = next((f["id"] for f in otros if enlaces.incluye(f, este)), None)
        opciones = [None, *nombre]
        return [], st.selectbox(
            "Factura que ya incluye este albarán", opciones, index=opciones.index(probable),
            format_func=lambda i: "Ninguna" if i is None else nombre[i], key=f"{clave_}{probable}",
            help="Si la factura ya está aprobada, enlázala: así la misma mercancía no cuenta dos veces."), otros, []


    # --- avisos ------------------------------------------------------------------------------
    lineas, avisos = lineas_desde_filas(filas_editadas)
    albaranes_suyos, factura_suya, enlazables, avisos_enlace = (
        enlace(lineas) if tipo in ("F", "A") and prov_id is not None and fecha else ([], None, [], []))
    avisos += avisos_enlace
    emparejados, avisos_emp = emp.emparejamientos(filas_editadas, prov_id, alias_db, productos_db,
                                                  {n: -1 for n in nuevos})  # -1: aún sin crear
    avisos += avisos_emp
    final = DocumentoLeido(
        tipo=tipo, proveedor_nombre=nombre_nuevo or "", proveedor_cif=cif_nuevo or None, numero=numero,
        fecha=fecha_iso(fecha), fecha_vencimiento=fecha_iso(vencimiento) or None, base_imponible=base,
        total_iva=iva, total=total, albaranes_referenciados=(d["propuesta"] or {}).get("albaranes_referenciados", []),
        lineas=lineas)
    avisos += imposibles("cabecera", {"Base imponible": (base, final.base_imponible), "IVA": (iva, final.total_iva),
                                      "Total": (total, final.total)})
    avisos += validar(final, proveedor_conocido=bool(nombre_nuevo and nombre_nuevo.strip()))
    with conexion() as conn:
        if tipo in ("F", "A"):
            avisos += avisos_duplicado(final, repositorio.candidatos_duplicado(conn, prov_id, tipo, elegido))
            if prov_id is not None and fecha:
                avisos += emp.avisos_de_alerta(precios.alertas_previas(
                    conn, elegido, prov_id, fecha, emp.precios_base(filas_editadas, emparejados)))
        for rep in repositorio.misma_foto(conn, d["foto_sha256"], elegido):
            otro = etiquetas.nombre(repositorio.cargar(conn, rep["id"]))
            avisos.append(Aviso("aviso", "cabecera", f"Esta misma foto ya estaba en otro documento: {otro}.", "V6"))

    with hueco_avisos:  # arriba del todo, aunque se calculen después de leer los campos
        lista_avisos.mostrar(avisos, comprobaciones(final))

    # --- decisiones --------------------------------------------------------------------------
    # Cada botón se desactiva al pulsarlo (y los demás mientras tanto): releer puede tardar hasta medio minuto
    # y una segunda pulsación repetiría la acción. La pulsación es de este documento, con lo leído y los avisos que
    # se estaban viendo: si cambian, hay que mirarlo y volver a pulsar.
    ACCIONES = ("aprobar", "archivar", "releer", "rechazar")
    CLAVES = {a: f"{a}_{elegido}" for a in ACCIONES}
    visto = (elegido, d["tipo"], tabla.to_dict("records"), enlazables, [(a.nivel, a.campo, a.mensaje) for a in avisos])
    escrito = (prov_id, cif_nuevo, final.model_dump(), emparejados, nuevos, albaranes_suyos, factura_suya)
    en_curso = any(esta_ocupado(c) for c in CLAVES.values())


    def otra_en_curso(accion: str) -> bool:
        return en_curso and not esta_ocupado(CLAVES[accion])


    este_documento = literal(f"{nombre_nuevo or d['proveedor_leido'] or 'proveedor ?'} · {numero or 'sin número'}")
    YA_TRATADO = f"Ya se había tratado: {este_documento}."


    def siguiente(mensaje: str) -> None:
        """Deja el aviso para la pasada siguiente, que empieza arriba del todo, en el documento que venía después."""
        if mensaje:  # sin mensaje no se ha decidido nada: se sigue en este
            st.session_state["_mensaje"] = mensaje
            otros = ids[posicion + 1:] or ids[:posicion]
            if otros:
                st.session_state["_ir_a"] = otros[0]
        st.session_state["_arriba"] = True


    def mover_foto_a_drive() -> str:
        """Mueve la foto a su carpeta definitiva. Devuelve un texto de aviso si no se pudo."""
        if nube is None or not d["foto_drive_id"]:
            return ""
        try:
            with conexion() as conn:
                servicio.archivar_en_nube(conn, elegido, nube)
        except Exception:  # noqa: BLE001 - la decisión ya está guardada; la foto queda en «entrada»
            return " No se pudo mover la foto a su carpeta de Drive."
        return ""


    archivar_ahora = aprobar_ahora = False
    with st.container(key="acciones"), st.container(horizontal=True):
        if tipo in TIPOS_NO_COMPRA:
            archivar_ahora = boton_con_bloqueo(
                "Archivar (no cuenta como compra)", CLAVES["archivar"], disabled=otra_en_curso("archivar"),
                visto=visto, escrito=escrito, type="primary", width="stretch")
        else:
            aprobar_ahora = boton_con_bloqueo(
                "Aprobar y pasar al siguiente", CLAVES["aprobar"], visto=visto, escrito=escrito,
                disabled=hay_errores(avisos) or otra_en_curso("aprobar"), type="primary", width="stretch")
        releer_ahora = boton_con_bloqueo("Releer con Sonnet", CLAVES["releer"], disabled=otra_en_curso("releer"))
        rechazar_ahora = boton_con_bloqueo("Rechazar", CLAVES["rechazar"], disabled=otra_en_curso("rechazar"))

    if archivar_ahora:
        try:
            with conexion() as conn:
                repositorio.archivar(conn, elegido, final, prov_id)
            mensaje = f"Archivado: {este_documento}." + mover_foto_a_drive()
        except repositorio.DocumentoYaTratado:
            mensaje = YA_TRATADO
        finally:
            liberar(CLAVES["archivar"])
        siguiente(mensaje)
        st.rerun()
    if aprobar_ahora:
        mensaje = ""
        try:
            with conexion() as conn:
                pid = prov_id if prov_id is not None else repositorio.crear_proveedor(conn, nombre_nuevo, cif_nuevo)
                ids_nuevos = {n: precios.crear_producto(conn, *datos) for n, datos in nuevos.items()}
                emparejados_ok, _ = emp.emparejamientos(filas_editadas, pid, alias_db, productos_db, ids_nuevos)
                cambios = repositorio.aprobar(conn, elegido, final, pid, emparejamientos=emparejados_ok,
                                             albaranes=albaranes_suyos, factura_id=factura_suya)
            mensaje = (f"Aprobado: {este_documento}, "
                       + (f"con {len(cambios)} corrección(es)." if cambios else "sin cambios.") + mover_foto_a_drive())
        except repositorio.DocumentoYaTratado:
            mensaje = YA_TRATADO
        except (repositorio.DocumentoDuplicado, repositorio.EnlaceNoPosible) as exc:
            st.session_state["_error"] = str(exc)  # se muestra tras recargar, con el botón ya libre
        finally:
            liberar(CLAVES["aprobar"])
        siguiente(mensaje)
        st.rerun()
    if releer_ahora:
        try:
            with st.spinner("Leyendo con Sonnet… puede tardar hasta medio minuto."), conexion() as conn:
                res = servicio.releer(conn, elegido, lector(), "sonnet", almacen_nube=nube)
            st.session_state["_mensaje"] = ("Relectura terminada." if not res.error
                                            else f"La relectura falló: {res.error}")
        finally:
            liberar(CLAVES["releer"])
        st.rerun()
    if rechazar_ahora:
        try:
            with conexion() as conn:
                repositorio.rechazar(conn, elegido)
            siguiente(f"Rechazado: {este_documento}.")
        except repositorio.DocumentoYaTratado:
            siguiente(YA_TRATADO)
        finally:
            liberar(CLAVES["rechazar"])
        st.rerun()


with derecha, st.container(key="bandeja_campos"):
    revisar()

mostrar_archivados()
