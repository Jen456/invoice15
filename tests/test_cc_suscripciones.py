"""Cierre comercial · suscripciones: la solicitud de factura de la suscripción y la activación manual se registran una
sola vez (doble clic o reenvío), la factura emitida conserva sus datos, y el aislamiento entre empresas y los permisos
de quien la pide. PayPhone no interviene (pagos simulados)."""
import pytest
from django.core import mail

from core.suscripciones.models import Payment, SubscriptionPeriod
from core.suscripciones.servicios import FACTURA_CORREGIDA, FACTURA_SIN_CAMBIOS, FACTURA_YA_EMITIDA, nuevo_pago, solicitar_factura
from core.tenancy.models import ROLE_SELLER, AuditLog
from tests import helpers
from tests.test_suscripciones import entrar, gratuita, plan  # noqa: F401 - fixture de la empresa sin plan

pytestmark = pytest.mark.django_db
DATOS = {'razon_social': 'EMPRESA FICTICIA S.A.', 'identificacion': '0912345675', 'direccion': 'Guayaquil',
         'correo': 'conta@example.com'}


def pago_aprobado(empresa, usuario=None):
    pago = nuevo_pago(empresa, plan('plan-1000'), usuario, 'programado')
    Payment.objects.filter(pk=pago.pk).update(status='aprobado')
    pago.refresh_from_db()
    return pago


def eventos(pago, clase):
    return list(pago.events.filter(kind=clase).values_list('detail', flat=True))


class TestSolicitudDeFactura:

    def test_doble_envio_con_los_mismos_datos_se_registra_una_vez(self, client, empresa, admin, django_capture_on_commit_callbacks):
        pago = pago_aprobado(empresa, admin)
        entrar(client, admin, empresa)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(f'/suscripcion/pago/{pago.uuid}/', DATOS)
            respuesta = client.post(f'/suscripcion/pago/{pago.uuid}/', DATOS, follow=True)
        assert len(eventos(pago, 'factura_solicitada')) == 1 and not eventos(pago, 'factura_corregida')
        assert sum('Factura solicitada' in m.subject for m in mail.outbox) == 1
        assert AuditLog.objects.filter(action='plan_invoice_request', company=empresa).count() == 1
        assert 'Ya registramos tu solicitud con estos datos' in respuesta.content.decode()
        assert solicitar_factura(pago, dict(DATOS)) == FACTURA_SIN_CAMBIOS

    def test_correccion_antes_de_emitir_guarda_los_datos_anteriores(self, client, empresa, admin,
                                                                    django_capture_on_commit_callbacks):
        pago = pago_aprobado(empresa, admin)
        entrar(client, admin, empresa)
        corregidos = {**DATOS, 'direccion': 'Quito'}
        with django_capture_on_commit_callbacks(execute=True):
            client.post(f'/suscripcion/pago/{pago.uuid}/', DATOS)
            client.post(f'/suscripcion/pago/{pago.uuid}/', corregidos)
        pago.refresh_from_db()
        assert pago.invoice_data['direccion'] == 'Quito'
        assert eventos(pago, 'factura_corregida') == [{'anteriores': DATOS}]
        asuntos = [m.subject for m in mail.outbox if 'Factura solicitada' in m.subject]
        assert len(asuntos) == 2 and asuntos[1].endswith('(datos corregidos)')

    def test_emitida_conserva_los_datos_con_que_se_emitio(self, client, empresa, admin):
        pago = pago_aprobado(empresa, admin)
        assert solicitar_factura(pago, DATOS) != FACTURA_YA_EMITIDA
        Payment.objects.filter(pk=pago.pk).update(invoice_number='001-001-000000123')
        entrar(client, admin, empresa)
        respuesta = client.post(f'/suscripcion/pago/{pago.uuid}/', {**DATOS, 'razon_social': 'OTRA S.A.'}, follow=True)
        pago.refresh_from_db()
        assert pago.invoice_data == DATOS and len(pago.events.filter(kind__startswith='factura_')) == 1
        assert 'ya fue emitida con los datos registrados' in respuesta.content.decode()

    def test_otra_empresa_no_puede_pedirla(self, client, empresa, empresa_b, admin):
        ajeno = pago_aprobado(empresa_b)
        entrar(client, admin, empresa)
        assert client.post(f'/suscripcion/pago/{ajeno.uuid}/', DATOS).status_code == 404
        ajeno.refresh_from_db()
        assert not ajeno.invoice_requested and not ajeno.events.filter(kind__startswith='factura_').exists()

    def test_rol_sin_gestion_del_plan_no_la_pide(self, client, empresa):
        pago = pago_aprobado(empresa)
        vendedor = helpers.crear_usuario('vendedor.factura', empresa, ROLE_SELLER)
        entrar(client, vendedor, empresa)
        assert client.post(f'/suscripcion/pago/{pago.uuid}/', DATOS).status_code in (302, 403)
        pago.refresh_from_db()
        assert not pago.invoice_requested

    def test_se_corrige_una_vez_aunque_se_repita(self, empresa):
        pago = pago_aprobado(empresa)
        solicitar_factura(pago, DATOS)
        assert solicitar_factura(pago, {**DATOS, 'correo': 'otro@example.com'}) == FACTURA_CORREGIDA
        assert solicitar_factura(pago, {**DATOS, 'correo': 'otro@example.com'}) == FACTURA_SIN_CAMBIOS
        assert len(eventos(pago, 'factura_corregida')) == 1


class TestActivacionManual:

    URL = '/plataforma/suscripciones/payment/activar/'

    def test_doble_clic_no_activa_dos_veces(self, client, superusuario, gratuita):  # noqa: F811
        helpers.iniciar_sesion(client, superusuario)
        datos = {'company': gratuita.pk, 'plan': plan('ilimitado').pk, 'mode': 'inmediato', 'note': 'Transferencia 991'}
        assert client.post(self.URL, datos).status_code == 302
        segunda = client.post(self.URL, datos)
        assert segunda.status_code == 200 and 'no se activa dos veces' in segunda.content.decode()
        assert Payment.objects.filter(company=gratuita, method='manual').count() == 1
        assert SubscriptionPeriod.objects.filter(company=gratuita).count() == 1
        # otro comprobante sí es otro pago: se encadena al período en curso, sin perder días
        assert client.post(self.URL, {**datos, 'note': 'Transferencia 992'}).status_code == 302
        primero, segundo = SubscriptionPeriod.objects.filter(company=gratuita).order_by('starts_at')
        assert segundo.starts_at == primero.ends_at and segundo.status == 'programada'

    def test_solo_la_plataforma(self, client, empresa, admin, gratuita):  # noqa: F811
        entrar(client, admin, empresa)
        respuesta = client.post(self.URL, {'company': gratuita.pk, 'plan': plan('ilimitado').pk, 'mode': 'inmediato',
                                           'note': 'Transferencia 993'})
        assert respuesta.status_code in (302, 403)
        assert not Payment.objects.filter(company=gratuita).exists()
