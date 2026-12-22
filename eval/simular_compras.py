"""Pasa un año simulado por cada forma de pedir y compara lo que cuesta pedir mal.

Uso:
    python eval/simular_compras.py                 # escribe eval/resultados/<fecha>_simulador_compras.md
    python eval/simular_compras.py --sin-guardar   # solo lo enseña

No llama a ningún modelo ni necesita clave. Tarda menos de un minuto y siempre da lo mismo.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from comanda.compras.escenario import cargar_escenario, cargar_parametros  # noqa: E402
from comanda.compras.medicion import Costes, costes, error_por_dias, intervalo  # noqa: E402
from comanda.compras.simulador import FORMAS, Resultado, simular  # noqa: E402

# Dos tramos distintos de las ventas públicas, los dos desde un lunes.
ANOS = {"principal": date(2013, 10, 7), "de contraste": date(2014, 8, 11)}
MARGENES = (0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)
CON_MARGEN = {"encargado": "margen_encargado", "encargado cuidadoso": "margen_cuidadoso"}
REFERENCIAS = ("repetir", "encargado", "encargado cuidadoso")
# Lo que hace la persona para que la existencia estimada no se pierda. La última es la propuesta.
CONFIRMAR = {
    "nunca": {"maximo_por_noche": 0, "conteo_semanal": False, "queda_poco": False},
    "cinco preguntas por noche": {"conteo_semanal": False, "queda_poco": False},
    "conteo semanal": {"conteo_semanal": True, "queda_poco": False},
    "conteo semanal y «queda poco»": {"conteo_semanal": True, "queda_poco": True},
}
PROPUESTA = list(CONFIRMAR)[-1]
PERSONAS = {"mira": "Cuenta el almacén y corrige", "de más": "Añade siempre un 20 %"}
APRENDER = {"nunca": "No se aprende", "siempre": "Se copia la costumbre", "preguntando": "Se pregunta qué pasó"}
AGENTE = "reglas"
TECHO = "demanda conocida"


@dataclass
class Medida:
    resultado: Resultado
    costes: Costes
    margen: float | None = None


def medir_forma(inicio_serie: date, forma: str, margen: float | None, confirmar: str = PROPUESTA,
                correcciones: tuple[str, str] = ("nadie", "nunca")) -> Medida:
    parametros = {**cargar_parametros(), "inicio_serie_publica": inicio_serie}
    parametros["confirmaciones"] |= CONFIRMAR[confirmar]
    parametros["correcciones"] = dict(zip(("persona", "aprender"), correcciones, strict=True))
    if margen is not None:
        parametros[CON_MARGEN[forma]] = margen
    r = simular(cargar_escenario(parametros), forma)
    return Medida(r, costes(r), margen)


def medir() -> dict[str, dict[str, Medida]]:
    """Cada encargado usa el margen que menos le cuesta ese mismo año: la ventaja es para ellos."""
    casos = [(ano, forma, m) for ano in ANOS for forma in FORMAS
             for m in (MARGENES if forma in CON_MARGEN else (None,))]
    with ProcessPoolExecutor() as procesos:
        medidas = list(procesos.map(medir_forma, *zip(*((ANOS[a], f, m) for a, f, m in casos), strict=True)))
    mejores: dict[str, dict[str, Medida]] = {ano: {} for ano in ANOS}
    for (ano, forma, _), medida in zip(casos, medidas, strict=True):
        actual = mejores[ano].get(forma)
        if actual is None or medida.costes.total.sum() < actual.costes.total.sum():
            mejores[ano][forma] = medida
    return mejores


def medir_confirmaciones() -> dict[str, dict[str, Medida]]:
    """Las reglas con cada forma de confirmar, los dos años."""
    casos = [(ano, c) for ano in ANOS for c in CONFIRMAR]
    with ProcessPoolExecutor() as procesos:
        medidas = list(procesos.map(medir_forma, [ANOS[a] for a, _ in casos], [AGENTE] * len(casos),
                                    [None] * len(casos), [c for _, c in casos]))
    salida: dict[str, dict[str, Medida]] = {ano: {} for ano in ANOS}
    for (ano, c), m in zip(casos, medidas, strict=True):
        salida[ano][c] = m
    return salida


def medir_aprendizaje() -> dict[tuple[str, str], dict[str, Medida]]:
    """Las reglas con una persona que cambia cantidades, según lo que se aprenda de ella."""
    casos = [(x, y, ano) for x in PERSONAS for y in APRENDER for ano in ANOS]
    n = len(casos)
    with ProcessPoolExecutor() as procesos:
        medidas = list(procesos.map(medir_forma, [ANOS[a] for *_, a in casos], [AGENTE] * n, [None] * n,
                                    [PROPUESTA] * n, [(x, y) for x, y, _ in casos]))
    salida: dict[tuple[str, str], dict[str, Medida]] = {}
    for (x, y, ano), m in zip(casos, medidas, strict=True):
        salida.setdefault((x, y), {})[ano] = m
    return salida


def eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".") + " €"


def num(x: float, decimales: int = 1) -> str:
    return f"{x:.{decimales}f}".replace(".", ",")


def tabla(cabecera: list[str], filas: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(cabecera) + " |", "|---" + "|---:" * (len(cabecera) - 1) + "|",
            *("| " + " | ".join(f) + " |" for f in filas), ""]


def tabla_costes(medidas: dict[str, Medida]) -> list[str]:
    filas = []
    for forma, m in medidas.items():
        c, e = m.costes, m.resultado.escenario
        pedidas = sum(sum(e.demanda[d.fecha].values()) for d in m.resultado.medido)
        filas.append([forma + (f" (margen {100 * m.margen:.0f} %)" if m.margen is not None else ""),
                      eur(c.compras.sum()), eur(c.tirado.sum()), eur(c.margen_perdido.sum()),
                      num(100 * c.platos_perdidos.sum() / pedidas) + " %", f"**{eur(c.total.sum())}**"])
    return tabla(["Forma de pedir", "Compras", "Tirado", "Margen perdido", "Raciones no servidas", "Coste"], filas)


def tabla_ahorro(medidas: dict[str, Medida], semilla: int, frente_a: str) -> list[str]:
    filas = []
    for ref in REFERENCIAS:
        diferencia = medidas[ref].costes.total - medidas[frente_a].costes.total
        bajo, alto = intervalo(diferencia, semilla)
        filas.append([ref, eur(diferencia.sum()), f"{eur(bajo)} a {eur(alto)}"])
    return tabla(["Contra", "Ahorro en el año", "Intervalo del 95 %"], filas)


def tabla_confirmaciones(anos: dict[str, dict[str, Medida]]) -> list[str]:
    filas = [[c, *(eur(anos[a][c].costes.total.sum()) for a in ANOS)] for c in CONFIRMAR]
    return tabla(["Qué confirma la persona", *(f"Coste, año {a}" for a in ANOS)], filas)


def tabla_aprendizaje(medidas: dict[tuple[str, str], dict[str, Medida]]) -> list[str]:
    filas = [[PERSONAS[x], APRENDER[y], *(eur(anos[a].costes.total.sum()) for a in ANOS),
              *(num(100 * anos[a].resultado.lineas_cambiadas, 0) + " %" for a in ANOS)]
             for (x, y), anos in medidas.items()]
    return tabla(["Persona", "Qué se hace con sus cambios", *(f"Coste, año {a}" for a in ANOS),
                  *(f"Líneas cambiadas, año {a}" for a in ANOS)], filas)


def tabla_margen(medidas: dict[str, Medida]) -> list[str]:
    partes = (0.25, 0.5, 1.0)
    filas = []
    for forma, m in medidas.items():
        usada = m.resultado.escenario.parametros["parte_margen_perdida"]
        filas.append([forma, *(eur((m.costes.tirado + m.costes.margen_perdido * x / usada).sum()) for x in partes)])
    return tabla(["Coste si un plato que falta pierde…", "un cuarto del margen", "la mitad (elegido)", "todo"], filas)


def tabla_error(m: Medida) -> list[str]:
    filas = [[f["dias"], str(f["casos"]), num(f["error_medio"]), num(f["sesgo"]),
              num(100 * f["mas_de_un_dia"], 0) + " %"]
             for f in error_por_dias(m.resultado.errores)]
    return tabla(["Días sin confirmar", "Casos", "Error medio", "Sesgo", "Se equivoca más de un día"], filas)


def lineas_sobre_tope(m: Medida) -> float:
    pedidas = [c for c in m.resultado.calculos if c.formatos]
    return sum("pasa_del_tope" in c.avisos for c in pedidas) / len(pedidas)


def informe(anos: dict[str, dict[str, Medida]], confirmaciones: dict[str, dict[str, Medida]],
            aprendizaje: dict[tuple[str, str], dict[str, Medida]]) -> str:
    p = anos["principal"]
    parametros = p[TECHO].resultado.escenario.parametros
    semilla = parametros["semilla"]
    lineas = [
        "# Simulador de compras: referencias, cálculo y techo",
        "",
        "**Datos simulados.** La variación diaria de la demanda sale de ventas reales publicadas de un",
        "restaurante de Stuttgart ([datos/publicos/yaz](../../datos/publicos/yaz/README.md)); el local, los platos,",
        "los precios, las caducidades y el almacén son ficticios. Los euros sirven para comparar formas de pedir, no",
        "para predecir los de un negocio. «Reglas» es el cálculo del agente, todavía sin modelo.",
        "",
        f"Se miden {parametros['semanas_medidas']} semanas, después de {parametros['semanas_previas']} de preparación. "
        "Coste = valor de lo tirado + mitad del margen de",
        "los platos que faltan. Las compras van aparte: lo comprado se vende, se tira o queda en el almacén, y",
        "sumarlas contaría dos veces lo tirado.",
        "",
        "## Lo que cuesta pedir mal en un año",
        "",
        *tabla_costes(p),
        "Cada encargado usa el margen de seguridad que menos le cuesta ese mismo año, una ventaja que nadie",
        "tendría de verdad.",
        "",
        "## Cuánto ahorra el cálculo",
        "",
        "Coste de cada referencia menos el de «reglas», semana a semana. En negativo, la referencia gana.",
        "",
        *tabla_ahorro(p, semilla, AGENTE),
        "«Reglas» no ve el almacén: trabaja con la existencia estimada, un conteo a la semana y los avisos de",
        "«queda poco». El encargado cuidadoso lo cuenta todo cada noche.",
        "",
        "## Cuánto vale confirmar lo que hay",
        "",
        "El mismo cálculo, según lo que haga la persona para corregir la existencia estimada. Al contar se falla",
        f"hasta un {100 * parametros['confirmaciones']['error_conteo']:.0f} %.",
        "",
        *tabla_confirmaciones(confirmaciones),
        "Sin que nadie confirme nada, el resultado depende del año: la estimación se separa de lo que hay y nadie",
        "lo ve.",
        "",
        f"De las líneas pedidas en el año principal, el {num(100 * lineas_sobre_tope(p[AGENTE]))} % pasa del tope",
        "habitual y pediría una confirmación aparte.",
        "",
        "## ¿Conviene aprender de los cambios de la persona?",
        "",
        "Una persona simulada cambia cantidades de «reglas». Tras tres cambios seguidos en el mismo sentido se puede",
        "copiar su costumbre (hasta un 10 % más o menos cada vez) o preguntarle antes si el producto se acabó o se",
        "tiró, y ajustar solo si encaja.",
        "",
        *tabla_aprendizaje(aprendizaje),
        "Aprender no abarata el pedido por sí solo. Copiar cualquier costumbre sale caro cuando la persona pide de",
        "más por si acaso. Preguntar evita casi todo ese daño y, con quien mira el almacén, deja menos líneas que",
        "cambiar.",
        "",
        "## Cuánto se podría ahorrar como mucho",
        "",
        "Diferencia, semana a semana, con quien ya supiera lo que se va a vender. Un agente real quedará por debajo.",
        "",
        *tabla_ahorro(p, semilla, TECHO),
        "## Si cambia el margen que se pierde",
        "",
        *tabla_margen(p),
        "Los márgenes de seguridad no se vuelven a ajustar para cada columna.",
        "",
        "## Cuánto se equivoca la existencia estimada",
        "",
        "Medido con «reglas» y solo las cinco preguntas por noche, en días de consumo de un laborable. Un sesgo",
        "negativo quiere decir que se cree que hay menos de lo que hay.",
        "",
        *tabla_error(confirmaciones["principal"]["cinco preguntas por noche"]),
        "## Otro año, para contrastar",
        "",
        "El mismo restaurante con otro tramo de las ventas públicas (desde el 11 de agosto de 2014). Los dos",
        "tramos comparten ocho semanas medidas, así que no son dos pruebas del todo independientes.",
        "",
        *tabla_costes(anos["de contraste"]),
        "Ahorro del cálculo:",
        "",
        *tabla_ahorro(anos["de contraste"], semilla, AGENTE),
        "## Límites",
        "",
        "- Las ventas públicas son ventas, no demanda: si allí se agotó algo, aquí no se ve.",
        "- Un festivo vende como un fin de semana por hipótesis, y las formas que miran el calendario lo saben.",
        "- Los precios no cambian en todo el año y cada producto tiene un solo proveedor.",
        "- No hay mermas de cocina, robos ni errores del proveedor. En un local real la existencia estimada se",
        "  desviará más.",
        "- El techo pide reparto a reparto: conoce la demanda, pero no está demostrado que sea el óptimo.",
        "- La desviación diaria supuesta (30 %) y la forma del colchón se eligieron mirando estos dos mismos años.",
        "  Con datos nuevos, «reglas» puede salir algo peor. Los márgenes de los encargados tienen esa misma ventaja.",
        "- El tiempo de gestión no se simula. Se medirá con pedidos cronometrados.",
        "",
    ]
    return "\n".join(lineas)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-guardar", action="store_true")
    args = ap.parse_args()
    texto = informe(medir(), medir_confirmaciones(), medir_aprendizaje())
    print(texto)
    if not args.sin_guardar:
        ruta = RAIZ / "eval" / "resultados" / f"{date.today():%Y-%m-%d}_simulador_compras.md"
        ruta.write_text(texto, encoding="utf-8")
        print(f"Guardado en {ruta.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
