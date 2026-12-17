# Medición de lectura · referencia (17-12-2026)

Primera medición real con la API de Claude, lanzada por Victor en GitHub Codespaces con
`python eval/medir_lectura.py` (esfuerzo por defecto de cada modelo). Este resumen se ha
reconstruido a partir de la salida de consola, guardada tal cual en
[`2026-12-17_referencia_consola.txt`](2026-12-17_referencia_consola.txt). El detalle por campo
(JSON) quedó en el Codespace y se añadirá cuando se suba.

| Métrica | claude-haiku-5-5 | claude-sonnet-5-5 |
|---|---|---|
| Acierto en campos | 99,6 % (988 de 992) | 99,8 % (990 de 992) |
| Documentos sin ningún fallo de campo | 18 de 20 | 18 de 20 |
| Documentos con fallos | doc01 (2), doc02 (2) | doc01 (1), doc04 (1) |
| Llamadas fallidas | 0 | 0 |
| Coste total, 20 documentos | 0,017 $ | 0,309 $ |
| Coste por documento | 0,0008 $ | 0,0155 $ |
| Segundos por documento, mediana | 3,2 | 3,6 |
| Segundos por documento, máximo | 18,7 (primera llamada) | 7,9 |

Proyección a 200 documentos al mes: unos 0,17 $ con Haiku y unos 3,1 $ con Sonnet.

## Cómo leerlo

- **Los dos modelos están en el techo de este conjunto.** La diferencia son 2 campos de 992;
  con 20 documentos no distingue a un modelo del otro.
- **Haiku cuesta unas 19 veces menos** con un acierto casi igual. Es el candidato por defecto,
  con Sonnet como segunda lectura cuando el documento no cuadre.
- Los fallos se concentran en los albaranes de lácteos (doc01, doc02, doc04). Hay que mirar
  el detalle por campo para saber qué campo falla.

## Límites

- **Las imágenes son sintéticas.** Están dibujadas por ordenador con letra de imprenta limpia;
  las degradaciones (giro, sombra, ruido, sello) son simuladas. No hay luz real, arrugas,
  papel térmico desvaído ni anotaciones a mano. Por eso el 99 % no es una cifra que se pueda
  esperar con fotos reales ni sirve para dar por cumplido el objetivo del 95 % de la fase 1.
- 20 documentos de 5 proveedores y 3 plantillas: pocos para comparar modelos con confianza.
- Una sola ejecución por modelo; no se ha medido la variación entre ejecuciones.

## Siguiente paso

Endurecer el conjunto en la fase 1: más plantillas y proveedores, letra a mano, papel térmico,
fotos reales de documentos ficticios impresos y casos trampa (factura con instrucciones dentro).
