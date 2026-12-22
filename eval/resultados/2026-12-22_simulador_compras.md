# Simulador de compras: referencias, cálculo y techo

**Datos simulados.** La variación diaria de la demanda sale de ventas reales publicadas de un
restaurante de Stuttgart ([datos/publicos/yaz](../../datos/publicos/yaz/README.md)); el local, los platos,
los precios, las caducidades y el almacén son ficticios. Los euros sirven para comparar formas de pedir, no
para predecir los de un negocio. «Reglas» es el cálculo del agente, todavía sin modelo.

Se miden 52 semanas, después de 8 de preparación. Coste = valor de lo tirado + mitad del margen de
los platos que faltan. Las compras van aparte: lo comprado se vende, se tira o queda en el almacén, y
sumarlas contaría dos veces lo tirado.

## Lo que cuesta pedir mal en un año

| Forma de pedir | Compras | Tirado | Margen perdido | Raciones no servidas | Coste |
|---|---:|---:|---:|---:|---:|
| repetir | 126.326 € | 13.769 € | 11.838 € | 3,4 % | **25.607 €** |
| encargado (margen 10 %) | 115.913 € | 6.980 € | 17.098 € | 5,3 % | **24.078 €** |
| encargado cuidadoso (margen 30 %) | 117.815 € | 3.253 € | 6.198 € | 1,8 % | **9.451 €** |
| reglas | 122.363 € | 7.104 € | 4.599 € | 1,3 % | **11.702 €** |
| demanda conocida | 115.700 € | 223 € | 3.484 € | 1,0 % | **3.707 €** |

Cada encargado usa el margen de seguridad que menos le cuesta ese mismo año, una ventaja que nadie
tendría de verdad.

## Cuánto ahorra el cálculo

Coste de cada referencia menos el de «reglas», semana a semana. En negativo, la referencia gana.

| Contra | Ahorro en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 13.904 € | 9.450 € a 19.696 € |
| encargado | 12.375 € | 6.996 € a 18.158 € |
| encargado cuidadoso | -2.252 € | -3.526 € a -782 € |

«Reglas» no ve el almacén: trabaja con la existencia estimada, un conteo a la semana y los avisos de
«queda poco». El encargado cuidadoso lo cuenta todo cada noche.

## Cuánto vale confirmar lo que hay

El mismo cálculo, según lo que haga la persona para corregir la existencia estimada. Al contar se falla
hasta un 10 %.

| Qué confirma la persona | Coste, año principal | Coste, año de contraste |
|---|---:|---:|
| nunca | 36.242 € | 36.314 € |
| cinco preguntas por noche | 17.280 € | 16.943 € |
| conteo semanal | 11.983 € | 11.544 € |
| conteo semanal y «queda poco» | 11.702 € | 11.063 € |

Sin que nadie confirme nada, el cálculo sale peor que cualquier referencia.

De las líneas pedidas en el año principal, el 6,6 % pasa del tope
habitual y pediría una confirmación aparte.

## Cuánto se podría ahorrar como mucho

Diferencia, semana a semana, con quien ya supiera lo que se va a vender. Un agente real quedará por debajo.

| Contra | Ahorro en el año | Intervalo del 95 % |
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
| reglas | 9.403 € | 11.702 € | 16.301 € |
| demanda conocida | 1.965 € | 3.707 € | 7.191 € |

Los márgenes de seguridad no se vuelven a ajustar para cada columna.

## Cuánto se equivoca la existencia estimada

Medido con «reglas» y solo las cinco preguntas por noche, en días de consumo de un laborable. Un sesgo
negativo quiere decir que se cree que hay menos de lo que hay.

| Días sin confirmar | Casos | Error medio | Sesgo | Se equivoca más de un día |
|---|---:|---:|---:|---:|
| 1 a 3 | 3086 | 0,6 | -0,1 | 16 % |
| 4 a 7 | 4119 | 0,9 | -0,2 | 31 % |
| 8 a 10 | 2405 | 1,1 | -0,3 | 43 % |
| 11 o más | 582 | 1,2 | -0,6 | 49 % |

## Otro año, para contrastar

El mismo restaurante con otro tramo de las ventas públicas (desde el 11 de agosto de 2014). Los dos
tramos comparten ocho semanas medidas, así que no son dos pruebas del todo independientes.

| Forma de pedir | Compras | Tirado | Margen perdido | Raciones no servidas | Coste |
|---|---:|---:|---:|---:|---:|
| repetir | 117.907 € | 9.529 € | 24.606 € | 7,9 % | **34.135 €** |
| encargado (margen 40 %) | 120.204 € | 8.398 € | 14.635 € | 4,3 % | **23.033 €** |
| encargado cuidadoso (margen 60 %) | 120.920 € | 4.173 € | 5.127 € | 1,3 % | **9.300 €** |
| reglas | 123.279 € | 6.598 € | 4.465 € | 1,2 % | **11.063 €** |
| demanda conocida | 117.198 € | 244 € | 3.299 € | 0,9 % | **3.542 €** |

Ahorro del cálculo:

| Contra | Ahorro en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 23.071 € | 14.686 € a 31.569 € |
| encargado | 11.970 € | 7.085 € a 17.365 € |
| encargado cuidadoso | -1.763 € | -2.706 € a -693 € |

## Límites

- Las ventas públicas son ventas, no demanda: si allí se agotó algo, aquí no se ve.
- Un festivo vende como un fin de semana por hipótesis, y las formas que miran el calendario lo saben.
- Los precios no cambian en todo el año y cada producto tiene un solo proveedor.
- No hay mermas de cocina, robos ni errores del proveedor. En un local real la existencia estimada se
  desviará más.
- El techo pide reparto a reparto: conoce la demanda, pero no está demostrado que sea el óptimo.
- El tiempo de gestión no se simula. Se medirá con pedidos cronometrados.
