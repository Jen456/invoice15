"""Crear un producto sin salir de la cotización: la misma alta rápida de la factura.

El editor de cotizaciones (`/proformas/add/` y `/proformas/update/<pk>/`) ofrece «Crear producto aquí» con el diálogo de la
factura (sale/admin/_producto_rapido.html + static/js/fp-producto-rapido.js): el alta va al formulario del catálogo
(`/pos/product/add/`, exige `add_product`) y el producto vuelve por `search_product_code` del propio editor. En la
cotización se añade aunque nazca sin existencias (el stock solo se informa). No emite ni consume numeración. Datos ficticios.
"""
from pathlib import Path

import pytest
from django.conf import settings
from django.db import transaction

from core.pos.models import Category, Product, Receipt, Sale
from core.proformas.models import Proforma
from core.tenancy.context import company_context
from tests import ayudas_proformas as ap
from tests import helpers

pytestmark = pytest.mark.django_db
COTIZACION, FACTURA, PRODUCTO = '/proformas/add/', '/pos/sale/admin/add/', '/pos/product/add/'
RAIZ = Path(settings.BASE_DIR)


def alta(categoria, **cambios):
    return {'action': 'add', 'name': 'Servicio ficticio cotizado', 'code': 'COT-RAPIDO-01', 'category': categoria.pk,
            'precio_con_iva': '11.50', 'price': '0.00', 'tarifa_iva': '4', **cambios}


def categoria_de(empresa):
    with company_context(empresa):
        return Category.objects.create(name='SERVICIOS FICTICIOS')


def linea(producto_id, precio='11.50'):
    return [{'product': producto_id, 'cant': 1, 'precio_con_iva': precio, 'dscto': 0, 'descripcion': ''}]


@pytest.fixture
def web(client, empresa, admin):
    helpers.configurar_facturacion(empresa)
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def test_la_cotizacion_ofrece_crear_producto_al_crear_y_al_editar(web, empresa, admin):
    borrador = ap.crear_proforma(empresa, admin)
    for url in (COTIZACION, f'/proformas/update/{borrador.pk}/'):
        html = web.get(url).content.decode()
        assert 'Crear producto aquí</button>' in html and f'data-product-url="{PRODUCTO}"' in html, url
        assert f'id="fp-proforma-productos" data-company="{empresa.pk}"' in html
        assert 'id="fp-product-dialog"' in html and 'id="fp-product-status"' in html
        # El diálogo nombra la cotización, no la factura.
        assert 'SIN SALIR DE TU COTIZACIÓN' in html and 'Volver a la cotización' in html
        assert 'Los datos de tu cotización se conservan' in html and 'SIN SALIR DE TU FACTURA' not in html
        # El módulo común se carga antes del editor que lo inicia.
        assert 0 < html.index('js/fp-producto-rapido.js') < html.index('proformas/js/form.js')


def test_la_factura_conserva_su_dialogo(web):
    html = web.get(FACTURA).content.decode()
    assert 'Crear producto aquí</button>' in html and f'data-product-url="{PRODUCTO}"' in html
    for texto in ('SIN SALIR DE TU FACTURA', 'Los datos de tu factura se conservan mientras completas este registro.',
                  'Si controlas inventario, el producto se crea sin existencias. Registra su entrada antes de venderlo.',
                  'Volver a la factura'):
        assert texto in html, texto
    assert 'cotización se conservan' not in html
    assert 0 < html.index('js/fp-producto-rapido.js') < html.index('sale/admin/js/llenado.js')


def test_producto_creado_desde_la_cotizacion_se_cotiza_sin_emitir_ni_numerar(web, empresa):
    categoria = categoria_de(empresa)
    with company_context(empresa):
        numeracion, ventas = list(Receipt.objects.values_list('pk', 'sequence')), Sale.objects.count()
    # 1) El diálogo lee el formulario del catálogo, armado para la empresa de la pantalla.
    formulario = web.get(PRODUCTO).content.decode()
    assert f'id="fp-product-context" data-company="{empresa.pk}"' in formulario and 'csrfmiddlewaretoken' in formulario
    # 2) Valida y guarda con los endpoints del catálogo.
    for patron in ('code', 'pattern'):
        assert web.post(PRODUCTO, alta(categoria, action='validate_data', pattern=patron)).json() == {'valid': True}
    assert web.post(PRODUCTO, alta(categoria)).json() == {}
    assert web.post(PRODUCTO, alta(categoria, action='validate_data', pattern='code')).json() == {'valid': False}
    # 3) Lo recupera por código en el propio editor, con el precio con IVA que se escribió.
    producto = web.post(COTIZACION, {'action': 'search_product_code', 'code': 'COT-RAPIDO-01'}).json()
    assert (producto['code'], producto['precio_con_iva'], producto['tarifa']) == ('COT-RAPIDO-01', '11.50', 15.0)
    assert producto['name'] == 'Servicio ficticio cotizado' and not producto['inventoried']
    # 4) Y la cotización se guarda con ese producto.
    r = web.post(COTIZACION, ap.datos_ejemplo(None, lineas=linea(producto['id']), action='add'))
    assert r.status_code == 200, r.content[:300]
    with company_context(empresa):
        guardada = Proforma.objects.get(pk=r.json()['proforma']['id'])
        assert [(d.product_id, str(d.precio_con_iva)) for d in guardada.detalles.all()] == [(producto['id'], '11.50')]
        assert Product.objects.filter(code='COT-RAPIDO-01').count() == 1
        assert Sale.objects.count() == ventas
        assert list(Receipt.objects.values_list('pk', 'sequence')) == numeracion
    # Repetir el alta (doble envío) no crea otro producto.
    with transaction.atomic():
        assert 'error' in web.post(PRODUCTO, alta(categoria)).json()
    with company_context(empresa):
        assert Product.objects.filter(code='COT-RAPIDO-01').count() == 1


def test_producto_inventariado_sin_existencias_tambien_se_cotiza(web, empresa):
    """En la factura no se añade hasta registrar su entrada; la cotización lo admite: el stock solo se informa."""
    assert web.post(PRODUCTO, alta(categoria_de(empresa), inventoried='on')).json() == {}
    producto = web.post(COTIZACION, {'action': 'search_product_code', 'code': 'COT-RAPIDO-01'}).json()
    assert producto['inventoried'] and producto['stock'] == 0
    r = web.post(COTIZACION, ap.datos_ejemplo(None, lineas=linea(producto['id']), action='add'))
    assert r.status_code == 200, r.content[:300]


def test_sin_permiso_de_producto_la_cotizacion_no_ofrece_el_alta(client, empresa):
    rol = helpers.crear_grupo('COTIZA SIN ALTA FICTICIA', ['add_proforma', 'view_proforma'])
    usuario = helpers.crear_usuario('cotiza.sin.alta', empresa, rol=rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    r = client.get(COTIZACION)
    html = r.content.decode()
    assert r.status_code == 200 and 'id="tblLineas"' in html           # el editor sigue disponible
    assert 'data-product-url=' not in html and 'Crear producto aquí' not in html
    assert client.post(PRODUCTO, {'action': 'add'}).status_code == 403


def test_recuperar_codigo_respeta_la_empresa_activa(web, empresa_b):
    ajeno = helpers.crear_producto(empresa_b, codigo='AJENO-COT-01')
    assert web.post(COTIZACION, {'action': 'search_product_code', 'code': ajeno.code}).json() == {}


def test_pestana_armada_para_otra_empresa_no_crea_el_producto(web, empresa, empresa_b):
    """El diálogo manda X-FPA-Empresa en cada petición: si la empresa activa ya es otra, 409 y no se crea nada."""
    categoria = categoria_de(empresa)
    otra = {'HTTP_X_FPA_EMPRESA': str(empresa_b.pk)}
    assert web.get(PRODUCTO, **otra).status_code == 409
    r = web.post(PRODUCTO, alta(categoria), **otra)
    assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada')
    assert web.post(COTIZACION, {'action': 'search_product_code', 'code': 'COT-RAPIDO-01'}, **otra).status_code == 409
    for cada in (empresa, empresa_b):
        with company_context(cada):
            assert not Product.objects.filter(code='COT-RAPIDO-01').exists()
    # Con la empresa de la pantalla, la misma petición sí guarda.
    assert web.post(PRODUCTO, alta(categoria), HTTP_X_FPA_EMPRESA=str(empresa.pk)).json() == {}


def test_las_dos_pantallas_usan_el_mismo_modulo():
    modulo = (RAIZ / 'static/js/fp-producto-rapido.js').read_text(encoding='utf-8')
    factura = (RAIZ / 'core/pos/static/sale/admin/js/llenado.js').read_text(encoding='utf-8')
    cotizacion = (RAIZ / 'core/proformas/static/proformas/js/form.js').read_text(encoding='utf-8')
    assert 'window.fpProductoRapido' in modulo and "headers['X-FPA-Empresa']" in modulo
    assert "action','search_product_code'" in modulo and "action','validate_data'" in modulo
    # La factura no vende sin existencias; la cotización añade el producto igual.
    assert 'fpProductoRapido.iniciar(' in factura and 'exigeExistencias: true' in factura and "documento: 'factura'" in factura
    assert 'fpProductoRapido.iniciar(' in cotizacion and 'exigeExistencias: false' in cotizacion
    assert "documento: 'cotización'" in cotizacion and 'fpForm.agregar(producto)' in cotizacion
    # El diálogo ya no está copiado en la pantalla de la factura.
    assert 'DOMParser' not in factura and 'DOMParser' in modulo
