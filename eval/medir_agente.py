"""Mide cuánto acierta el agente de compras con las notas, cuánto cuesta y cuántas veces falla.

Uso:
    python eval/medir_agente.py --simulado             # sin clave: prueba el circuito, no mide nada
    python eval/medir_agente.py                        # Haiku 5.5, cada situación tres veces
    python eval/medir_agente.py --modelos haiku sonnet --situaciones 11 18 29

Una situación solo cuenta como superada si acierta en todas las repeticiones. Aciertan los cambios exactos:
apuntar algo de más es un fallo. Que la respuesta esté bien escrita no se comprueba solo: el informe la copia
para leerla.

Escribe eval/resultados/<fecha>_agente_<etiqueta>.json (todo el detalle) y .md (resumen).
Las ejecuciones simuladas van a eval/resultados/simulado/ y no se suben al repositorio.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from comanda.compras.agente import ESFUERZO, MODELO, como_json, entender  # noqa: E402
from comanda.compras.fuentes import DIAS_DEMO, FuenteFicticia  # noqa: E402
from comanda.compras.situaciones import ClienteGuionado, Situacion, cargar, estado, fallos, llamadas  # noqa: E402
from comanda.lector.extraer import MODELOS  # noqa: E402

DIR_RESULTADOS = RAIZ / "eval" / "resultados"
GASTO_MAXIMO_USD = 2.0


def probar(s: Situacion, modelo: str, esfuerzo: str, cliente) -> dict:
    """Una vez, con el restaurante ficticio recién preparado."""
    fuente = FuenteFicticia(DIAS_DEMO[s.dia])
    e = entender(fuente, s.nota, modelo=modelo, esfuerzo=esfuerzo,
                 cliente=cliente or ClienteGuionado(llamadas(s.espera, s.nota, s.dice, fuente)))
    return {"fallos": fallos(s.espera, e), "apuntes": como_json(e.apuntes), "pregunta": e.pregunta,
            "respuesta": e.respuesta, "error": e.error, "detalle": e.detalle, "llamadas": e.llamadas,
            "tokens_entrada": e.tokens_entrada, "tokens_salida": e.tokens_salida, "coste_usd": e.coste_usd,
            "segundos": round(e.segundos, 2), "pasos": list(e.pasos)}


def resumir(situaciones: list[Situacion], veces: dict[int, list[dict]]) -> dict:
    todas = [v for vs in veces.values() for v in vs]
    superadas = {n for n, vs in veces.items() if not any(v["fallos"] for v in vs)}
    familias = {}
    for s in situaciones:
        bien, total = familias.get(s.familia, (0, 0))
        familias[s.familia] = (bien + (s.n in superadas), total + 1)
    segundos = [v["segundos"] for v in todas if not v["error"]]
    return {
        "situaciones": len(veces), "superadas": len(superadas), "familias": familias,
        "intentos": len(todas), "intentos_bien": sum(not v["fallos"] for v in todas),
        "fallos_de_llamada": sum(bool(v["error"]) for v in todas),
        "herramientas_rechazadas": sum(p["error"] for v in todas for p in v["pasos"]),
        "llamadas_medias": round(statistics.mean(v["llamadas"] for v in todas), 1),
        "coste_total_usd": round(sum(v["coste_usd"] for v in todas), 4),
        "coste_por_nota_usd": round(statistics.mean(v["coste_usd"] for v in todas), 6),
        "segundos_mediana": round(statistics.median(segundos), 1) if segundos else None,
        "segundos_max": round(max(segundos), 1) if segundos else None,
    }


def informe(meta: dict, situaciones: list[Situacion], resumenes: dict, veces: dict) -> str:
    modelos = list(resumenes)
    filas = [("Situaciones superadas", lambda r: f"{r['superadas']} de {r['situaciones']}"),
             *((f"· {f}", lambda r, f=f: "{} de {}".format(*r["familias"].get(f, (0, 0))))
               for f in dict.fromkeys(s.familia for s in situaciones)),
             ("Intentos bien", lambda r: f"{r['intentos_bien']} de {r['intentos']}"),
             ("Llamadas fallidas", lambda r: r["fallos_de_llamada"]),
             ("Cambios que rechazó el código", lambda r: r["herramientas_rechazadas"]),
             ("Llamadas por nota", lambda r: r["llamadas_medias"]),
             ("Coste total (USD)", lambda r: r["coste_total_usd"]),
             ("Coste por nota (USD)", lambda r: r["coste_por_nota_usd"]),
             ("Segundos por nota (mediana / máximo)", lambda r: f"{r['segundos_mediana']} / {r['segundos_max']}")]
    lineas = [f"# Medición del agente de compras · {meta['etiqueta']}", ""]
    if meta["simulado"]:
        lineas += ["> **SIMULADO.** Contesta un guion, no un modelo. Prueba el circuito; no es una medición.", ""]
    if meta["estado"] == "propuesta":
        lineas += ["> Las situaciones están propuestas y sin revisar: el resultado es provisional.", ""]
    if meta["parado"]:
        lineas += ["> **INCOMPLETA.** Se paró al llegar al gasto máximo.", ""]
    lineas += [f"Fecha: {meta['fecha']} · Repeticiones: {meta['repeticiones']} · Esfuerzo: {meta['esfuerzo']}. Una "
               "situación se supera si acierta todas las veces.", "",
               "| | " + " | ".join(modelos) + " |", "|---|" + "---|" * len(modelos),
               *(f"| {nombre} | " + " | ".join(str(dato(resumenes[m])) for m in modelos) + " |"
                 for nombre, dato in filas), "", "## Lo que falló", ""]
    malas = [f"- **{s.n}** ({m}) «{s.nota}»: " + "; ".join(dict.fromkeys(x for v in veces[m][s.n] for x in v["fallos"]))
             + f". Falló {sum(bool(v['fallos']) for v in veces[m][s.n])} de {len(veces[m][s.n])} veces."
             for m in modelos for s in situaciones if any(v["fallos"] for v in veces[m].get(s.n, ()))]
    lineas += malas or ["Nada."]
    lineas += ["", "## Lo que contestó (primera vez)", "", "Para leerlo: esto no se corrige solo.", "",
               *(f"- **{s.n}** ({m}) «{s.nota}» → {v['pregunta'] or v['respuesta'] or '(nada)'}"
                 for m in modelos for s in situaciones for v in veces[m].get(s.n, ())[:1])]
    return "\n".join(lineas) + "\n"


def main(argumentos: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(description="Mide el agente de compras.")
    ap.add_argument("--modelos", nargs="+", default=[MODELO], choices=list(MODELOS))
    ap.add_argument("--situaciones", nargs="*", type=int, help="números concretos, p. ej. 11 18")
    ap.add_argument("--repeticiones", type=int, default=3)
    ap.add_argument("--esfuerzo", choices=["low", "medium", "high"], default=ESFUERZO)
    ap.add_argument("--gasto-maximo", type=float, default=GASTO_MAXIMO_USD, help="se para al llegar a estos dólares")
    ap.add_argument("--simulado", action="store_true", help="contesta un guion, sin API")
    ap.add_argument("--etiqueta", default="referencia")
    args = ap.parse_args(argumentos)

    elegidas = [s for s in cargar() if s.como == "agente"
                and (s.n in args.situaciones if args.situaciones else s.elegida)]
    if not elegidas:
        ap.error("ninguna de esas situaciones se mide con el modelo")
    cliente = None
    if not args.simulado:
        import anthropic

        cliente = anthropic.Anthropic(timeout=60, max_retries=4)

    veces: dict[str, dict[int, list[dict]]] = {}
    gastado, parado = 0.0, False
    for alias in args.modelos:
        for s in elegidas:
            if parado := gastado >= args.gasto_maximo:
                break
            suyas = veces.setdefault(MODELOS[alias], {})
            suyas[s.n] = [probar(s, alias, args.esfuerzo, cliente) for _ in range(args.repeticiones)]
            gastado += sum(v["coste_usd"] for v in suyas[s.n])
            mal = [v["fallos"] for v in suyas[s.n] if v["fallos"]]
            print(f"{alias:7} {s.n:2} {'bien' if not mal else f'MAL {len(mal)} de {args.repeticiones}: {mal[0][0]}'}")

    ahora = datetime.now()
    meta = {"fecha": ahora.isoformat(timespec="seconds"), "etiqueta": args.etiqueta, "simulado": args.simulado,
            "repeticiones": args.repeticiones, "esfuerzo": args.esfuerzo, "estado": estado(), "parado": parado}
    resumenes = {m: resumir([s for s in elegidas if s.n in v], v) for m, v in veces.items()}
    destino = DIR_RESULTADOS / "simulado" if args.simulado else DIR_RESULTADOS
    destino.mkdir(parents=True, exist_ok=True)
    base = destino / f"{ahora:%Y-%m-%d}_agente_{args.etiqueta}"
    base.with_suffix(".json").write_text(json.dumps({"meta": meta, "resumen": resumenes, "detalle": veces},
                                                    ensure_ascii=False, indent=2), encoding="utf-8")
    texto = informe(meta, elegidas, resumenes, veces)
    base.with_suffix(".md").write_text(texto, encoding="utf-8")
    print("\n" + texto.split("## Lo que contestó")[0])
    print(f"Resumen en {base.with_suffix('.md').relative_to(RAIZ)}")
    return base.with_suffix(".md")


if __name__ == "__main__":
    main()
