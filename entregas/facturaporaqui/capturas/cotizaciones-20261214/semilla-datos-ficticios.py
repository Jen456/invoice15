# Vista previa de «Cotizaciones en Comprobantes emitidos»: cotizaciones ficticias de la empresa de demostración.
import json
from datetime import timedelta
from django.utils import timezone
from core.pos.models import Company
from core.proformas import servicios
from core.proformas.models import Proforma
from core.tenancy.context import company_context
from core.user.models import User
e, u, hoy = Company.objects.get(pk=1), User.objects.get(username='dueno.demo'), timezone.localdate()
def datos(cliente, lineas, cond):
    return {'cliente': cliente, 'cliente_nombre': '', 'cliente_identificacion': '', 'cliente_correo': '', 'cliente_telefono': '',
            'cliente_direccion': '', 'fecha': hoy.isoformat(), 'valida_hasta': (hoy + timedelta(days=15)).isoformat(),
            'forma_pago_sugerida': '20', 'medio_pago_sugerido': 'transferencia', 'condiciones': cond,
            'lineas': json.dumps([{'product': p, 'cant': c, 'precio_con_iva': pr, 'dscto': d, 'descripcion': ''} for p, c, pr, d in lineas])}
CASOS = (('aceptada', 3, [(12, 3, '11.50', 0), (8, 2, '7.43', 5), (11, 1, '15.00', 0)], 'Entrega en 48 horas. Validez 15 días.'),
         ('enviada', 2, [(6, 4, '3.94', 0), (9, 1, '5.20', 0)], 'Pago por transferencia.'),
         ('borrador', 3, [(1, 10, '2.06', 0)], ''),
         ('rechazada', 2, [(5, 6, '3.12', 10)], ''),
         ('aceptada', 2, [(10, 12, '2.76', 0), (3, 5, '0.94', 0)], 'Entrega inmediata.'))
with company_context(e):
    if not Proforma.objects.exists():
        for estado, cliente, lineas, cond in CASOS:
            p = servicios.crear(datos(cliente, lineas, cond), u)
            if estado != 'borrador':
                Proforma.objects.filter(pk=p.pk).update(estado=estado, enviada_en=timezone.now(),
                    **({'aceptada_en': timezone.now()} if estado == 'aceptada' else {}),
                    **({'rechazada_en': timezone.now()} if estado == 'rechazada' else {}))
    print('SEMILLA', list(Proforma.objects.order_by('pk').values_list('pk', 'numero_completo', 'estado', 'total')))
