"""Pasa una serie de compras por las reglas en orden cronológico, como si se fueran aprobando una a una."""

from __future__ import annotations

from comanda.precios.reglas import Alerta, Observacion, Umbrales, evaluar, sin_sospechosos


def reproducir(serie: list[Observacion], umbrales: Umbrales | None = None) -> list[Alerta]:
    """Alertas que habría dado la serie. Una compra sospechosa (R4) no cuenta para comparar (`sin_sospechosos`)."""
    umbrales = umbrales or Umbrales()
    historial: dict[tuple[int, int], list[Observacion]] = {}
    ultimas: dict[int, dict[int, Observacion]] = {}  # producto -> proveedor -> última compra válida
    alertas: list[Alerta] = []
    for obs in sorted(serie, key=lambda o: (o.fecha, o.producto_id, o.proveedor_id)):
        propias = historial.setdefault((obs.producto_id, obs.proveedor_id), [])
        otros = [o for p, o in ultimas.get(obs.producto_id, {}).items() if p != obs.proveedor_id]
        nuevas = evaluar(obs, propias, otros, umbrales)
        alertas += nuevas
        propias.append(obs)
        ultimas.setdefault(obs.producto_id, {})[obs.proveedor_id] = sin_sospechosos(propias, umbrales)[-1]
    return alertas
