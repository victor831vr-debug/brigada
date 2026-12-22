-- Migración 013: cuándo se hizo cada revisión de correcciones y cada cuánto se quiere hacer.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

create table if not exists revision (
    id                    serial primary key,
    fecha                 date not null,
    cada_dias             int not null check (cada_dias in (7, 30, 60)),    -- cuándo toca la siguiente
    creado_en             timestamptz not null default now()
);

alter table revision enable row level security;

commit;
