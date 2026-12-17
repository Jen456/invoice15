"""Panel de inicio (cierre comercial, inicio-reportes): el gráfico solo suma ventas autorizadas en producción, el resumen
(indicadores, pendientes y alertas) respeta los permisos del rol y la empresa activa, y las consultas no crecen con los
datos. Datos ficticios."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.base import ContentFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.dashboard import resumen as panel
from core.pos.models import CreditNote, Product, Receipt
from core.tenancy.context import company_context
from tests import ayuda_compras, helpers
from tests.ayudas_ventas import factura_autorizada
from tests.test_firma_sri import CLAVE as CLAVE_P12, generar_p12

pytestmark = pytest.mark.django_db


@pytest.fixture
def cliente(empresa):
    return helpers.crear_cliente('cli_panel', empresa, '0912345675', '0990000001')


@pytest.fixture
def producto(empresa):
    return helpers.crear_producto(empresa, codigo='P100')


def grafico(client, **datos):
    respuesta = client.post('/dashboard/', {'action': 'get_graph_purchase_vs_sale', **datos})
    return respuesta, ({s['name']: s['data'] for s in respuesta.json()} if respuesta.status_code == 200 else None)


def resumen(client):
    respuesta = client.post('/dashboard/', {'action': 'resumen'})
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert 'error' not in datos, datos
    return datos


class TestGrafico:

    def test_solo_suman_las_autorizadas_en_produccion(self, client, empresa, admin, cliente, producto):
        hoy = timezone.localdate()
        factura_autorizada(empresa, cliente, admin, producto)                              # $23 autorizada
        factura_autorizada(empresa, cliente, admin, producto, estado='not_authorized')     # intento rechazado
        factura_autorizada(empresa, cliente, admin, producto, estado='returned')           # devuelta
        factura_autorizada(empresa, cliente, admin, producto, ambiente=1)                  # pruebas
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        respuesta, series = grafico(client)
        assert respuesta.status_code == 200
        assert series['Ventas'][hoy.month - 1] == 23.0
        assert sum(series['Ventas']) == 23.0

    def test_mes_agrupa_dias_distintos_y_resta_notas_de_credito(self, client, empresa, admin, cliente, producto):
        anio = timezone.localdate().year
        primera = factura_autorizada(empresa, cliente, admin, producto, fecha=date(anio, 1, 1))
        factura_autorizada(empresa, cliente, admin, producto, fecha=date(anio, 1, 2))             # mismo mes, otro día
        factura_autorizada(empresa, cliente, admin, producto, fecha=date(anio, 2, 3))
        with company_context(empresa):
            receipt = Receipt.objects.get_or_create(voucher_type='04', environment_type=2, establishment_code='001',
                                                    issuing_point_code='002', defaults={'sequence': 0})[0]
            CreditNote(sale=primera, receipt=receipt, voucher_number='000000077', voucher_number_full='001-002-000000077',
                       environment_type=2, status='authorized', emission_date=date(anio, 1, 5),
                       total=Decimal('11.50')).save()
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        _, series = grafico(client, anio=str(anio))
        assert series['Ventas'][:3] == [34.5, 23.0, 0.0]

    def test_filtro_de_anio(self, client, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        _, series = grafico(client, anio=str(timezone.localdate().year - 1))
        assert sum(series['Ventas']) == 0 and len(series['Ventas']) == 12
        assert grafico(client, anio='19x')[0].status_code == 400

    def test_consultas_constantes(self, client, empresa, admin, cliente, producto):
        hoy = timezone.localdate()
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        factura_autorizada(empresa, cliente, admin, producto, fecha=hoy)
        with CaptureQueriesContext(connection) as una:
            grafico(client)
        for dias in (40, 80, 120):
            factura_autorizada(empresa, cliente, admin, producto, fecha=hoy - timedelta(days=dias))
        with CaptureQueriesContext(connection) as varias:
            grafico(client)
        assert len(varias) == len(una)


class TestResumen:

    def test_indicadores_pendientes_y_alertas(self, client, empresa, admin, cliente, producto):
        hoy = timezone.localdate()
        factura_autorizada(empresa, cliente, admin, producto, credito=True)                               # CxC al día
        factura_autorizada(empresa, cliente, admin, producto, credito=True, vence=hoy - timedelta(days=3))  # vencida
        factura_autorizada(empresa, cliente, admin, producto, estado='returned')
        proveedor = ayuda_compras.crear_proveedor(empresa)
        ayuda_compras.compra_antigua(empresa, proveedor, '40.00', credito=True, fecha=hoy - timedelta(days=45))
        with company_context(empresa):
            Product.objects.filter(pk=producto.pk).update(stock=0)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        datos = resumen(client)
        ventas = datos['indicadores']['ventas_mes']
        assert ventas['total'] == '46.00' and ventas['facturas'] == 2
        assert ventas['provisional'] is True and datos['provisional'] is True
        assert [m['codigo'] for m in ventas['motivos']] == ['pendientes_sri']
        assert datos['indicadores']['por_cobrar'] == {'saldo': '46.00', 'cantidad': 2, 'vencido': '23.00', 'vencidas': 1,
                                                      'url': '/pos/ctas/collect/'}
        por_pagar = datos['indicadores']['por_pagar']
        assert (por_pagar['saldo'], por_pagar['vencido'], por_pagar['vencidas']) == ('40.00', '40.00', 1)
        pendiente = {p['codigo']: p for p in datos['pendientes']}['comprobantes_sin_autorizar']
        assert pendiente['cantidad'] == 1 and pendiente['detalle'][0]['estado']['id'] == 'returned'
        assert pendiente['detalle'][0]['cliente'] == 'cli_panel'
        assert {a['codigo']: a for a in datos['alertas']}['productos_sin_existencias']['cantidad'] == 1

    def test_sin_pendientes_no_es_provisional(self, client, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        datos = resumen(client)
        assert datos['provisional'] is False and datos['pendientes'] == []

    def test_cada_bloque_segun_el_permiso(self, client, empresa, cliente, producto, admin):
        factura_autorizada(empresa, cliente, admin, producto, credito=True)
        rol = helpers.crear_grupo('VENTAS FICTICIO', ['view_sale'])
        usuario = helpers.crear_usuario('vendedor_panel', empresa, rol=rol)
        helpers.iniciar_sesion(client, usuario, empresa=empresa)
        datos = resumen(client)
        assert set(datos['indicadores']) == {'ventas_mes'}
        assert datos['alertas'] == []

    def test_aislamiento_entre_empresas(self, client, empresa, empresa_b, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto, credito=True, estado='returned')
        cliente_b = helpers.crear_cliente('cli_panel_b', empresa_b, '0923456781', '0990000002')
        producto_b = helpers.crear_producto(empresa_b, codigo='P200')
        factura_autorizada(empresa_b, cliente_b, admin, producto_b, credito=True)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        datos = resumen(client)
        assert datos['indicadores']['ventas_mes']['total'] == '0.00'
        assert datos['indicadores']['por_cobrar']['cantidad'] == 1
        assert [p['detalle'][0]['cliente'] for p in datos['pendientes']] == ['cli_panel']
        _, series = grafico(client)
        assert sum(series['Ventas']) == 0

    def test_consultas_constantes(self, client, empresa, admin, cliente, producto):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        factura_autorizada(empresa, cliente, admin, producto, credito=True, estado='returned')
        with CaptureQueriesContext(connection) as una:
            resumen(client)
        for _ in range(6):
            factura_autorizada(empresa, cliente, admin, producto, credito=True, estado='returned')
        with CaptureQueriesContext(connection) as varias:
            resumen(client)
        assert len(varias) == len(una)


class TestFirma:

    def _con_firma(self, empresa, dias_fin, clave=CLAVE_P12):
        p12, _ = generar_p12(dias_fin=dias_fin)
        empresa.electronic_signature.save('firma.p12', ContentFile(p12), save=False)
        empresa.electronic_signature_key = clave
        empresa.save()

    def alertas(self, client):
        return {a['codigo']: a for a in resumen(client)['alertas']}

    def test_por_vencer(self, client, empresa, admin):
        self._con_firma(empresa, dias_fin=10)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        alerta = self.alertas(client)['firma_por_vencer']
        assert alerta['nivel'] == 'aviso' and 9 <= alerta['dias'] <= 10

    def test_vigente_sin_alerta(self, client, empresa, admin):
        self._con_firma(empresa, dias_fin=365)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        assert not {'firma_por_vencer', 'firma_no_utilizable'} & set(self.alertas(client))

    def test_vencida_con_la_fecha_en_cache(self, empresa):
        # La fecha se leyó (y quedó en caché) cuando la firma aún valía; días después ya venció: es un error, no un aviso.
        self._con_firma(empresa, dias_fin=10)
        alertas = panel.resumen({'add_sale'}, empresa, hoy=timezone.localdate() + timedelta(days=15))['alertas']
        assert [(a['codigo'], a['nivel']) for a in alertas] == [('firma_no_utilizable', 'error')]
        assert -6 <= alertas[0]['dias'] <= -5 and 'venció' in alertas[0]['texto']

    def test_clave_que_no_abre(self, client, empresa, admin):
        self._con_firma(empresa, dias_fin=365, clave='equivocada')
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        assert self.alertas(client)['firma_no_utilizable']['nivel'] == 'error'
