# Supabase: base de datos de la app de captura

Supabase aloja el Postgres donde la app guarda documentos, líneas y aprobaciones. Plan gratuito
de sobra para empezar. Usa una cuenta personal, no una de empresa.

> **Regla:** la contraseña de la base de datos y la cadena de conexión no se pegan nunca en un
> chat, en un commit ni en un archivo del repositorio. Solo en el gestor de contraseñas y en los
> secretos de Codespaces.

## 1. Crear el proyecto

1. Entra en [supabase.com](https://supabase.com) (vale iniciar sesión con tu cuenta de GitHub).
2. **New project**. Si te pide una organización, usa la personal que crea por defecto.
3. Nombre: el que quieras (por ejemplo, `comanda`).
4. **Database password**: pulsa **Generate a password**, cópiala a tu gestor de contraseñas
   antes de continuar (después Supabase no la vuelve a mostrar entera).
5. **Region**: una de la UE (por ejemplo, Central EU - Frankfurt).
6. **Create new project** y espera uno o dos minutos a que termine de prepararse.

## 2. Cargar el esquema

Con el esquema se crean las tablas, las vistas y la seguridad por filas (RLS), que deja las
tablas cerradas a la API pública de Supabase.

1. En el proyecto, abre **SQL Editor** → **New query**.
2. Pega el contenido de `comanda/db/schema.sql` y pulsa **Run**.
   Si ya habías ejecutado una versión anterior del esquema, no la repitas: ejecuta, en este orden,
   las migraciones que te falten de `comanda/db/migraciones/`: `002_credenciales.sql` (token de Drive) y
   `003_metricas_y_tipos.sql` (métricas, presupuestos y archivado) y
   `004_lectura_por_intento.sql` (guarda lo que leyó cada intento, para el acierto por campo) y
   `005_paginas.sql` (documentos de varias páginas) y
   `006_emparejamiento.sql` (productos por línea y enlace a la foto en los precios) y
   `007_alertas_y_ofertas.sql` (alertas de precio guardadas y marca de oferta),
   `008_pedidos.sql` (fichas para calcular pedidos, festivos y existencias confirmadas) y
   `009_mensajes.sql` (mensaje al proveedor, segunda aprobación y cambios de cantidad). Se pueden ejecutar más de
   una vez.
   `python -m comanda.comprobar` te dice cuál falta.
3. No hace falta cargar datos ficticios. Los proveedores reales se crean desde la bandeja la
   primera vez que aparecen.

## 3. Obtener la cadena de conexión

1. Pulsa **Connect** (arriba) y elige la pestaña **Session pooler**.
2. Copia la cadena, con este aspecto (los valores son de ejemplo):
   `postgresql://postgres.xxxxxxxxxxxx:[TU-CONTRASEÑA]@aws-0-eu-central-1.pooler.supabase.com:5432/postgres`
3. Sustituye `[TU-CONTRASEÑA]` por tu contraseña.

Usa el **Session pooler** y no la conexión directa: la directa solo funciona por IPv6, y
Codespaces suele no tenerlo.

## 4. Guardarla como secreto de Codespaces

En GitHub: **Settings → Codespaces → Secrets → New secret**.

- Nombre: `DATABASE_URL`, valor: la cadena del paso anterior.
- Acceso al repositorio: este repositorio.

Crea igualmente `COMANDA_PIN` con el PIN que quieras para la app (6 cifras o más).
Reinicia el Codespace: los secretos solo se cargan al arrancarlo.

Si la contraseña lleva símbolos como `@`, `/`, `:`, `?` o `#`, la app los admite tal cual, pero
herramientas como `psql` no, y `python -m comanda.comprobar` te avisará. Lo más sencillo es restablecer
la contraseña (Project Settings → Database → Reset database password) con solo letras y números y
actualizar el secreto. Si prefieres conservarla, codifica el símbolo en la cadena (`@` es `%40`,
`/` es `%2F`, `#` es `%23`, `?` es `%3F`, `:` es `%3A`).

## 5. Comprobar que todo está bien

En la terminal del Codespace:

```bash
python -m comanda.comprobar
```

Dice, sin mostrar nunca ningún valor, si existen `DATABASE_URL`, `COMANDA_PIN` y
`ANTHROPIC_API_KEY`; si la cadena es del Session pooler (puerto 5432) y la contraseña está
bien escrita; si la conexión funciona; y si el esquema está aplicado y con RLS. Cada fallo trae
la pista para corregirlo. Cuando acabe con «Todo en orden», arranca la app.

### Compartir el resultado sin pegarlo

```bash
python -m comanda.comprobar --guardar
```

Además de mostrar el resultado, guarda un informe en `diagnostico/ultima.txt` y lo sube a la rama
`diagnostico` del repositorio (no toca `main` ni tu rama actual), para que se pueda leer desde el
proyecto sin que pegues nada. El informe solo lleva las líneas ✅, ⚠️ y ❌ con textos fijos: nunca
el host, el usuario, el id del proyecto, el puerto ni ningún valor. Antes de guardarlo el programa
comprueba que no aparezca ninguno de esos datos y, si apareciera, no lo guarda. Si no puede subirlo,
te dice qué pegar: `cat diagnostico/ultima.txt`.

## Datos reales y datos ficticios

La app marca como reales (`es_simulado = false`) los documentos capturados. Esa base es privada y
no pertenece al repositorio: ahí no se sube ni una foto ni un dato de proveedor real.
