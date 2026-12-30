-- Comanda: esquema base (fase 0)
-- Postgres 15+ (Supabase). Todos los importes en euros.
-- Unidades base de producto: 'kg', 'l' o 'ud'. Las recetas usan g, ml o ud.

begin;

-- ---------------------------------------------------------------------------
-- Maestros
-- ---------------------------------------------------------------------------

create table proveedor (
    id                    serial primary key,
    nombre                text not null unique,
    cif                   text,
    email_pedidos         text,
    contacto              text not null default '',        -- a quién se saluda; vacío: al nombre del proveedor
    saludo                text not null default '',        -- vacío: «Hola, …»
    despedida             text not null default '',        -- vacía: la general
    texto_fijo            text not null default '',        -- va siempre después del pedido
    textos_vistos         int not null default 0,          -- último correo por el que ya se preguntó
    dias_reparto          text[] not null default '{}',   -- p. ej. {lunes,jueves}
    pedido_minimo         numeric(10,2) not null default 0,
    dias_pago             int not null default 30,          -- vencimiento desde fecha de factura
    factura_mensual       boolean not null default false,   -- entrega albaranes y factura a mes vencido
    es_simulado           boolean not null default true,
    creado_en             timestamptz not null default now()
);

create table producto (
    id                    serial primary key,
    nombre                text not null unique,
    categoria             text not null,
    unidad_base           text not null check (unidad_base in ('kg', 'l', 'ud')),
    stock_minimo          numeric(12,3) not null default 0, -- en unidad base
    alergenos             text[] not null default '{}',
    -- Ficha para calcular el pedido, en unidad base. Vacío = sin rellenar todavía.
    vida_util_dias        int check (vida_util_dias > 0),
    maximo_almacen        numeric(12,3) check (maximo_almacen > 0),
    consumo_semana        numeric(12,3) check (consumo_semana >= 0),
    coste_de_faltar       numeric(12,4) check (coste_de_faltar >= 0),   -- € de margen perdido por unidad que falta
    peso_pieza            numeric(8,3) check (peso_pieza > 0)           -- kg de una pieza, si se compra por kg
);

-- Cómo llama cada proveedor a cada producto y cómo se convierte a unidad base.
-- Ejemplo: "Huevo L docena" -> producto huevo (ud), factor 12.
create table producto_proveedor (
    id                    serial primary key,
    producto_id           int not null references producto(id),
    proveedor_id          int not null references proveedor(id),
    nombre_en_documento   text not null,
    codigo_proveedor      text,
    unidad_compra         text not null,                    -- kg, caja, docena, l, ud...
    factor_a_base         numeric(12,4) not null check (factor_a_base > 0),
    confirmaciones        int not null default 0,           -- veces que una persona lo confirmó sin cambios
    formato               text,                             -- texto del formato, p. ej. «caja 6×1 l»
    unique (proveedor_id, nombre_en_documento)
);

-- ---------------------------------------------------------------------------
-- Pedidos (fase 2: agente de compras). Va antes de los documentos porque
-- el albarán se enlaza al pedido que lo originó.
-- ---------------------------------------------------------------------------

create table pedido (
    id                    serial primary key,
    proveedor_id          int not null references proveedor(id),
    fecha                 date not null,
    fecha_entrega_prevista date,
    estado                text not null default 'propuesto'
                          check (estado in ('propuesto', 'aprobado', 'correo_aprobado',
                                            'enviado', 'recibido', 'cancelado')),
    importe_estimado      numeric(12,2),
    explicacion           text,                             -- por qué este proveedor y cantidad
    llega_el              date,                             -- si el proveedor avisa de que viene otro día
    repone_a              int references pedido(id),        -- el que no llegó entero, si este es urgente
    es_simulado           boolean not null default true,
    creado_en             timestamptz not null default now()
);

create table pedido_linea (
    id                    serial primary key,
    pedido_id             int not null references pedido(id) on delete cascade,
    producto_id           int not null references producto(id),
    cantidad              numeric(12,3) not null check (cantidad > 0),
    unidad_compra         text not null,
    precio_estimado       numeric(12,4),
    producto_proveedor_id int references producto_proveedor(id),
    cantidad_propuesta    numeric(12,3),                    -- lo que salió del cálculo, antes de que nadie lo tocara
    motivo                text
);
create index if not exists pedido_linea_pedido on pedido_linea (pedido_id);

-- Lo que llegó de cada línea, según una persona. Sin fila, se cuenta con que llegó entera.
create table recepcion (
    pedido_linea_id       int primary key references pedido_linea(id) on delete cascade,
    cantidad              numeric(12,3) not null check (cantidad >= 0),    -- en formatos, como en el pedido
    fecha                 date not null,                                   -- el día en que se contestó
    creado_en             timestamptz not null default now()
);

-- Un solo pedido vivo por proveedor y entrega: pulsar dos veces no crea dos.
create unique index pedido_vivo_unico on pedido (proveedor_id, fecha_entrega_prevista)
    where estado <> 'cancelado';

create table dia_especial (
    fecha                 date primary key,
    tipo                  text not null check (tipo in ('festivo', 'cerrado', 'especial')),
    nombre                text not null,
    extra_pct             numeric(6,1) not null default 0   -- cuánto más se espera que un día así
);

-- Apuntes libres de un día del calendario: puede haber varios. No entran en ningún cálculo.
create table dia_nota (
    id                    serial primary key,
    fecha                 date not null,
    texto                 text not null,
    creado_en             timestamptz not null default now()
);
create index dia_nota_fecha on dia_nota (fecha);

-- Lo que una persona dijo que había al cerrar un día, y lo que se estimaba en ese momento.
create table existencia_confirmada (
    id                    serial primary key,
    producto_id           int not null references producto(id),
    fecha                 date not null,
    cantidad              numeric(12,3) not null check (cantidad >= 0),
    estimada              numeric(12,3),
    origen                text not null check (origen in ('conteo', 'correccion', 'queda_poco')),
    creado_en             timestamptz not null default now()
);

create index existencia_confirmada_idx on existencia_confirmada (producto_id, fecha);

-- ---------------------------------------------------------------------------
-- Documentos de compra: facturas (F) y albaranes (A) en una sola tabla.
-- Un albarán apunta a la factura que lo agrupa (factura a mes vencido).
-- ---------------------------------------------------------------------------

create table documento_compra (
    id                    serial primary key,
    -- Mientras el documento está pendiente de revisión, tipo, proveedor, número y
    -- fecha pueden faltar (lectura fallida o proveedor desconocido). Al validarlo
    -- son obligatorios (ver documento_validado_completo).
    -- F factura, A albarán, P presupuesto, O otro. Solo F y A pueden validarse: P y O
    -- nunca llegan a las vistas de precios ni de costes.
    tipo                  char(1) check (tipo in ('F', 'A', 'P', 'O')),
    proveedor_id          int references proveedor(id),
    numero                text,
    fecha                 date,
    fecha_vencimiento     date,                             -- solo facturas
    base_imponible        numeric(12,2),                    -- puede faltar en albaranes sin valorar
    total_iva             numeric(12,2),
    total                 numeric(12,2),
    factura_id            int references documento_compra(id),
    pedido_id             int references pedido(id),
    estado                text not null default 'pendiente'
                          check (estado in ('pendiente', 'validado', 'rechazado', 'archivado')),
    -- Cómo entró: foto hecha con la app, PDF recibido por correo (más adelante) o tecleado.
    origen                text not null default 'foto' check (origen in ('foto', 'email', 'manual')),
    correo_id             text,                             -- id del mensaje, si origen = 'email'
    proveedor_leido       text,                             -- nombre y CIF tal como los leyó la IA,
    cif_leido             text,                             --   por si el proveedor aún no existe
    foto_ruta             text,                             -- copia local de la foto
    foto_drive_id         text,                             -- id del archivo en Google Drive
    foto_sha256           text,                             -- detecta la misma foto subida dos veces
    lectura               jsonb,                            -- en desuso: los intentos están en lectura_intento
    es_simulado           boolean not null default true,
    creado_en             timestamptz not null default now(),
    validado_en           timestamptz,
    check (tipo = 'A' or factura_id is null),
    check (tipo = 'F' or fecha_vencimiento is null),
    constraint documento_validado_completo check (
        estado <> 'validado'
        or (tipo in ('F', 'A') and proveedor_id is not null and numero is not null and fecha is not null)
    )
);

-- Un documento validado no puede repetirse. Los pendientes sí (misma foto subida dos veces):
-- la bandeja lo avisa y se aprueba solo uno.
create unique index documento_validado_unico on documento_compra (proveedor_id, tipo, numero)
    where estado = 'validado';

create index documento_foto_idx on documento_compra (foto_sha256);

-- Documentos de varias páginas: la página 1 es documento_compra.foto_*; aquí van la 2 y siguientes.
create table documento_pagina (
    documento_id          int not null references documento_compra(id) on delete cascade,
    orden                 int not null check (orden >= 2),
    foto_ruta             text,
    foto_drive_id         text,
    primary key (documento_id, orden)
);

create index documento_compra_cruce_idx on documento_compra (proveedor_id, tipo, fecha);

create table linea (
    id                    serial primary key,
    documento_id          int not null references documento_compra(id) on delete cascade,
    orden                 int not null,
    descripcion_original  text not null,                    -- tal cual aparece en el papel
    producto_id           int references producto(id),      -- vacío hasta normalizar
    factor_a_base         numeric(12,4) check (factor_a_base > 0),  -- kg, l o ud que traía cada unidad ese día
    cantidad              numeric(12,3) not null,           -- negativa en una devolución
    unidad                text,
    precio_unitario       numeric(12,4),                    -- vacío en albaranes sin valorar
    descuento_pct         numeric(5,2) not null default 0,
    iva_pct               numeric(4,1),
    importe               numeric(12,2),
    albaran_numero        text,                             -- en facturas que detallan por albarán
    emparejado_por        text check (emparejado_por in ('alias', 'texto', 'similitud', 'persona')),
    es_oferta             boolean not null default false,   -- precio de oferta o de prueba, marcado por la persona
    unique (documento_id, orden)
);

-- ---------------------------------------------------------------------------
-- Escandallo, ventas y mermas
-- ---------------------------------------------------------------------------

create table receta (
    id                    serial primary key,
    nombre                text not null unique,
    categoria             text not null,
    raciones              numeric(6,2) not null default 1,
    precio_venta          numeric(10,2),                    -- con IVA, ficticio
    es_simulado           boolean not null default true
);

create table receta_ingrediente (
    receta_id             int not null references receta(id) on delete cascade,
    producto_id           int not null references producto(id),
    cantidad              numeric(12,3) not null check (cantidad > 0),
    unidad                text not null check (unidad in ('g', 'ml', 'ud')),
    primary key (receta_id, producto_id)
);

create table venta (
    id                    serial primary key,
    fecha_hora            timestamptz not null,
    receta_id             int not null references receta(id),
    cantidad              int not null check (cantidad > 0),
    importe               numeric(10,2) not null,
    origen                text not null default 'simulado'
                          check (origen in ('simulado', 'publico', 'tpv'))
);

create table merma (
    id                    serial primary key,
    fecha                 date not null,
    producto_id           int not null references producto(id),
    cantidad              numeric(12,3) not null check (cantidad > 0), -- en unidad base
    motivo                text not null,
    puesto                text,                             -- cocina, barra... nunca una persona
    es_simulado           boolean not null default true
);

-- ---------------------------------------------------------------------------
-- Pagos a proveedores (fase 3). factura_id vacío = pago que no cuadra todavía.
-- ---------------------------------------------------------------------------

create table pago (
    id                    serial primary key,
    proveedor_id          int not null references proveedor(id),
    factura_id            int references documento_compra(id),
    fecha                 date not null,
    importe               numeric(12,2) not null,
    forma                 text not null
                          check (forma in ('transferencia', 'domiciliacion', 'tarjeta', 'efectivo')),
    referencia            text,
    origen                text not null default 'manual' check (origen in ('manual', 'csv')),
    es_simulado           boolean not null default true
);

-- ---------------------------------------------------------------------------
-- Bandeja de aprobación: nada entra en costes ni sale sin una decisión humana.
-- ---------------------------------------------------------------------------

create table aprobacion (
    id                    serial primary key,
    tipo                  text not null
                          check (tipo in ('documento', 'pedido', 'correo', 'peticion', 'tarea')),
    entidad_id            int not null,                     -- id en la tabla del tipo
    estado                text not null default 'pendiente'
                          check (estado in ('pendiente', 'aprobado', 'editado', 'rechazado')),
    propuesta             jsonb not null,                   -- lo que propuso la IA
    decision              jsonb,                            -- lo que quedó tras la revisión
    decidido_por          text,
    creado_en             timestamptz not null default now(),
    decidido_en           timestamptz
);

create index aprobacion_pendiente_idx on aprobacion (estado, tipo) where estado = 'pendiente';

-- ---------------------------------------------------------------------------
-- Mensaje al proveedor y lo que se aprende de cada cambio.
-- ---------------------------------------------------------------------------

-- El texto exacto que aprobó una persona. Se marca enviado una sola vez.
create table mensaje (
    id                    serial primary key,
    pedido_id             int not null references pedido(id),
    destinatario          text,                             -- el de la ficha del proveedor en ese momento
    asunto                text not null,
    cuerpo                text not null,
    nota                  text not null default '',         -- el texto que añade la persona
    saludo                text not null default '',
    despedida             text not null default '',
    canal                 text not null check (canal in ('simulado', 'manual')),
    estado                text not null default 'aprobado' check (estado in ('aprobado', 'enviado', 'anulado')),
    creado_en             timestamptz not null default now(),
    enviado_en            timestamptz
);

create unique index mensaje_vivo_unico on mensaje (pedido_id) where estado <> 'anulado';

-- Cada línea de un pedido aprobado: lo propuesto y lo decidido, en formatos de compra.
create table pedido_decision (
    id                    serial primary key,
    pedido_id             int not null references pedido(id) on delete cascade,
    producto_id           int not null references producto(id),
    propuesta             int not null check (propuesta >= 0),
    decidida              int not null check (decidida >= 0),
    formato               numeric(12,3) not null check (formato > 0),        -- unidad base que trae cada formato
    al_llegar             numeric(12,3) not null check (al_llegar >= 0),     -- lo que se creía que quedaría
    motivo                text check (motivo in ('costumbre', 'puntual', 'existencia'))
);

create index pedido_decision_idx on pedido_decision (producto_id, id);

-- Lo que contestó la persona cuando se le propuso ajustar un producto. Vale el último factor.
create table ajuste_producto (
    id                    serial primary key,
    producto_id           int not null references producto(id),
    factor                numeric(4,2) not null check (factor between 0.70 and 1.30),
    respuesta             text not null check (respuesta in ('se_acabo', 'se_tiro', 'otra', 'quitado')),
    hasta_decision        int not null default 0,           -- los cambios anteriores ya no cuentan
    creado_en             timestamptz not null default now()
);

create index ajuste_producto_idx on ajuste_producto (producto_id, id);

-- Cada nota que se pasó al modelo: qué entendió, cuánto costó y qué decidió la persona.
create table nota_agente (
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

create index nota_agente_idx on nota_agente (creado_en);

-- Lo confirmado que no es una existencia (esas van a existencia_confirmada). Guarda la frase de la que sale.
create table apunte (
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

create index apunte_idx on apunte (fecha) where quitado_en is null;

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

-- ---------------------------------------------------------------------------
-- Cada intento de lectura de un documento: modelo, tiempo, tokens, coste y resultado.
-- Alimenta la pantalla de métricas. Una relectura con otro modelo es otra fila.
-- ---------------------------------------------------------------------------

create table lectura_intento (
    id                    serial primary key,
    documento_id          int not null references documento_compra(id) on delete cascade,
    creado_en             timestamptz not null default now(),
    modelo                text not null,                    -- id exacto del modelo (o demo-...)
    clave                 text not null,                    -- haiku | sonnet
    es_relectura          boolean not null default false,
    segundos              numeric(8,2) not null default 0,
    tokens_entrada        int not null default 0,
    tokens_salida         int not null default 0,
    coste_usd             numeric(10,6) not null default 0,
    resultado             text not null check (resultado in ('leida', 'fallo')),
    error                 text,
    tipo_detectado        char(1),                          -- F, A, P u O según el lector
    lectura               jsonb                             -- el documento que leyó este intento
);

create index lectura_intento_fecha_idx on lectura_intento (creado_en);
create index lectura_intento_doc_idx on lectura_intento (documento_id);

-- ---------------------------------------------------------------------------
-- Credenciales de servicios externos (token de Google Drive). Solo la app, con la
-- conexión directa a Postgres, puede leerla: RLS sin políticas la cierra a la API pública.
-- ---------------------------------------------------------------------------

create table credencial_externa (
    servicio              text primary key,                 -- 'google_drive'
    refresh_token         text not null,
    actualizado_en        timestamptz not null default now()
);

-- Alertas de precio generadas al aprobar un documento (reglas R1 a R4).
create table alerta_precio (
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

create index alerta_precio_estado_idx on alerta_precio (estado, fecha desc);

-- ---------------------------------------------------------------------------
-- Pedir precio a otro proveedor: la petición, sus correos, lo que contesta y lo que ofrece. Nada de esto es una
-- compra: no entra en `precio_compra`.
-- ---------------------------------------------------------------------------

create table peticion_precio (
    id                    serial primary key,
    proveedor_id          int not null references proveedor(id),
    alerta_id             int references alerta_precio(id) on delete set null,   -- la subida que la motivó, si la hay
    estado                text not null default 'abierta' check (estado in ('abierta', 'respondida', 'cerrada')),
    motivo                text not null default '',         -- al cerrarla sin respuesta
    creado_en             timestamptz not null default now()
);

create table peticion_producto (
    peticion_id           int not null references peticion_precio(id) on delete cascade,
    producto_id           int not null references producto(id),
    primary key (peticion_id, producto_id)
);

-- El texto exacto que aprobó una persona: la petición, sus recordatorios si no contestan y el pedido de prueba.
create table peticion_correo (
    id                    serial primary key,
    peticion_id           int not null references peticion_precio(id) on delete cascade,
    tipo                  text not null check (tipo in ('peticion', 'recordatorio', 'prueba')),
    destinatario          text,
    asunto                text not null,
    cuerpo                text not null,
    estado                text not null default 'aprobado' check (estado in ('aprobado', 'enviado', 'anulado')),
    enviado_el            date,
    creado_en             timestamptz not null default now(),
    check (estado <> 'enviado' or enviado_el is not null)
);

create unique index peticion_correo_por_enviar on peticion_correo (peticion_id) where estado = 'aprobado';

-- Cada respuesta pegada, fotografiada o escrita a mano. `leido` es lo que entendió el modelo; vacío si no se usó.
create table peticion_respuesta (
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

create index peticion_respuesta_idx on peticion_respuesta (creado_en);

-- Lo que ofrece por cada producto, confirmado por una persona, y lo que se pagaba ese día.
create table oferta_precio (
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

-- Lo que se pide para probar, tal como lo ofreció, y lo que se decide después de cada producto.
create table prueba_producto (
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

-- ---------------------------------------------------------------------------
-- Vistas
-- ---------------------------------------------------------------------------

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

-- Cómo va cada producto con cada proveedor al que se le ha pedido una prueba: la última que cuenta. Sin decisión
-- todavía se está probando. Mientras no sea un sí, comprarle no lo convierte en el proveedor habitual.
create view proveedor_a_prueba with (security_invoker = true) as
select distinct on (x.producto_id, p.proveedor_id)
    x.producto_id, p.proveedor_id, x.decision, x.nota, x.decidido_en
from prueba_producto x
join peticion_correo c on c.id = x.correo_id and c.estado <> 'anulado'
join peticion_precio p on p.id = c.peticion_id
where x.decision is distinct from 'no_llego'
order by x.producto_id, p.proveedor_id, x.correo_id desc;

-- Precio por unidad base, producto, proveedor y fecha, solo de documentos validados.
-- Para no contar dos veces una compra, una línea de factura no cuenta si alguno de los albaranes
-- que agrupa ya trae el precio de ese producto. Las devoluciones y los regalos no son un precio.
create view precio_compra as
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

-- Cruce de la factura a mes vencido con los albaranes que agrupa, por importe.
create view cruce_factura_albaranes as
select
    f.id as factura_id,
    f.proveedor_id,
    f.numero as factura_numero,
    f.base_imponible as base_factura,
    count(a.id) as albaranes,
    count(a.id) filter (where a.base_imponible is null) as albaranes_sin_valorar,
    sum(a.base_imponible) as base_albaranes,
    f.base_imponible - sum(a.base_imponible) as diferencia  -- null si falta algún importe
from documento_compra f
join documento_compra a on a.factura_id = f.id
where f.tipo = 'F'
group by f.id;

-- El mismo cruce por producto y cantidad. Sirve también con albaranes sin valorar.
create view cruce_factura_albaranes_cantidades as
with en_factura as (
    select d.id as factura_id, l.producto_id, sum(l.cantidad) as cantidad
    from documento_compra d join linea l on l.documento_id = d.id
    where d.tipo = 'F' and exists (select 1 from documento_compra a where a.factura_id = d.id)
    group by 1, 2
), en_albaranes as (
    select a.factura_id, l.producto_id, sum(l.cantidad) as cantidad
    from documento_compra a join linea l on l.documento_id = a.id
    where a.tipo = 'A' and a.factura_id is not null
    group by 1, 2
)
select
    coalesce(f.factura_id, a.factura_id) as factura_id,
    coalesce(f.producto_id, a.producto_id) as producto_id,
    coalesce(f.cantidad, 0) as cantidad_factura,
    coalesce(a.cantidad, 0) as cantidad_albaranes,
    coalesce(f.cantidad, 0) - coalesce(a.cantidad, 0) as diferencia
from en_factura f
full join en_albaranes a on a.factura_id = f.factura_id and a.producto_id = f.producto_id;

-- Cuándo se hizo cada revisión de correcciones y cada cuánto se quiere hacer.
create table revision (
    id                    serial primary key,
    fecha                 date not null,
    cada_dias             int not null check (cada_dias in (7, 30, 60)),    -- cuándo toca la siguiente
    creado_en             timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Seguridad. En Supabase todo lo que está en `public` se expone por su API REST.
-- Sin políticas, RLS deja las tablas cerradas a esa API. La app se conecta con el
-- usuario de Postgres (cadena DATABASE_URL), que no pasa por RLS.
-- ---------------------------------------------------------------------------

do $$
declare t text;
begin
    for t in select tablename from pg_tables where schemaname = 'public' loop
        execute format('alter table public.%I enable row level security', t);
    end loop;
end $$;

alter view precio_compra set (security_invoker = true);
alter view cruce_factura_albaranes set (security_invoker = true);
alter view cruce_factura_albaranes_cantidades set (security_invoker = true);

commit;
