"""Piezas compartidas por las pantallas: acceso con PIN, conexión, lector y almacén de fotos."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import streamlit as st
from mensajes import dar_formato

from comanda import marca
from comanda.acceso import PuertaPin
from comanda.almacen import google_auth
from comanda.almacen.drive import AlmacenGoogleDrive, credenciales, servicio_drive
from comanda.almacen.fotos import AlmacenFotos, AlmacenLocal
from comanda.captura import repositorio
from comanda.captura.lectores import Lector, lector_por_defecto
from comanda.db.conexion import conectar
from comanda.db.reserva import SEGUNDOS_EN_REPOSO, Reserva

RAIZ_FOTOS = Path(os.environ.get("COMANDA_FOTOS", "fotos"))

# Los apartados, en el orden del menú: nombre -> (archivo, símbolo).
APARTADOS = {
    "Subir": ("subir.py", ":material/upload:"),
    "Bandeja": ("pantallas/1_Bandeja.py", ":material/inbox:"),
    "Precios": ("pantallas/4_Precios.py", ":material/sell:"),
    "Pedidos": ("pantallas/5_Pedidos.py", ":material/shopping_cart:"),
    "Calendario": ("pantallas/6_Calendario.py", ":material/calendar_month:"),
    "Ajustes": ("pantallas/2_Ajustes.py", ":material/settings:"),
}


def titulo(nombre: str) -> None:
    """El título de la pantalla, con el mismo símbolo que su entrada del menú."""
    st.title(f"{APARTADOS[nombre][1]} {nombre}")


def poner_logo() -> None:
    """Lo pone el arranque y no cada pantalla: así sigue a la vista mientras carga la siguiente."""
    aspecto = marca.activa()
    st.logo(str(aspecto.logo_menu), size="large", icon_image=str(aspecto.icono))


def configurar(titulo: str, ancho: bool = False) -> None:
    """`ancho`: la pantalla usa todo el ancho, una vez dentro. La del PIN se queda centrada."""
    aspecto = marca.activa()
    st.set_page_config(page_title=f"{aspecto.nombre} · {titulo}", page_icon=str(aspecto.favicon),
                       layout="wide" if ancho and st.session_state.get("_autenticado") else "centered")
    dar_formato()
    if aspecto.css:
        st.html(f"<style>{aspecto.css}</style>")
    st.session_state["_pasada"] = _pasada() + 1
    st.session_state["_pasada_entera"] = True
    _acceso(aspecto)
    if st.session_state.get("_lector_demo", None) is None:
        st.session_state["_lector_demo"] = lector().nombre == "demo"
    if st.session_state["_lector_demo"]:
        with st.container(key="fijo_modo_demo"):
            st.warning("**Modo demo.** No se llama a ningún modelo: las lecturas son datos ficticios "
                       "elegidos por la huella de la foto. Con `ANTHROPIC_API_KEY` se activa la lectura real.")


def _acceso(aspecto: marca.Marca) -> None:
    pin = os.environ.get("COMANDA_PIN")
    if not pin:
        st.error("Falta definir `COMANDA_PIN`. Mira el README, sección «Probar desde el móvil».")
        st.stop()
    if st.session_state.get("_autenticado"):
        return
    st.image(str(aspecto.logo_acceso), width=300)
    with st.form("acceso", border=False):       # con formulario, cada envío cuenta una vez
        intento = st.text_input("PIN", type="password")
        enviado = st.form_submit_button("Entrar", type="primary")
    puerta = _puerta()
    if enviado and intento:
        if puerta.probar(intento, pin):
            st.session_state["_autenticado"] = True
            st.rerun()
        st.error("PIN incorrecto." if not puerta.espera() else
                 f"Demasiados intentos. Prueba otra vez dentro de {puerta.espera()} segundos.")
    st.stop()


@st.cache_resource
def _puerta() -> PuertaPin:
    """Una para todo el proceso: abrir otra pestaña no da más intentos."""
    return PuertaPin()


@st.cache_resource
def lector() -> Lector:
    return lector_por_defecto()


@st.cache_resource
def cliente_agente():
    """El cliente de la API para el agente de compras. None si no hay clave: la demo usa respuestas preparadas."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    return anthropic.Anthropic(timeout=45, max_retries=2)


@st.cache_resource
def almacen_local() -> AlmacenFotos:
    return AlmacenLocal(RAIZ_FOTOS)


def almacen_nube() -> AlmacenFotos | None:
    """Google Drive, si hay cliente OAuth y la persona ya autorizó el acceso (pantalla Ajustes)."""
    cliente = google_auth.credenciales_cliente()
    if cliente is None:
        return None
    with conexion() as conn:
        token = google_auth.cargar_token(conn)
    return _almacen_drive(cliente, token) if token else None


@st.cache_resource(ttl=3000)
def _almacen_drive(cliente: tuple[str, str], token: str) -> AlmacenGoogleDrive:
    return AlmacenGoogleDrive(servicio_drive(credenciales(cliente[0], cliente[1], token)))


@st.cache_data(ttl=300, show_spinner=False)
def estado_drive() -> tuple[str, str]:
    """(estado, explicación) de la conexión con Drive; se consulta a Google como mucho cada 5 minutos."""
    cliente = google_auth.credenciales_cliente()
    with conexion() as conn:
        token = google_auth.cargar_token(conn)
    return google_auth.estado_conexion(cliente, token)


def aviso_drive() -> None:
    """Línea de estado de Drive al principio de la pantalla de captura."""
    estado, texto = estado_drive()
    if estado == "conectado":
        st.caption("☁️ Drive conectado: cada foto se copia a Google Drive.")
    elif estado == "sin_cliente":
        st.caption("☁️ Drive sin configurar: las fotos se guardan solo en este equipo.")
    else:
        accion = "conectes" if estado == "sin_token" else "reconectes"
        st.warning(f"☁️ {texto} Las fotos se guardan solo en este equipo hasta que lo {accion}.")
        st.page_link("pantallas/2_Ajustes.py", label="Conectar Google Drive", icon="🔗")


def boton_con_bloqueo(etiqueta: str, clave: str, disabled: bool = False, *, visto=None, escrito=None,
                      **kwargs) -> bool:
    """Botón que se desactiva en cuanto se pulsa y hasta que la acción termina, para no lanzarla dos veces.

    Funciona en dos pasadas: al pulsar guarda una marca y vuelve a dibujar la pantalla con el botón ya
    desactivado; esa segunda pasada devuelve True y es la que debe hacer el trabajo. Quien llama debe
    llamar a `liberar(clave)` al terminar (en un `finally`).

    Una pulsación solo vale para lo que había delante al pulsar:
    - `visto`: lo que enseña la aplicación (el documento, la propuesta, el mensaje). Si al pulsar ya no es lo
      que se había dibujado, no se hace nada, se dice y se enseña lo nuevo.
    - `escrito`: lo que ha puesto la persona. No puede cambiar entre la pulsación y el trabajo.
    - La marca solo sirve en la pasada siguiente y se gasta al usarla. Si algo la corta, hay que pulsar otra vez.
    `clave` debe llevar el identificador de lo que se decide, para que el botón de uno no sea el de otro.
    """
    estado = st.session_state
    visto = _huella(visto)
    ahora = (visto, _huella(escrito))
    anterior, estado[f"_visto_{clave}"] = estado.get(f"_visto_{clave}", visto), visto
    ocupado = esta_ocupado(clave)
    marca = estado.pop(f"_ocupado_{clave}", None)
    valida = ocupado and not disabled and marca[1] == ahora
    if ocupado and not valida:
        st.warning(CAMBIADO)
    estado["_ultimo_disabled"] = disabled or valida  # para los tests
    if st.button(etiqueta, key=f"btn_{clave}", disabled=disabled or valida, **kwargs) and not valida:
        if anterior != visto:
            st.warning(CAMBIADO)
        else:
            estado[f"_ocupado_{clave}"] = (_pasada(), ahora)
            st.rerun()
    return valida


CAMBIADO = "Esto ha cambiado mientras pulsabas, así que no se ha hecho nada. Míralo y vuelve a pulsar."


def _huella(contenido) -> str:
    return hashlib.sha256(repr(contenido).encode("utf-8", "replace")).hexdigest()


def _pasada() -> int:
    """Cuántas veces se ha dibujado una pantalla en esta sesión. La cuenta `configurar`."""
    return st.session_state.get("_pasada", 0)


def parte_redibujada() -> None:
    """La llama al empezar una parte de la pantalla que se redibuja sola (`st.fragment`).

    Esa pasada también cuenta, para que una pulsación cortada no siga valiendo. Cuando se dibuja la pantalla
    entera, ya la ha contado `configurar`.
    """
    if not st.session_state.pop("_pasada_entera", False):
        st.session_state["_pasada"] = _pasada() + 1


def cuantos_pendientes() -> int:
    """Documentos por revisar, para el menú. Si no se puede saber, el menú sale sin número."""
    try:
        with conexion() as conn:
            return repositorio.cuantos_pendientes(conn)
    except Exception:  # noqa: BLE001 - el fallo, si lo hay, ya lo dirá la pantalla
        return 0


def liberar(clave: str) -> None:
    st.session_state.pop(f"_ocupado_{clave}", None)


def esta_ocupado(clave: str) -> bool:
    """Si el botón se pulsó en la pasada anterior (o en esta) y su trabajo está por hacer."""
    marca = st.session_state.get(f"_ocupado_{clave}")
    return marca is not None and _pasada() - marca[0] <= 1


def conexion_propia(**opciones):
    """Conexión nueva a la base de datos, para quien la guarda y la cierra."""
    try:
        return conectar(**opciones)
    except Exception as exc:  # noqa: BLE001
        st.error(f"No se pudo conectar a la base de datos: {exc}")
        st.stop()


@st.cache_resource
def _reserva() -> Reserva:
    # Sin consultas preparadas: una conexión que dura no debe recordar cómo eran las tablas antes de una migración.
    return Reserva(lambda: conexion_propia(prepare_threshold=None))


def conexion():
    """Conexión para un `with`: confirma al salir bien y deshace si hay error. Se reutiliza entre pantallas."""
    return _reserva().prestar(SEGUNDOS_EN_REPOSO)
