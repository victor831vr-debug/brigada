-- Migración 011: las notas que lee el agente, lo que se apunta de ellas y lo que se aprende de los correos.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

-- Cada nota que se pasó al modelo: qué entendió, cuánto costó y qué decidió la persona.
create table if not exists nota_agente (
    id                    serial primary key,
    fecha                 date not null,                    -- el día que se estaba cerrando
    texto                 text not null,
    aclaraciones          jsonb not null default '[]',      -- pares de pregunta y respuesta
    apuntes               jsonb not null default '[]',      -- lo propuesto, confirmado o no
    pregunta              text not null default '',
    respuesta             text not null default '',
    pasos                 jsonb not null default '[]',      -- herramientas usadas y lo que devolvieron
    error                 text not null default '',
    detalle               text not null default '',
    modelo                text not null,
    llamadas              int not null,
    tokens_entrada        int not null,
    tokens_salida         int not null,
    coste_usd             numeric(10,6) not null,
    segundos              numeric(8,2) not null,
    confirmada_en         timestamptz,                      -- vacío: nadie la ha confirmado y no cambia nada
    creado_en             timestamptz not null default now()
);

create index if not exists nota_agente_idx on nota_agente (creado_en);

-- Lo confirmado que no es una existencia (esas van a existencia_confirmada). Guarda la frase de la que sale.
create table if not exists apunte (
    id                    serial primary key,
    nota_id               int not null references nota_agente(id),
    tipo                  text not null check (tipo in ('sin_reparto', 'gente', 'cerrado', 'no_pedir', 'nota')),
    frase                 text not null,
    proveedor_id          int references proveedor(id),
    producto_id           int references producto(id),
    fecha                 date not null,                    -- el día que cambia o la entrega a la que afecta
    porcentaje            numeric(6,1),
    personas              int,
    texto                 text not null default '',
    quitado_en            timestamptz,
    check (tipo not in ('sin_reparto', 'nota') or proveedor_id is not null),
    check (tipo <> 'no_pedir' or producto_id is not null),
    check (tipo <> 'gente' or porcentaje is not null)
);

create index if not exists apunte_idx on apunte (fecha) where quitado_en is null;

-- El texto que va siempre después del pedido, y el último correo por el que ya se preguntó.
alter table proveedor add column if not exists texto_fijo text not null default '';
alter table proveedor add column if not exists textos_vistos int not null default 0;

alter table nota_agente enable row level security;
alter table apunte enable row level security;

commit;
