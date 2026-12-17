"""Cierre comercial · rendimiento: índices (empresa, fecha de registro) de ventas, compras y cuentas por cobrar, las
tablas en que los listados por rango de fechas recorrían todas las filas (EXPLAIN con el volumen de prueba en
cierre-comercial/optimizacion.md). Solo aditiva y reversible; las tablas de producción son pequeñas (AddIndex normal)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pos', '0039_cc_cartera'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='sale',
            index=models.Index(fields=['company', 'date_joined'], name='venta_registro'),
        ),
        migrations.AddIndex(
            model_name='purchase',
            index=models.Index(fields=['company', 'date_joined'], name='compra_registro'),
        ),
        migrations.AddIndex(
            model_name='ctascollect',
            index=models.Index(fields=['company', 'date_joined'], name='cxc_registro'),
        ),
    ]
