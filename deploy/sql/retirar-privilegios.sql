-- FacturaPorAquí — retirar-privilegios.sql: quita de ESTA base todo lo que privilegios.sql concedió al rol de la
-- aplicación y devuelve a PUBLIC la entrada y las tablas temporales, como estaba la base con un solo rol. Idempotente.
--
--   psql -X -v ON_ERROR_STOP=1 -v dueno=<rol dueño> -v app=<rol de la aplicación> -d <base> < retirar-privilegios.sql
--
-- Lo usa deploy/scripts/roles-bd.sh --deshacer en cada base donde el rol tenga algo concedido, antes de DROP ROLE.
-- Solo REVOKE: nunca DROP OWNED BY (con el rol equivocado borraría las tablas). Si el rol fuera dueño de algo, DROP
-- ROLE falla después, y está bien que falle.
\set ON_ERROR_STOP on
\set QUIET on
begin;
set local lock_timeout = '3s';
revoke all on all tables in schema public from :"app";
revoke all on all sequences in schema public from :"app";
revoke all on all functions in schema public from :"app";
revoke all on schema public from :"app";
alter default privileges for role :"dueno" in schema public revoke all on tables from :"app";
alter default privileges for role :"dueno" in schema public revoke all on sequences from :"app";
select format('revoke all on database %I from %I', current_database(), :'app') \gexec
select format('grant connect, temporary on database %I to public', current_database()) \gexec
commit;
