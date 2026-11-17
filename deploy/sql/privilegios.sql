-- FacturaPorAquí — privilegios.sql: lo que el rol de la APLICACIÓN puede hacer en la base (solo datos) cuando el rol
-- DUEÑO de la base y de todos sus objetos es otro, el de las migraciones. Idempotente: se repite cuantas veces haga
-- falta y siempre deja lo mismo.
--
--   psql -X -v ON_ERROR_STOP=1 -v dueno=<rol dueño> -v app=<rol de la aplicación> -d <base> < privilegios.sql
--
-- Lo ejecuta postgres (o el propio dueño) conectado a la base de destino. Lo usan deploy/scripts/roles-bd.sh (al
-- preparar), desplegar.sh (después de migrate y createcachetable), restaurar.sh y probar-restauracion.sh (en toda base
-- restaurada: la ACL de la base y los privilegios por defecto son de cada base y pg_restore --no-privileges no los
-- trae). Se comprueba con comprobar-privilegios.sql y se retira con retirar-privilegios.sql.
--
-- No cambia el dueño de nada y no toma bloqueos de tabla: GRANT y REVOKE solo escriben la ACL en el catálogo.
-- Dentro de las migraciones no se escribe ningún GRANT ni OWNER: los nombres de rol cambian por entorno y son de aquí.
\set ON_ERROR_STOP on
\set QUIET on
select :'dueno' <> :'app'
       and exists (select from pg_roles where rolname = :'dueno')
       and exists (select from pg_roles where rolname = :'app')
       and (select pg_get_userbyid(datdba) = :'dueno' from pg_database where datname = current_database()) as roles_validos \gset
\if :roles_validos
\else
  \warn 'privilegios.sql: hacen falta dos roles distintos que existan (-v dueno=… -v app=…) y que el dueño de esta base sea el primero. No se cambió nada.'
  do $$ begin raise exception 'privilegios.sql: roles no válidos para esta base'; end $$;
\endif

begin;
set local lock_timeout = '3s';

-- La base: PUBLIC ni entra ni crea tablas temporales (una temporal con el nombre de una tabla del libro taparía la que
-- leen sus disparadores); la aplicación solo entra.
select format('revoke all on database %I from public', current_database()) \gexec
select format('revoke all on database %I from %I', current_database(), :'app') \gexec
select format('grant connect on database %I to %I', current_database(), :'app') \gexec

-- El esquema: la aplicación lo usa y no crea nada en él.
revoke create on schema public from public;
revoke all on schema public from :"app";
grant usage on schema public to :"app";

-- Lo que existe: datos y nada más (sin TRUNCATE, REFERENCES ni TRIGGER; sin setval). Primero se retira todo, también
-- lo concedido por columna, para que el resultado no dependa de lo que hubiera.
revoke all on all tables in schema public from :"app";
grant select, insert, update, delete on all tables in schema public to :"app";
revoke all on all sequences in schema public from :"app";
grant usage, select on all sequences in schema public to :"app";   -- SELECT: pg_dump lee last_value

-- El historial de migraciones, solo lectura: una fila falsa haría que migrate se saltara una migración.
select format('revoke insert, update, delete on public.django_migrations from %I', :'app')
 where to_regclass('public.django_migrations') is not null \gexec

-- Lo que cree después el rol dueño (migrate, createcachetable): nace ya con los mismos privilegios.
alter default privileges for role :"dueno" in schema public revoke all on tables from :"app";
alter default privileges for role :"dueno" in schema public grant select, insert, update, delete on tables to :"app";
alter default privileges for role :"dueno" in schema public revoke all on sequences from :"app";
alter default privileges for role :"dueno" in schema public grant usage, select on sequences to :"app";

commit;
