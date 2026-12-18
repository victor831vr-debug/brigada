# Decisiones

Registro de las decisiones de diseño: qué se eligió, qué se descartó y por qué.
Cada entrada se escribe cuando se toma la decisión y no se borra; si cambia, se añade otra.

> Las entradas marcadas como **borrador** las propuso Claude y Victor las revisa y
> reescribe con sus palabras.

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

## 006 · App de captura: Streamlit, foto nativa y bandeja con avisos

Fecha: 2026-12-17 · Estado: aceptada (aprobada por Victor) · **borrador de redacción**

Contexto: hace falta una app usable desde el móvil que reciba la foto de una factura o albarán,
la lea y deje las líneas en la bandeja para revisarlas.

Decisión:
- Streamlit con dos pantallas (Capturar y Bandeja) y acceso con PIN.
- La foto se sube con el selector de archivos, que en el móvil abre la cámara nativa a
  resolución completa. Antes de leerla se corrige la rotación y se reduce a 2000 px.
- El documento se crea como `pendiente` en cuanto llega la foto; la lectura rellena cabecera y
  líneas. Si la lectura falla, el documento entra igualmente en la bandeja para rellenarlo a mano.
- La validación mínima da avisos (líneas contra base, base más IVA contra total, importe de
  línea, duplicados, fechas) y solo bloquea si falta proveedor, número o fecha.
- Al aprobar se guarda la lectura original y la versión corregida, con la lista de campos
  corregidos: es la tasa real de correcciones por campo.
- En `documento_compra`, tipo, proveedor, número y fecha pueden faltar mientras está pendiente y
  son obligatorios al validar. El número es único solo entre documentos validados.
- Columna `origen` (foto, email, manual) y `correo_id`: preparan la entrada de facturas en PDF
  desde el correo, que se cruzarán con los albaranes subidos a mano por proveedor y mes y se
  detectarán como duplicados por proveedor, tipo y número. No está implementado.
- RLS activado en todas las tablas y vistas con `security_invoker`, para que Supabase no las
  exponga por su API REST. La app usa la conexión directa de Postgres.

Alternativas: la cámara incrustada de Streamlit (baja resolución en móvil); bloquear la aprobación
ante cualquier aviso (un papel puede estar mal sumado); una tabla aparte de capturas.

Consecuencias: el original de la foto queda en una carpeta local hasta que se conecte Google
Drive. Las líneas se guardan sin producto normalizado; eso es el paso siguiente de la fase 1.

## 007 · Google Drive: OAuth de la cuenta personal, flujo de dispositivo y token en la base

Fecha: 2026-12-17 · Estado: aceptada (OAuth con la cuenta personal aprobado por Victor) · **borrador de redacción**

Contexto: las fotos de facturas y albaranes deben guardarse en Google Drive a la vez que se leen. La
persona que usa la app trabaja desde el móvil y no puede ejecutar comandos de terminal.

Decisión:
- OAuth con la cuenta personal de Google y el permiso mínimo `drive.file`: la app solo ve lo que crea.
- Autorización desde la propia app (pantalla Ajustes) con el flujo de dispositivo de Google: enlace y
  código, sin navegador local ni puertos abiertos. El cliente OAuth es de tipo «TVs y dispositivos de
  entrada limitada».
- El refresh token se guarda en la tabla `credencial_externa` (RLS, sin políticas), no en un secreto de
  Codespaces: reconectar es un botón del móvil y no hay que editar secretos. El ID y el secreto del
  cliente sí van como secretos de Codespaces.
- Subida y lectura en paralelo. Si Drive falla, la captura sigue con su copia local y la bandeja ofrece
  reintentar. Al aprobar, la foto se mueve a `Proveedor/AAAA-MM/` y se renombra.
- La conexión se comprueba al abrir Capturar (como mucho cada 5 minutos) y en `comanda.comprobar`.

Alternativas: cuenta de servicio (sube a un Drive personal con problemas de cuota y las carpetas
compartidas no lo resuelven; la unidad compartida exige Workspace); flujo de navegador con redirección
al Codespace (URL cambiante); token en un secreto de Codespaces (obliga a editar secretos cada vez).

Consecuencias: con la pantalla de consentimiento en modo prueba el permiso caduca a los 7 días y hay que
reconectar (un toque). Publicar la aplicación lo evita; Google puede exigir antes una página de inicio y
una política de privacidad (`docs/privacidad.md`). El token en la base es sensible: la base debe seguir
siendo privada y con RLS.

## 008 · Métricas por intento, avisos de totales y presupuestos fuera de las compras

Fecha: 2026-12-17 · Estado: aceptada (aprobada por Victor tras una prueba desde el móvil) · **borrador de redacción**

Contexto: la primera prueba real mostró tres cosas. Los tiempos y costes se guardaban dentro de un campo
JSON sin pantalla; la bandeja decía «Todo cuadra» cuando faltaban base, IVA y total (la foto cubría
solo una parte del documento); y un presupuesto entró como factura.

Decisión:
- Cada lectura o relectura es una fila de `lectura_intento` con modelo, segundos, tokens, coste,
  resultado y tipo detectado. La pantalla Métricas da medias por modelo y por día, gasto, fallos,
  relecturas y los campos que más se corrigen. Los intentos del modo demo no cuentan salvo que se pida.
- «Todo cuadra» solo aparece si se comprobó algo (`n_comprobaciones` > 0) y salió bien. Sin totales,
  avisa «No hay totales para comprobar: ¿la foto cubre todo el documento?». Un albarán sin importes
  muestra una nota neutra.
- Tipos P (presupuesto) y O (otro), detectados por el lector. Solo F y A pueden pasar a `validado`, y
  lo exige también la base de datos. P y O se archivan (estado `archivado`) y se pueden devolver a la
  bandeja. Como las vistas de precios y costes solo leen documentos validados, no entran nunca.

Alternativas: seguir con el JSON (difícil de agregar); calcular las métricas al vuelo desde `lectura`;
dejar que el aviso de totales fuese opcional; bloquear en la aplicación sin restricción en la base.

Consecuencias: el prompt del lector cambió (nuevo criterio de tipo) y su efecto en la precisión aún no se
ha medido con la clave real. La foto de un documento archivado va a `Comanda/Archivados/AAAA-MM/` en Drive.
Un documento archivado por error se recupera desde la bandeja.
