"""Cierre comercial · cartera: clave de idempotencia del pago de cuentas por pagar (nula en los pagos existentes) e índices
parciales de vencimientos de cuentas por cobrar y por pagar con saldo. Solo aditiva y reversible."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pos', '0038_identidad_establecimiento'),
    ]

    operations = [
        migrations.AddField(
            model_name='paymentsdebtspay',
            name='clave',
            field=models.CharField(blank=True, editable=False, max_length=40, null=True,
                                   verbose_name='Clave del envío (idempotencia)'),
        ),
        migrations.AddConstraint(
            model_name='paymentsdebtspay',
            constraint=models.UniqueConstraint(condition=models.Q(('clave__isnull', False)), fields=('company', 'clave'),
                                               name='pago_cxp_clave_unica'),
        ),
        migrations.AddIndex(
            model_name='ctascollect',
            index=models.Index(condition=models.Q(('saldo__gt', 0)), fields=['company', 'end_date'], name='cxc_vence_con_saldo'),
        ),
        migrations.AddIndex(
            model_name='debtspay',
            index=models.Index(condition=models.Q(('saldo__gt', 0)), fields=['company', 'end_date'], name='cxp_vence_con_saldo'),
        ),
    ]
