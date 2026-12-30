-- Migración 019: varias notas en un mismo día del calendario.
-- Se puede ejecutar más de una vez. Solo crea una tabla: no toca ningún dato.

begin;

create table if not exists dia_nota (
    id                    serial primary key,
    fecha                 date not null,
    texto                 text not null,
    creado_en             timestamptz not null default now()
);
create index if not exists dia_nota_fecha on dia_nota (fecha);
alter table dia_nota enable row level security;     -- como el resto: cerrada a la API REST de Supabase

commit;
