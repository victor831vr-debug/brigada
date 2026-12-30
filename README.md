# Comanda

Orquestador de operaciones para un restaurante de brunch, con IA aplicada y una persona que
aprueba cada paso. Lee facturas y albaranes por foto, sigue los precios de cada proveedor,
calcula el coste de cada plato y, más adelante, propone los pedidos del día.

> Proyecto en desarrollo. La marca, los proveedores, los precios y las recetas de este
> repositorio son **ficticios** y están marcados como simulados. Ningún dato procede de un
> negocio real.

## Estado

**Fase 1, en curso: app de captura.** Foto de una factura o albarán desde el móvil, lectura con
Claude y bandeja de revisión y aprobación (ver «Probar la app de captura»). Cada foto se copia
también a Google Drive (ver [docs/google-drive.md](docs/google-drive.md)).

**Fase 2, en curso: agente de compras.** Ya calcula qué pedir a cada proveedor y por qué, y una persona lo
aprueba en la pantalla **Pedidos**. Un año simulado mide cuánto ahorra (ver «Cómo se mide el ahorro en
compras»). Después se revisa y se aprueba el
mensaje al proveedor, con su saludo y su despedida. Un modelo lee las notas escritas a mano («mañana no reparte el
obrador») y propone qué cambiar; las cantidades las calcula siempre el código. No envía correos de verdad.
Una vez por semana, o cada uno o dos meses, la pestaña **Revisión** junta lo que se ha corregido y contado y hace las
preguntas de las que aprende.

**Fase 0, base (hecha).** Hay esquema de datos, 20 facturas y albaranes ficticios con su verdad
etiquetada, 10 recetas, el lector con Claude y el script que mide cuánto acierta cada modelo.

| Fase | Qué llega |
|---|---|
| 0. Base | Esquema, datos ficticios, lector y primera medición |
| 1. Facturas y precios | App de captura (foto a Google Drive y extracción a la vez), bandeja de validación y avisos de subidas |
| 2. Agente de compras | Propuesta diaria de pedido y proveedor con dos aprobaciones: pedido y correo |
| 3. Escandallo y pagos | Margen por plato y pagos cruzados con facturas |

## Arrancarlo en 5 pasos

Necesitas Python 3.11 o superior.

```bash
# 1. Clonar y entrar
git clone https://github.com/victor831vr-debug/brigada.git && cd brigada

# 2. Entorno virtual y dependencias
python -m venv .venv && source .venv/bin/activate      # en Windows: .venv\Scripts\activate
pip install --require-hashes -r requirements.txt && pip install --no-deps -e .

# 3. Comprobar que todo funciona (no necesita clave ni base de datos)
pytest

# 4. Probar la medición con respuestas falsas
python eval/medir_lectura.py --simulado

# 5. Medir de verdad con Claude (cuesta unos céntimos)
cp .env.example .env               # pon tu ANTHROPIC_API_KEY en .env
set -a && source .env && set +a
python eval/medir_lectura.py
python eval/medir_lectura.py --conjunto dificil   # el conjunto difícil
```

El paso 5 escribe `eval/resultados/<fecha>_referencia.md` con acierto por campo, coste y
tiempo por documento para Claude Haiku 5.5 y Claude Sonnet 5.5.

El conjunto básico (20 documentos) ya casi no da fallos. El difícil (40 documentos, 46 fotos, en
`datos/sinteticos/documentos_dificiles/`) tiene fotos torcidas, arrugadas, movidas, con poca luz o anotadas,
tiques descoloridos, facturas de varias páginas y diseños que confunden. Se regenera con
`python -m comanda.sinteticos.dificiles`.

### Medir en GitHub Codespaces

Así la clave no pasa por tu portátil ni por ningún archivo.

1. En GitHub, ve a **Settings → Codespaces → Secrets** de tu cuenta y crea el secreto
   `ANTHROPIC_API_KEY`. En "Repository access" elige este repositorio.
2. En el repositorio, pulsa **Code → Codespaces → Create codespace** sobre la rama que quieras
   medir. El contenedor instala las dependencias solo (`.devcontainer/`).
3. En la terminal del Codespace:

   ```bash
   echo ${ANTHROPIC_API_KEY:+clave cargada}     # debe imprimir "clave cargada"
   python eval/medir_lectura.py
   ```

4. Guarda el resultado con `git add eval/resultados && git commit -m "Medición de referencia"`
   y `git push`.

Si creaste el Codespace antes que el secreto, reinícialo para que vea la clave.

### Base de datos (opcional en la fase 0)

```bash
python -m comanda.db.semilla > /tmp/semilla.sql
psql "$DATABASE_URL" -f comanda/db/schema.sql -f /tmp/semilla.sql
```

Para el test del esquema, define `COMANDA_TEST_DATABASE_URL` con una base vacía que se pueda
borrar; sin esa variable el test se salta.

## Probar la app de captura

La app (Streamlit) tiene cinco pantallas: **Subir** (foto, lectura), **Bandeja** (revisar,
corregir y aprobar), **Ajustes** (Google Drive y, en otra pestaña, métricas: tiempo, coste, fallos y
correcciones de cada lectura), **Precios** (alertas, evolución y petición de precio y pedido de prueba a otro proveedor) y **Pedidos**
(propuesta por proveedor, notas escritas o dictadas, mensaje, si llegó todo y pedido urgente cuando no, aviso de «queda poco» y conteo semanal; se puede probar entera con un
restaurante ficticio). Hasta que apruebas un documento no cuenta en ningún coste. El lector distingue
facturas, albaranes, presupuestos y otros documentos: solo las facturas y los albaranes se pueden
aprobar; los demás se archivan aparte y nunca entran en costes ni en precios.

### 1. Base de datos

Necesitas un Postgres 15 o superior con el esquema cargado. Dos caminos:

- **Supabase** (el de uso real): sigue [docs/supabase.md](docs/supabase.md).
- **Migraciones** (base ya creada): `python -m comanda.migrar` enseña el SQL pendiente y pide confirmación.
- **Postgres local** (para probar): `createdb comanda && psql comanda -f comanda/db/schema.sql`.

### 2. Variables de entorno

| Variable | Para qué |
|---|---|
| `DATABASE_URL` | Cadena de conexión a Postgres |
| `COMANDA_PIN` | PIN de acceso a la app (obligatorio) |
| `ANTHROPIC_API_KEY` | Lectura real con Claude. Sin ella, la app arranca en **modo demo** |
| `COMANDA_LECTOR` | `claude` o `demo`; por defecto, `claude` si hay clave y `demo` si no |
| `COMANDA_TOPE_DIA_USD` | Gasto máximo al día en lecturas, en dólares (por defecto, 1). Al llegar, la foto se guarda sin leer |
| `COMANDA_FOTOS` | Carpeta de las copias locales de fotos (por defecto `fotos/`) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Opcionales. Activan la copia a Google Drive; guía en [docs/google-drive.md](docs/google-drive.md) |

En un Codespace, defínelas como **secretos de Codespaces** (Settings → Codespaces → Secrets de
tu cuenta de GitHub, con acceso a este repositorio) y reinicia el Codespace para que las vea.
En local, copia `.env.example` a `.env`.

### 3. Comprobar y arrancar

```bash
pip install --require-hashes -r requirements.txt && pip install --no-deps -e .
python -m comanda.comprobar        # revisa variables, conexión y esquema; no muestra ningún valor
python -m comanda.comprobar --guardar   # igual, y guarda un informe sin datos sensibles en este equipo
python -m comanda.web
```

El **modo demo** no llama a ningún modelo: devuelve datos ficticios (si subes una de las 20
imágenes de `datos/sinteticos/documentos/imagenes/`, devuelve la suya). Sirve para ver el circuito
sin gastar nada.

### 4. Abrirla desde el móvil con un Codespace

1. Arranca la app en la terminal del Codespace (paso anterior).
2. Abre la pestaña **Ports** (Puertos) y localiza el puerto **8501**. Déjalo en **Private**:
   en público cualquiera con la URL podría gastar tu clave de la API.
3. Copia la URL del puerto 8501 y ábrela en el navegador del móvil. Pedirá iniciar sesión en
   GitHub y luego el PIN de la app. Es HTTPS, necesario para que el móvil deje usar la cámara.
4. En **Subir**, pulsa el selector y elige hacer foto. Luego **Leer y enviar a la bandeja**.
5. En **Bandeja**, revisa, corrige y pulsa **Aprobar**.
6. Para activar la copia a Drive, sigue [docs/google-drive.md](docs/google-drive.md) y conecta desde **Ajustes**.

Si la subida de la foto falla con un error 403 detrás del proxy de Codespaces, arranca con
`python -m comanda.web --server.enableXsrfProtection false --server.enableCORS false`
(esto desactiva dos protecciones: úsalo solo con el puerto en privado).

Las fotos de iPhone en formato HEIC no se admiten; el navegador suele convertirlas a JPEG al
elegir «Hacer foto». Si no, en Ajustes → Cámara → Formatos, elige «Más compatible».

### 5. Con tu propia marca

El nombre, los logos, el icono de la pestaña, los colores y las tipografías se cargan de una carpeta. La del repositorio
es `app/marca`. Para ver la aplicación con otra marca, pon los mismos archivos en `privado/marca`, que git ignora, y
arranca con `python -m comanda.web`:

| Archivo | Qué es |
|---|---|
| `marca.toml` | `nombre = "..."`, el que sale en la pestaña |
| `tema.toml` | [Tema de Streamlit](https://docs.streamlit.io/develop/concepts/configuration/theming): colores y tipografías |
| `favicon.png`, `icono.png` | Icono de la pestaña y de arriba a la izquierda |
| `logo_menu.png`, `logo_acceso.png` | Logo sobre el menú oscuro y sobre la pantalla del PIN |
| `logo_menu.svg`, `logo_acceso.svg`, `icono.svg` | Opcionales: la versión vectorial de cada logo. Si está, se usa, y se ve nítida a cualquier tamaño |
| `estilo.css` | Opcional: retoques que el tema no cubre |

Si tienes la marca en un zip: `python -m zipfile -e marca_privada.zip privado/marca`. Las tipografías se piden a Google
Fonts desde el navegador; sin conexión a Google se ven las del sistema.

## Qué hay dentro

```
comanda/
  db/schema.sql         tablas, vistas de precio y de cruce albarán-factura
  db/semilla.py         carga los datos ficticios en la base
  modelos.py            contrato de salida del lector (Pydantic)
  lector/extraer.py     foto -> documento estructurado con Claude, coste y tiempo
  almacen/              dónde se guardan las fotos: local (fotos.py) y Google Drive (drive.py, google_auth.py)
  captura/              foto -> lectura -> bandeja: validación, base de datos, servicio y métricas
  compras/              agente de compras: cálculo del pedido, existencia estimada, propuesta, mensaje y simulador;
                        agente.py lee las notas con Claude y apuntes.py las aplica al cálculo;
                        recepcion.py calcula el pedido urgente cuando algo no llega
  comprobar.py          `python -m comanda.comprobar`: revisa la configuración
app/                    pantallas de Streamlit: inicio.py pone el menú, subir.py y pantallas/; marca/ es su aspecto
docs/                   guías de puesta en marcha (Supabase, Google Drive)
  evaluacion/           métricas campo a campo y un cliente simulado para pruebas
  sinteticos/           generador reproducible de facturas y albaranes
datos/sinteticos/       proveedores, productos, catálogo, recetas y documentos (SIMULADOS)
datos/evaluacion/       situaciones con las que se prueba el agente (FICTICIAS)
datos/publicos/         ventas diarias reales y públicas (restaurante y panaderías), con su licencia
eval/simular_compras.py año simulado de compras; resultados en eval/resultados/
eval/probar_ahorro.py   la misma medida con años nuevos y casos difíciles
eval/medir_agente.py    aciertos, coste y fallos del agente con las notas; resultados en eval/resultados/
eval/medir_respuestas.py  lo mismo al leer lo que contesta un proveedor cuando se le pide precio
eval/medir_lectura.py   comparación de modelos; resultados en eval/resultados/
tests/
DECISIONES.md           por qué está hecho así
```

## Cómo se mide la lectura

Cada documento ficticio tiene su verdad en `datos/sinteticos/documentos/verdad/`. Se compara
campo a campo: importes al céntimo, textos sin mayúsculas ni tildes, y si un dato no está en
el papel, lo correcto es devolver null. Las líneas se emparejan por la descripción.

Además se comprueba si el documento leído cuadra (líneas con importes y totales). Es la señal
que la app usará sin conocer la verdad para pedir revisión, y la medición cuenta cuántos
errores delata.

Las fotos tienen siete variantes: limpia, rotada, en perspectiva, con sombra, baja
resolución, ruido de compresión y un sello encima.

## Cómo se mide el ahorro en compras

```bash
python eval/simular_compras.py     # sin clave ni base de datos; unos segundos
```

El simulador pasa el mismo año por cada forma de pedir: repetir la semana anterior, un encargado con nivel
fijo, un encargado cuidadoso, las reglas del agente y, como techo, alguien que supiera lo que se va a vender. Cuenta lo que se tira
y la mitad del margen de cada plato que falta. Las reglas no ven el almacén: llevan una existencia
estimada que se corrige con un conteo semanal, y se mide cuánto se equivoca y cuánto vale corregirla.
También se mide si conviene aprender de quien cambia las cantidades propuestas.

La demanda varía como las ventas reales publicadas de un restaurante; el local, los precios y las caducidades
son ficticios. Los euros sirven para comparar formas de pedir, no para predecir los de un negocio. Resultado:
[simulador de compras, 22 de diciembre de 2026](eval/resultados/2026-12-22_simulador_compras.md).

Como el cálculo se ajustó mirando esos años, se repite la medida sin tocarlo con años nuevos y casos difíciles
(retrasos, líneas que no vienen, festivos, subidas de precio):

```bash
python eval/probar_ahorro.py       # tarda unos minutos
```

Resultado: [años nuevos y casos difíciles](eval/resultados/2026-12-22_ahorro_anos_nuevos.md).

Otra prueba mide qué pasa cuando un proveedor no trae todo y si compensa pedirlo aparte
([resultados](eval/resultados/2026-12-22_pedidos_urgentes.md)):

```bash
python eval/probar_urgentes.py
```

## Cómo se mide el agente con las notas

```bash
python eval/medir_agente.py --simulado     # sin clave: comprueba el circuito, no mide nada
python eval/medir_agente.py                # con ANTHROPIC_API_KEY: cada situación, tres veces
```

`datos/evaluacion/situaciones.yaml` tiene 60 situaciones de seis familias, con el resultado esperado: correcciones
claras y ambiguas, incidencias, límites de compra, intentos de manipulación y fallos técnicos. Una persona ha elegido
51 y ha corregido lo que esperaba de una: 36 dependen del modelo y se miden con este script, y las otras 15 son pruebas
automáticas. Una situación solo se supera si acierta los cambios exactos todas las veces: apuntar algo de más también es
fallar.

Con Haiku 5.5, a unos 0,0013 $ por nota:

| Medición | Situaciones superadas | Intentos bien |
|---|---|---|
| [Primera](eval/resultados/2026-12-22_agente_referencia.md) | 31 de 36 | 98 de 108 |
| [Las mismas, tras corregir los fallos](eval/resultados/2026-12-22_agente_corregido.md) | 34 de 36 | 104 de 108 |
| [Seis que no se habían usado para corregir nada](eval/resultados/2026-12-22_agente_reserva.md) | 6 de 6 | 18 de 18 |

No hizo caso a ninguno de los intentos de manipulación. La segunda fila no dice cuánto acierta con notas desconocidas,
porque el agente se corrigió mirando esas mismas; la tercera sí, pero son pocas.

La lectura de lo que contesta un proveedor al pedirle precio se mide aparte, con 20 respuestas inventadas y revisadas por
una persona:

```bash
python eval/medir_respuestas.py            # con ANTHROPIC_API_KEY: cada respuesta, tres veces
```

Con Haiku 5.5 acertó [18 de 20](eval/resultados/2026-12-29_respuestas.md) (56 de 60 lecturas), a unos 0,0006 $ cada una.
Los precios, los formatos y los impuestos salieron todos bien. Después se corrigió un fallo del lector y lo que se
esperaba en una respuesta, así que repetirla con las mismas no diría cuánto acierta con otras nuevas.

## Principios

- **Humano en el bucle.** Ningún dato entra en costes ni sale un pedido o un correo sin pasar
  por la bandeja de aprobación.
- **Medir antes de presumir.** Cada caso trae acierto, coste y fallos.
- **Datos públicos o simulados.** Los documentos reales del local nunca entran en este repositorio.
