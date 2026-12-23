"""Mide cuánto acierta, cuánto cuesta y cuánto tarda cada modelo leyendo los documentos.

Uso:
    python eval/medir_lectura.py --simulado            # sin clave: prueba el circuito
    python eval/medir_lectura.py                       # Haiku 5.5 y Sonnet 5.5 de verdad
    python eval/medir_lectura.py --modelos haiku --docs doc01 doc02
    python eval/medir_lectura.py --conjunto dificil    # 40 documentos con fotos difíciles

Escribe eval/resultados/<fecha>_<etiqueta>.json (todo el detalle) y .md (resumen).
Las ejecuciones simuladas van a eval/resultados/simulado/ y no se suben al repositorio.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from comanda.evaluacion.metricas import CAMPOS_CABECERA, comparar  # noqa: E402
from comanda.evaluacion.simulado import ClienteSimulado  # noqa: E402
from comanda.lector.extraer import MODELOS, leer_documento  # noqa: E402
from comanda.modelos import Verdad  # noqa: E402

CONJUNTOS = {"basico": RAIZ / "datos" / "sinteticos" / "documentos",
             "dificil": RAIZ / "datos" / "sinteticos" / "documentos_dificiles",
             "descuentos": RAIZ / "datos" / "sinteticos" / "documentos_descuentos",
             "albaranes": RAIZ / "datos" / "sinteticos" / "documentos_albaranes"}
DIR_RESULTADOS = RAIZ / "eval" / "resultados"


def cargar_verdades(dir_docs: Path, ids: list[str] | None = None) -> list[Verdad]:
    verdades = [Verdad.model_validate_json(p.read_text(encoding="utf-8"))
                for p in sorted((dir_docs / "verdad").glob("*.json"))]
    return [v for v in verdades if not ids or v.id in ids]


def _pct(a: int, b: int) -> float:
    return round(100 * a / b, 1) if b else 0.0


def resumir(resultados, lecturas) -> dict:
    ok = defaultdict(int)
    tot = defaultdict(int)
    por_variante = defaultdict(lambda: [0, 0])
    for r in resultados:
        for c, n in r.totales.items():
            tot[c] += n
            ok[c] += r.aciertos[c]
        por_variante[r.variante][0] += r.campos_ok
        por_variante[r.variante][1] += r.campos_total
    cab = [c for c in tot if c in CAMPOS_CABECERA]
    lin = [c for c in tot if c.startswith("linea.")]
    con_error = [r for r in resultados if not r.perfecto]
    detectados = [r for r in con_error if r.cuadra is False]
    segundos = [lec.segundos for lec in lecturas if lec.error is None]
    return {
        "documentos": len(resultados),
        "acierto_campos_pct": _pct(sum(ok.values()), sum(tot.values())),
        "acierto_cabecera_pct": _pct(sum(ok[c] for c in cab), sum(tot[c] for c in cab)),
        "acierto_lineas_pct": _pct(sum(ok[c] for c in lin), sum(tot[c] for c in lin)),
        "documentos_perfectos": sum(r.perfecto for r in resultados),
        "lineas_encontradas_pct": _pct(sum(r.lineas_encontradas for r in resultados),
                                       sum(r.lineas_verdad for r in resultados)),
        "lineas_inventadas": sum(r.lineas_inventadas for r in resultados),
        "errores_detectados_por_cuadre": f"{len(detectados)} de {len(con_error)}",
        "fallos_de_llamada": sum(lec.error is not None for lec in lecturas),
        "coste_total_usd": round(sum(lec.coste_usd for lec in lecturas), 5),
        "coste_medio_usd": round(statistics.mean(lec.coste_usd for lec in lecturas), 6),
        "segundos_medio": round(statistics.mean(segundos), 2) if segundos else None,
        "segundos_max": round(max(segundos), 2) if segundos else None,
        "acierto_por_campo_pct": {c: _pct(ok[c], tot[c]) for c in sorted(tot)},
        "acierto_por_variante_pct": {v: _pct(a, b) for v, (a, b) in sorted(por_variante.items())},
    }


def informe_md(meta: dict, resumenes: dict) -> str:
    filas = [
        ("Acierto en campos", "acierto_campos_pct", "%"),
        ("Acierto en cabecera", "acierto_cabecera_pct", "%"),
        ("Acierto en líneas", "acierto_lineas_pct", "%"),
        ("Documentos perfectos", "documentos_perfectos", ""),
        ("Líneas encontradas", "lineas_encontradas_pct", "%"),
        ("Líneas inventadas", "lineas_inventadas", ""),
        ("Errores que delata el cuadre", "errores_detectados_por_cuadre", ""),
        ("Llamadas fallidas", "fallos_de_llamada", ""),
        ("Coste total (USD)", "coste_total_usd", ""),
        ("Coste por documento (USD)", "coste_medio_usd", ""),
        ("Segundos por documento", "segundos_medio", ""),
    ]
    modelos = list(resumenes)
    lineas = [f"# Medición de lectura · {meta['etiqueta']}", ""]
    if meta["simulado"]:
        lineas += ["> **SIMULADO.** Respuestas falsas para probar el circuito; no es una medición.", ""]
    lineas += [f"Fecha: {meta['fecha']} · Documentos: {meta['documentos']} · "
               f"Esfuerzo: {meta['esfuerzo'] or 'por defecto del modelo'}", "",
               "| Métrica | " + " | ".join(modelos) + " |",
               "|---|" + "---|" * len(modelos)]
    for nombre, clave, suf in filas:
        lineas.append(f"| {nombre} | " + " | ".join(f"{resumenes[m][clave]}{suf}" for m in modelos)
                      + " |")
    lineas += ["", "## Acierto por variante de foto", "",
               "| Variante | " + " | ".join(modelos) + " |", "|---|" + "---|" * len(modelos)]
    variantes = sorted({v for m in modelos for v in resumenes[m]["acierto_por_variante_pct"]})
    for v in variantes:
        lineas.append(f"| {v} | " + " | ".join(
            f"{resumenes[m]['acierto_por_variante_pct'].get(v, '-')}%" for m in modelos) + " |")
    lineas += ["", "## Acierto por campo", "",
               "| Campo | " + " | ".join(modelos) + " |", "|---|" + "---|" * len(modelos)]
    for c in resumenes[modelos[0]]["acierto_por_campo_pct"]:
        lineas.append(f"| {c} | " + " | ".join(
            f"{resumenes[m]['acierto_por_campo_pct'][c]}%" for m in modelos) + " |")
    return "\n".join(lineas) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="Mide la lectura de facturas y albaranes.")
    ap.add_argument("--modelos", nargs="+", default=["haiku", "sonnet"], choices=list(MODELOS))
    ap.add_argument("--docs", nargs="*", help="ids concretos, p. ej. doc01 doc05")
    ap.add_argument("--esfuerzo", choices=["low", "medium", "high"], default=None)
    ap.add_argument("--simulado", action="store_true", help="usa respuestas falsas, sin API")
    ap.add_argument("--conjunto", choices=list(CONJUNTOS), default="basico")
    ap.add_argument("--etiqueta", help="nombre del resultado; por defecto, «referencia» o «dificil»")
    args = ap.parse_args()
    args.etiqueta = args.etiqueta or ("referencia" if args.conjunto == "basico" else args.conjunto)

    dir_docs = CONJUNTOS[args.conjunto]
    verdades = cargar_verdades(dir_docs, args.docs)
    cliente = ClienteSimulado(verdades, dir_docs) if args.simulado else None
    if cliente is None:
        import anthropic

        cliente = anthropic.Anthropic()

    detalle, resumenes = {}, {}
    for alias in args.modelos:
        modelo = MODELOS[alias]
        resultados, lecturas = [], []
        for v in verdades:
            fotos = [dir_docs / f for f in (v.imagen, *v.paginas)]
            lec = leer_documento(fotos if v.paginas else fotos[0], modelo, cliente, args.esfuerzo)
            res = comparar(v, lec.documento)
            resultados.append(res)
            lecturas.append(lec)
            estado = lec.error or f"{res.campos_ok}/{res.campos_total} campos"
            print(f"{alias:7} {v.id} {v.variante:16} {estado} · {lec.segundos:.1f}s "
                  f"· {lec.coste_usd:.5f}$")
            detalle.setdefault(alias, []).append({
                "id": v.id, "variante": v.variante, "plantilla": v.plantilla,
                "campos_ok": res.campos_ok, "campos_total": res.campos_total,
                "perfecto": res.perfecto, "cuadra": res.cuadra, "fallos": res.fallos,
                "lineas_inventadas": res.lineas_inventadas,
                "tokens_entrada": lec.tokens_entrada, "tokens_salida": lec.tokens_salida,
                "segundos": round(lec.segundos, 2), "coste_usd": lec.coste_usd,
                "error": lec.error,
                "leido": lec.documento.model_dump() if lec.documento else None,
            })
        resumenes[modelo] = resumir(resultados, lecturas)

    ahora = datetime.now()
    meta = {"fecha": ahora.isoformat(timespec="seconds"), "etiqueta": args.etiqueta,
            "simulado": args.simulado, "documentos": len(verdades), "esfuerzo": args.esfuerzo,
            "modelos": [MODELOS[a] for a in args.modelos]}
    destino = DIR_RESULTADOS / "simulado" if args.simulado else DIR_RESULTADOS
    destino.mkdir(parents=True, exist_ok=True)
    base = destino / f"{ahora:%Y-%m-%d}_{args.etiqueta}"
    base.with_suffix(".json").write_text(json.dumps(
        {"meta": meta, "resumen": resumenes, "detalle": detalle}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    base.with_suffix(".md").write_text(informe_md(meta, resumenes), encoding="utf-8")
    print(f"\nResumen en {base.with_suffix('.md').relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
