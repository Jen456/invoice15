"""Cierre comercial · clave del envío (idempotencia) de la factura, la nota de crédito y el gasto (core/pos/clave_envio.py).

Un doble envío de la pantalla con la misma clave registra el documento una sola vez (un número, una salida de stock, una
cuenta por cobrar, un envío al SRI) y la respuesta del repetido trae repetido, id y mensaje; sin clave todo sigue como antes;
un intento fallido no consume la clave; la misma clave en otra empresa es otro envío. La carrera real con dos conexiones está
en test_zz_clave_envio_concurrencia_pg.py (transacciones reales)."""
from django.core import mail
from django.core.files.base import ContentFile
from django.db import IntegrityError
from django.test import Client as ClienteWeb
import pytest

from core.pos import clave_envio, emision
from core.pos.models import Client, CreditNote, CtasCollect, Expenses, Sale, SaleDetail
from core.suscripciones.models import SubscriptionPeriod
from core.suscripciones.servicios import estado_empresa
from core.tenancy.models import ROLE_OWNER
from tests import ayuda_compras as ayuda, helpers
from tests.ayudas_proformas import crear_proforma, datos_ejemplo, productos_por_tarifa
from tests.test_cc_recorridos import acreditar, en, stock, vender_lineas
from tests.test_emision_sri import CLAVE as CLAVE_FIRMA, comprador, dueno, empresa, p12, sri, web  # noqa: F401
from tests.test_proformas_conversion import emitir as emitir_proforma, precarga, secuencia

pytestmark = pytest.mark.django_db
CLAVE = '0f1e2d3c4b5a69788796a5b4c3d2e1f0'


def numeros(empresa, modelo=Sale):  # noqa: F811
    return en(empresa, lambda: sorted(modelo.objects.values_list('voucher_number', flat=True)))


@pytest.fixture
def producto(empresa):  # noqa: F811
    return ayuda.crear_producto(empresa, 'CLV-1', stock=10)


@pytest.fixture
def emisora_b(p12):  # noqa: F811
    """Otra empresa que emite (firma propia), con su propietario, su cliente y su producto."""
    empresa_b = helpers.crear_empresa('EMISORA B', environment_type=2)
    helpers.configurar_facturacion(empresa_b, estab='001', punto='002', ultimo_factura=50, ultimo_nota=0, ambiente=2)
    empresa_b.electronic_signature.save('firma.p12', ContentFile(p12), save=False)
    empresa_b.electronic_signature_key = CLAVE_FIRMA
    empresa_b.save()
    navegador = ClienteWeb()
    helpers.iniciar_sesion(navegador, helpers.crear_usuario('dueno.b.clave', empresa_b, ROLE_OWNER), empresa=empresa_b)
    cliente = helpers.crear_cliente('comprador.b.clave', empresa_b, '0991234567001', '0990000003')
    en(empresa_b, lambda: Client.objects.filter(pk=cliente.pk).update(identification_type='04'))
    return empresa_b, navegador, cliente, ayuda.crear_producto(empresa_b, 'CLV-B', stock=10)


def test_doble_envio_de_factura_a_credito_con_la_misma_clave(web, empresa, comprador, producto, sri):  # noqa: F811
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 3
    primera = vender_lineas(web, comprador, [(producto, 3)], credito=True, clave_envio=CLAVE)
    segunda = vender_lineas(web, comprador, [(producto, 3)], credito=True, clave_envio=CLAVE)
    venta = en(empresa, lambda: Sale.objects.get())
    assert 'error' not in primera and venta.clave_envio == CLAVE
    assert (segunda['repetido'], segunda['id'], segunda.get('print_url')) == (True, venta.pk, primera.get('print_url'))
    assert segunda['mensaje'] == (f'Esta factura ya quedó guardada con el número {venta.voucher_number_full}. '
                                  'Revisa su estado en el listado.')
    # un número, una salida de stock, una cuenta por cobrar, un envío al SRI
    assert (stock(empresa, producto), en(empresa, CtasCollect.objects.count), len(sri.recepciones)) == (7, 1, 1)
    # el número no se consumió dos veces: la siguiente factura es la consecutiva
    vender_lineas(web, comprador, [(producto, 1)], clave_envio='otra-pantalla-0001')
    assert numeros(empresa) == ['000000271', '000000272']


def test_doble_envio_de_nota_de_credito_con_la_misma_clave(web, empresa, comprador, producto, sri):  # noqa: F811
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 3
    vender_lineas(web, comprador, [(producto, 3)])
    venta = en(empresa, lambda: Sale.objects.get())
    detalle = en(empresa, lambda: SaleDetail.objects.get(sale=venta).pk)
    acreditar(web, venta, {detalle: 1}, clave_envio=CLAVE)
    segunda = acreditar(web, venta, {detalle: 1}, clave_envio=CLAVE)
    nota = en(empresa, lambda: CreditNote.objects.get())
    assert (segunda['repetido'], segunda['id'], nota.clave_envio) == (True, nota.pk, CLAVE)
    assert f'Esta nota de crédito ya quedó guardada con el número {nota.voucher_number_full}' in segunda['mensaje']
    assert (stock(empresa, producto), len(sri.recepciones), numeros(empresa, CreditNote)) == (8, 2, ['000000005'])


@pytest.mark.parametrize('estado', [emision.AUTORIZADA, emision.EN_PROCESO, emision.DEVUELTA])
def test_el_repetido_no_vuelve_al_sri_ni_al_correo(web, empresa, comprador, producto, sri, estado):  # noqa: F811
    """Autorizada (print_url), aún en proceso (en_proceso) o devuelta por el SRI (solo el mensaje: la pantalla va al listado):
    el repetido solo informa. Ni envío, ni consulta al SRI, ni correo, ni stock nuevos; lo pendiente sigue en el listado."""
    if estado == emision.DEVUELTA:
        sri.respuestas_recepcion = [('DEVUELTA', [('35', 'ARCHIVO NO CUMPLE ESTRUCTURA XML')])]
    else:
        sri.respuestas_autorizacion = ['AUTORIZADO' if estado == emision.AUTORIZADA else None] * 3
    vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    antes = (len(sri.recepciones), len(sri.consultas), len(mail.outbox))
    segunda = vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    venta = en(empresa, lambda: Sale.objects.get())
    assert venta.status == estado and antes[0] == 1
    assert (len(sri.recepciones), len(sri.consultas), len(mail.outbox), stock(empresa, producto)) == (*antes, 8)
    assert (segunda['repetido'], segunda['id'], bool(segunda.get('print_url')), segunda.get('en_proceso', False)) == (
        True, venta.pk, estado == emision.AUTORIZADA, estado == emision.EN_PROCESO)
    assert segunda['mensaje'] == (f'Esta factura ya quedó guardada con el número {venta.voucher_number_full}. '
                                  'Revisa su estado en el listado.')


def test_reintento_de_la_factura_que_agoto_el_cupo(web, empresa, comprador, producto, sri):  # noqa: F811
    """Si la factura agotó el cupo del plan, su reintento (misma clave) recibe la factura y no «cupo agotado», que haría
    creer que no se emitió; otra pantalla (otra clave) sigue bloqueada por el plan."""
    sri.respuestas_autorizacion = ['AUTORIZADO']
    vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    en(empresa, lambda: SubscriptionPeriod.objects.filter(company=empresa).update(document_limit=1, documents_used=1))
    assert estado_empresa(empresa).codigo == 'cupo_agotado'
    segunda = vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    assert (segunda['repetido'], segunda['id']) == (True, en(empresa, lambda: Sale.objects.get().pk))
    otra = vender_lineas(web, comprador, [(producto, 2)], clave_envio='otra-pantalla-0001')
    assert otra['codigo'] == 'plan' and 'repetido' not in otra
    assert (numeros(empresa), stock(empresa, producto), len(sri.recepciones)) == (['000000271'], 8, 1)


def test_sin_clave_dos_envios_siguen_creando_dos(web, empresa, comprador, producto, sri):  # noqa: F811
    """Compatibilidad: un cliente sin el campo (o con él vacío) emite como antes."""
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    vender_lineas(web, comprador, [(producto, 1)])
    vender_lineas(web, comprador, [(producto, 1)], clave_envio='  ')
    assert en(empresa, lambda: list(Sale.objects.values_list('clave_envio', flat=True))) == [None, None]
    assert (numeros(empresa), stock(empresa, producto), len(sri.recepciones)) == (['000000271', '000000272'], 8, 2)


def test_reintento_tras_un_fallo_con_la_misma_clave_emite(web, empresa, comprador, producto, sri):  # noqa: F811
    empresa.electronic_signature_key = 'equivocada'
    empresa.save()
    fallida = vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    assert fallida['error'].startswith('La clave no abre la firma electrónica') and not en(empresa, Sale.objects.exists)
    empresa.electronic_signature_key = CLAVE_FIRMA
    empresa.save()
    sri.respuestas_autorizacion = ['AUTORIZADO']
    assert 'repetido' not in vender_lineas(web, comprador, [(producto, 2)], clave_envio=CLAVE)
    # la venta deshecha no consumió ni la clave ni el número
    assert (numeros(empresa), stock(empresa, producto), len(sri.recepciones)) == (['000000271'], 8, 1)


@pytest.mark.parametrize('documento', ['factura', 'nota_de_credito'])
def test_envio_simultaneo_choca_con_la_restriccion_y_no_consume_el_numero(web, empresa, comprador, producto, sri,  # noqa: F811
                                                                           monkeypatch, documento):
    """Carrera simulada: ni la búsqueda inicial ni la del turno ven el documento del otro envío (aún sin confirmar); la
    inserción choca con la restricción única, la transacción se deshace (número incluido) y se responde como un repetido."""
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 3
    vender_lineas(web, comprador, [(producto, 3)], clave_envio=CLAVE)
    venta = en(empresa, lambda: Sale.objects.get())
    detalle = en(empresa, lambda: SaleDetail.objects.get(sale=venta).pk)
    if documento == 'nota_de_credito':
        acreditar(web, venta, {detalle: 1}, clave_envio=CLAVE)
    modelo = Sale if documento == 'factura' else CreditNote
    original, vistas = clave_envio.existente, []

    def sin_ver_la_primera(m, clave):
        vistas.append(m)
        return None if len(vistas) <= 2 else original(m, clave)
    monkeypatch.setattr(clave_envio, 'existente', sin_ver_la_primera)
    tipo = '01' if documento == 'factura' else '04'
    antes = secuencia(empresa, tipo)
    if documento == 'factura':
        r = vender_lineas(web, comprador, [(producto, 3)], clave_envio=CLAVE)
    else:
        r = acreditar(web, venta, {detalle: 1}, clave_envio=CLAVE)
    documento_guardado = en(empresa, lambda: modelo.objects.get(clave_envio=CLAVE))
    assert (r['repetido'], r['id'], len(vistas)) == (True, documento_guardado.pk, 3)
    assert (en(empresa, modelo.objects.count), secuencia(empresa, tipo)) == (1, antes)
    assert stock(empresa, producto) == (7 if documento == 'factura' else 8)
    assert len(sri.recepciones) == (1 if documento == 'factura' else 2)


def test_la_misma_clave_en_otra_empresa_es_otro_envio(web, empresa, comprador, producto, sri, emisora_b):  # noqa: F811
    empresa_b, web_b, comprador_b, producto_b = emisora_b
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    vender_lineas(web, comprador, [(producto, 1)], clave_envio=CLAVE)
    r = vender_lineas(web_b, comprador_b, [(producto_b, 1)], clave_envio=CLAVE)
    assert 'repetido' not in r and 'error' not in r
    assert (numeros(empresa), numeros(empresa_b)) == (['000000271'], ['000000051'])
    assert en(empresa_b, lambda: Sale.objects.get().clave_envio) == CLAVE and len(sri.recepciones) == 2


def test_factura_de_cotizacion_con_la_misma_clave(web, empresa, dueno, comprador, sri):  # noqa: F811
    """La clave va antes del bloqueo de la cotización: el reintento recibe la factura, no el aviso de «ya facturada»."""
    cotizacion = crear_proforma(empresa, dueno, datos_ejemplo(productos_por_tarifa(empresa), cliente=comprador), estado='aceptada')
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    datos = precarga(web, cotizacion)   # la misma pantalla envía dos veces
    primera = emitir_proforma(web, cotizacion, comprador, datos=datos, clave_envio=CLAVE)
    segunda = emitir_proforma(web, cotizacion, comprador, datos=datos, clave_envio=CLAVE)
    venta = en(empresa, lambda: Sale.objects.get())
    assert 'error' not in primera and (segunda['repetido'], segunda['id']) == (True, venta.pk)
    assert (secuencia(empresa), len(sri.recepciones)) == (271, 1)


def test_doble_envio_del_gasto(web, empresa, emisora_b):  # noqa: F811
    empresa_b, web_b, _, _ = emisora_b
    datos = {'action': 'add', 'type_expense': ayuda.crear_tipo_gasto(empresa, 'MOVILIZACIÓN').pk, 'description': 'Taxi',
             'date_joined': '2026-10-20', 'valor': '8.50', 'medio_pago': 'efectivo', 'referencia': '', 'clave_envio': CLAVE}
    assert web.post('/pos/expenses/add/', datos).json() == {}
    segunda = web.post('/pos/expenses/add/', datos).json()
    gasto = en(empresa, lambda: Expenses.objects.get())
    assert (segunda['repetido'], segunda['id'], gasto.clave_envio) == (True, gasto.pk, CLAVE)
    del datos['clave_envio']
    web.post('/pos/expenses/add/', datos)                       # sin clave: como antes
    datos.update(type_expense=ayuda.crear_tipo_gasto(empresa_b, 'MOVILIZACIÓN').pk, clave_envio=CLAVE)
    assert web_b.post('/pos/expenses/add/', datos).json() == {}  # la misma clave en otra empresa
    assert (en(empresa, Expenses.objects.count), en(empresa_b, Expenses.objects.count)) == (2, 1)


def test_pantallas_con_clave_nueva_y_fuera_del_json(web, empresa, comprador, producto, sri):  # noqa: F811
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    claves = set()
    for url in ('/pos/sale/admin/add/', '/pos/sale/admin/add/', '/pos/credit/note/admin/add/', '/pos/expenses/add/'):
        respuesta = web.get(url)
        assert respuesta.status_code == 200 and f'name="clave_envio" value="{respuesta.context["clave_envio"]}"' in (
            respuesta.content.decode())
        claves.add(respuesta.context['clave_envio'])
    assert len(claves) == 4 and all(len(c) == 32 for c in claves)
    vender_lineas(web, comprador, [(producto, 1)], clave_envio=CLAVE)
    venta = en(empresa, lambda: Sale.objects.get())
    acreditar(web, venta, {en(empresa, lambda: SaleDetail.objects.get(sale=venta).pk): 1}, clave_envio=CLAVE)
    for modelo in (Sale, CreditNote):   # listados, XML y RIDE no la llevan (editable=False)
        documento = en(empresa, lambda: modelo.objects.get())
        assert documento.clave_envio == CLAVE and 'clave_envio' not in en(empresa, documento.toJSON)
        assert CLAVE not in documento.xml_signed


def test_solo_el_choque_de_la_clave_se_toma_por_repetido():
    assert clave_envio.es_choque(IntegrityError('UNIQUE constraint failed: pos_sale.company_id, pos_sale.clave_envio'),
                                 'venta_clave_envio_unica')
    assert not clave_envio.es_choque(IntegrityError('UNIQUE constraint failed: pos_sale.receipt_id, pos_sale.voucher_number'),
                                     'venta_clave_envio_unica')
    assert not clave_envio.es_choque(ValueError('clave_envio'), 'venta_clave_envio_unica')
