"""Identidad propia (opcional) de cada establecimiento: logo y nombre comercial. Columnas nuevas sin tocar los datos
existentes: ningún establecimiento tiene identidad propia y sus comprobantes siguen con el logo y el nombre comercial de la
empresa. En PostgreSQL, `logo` es un ADD COLUMN NULL y `tradename` un ADD COLUMN con DEFAULT '' constante (db_default), que
desde PostgreSQL 11 no reescribe la tabla; el DEFAULT queda en la base para que el código anterior (despliegue en curso,
migraciones de datos con modelos históricos) siga pudiendo insertar establecimientos. La tabla ya tiene RLS
(pos_establishment); las columnas quedan bajo la misma política. lock_timeout de 5 s (como pos 0036 y proformas 0005): si
otra transacción retiene la tabla (p. ej. una emisión lenta al SRI), la migración falla sin cambiar nada (el despliegue se
detiene con la versión anterior en servicio) en lugar de dejar en cola a las demás consultas.

Vuelta: quita las dos columnas (los archivos subidos quedan en disco sin referencia).
"""
import core.tenancy.storage
from django.db import migrations, models


def limite_de_espera(apps, schema_editor):
    """PostgreSQL: no esperar más de 5 s por el bloqueo de una tabla (dura solo esta transacción)."""
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '5s'")


class Migration(migrations.Migration):

    dependencies = [
        ('pos', '0037_precio_con_iva_del_catalogo'),
    ]

    operations = [
        migrations.RunPython(limite_de_espera, migrations.RunPython.noop),
        migrations.AddField(
            model_name='establishment',
            name='tradename',
            field=models.CharField(blank=True, db_default='', default='', max_length=50, verbose_name='Nombre comercial del establecimiento'),
        ),
        migrations.AddField(
            model_name='establishment',
            name='logo',
            field=models.ImageField(blank=True, null=True, upload_to=core.tenancy.storage.CompanyPath('logo'), verbose_name='Logo del establecimiento'),
        ),
    ]
