"""Guarda de la importación (paquete P7 del recorrido contable; bloque 2, Parte F regla 4; core/contabilidad/historico.py).

Después de confirmar una apertura con saldos, los documentos históricos que se importan (XML subido, lista de claves o
reporte del portal del SRI en TXT o Excel) completan respaldo y detalle sin duplicar compras, cartera ni inventario:

- apagada (por defecto) o sin inicio contable, la importación se comporta como siempre;
- encendida, lo emitido hasta el corte se marca «Incluido en la apertura» y pide `confirmar_anterior_al_corte` en la ficha
  de la compra, en la del 07 y en el lote; lo que respalda la apertura (vínculo histórico vigente o auxiliar vigente de la
  apertura confirmada con su clave, su id o, si es de proveedores, su RUC, su tipo y su número) queda bloqueado; lo emitido
  después del corte no cambia; lo ya incorporado o bloqueado por otra causa no lleva la marca ni la casilla;
- la ruta `POST /contabilidad/api/apertura/guarda-importacion/` la enciende y la apaga con motivo, evento y auditoría;
- un fallo propio de la guarda deja pasar y queda en el log.

Todo con empresas y usuarios ficticios creados por las pruebas y el SRI simulado."""
import io
import json
import logging
import re
from pathlib import Path

import openpyxl
import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import historico
from core.contabilidad.models import Asiento, AuxiliarApertura, EventoApertura, InicioContable, VinculoHistorico
from core.importacion import compras as ic, recibidos, reporte_sri, servicios as sv, sri_autorizacion
from core.importacion.models import DocumentoImportado
from core.pos import emision
from core.pos.models import DebtsPay, Product, Provider, Purchase
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog, Membership
from tests import ayuda_compras as ayuda, ayudas_contables as ac, ayudas_guarda as ag, fabricas_recibidos as r, helpers
from tests.test_importacion_recibidos import ErrorDeVentas, ServicioDeVentas
from tests.test_importacion_xml_pdf import SRISimulado

pytestmark = pytest.mark.django_db
RUC_OTRA = '0990000077001'   # receptor de los documentos de OTRA-DEMO


@pytest.fixture(autouse=True)
def entorno(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
    monkeypatch.setattr(emision, '_cliente', SRISimulado())


@pytest.fixture
def empresa():
    return helpers.crear_empresa('DEMOSTRACIÓN GUARDA', ruc=r.RUC_RECEPTOR)


@pytest.fixture
def dueno(empresa):
    return helpers.crear_usuario('dueno.guarda', empresa, ROLE_OWNER)


@pytest.fixture
def proveedor(empresa):
    return ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre='PROVEEDOR FICTICIO S.A.')


@pytest.fixture
def web(client, dueno, empresa):
    helpers.iniciar_sesion(client, dueno, empresa=empresa)
    return client


@pytest.fixture
def con_retenciones(db):
    """add_retencionrecibida (permiso de Ventas) para el Propietario, como en tests/test_importacion_recibidos.py."""
    ayuda.permiso_retencion_recibida(Group.objects.get(name=ROLE_OWNER))


@pytest.fixture
def ventas(monkeypatch):
    """El registro de la retención recibida de Ventas, simulado (una llamada por registro)."""
    servicio = ServicioDeVentas()
    monkeypatch.setattr(recibidos, '_servicio_registro', lambda: (servicio, ErrorDeVentas))
    return servicio


def en(empresa, funcion, *args, **kwargs):
    """Dentro de la empresa activa, como en una petición (en PostgreSQL la seguridad por filas no deja leer nada fuera)."""
    with company_context(empresa):
        return funcion(*args, **kwargs)


def factura(fecha, secuencial, **campos):
    return r.factura(fecha=fecha, secuencial=secuencial, **campos)


def propuesta(empresa, documento):
    return en(empresa, lambda: ic.propuesta_compra(DocumentoImportado.objects.get(pk=documento.pk)))


def crear(empresa, documento, usuario, **datos):
    base = {'cod_sustento': '06', 'parte_relacionada': 'no', **datos}
    return en(empresa, lambda: ic.crear_compra_desde_documento(DocumentoImportado.objects.get(pk=documento.pk), usuario, base))


def plan_de(empresa, lote, usuario):
    return en(empresa, lambda: sv.plan_incorporacion(lote, ayuda.peticion(usuario, empresa)))


def incorporar(empresa, lote, usuario, documentos, **kw):
    return en(empresa, lambda: sv.incorporar_lote(lote, usuario, ayuda.peticion(usuario, empresa), documentos, **kw))


def conteos(empresa):
    """Lo que una incorporación crea: compras, cuentas por pagar, proveedores, documentos vinculados y asientos."""
    return en(empresa, lambda: {'compras': Purchase.objects.count(), 'por_pagar': DebtsPay.objects.count(),
                                'proveedores': Provider.objects.count(), 'asientos': Asiento.objects.count(),
                                'vinculados': DocumentoImportado.objects.filter(estado_revision='vinculado').count()})


def enviar(client, empresa, datos, *, para=None):
    cuerpo = {'empresa': (para or empresa).pk, **datos}
    return client.post(f'{ag.GUARDA}?empresa={(para or empresa).pk}', json.dumps(cuerpo), content_type='application/json')


def texto_anterior(accion='crear_compra', *, cod_doc=None, fecha=None):
    hacer, efecto = {('crear_compra', '01'): ('Crear la compra', 'volvería a sumar la cuenta por pagar y el stock'),
                     ('crear_compra', '04'): ('Registrar la nota de crédito',
                                              'volvería a descontar la cuenta por pagar del proveedor'),
                     ('crear_compra', '05'): ('Registrar la nota de débito', 'volvería a sumar la cuenta por pagar'),
                     ('registrar_retencion', '07'): ('Registrar la retención', 'volvería a descontar la cartera del cliente '
                                                                               'y a sumar el crédito tributario')}[
        (accion, cod_doc or ('07' if accion == 'registrar_retencion' else '01'))]
    return (f'Emitido el {ag.dmy(fecha or ag.antes())}, hasta el corte de la apertura contable ({ag.dmy(ag.corte())}, '
            f'inclusive): su efecto ya está en los saldos de la apertura. {hacer} {efecto}. Hazlo solo si la apertura no lo '
            'incluye; si lo incluye, déjalo como respaldo en «Documentos anteriores al corte».')


def sin_confirmar(verbo_y_cosa='crear la compra'):
    return (f'Este comprobante se emitió hasta el corte de la apertura contable ({ag.dmy(ag.corte())}, inclusive) y su '
            'efecto ya está en los saldos de la apertura: confirma que la apertura no lo incluye para '
            f'{verbo_y_cosa}, o déjalo como respaldo en «Documentos anteriores al corte».')


def auxiliar_del_proveedor(empresa, linea, documento, saldo='135.00', **campos):
    """Un documento de la cartera de la apertura (por defecto, de proveedores) con el RUC del emisor y el número del
    comprobante y sin su clave de acceso, como queda al importar los auxiliares de un Excel."""
    datos = {'identificacion': documento.emisor_ruc, 'nombre': 'PROVEEDOR FICTICIO S.A.', 'numero': documento.numero,
             **campos}
    return ac.auxiliar_de_cartera(empresa, linea, saldo, **datos)


# ---------------------------------------------------------------- la ruta: encender y apagar

class TestRuta:

    def test_enciende_y_apaga_con_motivo_evento_y_auditoria(self, web, empresa, dueno):
        ag.inicio(empresa, activa=False)
        respuesta = enviar(web, empresa, {'version': 1, 'activa': True, 'motivo': 'Empresa ficticia: probar la guarda.'})
        assert respuesta.status_code == 200, respuesta.content
        cuerpo = respuesta.json()
        assert (cuerpo['cambiada'], cuerpo['configuracion']['guarda_importacion'], cuerpo['configuracion']['version']) == (
            True, True, 2)
        assert en(empresa, lambda: InicioContable.objects.values_list('guarda_importacion', 'version',
                                                                      'actualizado_por_nombre').get()) == (True, 2, dueno.username)
        apagada = enviar(web, empresa, {'version': 2, 'activa': 'false', 'motivo': 'Fin de la prueba.'})
        assert apagada.status_code == 200 and apagada.json()['configuracion'] == {**cuerpo['configuracion'], 'version': 3,
                                                                                  'guarda_importacion': False}
        eventos = en(empresa, lambda: list(EventoApertura.objects.filter(accion='guarda_importacion_cambiada')
                                           .order_by('id').values('apertura_id', 'detalle', 'usuario_nombre')))
        corte = ag.corte().isoformat()
        assert eventos == [
            {'apertura_id': None, 'usuario_nombre': dueno.username,
             'detalle': {'activa': True, 'motivo': 'Empresa ficticia: probar la guarda.', 'version': 2, 'fecha_corte': corte}},
            {'apertura_id': None, 'usuario_nombre': dueno.username,
             'detalle': {'activa': False, 'motivo': 'Fin de la prueba.', 'version': 3, 'fecha_corte': corte}}]
        auditoria = list(AuditLog.objects.filter(company=empresa, action='guarda_importacion_cambiada').order_by('id')
                         .values_list('user_id', 'detail'))
        assert [(u, d['activa'], d['motivo'], d['version']) for u, d in auditoria] == [
            (dueno.pk, True, 'Empresa ficticia: probar la guarda.', 2), (dueno.pk, False, 'Fin de la prueba.', 3)]

    def test_el_evento_queda_en_la_apertura_confirmada(self, web, empresa):
        cuentas = ac.plan_minimo(empresa)
        _, confirmada = ac.apertura_confirmada(empresa, cuentas)
        version = en(empresa, lambda: InicioContable.objects.get().version)
        assert enviar(web, empresa, {'version': version, 'activa': True, 'motivo': 'Guarda tras confirmar.'}).status_code == 200
        evento = en(empresa, lambda: EventoApertura.objects.get(accion='guarda_importacion_cambiada'))
        assert evento.apertura_id == confirmada.pk
        historial = web.get(f'/contabilidad/api/apertura/{confirmada.pk}/?empresa={empresa.pk}').json()['historial']
        assert [h['accion'] for h in historial][-1] == 'guarda_importacion_cambiada'

    def test_mismo_estado_no_escribe(self, web, empresa):
        ag.inicio(empresa, activa=False)
        respuesta = enviar(web, empresa, {'version': 1, 'activa': False, 'motivo': 'Ya estaba apagada.'})
        assert respuesta.status_code == 200 and respuesta.json()['cambiada'] is False
        assert respuesta.json()['configuracion']['version'] == 1
        assert not en(empresa, EventoApertura.objects.exists)
        assert not AuditLog.objects.filter(action='guarda_importacion_cambiada').exists()

    def test_validacion_todos_los_campos_a_la_vez(self, web, empresa):
        ag.inicio(empresa, activa=False)
        respuesta = enviar(web, empresa, {'activa': 'quizas', 'motivo': '  '})
        assert (respuesta.status_code, respuesta.json()['codigo']) == (400, 'validacion')
        assert respuesta.json()['errores'] == {'version': ['Falta la versión de la configuración: vuelve a cargar la página '
                                                           'e inténtalo de nuevo.'],
                                               'activa': ['Indica si la guarda queda encendida o apagada: verdadero o falso.'],
                                               'motivo': ['Escribe el motivo.']}
        assert en(empresa, lambda: InicioContable.objects.values_list('guarda_importacion', 'version').get()) == (False, 1)

    def test_version_vieja_y_sin_inicio(self, web, empresa):
        sin_inicio = enviar(web, empresa, {'version': 1, 'activa': True, 'motivo': 'Sin inicio contable.'})
        assert (sin_inicio.status_code, sin_inicio.json()['codigo']) == (409, 'datos_por_completar')
        assert [f['codigo'] for f in sin_inicio.json()['faltan']] == ['inicio_sin_configurar']
        ag.inicio(empresa, activa=False)
        vieja = enviar(web, empresa, {'version': 7, 'activa': True, 'motivo': 'Pestaña vieja.'})
        assert (vieja.status_code, vieja.json()['codigo']) == (409, 'version')
        assert vieja.json()['configuracion']['version'] == 1 and vieja.json()['configuracion']['guarda_importacion'] is False
        assert web.get(f'{ag.GUARDA}?empresa={empresa.pk}').status_code == 405

    @pytest.mark.parametrize('rol, estado', [(ROLE_ADMIN, 200), (ROLE_ACCOUNTANT, 200), (ROLE_READONLY, 403),
                                             (ROLE_SELLER, 403)])
    def test_permisos(self, client, empresa, rol, estado):
        ag.inicio(empresa, activa=False)
        helpers.iniciar_sesion(client, helpers.crear_usuario(f'guarda.{rol.lower()}', empresa, rol), empresa=empresa)
        respuesta = enviar(client, empresa, {'version': 1, 'activa': True, 'motivo': 'Prueba de permisos.'})
        assert respuesta.status_code == estado
        if estado == 403:
            assert respuesta.json()['codigo'] == 'sin_permiso'
        assert en(empresa, lambda: InicioContable.objects.get().guarda_importacion) is (estado == 200)

    def test_cambio_de_empresa(self, client, empresa, dueno):
        otra = helpers.crear_empresa('OTRA-DEMO GUARDA', ruc=RUC_OTRA)
        helpers.crear_usuario('dueno.guarda.otra', otra, ROLE_OWNER)
        Membership.objects.create(user=dueno, company=otra, group=Group.objects.get(name=ROLE_OWNER))
        ag.inicio(empresa, activa=False)
        ag.inicio(otra, activa=False)
        helpers.iniciar_sesion(client, dueno, empresa=empresa)
        respuesta = enviar(client, empresa, {'version': 1, 'activa': True, 'motivo': 'Pestaña de la otra empresa.'}, para=otra)
        assert (respuesta.status_code, respuesta.json()['codigo']) == (409, 'empresa_cambiada')
        assert en(empresa, lambda: InicioContable.objects.get().guarda_importacion) is False
        assert en(otra, lambda: InicioContable.objects.get().guarda_importacion) is False


# ---------------------------------------------------------------- apagada: como siempre

class TestApagada:

    @pytest.mark.parametrize('con_inicio', [True, False])
    def test_lo_anterior_al_corte_se_incorpora_como_siempre(self, empresa, dueno, proveedor, con_inicio):
        if con_inicio:
            ag.inicio(empresa, activa=False)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        p = propuesta(empresa, documento)
        assert p['apertura'] is None and p['confirmaciones'] == [] and p['bloqueos'] == []
        lote, _ = ag.lote_de_xml(empresa, dueno, factura(ag.antes(), '000000811'))
        plan = plan_de(empresa, lote, dueno)
        assert plan['guarda'] is None and plan['confirmaciones'] == ('confirmar_plazo_ats', 'confirmar_sin_verificar',
                                                                     'confirmar_no_duplicada')
        assert [(i['estado'], i['confirmaciones'], i['apertura']) for i in plan['items']] == [('listo', [], None)]
        assert crear(empresa, documento, dueno).pk


# ---------------------------------------------------------------- encendida: ficha de la compra

class TestFichaDeLaCompra:

    def test_anterior_al_corte_se_marca_y_pide_confirmacion(self, empresa, dueno, proveedor):
        ag.inicio(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801', plazo=30))
        p = propuesta(empresa, documento)
        assert p['bloqueos'] == [] and p['confirmaciones'] == ['confirmar_anterior_al_corte']
        assert p['apertura'] == {
            'codigo': 'anterior_al_corte', 'motivo': 'fecha', 'marca': 'Incluido en la apertura', 'texto': texto_anterior(),
            'fecha_corte': ag.corte().isoformat(), 'fecha_emision': ag.antes().isoformat(),
            'confirmacion': 'confirmar_anterior_al_corte',
            'casilla': f'Confirmo que la apertura contable no incluye esta compra (emitida hasta el corte del '
                       f'{ag.dmy(ag.corte())})',
            'vinculo': None, 'auxiliar': None, 'url': '/contabilidad/apertura/historico/'}
        antes = conteos(empresa)
        with pytest.raises(sv.ErrorImportacion) as e:
            crear(empresa, documento, dueno)
        assert e.value.codigo == 'confirmar_anterior_al_corte'
        assert str(e.value) == sin_confirmar()
        assert conteos(empresa) == antes
        assert en(empresa, lambda: DocumentoImportado.objects.get(pk=documento.pk).estado_revision) == 'pendiente'
        compra = crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')
        assert conteos(empresa) == {**antes, 'compras': 1, 'por_pagar': 1, 'vinculados': 1}
        assert compra.documento.compra_id == compra.pk

    def test_el_dia_del_corte_cuenta_y_lo_posterior_no_cambia(self, empresa, dueno, proveedor):
        ag.inicio(empresa)
        del_corte = ag.importar(empresa, dueno, factura(ag.corte(), '000000801'))
        posterior = ag.importar(empresa, dueno, factura(ag.despues(), '000000802'))
        assert propuesta(empresa, del_corte)['confirmaciones'] == ['confirmar_anterior_al_corte']
        apertura = propuesta(empresa, del_corte)['apertura']   # el día del corte está dentro: el texto no dice «antes»
        assert apertura['texto'] == texto_anterior(fecha=ag.corte())
        assert apertura['casilla'] == ('Confirmo que la apertura contable no incluye esta compra (emitida hasta el corte del '
                                       f'{ag.dmy(ag.corte())})')
        with pytest.raises(sv.ErrorImportacion) as e:
            crear(empresa, del_corte, dueno)
        assert 'antes del corte' not in apertura['texto'] + apertura['casilla'] + str(e.value)
        p = propuesta(empresa, posterior)
        assert (p['apertura'], p['confirmaciones'], p['bloqueos']) == (None, [], [])
        assert crear(empresa, posterior, dueno).pk
        assert en(empresa, historico.guarda_incorporacion, empresa, del_corte) == 'anterior_al_corte'
        assert en(empresa, historico.guarda_incorporacion, empresa, posterior) is None

    def test_un_documento_que_respalda_la_apertura_queda_bloqueado(self, empresa, dueno, proveedor):
        ag.inicio(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        vinculo = ag.vincular(empresa, documento)
        p = propuesta(empresa, documento)
        texto = ('Este documento respalda la apertura contable (destino «Consulta»): no se incorpora, para no duplicar lo '
                 'que ya está en los saldos iniciales. Si el vínculo no correspondía, anúlalo en «Documentos anteriores al '
                 'corte» para incorporarlo.')
        assert p['bloqueos'] == [{'codigo': 'vinculado_a_la_apertura', 'texto': texto, 'compra_id': None}]
        assert p['confirmaciones'] == [] and (p['apertura']['codigo'], p['apertura']['marca']) == ('vinculado',
                                                                                                  'Respalda la apertura')
        assert p['apertura']['vinculo'] == {'id': vinculo.pk, 'destino': 'consulta'} and p['apertura']['confirmacion'] is None
        assert en(empresa, historico.guarda_incorporacion, empresa, documento) == 'vinculado'
        with pytest.raises(sv.ErrorImportacion) as e:
            crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')
        assert (e.value.codigo, str(e.value)) == ('vinculado_a_la_apertura', texto)
        assert conteos(empresa)['compras'] == 0
        ag.anular(empresa, vinculo)   # anulado el vínculo, vuelve a ser un anterior al corte
        assert propuesta(empresa, documento)['confirmaciones'] == ['confirmar_anterior_al_corte']
        assert crear(empresa, documento, dueno, confirmar_anterior_al_corte=True).pk

    def test_un_auxiliar_de_la_apertura_confirmada_con_su_clave_lo_bloquea(self, empresa, dueno, proveedor):
        cuentas = ac.plan_minimo(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        datos = ag.apertura_con_cartera(empresa, cuentas)
        auxiliar = ac.auxiliar_de_cartera(empresa, datos['lineas']['proveedores'], '135.00', identificacion=r.RUC_EMISOR,
                                          nombre='PROVEEDOR FICTICIO S.A.', numero='001-002-000000801',
                                          clave_acceso=documento.clave_acceso)
        assert propuesta(empresa, documento)['apertura'] is None   # guarda apagada
        ag.encender(empresa)
        assert propuesta(empresa, documento)['apertura']['codigo'] == 'anterior_al_corte'   # en preparación: solo la fecha
        ag.confirmar(empresa, datos['apertura'])
        p = propuesta(empresa, documento)
        assert p['apertura']['auxiliar'] == {'id': auxiliar.pk, 'cuenta': '2.1.01'}
        assert p['bloqueos'][0]['texto'] == ('Este comprobante está en el detalle de la apertura contable (cuenta 2.1.01 '
                                             'Proveedores, PROVEEDOR FICTICIO S.A., documento 001-002-000000801): su saldo '
                                             'ya se registró al abrir la contabilidad y no se incorpora otra vez.')
        with pytest.raises(sv.ErrorImportacion, match='no se incorpora otra vez'):
            crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')

    def test_un_auxiliar_de_proveedores_con_su_ruc_y_su_numero_lo_bloquea(self, empresa, dueno, proveedor):
        """REV-P7-1. Los auxiliares importados de un Excel traen el RUC y el número, sin la clave de acceso: el RUC del
        emisor, el tipo y el número identifican el comprobante ante el SRI. Bloqueado en la ficha, en la API y en el lote:
        ni compra ni cuenta por pagar, ni con la casilla."""
        cuentas = ac.plan_minimo(empresa)
        lote, (documento,) = ag.lote_de_xml(empresa, dueno, factura(ag.antes(), '000000801', plazo=30))
        datos = ag.apertura_con_cartera(empresa, cuentas)
        auxiliar = auxiliar_del_proveedor(empresa, datos['lineas']['proveedores'], documento)
        ag.confirmar(empresa, datos['apertura'])
        ag.encender(empresa)
        p = propuesta(empresa, documento)
        assert (p['apertura']['codigo'], p['apertura']['motivo'], p['apertura']['auxiliar']) == (
            'vinculado', 'auxiliar', {'id': auxiliar.pk, 'cuenta': '2.1.01'})
        assert p['bloqueos'] == [{'codigo': 'vinculado_a_la_apertura', 'compra_id': None, 'texto': (
            'Este comprobante está en el detalle de la apertura contable (cuenta 2.1.01 Proveedores, PROVEEDOR FICTICIO S.A., '
            f'documento {documento.numero}): su saldo ya se registró al abrir la contabilidad y no se incorpora otra vez.')}]
        assert p['confirmaciones'] == []
        item = plan_de(empresa, lote, dueno)['items'][0]
        assert (item['estado'], [b['codigo'] for b in item['bloqueos']], item['confirmaciones']) == (
            'bloqueado', ['vinculado_a_la_apertura'], [])
        antes = conteos(empresa)
        with pytest.raises(sv.ErrorImportacion) as e:
            crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')
        assert e.value.codigo == 'vinculado_a_la_apertura'
        resultado = incorporar(empresa, lote, dueno, [documento.pk], opciones={'confirmar_anterior_al_corte': 'si'})
        assert [(x['resultado'], x.get('codigo')) for x in resultado['resultados']] == [('error', 'vinculado_a_la_apertura')]
        assert conteos(empresa) == antes and (antes['compras'], antes['por_pagar']) == (0, 0)
        assert en(empresa, lambda: AuxiliarApertura.objects.get(pk=auxiliar.pk).estado) == 'vigente'

    def test_el_numero_solo_cuenta_con_el_mismo_proveedor_y_el_mismo_tipo(self, empresa, dueno, proveedor):
        """El número de otro proveedor, el de otro tipo de comprobante o el de una factura que la empresa emitió a ese RUC
        como cliente (el documento lo emitió la empresa, no el proveedor) no bloquean: el documento sigue como anterior al
        corte."""
        cuentas = ac.plan_minimo(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        datos = ag.apertura_con_cartera(empresa, cuentas)
        proveedores, clientes = datos['lineas']['proveedores'], datos['lineas']['clientes']
        auxiliar_del_proveedor(empresa, proveedores, documento, identificacion='0990000099001', nombre='OTRO PROVEEDOR')
        auxiliar_del_proveedor(empresa, proveedores, documento, documento_tipo='05')
        with company_context(empresa):   # la factura de 1 000 de la cartera didáctica deja su sitio a la del mismo RUC
            AuxiliarApertura.objects.filter(pk=datos['facturas'][1].pk).update(
                estado='anulado', anulado_en=timezone.now(), anulado_por_nombre=ac.AUTOR[1], motivo_anulacion='Prueba.')
        auxiliar_del_proveedor(empresa, clientes, documento, '1000.00', nombre='PROVEEDOR FICTICIO S.A. COMO CLIENTE')
        ag.confirmar(empresa, datos['apertura'])
        ag.encender(empresa)
        p = propuesta(empresa, documento)
        assert (p['apertura']['codigo'], p['bloqueos'], p['confirmaciones']) == (
            'anterior_al_corte', [], ['confirmar_anterior_al_corte'])

    def test_un_auxiliar_anulado_no_bloquea(self, empresa, dueno, proveedor):
        """REV-P7-5 (b). Solo cuentan los auxiliares vigentes: uno anulado, aunque tenga la clave, el id y el número del
        documento, no lo bloquea."""
        cuentas = ac.plan_minimo(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        datos = ag.apertura_con_cartera(empresa, cuentas)
        auxiliar_del_proveedor(empresa, datos['lineas']['proveedores'], documento, clave_acceso=documento.clave_acceso,
                               documento_importado_id=documento.pk, estado='anulado', anulado_en=timezone.now(),
                               anulado_por_nombre=ac.AUTOR[1], motivo_anulacion='Prueba: el auxiliar se anuló.')
        ag.confirmar(empresa, datos['apertura'])
        ag.encender(empresa)
        p = propuesta(empresa, documento)
        assert (p['apertura']['codigo'], p['bloqueos'], p['confirmaciones']) == (
            'anterior_al_corte', [], ['confirmar_anterior_al_corte'])
        assert crear(empresa, documento, dueno, confirmar_anterior_al_corte='si').pk

    def test_un_auxiliar_con_el_id_del_documento_lo_bloquea(self, empresa, dueno, proveedor):
        """REV-P7-5 (c). El auxiliar que lleva el id del documento importado (sin su clave y con otro tercero y otro número)
        lo bloquea."""
        cuentas = ac.plan_minimo(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        datos = ag.apertura_con_cartera(empresa, cuentas)
        auxiliar = ac.auxiliar_de_cartera(empresa, datos['lineas']['proveedores'], '135.00', numero='001-001-000009999',
                                          documento_importado_id=documento.pk)
        ag.confirmar(empresa, datos['apertura'])
        ag.encender(empresa)
        p = propuesta(empresa, documento)
        assert (p['apertura']['codigo'], p['apertura']['motivo'], p['apertura']['auxiliar']['id']) == (
            'vinculado', 'auxiliar', auxiliar.pk)
        with pytest.raises(sv.ErrorImportacion) as e:
            crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')
        assert e.value.codigo == 'vinculado_a_la_apertura' and conteos(empresa)['compras'] == 0

    def test_lo_ya_incorporado_no_lleva_la_marca_ni_la_casilla(self, web, empresa, dueno, proveedor):
        """REV-P7-2. Creada la compra (con la casilla), la ficha y la API ya no dicen que «su efecto ya está en los saldos de
        la apertura» ni piden la cuarta confirmación: solo el bloqueo `ya_vinculado`."""
        ag.inicio(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        crear(empresa, documento, dueno, confirmar_anterior_al_corte='si')
        p = propuesta(empresa, documento)
        assert ([b['codigo'] for b in p['bloqueos']], p['apertura']) == (['ya_vinculado'], None)
        assert 'confirmar_anterior_al_corte' not in p['confirmaciones']
        html = web.get(f'/importacion/documentos/{documento.pk}/compra/').content.decode()
        assert 'data-bloqueo="ya_vinculado"' in html
        assert 'Incluido en la apertura' not in html and 'data-guarda' not in html and 'volvería a sumar' not in html
        api = web.get(f'/importacion/api/documentos/{documento.pk}/compra/').json()
        assert (api['puede_crear'], api['propuesta']['apertura']) == (False, None)
        assert 'confirmar_anterior_al_corte' not in api['propuesta']['confirmaciones']

    def test_nota_de_credito_y_de_debito(self, empresa, dueno, proveedor):
        """REV-P7-4. Una nota de crédito o de débito recibida (también pasan por crear la compra) no mueve stock: el aviso,
        la casilla y la negativa hablan de la nota y de lo que hace con la cuenta por pagar."""
        ag.inicio(empresa)
        notas = {'04': ag.importar(empresa, dueno, r.nota_credito(fecha=ag.antes(), fecha_doc=ag.antes())),
                 '05': ag.importar(empresa, dueno, r.nota_debito(fecha=ag.antes(), fecha_doc=ag.antes()))}
        for cod_doc, nombre in (('04', 'nota de crédito'), ('05', 'nota de débito')):
            p = propuesta(empresa, notas[cod_doc])
            assert p['confirmaciones'][-1] == 'confirmar_anterior_al_corte'
            assert p['apertura']['texto'] == texto_anterior(cod_doc=cod_doc)
            assert 'stock' not in p['apertura']['texto'] and 'compra' not in p['apertura']['texto']
            assert p['apertura']['casilla'] == (f'Confirmo que la apertura contable no incluye esta {nombre} (emitida hasta '
                                                f'el corte del {ag.dmy(ag.corte())})')
            with pytest.raises(sv.ErrorImportacion) as e:
                crear(empresa, notas[cod_doc], dueno)
            assert (e.value.codigo, str(e.value)) == ('confirmar_anterior_al_corte', sin_confirmar(f'registrar la {nombre}'))

    def test_pagina_de_la_compra(self, web, empresa, dueno, proveedor):
        ag.inicio(empresa)
        producto = ayuda.crear_producto(empresa, codigo='INT-20', stock=0)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        url = f'/importacion/documentos/{documento.pk}/compra/'
        html = web.get(url).content.decode()
        assert 'data-guarda="anterior_al_corte"' in html and '<b>Incluido en la apertura.</b>' in html
        assert texto_anterior() in html
        assert 'name="confirmar_anterior_al_corte"' in html and 'Confirmo que la apertura contable no incluye esta compra' in html
        datos = {'action': 'crear', 'cod_sustento': '06', 'payment_type': 'efectivo', 'forma_pago': '20', 'parte_relacionada': 'no',
                 'date_joined': ag.despues().isoformat(), 'lineas-TOTAL_FORMS': '2', 'lineas-INITIAL_FORMS': '2',
                 'lineas-MIN_NUM_FORMS': '0', 'lineas-MAX_NUM_FORMS': '1000', 'lineas-0-indice': '0', 'lineas-0-modo': 'producto',
                 'lineas-0-product': str(producto.pk), 'lineas-1-indice': '1', 'lineas-1-modo': 'gasto'}
        sin = web.post(url, datos)
        assert sin.status_code == 200 and 'confirma que la apertura no lo incluye' in sin.content.decode()
        assert f'value="{producto.pk}" selected' in sin.content.decode()   # el formulario se conserva
        assert en(empresa, lambda: (Purchase.objects.count(), Product.objects.get(pk=producto.pk).stock)) == (0, 0)
        marcada = web.post(url, {**datos, 'payment_type': 'otro', 'confirmar_anterior_al_corte': 'si'})   # otro error
        assert 'id="id_confirmar_anterior_al_corte" value="si" checked' in marcada.content.decode()
        con = web.post(url, {**datos, 'confirmar_anterior_al_corte': 'si'})
        assert con.status_code == 302
        assert en(empresa, lambda: (Purchase.objects.count(), Product.objects.get(pk=producto.pk).stock)) == (1, 1)

    def test_api_de_la_compra(self, web, empresa, dueno, proveedor):
        ag.inicio(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        url = f'/importacion/api/documentos/{documento.pk}/compra/'
        leida = web.get(url).json()
        assert leida['puede_crear'] is True and leida['propuesta']['apertura']['marca'] == 'Incluido en la apertura'
        cuerpo = {'cod_sustento': '06', 'parte_relacionada': 'no', 'lineas': [{'indice': 0, 'modo': 'gasto'},
                                                                              {'indice': 1, 'modo': 'gasto'}]}
        sin = web.post(url, json.dumps(cuerpo), content_type='application/json')
        assert (sin.status_code, sin.json()['codigo']) == (400, 'confirmar_anterior_al_corte')
        con = web.post(url, json.dumps({**cuerpo, 'confirmar_anterior_al_corte': True}), content_type='application/json')
        assert con.status_code == 201
        respalda = ag.importar(empresa, dueno, factura(ag.antes(), '000000802'))
        ag.vincular(empresa, respalda)
        bloqueado = web.get(f'/importacion/api/documentos/{respalda.pk}/compra/').json()
        assert bloqueado['puede_crear'] is False
        assert bloqueado['propuesta']['bloqueos'][-1]['codigo'] == 'vinculado_a_la_apertura'


# ---------------------------------------------------------------- encendida: el lote (XML, lista de claves, Excel)

class TestLote:

    def test_plan_e_incorporacion(self, empresa, dueno, proveedor):
        ag.inicio(empresa)
        lote, (anterior, posterior, respalda) = ag.lote_de_xml(
            empresa, dueno, factura(ag.antes(), '000000801'), factura(ag.despues(), '000000802'),
            factura(ag.antes(), '000000803'))
        ag.vincular(empresa, respalda, destino='consulta')
        plan = plan_de(empresa, lote, dueno)
        assert plan['guarda'] == {
            'activa': True, 'fecha_corte': ag.corte().isoformat(), 'confirmacion': 'confirmar_anterior_al_corte',
            'casilla': f'Incorporar también las emitidas hasta el corte de la apertura ({ag.dmy(ag.corte())}): solo las '
                       'que la apertura no incluye (si no, se duplican cuentas por pagar, stock y retenciones)',
            'requiere': 'confirmar que la apertura no lo incluye', 'url': '/contabilidad/apertura/historico/'}
        assert plan['confirmaciones'] == sv.CONFIRMACIONES and 'confirmar_anterior_al_corte' in sv.CONFIRMACIONES
        items = {i['documento_id']: i for i in plan['items']}
        assert (items[anterior.pk]['estado'], items[anterior.pk]['confirmaciones'], items[anterior.pk]['apertura']['marca']) == (
            'requiere_datos', ['confirmar_anterior_al_corte'], 'Incluido en la apertura')
        assert (items[posterior.pk]['estado'], items[posterior.pk]['apertura']) == ('listo', None)
        assert (items[respalda.pk]['estado'], items[respalda.pk]['confirmaciones']) == ('bloqueado', [])
        assert [b['codigo'] for b in items[respalda.pk]['bloqueos']] == ['vinculado_a_la_apertura']
        assert plan['resumen']['incorporables'] == 2
        antes = conteos(empresa)
        ids = [anterior.pk, posterior.pk, respalda.pk]
        primero = incorporar(empresa, lote, dueno, ids)
        assert [(x['resultado'], x.get('codigo')) for x in primero['resultados']] == [
            ('error', 'confirmar_anterior_al_corte'), ('compra_creada', None), ('error', 'vinculado_a_la_apertura')]
        assert conteos(empresa)['compras'] == antes['compras'] + 1
        confirmado = incorporar(empresa, lote, dueno, ids, opciones={'confirmar_anterior_al_corte': 'si'})
        assert [(x['resultado'], x.get('codigo')) for x in confirmado['resultados']] == [
            ('compra_creada', None), ('ya_incorporado', None), ('error', 'vinculado_a_la_apertura')]
        otra_vez = incorporar(empresa, lote, dueno, ids, opciones={'confirmar_anterior_al_corte': True})
        assert [x['resultado'] for x in otra_vez['resultados']] == ['ya_incorporado', 'ya_incorporado', 'error']
        assert conteos(empresa)['compras'] == antes['compras'] + 2

    @pytest.mark.parametrize('perfil', ['solo_lectura', 'revisor'])
    def test_sin_permiso_no_pide_la_confirmacion_ni_lleva_la_marca(self, client, empresa, dueno, proveedor, perfil):
        """REV-P7-2 y REV-P7-5 (a), nota I3. Un perfil que no puede crear compras ve el documento bloqueado
        (`sin_permiso`, que se añade al final del plan): sin la cuarta confirmación, sin la marca y sin el texto que invita
        a crear la compra. El revisor de importaciones (sin `add_purchase`) abre además la página del lote."""
        ag.inicio(empresa)
        lote, _ = ag.lote_de_xml(empresa, dueno, factura(ag.antes(), '000000801'))
        if perfil == 'solo_lectura':
            usuario = helpers.crear_usuario('guarda.lectura', empresa, ROLE_READONLY)
        else:
            grupo = helpers.crear_grupo('REVISOR DE IMPORTACIONES GUARDA', ['view_documentoimportado',
                                                                            'change_documentoimportado'])
            usuario = helpers.crear_usuario('guarda.revisor', empresa, grupo)
        item = plan_de(empresa, lote, usuario)['items'][0]
        assert (item['estado'], [b['codigo'] for b in item['bloqueos']]) == ('bloqueado', ['sin_permiso'])
        assert (item['confirmaciones'], item['apertura']) == ([], None)
        assert plan_de(empresa, lote, dueno)['items'][0]['apertura']['codigo'] == 'anterior_al_corte'   # el dueño, sí
        if perfil == 'revisor':
            helpers.iniciar_sesion(client, usuario, empresa=empresa)
            pagina = client.get(f'/importacion/lotes/{lote.pk}/incorporar/')
            html = pagina.content.decode()
            assert pagina.status_code == 200 and 'Tu perfil no puede incorporar este documento.' in html
            assert 'Incluido en la apertura</span>' not in html and texto_anterior() not in html
            assert 'Requiere: confirmar que la apertura no lo incluye' not in html

    def test_el_plan_lee_la_guarda_una_vez(self, empresa, dueno, proveedor):
        """La guarda del lote: el inicio, los vínculos y los auxiliares de todos los documentos (tres consultas), no tres
        por documento."""
        ag.inicio(empresa)
        xmls = [factura(ag.antes(), f'{900 + n:09d}') for n in range(6)]
        lote, _ = ag.lote_de_xml(empresa, dueno, *xmls)
        with CaptureQueriesContext(connection) as todas:
            plan_de(empresa, lote, dueno)
        de_la_guarda = [q['sql'] for q in todas.captured_queries
                        if 'contabilidad_iniciocontable' in q['sql'] or 'contabilidad_vinculohistorico' in q['sql']
                        or 'contabilidad_auxiliarapertura' in q['sql']]
        assert len(de_la_guarda) == 3, de_la_guarda

    def test_lista_de_claves_y_reporte_excel_del_sri(self, empresa, dueno, proveedor, monkeypatch):
        """Los documentos que llegan por la lista de claves o por el reporte del portal del SRI en Excel pasan por la misma
        guarda que un XML subido."""
        ag.inicio(empresa)
        anterior, posterior = factura(ag.antes(), '000000801'), factura(ag.despues(), '000000802')
        claves = {r.clave(ag.antes(), '01', r.RUC_EMISOR, 2, '001', '002', '000000801'): anterior,
                  r.clave(ag.despues(), '01', r.RUC_EMISOR, 2, '001', '002', '000000802'): posterior}
        monkeypatch.setattr(emision, '_cliente', SRISimulado(claves))
        libro = openpyxl.Workbook()
        hoja = libro.active
        hoja.append(['CLAVE_ACCESO', 'RUC_EMISOR', 'FECHA_EMISION'])
        for clave in claves:
            hoja.append([clave, r.RUC_EMISOR, ''])
        salida = io.BytesIO()
        libro.save(salida)
        with company_context(empresa):
            lista = reporte_sri.filas_de_reporte('recibidos.xlsx', salida.getvalue())
            assert lista.formato == 'xlsx'
            lote = sv.crear_lote_de_claves(empresa, dueno, lista, 'reporte')
            sv.procesar_lote(lote, dueno, maximo=10, presupuesto=None)
        plan = plan_de(empresa, lote, dueno)
        por_fecha = {i['fecha_emision']: i for i in plan['items']}
        assert set(por_fecha) == {ag.antes().isoformat(), ag.despues().isoformat()}
        assert por_fecha[ag.antes().isoformat()]['confirmaciones'] == ['confirmar_anterior_al_corte']
        assert por_fecha[ag.despues().isoformat()]['apertura'] is None

    def test_pagina_del_lote(self, web, empresa, dueno, proveedor):
        ag.inicio(empresa, activa=False)
        lote, (anterior,) = ag.lote_de_xml(empresa, dueno, factura(ag.antes(), '000000801'))
        url = f'/importacion/lotes/{lote.pk}/incorporar/'
        apagada = web.get(url).content.decode()
        assert 'confirmar_anterior_al_corte' not in apagada and 'Incluido en la apertura' not in apagada
        ag.encender(empresa)
        html = web.get(url).content.decode()
        assert 'name="confirmar_anterior_al_corte" id="id_confirmar_anterior_al_corte" value="si"' in html
        assert f'Incorporar también las emitidas hasta el corte de la apertura ({ag.dmy(ag.corte())})' in html
        assert 'data-state="anterior_al_corte">Incluido en la apertura</span>' in html
        assert 'Requiere: confirmar que la apertura no lo incluye' in html and 'confirmar que no es duplicada' not in html
        assert texto_anterior() in html and 'antes del corte' not in html
        sin = web.post(url, {'documentos': [anterior.pk]})
        assert sin.status_code == 302 and conteos(empresa)['compras'] == 0
        assert any('confirma que la apertura no lo incluye' in str(m) for m in sin.wsgi_request._messages)
        con = web.post(url, {'documentos': [anterior.pk], 'confirmar_anterior_al_corte': 'si'})
        assert con.status_code == 302 and conteos(empresa)['compras'] == 1
        api = web.post(f'/importacion/api/lotes/{lote.pk}/incorporar/', json.dumps({'documentos': [anterior.pk]}),
                       content_type='application/json').json()
        assert api['resultados'][0]['resultado'] == 'ya_incorporado' and api['plan']['guarda']['activa'] is True

    def test_el_js_del_lote_envia_todas_las_confirmaciones(self):
        """static/js/importacion-masiva.js arma `opciones` con una lista escrita a mano: debe tener las mismas que el servidor
        admite (la de la guarda solo llega marcada si la página pintó su casilla)."""
        js = (Path(settings.BASE_DIR) / 'static/js/importacion-masiva.js').read_text(encoding='utf-8')
        listas = re.findall(r"\[((?:'confirmar_[a-z_]+'(?:, )?)+)\]\.forEach", js)
        assert len(listas) == 1
        enviadas = tuple(re.findall(r"'(confirmar_[a-z_]+)'", listas[0]))
        assert enviadas == sv.CONFIRMACIONES and enviadas[-1] == historico.CONFIRMACION == 'confirmar_anterior_al_corte'


# ---------------------------------------------------------------- encendida: el comprobante de retención (07)

class TestRetencion:

    def retencion(self, empresa, dueno, fecha=None, secuencial='000000010'):
        return ag.importar(empresa, dueno, r.retencion_v2(fecha=fecha or ag.antes(), secuencial=secuencial,
                                                          sustentos=[r.sustento(fecha=fecha or ag.antes())]))

    def test_servicio(self, empresa, dueno, ventas):
        ag.inicio(empresa)
        documento = self.retencion(empresa, dueno)
        with company_context(empresa), pytest.raises(sv.ErrorImportacion) as e:
            recibidos.registrar_en_retenciones_recibidas(empresa, dueno, documento)
        assert e.value.codigo == 'confirmar_anterior_al_corte' and 'para registrar la retención' in str(e.value)
        assert ventas.llamadas == []
        en(empresa, recibidos.registrar_en_retenciones_recibidas, empresa, dueno, documento, confirmar_anterior_al_corte=True)
        assert len(ventas.llamadas) == 1
        posterior = self.retencion(empresa, dueno, fecha=ag.despues(), secuencial='000000011')
        en(empresa, recibidos.registrar_en_retenciones_recibidas, empresa, dueno, posterior)
        assert len(ventas.llamadas) == 2

    def test_vinculo_bloquea(self, empresa, dueno, ventas):
        ag.inicio(empresa)
        documento = self.retencion(empresa, dueno)
        ag.vincular(empresa, documento)
        with company_context(empresa), pytest.raises(sv.ErrorImportacion) as e:
            recibidos.registrar_en_retenciones_recibidas(empresa, dueno, documento, confirmar_anterior_al_corte=True)
        assert e.value.codigo == 'vinculado_a_la_apertura' and ventas.llamadas == []

    def test_lote(self, empresa, dueno, ventas, con_retenciones):
        ag.inicio(empresa)
        lote, (documento,) = ag.lote_de_xml(empresa, dueno, r.retencion_v2(fecha=ag.antes(),
                                                                            sustentos=[r.sustento(fecha=ag.antes())]))
        item = plan_de(empresa, lote, dueno)['items'][0]
        assert (item['accion'], item['estado'], item['confirmaciones']) == ('registrar_retencion', 'requiere_datos',
                                                                           ['confirmar_anterior_al_corte'])
        assert item['apertura']['texto'] == texto_anterior('registrar_retencion')
        sin = incorporar(empresa, lote, dueno, [documento.pk])
        assert sin['resultados'][0]['codigo'] == 'confirmar_anterior_al_corte' and ventas.llamadas == []
        con = incorporar(empresa, lote, dueno, [documento.pk], opciones={'confirmar_anterior_al_corte': 'si'})
        assert con['resultados'][0]['resultado'] == 'retencion_registrada' and len(ventas.llamadas) == 1

    def test_pagina(self, web, empresa, dueno, ventas, con_retenciones):
        ag.inicio(empresa)
        documento = self.retencion(empresa, dueno)
        url = f'/importacion/documentos/{documento.pk}/retencion-recibida/'
        html = web.get(url).content.decode()
        assert 'data-guarda="anterior_al_corte"' in html and 'name="confirmar_anterior_al_corte"' in html
        assert 'Confirmo que la apertura contable no incluye esta retención (emitida hasta el corte del' in html
        sin = web.post(url, {'action': 'registrar'})
        assert sin.status_code == 200 and 'para registrar la retención' in sin.content.decode() and ventas.llamadas == []
        assert web.post(url, {'action': 'registrar', 'confirmar_anterior_al_corte': 'on'}).status_code == 302
        assert len(ventas.llamadas) == 1
        registrada = web.get(url).content.decode()   # REV-P7-2: ya registrada, ni la marca ni el aviso ni la casilla
        assert 'data-bloqueo="ya_registrada"' in registrada and 'Registrada en Retenciones recibidas' in registrada
        assert 'Incluido en la apertura' not in registrada and 'data-guarda' not in registrada
        assert 'name="confirmar_anterior_al_corte"' not in registrada
        ag.encender(empresa, activa=False)
        otro = self.retencion(empresa, dueno, secuencial='000000012')
        html = web.get(f'/importacion/documentos/{otro.pk}/retencion-recibida/').content.decode()
        assert 'confirmar_anterior_al_corte' not in html and 'data-guarda' not in html


# ---------------------------------------------------------------- la guarda nunca impide importar por un fallo propio

class TestFallo:

    def test_un_fallo_deja_pasar_y_queda_en_el_log(self, empresa, dueno, proveedor, monkeypatch, caplog):
        ag.inicio(empresa)
        documento = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))

        def roto(*args, **kwargs):
            raise RuntimeError('fallo simulado de la guarda')

        monkeypatch.setattr(historico, '_leer', roto)
        with caplog.at_level(logging.ERROR, logger='core.contabilidad.historico'):
            p = propuesta(empresa, documento)
            compra = crear(empresa, documento, dueno)
        assert p['apertura'] is None and p['confirmaciones'] == [] and compra.pk
        assert en(empresa, historico.guarda_incorporacion, empresa, documento) is None
        assert sum('Guarda de la importación' in m for m in caplog.messages) >= 2


# ---------------------------------------------------------------- aceptación: sin duplicar y aislada por empresa

class TestAceptacion:

    def test_lo_que_trae_la_apertura_no_se_duplica(self, web, empresa, dueno, proveedor):
        """La empresa trae sus estados financieros (apertura confirmada con cartera e inventario al corte) y después importa
        la factura de compra que ya está en sus proveedores iniciales: ni compra, ni cuenta por pagar, ni stock, ni
        asiento, ni cambio en los auxiliares. La que llega después del corte se incorpora como siempre."""
        cuentas = ac.plan_minimo(empresa)
        producto = ayuda.crear_producto(empresa, codigo='INT-30', stock=10)
        datos = ag.apertura_con_cartera(empresa, cuentas)
        ag.confirmar(empresa, datos['apertura'])
        respuesta = enviar(web, empresa, {'version': en(empresa, lambda: InicioContable.objects.get().version),
                                          'activa': True, 'motivo': 'Empresa ficticia con estados financieros.'})
        assert respuesta.status_code == 200
        anterior = ag.importar(empresa, dueno, factura(ag.antes(), '000000801', plazo=30))
        posterior = ag.importar(empresa, dueno, factura(ag.despues(), '000000802', plazo=30))
        foto = lambda: en(empresa, lambda: {   # noqa: E731
            **conteos(empresa), 'stock': Product.objects.get(pk=producto.pk).stock,
            'auxiliares': list(AuxiliarApertura.objects.filter(apertura=datos['apertura']).order_by('id')
                               .values_list('id', 'saldo_inicial', 'estado'))})
        antes = foto()
        datos_pagina = {'action': 'crear', 'cod_sustento': '06', 'payment_type': 'credito', 'forma_pago': '20',
                        'parte_relacionada': 'no', 'date_joined': ag.despues().isoformat(), 'end_credit': '',
                        'lineas-TOTAL_FORMS': '2', 'lineas-INITIAL_FORMS': '2', 'lineas-MIN_NUM_FORMS': '0',
                        'lineas-MAX_NUM_FORMS': '1000', 'lineas-0-indice': '0', 'lineas-0-modo': 'producto',
                        'lineas-0-product': str(producto.pk), 'lineas-1-indice': '1', 'lineas-1-modo': 'gasto'}
        assert web.post(f'/importacion/documentos/{anterior.pk}/compra/', datos_pagina).status_code == 200
        lote, (en_lote,) = ag.lote_de_xml(empresa, dueno, factura(ag.antes(), '000000803', plazo=30))
        assert incorporar(empresa, lote, dueno, [en_lote.pk])['resultados'][0]['codigo'] == 'confirmar_anterior_al_corte'
        assert foto() == antes
        assert web.post(f'/importacion/documentos/{posterior.pk}/compra/', datos_pagina).status_code == 302
        despues = foto()
        assert (despues['compras'], despues['por_pagar'], despues['stock'], despues['asientos']) == (
            antes['compras'] + 1, antes['por_pagar'] + 1, antes['stock'] + 1, antes['asientos'])
        assert despues['auxiliares'] == antes['auxiliares']

    def test_la_guarda_es_de_cada_empresa(self, empresa, dueno, proveedor):
        """DEMOSTRACIÓN con la guarda encendida y un vínculo; OTRA-DEMO sin guarda: su documento (del mismo id que el
        vínculo de la otra, si coincide) se incorpora como siempre; con la suya encendida, solo pide la confirmación."""
        otra = helpers.crear_empresa('OTRA-DEMO GUARDA', ruc=RUC_OTRA)
        dueno_otra = helpers.crear_usuario('dueno.guarda.otrademo', otra, ROLE_OWNER)
        ayuda.crear_proveedor(otra, tipo='04', ruc=r.RUC_EMISOR, nombre='PROVEEDOR FICTICIO S.A.')
        ag.inicio(empresa)
        ag.inicio(otra, activa=False)
        documento_otra = ag.importar(otra, dueno_otra, factura(ag.antes(), '000000901', receptor_id=RUC_OTRA))
        propio = ag.importar(empresa, dueno, factura(ag.antes(), '000000801'))
        ag.vincular(empresa, propio)
        with company_context(empresa):   # un vínculo de DEMOSTRACIÓN que apunta al id del documento de OTRA-DEMO
            VinculoHistorico.objects.create(documento_importado_id=documento_otra.pk, destino='consulta',
                                            clave=ac.clave('ajeno'), decidido_por_nombre=ac.AUTOR[1])
        assert propuesta(otra, documento_otra)['apertura'] is None
        ag.encender(otra)
        p = propuesta(otra, documento_otra)
        assert (p['apertura']['codigo'], p['bloqueos']) == ('anterior_al_corte', [])
        assert crear(otra, documento_otra, dueno_otra, confirmar_anterior_al_corte='si').pk
        assert propuesta(empresa, propio)['apertura']['codigo'] == 'vinculado'
        assert en(empresa, Purchase.objects.count) == 0 and en(otra, Purchase.objects.count) == 1
