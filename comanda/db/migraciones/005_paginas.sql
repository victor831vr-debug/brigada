-- Migración 005: documentos de varias páginas. La página 1 sigue en documento_compra (foto_ruta, foto_drive_id);
-- las páginas 2 en adelante van aquí. Se puede ejecutar más de una vez.

begin;
create table if not exists documento_pagina (
    documento_id          int not null references documento_compra(id) on delete cascade,
    orden                 int not null check (orden >= 2),   -- 2, 3...; la página 1 es la del documento
    foto_ruta             text,
    foto_drive_id         text,
    primary key (documento_id, orden)
);
alter table documento_pagina enable row level security;
commit;
