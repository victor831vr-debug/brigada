# Ventas diarias de un restaurante (YAZ, Stuttgart)

**Datos públicos reales**, sin modificar. Son la única parte no simulada del simulador de compras.

- `yaz_target.csv`: unidades vendidas al día de siete ingredientes principales.
- `yaz_data.csv`: fecha, festivos, cierres y tiempo de cada uno de esos 765 días (4 de octubre de 2013 a 7 de
  noviembre de 2015), en el mismo orden.

## De dónde salen

Copiados del paquete de Python [`ddop`](https://pypi.org/project/ddop/0.7.6/), versión 0.7.6, que los distribuye
como «YAZ dataset» con licencia BSD de tres cláusulas ([LICENSE](LICENSE)).

Una descripción que coincide (mismo tipo de restaurante, ciudad y siete productos) está publicada por Fabian
Taigel y Jan Meller en Mendeley Data con licencia CC BY 4.0,
[doi:10.17632/7s3ys9ntnz.1](https://doi.org/10.17632/7s3ys9ntnz.1). Parece el mismo conjunto, pero no se han
comparado los dos archivos.

## Cómo se usan

Solo se aprovecha cuánto sube o baja cada día respecto a lo normal. Cada serie se asigna a un plato ficticio y se
reescala a sus raciones (`datos/sinteticos/compras.yaml`). Los días cerrados, festivos o casi vacíos del original
se sustituyen por el mismo día de la semana anterior, porque los festivos los pone el calendario ficticio.

Son ventas, no demanda: si un día se agotó algo, el dato no lo dice.
