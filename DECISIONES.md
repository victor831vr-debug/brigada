# Decisiones

Registro de las decisiones de diseño: qué se eligió, qué se descartó y por qué.
Cada entrada se escribe cuando se toma la decisión y no se borra; si cambia, se añade otra.

> Las entradas «propuesta» esperan el visto bueno del responsable del proyecto; las «aceptada» ya
> lo tienen. Las decisiones de diseño y los casos de prueba son suyos: se anotan aquí.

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

Fecha: 2026-12-17 · Estado: aceptada

Contexto: algunos proveedores entregan un albarán con cada pedido y mandan una factura a mes vencido
que los agrupa. Hay que cruzar unos con otros.

Decisión: una tabla `documento_compra` con la columna `tipo` (`F` factura, `A` albarán) y una tabla
`linea` común. Cada albarán apunta a su factura con `factura_id`.

Alternativas: dos tablas separadas. Se descartó porque cabecera y líneas son iguales y el lector
devuelve la misma estructura para los dos.

Consecuencias: el cruce es una consulta sobre la misma tabla (vistas `cruce_factura_albaranes` y
`cruce_factura_albaranes_cantidades`). Para no contar dos veces un precio, la vista de precios usa los
albaranes y solo las facturas que no agrupan albaranes.

## 002 · Facturas ficticias generadas por script

Fecha: 2026-12-17 · Estado: aceptada

Contexto: el repositorio es público y no puede llevar facturas reales.

Decisión: un generador con semilla fija crea 20 documentos con tres plantillas y siete degradaciones
de foto, y escribe a la vez la verdad en JSON.

Alternativas: dibujarlas a mano o fotografiar facturas impresas. Es más realista, pero lento y difícil
de ampliar.

Consecuencias: la verdad es exacta y reproducible. No son fotos reales: luz, arrugas y letra a mano se
quedan cortas. La comprobación final se hace con facturas reales del local, fuera del repositorio.

## 003 · Una sola función para llamar al modelo, con salida estructurada

Fecha: 2026-12-17 · Estado: aceptada

Contexto: hay que comparar modelos y poder cambiarlos sin tocar el resto.

Decisión: `comanda/lector/extraer.py` es la única puerta a la API. Usa salida estructurada con el
modelo `DocumentoLeido`, que también es el formato de la verdad y de la comparación. Las sumas no las
hace el modelo: el código comprueba si cuadran.

Consecuencias: cambiar de modelo es un parámetro. Si el modelo rechaza o se corta, se registra como
fallo; la evaluación no usa un modelo de reserva, porque mezclaría resultados.

## 004 · Las fotos se guardan detrás de una interfaz

Fecha: 2026-12-17 · Estado: aceptada

Contexto: la app de captura debe guardar la foto en Google Drive y a la vez extraer las líneas.

Decisión: una interfaz `AlmacenFotos` con una versión local y otra para Google Drive. El documento
guarda `foto_drive_id` para abrir el original desde la bandeja.

Consecuencias: los tests no dependen de Google. La autenticación y las carpetas se decidieron en 007.

## 005 · Nada sin aprobación humana

Fecha: 2026-12-17 · Estado: aceptada (regla del proyecto)

Decisión: tabla `aprobacion` con lo que propuso la IA y lo que quedó tras la revisión. Los documentos
leídos entran como `pendiente` y solo los `validado` alimentan precios y costes. Ningún agente envía,
publica ni responde por sí solo.

Consecuencias: cada corrección queda guardada y sirve para medir el lector.

## 006 · App de captura: Streamlit, foto nativa y bandeja con avisos

Fecha: 2026-12-17 · Estado: aceptada

Contexto: hace falta una app usable desde el móvil que reciba la foto de una factura o albarán, la lea
y deje las líneas en la bandeja para revisarlas.

Decisión:
- Streamlit con pantallas Capturar y Bandeja y acceso con PIN.
- La foto se sube con el selector de archivos, que en el móvil abre la cámara nativa a resolución
  completa. Antes de leerla se corrige la rotación y se reduce a 2000 px.
- El documento se crea como `pendiente` en cuanto llega la foto. Si la lectura falla, entra igualmente
  en la bandeja para rellenarlo a mano.
- Las validaciones dan avisos y solo bloquea la aprobación lo que impide guardar: faltan proveedor,
  número o fecha (ver 011).
- Al aprobar se guarda la lectura original y la versión corregida, con los campos corregidos.
- En `documento_compra`, tipo, proveedor, número y fecha pueden faltar mientras está pendiente y son
  obligatorios al validar. El número es único solo entre documentos validados.
- Columna `origen` (foto, email, manual) y `correo_id`: preparan la entrada de facturas en PDF desde el
  correo. No está implementado.
- RLS activado en todas las tablas y vistas con `security_invoker`, para que Supabase no las exponga por
  su API REST. La app usa la conexión directa de Postgres.

Alternativas: la cámara incrustada de Streamlit (baja resolución en móvil); bloquear ante cualquier
aviso (un papel puede estar mal sumado); una tabla aparte de capturas.

## 007 · Google Drive: OAuth de la cuenta personal, flujo de dispositivo y token en la base

Fecha: 2026-12-17 · Estado: aceptada

Contexto: las fotos deben guardarse en Google Drive a la vez que se leen, y quien usa la app trabaja
desde el móvil y no ejecuta comandos.

Decisión:
- OAuth con la cuenta personal y el permiso mínimo `drive.file`: la app solo ve lo que crea.
- Autorización desde la pantalla Ajustes con el flujo de dispositivo de Google (enlace y código).
- El refresh token se guarda en la tabla `credencial_externa` (RLS, sin políticas). El ID y el secreto
  del cliente van como secretos de Codespaces.
- Subida y lectura en paralelo. Si Drive falla, la captura sigue con la copia local y se puede
  reintentar. Al aprobar, la foto se mueve a `Proveedor/AAAA-MM/` y se renombra.

Alternativas: cuenta de servicio (cuota y carpetas compartidas lo complican); redirección al Codespace
(URL cambiante); token en un secreto de Codespaces (obliga a editar secretos al reconectar).

Consecuencias: con la pantalla de consentimiento en modo prueba el permiso caduca a los 7 días y hay
que reconectar. El token en la base es sensible: la base debe seguir privada y con RLS.

## 008 · Métricas por intento, avisos de totales y presupuestos fuera de las compras

Fecha: 2026-12-17 · Estado: aceptada

Contexto: la primera prueba real mostró tiempos sin pantalla, un «Todo cuadra» sin totales que
comprobar y un presupuesto que entró como factura.

Decisión:
- Cada lectura o relectura es una fila de `lectura_intento` (modelo, segundos, tokens, coste,
  resultado, tipo detectado). Los intentos del modo demo no cuentan salvo que se pida.
- «Todo cuadra» solo aparece si se comprobó algo y salió bien.
- Tipos P (presupuesto) y O (otro): solo F y A pueden pasar a `validado`, y lo exige también la base de
  datos. P y O se archivan y se pueden devolver a la bandeja.

Alternativas: seguir con el JSON, calcular las métricas al vuelo, bloquear solo en la aplicación.

## 009 · Acierto por campo: la verdad es el documento aprobado

Fecha: 2026-12-19 · Estado: aceptada

Contexto: hay que medir cuánto acierta cada modelo con facturas reales, que no llevan etiqueta.

Decisión: cada intento guarda lo que leyó (`lectura_intento.lectura`). El acierto de cada campo se
mide contra el documento que la persona aprobó, corrigiendo en la misma celda. Los modelos se comparan
con los mismos documentos (solo cuentan los leídos por todos). Las líneas se emparejan por descripción.

Consecuencias: un error no corregido cuenta como acierto, por lo que la revisión debe hacerse con el
papel delante. Los resultados con facturas reales son privados.

## 010 · Las fotos de móvil se enderezan antes de guardar y enviar

Fecha: 2026-12-19 · Estado: aceptada

Decisión: se aplica la rotación EXIF de verdad antes de guardar la copia local, subir a Drive y mostrar;
si la foto ya está derecha se copia sin recomprimir. La huella para detectar duplicados se calcula sobre
la foto tal como llega.

## 011 · Validaciones de factura: avisan, no bloquean

Fecha: 2026-12-19 · Estado: aceptada

Contexto: un papel puede estar mal sumado de verdad, y bloquear obligaría a falsear los datos.

Decisión: todas las validaciones avisan (V1 línea, V2 suma de líneas, V3 IVA por tipo con tolerancia de
0,02 €, V4 base más IVA contra total, V5 número repetido, V6 misma fecha y total con otro número, V7
fecha futura o de más de 90 días). La única excepción es la que la base de datos no admite: el mismo
número exacto ya validado.
- El número se normaliza («F-0042», «42» y «2026/0042» son el mismo) y se comparan las líneas con las del
  documento existente: si coinciden, es el mismo documento.
- Cada aviso lleva su código para contarlos en la evaluación.

## 012 · Un documento de varias páginas es un solo registro

Fecha: 2026-12-20 · Estado: aceptada

Decisión: varias fotos (con un interruptor) o un PDF (máximo 8 páginas) son un único documento. El
modelo recibe todas las páginas en una petición. Todas se copian a Drive y se archivan juntas.

Consecuencias: el coste de lectura crece casi proporcional a las páginas.

## 013 · La entrada de documentos es la app, no un vigilante de Drive

Fecha: 2026-12-20 · Estado: aceptada

Decisión: se sube desde la app. Detectar archivos nuevos en Drive automáticamente exige un proceso
encendido siempre y alejaría la lectura de la aprobación humana. Si hace falta, un botón «Importar de
Drive» lee una carpeta con el mismo código. El detector automático se estudia tras la apertura.

## 014 · Cómo se comparan los precios

Fecha: 2026-12-19 · Estado: aceptada

Decisión:
- Siempre sin IVA y por unidad base del producto (kg, l o unidad): «a cuánto el bombón» o «a cuánto el kilo».
- Si hay transporte, se reparte entre el número de unidades.
- Cuenta el precio del albarán, que es el más reciente. Un paso posterior comprueba que la factura
  coincide con el albarán.
- Descuentos: se compara el precio ya descontado y el descuento se anota aparte.
- Productos que se compran por unidad pero se usan por peso (huevos): se calcula el precio por unidad y
  también por gramo, con un peso medio por calibre que fija el responsable del proyecto.

## 015 · Alertas de precio

Fecha: 2026-12-19 · Estado: aceptada

Decisión:
- Cualquier subida avisa, en todas las categorías (fruta y verdura incluidas), con el precio nuevo, el
  anterior y el porcentaje. Desde un 15 % de golpe el aviso es crítico. Los avisos son solo de lectura: no envían nada.
- Subida acumulada de 10 % o más en 90 días: aviso crítico (tres subidas del 4 % en tres meses).
- Un precio a más de 3 veces o menos de un tercio de la mediana se trata como posible error de unidad:
  se pide revisar el factor y se reajusta a la unidad base antes de aprobar.
- Si el precio anterior era una oferta o prueba, la subida se avisa igualmente y se indica. La persona
  puede marcar un precio como oferta o prueba.
- Una primera compra no genera nada.
- Las alertas se guardan al aprobar el documento (`alerta_precio`) y se pueden marcar como vistas o
  descartar con un motivo. Una alerta descartada no se vuelve a crear al regenerar el documento.

Consecuencias: con la serie ficticia de un año, «cualquier subida» da unas 220 alertas, la mayoría de
fruta y verdura. La evaluación medirá el ruido real con facturas.

## 016 · Emparejamiento de productos

Fecha: 2026-12-19 · Estado: aceptada

Decisión: el mismo producto en distinto formato (caja de 6, caja de 12) es un producto, comparado por
unidad o kilo. Variedades distintas («leche entera» y «leche semi») son productos distintos. El
emparejamiento propuesto pasa a automático tras dos confirmaciones de la persona; hasta entonces siempre
se confirma.

## 017 · Estudio de modelos de otros proveedores

Fecha: 2026-12-21 · Estado: propuesta (para cuando haya 15-20 facturas aprobadas)

Contexto: hoy solo se comparan dos modelos del mismo proveedor.

Decisión: no se hace un informe general de modelos, que queda anticuado en semanas. Cuando haya 15-20
facturas aprobadas, se mide el acierto, el coste y el tiempo de Haiku y Sonnet, más un modelo de OpenAI y
uno de Google, con la misma función de lectura y los mismos documentos. Se repite para el correo del
agente de compras cuando exista.

## 018 · Pantalla de precios y datos ficticios

Fecha: 2026-12-22 · Estado: aceptada

Decisión: la pantalla Precios (alertas, evolución por producto y comparativa de proveedores) funciona con
las compras aprobadas y, mientras no las haya, con una serie ficticia de 12 meses marcada con un aviso
visible y que nunca se guarda en la base de datos. Cada precio guardado lleva el enlace a la foto original
en Drive y todas las compras se pueden descargar en CSV para una hoja de cálculo.

Consecuencias: el ahorro estimado en euros queda para el agente de compras, que conoce las cantidades.

## 019 · Cómo se mide el ahorro del agente de compras

Fecha: 2026-12-22 · Estado: aceptada

Contexto: antes de construir el agente hace falta saber contra qué se compara y cuánto se podría ganar.
Sin local abierto no hay consumo real, así que se mide en un simulador.

Decisión:
- Se compara con dos referencias: un encargado que repone hasta un nivel fijo y repetir el pedido de la
  semana anterior. El tiempo de gestión se medirá aparte, con pedidos cronometrados.
- Un plato que falta pierde la mitad de su margen.
- El consumo distingue laborable, fin de semana y festivo. Un festivo cuenta como un fin de semana.
- El coste es lo tirado más el margen perdido. Las compras se enseñan aparte: sumarlas contaría dos veces lo
  tirado y premiaría a quien vende menos.
- Se añade una tercera referencia, un encargado cuidadoso que cuenta el almacén cada noche y calcula cada
  reparto. Con nivel fijo, el pan se repone un martes como si fuera sábado; ganar solo a esa forma de pedir
  exageraría el mérito del agente.
- «Repetir» suma un formato si el producto se acabó y no pide lo que no cabe. Copiar a ciegas, o bajar la
  cantidad cada vez que se tira algo, salía mucho peor y habría sido una referencia demasiado fácil.
- Los encargados usan el margen de seguridad que menos les cuesta en el propio año medido.
- La demanda conocida marca el techo: lo que se ahorraría sabiendo de antemano las ventas.
- La variación diaria sale de ventas públicas de un restaurante (`datos/publicos/yaz`); lo demás es ficticio.

Alternativas: inventar también la demanda (más simple, pero las rachas las elegiría quien programa el
agente); esperar a tener datos propios (retrasa la medición hasta después de abrir).

Consecuencias: contra el nivel fijo o la copia hay unos 20.000 € o más de ahorro posible en el año simulado;
contra el encargado cuidadoso, menos de 6.000 €. Frente a este, lo que más puede aportar el agente es acercarse a su
resultado sin contar el almacén cada noche.

## 020 · Cómo se calcula un pedido

Fecha: 2026-12-22 · Estado: propuesta

Contexto: sin conexión con el TPV no se sabe lo que se vende, y nadie cuenta el almacén cada noche.

Decisión:
- Lo que hay se estima: último dato confirmado, más lo recibido, menos el consumo previsto por tipo de día.
- Se pide lo que falta para llegar a la entrega siguiente más un colchón, sin pasar de lo que cabe ni de los
  días que aguanta el producto.
- El colchón compara el margen que se pierde si falta con lo que cuesta tirar. Crece con los días sin
  confirmar, porque la estimación se va separando de la realidad. La desviación diaria supuesta es del 30 %.
- El tope por producto es 1,5 veces la mediana por día cubierto de los ocho últimos pedidos. Pasarlo no
  bloquea: obliga a confirmar esa línea aparte.
- Cambiar a otro proveedor conocido se sugiere si ahorra un 5 % y 3 €, y llega antes de que se acabe el producto.
- Todo es código, sin modelo: mismas entradas, mismo pedido, y cada motivo sale de las cifras del cálculo.
- Un producto sin ficha completa no se calcula, y la pantalla dice cuáles faltan.

Consecuencias: en el simulador cuesta menos de la mitad que repetir el pedido y cerca de la mitad que el nivel
fijo. Queda por detrás del encargado cuidadoso, que cuenta todo cada noche. La desviación del 30 % y la forma del
colchón se eligieron mirando los mismos años simulados: hay que revisarlas con datos propios.

## 021 · Conteo semanal y aviso de «queda poco»

Fecha: 2026-12-22 · Estado: aceptada la idea; los detalles, propuesta

Decisión:
- Una vez por semana se cuenta el almacén y se compara con lo estimado. El conteo corrige la estimación y,
  entre dos conteos de domingo, enseña lo que de verdad se gastó.
- La pantalla no enseña la estimación hasta guardar el conteo, para que no influya en quien cuenta.
- En cualquier momento se puede decir «queda poco» de un producto: se corrige la estimación y se prepara el
  pedido, que espera la aprobación como cualquier otro.
- Sustituye a las preguntas de cada noche, que quedan solo para lo que más cambiaría el pedido.

Alternativas: descontar las ventas del TPV y registrar mermas (es el control de stock completo, aplazado).

Consecuencias: en el simulador, el conteo semanal baja el coste entre un 19 % y un 25 % frente a las preguntas
de cada noche. Sin ninguna corrección, el resultado depende del año: en uno de los dos medidos, el cálculo sale
peor que el encargado de nivel fijo. El aviso de «queda poco» añade entre un 2 % y un 5 %.

## 022 · El mensaje al proveedor y la segunda aprobación

Fecha: 2026-12-22 · Estado: propuesta

Contexto: aprobar cantidades y escribir a un proveedor son dos decisiones distintas. Un error en la segunda
llega a otra empresa y no se puede deshacer.

Decisión:
- El mensaje es una plantilla. Las líneas salen del pedido aprobado y la dirección, de la ficha del proveedor. La
  persona solo puede añadir una nota (ampliado en la 025).
- La segunda aprobación vale para el texto exacto que se vio. Si cambia una línea, la dirección o el texto, hay
  que aprobar otra vez. Pulsar «Cambiar» anula las dos.
- La base de datos vuelve a comprobar las dos aprobaciones antes de marcar algo como enviado, y no deja cambiar
  lo enviado. Un fallo de la pantalla no basta para saltárselas.
- No hay código que envíe correos. En la demo el mensaje va a un buzón ficticio. Con datos propios lo envía la
  persona y después lo anota.

Alternativas: un cuadro de texto libre (el mensaje podría decir otra cosa que lo aprobado); conectar el correo ya
(pide otro permiso de Google y no hace falta para la demo).

Consecuencias: con datos propios, la aplicación no puede saber si el mensaje salió de verdad.

## 023 · Qué se aprende cuando la persona cambia una cantidad

Fecha: 2026-12-22 · Estado: aceptada la idea; los detalles, propuesta

Contexto: quien corrige una propuesta sabe algo que el cálculo no sabe, o tiene una costumbre. Hay que
distinguir las dos cosas.

Decisión:
- Cada línea aprobada guarda lo propuesto, lo decidido y un motivo opcional.
- Tras tres pedidos seguidos cambiados en el mismo sentido, y al menos un 5 %, se pregunta qué pasó: si se acabó,
  si se tiró, o ninguna o las dos.
- Solo hay ajuste si encaja: pedir más porque se acabó, o pedir menos porque se tiró. Mueve un 10 % como mucho cada
  vez y nunca pasa de un 30 % en total. Se puede quitar en Fichas.
- «Solo esta vez» y «No hay lo que pone aquí» no enseñan nada.
- No se entrena ningún modelo.

Alternativas: copiar la costumbre sin preguntar. En el simulador, con una persona que añade siempre un 20 %, el
coste sube un 37 % en un año y un 35 % en el otro. Preguntando sube un 3 % y un 4 %.

Consecuencias: aprender no abarata el pedido por sí solo. Con una persona que mira el almacén, el coste sube un 5 %
un año y baja un 7 % el otro, y las líneas que cambia bajan del 48 % al 34 % y del 51 % al 42 %.

## 024 · Las migraciones se aplican con un comando que pide confirmación

Fecha: 2026-12-22 · Estado: aceptada la idea; los detalles, propuesta

Contexto: cada cambio de la base exigía copiar SQL y pegarlo en Supabase. Se quiere evitar sin perder el control
sobre lo que se ejecuta.

Decisión:
- `python -m comanda.migrar` lo ejecuta una persona. Enseña el SQL, pide escribir «si» y aplica cada archivo en
  una transacción: entero o nada. Si uno falla, no se intentan los siguientes.
- La tabla `migracion_aplicada` guarda nombre y fecha.
- Las migraciones 002 a 009, pegadas a mano, se reconocen por lo que crean y se anotan sin ejecutarlas. Desde la
  010 solo cuenta lo anotado, así que cada una debe poder ejecutarse más de una vez.

Alternativas: aplicarlas solas al arrancar la app (nadie ve el SQL antes); dar la conexión a un asistente
(acceso directo a datos reales); Alembic o la herramienta de Supabase (más piezas para pocos archivos).

Consecuencias: no hay marcha atrás automática. Deshacer un cambio pide otra migración.

## 025 · Qué puede escribir la persona en el correo

Fecha: 2026-12-22 · Estado: aceptada la idea; los detalles, propuesta

Contexto: cada proveedor tiene una persona al otro lado y una forma de escribirle. La plantilla era igual para todos.

Decisión:
- Se pueden cambiar el saludo y la despedida, y añadir un texto. La fecha, los productos y las cantidades salen siempre
  del pedido aprobado y no se pueden tocar ahí.
- La ficha del proveedor guarda el contacto, el saludo y la despedida. Si están vacíos se usa un texto general.
- Un cambio vale para ese correo. Solo se recuerda si la persona marca que quiere usarlo siempre.
- Si en el texto parece haber una cantidad, se avisa de que no cuenta como pedido. No se bloquea.
- La segunda aprobación sigue valiendo solo para el texto exacto que se vio.

Alternativas: dejar editar el correo entero (podría pedir algo distinto de lo aprobado); recordar cada cambio sin
preguntar (un «gracias por lo de ayer» saldría en todos los correos).

Consecuencias: el aviso no lo ve todo («otra caja más» se le escapa). Sacar el contacto de las respuestas del
proveedor exige leer el buzón y queda para cuando se conecte el correo.

## 026 · Un segundo conjunto de documentos ficticios, más difícil

Fecha: 2026-12-22 · Estado: propuesta (la lista de dificultades está por confirmar)

Contexto: con los 20 documentos de 002 los dos modelos aciertan más del 99 % de los campos, así que la medición ya
no los distingue.

Decisión propuesta:
- 40 documentos nuevos, 5 por dificultad: foto girada y en ángulo, papel arrugado, varias páginas (hasta 74
  líneas), poca luz, foto movida, anotaciones a bolígrafo y sello, tique descolorido y diseño engañoso (lote, bultos,
  saldo anterior, envases devueltos en negativo).
- Los 20 anteriores no cambian, para poder comparar. Cada conjunto se mide por separado.
- Todo dato de la verdad tiene que poder leerlo una persona en la foto.
- Las anotaciones no cambian ningún dato: la verdad es lo impreso.

Alternativas: empeorar los 20 actuales (se pierde la referencia); escribir cantidades corregidas a mano (hay que
decidir antes qué cifra es la correcta).

Consecuencias: siguen siendo fotos simuladas. La comprobación final es con facturas reales, fuera del repositorio.

Resultado (2026-12-22, `eval/resultados/2026-12-22_dificil.md`): Haiku 5.5 acierta el 84,1 % de los campos y Sonnet 5.5
el 100,0 % (4134 de 4136). Sin los 5 documentos de varias páginas quedan empatados (99,8 % y 99,9 %). Sonnet cuesta unas
17 veces más por documento. Por decidir: leer con Sonnet los documentos de varias páginas.

## 027 · El modelo entiende la nota; el código comprueba, calcula y espera el sí

Fecha: 2026-12-22 · Estado: propuesta

Contexto: lo que cambia un pedido suele llegar en una frase («mañana no viene el de los lácteos y quedan 10 litros de
leche»). Entenderla pide un modelo de lenguaje, pero un modelo puede inventar o dejarse engañar.

Decisión:
- El modelo solo elige herramientas: corregir una existencia, quitar un reparto, más o menos gente, día cerrado, no pedir
  un producto, una frase para el proveedor, calcular y preguntar. No existe ninguna para aprobar, enviar, cambiar una
  línea del pedido, un destinatario o un máximo.
- Cada cambio señala la frase de la nota de la que sale. Si esa frase no está, o la nota no nombra el producto, se
  rechaza. Las unidades las convierte el código: si un producto no se compra por cajas, hay que preguntar.
- La persona ve lo entendido junto a su frase y lo confirma. Hasta entonces no cambia nada. Las dos aprobaciones del
  pedido y del correo siguen igual, y lo apuntado se puede quitar.
- Todo o nada: si el modelo falla, se corta o pasa de ocho llamadas, se descarta entero y el pedido sigue calculado con
  reglas. Hay un tope de 0,50 $ al día.
- Una respuesta con una cifra que no aparece en los datos no se enseña.
- Se usa Haiku 5.5. Pasar a otro modelo se decide con la medición.

Alternativas: que el modelo proponga las cantidades (no se pueden comprobar ni repetir); aplicar lo entendido sin
preguntar (más rápido, pero un error de lectura llega al pedido).

Consecuencias: el control de cifras evita números sin origen, no uno verdadero mal explicado. Con datos propios no se
sabe cuánta gente viene un día normal, así que «un grupo de 20» obliga a preguntar qué tanto por ciento supone. Cada
nota se guarda con sus pasos y su coste.

## 028 · Se aprende del correo cuando se repite, y se cuenta cuántos salen sin tocar

Fecha: 2026-12-22 · Estado: aceptada la idea; los detalles, propuesta

Contexto: lo que se busca es dedicar el menor tiempo posible a corregir correos.

Decisión:
- Si en dos correos seguidos a un proveedor se escribe el mismo saludo, texto o despedida, se pregunta si se deja puesto
  siempre. Si se borra dos veces un texto fijo, se propone quitarlo.
- Contestar que no evita que se repita la pregunta por esos correos.
- Cada aprobación guarda el correo propuesto y el aprobado. La pantalla cuenta cuántos se aprobaron sin tocar nada.

Alternativas: que un modelo reescriba el correo a partir de los anteriores (podría cambiar el tono o el contenido sin
que se note).

Consecuencias: solo aprende textos repetidos letra a letra. Si las correcciones se parecen pero no son iguales, no
propone nada.

## 029 · Cómo se pone a prueba el ahorro

Fecha: 2026-12-22 · Estado: propuesta

Contexto: el colchón del cálculo se eligió mirando los mismos años simulados con los que se midió el ahorro.

Decisión:
- El cálculo no se toca. El margen de cada encargado se elige en los dos años de ajuste y se deja fijo.
- Se prueba con 30 años hechos con las ventas de Stuttgart en otro orden y con 9 años de ventas de una cadena de
  panaderías, que no se habían usado. Se da el ahorro medio, entre qué valores cae y en cuántos años gana.
- Casos difíciles: retrasos (1 de cada 10 entregas), líneas que no vienen (1 de cada 10, que llegan dos días
  después o nunca), ocho festivos más, ocho días fuertes sin apuntar, compra un 30 % más cara, seis semanas
  vendiendo un 30 % más o menos, contar peor, no contar, y varias cosas a la vez.
- Se añade una referencia, un encargado cuidadoso que rehace sus medias cada noche.

Alternativas: apartar semanas de la misma serie (no quedaban sin usar); inventar la demanda de prueba (las
dificultades las elegiría quien programa el cálculo).

Consecuencias: el ahorro frente a repetir el pedido o al nivel fijo se mantiene, pero es menor que en los años de
ajuste. El cálculo sigue por detrás del encargado cuidadoso en un año normal. Las entregas incompletas que nadie
repone son, con mucha diferencia, lo que más cuesta.

## 030 · Una aprobación vale para lo que se veía, y lo que escribe otro se trata como texto

Fecha: 2026-12-22 · Estado: propuesta

Contexto: la persona aprueba sobre una pantalla que se vuelve a calcular a cada paso, y lo que aprueba viene en parte de
documentos que escribe otra empresa.

Decisión:
- Cada pulsación guarda qué documento, pedido o mensaje había delante y qué había escrito la persona. Antes de hacer el
  trabajo se compara. Si algo ha cambiado no se hace nada, se dice y se enseña lo nuevo para volver a pulsar.
- También cuenta como cambio un aviso que aparece justo al pulsar: primero se ve y después se decide.
- La pulsación sirve una sola vez y solo en el paso siguiente. Si se corta la conexión, hay que pulsar de nuevo.
- Si ya hay un pedido o un mensaje aprobado y es distinto, se dice. No se da por aprobado el nuevo ni se cambia el otro.
- Los textos leídos se guardan en una línea, sin caracteres invisibles y con un largo máximo, y en pantalla salen siempre
  como texto. En la hoja de cálculo, uno que empieza como una fórmula lleva un apóstrofo delante.
- Una cifra imposible (un descuento de más del 100 %, por ejemplo) no se guarda: queda vacía al leer y bloquea la
  aprobación si la escribe la persona.
- Una lectura que no sirve también anota lo que costó.

Alternativas: aprobar siempre lo último calculado (más cómodo, pero la persona firma algo que no ha visto); bloquear el
documento mientras alguien lo mira (obliga a gestionar bloqueos olvidados).

Consecuencias: de vez en cuando hay que pulsar dos veces, sobre todo al corregir un número y pulsar sin salir del campo
si aparece un aviso nuevo. La comparación protege de cambios y cortes, no de aprobar sin leer.

## 031 · Una compra cuenta una sola vez y no cambia después

Fecha: 2026-12-22 · Estado: propuesta

Contexto: de una misma mercancía suelen llegar dos papeles, el albarán y la factura. Además, los formatos y los precios
cambian con el tiempo, y de lo comprado salen las alertas, el consumo y los pedidos.

Decisión:
- Al aprobar una factura se ofrecen los albaranes sueltos del proveedor, con los que parecen suyos ya marcados: los que
  cita o, si no cita ninguno, los que tienen todas sus líneas en ella. Al revés funciona igual. Enlaza la persona.
- Con el enlace, lo que ya trae un albarán no vuelve a contar en la factura. Se mira producto a producto: si el albarán
  no lleva precio, lo pone la factura. Esto afina la decisión 001, que descartaba la factura entera.
- Cada línea guarda cuántos kg, litros o unidades traía su formato ese día. Cambiarlo hoy no toca las compras antiguas.
- Un precio sospechoso (regla R4) no se usa para comparar los siguientes. Si se repite tres compras seguidas, pasa a ser
  el precio normal.
- Una devolución resta de lo recibido y no cuenta como precio. Un regalo a cero euros tampoco.

Alternativas: enlazar sin preguntar (dos entregas iguales en la misma semana se confundirían); contar solo facturas (el
almacén se enteraría a fin de mes).

Consecuencias: si nadie marca el albarán, sigue contando dos veces. Una factura que cobra un precio distinto del albarán
enseña la alerta al revisarla, pero en el historial queda el del albarán. La migración 012 rellena las líneas antiguas
con el formato guardado hoy, porque el de entonces no se anotaba.

## 032 · Límites de acceso, de gasto y de versiones

Fecha: 2026-12-22 · Estado: propuesta

Contexto: la aplicación maneja compras de un negocio y una clave que cuesta dinero, y su código es público.

Decisión:
- Cinco fallos de PIN cierran la entrada un minuto para todos. Cada fallo más dobla la espera, hasta una hora. Quien ya
  ha entrado no nota nada.
- Hay un tope de 1 $ al día en lecturas, que se puede cambiar. Al llegar, la foto se guarda y se puede rellenar a mano.
  Las notas del agente tienen su propio tope (decisión 027).
- Fuera del propio equipo, la conexión con la base va cifrada o no se abre.
- `requirements.txt` fija la versión y la huella de cada dependencia. `pyproject.toml` solo dice los mínimos.
- En cada cambio, GitHub pasa las pruebas con una base vacía y busca fallos conocidos en las dependencias. Lo repite cada
  lunes. Dependabot propone las versiones nuevas y las fusiona una persona.
- El informe de configuración se queda en el equipo. Antes se subía a una rama del repositorio.
- La política de privacidad dice qué recibe cada servicio, también el que lee las fotos.

Alternativas: usuarios con contraseña (hará falta si entra más gente; con una sola persona basta el PIN detrás del puerto
privado); no fijar versiones (una publicación maliciosa entraría sola).

Consecuencias: alguien que falle a propósito puede dejar fuera al dueño hasta una hora; reiniciar la aplicación lo
arregla. El tope no cuenta una lectura cortada por la red, porque no se sabe lo que costó, así que conviene poner además
un límite en la cuenta de la API. Para cambiar una dependencia hay que rehacer `requirements.txt` con el comando que
lleva escrito en su cabecera.

## 033 · Las correcciones se revisan juntas, cada semana al principio

Fecha: 2026-12-22 · Estado: aceptada la revisión semanal y que se espacie después; los detalles, propuesta

Contexto: las preguntas para aprender salían en mitad del pedido, justo cuando hay prisa por cerrarlo.

Decisión:
- Las preguntas sobre cantidades y correos esperan en una pestaña, junto a tres datos del periodo: líneas aprobadas sin
  cambiar, correos enviados sin tocar y productos que no cuadran con el conteo. Los dos primeros se comparan con el
  periodo anterior.
- Al terminar se elige cuándo toca la siguiente: una semana, un mes o dos. En Pedidos solo se avisa si toca y hay algo
  que mirar.
- Un producto no cuadra si sus tres últimos conteos se desvían al menos un 15 % hacia el mismo lado. Se enseña, pero no
  se propone ningún ajuste: cada conteo ya corrige la existencia, y ajustar otra vez contaría lo mismo dos veces.
- Dar la revisión por hecha no contesta por nadie. Lo que quede sin responder sigue ahí.

Alternativas: preguntar en cada pedido (se aprende unos días antes, pero interrumpe); ajustar solo cada semana (nadie
vería por qué cambia una cantidad).

Consecuencias: entre la tercera corrección y el ajuste puede pasar el tiempo que se haya elegido. Cuanto más se espacie
la revisión, más se tarda en aprender.

## 034 · Con qué situaciones se mide el agente, y contar por piezas

Fecha: 2026-12-22 · Estado: aceptadas las situaciones; cómo se cuentan las piezas, propuesta

Contexto: había 60 situaciones propuestas y hacía falta decidir cuáles valen y qué se espera de cada una.

Decisión:
- Se mide con 51. Las otras 9 se quedan como pruebas del circuito y no cuentan en el resultado.
- Ante «quedan unos cuantos plátanos» se pregunta cuántos kilos o cuántas unidades, no solo cuántos kilos: en la
  cocina la fruta se cuenta por piezas.
- Para que esa respuesta sirva, la ficha de un producto por kg puede decir lo que pesa una pieza. La cuenta la hace el
  código. Si la ficha no lo dice, se piden kilos.

Alternativas: que el modelo suponga lo que pesa un plátano (no se podría comprobar ni repetir).

Consecuencias: el peso es aproximado. En productos que se gastan poco no importa; en los demás lo corrige el conteo.

## 035 · El mensaje se ve al aprobar, y lo de cada noche pide los menos toques posibles

Fecha: 2026-12-22 · Estado: aceptada; cómo se ha resuelto, propuesta

Contexto: al probar la pantalla, el mensaje de un pedido recién aprobado quedaba fuera de la vista y se acumulaban
varios sin enviar. El desplegable de existencias se cerraba con cada respuesta y la nota obligaba a ir al botón.

Decisión:
- Al decidir algo en una tarjeta, la pantalla se queda en ella, con el mensaje a la vista. Quien no quiera enviarlo en
  ese momento sigue bajando.
- Un aviso, arriba y al final, dice cuántos mensajes quedan por enviar y lleva a cada uno.
- La nota y la respuesta al agente se mandan con Enter. Mientras contesta no se puede mandar otra, y si falla se repite
  sin volver a escribirla.
- El desplegable de existencias sigue abierto mientras queden productos por mirar, y dice que es opcional.

Alternativas: abrir el mensaje en una ventana encima (tapa el resto y hay que cerrarla cada vez); aprobar pedido y
mensaje de una sola vez (se perdería la segunda aprobación).

Consecuencias: las dos aprobaciones siguen igual. La pantalla solo se mueve justo después de decidir algo.

## 036 · Dictar con el navegador, no con un servicio aparte

Fecha: 2026-12-22 · Estado: aceptado que haya un botón de dictar; hacerlo con el navegador, propuesta

Contexto: al cerrar es más cómodo hablar que escribir, y la API de Claude no acepta audio.

Decisión: el botón usa el reconocimiento de voz que ya trae el navegador, en español. Lo dictado queda en el cuadro y no
se envía: la persona lo lee, lo corrige y pulsa Enter. Después sigue igual, y nada cuenta hasta que se confirma lo
entendido.

Alternativas: un servicio de transcripción (otra clave, un gasto por minuto y la voz en otra empresa). Queda para el
caso de que el ruido de la cocina o los nombres de los productos den demasiados fallos.

Consecuencias: no cuesta nada, pero depende del navegador. Firefox no lo trae y en Edge ha fallado a temporadas: ahí el
botón lo dice y propone el dictado del teléfono o de Windows. La voz pasa por el servicio del navegador. Los números
se confunden con facilidad («tres» y «trece»), así que hay que leer la nota antes de mandarla.

## 037 · La marca de cada negocio va fuera del repositorio

Fecha: 2026-12-22 · Estado: aceptada

Contexto: la aplicación la usa un negocio con su propio nombre y estilo, y el repositorio y la demo son públicos con una
marca ficticia.

Decisión:
- Nombre, logos, icono y tema se cargan de una carpeta. El repositorio trae la de Comanda (`app/marca`).
- La marca propia va en `privado/marca`, ignorada por git. `python -m comanda.web` la usa si existe y pone a la vez los
  logos y el tema, para que no se mezclen.
- El estilo usa el tema de Streamlit y muy poco CSS. Ninguna pantalla cambia de funcionamiento.

Alternativas: una rama privada con los colores (habría que rehacerla con cada cambio); variables de entorno con cada
color (muchas y fáciles de dejar a medias).

Consecuencias: la carpeta privada hay que copiarla a mano en cada Codespace nuevo. Los retoques de CSS dependen de
nombres internos de Streamlit y se pueden perder al actualizarlo.

## 038 · Si un pedido no llega entero, se pregunta y se propone uno urgente

Fecha: 2026-12-22 · Estado: aceptada

Contexto: la existencia estimada daba por bueno lo pedido. Si un proveedor dejaba algo sin traer, no se notaba hasta que
faltaba en la cocina.

Decisión:
- El día en que toca un pedido, y los dos siguientes, Pedidos pregunta si llegó todo. Mientras nadie conteste, cuenta
  como recibido entero. Si el albarán aprobado lo trae todo, no se pregunta; si trae menos, la pantalla dice qué falta.
- Manda el albarán, salvo que la persona haya dicho que llegó menos: un albarán también puede traer lo que nunca se
  descargó. Un pedido, su albarán y la factura del mes no se suman.
- Lo que falta se propone al mismo proveedor para el primer día laborable, y solo si con lo que hay no se llega a su
  próximo reparto. La cantidad es la del cálculo de siempre, contando hasta ese reparto. Si otro proveedor conocido
  viene antes, se ofrece también.
- El pedido urgente lleva las dos aprobaciones, como cualquiera. El mensaje dice de qué pedido falta y pide que avisen
  si no pueden. La tarjeta advierte de que un viaje aparte puede tener coste.
- No se aprende de los cambios en un pedido urgente: no dicen cuánto se necesita un día normal.

Alternativas: esperar al siguiente reparto (en el simulador, con una de cada diez líneas sin llegar, el coste pasa de
12.300 € a 110.342 € al año, y con urgentes se queda en 26.312 €); enviar el pedido urgente sin preguntar (rompería la
regla de las dos aprobaciones); subir el colchón de todo por si falla (se tira más, también las semanas en que llega
bien).

Consecuencias: salen unos tres pedidos urgentes por semana en ese caso, que es duro a propósito. Son datos simulados:
cuántas veces falla cada proveedor y cuánto cobra por el viaje se sabrá con pedidos de verdad. Si solo puede venir la
mitad de las veces, el coste se queda en 65.804 €.

## 039 · Se corrigen los fallos de la primera medición, y se vuelve a medir también con notas nuevas

Fecha: 2026-12-22 · Estado: propuesta

Contexto: la primera medición con el modelo acertó 31 de 36 situaciones. Falló al preguntar de más (la unidad de «cebolla
2», un grupo de 20, la mantequilla que no traen) y al no preguntar por «de huevos quedan 5». Las respuestas repetían lo
que ya se ve en pantalla.

Decisión:
- Las instrucciones dicen en general qué hacer en esos casos. No copian las frases de la prueba.
- Que sean unidades sueltas lo comprueba el código: si la nota no lo dice, hay que preguntar.
- La respuesta final solo cuenta lo que no se ve en pantalla.
- Volver a medir las mismas 36 dice si los fallos se han corregido, no cuánto acierta el agente con notas que no conoce.
  Para eso se miden aparte las seis que quedaron fuera y nunca han pasado por el modelo: 2, 16, 20, 25, 28 y 36.

Alternativas: pasar a un modelo mayor (cuesta más y los fallos eran de instrucciones); ajustar hasta acertarlas todas
(el resultado dejaría de significar nada).

Resultado, el mismo día: 34 de 36, y 6 de 6 en las nuevas. Los cinco fallos bajan a uno, la «cebolla 2», que sigue
preguntando si son kilos o unidades. Aparece otro: una de tres veces pregunta lo mismo en «Quedan 3 kg de aguacate.
Perdón, son 5», que antes acertaba. Los dos fallan hacia el lado seguro, preguntando, así que no se tocan más las
instrucciones ni lo que se espera de esas notas.

Al leer las respuestas salió un error que la corrección automática no ve: en dos de tres, el agente situó el
siguiente reparto de los lácteos en el viernes 13, cuando era el martes 10. El texto que le daba el código era ambiguo y
ahora lleva la fecha. Ese cambio es posterior a la medición.

Consecuencias: seis situaciones son pocas para dar un porcentaje. Las notas de verdad, cuando las haya, serán la prueba
buena.

## 040 · Los documentos de varias páginas se leen con Sonnet

Fecha: 2026-12-22 · Estado: aceptada

Contexto: en el conjunto difícil (026), en los 5 documentos de varias páginas Haiku 5.5 acierta el 69,4 % de los campos
y Sonnet 5.5 el 100 %. En el resto van empatados (99,8 % y 99,9 %).

Decisión: si un documento tiene más de una página, se lee con Sonnet. Los demás siguen con Haiku y se pueden releer con
Sonnet desde la bandeja.

Alternativas: Sonnet para todo (unas 17 veces más caro por documento); dejarlo a mano (hay que acordarse).

Consecuencias: un documento largo cuesta unos 0,09 $ y cuenta para el tope diario. La medida son 5 documentos
simulados: se revisa con facturas reales.

## 041 · Cada apartado del menú tiene su símbolo, y «Capturar» pasa a llamarse «Subir»

Fecha: 2026-12-22 · Estado: borrador

Contexto: en el móvil, un menú solo de palabras se lee más despacio, y «Capturar» no decía que la pantalla sirve para
subir la foto o el PDF.

Decisión:
- La primera pantalla se llama «Subir».
- Cada apartado lleva un símbolo (Material Symbols, incluidos en Streamlit), en el menú y en su título.
- El menú se define en el código (`st.navigation`, con la lista en `app/comun.py`) y no a partir de los nombres de los
  archivos.
- Los logos pueden ser vectoriales (SVG), para que no se vean borrosos.

Las pantallas pasan de `app/pages` a `app/pantallas`: con el nombre antiguo, Streamlit enseñaba su propio menú, sin
símbolos, al entrar directamente en un apartado con el servidor recién arrancado.

Alternativas: emojis en los nombres de archivo (cada móvil los dibuja distinto); iconos con CSS (se rompe al actualizar
Streamlit).

Consecuencias: una pantalla nueva se añade a la lista de `app/comun.py`.

## 042 · El aviso de tipo de impuesto reconoce el IGIC

Fecha: 2026-12-22 · Estado: propuesta

Contexto: en Canarias las facturas llevan IGIC, y el aviso de «tipo no habitual» saltaba con tipos correctos.

Decisión: se reconocen los tipos de IVA (0, 4, 10, 21) y los de IGIC (0, 1, 3, 5, 7, 9,5, 15, 20). Cada documento se
comprueba contra una sola de las dos listas, la que explica más líneas.

Fuentes: [Agencia Tributaria Canaria](https://www3.gobiernodecanarias.org/tributos/atc/documents/65729/215145/Tipos_IGIC_para_DIGIC.pdf/e72842de-1e89-fb1d-4140-44da092e988f?t=1775463930770)
(0, 3, 5, 7, 15 y 20) y [Ley 9/2025](https://www.gobiernodecanarias.org/boc/2025/256/4414.html) (1 % para derivados del
petróleo). El 9,5 % no se ha podido confirmar en una fuente oficial.

Alternativas: un ajuste por negocio para elegir IVA o IGIC (una pantalla más); aceptar cualquier tipo (se pierde el
aviso).

Consecuencias: si cambian los tipos hay que actualizar la lista.

## 043 · Con descuento en euros, se guarda el neto

Fecha: 2026-12-22 · Estado: aceptada

Contexto: hay facturas que dan el descuento en euros, en filas aparte, y el neto por unidades sueltas. El lector
devolvía el bruto.

Decisión: en ese caso importe y precio son netos, y la cantidad son las unidades sueltas. Con descuento en % no cambia
nada (004). Se mide con 6 documentos ficticios (`python eval/medir_lectura.py --conjunto descuentos`).

Alternativas: conservar las cajas y calcular el precio neto en el código (haría falta guardar el descuento en euros).

Consecuencias: el precio de ese proveedor se sigue por unidad, no por caja.

Resultado (2026-12-23, `eval/resultados/2026-12-23_descuentos.md`): Haiku 5.5 y Sonnet 5.5 aciertan el 100 % de los
campos en los 6 documentos. No se midieron antes del cambio, así que no dice cuánto mejora.

## 044 · Notas de entrega a crédito y «albarán-factura»

Fecha: 2026-12-23 · Estado: aceptada

Contexto: hay proveedores que entregan con un impreso titulado «crédito», rellenado a mano y sin precios, y otros
con un documento «albarán-factura». El primero se leía como «Otro».

Decisión:
- La nota de entrega a crédito es un albarán. Un abono o una factura rectificativa no.
- En un impreso con los artículos ya impresos, solo cuentan las filas con cantidad escrita.
- El albarán-factura, con sus totales e impuesto, es factura.

Alternativas: tratar el albarán-factura como albarán (quedaría a la espera de una factura que no llega).

Consecuencias: un albarán sin precios no aporta nada al seguimiento de precios. Se mide con 9 documentos ficticios
(`python eval/medir_lectura.py --conjunto albaranes`); la letra es simulada y la real es más difícil.

Resultado (2026-12-29, `eval/resultados/2026-12-29_albaranes.md`): Haiku 5.5 y Sonnet 5.5 aciertan el 100 % de los
campos en los 9 documentos. No se midieron antes del cambio, así que no dice cuánto mejora.

## 045 · Las conexiones a la base se reutilizan y el logo lo pone el arranque

Fecha: 2026-12-23 · Estado: borrador

Contexto: aprobar un documento tardaba varios segundos y, al cambiar de apartado, el logo desaparecía mientras cargaba.
Con la base a 17 ms, abrir una conexión cuesta unos 130 ms y la Bandeja abría seis en cada carga. Además se carga tres
veces al aprobar.

Decisión:
- Las conexiones se guardan abiertas un minuto y se reutilizan (`comanda/db/reserva.py`). Cada `with` sigue
  confirmando o deshaciendo como antes.
- El logo se dibuja en `app/inicio.py`, que es común a todas las pantallas.
- Las tres cargas al aprobar se quedan: son la protección contra la doble pulsación y los cambios de última hora.

Alternativas: el grupo de conexiones de `psycopg_pool` (una dependencia más); quitar cargas al aprobar (habría que
rehacer la protección para ganar menos de un segundo).

Consecuencias: tras un minuto sin usar la web, la primera carga vuelve a abrir conexión. En una simulación con esos
tiempos, la Bandeja pasa de 1,5 a 0,8 s y aprobar de 4,8 a 2,8 s, sin contar Google Drive.

## 046 · Pedir precio a otro proveedor conocido

Fecha: 2026-12-23 · Estado: propuesta, medida el 2026-12-29

Contexto: un aviso de subida no dice si otro proveedor sale mejor. Para saberlo hay que preguntar, esperar y comparar.

Decisión:
- Desde un aviso crítico, o a mano, se prepara un correo a otro proveedor ya conocido. Primero salen los que ya han
  vendido ese producto y después los que venden otros de su clase, siempre con el motivo a la vista.
- El correo no dice lo que se paga ni a quién. Lo aprueba una persona, y la base no deja darlo por enviado sin la
  aprobación de ese mismo texto. Desde aquí no se envía nada.
- La petición queda «esperando respuesta». A los tres días laborables se prepara un recordatorio, que también se
  aprueba. Hay dos como mucho; después toca llamar o cerrar.
- La respuesta se pega, se fotografía o se escribe a mano. El modelo copia precio, formato, impuestos y condiciones; el
  código comprueba que cada frase y cada cifra estén en la respuesta y convierte las unidades. Lo que falta queda en
  blanco para preguntarlo. Nada cuenta hasta que una persona lo confirma.
- Se compara en la misma unidad y sin impuestos con la última compra. Compensa a partir de un 5 % menos, como al cambiar
  de proveedor en un pedido (020).
- Lo que ofrece se guarda aparte: no es una compra y no entra en los precios, las alertas ni los pedidos.
- Leer respuestas y leer notas comparten el tope de gasto diario.

Alternativas: guardar la oferta como una compra (mezclaría lo prometido con lo pagado); que el modelo calcule el precio
por kilo (no se podría comprobar); insistir sin aprobación (rompe la regla de que nada sale solo).

Consecuencias: con una foto, las frases se comprueban contra lo que el propio modelo ha transcrito. Por eso la foto se
enseña al confirmar, y se dice que el texto lo ha copiado el modelo. También se avisa si la unidad no está junto al
precio o si la frase trae más de un precio. Se mide con 20 respuestas inventadas (`python eval/medir_respuestas.py`). La cantidad pequeña de
prueba va en la entrega siguiente, y buscar proveedores nuevos, después de la demo pública.

Medición (2026-12-29, Haiku 5.5): 18 de 20 respuestas y 56 de 60 lecturas, sin ningún precio, formato ni impuesto mal.
Se hacen dos ajustes, aprobados por una persona:
- Si el proveedor nombra un producto sin dar ninguna cifra, por ejemplo para preguntar, cuenta como que no dice nada de
  él. Antes salía un precio en blanco con un aviso.
- En la respuesta 16 se da por bueno que enseñe el precio de antes de la oferta. Lo que fallaba era lo que se esperaba.

El resultado que cuenta sigue siendo 18 de 20. Con los ajustes, esas mismas lecturas pasarían todas, pero no es una
medición nueva.

## 047 · Un pedido de prueba antes de cambiar de proveedor

Fecha: 2026-12-23 · Estado: aceptada (2026-12-29: la cantidad de dos días y la aprobación única)

Contexto: un precio mejor no dice si el producto es bueno. Además, hasta ahora el proveedor habitual era el de la última
compra: una caja de prueba habría cambiado los pedidos siguientes sin que nadie lo decidiera.

Decisión:
- Cuando un proveedor da precio se le puede pedir una cantidad pequeña. Se propone la de dos días, y al menos una unidad
  de las que vende. La persona la cambia si quiere.
- Las líneas del correo las pone el código con lo que ofreció. La persona aprueba cantidades y texto a la vez, y la base
  no deja darlo por enviado sin esa aprobación.
- El agente no cuenta con la prueba para calcular lo que falta: entra en el almacén al aprobar su albarán.
- Después se pregunta qué tal, producto a producto: nos lo quedamos, no nos convence o no llegó. Se puede cambiar.
- Mientras se prueba, o si no convence, ese proveedor no se propone para ese producto ni sirve para avisar de que otro
  lo vende más barato. Si convence, pasa a ser el habitual aunque después llegue algo del de antes.

Alternativas: meter la prueba en el pedido normal de ese proveedor (mezclaría la decisión con lo que aprende el agente de
los cambios); dos aprobaciones separadas, cantidades y correo (un paso más para un pedido pequeño); que mande siempre la
última compra (cambia de proveedor sin preguntar).

Consecuencias: para que el agente proponga pedidos al elegido hacen falta un albarán o una factura aprobados y sus días
de reparto; la pantalla dice cuál falta. Si no convenció pero se le vuelve a comprar, hay que cambiar lo decidido.

## 048 · Un documento con otra fecha también puede ser el de un pedido

Fecha: 2026-12-29 · Estado: borrador

Contexto: un pedido aprobado cuenta como recibido el día que tocaba, hasta que se aprueba su albarán o su factura. Solo
se emparejaban si sus fechas distaban un día como mucho. Con más diferencia contaban los dos: un pedido de 22 kg con el
albarán fechado dos días después sumaba 44, y el agente habría pedido de menos.

Decisión:
- Se mantiene la regla de un día. Si el pedido no tiene ningún documento así, valen los del mismo proveedor de los siete
  días siguientes que traigan al menos la mitad de sus productos, si no hay un pedido posterior más cercano.
- Si tampoco los hay, vale uno de hasta tres días antes, si es posterior al día en que se pidió, no es de otro pedido y
  trae todo lo pedido (con un 10 % de margen).
- Un albarán posterior cuenta el día de su fecha. Una factura cuenta el día en que tocaba el pedido, porque su fecha no
  dice cuándo llegó.
- Un abono resta, pero no hace las veces del albarán.

Alternativas: ampliar sin más el margen a siete días (juntaría compras distintas de un proveedor que reparte varias veces
por semana); pedir a una persona que una cada documento con su pedido (más trabajo en cada entrega).

Consecuencias: es una estimación. Una compra hecha fuera de la aplicación en los días siguientes puede tomarse por el
pedido si trae los mismos productos y no se ha subido el albarán. Un albarán y una factura que no se hayan unido en la
Bandeja siguen contando los dos. Los siete días, los tres y la mitad son valores de partida, sin medir con datos reales.

## 049 · Un mensaje aprobado y sin enviar no cuenta como recibido

Fecha: 2026-12-29 · Estado: borrador

Contexto: los mensajes se copian y se envían a mano. Si se aprobaba uno y nadie lo enviaba, el día del reparto el pedido
contaba como recibido y el agente habría pedido de menos.

Decisión:
- Hasta el día del reparto, un pedido aprobado cuenta como de camino, para no proponerlo dos veces.
- Desde ese día solo cuenta si consta como enviado, si alguien ha contestado lo que llegó o si hay un albarán o una
  factura suyos.
- Si no consta como enviado, la pantalla pregunta primero si se envió. Con un sí, pregunta si llegó todo. Con un no, se
  quita el pedido.

Alternativas: darlo por enviado al aprobar el mensaje (esconde el olvido); no contarlo tampoco como de camino (se
propondría otra vez mientras se envía).

Consecuencias: si se envió y nadie lo anota ni contesta, el agente pedirá de más, no de menos. La pregunta sale durante
tres días, como la de si llegó todo.

## 050 · En la bandeja, la foto al lado de los campos

Fecha: 2026-12-29 · Estado: borrador

Contexto: para comprobar un documento había que subir y bajar entre la foto y los campos, y al archivar la página se
quedaba abajo.

Decisión:
- En pantalla ancha la foto va a la izquierda y no se mueve al desplazarse; a la derecha, lo que se revisa. En el móvil,
  una debajo de la otra.
- Al aprobar, archivar o rechazar, la página vuelve arriba.
- «Todo cuadra» se despliega y enseña cada cuenta hecha.
- La bandeja deja de enseñar el número interno del documento. Si dos se llaman igual, se distinguen por la fecha y por
  cuándo se subieron.

Alternativas: foto y campos a partes iguales (la tabla de líneas no cabe en un portátil); dejar el número interno (parece
el número de la factura).

Consecuencias: la foto se ve más pequeña y se amplía con su botón. La tabla de líneas puede necesitar desplazarse de lado
para ver producto y factor.

## 051 · El reparto entre foto y campos lo elige quien revisa

Fecha: 2026-12-29 · Estado: borrador

Contexto: cada documento pide ver una cosa más grande: unas veces la foto y otras los campos.

Decisión:
- En pantalla ancha hay un separador que se arrastra entre los dos. La foto puede ocupar del 25 % al 68 %; se parte del
  45 % y con doble clic se vuelve a él. El navegador recuerda la elección.
- Cuando los campos se quedan estrechos, pasan a la línea de abajo.
- El filtro «Nivel» de Precios pasa de desplegable a botones, para que se vean todos.

Alternativas: un reparto fijo más ancho para la foto (no sirve para todos los documentos ni pantallas); un control con
tres tamaños (más sencillo, pero menos directo).

Consecuencias: el separador se apoya en nombres internos de Streamlit. Si una versión los cambia, desaparece y las
columnas quedan fijas.

## 052 · El acierto se mide en todos los documentos, con la primera y la última lectura

Fecha: 2026-12-30 · Estado: borrador

Contexto: cada documento se lee con un modelo u otro según tenga una o varias páginas. La tabla de la decisión 009
solo contaba los documentos leídos por todos los modelos y dejaba fuera casi todos.

Decisión:
- La pantalla Métricas da el acierto de todos los documentos aprobados, con su primera lectura y con la última
  anterior a la aprobación. La primera es la cifra de referencia.
- La comparación de modelos queda aparte, con los documentos que leyeron todos.
- Un CIF que solo cambia en puntos, guiones, espacios o mayúsculas no cuenta como corrección.

Alternativas: agrupar por modelo (cada uno con documentos distintos, no comparables); contar solo la última lectura
(sale mejor de lo que fue al subir el documento).

Consecuencias: un error que la persona no corrige sigue contando como acierto.

## 053 · La foto se mira con lupa

Fecha: 2026-12-30 · Estado: borrador

Contexto: el botón de pantalla completa de la foto quedaba tapado por los campos y no tenía forma de volver. Además, en
un documento las líneas van antes que los totales, y la bandeja los pedía al revés.

Decisión:
- La foto se amplía con botones o con doble clic y se recorre arrastrando, sin salir de la página. Se quita la pantalla
  completa.
- En la bandeja, las líneas van antes de la base imponible, el impuesto y el total.
- Tras pulsar Enter en una celda o un campo, si la página salta sola, vuelve donde estaba.

Alternativas: arreglar la pantalla completa (no deja ver los campos a la vez, que es para lo que están al lado).

Consecuencias: la lupa y la vuelta al sitio son guiones propios que se apoyan en nombres internos de Streamlit. El salto
al pulsar Enter no se ha podido reproducir: la vuelta al sitio es una protección y hay que confirmar que basta.

## 054 · Bandeja: avisos en lista arriba, decisiones siempre a la vista y redibujado parcial

Fecha: 2026-12-30 · Estado: borrador

Contexto: los avisos se veían como un recuadro más entre los campos, había que bajar hasta el final para aprobar y
cada corrección redibujaba la pantalla entera, foto incluida.

Decisión:
- Los avisos forman una lista arriba de los campos, entre dos rayas gruesas y con un símbolo redondo por fila. Una
  flecha la recoge. Las comprobaciones que salen bien quedan plegadas.
- «Aprobar», «Releer» y «Rechazar» van en una barra pegada abajo. Arriba se ve en qué documento se está, cuántos hay
  y se pasa al anterior o al siguiente. Al decidir uno se abre el que venía después.
- El menú enseña cuántos documentos quedan por revisar.
- La parte de los campos es un fragmento (`st.fragment`): al corregir algo se redibuja solo ella.
- La lupa usa símbolos en vez de palabras, con el nombre como texto de ayuda.

Alternativas: seguir con los recuadros de Streamlit cambiando solo su color (se siguen confundiendo con los campos);
guardar en caché la foto preparada sin dividir la pantalla (ahorra menos consultas).

Consecuencias:
- Corregir un campo pasa de unas 15 consultas a 7 y no vuelve a preparar la foto.
- La protección contra la doble pulsación cuenta también las pasadas del fragmento (`parte_redibujada`).
- La barra pegada abajo y la lista usan nombres internos de Streamlit: si una versión los cambia, se pierde el
  aspecto, no la función.

## 055 · Alertas de precio: primero el producto y el porcentaje, y una sola subida crítica desde el 15 %

Fecha: 2026-12-30 · Estado: borrador

Contexto: las alertas costaban de leer (frase larga, decimales con punto, «reglas R1+R2»). Además, una sola subida
de entre el 10 % y el 15 % salía como crítica: con el precio quieto, el acumulado de 90 días coincide con esa subida.

Decisión:
- Cada alerta empieza con producto, proveedor y porcentaje en grande. Si la subida de 90 días es mayor que la de la
  última compra, se destaca esa y se dice. Debajo, nivel, fecha y una frase con precios por kg, litro o unidad.
- El acumulado de 90 días (10 % o más) solo cuenta si el precio ha subido en al menos dos escalones, cada uno por
  encima de todo lo anterior del plazo. Ir y volver entre dos precios, o volver de una oferta, es una sola subida.
  Una sola subida es crítica desde el 15 %. Precisa lo decidido en 015.

Alternativas: subir el umbral del acumulado al 15 % (se perderían las subidas pequeñas que se suman).

Consecuencias:
- Una subida única entre el 10 % y el 15 % queda como aviso, sin el botón «Pedir precio a otro proveedor», que solo
  sale en las críticas. Las compras siguientes al mismo precio ya no repiten la alerta.
- Las alertas ya guardadas conservan su nivel; la regla vale para las nuevas.

## 056 · Alertas de precio: etiquetas por porcentaje de subida y aviso de bajadas

Fecha: 2026-12-30 · Estado: borrador

Contexto: las etiquetas «Crítica», «Aviso» o «Info» no decían cuánto había subido un precio.

Decisión:
- La etiqueta es el tramo del porcentaje que se enseña en grande: menos de 5 %, +5 %, +10 %, +15 % o +20 %, de gris y
  amarillo a naranja y rojo. «Revisar» (posible error de unidad) y «Otro más barato» siguen aparte: no son subidas.
- Una bajada del 5 % o más frente a la compra anterior también se anota, como informativa (R5).
- «Pedir precio a otro proveedor» sale desde el tramo +10 %.

Alternativas: avisar de cualquier bajada (mucho ruido con fruta y verdura); no mostrar etiqueta a las subidas de
menos del 5 % (se quiere ver cualquier subida, ver 015).

Consecuencias: el nivel interno (aviso, crítico) se sigue guardando, pero la pantalla ya no lo enseña. Las bajadas
salen solo en las compras que se aprueben a partir de ahora.


## 057 · Las métricas, dentro de Ajustes (borrador)

Contexto: «Métricas» ocupaba un sitio en el menú, pero no se usa para llevar el restaurante: sirve a quien mantiene la
aplicación.

Decisión: pasa a ser una pestaña de «Ajustes», junto a Google Drive. Solo se consultan sus datos cuando la pestaña
está abierta.

Alternativas: dejarla en el menú (estorba a diario); ocultarla del todo (hace falta para medir aciertos y coste).

Consecuencias: cinco apartados en el menú. Un enlace guardado a la pantalla antigua de métricas ya no existe.

## 058 · Calendario propio para festivos y días especiales (borrador)

Contexto: los festivos se escribían uno a uno en un formulario dentro de Pedidos > Fichas.

Decisión:
- Apartado «Calendario» en el menú: se pulsa un día o un rango y se dice cuánto más o menos se espera.
- El día pulsado se abre a la derecha en el ordenador y a pantalla completa en el móvil. Admite varias notas
  (migración 019), que no entran en el cálculo. Sin horas: los pedidos se calculan por días.
- Un festivo sigue sin reparto aunque se le apunte un tanto por ciento.
- Los festivos se suben de un archivo desde la propia pantalla. No van en el repositorio: los de cada municipio dirían
  dónde está el local.

Alternativas: traer los festivos en el código (delata el municipio); sugerir el tanto por ciento a partir del
histórico (es previsión: aplazada, y aún no hay ventas).

Consecuencias: el archivo hay que subirlo una vez por año.

## 059 · Menú lateral estrecho, con el nombre al pasar el ratón (borrador)

Contexto: el menú con nombres ocupaba 300 píxeles que se necesitan para ver el documento y sus campos a la vez.

Decisión: en pantallas anchas con ratón, el menú es una barra de 68 píxeles con un símbolo por apartado. El nombre
sale al pasar por encima o al llegar con el teclado, los pendientes se ven como un número sobre la Bandeja y «Ajustes»
va abajo del todo. En móvil y tableta se mantienen los nombres.

Alternativas: recoger el menú entero (hay que abrirlo para cambiar de apartado); barra estrecha también en tableta
(sin ratón no hay forma de leer los nombres).

Consecuencias: son retoques de estilo sobre el menú de Streamlit, que dependen de cómo está montado: al subir de
versión hay que volver a mirarlo en el navegador.

## 060 · Un solo formato para los mensajes de todas las pantallas (borrador)

Contexto: cada pantalla enseñaba sus mensajes en recuadros de colores distintos, y la Bandeja ya tenía su lista sin
recuadro.

Decisión: los mensajes de estado se ven como esa lista (entre dos rayas, con un símbolo redondo) y una flecha los quita
de la pantalla. Vuelven al pulsar un botón o Enter, o si cambia su texto. «Modo demo» y «Datos ficticios» no se pueden
quitar, para que nadie confunda datos inventados con los propios.

Alternativas: un componente propio y cambiar cada llamada (decenas de sitios, y las pantallas nuevas podrían salirse);
dejar los mensajes escondidos hasta recargar (una respuesta repetida no se vería).

Consecuencias: el formato se aplica en un sitio (`app/mensajes.py`) sobre cómo monta Streamlit sus avisos: al subir de
versión hay que volver a mirarlo en el navegador.
