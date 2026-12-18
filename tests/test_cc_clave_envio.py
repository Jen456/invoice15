"""Cierre comercial · clave del envío (idempotencia) de la factura, la nota de crédito, el gasto, la nota de débito y la guía
de remisión (core/pos/clave_envio.py).

Un doble envío de la pantalla con la misma clave registra el documento una sola vez (un número, una salida de stock, una
cuenta por cobrar, un envío al SRI) y la respuesta del repetido trae repetido, id y mensaje; sin clave todo sigue como antes;
un intento fallido no consume la clave; la misma clave en otra empresa es otro envío. La carrera real con dos conexiones está
en test_zz_clave_envio_concurrencia_pg.py (transacciones reales)."""
from pathlib import Path

from django.conf import settings
from django.core import mail
from django.core.files.base import ContentFile
from django.db import IntegrityError
from django.test import Client as ClienteWeb
import pytest

from core.comprobantes.models import GuiaRemision, NotaDebito
from core.configuracion import servicios as cfg
from core.pos import clave_envio, emision
from core.pos.models import Client, CreditNote, CtasCollect, Expenses, Sale, SaleDetail
from core.suscripciones.models import SubscriptionPeriod
from core.suscripciones.servicios import estado_empresa
from core.tenancy.models import ROLE_OWNER
from tests import ayuda_compras as ayuda, helpers
from tests.ayudas_proformas import crear_proforma, datos_ejemplo, productos_por_tarifa
from tests.test_cc_recorridos import acreditar, en, stock, vender_lineas
from tests.test_emision_sri import CLAVE as CLAVE_FIRMA, comprador, dueno, empresa, p12, sri, web  # noqa: F401
from tests.test_guias import formulario as formulario_guia
from tests.test_notas_debito import formulario as formulario_nota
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


# Nota de débito y guía de remisión: formularios «Revisar → Emitir» de comprobantes (la emisión redirige al listado con un
# aviso). (modelo, listado, nombre del aviso, primer número de la numeración de numerar()).
EMITIDOS = {'nota': (NotaDebito, '/comprobantes/notas-debito/', 'nota de débito', '000000004'),
            'guia': (GuiaRemision, '/comprobantes/guias/', 'guía de remisión', '000000010')}


def numerar(empresa):  # noqa: F811
    """Numeración de notas de débito (sigue a la 3) y de guías (sigue a la 9) confirmada en «Otros comprobantes»."""
    en(empresa, lambda: cfg.configurar_otro_documento(empresa, '05', 'otro_sistema', '001-002-000000003', True))
    en(empresa, lambda: cfg.configurar_otro_documento(empresa, '06', 'otro_sistema', '001-002-000000009', True))


@pytest.fixture
def factura(web, empresa, comprador, producto, sri):  # noqa: F811
    """Factura autorizada 001-002-000000271 con 2 unidades."""
    sri.respuestas_autorizacion = ['AUTORIZADO']
    vender_lineas(web, comprador, [(producto, 2)])
    return en(empresa, lambda: Sale.objects.get())


@pytest.fixture
def numeracion(empresa):  # noqa: F811
    numerar(empresa)


def emitir_comprobante(web, tipo, factura, clave=None, action='emitir'):  # noqa: F811
    """POST de la nota de débito ($1 de interés) o de la guía parcial (1 de las 2 unidades), siguiendo la redirección."""
    post = formulario_nota(motivos=[('Interés por mora', '1.00')]) if tipo == 'nota' else formulario_guia(factura, cantidad='1')
    post['action'] = action
    if clave is not None:
        post['clave_envio'] = clave
    return web.post(f'{EMITIDOS[tipo][1]}nueva/{factura.pk}/', post, follow=True)


def aviso_repetido(documento, nombre):
    return f'Esta {nombre} ya quedó guardada con el número {documento.voucher_number_full}. Revisa su estado en el listado.'


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_doble_envio_de_nota_de_debito_y_guia_parcial_con_la_misma_clave(web, empresa, factura, numeracion, sri, tipo):  # noqa: F811
    modelo, lista, nombre, numero = EMITIDOS[tipo]
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    primera = emitir_comprobante(web, tipo, factura, CLAVE)
    segunda = emitir_comprobante(web, tipo, factura, CLAVE)
    documento = en(empresa, lambda: modelo.objects.get())
    assert primera.redirect_chain == segunda.redirect_chain == [(lista, 302)] and documento.clave_envio == CLAVE
    assert 'ya quedó guardada' not in primera.content.decode()
    assert aviso_repetido(documento, nombre) in segunda.content.decode()
    assert len(sri.recepciones) == 2   # la factura y un solo envío del documento
    # el número no se consumió dos veces: el de otra pantalla es el consecutivo
    emitir_comprobante(web, tipo, factura, 'otra-pantalla-0001')
    assert numeros(empresa, modelo) == [numero, f'{int(numero) + 1:09d}']


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_nota_de_debito_y_guia_sin_clave_siguen_creando_dos(web, empresa, factura, numeracion, sri, tipo):  # noqa: F811
    """Compatibilidad: un formulario sin el campo (o con él vacío) emite como antes."""
    modelo = EMITIDOS[tipo][0]
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    emitir_comprobante(web, tipo, factura)
    emitir_comprobante(web, tipo, factura, '  ')
    assert en(empresa, lambda: list(modelo.objects.values_list('clave_envio', flat=True))) == [None, None]
    assert len(sri.recepciones) == 3


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_la_clave_sobrevive_a_revisar_y_una_carga_nueva_trae_otra(web, empresa, factura, numeracion, sri, tipo):  # noqa: F811
    modelo, lista, _, _ = EMITIDOS[tipo]
    claves = [web.get(f'{lista}nueva/{factura.pk}/').context['clave_envio'] for _ in range(2)]
    assert claves[0] != claves[1] and all(len(c) == 32 for c in claves)
    revision = emitir_comprobante(web, tipo, factura, claves[0], action='calcular').content.decode()
    assert 'Revisa antes de emitir' in revision and f'name="clave_envio" value="{claves[0]}"' in revision
    assert not en(empresa, modelo.objects.exists)
    sri.respuestas_autorizacion = ['AUTORIZADO']
    emitir_comprobante(web, tipo, factura, claves[0])
    documento = en(empresa, lambda: modelo.objects.get())
    # guardada, pero fuera del XML y del listado (editable=False)
    assert documento.clave_envio == claves[0] and claves[0] not in documento.xml_signed
    assert claves[0] not in web.get(lista).content.decode()


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_reintento_de_nota_de_debito_y_guia_tras_un_fallo_emite(web, empresa, factura, numeracion, sri, tipo):  # noqa: F811
    """La firma falla después de reservar el número: todo se deshace, la página se repinta con la misma clave y el
    reintento con ella emite con ese mismo número."""
    modelo, _, _, numero = EMITIDOS[tipo]
    empresa.electronic_signature_key = 'equivocada'
    empresa.save()
    fallida = emitir_comprobante(web, tipo, factura, CLAVE)
    assert 'La clave no abre la firma electrónica' in fallida.content.decode() and fallida.context['clave_envio'] == CLAVE
    assert not en(empresa, modelo.objects.exists)
    empresa.electronic_signature_key = CLAVE_FIRMA
    empresa.save()
    sri.respuestas_autorizacion = ['AUTORIZADO']
    assert 'ya quedó guardada' not in emitir_comprobante(web, tipo, factura, CLAVE).content.decode()
    assert en(empresa, lambda: list(modelo.objects.values_list('voucher_number', 'clave_envio'))) == [(numero, CLAVE)]


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_choque_de_nota_de_debito_y_guia_con_la_restriccion(web, empresa, factura, numeracion, sri, monkeypatch, tipo):  # noqa: F811
    """Carrera simulada como en la factura: ninguna búsqueda ve el documento del otro envío, la inserción choca con la
    restricción única, la transacción se deshace (número incluido) y se responde como un repetido."""
    modelo, lista, nombre, numero = EMITIDOS[tipo]
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 2
    emitir_comprobante(web, tipo, factura, CLAVE)
    original, vistas = clave_envio.existente, []

    def sin_ver_la_primera(m, clave):
        vistas.append(m)
        return None if len(vistas) <= 2 else original(m, clave)
    monkeypatch.setattr(clave_envio, 'existente', sin_ver_la_primera)
    r = emitir_comprobante(web, tipo, factura, CLAVE)   # sin undo(): quitaría también el SRI simulado
    documento = en(empresa, lambda: modelo.objects.get())
    assert r.redirect_chain == [(lista, 302)] and aviso_repetido(documento, nombre) in r.content.decode() and len(vistas) == 3
    emitir_comprobante(web, tipo, factura, 'otra-pantalla-0001')
    assert numeros(empresa, modelo) == [numero, f'{int(numero) + 1:09d}'] and len(sri.recepciones) == 3


def test_la_misma_clave_de_nota_de_debito_en_otra_empresa_es_otro_envio(web, empresa, factura, numeracion, sri,  # noqa: F811
                                                                        emisora_b):
    empresa_b, web_b, comprador_b, producto_b = emisora_b
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 3
    emitir_comprobante(web, 'nota', factura, CLAVE)
    vender_lineas(web_b, comprador_b, [(producto_b, 2)])
    numerar(empresa_b)
    respuesta = emitir_comprobante(web_b, 'nota', en(empresa_b, lambda: Sale.objects.get()), CLAVE)
    assert respuesta.redirect_chain == [('/comprobantes/notas-debito/', 302)]
    assert 'ya quedó guardada' not in respuesta.content.decode()
    assert (numeros(empresa, NotaDebito), numeros(empresa_b, NotaDebito)) == (['000000004'], ['000000004'])
    assert en(empresa_b, lambda: NotaDebito.objects.get().clave_envio) == CLAVE and len(sri.recepciones) == 4


@pytest.mark.parametrize('tipo', ['nota', 'guia'])
def test_reintento_de_nota_de_debito_y_guia_que_agotaron_el_cupo(web, empresa, factura, numeracion, sri, tipo):  # noqa: F811
    """Como en la factura: el reintento (misma clave) del documento que agotó el cupo vuelve al listado con el aviso del
    repetido y no con «cupo agotado»; otra pantalla (otra clave) sigue bloqueada por el plan."""
    modelo, lista, nombre, _ = EMITIDOS[tipo]
    sri.respuestas_autorizacion = ['AUTORIZADO']
    emitir_comprobante(web, tipo, factura, CLAVE)
    en(empresa, lambda: SubscriptionPeriod.objects.filter(company=empresa).update(document_limit=2, documents_used=2))
    assert estado_empresa(empresa).codigo == 'cupo_agotado'
    segunda = emitir_comprobante(web, tipo, factura, CLAVE)
    documento = en(empresa, lambda: modelo.objects.get())
    assert segunda.redirect_chain == [(lista, 302)] and aviso_repetido(documento, nombre) in segunda.content.decode()
    otra = emitir_comprobante(web, tipo, factura, 'otra-pantalla-0001')
    assert otra.status_code == 403 and otra.json()['codigo'] == 'plan'
    assert (en(empresa, modelo.objects.count), len(sri.recepciones)) == (1, 2)


def test_el_envio_sin_respuesta_reintenta_la_misma_peticion():
    """Pérdida de conexión: el envío que se queda sin respuesta abre el aviso con «Reintentar», que repite la misma
    petición (el mismo FormData, con su clave), y la factura y la nota de crédito arman ese FormData desde el formulario,
    donde va el campo oculto. Si se rehace una pantalla o el aviso, esto se conserva (clave-envio.md, «Contrato para
    Codex»)."""
    raiz = Path(settings.BASE_DIR)
    comun = raiz.joinpath('static/js/functions.js').read_text(encoding='utf-8')
    inicio = comun.index('function submit_with_formdata(args) {')
    envio = comun[inicio:comun.index('\nfunction ', inicio + 1)]
    assert 'action: function enviar() {' in envio and 'data: args.params,' in envio
    assert 'if (envio_sin_respuesta(jqXHR, textStatus)) {' in envio
    assert 'aviso_envio_sin_respuesta(args.params, enviar);' in envio
    aviso = comun[comun.index('function aviso_envio_sin_respuesta(params, reintentar) {'):inicio]
    assert "params.get('clave_envio') || params.get('clave')" in aviso and 'reintentar();' in aviso
    assert 'location' not in aviso      # ni recarga ni navega: la página conserva el formulario y su clave
    for pantalla, formulario in (('sale', 'fvSale.form'), ('credit_note', 'fv.form')):
        guion = raiz.joinpath(f'core/pos/static/{pantalla}/admin/js/form.js').read_text(encoding='utf-8')
        assert f'new FormData({formulario})' in guion and 'submit_with_formdata(args)' in guion
        assert 'clave_envio' not in guion      # ningún JavaScript la borra, la cambia ni la regenera
