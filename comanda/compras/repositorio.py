"""Pedidos, existencias confirmadas y fichas en la base de datos."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from psycopg.types.json import Jsonb

from comanda.compras.agente import Entendido, como_json
from comanda.compras.aprender import CORREOS_IGUALES, Decision, Sugerencia, sugerir, textos_repetidos
from comanda.compras.apuntes import Apunte, calendario_con, con_apuntes
from comanda.compras.escenario import DIAS_SEMANA, UN_DIA, Calendario, Local, ProductoCompra, cargar_parametros
from comanda.compras.estado import Estado, Movimiento, reconstruir
from comanda.compras.fuentes import PedidoGuardado, Referencia, decisiones
from comanda.compras.mensaje import (
    DESPEDIDA_MAXIMA,
    NOTA_MAXIMA,
    SALUDO_MAXIMO,
    Enviado,
    EnvioNoPermitido,
    Mensaje,
    Trato,
    limpiar,
    redactar,
)
from comanda.compras.propuesta import Propuesta
from comanda.compras.recepcion import DIAS_PARA_PREGUNTAR, HAY_URGENTE, Recepcion, en_formatos
from comanda.compras.revision import FRECUENCIAS, Cifras, Conteo, Revision, cifras, desvios, periodos
from comanda.textos import una_linea

SEMANAS_DE_HISTORIA = 26
DIAS_PARA_APRENDER = 28
ESTADOS = {"aprobado": "aprobado", "correo_aprobado": "mensaje_aprobado", "enviado": "enviado",
           "recibido": "enviado", "cancelado": "descartado"}
COBERTURA_SIN_MARGEN = 9.0      # sin margen conocido, faltar cuesta 9 veces el producto: se cubre el 90 %


@dataclass(frozen=True)
class _Proveedor:
    nombre: str
    dias_reparto: tuple[str, ...]
    pedido_minimo: float


@dataclass
class FuenteReal:
    """Los datos de la base, leídos al abrir. Los proveedores y los productos se identifican por su nombre."""

    conn: object
    hoy: date
    simulada: bool = False
    estado: Estado = field(init=False)

    def __post_init__(self):
        self.recargar()

    def recargar(self) -> None:
        p = cargar_parametros()
        desde = self.hoy - timedelta(weeks=SEMANAS_DE_HISTORIA)
        fichas = {r["nombre"]: r for r in self.conn.execute("select * from producto order by nombre").fetchall()}
        provs = {r["nombre"]: r for r in self.conn.execute("select * from proveedor order by nombre").fetchall()}
        self._ids = {n: r["id"] for n, r in fichas.items()}
        self._prov_ids = {n: r["id"] for n, r in provs.items()}
        self.unidades = {n: r["unidad_base"] for n, r in fichas.items()}
        self.piezas = {n: round(float(r["peso_pieza"]) * 1000) for n, r in fichas.items() if r["peso_pieza"]}
        movimientos = _movimientos(self.conn, desde, self.hoy)

        proveedores = {n: _Proveedor(n, tuple(r["dias_reparto"]), float(r["pedido_minimo"]))
                       for n, r in provs.items() if r["dias_reparto"]}
        self._referencias: dict[tuple[str, str], Referencia] = {}
        self._alias: dict[tuple[str, str], int] = {}
        productos: dict[str, ProductoCompra] = {}
        self.ofertas: dict[str, list[ProductoCompra]] = {}
        coste: dict[str, float] = {}
        self.sin_ficha = []
        primera = {}
        for m in movimientos:
            if m.origen == "recibido" and m.cantidad > 0:
                primera.setdefault(m.producto, m.fecha)
        for r in _alias(self.conn, self.hoy):     # el proveedor habitual va primero
            nombre, prov = r["producto"], r["proveedor"]
            if (nombre, prov) in self._referencias:
                continue
            f = fichas[nombre]
            antiguo = primera.get(nombre, self.hoy) <= self.hoy - timedelta(days=DIAS_PARA_APRENDER)
            completa = f["vida_util_dias"] and f["maximo_almacen"] and (f["consumo_semana"] is not None or antiguo)
            if not completa or prov not in proveedores or r["precio"] is None:
                continue
            x = ProductoCompra(nombre, prov, round(float(r["factor"]) * 1000), round(float(r["precio"]), 4),
                               f["vida_util_dias"], round(float(f["maximo_almacen"]) * 1000),
                               round(float(f["consumo_semana"] or 0) * 1000))
            self._referencias[nombre, prov] = Referencia(r["alias"], r["unidad"], (self.hoy - r["fecha"]).days)
            self._alias[nombre, prov] = r["id"]
            if nombre in productos:
                self.ofertas.setdefault(nombre, []).append(x)
            else:
                productos[nombre] = x
                falta = f["coste_de_faltar"]
                coste[nombre] = float(falta) / 1000 if falta is not None else COBERTURA_SIN_MARGEN * x.coste
        self.sin_ficha = [n for n in fichas if n not in productos]

        horizonte = [desde + i * UN_DIA for i in range((self.hoy - desde).days + 60)]
        apuntes = _apuntes(self.conn, desde)
        local = Local(productos, proveedores, calendario_con(_calendario(self.conn, p["pesos"]), apuntes), coste,
                      horizonte)
        self.estado = reconstruir(local, movimientos, self.hoy, p["variabilidad_diaria"],
                                  _en_camino(self.conn, self.hoy))
        self._apuntes = [a for a in apuntes if a.fecha > self.hoy]
        self.estado = con_apuntes(self.estado, self._apuntes)
        self._contestadas = {}
        for r in self.conn.execute(
                "select distinct on (a.producto_id) p.nombre, a.factor::float, a.hasta_decision "
                "from ajuste_producto a join producto p on p.id = a.producto_id "
                "order by a.producto_id, a.id desc").fetchall():
            self.estado.ajustes[r["nombre"]] = r["factor"]
            self._contestadas[r["nombre"]] = r["hasta_decision"]

    def referencia(self, producto: str, proveedor: str) -> Referencia:
        return self._referencias[producto, proveedor]

    def nombre_proveedor(self, proveedor: str) -> str:
        return proveedor

    def contacto(self, proveedor: str) -> str:
        return self._trato(proveedor)[1].contacto

    def pedido(self, proveedor: str, entrega: date) -> PedidoGuardado | None:
        r = self.conn.execute(
            "select pe.id, pe.estado, pe.importe_estimado, a.estado as decision, pe.llega_el, "
            "coalesce(o.llega_el, o.fecha_entrega_prevista) as repone from pedido pe "
            "join aprobacion a on a.tipo = 'pedido' and a.entidad_id = pe.id left join pedido o on o.id = pe.repone_a "
            "where pe.proveedor_id = %s and pe.fecha_entrega_prevista = %s order by pe.id desc limit 1",
            (self._prov_ids[proveedor], entrega)).fetchone()
        if r is None or (r["estado"] == "cancelado" and r["decision"] != "rechazado"):
            return None
        lineas = self.conn.execute(
            "select p.nombre, pp.nombre_en_documento as alias, l.cantidad, l.unidad_compra from pedido_linea l "
            "join producto p on p.id = l.producto_id "
            "join producto_proveedor pp on pp.id = l.producto_proveedor_id "
            "where l.pedido_id = %s order by l.id", (r["id"],)).fetchall()
        m = self.conn.execute("select destinatario, asunto, cuerpo, nota, saludo, despedida from mensaje "
                              "where pedido_id = %s and estado <> 'anulado'", (r["id"],)).fetchone()
        return PedidoGuardado(
            r["id"], proveedor, entrega, ESTADOS[r["estado"]], {x["nombre"]: int(x["cantidad"]) for x in lineas},
            float(r["importe_estimado"] or 0),
            tuple((x["alias"], int(x["cantidad"]), x["unidad_compra"]) for x in lineas), Mensaje(**m) if m else None,
            r["repone"], r["llega_el"])

    def aprobar(self, estado: Estado, propuesta: Propuesta, formatos: Mapping[str, int],
                motivos: Mapping[str, str] | None = None) -> int:
        """Guarda el pedido como aprobado, con lo que se propuso y lo que decidió la persona.

        Si ya hay uno vivo para esa entrega lo devuelve sin tocarlo: pulsar dos veces no lo duplica.
        """
        prov_id = self._prov_ids[propuesta.proveedor]
        lineas = {p: n for p, n in formatos.items() if n > 0}
        if not lineas:
            raise ValueError("Un pedido sin líneas no se aprueba: descártalo.")
        productos = estado.local.productos
        importe = round(sum(n * productos[p].precio_formato for p, n in lineas.items()), 2)
        fila = self.conn.execute(
            "insert into pedido (proveedor_id, fecha, fecha_entrega_prevista, estado, importe_estimado, es_simulado, "
            "repone_a) values (%s, %s, %s, 'aprobado', %s, false, %s) "
            "on conflict (proveedor_id, fecha_entrega_prevista) where estado <> 'cancelado' do nothing returning id",
            (prov_id, self.hoy, propuesta.entrega.real, importe,
             propuesta.repone[0] if propuesta.repone else None)).fetchone()
        if fila is None:
            vivo = self.pedido(propuesta.proveedor, propuesta.entrega.real)
            if vivo is None or vivo.lineas != lineas:
                raise EnvioNoPermitido("Ya hay otro pedido aprobado para esa entrega, con otras cantidades. No se ha "
                                       "cambiado nada: vuelve a entrar para verlo.")
            return vivo.id
        todas = {x.producto: x for x in (*propuesta.lineas, *propuesta.sin_pedir)}
        for p, n in lineas.items():
            self.conn.execute(
                "insert into pedido_linea (pedido_id, producto_id, cantidad, unidad_compra, precio_estimado, "
                "producto_proveedor_id, cantidad_propuesta, motivo) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                (fila["id"], self._ids[p], n, self.referencia(p, propuesta.proveedor).unidad_compra,
                 productos[p].precio_formato, self._alias[p, propuesta.proveedor], todas[p].formatos,
                 todas[p].motivo))
        for d in decisiones(estado, propuesta, formatos, motivos or {}):
            self.conn.execute(
                "insert into pedido_decision (pedido_id, producto_id, propuesta, decidida, formato, al_llegar, motivo) "
                "values (%s, %s, %s, %s, %s, %s, %s)",
                (fila["id"], self._ids[d.producto], d.propuesta, d.decidida, d.formato / 1000, d.al_llegar / 1000,
                 d.motivo))
        propuesto = {x.producto: x.formatos for x in propuesta.lineas}
        self._decidir(fila["id"], "aprobado" if lineas == propuesto else "editado", propuesta,
                      {"lineas": lineas, "huella": self._huella(fila["id"])})
        self.recargar()
        return fila["id"]

    def descartar(self, propuesta: Propuesta, motivo: str) -> None:
        if self.conn.execute("select 1 from pedido where proveedor_id = %s and fecha_entrega_prevista = %s "
                             "and estado <> 'cancelado'",
                             (self._prov_ids[propuesta.proveedor], propuesta.entrega.real)).fetchone():
            raise EnvioNoPermitido("Ya hay un pedido aprobado para esa entrega. Para no pedir, quita antes esa "
                                   "aprobación con «Cambiar».")
        fila = self.conn.execute(
            "insert into pedido (proveedor_id, fecha, fecha_entrega_prevista, estado, es_simulado) "
            "values (%s, %s, %s, 'cancelado', false) returning id",
            (self._prov_ids[propuesta.proveedor], self.hoy, propuesta.entrega.real)).fetchone()
        self._decidir(fila["id"], "rechazado", propuesta, {"motivo": motivo.strip()})

    def anular(self, pedido_id: int) -> None:
        """Quita las aprobaciones (o el descarte) para volver a proponer. Lo decidido antes queda anotado."""
        if self._estado(pedido_id) in ("enviado", "recibido"):
            raise EnvioNoPermitido("Ya se ha enviado: no se puede quitar la aprobación.")
        self.conn.execute("update pedido set estado = 'cancelado' where id = %s", (pedido_id,))
        self.conn.execute(
            "update aprobacion set decision = decision || '{\"anulada\": true}'::jsonb where tipo = 'correo' "
            "and entidad_id in (select id from mensaje where pedido_id = %s)", (pedido_id,))
        self.conn.execute("update mensaje set estado = 'anulado' where pedido_id = %s and estado = 'aprobado'",
                          (pedido_id,))
        self.conn.execute(
            "update aprobacion set estado = 'editado', decision = coalesce(decision, '{}'::jsonb) || "
            "'{\"anulada\": true}'::jsonb where tipo = 'pedido' and entidad_id = %s", (pedido_id,))
        self.recargar()

    def recepciones(self) -> list[Recepcion]:
        """Los pedidos que tenían que haber llegado estos días, sin contestar, y lo que se ha contestado hoy.

        Si el albarán ya está aprobado y trae todo, no se pregunta. De uno que no consta como enviado, y del que no hay
        ningún documento, hay que saber antes si se envió.
        """
        filas = self.conn.execute(
            SUYO + "select pe.id, pe.estado, pr.nombre as proveedor, "
            "coalesce(pe.llega_el, pe.fecha_entrega_prevista) as dia, "
            "p.nombre as producto, l.cantidad::int as pedida, l.unidad_compra, r.cantidad::int as llegaron, "
            "coalesce(d.formato, pp.factor_a_base)::float as formato, "
            "exists (select 1 from suyo x where x.pedido_id = pe.id) as hay_documento, "
            f"{EN_DOCUMENTO}::float as en_documento "
            "from pedido pe join proveedor pr on pr.id = pe.proveedor_id join pedido_linea l on l.pedido_id = pe.id "
            "join producto p on p.id = l.producto_id join producto_proveedor pp on pp.id = l.producto_proveedor_id "
            "left join pedido_decision d on d.pedido_id = l.pedido_id and d.producto_id = l.producto_id "
            "left join recepcion r on r.pedido_linea_id = l.id "
            "where pe.estado in ('correo_aprobado', 'enviado') and case when r.fecha is null "
            "then coalesce(pe.llega_el, pe.fecha_entrega_prevista) between %s and %s else r.fecha = %s end "
            "order by dia, pe.id, l.id",
            (self.hoy - timedelta(days=DIAS_PARA_PREGUNTAR - 1), self.hoy, self.hoy)).fetchall()
        salida = []
        for i in dict.fromkeys(r["id"] for r in filas):
            suyas = [r for r in filas if r["id"] == i]
            pedidas = {r["producto"]: r["pedida"] for r in suyas}
            documento = {r["producto"]: en_formatos(r["en_documento"] or 0, r["formato"], r["pedida"])
                         for r in suyas} if suyas[0]["hay_documento"] else None
            contestada = suyas[0]["llegaron"] is not None
            if contestada or documento != pedidas:
                salida.append(Recepcion(
                    i, suyas[0]["proveedor"], suyas[0]["dia"], pedidas,
                    {r["producto"]: r["unidad_compra"] for r in suyas}, documento,
                    {r["producto"]: r["llegaron"] for r in suyas} if contestada else None,
                    suyas[0]["estado"] != "enviado" and documento is None and not contestada))
        return salida

    def recibir(self, pedido_id: int, llegaron: Mapping[str, int]) -> None:
        self._estado(pedido_id)
        self.conn.execute(
            "insert into recepcion (pedido_linea_id, cantidad, fecha) "
            "select l.id, least(coalesce((%s::jsonb ->> p.nombre)::numeric, 0), l.cantidad), %s "
            "from pedido_linea l join producto p on p.id = l.producto_id where l.pedido_id = %s "
            "on conflict (pedido_linea_id) do update set cantidad = excluded.cantidad, fecha = excluded.fecha",
            (Jsonb(dict(llegaron)), self.hoy, pedido_id))
        self.recargar()

    def corregir_recepcion(self, pedido_id: int) -> None:
        if self.conn.execute("select 1 from pedido where repone_a = %s and estado <> 'cancelado'",
                             (pedido_id,)).fetchone():
            raise EnvioNoPermitido(HAY_URGENTE)
        self.conn.execute("delete from recepcion where pedido_linea_id in "
                          "(select id from pedido_linea where pedido_id = %s)", (pedido_id,))
        self.recargar()

    def retrasar(self, pedido_id: int, dia: date) -> None:
        self.conn.execute("update pedido set llega_el = %s where id = %s", (dia, pedido_id))
        self.recargar()

    def _estado(self, pedido_id: int) -> str:
        """El estado del pedido, bloqueado hasta acabar: dos pulsaciones a la vez van en fila."""
        r = self.conn.execute("select estado from pedido where id = %s for update", (pedido_id,)).fetchone()
        if r is None:
            raise EnvioNoPermitido("Ese pedido no existe.")
        return r["estado"]

    def _huella(self, pedido_id: int) -> str:
        return self.conn.execute("select huella_pedido(%s) as h", (pedido_id,)).fetchone()["h"]

    def redactar(self, pedido: PedidoGuardado, *, saludo: str = "", nota: str | None = None,
                 despedida: str = "") -> Mensaje:
        correo, trato = self._trato(pedido.proveedor)
        return redactar(pedido.proveedor, correo, pedido.entrega, pedido.filas, trato, saludo=saludo, nota=nota,
                        despedida=despedida, apuntado=self.estado.notas.get((pedido.proveedor, pedido.entrega), ""),
                        repone=pedido.repone)

    def _trato(self, proveedor: str) -> tuple[str | None, Trato]:
        r = self.conn.execute("select email_pedidos, contacto, saludo, despedida, texto_fijo from proveedor "
                              "where nombre = %s", (proveedor,)).fetchone()
        return r["email_pedidos"], Trato(r["contacto"], r["saludo"], r["despedida"], r["texto_fijo"])

    def recordar_textos(self, proveedor: str, textos: Mapping[str, str]) -> None:
        """Guarda en la ficha los textos (saludo, nota o despedida) que la persona ha pedido usar siempre."""
        nuevo = self._trato(proveedor)[1].con_textos(proveedor, **textos)
        self.conn.execute("update proveedor set saludo = %s, despedida = %s, texto_fijo = %s where nombre = %s",
                          (nuevo.saludo, nuevo.despedida, nuevo.texto, proveedor))

    def _ultimos_correos(self, proveedor: str) -> list[dict]:
        """Los últimos aprobados desde la última respuesta, de viejo a nuevo."""
        return self.conn.execute(
            "select m.id, m.destinatario, m.asunto, m.cuerpo, m.nota, m.saludo, m.despedida from mensaje m "
            "join pedido pe on pe.id = m.pedido_id join proveedor pr on pr.id = pe.proveedor_id "
            "where pr.nombre = %s and m.estado <> 'anulado' and m.id > pr.textos_vistos order by m.id desc limit %s",
            (proveedor, CORREOS_IGUALES)).fetchall()[::-1]

    def textos_por_aprender(self, proveedor: str) -> dict[str, str]:
        ultimos = [Mensaje(**{k: v for k, v in r.items() if k != "id"}) for r in self._ultimos_correos(proveedor)]
        correo, trato = self._trato(proveedor)
        return textos_repetidos(ultimos, redactar(proveedor, correo, self.hoy, (), trato))

    def responder_textos(self, proveedor: str, textos: Mapping[str, str]) -> None:
        hasta = self._ultimos_correos(proveedor)[-1]["id"]
        self.conn.execute("update proveedor set textos_vistos = %s where nombre = %s", (hasta, proveedor))
        self.recordar_textos(proveedor, textos)

    def aprobar_mensaje(self, pedido_id: int, visto: Mensaje) -> None:
        """La segunda aprobación. Solo vale para el texto exacto que la persona tenía delante."""
        estado = self._estado(pedido_id)
        if estado in ("correo_aprobado", "enviado"):
            guardado = self.conn.execute("select destinatario, asunto, cuerpo, nota, saludo, despedida from mensaje "
                                         "where pedido_id = %s and estado <> 'anulado'", (pedido_id,)).fetchone()
            if guardado != asdict(visto):
                raise EnvioNoPermitido("Ya hay otro mensaje aprobado para este pedido. Vuelve a entrar para verlo.")
            return
        if estado != "aprobado":
            raise EnvioNoPermitido("Falta aprobar el pedido.")
        r = self.conn.execute(
            "select pr.nombre, pe.fecha_entrega_prevista as entrega, a.decision ->> 'huella' as huella from pedido pe "
            "join proveedor pr on pr.id = pe.proveedor_id "
            "join aprobacion a on a.tipo = 'pedido' and a.entidad_id = pe.id where pe.id = %s", (pedido_id,)).fetchone()
        huella = self._huella(pedido_id)
        if r["huella"] != huella:
            raise EnvioNoPermitido("El pedido ha cambiado después de aprobarlo. Pulsa «Cambiar» y apruébalo otra vez.")
        pedido = self.pedido(r["nombre"], r["entrega"])
        if visto != self.redactar(pedido, saludo=visto.saludo, nota=visto.nota, despedida=visto.despedida):
            raise EnvioNoPermitido("El mensaje ha cambiado desde que lo viste. Vuelve a leerlo.")
        mensaje_id = self.conn.execute(
            "insert into mensaje (pedido_id, destinatario, asunto, cuerpo, nota, saludo, despedida, canal) "
            "values (%s, %s, %s, %s, %s, %s, %s, 'manual') returning id",
            (pedido_id, visto.destinatario, visto.asunto, visto.cuerpo, visto.nota, visto.saludo,
             visto.despedida)).fetchone()["id"]
        propuesto = self.redactar(pedido)
        antes, contenido = ({"destinatario": m.destinatario, "asunto": m.asunto, "cuerpo": m.cuerpo}
                            for m in (propuesto, visto))
        self.conn.execute(
            "insert into aprobacion (tipo, entidad_id, estado, propuesta, decision, decidido_en) "
            "values ('correo', %s, 'aprobado', %s, %s, now())",
            (mensaje_id, Jsonb(antes), Jsonb({**contenido, "huella": huella, "sin_tocar": visto == propuesto})))
        self.conn.execute("update pedido set estado = 'correo_aprobado' where id = %s", (pedido_id,))

    def marcar_enviado(self, pedido_id: int) -> None:
        """Anota que la persona lo ha enviado por su cuenta. La base comprueba otra vez las dos aprobaciones."""
        estado = self._estado(pedido_id)
        if estado == "enviado":
            return
        if estado != "correo_aprobado":
            raise EnvioNoPermitido("Falta aprobar el mensaje.")
        self.conn.execute("update mensaje set estado = 'enviado', enviado_en = now() "
                          "where pedido_id = %s and estado = 'aprobado'", (pedido_id,))
        self.conn.execute("update pedido set estado = 'enviado' where id = %s", (pedido_id,))
        self.recargar()

    def enviados(self, maximo: int = 30) -> list[Enviado]:
        return [Enviado(r["nombre"], r["entrega"], Mensaje(r["destinatario"], r["asunto"], r["cuerpo"], r["nota"],
                                                           r["saludo"], r["despedida"]),
                        r["canal"], r["enviado_en"], r["sin_tocar"]) for r in self.conn.execute(
            "select m.*, pr.nombre, pe.fecha_entrega_prevista as entrega, "
            "(a.decision ->> 'sin_tocar')::boolean as sin_tocar from mensaje m "
            "join pedido pe on pe.id = m.pedido_id join proveedor pr on pr.id = pe.proveedor_id "
            "join aprobacion a on a.tipo = 'correo' and a.entidad_id = m.id "
            "where m.estado = 'enviado' order by m.enviado_en desc limit %s", (maximo,)).fetchall()]

    def sin_tocar(self) -> tuple[int, int]:
        """De los 30 últimos enviados en los que se anotó, cuántos se aprobaron tal como se propusieron."""
        anotados = [e.sin_tocar for e in self.enviados() if e.sin_tocar is not None]
        return sum(anotados), len(anotados)

    def sugerencias(self) -> dict[str, Sugerencia]:
        por_producto: dict[str, list[Decision]] = {}
        for r in self.conn.execute(
                "select d.*, p.nombre from pedido_decision d join producto p on p.id = d.producto_id "
                "join pedido pe on pe.id = d.pedido_id where pe.estado <> 'cancelado' and pe.repone_a is null "
                "order by d.id").fetchall():
            if r["nombre"] in self.estado.local.productos and r["id"] > self._contestadas.get(r["nombre"], 0):
                por_producto.setdefault(r["nombre"], []).append(_decision(r))
        return {p: s for p, ds in por_producto.items() if (s := sugerir(ds, self.estado.ajustes.get(p, 1.0)))}

    def responder(self, sugerencia: Sugerencia, respuesta: str) -> float:
        factor = sugerencia.tras(respuesta)
        self._guardar_ajuste(sugerencia.producto, factor, respuesta, sugerencia.decisiones[-1].id)
        return factor

    def quitar_ajuste(self, producto: str) -> None:
        self._guardar_ajuste(producto, 1.0, "quitado", self._contestadas.get(producto, 0))

    def _guardar_ajuste(self, producto: str, factor: float, respuesta: str, hasta: int) -> None:
        self.conn.execute("insert into ajuste_producto (producto_id, factor, respuesta, hasta_decision) "
                          "values (%s, %s, %s, %s)", (self._ids[producto], factor, respuesta, hasta))
        self.recargar()

    def _decidir(self, pedido_id: int, estado: str, propuesta: Propuesta, decision: dict) -> None:
        contenido = {
            "proveedor": propuesta.proveedor, "entrega": propuesta.entrega.real.isoformat(),
            "lineas": [{"producto": x.producto, "formatos": x.formatos, "importe": x.calculo.importe,
                        "motivo": x.motivo} for x in propuesta.lineas],
            "sin_pedir": [{"producto": x.producto, "motivo": x.motivo} for x in propuesta.sin_pedir]}
        self.conn.execute(
            "insert into aprobacion (tipo, entidad_id, estado, propuesta, decision, decidido_en) "
            "values ('pedido', %s, %s, %s, %s, now())", (pedido_id, estado, Jsonb(contenido), Jsonb(decision)))

    def confirmar(self, cantidades: Mapping[str, int], origen: str) -> list[Conteo]:
        conteos = [Conteo(p, c, self.estado.hay(p)) for p, c in cantidades.items()]
        for c in conteos:
            self.conn.execute(
                "insert into existencia_confirmada (producto_id, fecha, cantidad, estimada, origen) "
                "values (%s, %s, %s, %s, %s)",
                (self._ids[c.producto], self.hoy, c.contado / 1000, c.estimado / 1000, origen))
        self.recargar()
        return conteos

    def gastado_hoy(self) -> float:
        return gastado_hoy(self.conn)

    def registrar(self, entendido: Entendido) -> int:
        """Guarda la nota, lo que se entendió y lo que costó. Todavía no cambia nada."""
        e = asdict(entendido)
        columnas = {"fecha": self.hoy, "texto": e.pop("nota"), "aclaraciones": Jsonb(e.pop("aclaraciones")),
                    "apuntes": Jsonb(como_json(entendido.apuntes)), "pasos": Jsonb(e.pop("pasos")),
                    **{k: v for k, v in e.items() if k != "apuntes"}}
        huecos = ", ".join(["%s"] * len(columnas))
        return self.conn.execute(f"insert into nota_agente ({', '.join(columnas)}) values ({huecos}) returning id",
                                 list(columnas.values())).fetchone()["id"]

    def apuntar(self, nota_id: int, apuntes: Sequence[Apunte]) -> bool:
        """Lo que la persona ha confirmado empieza a contar. La misma nota solo se confirma una vez."""
        if self.conn.execute("update nota_agente set confirmada_en = now() where id = %s and confirmada_en is null "
                             "returning id", (nota_id,)).fetchone() is None:
            return False
        for a in apuntes:
            if a.tipo != "existencia":
                self.conn.execute(
                    "insert into apunte (nota_id, tipo, frase, proveedor_id, producto_id, fecha, porcentaje, personas, "
                    "texto) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (nota_id, a.tipo, a.frase, self._prov_ids.get(a.proveedor), self._ids.get(a.producto), a.fecha,
                     a.porcentaje, a.personas, a.texto))
        self.confirmar({a.producto: a.cantidad for a in apuntes if a.tipo == "existencia"}, "correccion")
        return True

    def apuntes(self) -> list[Apunte]:
        return list(self._apuntes)

    def quitar_apunte(self, apunte_id: int) -> None:
        self.conn.execute("update apunte set quitado_en = now() where id = %s", (apunte_id,))
        self.recargar()

    def textos_pendientes(self) -> dict[str, dict[str, str]]:
        con_correos = self.conn.execute(
            "select pr.nombre from mensaje m join pedido pe on pe.id = m.pedido_id "
            "join proveedor pr on pr.id = pe.proveedor_id where m.estado <> 'anulado' and m.id > pr.textos_vistos "
            "group by pr.nombre having count(*) >= %s order by pr.nombre", (CORREOS_IGUALES,)).fetchall()
        return {r["nombre"]: t for r in con_correos if (t := self.textos_por_aprender(r["nombre"]))}

    def revision(self) -> Revision:
        r = self.conn.execute("select fecha, cada_dias from revision order by id desc limit 1").fetchone()
        ultima, cada_dias = (r["fecha"], r["cada_dias"]) if r else (None, min(FRECUENCIAS))
        desde, anterior = periodos(self.hoy, ultima, cada_dias)
        ahora, hechas = self._cifras(desde, self.hoy)
        return Revision(self.hoy, ultima, cada_dias, ahora, self._cifras(anterior, desde)[0],
                        [d for d in hechas if d.propuesta != d.decidida], desvios(self._conteos()))

    def _cifras(self, desde: date, hasta: date) -> tuple[Cifras, list[Decision]]:
        """Lo decidido después de `desde` y hasta `hasta`, incluido."""
        hechas = [_decision(r) for r in self.conn.execute(
            "select d.*, p.nombre from pedido_decision d join producto p on p.id = d.producto_id "
            "join pedido pe on pe.id = d.pedido_id where pe.estado <> 'cancelado' and pe.fecha > %s "
            "and pe.fecha <= %s order by d.id", (desde, hasta)).fetchall()]
        correos = self.conn.execute(
            "select (a.decision ->> 'sin_tocar')::boolean as sin_tocar from mensaje m "
            "join aprobacion a on a.tipo = 'correo' and a.entidad_id = m.id join pedido pe on pe.id = m.pedido_id "
            "where m.estado = 'enviado' and a.decision ? 'sin_tocar' and pe.fecha > %s and pe.fecha <= %s",
            (desde, hasta)).fetchall()
        return cifras(hechas, [r["sin_tocar"] for r in correos]), hechas

    def _conteos(self) -> dict[str, list[Conteo]]:
        """Los conteos de cada producto, de viejo a nuevo. Si se contó dos veces un día, vale lo último contado
        frente a lo que se creía al principio."""
        salida: dict[str, list[Conteo]] = {}
        for r in self.conn.execute(
                "select p.nombre, (array_agg(e.cantidad order by e.id desc))[1]::float as contado, "
                "(array_agg(e.estimada order by e.id))[1]::float as estimado from existencia_confirmada e "
                "join producto p on p.id = e.producto_id where e.origen = 'conteo' and e.estimada is not null "
                "and e.fecha between %s and %s group by p.nombre, e.fecha order by e.fecha",
                (self.hoy - timedelta(weeks=SEMANAS_DE_HISTORIA), self.hoy)).fetchall():
            salida.setdefault(r["nombre"], []).append(
                Conteo(r["nombre"], round(r["contado"] * 1000), round(r["estimado"] * 1000)))
        return salida

    def cerrar_revision(self, cada_dias: int) -> None:
        self.conn.execute("insert into revision (fecha, cada_dias) values (%s, %s)", (self.hoy, cada_dias))


def _decision(r: dict) -> Decision:
    return Decision(r["nombre"], r["propuesta"], r["decidida"], round(r["formato"] * 1000),
                    round(r["al_llegar"] * 1000), r["motivo"], r["id"])


# Los documentos de cada pedido, calculados una vez por consulta, y el día en que llegó lo que traen. Un albarán
# posterior dice cuándo se entregó; una factura solo dice cuándo se hizo, así que vale el día en que tocaba el pedido.
SUYO = ("with suyo as materialized (select x.pedido_id, x.documento_id, case when dc.tipo = 'A' "
        "then greatest(dc.fecha, coalesce(pd.llega_el, pd.fecha_entrega_prevista)) "
        "else coalesce(pd.llega_el, pd.fecha_entrega_prevista) end as dia from pedido_documento x "
        "join pedido pd on pd.id = x.pedido_id join documento_compra dc on dc.id = x.documento_id) ")

# Cuánto trae de una línea de pedido su documento. Un albarán y su factura traen lo mismo: vale el tipo de documento
# que más dice, no la suma.
EN_DOCUMENTO = (
    "(select max(t.cantidad) from (select sum(li.cantidad * li.factor_a_base) as cantidad from suyo x "
    "join documento_compra dc on dc.id = x.documento_id join linea li on li.documento_id = dc.id "
    "where x.pedido_id = pe.id and li.producto_id = l.producto_id group by dc.tipo) t)")


def _movimientos(conn, desde: date, hasta: date) -> list[Movimiento]:
    """Lo recibido según los documentos aprobados y lo que ha confirmado una persona.

    Igual que en los precios, lo que ya trae un albarán no vuelve a contar en la factura que lo agrupa. Las
    devoluciones restan.

    Un pedido enviado cuenta como recibido el día que tocaba: entero mientras nadie diga otra cosa, o lo que se
    haya contestado. En cuanto se aprueba su albarán, manda el albarán, salvo que la persona haya dicho que llegó
    menos: entonces se resta la diferencia, porque un albarán también puede traer lo que nunca se descargó.

    Uno que no consta como enviado no cuenta, salvo que alguien haya contestado lo que llegó.
    """
    recibido = conn.execute(
        SUYO + "select coalesce(x.dia, d.fecha) as fecha, p.nombre, "
        "sum(l.cantidad * l.factor_a_base) as cantidad from linea l "
        "join documento_compra d on d.id = l.documento_id join producto p on p.id = l.producto_id "
        "left join (select documento_id, min(dia) as dia from suyo group by 1) x on x.documento_id = d.id "
        "where d.estado = 'validado' and coalesce(x.dia, d.fecha) between %s and %s and l.factor_a_base is not null "
        "and (d.tipo = 'A' or not exists (select 1 from documento_compra a join linea la on la.documento_id = a.id "
        "where a.factura_id = d.id and a.estado = 'validado' and la.producto_id = l.producto_id)) "
        # La factura de todo el mes repite lo que ya contó cada pedido, y con la fecha cambiada.
        "and not (d.tipo = 'F' and (select factura_mensual from proveedor where id = d.proveedor_id) and exists ("
        "select 1 from pedido pe join pedido_linea pl on pl.pedido_id = pe.id where pe.proveedor_id = d.proveedor_id "
        "and pl.producto_id = l.producto_id and (pe.estado = 'enviado' or pe.estado = 'correo_aprobado' "
        "and exists (select 1 from recepcion r where r.pedido_linea_id = pl.id)) "
        "and coalesce(pe.llega_el, pe.fecha_entrega_prevista) between d.fecha - 31 and d.fecha)) "
        "group by 1, p.nombre order by 1", (desde, hasta)).fetchall()
    pedido = conn.execute(
        SUYO + "select coalesce(pe.llega_el, pe.fecha_entrega_prevista) as fecha, p.nombre, "
        "coalesce(r.cantidad, l.cantidad) * coalesce(d.formato, pp.factor_a_base) as cantidad from pedido_linea l "
        "join pedido pe on pe.id = l.pedido_id join producto p on p.id = l.producto_id "
        "join producto_proveedor pp on pp.id = l.producto_proveedor_id "
        "left join pedido_decision d on d.pedido_id = l.pedido_id and d.producto_id = l.producto_id "
        "left join recepcion r on r.pedido_linea_id = l.id "
        "where (pe.estado = 'enviado' or pe.estado = 'correo_aprobado' and r.cantidad is not null) "
        "and coalesce(pe.llega_el, pe.fecha_entrega_prevista) between %s and %s "
        "and coalesce(r.cantidad, l.cantidad) > 0 and not exists ("
        "select 1 from suyo x where x.pedido_id = pe.id and (r.cantidad is null or exists ("
        "select 1 from linea li where li.documento_id = x.documento_id and li.producto_id = l.producto_id))) "
        "order by 1", (desde, hasta)).fetchall()
    de_menos = conn.execute(
        SUYO + "select t.fecha, t.nombre, t.llego - t.en_documento as cantidad from ("
        "select (select max(x.dia) from suyo x where x.pedido_id = pe.id) as fecha, p.nombre, "
        f"r.cantidad * coalesce(d.formato, pp.factor_a_base) as llego, {EN_DOCUMENTO} as en_documento "
        "from recepcion r join pedido_linea l on l.id = r.pedido_linea_id join pedido pe on pe.id = l.pedido_id "
        "join producto p on p.id = l.producto_id join producto_proveedor pp on pp.id = l.producto_proveedor_id "
        "left join pedido_decision d on d.pedido_id = l.pedido_id and d.producto_id = l.producto_id "
        "where r.cantidad < l.cantidad) t where t.llego < t.en_documento and t.fecha between %s and %s",
        (desde, hasta)).fetchall()
    confirmado = conn.execute(
        "select e.fecha, p.nombre, e.cantidad, e.origen from existencia_confirmada e "
        "join producto p on p.id = e.producto_id where e.fecha between %s and %s order by e.id",
        (desde, hasta)).fetchall()
    return ([Movimiento(r["fecha"], r["nombre"], round(float(r["cantidad"]) * 1000))
             for r in (*recibido, *pedido, *de_menos)]
            + [Movimiento(r["fecha"], r["nombre"], round(float(r["cantidad"]) * 1000), r["origen"])
               for r in confirmado])


def gastado_hoy(conn) -> float:
    """Lo gastado hoy en leer notas y respuestas de proveedores: comparten el tope."""
    return conn.execute(
        "select coalesce(sum(coste_usd), 0)::float as g from (select coste_usd, creado_en from nota_agente union all "
        "select coste_usd, creado_en from peticion_respuesta) x where (creado_en at time zone 'Europe/Madrid')::date "
        "= (now() at time zone 'Europe/Madrid')::date").fetchone()["g"]


def recibido_por_semana(conn, hoy: date, semanas: int = 8) -> dict[int, float]:
    """Cuánto se compra de cada producto a la semana, en unidad base: lo recibido o, si es poco, lo de su ficha."""
    fichas = {r["nombre"]: r for r in conn.execute("select id, nombre, consumo_semana from producto").fetchall()}
    salida = {r["id"]: float(r["consumo_semana"]) for r in fichas.values() if r["consumo_semana"]}
    fechas: dict[str, list[Movimiento]] = {}
    for m in _movimientos(conn, hoy - timedelta(weeks=semanas), hoy):
        if m.origen == "recibido":
            fechas.setdefault(m.producto, []).append(m)
    for p, ms in fechas.items():
        dias = (hoy - min(m.fecha for m in ms)).days
        if dias >= DIAS_PARA_APRENDER and (total := sum(m.cantidad for m in ms)) > 0:
            salida[fichas[p]["id"]] = round(total / 1000 / dias * 7, 2)
    return salida


def _alias(conn, hoy: date) -> list[dict]:
    """Cada producto con cada proveedor, con su último precio por formato.

    Primero el proveedor que se eligió tras una prueba y después el de la última compra. Los que se están probando, o
    se probaron sin convencer, no salen si hay otro que lo venda.
    """
    return conn.execute(
        "select pp.id, p.nombre as producto, pr.nombre as proveedor, pp.nombre_en_documento as alias, "
        "pp.unidad_compra as unidad, pp.factor_a_base as factor, u.fecha, "
        "u.precio_unidad_base * pp.factor_a_base as precio "
        "from producto_proveedor pp join producto p on p.id = pp.producto_id "
        "join proveedor pr on pr.id = pp.proveedor_id "
        "left join lateral (select pc.fecha, pc.precio_unidad_base from precio_compra pc "
        "  join linea l on l.documento_id = pc.documento_id and l.orden = pc.linea_orden "
        "  where pc.proveedor_id = pp.proveedor_id and pc.producto_id = pp.producto_id "
        "  and l.descripcion_original = pp.nombre_en_documento and pc.fecha <= %s "
        "  order by pc.fecha desc limit 1) u on true "
        "left join proveedor_a_prueba t on t.producto_id = pp.producto_id and t.proveedor_id = pp.proveedor_id "
        "where t.producto_id is null or t.decision = 'si' or not exists (select 1 from producto_proveedor o "
        "where o.producto_id = pp.producto_id and o.proveedor_id <> pp.proveedor_id) "
        "order by coalesce(t.decision = 'si', false) desc, t.decidido_en desc nulls last, u.fecha desc nulls last, "
        "pp.id", (hoy,)).fetchall()


def _apuntes(conn, desde: date) -> list[Apunte]:
    return [Apunte(r["tipo"], r["frase"], r["producto"], r["proveedor"], r["fecha"], None, r["porcentaje"],
                   r["personas"], r["texto"], r["id"]) for r in conn.execute(
        "select a.id, a.tipo, a.frase, a.fecha, a.porcentaje::float, a.personas, a.texto, p.nombre as producto, "
        "pr.nombre as proveedor from apunte a left join producto p on p.id = a.producto_id "
        "left join proveedor pr on pr.id = a.proveedor_id where a.quitado_en is null and a.fecha >= %s order by a.id",
        (desde,)).fetchall()]


def _calendario(conn, pesos: Mapping[str, float]) -> Calendario:
    filas = conn.execute("select fecha, tipo, extra_pct from dia_especial").fetchall()
    return Calendario(frozenset(r["fecha"] for r in filas if r["tipo"] == "festivo"),
                      frozenset(r["fecha"] for r in filas if r["tipo"] == "cerrado"), {}, dict(pesos),
                      {r["fecha"]: float(r["extra_pct"]) / 100 for r in filas if r["extra_pct"]})


def _en_camino(conn, hoy: date) -> dict[str, list[tuple[date, int]]]:
    salida: dict[str, list[tuple[date, int]]] = {}
    for r in conn.execute(
            "select p.nombre, coalesce(pe.llega_el, pe.fecha_entrega_prevista) as fecha, "
            "l.cantidad * coalesce(d.formato, pp.factor_a_base) as cantidad "
            "from pedido_linea l join pedido pe on pe.id = l.pedido_id join producto p on p.id = l.producto_id "
            "join producto_proveedor pp on pp.id = l.producto_proveedor_id "
            "left join pedido_decision d on d.pedido_id = l.pedido_id and d.producto_id = l.producto_id "
            "where pe.estado in ('aprobado', 'correo_aprobado', 'enviado') "
            "and coalesce(pe.llega_el, pe.fecha_entrega_prevista) > %s",
            (hoy,)).fetchall():
        salida.setdefault(r["nombre"], []).append((r["fecha"], round(float(r["cantidad"]) * 1000)))
    return salida


# --------------------------------------------------------------------------- fichas

def fichas_producto(conn) -> list[dict]:
    return conn.execute("select id, nombre, unidad_base, vida_util_dias, maximo_almacen::float, "
                        "consumo_semana::float, coste_de_faltar::float, peso_pieza::float from producto "
                        "order by nombre").fetchall()


def guardar_ficha_producto(conn, producto_id: int, *, vida_util_dias: int | None, maximo_almacen: float | None,
                           consumo_semana: float | None, coste_de_faltar: float | None,
                           peso_pieza: float | None = None) -> None:
    conn.execute("update producto set vida_util_dias = %s, maximo_almacen = %s, consumo_semana = %s, "
                 "coste_de_faltar = %s, peso_pieza = %s where id = %s",
                 (vida_util_dias, maximo_almacen, consumo_semana, coste_de_faltar, peso_pieza, producto_id))


def fichas_proveedor(conn) -> list[dict]:
    return conn.execute("select id, nombre, dias_reparto, pedido_minimo::float, email_pedidos, contacto, saludo, "
                        "despedida, texto_fijo from proveedor order by nombre").fetchall()


def revisar_correo(texto: str | None) -> str | None:
    """Una sola dirección, o None si está vacío."""
    correo = (texto or "").strip() or None
    if correo and (correo != una_linea(correo) or not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", correo)):
        raise ValueError(f"«{correo}» no parece un correo. Escribe solo uno.")
    return correo


def guardar_ficha_proveedor(conn, proveedor_id: int, dias_reparto: Sequence[str], pedido_minimo: float,
                            email_pedidos: str | None, trato: Trato | None = None) -> None:
    if raros := set(dias_reparto) - set(DIAS_SEMANA):
        raise ValueError(f"Día de reparto desconocido: {', '.join(sorted(raros))}")
    correo = revisar_correo(email_pedidos)
    conn.execute("update proveedor set dias_reparto = %s, pedido_minimo = %s, email_pedidos = %s where id = %s",
                 ([d for d in DIAS_SEMANA if d in dias_reparto], pedido_minimo, correo, proveedor_id))
    if trato:
        conn.execute("update proveedor set contacto = %s, saludo = %s, despedida = %s, texto_fijo = %s where id = %s",
                     (limpiar(trato.contacto, SALUDO_MAXIMO, lineas=False),
                      limpiar(trato.saludo, SALUDO_MAXIMO, lineas=False),
                      limpiar(trato.despedida, DESPEDIDA_MAXIMA), limpiar(trato.texto, NOTA_MAXIMA), proveedor_id))


def dias_especiales(conn, desde: date) -> list[dict]:
    return conn.execute("select fecha, tipo, nombre, extra_pct::float from dia_especial where fecha >= %s "
                        "order by fecha", (desde,)).fetchall()


def guardar_dia_especial(conn, fecha: date, tipo: str, nombre: str, extra_pct: float = 0.0) -> None:
    conn.execute("insert into dia_especial (fecha, tipo, nombre, extra_pct) values (%s, %s, %s, %s) "
                 "on conflict (fecha) do update set tipo = excluded.tipo, nombre = excluded.nombre, "
                 "extra_pct = excluded.extra_pct", (fecha, tipo, nombre.strip(), extra_pct))


def borrar_dia_especial(conn, fecha: date) -> None:
    conn.execute("delete from dia_especial where fecha = %s", (fecha,))
