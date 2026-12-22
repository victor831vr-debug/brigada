-- Migración 006: emparejamiento de líneas con productos y enlace a la foto original en los precios.
-- Se puede ejecutar más de una vez.

begin;

alter table producto_proveedor add column if not exists confirmaciones int not null default 0;
alter table producto_proveedor add column if not exists formato text;
alter table linea add column if not exists emparejado_por text
    check (emparejado_por in ('alias', 'texto', 'similitud', 'persona'));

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
         then 'https://drive.google.com/file/d/' || d.foto_drive_id || '/view' end as foto_url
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

commit;
