"""Lo que se aprende cuando la persona cambia la cantidad propuesta.

Cada cambio queda guardado. Si un producto se corrige tres pedidos seguidos en el mismo sentido, se
pregunta qué pasó. Solo hay ajuste si los hechos van en el mismo sentido que los cambios: pedir más
porque se acabó, o pedir menos porque se tiró. Sin esa pregunta, el cálculo copiaría cualquier
costumbre, también la de pedir de más «por si acaso» (medido en eval/simular_compras.py).

La persona decide siempre, y puede quitar el ajuste después. No se entrena ningún modelo.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from comanda.compras.mensaje import Mensaje

SEGUIDAS = 3
CORREOS_IGUALES = 2                      # correos seguidos con el mismo texto para proponer dejarlo fijo
CAMBIO_MINIMO = 0.05                     # por debajo es redondeo del formato, no una costumbre
PASO_MAXIMO = 0.10                       # lo que se mueve de una vez
AJUSTE_MINIMO, AJUSTE_MAXIMO = 0.7, 1.3  # hasta dónde puede llegar un ajuste tras varias veces

# Lo que puede contestar la persona. Solo la primera, o no decir nada, habla de los próximos pedidos.
MOTIVOS = {
    "costumbre": "Siempre hace falta otra cantidad",
    "puntual": "Solo esta vez",
    "existencia": "No hay lo que pone aquí",
}
NO_ENSENAN = frozenset({"puntual", "existencia"})
# Qué pasó con el producto mientras se corregía.
RESPUESTAS = {"se_acabo": "Se acabó", "se_tiro": "Se tiró algo", "otra": "Nada, o las dos"}


@dataclass(frozen=True)
class Decision:
    """Una línea de un pedido aprobado: lo que se propuso y lo que decidió la persona."""

    producto: str
    propuesta: int              # formatos
    decidida: int
    formato: int                # milésimas
    al_llegar: int              # lo que se creía que quedaría al llegar la entrega, en milésimas
    motivo: str | None = None   # clave de MOTIVOS
    id: int = 0

    @property
    def cambio(self) -> float:
        """Cuánto cambia lo que habrá en el almacén. 1,2 = un 20 % más de lo propuesto.

        Se mide sobre el total y no sobre el pedido: pasar de 1 a 2 cajas cuando ya hay 10 es poco.
        """
        antes = self.al_llegar + self.propuesta * self.formato
        return (self.al_llegar + self.decidida * self.formato) / antes if antes else 1.0


@dataclass(frozen=True)
class Sugerencia:
    producto: str
    factor: float               # el que quedaría si se acepta
    actual: float
    decisiones: tuple[Decision, ...]

    @property
    def sube(self) -> bool:
        return self.factor > self.actual

    def tras(self, respuesta: str) -> float:
        """El factor que queda según lo que pasó. Si no encaja con los cambios, todo sigue igual."""
        return self.factor if respuesta == ("se_acabo" if self.sube else "se_tiro") else self.actual


def sugerir(decisiones: Sequence[Decision], actual: float = 1.0) -> Sugerencia | None:
    """`decisiones`: las de un producto desde la última respuesta, de vieja a nueva.

    Aceptar una línea sin tocarla rompe la racha. Un cambio puntual ni suma ni la rompe.
    """
    ultimas = [d for d in decisiones if d.motivo not in NO_ENSENAN][-SEGUIDAS:]
    if len(ultimas) < SEGUIDAS:
        return None
    cambios = [d.cambio for d in ultimas]
    if not (all(c >= 1 + CAMBIO_MINIMO for c in cambios) or all(c <= 1 - CAMBIO_MINIMO for c in cambios)):
        return None
    paso = max(-PASO_MAXIMO, min(PASO_MAXIMO, median(cambios) - 1))
    factor = round(min(AJUSTE_MAXIMO, max(AJUSTE_MINIMO, actual + paso)), 2)
    return None if factor == actual else Sugerencia(ultimas[-1].producto, factor, actual, tuple(ultimas))


def textos_repetidos(ultimos: Sequence[Mensaje], de_siempre: Mensaje) -> dict[str, str]:
    """Lo que la persona ha escrito igual en los últimos correos a un proveedor y no es lo que ya se pone solo.

    `ultimos`: los aprobados desde la última respuesta, de viejo a nuevo. Un texto borrado dos veces también
    cuenta: se propone quitarlo.
    """
    ultimos = ultimos[-CORREOS_IGUALES:]
    if len(ultimos) < CORREOS_IGUALES:
        return {}
    salida = {}
    for campo in ("saludo", "nota", "despedida"):
        escritos = {getattr(m, campo) for m in ultimos}
        if len(escritos) == 1 and escritos != {getattr(de_siempre, campo)}:
            salida[campo] = escritos.pop()
    return salida
