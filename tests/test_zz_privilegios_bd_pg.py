"""Separación de roles de la base (C2E-4): el rol de la APLICACIÓN no es dueño de nada y solo trabaja con datos; el rol
DUEÑO (el de las migraciones) es el único que cambia el esquema. Prueba los tres guiones de deploy/sql tal como los usan
deploy/scripts/roles-bd.sh, desplegar.sh, restaurar.sh y probar-restauracion.sh: se aplican con `psql` sobre la base de
pruebas y lo demás se hace con `SET ROLE` al rol de la aplicación.

- `privilegios.sql` deja la base sin ninguna falta de `comprobar-privilegios.sql`, y la comprobación ve cada defecto
  que se le mete (un privilegio de más o de menos, una función sin `search_path`, un disparador desactivado…);
- con el rol de la aplicación el esquema no se toca (DISABLE/DROP TRIGGER, TRUNCATE, DROP y ALTER TABLE, CREATE OR
  REPLACE FUNCTION, objetos nuevos en public, tablas temporales que taparían las del libro, políticas, `setval`,
  `django_migrations`…): todo `42501`;
- con ese rol los datos sí se trabajan, los disparadores del libro siguen rechazando con su mensaje y la seguridad por
  filas aísla entre empresas (el rol no es dueño ni tiene BYPASSRLS);
- una tabla que el dueño crea después nace utilizable por la aplicación (privilegios por defecto);
- `retirar-privilegios.sql` lo deja como estaba con un solo rol.

Todo lo que cambia el catálogo (los tres guiones, los defectos que se meten y se quitan, la tabla nueva) se hace con
`psql`, en otra sesión y confirmado al momento, como en los scripts de despliegue; la conexión de la prueba solo hace los
intentos con el rol de la aplicación, cada uno en un punto de guardado que siempre se deshace, y crea sus datos dentro de
la transacción de la prueba. Así ninguna prueba vacía la base (un TRUNCATE de todas las tablas por prueba tarda minutos en
la máquina compartida) y los privilegios se aplican una vez para todo el archivo. Una excepción a «se deshace»: `nextval` y
`setval` dejan el candado de la secuencia hasta el final de la transacción de la prueba aunque el punto de guardado se
deshaga; por eso la tabla nueva se borra con DDL al terminar el archivo y no dentro de su prueba. Va con las demás de PostgreSQL
(test_zz_*). La suite corre entera con el rol dueño (crea la base, la vacía con TRUNCATE): que «la aplicación funciona
entera» sin ser dueña se comprueba en el ensayo sobre una copia restaurada (entregas/facturaporaqui/ROLES-BASE-DE-DATOS.md).

NECESITA una preparación única del clúster, que solo puede hacer postgres (el rol de las pruebas no tiene CREATEROLE):

    CREATE ROLE <rol de las pruebas>_app NOLOGIN;  GRANT <rol de las pruebas>_app TO <rol de las pruebas>;

(con las credenciales de desarrollo de este proyecto: `fpa_dev_app` y `fpa_dev`; otro nombre, en FPA_TEST_ROL_APP). Sin
ese rol, o sin `psql`, la prueba se OMITE y lo dice. Por ser un rol de pruebas, la comprobación da dos faltas que aquí se
esperan y que un rol de verdad no tiene: no puede iniciar sesión y el rol de las pruebas es miembro suyo (hace falta para
el `SET ROLE`).

La migración `contabilidad 0017` (paquete P0) fija el `search_path` de las funciones del libro y la comprobación lo da por
hecho. Mientras la rama no la traiga, la preparación de esta prueba se lo pone a las funciones de public que no lo tengan
y se lo quita al terminar; con la migración aplicada no hace nada."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.db import DatabaseError, connection, transaction

from core.tenancy.context import company_context, platform_scope
from tests import ayudas_contables as ac
from tests import helpers

SQL = Path(os.environ.get('FPA_SQL_DIR') or Path(__file__).resolve().parent.parent / 'deploy' / 'sql')   # como desplegar.sh
pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Los roles y los privilegios son de PostgreSQL'),
    pytest.mark.skipif(shutil.which('psql') is None, reason='Hace falta psql para aplicar los guiones de deploy/sql'),
    pytest.mark.django_db,
]
SIN_ROL = ('No existe el rol de aplicación de pruebas «{app}» o «{dueno}» no es miembro suyo. Preparación única del clúster, '
           'como postgres: CREATE ROLE {app} NOLOGIN; GRANT {app} TO {dueno}; (entregas/facturaporaqui/ROLES-BASE-DE-DATOS.md)')
SIN_PATH = ("SELECT p.oid::regprocedure::text FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND NOT EXISTS "
            "(SELECT FROM unnest(coalesce(p.proconfig, '{}'::text[])) c(valor) WHERE c.valor LIKE 'search_path=%')")


class Deshacer(Exception):
    """Para salir de una transacción deshaciéndola."""


def sql(consulta, params=None):
    """Con la conexión de la prueba (el rol dueño), dentro de su transacción."""
    with connection.cursor() as cursor:
        cursor.execute(consulta, params)
        return cursor.fetchall() if cursor.description else cursor.rowcount


def psql(entrada, dueno, app, guion=True):
    """Un guion de deploy/sql (o, con guion=False, una orden suelta) por la entrada estándar de psql, en otra sesión y
    confirmado al momento, como en los scripts de despliegue; la conexión, por variables PG* (nunca en la línea de
    órdenes). Devuelve sus líneas de salida."""
    base = connection.settings_dict
    entorno = dict(os.environ, PGHOST=base['HOST'] or 'localhost', PGPORT=str(base['PORT'] or 5432), PGUSER=base['USER'],
                   PGPASSWORD=base['PASSWORD'] or '', PGDATABASE=base['NAME'], PGOPTIONS='-c lock_timeout=20s')
    texto = (SQL / entrada).read_text(encoding='utf-8') if guion else entrada.rstrip().rstrip(';') + ';\n'
    hecho = subprocess.run(['psql', '-X', '-At', '-q', '-v', 'ON_ERROR_STOP=1', '-v', f'dueno={dueno}', '-v', f'app={app}'],
                           input=texto, env=entorno, capture_output=True, text=True, timeout=180)
    assert hecho.returncode == 0, f'{entrada}: {hecho.stderr}'
    return [linea for linea in hecho.stdout.splitlines() if linea.strip()]


def faltas(dueno, app):
    """Las faltas que da comprobar-privilegios.sql ahora mismo."""
    return set(psql('comprobar-privilegios.sql', dueno, app))


@pytest.fixture(scope='module')
def roles(django_db_setup):
    """(dueño, aplicación, faltas propias del rol de pruebas) con privilegios.sql aplicado una vez para todo el archivo;
    al terminar, retirado. No usa la conexión de las pruebas: solo psql."""
    dueno = connection.settings_dict['USER']
    app = os.environ.get('FPA_TEST_ROL_APP', f'{dueno}_app')
    if not psql("SELECT 1 FROM pg_roles WHERE rolname = :'app' AND pg_has_role(current_user, oid, 'MEMBER')", dueno, app, guion=False):
        pytest.skip(SIN_ROL.format(app=app, dueno=dueno))
    sin_path = psql(SIN_PATH, dueno, app, guion=False)   # vacío con contabilidad 0017 aplicada
    for funcion in sin_path:
        psql(f'ALTER FUNCTION {funcion} SET search_path = public, pg_temp', dueno, app, guion=False)
    psql('privilegios.sql', dueno, app)
    propias = {f'rol {app} (aplicación): no puede iniciar sesión (NOLOGIN)', f'rol {app} (aplicación): {dueno} es miembro suyo'}
    try:
        yield dueno, app, propias
    finally:
        psql('retirar-privilegios.sql', dueno, app)
        for funcion in sin_path:
            psql(f'ALTER FUNCTION {funcion} RESET search_path', dueno, app, guion=False)


def como_app(app, consulta, params=None):
    """La consulta con el rol de la aplicación, en un punto de guardado que siempre se deshace: el rol vuelve a ser el de
    la prueba y, si algo que no debía pasar pasara, no queda."""
    resultado = None
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(f'SET LOCAL ROLE {connection.ops.quote_name(app)}')
            cursor.execute(consulta, params)
            resultado = cursor.fetchall() if cursor.description else cursor.rowcount
            raise Deshacer
    except Deshacer:
        pass
    return resultado


def rechazado(app, consulta, params=None):
    """La consulta falla con el rol de la aplicación; devuelve (SQLSTATE, mensaje)."""
    with pytest.raises(DatabaseError) as error:
        como_app(app, consulta, params)
    return getattr(error.value.__cause__, 'sqlstate', None), str(error.value)


def lineas(cuentas, importe=10):
    return [(cuentas['caja'], importe, 0), (cuentas['capital'], 0, importe)]


def test_privilegios_sin_faltas_y_solo_datos(roles):
    dueno, app, propias = roles
    assert faltas(dueno, app) == propias
    base = connection.settings_dict['NAME']
    tablas = sql("SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'")[0][0]
    con_dml = sql("SELECT count(*) FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' "
                  "AND has_table_privilege(%s, c.oid, 'SELECT') AND has_table_privilege(%s, c.oid, 'INSERT') "
                  "AND has_table_privilege(%s, c.oid, 'UPDATE') AND has_table_privilege(%s, c.oid, 'DELETE')", [app] * 4)[0][0]
    assert tablas > 100 and con_dml == tablas - 1   # todas menos django_migrations, que es de solo lectura
    assert sql("SELECT has_table_privilege(%s, 'django_migrations', 'SELECT'), has_table_privilege(%s, 'django_migrations', "
               "'INSERT, UPDATE, DELETE')", [app, app]) == [(True, False)]
    assert sql("SELECT count(*) FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' "
               "AND has_table_privilege(%s, c.oid, 'TRUNCATE, REFERENCES, TRIGGER')", [app]) == [(0,)]
    assert sql('SELECT has_database_privilege(%s, %s, %s), has_database_privilege(%s, %s, %s), has_schema_privilege(%s, %s, %s)',
               [app, base, 'CONNECT', app, base, 'CREATE, TEMPORARY', app, 'public', 'CREATE']) == [(True, False, False)]
    assert sql("SELECT count(*) FROM pg_class WHERE relowner = (SELECT oid FROM pg_roles WHERE rolname = %s)", [app]) == [(0,)]
    # repetirlo no cambia nada (idempotente)
    antes = sql("SELECT md5(string_agg(c.oid::regclass::text || coalesce(c.relacl::text, ''), ',' ORDER BY c.oid)) FROM pg_class c "
                "WHERE c.relnamespace = 'public'::regnamespace")
    psql('privilegios.sql', dueno, app)
    assert sql("SELECT md5(string_agg(c.oid::regclass::text || coalesce(c.relacl::text, ''), ',' ORDER BY c.oid)) FROM pg_class c "
               "WHERE c.relnamespace = 'public'::regnamespace") == antes
    assert faltas(dueno, app) == propias


# (defecto, faltas que deben aparecer —separadas por «|»—, arreglo; None = lo repone privilegios.sql)
DEFECTOS = {
    'truncate': ('GRANT TRUNCATE ON pos_sale TO {app}', 'tabla pos_sale: el rol de la aplicación tiene TRUNCATE', None),
    'trigger': ('GRANT TRIGGER ON contabilidad_asiento TO {app}',
                'tabla contabilidad_asiento: el rol de la aplicación tiene TRIGGER', None),
    'references_por_columna': ('GRANT REFERENCES (id) ON pos_sale TO {app}',
                               'tabla pos_sale: el rol de la aplicación tiene REFERENCES', None),
    'opcion_de_conceder': ('GRANT SELECT ON pos_sale TO {app} WITH GRANT OPTION',
                           'tabla pos_sale: el rol de la aplicación puede conceder privilegios (WITH GRANT OPTION)', None),
    'sin_update': ('REVOKE UPDATE ON pos_client FROM {app}', 'tabla pos_client: el rol de la aplicación no tiene UPDATE', None),
    'migraciones': ('GRANT INSERT ON django_migrations TO {app}',
                    'tabla django_migrations: el rol de la aplicación tiene INSERT (el historial de migraciones es de solo '
                    'lectura)', None),
    'setval': ('GRANT UPDATE ON SEQUENCE pos_sale_id_seq TO {app}',
               'secuencia pos_sale_id_seq: el rol de la aplicación tiene UPDATE (setval)', None),
    'sin_secuencia': ('REVOKE USAGE ON SEQUENCE pos_client_id_seq FROM {app}',
                      'secuencia pos_client_id_seq: el rol de la aplicación no tiene USAGE', None),
    'temporales': ('GRANT TEMPORARY ON DATABASE {base} TO PUBLIC',
                   'base {base}: PUBLIC tiene TEMPORARY|base {base}: el rol de la aplicación tiene TEMPORARY', None),
    'entrada_de_todos': ('GRANT CONNECT ON DATABASE {base} TO PUBLIC', 'base {base}: PUBLIC tiene CONNECT', None),
    'crear_en_public': ('GRANT CREATE ON SCHEMA public TO {app}',
                        'esquema public: el rol de la aplicación puede crear objetos (CREATE)', None),
    'por_defecto_de_menos': ('ALTER DEFAULT PRIVILEGES FOR ROLE {dueno} IN SCHEMA public REVOKE DELETE ON TABLES FROM {app}',
                             'privilegios por defecto: las tablas que cree {dueno} en public nacerían sin DELETE para la aplicación', None),
    'por_defecto_de_mas': ('ALTER DEFAULT PRIVILEGES FOR ROLE {dueno} IN SCHEMA public GRANT TRUNCATE ON TABLES TO {app}',
                           'privilegios por defecto: las tablas que cree {dueno} en public nacerían con TRUNCATE para la aplicación', None),
    'filas_sin_forzar': ('ALTER TABLE pos_sale NO FORCE ROW LEVEL SECURITY',
                         'tabla pos_sale: tiene seguridad por filas sin forzar (FORCE ROW LEVEL SECURITY)',
                         'ALTER TABLE pos_sale FORCE ROW LEVEL SECURITY'),
    'politica_de_un_rol': ('ALTER POLICY fpa_empresa ON pos_sale TO {dueno}',
                           'tabla pos_sale: la política fpa_empresa no vale para todos los roles',
                           'ALTER POLICY fpa_empresa ON pos_sale TO PUBLIC'),
    'disparador_desactivado': ('ALTER TABLE contabilidad_asiento DISABLE TRIGGER fpa_asiento_nace_abierto',
                               'tabla contabilidad_asiento: el disparador fpa_asiento_nace_abierto está desactivado o no es el '
                               'normal (tgenabled = D)',
                               'ALTER TABLE contabilidad_asiento ENABLE TRIGGER fpa_asiento_nace_abierto'),
    'funcion_sin_search_path': ('ALTER FUNCTION fpa_linea_en_asiento_abierto() RESET search_path',
                                'función fpa_linea_en_asiento_abierto(): no fija su search_path con pg_temp al final (contabilidad 0017)',
                                'ALTER FUNCTION fpa_linea_en_asiento_abierto() SET search_path = public, pg_temp'),
    'funcion_con_pg_temp_delante': ('ALTER FUNCTION fpa_asiento_sellado() SET search_path = pg_temp, public',
                                    'función fpa_asiento_sellado(): no fija su search_path con pg_temp al final (contabilidad 0017)',
                                    'ALTER FUNCTION fpa_asiento_sellado() SET search_path = public, pg_temp'),
    'security_definer': ("CREATE FUNCTION public.fpa_prueba_definer() RETURNS integer LANGUAGE sql SECURITY DEFINER "
                         "SET search_path = public, pg_temp AS 'select 1'",
                         'función fpa_prueba_definer(): es SECURITY DEFINER', 'DROP FUNCTION public.fpa_prueba_definer()'),
}


def test_la_comprobacion_ve_cada_defecto(roles):
    """Cada defecto se mete con psql (confirmado), la comprobación lo nombra, y privilegios.sql o su arreglo lo quita.
    Esta prueba no usa su conexión: nada retiene las tablas que los defectos alteran."""
    dueno, app, propias = roles
    nombres = dict(dueno=dueno, app=app, base=connection.settings_dict['NAME'])
    mal = {}
    for nombre, textos in DEFECTOS.items():
        defecto, falta, arreglo = (texto and texto.format(**nombres) for texto in textos)
        psql(defecto, dueno, app, guion=False)
        try:
            vistas = faltas(dueno, app) - propias
        finally:
            if arreglo:
                psql(arreglo, dueno, app, guion=False)
            psql('privilegios.sql', dueno, app)
        if vistas != set(falta.split('|')):
            mal[nombre] = sorted(vistas)
        despues = faltas(dueno, app)
        if despues != propias:
            mal[f'{nombre}: no quedó limpio'] = sorted(despues - propias)
    assert mal == {}


ESQUEMA = [
    # los disparadores del libro
    'ALTER TABLE contabilidad_asiento DISABLE TRIGGER fpa_asiento_solo_sello_o_reverso',
    'ALTER TABLE contabilidad_asiento DISABLE TRIGGER USER',
    'ALTER TABLE contabilidad_lineaasiento DISABLE TRIGGER ALL',
    'ALTER TABLE contabilidad_eventoapertura DISABLE TRIGGER fpa_evento_solo_insercion',
    'DROP TRIGGER fpa_linea_solo_insercion ON contabilidad_lineaasiento',
    'DROP TRIGGER fpa_asiento_sellado ON contabilidad_asiento',
    'CREATE TRIGGER fpa_prueba BEFORE INSERT ON contabilidad_asiento FOR EACH ROW EXECUTE FUNCTION fpa_asiento_nace_abierto()',
    # las tablas del libro
    'TRUNCATE contabilidad_lineaasiento',
    'TRUNCATE contabilidad_asiento CASCADE',
    'DROP TABLE contabilidad_lineaasiento',
    'DROP TABLE contabilidad_asiento CASCADE',
    'ALTER TABLE contabilidad_asiento ADD COLUMN prueba integer',
    'ALTER TABLE contabilidad_asiento DROP COLUMN sellado',
    'ALTER TABLE contabilidad_asiento RENAME TO fpa_prueba',
    'ALTER TABLE contabilidad_asiento OWNER TO {app}',
    'CREATE INDEX fpa_prueba ON contabilidad_asiento (fecha)',
    "SELECT setval('contabilidad_asiento_id_seq', 1)",
    # su seguridad por filas
    'ALTER TABLE contabilidad_asiento DISABLE ROW LEVEL SECURITY',
    'ALTER TABLE contabilidad_asiento NO FORCE ROW LEVEL SECURITY',
    'DROP POLICY fpa_empresa ON contabilidad_asiento',
    'CREATE POLICY fpa_prueba ON contabilidad_asiento USING (true)',
    # sus funciones
    'CREATE OR REPLACE FUNCTION fpa_linea_solo_insercion() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN RETURN NEW; END $f$',
    'CREATE OR REPLACE FUNCTION fpa_asiento_solo_sello_o_reverso() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN RETURN NEW; END $f$',
    'DROP FUNCTION fpa_linea_solo_insercion() CASCADE',
    'ALTER FUNCTION fpa_linea_en_asiento_abierto() RESET search_path',
    # objetos nuevos en public y tablas temporales que taparían las del libro
    'CREATE TABLE public.fpa_prueba (id integer)',
    'CREATE TABLE fpa_prueba (id integer)',
    'CREATE SEQUENCE public.fpa_prueba',
    'CREATE VIEW public.fpa_prueba AS SELECT 1 AS id',
    "CREATE FUNCTION public.fpa_prueba() RETURNS integer LANGUAGE sql AS 'select 1'",
    'CREATE SCHEMA fpa_prueba',
    'DROP SCHEMA public CASCADE',
    'CREATE TEMP TABLE contabilidad_asiento (id bigint, company_id integer, sellado boolean)',
    'CREATE TEMP TABLE contabilidad_lineaasiento (asiento_id bigint, debe numeric, haber numeric)',
    'CREATE TEMP TABLE contabilidad_cuenta AS SELECT 1 AS id, 1 AS company_id',
    'CREATE TEMP TABLE fpa_prueba (id integer)',
    # la base, los roles y el historial de migraciones
    'ALTER DATABASE {base} SET row_security = off',
    'SET session_replication_role = replica',
    "INSERT INTO django_migrations (app, name, applied) VALUES ('contabilidad', '9999_falsa', now())",
    'DELETE FROM django_migrations',
    # una tabla que no es del libro
    'TRUNCATE pos_sale CASCADE',
    'DROP TABLE pos_sale CASCADE',
    'ALTER TABLE pos_sale ADD COLUMN prueba integer',
    'ALTER TABLE pos_sale DISABLE ROW LEVEL SECURITY',
]


def test_el_rol_de_la_aplicacion_no_toca_el_esquema(roles):
    dueno, app, propias = roles
    nombres = dict(dueno=dueno, app=app, base=connection.settings_dict['NAME'])
    mal = {}
    for orden in ESQUEMA:
        try:
            como_app(app, orden.format(**nombres))
            mal[orden] = 'NO FALLÓ'
        except DatabaseError as error:
            estado = getattr(error.__cause__, 'sqlstate', None)
            if estado != '42501':
                mal[orden] = f'{estado}: {error}'
    assert mal == {}
    assert faltas(dueno, app) == propias   # y nada cambió


def test_el_rol_de_la_aplicacion_trabaja_con_los_datos_y_el_libro_sigue_protegido(roles):
    dueno, app, _ = roles
    a = helpers.crear_empresa('ROLES A', plan=None)
    cuentas = ac.plan_minimo(a)
    asiento = ac.asiento_directo(a, lineas(cuentas))
    assert como_app(app, 'SELECT current_user, session_user') == [(app, dueno)]
    with company_context(a):
        assert como_app(app, 'SELECT count(*) FROM contabilidad_cuenta') == [(len(cuentas),)]
        assert como_app(app, 'UPDATE contabilidad_cuenta SET nombre = nombre || %s', [' (cambiada)']) == len(cuentas)
        assert como_app(app, 'DELETE FROM contabilidad_cuenta WHERE id = %s', [-1]) == 0
        # el libro: el privilegio está y quien rechaza es el disparador, con su mensaje (no un error de permisos)
        for consulta, disparador in (
                ("UPDATE contabilidad_asiento SET concepto = 'cambiado' WHERE id = %s", 'fpa_asiento_solo_sello_o_reverso'),
                ('DELETE FROM contabilidad_asiento WHERE id = %s', 'fpa_asiento_solo_sello_o_reverso'),
                ('UPDATE contabilidad_lineaasiento SET debe = debe + 1 WHERE asiento_id = %s', 'fpa_linea_solo_insercion'),
                ('DELETE FROM contabilidad_lineaasiento WHERE asiento_id = %s', 'fpa_linea_solo_insercion')):
            estado, mensaje = rechazado(app, consulta, [asiento.pk])
            assert estado == 'P0001' and disparador in mensaje, mensaje
    assert como_app(app, "INSERT INTO django_session (session_key, session_data, expire_date) VALUES ('prueba-de-roles', 'x', now())") == 1
    assert como_app(app, "SELECT nextval('pos_sale_id_seq') > 0") == [(True,)]
    assert como_app(app, 'SELECT count(*) > 0 FROM django_migrations') == [(True,)]
    assert rechazado(app, "UPDATE django_migrations SET name = name")[0] == '42501'
    with company_context(a):   # nada de lo anterior quedó: cada intento se deshizo
        assert sql('SELECT count(*) FROM contabilidad_cuenta WHERE nombre LIKE %s', ['% (cambiada)']) == [(0,)]


def test_la_seguridad_por_filas_aisla_con_el_rol_de_la_aplicacion(roles):
    dueno, app, _ = roles
    a, b = helpers.crear_empresa('ROLES A', plan=None), helpers.crear_empresa('ROLES B', plan=None)
    cuentas_a, cuentas_b = ac.plan_minimo(a), ac.plan_minimo(b)
    propia, ajena = cuentas_a['caja'], cuentas_b['caja']
    # ni dueño de las tablas ni BYPASSRLS: las políticas le aplican; y toda tabla con seguridad por filas la tiene forzada
    assert sql('SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = %s', [app]) == [(False, False)]
    assert sql("SELECT count(*) FILTER (WHERE relrowsecurity) > 50, count(*) FILTER (WHERE relrowsecurity AND NOT relforcerowsecurity) "
               "FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'") == [(True, 0)]
    con_filas = "SELECT count(*), count(*) FILTER (WHERE company_id <> %s) FROM contabilidad_cuenta"
    assert como_app(app, con_filas, [a.pk]) == [(0, 0)]                      # sin empresa ni plataforma: nada
    with company_context(a):
        assert como_app(app, con_filas, [a.pk]) == [(len(cuentas_a), 0)]     # solo lo suyo, sin filtrar
        assert como_app(app, 'SELECT count(*) FROM contabilidad_cuenta WHERE id = %s', [ajena.pk]) == [(0,)]
        assert como_app(app, 'UPDATE contabilidad_cuenta SET nombre = nombre WHERE id = %s', [ajena.pk]) == 0
        assert como_app(app, 'DELETE FROM contabilidad_cuenta WHERE id = %s', [ajena.pk]) == 0
        for consulta, params in (
                ('UPDATE contabilidad_cuenta SET company_id = %s WHERE id = %s', [b.pk, propia.pk]),
                ("INSERT INTO contabilidad_cuenta SELECT (jsonb_populate_record(NULL::contabilidad_cuenta, to_jsonb(c) || "
                 "jsonb_build_object('id', nextval('contabilidad_cuenta_id_seq'), 'company_id', %s::int, 'codigo', '9.9.9', "
                 "'padre_id', NULL))).* FROM contabilidad_cuenta c WHERE c.id = %s", [b.pk, propia.pk])):
            estado, mensaje = rechazado(app, consulta, params)
            assert estado == '42501' and 'row-level security' in mensaje, mensaje
        # con la seguridad por filas apagada en la sesión, la consulta falla en vez de verlo todo
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(f'SET LOCAL ROLE {connection.ops.quote_name(app)}')
                cursor.execute('SET LOCAL row_security = off')
                with pytest.raises(DatabaseError) as error:
                    cursor.execute('SELECT count(*) FROM contabilidad_cuenta')
                assert error.value.__cause__.sqlstate == '42501'
                raise Deshacer
        except Deshacer:
            pass
    with company_context(b):
        assert como_app(app, con_filas, [b.pk]) == [(len(cuentas_b), 0)]
    with platform_scope():   # el alcance de plataforma (panel, órdenes, volcados) sigue viéndolo todo
        assert como_app(app, 'SELECT count(DISTINCT company_id) FROM contabilidad_cuenta WHERE company_id IN (%s, %s)',
                        [a.pk, b.pk]) == [(2,)]


@pytest.fixture(scope='module')
def tabla_nueva(roles):
    """Una tabla que crea el dueño, como la crearía migrate: con psql, en otra sesión y confirmada. Se borra al terminar el
    archivo, no al terminar su prueba: nextval y setval toman el candado de la secuencia para la transacción ENTERA de la
    prueba (PostgreSQL lo asigna a la transacción principal, no al punto de guardado que se deshace), y un DROP TABLE desde
    otra sesión dentro de la prueba esperaba ese candado hasta el lock_timeout (así falló la pasada del 17/11 08:56)."""
    dueno, app, _ = roles
    nombre = 'fpa_prueba_privilegios'
    psql(f'CREATE TABLE public.{nombre} (id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, nota text NOT NULL)',
         dueno, app, guion=False)
    try:
        yield nombre
    finally:
        psql(f'DROP TABLE IF EXISTS public.{nombre}', dueno, app, guion=False)


def test_una_tabla_nueva_del_dueno_nace_utilizable_por_la_aplicacion(roles, tabla_nueva):
    """Lo que hace migrate con el rol dueño: la tabla y su secuencia nacen con los privilegios por defecto, sin repetir
    privilegios.sql."""
    dueno, app, propias = roles
    assert faltas(dueno, app) == propias
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(f'SET LOCAL ROLE {connection.ops.quote_name(app)}')
            cursor.execute(f"INSERT INTO {tabla_nueva} (nota) VALUES ('uno'), ('dos')")
            cursor.execute(f"UPDATE {tabla_nueva} SET nota = 'tres' WHERE nota = 'dos'")
            cursor.execute(f"DELETE FROM {tabla_nueva} WHERE nota = 'uno'")
            cursor.execute(f'SELECT nota FROM {tabla_nueva}')
            assert cursor.fetchall() == [('tres',)]
            raise Deshacer
    except Deshacer:
        pass
    for orden in (f'TRUNCATE {tabla_nueva}', f'DROP TABLE {tabla_nueva}', f'ALTER TABLE {tabla_nueva} ADD COLUMN otra integer',
                  f"SELECT setval('{tabla_nueva}_id_seq', 5)"):
        assert rechazado(app, orden)[0] == '42501', orden


def test_retirar_privilegios_vuelve_a_un_solo_rol(roles):
    dueno, app, propias = roles
    base = connection.settings_dict['NAME']
    psql('retirar-privilegios.sql', dueno, app)
    try:
        del_rol = '(SELECT oid FROM pg_roles WHERE rolname = %s)'
        assert sql(f'SELECT count(*) FROM pg_class c, aclexplode(c.relacl) x WHERE x.grantee = {del_rol}', [app]) == [(0,)]
        assert sql(f'SELECT count(*) FROM pg_default_acl d, aclexplode(d.defaclacl) x WHERE x.grantee = {del_rol}', [app]) == [(0,)]
        # nada concedido al rol: solo le queda lo de PUBLIC (entrar y usar el esquema), como a cualquier rol antes de separar
        assert sql("SELECT has_table_privilege(%s, 'pos_sale', 'SELECT, INSERT, UPDATE, DELETE'), "
                   "has_sequence_privilege(%s, 'pos_sale_id_seq', 'USAGE')", [app, app]) == [(False, False)]
        assert sql("SELECT count(*) FROM pg_database d, aclexplode(d.datacl) x WHERE d.datname = %s AND x.grantee = 0 "
                   "AND x.privilege_type IN ('CONNECT', 'TEMPORARY')", [base]) == [(2,)]
        vistas = faltas(dueno, app)
        assert f'base {base}: PUBLIC tiene TEMPORARY' in vistas and 'tabla pos_sale: el rol de la aplicación no tiene SELECT' in vistas
        psql('retirar-privilegios.sql', dueno, app)   # repetirlo no falla
    finally:
        psql('privilegios.sql', dueno, app)           # como lo dejó la preparación, para lo que venga después en el archivo
    assert faltas(dueno, app) == propias
