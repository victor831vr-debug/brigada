# Pedir otra vez lo que no llegó

**Datos simulados**, con los mismos años nuevos y casos difíciles que la
[prueba del ahorro](2026-12-22_ahorro_anos_nuevos.md). Una de cada diez líneas pedidas no viene. Al cerrar
ese día se compara lo que se pidió con lo que llegó y lo que falte se pide al mismo proveedor para el día
siguiente, si es laborable y no le tocaba venir. La cantidad la calcula cada forma de pedir, solo hasta el
reparto siguiente.

## En resumen

- **Si nadie repone lo que falta,** el cálculo pasa de 12.300 € a 110.342 € al año.
- **Con el pedido urgente** se queda en 26.312 €. Si el proveedor solo puede la mitad de las veces, en 65.804 €.
- **Sale a 3,1 pedidos urgentes por semana,** que hay que aprobar uno a uno.

## Stuttgart recombinado, 30 años

Coste medio al año: lo que se tira más el margen que se pierde.

| Caso | Forma de pedir | Año normal | Sin urgentes | Lo trae la mitad de las veces | Lo trae siempre | Urgentes por semana |
|---|---:|---:|---:|---:|---:|---:|
| Faltan líneas, llegan después | reglas | 12.300 € | 34.701 € | 29.738 € | 25.923 € | 2,9 |
| Faltan líneas, llegan después | repetir | 29.058 € | 41.506 € | 43.663 € | 56.854 € | 3,3 |
| Faltan líneas, llegan después | encargado | 24.387 € | 39.320 € | 37.080 € | 36.008 € | 3,2 |
| Faltan líneas, llegan después | encargado cuidadoso | 10.435 € | 35.793 € | 32.117 € | 28.573 € | 2,8 |
| Faltan líneas, llegan después | encargado al día | 10.697 € | 42.580 € | 37.448 € | 32.638 € | 2,8 |
| Faltan líneas, nadie las repone | reglas | 12.300 € | 110.342 € | 65.804 € | 26.312 € | 3,1 |
| Faltan líneas, nadie las repone | repetir | 29.058 € | 71.291 € | 55.662 € | 40.160 € | 3,5 |
| Faltan líneas, nadie las repone | encargado | 24.387 € | 83.299 € | 58.436 € | 30.861 € | 3,4 |
| Faltan líneas, nadie las repone | encargado cuidadoso | 10.435 € | 80.504 € | 56.413 € | 29.156 € | 3,0 |
| Faltan líneas, nadie las repone | encargado al día | 10.697 € | 115.319 € | 76.777 € | 35.897 € | 3,0 |
| Todo a la vez | reglas | 12.300 € | 46.054 € | 41.950 € | 38.451 € | 2,6 |
| Todo a la vez | repetir | 29.058 € | 49.934 € | 51.555 € | 63.600 € | 3,0 |
| Todo a la vez | encargado | 24.387 € | 47.277 € | 45.563 € | 45.053 € | 2,9 |
| Todo a la vez | encargado cuidadoso | 10.435 € | 45.091 € | 42.626 € | 40.448 € | 2,5 |
| Todo a la vez | encargado al día | 10.697 € | 54.504 € | 50.797 € | 47.790 € | 2,5 |

## Panaderías, 9 años

Coste medio al año: lo que se tira más el margen que se pierde.

| Caso | Forma de pedir | Año normal | Sin urgentes | Lo trae la mitad de las veces | Lo trae siempre | Urgentes por semana |
|---|---:|---:|---:|---:|---:|---:|
| Faltan líneas, llegan después | reglas | 10.190 € | 31.209 € | 26.704 € | 23.720 € | 3,0 |
| Faltan líneas, llegan después | repetir | 22.210 € | 38.932 € | 49.626 € | 65.385 € | 3,3 |
| Faltan líneas, llegan después | encargado | 21.307 € | 35.305 € | 33.503 € | 32.485 € | 3,3 |
| Faltan líneas, llegan después | encargado cuidadoso | 8.151 € | 30.666 € | 27.206 € | 24.145 € | 2,8 |
| Faltan líneas, llegan después | encargado al día | 7.970 € | 35.742 € | 31.192 € | 27.342 € | 2,9 |
| Faltan líneas, nadie las repone | reglas | 10.190 € | 100.027 € | 57.316 € | 23.331 € | 3,2 |
| Faltan líneas, nadie las repone | repetir | 22.210 € | 72.733 € | 52.177 € | 33.396 € | 3,5 |
| Faltan líneas, nadie las repone | encargado | 21.307 € | 79.079 € | 51.417 € | 26.518 € | 3,5 |
| Faltan líneas, nadie las repone | encargado cuidadoso | 8.151 € | 73.775 € | 48.011 € | 23.940 € | 3,0 |
| Faltan líneas, nadie las repone | encargado al día | 7.970 € | 105.674 € | 64.391 € | 27.908 € | 3,1 |
| Todo a la vez | reglas | 10.190 € | 41.971 € | 37.327 € | 34.923 € | 2,7 |
| Todo a la vez | repetir | 22.210 € | 45.726 € | 56.867 € | 71.087 € | 3,0 |
| Todo a la vez | encargado | 21.307 € | 43.337 € | 42.215 € | 42.310 € | 3,0 |
| Todo a la vez | encargado cuidadoso | 8.151 € | 38.531 € | 36.779 € | 34.700 € | 2,4 |
| Todo a la vez | encargado al día | 7.970 € | 45.560 € | 42.446 € | 39.655 € | 2,6 |

## Límites

- Que falle una de cada diez líneas es un supuesto, no una medida. Con menos fallos, todo baja.
- Se da por hecho que alguien mira cada entrega y dice lo que falta. Sin eso no hay pedido urgente.
- Que un proveedor venga un día que no le toca depende de cada uno. Por eso está la columna de la mitad.
- No se cuenta lo que pueda cobrar por un viaje aparte ni que no llegue a su pedido mínimo.
- En el caso en que lo que falta llega dos días después, el urgente se suma a lo que llega y puede sobrar.
- Lo que se acaba el mismo día en que tenía que llegar se pierde igual: el urgente llega al día siguiente.
