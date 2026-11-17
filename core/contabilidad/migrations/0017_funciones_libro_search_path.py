"""Las seis funciones de los disparadores del libro (contabilidad 0014) buscan sus tablas solo en el esquema donde viven y,
al final, en el temporal: `ALTER FUNCTION … SET search_path = <esquema>, pg_temp`. En SQLite no hace nada.

Las funciones nombran `contabilidad_asiento`, `contabilidad_cuenta` y `contabilidad_lineaasiento` sin esquema, y PostgreSQL
busca primero en el esquema temporal de la sesión. Quien pudiera crear tablas temporales podía tapar una de ellas con otra
del mismo nombre: con un `contabilidad_asiento` temporal «sin sellar», `fpa_linea_en_asiento_abierto` aceptaba una línea
en un asiento ya sellado; con un `contabilidad_lineaasiento` temporal, `fpa_asiento_solo_sello_o_reverso` sellaba un
asiento que no cuadra. Con el `search_path` fijado en la función, la temporal queda detrás de la tabla de verdad y nunca
la tapa. Es defensa propia del libro: vale también en una base restaurada sin el reparto de privilegios (que además
quita `TEMP` al rol de la aplicación).

El esquema es aquel en el que está `contabilidad_asiento` (el de las migraciones: `public` en todas las instalaciones),
leído del catálogo en vez de escrito a mano. `ALTER FUNCTION` solo toca la fila de la función en `pg_proc`: no bloquea
ninguna tabla, ni las del libro ni las anteriores, y no reescribe nada. La vuelta deja las funciones como las creó 0014
(`RESET search_path`)."""
from django.db import migrations

FUNCIONES = ('fpa_linea_solo_insercion', 'fpa_linea_en_asiento_abierto', 'fpa_asiento_solo_sello_o_reverso',
             'fpa_asiento_nace_abierto', 'fpa_asiento_sellado', 'fpa_evento_solo_insercion')
TABLA = 'contabilidad_asiento'


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace '
                       'WHERE c.oid = to_regclass(%s)', [TABLA])
        fila = cursor.fetchone()
    if fila is None:
        raise RuntimeError(f'No se encuentra la tabla {TABLA}: contabilidad 0011 debe estar aplicada.')
    esquema = schema_editor.quote_name(fila[0])
    for nombre in FUNCIONES:
        # params=None: el texto va tal cual.
        schema_editor.execute(f'ALTER FUNCTION {esquema}.{nombre}() SET search_path = {esquema}, pg_temp', None)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    for nombre in FUNCIONES:
        schema_editor.execute(f'ALTER FUNCTION {nombre}() RESET search_path', None)


class Migration(migrations.Migration):

    dependencies = [('contabilidad', '0016_claves_hacia_tablas_anteriores')]

    operations = [migrations.RunPython(forwards, backwards)]
