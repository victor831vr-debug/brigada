-- Migración 008: agente de compras. Ficha de producto, calendario, existencias confirmadas y pedidos.
-- Se puede ejecutar más de una vez.

begin;

-- Lo que hace falta saber de cada producto para calcular su pedido. En unidad base (kg, l o ud).
alter table producto add column if not exists vida_util_dias int check (vida_util_dias > 0);
alter table producto add column if not exists maximo_almacen numeric(12,3) check (maximo_almacen > 0);
alter table producto add column if not exists consumo_semana numeric(12,3) check (consumo_semana >= 0);
alter table producto add column if not exists coste_de_faltar numeric(12,4) check (coste_de_faltar >= 0);

create table if not exists dia_especial (
    fecha                 date primary key,
    tipo                  text not null check (tipo in ('festivo', 'cerrado', 'especial')),
    nombre                text not null,
    extra_pct             numeric(6,1) not null default 0   -- cuánto más se espera que un día así
);

-- Lo que una persona dijo que había al cerrar un día, y lo que se estimaba en ese momento.
create table if not exists existencia_confirmada (
    id                    serial primary key,
    producto_id           int not null references producto(id),
    fecha                 date not null,
    cantidad              numeric(12,3) not null check (cantidad >= 0),
    estimada              numeric(12,3),
    origen                text not null check (origen in ('conteo', 'correccion', 'queda_poco')),
    creado_en             timestamptz not null default now()
);

create index if not exists existencia_confirmada_idx on existencia_confirmada (producto_id, fecha);

alter table pedido_linea add column if not exists producto_proveedor_id int references producto_proveedor(id);
alter table pedido_linea add column if not exists cantidad_propuesta numeric(12,3);
alter table pedido_linea add column if not exists motivo text;

-- Un solo pedido vivo por proveedor y entrega: pulsar dos veces no crea dos.
create unique index if not exists pedido_vivo_unico on pedido (proveedor_id, fecha_entrega_prevista)
    where estado <> 'cancelado';

alter table dia_especial enable row level security;
alter table existencia_confirmada enable row level security;

commit;
