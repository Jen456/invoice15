"""Saldo de una cuenta por cobrar o por pagar de la aplicación a una fecha (bloque 2, Parte C, regla 4; decisión común 1 de
contable/bloque-2-especificacion.md): lo que la operación decía que se debía ese día. Con él se compara el saldo inicial de
un auxiliar vinculado a esa cuenta (`vinculo_no_concilia`) y lo usará la reconciliación del bloque 4.

- Cuenta por cobrar (`CtasCollect`): deuda − abonos con fecha hasta ese día y no anulados a esa fecha (los cobros, las
  notas de crédito, las retenciones recibidas y la anulación: todo `PaymentsCtaCollect`, con `anulado_en` vacío o
  posterior). El saldo guardado (`saldo`) es el de hoy y no sirve para el corte.
- Cuenta por pagar (`DebtsPay`): deuda − pagos con fecha hasta ese día y, si la cuenta es de base «total» (las que reciben
  abonos automáticos), − las retenciones emitidas autorizadas y no anuladas en el SRI (`retenciones_autorizadas`) y las
  notas de crédito del proveedor sobre la compra, cada una por su fecha (emisión o, si no la tiene, registro): los mismos
  sumandos de `DebtsPay.abonos()`, que es la regla de la aplicación.

Solo lee, con consultas agregadas y nunca una por cuenta: dos por cada mil cuentas por cobrar y cuatro por cada mil por
pagar (por tandas de `lotes.TAMANO_LOTE`, para no pasar del límite de variables de SQLite). Lo hace con `objects`: solo
cuentas de la empresa activa. Una cuenta que ya no existe (se borró: vínculo roto) no sale en el resultado."""
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q, Sum
from django.db.models.functions import Coalesce

from core.contabilidad import lotes

CENTAVO = Decimal('0.01')
CERO = Decimal('0')


def _redondo(valor):
    return Decimal(valor or 0).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _ids(ids):
    return sorted({int(i) for i in ids if i is not None})


def _por_tandas(ids):
    for desde in range(0, len(ids), lotes.TAMANO_LOTE):
        yield ids[desde:desde + lotes.TAMANO_LOTE]


def _sumas(consulta, campo, valor):
    return {fila[campo]: fila['total'] for fila in consulta.order_by().values(campo).annotate(total=Sum(valor))}


def cxc_a_fecha(ids, fecha):
    """`{cxc_id: Decimal}` con el saldo de cada cuenta por cobrar al final de `fecha`: deuda − abonos con `date_joined` ≤
    `fecha` que no estaban anulados ese día."""
    from core.pos.models import CtasCollect, PaymentsCtaCollect
    saldos = {}
    vigente_ese_dia = Q(anulado_en__isnull=True) | Q(anulado_en__date__gt=fecha)
    for tanda in _por_tandas(_ids(ids)):
        deudas = dict(CtasCollect.objects.filter(pk__in=tanda).values_list('id', 'debt'))
        if not deudas:
            continue
        abonos = _sumas(PaymentsCtaCollect.objects.filter(ctas_collect_id__in=list(deudas), date_joined__lte=fecha)
                        .filter(vigente_ese_dia), 'ctas_collect_id', 'valor')
        saldos.update({pk: _redondo(Decimal(deuda) - Decimal(abonos.get(pk) or 0)) for pk, deuda in deudas.items()})
    return saldos


def cxp_a_fecha(ids, fecha):
    """`{cxp_id: Decimal}` con el saldo de cada cuenta por pagar al final de `fecha`: deuda − pagos con `date_joined` ≤
    `fecha` − (base «total») retenciones emitidas autorizadas y notas de crédito del proveedor con fecha ≤ `fecha`."""
    from core.comprobantes.models import Retencion
    from core.pos.emision import AUTORIZADOS
    from core.pos.models import DebtsPay, PaymentsDebtsPay, Purchase
    saldos = {}
    for tanda in _por_tandas(_ids(ids)):
        cuentas = {fila[0]: fila[1:] for fila in DebtsPay.objects.filter(pk__in=tanda).values_list(
            'id', 'debt', 'base_calculo', 'purchase_id')}
        if not cuentas:
            continue
        pagos = _sumas(PaymentsDebtsPay.objects.filter(debts_pay_id__in=list(cuentas), date_joined__lte=fecha),
                       'debts_pay_id', 'valor')
        compras = [compra for _, base, compra in cuentas.values() if base == 'total']
        retenciones = notas = {}
        if compras:
            retenciones = _sumas(Retencion.objects.filter(purchase_id__in=compras, status__in=AUTORIZADOS,
                                                          anulado_sri_fecha__isnull=True)
                                 .annotate(fecha_del_hecho=Coalesce('emission_date', 'date_joined'))
                                 .filter(fecha_del_hecho__lte=fecha), 'purchase_id', 'total_retenido')
            notas = _sumas(Purchase.objects.filter(compra_modificada_id__in=compras, tipo_comprobante='04',
                                                   total__isnull=False)
                           .annotate(fecha_del_hecho=Coalesce('fecha_emision', 'date_joined'))
                           .filter(fecha_del_hecho__lte=fecha), 'compra_modificada_id', 'total')
        for pk, (deuda, base, compra) in cuentas.items():
            abonado = Decimal(pagos.get(pk) or 0)
            if base == 'total':
                abonado += Decimal(retenciones.get(compra) or 0) + Decimal(notas.get(compra) or 0)
            saldos[pk] = _redondo(Decimal(deuda) - abonado)
    return saldos
