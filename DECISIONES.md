# Decisiones

Registro de las decisiones de diseño: qué se eligió, qué se descartó y por qué.
Cada entrada se escribe cuando se toma la decisión y no se borra; si cambia, se añade otra.

> Las entradas marcadas como **borrador** las propuso Claude. Victor las revisa y las
> reescribe con sus palabras, que son las que se defienden en una entrevista.

## Plantilla

```
## NNN · Título corto
Fecha: AAAA-MM-DD · Estado: propuesta | aceptada | sustituida por NNN

Contexto: qué problema había.
Decisión: qué se hace.
Alternativas: qué se descartó y por qué.
Consecuencias: qué se gana, qué se pierde y qué habrá que vigilar.
```

---

## 001 · Facturas y albaranes en una sola tabla

Fecha: 2026-12-17 · Estado: aceptada (decidida por Victor) · **borrador de redacción**

Contexto: algunos proveedores entregan un albarán con cada pedido y mandan una factura a mes
vencido que los agrupa. Hay que cruzar unos con otros.

Decisión: una tabla `documento_compra` con la columna `tipo` (`F` factura, `A` albarán) y una
tabla `linea` común. Cada albarán apunta a su factura con `factura_id`.

Alternativas: dos tablas separadas. Se descartó porque cabecera y líneas son iguales y el lector
devuelve la misma estructura para los dos.

Consecuencias: el cruce es una consulta sobre la misma tabla (vistas `cruce_factura_albaranes` y
`cruce_factura_albaranes_cantidades`). Para no contar dos veces un precio, la vista de precios
usa los albaranes y solo las facturas que no agrupan albaranes.

## 002 · Facturas ficticias generadas por script

Fecha: 2026-12-17 · Estado: propuesta · **borrador**

Contexto: el repositorio es público y no puede llevar facturas reales.

Decisión: un generador con semilla fija dibuja 20 documentos con tres plantillas y siete
degradaciones de foto, y escribe a la vez la verdad en JSON.

Alternativas: dibujarlas a mano o fotografiar facturas impresas. Más realista, pero lento y
difícil de ampliar a las 60 del plan.

Consecuencias: la verdad es exacta y reproducible. El límite es que no son fotos reales: luz,
arrugas y letra a mano se quedan cortas. La comprobación final se hará con facturas reales del
local, fuera del repositorio.

## 003 · Una sola función para llamar a Claude, con salida estructurada

Fecha: 2026-12-17 · Estado: propuesta · **borrador**

Contexto: hay que comparar modelos y poder cambiarlos sin tocar el resto.

Decisión: `comanda/lector/extraer.py` es la única puerta a la API. Usa salida estructurada con
el modelo Pydantic `DocumentoLeido`, que también es el formato de la verdad y de la comparación.
Las sumas no las hace el modelo: el código comprueba si cuadran.

Consecuencias: cambiar de modelo es un parámetro. Si el modelo rechaza o se corta, se registra
como fallo; en la evaluación no se usa un modelo de reserva, porque mezclaría resultados.

## 004 · Las fotos se guardan detrás de una interfaz

Fecha: 2026-12-17 · Estado: propuesta · **borrador**

Contexto: Victor quiere que la app de captura guarde la foto en Google Drive y a la vez extraiga
las líneas.

Decisión: `AlmacenFotos` con una versión local ahora y otra para Google Drive en la fase 1. El
documento guarda `foto_drive_id` para abrir el original desde la bandeja de aprobación.

Consecuencias: los tests no dependen de Google. Queda por decidir en la fase 1 cómo se autentica
(cuenta de servicio o OAuth) y la estructura de carpetas.

## 005 · Nada sin aprobación humana

Fecha: 2026-12-17 · Estado: aceptada (instrucción del proyecto) · **borrador de redacción**

Decisión: tabla `aprobacion` con lo que propuso la IA y lo que quedó tras la revisión. Los
documentos leídos entran como `pendiente` y solo los `validado` alimentan precios y costes.

Consecuencias: cada corrección queda guardada y sirve para medir y mejorar el lector.
