"""La pestaña «Pedir precio» de Precios: el correo, la espera, lo que contesta el proveedor, si compensa y la prueba.

De aquí no sale ningún correo: en la demo se queda en la pantalla y, con datos propios, lo manda la persona.
"""

import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from comun import almacen_local, boton_con_bloqueo, cliente_agente, conexion_propia, liberar

from comanda.captura import imagen
from comanda.compras.mensaje import NOTA_MAXIMA, SALUDO_MAXIMO, EnvioNoPermitido, parece_una_cantidad
from comanda.compras.propuesta import dia_largo, dias
from comanda.compras.situaciones import ClienteGuionado
from comanda.precios.peticion import (
    CONDICIONES,
    CUERPO_MAXIMO,
    LABORABLES_DE_ESPERA,
    Oferta,
    comparar,
    corregido,
    cuenta_de_mas,
    en_unidades,
    euros,
    sugerir_prueba,
)
from comanda.precios.peticiones import PeticionesFicticias, PeticionesReales, se_puede_probar
from comanda.precios.respuesta import ERRORES, RESPUESTA_MAXIMA, Lectura, leer, trae_cuenta_o_enlace
from comanda.precios.respuestas_demo import ejemplos
from comanda.textos import literal

DA_PRECIO, NO_LO_TIENE, NO_LO_DICE = "Da precio", "No lo tiene", "No lo dice"
DECISIONES = {"si": ("Nos lo quedamos", "probado, te lo quedas."),
              "no": ("No nos convence", "probado, no te convence."), "no_llego": ("No llegó", "la prueba no llegó.")}
IMPUESTOS = {"sin": "Sin impuestos", "con": "Incluidos", "no_dice": "No lo dice"}


def proponer_desde_alerta(simulada: bool, alerta_id: int, producto_id: int) -> None:
    """Al pulsar en una alerta: abre la pestaña con ese producto ya elegido."""
    st.session_state["_precios_pestana"] = "Pedir precio"
    st.session_state[f"_pedir_productos_{simulada}"] = [producto_id]
    st.session_state[f"_pedir_alerta_{simulada}"] = (alerta_id, producto_id)


def pestana(datos, al_cambiar) -> None:
    """`al_cambiar`: lo que hay que olvidar de lo ya leído cuando se guarda algo."""
    if datos.simulado:
        fuente = st.session_state.setdefault("_peticiones_demo", None) or PeticionesFicticias(datos)
        st.session_state["_peticiones_demo"] = fuente
    else:
        fuente = PeticionesReales(conexion_propia(), datetime.now(ZoneInfo("Europe/Madrid")).date(), datos)
    pantalla = _Pantalla(fuente, al_cambiar)
    try:
        pantalla.dibujar()
    finally:
        if not fuente.simulada:
            fuente.conn.close()


class _Pantalla:
    def __init__(self, fuente, al_cambiar):
        self.f, self.al_cambiar = fuente, al_cambiar
        # Los números de la demo y los de la base no son los mismos: lo elegido en una no vale en la otra.
        self.elegidos, self.alerta = f"_pedir_productos_{fuente.simulada}", f"_pedir_alerta_{fuente.simulada}"
        self.nuevo = f"_pedir_nuevo_{fuente.simulada}"

    def dibujar(self) -> None:
        if aviso := st.session_state.pop("_pedir_aviso", None):
            st.success(aviso)
        peticiones = self.f.lista()
        abiertas = [p for p in peticiones if p.estado == "abierta"]
        for p in abiertas:
            self.abierta(p)
        with st.expander("Pedir precio a otro proveedor", expanded=not abiertas or self.alerta in st.session_state,
                         key=f"pedir_nueva_{self.f.simulada}"):
            self.nueva()
        respondidas = sorted((p for p in peticiones if p.estado == "respondida"),
                             key=lambda p: not (p.por_enviar or any(x.decision is None for x in p.pruebas)))
        if respondidas:
            st.subheader("Contestadas")
        for p in respondidas:
            self.respondida(p)
        cerradas = [p for p in peticiones if p.estado == "cerrada" and p.enviados]
        if cerradas:
            with st.expander(f"Cerradas sin respuesta: {len(cerradas)}"):
                for p in cerradas:
                    st.markdown(literal(f"{p.proveedor}: {_nombres(p)}. {p.motivo.capitalize()}."))

    # ----------------------------------------------------------------------- guardar

    def hecho(self, mensaje: str | None = None) -> None:
        """Guarda y vuelve a dibujar. Volver a dibujar corta la transacción: hay que confirmarla antes."""
        if not self.f.simulada:
            self.f.conn.commit()
            self.f.conn.close()
            self.al_cambiar()
        st.session_state["_pedir_aviso"] = mensaje
        st.rerun()

    def intentar(self, accion, *args) -> bool:
        try:
            accion(*args)
            return True
        except (EnvioNoPermitido, ValueError) as e:
            if not self.f.simulada:
                self.f.conn.rollback()
            st.error(literal(str(e)))
            return False

    def boton(self, etiqueta: str, clave: str, accion, *args, mensaje: str | None, visto=None, escrito=None,
              **kwargs) -> None:
        if boton_con_bloqueo(etiqueta, clave, visto=visto, escrito=escrito, **kwargs):
            try:
                bien = self.intentar(accion, *args)
            finally:
                liberar(clave)
            if bien:
                self.hecho(mensaje)

    # ----------------------------------------------------------------------- una petición nueva

    def nueva(self) -> None:
        if st.session_state.pop("_pedir_vaciar", False):        # antes de dibujar el cuadro: después no se puede
            st.session_state[self.elegidos] = []
        nombres = {i: p.producto for i, p in sorted(self.f.pagados.items(), key=lambda x: x[1].producto.casefold())}
        elegidos = st.multiselect("¿De qué productos?", list(nombres), format_func=nombres.get, key=self.elegidos,
                                  placeholder="Elige uno o varios")
        if not elegidos:
            return
        actuales = {self.f.pagados[i].proveedor_id for i in elegidos}
        otros = [c for c in self.f.candidatos(elegidos[0]) if c.proveedor_id not in actuales]
        for i in elegidos:
            p = self.f.pagados[i]
            st.caption(literal(f"{p.producto}: pagas {euros(p.precio, p.unidad)} a {p.proveedor} "
                               f"(compra del {p.fecha:%d/%m/%Y})."))
        clave_quien = f"_pedir_quien_{'_'.join(map(str, elegidos))}"
        if (nuevo := st.session_state.pop(self.nuevo, None)) is not None:        # antes de dibujar la lista
            if otro := next((c for c in otros if c.proveedor_id == nuevo), None):
                st.session_state[clave_quien] = otro
            else:
                st.info("A ese proveedor ya se lo compras.")
        self.otro_proveedor()
        if not otros:
            st.info("No hay ningún otro proveedor conocido a quien pedírselo.")
            return
        quien = st.radio("¿A quién?", otros, format_func=lambda c: c.proveedor,
                         captions=[c.motivo.capitalize() for c in otros], key=clave_quien)
        con_cantidades = st.checkbox("Decir cuánto gastamos a la semana", value=True, key="_pedir_cantidades",
                                     help="Suele ayudar a que ajusten el precio.")
        base = self.f.redactar(quien.proveedor_id, elegidos, con_cantidades=con_cantidades)
        correo = self.texto(base, f"nueva_{quien.proveedor_id}_{'_'.join(map(str, elegidos))}_{con_cantidades}")
        if cuenta_de_mas(correo.cuerpo, [self.f.pagados[i] for i in elegidos]):
            st.warning("El correo dice lo que pagas ahora o a quién se lo compras. Es mejor que no lo sepa antes de "
                       "darte su precio.")
        alerta = st.session_state.get(self.alerta)
        clave = f"pedir_{quien.proveedor_id}"
        if boton_con_bloqueo("Aprobar el correo", clave, visto=base, escrito=correo, type="primary",
                             disabled=not correo.cuerpo):
            try:
                bien = self.intentar(self.f.aprobar, quien.proveedor_id, elegidos, correo, base,
                                     alerta[0] if alerta and alerta[1] in elegidos else None)
            finally:
                liberar(clave)
            if bien:
                st.session_state.pop(self.alerta, None)
                st.session_state["_pedir_vaciar"] = True
                self.hecho()
        st.caption("Aprobarlo no lo envía.")

    def otro_proveedor(self) -> None:
        """Uno que la persona ha encontrado por su cuenta: con el nombre y el correo se crea su ficha."""
        with st.expander("He encontrado otro", icon=":material/person_add:"):
            with st.form(f"otro_proveedor_{self.f.simulada}", border=False, enter_to_submit=False):
                a, b = st.columns(2)
                nombre = a.text_input("Nombre del proveedor", max_chars=120)
                correo = b.text_input("Su correo", max_chars=200)
                contacto = a.text_input("Persona de contacto", max_chars=SALUDO_MAXIMO, placeholder="Opcional")
                if st.form_submit_button("Añadir"):
                    try:
                        i, ya = self.f.anadir_proveedor(nombre, correo, contacto)
                    except ValueError as e:
                        st.error(literal(str(e)))
                    else:
                        st.session_state[self.nuevo] = i
                        self.hecho("Ya lo tenías: queda elegido." if ya else
                                   "Ficha creada. Revisa el correo de abajo y apruébalo.")

    def texto(self, base, clave: str):
        """El correo, que se puede cambiar entero: aquí no se pide nada, solo se pregunta."""
        st.markdown(f"**Para:** {_direccion(base)}  \n**Asunto:** {literal(base.asunto)}")
        return corregido(base, st.text_area("Correo", value=base.cuerpo, max_chars=CUERPO_MAXIMO, height="content",
                                            key=f"texto_{clave}_{hash(base)}"))

    # ----------------------------------------------------------------------- abiertas

    def abierta(self, p) -> None:
        hoy, festivos = self.f.hoy, self.f.festivos
        with st.container(border=True):
            st.markdown(f"**{literal(p.proveedor)}** · {literal(_nombres(p))}")
            if p.por_enviar:
                self.por_enviar(p.por_enviar)
                if p.enviados:
                    self.respuesta(p)
                return
            dias = p.espera(hoy, festivos)
            cuando = "hoy" if p.enviados[-1].enviado_el == hoy else f"el {dia_largo(p.enviados[-1].enviado_el)}"
            st.info(f"**Esperando respuesta.** {'Recordatorio enviado' if len(p.enviados) > 1 else 'Enviado'} {cuando}"
                    + (f", hace {dias} día{'s' if dias != 1 else ''} laborable{'s' if dias != 1 else ''}." if dias
                       else "."))
            contestando = self.clave_respuesta(p) in st.session_state
            if p.toca_insistir(hoy, festivos) and not contestando:
                self.recordatorio(p)
            elif p.sin_respuesta(hoy, festivos):
                st.warning("Ya se lo has recordado dos veces y no contesta. Llámalo o cierra la petición.")
            self.respuesta(p)
            with st.expander("Ver lo enviado"):
                for c in p.enviados:
                    st.caption(f"{dia_largo(c.enviado_el).capitalize()} · para {_direccion(c.correo)}")
                    st.text(c.correo.cuerpo)
            if st.button("Cerrar sin respuesta", key=f"cerrar_{p.id}") \
                    and self.intentar(self.f.cerrar, p.id, "no contestó"):
                self.hecho("Petición cerrada.")

    def por_enviar(self, c) -> None:
        st.success("Correo aprobado. Todavía no se ha enviado.")
        st.markdown(f"**Para:** {_direccion(c.correo)}  \n**Asunto:** {literal(c.correo.asunto)}")
        st.code(c.correo.cuerpo, language=None, wrap_lines=True)
        a, b = st.columns(2)
        with a:
            if self.f.simulada:
                self.boton("Enviar (simulado)", f"enviar_{c.id}", self.f.marcar_enviado, c.id, visto=c, type="primary",
                           mensaje="Enviado de mentira: no ha salido ningún correo.", use_container_width=True)
            else:
                self.boton("Ya lo he enviado", f"enviar_{c.id}", self.f.marcar_enviado, c.id, visto=c, type="primary",
                           mensaje="Anotado. Cuando llegue, sube su albarán como siempre y di aquí qué tal."
                           if c.tipo == "prueba" else "Anotado. Cuando conteste, pega aquí su respuesta.",
                           use_container_width=True)
        if b.button("Quitar la aprobación", key=f"anular_peticion_{c.id}", use_container_width=True) \
                and self.intentar(self.f.anular, c.id):
            self.hecho("Aprobación quitada.")
        if not self.f.simulada:
            st.caption("Cópialo con el botón de la esquina, envíalo tú y vuelve para anotarlo.")

    def recordatorio(self, p) -> None:
        with st.expander("No ha contestado: recordatorio preparado", expanded=True, key=f"insistir_{p.id}"):
            base = self.f.recordatorio(p)
            correo = self.texto(base, f"recordatorio_{p.id}")
            self.boton("Aprobar el recordatorio", f"recordar_{p.id}_{len(p.enviados)}", self.f.aprobar_recordatorio,
                       p.id, correo, base, visto=base, escrito=correo, type="primary", disabled=not correo.cuerpo,
                       mensaje=None)

    # ----------------------------------------------------------------------- lo que contesta

    def clave_respuesta(self, p) -> str:
        """Dónde se guarda lo leído mientras la persona lo comprueba."""
        return f"_respuesta_{self.f.simulada}_{p.id}"

    def respuesta(self, p) -> None:
        clave = self.clave_respuesta(p)
        if clave in st.session_state:
            self.formulario(p, clave, *st.session_state[clave])
            return
        with st.expander("Ya ha contestado", key=f"contesta_{self.f.simulada}_{p.id}"):
            cliente, texto, fotos = cliente_agente(), "", []
            if self.f.simulada:
                lista = ejemplos(p, self.f.pagados)
                ejemplo = st.selectbox("Respuesta de ejemplo", lista, format_func=lambda e: e.titulo,
                                       key=f"ejemplo_{p.id}")
                st.text(ejemplo.texto)
                texto = ejemplo.texto
                if cliente is None:
                    st.caption("**Respuesta preparada.** Sin clave no se llama a ningún modelo: la lectura está "
                               "escrita a mano. Las comprobaciones y las cuentas sí son las de verdad.")
                    cliente = ClienteGuionado([ejemplo.lectura])
            else:
                texto = st.text_area("Pega aquí lo que ha contestado", max_chars=RESPUESTA_MAXIMA, height=160,
                                     key=f"pegado_{p.id}")
                fotos = st.file_uploader("O sube una foto, una captura o un PDF", type=["jpg", "jpeg", "png", "webp",
                                         "pdf"], accept_multiple_files=True, key=f"foto_{p.id}")
            a, b = st.columns(2)
            with a:
                if cliente and boton_con_bloqueo("Leer la respuesta", f"leer_{p.id}", type="primary",
                                                 escrito=(texto, [x.file_id for x in fotos]),
                                                 disabled=not (texto.strip() or fotos), use_container_width=True):
                    self.leer(p, clave, texto, fotos, cliente)
            if b.button("Rellenar a mano", key=f"a_mano_{p.id}", use_container_width=True):
                st.session_state[clave] = (None, Lectura(texto.strip()))
                st.rerun()
        if self.f.simulada and not p.por_enviar and st.button(
                f"Que pasen {LABORABLES_DE_ESPERA} días sin respuesta (demo)", key=f"pasan_{p.id}"):
            self.f.pasar_dias(LABORABLES_DE_ESPERA)
            st.rerun()

    def leer(self, p, clave: str, texto: str, fotos, cliente) -> None:
        if not self.f.simulada:
            self.f.conn.commit()        # el modelo tarda unos segundos: que no espere una transacción abierta
        try:
            with st.spinner("Leyendo la respuesta…"), tempfile.TemporaryDirectory() as tmp:
                paginas = _paginas(fotos, Path(tmp))
                productos = {i: (n, self.f.pagados[i].unidad) for i, n in p.productos.items() if i in self.f.pagados}
                lectura = leer(texto, productos, cliente=cliente, fotos=paginas, gastado=self.f.gastado_hoy(),
                               tope=self.f.tope)
                guardada = [almacen_local().guardar(x, "respuestas", f"{p.id}_{datetime.now():%Y%m%d%H%M%S}_{n}.jpg")
                            for n, x in enumerate(paginas, start=1)]
                st.session_state[clave] = (self.f.registrar(p.id, lectura, "\n".join(guardada) or None), lectura,
                                           [x.read_bytes() for x in paginas])
        except ValueError as e:         # un PDF con demasiadas páginas
            st.error(literal(str(e)))
            return
        finally:
            liberar(f"leer_{p.id}")
        self.hecho()

    def formulario(self, p, clave: str, respuesta_id: int | None, lectura, fotos=()) -> None:
        def cerrar(mensaje: str | None) -> None:
            del st.session_state[clave]
            self.hecho(mensaje)

        if lectura.error:
            st.warning(f"{ERRORES[lectura.error]} Puedes rellenarlo a mano.")
        if lectura.texto or fotos:
            with st.expander("Lo que ha contestado", expanded=True):
                for foto in fotos:
                    st.image(foto, use_container_width=True)
                if fotos and not lectura.error:
                    st.warning("El texto de abajo lo ha copiado el modelo de la foto. Comprueba los precios con la "
                               "foto, no con el texto.")
                st.text(lectura.texto)
        if trae_cuenta_o_enlace(lectura.texto):
            st.warning("La respuesta trae un número de cuenta o un enlace. Aquí no se usa. Si te piden cambiar una "
                       "cuenta, llámales al teléfono de siempre antes de hacer nada.")
        for tipo, frase in lectura.condiciones:
            if tipo == "pregunta":
                st.info(f"Te preguntan: «{literal(frase)}». Contéstales tú y sigue esperando el precio.")
        st.markdown("**Comprueba lo que ofrece antes de guardarlo**" if lectura.productos else
                    "**Pon lo que ofrece**")
        leidos = {x.oferta.producto_id: x for x in lectura.productos}
        ofertas = [o for i, n in p.productos.items() if (o := self.producto(p, i, n, leidos.get(i), respuesta_id,
                                                                           bool(lectura.modelo and not lectura.error)))]
        _condiciones(lectura.condiciones)
        a, b = st.columns(2)
        with a:
            clave_boton = f"guardar_oferta_{p.id}"
            if boton_con_bloqueo("Guardar lo que ofrece", clave_boton, visto=lectura, escrito=tuple(ofertas),
                                 type="primary", use_container_width=True,
                                 disabled=not ofertas or not all(o.completa for o in ofertas)):
                try:
                    bien = self.intentar(self.f.guardar, p.id, ofertas, respuesta_id, lectura)
                finally:
                    liberar(clave_boton)
                if bien:
                    cerrar("Guardado. No es una compra: no cambia tus precios ni tus pedidos.")
        if b.button("Descartar y seguir esperando", key=f"descartar_oferta_{p.id}", use_container_width=True):
            cerrar(None)

    def producto(self, p, i: int, nombre: str, leido, respuesta_id, hay_lectura: bool) -> Oferta | None:
        """Lo que ofrece por un producto, relleno con lo leído. None si no dice nada de él."""
        pagado, clave = self.f.pagados.get(i), f"{p.id}_{i}_{respuesta_id}"
        base = leido.oferta if leido else Oferta(i)
        opciones = [DA_PRECIO, NO_LO_TIENE, NO_LO_DICE]
        with st.container(border=True):
            que = st.radio(nombre.capitalize(), opciones, horizontal=True, key=f"que_{clave}",
                           index=2 if leido is None and hay_lectura else 0 if base.disponible else 1)
            if leido and leido.frase:
                st.markdown(f":gray[De su respuesta: «{literal(leido.frase)}»]")
            if que == NO_LO_DICE:
                return None
            if que == NO_LO_TIENE:
                return Oferta(i, disponible=False)
            if leido and leido.aviso:
                st.warning(literal(leido.aviso))
            unidad = pagado.unidad if pagado else "ud"
            a, b, c = st.columns(3)
            precio = a.number_input("Precio (€)", min_value=0.0, value=base.precio, step=0.01, format="%.3f",
                                    placeholder="0,00", key=f"precio_{clave}")
            por = b.text_input("Por cada…", value=base.unidad, max_chars=30, placeholder="kg, caja, bote",
                               key=f"por_{clave}")
            contenido = c.number_input(f"Cuánto trae ({unidad})", min_value=0.0, value=base.contenido, step=1.0,
                                       format="%.3f", placeholder="1 si es por " + unidad, key=f"trae_{clave}")
            impuestos = st.radio("Impuestos", list(IMPUESTOS), format_func=IMPUESTOS.get, horizontal=True,
                                 index=list(IMPUESTOS).index(base.impuestos), key=f"impuestos_{clave}")
            pct = st.number_input("¿Qué tanto por ciento lleva?", min_value=0.0, max_value=30.0, step=1.0,
                                  value=base.impuesto_pct, key=f"pct_{clave}") if impuestos == "con" else 0.0
            oferta = Oferta(i, True, precio or None, por.strip(), contenido or None, impuestos, pct)
            if pagado and (x := comparar(oferta, pagado, self.f.hoy)):
                _comparacion(x)
            return oferta

    # ----------------------------------------------------------------------- contestadas

    def respondida(self, p) -> None:
        with st.container(border=True):
            st.markdown(f"**{literal(p.proveedor)}** · {literal(_nombres(p))}")
            for o in p.ofertas:
                nombre = p.productos[o.producto_id].capitalize()
                if not o.disponible:
                    st.markdown(f"**{literal(nombre)}**: no lo tiene.")
                    continue
                pagado = self.f.pagados.get(o.producto_id)
                if pagado and pagado.proveedor_id == p.proveedor_id and o.producto_id in p.pagado:
                    precio, a_quien = p.pagado[o.producto_id]           # ya se le compra a él: frente al de antes
                    pagado = replace(pagado, precio=precio, proveedor=a_quien)
                if pagado and (x := comparar(o, pagado, self.f.hoy)):
                    if len(p.productos) > 1:
                        st.markdown(f"**{literal(nombre)}**")
                    _comparacion(x)
            if sin := [n for i, n in p.productos.items() if i not in {o.producto_id for o in p.ofertas}]:
                st.markdown(literal(f"No dijo nada de: {', '.join(sin)}."))
            _condiciones(p.condiciones)
            if p.por_enviar:
                self.por_enviar(p.por_enviar)
            ultimas = {x.producto_id: x for x in p.pruebas}            # de cada producto cuenta la última
            for x in ultimas.values():
                if x.correo_id in {c.id for c in p.enviados}:
                    self.prueba(p, x)
            if ofertas := se_puede_probar(p, self.f.veredictos, self.f.pagados):
                with st.expander("Pedir otra prueba" if p.pruebas else "Pedir una cantidad pequeña para probar",
                                 key=f"probar_{self.f.simulada}_{p.id}"):
                    self.pedir_prueba(p, ofertas)
            if not p.pruebas and st.button("Corregir", key=f"corregir_oferta_{p.id}",
                         help="Quita lo guardado y vuelve a esperar respuesta.") \
                    and self.intentar(self.f.corregir, p.id):
                self.hecho("Quitado. Vuelve a poner lo que contestó.")

    # ----------------------------------------------------------------------- la prueba

    def pedir_prueba(self, p, ofertas) -> None:
        """La cantidad la elige la persona y las líneas del correo las pone el código."""
        sugeridas, cantidades = {}, {}
        for o in ofertas:
            i, pagado = o.producto_id, self.f.pagados[o.producto_id]
            sugeridas[i] = sugerir_prueba(o, pagado.semana)
            trae = en_unidades(1, o.unidad, o.contenido, pagado.unidad).removeprefix("1 ")
            cantidades[i] = n = int(st.number_input(
                f"{p.productos[i].capitalize()}, por {trae}", min_value=0, max_value=999, step=1,
                value=sugeridas[i], key=f"prueba_{self.f.simulada}_{p.id}_{i}_{len(p.pruebas)}"))
            if n:
                dura = f" Con lo que gastas, es lo de {dias(max(1, round(n * o.contenido / pagado.semana * 7)))}." \
                    if pagado.semana else ""
                st.caption(literal(f"Son {en_unidades(n, o.unidad, o.contenido, pagado.unidad)}, unos "
                                   f"{euros(n * o.precio)}.{dura}"))
        if not any(cantidades.values()):
            st.info("Pon cuánto quieres probar de al menos un producto.")
            return
        nota = st.text_input("¿Quieres añadir algo al correo?", max_chars=NOTA_MAXIMA, placeholder="Opcional",
                             key=f"nota_prueba_{self.f.simulada}_{p.id}_{len(p.pruebas)}")
        if parece_una_cantidad(nota):
            st.warning("Parece que añades una cantidad. Cámbiala arriba, para que quede anotada.")
        if cuenta_de_mas(nota, [self.f.pagados[o.producto_id] for o in ofertas]):
            st.warning("El correo dice lo que pagas ahora o a quién se lo compras. Es mejor que no lo sepa.")
        correo = self.f.redactar_prueba(p, cantidades, nota)
        st.markdown(f"**Para:** {_direccion(correo)}  \n**Asunto:** {literal(correo.asunto)}")
        st.code(correo.cuerpo, language=None, wrap_lines=True)
        self.boton("Aprobar el pedido de prueba", f"aprobar_prueba_{p.id}", self.f.aprobar_prueba, p.id, cantidades,
                   nota, correo, self.f.redactar_prueba(p, sugeridas), visto=correo, escrito=(cantidades, nota),
                   type="primary", mensaje=None)
        st.caption("Aprobarlo no lo envía. El agente no cuenta con la prueba hasta que apruebas su albarán: "
                   "si falla, no te quedas sin género.")

    def prueba(self, p, x) -> None:
        nombre, clave = p.productos[x.producto_id], f"{x.correo_id}_{x.producto_id}"
        if x.decision is None:
            enviada = next(c.enviado_el for c in p.enviados if c.id == x.correo_id)
            unidad = self.f.pagados[x.producto_id].unidad
            st.markdown(f"**¿Qué tal {literal(nombre.casefold())}?** Pediste "
                        f"{literal(en_unidades(x.cantidad, x.unidad, x.contenido, unidad))} el {dia_largo(enviada)}.")
            nota = st.text_input("Un apunte, si quieres", max_chars=100, key=f"apunte_{clave}",
                                 placeholder="Buen sabor, llegó golpeado…")
            for columna, decision, mensaje in zip(st.columns(3), DECISIONES, (
                    self.quedarselo(p, x.producto_id), "Anotado. Se sigue comprando donde siempre.",
                    "Anotado. Puedes volver a pedirla."), strict=True):
                with columna:
                    self.boton(DECISIONES[decision][0], f"{decision}_{clave}", self.f.decidir, x, decision, nota,
                               mensaje=mensaje, use_container_width=True)
            return
        a, b = st.columns([3, 1])
        a.markdown(f"**{literal(nombre.capitalize())}**: {DECISIONES[x.decision][1]}"
                   + (f" «{literal(x.nota)}»" if x.nota else ""))
        if x.decision == "si" and (falta := self.f.falta_para_pedirle(p.proveedor_id, x.producto_id)):
            a.caption(f"Para que el agente te lo proponga falta {' y '.join(falta)}.")
        with b:
            self.boton("Cambiar", f"cambiar_{clave}", self.f.decidir, x, None, mensaje=None, use_container_width=True)

    def quedarselo(self, p, producto_id: int) -> str:
        mensaje = f"Anotado. {p.proveedor} pasa a ser tu proveedor de {p.productos[producto_id].casefold()}."
        return literal(mensaje + (" En la demo no cambia los pedidos." if self.f.simulada else ""))


def _comparacion(x) -> None:
    frente = f"{euros(x.ofrece, x.unidad)} frente a {euros(x.paga, x.unidad)} que pagas a {x.paga_a.rstrip('.')}"
    semana = "" if x.semana is None else \
        f" Con lo que gastas, unos {euros(abs(x.semana))} {'menos' if x.semana > 0 else 'más'} a la semana."
    texto = {"mejor": f"**Sale un {abs(x.pct):.0f} % más barato.** ", "peor": f"**Sale un {x.pct:.0f} % más caro.** ",
             "parecido": "**Sale casi igual.** "}[x.veredicto] + literal(f"{frente}.{semana}")
    (st.success if x.veredicto == "mejor" else st.info)(texto)
    for aviso in x.avisos:
        st.caption(f"⚠️ {aviso}")


def _condiciones(condiciones) -> None:
    if filas := [f"- {CONDICIONES[t]}: «{literal(f)}»" for t, f in condiciones if t != "pregunta"]:
        st.markdown("Condiciones, con sus palabras:\n" + "\n".join(filas))


def _paginas(fotos, carpeta: Path) -> list[Path]:
    """Lo subido, en imágenes pequeñas y derechas."""
    salida = []
    for n, foto in enumerate(fotos):
        ruta = carpeta / f"subida{n}{Path(foto.name).suffix.lower() or '.jpg'}"
        ruta.write_bytes(foto.getvalue())
        paginas = imagen.paginas_de_pdf(ruta, carpeta / f"pdf{n}") if ruta.suffix == ".pdf" else [ruta]
        salida += [imagen.reducir(x, carpeta / f"p{n}_{i}.jpg") for i, x in enumerate(paginas)]
    return salida


def _nombres(p) -> str:
    return ", ".join(p.productos.values())


def _direccion(correo) -> str:
    """Entre comillas de código para que no salga como un enlace que abriría un correo en blanco."""
    return f"`{correo.destinatario}`" if correo.destinatario else "sin correo en su ficha"
