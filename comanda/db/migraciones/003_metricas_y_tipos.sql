-- Migración 003: presupuestos y otros documentos, estado «archivado» y tabla de intentos de lectura.
-- Para bases con el esquema anterior. Se puede ejecutar más de una vez.

begin;

-- Tipos P (presupuesto) y O (otro), y estado «archivado».
alter table documento_compra drop constraint if exists documento_compra_tipo_check;
alter table documento_compra add constraint documento_compra_tipo_check
    check (tipo in ('F', 'A', 'P', 'O'));

alter table documento_compra drop constraint if exists documento_compra_estado_check;
alter table documento_compra add constraint documento_compra_estado_check
    check (estado in ('pendiente', 'validado', 'rechazado', 'archivado'));

-- Solo facturas y albaranes pueden validarse (entrar en precios y costes).
alter table documento_compra drop constraint if exists documento_validado_completo;
alter table documento_compra add constraint documento_validado_completo check (
    estado <> 'validado'
    or (tipo in ('F', 'A') and proveedor_id is not null and numero is not null and fecha is not null)
);

-- Intentos de lectura.
create table if not exists lectura_intento (
    id                    serial primary key,
    documento_id          int not null references documento_compra(id) on delete cascade,
    creado_en             timestamptz not null default now(),
    modelo                text not null,
    clave                 text not null,
    es_relectura          boolean not null default false,
    segundos              numeric(8,2) not null default 0,
    tokens_entrada        int not null default 0,
    tokens_salida         int not null default 0,
    coste_usd             numeric(10,6) not null default 0,
    resultado             text not null check (resultado in ('leida', 'fallo')),
    error                 text,
    tipo_detectado        char(1)
);

create index if not exists lectura_intento_fecha_idx on lectura_intento (creado_en);
create index if not exists lectura_intento_doc_idx on lectura_intento (documento_id);
alter table lectura_intento enable row level security;

-- Recoge los intentos que la versión anterior guardaba dentro de documento_compra.lectura.
insert into lectura_intento (documento_id, creado_en, modelo, clave, es_relectura, segundos,
                             tokens_entrada, tokens_salida, coste_usd, resultado, error, tipo_detectado)
select d.id, d.creado_en, i.elem->>'modelo', coalesce(i.elem->>'clave', 'haiku'), i.n > 1,
       coalesce((i.elem->>'segundos')::numeric, 0), coalesce((i.elem->>'tokens_entrada')::int, 0),
       coalesce((i.elem->>'tokens_salida')::int, 0), coalesce((i.elem->>'coste_usd')::numeric, 0),
       case when i.elem->>'error' is null then 'leida' else 'fallo' end, i.elem->>'error', d.tipo
from documento_compra d
cross join lateral jsonb_array_elements(d.lectura->'intentos') with ordinality as i(elem, n)
where jsonb_typeof(d.lectura->'intentos') = 'array'
  and not exists (select 1 from lectura_intento li where li.documento_id = d.id);

commit;
