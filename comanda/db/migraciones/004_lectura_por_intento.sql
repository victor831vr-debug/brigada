-- Migración 004: guarda lo que leyó cada intento, para medir el acierto por campo y por modelo.
-- Se puede ejecutar más de una vez. Los intentos anteriores quedan con la columna vacía.

begin;
alter table lectura_intento add column if not exists lectura jsonb;
commit;
