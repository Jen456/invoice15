"""Cierre comercial, paquete comprobantes: reenvío por correo y causa del error en los listados de comprobantes adicionales,
filtros de esos listados, precarga del transportista y de los códigos de retención, consultas del listado de notas de
crédito y causa del error en el listado de facturas (recorrido en navegador). Datos ficticios y SRI simulado (tests/test_emision_sri.SRIFalso)."""
import json
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.comprobantes import guias as sg
from core.comprobantes.models import GuiaRemision
from core.pos import emision
from core.pos.models import Client, SaleDetail
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER
from tests import helpers
from tests.test_emision_sri import (comprador, dueno, empresa, leer, p12, producto, sri, vender, venta_de,  # noqa: F401
                                    web)
from tests.test_guias import RUC_TRANSPORTISTA, factura, formulario, numeracion  # noqa: F401

pytestmark = pytest.mark.django_db
GUIAS = '/comprobantes/guias/'
NOTAS = '/pos/credit/note/admin/'
DEVUELTA = ('DEVUELTA', [('35', 'ARCHIVO NO CUMPLE ESTRUCTURA XML')])


def emitir_guia(web, factura, sri, recepcion=None, cantidad='2'):  # noqa: F811
    """Guía por la vista; con `recepcion` (p. ej. DEVUELTA) el SRI la devuelve, sin ella la autoriza."""
    if recepcion:
        sri.respuestas_recepcion = [recepcion]
    else:
        sri.respuestas_autorizacion = ['AUTORIZADO']
    web.post(f'{GUIAS}nueva/{factura.pk}/', {**formulario(factura, cantidad=cantidad), 'action': 'emitir'})
    return leer(factura.company, lambda: GuiaRemision.objects.order_by('-id').first())


def con_correo(empresa, comprador):  # noqa: F811
    leer(empresa, lambda: Client.objects.filter(pk=comprador.pk).update(send_email_invoice=True))


class TestReenvioYCausa:

    def test_reenvia_la_autorizada_sin_tocar_el_sri(self, web, empresa, comprador, factura, numeracion, sri):  # noqa: F811
        con_correo(empresa, comprador)
        guia = emitir_guia(web, factura, sri)
        assert guia.status in emision.AUTORIZADOS
        mail.outbox.clear()
        recepciones, consultas = len(sri.recepciones), len(sri.consultas)
        html = web.post(GUIAS, {'action': 'send_email', 'id': guia.pk}, follow=True).content.decode()
        assert f'Guía de remisión {guia.voucher_number_full} reenviada por correo.' in html
        assert len(mail.outbox) == 1 and mail.outbox[0].subject.startswith(f'Guía de remisión {guia.voucher_number_full}')
        assert {a[0] for a in mail.outbox[0].attachments} == {f'{guia.access_code}.pdf', f'{guia.access_code}.xml'}
        assert (len(sri.recepciones), len(sri.consultas)) == (recepciones, consultas)     # nada sale hacia el SRI
        assert leer(empresa, lambda: GuiaRemision.objects.get(pk=guia.pk)).status == emision.ENVIADA

    def test_la_devuelta_no_se_reenvia_y_el_listado_muestra_la_causa(self, web, empresa, factura, numeracion, sri):  # noqa: F811
        guia = emitir_guia(web, factura, sri, recepcion=DEVUELTA)
        assert guia.status == emision.DEVUELTA
        mail.outbox.clear()
        html = web.post(GUIAS, {'action': 'send_email', 'id': guia.pk}, follow=True).content.decode()
        assert 'Solo se reenvían por correo los comprobantes autorizados' in html and not mail.outbox
        assert 'fp-causa-error">[35] ARCHIVO NO CUMPLE ESTRUCTURA XML</small>' in html

    def test_contador_no_reenvia_y_otra_empresa_no_alcanza(self, client, empresa, comprador, factura, numeracion, sri):  # noqa: F811
        con_correo(empresa, comprador)
        guia = emitir_guia(client, factura, sri)
        mail.outbox.clear()
        client.logout()
        helpers.iniciar_sesion(client, helpers.crear_usuario('contador.cc', empresa, ROLE_ACCOUNTANT), empresa=empresa)
        html = client.post(GUIAS, {'action': 'send_email', 'id': guia.pk}, follow=True).content.decode()
        assert 'Tu perfil no puede realizar esta acción.' in html and 'Reenviar por correo' not in html and not mail.outbox
        client.logout()
        otra = helpers.crear_empresa('AJENA CC', plan='ilimitado')
        helpers.iniciar_sesion(client, helpers.crear_usuario('dueno.ajena.cc', otra, ROLE_OWNER), empresa=otra)
        assert client.post(GUIAS, {'action': 'send_email', 'id': guia.pk}).status_code == 404 and not mail.outbox
        assert list(client.get(GUIAS, {'q': guia.voucher_number_full}).context['guias']) == []


class TestTransportista:

    def test_la_nueva_guia_trae_el_transportista_de_la_ultima_autorizada(self, web, empresa, factura, numeracion, sri):  # noqa: F811
        inicial = web.get(f'{GUIAS}nueva/{factura.pk}/').context['form'].initial
        assert 'transportista_identificacion' not in inicial
        emitir_guia(web, factura, sri, cantidad='1')
        inicial = web.get(f'{GUIAS}nueva/{factura.pk}/').context['form'].initial
        assert (inicial['transportista_tipo_identificacion'], inicial['transportista_identificacion'], inicial['placa']) == (
            '04', RUC_TRANSPORTISTA, 'GBA-1234')
        assert inicial['transportista_razon_social'] == "TRANSPORTES D'LA COSTA"
        # Una guía anulada en el SRI no se usa como referencia.
        leer(empresa, lambda: GuiaRemision.objects.update(anulado_sri_fecha=timezone.localdate()))
        assert 'transportista_identificacion' not in web.get(f'{GUIAS}nueva/{factura.pk}/').context['form'].initial
        otra = helpers.crear_empresa('AJENA TRANSPORTE', plan='ilimitado')
        with company_context(otra):
            assert sg.transportista_anterior() == {}


class TestFiltros:

    def test_texto_estado_fechas_y_valores_invalidos(self, web, empresa, factura, numeracion, sri):  # noqa: F811
        devuelta = emitir_guia(web, factura, sri, recepcion=DEVUELTA, cantidad='1')
        autorizada = emitir_guia(web, factura, sri, cantidad='1')

        def numeros(**parametros):
            return [g.voucher_number_full for g in web.get(GUIAS, parametros).context['guias']]

        ambas = [autorizada.voucher_number_full, devuelta.voucher_number_full]
        hoy = timezone.localdate()
        assert numeros() == ambas
        assert numeros(estado='con_error') == [devuelta.voucher_number_full]
        assert numeros(estado=autorizada.status) == [autorizada.voucher_number_full]
        assert numeros(q=devuelta.voucher_number_full) == [devuelta.voucher_number_full]
        assert numeros(q='001-002-000000271') == ambas                       # documento sustento (la factura)
        assert numeros(desde=(hoy + timedelta(days=1)).isoformat()) == []
        assert numeros(desde=hoy.isoformat(), hasta=hoy.isoformat()) == ambas
        assert numeros(desde='2026-13-45', hasta='ayer', estado='inventado') == ambas   # lo inválido se ignora

    def test_la_causa_no_agrega_consultas_por_fila(self, web, empresa, factura, numeracion, sri):  # noqa: F811
        emitir_guia(web, factura, sri, recepcion=DEVUELTA, cantidad='1')
        with CaptureQueriesContext(connection) as una:
            web.get(GUIAS)
        emitir_guia(web, factura, sri, recepcion=DEVUELTA, cantidad='1')
        emitir_guia(web, factura, sri, recepcion=DEVUELTA, cantidad='1')
        with CaptureQueriesContext(connection) as tres:
            html = web.get(GUIAS).content.decode()
        assert html.count('fp-causa-error') == 3 and len(tres) == len(una)


class TestListadoNotasCredito:

    def test_consultas_constantes_y_causa_del_error(self, web, empresa, comprador, producto, sri):  # noqa: F811
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto, cantidad=5)
        factura = venta_de(empresa, 271)
        detalle = leer(empresa, lambda: SaleDetail.objects.get(sale=factura))

        def nota(recepcion=None):
            if recepcion:
                sri.respuestas_recepcion = [recepcion]
            else:
                sri.respuestas_autorizacion = ['AUTORIZADO']
            web.post(f'{NOTAS}add/', {'action': 'add', 'sale': factura.pk, 'motive': 'Devolución de prueba',
                                      'create_electronic_invoice': 'on',
                                      'products': json.dumps([{'id': detalle.pk, 'quantity': 1, 'price': '1', 'dscto': 0}])})

        def buscar():
            with CaptureQueriesContext(connection) as consultas:
                filas = web.post(NOTAS, {'action': 'search', 'start_date': '', 'end_date': ''}).json()
            return filas, len(consultas)

        nota()
        filas, con_una = buscar()
        nota()
        nota()
        filas, con_tres = buscar()
        print(f'\nMEDICION listado de notas de crédito: 1 nota = {con_una} consultas; 3 notas = {con_tres} consultas')
        assert len(filas) == 3 and con_tres == con_una
        nota(DEVUELTA)
        filas, _ = buscar()
        assert [f['causa_error'] for f in filas if f['status']['id'] == emision.DEVUELTA] == ['[35] ARCHIVO NO CUMPLE ESTRUCTURA XML']


class TestListadoFacturas:
    """Recorrido en navegador del cierre: la factura devuelta mostraba solo «Devuelta por el SRI»; su listado trae ahora la
    causa como el de notas de crédito, con una sola consulta de errores para todas las filas."""

    def test_la_devuelta_trae_su_causa_sin_consultas_por_fila(self, web, empresa, comprador, producto, sri):  # noqa: F811
        def buscar(**extra):
            with CaptureQueriesContext(connection) as consultas:
                filas = web.post('/pos/sale/admin/', {'action': 'search', 'start_date': '', 'end_date': '', **extra}).json()
            return filas, len(consultas)

        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        _, con_una = buscar()
        sri.respuestas_recepcion = [DEVUELTA]
        vender(web, comprador, producto)
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        filas, con_tres = buscar()
        print(f'\nMEDICION listado de facturas: 1 factura = {con_una} consultas; 3 facturas = {con_tres} consultas')
        assert con_tres <= con_una + 1   # la consulta de errores, una vez, solo si hay devueltas
        assert sorted((f['status']['id'], f['causa_error']) for f in filas) == [
            ('authorized', ''), ('authorized', ''), (emision.DEVUELTA, '[35] ARCHIVO NO CUMPLE ESTRUCTURA XML')]
        paginado, _ = buscar(pagina='1')
        assert [f['causa_error'] for f in paginado['filas'] if f['status']['id'] == emision.DEVUELTA] == [
            '[35] ARCHIVO NO CUMPLE ESTRUCTURA XML']
