-- Migración 012: cada línea guarda cuántos kg, l o unidades traía su formato el día de la compra.
-- Se puede ejecutar más de una vez. No borra nada: rellena las líneas que ya tienen producto con el factor
-- que hay guardado ahora para ese texto y ese proveedor.

begin;

alter table linea add column if not exists factor_a_base numeric(12,4) check (factor_a_base > 0);

update linea l set factor_a_base = pp.factor_a_base
from documento_compra d, producto_proveedor pp
where d.id = l.documento_id and pp.proveedor_id = d.proveedor_id
  and pp.nombre_en_documento = l.descripcion_original
  and l.producto_id is not null and l.factor_a_base is null;

-- Una línea de factura deja de contar solo si un albarán enlazado ya trae el precio de ese producto.
create or replace view precio_compra as
select
    l.producto_id,
    d.proveedor_id,
    d.fecha,
    d.tipo,
    d.id as documento_id,
    round(l.precio_unitario * (1 - l.descuento_pct / 100) / l.factor_a_base, 4)
        as precio_unidad_base,
    d.numero,
    d.foto_drive_id,
    case when d.foto_drive_id is not null
         then 'https://drive.google.com/file/d/' || d.foto_drive_id || '/view' end as foto_url,
    l.orden as linea_orden,
    l.es_oferta
from linea l
join documento_compra d on d.id = l.documento_id
where d.estado = 'validado'
  and l.producto_id is not null
  and l.factor_a_base is not null
  and l.cantidad > 0
  and round(l.precio_unitario * (1 - l.descuento_pct / 100) / l.factor_a_base, 4) > 0
  and (d.tipo = 'A'
       or not exists (select 1 from documento_compra a join linea la on la.documento_id = a.id
                      where a.factura_id = d.id and a.estado = 'validado'
                        and la.producto_id = l.producto_id and la.precio_unitario is not null));

alter view precio_compra set (security_invoker = true);

commit;
