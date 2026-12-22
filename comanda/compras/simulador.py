"""Pasa el mismo año por cada forma de pedir.

Cada día: llega lo pedido, se sirve, se tira lo caducado, se actualiza la existencia estimada y, si
al día siguiente reparte un proveedor, se le pide. Las semanas previas las lleva siempre el
encargado, para que todas las formas empiecen a medir con el mismo almacén.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from math import ceil

import numpy as np

from comanda.compras.calculo import Calculo
from comanda.compras.escenario import UN_DIA, Escenario
from comanda.compras.estado import Estado
from comanda.compras.existencias import Almacen, ConsumoPrevisto, ExistenciaEstimada
from comanda.compras.formas import (
    DemandaConocida,
    Dia,
    Encargado,
    EncargadoAlDia,
    EncargadoCuidadoso,
    Reglas,
    ReglasConPersona,
    Repetir,
    Situacion,
    niveles_fijos,
)

FORMAS = ("repetir", "encargado", "encargado cuidadoso", "reglas", "demanda conocida")


@dataclass(frozen=True)
class ErrorEstimacion:
    fecha: date
    producto: str
    dias_sin_confirmar: int
    estimada: int
    real: int
    consumo_diario: float


@dataclass
class Resultado:
    forma: str
    escenario: Escenario
    diario: list[Dia]
    valor_inicial: float                       # euros en el almacén al empezar a medir
    valor_final: float
    errores: list[ErrorEstimacion] = field(default_factory=list)
    calculos: list[Calculo] = field(default_factory=list)   # solo de la forma «reglas»
    estado: Estado | None = None               # solo si la simulación se paró antes de acabar
    lineas_cambiadas: float = 0.0              # parte de las líneas que cambió la persona, si la hay
    completados: int = 0                       # pedidos ampliados para llegar al mínimo del proveedor

    @property
    def medido(self) -> list[Dia]:
        return [d for d in self.diario if d.fecha >= self.escenario.inicio_medido]


def orden_de_servicio(raciones: dict[str, int]) -> list[str]:
    """Reparte las raciones de cada plato a lo largo del día, siempre igual."""
    momentos = [((k + 0.5) / n, plato) for plato, n in raciones.items() for k in range(n)]
    return [plato for _, plato in sorted(momentos)]


def servir(escenario: Escenario, almacen: Almacen, anotacion: Dia) -> None:
    """Sirve cada ración si están todos sus ingredientes. Si falta alguno, el plato se pierde entero."""
    queda = {p: almacen.total(p) for p in escenario.productos}
    gastado: dict[str, int] = defaultdict(int)
    for plato in orden_de_servicio(escenario.demanda[anotacion.fecha]):
        receta = escenario.platos[plato].receta
        agotados = [p for p, c in receta if queda[p] < c]
        if agotados:
            anotacion.faltan[plato] = anotacion.faltan.get(plato, 0) + 1
            anotacion.agotados.update(agotados)
            continue
        for p, c in receta:
            queda[p] -= c
            gastado[p] += c
    for p, c in gastado.items():
        almacen.gastar(p, c)
    anotacion.gastado = dict(gastado)


def ajustar_pedido(escenario: Escenario, almacen: Almacen, proveedor: str, pedido: dict[str, int]):
    """Límites que valen para todas las formas: lo que no cabe no se pide y hay que llegar al mínimo.

    Si el pedido se queda corto, se completa con los productos que más aguantan.
    """
    productos = escenario.productos
    hueco = {p: max(0, productos[p].maximo - almacen.total(p)) // productos[p].formato for p in pedido}
    final = {p: min(n, hueco[p]) for p, n in pedido.items()}
    importe = sum(n * productos[p].precio_formato for p, n in final.items())
    minimo = escenario.proveedores[proveedor].pedido_minimo
    if importe == 0 or importe >= minimo:
        return final, False
    for p in sorted(final, key=lambda p: (-productos[p].vida_util, p)):
        falta = ceil((minimo - importe) / productos[p].precio_formato)
        extra = min(max(0, falta), hueco[p] - final[p])
        final[p] += extra
        importe += extra * productos[p].precio_formato
    return (final if importe >= minimo else dict.fromkeys(final, 0)), True


def _almacen_inicial(escenario: Escenario, consumo: ConsumoPrevisto) -> dict[str, int]:
    """Lo justo para llegar a la primera entrega, con un 30 % de margen."""
    inicio = escenario.fechas[0]
    cantidades = {}
    for p, x in escenario.productos.items():
        primera = next(e.real for e in escenario.entregas[x.proveedor] if e.real > inicio)
        dias = [inicio + i * UN_DIA for i in range((primera - inicio).days)]
        cantidades[p] = min(x.maximo, round(1.3 * sum(consumo.del_dia(p, d) for d in dias)))
    return cantidades


def _gasto_por_dia_semana(escenario: Escenario, diario: list[Dia]) -> dict[int, dict[str, float]]:
    """Lo que se gastó de media cada día de la semana, sin contar los festivos."""
    por_dia = {}
    for k in range(7):
        dias = [d for d in diario if d.fecha.weekday() == k and not escenario.calendario.sin_reparto(d.fecha)]
        por_dia[k] = {p: sum(d.gastado.get(p, 0) for d in dias) / len(dias) for p in escenario.productos}
    return por_dia


def _niveles_escritos(escenario: Escenario, margen: float) -> dict[str, int]:
    cal = escenario.calendario
    por_dia = {k: {p: x.consumo_semana_escrito / cal.peso_semana
                   * cal.pesos["fin_de_semana" if k >= 5 else "laborable"]
                   for p, x in escenario.productos.items()} for k in range(7)}
    return niveles_fijos(escenario, por_dia, margen)


def _crear_forma(escenario: Escenario, forma: str, previas: list[Dia]):
    p = escenario.parametros
    visto = _gasto_por_dia_semana(escenario, previas)
    if forma == "repetir":
        return Repetir()
    if forma == "encargado":
        return Encargado(niveles_fijos(escenario, visto, p["margen_encargado"]))
    if forma == "encargado cuidadoso":
        return EncargadoCuidadoso(visto, p["margen_cuidadoso"])
    if forma == "encargado al día":     # no está en FORMAS: solo lo usa eval/probar_ahorro.py
        return EncargadoAlDia(p["margen_cuidadoso"])
    if forma == "reglas":
        corrige = p["correcciones"]
        if corrige["persona"] == "nadie":
            return Reglas(p["variabilidad_diaria"])
        return ReglasConPersona(p["variabilidad_diaria"], corrige["persona"], corrige["aprender"],
                                EncargadoCuidadoso(visto, p["margen_cuidadoso"]))
    if forma == "demanda conocida":
        return DemandaConocida()
    raise ValueError(f"forma de pedir desconocida: {forma}")


# (proveedor, día en que tocaba, formatos pedidos) -> lo que llega de verdad y cuándo
Reparto = Callable[[str, date, dict[str, int]], list[tuple[date, dict[str, int]]]]


def simular(escenario: Escenario, forma: str, hasta: date | None = None,
            reparto: Reparto | None = None) -> Resultado:
    """Pasa el año entero, o se para al cerrar el día `hasta` y deja su estado en el resultado.

    Sin `reparto`, cada pedido llega entero el día que toca.
    """
    p = escenario.parametros
    conf = p["confirmaciones"]
    productos = escenario.productos
    fechas = escenario.fechas

    consumo = ConsumoPrevisto(escenario)
    almacen = Almacen(productos)
    estimada = ExistenciaEstimada(escenario, consumo)
    for prod, cantidad in _almacen_inicial(escenario, consumo).items():
        almacen.recibir(prod, cantidad, fechas[0])
        estimada.almacen.recibir(prod, cantidad, fechas[0])
        estimada.confirmado[prod] = fechas[0]

    # El azar solo decide las correcciones y no depende de la forma de pedir: todas ven el mismo.
    azar = np.random.default_rng(p["semilla"]).random((len(fechas), len(productos), 5))
    posicion = {prod: i for i, prod in enumerate(productos)}

    quien = Encargado(_niveles_escritos(escenario, p["margen_previo"]))
    resultado = Resultado(forma, escenario, [], 0.0, 0.0)
    diario = resultado.diario
    pensados: dict[tuple[str, date], dict[str, int]] = {}
    por_dia: dict[str, list[float]] = defaultdict(list)
    por_llegar: dict[date, list[dict[str, int]]] = defaultdict(list)

    for i, hoy in enumerate(fechas):
        if hoy == escenario.inicio_medido:
            resultado.valor_inicial = almacen.valor()
        dia = Dia(hoy, i // 7)
        diario.append(dia)

        for pedido in por_llegar.pop(hoy, []):
            for prod, n in pedido.items():
                cantidad = n * productos[prod].formato
                if cantidad:
                    dia.recibido[prod] = dia.recibido.get(prod, 0) + cantidad
                    almacen.recibir(prod, cantidad, hoy)
                    estimada.almacen.recibir(prod, cantidad, hoy)
        servir(escenario, almacen, dia)
        dia.tirado = almacen.tirar_caducado(hoy)

        estimada.pasar_dia(hoy)
        if hoy >= escenario.inicio_medido:
            resultado.errores += [
                ErrorEstimacion(hoy, prod, estimada.dias_sin_confirmar(prod, hoy),
                                estimada.almacen.total(prod), almacen.total(prod), consumo.laborable(prod))
                for prod in productos]
        contado: dict[str, int] = {}
        if conf["conteo_semanal"] and hoy.weekday() == 6:
            for prod in productos:
                desvio = conf["error_conteo"] * (2 * azar[i, posicion[prod], 4] - 1)
                contado[prod] = round(almacen.total(prod) * (1 + desvio))
                estimada.confirmar(prod, contado[prod], hoy)
        if conf["queda_poco"]:
            for prod in productos:
                poco = consumo.laborable(prod)
                if almacen.total(prod) < poco < estimada.almacen.total(prod) \
                        and azar[i, posicion[prod], 3] < conf["probabilidad_queda_poco"]:
                    estimada.confirmar(prod, round(poco / 2), hoy)
        for prod in estimada.por_confirmar(hoy, conf["maximo_por_noche"], conf["dias_sin_confirmar"]):
            responde, falla, sentido, *_ = azar[i, posicion[prod]]
            if responde < conf["probabilidad_respuesta"]:
                dicho = almacen.total(prod)
                if falla < conf["probabilidad_error"]:
                    dicho = round(dicho * (1 + conf["error_relativo"] * (1 if sentido < 0.5 else -1)))
                estimada.confirmar(prod, dicho, hoy)

        if hoy.weekday() == 6:
            semana = diario[-7:]
            total: dict[str, int] = defaultdict(int)
            for d in semana:
                for prod, c in d.recibido.items():
                    total[prod] += c
            consumo.cerrar_semana(total, [d.fecha for d in semana], contado)

        manana = hoy + UN_DIA
        if hoy == hasta:
            resultado.estado = Estado(escenario, hoy, estimada, consumo, por_dia, p["variabilidad_diaria"])
        if manana > fechas[-1] or hoy == hasta:
            break
        if manana == escenario.inicio_medido:
            quien = _crear_forma(escenario, forma, diario)
        for proveedor, entregas in escenario.entregas.items():
            for entrega, siguiente in zip(entregas, entregas[1:], strict=False):
                if entrega.real != manana:
                    continue
                situacion = Situacion(escenario, hoy, proveedor, entrega, siguiente, diario, pensados,
                                      estimada, consumo, por_dia, almacen, quien.permisos)
                pensado = quien.pedir(situacion)
                pedido, completado = ajustar_pedido(escenario, almacen, proveedor, pensado)
                pensados[proveedor, entrega.prevista] = pensado
                for llega, cosas in reparto(proveedor, manana, pedido) if reparto else [(manana, pedido)]:
                    por_llegar[llega].append(cosas)
                for prod, n in pedido.items():
                    por_dia[prod].append(n * productos[prod].formato / len(situacion.dias_a_cubrir))
                if completado and manana >= escenario.inicio_medido:
                    resultado.completados += 1
    resultado.valor_final = almacen.valor()
    resultado.calculos = getattr(quien, "calculos", [])
    if isinstance(quien, ReglasConPersona):
        resultado.lineas_cambiadas = quien.cambiadas / quien.lineas
    return resultado
