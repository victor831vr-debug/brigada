-- Migración 016: pedir precio a otro proveedor, con su correo aprobado, su respuesta y lo que ofrece.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

alter table aprobacion drop constraint if exists aprobacion_tipo_check;
alter table aprobacion add constraint aprobacion_tipo_check
    check (tipo in ('documento', 'pedido', 'correo', 'peticion', 'tarea'));

create table if not exists peticion_precio (
    id                    serial primary key,
    proveedor_id          int not null references proveedor(id),
    alerta_id             int references alerta_precio(id) on delete set null,   -- la subida que la motivó, si la hay
    estado                text not null default 'abierta' check (estado in ('abierta', 'respondida', 'cerrada')),
    motivo                text not null default '',         -- al cerrarla sin respuesta
    creado_en             timestamptz not null default now()
);

create table if not exists peticion_producto (
    peticion_id           int not null references peticion_precio(id) on delete cascade,
    producto_id           int not null references producto(id),
    primary key (peticion_id, producto_id)
);

-- El texto exacto que aprobó una persona: la petición y, si no contestan, sus recordatorios.
create table if not exists peticion_correo (
    id                    serial primary key,
    peticion_id           int not null references peticion_precio(id) on delete cascade,
    tipo                  text not null check (tipo in ('peticion', 'recordatorio')),
    destinatario          text,
    asunto                text not null,
    cuerpo                text not null,
    estado                text not null default 'aprobado' check (estado in ('aprobado', 'enviado', 'anulado')),
    enviado_el            date,
    creado_en             timestamptz not null default now(),
    check (estado <> 'enviado' or enviado_el is not null)
);

create unique index if not exists peticion_correo_por_enviar on peticion_correo (peticion_id) where estado = 'aprobado';

-- Cada respuesta pegada, fotografiada o escrita a mano. `leido` es lo que entendió el modelo; vacío si no se usó.
create table if not exists peticion_respuesta (
    id                    serial primary key,
    peticion_id           int not null references peticion_precio(id) on delete cascade,
    texto                 text not null default '',
    foto_ruta             text,
    leido                 jsonb,
    condiciones           jsonb not null default '[]',      -- pares de tipo y frase copiada
    error                 text not null default '',
    detalle               text not null default '',
    modelo                text not null default '',
    tokens_entrada        int not null default 0,
    tokens_salida         int not null default 0,
    coste_usd             numeric(10,6) not null default 0,
    segundos              numeric(8,2) not null default 0,
    sin_corregir          boolean,                          -- si se guardó tal como se leyó
    confirmada_en         timestamptz,                      -- vacío: nadie la ha confirmado y no cuenta
    creado_en             timestamptz not null default now()
);

create index if not exists peticion_respuesta_idx on peticion_respuesta (creado_en);

-- Lo que ofrece por cada producto, confirmado por una persona, y lo que se pagaba ese día.
create table if not exists oferta_precio (
    peticion_id           int not null,
    producto_id           int not null,
    respuesta_id          int not null references peticion_respuesta(id) on delete cascade,
    disponible            boolean not null,
    precio                numeric(12,4) check (precio > 0),          -- como lo da el proveedor
    unidad                text not null default '',                  -- por qué: kg, caja, bote…
    contenido             numeric(12,4) check (contenido > 0),       -- kg, l o ud que trae esa unidad
    impuesto_pct          numeric(5,2) not null default 0 check (impuesto_pct >= 0),   -- el que llevaba dentro
    impuestos             text not null default 'no_dice' check (impuestos in ('sin', 'con', 'no_dice')),
    precio_base           numeric(12,4) check (precio_base > 0),     -- € por kg, l o ud, sin impuestos
    pagado                numeric(12,4),
    pagado_a              int references proveedor(id),
    creado_en             timestamptz not null default now(),
    primary key (peticion_id, producto_id),
    foreign key (peticion_id, producto_id) references peticion_producto (peticion_id, producto_id) on delete cascade,
    check (not disponible or (precio is not null and contenido is not null and precio_base is not null))
);

-- Ningún correo de estos se marca enviado sin la aprobación de ese mismo texto. Lo enviado no se toca.
create or replace function exigir_peticion_aprobada() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
    if tg_op = 'UPDATE' and old.estado = 'enviado' then
        raise exception 'el correo % ya se envió y no se puede cambiar', old.id;
    end if;
    if new.estado = 'enviado' and not exists (
            select 1 from aprobacion a where a.tipo = 'peticion' and a.entidad_id = new.id and a.estado = 'aprobado'
            and a.decision ->> 'destinatario' is not distinct from new.destinatario
            and a.decision ->> 'asunto' = new.asunto and a.decision ->> 'cuerpo' = new.cuerpo) then
        raise exception 'falta la aprobación del correo %', new.id;
    end if;
    return new;
end $$;

create or replace trigger peticion_correo_aprobado before insert or update on peticion_correo
    for each row execute function exigir_peticion_aprobada();

alter table peticion_precio enable row level security;
alter table peticion_producto enable row level security;
alter table peticion_correo enable row level security;
alter table peticion_respuesta enable row level security;
alter table oferta_precio enable row level security;

commit;
