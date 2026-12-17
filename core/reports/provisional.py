"""Por qué un resultado de los reportes o del panel es provisional (cierre comercial, inicio-reportes).

Solo lee datos que ya existen y no cambia ningún cálculo: devuelve una lista de motivos que la pantalla muestra junto
al resultado. Un resultado es provisional cuando todavía puede cambiar o no sirve para declarar:
- alcance distinto de «declarables» (incluye o se limita a comprobantes sin autorizar, de pruebas o anulados);
- facturas del periodo sin respuesta final del SRI (sin autorizar, en proceso o devueltas): al autorizarse sumarán;
- ventas sin fecha de emisión registrada (la fecha sale de la autorización o del registro: consultas.origen_fecha);
- compras con datos incompletos para el ATS.
Una consulta agregada por grupo de motivos, acotada a la empresa activa por el gestor de cada modelo.
"""
from django.db.models import Count, Q

from core.pos import consultas
from core.pos.choices import ESTADOS_DECLARABLES_VENTA

# Sin respuesta final del SRI: pueden terminar autorizadas y cambiar el total. 'not_authorized' es definitiva.
PENDIENTES_SRI = ('without_authorizing', 'in_process', 'returned')


def _motivo(codigo, texto, cantidad=None):
    return {'codigo': codigo, 'texto': texto, 'cantidad': cantidad}


def motivos_ventas(desde=None, hasta=None):
    """Motivos de las ventas en producción del periodo (fechas 'AAAA-MM-DD' o date; sin rango = todas)."""
    from core.pos.models import Sale
    base = (Sale.objects.filter(environment_type=consultas.PRODUCCION, receipt__voucher_type='01',
                                anulado_sri_fecha__isnull=True)
            .annotate(fecha_efectiva=consultas.fecha_efectiva(Sale)))
    pendientes, sin_fecha = Q(status__in=PENDIENTES_SRI), Q(status__in=ESTADOS_DECLARABLES_VENTA, emission_date__isnull=True)
    if desde and hasta:   # la misma fecha con la que el reporte las ubicará cuando se autoricen
        periodo = Q(fecha_efectiva__range=[desde, hasta])
        pendientes, sin_fecha = pendientes & periodo, sin_fecha & periodo
    conteo = base.order_by().aggregate(pendientes=Count('id', filter=pendientes), sin_fecha=Count('id', filter=sin_fecha))
    motivos = []
    if conteo['pendientes']:
        motivos.append(_motivo('pendientes_sri', 'Hay facturas del periodo sin respuesta final del SRI (sin autorizar, en '
                                                 'proceso o devueltas): el total cambiará cuando se autoricen.',
                               conteo['pendientes']))
    if conteo['sin_fecha']:
        motivos.append(_motivo('fecha_incompleta', 'Hay ventas sin fecha de emisión registrada: se ubican por la fecha de '
                                                   'autorización o de registro.', conteo['sin_fecha']))
    return motivos


def motivos_compras(compras):
    """Motivos de un queryset de compras ya filtrado por el reporte (fecha de registro o de emisión)."""
    cantidad = compras.filter(datos_incompletos=True).count()
    if not cantidad:
        return []
    return [_motivo('compras_incompletas', 'Hay compras del periodo con datos incompletos para el ATS.', cantidad)]


def resultado(lista):
    return {'provisional': bool(lista), 'motivos': lista}


def motivos(alcance='declarables', desde=None, hasta=None, ventas=True, compras=False):
    """{'provisional': bool, 'motivos': [{codigo, texto, cantidad}]} para un reporte con ese alcance y periodo."""
    lista = []
    if ventas:
        if alcance not in dict(consultas.ALCANCES):
            raise ValueError(consultas.MENSAJE_ALCANCE)
        if alcance != 'declarables':
            lista.append(_motivo('alcance', f'Alcance «{dict(consultas.ALCANCES)[alcance]}»: no sirve para declarar.'))
        if alcance in ('declarables', 'todos'):
            lista += motivos_ventas(desde, hasta)
    if compras:   # Resultados filtra las compras por fecha de registro
        from core.pos.models import Purchase
        filtradas = Purchase.objects.all()
        if desde and hasta:
            filtradas = filtradas.filter(date_joined__range=[desde, hasta])
        lista += motivos_compras(filtradas)
    return resultado(lista)


def avisos_de_peticion(request, ventas=True, compras=False):
    """Acción 'avisos' de los reportes: mismos filtros que 'search_report' (start_date, end_date, alcance)."""
    desde = request.POST.get('start_date') or None
    hasta = request.POST.get('end_date') or None
    alcance = request.POST.get('alcance') or 'declarables'
    return motivos(alcance, desde if hasta else None, hasta if desde else None, ventas=ventas, compras=compras)
