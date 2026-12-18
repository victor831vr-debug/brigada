-- Migración 002: tabla del token de Google Drive.
-- Para bases que ya tienen el esquema de la captura (PR de la app) y no esta tabla.
-- Se puede ejecutar más de una vez.

create table if not exists credencial_externa (
    servicio              text primary key,
    refresh_token         text not null,
    actualizado_en        timestamptz not null default now()
);

alter table credencial_externa enable row level security;
