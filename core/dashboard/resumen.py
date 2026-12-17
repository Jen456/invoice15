"""Datos del panel de inicio (cierre comercial, inicio-reportes).

Todo con consultas agregadas acotadas a la empresa activa (gestor TenantManager): ninguna consulta por fila, por mes
ni por tarjeta. Solo lee datos que ya existen; no cambia cálculos fiscales.
- serie_compras_ventas(anio): «Ventas» = facturas autorizadas en producción − sus notas de crédito, por mes de la fecha
  efectiva de emisión (el mismo criterio que el reporte de Resultados con alcance «declarables»): un intento rechazado
  y su reemisión ya no suman dos veces. «Compras» conserva su criterio (fecha de registro, la NC 04 resta).
- resumen(permisos): indicadores, pendientes y alertas; cada bloque solo si el rol tiene el permiso de su pantalla.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce, ExtractMonth
from django.urls import reverse
from django.utils import timezone

from core.pos import consultas
from core.pos.choices import ESTADOS_DECLARABLES_VENTA
from core.pos.compras import subtotal_con_signo
from core.reports import provisional

# Permisos que abren cada bloque (los de la pantalla a la que enlaza).
PERMISOS = ('view_sale', 'add_sale', 'view_ctas_collect', 'view_debts_pay', 'view_product', 'view_documentoimportado',
            'change_company')
ULTIMOS = 5                 # comprobantes pendientes que se listan
DIAS_AVISO_FIRMA = 30       # la firma «por vencer» desde 30 días antes
CACHE_FIRMA = 12 * 3600     # la fecha de vencimiento del .p12 se lee como mucho dos veces al día
CERO = Decimal('0.00')
_DECIMAL = DecimalField(max_digits=14, decimal_places=2)


def _texto(valor):
    return f'{(valor or CERO):.2f}'


def _por_mes(queryset, campo_fecha, importe):
    filas = (queryset.order_by().annotate(mes=ExtractMonth(campo_fecha)).values('mes')
             .annotate(total=Coalesce(Sum(importe), Value(CERO), output_field=_DECIMAL)))
    return {fila['mes']: fila['total'] for fila in filas}


def serie_compras_ventas(anio):
    """[{'name': 'Ventas', 'data': [12 floats]}, {'name': 'Compras', ...}] en 3 consultas, sea cual sea el año."""
    from core.pos.models import Purchase
    desde, hasta = date(anio, 1, 1), date(anio, 12, 31)
    ventas = _por_mes(consultas.ventas('declarables', desde, hasta), 'fecha_efectiva', 'total')
    notas = _por_mes(consultas.notas_credito('declarables', desde, hasta), 'fecha_efectiva', 'total')
    compras = _por_mes(Purchase.objects.filter(date_joined__range=[desde, hasta]), 'date_joined', subtotal_con_signo())
    meses = range(1, 13)
    return [{'name': 'Ventas', 'data': [float(ventas.get(m, CERO) - notas.get(m, CERO)) for m in meses]},
            {'name': 'Compras', 'data': [float(compras.get(m, CERO)) for m in meses]}]


def _ventas_del_mes(hoy):
    desde = hoy.replace(day=1)
    ventas = consultas.ventas('declarables', desde, hoy).order_by().aggregate(
        total=Coalesce(Sum('total'), Value(CERO), output_field=_DECIMAL), cantidad=Count('id'))
    notas = consultas.notas_credito('declarables', desde, hoy).order_by().aggregate(
        total=Coalesce(Sum('total'), Value(CERO), output_field=_DECIMAL))
    motivos = provisional.motivos_ventas(desde, hoy)
    return {'desde': desde.isoformat(), 'hasta': hoy.isoformat(), 'total': _texto(ventas['total'] - notas['total']),
            'facturas': ventas['cantidad'], 'notas_credito': _texto(notas['total']),
            'provisional': bool(motivos), 'motivos': motivos}


def _cartera(Modelo, hoy, url):
    """Saldo abierto y vencido de CxC o CxP en una consulta (state = saldo > 0, mantenido por cada módulo)."""
    vencida = Q(end_date__lt=hoy)
    fila = Modelo.objects.filter(state=True).order_by().aggregate(
        abierto=Coalesce(Sum('saldo'), Value(CERO), output_field=_DECIMAL), cantidad=Count('id'),
        en_mora=Coalesce(Sum('saldo', filter=vencida), Value(CERO), output_field=_DECIMAL),
        vencidas=Count('id', filter=vencida))
    return {'saldo': _texto(fila['abierto']), 'cantidad': fila['cantidad'], 'vencido': _texto(fila['en_mora']),
            'vencidas': fila['vencidas'], 'url': url}


def _comprobantes_pendientes():
    """Facturas de producción sin autorizar, en proceso, devueltas o rechazadas: conteo por estado y las más recientes."""
    from core.pos.models import Sale
    pendientes = Sale.objects.filter(environment_type=consultas.PRODUCCION, receipt__voucher_type='01',
                                     anulado_sri_fecha__isnull=True).exclude(status__in=ESTADOS_DECLARABLES_VENTA)
    por_estado = dict(pendientes.order_by().values_list('status').annotate(n=Count('id')))
    if not por_estado:
        return None
    nombres = dict(Sale._meta.get_field('status').choices)
    detalle = [{'id': venta.pk, 'numero': venta.voucher_number_full, 'cliente': venta.client.user.names,
                'fecha': venta.date_joined.isoformat(), 'total': _texto(venta.total),
                'estado': {'id': venta.status, 'name': nombres.get(venta.status, venta.status)}}
               for venta in pendientes.select_related('client__user').order_by('-date_joined', '-id')[:ULTIMOS]]
    return {'codigo': 'comprobantes_sin_autorizar', 'texto': 'Facturas sin autorización del SRI: revísalas y corrígelas.',
            'cantidad': sum(por_estado.values()),
            'por_estado': [{'id': clave, 'name': nombres.get(clave, clave), 'cantidad': n} for clave, n in por_estado.items()],
            'detalle': detalle, 'url': reverse('sale_admin_list')}


def _documentos_por_revisar():
    from core.importacion.models import DocumentoImportado
    from core.importacion.views import BANDEJAS
    cantidad = DocumentoImportado.objects.filter(BANDEJAS['pendientes']).count()
    if not cantidad:
        return None
    return {'codigo': 'documentos_por_revisar', 'texto': 'Documentos importados pendientes de revisión.',
            'cantidad': cantidad, 'url': reverse('importacion_pendientes')}


def _productos_sin_existencias():
    from core.pos.models import Product
    cantidad = Product.objects.filter(inventoried=True, stock__lte=0).count()
    if not cantidad:
        return None
    return {'codigo': 'productos_sin_existencias', 'nivel': 'aviso', 'cantidad': cantidad,
            'texto': 'Productos inventariados sin existencias.', 'url': reverse('product_list')}


def vencimiento_firma(company):
    """Fecha (date) en que vence el certificado del .p12 de la empresa; None sin firma. ErrorFirma si no se puede abrir.

    Solo lectura con la misma función que firma (cargar_p12); se guarda en caché por empresa y archivo.
    """
    from core.pos.utilities.firma import cargar_p12
    if not company.electronic_signature:
        return None
    clave = f'fpa:panel:firma:{company.pk}:{company.electronic_signature.name}'
    guardada = cache.get(clave)
    if guardada:
        return date.fromisoformat(guardada)
    with company.electronic_signature.open('rb') as archivo:
        _, certificado = cargar_p12(archivo.read(), company.electronic_signature_key)
    vence = timezone.localtime(certificado.not_valid_after_utc).date()
    cache.set(clave, vence.isoformat(), CACHE_FIRMA)
    return vence


def _alerta_firma(company, hoy):
    from core.pos.utilities.firma import ErrorFirma
    try:
        vence = vencimiento_firma(company)
    except ErrorFirma as error:        # vencida, clave que no la abre o archivo sin certificado: no se puede emitir
        return {'codigo': 'firma_no_utilizable', 'nivel': 'error', 'texto': str(error), 'vence': None, 'dias': None}
    except (OSError, ValueError):      # archivo ausente en el almacenamiento: lo informa la configuración de facturación
        return None
    if vence is None or vence - hoy > timedelta(days=DIAS_AVISO_FIRMA):
        return None
    dias = (vence - hoy).days
    if dias < 0:                       # venció mientras la fecha seguía en caché: ya no se puede emitir
        return {'codigo': 'firma_no_utilizable', 'nivel': 'error', 'vence': vence.isoformat(), 'dias': dias,
                'texto': f'La firma electrónica venció el {vence:%d/%m/%Y}: renuévala para seguir emitiendo.'}
    return {'codigo': 'firma_por_vencer', 'nivel': 'aviso', 'vence': vence.isoformat(), 'dias': dias,
            'texto': f'La firma electrónica vence el {vence:%d/%m/%Y}: renuévala antes para seguir emitiendo.'}


def resumen(permisos, company, hoy=None):
    """Indicadores, pendientes y alertas del panel según los permisos del rol (conjunto de codenames)."""
    hoy = hoy or timezone.localdate()
    datos = {'fecha': hoy.isoformat(), 'indicadores': {}, 'pendientes': [], 'alertas': []}
    if 'view_sale' in permisos:
        datos['indicadores']['ventas_mes'] = _ventas_del_mes(hoy)
        datos['pendientes'].append(_comprobantes_pendientes())
    if 'view_ctas_collect' in permisos:
        from core.pos.models import CtasCollect
        datos['indicadores']['por_cobrar'] = _cartera(CtasCollect, hoy, reverse('ctas_collect_list'))
    if 'view_debts_pay' in permisos:
        from core.pos.models import DebtsPay
        datos['indicadores']['por_pagar'] = _cartera(DebtsPay, hoy, reverse('debts_pay_list'))
    if 'view_documentoimportado' in permisos:
        datos['pendientes'].append(_documentos_por_revisar())
    if 'view_product' in permisos:
        datos['alertas'].append(_productos_sin_existencias())
    if permisos & {'add_sale', 'change_company'}:
        datos['alertas'].append(_alerta_firma(company, hoy))
    datos['pendientes'] = [p for p in datos['pendientes'] if p]
    datos['alertas'] = [a for a in datos['alertas'] if a]
    motivos = datos['indicadores'].get('ventas_mes', {}).get('motivos', [])
    datos['provisional'] = bool(motivos)
    return datos
