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
| reglas | 122.198 € | 6.939 € | 4.601 € | 1,3 % | **11.540 €** |
| demanda conocida | 115.700 € | 223 € | 3.484 € | 1,0 % | **3.707 €** |

Cada encargado usa el margen de seguridad que menos le cuesta ese mismo año, una ventaja que nadie
tendría de verdad.

## Cuánto ahorra el cálculo

Coste de cada referencia menos el de «reglas», semana a semana. En negativo, la referencia gana.

| Contra | Ahorro en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 14.067 € | 9.649 € a 19.811 € |
| encargado | 12.538 € | 7.175 € a 18.297 € |
| encargado cuidadoso | -2.089 € | -3.324 € a -673 € |

«Reglas» no ve el almacén: trabaja con la existencia estimada, un conteo a la semana y los avisos de
«queda poco». El encargado cuidadoso lo cuenta todo cada noche.

## Cuánto vale confirmar lo que hay

El mismo cálculo, según lo que haga la persona para corregir la existencia estimada. Al contar se falla
hasta un 10 %.

| Qué confirma la persona | Coste, año principal | Coste, año de contraste |
|---|---:|---:|
| nunca | 17.802 € | 28.626 € |
| cinco preguntas por noche | 14.573 € | 15.136 € |
| conteo semanal | 11.790 € | 11.363 € |
| conteo semanal y «queda poco» | 11.540 € | 10.849 € |

Sin que nadie confirme nada, el resultado depende del año: la estimación se separa de lo que hay y nadie
lo ve.

De las líneas pedidas en el año principal, el 7,4 % pasa del tope
habitual y pediría una confirmación aparte.

## ¿Conviene aprender de los cambios de la persona?

Una persona simulada cambia cantidades de «reglas». Tras tres cambios seguidos en el mismo sentido se puede
copiar su costumbre (hasta un 10 % más o menos cada vez) o preguntarle antes si el producto se acabó o se
tiró, y ajustar solo si encaja.

| Persona | Qué se hace con sus cambios | Coste, año principal | Coste, año de contraste | Líneas cambiadas, año principal | Líneas cambiadas, año de contraste |
|---|---:|---:|---:|---:|---:|
| Cuenta el almacén y corrige | No se aprende | 9.355 € | 13.992 € | 48 % | 51 % |
| Cuenta el almacén y corrige | Se copia la costumbre | 9.817 € | 15.853 € | 30 % | 27 % |
| Cuenta el almacén y corrige | Se pregunta qué pasó | 9.826 € | 12.999 € | 34 % | 42 % |
| Añade siempre un 20 % | No se aprende | 13.624 € | 12.989 € | 100 % | 100 % |
| Añade siempre un 20 % | Se copia la costumbre | 18.598 € | 17.561 € | 100 % | 100 % |
| Añade siempre un 20 % | Se pregunta qué pasó | 14.040 € | 13.517 € | 100 % | 100 % |

Aprender no abarata el pedido por sí solo. Copiar cualquier costumbre sale caro cuando la persona pide de
más por si acaso. Preguntar evita casi todo ese daño y, con quien mira el almacén, deja menos líneas que
cambiar.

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
| reglas | 9.239 € | 11.540 € | 16.141 € |
| demanda conocida | 1.965 € | 3.707 € | 7.191 € |

Los márgenes de seguridad no se vuelven a ajustar para cada columna.

## Cuánto se equivoca la existencia estimada

Medido con «reglas» y solo las cinco preguntas por noche, en días de consumo de un laborable. Un sesgo
negativo quiere decir que se cree que hay menos de lo que hay.

| Días sin confirmar | Casos | Error medio | Sesgo | Se equivoca más de un día |
|---|---:|---:|---:|---:|
| 1 a 3 | 3086 | 0,6 | -0,1 | 15 % |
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
| reglas | 123.121 € | 6.421 € | 4.428 € | 1,2 % | **10.849 €** |
| demanda conocida | 117.198 € | 244 € | 3.299 € | 0,9 % | **3.542 €** |

Ahorro del cálculo:

| Contra | Ahorro en el año | Intervalo del 95 % |
|---|---:|---:|
| repetir | 23.285 € | 14.945 € a 31.722 € |
| encargado | 12.184 € | 7.306 € a 17.559 € |
| encargado cuidadoso | -1.549 € | -2.454 € a -521 € |

## Límites

- Las ventas públicas son ventas, no demanda: si allí se agotó algo, aquí no se ve.
- Un festivo vende como un fin de semana por hipótesis, y las formas que miran el calendario lo saben.
- Los precios no cambian en todo el año y cada producto tiene un solo proveedor.
- No hay mermas de cocina, robos ni errores del proveedor. En un local real la existencia estimada se
  desviará más.
- El techo pide reparto a reparto: conoce la demanda, pero no está demostrado que sea el óptimo.
- La desviación diaria supuesta (30 %) y la forma del colchón se eligieron mirando estos dos mismos años.
  Con datos nuevos, «reglas» puede salir algo peor. Los márgenes de los encargados tienen esa misma ventaja.
- El tiempo de gestión no se simula. Se medirá con pedidos cronometrados.
