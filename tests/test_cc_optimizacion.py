"""Cierre comercial · optimización con volumen (cierre-comercial/optimizacion.md): consultas constantes al crecer las filas
(3 y 30), misma respuesta que el toJSON de siempre, paginación opcional de los listados y aislamiento entre empresas."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import kardex
from core.pos import cxc
from core.pos.models import CtasCollect, Sale
from core.tenancy.context import company_context
from core.tributario import revision
from tests import helpers
from tests.ayudas_ventas import cxc_de, factura_autorizada
from tests.test_cc_ventas_consultas import clientes, como_siempre, medir
from tests.test_emision_sri import VENTAS, dueno, empresa, p12, web  # noqa: F401

pytestmark = pytest.mark.django_db
CXC, REPORTE_VENTAS, REPORTE_CXC = '/pos/ctas/collect/', '/reports/sale/', '/reports/ctas/collect/'
TODO = {'start_date': '', 'end_date': ''}
LISTADOS = {
    VENTAS: {'action': 'search', **TODO},
    REPORTE_VENTAS: {'action': 'search_report', **TODO, 'alcance': 'declarables'},
    CXC: {'action': 'search', **TODO},
    REPORTE_CXC: {'action': 'search_report', **TODO, 'alcance': 'declarables'},
}


def a_credito(empresa, dueno, desde, hasta, **datos):
    """Una factura a crédito (con su CxC) por cliente distinto: el caso en que cada fila trae relaciones propias."""
    producto = helpers.crear_producto(empresa, f'OPT-{desde:03d}', pvp='10.00')
    return [factura_autorizada(empresa, cliente, dueno, producto, credito=True, **datos)
            for cliente in clientes(empresa, desde, hasta)]


def test_listados_de_facturas_y_cxc_con_consultas_constantes_y_la_misma_respuesta(web, empresa, dueno):
    a_credito(empresa, dueno, 0, 3)
    antes = {url: medir(web, url, datos)[0] for url, datos in LISTADOS.items()}
    a_credito(empresa, dueno, 3, 30)
    for url, datos in LISTADOS.items():
        consultas, filas = medir(web, url, datos)
        assert len(filas) == 30 and consultas == antes[url], (url, antes[url], consultas)
        como_siempre(Sale if url in (VENTAS, REPORTE_VENTAS) else CtasCollect, empresa, filas)
    # Las filas comparten el JSON de la empresa y del vendedor (memo), pero cada una lo lleva completo.
    filas = medir(web, VENTAS, LISTADOS[VENTAS])[1]
    assert filas[0]['company'] == filas[-1]['company'] and filas[0]['client'] != filas[-1]['client']


@pytest.mark.parametrize('url', list(LISTADOS))
def test_paginacion_opcional_mismo_orden_que_el_listado_completo(web, empresa, dueno, url):
    a_credito(empresa, dueno, 0, 5)
    completo = medir(web, url, LISTADOS[url])[1]
    assert isinstance(completo, list) and len(completo) == 5          # sin `pagina`: la respuesta de siempre
    respuesta = medir(web, url, {**LISTADOS[url], 'pagina': '2', 'por_pagina': '2'})[1]
    assert respuesta['paginacion'] == {'pagina': 2, 'por_pagina': 2, 'total': 5, 'paginas': 3}
    assert [f['id'] for f in respuesta['filas']] == [f['id'] for f in completo[2:4]]
    assert respuesta['filas'] == completo[2:4]
    assert medir(web, url, {**LISTADOS[url], 'pagina': '9'})[1]['filas'] == []      # más allá de la última: vacía
    assert 'error' in medir(web, url, {**LISTADOS[url], 'pagina': '1', 'por_pagina': '501'})[1]


@pytest.mark.parametrize('url, datos', [(VENTAS, LISTADOS[VENTAS]),
                                        (REPORTE_VENTAS, {**LISTADOS[REPORTE_VENTAS], 'alcance': 'todos'})])
def test_la_pagina_de_un_listado_sin_orden_propio_se_pide_ordenada_por_id(web, empresa, dueno, url, datos):
    # El listado de facturas y el reporte «todos» no fijan orden: sin ORDER BY, LIMIT/OFFSET de PostgreSQL puede repetir u
    # omitir filas entre páginas. La página se pide por id; el listado completo (sin `pagina`) no cambia.
    a_credito(empresa, dueno, 0, 5)
    with CaptureQueriesContext(connection) as consultas:
        filas = web.post(url, {**datos, 'pagina': '2', 'por_pagina': '2'}).json()['filas']
    pagina = [q['sql'] for q in consultas.captured_queries if q['sql'].rstrip().endswith('LIMIT 2 OFFSET 2')]
    assert len(pagina) == 1 and 'ORDER BY "pos_sale"."id" ASC' in pagina[0], pagina
    with company_context(empresa):   # en PostgreSQL la seguridad por filas exige la empresa activa
        todas = sorted(Sale.objects.values_list('pk', flat=True))
    assert [f['id'] for f in filas] == todas[2:4]


def test_los_listados_paginados_no_cuentan_ni_muestran_otra_empresa(web, empresa, dueno, empresa_b):
    propias = a_credito(empresa, dueno, 0, 2)
    ajeno = helpers.crear_usuario('dueno.ajeno', empresa_b)
    producto = helpers.crear_producto(empresa_b, 'OPT-AJENO', pvp='10.00')
    factura_autorizada(empresa_b, helpers.crear_cliente('opt.ajeno', empresa_b, '1799999999', '0999999999'), ajeno, producto,
                       credito=True)
    for url in LISTADOS:
        respuesta = medir(web, url, {**LISTADOS[url], 'pagina': '1'})[1]
        assert respuesta['paginacion']['total'] == 2, url
        numeros = {f['voucher_number_full'] if 'voucher_number_full' in f else f['sale']['voucher_number_full']
                   for f in respuesta['filas']}
        assert numeros == {v.voucher_number_full for v in propias}, url
        assert {f.get('company', {}).get('id') or f['sale']['company']['id'] for f in respuesta['filas']} == {empresa.pk}


def test_cuentas_vencidas_de_la_revision_sin_una_consulta_por_cuenta(empresa, dueno):
    hoy = timezone.localdate()
    inicio, datos = hoy.replace(day=1), {'fecha': hoy - timedelta(days=90), 'vence': hoy - timedelta(days=60)}

    def contar():
        with company_context(empresa), CaptureQueriesContext(connection) as consultas:
            observaciones = revision.vencidas(inicio)
        return len(consultas), observaciones

    ventas = a_credito(empresa, dueno, 0, 3, **datos)
    with company_context(empresa):   # un cobro parcial vigente y otro anulado: el saldo descuenta solo el vigente
        cuenta = cxc_de(ventas[0])
        cxc.crear_abono(cuenta, 'cobro', Decimal('5.00'), hoy, 'Cobro de prueba')
        anulado = cxc.crear_abono(cuenta, 'cobro', Decimal('3.00'), hoy, 'Cobro que se anula')
        cxc.revertir_abono(anulado, timezone.now(), 'Prueba')
    antes, _ = contar()
    a_credito(empresa, dueno, 3, 30, **datos)
    despues, observaciones = contar()
    assert len(observaciones) == 30 and despues == antes, (antes, despues)
    with company_context(empresa):
        saldos = {c.pk: f'{c.saldo_actual():.2f}' for c in CtasCollect.objects.all()}
    assert {o['documento']['id']: o['importe'] for o in observaciones} == saldos
    assert saldos[cxc_de(ventas[0]).pk] == '18.00'


def test_exportacion_y_selector_de_productos_sin_una_consulta_por_categoria(web, empresa):
    def contar(url):
        with CaptureQueriesContext(connection) as consultas:
            assert web.get(url).status_code == 200
        return len(consultas)

    for n in range(3):
        helpers.crear_producto(empresa, f'OPT-P{n:02d}', pvp='10.00')
    antes = {url: contar(url) for url in ('/pos/product/export/excel/', '/reports/earnings/')}
    for n in range(3, 30):
        helpers.crear_producto(empresa, f'OPT-P{n:02d}', pvp='10.00')
    assert {url: contar(url) for url in antes} == antes


def test_kardex_lee_ventas_sin_una_consulta_por_linea(empresa, dueno):
    producto = helpers.crear_producto(empresa, 'OPT-KARDEX', pvp='10.00')
    ventas = [factura_autorizada(empresa, cliente, dueno, producto) for cliente in clientes(empresa, 0, 3)]

    def contar():
        with company_context(empresa), CaptureQueriesContext(connection) as consultas:
            movimientos = kardex.cargar([producto.pk], timezone.localdate())[producto.pk]
        return len(consultas), movimientos

    antes, movimientos = contar()
    assert [(m['tipo'], m['cantidad'], m['documento']['numero']) for m in movimientos] == \
        [('venta', 2, v.voucher_number_full) for v in ventas]
    for cliente in clientes(empresa, 3, 30):
        factura_autorizada(empresa, cliente, dueno, producto)
    despues, movimientos = contar()
    assert len(movimientos) == 30 and despues == antes, (antes, despues)
