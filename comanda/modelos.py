"""Contrato de salida del lector de facturas y albaranes.

El mismo modelo sirve para tres cosas:
- el esquema que se pide a Claude (salida estructurada),
- la «verdad» etiquetada de cada documento ficticio,
- la comparación campo a campo en la evaluación.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from comanda.textos import una_linea

IMPORTE_MAXIMO = 9_999_999.0


def _hasta(maximo: float, si_no: float | None = None):
    """Una cifra imposible no se guarda recortada: queda vacía para que la persona la escriba."""
    return AfterValidator(lambda v: si_no if v is not None and not (math.isfinite(v) and abs(v) <= maximo) else v)


# Lo que se lee de una foto no es de fiar: el papel lo escribe otro y el modelo puede equivocarse. Los límites
# se aplican al crear el documento, venga del modelo o del formulario. El esquema que se pide al modelo no cambia.
Texto = Annotated[str, AfterValidator(una_linea)]
Codigo = Annotated[str, AfterValidator(lambda v: una_linea(v, 60))]
Importe = Annotated[float | None, _hasta(IMPORTE_MAXIMO)]
Porcentaje = Annotated[float | None, _hasta(100)]


class LineaLeida(BaseModel):
    descripcion: Texto = Field(description="Texto del producto tal cual aparece en el documento")
    cantidad: Annotated[float, _hasta(IMPORTE_MAXIMO, 0.0)]
    unidad: Codigo | None = Field(default=None, description="kg, l, ud, caja, docena...")
    precio_unitario: Importe = Field(
        default=None, description="Precio por unidad de compra sin IVA; null si el documento no lo trae"
    )
    descuento_pct: Porcentaje = Field(default=None, description="Descuento en %, null si no hay")
    iva_pct: Porcentaje = Field(default=None, description="Tipo de IVA o IGIC de la línea, el que ponga el documento")
    importe: Importe = Field(default=None, description="Importe de la línea sin IVA")
    albaran_numero: Codigo | None = Field(
        default=None, description="Número de albarán si la factura agrupa líneas por albarán"
    )


class DocumentoLeido(BaseModel):
    tipo: Literal["F", "A", "P", "O"] = Field(
        description="F = factura, A = albarán o nota de entrega, P = presupuesto, proforma u oferta, "
                    "O = cualquier otro documento (pedido, ticket, extracto...)")
    proveedor_nombre: Texto
    proveedor_cif: Codigo | None = None
    numero: Codigo
    fecha: Codigo = Field(description="Fecha del documento en formato AAAA-MM-DD")
    fecha_vencimiento: Codigo | None = Field(default=None, description="AAAA-MM-DD, solo facturas")
    base_imponible: Importe = None
    total_iva: Importe = None
    total: Importe = None
    albaranes_referenciados: list[Codigo] = Field(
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
