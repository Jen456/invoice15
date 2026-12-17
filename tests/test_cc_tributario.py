"""Cierre comercial · tributario: los libros del mes (y el 104/103 que se construyen sobre ellos) leen las líneas y los
detalles de todos los comprobantes en consultas fijas, no una por comprobante, con los mismos valores; y los borradores
del 104 y del 103 se marcan PROVISIONALES (con sus motivos, en JSON y en el XLSX) cuando faltan datos del mes, sin cambiar
ningún casillero."""
import io
from datetime import timedelta
from itertools import count

import openpyxl
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.comprobantes import retenciones_recibidas as rr
from core.tenancy.context import company_context
from core.tributario import formularios, libros as lb
from tests import helpers
from tests.ayudas_ventas import factura_autorizada, retencion_datos
from tests.test_cc_conciliacion import importado
from tests.test_libros import (DIA, MES, cliente, compras_del_mes, con_iva, produccion, proveedor, sin_iva,  # noqa: F401
                               ventas)
from tests.test_emision_sri import empresa, p12  # noqa: F401

pytestmark = pytest.mark.django_db
_numero = count(900)


@pytest.fixture
def agente(produccion):  # noqa: F811
    cliente = helpers.crear_cliente('agente.cc', produccion, '0991234567001', '0990000009')
    with company_context(produccion):
        type(cliente).objects.filter(pk=cliente.pk).update(identification_type='04')
    cliente.identification_type = '04'
    return cliente


def facturas_con_retencion(empresa, agente, usuario, producto, n):  # noqa: F811
    for i in range(n):
        factura = factura_autorizada(empresa, agente, usuario, producto, cantidad=2 + i, fecha=DIA + timedelta(days=i % 3))
        with company_context(empresa):
            rr.registrar(empresa, usuario, factura, retencion_datos(fecha_emision=DIA + timedelta(days=3), numero=f'001-001-{next(_numero):09d}'))


def leer(empresa, funcion):  # noqa: F811
    with company_context(empresa):
        return funcion()


def consultas(empresa, funcion):  # noqa: F811
    with company_context(empresa), CaptureQueriesContext(connection) as capturadas:
        resultado = funcion()
    return len(capturadas), resultado


@pytest.mark.parametrize('libro', ['ventas', 'retenciones_recibidas'])
def test_consultas_fijas_por_libro(produccion, agente, admin, con_iva, libro):  # noqa: F811
    facturas_con_retencion(produccion, agente, admin, con_iva, 2)
    pocas, (libro_2, totales_2, _) = consultas(produccion, lambda: lb.construir(libro, MES))
    facturas_con_retencion(produccion, agente, admin, con_iva, 4)
    muchas, (libro_6, totales_6, _) = consultas(produccion, lambda: lb.construir(libro, MES))
    print(f'MEDICION {libro}: 2 comprobantes={pocas} consultas; 6 comprobantes={muchas} consultas')
    assert len(libro_6.filas) == 3 * len(libro_2.filas)
    assert muchas == pocas


def test_borrador_104_con_consultas_fijas(produccion, agente, admin, con_iva):  # noqa: F811
    facturas_con_retencion(produccion, agente, admin, con_iva, 2)
    pocas, _ = consultas(produccion, lambda: formularios.hoja('104', MES).como_dict())
    facturas_con_retencion(produccion, agente, admin, con_iva, 4)
    muchas, hoja = consultas(produccion, lambda: formularios.hoja('104', MES).como_dict())
    print(f'MEDICION 104: 2 facturas={pocas} consultas; 6 facturas={muchas} consultas')
    assert muchas == pocas and hoja['casilleros']


class TestProvisional:

    def test_104_provisional_por_datos_incompletos_sin_cambiar_casilleros(self, produccion, ventas, compras_del_mes):  # noqa: F811
        hoja = leer(produccion, lambda: formularios.hoja('104', MES).como_dict())
        assert hoja['provisional'] is True
        assert {m['codigo'] for m in hoja['motivos_provisional']} == {'sin_autorizar', 'compras_incompletas', 'compras_sin_tarifa'}
        assert '1 comprobantes de «Libro de ventas» siguen sin autorizar' in hoja['motivos_provisional'][0]['texto']
        # el indicador no toca los casilleros: los mismos que sin él
        h = leer(produccion, lambda: formularios.hoja_104(MES))
        h.provisional = []
        assert h.como_dict()['casilleros'] == hoja['casilleros']

    def test_103_completo_no_es_provisional(self, produccion, compras_del_mes):  # noqa: F811
        hoja = leer(produccion, lambda: formularios.hoja('103', MES).como_dict())
        assert hoja['provisional'] is False and hoja['motivos_provisional'] == [] and hoja['casilleros']

    def test_importados_fuera_de_los_libros_por_empresa_api_y_xlsx(self, client, produccion, admin, empresa_b):  # noqa: F811
        importado(empresa_b, admin, fecha_emision=DIA)                      # de otra empresa: no cuenta aquí
        helpers.iniciar_sesion(client, admin, empresa=produccion)
        url = f'/tributario/api/formularios/?formulario=104&mes={MES:%Y-%m}'
        assert client.get(url).json()['provisional'] is False
        importado(produccion, admin, fecha_emision=DIA)
        datos = client.get(url).json()
        assert datos['provisional'] is True and [m['codigo'] for m in datos['motivos_provisional']] == ['importados_fuera']
        respuesta = client.get(f'/tributario/formularios/exportar/?formulario=104&mes={MES:%Y-%m}')
        libro = openpyxl.load_workbook(io.BytesIO(respuesta.content))
        assert libro.active.cell(2, 1).value.startswith('PROVISIONAL: 1 comprobantes importados del mes')

    def test_ats_provisional_si_faltan_compras(self, client, produccion, admin, compras_del_mes):  # noqa: F811
        from core.tributario import ats
        resultado = leer(produccion, lambda: ats.generar(MES, produccion))
        assert resultado['excluidas'] and resultado['provisional'] is True
        helpers.iniciar_sesion(client, admin, empresa=produccion)
        assert client.get(f'/tributario/api/ats/?mes={MES:%Y-%m}').json()['provisional'] is True
        siguiente = (MES + timedelta(days=40)).replace(day=1)       # mes sin compras excluidas
        assert leer(produccion, lambda: ats.generar(siguiente, produccion))['provisional'] is False

    def test_104_provisional_tambien_con_importados_pendientes_de_revision(self, produccion, admin):  # noqa: F811
        importado(produccion, admin, fecha_emision=DIA, estado_revision='pendiente')     # informativo en la revisión
        hoja = leer(produccion, lambda: formularios.hoja('104', MES, produccion).como_dict())
        assert hoja['provisional'] is True and [m['codigo'] for m in hoja['motivos_provisional']] == ['importados_fuera']


class TestConciliacionDeRetenciones:

    def test_retencion_registrada_a_mano_con_su_clave_no_esta_fuera_del_libro(self, produccion, agente, admin, con_iva):  # noqa: F811
        from core.comprobantes.models import RetencionRecibida
        from core.tributario import revision as rv
        from tests.ayudas_ventas import clave_acceso_ficticia, documento_07
        sec = f'{next(_numero):09d}'
        factura = factura_autorizada(produccion, agente, admin, con_iva, fecha=DIA)
        with company_context(produccion):
            rr.registrar(produccion, admin, factura, retencion_datos(
                fecha_emision=DIA, numero=f'001-001-{sec}', autorizacion=clave_acceso_ficticia(DIA, sec=sec)))
        documento_07(produccion, admin, fecha=DIA, sec=sec)       # el mismo 07 importado, sin vincular
        [obs] = leer(produccion, lambda: rv.conciliacion(MES))
        assert obs['codigo'] == 'retencion_sin_vincular' and obs['nivel'] == 'informativo'
        assert leer(produccion, lambda: formularios.hoja('104', MES, produccion).como_dict())['motivos_provisional'] == []
        with company_context(produccion):
            RetencionRecibida.objects.update(estado='anulada')                   # anulada: ya no está en el libro
        assert [o['codigo'] for o in leer(produccion, lambda: rv.conciliacion(MES))] == ['retencion_sin_registrar']
