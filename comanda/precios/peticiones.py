"""De dónde salen las peticiones de precio: la base de datos o la demo, que vive en memoria.

Las dos ofrecen lo mismo. Ninguna envía correos: con datos propios los manda la persona por su cuenta y aquí se anota.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from datetime import date, timedelta
from typing import Protocol

from psycopg.types.json import Jsonb

from comanda.compras.agente import TOPE_DIA_USD
from comanda.compras.escenario import UN_DIA
from comanda.compras.mensaje import EnvioNoPermitido, Trato
from comanda.compras.repositorio import gastado_hoy
from comanda.precios.pantalla import Datos
from comanda.precios.peticion import (
    Candidato,
    Correo,
    CorreoGuardado,
    Oferta,
    Pagado,
    Peticion,
    candidatos,
    laborables,
    pagados,
    redactar,
    redactar_recordatorio,
)
from comanda.precios.respuesta import Lectura, como_json

YA_PEDIDO = "Ya le has pedido precio de {}. Mira esa petición más abajo."


class Peticiones(Protocol):
    simulada: bool
    hoy: date
    festivos: frozenset[date]
    pagados: Mapping[int, Pagado]
    tope: float                                       # lo máximo que se gasta al día en leer notas y respuestas

    def candidatos(self, producto_id: int) -> list[Candidato]: ...
    def redactar(self, proveedor_id: int, productos: Sequence[int], *, con_cantidades: bool = True) -> Correo: ...
    def recordatorio(self, peticion: Peticion) -> Correo: ...
    def lista(self) -> list[Peticion]: ...
    def aprobar(self, proveedor_id: int, productos: Sequence[int], visto: Correo, propuesto: Correo,
                alerta_id: int | None = None) -> int: ...
    def aprobar_recordatorio(self, peticion_id: int, visto: Correo, propuesto: Correo) -> None: ...
    def anular(self, correo_id: int) -> None: ...
    def marcar_enviado(self, correo_id: int) -> None: ...
    def gastado_hoy(self) -> float: ...
    def registrar(self, peticion_id: int, lectura: Lectura, foto: str | None = None) -> int: ...
    def guardar(self, peticion_id: int, ofertas: Sequence[Oferta], respuesta_id: int | None = None,
                lectura: Lectura | None = None) -> None: ...
    def corregir(self, peticion_id: int) -> None: ...
    def cerrar(self, peticion_id: int, motivo: str) -> None: ...


def comprobar(peticion: Peticion, ofertas: Sequence[Oferta]) -> None:
    """Al menos un producto de la petición, y ninguno a medias."""
    if {o.producto_id for o in ofertas} - set(peticion.productos) or not ofertas:
        raise ValueError("Pon lo que contesta de al menos un producto.")
    if malas := [peticion.productos[o.producto_id] for o in ofertas if not o.completa]:
        raise ValueError(f"Faltan datos de: {', '.join(malas)}.")


class PeticionesReales:
    simulada = False
    tope = TOPE_DIA_USD

    def __init__(self, conn, hoy: date, datos: Datos):
        self.conn, self.hoy, self._compras = conn, hoy, datos.compras
        self.festivos = frozenset(r["fecha"] for r in conn.execute(
            "select fecha from dia_especial where tipo = 'festivo'").fetchall())
        self.pagados = pagados(datos.compras, datos.semana)
        self._proveedores = {r["id"]: r for r in conn.execute(
            "select id, nombre, email_pedidos, contacto, saludo from proveedor order by nombre").fetchall()}

    def candidatos(self, producto_id: int) -> list[Candidato]:
        return candidatos(self._compras, {i: r["nombre"] for i, r in self._proveedores.items()}, producto_id)

    def _trato(self, proveedor_id: int) -> tuple[str, str | None, Trato]:
        r = self._proveedores[proveedor_id]
        return r["nombre"], r["email_pedidos"], Trato(r["contacto"], r["saludo"])

    def redactar(self, proveedor_id: int, productos: Sequence[int], *, con_cantidades: bool = True) -> Correo:
        return redactar(*self._trato(proveedor_id), [self.pagados[i] for i in productos],
                        con_cantidades=con_cantidades)

    def recordatorio(self, peticion: Peticion) -> Correo:
        _, correo, trato = self._trato(peticion.proveedor_id)
        return redactar_recordatorio(peticion, correo, trato)

    def lista(self) -> list[Peticion]:
        """Las abiertas primero; las demás, de la más nueva a la más vieja."""
        return self._leer("order by x.estado <> 'abierta', x.id desc limit 60")

    def _leer(self, cuales: str, *datos) -> list[Peticion]:
        """Todo en una consulta: con la base lejos, cada viaje se nota al abrir la pantalla."""
        return [_peticion(r) for r in self.conn.execute(
            "select x.id, x.proveedor_id, x.estado, x.motivo, pr.nombre as proveedor, "
            "(select json_object_agg(p.id, p.nombre order by p.nombre) from peticion_producto y "
            " join producto p on p.id = y.producto_id where y.peticion_id = x.id) as productos, "
            "(select json_agg(c order by c.id) from peticion_correo c where c.peticion_id = x.id "
            " and c.estado <> 'anulado') as correos, "
            "(select json_agg(o) from (select f.*, q.nombre as a_quien from oferta_precio f "
            " left join proveedor q on q.id = f.pagado_a where f.peticion_id = x.id order by f.producto_id) o) "
            " as ofertas, "
            "(select r.condiciones from peticion_respuesta r where r.peticion_id = x.id "
            " and r.confirmada_en is not null order by r.confirmada_en desc limit 1) as condiciones "
            f"from peticion_precio x join proveedor pr on pr.id = x.proveedor_id {cuales}", datos).fetchall()]

    def _bloqueada(self, peticion_id: int, estado: str = "abierta") -> Peticion:
        """La petición, cogida hasta acabar: dos pulsaciones a la vez van en fila."""
        r = self.conn.execute("select estado from peticion_precio where id = %s for update", (peticion_id,)).fetchone()
        if r is None or r["estado"] != estado:
            raise EnvioNoPermitido("Esa petición ha cambiado. Vuelve a entrar para verla.")
        return self._leer("where x.id = %s", peticion_id)[0]

    def aprobar(self, proveedor_id: int, productos: Sequence[int], visto: Correo, propuesto: Correo,
                alerta_id: int | None = None) -> int:
        self.conn.execute("select 1 from proveedor where id = %s for update", (proveedor_id,))
        repetidos = self.conn.execute(
            "select p.nombre from peticion_precio x join peticion_producto y on y.peticion_id = x.id "
            "join producto p on p.id = y.producto_id where x.estado = 'abierta' and x.proveedor_id = %s "
            "and y.producto_id = any(%s) order by 1", (proveedor_id, list(productos))).fetchall()
        if repetidos:
            raise EnvioNoPermitido(YA_PEDIDO.format(", ".join(r["nombre"] for r in repetidos)))
        self._comprobar_destinatario(proveedor_id, visto)
        i = self.conn.execute("insert into peticion_precio (proveedor_id, alerta_id) values (%s, %s) returning id",
                              (proveedor_id, alerta_id)).fetchone()["id"]
        for p in productos:
            self.conn.execute("insert into peticion_producto (peticion_id, producto_id) values (%s, %s)", (i, p))
        self._aprobar_correo(i, "peticion", visto, propuesto)
        if alerta_id:
            self.conn.execute("update alerta_precio set estado = 'vista' where id = %s and estado = 'pendiente'",
                              (alerta_id,))
        return i

    def aprobar_recordatorio(self, peticion_id: int, visto: Correo, propuesto: Correo) -> None:
        p = self._bloqueada(peticion_id)
        if not p.toca_insistir(self.hoy, self.festivos):
            raise EnvioNoPermitido("Ese recordatorio ya no hace falta. Vuelve a entrar para ver la petición.")
        self._comprobar_destinatario(p.proveedor_id, visto)
        self._aprobar_correo(peticion_id, "recordatorio", visto, propuesto)

    def _comprobar_destinatario(self, proveedor_id: int, visto: Correo) -> None:
        r = self.conn.execute("select email_pedidos from proveedor where id = %s", (proveedor_id,)).fetchone()
        if (r["email_pedidos"] or None) != visto.destinatario:
            raise EnvioNoPermitido("El correo del proveedor ha cambiado desde que lo viste. Vuelve a leerlo.")

    def _aprobar_correo(self, peticion_id: int, tipo: str, visto: Correo, propuesto: Correo) -> None:
        if not visto.cuerpo:
            raise ValueError("El correo está vacío.")
        i = self.conn.execute(
            "insert into peticion_correo (peticion_id, tipo, destinatario, asunto, cuerpo) values (%s, %s, %s, %s, %s) "
            "returning id", (peticion_id, tipo, visto.destinatario, visto.asunto, visto.cuerpo)).fetchone()["id"]
        self.conn.execute(
            "insert into aprobacion (tipo, entidad_id, estado, propuesta, decision, decidido_en) "
            "values ('peticion', %s, 'aprobado', %s, %s, now())",
            (i, Jsonb(asdict(propuesto)), Jsonb({**asdict(visto), "sin_tocar": visto == propuesto})))

    def _del_correo(self, correo_id: int) -> tuple[Peticion, CorreoGuardado]:
        r = self.conn.execute("select peticion_id from peticion_correo where id = %s", (correo_id,)).fetchone()
        p = self._bloqueada(r["peticion_id"] if r else 0)
        correo = next((c for c in p.correos if c.id == correo_id), None)
        if correo is None:
            raise EnvioNoPermitido("Ese correo ya no está aprobado.")
        return p, correo

    def anular(self, correo_id: int) -> None:
        """Quita la aprobación de un correo sin enviar. Si era el primero, la petición desaparece de la lista."""
        p, correo = self._del_correo(correo_id)
        if correo.enviado_el:
            raise EnvioNoPermitido("Ya se ha enviado: no se puede quitar la aprobación.")
        self.conn.execute("update peticion_correo set estado = 'anulado' where id = %s", (correo_id,))
        self.conn.execute("update aprobacion set estado = 'editado', "
                          "decision = decision || '{\"anulada\": true}'::jsonb "
                          "where tipo = 'peticion' and entidad_id = %s", (correo_id,))
        if correo.tipo == "peticion":
            self.conn.execute("update peticion_precio set estado = 'cerrada', motivo = 'sin enviar' where id = %s",
                              (p.id,))

    def marcar_enviado(self, correo_id: int) -> None:
        _, correo = self._del_correo(correo_id)
        if correo.enviado_el is None:
            self.conn.execute("update peticion_correo set estado = 'enviado', enviado_el = %s where id = %s",
                              (self.hoy, correo_id))

    def gastado_hoy(self) -> float:
        return gastado_hoy(self.conn)

    def registrar(self, peticion_id: int, lectura: Lectura, foto: str | None = None) -> int:
        """Guarda lo que contestó, lo que se entendió y lo que costó. Todavía no cuenta."""
        return self.conn.execute(
            "insert into peticion_respuesta (peticion_id, texto, foto_ruta, leido, condiciones, error, detalle, "
            "modelo, tokens_entrada, tokens_salida, coste_usd, segundos) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
            (peticion_id, lectura.texto, foto, Jsonb(como_json(lectura)) if lectura.modelo else None,
             Jsonb(list(lectura.condiciones)), lectura.error, lectura.detalle, lectura.modelo, lectura.tokens_entrada,
             lectura.tokens_salida, lectura.coste_usd, lectura.segundos)).fetchone()["id"]

    def guardar(self, peticion_id: int, ofertas: Sequence[Oferta], respuesta_id: int | None = None,
                lectura: Lectura | None = None) -> None:
        comprobar(self._bloqueada(peticion_id), ofertas)
        if respuesta_id is None:
            respuesta_id = self.registrar(peticion_id, lectura or Lectura(""))
        # Solo se anota si el modelo leyó algo: lo escrito a mano no dice nada de cuánto acierta.
        igual = lectura.ofertas == {o.producto_id: o for o in ofertas} if lectura and lectura.productos else None
        self.conn.execute("update peticion_respuesta set confirmada_en = now(), sin_corregir = %s "
                          "where id = %s and peticion_id = %s",
                          (igual, respuesta_id, peticion_id))
        for o in ofertas:
            hoy = self.pagados.get(o.producto_id)
            self.conn.execute(
                "insert into oferta_precio (peticion_id, producto_id, respuesta_id, disponible, precio, unidad, "
                "contenido, impuesto_pct, impuestos, precio_base, pagado, pagado_a) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (peticion_id, o.producto_id, respuesta_id, o.disponible, o.precio if o.disponible else None, o.unidad,
                 o.contenido if o.disponible else None, o.impuesto_pct, o.impuestos, o.precio_base,
                 hoy.precio if hoy else None, hoy.proveedor_id if hoy else None))
        self.conn.execute("update peticion_precio set estado = 'respondida' where id = %s", (peticion_id,))

    def corregir(self, peticion_id: int) -> None:
        """Vuelve a esperar respuesta. Lo que contestó sigue guardado, pero ya no cuenta."""
        self._bloqueada(peticion_id, "respondida")
        self.conn.execute("delete from oferta_precio where peticion_id = %s", (peticion_id,))
        self.conn.execute("update peticion_respuesta set confirmada_en = null, sin_corregir = null "
                          "where peticion_id = %s", (peticion_id,))
        self.conn.execute("update peticion_precio set estado = 'abierta' where id = %s", (peticion_id,))

    def cerrar(self, peticion_id: int, motivo: str) -> None:
        if self._bloqueada(peticion_id).por_enviar:
            raise EnvioNoPermitido("Hay un correo aprobado sin enviar. Quita antes su aprobación.")
        self.conn.execute("update peticion_precio set estado = 'cerrada', motivo = %s where id = %s",
                          (motivo, peticion_id))


def _peticion(r: dict) -> Peticion:
    ofertas = r["ofertas"] or []
    return Peticion(
        r["id"], r["proveedor_id"], r["proveedor"], {int(i): n for i, n in r["productos"].items()},
        tuple(CorreoGuardado(c["id"], c["tipo"], Correo(c["destinatario"], c["asunto"], c["cuerpo"]),
                             date.fromisoformat(c["enviado_el"]) if c["enviado_el"] else None)
              for c in r["correos"] or []),
        r["estado"],
        tuple(Oferta(o["producto_id"], o["disponible"], _numero(o["precio"]), o["unidad"], _numero(o["contenido"]),
                     o["impuestos"], float(o["impuesto_pct"])) for o in ofertas),
        {o["producto_id"]: (float(o["pagado"]), o["a_quien"]) for o in ofertas if o["pagado"] is not None},
        tuple((t, f) for t, f in r["condiciones"] or []), r["motivo"])


def _numero(x) -> float | None:
    return None if x is None else float(x)


class PeticionesFicticias:
    """La demo: el día de la última compra ficticia, con las mismas reglas y sin guardar nada."""

    simulada = True
    festivos: frozenset[date] = frozenset()
    tope = TOPE_DIA_USD

    def __init__(self, datos: Datos):
        from comanda.sinteticos import maestros

        self._compras = datos.compras
        self.hoy = _laborable(datos.compras["fecha"].max().date())
        fichas = {p.nombre: p for p in maestros.proveedores().values()}
        nombres = dict(datos.compras[["proveedor_id", "proveedor"]].drop_duplicates().itertuples(index=False))
        self._proveedores = {int(i): fichas[n] for i, n in nombres.items()}
        self.pagados = pagados(datos.compras, datos.semana)
        self._lista: dict[int, Peticion] = {}
        self._gastado, self._ultimo = 0.0, 0

    def _id(self) -> int:
        self._ultimo += 1
        return self._ultimo

    def _trato(self, proveedor_id: int) -> tuple[str, str, Trato]:
        p = self._proveedores[proveedor_id]
        return p.nombre, p.email_pedidos, Trato(p.contacto)

    def candidatos(self, producto_id: int) -> list[Candidato]:
        return candidatos(self._compras, {i: p.nombre for i, p in self._proveedores.items()}, producto_id)

    def redactar(self, proveedor_id: int, productos: Sequence[int], *, con_cantidades: bool = True) -> Correo:
        return redactar(*self._trato(proveedor_id), [self.pagados[i] for i in productos],
                        con_cantidades=con_cantidades)

    def recordatorio(self, peticion: Peticion) -> Correo:
        _, correo, trato = self._trato(peticion.proveedor_id)
        return redactar_recordatorio(peticion, correo, trato)

    def lista(self) -> list[Peticion]:
        return sorted(self._lista.values(), key=lambda p: (p.estado != "abierta", -p.id))

    def _abierta(self, peticion_id: int) -> Peticion:
        p = self._lista.get(peticion_id)
        if p is None or p.estado != "abierta":
            raise EnvioNoPermitido("Esa petición ha cambiado. Vuelve a entrar para verla.")
        return p

    def _cambiar(self, p: Peticion, **campos) -> None:
        self._lista[p.id] = replace(p, **campos)

    def aprobar(self, proveedor_id: int, productos: Sequence[int], visto: Correo, propuesto: Correo,
                alerta_id: int | None = None) -> int:
        repetidos = sorted(n for p in self._lista.values() if p.estado == "abierta" and p.proveedor_id == proveedor_id
                           for i, n in p.productos.items() if i in productos)
        if repetidos:
            raise EnvioNoPermitido(YA_PEDIDO.format(", ".join(repetidos)))
        i = self._id()
        self._lista[i] = Peticion(i, proveedor_id, self._trato(proveedor_id)[0],
                                  {x: self.pagados[x].producto for x in productos},
                                  (CorreoGuardado(self._id(), "peticion", visto),))
        return i

    def aprobar_recordatorio(self, peticion_id: int, visto: Correo, propuesto: Correo) -> None:
        p = self._abierta(peticion_id)
        if not p.toca_insistir(self.hoy):
            raise EnvioNoPermitido("Ese recordatorio ya no hace falta.")
        self._cambiar(p, correos=(*p.correos, CorreoGuardado(self._id(), "recordatorio", visto)))

    def _del_correo(self, correo_id: int) -> tuple[Peticion, CorreoGuardado]:
        for p in self._lista.values():
            for c in p.correos:
                if c.id == correo_id and p.estado == "abierta":
                    return p, c
        raise EnvioNoPermitido("Ese correo ya no está aprobado.")

    def anular(self, correo_id: int) -> None:
        p, correo = self._del_correo(correo_id)
        if correo.enviado_el:
            raise EnvioNoPermitido("Ya se ha enviado: no se puede quitar la aprobación.")
        if correo.tipo == "peticion":
            del self._lista[p.id]
        else:
            self._cambiar(p, correos=tuple(c for c in p.correos if c.id != correo_id))

    def marcar_enviado(self, correo_id: int) -> None:
        p, _ = self._del_correo(correo_id)
        self._cambiar(p, correos=tuple(replace(c, enviado_el=self.hoy) if c.id == correo_id and not c.enviado_el else c
                                       for c in p.correos))

    def pasar_dias(self, n: int) -> None:
        """Solo en la demo: que pasen `n` días laborables."""
        desde = self.hoy
        while laborables(desde, self.hoy) < n:
            self.hoy += UN_DIA

    def gastado_hoy(self) -> float:
        return self._gastado

    def registrar(self, peticion_id: int, lectura: Lectura, foto: str | None = None) -> int:
        self._gastado += lectura.coste_usd
        return self._id()

    def guardar(self, peticion_id: int, ofertas: Sequence[Oferta], respuesta_id: int | None = None,
                lectura: Lectura | None = None) -> None:
        p = self._abierta(peticion_id)
        comprobar(p, ofertas)
        self._cambiar(p, estado="respondida", ofertas=tuple(ofertas),
                      pagado={o.producto_id: (x.precio, x.proveedor) for o in ofertas
                              for x in [self.pagados[o.producto_id]]},
                      condiciones=lectura.condiciones if lectura else ())

    def corregir(self, peticion_id: int) -> None:
        self._cambiar(self._lista[peticion_id], estado="abierta", ofertas=(), pagado={}, condiciones=())

    def cerrar(self, peticion_id: int, motivo: str) -> None:
        p = self._abierta(peticion_id)
        if p.por_enviar:
            raise EnvioNoPermitido("Hay un correo aprobado sin enviar. Quita antes su aprobación.")
        self._cambiar(p, estado="cerrada", motivo=motivo)


def _laborable(d: date) -> date:
    return d - timedelta(days=max(0, d.weekday() - 4))
