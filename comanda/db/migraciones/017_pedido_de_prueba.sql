-- Migración 017: el pedido pequeño de prueba a otro proveedor y lo que se decide al probarlo.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

alter table peticion_correo drop constraint if exists peticion_correo_tipo_check;
alter table peticion_correo add constraint peticion_correo_tipo_check
    check (tipo in ('peticion', 'recordatorio', 'prueba'));

-- Lo que se pide para probar, tal como lo ofreció, y lo que se decide después de cada producto.
create table if not exists prueba_producto (
    correo_id             int not null references peticion_correo(id) on delete cascade,
    producto_id           int not null references producto(id),
    cantidad              int not null check (cantidad > 0),             -- en la unidad que vende el proveedor
    unidad                text not null default '',
    contenido             numeric(12,4) not null check (contenido > 0),  -- kg, l o ud que trae esa unidad
    precio                numeric(12,4) not null check (precio > 0),
    decision              text check (decision in ('si', 'no', 'no_llego')),
    nota                  text not null default '',
    decidido_en           timestamptz,
    primary key (correo_id, producto_id),
    check ((decision is null) = (decidido_en is null))
);

-- Cómo va cada producto con cada proveedor al que se le ha pedido una prueba: la última que cuenta. Sin decisión
-- todavía se está probando. Mientras no sea un sí, comprarle no lo convierte en el proveedor habitual.
create or replace view proveedor_a_prueba with (security_invoker = true) as
select distinct on (x.producto_id, p.proveedor_id)
    x.producto_id, p.proveedor_id, x.decision, x.nota, x.decidido_en
from prueba_producto x
join peticion_correo c on c.id = x.correo_id and c.estado <> 'anulado'
join peticion_precio p on p.id = c.peticion_id
where x.decision is distinct from 'no_llego'
order by x.producto_id, p.proveedor_id, x.correo_id desc;

alter table prueba_producto enable row level security;

commit;
