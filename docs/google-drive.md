# Google Drive: copia automática de las fotos

La app copia cada foto a tu Google Drive, en `Comanda/entrada/AAAA-MM/`. Al aprobar el documento,
la foto pasa a `Comanda/<Proveedor>/AAAA-MM/` con el nombre `F_<número>.jpg` o `A_<número>.jpg`.

**Permiso y privacidad.** La app pide solo `drive.file`: ve únicamente lo que ella misma crea, nunca
el resto de tu Drive. Usa tu cuenta personal de Google, no una de empresa.

**Cómo se autoriza.** Desde la propia app, en la pantalla **Ajustes**, con el flujo de «dispositivo»:
la app muestra un enlace y un código, tú autorizas en la página de Google y la app recoge el
permiso. No hace falta terminal. El permiso (un *refresh token*) queda en la tabla privada
`credencial_externa` de tu base de datos, nunca en el repositorio.

> No pegues nunca el *client secret* ni ningún token en un chat, un commit o un archivo del
> repositorio. Solo en los secretos de Codespaces.

## 1. Proyecto de Google Cloud

1. Entra en [console.cloud.google.com](https://console.cloud.google.com) con tu cuenta personal.
2. Selector de proyectos → **Proyecto nuevo** → nombre `comanda` → **Crear**.
3. **APIs y servicios → Biblioteca** → busca **Google Drive API** → **Habilitar**.

## 2. Pantalla de consentimiento

1. Menú → **Google Auth Platform** → **Comenzar** (o «Get started»).
2. Nombre de la aplicación: `Comanda`. Correo de asistencia: el tuyo. Siguiente.
3. Público: **Externo**. Siguiente. Correo de contacto: el tuyo. Acepta la política de datos y **Crear**.
4. **Acceso a los datos → Añadir o quitar permisos** → busca `drive.file`
   (`.../auth/drive.file`, «Ver, editar, crear y eliminar solo los archivos específicos de Google
   Drive que uses con esta aplicación») → **Actualizar** → **Guardar**.
5. **Público → Usuarios de prueba → Add users** → añade **tu propio correo de Google** → **Guardar**.

## 3. Cliente OAuth

1. **Google Auth Platform → Clientes → Crear cliente**.
2. Tipo de aplicación: **Televisores y dispositivos de entrada limitada** (*TVs and Limited Input
   devices*). Es obligatorio ese tipo: con otro, la app no puede usar el flujo de dispositivo.
3. Nombre: `Comanda` → **Crear**. Copia el **ID de cliente** y el **Secreto del cliente**.

## 4. Secretos de Codespaces

En GitHub: **Settings → Codespaces → Secrets → New secret**, con acceso a este repositorio:

- `GOOGLE_CLIENT_ID`: el ID de cliente.
- `GOOGLE_CLIENT_SECRET`: el secreto del cliente.

Reinicia el Codespace. Si tu base de datos ya tenía el esquema de la captura, ejecuta una vez en el
SQL Editor de Supabase el contenido de `comanda/db/migraciones/002_credenciales.sql` (crea la tabla
del token) y después `003_metricas_y_tipos.sql`.

## 5. Conectar desde la app

1. Abre la app → **Ajustes** → **Conectar con Google**.
2. Abre el enlace que aparece (en el móvil vale), escribe el código y elige tu cuenta.
3. Google avisará de que **la aplicación no está verificada**. Es la tuya y solo pide `drive.file`:
   **Avanzado → Ir a Comanda (no seguro)** → **Continuar**.
4. Vuelve a la app: se actualiza sola y pone **Drive conectado**.

`python -m comanda.comprobar` incluye una sección «Google Drive» que lo comprueba.

## Si la conexión caduca a los 7 días

Con la pantalla de consentimiento en estado **Prueba**, Google hace caducar el permiso a los 7 días.
La app lo detecta, deja de subir fotos a Drive (siguen guardándose en local y entrando en la
bandeja) y avisa en **Capturar**. Se arregla con **Ajustes → Reconectar**: un minuto desde el móvil.

Para que no caduque, en **Google Auth Platform → Público** pulsa **Publicar aplicación** (estado
«En producción»). `drive.file` no es un permiso sensible, así que no hace falta pasar la verificación
de Google. Puede que te pida en **Branding** una página de inicio y una política de privacidad: puedes
usar las del repositorio (`README.md` y `docs/privacidad.md`, con su URL de GitHub). Hay usuarios que
reportan que el botón sigue desactivado en proyectos personales; si te pasa, deja la aplicación en
Prueba y reconecta cada semana.

## Si algo falla

| Síntoma | Causa probable |
|---|---|
| «Google rechazó la solicitud (invalid_client)» | El cliente no es de tipo «TVs y dispositivos de entrada limitada», o el ID o el secreto están mal copiados |
| «access_denied» al autorizar | Tu correo no está en **Usuarios de prueba** |
| Aviso de que Google ya no acepta el permiso | Han pasado 7 días en modo Prueba: **Ajustes → Reconectar** |
| Las fotos no llegan a Drive pero la app funciona | Mira el aviso de **Capturar**; en **Bandeja** hay un botón «Subir a Google Drive» para reintentar |
