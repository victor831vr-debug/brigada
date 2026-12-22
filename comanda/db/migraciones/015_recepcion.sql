-- Migración 015: qué llegó de cada pedido, si el proveedor viene otro día y qué pedido urgente repone a otro.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

alter table pedido add column if not exists llega_el date;
alter table pedido add column if not exists repone_a int references pedido(id);

create table if not exists recepcion (
    pedido_linea_id       int primary key references pedido_linea(id) on delete cascade,
    cantidad              numeric(12,3) not null check (cantidad >= 0),    -- en formatos, como en el pedido
    fecha                 date not null,                                   -- el día en que se contestó
    creado_en             timestamptz not null default now()
);

alter table recepcion enable row level security;

-- Los documentos aprobados que corresponden a cada pedido: del mismo proveedor y del mismo día, o de uno antes o
-- después si ese día no tenía otro pedido suyo. La factura de todo un mes no vale.
create or replace view pedido_documento with (security_invoker = true) as
select pe.id as pedido_id, d.id as documento_id
from pedido pe
join proveedor pr on pr.id = pe.proveedor_id
join documento_compra d on d.proveedor_id = pe.proveedor_id and d.estado = 'validado'
    and (d.tipo = 'A' or not pr.factura_mensual)
    and abs(d.fecha - coalesce(pe.llega_el, pe.fecha_entrega_prevista)) <= 1
where pe.estado in ('correo_aprobado', 'enviado')
    and (d.fecha = coalesce(pe.llega_el, pe.fecha_entrega_prevista) or not exists (
        select 1 from pedido o where o.proveedor_id = pe.proveedor_id and o.id <> pe.id
        and o.estado in ('correo_aprobado', 'enviado')
        and coalesce(o.llega_el, o.fecha_entrega_prevista) = d.fecha));

commit;
