"""Cierre comercial · tributario: los libros del mes (y el 104/103 que se construyen sobre ellos) leen las líneas y los
detalles de todos los comprobantes en consultas fijas, no una por comprobante, con los mismos valores."""
from datetime import timedelta
from itertools import count

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.comprobantes import retenciones_recibidas as rr
from core.tenancy.context import company_context
from core.tributario import formularios, libros as lb
from tests import helpers
from tests.ayudas_ventas import factura_autorizada, retencion_datos
from tests.test_libros import DIA, MES, con_iva, produccion  # noqa: F401 - fixtures de la empresa en producción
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
