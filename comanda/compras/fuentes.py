"""De dónde salen los datos de la pantalla Pedidos: el restaurante ficticio o la base de datos.

Las dos fuentes ofrecen lo mismo, así que la pantalla no distingue. La ficticia vive en memoria y
nunca se guarda. Ninguna envía correos de verdad: la ficticia los deja en un buzón de mentira y la
real anota que la persona ya lo ha enviado por su cuenta.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import lru_cache
from statistics import median
from typing import Protocol
from zoneinfo import ZoneInfo

from comanda.compras.agente import Entendido
from comanda.compras.aprender import Decision, Sugerencia, sugerir, textos_repetidos
from comanda.compras.apuntes import Apunte, con_apuntes
from comanda.compras.escenario import ProductoCompra, cargar_escenario, cargar_parametros
from comanda.compras.estado import Estado
from comanda.compras.mensaje import Enviado, EnvioNoPermitido, Mensaje, Trato, redactar
from comanda.compras.propuesta import Propuesta
from comanda.compras.recepcion import HAY_URGENTE, Recepcion
from comanda.compras.revision import Cifras, Conteo, Revision, cifras, desvios
from comanda.compras.simulador import simular
from comanda.sinteticos import maestros, precios

DIAS_DEMO = {
    "Un jueves normal": date(2026, 3, 5),
    "Viene un grupo de 20 el sábado": date(2026, 9, 17),
    "El lunes es festivo y no hay reparto": date(2026, 10, 8),
}


@dataclass(frozen=True)
class Referencia:
    """Cómo llama el proveedor al producto y en qué lo vende."""

    nombre: str
    unidad_compra: str
    dias_del_precio: int | None = None      # antigüedad del precio; None si no hay fecha


@dataclass(frozen=True)
class PedidoGuardado:
    """Un pedido decidido. Pasa por aprobado, mensaje_aprobado y enviado, o se queda en descartado."""

    id: int
    proveedor: str
    entrega: date
    estado: str
    lineas: Mapping[str, int] = field(default_factory=dict)     # producto -> formatos
    importe: float = 0.0
    filas: tuple[tuple[str, int, str], ...] = ()    # (nombre del proveedor, formatos, unidad): lo que va en el mensaje
    mensaje: Mensaje | None = None                  # el aprobado
    repone: date | None = None                      # si es urgente, el día del pedido que no llegó entero
    llega: date | None = None                       # si el proveedor avisó de que viene otro día


class Fuente(Protocol):
    simulada: bool
    hoy: date
    estado: Estado
    unidades: Mapping[str, str]
    piezas: Mapping[str, int]                           # producto -> lo que pesa una pieza, en milésimas
    ofertas: Mapping[str, Sequence[ProductoCompra]]
    sin_ficha: Sequence[str]

    def referencia(self, producto: str, proveedor: str) -> Referencia: ...
    def nombre_proveedor(self, proveedor: str) -> str: ...
    def contacto(self, proveedor: str) -> str: ...
    def pedido(self, proveedor: str, entrega: date) -> PedidoGuardado | None: ...
    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
                motivos: Mapping[str, str] | None = None) -> int: ...
    def descartar(self, propuesta: Propuesta, motivo: str) -> None: ...
    def recepciones(self) -> list[Recepcion]: ...
    def recibir(self, pedido_id: int, llegaron: Mapping[str, int]) -> None: ...
    def corregir_recepcion(self, pedido_id: int) -> None: ...
    def retrasar(self, pedido_id: int, dia: date) -> None: ...
    def anular(self, pedido_id: int) -> None: ...
    def redactar(self, pedido: PedidoGuardado, *, saludo: str = "", nota: str | None = None,
                 despedida: str = "") -> Mensaje: ...
    def recordar_textos(self, proveedor: str, textos: Mapping[str, str]) -> None: ...
    def textos_por_aprender(self, proveedor: str) -> dict[str, str]: ...
    def responder_textos(self, proveedor: str, textos: Mapping[str, str]) -> None: ...
    def aprobar_mensaje(self, pedido_id: int, visto: Mensaje) -> None: ...
    def marcar_enviado(self, pedido_id: int) -> None: ...
    def enviados(self) -> list[Enviado]: ...
    def sugerencias(self) -> dict[str, Sugerencia]: ...
    def responder(self, sugerencia: Sugerencia, respuesta: str) -> float: ...
    def sin_tocar(self) -> tuple[int, int]: ...
    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]: ...
    def gastado_hoy(self) -> float: ...
    def registrar(self, entendido: Entendido) -> int: ...
    def apuntar(self, nota_id: int, apuntes: Sequence[Apunte]) -> bool: ...
    def apuntes(self) -> list[Apunte]: ...
    def quitar_apunte(self, apunte_id: int) -> None: ...
    def textos_pendientes(self) -> dict[str, dict[str, str]]: ...
    def revision(self) -> Revision: ...
    def cerrar_revision(self, cada_dias: int) -> None: ...


def decisiones(estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
               motivos: Mapping[str, str]) -> list[Decision]:
    """Todas las líneas propuestas, cambiadas o no, y las que añadió la persona."""
    propuestas = {x.producto for x in propuesta.lineas}
    return [Decision(x.producto, x.formatos, formatos.get(x.producto, 0),
                     estado.local.productos[x.producto].formato, x.calculo.al_llegar,
                     motivos.get(x.producto) if formatos.get(x.producto, 0) != x.formatos else None)
            for x in (*propuesta.lineas, *propuesta.sin_pedir)
            if x.producto in propuestas or formatos.get(x.producto, 0)]


@lru_cache(maxsize=1)
def _escenario():
    return cargar_escenario()


@lru_cache(maxsize=len(DIAS_DEMO))
def _simulado(hoy: date) -> tuple[Estado, dict[str, int]]:
    """El estado al cerrar ese día y lo que se recibió en él."""
    r = simular(_escenario(), "reglas", hasta=hoy)
    return r.estado, r.diario[-1].recibido


def _ofertas_ficticias(productos: Mapping[str, ProductoCompra]) -> dict[str, list[ProductoCompra]]:
    """Las alternativas del distribuidor que ya usa la pantalla Precios, al último precio normal."""
    observaciones, _, nombres = precios.generar()
    codigo = {i: c for i, c in enumerate(dict.fromkeys(a.proveedor for a in maestros.catalogo()), start=1)}
    vistos: dict[tuple[str, str], list[float]] = {}
    for o in observaciones:
        vistos.setdefault((nombres[o.producto_id], codigo[o.proveedor_id]), []).append(o.precio)
    ofertas: dict[str, list[ProductoCompra]] = {}
    for (producto, proveedor), serie in vistos.items():
        x = productos.get(producto)
        if x and proveedor != x.proveedor:
            precio = round(median(serie[-5:]) * x.formato / 1000, 2)
            ofertas.setdefault(producto, []).append(replace(x, proveedor=proveedor, precio_formato=precio))
    return ofertas


@dataclass
class FuenteFicticia:
    hoy: date
    simulada: bool = True
    sin_ficha: Sequence[str] = ()
    estado: Estado = field(init=False)
    _pedidos: dict[tuple[str, date], PedidoGuardado] = field(default_factory=dict)
    _enviados: list[Enviado] = field(default_factory=list)
    _decisiones: dict[int, list[Decision]] = field(default_factory=dict)   # por pedido, de viejo a nuevo
    _contestadas: dict[str, int] = field(default_factory=dict)             # producto -> última decisión ya contestada
    _tratos: dict[str, Trato] = field(default_factory=dict)
    _correos: dict[str, list[tuple[int, Mensaje]]] = field(default_factory=dict)  # (pedido, correo aprobado)
    _vistos: dict[str, int] = field(default_factory=dict)                  # proveedor -> último correo ya contestado
    _tocados: dict[int, bool] = field(default_factory=dict)                # pedido -> si se aprobó sin tocar el texto
    _notas: dict[int, Entendido] = field(default_factory=dict)             # las que faltan por confirmar
    _apuntes: list[Apunte] = field(default_factory=list)
    _conteos: dict[str, dict[date, Conteo]] = field(default_factory=dict)
    _revision: tuple[date | None, int] = (None, 7)                         # la última y cada cuántos días
    _llegadas: dict[int, dict[str, int]] = field(default_factory=dict)     # por pedido, lo que llegó
    _descontado: dict[int, dict[str, int]] = field(default_factory=dict)   # por pedido, lo que no vino, en milésimas
    _gastado: float = 0.0
    _ultimo_id: int = 0

    def __post_init__(self):
        origen, recibido = _simulado(self.hoy)
        # El restaurante no cambia; la existencia sí, porque se corrige en la pantalla.
        self.estado = replace(origen, ajustes={},
                              estimada=copy.deepcopy(origen.estimada, {id(origen.local): origen.local}))
        # Tres pedidos anteriores inventados en los que se pidió más tomate, para que la demo enseñe la pregunta.
        self._decisiones = {-i: [Decision("tomate", 16, n, 1000, 4000, "costumbre", -i)]
                            for i, n in ((3, 18), (2, 19), (1, 18))}
        self._tratos = {c: Trato(p.contacto) for c, p in origen.local.proveedores.items()}
        # Y dos correos anteriores inventados con la misma frase, para que pregunte si la deja fija.
        self._correos = {"HVC": [(i, self._redactar("HVC", self.hoy, (), nota="Dejadlo en la cámara, por favor."))
                                 for i in (-2, -1)]}
        # Y tres conteos anteriores inventados en los que siempre había menos aguacate de lo estimado.
        self._conteos = {"aguacate": {self.hoy - timedelta(weeks=n): Conteo("aguacate", contado, 5000)
                                      for n, contado in ((3, 3800), (2, 4000), (1, 3900))}}
        self._sin_apuntes = self.estado
        self.unidades = {n: p.unidad_base for n, p in maestros.productos().items()}
        self.piezas = {n: round(kg * 1000) for n, kg in cargar_parametros()["pesa_una_pieza"].items()}
        self.ofertas = _ofertas_ficticias(origen.local.productos)
        self._referencias = {}
        for a in maestros.catalogo():
            self._referencias.setdefault(a.producto, Referencia(a.nombre_en_documento, a.unidad_compra))
        # El café llegaba hoy: sirve para enseñar qué pasa si no llega entero.
        cafe = {p: c // origen.local.productos[p].formato for p, c in recibido.items()
                if origen.local.productos[p].proveedor == "TCN"}
        if cafe:
            self._pedidos["TCN", self.hoy] = self._nuevo_pedido(-9, "TCN", self.hoy, cafe, self.estado, "enviado")

    def referencia(self, producto: str, proveedor: str) -> Referencia:
        return self._referencias[producto]

    def nombre_proveedor(self, proveedor: str) -> str:
        return self.estado.local.proveedores[proveedor].nombre

    def contacto(self, proveedor: str) -> str:
        return self._tratos[proveedor].contacto

    def pedido(self, proveedor: str, entrega: date) -> PedidoGuardado | None:
        return self._pedidos.get((proveedor, entrega))

    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
                motivos: Mapping[str, str] | None = None) -> int:
        lineas = {p: n for p, n in formatos.items() if n > 0}
        if not lineas:
            raise ValueError("Un pedido sin líneas no se aprueba: descártalo.")
        clave = (propuesta.proveedor, propuesta.entrega.real)
        vivo = self._pedidos.get(clave)
        if vivo and vivo.estado != "descartado":
            if vivo.lineas != lineas:
                raise EnvioNoPermitido("Ya hay otro pedido aprobado para esa entrega, con otras cantidades.")
            return vivo.id
        nuevo = replace(self._nuevo_pedido(self._id(), *clave, lineas, estado, "aprobado"),
                        repone=propuesta.repone[1] if propuesta.repone else None)
        self._pedidos[clave] = nuevo
        self._decisiones[nuevo.id] = [replace(d, id=self._id())
                                      for d in decisiones(estado, propuesta, formatos, motivos or {})]
        self._rehacer_en_camino(estado)
        return nuevo.id

    def _nuevo_pedido(self, i: int, proveedor: str, entrega: date, lineas: Mapping[str, int], estado: Estado,
                      situacion: str) -> PedidoGuardado:
        importe = sum(n * estado.local.productos[p].precio_formato for p, n in lineas.items())
        refs = {p: self.referencia(p, proveedor) for p in lineas}
        return PedidoGuardado(i, proveedor, entrega, situacion, lineas, round(importe, 2),
                              tuple((refs[p].nombre, n, refs[p].unidad_compra) for p, n in lineas.items()))

    def recepciones(self) -> list[Recepcion]:
        return [Recepcion(p.id, p.proveedor, p.llega or p.entrega, p.lineas,
                          {q: self.referencia(q, p.proveedor).unidad_compra for q in p.lineas},
                          llegaron=self._llegadas.get(p.id))
                for p in self._pedidos.values() if p.estado == "enviado" and (p.llega or p.entrega) <= self.hoy]

    def recibir(self, pedido_id: int, llegaron: Mapping[str, int]) -> None:
        self.corregir_recepcion(pedido_id)
        self._llegadas[pedido_id] = dict(llegaron)
        self._descontar(pedido_id, llegaron)

    def corregir_recepcion(self, pedido_id: int) -> None:
        suyo = self._buscar(pedido_id)
        if any(p.repone == suyo.entrega and p.proveedor == suyo.proveedor and p.estado != "descartado"
               for p in self._pedidos.values()):
            raise EnvioNoPermitido(HAY_URGENTE)
        self._llegadas.pop(pedido_id, None)
        for p, c in self._descontado.pop(pedido_id, {}).items():
            self._sin_apuntes.estimada.almacen.recibir(p, c, self.hoy)
        self._rehacer()

    def retrasar(self, pedido_id: int, dia: date) -> None:
        pedido = self._buscar(pedido_id)
        self.corregir_recepcion(pedido_id)
        self._descontar(pedido_id, {})
        self._pedidos[pedido.proveedor, pedido.entrega] = replace(pedido, llega=dia)
        self._rehacer_en_camino(self.estado)

    def _descontar(self, pedido_id: int, llegaron: Mapping[str, int]) -> None:
        """El simulador ya contó el pedido entero: aquí se quita lo que no vino, salvo si hoy se ha contado."""
        estimada, quitado = self._sin_apuntes.estimada, {}
        for p, n in self._buscar(pedido_id).lineas.items():
            falta = (n - llegaron.get(p, 0)) * self.estado.local.productos[p].formato
            if falta > 0 and estimada.dias_sin_confirmar(p, self.hoy):
                quitado[p] = falta - estimada.almacen.gastar(p, falta)
        self._descontado[pedido_id] = quitado
        self._rehacer()

    def _id(self) -> int:
        self._ultimo_id += 1
        return self._ultimo_id

    def descartar(self, propuesta: Propuesta, motivo: str) -> None:
        clave = (propuesta.proveedor, propuesta.entrega.real)
        self._pedidos[clave] = PedidoGuardado(self._id(), *clave, "descartado")

    def _buscar(self, pedido_id: int) -> PedidoGuardado:
        pedido = next((p for p in self._pedidos.values() if p.id == pedido_id), None)
        if pedido is None:
            raise EnvioNoPermitido("Ese pedido ya no está aprobado.")
        return pedido

    def anular(self, pedido_id: int) -> None:
        if self._buscar(pedido_id).estado == "enviado":
            raise EnvioNoPermitido("Ya se ha enviado: no se puede quitar la aprobación.")
        self._pedidos = {k: p for k, p in self._pedidos.items() if p.id != pedido_id}
        self._decisiones.pop(pedido_id, None)
        self._correos = {c: [x for x in correos if x[0] != pedido_id] for c, correos in self._correos.items()}
        self._rehacer_en_camino(self.estado)

    def redactar(self, pedido: PedidoGuardado, *, saludo: str = "", nota: str | None = None,
                 despedida: str = "") -> Mensaje:
        apuntado = self.estado.notas.get((pedido.proveedor, pedido.entrega), "")
        return self._redactar(pedido.proveedor, pedido.entrega, pedido.filas, saludo=saludo, nota=nota,
                              despedida=despedida, apuntado=apuntado, repone=pedido.repone)

    def _redactar(self, codigo: str, entrega: date, filas: Sequence[tuple[str, int, str]], **textos) -> Mensaje:
        proveedor = self.estado.local.proveedores[codigo]
        return redactar(proveedor.nombre, proveedor.email_pedidos, entrega, filas, self._tratos[codigo], **textos)

    def recordar_textos(self, proveedor: str, textos: Mapping[str, str]) -> None:
        self._tratos[proveedor] = self._tratos[proveedor].con_textos(self.nombre_proveedor(proveedor), **textos)

    def textos_por_aprender(self, proveedor: str) -> dict[str, str]:
        nuevos = [m for i, m in self._correos.get(proveedor, []) if i > self._vistos.get(proveedor, -99)]
        return textos_repetidos(nuevos, self._redactar(proveedor, self.hoy, ()))

    def responder_textos(self, proveedor: str, textos: Mapping[str, str]) -> None:
        self._vistos[proveedor] = self._correos[proveedor][-1][0]
        self.recordar_textos(proveedor, textos)

    def aprobar_mensaje(self, pedido_id: int, visto: Mensaje) -> None:
        pedido = self._buscar(pedido_id)
        if pedido.estado in ("mensaje_aprobado", "enviado"):
            if visto != pedido.mensaje:
                raise EnvioNoPermitido("Ya hay otro mensaje aprobado para este pedido.")
            return
        if pedido.estado != "aprobado":
            raise EnvioNoPermitido("Falta aprobar el pedido.")
        if visto != self.redactar(pedido, saludo=visto.saludo, nota=visto.nota, despedida=visto.despedida):
            raise EnvioNoPermitido("El mensaje ha cambiado desde que lo viste. Vuelve a leerlo.")
        self._pedidos[pedido.proveedor, pedido.entrega] = replace(pedido, estado="mensaje_aprobado", mensaje=visto)
        self._tocados[pedido_id] = visto == self.redactar(pedido)
        self._correos.setdefault(pedido.proveedor, []).append((pedido_id, visto))

    def marcar_enviado(self, pedido_id: int) -> None:
        """Deja el mensaje en el buzón ficticio."""
        pedido = self._buscar(pedido_id)
        if pedido.estado == "enviado":
            return
        if pedido.estado != "mensaje_aprobado":
            raise EnvioNoPermitido("Falta aprobar el mensaje.")
        self._pedidos[pedido.proveedor, pedido.entrega] = replace(pedido, estado="enviado")
        self._enviados.append(Enviado(self.nombre_proveedor(pedido.proveedor), pedido.entrega, pedido.mensaje,
                                      "simulado", datetime.now(ZoneInfo("Europe/Madrid")), self._tocados[pedido_id]))

    def enviados(self) -> list[Enviado]:
        return self._enviados[::-1]

    def sin_tocar(self) -> tuple[int, int]:
        return sum(e.sin_tocar for e in self._enviados), len(self._enviados)

    def sugerencias(self) -> dict[str, Sugerencia]:
        salida = {}
        urgentes = {p.id for p in self._pedidos.values() if p.repone}
        for p in self.estado.local.productos:
            suyas = [d for i, ds in self._decisiones.items() if i not in urgentes for d in ds
                     if d.producto == p and (p not in self._contestadas or d.id > self._contestadas[p])]
            s = sugerir(suyas, self.estado.ajustes.get(p, 1.0))
            if s:
                salida[p] = s
        return salida

    def responder(self, sugerencia: Sugerencia, respuesta: str) -> float:
        p, factor = sugerencia.producto, sugerencia.tras(respuesta)
        self._contestadas[p] = sugerencia.decisiones[-1].id
        self._sin_apuntes.ajustes = {**self._sin_apuntes.ajustes, p: factor}
        self._rehacer()
        return factor

    def _rehacer_en_camino(self, estado: Estado) -> None:
        en_camino: dict[str, list[tuple[date, int]]] = {}
        for (_, entrega), pedido in self._pedidos.items():
            for p, n in pedido.lineas.items():
                en_camino.setdefault(p, []).append((pedido.llega or entrega, n * estado.local.productos[p].formato))
        self._sin_apuntes.en_camino = en_camino
        self._rehacer()

    def _rehacer(self) -> None:
        self.estado = con_apuntes(self._sin_apuntes, self._apuntes)

    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]:
        conteos = [Conteo(p, c, self.estado.hay(p)) for p, c in cantidades.items()]
        for c in conteos:
            self._sin_apuntes.estimada.confirmar(c.producto, c.contado, self.hoy)
            if origen == "conteo":
                suyos = self._conteos.setdefault(c.producto, {})
                # Si se cuenta dos veces el mismo día, vale lo último contado frente a lo que se creía al principio.
                suyos[self.hoy] = replace(suyos.get(self.hoy, c), contado=c.contado)
        self._rehacer()
        return conteos

    def gastado_hoy(self) -> float:
        return self._gastado

    def registrar(self, entendido: Entendido) -> int:
        self._gastado += entendido.coste_usd
        nota_id = self._id()
        self._notas[nota_id] = entendido
        return nota_id

    def apuntar(self, nota_id: int, apuntes: Sequence[Apunte]) -> bool:
        if self._notas.pop(nota_id, None) is None:
            return False
        self._apuntes += [replace(a, id=self._id()) for a in apuntes if a.tipo != "existencia"]
        self.confirmar({a.producto: a.cantidad for a in apuntes if a.tipo == "existencia"}, "correccion")
        return True

    def apuntes(self) -> list[Apunte]:
        return list(self._apuntes)

    def quitar_apunte(self, apunte_id: int) -> None:
        self._apuntes = [a for a in self._apuntes if a.id != apunte_id]
        self._rehacer()

    def textos_pendientes(self) -> dict[str, dict[str, str]]:
        return {p: t for p in self.estado.local.proveedores if (t := self.textos_por_aprender(p))}

    def revision(self) -> Revision:
        """En la demo no pasan los días: se mira todo lo que se ha hecho y no hay periodo anterior."""
        ultima, cada_dias = self._revision
        hechas = [d for ds in self._decisiones.values() for d in ds]
        return Revision(self.hoy, ultima, cada_dias, cifras(hechas, [e.sin_tocar for e in self._enviados]), Cifras(),
                        [d for d in hechas if d.propuesta != d.decidida],
                        desvios({p: list(c.values()) for p, c in self._conteos.items()}))

    def cerrar_revision(self, cada_dias: int) -> None:
        self._revision = (self.hoy, cada_dias)
