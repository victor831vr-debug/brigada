-- Migración 009: mensaje al proveedor con segunda aprobación, y lo que se aprende de cada cambio.
-- Se puede ejecutar más de una vez.

begin;

-- El texto exacto que aprobó una persona. Se marca enviado una sola vez.
create table if not exists mensaje (
    id                    serial primary key,
    pedido_id             int not null references pedido(id),
    destinatario          text,                             -- el de la ficha del proveedor en ese momento
    asunto                text not null,
    cuerpo                text not null,
    nota                  text not null default '',         -- lo único que escribe la persona
    canal                 text not null check (canal in ('simulado', 'manual')),
    estado                text not null default 'aprobado' check (estado in ('aprobado', 'enviado', 'anulado')),
    creado_en             timestamptz not null default now(),
    enviado_en            timestamptz
);

create unique index if not exists mensaje_vivo_unico on mensaje (pedido_id) where estado <> 'anulado';

-- Cada línea de un pedido aprobado: lo propuesto y lo decidido, en formatos de compra.
create table if not exists pedido_decision (
    id                    serial primary key,
    pedido_id             int not null references pedido(id) on delete cascade,
    producto_id           int not null references producto(id),
    propuesta             int not null check (propuesta >= 0),
    decidida              int not null check (decidida >= 0),
    formato               numeric(12,3) not null check (formato > 0),        -- unidad base que trae cada formato
    al_llegar             numeric(12,3) not null check (al_llegar >= 0),     -- lo que se creía que quedaría
    motivo                text check (motivo in ('costumbre', 'puntual', 'existencia'))
);

create index if not exists pedido_decision_idx on pedido_decision (producto_id, id);

-- Lo que contestó la persona cuando se le propuso ajustar un producto. Vale el último factor.
create table if not exists ajuste_producto (
    id                    serial primary key,
    producto_id           int not null references producto(id),
    factor                numeric(4,2) not null check (factor between 0.70 and 1.30),
    respuesta             text not null check (respuesta in ('se_acabo', 'se_tiro', 'otra', 'quitado')),
    hasta_decision        int not null default 0,           -- los cambios anteriores ya no cuentan
    creado_en             timestamptz not null default now()
);

create index if not exists ajuste_producto_idx on ajuste_producto (producto_id, id);

-- Resumen de lo que se pide. Si cambia una línea, cambia la huella y las aprobaciones dejan de valer.
create or replace function huella_pedido(p int) returns text
language sql stable set search_path = public, pg_temp as $$
    select md5(pe.proveedor_id || '|' || coalesce(pe.fecha_entrega_prevista::text, '') || '|' || coalesce(
        (select string_agg(l.producto_id || ':' || trim_scale(l.cantidad) || ':' || l.unidad_compra, ',' order by l.id)
         from pedido_linea l where l.pedido_id = pe.id), ''))
    from pedido pe where pe.id = p
$$;

-- Ningún mensaje se marca enviado sin las dos aprobaciones de ese mismo contenido. Lo enviado no se toca.
create or replace function exigir_dos_aprobaciones() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
    if tg_op = 'UPDATE' and old.estado = 'enviado' then
        raise exception 'el mensaje % ya se envió y no se puede cambiar', old.id;
    end if;
    if new.estado = 'enviado' then
        if not exists (select 1 from aprobacion a where a.tipo = 'pedido' and a.entidad_id = new.pedido_id
                       and a.estado in ('aprobado', 'editado') and not (a.decision ? 'anulada')
                       and a.decision ->> 'huella' = huella_pedido(new.pedido_id)) then
            raise exception 'falta la primera aprobación del pedido %', new.pedido_id;
        end if;
        if not exists (select 1 from aprobacion a where a.tipo = 'correo' and a.entidad_id = new.id
                       and a.estado = 'aprobado' and not (a.decision ? 'anulada')
                       and a.decision ->> 'huella' = huella_pedido(new.pedido_id)
                       and a.decision ->> 'destinatario' is not distinct from new.destinatario
                       and a.decision ->> 'asunto' = new.asunto
                       and a.decision ->> 'cuerpo' = new.cuerpo) then
            raise exception 'falta la segunda aprobación del mensaje %', new.id;
        end if;
    end if;
    return new;
end $$;

create or replace trigger mensaje_dos_aprobaciones before insert or update on mensaje
    for each row execute function exigir_dos_aprobaciones();

create or replace function exigir_mensaje_enviado() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
    if new.estado = 'enviado' and not exists (
            select 1 from mensaje m where m.pedido_id = new.id and m.estado = 'enviado') then
        raise exception 'el pedido % no tiene ningún mensaje enviado', new.id;
    end if;
    return new;
end $$;

create or replace trigger pedido_enviado_con_mensaje before insert or update of estado on pedido
    for each row execute function exigir_mensaje_enviado();

alter table mensaje enable row level security;
alter table pedido_decision enable row level security;
alter table ajuste_producto enable row level security;

commit;
