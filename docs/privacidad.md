# Política de privacidad de Comanda

Comanda es una aplicación de uso personal para gestionar las compras de un restaurante. No es un
servicio público ni tiene más usuarios que quien la despliega.

## Qué datos salen del equipo y a dónde

| A quién | Qué recibe | Para qué |
|---|---|---|
| Anthropic (API de Claude) | Las fotos o las páginas del PDF de cada documento que se lee. Si se usa el agente de compras, el texto de la nota y los datos del día: productos, existencias, cantidades, proveedores con sus días de reparto y el nombre de la persona de contacto | Leer el documento y entender la nota |
| El servicio de voz del navegador (Google en Chrome, Apple en Safari, Microsoft en Edge) | La voz, solo mientras se dicta una nota. Si el navegador sabe hacerlo sin salir del equipo, se le pide así | Pasarla a texto |
| Google Drive | Una copia de las fotos, si se conecta | Guardarlas |
| Supabase, o el Postgres que se elija | Los datos leídos, los pedidos, los contactos de los proveedores y el permiso de Drive | Es la base de datos de la aplicación |

En una factura puede haber datos personales, como el nombre, el teléfono o el NIF de un autónomo. Van en la foto.

- **Anthropic:** según [su política](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
  (consultada el 22-12-2026), borra lo que recibe por la API en un máximo de 30 días, salvo que lo marque por un posible
  incumplimiento de sus normas o lo exija la ley. [No lo usa para entrenar](https://platform.claude.com/docs/en/build-with-claude/api-and-data-retention)
  sin un permiso expreso.
- **Modo demo:** no se llama a ningún modelo y no sale ninguna foto hacia Anthropic.
- Los datos no se venden ni se publican.

## Google Drive

- **Qué se pide:** el permiso `drive.file`, que solo permite ver y gestionar los archivos y carpetas que la propia
  aplicación crea en el Drive de esa persona.
- **Qué se hace con ello:** guardar copias de las fotos y moverlas a su carpeta.
- **Dónde se guarda el permiso:** en la base de datos privada de quien despliega la aplicación.
- **Cómo retirarlo:** desde la pantalla Ajustes (Desconectar) o desde
  [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
