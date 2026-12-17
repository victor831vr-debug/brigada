# Supabase: base de datos de la app de captura

Supabase aloja el Postgres donde la app guarda documentos, líneas y aprobaciones. Plan gratuito
de sobra para empezar. Usa una cuenta personal, no una de empresa.

## 1. Crear el proyecto

1. En [supabase.com](https://supabase.com), crea una cuenta y un proyecto nuevo.
2. Región: una de la UE (por ejemplo, Frankfurt).
3. Elige una contraseña de base de datos larga y guárdala en tu gestor de contraseñas. No la
   escribas en ningún archivo del repositorio.

## 2. Cargar el esquema

Con el esquema se crean las tablas, las vistas y la seguridad por filas (RLS), que deja las
tablas cerradas a la API pública de Supabase.

1. En el proyecto, abre **SQL Editor** → **New query**.
2. Pega el contenido de `comanda/db/schema.sql` y pulsa **Run**.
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

Crea igualmente `COMANDA_PIN` con el PIN que quieras para la app. Reinicia el Codespace.

## Datos reales y datos ficticios

La app marca como reales (`es_simulado = false`) los documentos capturados. Esa base es privada y
no pertenece al repositorio: ahí no se sube ni una foto ni un dato de proveedor real.
