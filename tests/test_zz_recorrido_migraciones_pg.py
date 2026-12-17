"""Las tres migraciones del recorrido contable en PostgreSQL: contabilidad 0017 (search_path de las funciones del libro),
contabilidad 0018 (módulos del menú y permisos del asiento) y tenancy 0016 (acciones de auditoría).

- 0017: las seis funciones de los disparadores quedan con `search_path = <esquema>, pg_temp`; una tabla temporal con el
  nombre de una del libro ya no la tapa (y sin la migración sí: la misma prueba, con la vuelta aplicada dentro de una
  transacción que se deshace, deja pasar la línea en un asiento sellado); la vuelta y otra ida; lo que cuesta por fila.
- Las tres, de vuelta y de ida sobre una instalación con menú, anotando tras cada sentencia de `migrate` todos los
  bloqueos de tabla de su transacción (pg_locks de su propio proceso, de cualquier modo): ninguna toma un bloqueo que
  choque con lecturas o escrituras de la versión publicada sobre las tablas que ya existían. 0017 y tenancy 0016 no tocan
  ninguna tabla; 0018 solo escribe filas del menú y de los roles.

Transaccionales (`transaction=True`: cada migración confirma, como en `migrate`) y al final de la suite (`test_zz_*`); al
terminar, la base queda migrada hasta las hojas del grafo pase lo que pase."""
import importlib
import time

import pytest
from django.apps import apps
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from core.contabilidad.models import LineaAsiento
from core.security.models import Module
from core.tenancy.context import company_context
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Funciones, disparadores y bloqueos de PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]

FUNCIONES = {'fpa_linea_solo_insercion', 'fpa_linea_en_asiento_abierto', 'fpa_asiento_solo_sello_o_reverso',
             'fpa_asiento_nace_abierto', 'fpa_asiento_sellado', 'fpa_evento_solo_insercion'}
RECORRIDO = ['/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/', '/contabilidad/diario/',
             '/contabilidad/mayor/', '/contabilidad/balance/']
BUSQUEDA = ('contabilidad', '0017_funciones_libro_search_path')
MODULOS = ('contabilidad', '0018_modulos_del_recorrido')
ACCIONES = ('tenancy', '0016_acciones_asientos')
# Los modos que no chocan con leer ni con escribir filas (SELECT, INSERT, UPDATE, DELETE): lo único que puede tomar una
# migración que convive con la versión publicada atendiendo.
SUAVES = {'AccessShareLock', 'RowShareLock', 'RowExclusiveLock'}
# Tablas en las que 0018 escribe o lee: el menú, los roles y sus permisos (y la anotación de `migrate`).
DEL_MENU = {'security_module', 'security_module_permissions', 'security_moduletype', 'security_groupmodule', 'auth_group',
            'auth_group_permissions', 'auth_permission', 'django_content_type', 'django_migrations'}


@pytest.fixture
def libro():
    empresa = helpers.crear_empresa('BUSQUEDA A', plan=None)
    return empresa, ac.plan_minimo(empresa)


def lineas(cuentas, importe=10):
    return [(cuentas['caja'], importe, 0), (cuentas['capital'], 0, importe)]


def configuracion():
    """{función: proconfig} de las seis funciones del libro."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT p.proname, p.proconfig FROM pg_proc p WHERE p.proname = ANY (%s) AND pg_function_is_visible(p.oid)',
                       [sorted(FUNCIONES)])
        return dict(cursor.fetchall())


def esquema():
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_schema()')
        return cursor.fetchone()[0]


def linea_suelta(empresa, asiento, cuenta, orden=9):
    return LineaAsiento(company=empresa, asiento_id=asiento.pk, orden=orden, cuenta=cuenta, debe=1, haber=0, fecha=asiento.fecha,
                        anio=asiento.anio, mes=asiento.mes)


def tapar_el_asiento(asiento, empresa):
    """Una tabla temporal `contabilidad_asiento` con el mismo asiento «sin sellar». Devuelve False si el rol de las pruebas
    no puede crear tablas temporales (entonces el ataque ya está cerrado por privilegios)."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('CREATE TEMP TABLE contabilidad_asiento (id bigint, company_id bigint, sellado boolean) ON COMMIT DROP')
            cursor.execute('INSERT INTO pg_temp.contabilidad_asiento VALUES (%s, %s, false)', [asiento.pk, empresa.pk])
    except DatabaseError as error:
        if getattr(error.__cause__, 'sqlstate', None) == '42501':
            return False
        raise
    return True


def test_las_seis_funciones_buscan_solo_en_su_esquema(libro):
    assert configuracion() == {nombre: [f'search_path={esquema()}, pg_temp'] for nombre in FUNCIONES}
    migracion = importlib.import_module('core.contabilidad.migrations.0017_funciones_libro_search_path')
    assert set(migracion.FUNCIONES) == FUNCIONES
    # La vuelta las deja como las creó 0014 y otra ida las vuelve a fijar; repetir la ida no cambia nada.
    with transaction.atomic():
        with connection.schema_editor() as editor:
            migracion.backwards(apps, editor)
        assert configuracion() == dict.fromkeys(FUNCIONES)
        for _ in range(2):
            with connection.schema_editor() as editor:
                migracion.forwards(apps, editor)
            assert configuracion() == {nombre: [f'search_path={esquema()}, pg_temp'] for nombre in FUNCIONES}
        transaction.set_rollback(True)
    # Con el search_path fijado el libro sigue funcionando por el servicio: contabilizar sella y reversar marca el par.
    empresa, cuentas = libro
    ac.inicio_directo(empresa)
    asiento = ac.contabilizar(empresa, lineas(cuentas))
    reverso, repetido = ac.reversar(empresa, asiento)
    assert asiento.sellado and reverso.reversa_de_id == asiento.pk and repetido is False


def test_una_tabla_temporal_no_tapa_las_del_libro(libro):
    """El ataque que cierra 0017: con un `contabilidad_asiento` temporal «sin sellar» delante, el disparador de las líneas
    leía la temporal y aceptaba una línea en un asiento sellado. Ahora lee la tabla de verdad y la rechaza."""
    empresa, cuentas = libro
    sellado = ac.asiento_directo(empresa, lineas(cuentas))
    migracion = importlib.import_module('core.contabilidad.migrations.0017_funciones_libro_search_path')

    def insertar():
        with transaction.atomic():
            return LineaAsiento.objects.bulk_create([linea_suelta(empresa, sellado, cuentas['caja'])])

    with transaction.atomic():
        if not tapar_el_asiento(sellado, empresa):
            pytest.skip('El rol de las pruebas no puede crear tablas temporales: el ataque ya está cerrado por privilegios')
        with company_context(empresa):
            with pytest.raises(DatabaseError) as error, transaction.atomic():
                insertar()
            assert 'fpa_linea_en_asiento_abierto' in str(error.value) and 'ya está sellado' in str(error.value)
        transaction.set_rollback(True)

    # Control: sin la migración (su vuelta, dentro de una transacción que se deshace) el mismo ataque pasa.
    with transaction.atomic():
        with connection.schema_editor() as editor:
            migracion.backwards(apps, editor)
        assert tapar_el_asiento(sellado, empresa)
        with company_context(empresa):
            insertar()
            with connection.cursor() as cursor:   # por SQL y con el esquema: el ORM vería la temporal
                cursor.execute(f'SELECT count(*) FROM {connection.ops.quote_name(esquema())}.contabilidad_lineaasiento '
                               'WHERE asiento_id = %s', [sellado.pk])
                assert cursor.fetchone()[0] == 3   # las dos del asiento sellado y la que se coló
        transaction.set_rollback(True)

    assert configuracion() == {nombre: [f'search_path={esquema()}, pg_temp'] for nombre in FUNCIONES}
    with company_context(empresa):
        assert LineaAsiento.objects.filter(asiento=sellado).count() == 2


@pytest.mark.tiempos
def test_lo_que_cuesta_por_fila(libro):
    """5 000 líneas en un asiento abierto, con el search_path fijado y sin él (en una transacción que se deshace): el
    disparador `fpa_linea_en_asiento_abierto` corre una vez por fila y fijar el search_path le añade guardar y reponer un
    ajuste en cada llamada. Se mide y se informa; el margen es holgado porque la máquina es compartida."""
    empresa, cuentas = libro
    migracion = importlib.import_module('core.contabilidad.migrations.0017_funciones_libro_search_path')
    columnas = [campo.column for campo in LineaAsiento._meta.concrete_fields if campo.column not in ('id', 'orden')]
    lista = ', '.join(connection.ops.quote_name(columna) for columna in columnas)
    filas = 5000

    def medir():
        abierto = ac.asiento_directo(empresa, lineas(cuentas), sellar=False)
        with company_context(empresa), connection.cursor() as cursor:
            cursor.execute('SELECT id FROM contabilidad_lineaasiento WHERE asiento_id = %s ORDER BY orden LIMIT 1', [abierto.pk])
            modelo = cursor.fetchone()[0]
            inicio = time.monotonic()
            cursor.execute(f'INSERT INTO contabilidad_lineaasiento ({lista}, orden) SELECT {lista}, serie '
                           'FROM contabilidad_lineaasiento, generate_series(10, %s) AS serie WHERE id = %s',
                           [filas + 9, modelo])
            assert cursor.rowcount == filas
            return time.monotonic() - inicio

    with transaction.atomic():
        con = min(medir() for _ in range(3))
        with connection.schema_editor() as editor:
            migracion.backwards(apps, editor)
        sin = min(medir() for _ in range(3))
        transaction.set_rollback(True)
    por_fila = (con - sin) / filas * 1_000_000
    print(f'\n0017 · {filas} líneas: {con * 1000:.0f} ms con search_path, {sin * 1000:.0f} ms sin él '
          f'({por_fila:+.1f} µs por fila)')
    assert con < sin * 3 + 0.5


class Registro:
    """Tras cada sentencia de `migrate`, todos los bloqueos de tabla (de cualquier modo) que tiene su transacción sobre las
    tablas de la aplicación, y en qué migración va."""

    def __init__(self):
        self.actual, self.bloqueos, self.sentencias = None, {}, {}

    def paso(self, accion, migracion=None, fake=False):
        if accion in ('apply_start', 'unapply_start'):
            self.actual = (accion.split('_')[0], migracion.app_label, migracion.name)
            self.bloqueos.setdefault(self.actual, set())
            self.sentencias.setdefault(self.actual, [])

    def __call__(self, execute, sql, params, many, context):
        resultado = execute(sql, params, many, context)
        if self.actual is not None:
            with connection.connection.cursor() as cursor:   # cursor de psycopg: no pasa por los envoltorios
                cursor.execute("SELECT c.relname, l.mode FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
                               "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE l.pid = pg_backend_pid() AND l.granted "
                               "AND l.locktype = 'relation' AND c.relkind = 'r' AND n.nspname = current_schema()")
                self.bloqueos[self.actual] |= set(cursor.fetchall())
            self.sentencias[self.actual].append(' '.join(str(sql).split())[:200])
        return resultado

    def migrar(self, destinos):
        with connection.execute_wrapper(self):
            ejecutor = MigrationExecutor(connection, progress_callback=self.paso)
            ejecutor.migrate(destinos or ejecutor.loader.graph.leaf_nodes())


@pytest.fixture
def hojas_al_terminar():
    try:
        yield
    finally:
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        assert MigrationRecorder(connection).migration_qs.filter(app='contabilidad', name=MODULOS[1]).exists()


def test_bloqueos_de_las_tres_migraciones_sobre_una_instalacion_con_menu(hojas_al_terminar, tmp_path):
    if not Module.objects.exists():   # las pruebas transaccionales anteriores vacían la base: se instala otra vez el menú
        call_command('start_installation', admin_correo='admin@example.com', archivo_credenciales=str(tmp_path / 'admin.txt'))
    assert Module.objects.filter(url__in=RECORRIDO).count() == 6
    kardex = sorted(Module.objects.get(url='/contabilidad/kardex/').permissions.values_list('codename', flat=True))
    vuelta, ida = Registro(), Registro()
    vuelta.migrar([('contabilidad', '0016_claves_hacia_tablas_anteriores'), ('tenancy', '0015_acciones_apertura')])
    assert set(vuelta.bloqueos) == {('unapply', *MODULOS), ('unapply', *BUSQUEDA), ('unapply', *ACCIONES)}
    assert not Module.objects.filter(url__in=RECORRIDO).exists()
    assert configuracion() == dict.fromkeys(FUNCIONES)
    ida.migrar(None)
    assert set(ida.bloqueos) == {('apply', *BUSQUEDA), ('apply', *MODULOS), ('apply', *ACCIONES)}
    assert sorted(Module.objects.filter(url__in=RECORRIDO).values_list('url', flat=True)) == sorted(RECORRIDO)
    assert sorted(Module.objects.get(url='/contabilidad/kardex/').permissions.values_list('codename', flat=True)) == kardex
    assert configuracion() == {nombre: [f'search_path={esquema()}, pg_temp'] for nombre in FUNCIONES}

    for sentido, registro in (('unapply', vuelta), ('apply', ida)):
        for migracion in (BUSQUEDA, MODULOS, ACCIONES):
            bloqueos = registro.bloqueos[(sentido, *migracion)]
            print(f'\n{sentido} {".".join(migracion)}: {len(registro.sentencias[(sentido, *migracion)])} sentencias; '
                  f'bloqueos de tabla: {sorted(bloqueos) or "ninguno"}')
            # Ninguna toma un modo que choque con las lecturas o las escrituras de filas de quien atiende.
            assert {modo for _, modo in bloqueos} <= SUAVES, (sentido, migracion, sorted(bloqueos))
        # 0017 y tenancy 0016 no tocan ninguna tabla: solo la anotación de `migrate`.
        for migracion in (BUSQUEDA, ACCIONES):
            assert {tabla for tabla, _ in registro.bloqueos[(sentido, *migracion)]} <= {'django_migrations'}, (sentido, migracion)
        # 0018 solo toca el menú y los roles: ninguna tabla de las empresas (ventas, compras, libro, kardex…).
        assert {tabla for tabla, _ in registro.bloqueos[(sentido, *MODULOS)]} <= DEL_MENU, sentido
        # 0017 es solo ALTER FUNCTION (seis) y tenancy 0016 no ejecuta DDL (cambia las opciones del campo, no la columna).
        del_esquema = [s for s in registro.sentencias[(sentido, *ACCIONES)] if s.upper().startswith(('ALTER', 'CREATE', 'DROP'))]
        assert del_esquema == [], del_esquema
        de_funcion = [s for s in registro.sentencias[(sentido, *BUSQUEDA)] if s.upper().startswith(('ALTER', 'CREATE', 'DROP'))]
        assert len(de_funcion) == 6 and all(s.startswith('ALTER FUNCTION') for s in de_funcion), de_funcion
