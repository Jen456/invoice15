"""Reportes (cierre comercial, inicio-reportes): marca de resultado provisional (acción avisos), exportación CSV de
ventas en flujo con permiso y aislamiento entre empresas, y consultas que no crecen con las filas. Datos ficticios."""
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from tests import ayuda_compras, helpers
from tests.ayudas_ventas import factura_autorizada

pytestmark = pytest.mark.django_db
TODOS = {'action': 'search_report', 'start_date': '', 'end_date': '', 'alcance': 'todos'}


@pytest.fixture
def cliente(empresa):
    return helpers.crear_cliente('cli_reporte', empresa, '0912345675', '0990000001')


@pytest.fixture
def producto(empresa):
    return helpers.crear_producto(empresa, codigo='P100')


@pytest.fixture
def sesion(client, empresa, admin):
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def avisos(client, ruta, **filtros):
    hoy = timezone.localdate().isoformat()
    respuesta = client.post(ruta, {'action': 'avisos', 'start_date': hoy, 'end_date': hoy, **filtros})
    assert respuesta.status_code == 200
    return respuesta.json()


def codigos(datos):
    return [m['codigo'] for m in datos['motivos']]


def descargar(client, **parametros):
    respuesta = client.get('/reports/sale/', {'exportar': 'csv', **parametros})
    texto = b''.join(respuesta.streaming_content).decode('utf-8') if getattr(respuesta, 'streaming', False) else ''
    return respuesta, texto


class TestAvisos:

    def test_definitivo_sin_motivos(self, sesion, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        assert avisos(sesion, '/reports/sale/') == {'provisional': False, 'motivos': []}

    def test_pendientes_del_sri_y_fecha_incompleta(self, sesion, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto, estado='in_process')
        factura_autorizada(empresa, cliente, admin, producto, emitida=None)       # sin fecha de emisión del SRI
        datos = avisos(sesion, '/reports/sale/')
        assert datos['provisional'] is True
        assert codigos(datos) == ['pendientes_sri', 'fecha_incompleta']
        assert [m['cantidad'] for m in datos['motivos']] == [1, 1]
        assert codigos(avisos(sesion, '/reports/ctas/collect/')) == ['pendientes_sri', 'fecha_incompleta']

    def test_pendiente_por_su_fecha_de_emision(self, sesion, empresa, admin, cliente, producto):
        # Registrada hace 40 días pero emitida hoy: al autorizarse caerá en el periodo de hoy, no en el de su registro.
        hoy = timezone.localdate()
        factura_autorizada(empresa, cliente, admin, producto, estado='in_process', fecha=hoy - timedelta(days=40),
                           emitida=hoy)
        assert codigos(avisos(sesion, '/reports/sale/')) == ['pendientes_sri']

    def test_alcance_no_declarable_y_alcance_invalido(self, sesion, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        assert codigos(avisos(sesion, '/reports/sale/', alcance='todos')) == ['alcance']
        assert codigos(avisos(sesion, '/reports/sale/', alcance='pruebas')) == ['alcance']
        assert 'error' in avisos(sesion, '/reports/sale/', alcance='otro')

    def test_compras_incompletas_en_resultados_y_compras(self, sesion, empresa):
        proveedor = ayuda_compras.crear_proveedor(empresa)
        ayuda_compras.compra_antigua(empresa, proveedor, '30.00', fecha=timezone.localdate())   # incompleta por defecto
        assert codigos(avisos(sesion, '/reports/results/')) == ['compras_incompletas']
        assert codigos(avisos(sesion, '/reports/purchase/')) == ['compras_incompletas']

    def test_aislamiento_entre_empresas(self, sesion, empresa, empresa_b, admin):
        cliente_b = helpers.crear_cliente('cli_reporte_b', empresa_b, '0923456781', '0990000002')
        factura_autorizada(empresa_b, cliente_b, admin, helpers.crear_producto(empresa_b, codigo='P200'),
                           estado='in_process')
        assert avisos(sesion, '/reports/sale/')['provisional'] is False


class TestExportarVentas:

    def test_csv_con_los_filtros_del_reporte(self, sesion, empresa, admin, cliente, producto):
        autorizada = factura_autorizada(empresa, cliente, admin, producto)
        rechazada = factura_autorizada(empresa, cliente, admin, producto, estado='not_authorized')
        respuesta, texto = descargar(sesion)
        assert respuesta.status_code == 200 and respuesta['Content-Type'].startswith('text/csv')
        assert 'attachment' in respuesta['Content-Disposition']
        lineas = texto.lstrip('﻿').strip().splitlines()
        assert lineas[0].startswith('Número;Fecha de emisión;Origen de la fecha;Cliente')
        assert len(lineas) == 2 and autorizada.voucher_number_full in lineas[1] and ';23.00;' in lineas[1]
        assert rechazada.voucher_number_full not in texto
        _, todos = descargar(sesion, alcance='todos')
        assert rechazada.voucher_number_full in todos

    def test_celdas_protegidas_contra_formulas(self, sesion, empresa, admin, cliente, producto):
        cliente.user.names = '=SUMA(A1)'
        cliente.user.save()
        factura_autorizada(empresa, cliente, admin, producto)
        _, texto = descargar(sesion)
        assert ";'=SUMA(A1);" in texto

    def test_aislamiento_y_alcance_invalido(self, sesion, empresa, empresa_b, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        cliente_b = helpers.crear_cliente('cli_reporte_b', empresa_b, '0923456781', '0990000002')
        factura_autorizada(empresa_b, cliente_b, admin, helpers.crear_producto(empresa_b, codigo='P200'))
        _, texto = descargar(sesion, alcance='todos')
        assert 'cli_reporte_b' not in texto and texto.count('\n') == 2      # encabezado y la venta propia
        assert descargar(sesion, alcance='otro')[0].status_code == 400
        assert descargar(sesion, start_date='2026-13-40', end_date='2026-12-31')[0].status_code == 400

    def test_sin_permiso_del_reporte_no_descarga(self, client, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        usuario = helpers.crear_usuario('sin_reportes', empresa, rol=helpers.crear_grupo('SIN REPORTES FICTICIO'))
        helpers.iniciar_sesion(client, usuario, empresa=empresa)
        respuesta, texto = descargar(client)
        assert respuesta.status_code in (302, 403) and texto == ''


class TestConsultas:

    def contar(self, client, ruta, datos):
        with CaptureQueriesContext(connection) as ctx:
            assert client.post(ruta, datos).status_code == 200
        return len(ctx)

    def test_reporte_de_ventas_sin_consulta_por_fila(self, sesion, empresa, admin, cliente, producto):
        factura_autorizada(empresa, cliente, admin, producto)
        una = self.contar(sesion, '/reports/sale/', TODOS)
        for _ in range(4):
            factura_autorizada(empresa, cliente, admin, producto)
        assert self.contar(sesion, '/reports/sale/', TODOS) == una

    def test_reporte_de_ganancias_sin_consulta_por_fila(self, sesion, empresa):
        helpers.crear_producto(empresa, codigo='G001')
        datos = {'action': 'search_report', 'product_id': '[]'}
        una = self.contar(sesion, '/reports/earnings/', datos)
        for i in range(4):
            helpers.crear_producto(empresa, codigo=f'G1{i:02d}')
        assert self.contar(sesion, '/reports/earnings/', datos) == una
        fila = sesion.post('/reports/earnings/', datos).json()[0]
        assert {'name', 'price', 'pvp', 'benefit'} <= set(fila) and 'name' in fila['category']
