-- Migración 018: un pedido y su albarán o su factura no cuentan dos veces aunque sus fechas se separen varios días.
-- Se puede ejecutar más de una vez. Cambia una vista y añade un índice: no toca ningún dato.

begin;

create index if not exists pedido_linea_pedido on pedido_linea (pedido_id);

-- Los documentos aprobados que corresponden a cada pedido. La factura de todo un mes no vale, y un abono tampoco: resta
-- lo devuelto, pero no dice que el pedido llegara. Se mira por orden:
-- 1. El del mismo día, o el de uno antes o después si ese día no tenía otro pedido suyo.
-- 2. Si el pedido no tiene ninguno, los de los siete días siguientes que traigan al menos la mitad de los productos,
--    mientras no haya un pedido posterior al que le correspondan mejor.
-- 3. Si tampoco, el de hasta tres días antes, posterior al día en que se pidió, que no sea de otro pedido y traiga
--    todo lo pedido.
create or replace view pedido_documento with (security_invoker = true) as
with vivo as materialized (
    select id, proveedor_id, fecha as pedido_el, coalesce(llega_el, fecha_entrega_prevista) as fecha
    from pedido where estado in ('correo_aprobado', 'enviado')
), documento as materialized (
    select d.id, d.proveedor_id, d.fecha
    from documento_compra d join proveedor pr on pr.id = d.proveedor_id
    left join (select documento_id, max(cantidad) as mayor from linea group by documento_id) l on l.documento_id = d.id
    where d.estado = 'validado' and (d.tipo = 'A' or not pr.factura_mensual) and coalesce(l.mayor, 0) >= 0
), posible as materialized (
    select v.id as pedido_id, d.id as documento_id, d.proveedor_id, v.pedido_el, v.fecha as tocaba, d.fecha
    from vivo v join documento d on d.proveedor_id = v.proveedor_id
        and d.fecha between v.fecha - 3 and v.fecha + 7
), cerca as materialized (
    select pedido_id, documento_id from posible x
    where abs(fecha - tocaba) <= 1 and (fecha = tocaba or not exists (
        select 1 from vivo o where o.proveedor_id = x.proveedor_id and o.id <> x.pedido_id and o.fecha = x.fecha))
), despues as materialized (
    select pedido_id, documento_id from posible x
    where fecha - tocaba >= 2
        and not exists (select 1 from cerca c where c.pedido_id = x.pedido_id)
        and not exists (select 1 from vivo o where o.proveedor_id = x.proveedor_id
                        and o.fecha > x.tocaba and o.fecha <= x.fecha + 1)
        and (select count(*) > 0 and 2 * count(*) filter (where exists (
                 select 1 from linea l
                 where l.documento_id = x.documento_id and l.producto_id = p.producto_id and l.cantidad > 0)) >= count(*)
             from pedido_linea p where p.pedido_id = x.pedido_id)
)
select pedido_id, documento_id from cerca
union all
select pedido_id, documento_id from despues
union all
select pedido_id, documento_id from posible x
where tocaba - fecha >= 2 and fecha > pedido_el
    and not exists (select 1 from cerca c where c.pedido_id = x.pedido_id or c.documento_id = x.documento_id)
    and not exists (select 1 from despues c where c.pedido_id = x.pedido_id or c.documento_id = x.documento_id)
    and not exists (
        select 1 from pedido_linea p join producto_proveedor pp on pp.id = p.producto_proveedor_id
        left join pedido_decision e on e.pedido_id = p.pedido_id and e.producto_id = p.producto_id
        where p.pedido_id = x.pedido_id and p.cantidad * coalesce(e.formato, pp.factor_a_base) * 0.9 > (
            select coalesce(sum(l.cantidad * l.factor_a_base), 0) from linea l
            where l.documento_id = x.documento_id and l.producto_id = p.producto_id));

commit;
