# Datos ficticios de la vista previa del cierre comercial (solo SQLite local). Firma .p12 ficticia, clientes, proveedores,
# productos, una cotización aceptada, un usuario Vendedor, un XML de compra recibido y un pago de suscripción ficticio.
import json
import os
import re
import sys
from datetime import timedelta
from pathlib import Path

from django.core.files.base import ContentFile
from django.utils import timezone

sys.path.insert(0, '.')
from tests import ayuda_compras, fabricas_recibidos as recibidos, helpers  # noqa: E402
from tests.ayudas_proformas import crear_proforma, datos_ejemplo, productos_por_tarifa  # noqa: E402
from tests.test_firma_sri import CLAVE, generar_p12  # noqa: E402
from core.pos.models import Client, Company, Product, Provider  # noqa: E402
from core.proformas.models import Proforma  # noqa: E402
from core.suscripciones.models import Payment, Plan  # noqa: E402
from core.tenancy.context import company_context  # noqa: E402
from core.tenancy.models import ROLE_SELLER  # noqa: E402
from core.user.models import User  # noqa: E402

P = Path(os.environ['FPA_PREVIA'])
hoy = timezone.localdate()
empresa = Company.objects.get(ruc='0990000000001')
dueno = User.objects.get(username='dueno.demo')
empresa.electronic_signature.save('firma.p12', ContentFile(generar_p12()[0]), save=False)
empresa.electronic_signature_key = CLAVE
empresa.save()


def cliente(usuario, numero, nombre):   # idempotente: la semilla puede repetirse sobre la misma base
    with company_context(empresa):
        existente = Client.objects.filter(dni=ayuda_compras.cedula(numero)).first()
    if existente:
        return existente
    c = helpers.crear_cliente(usuario, empresa, ayuda_compras.cedula(numero), f'09{numero:08d}')
    User.objects.filter(pk=c.user_id).update(names=nombre, email=f'{usuario}@example.test')
    return c


comprador = cliente('comprador.previa', 4401, 'COMPRADOR FICTICIO PREVIA')
devuelto = cliente('devuelto.previa', 4402, 'CLIENTE DEVUELTO FICTICIO')
(P / 'sri-simulado' / 'devolver.txt').write_text(devuelto.dni)
productos = productos_por_tarifa(empresa)
with company_context(empresa):
    cotizacion = Proforma.objects.filter(estado='aceptada').order_by('pk').first()
    mercaderia = Product.objects.filter(code='MERC-PREVIA').first()
    proveedor = Provider.objects.filter(name='PROVEEDOR PREVIA S.A.').first()
    emisor = Provider.objects.filter(ruc=recibidos.RUC_EMISOR).first()
cotizacion = cotizacion or crear_proforma(empresa, dueno, datos_ejemplo(productos, cliente=comprador), estado='aceptada')
mercaderia = mercaderia or ayuda_compras.crear_producto(empresa, codigo='MERC-PREVIA', inventariado=True, tarifa='4', stock=0)
proveedor = proveedor or ayuda_compras.crear_proveedor(empresa, tipo='04', ruc=ayuda_compras.cedula(4405) + '001',
                                                       nombre='PROVEEDOR PREVIA S.A.', correo='proveedor@example.test')
if emisor is None:
    ayuda_compras.crear_proveedor(empresa, tipo='04', ruc=recibidos.RUC_EMISOR, nombre='PROVEEDOR FICTICIO S.A.')
vendedor = User.objects.filter(username='vendedor.demo').first() or helpers.crear_usuario('vendedor.demo', empresa, ROLE_SELLER)
(P / 'vendedor.txt').write_text(f'Usuario: vendedor.demo\nContraseña: {helpers.CLAVE}\n')
with company_context(empresa):
    servicio = Product.objects.get(code='FORMATEO85451')
    merc = Product.objects.get(pk=mercaderia.pk)
# XML de una compra recibida (ficticio) y su autorización para el SRI simulado.
factura = recibidos.factura(receptor_id=empresa.ruc, receptor_nombre=empresa.business_name, fecha=hoy, secuencial='000000777')
clave = re.search(r'<claveAcceso>(\d+)</claveAcceso>', factura)[1]
(P / 'sri-simulado' / f'{clave}.xml').write_text(factura)
(P / 'compra-recibida.xml').write_bytes(recibidos.autorizacion(factura).encode())
plan = Plan.objects.get(code='plan-1000')
estado = next(s for s, _ in Payment.STATUS if s.startswith('aprob') or s.startswith('confirm'))
pago = Payment.objects.filter(client_tx_id='PREVIA-0001').first() or Payment.objects.create(company=empresa, plan=plan, user=dueno, client_tx_id='PREVIA-0001', amount_cents=2300,
                              base_cents=2000, iva_cents=300, iva_rate=15, status=estado, confirmed_at=timezone.now(),
                              payphone_transaction_id='PREVIA-TX-0001', authorization_code='FICTICIO',
                              note='Vista previa: pago ficticio, sin cobro')
datos = {'empresa': empresa.pk, 'cotizacion': cotizacion.pk, 'cotizacion_numero': cotizacion.numero_completo,
         'cotizacion_total': str(cotizacion.total), 'cliente': comprador.pk, 'cliente_dni': comprador.dni,
         'devuelto': devuelto.pk, 'proveedor': proveedor.pk, 'mercaderia': merc.pk, 'mercaderia_pvp': str(merc.pvp),
         'servicio': servicio.pk, 'servicio_pvp': str(servicio.pvp), 'clave_xml': clave, 'xml': str(P / 'compra-recibida.xml'),
         'pago': str(pago.uuid), 'pago_estado': estado, 'hoy': hoy.isoformat(), 'nueva_cedula': ayuda_compras.cedula(4403),
         'cedula_transportista': ayuda_compras.cedula(4404)}
(P / 'datos.json').write_text(json.dumps(datos, ensure_ascii=False, indent=1))
print('SEMILLA', datos)
