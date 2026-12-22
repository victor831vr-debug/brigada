# Simulador de compras: referencias y techo

**Datos simulados.** La variación diaria de la demanda sale de ventas reales publicadas de un
restaurante de Stuttgart ([datos/publicos/yaz](../../datos/publicos/yaz/README.md)); el local, los platos,
los precios, las caducidades y el almacén son ficticios. Los euros sirven para comparar formas de pedir, no
para predecir los de un negocio. Todavía no hay agente: esto mide a qué tendrá que ganar.

Se miden 52 semanas, después de 8 de preparación. Coste = valor de lo tirado + mitad del margen de
los platos que faltan. Las compras van aparte: lo comprado se vende, se tira o queda en el almacén, y
sumarlas contaría dos veces lo tirado.

## Lo que cuesta pedir mal en un año

| Forma de pedir | Compras | Tirado | Margen perdido | Raciones no servidas | Coste |
|---|---:|---:|---:|---:|---:|
| repetir | 126.326 € | 13.769 € | 11.838 € | 3,4 % | **25.607 €** |
| encargado (margen 10 %) | 115.913 € | 6.980 € | 17.098 € | 5,3 % | **24.078 €** |
| encargado cuidadoso (margen 30 %) | 117.815 € | 3.253 € | 6.198 € | 1,8 % | **9.451 €** |
| demanda conocida | 115.700 € | 223 € | 3.484 € | 1,0 % | **3.707 €** |

Cada encargado usa el margen de seguridad que menos le cuesta ese mismo año, una ventaja que nadie
tendría de verdad.

## Cuánto se podría ahorrar como mucho

Diferencia, semana a semana, con quien ya supiera lo que se va a vender. Un agente real quedará por debajo.

| Contra | Ahorro máximo en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 21.900 € | 17.686 € a 27.433 € |
| encargado | 20.371 € | 15.446 € a 25.843 € |
| encargado cuidadoso | 5.744 € | 4.653 € a 7.141 € |

## Si cambia el margen que se pierde

| Coste si un plato que falta pierde… | un cuarto del margen | la mitad (elegido) | todo |
|---|---:|---:|---:|
| repetir | 19.688 € | 25.607 € | 37.444 € |
| encargado | 15.529 € | 24.078 € | 41.176 € |
| encargado cuidadoso | 6.352 € | 9.451 € | 15.649 € |
| demanda conocida | 1.965 € | 3.707 € | 7.191 € |

Los márgenes de seguridad no se vuelven a ajustar para cada columna.

## Cuánto se equivoca la existencia estimada

Medido mientras pide el encargado de nivel fijo, en días de consumo de un laborable. Un sesgo negativo
quiere decir que se cree que hay menos de lo que hay.

| Días sin confirmar | Casos | Error medio | Sesgo | Se equivoca más de un día |
|---|---:|---:|---:|---:|
| 1 a 3 | 3157 | 0,6 | -0,1 | 17 % |
| 4 a 7 | 4212 | 0,8 | -0,1 | 30 % |
| 8 a 10 | 2369 | 1,0 | -0,1 | 40 % |
| 11 o más | 454 | 1,1 | -0,4 | 44 % |

## Otro año, para contrastar

El mismo restaurante con otro tramo de las ventas públicas (desde el 11 de agosto de 2014). Los dos
tramos comparten ocho semanas medidas, así que no son dos pruebas del todo independientes.

| Forma de pedir | Compras | Tirado | Margen perdido | Raciones no servidas | Coste |
|---|---:|---:|---:|---:|---:|
| repetir | 117.907 € | 9.529 € | 24.606 € | 7,9 % | **34.135 €** |
| encargado (margen 40 %) | 120.204 € | 8.398 € | 14.635 € | 4,3 % | **23.033 €** |
| encargado cuidadoso (margen 60 %) | 120.920 € | 4.173 € | 5.127 € | 1,3 % | **9.300 €** |
| demanda conocida | 117.198 € | 244 € | 3.299 € | 0,9 % | **3.542 €** |

| Contra | Ahorro máximo en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 30.592 € | 22.911 € a 38.622 € |
| encargado | 19.491 € | 15.047 € a 24.599 € |
| encargado cuidadoso | 5.757 € | 4.688 € a 6.917 € |

## Límites

- Las ventas públicas son ventas, no demanda: si allí se agotó algo, aquí no se ve.
- Un festivo vende como un fin de semana por hipótesis, y las formas que miran el calendario lo saben.
- Los precios no cambian en todo el año y cada producto tiene un solo proveedor.
- No hay mermas de cocina, robos ni errores del proveedor. En un local real la existencia estimada se
  desviará más.
- El techo pide reparto a reparto: conoce la demanda, pero no está demostrado que sea el óptimo.
- El tiempo de gestión no se simula. Se medirá con pedidos cronometrados.
