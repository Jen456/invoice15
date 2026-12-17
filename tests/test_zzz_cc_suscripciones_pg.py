"""Cierre comercial · suscripciones en PostgreSQL (hilos con conexiones propias): el mismo pago confirmado a la vez por
varios retornos de PayPhone (doble notificación) se verifica una vez y activa un solo período; la misma activación
manual enviada a la vez crea un solo pago; la misma solicitud de factura deja un solo evento. PayPhone simulado.

Usa transacciones reales (transaction=True), que al terminar vacían la base: por eso se llama test_zzz_* (como las demás
pruebas de concurrencia) y crea sus propios planes y tarifa."""
from datetime import date
from decimal import Decimal
from itertools import count
from unittest import mock

import pytest
from django.db import connection

from core.suscripciones import payphone, servicios
from core.suscripciones.models import IvaRate, Payment, Plan, SubscriptionPeriod
from tests import helpers
from tests.test_zzz_compras_concurrencia_pg import en_hilos

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
_n = count(1)


def preparar():
    IvaRate.objects.get_or_create(valid_from=date(2024, 4, 1), defaults={'rate': Decimal('15.00'), 'legal_reference': 'Prueba'})
    plan, _ = Plan.objects.get_or_create(code='cc-anual', defaults={'name': 'Plan anual de prueba', 'price_cents': 5000,
                                                                    'document_limit': 1000})
    n = next(_n)
    return helpers.crear_empresa(f'SUSCRIPCION CONC {n}', plan=None), helpers.crear_usuario(f'dueno.susc.conc.{n}'), plan


def test_doble_retorno_simultaneo_activa_un_periodo():
    empresa, usuario, plan = preparar()
    pago = servicios.nuevo_pago(empresa, plan, usuario, 'inmediato')
    Payment.objects.filter(pk=pago.pk).update(status='redirigido')
    respuesta = {'statusCode': 3, 'transactionStatus': 'Approved', 'transactionId': 880001, 'clientTransactionId': pago.client_tx_id,
                 'amount': pago.amount_cents, 'currency': 'USD', 'authorizationCode': 'A1', 'cardBrand': 'Visa', 'lastDigits': '4242'}
    with mock.patch.object(payphone, 'confirmar', return_value=respuesta) as confirmar, \
            mock.patch.object(servicios, 'notificar_pago_aprobado'):
        errores = en_hilos(4, lambda _: servicios.confirmar_pago(pago.client_tx_id, '880001'))
    assert errores == []
    assert confirmar.call_count == 1
    pago.refresh_from_db()
    assert pago.status == 'aprobado' and pago.payphone_transaction_id == '880001'
    assert SubscriptionPeriod.objects.filter(company=empresa).count() == 1
    assert pago.events.filter(kind='periodo_activado').count() == 1


def test_activacion_manual_simultanea_registra_un_pago():
    empresa, usuario, plan = preparar()
    resultados = []

    def activar(_):
        try:
            servicios.activar_manual(empresa, plan, usuario, 'inmediato', 'Transferencia 5501')
            resultados.append('ok')
        except servicios.ReglaPlan:
            resultados.append('repetida')

    assert en_hilos(3, activar) == []
    assert sorted(resultados) == ['ok', 'repetida', 'repetida']
    assert Payment.objects.filter(company=empresa, method='manual').count() == 1
    assert SubscriptionPeriod.objects.filter(company=empresa).count() == 1


def test_solicitud_de_factura_simultanea_deja_un_evento():
    empresa, usuario, plan = preparar()
    pago = servicios.nuevo_pago(empresa, plan, usuario, 'programado')
    Payment.objects.filter(pk=pago.pk).update(status='aprobado')
    datos = {'razon_social': 'FICTICIA S.A.', 'identificacion': '0912345675', 'direccion': 'Guayaquil', 'correo': 'c@example.com'}
    with mock.patch.object(servicios, 'notificar_factura_solicitada'):
        assert en_hilos(4, lambda _: servicios.solicitar_factura(pago, datos)) == []
    assert pago.events.filter(kind__startswith='factura_').count() == 1
