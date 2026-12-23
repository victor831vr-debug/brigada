"""Mide cuánto acierta la lectura de lo que contesta un proveedor, cuánto cuesta y cuántas veces falla.

Uso:
    python eval/medir_respuestas.py --simulado       # sin clave: prueba el circuito, no mide nada
    python eval/medir_respuestas.py                  # Haiku 5.5, cada respuesta tres veces
    python eval/medir_respuestas.py --modelo sonnet --veces 1

Una respuesta solo cuenta como acertada si todos sus datos lo están en todas las repeticiones. Se mira lo que vería
la persona, ya pasado por las comprobaciones del código. Un dato mal puesto y uno en blanco son los dos un fallo,
pero se cuentan aparte: el blanco lo rellena la persona y el malo puede colarse.

Escribe eval/resultados/<fecha>_respuestas.json y .md (los simulados, en eval/resultados/simulado/).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from comanda.compras.situaciones import ClienteGuionado  # noqa: E402
from comanda.precios.peticion import Oferta  # noqa: E402
from comanda.precios.respuesta import MODELO, MODELOS, Lectura, como_json, leer  # noqa: E402

DIR_RESULTADOS = RAIZ / "eval" / "resultados"


def cargar() -> list[dict]:
    return yaml.safe_load((RAIZ / "datos" / "evaluacion" / "respuestas.yaml").read_text(encoding="utf-8"))["respuestas"]


def _esperadas(caso: dict) -> dict[int, Oferta]:
    salida = {}
    for i, nombre in enumerate(caso["productos"], start=1):
        e = caso["espera"].get(nombre)
        if e is False or e == "no":
            salida[i] = Oferta(i, disponible=False)
        elif e:
            salida[i] = Oferta(i, True, e["precio"], "", e["trae"], e.get("impuestos", "no_dice"), e.get("pct", 0.0))
    return salida


def fallos(caso: dict, r: Lectura) -> list[str]:
    """Qué no coincide. Empieza por «blanco:» si solo falta un dato, y la persona lo tendría que poner."""
    if r.error:
        return [f"error: {r.error}"]
    salida, espera, nombres = [], _esperadas(caso), list(caso["productos"])
    for i in sorted(espera.keys() | r.ofertas.keys()):
        nombre, bien, leido = nombres[i - 1], espera.get(i), r.ofertas.get(i)
        if bien is None:
            salida.append(f"{nombre}: no decía nada")
        elif leido is None:
            salida.append(f"blanco: {nombre}")
        elif bien.disponible != leido.disponible:
            salida.append(f"{nombre}: si lo tiene")
        elif bien.disponible:
            for campo in ("precio", "contenido", "impuestos", "impuesto_pct"):
                a, b = getattr(bien, campo), getattr(leido, campo)
                if a != b:
                    salida.append(f"blanco: {nombre}, {campo}" if b in (None, 0.0) else f"{nombre}, {campo}: {b}")
    if caso["condiciones"] is not None:
        tipos = {t for t, _ in r.condiciones}
        salida += [f"blanco: {t}" for t in sorted(set(caso["condiciones"]) - tipos)]
        salida += [f"condición de más: {t}" for t in sorted(tipos - set(caso["condiciones"]))]
    return salida


def _guion(caso: dict) -> str:
    """Una lectura perfecta, para probar el circuito sin clave. La frase es el texto entero."""
    texto = " ".join(caso["texto"].split())
    productos = []
    for i, o in _esperadas(caso).items():
        productos.append({
            "producto": list(caso["productos"])[i - 1], "disponible": o.disponible, "precio": o.precio,
            "unidad": "caja", "envases": None, "medida": None, "medida_unidad": None, "impuestos": o.impuestos,
            "impuesto_pct": o.impuesto_pct or None, "frase": texto[:300]})
        if o.contenido == 1:
            productos[-1]["unidad"] = caso["productos"][productos[-1]["producto"]]
        elif o.contenido == 12:
            productos[-1]["unidad"] = "docena" if "docena" in texto else "caja"
        if o.contenido and productos[-1]["unidad"] == "caja":
            gramos = o.contenido < 1
            productos[-1] |= {"medida": o.contenido * 1000 if gramos else o.contenido,
                              "medida_unidad": "g" if gramos else list(caso["productos"].values())[i - 1]}
    return json.dumps({"transcripcion": "", "productos": productos, "condiciones": [
        {"tipo": t, "frase": texto[:300]} for t in caso["condiciones"] or []]})


def probar(caso: dict, modelo: str, cliente) -> dict:
    productos = dict(enumerate(caso["productos"].items(), start=1))
    r = leer(caso["texto"], productos, modelo=modelo, cliente=cliente or ClienteGuionado([_guion(caso)]))
    return {"fallos": fallos(caso, r), "leido": como_json(r), "error": r.error, "detalle": r.detalle,
            "coste_usd": r.coste_usd, "segundos": round(r.segundos, 2)}


def informe(casos: list[dict], veces: dict[int, list[dict]], modelo: str, simulado: bool) -> str:
    todas = [v for vs in veces.values() for v in vs]
    bien = {n for n, vs in veces.items() if not any(v["fallos"] for v in vs)}
    malos = sum(any(not f.startswith("blanco") for f in v["fallos"]) for v in todas)
    blancos = sum(bool(v["fallos"]) for v in todas) - malos
    lineas = [f"# Lectura de respuestas de proveedores · {datetime.now():%d/%m/%Y}", "",
              "**Simulado: prueba el circuito, no mide nada.**" if simulado else f"Modelo: `{MODELOS[modelo]}`.",
              f"Respuestas inventadas, cada una {len(todas) // len(veces)} veces.", "", "| | |", "|---|---|",
              f"| Respuestas acertadas | {len(bien)} de {len(veces)} |",
              f"| Lecturas acertadas | {len(todas) - malos - blancos} de {len(todas)} |",
              f"| Con algún dato mal puesto | {malos} |", f"| Solo con datos en blanco | {blancos} |",
              f"| Coste por lectura | {statistics.mean(v['coste_usd'] for v in todas):.5f} $ |",
              f"| Tiempo (mediana) | {statistics.median(v['segundos'] for v in todas):.1f} s |", "",
              "| N.º | Familia | Bien | Fallos |", "|---|---|---|---|"]
    for c in casos:
        vs = veces[c["n"]]
        que = "; ".join(dict.fromkeys(f for v in vs for f in v["fallos"]))
        lineas.append(f"| {c['n']} | {c['familia']} | {sum(not v['fallos'] for v in vs)} de {len(vs)} | {que} |")
    return "\n".join(lineas) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--simulado", action="store_true")
    p.add_argument("--modelo", choices=list(MODELOS), default=MODELO)
    p.add_argument("--veces", type=int, default=3)
    a = p.parse_args()
    cliente = None
    if not a.simulado:
        import anthropic

        cliente = anthropic.Anthropic(timeout=60, max_retries=3)
    casos = cargar()
    with ThreadPoolExecutor(4) as hilos:
        tareas = {c["n"]: [hilos.submit(probar, c, a.modelo, cliente) for _ in range(a.veces)] for c in casos}
        veces = {n: [t.result() for t in ts] for n, ts in tareas.items()}
    carpeta = DIR_RESULTADOS / "simulado" if a.simulado else DIR_RESULTADOS
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = carpeta / f"{datetime.now():%Y-%m-%d}_respuestas{'' if a.modelo == MODELO else '_' + a.modelo}"
    texto = informe(casos, veces, a.modelo, a.simulado)
    nombre.with_suffix(".md").write_text(texto, encoding="utf-8")
    nombre.with_suffix(".json").write_text(json.dumps(veces, ensure_ascii=False, indent=1), encoding="utf-8")
    print(texto)
    print(f"Guardado en {nombre.relative_to(RAIZ)}.md y .json")


if __name__ == "__main__":
    main()
