"""Contrato de salida del lector de facturas y albaranes.

El mismo modelo sirve para tres cosas:
- el esquema que se pide a Claude (salida estructurada),
- la «verdad» etiquetada de cada documento ficticio,
- la comparación campo a campo en la evaluación.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LineaLeida(BaseModel):
    descripcion: str = Field(description="Texto del producto tal cual aparece en el documento")
    cantidad: float
    unidad: str | None = Field(default=None, description="kg, l, ud, caja, docena...")
    precio_unitario: float | None = Field(
        default=None, description="Precio por unidad de compra sin IVA; null si el documento no lo trae"
    )
    descuento_pct: float | None = Field(default=None, description="Descuento en %, null si no hay")
    iva_pct: float | None = Field(default=None, description="Tipo de IVA de la línea: 4, 10 o 21")
    importe: float | None = Field(default=None, description="Importe de la línea sin IVA")
    albaran_numero: str | None = Field(
        default=None, description="Número de albarán si la factura agrupa líneas por albarán"
    )


class DocumentoLeido(BaseModel):
    tipo: Literal["F", "A", "P", "O"] = Field(
        description="F = factura, A = albarán o nota de entrega, P = presupuesto, proforma u oferta, "
                    "O = cualquier otro documento (pedido, ticket, extracto...)")
    proveedor_nombre: str
    proveedor_cif: str | None = None
    numero: str
    fecha: str = Field(description="Fecha del documento en formato AAAA-MM-DD")
    fecha_vencimiento: str | None = Field(default=None, description="AAAA-MM-DD, solo facturas")
    base_imponible: float | None = None
    total_iva: float | None = None
    total: float | None = None
    albaranes_referenciados: list[str] = Field(
        default_factory=list, description="Números de albarán que la factura dice agrupar"
    )
    lineas: list[LineaLeida]


class Verdad(DocumentoLeido):
    """Etiqueta de un documento ficticio: lo que el lector debería devolver, más metadatos."""

    id: str
    imagen: str
    paginas: list[str] = Field(default_factory=list)  # fotos de las páginas 2 en adelante
    plantilla: str
    variante: str
    es_simulado: bool = True
