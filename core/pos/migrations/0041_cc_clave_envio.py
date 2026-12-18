"""Cierre comercial · clave del envío (idempotencia) de la factura, la nota de crédito y el gasto emitidos por la pantalla:
columna nula (los documentos existentes y los que llegan sin clave quedan en NULL; el código anterior inserta sin ella) y
restricción única parcial por empresa. Solo aditiva y reversible."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pos', '0040_cc_indices_fechas'),
    ]

    operations = [
        migrations.AddField(
            model_name='sale',
            name='clave_envio',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddField(
            model_name='creditnote',
            name='clave_envio',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddField(
            model_name='expenses',
            name='clave_envio',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddConstraint(
            model_name='sale',
            constraint=models.UniqueConstraint(condition=models.Q(('clave_envio__isnull', False)), fields=('company', 'clave_envio'),
                                               name='venta_clave_envio_unica'),
        ),
        migrations.AddConstraint(
            model_name='creditnote',
            constraint=models.UniqueConstraint(condition=models.Q(('clave_envio__isnull', False)), fields=('company', 'clave_envio'),
                                               name='nota_credito_clave_envio_unica'),
        ),
        migrations.AddConstraint(
            model_name='expenses',
            constraint=models.UniqueConstraint(condition=models.Q(('clave_envio__isnull', False)), fields=('company', 'clave_envio'),
                                               name='gasto_clave_envio_unica'),
        ),
    ]
