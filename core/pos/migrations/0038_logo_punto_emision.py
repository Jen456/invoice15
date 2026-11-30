"""Logo propio (opcional) de cada punto de emisión: columna nueva NULL, sin tocar los datos existentes (todos los puntos
siguen sin logo y sus comprobantes llevan el de la empresa). En PostgreSQL es un ALTER TABLE ADD COLUMN sin valor por
defecto: no reescribe la tabla. La tabla ya tiene RLS (pos_emissionpoint); la columna nueva queda bajo la misma política.

Vuelta: quita la columna (los archivos subidos quedan en disco sin referencia).
"""
import core.tenancy.storage
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pos', '0037_precio_con_iva_del_catalogo'),
    ]

    operations = [
        migrations.AddField(
            model_name='emissionpoint',
            name='logo',
            field=models.ImageField(blank=True, null=True, upload_to=core.tenancy.storage.CompanyPath('logo'), verbose_name='Logo del punto de emisión'),
        ),
    ]
