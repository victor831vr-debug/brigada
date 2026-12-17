# Comanda

Orquestador de operaciones para un restaurante de brunch, con IA aplicada y una persona que
aprueba cada paso. Lee facturas y albaranes por foto, sigue los precios de cada proveedor,
calcula el coste de cada plato y, más adelante, propone los pedidos del día.

> Proyecto en desarrollo. La marca, los proveedores, los precios y las recetas de este
> repositorio son **ficticios** y están marcados como simulados. Ningún dato procede de un
> negocio real.

## Estado

**Fase 0, base.** Hay esquema de datos, 20 facturas y albaranes ficticios con su verdad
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
pip install -e ".[dev]"

# 3. Comprobar que todo funciona (no necesita clave ni base de datos)
pytest

# 4. Probar la medición con respuestas falsas
python eval/medir_lectura.py --simulado

# 5. Medir de verdad con Claude (cuesta unos céntimos)
cp .env.example .env               # pon tu ANTHROPIC_API_KEY en .env
set -a && source .env && set +a
python eval/medir_lectura.py
```

El paso 5 escribe `eval/resultados/<fecha>_referencia.md` con acierto por campo, coste y
tiempo por documento para Claude Haiku 5.5 y Claude Sonnet 5.5.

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

## Qué hay dentro

```
comanda/
  db/schema.sql         tablas, vistas de precio y de cruce albarán-factura
  db/semilla.py         carga los datos ficticios en la base
  modelos.py            contrato de salida del lector (Pydantic)
  lector/extraer.py     única puerta a Claude: foto -> documento estructurado, coste y tiempo
  almacen/fotos.py      dónde se guardan las fotos (local ahora, Google Drive en la fase 1)
  evaluacion/           métricas campo a campo y un cliente simulado para pruebas
  sinteticos/           generador reproducible de facturas y albaranes
datos/sinteticos/       proveedores, productos, catálogo, recetas y documentos (SIMULADOS)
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

## Principios

- **Humano en el bucle.** Ningún dato entra en costes ni sale un pedido o un correo sin pasar
  por la bandeja de aprobación.
- **Medir antes de presumir.** Cada caso trae acierto, coste y fallos.
- **Datos públicos o simulados.** Los documentos reales del local nunca entran en este repositorio.
