-- Migración 010: a quién se saluda en cada proveedor y con qué saludo y despedida.
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

alter table proveedor add column if not exists contacto text not null default '';
alter table proveedor add column if not exists saludo text not null default '';
alter table proveedor add column if not exists despedida text not null default '';

-- Lo que se escribió en cada mensaje aprobado, aparte del cuerpo entero.
alter table mensaje add column if not exists saludo text not null default '';
alter table mensaje add column if not exists despedida text not null default '';

commit;
