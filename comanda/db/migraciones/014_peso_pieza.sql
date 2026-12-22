-- Migración 014: cuánto pesa una pieza de los productos que se compran por kg, para entender «quedan 8 plátanos».
-- Se puede ejecutar más de una vez. No borra ni cambia nada de lo que hay.

begin;

alter table producto add column if not exists peso_pieza numeric(8,3) check (peso_pieza > 0);

commit;
