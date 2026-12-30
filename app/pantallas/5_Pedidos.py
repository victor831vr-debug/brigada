"""Pedidos: propuesta por proveedor, mensaje, conteo semanal y «queda poco».

Son dos aprobaciones: primero las cantidades y después el mensaje. De aquí no sale ningún correo: en la
demo el mensaje va a un buzón ficticio y, con datos propios, lo envía la persona por su cuenta.
"""

import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from comun import boton_con_bloqueo, cliente_agente, conexion_propia, configurar, liberar, titulo
from dictado import boton_de_dictar

from comanda.compras import repositorio, situaciones
from comanda.compras.agente import ERRORES, NOTA_DEL_AGENTE_MAXIMA, entender
from comanda.compras.aprender import MOTIVOS, RESPUESTAS
from comanda.compras.apuntes import con_apuntes, explicar
from comanda.compras.escenario import DIAS_SEMANA
from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia
from comanda.compras.mensaje import (
    DESPEDIDA,
    DESPEDIDA_MAXIMA,
    NOTA_MAXIMA,
    SALUDO_MAXIMO,
    EnvioNoPermitido,
    Trato,
    parece_una_cantidad,
)
from comanda.compras.propuesta import (
    cambios_de_proveedor,
    cantidad,
    compra,
    dia_corto,
    dia_largo,
    por_confirmar,
    proponer,
)
from comanda.compras.recepcion import proponer_urgente, puede_venir
from comanda.compras.revision import FRECUENCIAS, Conteo
from comanda.precios import pendientes
from comanda.precios.repositorio import UNIDADES_BASE, crear_producto
from comanda.textos import literal

PASO = {"kg": 0.5, "l": 1.0, "ud": 1.0}


def eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", "·").replace(".", ",").replace("·", ".")


def cuantos(n: int) -> str:
    return "1 producto" if n == 1 else f"{n} productos"


def direccion(mensaje) -> str:
    """Entre comillas de código para que no salga como un enlace que abriría un correo en blanco."""
    return f"`{mensaje.destinatario}`" if mensaje.destinatario else "sin correo en su ficha"


def hecho(fuente, mensaje: str | None = None, *, ver: str | None = None) -> None:
    """Guarda y vuelve a dibujar. En la base hay que confirmar antes: volver a dibujar corta la transacción.

    `ver` es el proveedor cuya tarjeta debe quedar a la vista. Al decidir un pedido su tarjeta encoge, y sin esto
    la pantalla se quedaría en la del siguiente.
    """
    if not fuente.simulada:
        fuente.conn.commit()
        fuente.conn.close()
    st.session_state["_pedidos_aviso"] = mensaje
    st.session_state["_pedidos_ver"] = ver
    st.rerun()


def dejar_a_la_vista(proveedor: str) -> None:
    """Lleva la pantalla a la tarjeta de un proveedor, solo en la pasada siguiente a haber decidido algo en ella."""
    if st.session_state.get("_pedidos_ver") != proveedor:
        return
    del st.session_state["_pedidos_ver"]
    # Espera un momento a que termine de dibujarse lo que hay encima, que también cambia de alto.
    st.html(f"""<script>setTimeout(() => {{
        const tarjeta = document.querySelector(".st-key-tarjeta_{proveedor_en_clave(proveedor)}");
        if (tarjeta) {{
            tarjeta.style.scrollMarginTop = "4.5rem";
            tarjeta.scrollIntoView({{block: "start", behavior: "smooth"}});
        }}
    }}, 300);</script>""", unsafe_allow_javascript=True)


def proveedor_en_clave(proveedor: str) -> str:
    """Un identificador que solo lleva letras y números: el nombre viene de una factura y acaba en la página."""
    return hashlib.sha256(proveedor.encode()).hexdigest()[:12]


def elegir_fuente():
    opciones = ["Mis datos", "Datos ficticios (demo)"]
    origen = st.radio("Datos", opciones, index=1, horizontal=True)
    if origen == opciones[0]:
        return repositorio.FuenteReal(conexion_propia(), datetime.now(ZoneInfo("Europe/Madrid")).date())
    st.warning("**DATOS FICTICIOS.** Un restaurante simulado. Puedes tocar todo: no se guarda nada ni sale ningún "
               "correo.")
    situacion = st.selectbox("Situación", list(DIAS_DEMO), key="_pedidos_situacion")
    clave = f"_pedidos_demo_{situacion}"
    if clave not in st.session_state:
        with st.spinner("Preparando el restaurante ficticio…"):
            st.session_state[clave] = FuenteFicticia(DIAS_DEMO[situacion])
    if st.button("Empezar de nuevo", key=f"reiniciar_{situacion}"):
        del st.session_state[clave]
        st.session_state.pop(f"_nota_True_{DIAS_DEMO[situacion]}", None)
        st.session_state["_pedidos_cambios"] = {}
        st.rerun()
    return st.session_state[clave]


def demo_elegida() -> str:
    return st.session_state["_pedidos_situacion"]


# --------------------------------------------------------------------------- propuesta

def con_cambios(fuente):
    """El estado con los productos que la persona ha decidido pedir esta vez a otro proveedor."""
    estado = fuente.estado
    for producto, proveedor in st.session_state.setdefault("_pedidos_cambios", {}).items():
        otro = next((o for o in fuente.ofertas.get(producto, ()) if o.proveedor == proveedor), None)
        if otro:
            estado = estado.con_proveedor(producto, otro)
    return estado


def texto_compra(fuente, proveedor: str, linea, n: int) -> str:
    return compra(n, fuente.referencia(linea.producto, proveedor).unidad_compra, linea.formato,
                  fuente.unidades[linea.producto])


def intentar(fuente, accion, *args) -> bool:
    """Hace un paso del envío. Si falta una aprobación o algo ha cambiado, lo explica y no guarda nada."""
    try:
        accion(*args)
        return True
    except EnvioNoPermitido as e:
        if not fuente.simulada:
            fuente.conn.rollback()
        st.error(str(e))
        return False


def clave_tarjeta(proveedor: str, urgente: bool) -> str:
    """Un proveedor puede tener a la vez la tarjeta de su reparto y la de un pedido urgente."""
    return f"{proveedor}_urgente" if urgente else proveedor


def fila(fuente, estado, propuesta, linea, etiqueta: str) -> tuple[int, str | None]:
    """La cantidad que decide la persona y, si la cambia, por qué."""
    clave = clave_tarjeta(propuesta.proveedor, bool(propuesta.repone))
    ref = fuente.referencia(linea.producto, propuesta.proveedor)
    izquierda, derecha = st.columns([3, 1.3], vertical_alignment="top")
    izquierda.markdown(f"**{linea.producto.capitalize()}** · {linea.motivo}")
    n = derecha.number_input(
        f"{etiqueta} {linea.producto} ({ref.unidad_compra})", min_value=0, step=1, value=linea.formatos,
        # La clave lleva la propuesta: si una corrección la cambia, vuelve a salir la cantidad nueva.
        key=f"n_{fuente.hoy}_{clave}_{linea.producto}_{linea.formatos}", label_visibility="collapsed")
    derecha.caption(f"{texto_compra(fuente, propuesta.proveedor, linea, n)} · {eur(n * linea.precio_formato)}")
    if ref.dias_del_precio is not None and ref.dias_del_precio > 30:
        izquierda.caption(f"⚠️ Precio de hace {ref.dias_del_precio} días.")
    if n and n != linea.formatos:
        cabe = estado.local.productos[linea.producto].maximo
        if n * linea.formato + linea.calculo.hay > cabe + linea.calculo.gastara:
            izquierda.caption("⚠️ Con esta cantidad no cabe en el almacén.")
    motivo = None
    if n != linea.formatos:
        motivo = izquierda.selectbox(
            f"Por qué cambias {linea.producto}", list(MOTIVOS), index=None, format_func=MOTIVOS.get,
            placeholder="¿Por qué lo cambias? (opcional)", label_visibility="collapsed",
            key=f"motivo_{fuente.hoy}_{clave}_{linea.producto}")
        if motivo == "existencia":
            izquierda.caption("Corrige lo que hay en «¿Cuadra lo que creemos que hay?» o en «Queda poco» y el cálculo "
                              "se rehace.")
    return n, motivo


def pregunta(fuente, s) -> None:
    """Tres cambios seguidos en el mismo sentido: se pregunta qué pasó antes de aprender nada."""
    mas, nombre = ("más", RESPUESTAS["se_acabo"]) if s.sube else ("menos", RESPUESTAS["se_tiro"])
    puntos = abs(round(100 * (s.factor - s.actual)))
    with st.container(border=True):
        st.markdown(f"**{s.producto.capitalize()}**: en los {len(s.decisiones)} últimos pedidos has pedido {mas} de lo "
                    "propuesto. ¿Qué pasó en ese tiempo?")
        st.caption(f"Si contestas «{nombre}», desde ahora se propondrá un {puntos} % {mas}. En otro caso, todo sigue "
                   "igual.")
        for columna, (clave, texto) in zip(st.columns(3), RESPUESTAS.items(), strict=True):
            if columna.button(texto, key=f"aprender_{s.producto}_{clave}", use_container_width=True):
                antes = s.actual
                factor = fuente.responder(s, clave)
                hecho(fuente, f"{s.producto.capitalize()}: desde ahora se propone un {puntos} % {mas}."
                      if factor != antes else f"Anotado. {s.producto.capitalize()} se sigue calculando igual.")


# --------------------------------------------------------------------------- notas para el agente

def notas(fuente) -> None:
    """La persona cuenta qué ha cambiado, el agente dice qué ha entendido y nada cuenta hasta que se confirma."""
    cliente, ejemplos = cliente_agente(), situaciones.ejemplos(demo_elegida()) if fuente.simulada else []
    clave = f"_nota_{fuente.simulada}_{fuente.hoy}"
    if cliente is None and not ejemplos:
        return
    with st.container(border=True):
        st.markdown("**¿Ha cambiado algo?** Cuéntalo con tus palabras: lo que queda, quién no reparte, si viene más "
                    "gente o qué hay que decirle a un proveedor.")
        guion = None
        if cliente is None:
            st.caption("**Respuestas preparadas.** Sin clave no se llama a ningún modelo: elige una nota y verás una "
                       "respuesta escrita a mano. El cálculo que viene después sí es el de verdad.")
            guion = st.selectbox("Nota", ejemplos, format_func=lambda s: f"«{s.nota}»", key=f"ejemplo_{fuente.hoy}")
            nota = guion.nota
        else:
            nota = escribir(clave, "Quedan 3 kg de aguacate y mañana no reparte el obrador", NOTA_DEL_AGENTE_MAXIMA)
        if nota if guion is None else boton_con_bloqueo("Leer la nota", clave, escrito=nota):
            preguntar_al_agente(fuente, clave, nota, (), cliente, guion)
        pendiente = st.session_state.get(clave)
        if pendiente and (guion is None or pendiente[1].nota == nota):      # en la demo, la respuesta es de esa nota
            entendido(fuente, clave, *pendiente, cliente, guion)


def escribir(clave: str, ejemplo: str, maximo: int) -> str:
    """Un cuadro que se manda con Enter. Devuelve lo escrito una sola vez, ya con el cuadro bloqueado.

    Mientras el modelo contesta no se puede mandar otra: cada lectura cuesta dinero.
    """
    mandado = st.session_state.pop(f"{clave}_mandado", "")
    escrito = st.chat_input(mandado or ejemplo, key=f"escribir_{clave}", max_chars=maximo, disabled=bool(mandado))
    if escrito and escrito.strip() and not mandado:
        st.session_state[f"{clave}_mandado"] = escrito.strip()
        st.rerun()
    boton_de_dictar(f"escribir_{clave}", maximo)
    return mandado


def preguntar_al_agente(fuente, clave: str, nota: str, aclaraciones, cliente, guion) -> None:
    if cliente is None:
        espera = guion.contesta["espera"] if aclaraciones else guion.espera
        cliente = situaciones.ClienteGuionado(
            situaciones.llamadas(espera, nota, "" if aclaraciones else guion.dice, fuente))
    if not fuente.simulada:
        fuente.conn.commit()        # el modelo tarda unos segundos: que no espere una transacción abierta
    try:
        with st.spinner("Leyendo la nota…"):
            e = entender(fuente, nota, aclaraciones, cliente=cliente)
        st.session_state[clave] = (fuente.registrar(e), e)
    finally:
        liberar(clave)
    hecho(fuente)


def entendido(fuente, clave: str, nota_id: int, e, cliente, guion) -> None:
    def cerrar(mensaje: str) -> None:
        del st.session_state[clave]
        hecho(fuente, mensaje)

    if guion is None:
        st.markdown(f":gray[Tu nota: «{literal(e.nota)}»]")
    if e.error:
        st.warning(f"{ERRORES[e.error]} No se ha cambiado nada y el pedido de abajo sigue calculado. Prueba otra vez o "
                   "corrígelo a mano.")
        if guion is None and boton_con_bloqueo("Probar otra vez", clave, visto=nota_id):
            preguntar_al_agente(fuente, clave, e.nota, e.aclaraciones, cliente, guion)
        return
    if e.apuntes:
        despues = con_apuntes(fuente.estado, e.apuntes)
        st.markdown("**He entendido esto:**\n" + "\n".join(
            f"- {literal(explicar(a, fuente.estado, despues, fuente.unidades, fuente.nombre_proveedor))}  \n"
            f"  :gray[De tu nota: «{literal(a.frase)}»]" for a in e.apuntes))
    if e.respuesta:
        st.markdown(literal(e.respuesta))
    if not (e.apuntes or e.respuesta or e.pregunta):
        st.markdown("No he visto nada que cambiar en esa nota.")
    if e.pregunta:
        st.markdown(f"**{literal(e.pregunta)}**")
        if guion:
            respuesta = guion.contesta["texto"] if guion.contesta else ""
            contestar = bool(respuesta) and st.button(f"Contestar «{respuesta}»", key=f"contestar_{clave}")
        else:
            contestar = respuesta = escribir(f"{clave}_{nota_id}", "Contesta y pulsa Enter", 200)
        if contestar:
            preguntar_al_agente(fuente, clave, e.nota, (*e.aclaraciones, (e.pregunta, respuesta)), cliente, guion)
    a, b = st.columns(2)
    if e.apuntes and a.button("Sí, apúntalo", key=f"apuntar_{clave}", type="primary", use_container_width=True):
        nuevo = fuente.apuntar(nota_id, e.apuntes)
        st.session_state.setdefault("_pedidos_abiertos", set()).update(
            a.proveedor or fuente.estado.local.productos[a.producto].proveedor for a in e.apuntes
            if a.tipo in ("sin_reparto", "no_pedir", "nota"))
        cerrar("Apuntado. El pedido ya cuenta con ello." if nuevo else "Esa nota ya estaba apuntada.")
    if b.button("No, déjalo" if e.apuntes else "Cerrar", key=f"dejar_{clave}", use_container_width=True):
        cerrar("No se ha cambiado nada.")


def apuntado(fuente) -> None:
    """Lo que está en vigor por notas anteriores, para poder quitarlo."""
    if not (apuntes := fuente.apuntes()):
        return
    with st.expander(f"Apuntado por tus notas: {len(apuntes)}"):
        for x in apuntes:
            a, b = st.columns([3, 1.3], vertical_alignment="center")
            a.markdown(literal(explicar(x, fuente.estado, fuente.estado, fuente.unidades, fuente.nombre_proveedor)))
            if b.button("Quitar", key=f"quitar_apunte_{x.id}", use_container_width=True):
                fuente.quitar_apunte(x.id)
                hecho(fuente, "Quitado. El pedido se calcula sin ello.")


# --------------------------------------------------------------------------- tarjetas

def tarjeta(fuente, estado, proveedor: str, urgente=None) -> None:
    """La del próximo reparto o, si se da, la de un pedido `urgente` por lo que no llegó."""
    propuesta = urgente or proponer(estado, proveedor, fuente.unidades)
    if propuesta is None:
        return
    nombre, cual = fuente.nombre_proveedor(proveedor), clave_tarjeta(proveedor, bool(urgente))
    with st.container(border=True, key=f"tarjeta_{proveedor_en_clave(cual)}"):
        dejar_a_la_vista(cual)
        st.subheader(f"Urgente · {nombre}" if urgente else nombre, anchor=f"pedido-{proveedor_en_clave(cual)}")
        if urgente:
            st.caption(f"Es lo que no llegó del pedido del {dia_largo(urgente.repone[1])}. Tendría que hacer un viaje "
                       "aparte: puede que no pueda o que lo cobre.")
        st.caption(f"Llega el {dia_largo(propuesta.entrega.real)}. El siguiente reparto es el "
                   f"{dia_largo(propuesta.siguiente.real)}.")
        guardado = fuente.pedido(proveedor, propuesta.entrega.real)
        if guardado:
            tarjeta_decidida(fuente, nombre, guardado)
            return

        for c in cambios_de_proveedor(estado, propuesta, fuente.ofertas):
            a, b = st.columns([3, 1.3])
            a.info(f"**{c.producto.capitalize()}** sale {eur(c.ahorro)} más barato ({c.ahorro_pct:.0f} %) en "
                   f"{fuente.nombre_proveedor(c.proveedor)}, que llega el {dia_corto(c.entrega)}.")
            if b.button("Pedírselo esta vez", key=f"cambio_{cual}_{c.producto}_{c.proveedor}"):
                st.session_state["_pedidos_cambios"][c.producto] = c.proveedor
                st.session_state.setdefault("_pedidos_abiertos", set()).add(c.proveedor)
                st.rerun()

        decidido = {x.producto: fila(fuente, estado, propuesta, x, "Pedir") for x in propuesta.lineas}
        if propuesta.sin_pedir:
            nombres = ", ".join(x.producto for x in propuesta.sin_pedir)
            st.markdown(f"**No se pide:** {nombres}.")
            with st.expander("Ver por qué, o añadir algo"):
                for x in propuesta.sin_pedir:
                    decidido[x.producto] = fila(fuente, estado, propuesta, x, "Añadir")

        cantidades = {p: n for p, (n, _) in decidido.items()}
        motivos = {p: m for p, (_, m) in decidido.items() if m}
        lineas = {x.producto: x for x in (*propuesta.lineas, *propuesta.sin_pedir)}
        importe = sum(n * lineas[p].precio_formato for p, n in cantidades.items())
        altas = [p for p, n in cantidades.items() if n * lineas[p].formato > lineas[p].calculo.tope]
        confirmadas = [st.checkbox(f"Confirmo {p}: {texto_compra(fuente, proveedor, lineas[p], n)}. Es más de "
                                   f"lo habitual (hasta {cantidad(lineas[p].calculo.tope, fuente.unidades[p])}).",
                                   key=f"alta_{fuente.hoy}_{cual}_{p}_{n}")
                       for p in altas for n in [cantidades[p]]]
        st.markdown(f"**Total: {eur(importe)}** sin IVA")
        if 0 < importe < propuesta.minimo:
            st.warning(f"Faltan {eur(propuesta.minimo - importe)} para el pedido mínimo de {eur(propuesta.minimo)}.")
        a, b = st.columns(2)
        with a:
            clave = f"aprobar_{fuente.hoy}_{cual}"
            visto = (fuente.simulada, propuesta.entrega.real,
                     [(x.producto, x.formatos, x.formato, x.precio_formato, fuente.referencia(x.producto, proveedor))
                      for x in lineas.values()])
            if boton_con_bloqueo("Aprobar pedido", clave, visto=visto, escrito=(cantidades, motivos),
                                 type="primary", use_container_width=True,
                                 disabled=importe <= 0 or not all(confirmadas)):
                try:
                    bien = intentar(fuente, fuente.aprobar, estado, propuesta, cantidades, motivos)
                finally:
                    liberar(clave)
                if bien:
                    hecho(fuente, f"Pedido de {nombre} aprobado. Falta el mensaje: no se ha enviado nada.",
                          ver=cual)
        if b.button("No pedir esta vez", key=f"descartar_{fuente.hoy}_{cual}", use_container_width=True) \
                and intentar(fuente, fuente.descartar, propuesta, "no se pide esta vez"):
            hecho(fuente, f"{nombre}: no se pide esta vez.", ver=cual)


def tarjeta_de(guardado) -> str:
    return clave_tarjeta(guardado.proveedor, bool(guardado.repone))


def tarjeta_decidida(fuente, nombre: str, guardado) -> None:
    if guardado.estado == "enviado":
        st.success(f"Pedido y mensaje aprobados. {'En el buzón ficticio' if fuente.simulada else 'Enviado por ti'}: "
                   f"{cuantos(len(guardado.lineas))}, {eur(guardado.importe)} sin IVA.")
        st.caption("Si hay que cambiar algo, habla con el proveedor: un segundo mensaje podría duplicar el pedido.")
        return
    if guardado.estado == "descartado":
        st.info("Has decidido no pedir para esta entrega.")
    else:
        st.success(f"1 de 2 · Pedido aprobado: {cuantos(len(guardado.lineas))}, {eur(guardado.importe)} sin IVA.")
        segunda_aprobacion(fuente, nombre, guardado)
    if st.button("Cambiar", key=f"anular_{guardado.id}_{guardado.proveedor}",
                 help="Quita las aprobaciones y vuelve a proponer.") and intentar(fuente, fuente.anular, guardado.id):
        hecho(fuente, f"{nombre}: aprobación quitada. Hay que aprobarlo de nuevo.", ver=tarjeta_de(guardado))


# --------------------------------------------------------------------------- lo que tenía que llegar

def llegadas(fuente, estado) -> list:
    """Pregunta por los pedidos que tocaban y devuelve los urgentes que hacen falta por lo que no llegó."""
    urgentes = []
    for r in fuente.recepciones():
        if r.proveedor not in estado.local.proveedores:      # se le han quitado los días de reparto
            continue
        if r.sin_enviar:
            preguntar_si_se_envio(fuente, r)
            continue
        if r.llegaron is None:
            preguntar_si_llego(fuente, estado, r)
            continue
        with st.container(border=True):
            a, b = st.columns([3, 1.3], vertical_alignment="center")
            nombre = fuente.nombre_proveedor(r.proveedor)
            if not r.faltan:
                a.markdown(f"**{literal(nombre)}**: llegó todo.")
            else:
                urgente = proponer_urgente(estado, r, fuente.unidades)
                decidido = urgente and fuente.pedido(r.proveedor, urgente.entrega.real)
                a.markdown(f"**{literal(nombre)}**: no llegó entero ({literal(', '.join(sorted(r.faltan)))}). "
                           + que_hacer(estado, r, urgente, decidido))
                if urgente and (urgente.lineas or decidido):
                    urgentes.append(urgente)
                    otros_que_lo_traen(fuente, estado, r, urgente)
            if b.button("Corregir", key=f"corregir_{r.pedido_id}", use_container_width=True) \
                    and intentar(fuente, fuente.corregir_recepcion, r.pedido_id):
                hecho(fuente)
    return urgentes


def que_hacer(estado, r, urgente, decidido) -> str:
    siguiente = next(iter(estado.proximas(r.proveedor, 1)), None)
    productos = estado.local.productos
    a_otro = sorted(p for p in r.faltan if p in productos and productos[p].proveedor != r.proveedor)
    if a_otro and not (urgente and (urgente.lineas or decidido)):
        return f"Se pide a otro proveedor: {literal(', '.join(a_otro))}."
    if urgente and (urgente.lineas or decidido):
        return "Abajo tienes un pedido urgente para que lo apruebes."
    if siguiente is None:
        return "No tiene ningún reparto próximo: habla con el proveedor."
    if urgente is None:
        return f"Vuelve el {dia_largo(siguiente.real)}: su próximo pedido ya cuenta con lo que falta."
    return f"Con lo que hay se llega al {dia_largo(siguiente.real)}, así que no hace falta un pedido urgente."


def otros_que_lo_traen(fuente, estado, r, urgente) -> None:
    """Otro proveedor conocido que viene antes que el siguiente reparto de este."""
    for x in urgente.lineas:
        for otro in fuente.ofertas.get(x.producto, ()):
            viene = next(iter(estado.proximas(otro.proveedor, 1)), None)
            if otro.proveedor == r.proveedor or viene is None or viene.real >= urgente.siguiente.real:
                continue
            if st.button(f"Pedir {x.producto} a {fuente.nombre_proveedor(otro.proveedor)}, que viene el "
                         f"{dia_corto(viene.real)}", key=f"otro_{r.pedido_id}_{x.producto}_{otro.proveedor}"):
                st.session_state["_pedidos_cambios"][x.producto] = otro.proveedor
                st.session_state.setdefault("_pedidos_abiertos", set()).add(otro.proveedor)
                hecho(fuente, f"{x.producto.capitalize()} pasa al pedido de "
                              f"{fuente.nombre_proveedor(otro.proveedor)}.", ver=otro.proveedor)


TODO, ALGO, NADA = "Sí, todo", "Faltó algo", "No llegó nada"


def lo_que_tocaba(fuente, r) -> str:
    cuando = "hoy" if r.dia == fuente.hoy else f"el {dia_largo(r.dia)}"
    return f"Tocaba {cuando}: " + literal(", ".join(f"{p} ({n} {r.unidades[p]})" for p, n in r.pedidas.items())) + "."


def preguntar_si_se_envio(fuente, r) -> None:
    """El mensaje se aprobó y nadie anotó que se enviara: antes de contar con el pedido hay que saberlo."""
    nombre = fuente.nombre_proveedor(r.proveedor)
    with st.container(border=True):
        st.markdown(f"**¿Enviaste el pedido a {literal(nombre)}?** {lo_que_tocaba(fuente, r)}")
        st.caption("El mensaje está aprobado, pero no consta como enviado. Mientras no contestes, el cálculo no cuenta "
                   "con este pedido.")
        a, b = st.columns(2)
        if a.button("Sí, lo envié", key=f"se_envio_{r.pedido_id}", use_container_width=True) \
                and intentar(fuente, fuente.marcar_enviado, r.pedido_id):
            hecho(fuente, f"Anotado: el pedido a {nombre} se envió. Di ahora si llegó todo.")
        if b.button("No, no se envió", key=f"no_se_envio_{r.pedido_id}", use_container_width=True) \
                and intentar(fuente, fuente.anular, r.pedido_id):
            hecho(fuente, f"Anotado: el pedido a {nombre} no se envió. El cálculo no cuenta con él.")


def preguntar_si_llego(fuente, estado, r) -> None:
    documento = r.segun_documento
    with st.container(border=True):
        st.markdown(f"**¿Llegó todo lo de {literal(fuente.nombre_proveedor(r.proveedor))}?** "
                    + lo_que_tocaba(fuente, r))
        if documento is None:
            st.caption("Mientras no contestes, el cálculo cuenta con que llegó todo.")
        else:
            falta = ", ".join(p for p, n in r.pedidas.items() if documento[p] < n)
            st.caption(literal(f"En el albarán falta: {falta}. Compruébalo."))
        que = st.radio("¿Llegó todo?", [TODO, ALGO, NADA], index=0 if documento is None else 1, horizontal=True,
                       label_visibility="collapsed", key=f"llego_{r.pedido_id}")
        llegaron, viene = dict(r.pedidas) if que == TODO else {}, None
        if que == ALGO:
            st.caption("Pon lo que llegó de cada producto.")
            columnas = st.columns(2)
            for i, (p, n) in enumerate(r.pedidas.items()):
                llegaron[p] = columnas[i % 2].number_input(
                    f"{p.capitalize()} ({r.unidades[p]}), de {n}", min_value=0, max_value=n, step=1,
                    value=n if documento is None else documento[p], key=f"llegaron_{r.pedido_id}_{p}")
        elif que == NADA and (dia := puede_venir(estado, r.proveedor)):
            otro_dia = f"Lo traen el {dia_largo(dia)}"
            if st.radio("¿Y cuándo viene?", ["No lo sé", otro_dia], key=f"viene_{r.pedido_id}") == otro_dia:
                viene = dia
        if st.button("Guardar", key=f"guardar_llegada_{r.pedido_id}", type="primary"):
            if viene:
                fuente.retrasar(r.pedido_id, viene)
                hecho(fuente, f"Anotado: viene el {dia_largo(viene)}. El cálculo ya cuenta con ello.")
            fuente.recibir(r.pedido_id, llegaron)
            hecho(fuente, "Anotado: llegó todo." if llegaron == dict(r.pedidas) else "Anotado lo que no llegó.")


SIN_ENVIAR = ("aprobado", "mensaje_aprobado")
TEXTOS = {"saludo": "el saludo", "nota": "el texto", "despedida": "la despedida"}


def pregunta_textos(fuente, proveedor: str, repetidos) -> None:
    """Dos correos seguidos con el mismo cambio: se pregunta si se deja puesto."""
    nombre = fuente.nombre_proveedor(proveedor)
    with st.container(border=True):
        cambios = "; ".join(f"{TEXTOS[c]} «{literal(t)}»" if t else f"quitar {TEXTOS[c]}" for c, t in repetidos.items())
        st.markdown(f"En los dos últimos correos a {nombre} has puesto lo mismo: {cambios}. ¿Lo dejo así siempre?")
        a, b = st.columns(2)
        if a.button("Sí, siempre", key=f"textos_si_{proveedor}", use_container_width=True):
            fuente.responder_textos(proveedor, repetidos)
            hecho(fuente, f"Hecho. Los correos a {nombre} ya saldrán así.")
        if b.button("No, solo esas veces", key=f"textos_no_{proveedor}", use_container_width=True):
            fuente.responder_textos(proveedor, {})
            hecho(fuente, "Anotado. El correo se queda como estaba.")


def textos_del_mensaje(fuente, guardado, clave: str):
    """El mensaje con lo que escriba la persona, y si quiere el mismo saludo y despedida la próxima vez."""
    base = fuente.redactar(guardado)
    clave = f"{clave}_{hash((base.saludo, base.nota, base.despedida))}"      # si cambia la base, se vuelve a rellenar
    with st.expander("Cambiar el texto"):
        st.caption("La fecha, los productos y las cantidades salen del pedido aprobado. Para cambiarlos, pulsa "
                   "«Cambiar».")
        saludo = st.text_input("Saludo", value=base.saludo, max_chars=SALUDO_MAXIMO, key=f"saludo_{clave}")
        nota = st.text_area("Texto después del pedido (opcional)", value=base.nota, max_chars=NOTA_MAXIMA, height=80,
                            key=f"nota_{clave}")
        despedida = st.text_area("Despedida", value=base.despedida, max_chars=DESPEDIDA_MAXIMA, height=120,
                                 key=f"despedida_{clave}")
        mensaje = fuente.redactar(guardado, saludo=saludo, nota=nota, despedida=despedida)
        recordar = (mensaje.saludo, mensaje.despedida) != (base.saludo, base.despedida) and st.checkbox(
            "Usar este saludo y esta despedida siempre con este proveedor", key=f"recordar_{clave}")
    if any(map(parece_una_cantidad, (mensaje.saludo, mensaje.nota, mensaje.despedida))):
        st.warning("Parece que has escrito una cantidad en el texto. No cuenta como pedido: si quieres pedir más o "
                   "menos, pulsa «Cambiar» y corrige la línea.")
    return mensaje, recordar


def aprobar_texto(fuente, guardado, mensaje, recordar: bool) -> bool:
    if not intentar(fuente, fuente.aprobar_mensaje, guardado.id, mensaje):
        return False
    if recordar:
        fuente.recordar_textos(guardado.proveedor, {"saludo": mensaje.saludo, "despedida": mensaje.despedida})
    return True


def segunda_aprobacion(fuente, nombre: str, guardado) -> None:
    clave = f"mensaje_{guardado.id}_{guardado.proveedor}"
    aprobado = guardado.estado == "mensaje_aprobado"
    if aprobado:
        mensaje, recordar = guardado.mensaje, False
        st.success("2 de 2 · Mensaje aprobado. Todavía no se ha enviado.")
    else:
        mensaje, recordar = textos_del_mensaje(fuente, guardado, clave)
    st.markdown(f"**Para:** {direccion(mensaje)}  \n**Asunto:** {mensaje.asunto}")
    st.code(mensaje.cuerpo, language=None, wrap_lines=True)
    # Lo que pone la aplicación (destinatario, líneas y textos de la ficha) y, aparte, el mensaje con lo escrito.
    pulsado = {"visto": mensaje if aprobado else fuente.redactar(guardado), "escrito": (mensaje, recordar)}

    if fuente.simulada:
        if boton_con_bloqueo("Enviar (simulado)", clave, **pulsado, type="primary"):
            try:
                bien = aprobar_texto(fuente, guardado, mensaje, recordar) \
                    and intentar(fuente, fuente.marcar_enviado, guardado.id)
            finally:
                liberar(clave)
            if bien:
                hecho(fuente, f"Mensaje a {nombre} en el buzón ficticio. No ha salido ningún correo.",
                      ver=tarjeta_de(guardado))
    elif not aprobado:
        st.caption("Aprobarlo no lo envía. Después lo copias y lo mandas tú, por correo o por WhatsApp.")
        if boton_con_bloqueo("Aprobar mensaje", clave, **pulsado, type="primary"):
            try:
                bien = aprobar_texto(fuente, guardado, mensaje, recordar)
            finally:
                liberar(clave)
            if bien:
                hecho(fuente, f"Mensaje a {nombre} aprobado. Cópialo y envíalo tú: desde aquí no sale nada.",
                      ver=tarjeta_de(guardado))
    else:
        st.caption("Cópialo con el botón de la esquina, envíalo tú y vuelve para anotarlo.")
        if st.button("Ya lo he enviado", key=f"enviado_{clave}", type="primary") \
                and intentar(fuente, fuente.marcar_enviado, guardado.id):
            hecho(fuente, f"Anotado: el pedido a {nombre} está enviado.", ver=tarjeta_de(guardado))


def por_enviar(fuente, entregas) -> None:
    """Los pedidos aprobados que esperan su mensaje, con un enlace a cada tarjeta. `entregas`: (proveedor, día)."""
    faltan = [g for p, d in entregas if (g := fuente.pedido(p, d)) and g.estado in SIN_ENVIAR]
    if faltan:
        enlaces = " · ".join(f"[{literal(fuente.nombre_proveedor(g.proveedor))}]"
                             f"(#pedido-{proveedor_en_clave(tarjeta_de(g))})" for g in faltan)
        st.info(f"{'Queda 1 mensaje' if len(faltan) == 1 else f'Quedan {len(faltan)} mensajes'} por enviar: {enlaces}")


def pestana_pedidos(fuente) -> None:
    estado = con_cambios(fuente)
    st.markdown(f"Con lo que quedará al cerrar el **{dia_largo(fuente.hoy)}**.")
    if fuente.sin_ficha:
        st.warning(f"{len(fuente.sin_ficha)} productos no entran en el cálculo porque les falta algún dato: "
                   f"{', '.join(fuente.sin_ficha[:8])}{' y más' if len(fuente.sin_ficha) > 8 else ''}. "
                   "Complétalos en **Fichas**.")
    for p, aprendido, escrito in estado.consumos_dudosos():
        unidad = fuente.unidades[p]
        st.warning(f"**{p.capitalize()}**: según las compras se gastan {cantidad(aprendido, unidad)} por semana y en "
                   f"su ficha pone {cantidad(escrito, unidad)}. Puede que falten albaranes por subir. El cálculo usa "
                   "lo que dicen las compras.")
    con_productos = {x.proveedor for x in estado.local.productos.values()}
    proximas = {p: e[0].real for p in estado.local.proveedores if p in con_productos and (e := estado.proximas(p, 1))}
    if not proximas:
        st.info("Todavía no hay nada que calcular. Hacen falta productos con ficha, proveedores con sus días de "
                "reparto y alguna compra aprobada en la **Bandeja**. Mientras, prueba la demo con datos ficticios.")
        return
    if not fuente.simulada and not repositorio.dias_especiales(fuente.conn, fuente.hoy):
        st.info("No hay ningún festivo apuntado desde hoy. El cálculo tratará todos los días como normales, también "
                "para los repartos. Apúntalos en **Fichas**.")
    urgentes = llegadas(fuente, estado)
    aviso_revision(fuente)
    notas(fuente)
    apuntado(fuente)
    manana = fuente.hoy + timedelta(days=1)
    abiertos = st.session_state.setdefault("_pedidos_abiertos", set())
    toca = [p for p, d in proximas.items() if d == manana or p in abiertos]

    propuestas = [x for p in toca if fuente.pedido(p, proximas[p]) is None
                  and (x := proponer(estado, p, fuente.unidades))]
    dudosos = por_confirmar(estado, propuestas)
    if dudosos:
        # Con clave propia sigue abierto al contestar, aunque cambie el número del título.
        with st.expander(f"¿Cuadra lo que creemos que hay? {len(dudosos)} por mirar", key=f"cuadra_{fuente.simulada}"):
            st.caption("Es opcional. Son los que más cambiarían el pedido si la estimación falla: corrige solo los que "
                       "no cuadren, el día que quieras.")
            for p in dudosos:
                unidad, dias = fuente.unidades[p], estado.dias_sin_confirmar(p)
                a, b = st.columns([3, 1.3], vertical_alignment="bottom")
                valor = a.number_input(f"{p.capitalize()} ({unidad}) · sin confirmar desde hace {dias} días",
                                       min_value=0.0, step=PASO[unidad], value=round(estado.hay(p) / 1000, 1),
                                       key=f"duda_{fuente.hoy}_{p}_{estado.hay(p)}")
                if b.button("Es esto", key=f"duda_ok_{p}", use_container_width=True):
                    fuente.confirmar({p: round(valor * 1000)}, "correccion")
                    hecho(fuente, f"Anotado: {cantidad(round(valor * 1000), unidad)} de {p}.")
    if not toca:
        st.info("Mañana no reparte nadie, así que hoy no toca pedir.")
    entregas = [*((u.proveedor, u.entrega.real) for u in urgentes), *((p, proximas[p]) for p in toca)]
    por_enviar(fuente, entregas)
    for u in urgentes:
        tarjeta(fuente, estado, u.proveedor, u)
    for p in toca:
        tarjeta(fuente, estado, p)
    if len(entregas) > 1:
        por_enviar(fuente, entregas)
    resto = {p: d for p, d in proximas.items() if p not in toca}
    if resto:
        with st.expander("Los demás proveedores"):
            for p, d in resto.items():
                a, b = st.columns([3, 1.3], vertical_alignment="center")
                a.write(f"**{fuente.nombre_proveedor(p)}** reparte el {dia_largo(d)}. "
                        f"Se pide el {dia_corto(d - timedelta(days=1))}.")
                if b.button("Preparar ya", key=f"abrir_{p}", use_container_width=True):
                    abiertos.add(p)
                    st.rerun()


# --------------------------------------------------------------------------- enviados

def pestana_enviados(fuente) -> None:
    if fuente.simulada:
        st.write("**Buzón ficticio.** Aquí acaban los mensajes de la demo. No ha salido ningún correo de verdad.")
    else:
        st.write("Los mensajes que has aprobado y has dicho que enviaste. La aplicación no puede comprobarlo.")
    enviados = fuente.enviados()
    if not enviados:
        st.info("Todavía no hay ninguno.")
    limpios, total = fuente.sin_tocar()
    if total:
        st.metric("Correos aprobados sin tocar nada", f"{limpios} de {total}")
    for i, e in enumerate(enviados):
        cuando = e.cuando.astimezone(ZoneInfo("Europe/Madrid"))
        with st.expander(f"{e.proveedor} · {e.mensaje.asunto}", expanded=i == 0):
            st.caption(f"Para {direccion(e.mensaje)} · {cuando:%d/%m/%Y %H:%M}")
            st.text(e.mensaje.cuerpo)


# --------------------------------------------------------------------------- queda poco

def pestana_queda_poco(fuente) -> None:
    st.write("Avisa en cuanto veas que algo se acaba. Se corrige lo que creemos que hay y se prepara el pedido, que "
             "espera tu aprobación.")
    productos = fuente.estado.local.productos
    if not productos:
        st.info("No hay productos con ficha.")
        return
    p = st.selectbox("Queda poco de…", sorted(productos), index=None, placeholder="Elige un producto")
    if not p:
        return
    unidad = fuente.unidades[p]
    diario = fuente.estado.consumo.laborable(p)
    opciones = {"Nada": 0, f"Para medio día (unos {cantidad(round(diario / 2), unidad)})": round(diario / 2),
                f"Para un día (unos {cantidad(round(diario), unidad)})": round(diario), "Otra cantidad": None}
    elegida = st.radio("¿Cuánto quedará al cerrar hoy?", list(opciones))
    hay = opciones[elegida]
    if hay is None:
        hay = round(1000 * st.number_input(f"Cantidad ({unidad})", min_value=0.0, step=PASO[unidad]))
    if st.button("Preparar el pedido", type="primary"):
        fuente.confirmar({p: hay}, "queda_poco")
        proveedor = fuente.estado.local.productos[p].proveedor
        st.session_state.setdefault("_pedidos_abiertos", set()).add(proveedor)
        hecho(fuente, aviso_queda_poco(fuente, p, proveedor))


def aviso_queda_poco(fuente, p: str, proveedor: str) -> str:
    propuesta = proponer(fuente.estado, proveedor, fuente.unidades)
    nombre = fuente.nombre_proveedor(proveedor)
    if propuesta is None:
        return f"Anotado, pero {nombre} no tiene próximas entregas."
    linea = next(x for x in (*propuesta.lineas, *propuesta.sin_pedir) if x.producto == p)
    llega = dia_corto(propuesta.entrega.real)
    if fuente.pedido(proveedor, propuesta.entrega.real):
        return (f"Anotado. El pedido a {nombre} para el {llega} ya está decidido: pulsa «Cambiar» en Pedidos si "
                "quieres añadir más.")
    if not linea.formatos:
        return f"Anotado. Con lo que hay de {p} se llega a la entrega siguiente, así que no se pide."
    texto = (f"Borrador listo en Pedidos: {p}, {texto_compra(fuente, proveedor, linea, linea.formatos)}, a "
             f"{nombre}, para el {llega}.")
    if (propuesta.entrega.real - fuente.hoy).days - 1 > linea.dias_que_dura:
        texto += f" Ojo: se acabará antes de que llegue el {llega}."
    return texto


# --------------------------------------------------------------------------- conteo

def pestana_conteo(fuente) -> None:
    st.write("Una vez por semana, mejor el **domingo al cerrar**, cuenta lo que hay. Sirve para corregir lo que "
             "creemos que queda y para ver cuánto se desvía.")
    st.caption("No enseñamos nuestra estimación hasta que guardes, para que no influya. Deja vacío lo que no cuentes.")
    productos = fuente.estado.local.productos
    if not productos:
        st.info("No hay productos con ficha.")
        return
    with st.form("conteo", border=False):
        contado = {}
        for proveedor in sorted({x.proveedor for x in productos.values()}):
            st.markdown(f"**{fuente.nombre_proveedor(proveedor)}**")
            for i, p in enumerate(sorted(p for p, x in productos.items() if x.proveedor == proveedor)):
                if i % 2 == 0:       # una fila cada dos, para que en el móvil salgan en orden
                    columnas = st.columns(2)
                contado[p] = columnas[i % 2].number_input(
                    f"{p.capitalize()} ({fuente.unidades[p]})", min_value=0.0, step=PASO[fuente.unidades[p]],
                    value=None, key=f"conteo_{fuente.simulada}_{fuente.hoy}_{p}", placeholder="Sin contar")
        guardar = st.form_submit_button("Guardar conteo", type="primary")
    if guardar:
        cantidades = {p: round(v * 1000) for p, v in contado.items() if v is not None}
        if not cantidades:
            st.warning("No has contado ningún producto.")
        else:
            st.session_state["_conteo"] = (fuente.simulada, fuente.hoy, fuente.confirmar(cantidades, "conteo"))
            hecho(fuente, f"Conteo guardado: {len(cantidades)} productos corregidos.")
    if (ultimo := st.session_state.get("_conteo")) and ultimo[:2] == (fuente.simulada, fuente.hoy):
        comparacion(fuente, ultimo[2])


def comparacion(fuente, conteos: list[Conteo]) -> None:
    st.subheader("Contado frente a estimado")
    productos = fuente.estado.local.productos
    filas = [{"Producto": c.producto.capitalize(), "Contado": cantidad(c.contado, fuente.unidades[c.producto]),
              "Estimado": cantidad(c.estimado, fuente.unidades[c.producto]),
              "Diferencia (€)": round((c.contado - c.estimado) * productos[c.producto].coste, 2)} for c in conteos]
    tabla = pd.DataFrame(filas).sort_values("Diferencia (€)", key=abs, ascending=False)
    if raros := [c.producto for c in conteos if c.contado > productos[c.producto].maximo]:
        st.warning(f"Revisa {', '.join(raros)}: has contado más de lo que cabe. Si es un error, cuéntalo otra vez.")
    a, b = st.columns(2)
    a.metric("Falta respecto a lo estimado", eur(-sum(f["Diferencia (€)"] for f in filas if f["Diferencia (€)"] < 0)))
    b.metric("Sobra respecto a lo estimado", eur(sum(f["Diferencia (€)"] for f in filas if f["Diferencia (€)"] > 0)))
    st.dataframe(tabla, hide_index=True, use_container_width=True)
    st.caption("Si falta, se ha gastado o tirado más de lo previsto. El cálculo ya usa lo contado.")


# --------------------------------------------------------------------------- revisión

def aviso_revision(fuente) -> None:
    """Solo avisa si toca y hay algo que mirar."""
    r = fuente.revision()
    n = len(fuente.sugerencias()) + len(fuente.textos_pendientes()) + len(r.desvios)
    if r.toca and n:
        st.info(f"Toca revisar las correcciones: {'1 cosa' if n == 1 else f'{n} cosas'} por mirar en **Revisión**.")


def de_cada(iguales: int, total: int) -> str:
    return f"{iguales} de {total}" if total else "Sin datos"


def pestana_revision(fuente) -> None:
    r = fuente.revision()
    st.write("Lo que has corregido y contado, junto. Las preguntas esperan aquí para no interrumpir el pedido de cada "
             "día. Nada cambia si no contestas.")
    if r.ultima:
        st.caption(f"Última revisión: {dia_largo(r.ultima)}. La siguiente, el {dia_largo(r.proxima)}.")

    for columna, etiqueta, ahora, antes in zip(
            st.columns(2), ("Cantidades aprobadas sin cambiar", "Correos enviados sin tocar"),
            ((r.ahora.lineas_iguales, r.ahora.lineas), (r.ahora.correos_iguales, r.ahora.correos)),
            ((r.antes.lineas_iguales, r.antes.lineas), (r.antes.correos_iguales, r.antes.correos)), strict=True):
        columna.metric(etiqueta, de_cada(*ahora))
        if antes[1]:
            columna.caption(f"En el periodo anterior, {de_cada(*antes)}.")

    st.subheader("Preguntas")
    sugerencias, textos = fuente.sugerencias(), fuente.textos_pendientes()
    for s in sugerencias.values():
        pregunta(fuente, s)
    for proveedor, repetidos in textos.items():
        pregunta_textos(fuente, proveedor, repetidos)
    if not sugerencias and not textos:
        st.write("No hay ninguna. Salen al corregir tres veces seguidas un producto o al escribir dos veces lo mismo "
                 "a un proveedor.")

    if r.desvios:
        st.subheader("No cuadra con el conteo")
        for p, desvio in sorted(r.desvios.items(), key=lambda x: x[1]):
            pct = round(100 * abs(desvio))
            st.write(f"**{p.capitalize()}**: en los tres últimos conteos había menos de lo estimado, un {pct} % de "
                     "media. Se gasta o se tira más de lo que creemos." if desvio < 0 else
                     f"**{p.capitalize()}**: en los tres últimos conteos había más de lo estimado, un {pct} % de "
                     "media. Puede que falte por subir algún albarán, o que se gaste menos.")
        st.caption("Cada conteo ya corrige lo que hay. Si cuentas los domingos, corrige también el gasto previsto.")

    if r.cambiadas:
        with st.expander(f"Ver lo que has cambiado ({len(r.cambiadas)})"):
            st.dataframe(pd.DataFrame([{
                "Producto": d.producto.capitalize(),
                "Propuesto": cantidad(d.propuesta * d.formato, fuente.unidades[d.producto]),
                "Aprobado": cantidad(d.decidida * d.formato, fuente.unidades[d.producto]),
                "Por qué": MOTIVOS.get(d.motivo, "Sin decir")} for d in r.cambiadas]),
                hide_index=True, use_container_width=True)

    cada = st.selectbox("La siguiente revisión", list(FRECUENCIAS), index=list(FRECUENCIAS).index(r.cada_dias),
                        format_func=FRECUENCIAS.get)
    if st.button("Dar por hecha la revisión", type="primary"):
        fuente.cerrar_revision(cada)
        hecho(fuente, "Revisión hecha. Lo que no hayas contestado seguirá aquí.")


# --------------------------------------------------------------------------- fichas

POR_TANDA = 10


def productos_pendientes(fuente) -> None:
    """Lo que ya está aprobado y sin producto, propuesto para crearlo de una vez."""
    todos = pendientes.listar(fuente.conn)
    if not todos:
        return
    st.markdown(f"**{len(todos)} {'compra' if len(todos) == 1 else 'compras distintas'} sin producto.** Sin él no "
                "cuentan para precios ni pedidos. Revisa la propuesta y desmarca lo que no sea un producto.")
    st.caption("«Trae» es cuántos kg, l o unidades vienen en cada unidad que compras: una caja de 6 botellas de 1 l "
               "trae 6.")
    primero = 0
    if len(todos) > POR_TANDA:
        primero = st.selectbox("Cuáles ver", range(0, len(todos), POR_TANDA), key=f"pend_desde_{len(todos)}",
                               format_func=lambda i: f"De la {i + 1} a la {min(i + POR_TANDA, len(todos))}")
    tanda = todos[primero:primero + POR_TANDA]
    with st.form("pendientes"):
        elegidos = []
        for x in tanda:
            with st.container(border=True):
                crear = st.checkbox(literal(f"{x.descripcion} · {x.proveedor}"),
                                    value=x.es_producto and x.factor is not None, key=f"pend_{x.clave}")
                if x.unidad:
                    st.caption(literal(f"Se compra por: {x.unidad}"))
                a, b, c, d = st.columns([3, 2, 1.3, 1.5])
                nombre = a.text_input("Producto", value=x.nombre, max_chars=120, key=f"pend_n_{x.clave}")
                categoria = b.text_input("Categoría", value=x.categoria, max_chars=60, key=f"pend_c_{x.clave}")
                base = c.selectbox("Unidad", UNIDADES_BASE, index=UNIDADES_BASE.index(x.unidad_base),
                                   key=f"pend_u_{x.clave}")
                factor = d.number_input("Trae", min_value=0.0, value=x.factor, format="%g", placeholder="¿Cuánto?",
                                        key=f"pend_f_{x.clave}")
                if crear:
                    elegidos.append(pendientes.Confirmado(x, nombre, categoria, base, factor))
        if st.form_submit_button("Crear los marcados", type="primary"):
            if not elegidos:
                st.warning("Marca al menos uno.")
                return
            try:
                n = pendientes.crear(fuente.conn, elegidos)
            except ValueError as e:
                fuente.conn.rollback()
                st.error(literal(str(e)))
            else:
                hecho(fuente, f"Hecho: {n} {'línea ya tiene' if n == 1 else 'líneas ya tienen'} producto.")


def producto_a_mano(fuente) -> None:
    with st.expander("Añadir un producto a mano", icon=":material/add:"):
        with st.form("producto_a_mano", clear_on_submit=True, border=False):
            a, b, c = st.columns([3, 2, 1.3])
            nombre = a.text_input("Nombre del producto", max_chars=120)
            categoria = b.text_input("Categoría del producto", max_chars=60, placeholder="despensa, bebidas…")
            base = c.selectbox("Se mide en", UNIDADES_BASE)
            if st.form_submit_button("Añadir"):
                try:
                    crear_producto(fuente.conn, nombre, categoria, base)
                except ValueError as e:
                    st.error(str(e))
                else:
                    hecho(fuente, "Producto añadido.")


def ficha_de_producto(fuente) -> None:
    """Un producto cada vez y con casillas: en la tabla que había antes no siempre se podía escribir."""
    productos = {r["id"]: r for r in repositorio.fichas_producto(fuente.conn)}
    if not productos:
        st.info("Todavía no hay productos. Créalos desde tus compras ya aprobadas, aquí encima, o añade uno a mano.")
        return
    sin_rellenar = {i for i, r in productos.items() if r["vida_util_dias"] is None or r["maximo_almacen"] is None}
    st.caption(f"Sin rellenar: {len(sin_rellenar)} de {len(productos)}. Lo que no sepas, déjalo vacío.")
    ids, antes = list(productos), st.session_state.get("_ficha_elegido")
    # La clave cambia cuando se rellena uno: sin eso, el cuadro seguiría diciendo «sin rellenar».
    elegido = st.selectbox("Producto", ids, index=ids.index(antes) if antes in ids else 0,
                           key=f"ficha_producto_{hash(frozenset(sin_rellenar))}",
                           format_func=lambda i: productos[i]["nombre"] + (" · sin rellenar" * (i in sin_rellenar)))
    st.session_state["_ficha_elegido"] = elegido
    r = productos[elegido]
    unidad = r["unidad_base"]
    with st.form(f"producto_{elegido}"):
        def casilla(sitio, campo: str, etiqueta: str, minimo, ayuda: str | None = None):
            tipo = type(minimo)
            actual = None if r[campo] is None else tipo(r[campo])
            return sitio.number_input(etiqueta, min_value=minimo, value=actual, step=tipo(1), help=ayuda,
                                      format="%d" if tipo is int else "%g", placeholder="Vacío",
                                      key=f"{campo}_{elegido}")

        a, b = st.columns(2)
        valores = {
            "vida_util_dias": casilla(a, "vida_util_dias", "Aguanta (días)", 1),
            "maximo_almacen": casilla(b, "maximo_almacen", f"Cabe como mucho ({unidad})", 0.001),
            "consumo_semana": casilla(a, "consumo_semana", f"Gasto semanal ({unidad})", 0.0,
                                      "Solo hace falta hasta tener cuatro semanas de compras."),
            "coste_de_faltar": casilla(b, "coste_de_faltar", f"Margen perdido (€ por {unidad})", 0.0,
                                       "Lo que se deja de ganar por cada uno que falta."),
            "peso_pieza": casilla(a, "peso_pieza", "Pesa cada pieza (kg)", 0.001,
                                  "Sirve para entender «quedan 8 plátanos».") if unidad == "kg" else r["peso_pieza"],
        }
        if st.form_submit_button("Guardar"):
            repositorio.guardar_ficha_producto(fuente.conn, elegido, **valores)
            hecho(fuente, f"{r['nombre'].capitalize()}: guardado.")


def pestana_fichas(fuente) -> None:
    if fuente.simulada:
        st.info("En la demo las fichas no se cambian. Con tus datos, aquí se rellena cuánto aguanta cada producto, "
                "cuánto cabe, los días de reparto y los festivos.")
        return
    conn = fuente.conn
    st.subheader("Productos")
    productos_pendientes(fuente)
    ficha_de_producto(fuente)
    producto_a_mano(fuente)
    for p, factor in sorted(fuente.estado.ajustes.items()):
        if factor != 1:
            a, b = st.columns([3, 1.3], vertical_alignment="center")
            a.write(f"**{p.capitalize()}** se propone con un {100 * (factor - 1):+.0f} %, por el ajuste que aceptaste.")
            if b.button("Quitar ajuste", key=f"quitar_ajuste_{p}", use_container_width=True):
                fuente.quitar_ajuste(p)
                hecho(fuente, f"{p.capitalize()} vuelve al cálculo normal.")

    st.subheader("Proveedores")
    for r in repositorio.fichas_proveedor(conn):
        with st.expander(r["nombre"] + ("" if r["dias_reparto"] else " · faltan sus días de reparto")):
            dias = st.multiselect("Días de reparto", DIAS_SEMANA, default=r["dias_reparto"], key=f"dias_{r['id']}",
                                  placeholder="Elige uno o varios")
            minimo = st.number_input("Pedido mínimo (€)", min_value=0.0, value=r["pedido_minimo"], key=f"min_{r['id']}")
            correo = st.text_input("Correo para pedidos", value=r["email_pedidos"] or "", key=f"correo_{r['id']}")
            contacto = st.text_input("Persona de contacto", value=r["contacto"], max_chars=SALUDO_MAXIMO,
                                     key=f"contacto_{r['id']}", help="Solo el nombre: el correo empieza por «Hola, …».")
            saludo = st.text_input("Saludo", value=r["saludo"], max_chars=SALUDO_MAXIMO, key=f"saludo_ficha_{r['id']}",
                                   placeholder=Trato(contacto).general(r["nombre"]))
            fijo = st.text_area("Texto que va siempre después del pedido", value=r["texto_fijo"], max_chars=NOTA_MAXIMA,
                                height=80, key=f"texto_ficha_{r['id']}")
            despedida = st.text_area("Despedida", value=r["despedida"], max_chars=DESPEDIDA_MAXIMA, height=120,
                                     key=f"despedida_ficha_{r['id']}", placeholder=DESPEDIDA)
            if st.button("Guardar", key=f"guardar_prov_{r['id']}"):
                try:
                    repositorio.guardar_ficha_proveedor(conn, r["id"], dias, minimo, correo,
                                                        Trato(contacto, saludo, despedida, fijo))
                except ValueError as e:
                    st.error(str(e))
                else:
                    hecho(fuente, f"{r['nombre']}: guardado.")

    st.subheader("Festivos y días especiales")
    for r in repositorio.dias_especiales(conn, fuente.hoy):
        a, b = st.columns([3, 1.3], vertical_alignment="center")
        extra = f", {r['extra_pct']:+.0f} %" if r["extra_pct"] else ""
        a.write(f"{dia_largo(r['fecha'])} · {r['nombre']} ({r['tipo']}{extra})")
        if b.button("Quitar", key=f"quitar_{r['fecha']}"):
            repositorio.borrar_dia_especial(conn, r["fecha"])
            hecho(fuente, "Día quitado.")
    with st.form("dia_especial", clear_on_submit=True):
        a, b = st.columns(2)
        fecha = a.date_input("Fecha", value=fuente.hoy, format="DD/MM/YYYY")
        tipo = b.selectbox("Tipo", ["festivo", "cerrado", "especial"])
        nombre = a.text_input("Nombre", placeholder="Por ejemplo, grupo de 20")
        extra = b.number_input("Cuánto más se espera (%)", value=0.0, step=5.0)
        st.caption("Festivo: se vende como un fin de semana y no hay reparto. Cerrado: ni ventas ni reparto.")
        if st.form_submit_button("Añadir día"):
            repositorio.guardar_dia_especial(conn, fecha, tipo, nombre or tipo, extra)
            hecho(fuente, "Día añadido.")


# --------------------------------------------------------------------------- pantalla

configurar("Pedidos")
titulo("Pedidos")
fuente = elegir_fuente()
try:
    # El hueco está siempre, con aviso o sin él: si apareciera y desapareciera, las pestañas volverían a la primera.
    hueco = st.container()
    if aviso := st.session_state.pop("_pedidos_aviso", None):
        hueco.success(aviso)
    pedidos, poco, conteo, revision, enviados, fichas = st.tabs(
        ["Pedidos", "Queda poco", "Conteo semanal", "Revisión", "Enviados", "Fichas"])
    with pedidos:
        pestana_pedidos(fuente)
    with poco:
        pestana_queda_poco(fuente)
    with conteo:
        pestana_conteo(fuente)
    with revision:
        pestana_revision(fuente)
    with enviados:
        pestana_enviados(fuente)
    with fichas:
        pestana_fichas(fuente)
finally:
    # Volver a dibujar corta la pasada a medias: sin esto la conexión se quedaría abierta, con sus tablas cogidas.
    if not fuente.simulada:
        fuente.conn.close()
