"""Notas de crédito: reglas en el servidor (auditoría SRI, oct-2026).

- Solo sobre facturas autorizadas, del mismo ambiente y que no sean a consumidor final (desde 2026 el
  SRI no admite notas de crédito sobre ellas, Res. NAC-DGERCGC25-00000014).
- Cada línea no supera lo vendido menos lo ya acreditado; precio (con IVA en las líneas nuevas), descripción, descuento y
  tarifa salen de la factura, no del navegador. La factura se bloquea mientras se crea la nota: dos a la vez no se pisan.
- Motivo obligatorio. Solo vuelve al stock lo que se inventaría.
- La factura pasa a «Anulado» cuando las notas autorizadas cubren su total.
- Etapa 2 (O2): una factura marcada «Anulado en el SRI» no admite notas nuevas, y las notas anuladas en el SRI no cuentan
  como acreditadas ni cubren la factura.
"""
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from core.pos.choices import VOUCHER_TYPE

AUTORIZADOS = ('authorized', 'authorized_and_sent_by_email')
# Notas que el SRI no aceptó: no cuentan como acreditadas.
NO_CUENTAN = ('returned', 'not_authorized', 'sequential_registered_error')
CONSUMIDOR_FINAL = '9999999999999'


class ErrorNotaCredito(Exception):
    """Mensaje para el usuario."""


def es_consumidor_final(cliente):
    return cliente.identification_type == '07' or cliente.dni == CONSUMIDOR_FINAL


def acreditado_por_detalle(venta):
    from core.pos.models import CreditNoteDetail
    filas = (CreditNoteDetail.objects.filter(sale_detail__sale=venta).exclude(credit_note__status__in=NO_CUENTAN)
             .filter(credit_note__anulado_sri_fecha__isnull=True)
             .values('sale_detail_id').annotate(cantidad=Sum('cant')))
    return {f['sale_detail_id']: f['cantidad'] or 0 for f in filas}


def validar_factura(venta, company):
    if venta.receipt.voucher_type != VOUCHER_TYPE[0][0]:
        raise ErrorNotaCredito('Las notas de crédito solo se emiten sobre facturas.')
    if getattr(venta, 'anulado_sri_fecha', None):
        raise ErrorNotaCredito(f'La factura {venta.voucher_number_full} está anulada en el SRI.')
    if venta.status not in AUTORIZADOS:
        raise ErrorNotaCredito('La factura debe estar autorizada por el SRI para emitir una nota de crédito.')
    if es_consumidor_final(venta.client):
        raise ErrorNotaCredito('El SRI no admite notas de crédito sobre facturas a consumidor final.')
    if venta.environment_type != company.environment_type:
        raise ErrorNotaCredito(f'La factura es del ambiente {venta.get_environment_type_display()} y la empresa emite '
                               f'en {company.get_environment_type_display()}.')


def crear(company, venta_id, lineas, motivo, punto=None, clave_envio=None):
    """Nota de crédito guardada y aún sin firmar. lineas: [(id de detalle de la venta, cantidad)] o None = todo lo pendiente.
    `punto`: punto de emisión ya validado para el usuario (core/configuracion/puntos.py); sin punto, el predeterminado.
    `clave_envio`: la de la pantalla (core/pos/clave_envio.py); un envío simultáneo con la misma choca al guardar la nota.

    Debe llamarse dentro de una transacción (la vista firma a continuación con emision.preparar).
    """
    from core.configuracion.servicios import receipt_para_emitir
    from core.pos.models import CreditNote, CreditNoteDetail, Sale
    motivo = ' '.join((motivo or '').split())
    if not motivo:
        raise ErrorNotaCredito('Escribe el motivo de la nota de crédito.')
    # Bloquea solo la venta (no su cliente ni su secuencia) y lee lo relacionado en otra consulta, sin bloqueo.
    Sale.objects.select_for_update(of=('self',)).filter(pk=venta_id).values_list('pk', flat=True).get()
    venta = Sale.objects.select_related('client', 'receipt').get(pk=venta_id)
    validar_factura(venta, company)
    acreditado = acreditado_por_detalle(venta)
    detalles = {d.pk: d for d in venta.saledetail_set.select_related('product')}
    if lineas is None:
        lineas = [(pk, d.cant - acreditado.get(pk, 0)) for pk, d in detalles.items()]
    a_acreditar = []
    for pk, cantidad in lineas:
        pk, cantidad = int(pk), int(cantidad)
        if cantidad <= 0:
            continue
        detalle = detalles.get(pk)
        if detalle is None:
            raise ErrorNotaCredito('Una de las líneas no pertenece a esta factura.')
        disponible = detalle.cant - acreditado.get(pk, 0)
        if cantidad > disponible:
            raise ErrorNotaCredito(f'«{detalle.product.name}»: solo quedan {disponible} por acreditar en esta factura.')
        a_acreditar.append((detalle, cantidad))
    if not a_acreditar:
        raise ErrorNotaCredito('No queda nada por acreditar en esta factura.' if not any(c > 0 for _, c in lineas or [])
                               else 'Indica al menos una cantidad mayor que cero.')
    nota = CreditNote(sale=venta, motive=motivo[:300], company=company, environment_type=venta.environment_type,
                      iva=venta.iva, create_electronic_invoice=True, date_joined=timezone.localdate())
    nota.receipt = receipt_para_emitir(company, VOUCHER_TYPE[1][0], electronica=True, punto=punto)
    nota.voucher_number = nota.generate_voucher_number()
    nota.voucher_number_full = nota.get_voucher_number_full()
    nota.clave_envio = clave_envio
    nota.save()
    for detalle, cantidad in a_acreditar:
        # Precio con IVA y descripción de la línea de la factura (NULL / '' en las anteriores, que siguen igual): una
        # devolución parcial usa el mismo cálculo de la línea con la cantidad devuelta (calculate_detail).
        CreditNoteDetail.objects.create(credit_note=nota, sale_detail=detalle, product=detalle.product, cant=cantidad,
                                        price=detalle.price, dscto=detalle.dscto, precio_con_iva=detalle.precio_con_iva,
                                        descripcion=detalle.descripcion)
        if detalle.product.inventoried:   # devolución de mercadería: con F(), sin reescribir el producto ni pisar otra venta
            from django.db.models import F

            from core.pos.models import Product
            Product.objects.filter(pk=detalle.product_id, inventoried=True).update(stock=F('stock') + cantidad)
    nota.calculate_detail()
    nota.calculate_invoice()
    return nota


def actualizar_factura(venta_id):
    """La factura queda «Anulado» cuando las notas de crédito autorizadas (y no anuladas en el SRI) cubren su total, y
    vuelve a «Autorizada» si deja de estar cubierta (al marcar una de esas notas como anulada en el SRI)."""
    from core.pos.models import CreditNote, Sale
    venta = Sale.all_companies.get(pk=venta_id)
    acreditado = (CreditNote.all_companies.filter(sale_id=venta_id, status__in=AUTORIZADOS, anulado_sri_fecha__isnull=True)
                  .aggregate(total=Sum('total'))['total'] or Decimal('0'))
    cubierta = Decimal(acreditado) >= Decimal(venta.total) - Decimal('0.005')
    if venta.status in AUTORIZADOS and cubierta:
        Sale.all_companies.filter(pk=venta_id).update(status='canceled')
    elif venta.status == 'canceled' and not cubierta:
        Sale.all_companies.filter(pk=venta_id).update(status='authorized')
