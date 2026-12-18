"""Cierre comercial · clave del envío (idempotencia) de la nota de débito y de la guía de remisión emitidas por la pantalla,
como la de la factura (pos 0041): columna nula (los documentos existentes y los que llegan sin clave quedan en NULL; el
código anterior inserta sin ella) y restricción única parcial por empresa. Solo aditiva y reversible."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('comprobantes', '0023_modulo_retenciones_recibidas'),
    ]

    operations = [
        migrations.AddField(
            model_name='notadebito',
            name='clave_envio',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddField(
            model_name='guiaremision',
            name='clave_envio',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddConstraint(
            model_name='notadebito',
            constraint=models.UniqueConstraint(condition=models.Q(('clave_envio__isnull', False)), fields=('company', 'clave_envio'),
                                               name='nota_debito_clave_envio_unica'),
        ),
        migrations.AddConstraint(
            model_name='guiaremision',
            constraint=models.UniqueConstraint(condition=models.Q(('clave_envio__isnull', False)), fields=('company', 'clave_envio'),
                                               name='guia_clave_envio_unica'),
        ),
    ]
