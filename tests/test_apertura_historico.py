"""Documentos anteriores al corte (paquete P11 del recorrido contable; bloque 2, Parte F reglas 1 a 3, aceptaciones 4 y 6
de C6-A, nota I3 del cierre del corte 1): la lista con sus candidatos, destinar un documento importado (consulta,
completar un documento de la cartera inicial o reconstrucción) y anular el vínculo; y la marca de la guarda en la ficha
del documento importado y en sus bandejas (lista única de la interfaz, entrada 19).

Una empresa que trae sus estados financieros no registra sus años anteriores: el XML de la factura inicial completa el
documento de la cartera (clave, fecha y total, solo donde está vacío), queda vinculado y nada de la operación cambia
(ventas, compras, cartera, libros, asientos, kardex ni stock). Por la API, con datos ficticios: DEMOSTRACIÓN, OTRA-DEMO y
los usuarios que crea cada prueba; el SRI, simulado. Lo que solo se ve en PostgreSQL (seguridad por filas, bloqueos y
envíos a la vez) está en tests/test_zz_apertura_historico_pg.py."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.comprobantes.models import RetencionRecibida
from core.contabilidad import capacidades, cobertura, construccion, historico
from core.contabilidad.models import (AplicacionAuxiliar, Asiento, AuxiliarApertura, Contabilizacion, EventoApertura,
                                      InicioContable, LineaAsiento, MovimientoManual, SaldoCuentaMes, VinculoHistorico)
from core.importacion import compras as ic, servicios as sv, sri_autorizacion
from core.importacion.models import DocumentoImportado
from core.pos import emision
from core.pos.models import CtasCollect, DebtsPay, PaymentsCtaCollect, Product, Purchase, Sale
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER,
                                 AuditLog)
from core.tributario import libros
from tests import ayuda_compras as ayuda, ayudas_contables as ac, ayudas_guarda as ag, ayudas_historico as ah
from tests import fabricas_recibidos as r, helpers
from tests.test_importacion_xml_pdf import SRISimulado

pytestmark = pytest.mark.django_db

API = ah.API
CAPACIDADES = '/contabilidad/api/capacidades/'
T = historico.T


@pytest.fixture(autouse=True)
def entorno(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
    monkeypatch.setattr(emision, '_cliente', SRISimulado())


@pytest.fixture
def empresa(db):
    return helpers.crear_empresa('DEMOSTRACIÓN', ruc=r.RUC_RECEPTOR)


@pytest.fixture
def otra(db):
    return helpers.crear_empresa('OTRA-DEMO', ruc=ah.RUC_OTRA)


@pytest.fixture
def dueno(empresa):
    return helpers.crear_usuario('dueno.historico', empresa, ROLE_OWNER)


@pytest.fixture
def escena(empresa, dueno):
    return ah.apertura_historica(empresa)


@pytest.fixture
def web(client, dueno, empresa):
    helpers.iniciar_sesion(client, dueno, empresa=empresa)
    return client


@pytest.fixture
def factura(empresa, dueno, escena):
    """El XML de la factura inicial de 2 000 (FACTURA_1), emitida antes del corte, importado y verificado."""
    return ah.importar(empresa, dueno, ah.factura_emitida(empresa))


# ---------------------------------------------------------------- ayudas

def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


def con_empresa(ruta, empresa):
    return f'{ruta}{"&" if "?" in ruta else "?"}empresa={empresa.pk}'


def enviar(client, ruta, empresa, datos=None):
    return client.post(con_empresa(ruta, empresa), json.dumps({'empresa': empresa.pk, **(datos or {})}, default=str),
                       content_type='application/json')


def leer(client, empresa, consulta='', estado=200):
    respuesta = client.get(con_empresa(f'{API}{consulta}', empresa))
    assert respuesta.status_code == estado, respuesta.content
    return respuesta.json()


def destinar(client, empresa, documento, destino='consulta', **campos):
    return enviar(client, f'{API}{documento.pk}/destino/', empresa, {'clave': ac.clave('destino'), 'destino': destino,
                                                                      **campos})


def anular(client, empresa, vinculo_id, motivo='El comprobante no respalda la apertura.'):
    return enviar(client, f'{API}vinculos/{vinculo_id}/anular/', empresa, {'motivo': motivo})


def rechazo(respuesta, estado, codigo):
    assert respuesta.status_code == estado, respuesta.content
    assert respuesta.json()['codigo'] == codigo, respuesta.json()
    return respuesta.json()


def item(datos, documento):
    return next(d for d in datos['documentos'] if d['id'] == documento.pk)


def recargar(empresa, fila):
    return en(empresa, lambda: type(fila).objects.get(pk=fila.pk))


def vinculos(empresa):
    return en(empresa, lambda: list(VinculoHistorico.objects.order_by('id').values_list(
        'documento_importado_id', 'destino', 'auxiliar_id', 'estado')))


def eventos(empresa, accion):
    return en(empresa, lambda: list(EventoApertura.objects.filter(accion=accion).order_by('id').values_list('detalle', flat=True)))


def auditorias(empresa, accion):
    return list(AuditLog.objects.filter(company=empresa, action=accion).order_by('id').values_list('detail', flat=True))


def guarda(empresa, documento):
    """Lo que dice la guarda del documento, dentro de la empresa (en PostgreSQL, sin empresa activa la seguridad por
    filas no deja leer el inicio y la guarda deja pasar)."""
    return en(empresa, lambda: historico.guarda_incorporacion(empresa, type(documento).objects.get(pk=documento.pk)))


def campos_de(empresa, auxiliar):
    return en(empresa, lambda: AuxiliarApertura.objects.filter(pk=auxiliar.pk).values(
        'clave_acceso', 'documento_fecha', 'documento_total', 'documento_importado_id', 'saldo_inicial', 'estado').get())


def foto(empresa):
    """Lo que destinar no toca nunca: la operación (ventas, cartera, compras, retenciones), los libros del mes del
    comprobante, el libro diario y sus acumulados, el kardex y el stock."""
    mes = ag.antes().replace(day=1)

    def leida():
        return {'ventas': Sale.objects.count(), 'cxc': CtasCollect.objects.count(), 'cobros': PaymentsCtaCollect.objects.count(),
                'compras': Purchase.objects.count(), 'cxp': DebtsPay.objects.count(),
                'retenciones': RetencionRecibida.objects.count(), 'kardex': MovimientoManual.objects.count(),
                'stock': sorted(Product.objects.values_list('id', 'stock')),
                'asientos': sorted(Asiento.objects.values_list('id', 'numero', 'tipo')), 'lineas': LineaAsiento.objects.count(),
                'saldos': sorted(SaldoCuentaMes.objects.values_list('cuenta_id', 'anio', 'mes', 'debe', 'haber')),
                'expedientes': Contabilizacion.objects.count(), 'aplicaciones': AplicacionAuxiliar.objects.count(),
                'libro_ventas': json.dumps(libros.libro_ventas(mes).filas, default=str, sort_keys=True),
                'libro_compras': json.dumps(libros.libro_compras(mes).filas, default=str, sort_keys=True)}
    return en(empresa, leida)


def entrar(client, empresa, rol=ROLE_OWNER, nombre=None):
    usuario = helpers.crear_usuario(nombre or f'historico.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


# ---------------------------------------------------------------- aceptación 4

class TestAceptacion4:
    """Importar el XML de la factura inicial y destinarlo: el documento de la cartera inicial queda completado y vinculado,
    con sus eventos; la operación, los libros, el diario y el stock, idénticos."""

    def test_la_factura_inicial_completa_y_vincula_su_documento(self, web, empresa, dueno, escena, factura):
        f1, f2 = escena['facturas']
        en(empresa, lambda: helpers.crear_producto(empresa))
        antes = foto(empresa)
        lista = leer(web, empresa)
        assert (lista['corte'], lista['apertura']['id'], lista['estado'], lista['faltan'], lista['capacidades'],
                lista['guarda_importacion'], lista['resumen']) == (
            ag.corte().isoformat(), escena['apertura'].pk, 'pendiente', [], {'destinar': True}, False,
            {'pendientes': 1, 'destinados': 0})
        fila = item(lista, factura)
        assert (fila['tipo'], fila['numero'], fila['clasificacion'], fila['total'], fila['tercero'], fila['anterior_al_corte'],
                fila['fecha_emision']) == ('01', ah.FACTURA_1, 'emitido', '2000.00',
                                           {'identificacion': ah.CLIENTE, 'nombre': ah.CLIENTE_NOMBRE}, True,
                                           ag.antes().isoformat())
        assert (fila['destino'], fila['bloqueo'], fila['destinos']) == (None, None, ['consulta', 'auxiliar_apertura'])
        assert [(c['auxiliar_id'], c['exacto'], c['razones'], c['saldo_inicial'], c['cuenta']['codigo'])
                for c in fila['candidatos']] == [(f1.pk, False, ['tercero', 'numero', 'tipo'], '2000.00', '1.1.03')]
        assert fila['candidatos'][0]['pendiente'] == ['documento_fecha', 'vencimiento', 'clave_acceso', 'documento_total']
        assert fila['efectos_previstos'] == {'consulta': T['efecto_consulta'], 'auxiliar_apertura': T['efecto_auxiliar'],
                                             'reconstruccion': None}
        assert fila['capacidades'] == {'destinar': True, 'anular': False, 'aprobar_revision': True}
        assert fila['verificacion'] == {'estado': 'verificada_sri', 'nombre': 'Autorización confirmada en el SRI',
                                        'bloquea': False}
        assert fila['recurso'] == {'tipo': 'documento_importado', 'id': factura.pk,
                                   'api': f'/importacion/api/documentos/{factura.pk}/'}

        respuesta = destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=f1.pk, confirmar_coincidencia=True,
                             nota='Factura del saldo inicial del cliente')
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['vinculo', 'auxiliar', 'cambios', 'revision', 'documento', 'repetido']
        vinculo = datos['vinculo']
        assert (vinculo['documento_id'], vinculo['destino'], vinculo['auxiliar_id'], vinculo['apertura_id'],
                vinculo['coincidencia'], vinculo['estado'], vinculo['nota'], vinculo['decidido_por']) == (
            factura.pk, 'auxiliar_apertura', f1.pk, escena['apertura'].pk, 'revisada', 'vigente',
            'Factura del saldo inicial del cliente', 'dueno.historico')
        assert vinculo['documento'] == {'clave_acceso': factura.clave_acceso, 'tipo': '01', 'numero': ah.FACTURA_1,
                                        'fecha_emision': ag.antes().isoformat()}
        assert datos['cambios'] == {'documento_importado_id': [None, factura.pk], 'clave_acceso': ['', factura.clave_acceso],
                                    'documento_fecha': [None, ag.antes().isoformat()],
                                    'documento_total': [None, '2000.00']}
        assert datos['repetido'] is False
        assert datos['auxiliar']['documento'] == {'tipo': '01', 'numero': ah.FACTURA_1, 'fecha': ag.antes().isoformat(),
                                                  'vencimiento': None, 'clave_acceso': factura.clave_acceso, 'total': '2000.00'}
        assert datos['auxiliar']['documento_importado'] == {'id': factura.pk, 'estado': 'vigente'}
        assert (datos['auxiliar']['saldo_inicial'], datos['auxiliar']['saldo']) == ('2000.00', '2000.00')
        assert datos['documento']['destino']['id'] == vinculo['id'] and datos['documento']['capacidades']['anular'] is True
        # El documento de la cartera: solo sus campos vacíos, nunca el saldo; el otro documento, intacto.
        assert campos_de(empresa, f1) == {'clave_acceso': factura.clave_acceso, 'documento_fecha': ag.antes(),
                                          'documento_total': Decimal('2000.00'), 'documento_importado_id': factura.pk,
                                          'saldo_inicial': Decimal('2000.00'), 'estado': 'vigente'}
        assert campos_de(empresa, f2)['documento_importado_id'] is None
        # Sus eventos: uno por campo completado (con su origen) y el del destino, con la versión de la apertura una vez.
        completados = eventos(empresa, 'auxiliar_completado')
        assert sorted(e['campo'] for e in completados) == ['clave_acceso', 'documento_fecha', 'documento_importado_id',
                                                           'documento_total']
        assert {e['origen']['tipo'] for e in completados} == {'documento_importado'}
        assert {e['origen']['vinculo_id'] for e in completados} == {vinculo['id']}
        destinado = eventos(empresa, 'historico_destinado')
        assert len(destinado) == 1 and (destinado[0]['vinculo_id'], destinado[0]['destino'], destinado[0]['campos'],
                                        destinado[0]['revision']) == (
            vinculo['id'], 'auxiliar_apertura', ['clave_acceso', 'documento_fecha', 'documento_importado_id',
                                                 'documento_total'], 'aprobado')
        assert recargar(empresa, escena['apertura']).version == escena['apertura'].version + 1
        assert [(a['vinculo'], a['destino'], a['auxiliar'], a['revision']) for a in auditorias(empresa, 'historico_destinado')] == [
            (vinculo['id'], 'auxiliar_apertura', f1.pk, 'aprobado')]
        # Nada de la operación ni del libro cambia.
        assert foto(empresa) == antes
        # El Propietario puede revisar en la importación: el documento queda aprobado, con la propuesta de la importación
        # (no contabilizada).
        documento = recargar(empresa, factura)
        assert datos['revision']['estado'] == 'aprobado' and documento.estado_revision == 'aprobado'
        assert datos['revision']['propuesta_de_importacion'] == ('no_contabilizada' if documento.estado_contable == 'propuesta'
                                                                 else None)
        # Ya no está pendiente: está destinado.
        assert leer(web, empresa)['documentos'] == []
        destinados = leer(web, empresa, '?estado=destinado')
        assert [d['id'] for d in destinados['documentos']] == [factura.pk]
        assert destinados['resumen'] == {'pendientes': 0, 'destinados': 1}
        assert item(destinados, factura)['candidatos'] == [] and item(destinados, factura)['destinos'] == []

    def test_con_la_guarda_encendida_la_importacion_ya_no_lo_incorpora(self, client, empresa, dueno, escena):
        """Un comprobante recibido de la cartera inicial (la deuda con el proveedor), destinado por el Contador (que no
        revisa en la importación: el documento sigue pendiente): la guarda lo bloquea y la compra no se crea (no hay
        segunda cuenta por pagar ni stock)."""
        ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre=ah.PROVEEDOR_NOMBRE)
        ag.encender(empresa)
        recibida = ah.importar(empresa, dueno, ah.factura_recibida())
        entrar(client, empresa, ROLE_ACCOUNTANT)
        fila = item(leer(client, empresa), recibida)
        assert [(c['auxiliar_id'], c['naturaleza']) for c in fila['candidatos']] == [(escena['deuda'].pk, 'proveedor')]
        respuesta = destinar(client, empresa, recibida, 'auxiliar_apertura', confirmar_coincidencia=True)
        assert respuesta.status_code == 201, respuesta.content
        assert respuesta.json()['vinculo']['auxiliar_id'] == escena['deuda'].pk
        assert recargar(empresa, recibida).estado_revision == 'pendiente'
        assert guarda(empresa, recibida) == historico.VINCULADO
        with company_context(empresa), pytest.raises(sv.ErrorImportacion) as error:
            ic.crear_compra_desde_documento(recargar(empresa, recibida), dueno, {
                'cod_sustento': '06', 'parte_relacionada': 'no', historico.CONFIRMACION: True})
        assert error.value.codigo == historico.BLOQUEO
        assert en(empresa, Purchase.objects.count) == 0 and en(empresa, DebtsPay.objects.count) == 0


# ---------------------------------------------------------------- candidatos (regla 2)

class TestCandidatos:

    def test_unico_se_elige_solo_con_la_confirmacion(self, web, empresa, escena, factura):
        sin_confirmar = destinar(web, empresa, factura, 'auxiliar_apertura')
        errores = rechazo(sin_confirmar, 400, 'validacion')['errores']
        assert errores == {'confirmar_coincidencia': [T['confirmar_coincidencia'].format(numero=ah.FACTURA_1)]}
        assert vinculos(empresa) == [] and eventos(empresa, 'auxiliar_completado') == []
        respuesta = destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True)
        assert respuesta.status_code == 201 and respuesta.json()['vinculo']['auxiliar_id'] == escena['facturas'][0].pk

    def test_por_clave_de_acceso_es_exacto(self, web, empresa, escena, factura):
        f1 = escena['facturas'][0]
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=f1.pk).update(clave_acceso=factura.clave_acceso))
        fila = item(leer(web, empresa), factura)
        assert [(c['auxiliar_id'], c['exacto'], c['razones'], c['texto']) for c in fila['candidatos']] == [
            (f1.pk, True, ['clave_acceso'], T['razon_clave'])]
        respuesta = destinar(web, empresa, factura, 'auxiliar_apertura')   # sin elegir ni confirmar
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert (datos['vinculo']['auxiliar_id'], datos['vinculo']['coincidencia']) == (f1.pk, 'clave_acceso')
        assert sorted(datos['cambios']) == ['documento_fecha', 'documento_importado_id', 'documento_total']

    def test_ambiguo_sin_elegir(self, web, empresa, escena, factura):
        f1 = escena['facturas'][0]
        gemelo = ac.auxiliar_de_cartera(empresa, escena['lineas']['clientes'], '500.00', identificacion=ah.CLIENTE,
                                        nombre=ah.CLIENTE_NOMBRE, numero=ah.FACTURA_1, documento_tipo='')
        assert [c['auxiliar_id'] for c in item(leer(web, empresa), factura)['candidatos']] == [f1.pk, gemelo.pk]
        datos = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True), 409,
                        'candidato_ambiguo')
        assert datos['error'] == T['candidato_ambiguo'].format(n=2)
        assert [(c['auxiliar_id'], c['razones']) for c in datos['candidatos']] == [
            (f1.pk, ['tercero', 'numero', 'tipo']), (gemelo.pk, ['tercero', 'numero'])]
        assert vinculos(empresa) == []
        elegido = destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=f1.pk, confirmar_coincidencia=True)
        assert elegido.status_code == 201 and elegido.json()['vinculo']['auxiliar_id'] == f1.pk

    def test_sin_candidato(self, web, empresa, dueno, escena):
        otra_factura = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000177'))
        assert item(leer(web, empresa), otra_factura)['candidatos'] == []
        datos = rechazo(destinar(web, empresa, otra_factura, 'auxiliar_apertura', confirmar_coincidencia=True), 409,
                        'sin_candidato')
        assert datos['candidatos'] == [] and vinculos(empresa) == []

    def test_contradictorio_no_escribe_nada(self, web, empresa, escena, factura):
        """Lo escrito en el documento de la cartera manda: un dato del XML que lo contradice es `auxiliar_no_coincide`, con
        todos los campos a la vez, y nada cambia (ni el auxiliar, ni el vínculo, ni los eventos, ni la versión)."""
        f1 = escena['facturas'][0]
        otra_fecha = ag.antes() - timedelta(days=5)
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=f1.pk).update(documento_fecha=otra_fecha,
                                                                            documento_total=Decimal('2100.00')))
        version = recargar(empresa, escena['apertura']).version
        datos = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=f1.pk, confirmar_coincidencia=True),
                        409, 'auxiliar_no_coincide')
        assert set(datos['errores']) == {'campos.documento_fecha', 'campos.documento_total'} and datos['auxiliar_id'] == f1.pk
        assert datos['errores']['campos.documento_total'] == [T['campo_otro'].format(aux='el total 2100.00', doc='2000.00')]
        assert campos_de(empresa, f1)['documento_importado_id'] is None and campos_de(empresa, f1)['clave_acceso'] == ''
        assert vinculos(empresa) == [] and eventos(empresa, 'auxiliar_completado') == []
        assert recargar(empresa, escena['apertura']).version == version

    def test_otro_tercero_otro_numero_y_otra_naturaleza(self, web, empresa, escena, factura):
        f2, deuda = escena['facturas'][1], escena['deuda']
        numero = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=f2.pk, confirmar_coincidencia=True),
                         409, 'auxiliar_no_coincide')['errores']
        assert numero == {'documento.numero': [T['numero_otro'].format(doc=ah.FACTURA_1, aux=ah.FACTURA_2)]}
        naturaleza = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=deuda.pk,
                                      confirmar_coincidencia=True), 409, 'auxiliar_no_coincide')['errores']
        assert naturaleza == {'naturaleza': [T['naturaleza'].format(doc='clientes', aux='proveedores')]}
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=f2.pk).update(tercero_identificacion='0990000444',
                                                                            documento_numero=ah.FACTURA_1))
        tercero = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=f2.pk, confirmar_coincidencia=True),
                          409, 'auxiliar_no_coincide')['errores']
        assert tercero == {'tercero.identificacion': [T['tercero_otro'].format(doc=ah.CLIENTE, aux='0990000444')]}
        assert vinculos(empresa) == []

    def test_total_menor_que_el_saldo_no_concilia(self, web, empresa, dueno, escena):
        corta = ah.importar(empresa, dueno, ah.factura_emitida(empresa, total='1500.00'))
        datos = rechazo(destinar(web, empresa, corta, 'auxiliar_apertura', confirmar_coincidencia=True), 409,
                        'auxiliar_no_concilia')
        assert (datos['total'], datos['saldo_inicial'], datos['auxiliar_id']) == ('1500.00', '2000.00',
                                                                                 escena['facturas'][0].pk)
        assert vinculos(empresa) == [] and campos_de(empresa, escena['facturas'][0])['documento_total'] is None

    def test_solo_completa_los_campos_vacios(self, web, empresa, escena, factura):
        f1 = escena['facturas'][0]
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=f1.pk).update(documento_fecha=ag.antes(),
                                                                            vencimiento=ag.antes() + timedelta(days=30)))
        datos = destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True).json()
        assert sorted(datos['cambios']) == ['clave_acceso', 'documento_importado_id', 'documento_total']
        assert sorted(e['campo'] for e in eventos(empresa, 'auxiliar_completado')) == [
            'clave_acceso', 'documento_importado_id', 'documento_total']

    def test_un_auxiliar_ya_completado_con_otro_documento(self, web, empresa, dueno, escena, factura):
        """El documento de la cartera ya es otro comprobante (otro XML con el mismo número, de otro ambiente): no es
        candidato y elegirlo es `auxiliar_no_coincide`."""
        f1 = escena['facturas'][0]
        assert destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True).status_code == 201
        segundo = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000101', fecha=ag.antes()
                                                                 - timedelta(days=1)))
        assert item(leer(web, empresa), segundo)['candidatos'] == []
        errores = rechazo(destinar(web, empresa, segundo, 'auxiliar_apertura', auxiliar_id=f1.pk,
                                   confirmar_coincidencia=True), 409, 'auxiliar_no_coincide')['errores']
        assert set(errores) == {'campos.clave_acceso', 'campos.documento_fecha', 'campos.documento_importado_id',
                                'auxiliar_id'}


# ---------------------------------------------------------------- destinos y fechas (regla 1, aceptación 6)

class TestDestinos:

    def test_consulta_queda_como_respaldo(self, web, empresa, dueno, escena, factura):
        ag.encender(empresa)
        antes = foto(empresa)
        respuesta = destinar(web, empresa, factura, 'consulta')
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert (datos['vinculo']['destino'], datos['vinculo']['auxiliar_id'], datos['vinculo']['coincidencia'],
                datos['auxiliar'], datos['cambios']) == ('consulta', None, '', None, {})
        assert campos_de(empresa, escena['facturas'][0])['clave_acceso'] == ''
        assert en(empresa, lambda: historico.guarda(empresa, recargar(empresa, factura)).motivo) == 'vinculo'
        assert foto(empresa) == antes
        assert recargar(empresa, escena['apertura']).version == escena['apertura'].version   # la apertura no cambia

    def test_reconstruccion_hasta_el_corte_es_rango_solapado(self, web, empresa, escena, factura):
        """Aceptación 6: un documento anterior al corte no se reconstruye (ya está en los saldos iniciales)."""
        datos = rechazo(destinar(web, empresa, factura, 'reconstruccion'), 409, 'rango_solapado')
        assert datos['error'] == T['rango_solapado'].format(fecha=ag.dmy(ag.antes()), corte=ag.dmy(ag.corte()))
        assert (datos['fecha_emision'], datos['fecha_corte']) == (ag.antes().isoformat(), ag.corte().isoformat())
        el_dia_del_corte = ah.importar(empresa, factura.importado_por, ah.factura_emitida(empresa, secuencial='000000150',
                                                                                          fecha=ag.corte()))
        rechazo(destinar(web, empresa, el_dia_del_corte, 'reconstruccion'), 409, 'rango_solapado')
        assert vinculos(empresa) == []

    def test_posterior_al_corte_no_es_de_esta_parte(self, web, empresa, dueno, escena):
        despues = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000190', fecha=ag.despues()))
        todos = leer(web, empresa, '?estado=todos')
        assert [d['id'] for d in todos['documentos']] == []
        for destino in ('consulta', 'auxiliar_apertura', 'reconstruccion'):
            datos = rechazo(destinar(web, empresa, despues, destino, confirmar_coincidencia=True), 409, 'posterior_al_corte')
            assert datos['error'] == T['posterior'].format(fecha=ag.dmy(ag.despues()), corte=ag.dmy(ag.corte()))
        assert vinculos(empresa) == []

    def test_un_07_no_es_cartera(self, web, empresa, dueno, escena):
        retencion = ah.importar(empresa, dueno, r.retencion_v2(fecha=ag.antes(), sustentos=[r.sustento(fecha=ag.antes())]))
        fila = item(leer(web, empresa), retencion)
        assert (fila['tipo'], fila['destinos'], fila['candidatos'], fila['efectos_previstos']['auxiliar_apertura']) == (
            '07', ['consulta'], [], None)
        errores = rechazo(destinar(web, empresa, retencion, 'auxiliar_apertura'), 400, 'validacion')['errores']
        assert errores == {'destino': [T['no_es_cartera']]}
        assert destinar(web, empresa, retencion, 'consulta').status_code == 201

    def test_reconstruccion_dentro_del_historial(self, client, empresa, dueno):
        """Modalidad por historial: la apertura es el saldo anterior; un documento del historial se destina a la
        reconstrucción (sin efecto hasta el motor de reglas) y cuenta en la cobertura del mes; uno posterior al historial,
        no."""
        desde, hasta = ag.corte() + timedelta(days=1), ah.hace(5)
        escena = ah.apertura_historica(empresa, modalidad='historial', historial_desde=desde.isoformat(),
                                       historial_hasta=hasta.isoformat())
        inicio = en(empresa, InicioContable.objects.get)
        assert (inicio.modalidad, inicio.fecha_corte, inicio.historial_hasta) == ('historial', ag.corte(), hasta)
        helpers.iniciar_sesion(client, dueno, empresa=empresa)
        del_historial = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000300', fecha=ag.despues()))
        anterior = ah.importar(empresa, dueno, ah.factura_emitida(empresa))
        fila = item(leer(client, empresa), del_historial)
        assert (fila['destinos'], fila['anterior_al_corte'], fila['candidatos']) == (['consulta', 'reconstruccion'], False, [])
        assert fila['efectos_previstos']['reconstruccion'] == T['efecto_reconstruccion'].format(desde=ag.dmy(desde),
                                                                                              hasta=ag.dmy(hasta))
        assert item(leer(client, empresa), anterior)['destinos'] == ['consulta', 'auxiliar_apertura']
        antes = foto(empresa)
        respuesta = destinar(client, empresa, del_historial, 'reconstruccion')
        assert respuesta.status_code == 201 and respuesta.json()['vinculo']['destino'] == 'reconstruccion'
        assert foto(empresa) == antes
        rechazo(destinar(client, empresa, anterior, 'reconstruccion'), 409, 'rango_solapado')
        rechazo(destinar(client, empresa, del_historial, 'auxiliar_apertura'), 409, 'ya_destinado')
        fuera = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000301', fecha=ah.hace(2)))
        datos = rechazo(destinar(client, empresa, fuera, 'reconstruccion'), 409, 'posterior_al_corte')
        assert datos['error'] == T['posterior_historial'].format(fecha=ag.dmy(ah.hace(2)), hasta=ag.dmy(hasta))
        with company_context(empresa):
            hechos = cobertura.HECHOS['documentos_reconstruccion'](ag.despues().replace(day=1), hasta)
        assert sum(hechos.values()) == 1, hechos
        assert escena['apertura'].pk == respuesta.json()['vinculo']['apertura_id']


# ---------------------------------------------------------------- estado del documento (regla 3, I3)

class TestEstado:

    def test_sin_inicio_ni_apertura_confirmada(self, client, empresa, dueno):
        helpers.iniciar_sesion(client, dueno, empresa=empresa)
        sin_inicio = leer(client, empresa)
        assert (sin_inicio['corte'], sin_inicio['documentos'], sin_inicio['capacidades'],
                [f['codigo'] for f in sin_inicio['faltan']]) == (None, [], {'destinar': False}, ['inicio_sin_configurar'])
        documento = ah.importar(empresa, dueno, ah.factura_emitida(empresa))
        rechazo(destinar(client, empresa, documento), 409, 'datos_por_completar')
        ah.apertura_historica(empresa, confirmada=False)
        en_revision = leer(client, empresa)
        assert [f['codigo'] for f in en_revision['faltan']] == ['apertura_sin_confirmar']
        assert en_revision['faltan'][0]['url'] == '/contabilidad/apertura/'
        fila = item(en_revision, documento)
        assert (fila['capacidades']['destinar'], fila['candidatos'], en_revision['apertura']) == (False, [], None)
        datos = rechazo(destinar(client, empresa, documento), 409, 'datos_por_completar')
        assert [f['codigo'] for f in datos['faltan']] == ['apertura_sin_confirmar'] and vinculos(empresa) == []

    def test_ya_destinado(self, web, empresa, escena, factura):
        primero = destinar(web, empresa, factura, 'consulta').json()
        datos = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True), 409, 'ya_destinado')
        assert datos['vinculo']['id'] == primero['vinculo']['id'] and datos['error'] == T['ya_destinado'].format(
            destino='Consulta')
        assert len(vinculos(empresa)) == 1

    def test_incorporado_o_descartado(self, web, empresa, dueno, escena):
        ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre=ah.PROVEEDOR_NOMBRE)
        compra = ah.importar(empresa, dueno, ah.factura_recibida())
        with company_context(empresa):
            ic.crear_compra_desde_documento(recargar(empresa, compra), dueno, {'cod_sustento': '06', 'parte_relacionada': 'no'})
        datos = rechazo(destinar(web, empresa, compra), 409, 'estado')
        assert (datos['estado'], datos['error'], datos['documento']['compra_id'] is not None) == (
            'con_compra', T['con_compra'], True)
        descartado = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000120'))
        with company_context(empresa):
            sv.revisar(recargar(empresa, descartado), dueno, 'descartar', {'motivo': 'Duplicado de prueba'})
        assert rechazo(destinar(web, empresa, descartado), 409, 'estado')['estado'] == 'descartado'
        assert [d['id'] for d in leer(web, empresa)['documentos']] == []   # no están pendientes
        todos = leer(web, empresa, '?estado=todos')
        assert {d['id']: d['bloqueo']['codigo'] for d in todos['documentos']} == {compra.pk: 'con_compra',
                                                                                 descartado.pk: 'descartado'}
        assert not any(d['capacidades']['destinar'] for d in todos['documentos'])
        assert vinculos(empresa) == []

    @pytest.mark.parametrize('estado, resultado', [('no_autorizada_sri', ''), ('no_autorizada_sri', 'rechazo_anterior'),
                                                   ('no_encontrada_sri', ''), ('discrepancia_sri', '')])
    def test_rechazo_del_sri_se_marca_y_no_se_destina(self, web, empresa, escena, factura, estado, resultado):
        """I3: los estados de DocumentoImportado.VERIFICACION_BLOQUEA (la constante del modelo) se ven marcados en la
        lista, con el nombre del modelo (que distingue `rechazo_anterior`), y destinar responde 409 `verificacion`."""
        en(empresa, lambda: DocumentoImportado.objects.filter(pk=factura.pk).update(
            estado_verificacion=estado, ultima_consulta_resultado=resultado))
        documento = recargar(empresa, factura)
        fila = item(leer(web, empresa), factura)
        assert fila['verificacion'] == {'estado': estado, 'nombre': documento.get_estado_verificacion_display(),
                                        'bloquea': True}
        assert fila['bloqueo'] == {'codigo': 'verificacion', 'texto': T['verificacion'].format(
            frase=documento.verificacion_en_frase())}
        assert (fila['capacidades']['destinar'], fila['candidatos'], fila['destinos']) == (False, [], [])
        if resultado == 'rechazo_anterior':
            assert 'consulta anterior' in fila['verificacion']['nombre']
        datos = rechazo(destinar(web, empresa, factura, 'consulta'), 409, 'verificacion')
        assert datos['verificacion']['estado'] == estado and vinculos(empresa) == []
        assert set(DocumentoImportado.VERIFICACION_BLOQUEA) == {'no_autorizada_sri', 'no_encontrada_sri', 'discrepancia_sri'}

    def test_declarado_en_archivo_se_destina(self, web, empresa, dueno, escena):
        """Sin verificar en el SRI (las reglas de la importación de la empresa ficticia apagadas, H4) no es un rechazo."""
        documento = ah.importar(empresa, dueno, ah.factura_emitida(empresa), verificado=False)
        en(empresa, lambda: DocumentoImportado.objects.filter(pk=documento.pk).update(estado_verificacion='declarada_en_archivo'))
        assert item(leer(web, empresa), documento)['bloqueo'] is None
        assert destinar(web, empresa, documento, 'consulta').status_code == 201

    def test_validacion_de_forma(self, web, empresa, escena, factura):
        sin_clave = enviar(web, f'{API}{factura.pk}/destino/', empresa, {'destino': 'consulta'})
        assert rechazo(sin_clave, 400, 'clave')['errores'] == {'clave': [historico.api.TEXTOS['clave']]}
        errores = rechazo(destinar(web, empresa, factura, 'otro', auxiliar_id='x', confirmar_coincidencia='quizá',
                                   nota='n' * 301), 400, 'validacion')['errores']
        assert set(errores) == {'destino', 'auxiliar_id', 'confirmar_coincidencia', 'nota'}
        errores = rechazo(destinar(web, empresa, factura, 'consulta', auxiliar_id=escena['facturas'][0].pk,
                                   nota='con\x07control'), 400, 'validacion')['errores']
        assert errores == {'auxiliar_id': [T['auxiliar_sin_destino']], 'nota': [T['caracteres']]}
        errores = rechazo(destinar(web, empresa, factura, 'auxiliar_apertura', auxiliar_id=999999,
                                   confirmar_coincidencia=True), 400, 'validacion')['errores']
        assert errores == {'auxiliar_id': [T['auxiliar_no_existe']]}
        malos = rechazo(web.get(con_empresa(f'{API}?estado=raro&pagina=0', empresa)), 400, 'validacion')['errores']
        assert set(malos) == {'estado', 'pagina'}
        rechazo(destinar(web, empresa, type('D', (), {'pk': 987654})()), 404, 'no_existe')
        assert vinculos(empresa) == []

    def test_en_formulario_tambien(self, web, empresa, escena, factura):
        respuesta = web.post(con_empresa(f'{API}{factura.pk}/destino/', empresa), {
            'empresa': empresa.pk, 'clave': ac.clave('formulario'), 'destino': 'auxiliar_apertura',
            'confirmar_coincidencia': 'on'})
        assert respuesta.status_code == 201, respuesta.content
        assert respuesta.json()['vinculo']['coincidencia'] == 'revisada'


# ---------------------------------------------------------------- doble envío

class TestIdempotencia:

    def test_la_misma_clave_no_duplica(self, web, empresa, escena, factura):
        envio = {'clave': ac.clave('doble'), 'destino': 'auxiliar_apertura', 'confirmar_coincidencia': True}
        primero = enviar(web, f'{API}{factura.pk}/destino/', empresa, envio)
        segundo = enviar(web, f'{API}{factura.pk}/destino/', empresa, envio)
        assert (primero.status_code, segundo.status_code) == (201, 200)
        assert segundo.json()['repetido'] is True and segundo.json()['cambios'] == {}
        assert segundo.json()['vinculo'] == primero.json()['vinculo']
        assert segundo.json()['revision']['estado'] == 'aprobado'
        assert len(vinculos(empresa)) == 1 and len(eventos(empresa, 'historico_destinado')) == 1
        assert len(eventos(empresa, 'auxiliar_completado')) == 4 and len(auditorias(empresa, 'historico_destinado')) == 1

    def test_la_misma_clave_para_otra_cosa(self, web, empresa, dueno, escena, factura):
        clave = ac.clave('usada')
        assert enviar(web, f'{API}{factura.pk}/destino/', empresa, {'clave': clave, 'destino': 'consulta'}).status_code == 201
        otro = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000102', total='1000.00'))
        rechazo(enviar(web, f'{API}{otro.pk}/destino/', empresa, {'clave': clave, 'destino': 'consulta'}), 409, 'clave_usada')
        rechazo(enviar(web, f'{API}{factura.pk}/destino/', empresa, {'clave': clave, 'destino': 'auxiliar_apertura'}), 409,
                'clave_usada')
        assert len(vinculos(empresa)) == 1


# ---------------------------------------------------------------- anular un vínculo

class TestAnular:

    def test_anula_con_motivo_y_no_vacia_lo_completado(self, web, empresa, escena, factura):
        f1 = escena['facturas'][0]
        vinculo = destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True).json()['vinculo']
        completado = campos_de(empresa, f1)
        version = recargar(empresa, escena['apertura']).version
        respuesta = anular(web, empresa, vinculo['id'], 'El vínculo se hizo con el XML equivocado.')
        assert respuesta.status_code == 200, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['vinculo', 'auxiliar', 'documento', 'avisos']
        assert (datos['vinculo']['estado'], datos['vinculo']['motivo_anulacion'], datos['vinculo']['anulado_por']) == (
            'anulado', 'El vínculo se hizo con el XML equivocado.', 'dueno.historico')
        assert campos_de(empresa, f1) == completado   # no vacía los campos completados
        assert [a['codigo'] for a in datos['avisos']] == ['auxiliar_conserva_documento']
        assert datos['avisos'][0]['cantidad'] == 4 and datos['avisos'][0]['recurso']['id'] == f1.pk
        anulado = eventos(empresa, 'historico_vinculo_anulado')
        assert len(anulado) == 1 and (anulado[0]['vinculo_id'], anulado[0]['motivo'], anulado[0]['conserva']) == (
            vinculo['id'], 'El vínculo se hizo con el XML equivocado.', list(historico.CAMPOS_DEL_XML))
        assert [(a['vinculo'], a['motivo']) for a in auditorias(empresa, 'historico_vinculo_anulado')] == [
            (vinculo['id'], 'El vínculo se hizo con el XML equivocado.')]
        assert recargar(empresa, escena['apertura']).version == version
        # Vuelve a estar pendiente, con su documento de la cartera como candidato exacto; destinarlo otra vez no cambia nada.
        fila = item(leer(web, empresa), factura)
        assert [(c['auxiliar_id'], c['exacto']) for c in fila['candidatos']] == [(f1.pk, True)]
        otra_vez = destinar(web, empresa, factura, 'auxiliar_apertura')
        assert otra_vez.status_code == 201 and otra_vez.json()['cambios'] == {}
        assert otra_vez.json()['vinculo']['coincidencia'] == 'clave_acceso'
        assert [v[3] for v in vinculos(empresa)] == ['anulado', 'vigente']

    def test_una_consulta_anulada_deja_de_bloquear(self, web, empresa, dueno, escena):
        ag.encender(empresa)
        recibida = ah.importar(empresa, dueno, ah.factura_recibida(secuencial='000000802', total='99.00'))
        vinculo = destinar(web, empresa, recibida, 'consulta').json()['vinculo']
        assert guarda(empresa, recibida) == historico.VINCULADO
        datos = anular(web, empresa, vinculo['id']).json()
        assert datos['avisos'] == [] and datos['auxiliar'] is None and datos['documento']['destino'] is None
        assert guarda(empresa, recibida) == historico.ANTERIOR_AL_CORTE

    def test_negativas(self, web, empresa, otra, escena, factura):
        vinculo = destinar(web, empresa, factura, 'consulta').json()['vinculo']
        assert rechazo(anular(web, empresa, vinculo['id'], ''), 400, 'validacion')['errores'] == {
            'motivo': ['Escribe el motivo.']}
        assert anular(web, empresa, vinculo['id']).status_code == 200
        datos = rechazo(anular(web, empresa, vinculo['id']), 409, 'ya_anulado')
        assert datos['vinculo']['estado'] == 'anulado'
        rechazo(anular(web, empresa, 987654), 404, 'no_existe')
        assert len(eventos(empresa, 'historico_vinculo_anulado')) == 1

    def test_el_documento_borrado_deja_el_vinculo_roto(self, web, empresa, escena, factura):
        """Borrar el documento importado vinculado no falla: el auxiliar queda con su vínculo roto (visible, y validar lo
        bloquearía), la lista ya no lo muestra y el vínculo se anula igual."""
        vinculo = destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True).json()['vinculo']
        en(empresa, lambda: DocumentoImportado.objects.filter(pk=factura.pk).delete())
        assert leer(web, empresa, '?estado=todos')['documentos'] == []
        apertura = escena['apertura']
        auxiliares = web.get(con_empresa(f'/contabilidad/api/apertura/{apertura.pk}/auxiliares/', empresa)).json()
        f1 = next(a for a in auxiliares['auxiliares'] if a['id'] == escena['facturas'][0].pk)
        assert f1['documento_importado'] == {'id': factura.pk, 'estado': 'roto'}
        avisos = web.get(CAPACIDADES).json()['funciones']['apertura']['avisos']
        assert [a['cantidad'] for a in avisos if a['codigo'] == 'vinculos_rotos'] == [1]
        datos = anular(web, empresa, vinculo['id']).json()
        assert datos['documento'] is None and datos['vinculo']['estado'] == 'anulado'


# ---------------------------------------------------------------- revisión en la importación (regla 3)

class TestRevision:

    def test_el_contador_destina_y_el_documento_no_cambia(self, client, empresa, escena, factura):
        entrar(client, empresa, ROLE_ACCOUNTANT)
        antes = recargar(empresa, factura)
        datos = destinar(client, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True).json()
        assert datos['revision'] == {'estado': 'pendiente', 'texto': T['revision_sin_permiso'],
                                     'propuesta_de_importacion': None}
        despues = recargar(empresa, factura)
        assert (despues.estado_revision, despues.estado_contable, despues.propuesta_contable, despues.revisado_por_id) == (
            antes.estado_revision, antes.estado_contable, antes.propuesta_contable, antes.revisado_por_id) == (
            'pendiente', 'sin_propuesta', None, None)
        assert len(vinculos(empresa)) == 1 and item(leer(client, empresa, '?estado=destinado'), factura)[
            'revision']['estado'] == 'pendiente'

    def test_revisar_rechazado_conserva_el_vinculo(self, web, empresa, dueno, escena):
        """La regla de la empresa exige verificar en el SRI y el documento solo lo declara: la importación no lo aprueba,
        el destino se guarda igual y la respuesta lo dice."""
        documento = ah.importar(empresa, dueno, ah.factura_emitida(empresa), verificado=False)
        en(empresa, lambda: DocumentoImportado.objects.filter(pk=documento.pk).update(estado_verificacion='declarada_en_archivo'))
        assert en(empresa, lambda: sv.reglas_de(empresa).exigir_verificacion) is True
        datos = destinar(web, empresa, documento, 'consulta').json()
        assert datos['revision']['estado'] == 'pendiente' and datos['revision']['texto'].startswith(
            'La revisión del documento en la importación queda pendiente: El documento no está verificado en el SRI.')
        assert recargar(empresa, documento).estado_revision == 'pendiente' and len(vinculos(empresa)) == 1
        assert eventos(empresa, 'historico_destinado')[0]['revision'] == 'pendiente'

    def test_ya_aprobado(self, web, empresa, dueno, escena, factura):
        with company_context(empresa):
            sv.revisar(recargar(empresa, factura), dueno, 'aprobar')
        datos = destinar(web, empresa, factura, 'consulta').json()
        assert (datos['revision']['estado'], datos['revision']['texto']) == ('aprobado', T['revision_ya'])


# ---------------------------------------------------------------- permisos, licencia y empresa

class TestAcceso:

    @pytest.mark.parametrize('rol, ver, destinar_, anular_, revision', [
        (ROLE_OWNER, 200, 201, 200, 'aprobado'), (ROLE_ADMIN, 200, 201, 200, 'aprobado'),
        (ROLE_ACCOUNTANT, 200, 201, 200, 'pendiente'), (ROLE_READONLY, 200, 403, 403, None),
        (ROLE_SELLER, 403, 403, 403, None), (ROLE_CLIENT, 403, 403, 403, None)])
    def test_matriz_de_los_seis_roles(self, client, empresa, dueno, escena, factura, rol, ver, destinar_, anular_, revision):
        previo = ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial='000000102', total='1000.00'))
        vinculo_id = ah.destinar(empresa, dueno, previo)[0]['vinculo']['id']
        entrar(client, empresa, rol)
        lista = client.get(con_empresa(API, empresa))
        assert lista.status_code == ver, lista.content
        respuesta = destinar(client, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True)
        assert respuesta.status_code == destinar_, respuesta.content
        if destinar_ == 403:
            assert respuesta.json()['codigo'] == 'sin_permiso'
        else:
            assert respuesta.json()['revision']['estado'] == revision
        anulada = anular(client, empresa, vinculo_id)
        assert anulada.status_code == anular_, anulada.content
        if rol == ROLE_READONLY:
            datos = lista.json()
            assert datos['capacidades'] == {'destinar': False}
            assert not any(any(d['capacidades'].values()) for d in datos['documentos'])
        if ver == 403:
            assert lista.json()['codigo'] == 'sin_permiso'

    def test_ver_pide_tambien_view_documentoimportado(self, client, empresa, escena, factura):
        """REV-P0-4, cerrado en el cierre contable: la función de capacidades y la página piden, como la API, los dos
        permisos a la vez (capacidades.TODOS). Un rol con `view_apertura` sin `view_documentoimportado` recibe 403 en la
        lista con lo que le falta, la función `sin_permiso` y la página cerrada."""
        grupo = helpers.crear_grupo('Solo apertura (ficticio)', ('view_apertura', 'add_apertura'))
        usuario = helpers.crear_usuario('solo.apertura', empresa, grupo)
        helpers.iniciar_sesion(client, usuario, empresa=empresa)
        datos = rechazo(client.get(con_empresa(API, empresa)), 403, 'sin_permiso')
        assert datos['permisos'] == ['view_documentoimportado']
        assert rechazo(destinar(client, empresa, factura), 403, 'sin_permiso')['permisos'] == ['view_documentoimportado']
        funcion = client.get(CAPACIDADES).json()['funciones']['historico']
        assert (funcion['estado'], funcion['acciones']) == ('sin_permiso', {'ver': False, 'destinar': False})
        assert client.get('/contabilidad/apertura/historico/').status_code != 200
        grupo.permissions.add(Permission.objects.get(codename='view_documentoimportado'))
        assert client.get(con_empresa(API, empresa)).status_code == 200
        assert client.get(CAPACIDADES).json()['funciones']['historico']['acciones'] == {'ver': True, 'destinar': True}
        assert client.get('/contabilidad/apertura/historico/').status_code == 200
        assert vinculos(empresa) == []

    def test_plan_sin_documentos_importados_responde_403_de_la_vista(self, client, dueno, escena, factura):
        """Licencia: con Plan 1000 y el complemento abierto la vista responde 403 `plan: ilimitado` antes que el permiso,
        en GET y en los envíos, y nada se escribe."""
        mil = helpers.crear_empresa('PLAN MIL DEMO', plan='plan-1000')
        usuario = entrar(client, mil, ROLE_OWNER)
        assert usuario is not None
        cuerpo = {'error': capacidades.TEXTO_SOLO_ILIMITADO, 'plan': 'ilimitado', 'codigo': 'plan', 'causa': 'licencia'}
        for respuesta in (client.get(con_empresa(API, mil)), destinar(client, mil, factura),
                          anular(client, mil, 1)):
            assert respuesta.status_code == 403
            assert {k: respuesta.json()[k] for k in cuerpo} == cuerpo
        funcion = client.get(CAPACIDADES).json()['funciones']['historico']
        assert (funcion['estado'], funcion['causa']) == ('sin_licencia', 'licencia')
        assert VinculoHistorico.all_companies.count() == 0

    def test_plan_ilimitado_vencido_solo_consulta(self, web, empresa, escena, factura):
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        datos = leer(web, empresa)
        assert datos['capacidades'] == {'destinar': False} and not item(datos, factura)['capacidades']['destinar']
        rechazo(destinar(web, empresa, factura), 403, 'plan')
        assert vinculos(empresa) == []

    def test_la_funcion_queda_disponible(self, web):
        funcion = web.get(CAPACIDADES).json()['funciones']['historico']
        assert (funcion['estado'], funcion['acciones'], funcion['faltan']) == ('disponible', {'ver': True, 'destinar': True},
                                                                              [])
        assert construccion.construido('historico') is True

    def test_cambio_de_empresa(self, web, empresa, otra, escena, factura):
        rechazo(web.get(f'{API}?empresa={otra.pk}'), 409, 'empresa_cambiada')
        vieja = web.post(f'{API}{factura.pk}/destino/?empresa={otra.pk}', json.dumps({
            'empresa': otra.pk, 'clave': ac.clave('vieja'), 'destino': 'consulta'}), content_type='application/json')
        rechazo(vieja, 409, 'empresa_cambiada')
        sin_empresa = web.post(f'{API}{factura.pk}/destino/', json.dumps({'clave': ac.clave('sin'), 'destino': 'consulta'}),
                               content_type='application/json')
        rechazo(sin_empresa, 409, 'sin_empresa')
        assert vinculos(empresa) == []

    def test_cada_empresa_solo_ve_y_destina_lo_suyo(self, web, empresa, otra, dueno, escena, factura):
        """OTRA-DEMO con su apertura, su comprobante y su vínculo: DEMOSTRACIÓN no los ve ni los destina ni los anula."""
        dueno_otra = helpers.crear_usuario('dueno.otra.historico', otra, ROLE_OWNER)
        ah.apertura_historica(otra)
        ajeno = ah.importar(otra, dueno_otra, ah.factura_recibida(receptor=ah.RUC_OTRA, secuencial='000000901',
                                                                  total='10.00'))
        vinculo_ajeno = ah.destinar(otra, dueno_otra, ajeno)[0]['vinculo']['id']
        assert [d['id'] for d in leer(web, empresa, '?estado=todos')['documentos']] == [factura.pk]
        rechazo(destinar(web, empresa, ajeno), 404, 'no_existe')
        rechazo(anular(web, empresa, vinculo_ajeno), 404, 'no_existe')
        assert vinculos(empresa) == [] and vinculos(otra) == [(ajeno.pk, 'consulta', None, 'vigente')]


# ---------------------------------------------------------------- consultas

class TestConsultas:

    def test_constantes_por_pagina(self, web, empresa, dueno, escena):
        def contar():
            with CaptureQueriesContext(connection) as capturadas:
                datos = leer(web, empresa, '?estado=todos')
            return len(capturadas), len(datos['documentos'])
        ah.importar(empresa, dueno, ah.factura_emitida(empresa))
        uno = contar()
        for n in range(6):
            ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial=f'{400 + n:09d}', total='10.00'))
        assert contar() == (uno[0], 7) and uno[1] == 1

    def test_pagina(self, web, empresa, dueno, escena):
        documentos = [ah.importar(empresa, dueno, ah.factura_emitida(empresa, secuencial=f'{500 + n:09d}', total='10.00',
                                                                     fecha=ag.antes() - timedelta(days=n)))
                      for n in range(3)]
        primera = leer(web, empresa, '?por_pagina=2')
        assert [d['id'] for d in primera['documentos']] == [documentos[2].pk, documentos[1].pk]   # por fecha de emisión
        assert primera['paginacion'] == {'pagina': 1, 'por_pagina': 2, 'total': 3, 'paginas': 2}
        assert [d['id'] for d in leer(web, empresa, '?por_pagina=2&pagina=2')['documentos']] == [documentos[0].pk]


# ---------------------------------------------------------------- la marca en la ficha y en las bandejas (entrada 19)

class TestMarcaEnLaImportacion:

    def test_ficha_y_bandeja(self, web, empresa, dueno, escena, factura):
        ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre=ah.PROVEEDOR_NOMBRE)
        recibida = ah.importar(empresa, dueno, ah.factura_recibida(secuencial='000000803', total='50.00'))
        despues = ah.importar(empresa, dueno, ah.factura_recibida(secuencial='000000804', total='50.00', fecha=ag.despues()))

        def ficha(documento):
            return web.get(f'/importacion/api/documentos/{documento.pk}/').json()['documento']['apertura']

        assert (ficha(recibida), ficha(factura), ficha(despues)) == (None, None, None)   # guarda apagada
        ag.encender(empresa)
        anterior = ficha(recibida)
        assert (anterior['codigo'], anterior['marca'], anterior['confirmacion']) == (
            'anterior_al_corte', 'Incluido en la apertura', historico.CONFIRMACION)
        assert ficha(despues) is None
        assert ficha(factura) is None   # emitida: la importación no la incorpora como compra
        destinar(web, empresa, factura, 'auxiliar_apertura', confirmar_coincidencia=True)
        vinculada = ficha(factura)
        assert (vinculada['codigo'], vinculada['motivo'], vinculada['marca'], vinculada['casilla']) == (
            'vinculado', 'vinculo', 'Respalda la apertura', None)
        bandeja = web.get('/importacion/api/documentos/?bandeja=todos').json()['documentos']
        marcas = {d['id']: (d['apertura'] or {}).get('codigo') for d in bandeja}
        assert marcas == {factura.pk: 'vinculado', recibida.pk: 'anterior_al_corte', despues.pk: None}

    def test_la_bandeja_lee_la_guarda_una_vez(self, web, empresa, dueno, escena):
        ag.encender(empresa)

        def de_la_guarda():
            with CaptureQueriesContext(connection) as todas:
                assert web.get('/importacion/api/documentos/?bandeja=todos').status_code == 200
            return [q['sql'] for q in todas.captured_queries if 'contabilidad_iniciocontable' in q['sql']
                    or 'contabilidad_vinculohistorico' in q['sql'] or 'contabilidad_auxiliarapertura' in q['sql']]

        for n in range(5):
            ah.importar(empresa, dueno, ah.factura_recibida(secuencial=f'{810 + n:09d}', total='10.00'))
        assert len(de_la_guarda()) == 3
