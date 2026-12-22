# Ventas diarias de una cadena de panaderías

**Datos públicos reales.** 30 series de tienda y producto, del 2 de enero de 2016 al 30 de abril de 2019
(1.215 días). Sirven para probar el cálculo del pedido con una variación de ventas distinta de la que se usó al
ajustarlo (`eval/probar_ahorro.py`).

## De dónde salen

Del conjunto «bakery» que distribuye el paquete de Python [`ddop`](https://pypi.org/project/ddop/0.7.6/),
versión 0.7.6, con licencia BSD de tres cláusulas ([LICENSE](LICENSE)). El paquete no dice de qué empresa
proceden; tiendas y productos van numerados.

`demanda.csv` se obtiene con `extraer.py`: elige 30 combinaciones de tienda y producto que abren casi todos los
días y copia sus ventas sin cambiarlas. La columna de festivos también es la del original. La columna `weekday`
del original va un día desplazada respecto a la fecha; se usa la fecha.

## Límites

- Son panaderías, no un restaurante. Solo se aprovecha cuánto sube o baja cada día respecto a lo normal.
- Son ventas, no demanda: un producto agotado se ve como una venta baja.
- Las tiendas comparten fechas, así que el tiempo y los festivos las mueven a la vez.
