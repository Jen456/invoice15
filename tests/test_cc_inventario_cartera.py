"""Cierre comercial · inventario y cartera (datos ficticios): borrado de una nota de crédito no emitida sin doble
reversión de stock, pago de cuentas por pagar idempotente (clave del envío), resumen de vencimientos agregado de cuentas
por cobrar y por pagar, y búsqueda del «Ajuste de stock» sin consultas por fila. La concurrencia real está en
tests/test_zz_cc_inventario_cartera_pg.py."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.pos import compras, cuentas_por_pagar as cxp, cxc, notas_credito
from core.pos.models import CreditNote, CreditNoteDetail, CtasCollect, DebtsPay, PaymentsDebtsPay, Product
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY
from tests import ayuda_compras as ayuda, helpers
from tests.ayudas_ventas import factura_autorizada
from tests.test_emision_sri import comprador, dueno, empresa, p12, producto, web  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db

HOY = timezone.localdate()


def en(empresa, funcion, *args, **kwargs):  # noqa: F811
    with company_context(empresa):
        return funcion(*args, **kwargs)


def stock(empresa, producto):  # noqa: F811
    return en(empresa, lambda: Product.objects.get(pk=producto.pk).stock)


def sesion(client, empresa, usuario):  # noqa: F811
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return client


# ------------------------------------------------------------------ nota de crédito no emitida: borrado

@pytest.fixture
def nota(empresa, comprador, dueno, producto):  # noqa: F811
    """Factura autorizada de 2 unidades (stock 100 → 98) y su nota de crédito guardada sin enviar (stock vuelve a 100)."""
    venta = factura_autorizada(empresa, comprador, dueno, producto)
    with company_context(empresa), transaction.atomic():
        return notas_credito.crear(empresa, venta.pk, None, 'Devolución de mercadería de prueba')


class TestBorrarNotaDeCredito:

    def test_borrar_dos_veces_resta_el_stock_una_sola_vez(self, web, empresa, producto, nota):  # noqa: F811
        assert stock(empresa, producto) == 100 and nota.status not in ('authorized', 'in_process')
        url = f'/pos/credit/note/admin/delete/{nota.pk}/'
        assert web.post(url).json() == {}
        segunda = web.post(url)   # doble clic: la nota ya no existe
        assert segunda.status_code == 404 or 'error' in segunda.json()
        assert stock(empresa, producto) == 98 and not en(empresa, CreditNote.objects.filter(pk=nota.pk).exists)

    def test_sin_borrar_la_nota_si_algo_falla_a_mitad(self, web, empresa, producto, nota, monkeypatch):  # noqa: F811
        def falla(self, *a, **k):
            raise RuntimeError('fallo de prueba')
        monkeypatch.setattr(CreditNoteDetail, 'delete', falla)
        assert 'error' in web.post(f'/pos/credit/note/admin/delete/{nota.pk}/').json()
        assert stock(empresa, producto) == 100 and en(empresa, CreditNote.objects.filter(pk=nota.pk).exists)

    def test_borrar_el_modelo_dos_veces_no_resta_de_nuevo(self, empresa, producto, nota):  # noqa: F811
        copia = en(empresa, CreditNote.objects.get, pk=nota.pk)
        en(empresa, nota.delete)
        en(empresa, copia.delete)   # instancia vieja de la misma nota (otra petición): no vuelve a restar
        assert stock(empresa, producto) == 98

    def test_consulta_no_borra(self, client, empresa, producto, nota):  # noqa: F811
        consulta = helpers.crear_usuario('consulta.nc', empresa, ROLE_READONLY)
        respuesta = sesion(client, empresa, consulta).post(f'/pos/credit/note/admin/delete/{nota.pk}/')
        assert respuesta.status_code in (302, 403)
        assert stock(empresa, producto) == 100 and en(empresa, CreditNote.objects.filter(pk=nota.pk).exists)

    def test_otra_empresa_no_la_ve(self, client, empresa, empresa_b, producto, nota):  # noqa: F811
        ajeno = helpers.crear_usuario('dueno.b.nc', empresa_b, ROLE_OWNER)
        respuesta = sesion(client, empresa_b, ajeno).post(f'/pos/credit/note/admin/delete/{nota.pk}/')
        assert respuesta.status_code == 404 or 'error' in respuesta.json()   # la vista responde el 404 como error JSON
        assert stock(empresa, producto) == 100 and en(empresa, CreditNote.objects.filter(pk=nota.pk).exists)


# ------------------------------------------------------------------ cuentas por pagar: pago idempotente

def compra_a_credito(empresa, usuario, proveedor, vence=None):  # noqa: F811
    vence = vence or HOY + timedelta(days=30)
    datos = ayuda.datos_compra(proveedor, payment_type='credito', end_credit=vence.isoformat())
    with company_context(empresa):
        compra = compras.crear_compra(empresa, usuario, datos, [ayuda.linea_gasto(price='100.00')])
        return DebtsPay.objects.get(purchase=compra)   # 100 + IVA 15 % = 115


@pytest.fixture
def proveedor(empresa):  # noqa: F811
    return ayuda.crear_proveedor(empresa)


@pytest.fixture
def deuda(empresa, dueno, proveedor):  # noqa: F811
    return compra_a_credito(empresa, dueno, proveedor)


def pagar(empresa, deuda, usuario, **datos):  # noqa: F811
    datos = {'fecha': HOY, 'valor': '15.00', 'medio_pago': 'transferencia', 'referencia': 'TRX-CC-1', **datos}
    return en(empresa, cxp.registrar_pago, deuda.pk, usuario, **datos)


def formulario(deuda, clave, valor='15.00'):  # noqa: F811
    return {'action': 'add', 'debts_pay': deuda.pk, 'date_joined': HOY.isoformat(), 'valor': valor,
            'medio_pago': 'transferencia', 'referencia': 'TRX-CC-2', 'description': 'Pago de prueba', 'clave': clave}


class TestPagoIdempotente:

    def test_misma_clave_registra_un_solo_pago(self, empresa, dueno, deuda):  # noqa: F811
        primero = pagar(empresa, deuda, dueno, clave='clave-pago-0001')
        segundo = pagar(empresa, deuda, dueno, clave='clave-pago-0001')
        assert (primero.repetido, segundo.repetido, segundo.pk) == (False, True, primero.pk)
        assert en(empresa, PaymentsDebtsPay.objects.filter(debts_pay=deuda).count) == 1
        assert en(empresa, lambda: DebtsPay.objects.get(pk=deuda.pk).saldo) == Decimal('100.00')

    def test_reintento_cuando_el_primero_salda_la_cuenta(self, empresa, dueno, deuda):  # noqa: F811
        pagar(empresa, deuda, dueno, valor='115.00', clave='clave-pago-0002')
        assert pagar(empresa, deuda, dueno, valor='115.00', clave='clave-pago-0002').repetido   # no «supera el saldo»

    def test_sin_clave_sigue_como_antes(self, empresa, dueno, deuda):  # noqa: F811
        pagar(empresa, deuda, dueno)
        pagar(empresa, deuda, dueno)
        assert en(empresa, PaymentsDebtsPay.objects.filter(debts_pay=deuda).count) == 2

    def test_clave_de_otra_cuenta_o_invalida(self, empresa, dueno, proveedor, deuda):  # noqa: F811
        otra = compra_a_credito(empresa, dueno, proveedor)
        pagar(empresa, deuda, dueno, clave='clave-pago-0003')
        with pytest.raises(cxp.ErrorPago, match='otro pago'):
            pagar(empresa, otra, dueno, clave='clave-pago-0003')
        with pytest.raises(cxp.ErrorPago, match='clave'):
            pagar(empresa, otra, dueno, clave='corta')

    def test_formulario_lleva_la_clave_y_el_doble_envio_no_duplica(self, web, empresa, deuda):  # noqa: F811
        assert 'name="clave"' in web.get('/pos/debts/pay/add/').content.decode()
        assert web.post('/pos/debts/pay/add/', formulario(deuda, 'clave-form-0001')).json() == {}
        assert web.post('/pos/debts/pay/add/', formulario(deuda, 'clave-form-0001')).json() == {}
        assert en(empresa, PaymentsDebtsPay.objects.filter(debts_pay=deuda).count) == 1

    def test_consulta_no_paga(self, client, empresa, deuda):  # noqa: F811
        consulta = helpers.crear_usuario('consulta.cxp', empresa, ROLE_READONLY)
        respuesta = sesion(client, empresa, consulta).post('/pos/debts/pay/add/', formulario(deuda, 'clave-form-0002'))
        assert respuesta.status_code in (302, 403)
        assert not en(empresa, PaymentsDebtsPay.objects.exists)

    def test_la_clave_es_por_empresa(self, empresa, empresa_b, dueno, deuda):  # noqa: F811
        dueno_b = helpers.crear_usuario('dueno.b.cxp', empresa_b, ROLE_OWNER)
        deuda_b = compra_a_credito(empresa_b, dueno_b, ayuda.crear_proveedor(empresa_b))
        pagar(empresa_b, deuda_b, dueno_b, clave='clave-pago-0004')
        assert not pagar(empresa, deuda, dueno, clave='clave-pago-0004').repetido   # la de otra empresa no cuenta


# ------------------------------------------------------------------ vencimientos

def tramos(resumen):
    return {t['id']: (t['cuentas'], t['saldo']) for t in resumen['tramos']}


@pytest.fixture
def cartera(empresa, comprador, dueno, producto):  # noqa: F811
    """Facturas a crédito de 23,00: vence en 5 días, hoy, hace 10, hace 45 y hace 100; y una vencida ya pagada."""
    for dias in (5, 0, -10, -45, -100, -20):
        factura_autorizada(empresa, comprador, dueno, producto, credito=True, fecha=HOY + timedelta(days=min(dias, 0) - 1),
                           vence=HOY + timedelta(days=dias))
    en(empresa, lambda: CtasCollect.objects.filter(end_date=HOY - timedelta(days=20)).update(saldo=0, state=False))


class TestVencimientos:

    def test_cxc_por_antiguedad_en_una_consulta(self, empresa, cartera):  # noqa: F811
        with company_context(empresa), CaptureQueriesContext(connection) as consultas:   # sin el set_config de PG
            resumen = cxc.vencimientos()
        assert len(consultas.captured_queries) == 1
        assert tramos(resumen) == {'por_vencer': (2, '46.00'), '1_30': (1, '23.00'), '31_60': (1, '23.00'),
                                   '61_90': (0, '0.00'), 'mas_90': (1, '23.00')}
        assert resumen['total'] == {'cuentas': 4 + 1, 'saldo': '115.00'} and resumen['fecha_corte'] == HOY.isoformat()

    def test_listado_y_accion_del_listado(self, web, empresa, cartera):  # noqa: F811
        filas = web.post('/pos/ctas/collect/', {'action': 'search'}).json()
        assert sorted(f['dias_vencido'] for f in filas) == [0, 0, 0, 10, 45, 100]   # la pagada no cuenta como vencida
        assert tramos(web.post('/pos/ctas/collect/', {'action': 'vencimientos'}).json())['mas_90'] == (1, '23.00')

    def test_otra_empresa_no_suma(self, client, empresa, empresa_b, cartera, deuda):  # noqa: F811
        assert en(empresa, cxp.vencimientos)['total'] == {'cuentas': 1, 'saldo': '115.00'}   # la empresa sí la ve
        dueno_b = helpers.crear_usuario('dueno.b.venc', empresa_b, ROLE_OWNER)
        resumen = sesion(client, empresa_b, dueno_b).post('/pos/ctas/collect/', {'action': 'vencimientos'}).json()
        assert resumen['total'] == {'cuentas': 0, 'saldo': '0.00'}
        assert sesion(client, empresa_b, dueno_b).post('/pos/debts/pay/', {'action': 'vencimientos'}).json()['total'] == {
            'cuentas': 0, 'saldo': '0.00'}

    def test_sin_permiso_de_ver(self, client, empresa, cartera, deuda):  # noqa: F811
        cliente = sesion(client, empresa, helpers.crear_usuario('cliente.venc', empresa, ROLE_CLIENT))
        for url in ('/pos/ctas/collect/', '/pos/debts/pay/'):
            respuesta = cliente.post(url, {'action': 'vencimientos'})
            assert respuesta.status_code in (302, 403) and b'tramos' not in respuesta.content

    def test_cxp_por_antiguedad_y_saldo_a_favor_fuera(self, web, empresa, dueno, proveedor):  # noqa: F811
        al_dia, vencida, a_favor = (compra_a_credito(empresa, dueno, proveedor) for _ in range(3))
        en(empresa, lambda: DebtsPay.objects.filter(pk=vencida.pk).update(end_date=HOY - timedelta(days=40)))
        en(empresa, lambda: DebtsPay.objects.filter(pk=a_favor.pk).update(end_date=HOY - timedelta(days=70),
                                                                         saldo=Decimal('-5.00')))
        resumen = web.post('/pos/debts/pay/', {'action': 'vencimientos'}).json()
        assert tramos(resumen)['por_vencer'] == (1, '115.00') and tramos(resumen)['31_60'] == (1, '115.00')
        assert tramos(resumen)['61_90'] == (0, '0.00') and resumen['total'] == {'cuentas': 2, 'saldo': '230.00'}
        filas = {f['id']: f['dias_vencido'] for f in web.post('/pos/debts/pay/', {'action': 'search'}).json()}
        assert (filas[al_dia.pk], filas[vencida.pk], filas[a_favor.pk]) == (0, 40, 0)


# ------------------------------------------------------------------ ajuste de stock

class TestAjusteDeStock:

    def buscar(self, web):
        with CaptureQueriesContext(connection) as consultas:
            filas = web.post('/pos/product/stock/adjustment/', {'action': 'search_product', 'term': '', 'ids': '[]'}).json()
        return filas, len(consultas.captured_queries)

    def test_buscar_todo_sin_consultas_por_fila(self, web, empresa, empresa_b, producto):  # noqa: F811
        helpers.crear_producto(empresa_b, 'AJENO-1')
        web.post('/pos/product/stock/adjustment/', {'action': 'search_product', 'term': '', 'ids': '[]'})   # caché de sesión
        pocos, n_pocos = self.buscar(web)
        for k in range(20):
            helpers.crear_producto(empresa, f'AJ{k:03d}')
        muchos, n_muchos = self.buscar(web)
        assert (len(pocos), len(muchos), n_pocos) == (1, 21, n_muchos)
        assert set(pocos[0]) == {'id', 'name', 'code', 'stock', 'full_name', 'value'}
        assert pocos[0]['full_name'] == producto.get_full_name() and 'AJENO-1' not in str(muchos)

    def test_nuevo_stock_negativo_se_rechaza(self, web, empresa, producto):  # noqa: F811
        datos = {'action': 'create', 'products': f'[{{"id": {producto.pk}, "newstock": -3}}]'}
        assert 'negativo' in web.post('/pos/product/stock/adjustment/', datos).json()['error']
        assert stock(empresa, producto) == 100
        datos['products'] = f'[{{"id": {producto.pk}, "newstock": 7}}]'
        assert web.post('/pos/product/stock/adjustment/', datos).json() == {} and stock(empresa, producto) == 7
