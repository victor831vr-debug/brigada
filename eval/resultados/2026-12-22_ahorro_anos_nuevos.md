# El ahorro, con años que no se usaron para ajustar y casos difíciles

**Datos simulados.** El restaurante, los platos, los precios y el almacén son ficticios. Solo la variación de
las ventas de un día a otro es real. Los euros sirven para comparar formas de pedir, no para predecir los de
un negocio. «Reglas» es el cálculo del agente, sin modelo y sin ningún reajuste.

Tres grupos de años:

- **De ajuste:** los 2 de siempre. Con ellos se eligieron el colchón del cálculo y, aquí,
  el margen de cada encargado, que después no se toca.
- **Stuttgart recombinado:** 30 años con las mismas ventas en otro orden, en bloques de
  cuatro semanas. Secuencias nuevas, datos no.
- **Panaderías:** 9 años con [ventas de otro negocio](../../datos/publicos/panaderias/README.md),
  de 2016 a 2019. No se habían usado para nada. Solo hay tres periodos distintos, con tres grupos de tiendas
  cada uno.

«Encargado al día» es como el cuidadoso, pero rehace sus medias con las últimas ocho semanas.

## En resumen

- **Contra repetir el pedido,** el ahorro baja de 18.676 € en los años de ajuste a 16.758 € en los recombinados y 12.019 € en las panaderías.
- **Contra el encargado de nivel fijo,** de 13.838 € a 12.087 € y 11.117 €.
- **Contra el encargado cuidadoso el cálculo sigue perdiendo,** y algo más que antes: -1.077 € en ajuste, -1.864 € y -2.039 € en los años nuevos.
- **Lo que más pesa no es cómo se calcula, sino qué se hace cuando algo falla.** Si lo que no trae el proveedor no se repone, el coste del cálculo pasa de 12.300 € a 110.342 € al año.

## Cuánto ahorra el cálculo en un año normal

En negativo, la referencia gana. «Según el año» son los valores entre los que caen nueve de cada diez años
(del menor al mayor cuando hay menos de veinte). Es la variación entre años simulados, no la incertidumbre
sobre un local real, que será mayor.

| Contra | Años | Ahorro medio al año | Ahorro según el año | Años en que gana el cálculo |
|---|---:|---:|---:|---:|
| repetir | de ajuste | 18.676 € | 14.067 € a 23.285 € | 2 de 2 |
| repetir | Stuttgart recombinado | 16.758 € | 10.514 € a 24.749 € | 30 de 30 |
| repetir | panaderías | 12.019 € | 9.786 € a 14.644 € | 9 de 9 |
| encargado | de ajuste | 13.838 € | 13.003 € a 14.673 € | 2 de 2 |
| encargado | Stuttgart recombinado | 12.087 € | 8.749 € a 15.276 € | 30 de 30 |
| encargado | panaderías | 11.117 € | 7.917 € a 14.619 € | 9 de 9 |
| encargado cuidadoso | de ajuste | -1.077 € | -1.191 € a -963 € | 0 de 2 |
| encargado cuidadoso | Stuttgart recombinado | -1.864 € | -3.018 € a 22 € | 2 de 30 |
| encargado cuidadoso | panaderías | -2.039 € | -3.327 € a -448 € | 0 de 9 |
| encargado al día | de ajuste | -1.834 € | -2.020 € a -1.647 € | 0 de 2 |
| encargado al día | Stuttgart recombinado | -1.603 € | -2.490 € a -661 € | 0 de 30 |
| encargado al día | panaderías | -2.220 € | -3.349 € a -1.490 € | 0 de 9 |

### Coste de cada forma, Stuttgart recombinado

| Forma de pedir | Tirado | Margen perdido | Raciones no servidas | Coste medio | Coste según el año |
|---|---:|---:|---:|---:|---:|
| repetir | 11.178 € | 17.880 € | 5,4 % | **29.058 €** | 20.948 € a 36.886 € |
| encargado (margen 30 %) | 9.082 € | 15.305 € | 4,3 % | **24.387 €** | 21.534 € a 27.191 € |
| encargado cuidadoso (margen 50 %) | 4.079 € | 6.357 € | 1,7 % | **10.435 €** | 8.820 € a 12.107 € |
| encargado al día (margen 40 %) | 3.977 € | 6.720 € | 1,8 % | **10.697 €** | 9.006 € a 12.416 € |
| reglas | 6.640 € | 5.660 € | 1,5 % | **12.300 €** | 10.556 € a 14.191 € |
| demanda conocida | 193 € | 3.329 € | 0,9 % | **3.522 €** | 2.442 € a 4.405 € |

### Coste de cada forma, panaderías

| Forma de pedir | Tirado | Margen perdido | Raciones no servidas | Coste medio | Coste según el año |
|---|---:|---:|---:|---:|---:|
| repetir | 10.983 € | 11.227 € | 3,6 % | **22.210 €** | 19.753 € a 25.263 € |
| encargado (margen 30 %) | 9.647 € | 11.661 € | 3,5 % | **21.307 €** | 17.884 € a 25.238 € |
| encargado cuidadoso (margen 50 %) | 4.010 € | 4.141 € | 1,1 % | **8.151 €** | 6.641 € a 9.679 € |
| encargado al día (margen 40 %) | 3.399 € | 4.571 € | 1,2 % | **7.970 €** | 6.852 € a 8.767 € |
| reglas | 5.846 € | 4.345 € | 1,2 % | **10.190 €** | 9.019 € a 11.082 € |
| demanda conocida | 162 € | 3.196 € | 0,8 % | **3.358 €** | 2.300 € a 5.025 € |

## Casos difíciles (propuestos)

- **Normal.** Nada se tuerce.
- **Entregas con retraso.** Una de cada diez entregas llega un día tarde, sin aviso.
- **Faltan líneas, llegan después.** Una de cada diez líneas no viene y llega dos días más tarde.
- **Faltan líneas, nadie las repone.** Una de cada diez líneas no viene y nadie la reclama ni la compra fuera.
- **Más festivos.** Ocho festivos más en el año, apuntados: se vende más y no hay reparto.
- **Días fuertes sin apuntar.** Ocho días al año venden como un festivo y el calendario no lo dice.
- **Subida de precios.** Comprar cuesta un 30 % más y la carta no cambia.
- **Racha de ventas.** Seis semanas seguidas vendiendo un 30 % más, sin aviso.
- **Bajón de ventas.** Seis semanas seguidas vendiendo un 30 % menos, sin aviso.
- **Se cuenta peor.** Al contar se falla hasta un 25 % y se avisa la mitad de veces de «queda poco».
- **Sin conteo semanal.** Nadie cuenta el almacén; quedan las preguntas de cada noche y «queda poco».
- **Todo a la vez.** Retrasos, faltas que llegan después, subida de precios, días sin apuntar y conteo peor.

Entre paréntesis, en cuántos años gana el cálculo. Los encargados miran el almacén de verdad, así que los dos
casos sobre contar solo perjudican al cálculo.

### Stuttgart recombinado

| Caso | Coste del cálculo | Raciones no servidas | Ahorro contra repetir | Ahorro contra encargado | Ahorro contra encargado cuidadoso | Ahorro contra encargado al día |
|---|---:|---:|---:|---:|---:|---:|
| Normal | 12.300 € | 1,5 % | 16.758 € (30 de 30) | 12.087 € (30 de 30) | -1.864 € (2 de 30) | -1.603 € (0 de 30) |
| Entregas con retraso | 17.621 € | 2,7 % | 15.253 € (30 de 30) | 11.862 € (30 de 30) | 1.461 € (23 de 30) | 4.238 € (30 de 30) |
| Faltan líneas, llegan después | 34.701 € | 7,0 % | 6.804 € (24 de 30) | 4.619 € (24 de 30) | 1.092 € (21 de 30) | 7.879 € (30 de 30) |
| Faltan líneas, nadie las repone | 110.342 € | 28,7 % | -39.051 € (0 de 30) | -27.043 € (0 de 30) | -29.838 € (0 de 30) | 4.977 € (23 de 30) |
| Más festivos | 15.336 € | 2,2 % | 20.622 € (30 de 30) | 14.848 € (30 de 30) | -1.743 € (3 de 30) | -1.027 € (0 de 30) |
| Días fuertes sin apuntar | 12.748 € | 1,7 % | 16.861 € (30 de 30) | 11.539 € (30 de 30) | -1.442 € (4 de 30) | -1.098 € (0 de 30) |
| Subida de precios | 13.915 € | 1,6 % | 17.259 € (30 de 30) | 12.082 € (30 de 30) | -2.727 € (0 de 30) | -2.504 € (0 de 30) |
| Racha de ventas | 14.876 € | 2,3 % | 19.393 € (30 de 30) | 12.326 € (30 de 30) | -2.215 € (3 de 30) | -2.196 € (0 de 30) |
| Bajón de ventas | 14.518 € | 2,0 % | 14.594 € (30 de 30) | 10.161 € (30 de 30) | -3.574 € (0 de 30) | -2.512 € (0 de 30) |
| Se cuenta peor | 13.217 € | 1,8 % | 15.841 € (30 de 30) | 11.170 € (30 de 30) | -2.781 € (0 de 30) | -2.520 € (0 de 30) |
| Sin conteo semanal | 16.057 € | 2,3 % | 13.001 € (30 de 30) | 8.330 € (30 de 30) | -5.621 € (0 de 30) | -5.360 € (0 de 30) |
| Todo a la vez | 46.054 € | 9,9 % | 3.880 € (21 de 30) | 1.224 € (22 de 30) | -962 € (10 de 30) | 8.450 € (30 de 30) |

### Panaderías

| Caso | Coste del cálculo | Raciones no servidas | Ahorro contra repetir | Ahorro contra encargado | Ahorro contra encargado cuidadoso | Ahorro contra encargado al día |
|---|---:|---:|---:|---:|---:|---:|
| Normal | 10.190 € | 1,2 % | 12.019 € (9 de 9) | 11.117 € (9 de 9) | -2.039 € (0 de 9) | -2.220 € (0 de 9) |
| Entregas con retraso | 15.287 € | 2,3 % | 11.757 € (9 de 9) | 11.233 € (9 de 9) | 210 € (5 de 9) | 1.892 € (9 de 9) |
| Faltan líneas, llegan después | 31.209 € | 6,4 % | 7.723 € (8 de 9) | 4.096 € (8 de 9) | -543 € (2 de 9) | 4.533 € (9 de 9) |
| Faltan líneas, nadie las repone | 100.027 € | 26,2 % | -27.294 € (1 de 9) | -20.948 € (0 de 9) | -26.252 € (0 de 9) | 5.648 € (8 de 9) |
| Más festivos | 13.428 € | 2,0 % | 15.471 € (9 de 9) | 13.089 € (9 de 9) | -1.899 € (0 de 9) | -1.905 € (0 de 9) |
| Días fuertes sin apuntar | 10.531 € | 1,3 % | 12.015 € (9 de 9) | 10.170 € (9 de 9) | -1.829 € (0 de 9) | -1.791 € (0 de 9) |
| Subida de precios | 11.600 € | 1,2 % | 13.128 € (9 de 9) | 11.754 € (9 de 9) | -2.547 € (0 de 9) | -2.962 € (0 de 9) |
| Racha de ventas | 12.060 € | 1,8 % | 14.703 € (9 de 9) | 11.027 € (9 de 9) | -2.776 € (0 de 9) | -2.958 € (0 de 9) |
| Bajón de ventas | 12.152 € | 1,6 % | 11.040 € (9 de 9) | 10.188 € (9 de 9) | -3.099 € (0 de 9) | -3.308 € (0 de 9) |
| Se cuenta peor | 10.827 € | 1,4 % | 11.382 € (9 de 9) | 10.480 € (9 de 9) | -2.677 € (0 de 9) | -2.857 € (0 de 9) |
| Sin conteo semanal | 11.912 € | 1,4 % | 10.298 € (9 de 9) | 9.395 € (9 de 9) | -3.761 € (0 de 9) | -3.942 € (0 de 9) |
| Todo a la vez | 41.971 € | 9,0 % | 3.755 € (7 de 9) | 1.366 € (5 de 9) | -3.440 € (0 de 9) | 3.589 € (9 de 9) |

## Si cada encargado acertara su margen cada año

Referencias más fuertes de lo que nadie podría ser: su margen se elige sabiendo cómo fue el año.

| Contra | Ahorro medio, recombinados | Gana el cálculo | Ahorro medio, panaderías | Gana el cálculo  |
|---|---:|---:|---:|---:|
| encargado | 11.394 € | 30 de 30 | 9.942 € | 9 de 9 |
| encargado cuidadoso | -2.171 € | 1 de 30 | -2.726 € | 0 de 9 |
| encargado al día | -1.830 € | 0 de 30 | -2.434 € | 0 de 9 |

## Dónde pierde frente al encargado cuidadoso

Los productos en los que el cálculo tira más que él, en media de todos los años nuevos normales.

| Producto | Tirado, cálculo | Tirado, cuidadoso | Días agotado, cálculo | Días agotado, cuidadoso |
|---|---:|---:|---:|---:|
| croissant | 1.841 € | 532 € | 7,3 | 27,9 |
| fresa | 1.423 € | 569 € | 8,0 | 13,6 |
| pan de masa madre | 1.456 € | 1.081 € | 3,2 | 12,2 |
| espinaca | 550 € | 195 € | 0,0 | 0,3 |
| plátano | 357 € | 90 € | 0,2 | 7,4 |
| arándano | 168 € | 138 € | 2,9 | 11,2 |

## Límites

- Los años recombinados repiten las mismas semanas reales: miden la suerte del año, no otro tipo de demanda.
- Las panaderías no son un restaurante y sus ventas son ventas, no demanda.
- El restaurante simulado es el mismo en todas las pruebas: mismos platos, proveedores y caducidades.
  No se ha probado otra carta.
- La subida de precios vale para todo el año. El cálculo solo mira el precio de hoy, así que una subida a
  mitad de año sería lo mismo a partir de ese día.
- Lo retrasado o pendiente no se cuenta como «en camino» al pedir el siguiente, así que puede pedirse dos
  veces a los proveedores que vienen a menudo.
- Los tamaños de las dificultades (una de cada diez, un 30 %) son supuestos, no medidas.
- El tiempo de gestión sigue sin simularse.
