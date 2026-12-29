"""Pantalla Subir: foto de una factura o albarán -> lectura -> bandeja."""

import tempfile
from pathlib import Path

import streamlit as st
from comun import (
    APARTADOS,
    almacen_local,
    almacen_nube,
    aviso_drive,
    boton_con_bloqueo,
    conexion,
    configurar,
    esta_ocupado,
    lector,
    liberar,
    titulo,
)

from comanda.captura import imagen, repositorio, servicio
from comanda.textos import literal

configurar("Subir")

titulo("Subir")
st.caption("Haz la foto del albarán o la factura. Se lee y queda en la bandeja para que la revises: "
           "hasta que la apruebes no cuenta en ningún coste.")

aviso_drive()
nube = almacen_nube()

clave = st.session_state.setdefault("_clave_subida", 0)
ocupado = esta_ocupado("leer")
fotos = st.file_uploader(
    "Foto o PDF del documento", type=["jpg", "jpeg", "png", "webp", "pdf"], accept_multiple_files=True,
    key=f"fotos_{clave}", disabled=ocupado,
    help="En el móvil, elige «Hacer foto» o «Cámara». Un PDF de varias páginas es un solo documento.")
juntar = len(fotos) > 1 and st.toggle(
    "Todas son páginas de un mismo documento", value=False, disabled=ocupado,
    help="Actívalo si has subido varias fotos de una factura de más de una página, en orden. "
         "Desactivado, cada foto es un documento distinto.")

with st.expander("Opciones"):
    modelo = st.radio("Modelo de lectura", ["haiku", "sonnet"], horizontal=True, disabled=ocupado,
                      help="Haiku es unas 19 veces más barato. Si lee mal, relee con Sonnet desde la bandeja. "
                           "Los documentos de varias páginas se leen siempre con Sonnet.")

zona_carga = st.container()  # el indicador de carga va encima del botón, a la vista en el móvil

# El botón se desactiva al pulsarlo: leer una foto puede tardar entre 5 y 25 segundos y una segunda
# pulsación subiría el documento por duplicado.
if boton_con_bloqueo("Leyendo… no cierres ni vuelvas a pulsar" if ocupado else "Leer y enviar a la bandeja",
                     "leer", escrito=([f.file_id for f in fotos], juntar, modelo), disabled=not fotos,
                     type="primary", use_container_width=True):
    resultados = []
    try:
        with zona_carga, st.spinner(f"Leyendo {len(fotos)} archivo{'s' if len(fotos) != 1 else ''}… "
                                    "puede tardar hasta medio minuto con documentos largos."):
            barra = st.progress(0.0)
            with tempfile.TemporaryDirectory() as tmp, conexion() as conn:
                grupos = []  # cada grupo es un documento: (nombre, páginas en orden)
                for n, foto in enumerate(fotos):
                    ruta = Path(tmp) / f"subida{n}{Path(foto.name).suffix.lower() or '.jpg'}"
                    ruta.write_bytes(foto.getvalue())
                    if ruta.suffix == ".pdf":
                        try:
                            grupos.append((foto.name, imagen.paginas_de_pdf(ruta, Path(tmp) / f"pdf{n}")))
                        except ValueError as exc:
                            st.error(f"**{literal(foto.name)}**: {exc}")
                    else:
                        grupos.append((foto.name, [ruta]))
                if juntar and len(grupos) > 1:
                    grupos = [(f"{grupos[0][0]} (+{len(grupos) - 1})", [r for _, rs in grupos for r in rs])]
                for i, (nombre, paginas) in enumerate(grupos, start=1):
                    doc_id = servicio.registrar_foto(
                        conn, paginas[0] if len(paginas) == 1 else paginas, lector(), almacen_local(), nube, modelo)
                    d = repositorio.cargar(conn, doc_id)
                    repetida = repositorio.misma_foto(conn, d["foto_sha256"], doc_id)
                    etiqueta = nombre + (f" · {len(paginas)} páginas" if len(paginas) > 1 else "")
                    resultados.append((etiqueta, d, repetida))
                    barra.progress(i / len(grupos))
        st.session_state["_resultados"] = resultados
        st.session_state["_clave_subida"] = clave + 1  # vacía el selector de fotos
    finally:
        liberar("leer")
    st.rerun()

for nombre, d, repetida in st.session_state.pop("_resultados", []):
    nombre = literal(nombre)
    intento = {**d["intentos"][-1], "coste_usd": float(d["intentos"][-1]["coste_usd"]),
               "segundos": float(d["intentos"][-1]["segundos"])} if d["intentos"] else {}
    if intento.get("error"):
        st.error(f"**{nombre}**: no se pudo leer ({literal(intento['error'])}). Está en la bandeja para "
                 "rellenarlo a mano o releerlo.")
    else:
        st.success(f"**{nombre}**: {literal(d['proveedor_leido'] or 'proveedor ?')} · "
                   f"{literal(d['numero'] or 'sin número')} · {len(d['lineas'])} líneas "
                   f"({intento.get('coste_usd', 0):.4f} $, {intento.get('segundos', 0):.1f} s)")
    if d["tipo"] in ("P", "O"):
        que = "presupuesto" if d["tipo"] == "P" else "documento que no es una compra"
        st.warning(f"**{nombre}**: parece un {que}. Está en la bandeja, pero no se podrá aprobar como compra: "
                   "revísalo o archívalo.")
    if repetida:
        estado = {"pendiente": "pendiente en la bandeja", "validado": "aprobada", "archivado": "archivada"}
        st.warning(f"**{nombre}**: esta foto ya se había subido (está {estado[repetida[0]['estado']]}).")
    if nube is not None and servicio.falta_en_nube(d):
        st.warning(f"**{nombre}**: no se pudo copiar a Google Drive. Queda la copia local.")

with conexion() as conn:
    n = len(repositorio.pendientes(conn))
st.page_link("pantallas/1_Bandeja.py", label=f"Bandeja: {n} pendiente{'s' if n != 1 else ''}",
             icon=APARTADOS["Bandeja"][1])
st.page_link("pantallas/3_Metricas.py", label="Métricas: tiempos, costes y correcciones", icon=APARTADOS["Métricas"][1])
st.page_link("pantallas/2_Ajustes.py", label="Ajustes: Google Drive", icon=APARTADOS["Ajustes"][1])
