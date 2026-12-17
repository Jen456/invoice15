-- FacturaPorAquí — comprobar-privilegios.sql: comprueba la separación entre el rol DUEÑO de la base (migraciones) y el
-- rol de la APLICACIÓN (solo datos). Una fila por falta; sin filas = bien. Solo lee catálogos de la base de destino.
--
--   psql -X -v ON_ERROR_STOP=1 -v dueno=<rol dueño> -v app=<rol de la aplicación> -d <base> < comprobar-privilegios.sql
--
-- Lo usan deploy/scripts/roles-bd.sh, desplegar.sh (con alguna falta, la versión nueva no se activa), restaurar.sh y
-- probar-restauracion.sh. Qué mira:
--   roles        el de la aplicación entra y no tiene SUPERUSER, CREATEDB, CREATEROLE, REPLICATION ni BYPASSRLS, no es
--                miembro de nadie ni nadie lo es de él, y no puede fijar session_replication_role; el dueño no tiene
--                SUPERUSER ni BYPASSRLS (la seguridad por filas forzada dejaría de valer para él)
--   base         es del dueño; la aplicación entra y no tiene CREATE ni TEMP; PUBLIC no tiene CONNECT ni TEMP
--   esquemas     la aplicación usa public y no puede crear en ningún esquema; PUBLIC no crea en public
--   dueños       todo lo de public (tablas, vistas, secuencias, funciones) es del dueño; nada de la base es de la
--                aplicación; ninguna función es SECURITY DEFINER
--   tablas       la aplicación tiene SELECT, INSERT, UPDATE y DELETE (en django_migrations, solo SELECT) y no tiene
--                TRUNCATE, REFERENCES, TRIGGER ni opción de conceder
--   secuencias   USAGE y SELECT, sin UPDATE (setval)
--   filas        toda tabla con seguridad por filas la tiene forzada y sus políticas valen para todos los roles
--   disparadores ninguno desactivado
--   por defecto  lo que cree el dueño en public nace con esos mismos privilegios para la aplicación
--   funciones    las de public fijan su search_path con pg_temp al final (contabilidad 0017: sin eso, una tabla
--                temporal taparía las tablas que leen los disparadores del libro)
\set ON_ERROR_STOP on
\set QUIET on
\pset tuples_only on
\pset format unaligned
select :'dueno' <> :'app'
       and exists (select from pg_roles where rolname = :'dueno')
       and exists (select from pg_roles where rolname = :'app') as comprobable \gset
\if :comprobable
with rol as (
  select (select oid from pg_roles where rolname = :'dueno') as dueno, (select oid from pg_roles where rolname = :'app') as app
), base as (
  select d.oid, d.datname, d.datdba, coalesce(d.datacl, acldefault('d', d.datdba)) as acl
    from pg_database d where d.datname = current_database()
), esquema as (
  select n.oid, n.nspname, coalesce(n.nspacl, acldefault('n', n.nspowner)) as acl
    from pg_namespace n where n.nspname !~ '^pg_' and n.nspname <> 'information_schema'
), relacion as (   -- tablas, tablas con particiones, vistas, vistas materializadas, tablas foráneas y secuencias de public
  select c.oid, c.relname, c.relkind, c.relowner, c.relrowsecurity, c.relforcerowsecurity,
         case c.relkind when 'S' then 'secuencia' when 'v' then 'vista' when 'm' then 'vista' else 'tabla' end as clase
    from pg_class c where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'f', 'S')
), funcion as (
  select p.oid, p.oid::regprocedure::text as nombre, p.proowner, p.prosecdef, p.prokind, p.proconfig
    from pg_proc p where p.pronamespace = 'public'::regnamespace
), por_defecto as (   -- lo que el dueño concede a la aplicación en lo que cree después en public
  select d.defaclobjtype as tipo, x.privilege_type as privilegio
    from rol, pg_default_acl d, aclexplode(d.defaclacl) x
   where d.defaclrole = rol.dueno and d.defaclnamespace = 'public'::regnamespace and x.grantee = rol.app
), falta(orden, texto) as (
  -- roles
  select 10, format('rol %s (aplicación): tiene %s', a.rolname, x.atributo)
    from rol join pg_roles a on a.oid = rol.app,
         lateral (values ('SUPERUSER', a.rolsuper), ('CREATEDB', a.rolcreatedb), ('CREATEROLE', a.rolcreaterole),
                         ('REPLICATION', a.rolreplication), ('BYPASSRLS', a.rolbypassrls)) x(atributo, tiene)
   where x.tiene
  union all
  select 11, format('rol %s (aplicación): no puede iniciar sesión (NOLOGIN)', a.rolname)
    from rol join pg_roles a on a.oid = rol.app where not a.rolcanlogin
  union all
  select 12, format('rol %s (aplicación): es miembro de %s', pg_get_userbyid(m.member), pg_get_userbyid(m.roleid))
    from rol join pg_auth_members m on m.member = rol.app
  union all
  select 13, format('rol %s (aplicación): %s es miembro suyo', pg_get_userbyid(m.roleid), pg_get_userbyid(m.member))
    from rol join pg_auth_members m on m.roleid = rol.app
  union all
  select 14, format('rol %s (aplicación): puede fijar session_replication_role', pg_get_userbyid(rol.app))
    from rol where has_parameter_privilege(rol.app, 'session_replication_role', 'SET')
  union all
  select 15, format('rol %s (dueño): tiene %s', a.rolname, x.atributo)
    from rol join pg_roles a on a.oid = rol.dueno,
         lateral (values ('SUPERUSER', a.rolsuper), ('BYPASSRLS', a.rolbypassrls)) x(atributo, tiene)
   where x.tiene
  -- base
  union all
  select 20, format('base %s: su dueño es %s y no %s', base.datname, pg_get_userbyid(base.datdba), pg_get_userbyid(rol.dueno))
    from rol, base where base.datdba <> rol.dueno
  union all
  select 21, format('base %s: el rol de la aplicación tiene %s', base.datname, x.privilegio)
    from rol, base, (values ('CREATE'), ('TEMPORARY')) x(privilegio)
   where has_database_privilege(rol.app, base.oid, x.privilegio)
  union all
  select 22, format('base %s: el rol de la aplicación no tiene CONNECT', base.datname)
    from rol, base where not has_database_privilege(rol.app, base.oid, 'CONNECT')
  union all
  select 23, format('base %s: PUBLIC tiene %s', base.datname, x.privilege_type)
    from base, aclexplode(base.acl) x where x.grantee = 0 and x.privilege_type in ('CONNECT', 'TEMPORARY', 'CREATE')
  -- esquemas
  union all
  select 30, format('esquema %s: el rol de la aplicación puede crear objetos (CREATE)', e.nspname)
    from rol, esquema e where has_schema_privilege(rol.app, e.oid, 'CREATE')
  union all
  select 31, 'esquema public: el rol de la aplicación no tiene USAGE'
    from rol where not has_schema_privilege(rol.app, 'public'::regnamespace, 'USAGE')
  union all
  select 32, 'esquema public: PUBLIC puede crear objetos (CREATE)'
    from esquema e, aclexplode(e.acl) x where e.nspname = 'public' and x.grantee = 0 and x.privilege_type = 'CREATE'
  -- dueños
  union all
  select 40, format('%s %s: su dueño es %s y no %s', r.clase, r.relname, pg_get_userbyid(r.relowner), pg_get_userbyid(rol.dueno))
    from rol, relacion r where r.relowner <> rol.dueno
  union all
  select 41, format('función %s: su dueño es %s y no %s', f.nombre, pg_get_userbyid(f.proowner), pg_get_userbyid(rol.dueno))
    from rol, funcion f where f.proowner <> rol.dueno
  union all
  select 42, format('función %s: es SECURITY DEFINER', f.nombre) from funcion f where f.prosecdef
  union all
  select 43, format('%s.%s: es del rol de la aplicación', c.relnamespace::regnamespace, c.relname)
    from rol, pg_class c where c.relowner = rol.app and c.relkind not in ('i', 'I', 't', 'c')
  union all
  select 44, format('esquema %s: es del rol de la aplicación', n.nspname) from rol, pg_namespace n where n.nspowner = rol.app
  union all
  select 45, format('función %s: es del rol de la aplicación', p.oid::regprocedure) from rol, pg_proc p
   where p.proowner = rol.app and p.pronamespace <> 'public'::regnamespace
  -- tablas y vistas
  union all
  select 50, format('%s %s: el rol de la aplicación tiene %s', r.clase, r.relname, x.privilegio)
    from rol, relacion r, (values ('TRUNCATE'), ('TRIGGER')) x(privilegio)
   where r.relkind <> 'S' and has_table_privilege(rol.app, r.oid, x.privilegio)
  union all
  select 51, format('%s %s: el rol de la aplicación tiene REFERENCES', r.clase, r.relname)
    from rol, relacion r where r.relkind <> 'S' and has_any_column_privilege(rol.app, r.oid, 'REFERENCES')
  union all
  select 52, format('%s %s: el rol de la aplicación puede conceder privilegios (WITH GRANT OPTION)', r.clase, r.relname)
    from rol, relacion r
   where r.relkind <> 'S' and has_table_privilege(rol.app, r.oid, 'SELECT WITH GRANT OPTION, INSERT WITH GRANT OPTION, '
         'UPDATE WITH GRANT OPTION, DELETE WITH GRANT OPTION, TRUNCATE WITH GRANT OPTION, REFERENCES WITH GRANT OPTION, '
         'TRIGGER WITH GRANT OPTION')
  union all
  select 53, format('%s %s: el rol de la aplicación no tiene %s', r.clase, r.relname, x.privilegio)
    from rol, relacion r, (values ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE')) x(privilegio)
   where r.relkind in ('r', 'p', 'f') and not has_table_privilege(rol.app, r.oid, x.privilegio)
     and not (r.relname = 'django_migrations' and x.privilegio <> 'SELECT')
  union all
  select 54, format('vista %s: el rol de la aplicación no tiene SELECT', r.relname)
    from rol, relacion r where r.relkind in ('v', 'm') and not has_table_privilege(rol.app, r.oid, 'SELECT')
  union all
  select 55, format('tabla django_migrations: el rol de la aplicación tiene %s (el historial de migraciones es de solo lectura)', x.privilegio)
    from rol, relacion r, (values ('INSERT'), ('UPDATE'), ('DELETE')) x(privilegio)
   where r.relname = 'django_migrations' and r.relkind = 'r'
     and case when x.privilegio = 'DELETE' then has_table_privilege(rol.app, r.oid, 'DELETE')
              else has_any_column_privilege(rol.app, r.oid, x.privilegio) end
  -- secuencias
  union all
  select 60, format('secuencia %s: el rol de la aplicación no tiene %s', r.relname, x.privilegio)
    from rol, relacion r, (values ('USAGE'), ('SELECT')) x(privilegio)
   where r.relkind = 'S' and not has_sequence_privilege(rol.app, r.oid, x.privilegio)
  union all
  select 61, format('secuencia %s: el rol de la aplicación tiene UPDATE (setval)', r.relname)
    from rol, relacion r where r.relkind = 'S' and has_sequence_privilege(rol.app, r.oid, 'UPDATE')
  -- seguridad por filas
  union all
  select 70, format('tabla %s: tiene seguridad por filas sin forzar (FORCE ROW LEVEL SECURITY)', r.relname)
    from relacion r where r.relrowsecurity and not r.relforcerowsecurity
  union all
  select 71, format('tabla %s: la política %s no vale para todos los roles', r.relname, p.polname)
    from relacion r join pg_policy p on p.polrelid = r.oid where p.polroles <> '{0}'::oid[]
  -- disparadores
  union all
  select 80, format('tabla %s: el disparador %s está desactivado o no es el normal (tgenabled = %s)', r.relname, t.tgname, t.tgenabled)
    from relacion r join pg_trigger t on t.tgrelid = r.oid where t.tgenabled <> 'O'
  -- privilegios por defecto del dueño en public
  union all
  select 90, format('privilegios por defecto: las tablas que cree %s en public nacerían sin %s para la aplicación', pg_get_userbyid(rol.dueno), x.privilegio)
    from rol, (values ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE')) x(privilegio)
   where not exists (select from por_defecto d where d.tipo = 'r' and d.privilegio = x.privilegio)
  union all
  select 91, format('privilegios por defecto: las secuencias que cree %s en public nacerían sin %s para la aplicación', pg_get_userbyid(rol.dueno), x.privilegio)
    from rol, (values ('USAGE'), ('SELECT')) x(privilegio)
   where not exists (select from por_defecto d where d.tipo = 'S' and d.privilegio = x.privilegio)
  union all
  select 92, format('privilegios por defecto: las %s que cree %s en public nacerían con %s para la aplicación',
                    case d.tipo when 'r' then 'tablas' else 'secuencias' end, pg_get_userbyid(rol.dueno), d.privilegio)
    from rol, por_defecto d
   where d.tipo = 'r' and d.privilegio not in ('SELECT', 'INSERT', 'UPDATE', 'DELETE')
      or d.tipo = 'S' and d.privilegio not in ('USAGE', 'SELECT')
  -- funciones: search_path fijo y con pg_temp al final (si pg_temp no se nombra, PostgreSQL lo busca el primero)
  union all
  select 95, format('función %s: no fija su search_path con pg_temp al final (contabilidad 0017)', f.nombre)
    from funcion f
   where f.prokind in ('f', 'p')
     and not exists (select from unnest(coalesce(f.proconfig, '{}'::text[])) c(valor)
                      where c.valor ~ '^search_path=.*[^ ,].*,\s*"?pg_temp"?$')
)
select texto from falta order by orden, texto;
\else
select 'roles: hacen falta dos roles distintos que existan (dueño y aplicación); con uno solo no hay separación que comprobar'
       || coalesce(' — no existe ' || nullif(concat_ws(' ni ',
              case when not exists (select from pg_roles where rolname = :'dueno') then :'dueno' end,
              case when not exists (select from pg_roles where rolname = :'app') then :'app' end), ''), '');
\endif
