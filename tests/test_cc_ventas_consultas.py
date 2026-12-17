"""Cierre comercial (ventas): los listados y buscadores de clientes, productos y facturas no hacen consultas por fila.

Cada caso mide las consultas de la petición con N filas y con el doble: el número no puede crecer con las filas, y la
respuesta (el JSON que ya leen las pantallas) no cambia. Datos ficticios.
"""
import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.pos.models import Client, Product, Promotions, PromotionsDetail, Provider, Sale
from core.tenancy.context import company_context
from tests import helpers
from tests.ayudas_ventas import factura_autorizada
from tests.test_emision_sri import VENTAS, dueno, empresa, p12, web  # noqa: F401

pytestmark = pytest.mark.django_db
CLIENTES, PRODUCTOS, PROVEEDORES, PROFORMAS = '/pos/client/', '/pos/product/', '/pos/provider/', '/proformas/add/'


def medir(web, url, datos):
    """(número de consultas de la petición, respuesta JSON)."""
    with CaptureQueriesContext(connection) as consultas:
        respuesta = web.post(url, datos)
    assert respuesta.status_code == 200, respuesta.content[:300]
    return len(consultas), respuesta.json()


def como_siempre(Modelo, empresa, filas):
    """Cada fila trae lo mismo que el `toJSON` del objeto leído solo, sin precargas (el camino de antes del cambio)."""
    with company_context(empresa):
        objetos = {o.pk: o for o in Modelo.objects.filter(pk__in=[f['id'] for f in filas])}
        esperado = [json.loads(json.dumps(objetos[f['id']].toJSON(), cls=DjangoJSONEncoder)) for f in filas]
    assert [{k: f[k] for k in e} for f, e in zip(filas, esperado)] == esperado


def clientes(empresa, desde, hasta):
    return [helpers.crear_cliente(f'cc.cliente.{n}', empresa, f'17{n:08d}', f'09{n:08d}') for n in range(desde, hasta)]


def productos(empresa, desde, hasta):
    creados = [helpers.crear_producto(empresa, f'CC-{n:03d}', pvp='10.00') for n in range(desde, hasta)]
    with company_context(empresa):   # uno de cada tanda con promoción vigente: su precio es el de la promoción
        promocion = Promotions.objects.create(start_date=date(2026, 1, 1), end_date=date(2030, 1, 1), state=True)
        PromotionsDetail.objects.create(promotion=promocion, product=creados[0], price_current=Decimal('10.00'),
                                        dscto=Decimal('0.10'), total_dscto=Decimal('1.00'), price_final=Decimal('9.00'))
    return creados


def test_listado_de_clientes_sin_consultas_por_fila(web, empresa):
    clientes(empresa, 0, 5)
    antes, filas = medir(web, CLIENTES, {'action': 'search'})
    assert len(filas) == 5 and filas[0]['user']['groups'] == [] and filas[0]['user']['names'] == 'cc.cliente.0'
    clientes(empresa, 5, 15)
    despues, filas = medir(web, CLIENTES, {'action': 'search'})
    assert len(filas) == 15
    assert despues == antes, (antes, despues)
    como_siempre(Client, empresa, filas)


@pytest.mark.parametrize('url', [f'{VENTAS}add/', PROFORMAS])
def test_buscador_de_clientes_sin_consultas_por_fila(web, empresa, url):
    clientes(empresa, 0, 2)
    antes, filas = medir(web, url, {'action': 'search_client', 'term': 'cc.cliente', 'empresa': empresa.pk})
    assert [f['dni'] for f in filas] == ['1700000000', '1700000001']
    assert filas[0]['text'] == 'cc.cliente.0 (1700000000)' and filas[0]['user']['email'] == 'cc.cliente.0@example.com'
    clientes(empresa, 2, 12)
    despues, filas = medir(web, url, {'action': 'search_client', 'term': 'cc.cliente', 'empresa': empresa.pk})
    assert len(filas) == 10   # el límite de siempre
    assert despues == antes, (antes, despues)
    como_siempre(Client, empresa, filas)


@pytest.mark.parametrize('url, termino', [(f'{VENTAS}add/', 'CC-'), (f'{VENTAS}add/', ''), (PROFORMAS, 'CC-'), (PRODUCTOS, None)])
def test_productos_sin_consultas_por_fila(web, empresa, url, termino):
    datos = {'action': 'search'} if termino is None else {'action': 'search_product', 'term': termino, 'ids': '[]'}
    creados = productos(empresa, 0, 3)
    with company_context(empresa):   # ni una promoción inactiva ni una segunda vigente cambian el precio (la primera)
        inactiva = Promotions.objects.create(start_date=date(2026, 1, 1), end_date=date(2030, 1, 1), state=False)
        PromotionsDetail.objects.create(promotion=inactiva, product=creados[1], price_final=Decimal('5.00'))
        segunda = Promotions.objects.create(start_date=date(2026, 1, 1), end_date=date(2030, 1, 1), state=True)
        PromotionsDetail.objects.create(promotion=segunda, product=creados[0], price_final=Decimal('8.00'))
    antes, filas = medir(web, url, datos)
    assert len(filas) == 3
    con_promocion = next(f for f in filas if f['code'] == 'CC-000')
    sin_promocion = next(f for f in filas if f['code'] == 'CC-001')
    # La promoción (9,00 sin IVA → 10,35 con el 15 %) y el precio de catálogo (10,00 → 11,50) salen como siempre.
    assert (con_promocion['price_promotion'], con_promocion['price_current'], con_promocion['precio_con_iva']) == (9.0, 9.0, '10.35')
    assert (sin_promocion['price_promotion'], sin_promocion['price_current'], sin_promocion['precio_con_iva']) == (0.0, 10.0, '11.50')
    assert con_promocion['precio_con_iva_catalogo'] == '11.50' and con_promocion['category']['name'] == 'CATEGORÍA FICTICIA'
    productos(empresa, 3, 9)
    despues, filas = medir(web, url, datos)
    assert len(filas) == 9
    assert despues == antes, (antes, despues)
    como_siempre(Product, empresa, filas)


def test_facturas_emitidas_sin_consultas_por_fila(web, empresa, dueno):
    compradores = clientes(empresa, 0, 6)
    producto = helpers.crear_producto(empresa, 'CC-FAC', pvp='10.00')
    for cliente in compradores[:2]:
        factura_autorizada(empresa, cliente, dueno, producto)
    datos = {'action': 'search', 'start_date': '', 'end_date': ''}
    antes, filas = medir(web, VENTAS, datos)
    assert len(filas) == 2
    fila = filas[0]
    assert fila['client']['user']['names'].startswith('cc.cliente.') and fila['employee']['username'] == 'dueno.emisora'
    assert fila['receipt']['punto'] is None or fila['receipt']['punto']['codigo_completo'] == '001-002'
    assert fila['company']['id'] == empresa.pk and fila['total'] == 23.0 and fila['employee']['groups'] == []
    for cliente in compradores[2:]:
        factura_autorizada(empresa, cliente, dueno, producto)
    despues, filas = medir(web, VENTAS, datos)
    assert len(filas) == 6
    assert despues == antes, (antes, despues)
    como_siempre(Sale, empresa, filas)


def test_listado_de_proveedores_sin_consultas_por_fila(web, empresa):
    def proveedores(desde, hasta):
        with company_context(empresa):
            for n in range(desde, hasta):
                Provider.objects.create(name=f'PROVEEDOR CC {n}', ruc=f'09{n:08d}001', mobile=f'09{n:08d}',
                                        email=f'cc.proveedor.{n}@example.com')
    proveedores(0, 3)
    antes, filas = medir(web, PROVEEDORES, {'action': 'search'})
    proveedores(3, 9)
    despues, filas = medir(web, PROVEEDORES, {'action': 'search'})
    assert len(filas) == 9 and despues == antes, (antes, despues)


def test_los_listados_no_muestran_datos_de_otra_empresa(web, empresa, empresa_b):
    clientes(empresa, 0, 1)
    productos(empresa, 0, 1)
    helpers.crear_cliente('cc.ajeno', empresa_b, '1799999999', '0999999999')
    ajeno = helpers.crear_producto(empresa_b, 'CC-AJENO', pvp='10.00')
    with company_context(empresa_b):   # una promoción de otra empresa sobre su propio producto no se cuela en ninguna fila
        promocion = Promotions.objects.create(start_date=date(2026, 1, 1), end_date=date(2030, 1, 1), state=True)
        PromotionsDetail.objects.create(promotion=promocion, product=ajeno, price_final=Decimal('1.00'))
    assert [f['dni'] for f in medir(web, CLIENTES, {'action': 'search'})[1]] == ['1700000000']
    assert medir(web, f'{VENTAS}add/', {'action': 'search_client', 'term': 'ajeno', 'empresa': empresa.pk})[1] == []
    assert [f['code'] for f in medir(web, PRODUCTOS, {'action': 'search'})[1]] == ['CC-000']
    assert [f['code'] for f in medir(web, f'{VENTAS}add/', {'action': 'search_product', 'term': 'CC-', 'ids': '[]'})[1]] == ['CC-000']
    assert [f['code'] for f in medir(web, PROFORMAS, {'action': 'search_product', 'term': 'AJENO', 'ids': '[]'})[1]] == []
    with company_context(empresa):
        assert Client.objects.count() == 1 and Product.objects.count() == 1
