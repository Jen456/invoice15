"""Cierre comercial · inventario y cartera: concurrencia real en PostgreSQL (datos ficticios). Dos borrados a la vez de la
misma nota de crédito no emitida restan el stock una sola vez; dos envíos a la vez del mismo pago (misma clave) registran
un solo pago; y los índices de vencimientos existen. Usa transacciones reales (transaction=True), que vacían la base al
terminar: por eso se llama test_zz_* (corre después de las pruebas que usan los datos de las migraciones)."""
import threading
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection, connections, transaction
from django.utils import timezone

from core.pos import compras, cuentas_por_pagar as cxp
from core.pos.models import Client, CreditNote, CreditNoteDetail, DebtsPay, PaymentsDebtsPay, Product, Receipt
from core.tenancy.context import company_context
from core.user.models import User
from tests import ayuda_compras as ayuda, helpers
from tests.ayudas_ventas import RUC_AGENTE, factura_autorizada

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
HOY = timezone.localdate()


def esperando_bloqueo():
    with connection.cursor() as c:
        c.execute('SELECT pg_stat_clear_snapshot()')
        c.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
        return c.fetchone()[0]


def a_la_vez(empresa, funciones, Modelo, pk):
    """Esta transacción retiene la fila (Modelo, pk) hasta que todos los hilos esperan su bloqueo; luego la suelta."""
    resultados, errores = [None] * len(funciones), []

    def correr(i, funcion):
        try:
            with company_context(empresa):
                resultados[i] = ('ok', funcion())
        except cxp.ErrorPago as e:
            resultados[i] = ('error', str(e))
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            errores.append(repr(e))
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=correr, args=(i, f)) for i, f in enumerate(funciones)]
    with company_context(empresa), transaction.atomic():
        Modelo.objects.select_for_update(of=('self',)).get(pk=pk)
        for h in hilos:
            h.start()
        limite = time.monotonic() + 20
        while esperando_bloqueo() < len(hilos) and time.monotonic() < limite:
            time.sleep(0.05)
        assert esperando_bloqueo() == len(hilos), 'los hilos no llegaron a esperar el bloqueo'
    for h in hilos:
        h.join(60)
    assert not errores and not any(h.is_alive() for h in hilos), errores
    return resultados


@pytest.fixture
def empresa():
    return helpers.crear_empresa('CC INVENTARIO CONCURRENCIA', plan=None, environment_type=2)


def test_a_dos_borrados_de_la_misma_nota_restan_el_stock_una_vez(empresa):
    usuario = helpers.crear_usuario('cc.inv.conc')
    with company_context(empresa):
        persona = User.objects.create(username='cliente.cc.inv', names='CLIENTE FICTICIO S.A.', email='c@example.com')
        cliente = Client.objects.create(user=persona, dni=RUC_AGENTE, identification_type='04', mobile='0990000001',
                                        address='Guayaquil', send_email_invoice=False)
    producto = helpers.crear_producto(empresa, 'CC-INV-1')
    venta = factura_autorizada(empresa, cliente, usuario, producto, fecha=HOY - timedelta(days=1))   # stock 100 → 98
    with company_context(empresa):
        receipt, _ = Receipt.objects.get_or_create(voucher_type='04', environment_type=2, establishment_code='001',
                                                   issuing_point_code='002', defaults={'sequence': 0})
        numero = receipt.reservar_numero()
        nota = CreditNote.objects.create(sale=venta, receipt=receipt, voucher_number=numero, motive='Devolución de prueba',
                                         voucher_number_full=f'001-002-{numero}', environment_type=2)
        detalle = venta.saledetail_set.get()
        CreditNoteDetail.objects.create(credit_note=nota, sale_detail=detalle, product=producto, cant=2, price=detalle.price)
        Product.objects.filter(pk=producto.pk).update(stock=100)   # la devolución ya sumó las 2 unidades
        copias = [CreditNote.objects.get(pk=nota.pk) for _ in range(2)]   # dos peticiones con la nota ya leída
    resultados = a_la_vez(empresa, [copias[0].delete, copias[1].delete], CreditNote, nota.pk)
    assert [r[0] for r in resultados] == ['ok', 'ok']
    with company_context(empresa):
        assert Product.objects.get(pk=producto.pk).stock == 98 and not CreditNote.objects.filter(pk=nota.pk).exists()


def test_b_el_mismo_pago_enviado_dos_veces_a_la_vez(empresa):
    usuario = helpers.crear_usuario('cc.cxp.conc')
    proveedor = ayuda.crear_proveedor(empresa)
    # La fecha se toma al correr la prueba y es la misma para la compra y el pago: la suite completa puede cruzar la
    # medianoche después de importar este módulo, y un pago fechado antes que su cuenta por pagar se rechaza.
    hoy = timezone.localdate()
    datos = ayuda.datos_compra(proveedor, payment_type='credito', date_joined=hoy.isoformat(),
                               end_credit=(hoy + timedelta(days=30)).isoformat())
    with company_context(empresa):
        compra = compras.crear_compra(empresa, usuario, datos, [ayuda.linea_gasto(price='100.00')])
        deuda = DebtsPay.objects.get(purchase=compra)

    def pagar():
        return cxp.registrar_pago(deuda.pk, usuario, fecha=hoy, valor='115.00', medio_pago='transferencia',
                                  referencia='TRX-CONC', clave='clave-concurrente-01').pk
    resultados = a_la_vez(empresa, [pagar, pagar], DebtsPay, deuda.pk)
    assert [r[0] for r in resultados] == ['ok', 'ok'] and resultados[0][1] == resultados[1][1]
    with company_context(empresa):
        assert PaymentsDebtsPay.objects.filter(debts_pay=deuda).count() == 1
        assert DebtsPay.objects.get(pk=deuda.pk).saldo == Decimal('0.00')


def test_c_indices_de_vencimientos_y_clave_unica():
    with connection.cursor() as c:
        cxc_idx = connection.introspection.get_constraints(c, 'pos_ctascollect')
        cxp_idx = connection.introspection.get_constraints(c, 'pos_debtspay')
        pagos = connection.introspection.get_constraints(c, 'pos_paymentsdebtspay')
    assert 'cxc_vence_con_saldo' in cxc_idx and 'cxp_vence_con_saldo' in cxp_idx
    assert pagos['pago_cxp_clave_unica']['unique']
