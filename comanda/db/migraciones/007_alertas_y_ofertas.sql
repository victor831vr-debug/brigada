-- Migración 007: alertas de precio guardadas y marca de oferta o prueba por línea.
-- Se puede ejecutar más de una vez.

begin;

alter table linea add column if not exists es_oferta boolean not null default false;

create or replace view precio_compra as
select
    l.producto_id,
    d.proveedor_id,
    d.fecha,
    d.tipo,
    d.id as documento_id,
    round(l.precio_unitario * (1 - l.descuento_pct / 100) / pp.factor_a_base, 4)
        as precio_unidad_base,
    d.numero,
    d.foto_drive_id,
    case when d.foto_drive_id is not null
         then 'https://drive.google.com/file/d/' || d.foto_drive_id || '/view' end as foto_url,
    l.orden as linea_orden,
    l.es_oferta
from linea l
join documento_compra d on d.id = l.documento_id
join producto_proveedor pp
  on pp.proveedor_id = d.proveedor_id and pp.nombre_en_documento = l.descripcion_original
where d.estado = 'validado'
  and l.precio_unitario is not null
  and l.producto_id is not null
  and (d.tipo = 'A'
       or not exists (select 1 from documento_compra a where a.factura_id = d.id));

alter view precio_compra set (security_invoker = true);

create table if not exists alerta_precio (
    id                    serial primary key,
    documento_id          int not null references documento_compra(id) on delete cascade,
    linea_orden           int not null,
    producto_id           int not null references producto(id),
    proveedor_id          int not null references proveedor(id),
    fecha                 date not null,
    nivel                 text not null check (nivel in ('info', 'aviso', 'critico', 'sospechoso')),
    reglas                text not null,                    -- R1, R2, R3 o R4, separadas por «+»
    precio_nuevo          numeric(12,4) not null,           -- € por unidad base, sin IVA
    precio_ref            numeric(12,4) not null,
    variacion_pct         numeric(8,2) not null,
    mensaje               text not null,
    desde_oferta          boolean not null default false,
    otro_proveedor_id     int references proveedor(id),
    estado                text not null default 'pendiente' check (estado in ('pendiente', 'vista', 'descartada')),
    motivo                text,                             -- al descartar
    creado_en             timestamptz not null default now(),
    unique (documento_id, linea_orden, reglas)
);

create index if not exists alerta_precio_estado_idx on alerta_precio (estado, fecha desc);

alter table alerta_precio enable row level security;

commit;
