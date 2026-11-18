"""Cartera inicial (bloque 2, Parte D; aceptación 3 de C6-A; paquete P4 del recorrido contable): cobros, pagos y otros
descargos sobre los saldos iniciales propios de la apertura confirmada, con su asiento, el saldo por documento, la marca
«sin respaldo» (respuesta 3 de la propietaria), la anulación con reverso, la contabilización a pedido y la
recontabilización de lo divergente. Por la API, con datos ficticios: DEMOSTRACIÓN y OTRA-DEMO.

Datos: la apertura didáctica de C6-A §4 (Bancos 5 000, Clientes 3 000, Inventario 2 000; Proveedores 2 500, Capital 6 500,
Resultados acumulados 1 000; corte 31/12/2025) con dos facturas de clientes de 2 000 y 1 000 (`ac.apertura_con_cartera`).
Lo que se ve solo en PostgreSQL (dos cobros a la vez, la misma clave a la vez, la seguridad por filas) está en
tests/test_zz_cartera_inicial_pg.py."""
import io
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from core.comprobantes.models import RetencionRecibida
from core.contabilidad import apertura as aperturas
from core.contabilidad import cartera_inicial as servicio
from core.contabilidad import diario, reportes
from core.contabilidad.models import (AplicacionAuxiliar, Apertura, Asiento, AuxiliarApertura, Contabilizacion, Cuenta,
                                      LineaApertura, LineaAsiento, MovimientoManual, PeriodoContable, RegistroClave,
                                      SaldoCuentaMes)
from core.pos.models import CtasCollect, PaymentsCtaCollect, Purchase, Sale
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog)
from core.tributario import formularios, libros
from tests import ayudas_cartera as acart
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

API = '/contabilidad/api/apertura/cartera/'
APERTURA = '/contabilidad/api/apertura/'
CAPACIDADES = '/contabilidad/api/capacidades/'
T = servicio.TEXTOS
ENERO = date(2026, 1, 1)


# ---------------------------------------------------------------- ayudas

def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


def con_empresa(ruta, empresa):
    return f'{ruta}{"&" if "?" in ruta else "?"}empresa={empresa.pk}'


def enviar(client, ruta, empresa, datos=None):
    return client.post(con_empresa(ruta, empresa), json.dumps({'empresa': empresa.pk, **(datos or {})}, default=str),
                       content_type='application/json')


def leer(client, ruta, empresa, estado=200):
    respuesta = client.get(con_empresa(ruta, empresa))
    assert respuesta.status_code == estado, respuesta.content
    return respuesta.json()


def rechazo(respuesta, estado, codigo):
    assert respuesta.status_code == estado, respuesta.content
    assert respuesta.json()['codigo'] == codigo, respuesta.json()
    return respuesta.json()


def errores(respuesta, codigo='validacion'):
    return rechazo(respuesta, 400, codigo)['errores']


def cobro(cuentas, **campos):
    """El envío del cobro de la aceptación 3: 500 por transferencia a Bancos, con referencia."""
    return {'clave': ac.clave('cobro'), 'fecha': '2026-01-15', 'importe': '500.00', 'medio': 'transferencia',
            'referencia': 'TRX-DEMO-1', 'cuenta_contrapartida_id': cuentas['bancos'].pk, **campos}


def cobrar(client, empresa, auxiliar, datos):
    return enviar(client, f'{API}{auxiliar.pk}/aplicaciones/', empresa, datos)


def cobrado(client, empresa, auxiliar, datos, estado=201):
    respuesta = cobrar(client, empresa, auxiliar, datos)
    assert respuesta.status_code == estado, respuesta.content
    return respuesta.json()


def subir(client, empresa, auxiliar, campos, archivo):
    """El registro en multipart, con su archivo."""
    return client.post(con_empresa(f'{API}{auxiliar.pk}/aplicaciones/', empresa),
                       {'empresa': empresa.pk, **{k: v for k, v in campos.items() if v is not None}, 'archivo': archivo})


def pdf(nombre='comprobante.pdf'):
    return SimpleUploadedFile(nombre, ac.PDF_RESPALDO, content_type='application/pdf')


def png(nombre='comprobante.png'):
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), 'white').save(buffer, 'PNG')
    return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='image/png')




def contar(empresa):
    """Lo que la cartera inicial no debe tocar nunca: la operación, los libros y el kardex; y lo que sí deja."""
    return en(empresa, lambda: {
        'ventas': Sale.objects.count(), 'cxc': CtasCollect.objects.count(), 'cobros': PaymentsCtaCollect.objects.count(),
        'compras': Purchase.objects.count(), 'retenciones': RetencionRecibida.objects.count(),
        'kardex': MovimientoManual.objects.count()})


def libro_del_mes(empresa):
    """El libro de ventas, el de retenciones recibidas y el borrador del 104 de enero de 2026, como texto comparable."""
    def leidos():
        return json.dumps({'ventas': libros.libro_ventas(ENERO).filas,
                           'retenciones': libros.libro_retenciones_recibidas(ENERO).filas,
                           '104': formularios.hoja_104(ENERO).casilleros}, default=str, sort_keys=True)
    return en(empresa, leidos)


def lineas_del(empresa, asiento_id):
    return en(empresa, lambda: list(LineaAsiento.objects.filter(asiento_id=asiento_id).order_by('orden').values_list(
        'cuenta__codigo', 'debe', 'haber', 'tercero_tipo', 'tercero_identificacion', 'documento_tipo', 'documento_id')))


def saldo_mes(empresa, cuenta, anio=2026, mes=1):
    fila = en(empresa, lambda: SaldoCuentaMes.objects.filter(cuenta=cuenta, anio=anio, mes=mes).values('debe', 'haber').first())
    return (fila['debe'], fila['haber']) if fila else (Decimal('0'), Decimal('0'))


def expediente(empresa, aplicacion_id):
    return en(empresa, lambda: Contabilizacion.objects.get(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion_id,
                                                          evento='registro'))


def auditorias(empresa, accion):
    return list(AuditLog.objects.filter(company=empresa, action=accion).order_by('id').values_list('detail', flat=True))


def cerrar(empresa, anio=2026, mes=1):
    return en(empresa, lambda: PeriodoContable.objects.create(anio=anio, mes=mes, estado='cerrado', cerrado_en=timezone.now(),
                                                              cerrado_por_nombre='prueba'))


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'cartera.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def relacionados_de(empresa, cuentas):
    """La cuenta 1.1.06 «Clientes relacionados» (de movimiento, con auxiliar de clientes)."""
    return en(empresa, lambda: Cuenta.objects.create(codigo='1.1.06', nombre='Clientes relacionados', tipo='movimiento',
                                                     clase='activo', auxiliar='cliente', padre=cuentas['activo']))


def sucesor_de(empresa, auxiliar, linea, saldo, *, anular=True):
    """El sucesor de un documento (misma raíz, `antecesor`) con `saldo` en `linea`, por ORM, como lo dejan un ajuste o una
    sustitución de la Parte E. `anular`: el antecesor queda anulado (un ajuste); sin anular sigue vigente en su apertura
    (la sustituida, en una sustitución)."""
    if anular:
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=auxiliar.pk).update(
            estado='anulado', anulado_en=timezone.now(), motivo_anulacion='Lo cambió la Parte E'))
    return ac.auxiliar_de_cartera(empresa, linea, saldo, antecesor=auxiliar, raiz_id=auxiliar.raiz_id or auxiliar.pk,
                                  identificacion=auxiliar.tercero_identificacion, nombre=auxiliar.tercero_nombre,
                                  numero=auxiliar.documento_numero)


def sustituir(empresa, cuentas, cartera):
    """Lo que deja confirmar una apertura sustituta (paso 5 de la Parte E, que construye P12), por ORM: el asiento de la
    sustituida reversado en su corte, ella `sustituida` y la nueva `confirmada` con su asiento, que lleva la factura de
    2 000 a la cuenta 1.1.06 «Clientes relacionados» y la de 1 000 a Clientes. Los documentos de la sustituida siguen
    vigentes en ella; los de la nueva son sus sucesores (misma raíz). Devuelve `{"apertura", "relacionados",
    "sucesores"}`."""
    original = cartera['apertura']
    relacionados = relacionados_de(empresa, cuentas)
    reverso, _ = ac.reversar(empresa, en(empresa, lambda: Asiento.objects.get(pk=original.asiento_id)),
                             motivo='Sustitución de prueba')
    filas = [(cuentas['bancos'], '5000.00', 0), (cuentas['clientes'], '1000.00', 0), (relacionados, '2000.00', 0),
             (cuentas['inventario'], '2000.00', 0), (cuentas['proveedores'], 0, '2500.00'), (cuentas['capital'], 0, '6500.00'),
             (cuentas['resultados'], 0, '1000.00')]
    nueva = ac.apertura_directa(empresa, sustituye=original)
    asiento = ac.contabilizar(empresa, filas, tipo='apertura', fecha=original.fecha_corte, concepto='Apertura sustituta',
                              motivo='', origen=('apertura', nueva.pk, 'confirmacion'))
    en(empresa, lambda: Apertura.objects.filter(pk=original.pk).update(
        estado='sustituida', asiento_reverso=reverso, motivo='Sustituida en la prueba', cerrado_en=timezone.now()))
    en(empresa, lambda: Apertura.objects.filter(pk=nueva.pk).update(
        estado='confirmada', confirmado_en=timezone.now(), asiento=asiento, total_debe=Decimal('10000.00'),
        total_haber=Decimal('10000.00')))
    en(empresa, nueva.refresh_from_db)
    lineas = [en(empresa, lambda cuenta=cuenta, orden=orden, debe=debe: LineaApertura.objects.create(
        apertura=nueva, orden=orden, cuenta=cuenta, debe=Decimal(debe), haber=Decimal('0'), detalle='cliente'))
        for orden, (cuenta, debe) in enumerate(((relacionados, '2000.00'), (cuentas['clientes'], '1000.00')), 1)]
    sucesores = [sucesor_de(empresa, factura, linea, factura.saldo_inicial, anular=False)
                 for factura, linea in zip(cartera['facturas'], lineas)]
    return {'apertura': nueva, 'relacionados': relacionados, 'sucesores': sucesores}


def importes(totales):
    return {campo: totales[campo] for campo in ('saldo_inicial', 'aplicado', 'saldo')}


@pytest.fixture
def empresa(db):
    return helpers.crear_empresa('DEMOSTRACIÓN')


@pytest.fixture
def otra(db):
    return helpers.crear_empresa('OTRA-DEMO')


@pytest.fixture
def cuentas(empresa):
    return ac.plan_minimo(empresa)


@pytest.fixture
def cartera(empresa, cuentas):
    """La apertura didáctica confirmada con sus dos facturas de clientes (2 000 y 1 000)."""
    return ac.apertura_con_cartera(empresa, cuentas)


@pytest.fixture
def web(client, empresa):
    entrar(client, empresa)
    return client


@pytest.fixture
def factura(cartera):
    return cartera['facturas'][0]   # la de 2 000


# ---------------------------------------------------------------- aceptación 3

class TestAceptacion3:

    def test_cobro_de_500_sobre_la_factura_de_2000(self, web, empresa, cuentas, cartera, factura):
        """Cobro de 500 sobre la factura de 2 000 de una cartera de 3 000: documento en 1 500, cartera en 2 500, asiento
        debe Bancos 500 / haber Clientes 500 con el tercero y el documento; ninguna venta, cuenta por cobrar, cobro de la
        operación, compra, retención ni movimiento de kardex; libro de ventas, de retenciones y 104 del mes idénticos."""
        antes, mes_antes = contar(empresa), libro_del_mes(empresa)
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        assert datos['repetido'] is False
        assert datos['auxiliar'] == {'id': factura.pk, 'saldo_inicial': '2000.00', 'aplicado': '500.00', 'saldo': '1500.00'}
        assert datos['cartera'] == {'tipo': 'cliente', 'saldo_inicial': '3000.00', 'aplicado': '500.00', 'saldo': '2500.00'}
        aplicacion = datos['aplicacion']
        assert (aplicacion['tipo'], aplicacion['importe'], aplicacion['medio'], aplicacion['estado'], aplicacion['sin_respaldo'],
                aplicacion['avisos']) == ('cobro', '500.00', 'transferencia', 'vigente', False, [])
        contabilidad = aplicacion['contabilidad']
        assert (contabilidad['estado'], contabilidad['excepciones'], contabilidad['reverso']) == ('confirmado', [], None)
        asiento = en(empresa, lambda: Asiento.objects.get(pk=contabilidad['asiento']['id']))
        assert contabilidad['asiento']['numero'] == asiento.numero_completo == '2026-000001'
        assert (asiento.tipo, asiento.fecha, asiento.origen_tipo, asiento.origen_id, asiento.evento) == (
            'origen', date(2026, 1, 15), 'aplicacion_auxiliar', aplicacion['id'], 'registro')
        assert lineas_del(empresa, asiento.pk) == [
            ('1.1.02', Decimal('500.00'), Decimal('0.00'), '', '', '', None),
            ('1.1.03', Decimal('0.00'), Decimal('500.00'), 'cliente', factura.tercero_identificacion, 'auxiliar_apertura',
             factura.pk)]
        # Ninguna línea en ingresos ni en IVA, y nada fuera del libro.
        assert not en(empresa, lambda: LineaAsiento.objects.filter(cuenta__clase__in=('ingreso', 'costo', 'gasto')).exists())
        assert not en(empresa, lambda: LineaAsiento.objects.filter(cuenta=cuentas['credito_iva']).exists())
        assert contar(empresa) == antes and libro_del_mes(empresa) == mes_antes
        # Saldos actualizados: Bancos 5 000 + 500, Clientes 3 000 − 500 (la apertura va en diciembre, el cobro en enero).
        assert saldo_mes(empresa, cuentas['bancos']) == (Decimal('500.00'), Decimal('0.00'))
        assert saldo_mes(empresa, cuentas['clientes']) == (Decimal('0.00'), Decimal('500.00'))
        assert saldo_mes(empresa, cuentas['bancos'], 2025, 12) == (Decimal('5000.00'), Decimal('0.00'))
        assert all(c['ok'] for c in en(empresa, lambda: diario.verificar(2026))['comprobaciones'])
        # La cartera dice lo mismo.
        lista = leer(web, API, empresa)
        assert sorted((d['id'], d['saldo_inicial'], d['aplicado'], d['saldo']) for d in lista['cartera']) == [
            (factura.pk, '2000.00', '500.00', '1500.00'), (cartera['facturas'][1].pk, '1000.00', '0.00', '1000.00')]
        assert lista['totales'] == {'documentos': 2, 'saldo_inicial': '3000.00', 'aplicado': '500.00', 'saldo': '2500.00',
                                    'sin_detalle': '0.00'}
        # Rastro: la auditoría del registro y la de la contabilización.
        assert [d['accion'] for d in auditorias(empresa, 'apertura_cobro')] == ['registrado', 'contabilizado']

    def test_el_expediente_que_lista_la_bandeja(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        e = expediente(empresa, datos['aplicacion']['id'])
        assert (e.estado, e.origen_numero, e.tercero_nombre, e.importe, e.fecha_contable, e.tesoreria_cuenta_id,
                e.asiento_id, e.intentos) == ('confirmado', factura.documento_numero, factura.tercero_nombre,
                                              Decimal('500.00'), date(2026, 1, 15), cuentas['bancos'].pk,
                                              datos['aplicacion']['contabilidad']['asiento']['id'], 1)
        assert [(p['linea'], p['cuenta_id'], p['debe'], p['haber']) for p in e.propuesta] == [
            (1, cuentas['bancos'].pk, '500.00', '0.00'), (2, cuentas['clientes'].pk, '0.00', '500.00')]
        assert e.hecho['raiz_id'] == factura.pk and len(e.huella_origen) == 64

    def test_pago_a_un_proveedor(self, web, empresa, cuentas, cartera):
        proveedor = ac.auxiliar_de_cartera(empresa, cartera['lineas']['proveedores'], '2500.00')
        datos = cobrado(web, empresa, proveedor, cobro(cuentas, importe='1000.00'))
        assert datos['aplicacion']['tipo'] == 'pago'
        assert datos['auxiliar']['saldo'] == '1500.00'
        assert datos['cartera'] == {'tipo': 'proveedor', 'saldo_inicial': '2500.00', 'aplicado': '1000.00', 'saldo': '1500.00'}
        assert lineas_del(empresa, datos['aplicacion']['contabilidad']['asiento']['id']) == [
            ('2.1.01', Decimal('1000.00'), Decimal('0.00'), 'proveedor', proveedor.tercero_identificacion,
             'auxiliar_apertura', proveedor.pk),
            ('1.1.02', Decimal('0.00'), Decimal('1000.00'), '', '', '', None)]

    def test_el_documento_se_salda_y_ya_no_se_cobra(self, web, empresa, cuentas, factura):
        cobrado(web, empresa, factura, cobro(cuentas, importe='1500.00'))
        cobrado(web, empresa, factura, cobro(cuentas, importe='500.00'))
        rechazo(cobrar(web, empresa, factura, cobro(cuentas, importe='1.00')), 409, 'auxiliar_saldado')
        detalle = leer(web, f'{API}{factura.pk}/', empresa)
        assert detalle['auxiliar']['saldo'] == '0.00' and detalle['auxiliar']['capacidades'] == {
            'cobrar': False, 'descargar_saldo': False}
        assert [a['importe'] for a in detalle['aplicaciones']] == ['1500.00', '500.00']


# ---------------------------------------------------------------- reglas del registro

class TestReglas:

    def nada_guardado(self, empresa):
        assert en(empresa, lambda: (AplicacionAuxiliar.objects.count(), Contabilizacion.objects.count(),
                                    Asiento.objects.filter(tipo='origen').count())) == (0, 0, 0)

    def test_importe_mayor_que_el_saldo(self, web, empresa, cuentas, factura):
        datos = rechazo(cobrar(web, empresa, factura, cobro(cuentas, importe='2000.01')), 400, 'importe_excede')
        assert datos['saldo'] == '2000.00' and datos['errores']['importe'] == [
            T['importe_excede'].format(importe='2000.01', saldo='2000.00')]
        self.nada_guardado(empresa)

    @pytest.mark.parametrize('importe', ['0', '-5.00', '10.001', 'diez', None, True])
    def test_importe_que_no_vale(self, web, empresa, cuentas, factura, importe):
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, importe=importe)))['importe'] == [T['importe']]
        self.nada_guardado(empresa)

    def test_fecha_anterior_al_inicio_y_futura(self, web, empresa, cuentas, factura):
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, fecha='2025-12-31')))['fecha'] == [
            T['fecha_anterior'].format(desde=date(2026, 1, 1))]
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, fecha=manana)))['fecha'] == [T['fecha_futura']]
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, fecha='15/01/2026')))['fecha'] == [T['fecha']]
        self.nada_guardado(empresa)

    def test_medio_y_cheque(self, web, empresa, cuentas, factura):
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, medio='')))['medio'] == [T['medio']]
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, medio='bitcoin')))['medio'] == [T['medio']]
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, medio='cheque', referencia='')))['referencia'] == [
            T['referencia_cheque']]
        self.nada_guardado(empresa)
        assert cobrado(web, empresa, factura, cobro(cuentas, medio='cheque', referencia='CH-0001'))['aplicacion'][
            'medio'] == 'cheque'

    def test_todos_los_errores_de_campo_a_la_vez(self, web, empresa, cuentas, factura):
        datos = errores(cobrar(web, empresa, factura, cobro(cuentas, fecha='x', importe='0', medio='', referencia='r' * 101,
                                                            nota='n' * 501)))
        assert set(datos) == {'fecha', 'importe', 'medio', 'referencia', 'nota'}

    def test_tipo_o_subtipo_que_el_documento_no_admite(self, web, empresa, cuentas, cartera, factura):
        assert rechazo(cobrar(web, empresa, factura, cobro(cuentas, tipo='pago')), 400, 'aplicacion_no_soportada')[
            'errores']['tipo'] == [T['tipo_cliente']]
        datos = rechazo(cobrar(web, empresa, factura, cobro(cuentas, tipo='otro_descargo', subtipo='perdon', medio='')), 400,
                        'aplicacion_no_soportada')
        assert datos['errores']['subtipo'] == [T['subtipo']]
        proveedor = ac.auxiliar_de_cartera(empresa, cartera['lineas']['proveedores'], '2500.00')
        assert rechazo(cobrar(web, empresa, proveedor, cobro(cuentas, tipo='cobro')), 400, 'aplicacion_no_soportada')[
            'errores']['tipo'] == [T['tipo_proveedor']]
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, tipo='regalo')))['tipo'] == [T['tipo']]
        assert errores(cobrar(web, empresa, factura, cobro(cuentas, subtipo='ajuste')))['subtipo'] == [T['subtipo_sobra']]
        # REV-P4-4: en JSON, un subtipo o un medio que no son texto no se guardan como «0» o «False»: son el mismo error
        # que su texto equivocado, una sola vez.
        for valor in (0, False, 1, ['ajuste']):
            assert errores(cobrar(web, empresa, factura, cobro(cuentas, subtipo=valor)))['subtipo'] == [T['subtipo_sobra']]
            descargo = cobro(cuentas, tipo='otro_descargo', subtipo=valor, medio=None, nota='Ajuste acordado.')
            assert rechazo(cobrar(web, empresa, factura, descargo), 400, 'aplicacion_no_soportada')['errores']['subtipo'] == [
                T['subtipo']]
            assert errores(cobrar(web, empresa, factura, cobro(cuentas, medio=valor)))['medio'] == [T['medio']]
            descargo = cobro(cuentas, tipo='otro_descargo', subtipo='ajuste', medio=valor, nota='Ajuste acordado.')
            assert errores(cobrar(web, empresa, factura, descargo))['medio'] == [T['medio_sobra']]
        self.nada_guardado(empresa)

    def test_un_saldo_en_el_lado_contrario_no_se_cobra(self, web, empresa, cuentas, cartera):
        """Un cliente en una línea al haber (un anticipo) no es cartera por cobrar (regla 1)."""
        anticipo = en(empresa, lambda: Cuenta.objects.create(codigo='2.1.02', nombre='Anticipos de clientes', tipo='movimiento',
                                                             clase='pasivo', auxiliar='cliente', padre=cuentas['pasivo']))
        linea = en(empresa, lambda: LineaApertura.objects.create(apertura=cartera['apertura'], orden=99, cuenta=anticipo,
                                                                 debe=Decimal('0'), haber=Decimal('300.00'), detalle='cliente'))
        aux = ac.auxiliar_de_cartera(empresa, linea, '300.00')
        assert rechazo(cobrar(web, empresa, aux, cobro(cuentas, importe='100.00')), 400, 'aplicacion_no_soportada')[
            'errores']['tipo'] == [T['lado']]
        assert leer(web, f'{API}{aux.pk}/', empresa)['auxiliar']['capacidades']['cobrar'] is False
        # REV-P4-3: el anticipo se lista (sin cobrar), pero no es cartera por cobrar: no suma en los totales (ni en los
        # de las respuestas de escritura) y no sale entre los pendientes.
        lista = leer(web, API, empresa)
        assert lista['totales'] == {'documentos': 2, 'saldo_inicial': '3000.00', 'aplicado': '0.00', 'saldo': '3000.00',
                                    'sin_detalle': '0.00'}
        fila = next(d for d in lista['cartera'] if d['id'] == aux.pk)
        assert (fila['saldo'], fila['capacidades']) == ('300.00', {'cobrar': False, 'descargar_saldo': False})
        pendientes = leer(web, f'{API}?estado=pendiente', empresa)
        assert aux.pk not in [d['id'] for d in pendientes['cartera']] and pendientes['paginacion']['total'] == 2
        hecho = cobrado(web, empresa, cartera['facturas'][0], cobro(cuentas))
        assert hecho['cartera'] == {'tipo': 'cliente', 'saldo_inicial': '3000.00', 'aplicado': '500.00', 'saldo': '2500.00'}
        assert importes(leer(web, API, empresa)['totales']) == importes(hecho['cartera'])

    def test_cuenta_de_contrapartida(self, web, empresa, cuentas, otra, factura):
        def falla(cuenta_id):
            return errores(cobrar(web, empresa, factura, cobro(cuentas, cuenta_contrapartida_id=cuenta_id)))[
                'cuenta_contrapartida_id']
        assert falla(cuentas['activo'].pk) == [T['cuenta_de_grupo'].format(codigo='1')]
        assert falla(cuentas['clientes'].pk) == [T['cuenta_misma'].format(codigo='1.1.03')]
        assert falla(cuentas['ventas'].pk) == [T['cuenta_de_resultados'].format(codigo='4.1.01')]
        de_otra = ac.plan_minimo(otra)['bancos']
        assert falla(de_otra.pk) == [T['cuenta_no_existe']]
        assert falla('uno') == [T['cuenta']]
        self.nada_guardado(empresa)

    def test_auxiliar_vinculado_a_la_operacion_y_vinculo_roto(self, web, empresa, cuentas, cartera, factura):
        cliente = helpers.crear_cliente('cliente.cartera', empresa, '0912345678', '0990000001')
        venta = helpers.crear_venta(empresa, cliente, helpers.crear_usuario('vendedor.cartera', empresa, ROLE_SELLER),
                                    helpers.crear_producto(empresa))
        cxc = en(empresa, lambda: CtasCollect.objects.create(sale=venta, date_joined=date(2025, 11, 1),
                                                             end_date=date(2025, 12, 1), debt=Decimal('1000.00'),
                                                             saldo=Decimal('1000.00')))
        vinculada = cartera['facturas'][1]
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=vinculada.pk).update(cxc_id=cxc.pk))
        datos = rechazo(cobrar(web, empresa, vinculada, cobro(cuentas)), 409, 'auxiliar_vinculado')
        assert datos['vinculo'] == {'tipo': 'cxc', 'id': cxc.pk, 'url': '/pos/ctas/collect/'}
        fila = next(d for d in leer(web, API, empresa)['cartera'] if d['id'] == vinculada.pk)
        assert fila['vinculo']['roto'] is False and fila['capacidades']['cobrar'] is False
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=factura.pk).update(cxc_id=999_999))
        datos = rechazo(cobrar(web, empresa, factura, cobro(cuentas)), 409, 'vinculo_roto')
        assert datos['vinculo']['roto'] is True and datos['vinculo']['url'] is None
        self.nada_guardado(empresa)

    def test_documento_anulado_y_de_otra_apertura(self, web, empresa, cuentas, cartera, factura):
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=factura.pk).update(
            estado='anulado', anulado_en=timezone.now(), motivo_anulacion='Prueba'))
        datos = rechazo(cobrar(web, empresa, factura, cobro(cuentas)), 409, 'estado')
        assert (datos['estado'], datos['permitidos']) == ('anulado', ['vigente'])
        sustituta = ac.apertura_directa(empresa, sustituye=cartera['apertura'])
        linea = en(empresa, lambda: LineaApertura.objects.create(apertura=sustituta, orden=1, cuenta=cuentas['clientes'],
                                                                 debe=Decimal('3000.00'), detalle='cliente'))
        del_borrador = ac.auxiliar_de_cartera(empresa, linea, '1000.00')
        datos = rechazo(cobrar(web, empresa, del_borrador, cobro(cuentas)), 409, 'apertura_no_vigente')
        assert datos['apertura'] == {'id': sustituta.pk, 'estado': 'borrador'}
        assert leer(web, f'{API}{del_borrador.pk}/', empresa)['auxiliar']['capacidades']['cobrar'] is False

    def test_sin_apertura_confirmada(self, web, empresa, cuentas):
        en_revision = ac.apertura_con_cartera(empresa, cuentas, confirmada=False)
        datos = rechazo(cobrar(web, empresa, en_revision['facturas'][0], cobro(cuentas)), 409, 'datos_por_completar')
        assert datos['faltan'][0]['url'] == '/contabilidad/apertura/'
        lista = leer(web, API, empresa)
        assert (lista['corte'], lista['apertura'], lista['cartera'], lista['totales']['saldo_inicial']) == (None, None, [], None)

    def test_no_existe_o_no_es_de_cartera(self, web, empresa, cuentas, cartera, otra):
        producto = helpers.crear_producto(empresa, codigo='P-CARTERA')
        inventario = ac.auxiliar_de_inventario(empresa, cartera['lineas']['inventario'], producto, 10, '200')
        for pk in (inventario.pk, 999_999):
            rechazo(cobrar(web, empresa, type(inventario)(pk=pk), cobro(cuentas)), 404, 'no_existe')
            assert leer(web, f'{API}{pk}/', empresa, 404)['codigo'] == 'no_existe'
        ajena = ac.apertura_con_cartera(otra, ac.plan_minimo(otra))['facturas'][0]
        rechazo(cobrar(web, empresa, ajena, cobro(cuentas)), 404, 'no_existe')
        assert leer(web, f'{API}{ajena.pk}/', empresa, 404)['codigo'] == 'no_existe'
        assert en(otra, AplicacionAuxiliar.objects.count) == 0


# ---------------------------------------------------------------- respaldo (respuesta 3 de la propietaria)

class TestRespaldo:

    def test_sin_archivo_ni_referencia_se_guarda_marcado(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas, referencia='', nota='Lo cobró el vendedor en efectivo.',
                                                     medio='efectivo'))
        assert datos['aplicacion']['sin_respaldo'] is True   # la nota no respalda
        assert datos['aplicacion']['contabilidad']['estado'] == 'confirmado'
        con_referencia = cobrado(web, empresa, factura, cobro(cuentas, importe='100.00', referencia='  TRX  99  '))
        assert (con_referencia['aplicacion']['referencia'], con_referencia['aplicacion']['sin_respaldo']) == ('TRX 99', False)
        solo_espacios = cobrado(web, empresa, factura, cobro(cuentas, importe='100.00', referencia='   '))
        assert solo_espacios['aplicacion']['sin_respaldo'] is True
        detalle = leer(web, f'{API}{factura.pk}/', empresa)
        assert [a['sin_respaldo'] for a in detalle['aplicaciones']] == [True, False, True]
        assert detalle['auxiliar']['aplicaciones_sin_respaldo'] == 2
        fila = next(d for d in leer(web, API, empresa)['cartera'] if d['id'] == factura.pk)
        assert fila['aplicaciones_sin_respaldo'] == 2
        assert auditorias(empresa, 'apertura_cobro')[0]['sin_respaldo'] is True

    @pytest.mark.parametrize('archivo', [pdf, png], ids=['pdf', 'png'])
    def test_con_archivo_respaldado_y_descargable(self, web, empresa, cuentas, factura, archivo):
        respuesta = subir(web, empresa, factura, cobro(cuentas, referencia=''), archivo())
        assert respuesta.status_code == 201, respuesta.content
        aplicacion = respuesta.json()['aplicacion']
        assert aplicacion['sin_respaldo'] is False and aplicacion['archivo']['recurso']['api'] == (
            f'{API}aplicaciones/{aplicacion["id"]}/descargar/')
        assert aplicacion['archivo']['sha256'] and aplicacion['archivo']['url'] is None
        descarga = web.get(con_empresa(aplicacion['archivo']['recurso']['api'], empresa))
        assert descarga.status_code == 200 and 'attachment' in descarga['Content-Disposition']
        assert descarga['X-Content-Type-Options'] == 'nosniff' and descarga['Cache-Control'] == 'private, no-store'

    def test_archivo_invalido_no_guarda_nada_y_la_clave_sirve_despues(self, web, empresa, cuentas, factura):
        campos = cobro(cuentas, referencia='')
        texto = SimpleUploadedFile('comprobante.pdf', b'no soy un PDF', content_type='application/pdf')
        assert errores(subir(web, empresa, factura, campos, texto))['archivo'] == [
            'Solo se admiten respaldos en PDF, JPG o PNG: este archivo no es ninguno de ellos o está dañado.']
        cortado = SimpleUploadedFile('cortado.pdf', b'%PDF-1.4\n1 0 obj << /Type /Catalog', content_type='application/pdf')
        assert errores(subir(web, empresa, factura, campos, cortado))['archivo'] == [
            'El PDF está incompleto o dañado (no trae su final): vuelve a descargarlo o a generarlo y súbelo de nuevo.']
        grande = SimpleUploadedFile('grande.pdf', b'%PDF-1.4\n' + b'0' * servicio.MAX_BYTES, content_type='application/pdf')
        assert errores(subir(web, empresa, factura, campos, grande), 'archivo_grande')['archivo'] == [T['archivo_grande']]
        assert en(empresa, AplicacionAuxiliar.objects.count) == 0
        respuesta = subir(web, empresa, factura, campos, pdf())
        assert respuesta.status_code == 201, respuesta.content

    def test_descargar_sin_archivo_o_de_otra_empresa(self, web, empresa, cuentas, factura, otra):
        aplicacion = cobrado(web, empresa, factura, cobro(cuentas))['aplicacion']
        assert leer(web, f'{API}aplicaciones/{aplicacion["id"]}/descargar/', empresa, 404)['codigo'] == 'no_existe'
        ajena = ac.apertura_con_cartera(otra, ac.plan_minimo(otra))['facturas'][0]
        de_otra, _ = acart.registrar(otra, ajena, archivo=acart.pdf())
        assert leer(web, f'{API}aplicaciones/{de_otra["aplicacion"]["id"]}/descargar/', empresa, 404)['codigo'] == 'no_existe'


# ---------------------------------------------------------------- otro descargo

class TestOtroDescargo:

    def descargo(self, cuentas, **campos):
        return cobro(cuentas, tipo='otro_descargo', subtipo='retencion_recibida', medio=None, referencia='RET-001-0001',
                     nota='Retención del 1 % entregada en enero sobre la factura de 2025.', importe='20.00',
                     cuenta_contrapartida_id=cuentas['credito_iva'].pk, **campos)

    def test_retencion_recibida_sin_medio_con_respaldo_y_motivo(self, web, empresa, cuentas, factura):
        antes, mes_antes = contar(empresa), libro_del_mes(empresa)
        respuesta = subir(web, empresa, factura, self.descargo(cuentas), pdf('retencion.pdf'))
        assert respuesta.status_code == 201, respuesta.content
        aplicacion = respuesta.json()['aplicacion']
        assert (aplicacion['tipo'], aplicacion['subtipo'], aplicacion['medio']) == ('otro_descargo', 'retencion_recibida', '')
        assert aplicacion['avisos'] == [{'codigo': 'retencion_sobre_saldo_inicial',
                                         'texto': servicio.AVISOS['retencion_recibida'][1]}]
        assert lineas_del(empresa, aplicacion['contabilidad']['asiento']['id']) == [
            ('1.1.05', Decimal('20.00'), Decimal('0.00'), '', '', '', None),
            ('1.1.03', Decimal('0.00'), Decimal('20.00'), 'cliente', factura.tercero_identificacion, 'auxiliar_apertura',
             factura.pk)]
        assert respuesta.json()['auxiliar']['saldo'] == '1980.00'
        # No genera el registro tributario: ni la retención recibida ni el 104 cambian.
        assert contar(empresa) == antes and libro_del_mes(empresa) == mes_antes

    def test_lo_que_un_descargo_exige(self, web, empresa, cuentas, cartera, factura):
        con_medio = errores(subir(web, empresa, factura, {**self.descargo(cuentas), 'medio': 'efectivo'}, pdf()))
        assert con_medio == {'medio': [T['medio_sobra']]}
        sin_archivo = errores(cobrar(web, empresa, factura, self.descargo(cuentas)))
        assert sin_archivo == {'archivo': [T['archivo_descargo']]}
        sin_nota = errores(subir(web, empresa, factura, {**self.descargo(cuentas), 'nota': ''}, pdf()))
        assert sin_nota == {'nota': [T['nota_descargo']]}
        proveedor = ac.auxiliar_de_cartera(empresa, cartera['lineas']['proveedores'], '2500.00')
        datos = rechazo(subir(web, empresa, proveedor, self.descargo(cuentas), pdf()), 400, 'aplicacion_no_soportada')
        assert datos['errores']['subtipo'] == [T['subtipo_proveedor']]
        assert en(empresa, AplicacionAuxiliar.objects.count) == 0

    def test_nota_de_credito_de_un_proveedor_contra_la_cuenta_elegida(self, web, empresa, cuentas, cartera):
        proveedor = ac.auxiliar_de_cartera(empresa, cartera['lineas']['proveedores'], '2500.00')
        campos = {**self.descargo(cuentas), 'subtipo': 'nota_credito', 'importe': '100.00',
                  'cuenta_contrapartida_id': cuentas['costo_ventas'].pk}   # un descargo sí admite una cuenta de resultados
        respuesta = subir(web, empresa, proveedor, campos, pdf('nota.pdf'))
        assert respuesta.status_code == 201, respuesta.content
        aplicacion = respuesta.json()['aplicacion']
        assert [a['codigo'] for a in aplicacion['avisos']] == ['nota_credito_sobre_saldo_inicial']
        assert lineas_del(empresa, aplicacion['contabilidad']['asiento']['id'])[0][:3] == (
            '2.1.01', Decimal('100.00'), Decimal('0.00'))


# ---------------------------------------------------------------- el cobro se registra siempre

class TestConExcepcion:

    def test_sin_cuenta_de_contrapartida_y_luego_contabilizar(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas, cuenta_contrapartida_id=None))
        contabilidad = datos['aplicacion']['contabilidad']
        assert (contabilidad['estado'], contabilidad['asiento'], contabilidad['excepciones']) == (
            'con_excepcion', None, [{'codigo': 'cuenta_sin_configurar', 'texto': servicio.EXCEPCIONES['cuenta_sin_configurar']}])
        assert datos['auxiliar']['saldo'] == '1500.00'   # el saldo baja aunque todavía no esté en el libro
        assert datos['aplicacion']['capacidades'] == {'anular': True, 'contabilizar': True, 'recontabilizar': False}
        assert en(empresa, lambda: Asiento.objects.filter(tipo='origen').count()) == 0
        provisional, _, detalle = en(empresa, lambda: reportes.provisionalidad('diario', ENERO, date(2026, 1, 31)))
        assert provisional and {'codigo': 'aplicaciones_sin_contabilizar', 'cantidad': 1}.items() <= next(
            c for c in detalle if c['codigo'] == 'aplicaciones_sin_contabilizar').items()
        ruta = f'{API}aplicaciones/{datos["aplicacion"]["id"]}/contabilizar/'
        assert errores(enviar(web, ruta, empresa, {}))['cuenta_contrapartida_id'] == [T['cuenta_obligatoria']]
        hecho = enviar(web, ruta, empresa, {'cuenta_contrapartida_id': cuentas['caja'].pk})
        assert hecho.status_code == 200, hecho.content
        contabilidad = hecho.json()['aplicacion']['contabilidad']
        assert contabilidad['estado'] == 'confirmado' and contabilidad['excepciones'] == []
        assert lineas_del(empresa, contabilidad['asiento']['id'])[0][:2] == ('1.1.01', Decimal('500.00'))
        assert hecho.json()['aplicacion']['cuenta_contrapartida']['codigo'] == '1.1.01'
        assert expediente(empresa, datos['aplicacion']['id']).intentos == 2
        registrado, contabilizado = (d for d in auditorias(empresa, 'apertura_cobro') if d['accion'] != 'con_excepcion')
        assert registrado['cuenta_contrapartida'] is None
        assert (contabilizado['cuenta_anterior'], contabilizado['cuenta_nueva']) == (None, cuentas['caja'].pk)
        rechazo(enviar(web, ruta, empresa, {'cuenta_contrapartida_id': cuentas['caja'].pk}), 409, 'ya_confirmado')

    def test_cuenta_desactivada(self, web, empresa, cuentas, factura):
        en(empresa, lambda: Cuenta.objects.filter(pk=cuentas['caja'].pk).update(activa=False))
        datos = cobrado(web, empresa, factura, cobro(cuentas, cuenta_contrapartida_id=cuentas['caja'].pk))
        assert [e['codigo'] for e in datos['aplicacion']['contabilidad']['excepciones']] == ['cuenta_inactiva']
        ruta = f'{API}aplicaciones/{datos["aplicacion"]["id"]}/contabilizar/'
        assert errores(enviar(web, ruta, empresa, {}))['cuenta_contrapartida_id'] == [
            T['cuenta_desactivada'].format(codigo='1.1.01')]
        assert enviar(web, ruta, empresa, {'cuenta_contrapartida_id': cuentas['bancos'].pk}).status_code == 200
        # REV-P4-6: la cuenta declarada al registrar (Caja) no se pierde al contabilizar con otra (Bancos).
        registrado, con_excepcion, contabilizado = auditorias(empresa, 'apertura_cobro')
        assert (registrado['accion'], registrado['cuenta_contrapartida']) == ('registrado', cuentas['caja'].pk)
        assert con_excepcion['accion'] == 'con_excepcion'
        assert (contabilizado['accion'], contabilizado['cuenta_anterior'], contabilizado['cuenta_nueva']) == (
            'contabilizado', cuentas['caja'].pk, cuentas['bancos'].pk)

    def test_periodo_cerrado(self, web, empresa, cuentas, factura):
        cerrar(empresa)
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        assert [e['codigo'] for e in datos['aplicacion']['contabilidad']['excepciones']] == ['periodo_cerrado']
        ruta = f'{API}aplicaciones/{datos["aplicacion"]["id"]}/contabilizar/'
        rechazo(enviar(web, ruta, empresa, {'cuenta_contrapartida_id': cuentas['caja'].pk}), 409, 'periodo_cerrado')
        aplicacion = en(empresa, lambda: AplicacionAuxiliar.objects.get(pk=datos['aplicacion']['id']))
        assert aplicacion.cuenta_contrapartida_id == cuentas['bancos'].pk   # el 409 no cambió nada
        en(empresa, lambda: PeriodoContable.objects.filter(anio=2026, mes=1).update(estado='abierto', cerrado_en=None))
        assert enviar(web, ruta, empresa, {}).json()['aplicacion']['contabilidad']['estado'] == 'confirmado'

    def test_con_el_diario_forzado_a_fallar_el_cobro_queda_guardado(self, web, empresa, cuentas, factura, monkeypatch,
                                                                     caplog):
        def falla(**_):
            raise RuntimeError('fallo simulado del diario')
        monkeypatch.setattr(diario, 'contabilizar', falla)
        envio = cobro(cuentas)
        datos = cobrado(web, empresa, factura, envio)
        assert datos['aplicacion']['contabilidad']['estado'] == 'pendiente' and datos['auxiliar']['saldo'] == '1500.00'
        assert 'queda pendiente' in caplog.text
        assert en(empresa, lambda: Asiento.objects.filter(tipo='origen').count()) == 0
        monkeypatch.undo()
        # El mismo envío (la misma clave) lo vuelve a intentar: un solo cobro, un solo asiento.
        otra_vez = cobrado(web, empresa, factura, envio, estado=200)
        assert otra_vez['repetido'] is True and otra_vez['aplicacion']['contabilidad']['estado'] == 'confirmado'
        assert en(empresa, lambda: (AplicacionAuxiliar.objects.count(), Asiento.objects.filter(tipo='origen').count())) == (1, 1)


# ---------------------------------------------------------------- idempotencia

class TestClave:

    def test_la_misma_clave_y_el_mismo_contenido(self, web, empresa, cuentas, factura):
        envio = cobro(cuentas)
        primero = cobrado(web, empresa, factura, envio)
        segundo = cobrado(web, empresa, factura, envio, estado=200)
        assert segundo['repetido'] is True and segundo['aplicacion']['id'] == primero['aplicacion']['id']
        assert segundo['auxiliar']['saldo'] == '1500.00'
        assert en(empresa, lambda: (AplicacionAuxiliar.objects.count(), Contabilizacion.objects.count(),
                                    Asiento.objects.filter(tipo='origen').count())) == (1, 1, 1)

    def test_la_misma_clave_con_otro_contenido(self, web, empresa, cuentas, cartera, factura):
        envio = cobro(cuentas)
        primero = cobrado(web, empresa, factura, envio)
        datos = rechazo(cobrar(web, empresa, factura, {**envio, 'importe': '400.00'}), 409, 'clave_usada')
        assert datos['aplicacion']['id'] == primero['aplicacion']['id']
        rechazo(cobrar(web, empresa, cartera['facturas'][1], envio), 409, 'clave_usada')
        assert errores(cobrar(web, empresa, factura, {**envio, 'clave': 'x'}), 'clave')['clave']


# ---------------------------------------------------------------- anular

class TestAnular:

    def anular(self, web, empresa, aplicacion_id, **datos):
        return enviar(web, f'{API}aplicaciones/{aplicacion_id}/anular/', empresa, {'motivo': 'Se registró dos veces.', **datos})

    def test_anular_devuelve_el_saldo_y_reversa_el_asiento(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        aplicacion_id, asiento_id = datos['aplicacion']['id'], datos['aplicacion']['contabilidad']['asiento']['id']
        respuesta = self.anular(web, empresa, aplicacion_id)
        assert respuesta.status_code == 200, respuesta.content
        anulada = respuesta.json()
        assert anulada['aplicacion']['estado'] == 'anulado' and anulada['aplicacion']['motivo_anulacion'] == (
            'Se registró dos veces.')
        contabilidad = anulada['aplicacion']['contabilidad']
        assert (contabilidad['estado'], contabilidad['anulacion_pendiente'], contabilidad['asiento']['id']) == (
            'anulado', False, asiento_id)
        reverso = en(empresa, lambda: Asiento.objects.get(pk=contabilidad['reverso']['id']))
        assert (reverso.tipo, reverso.reversa_de_id, reverso.fecha) == ('reverso', asiento_id, date(2026, 1, 15))
        assert anulada['auxiliar']['saldo'] == '2000.00' and anulada['cartera']['saldo'] == '3000.00'
        # El libro conserva el asiento y su reverso: los acumulados vuelven a cero neto.
        debe, haber = saldo_mes(empresa, cuentas['bancos'])
        assert debe == haber == Decimal('500.00')
        assert anulada['aplicacion']['capacidades'] == {'anular': False, 'contabilizar': False, 'recontabilizar': False}
        assert [d.get('accion') for d in auditorias(empresa, 'apertura_cobro_anulado')] == [None, 'reversado']
        rechazo(self.anular(web, empresa, aplicacion_id), 409, 'ya_anulado')
        # La aplicación anulada se conserva en el detalle, y el documento se puede volver a cobrar.
        assert [a['estado'] for a in leer(web, f'{API}{factura.pk}/', empresa)['aplicaciones']] == ['anulado']
        assert cobrado(web, empresa, factura, cobro(cuentas, importe='2000.00'))['auxiliar']['saldo'] == '0.00'

    def test_anular_pide_motivo(self, web, empresa, cuentas, factura):
        aplicacion_id = cobrado(web, empresa, factura, cobro(cuentas))['aplicacion']['id']
        assert errores(self.anular(web, empresa, aplicacion_id, motivo=''))['motivo'] == [aperturas.TEXTOS['motivo']]
        assert en(empresa, lambda: AplicacionAuxiliar.objects.get(pk=aplicacion_id).estado) == 'vigente'
        rechazo(self.anular(web, empresa, 999_999), 404, 'no_existe')

    def test_con_el_periodo_cerrado_el_reverso_queda_pendiente(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        aplicacion_id = datos['aplicacion']['id']
        cerrar(empresa)
        anulada = self.anular(web, empresa, aplicacion_id).json()
        contabilidad = anulada['aplicacion']['contabilidad']
        assert (contabilidad['estado'], contabilidad['anulacion_pendiente'], contabilidad['reverso']) == (
            'confirmado', True, None)
        assert [e['codigo'] for e in contabilidad['excepciones']] == ['periodo_cerrado']
        assert anulada['auxiliar']['saldo'] == '2000.00'
        assert anulada['aplicacion']['capacidades']['contabilizar'] is True
        aviso = next(a for a in leer(web, CAPACIDADES, empresa)['funciones']['cartera_inicial']['avisos']
                     if a['codigo'] == 'aplicaciones_sin_contabilizar')
        assert aviso['cantidad'] == 1
        ruta = f'{API}aplicaciones/{aplicacion_id}/contabilizar/'
        rechazo(enviar(web, ruta, empresa, {}), 409, 'periodo_cerrado')
        # Con una fecha de un período abierto (o al reabrir el mes), el reverso se hace.
        hecho = enviar(web, ruta, empresa, {'fecha': '2026-02-02'})
        assert hecho.status_code == 200, hecho.content
        contabilidad = hecho.json()['aplicacion']['contabilidad']
        assert (contabilidad['estado'], contabilidad['anulacion_pendiente'], contabilidad['excepciones']) == (
            'anulado', False, [])
        assert en(empresa, lambda: Asiento.objects.get(pk=contabilidad['reverso']['id']).fecha) == date(2026, 2, 2)
        rechazo(enviar(web, ruta, empresa, {}), 409, 'ya_anulado')

    def test_anular_lo_que_no_llegó_al_libro(self, web, empresa, cuentas, factura):
        datos = cobrado(web, empresa, factura, cobro(cuentas, cuenta_contrapartida_id=None))
        anulada = self.anular(web, empresa, datos['aplicacion']['id']).json()
        assert anulada['aplicacion']['contabilidad']['estado'] == 'anulado'
        assert anulada['aplicacion']['contabilidad']['asiento'] is None
        # REV-P4-5: lo anulado ya no pide elegir la cuenta: el expediente no conserva la excepción.
        assert anulada['aplicacion']['contabilidad']['excepciones'] == []
        assert expediente(empresa, datos['aplicacion']['id']).codigo_excepcion == ''
        assert leer(web, f'{API}{factura.pk}/', empresa)['aplicaciones'][0]['contabilidad']['excepciones'] == []
        assert en(empresa, lambda: Asiento.objects.count()) == 1   # solo el de apertura
        provisional, _, detalle = en(empresa, lambda: reportes.provisionalidad('diario', ENERO, date(2026, 1, 31)))
        assert 'aplicaciones_sin_contabilizar' not in [c['codigo'] for c in detalle]


# ---------------------------------------------------------------- recontabilizar

class TestRecontabilizar:

    def test_solo_lo_divergente(self, web, empresa, cuentas, factura):
        aplicacion_id = cobrado(web, empresa, factura, cobro(cuentas))['aplicacion']['id']
        datos = rechazo(enviar(web, f'{API}aplicaciones/{aplicacion_id}/recontabilizar/', empresa,
                               {'clave': ac.clave('recontabilizar'), 'motivo': 'Probar'}), 409, 'estado')
        assert (datos['estado'], datos['permitidos']) == ('confirmado', ['divergente'])

    def test_reverso_y_asiento_nuevo_con_la_cuenta_de_hoy(self, web, empresa, cuentas, cartera, factura):
        """Como lo deja la sustitución de la Parte E: el documento pasa a otra cuenta (su sucesor) y el expediente queda
        divergente. Recontabilizar reversa el asiento y hace otro con la cuenta nueva, en una transacción."""
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        aplicacion_id, anterior = datos['aplicacion']['id'], datos['aplicacion']['contabilidad']['asiento']['id']
        relacionados = en(empresa, lambda: Cuenta.objects.create(
            codigo='1.1.06', nombre='Clientes relacionados', tipo='movimiento', clase='activo', auxiliar='cliente',
            padre=cuentas['activo']))
        linea = en(empresa, lambda: LineaApertura.objects.create(apertura=cartera['apertura'], orden=98, cuenta=relacionados,
                                                                 debe=Decimal('2000.00'), haber=Decimal('0'), detalle='cliente'))
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=factura.pk).update(
            estado='anulado', anulado_en=timezone.now(), motivo_anulacion='Sustituida'))
        sucesor = ac.auxiliar_de_cartera(empresa, linea, '2000.00', antecesor=factura, raiz=factura,
                                         identificacion=factura.tercero_identificacion, nombre=factura.tercero_nombre,
                                         numero=factura.documento_numero)
        en(empresa, lambda: Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion_id).update(
            divergente=True, excepciones=[{'codigo': 'cuenta_de_apertura_cambiada', 'texto': 'La cuenta cambió.'}]))
        assert leer(web, f'{API}{sucesor.pk}/', empresa)['aplicaciones'][0]['capacidades']['recontabilizar'] is True
        envio = {'clave': ac.clave('recontabilizar'), 'motivo': 'La apertura sustituta movió la factura.'}
        respuesta = enviar(web, f'{API}aplicaciones/{aplicacion_id}/recontabilizar/', empresa, envio)
        assert respuesta.status_code == 200, respuesta.content
        hecho = respuesta.json()
        assert hecho['repetido'] is False
        reverso = en(empresa, lambda: Asiento.objects.get(pk=hecho['reverso']['id']))
        assert (reverso.tipo, reverso.reversa_de_id) == ('reverso', anterior)
        assert [linea_[:3] for linea_ in lineas_del(empresa, hecho['asiento']['id'])] == [
            ('1.1.02', Decimal('500.00'), Decimal('0.00')), ('1.1.06', Decimal('0.00'), Decimal('500.00'))]
        e = expediente(empresa, aplicacion_id)
        assert (e.estado, e.asiento_id, e.divergente, e.excepciones, e.hecho['cuenta_cartera_id']) == (
            'confirmado', hecho['asiento']['id'], False, [], relacionados.pk)
        # El documento que vale es el sucesor (REV-P4-1), no el antecesor anulado.
        assert hecho['auxiliar'] == {'id': sucesor.pk, 'saldo_inicial': '2000.00', 'aplicado': '500.00', 'saldo': '1500.00'}
        assert leer(web, f'{API}{sucesor.pk}/', empresa)['auxiliar']['saldo'] == '1500.00'
        otra_vez = enviar(web, f'{API}aplicaciones/{aplicacion_id}/recontabilizar/', empresa, envio).json()
        assert otra_vez['repetido'] is True and otra_vez['asiento'] == hecho['asiento']
        assert en(empresa, lambda: RegistroClave.objects.filter(accion='cartera_recontabilizar').count()) == 1
        assert len(auditorias(empresa, 'apertura_cobro_recontabilizado')) == 1


# ---------------------------------------------------------------- el documento vigente del linaje (Parte E)

class TestLinaje:
    """Después de un ajuste o de una sustitución de la Parte E, el documento que vale es el vigente de su linaje en la
    apertura confirmada: lo dicen las respuestas de escritura (REV-P4-1) y el detalle pedido por cualquier id del linaje,
    también por la raíz a la que apuntan el asiento y el recurso de la bandeja (REV-P4-2)."""

    def test_anular_y_contabilizar_responden_el_documento_vigente(self, web, empresa, cuentas, cartera, factura):
        """Un ajuste baja la factura de 2 000 a 1 800 (sucesor con la misma raíz en la misma línea; el antecesor,
        anulado) con dos cobros ya registrados: 500 contabilizado y 300 sin cuenta."""
        confirmado = cobrado(web, empresa, factura, cobro(cuentas))['aplicacion']['id']
        sin_cuenta = cobrado(web, empresa, factura, cobro(cuentas, importe='300.00', cuenta_contrapartida_id=None))[
            'aplicacion']['id']
        sucesor = sucesor_de(empresa, factura, cartera['lineas']['clientes'], '1800.00')
        lista = leer(web, API, empresa)
        fila = next(d for d in lista['cartera'] if d['raiz'] == factura.pk)
        assert (fila['id'], fila['saldo_inicial'], fila['aplicado'], fila['saldo']) == (sucesor.pk, '1800.00', '800.00',
                                                                                         '1000.00')
        hecho = enviar(web, f'{API}aplicaciones/{sin_cuenta}/contabilizar/', empresa,
                       {'cuenta_contrapartida_id': cuentas['caja'].pk})
        assert hecho.status_code == 200, hecho.content
        assert hecho.json()['auxiliar'] == {'id': sucesor.pk, 'saldo_inicial': '1800.00', 'aplicado': '800.00',
                                            'saldo': '1000.00'}
        assert hecho.json()['cartera'] == {'tipo': 'cliente', **importes(lista['totales'])}
        anulada = enviar(web, f'{API}aplicaciones/{confirmado}/anular/', empresa, {'motivo': 'Se registró dos veces.'})
        assert anulada.status_code == 200, anulada.content
        assert anulada.json()['auxiliar'] == {'id': sucesor.pk, 'saldo_inicial': '1800.00', 'aplicado': '300.00',
                                              'saldo': '1500.00'}
        assert anulada.json()['cartera'] == {'tipo': 'cliente', 'saldo_inicial': '2800.00', 'aplicado': '300.00',
                                             'saldo': '2500.00'}
        assert importes(leer(web, API, empresa)['totales']) == importes(anulada.json()['cartera'])

    def test_el_detalle_de_un_antecesor_es_el_del_documento_vigente(self, web, empresa, cuentas, cartera, factura):
        cobrado(web, empresa, factura, cobro(cuentas))
        sucesor = sucesor_de(empresa, factura, cartera['lineas']['clientes'], '1800.00')
        por_la_raiz = leer(web, f'{API}{factura.pk}/', empresa)
        assert por_la_raiz == leer(web, f'{API}{sucesor.pk}/', empresa)
        documento = por_la_raiz['auxiliar']
        assert (documento['id'], documento['estado'], documento['raiz'], documento['saldo_inicial'], documento['aplicado'],
                documento['saldo']) == (sucesor.pk, 'vigente', factura.pk, '1800.00', '500.00', '1300.00')
        assert documento['recurso']['api'] == f'{API}{sucesor.pk}/'
        assert [a['auxiliar_id'] for a in por_la_raiz['aplicaciones']] == [factura.pk]   # las del linaje entero

    def test_recontabilizar_tras_una_sustitucion(self, web, empresa, cuentas, cartera, factura):
        """La sustituta lleva la factura de 2 000 a «Clientes relacionados»: el cobro de 500 queda divergente (lo marca
        P12) y recontabilizar responde el saldo del sucesor y los totales de la cartera de la apertura confirmada."""
        datos = cobrado(web, empresa, factura, cobro(cuentas))
        aplicacion_id = datos['aplicacion']['id']
        nueva = sustituir(empresa, cuentas, cartera)
        sucesor = nueva['sucesores'][0]
        en(empresa, lambda: Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion_id).update(
            divergente=True, excepciones=[{'codigo': 'cuenta_de_apertura_cambiada', 'texto': 'La cuenta cambió.'}]))
        lista = leer(web, API, empresa)
        assert (lista['apertura']['id'], importes(lista['totales'])) == (
            nueva['apertura'].pk, {'saldo_inicial': '3000.00', 'aplicado': '500.00', 'saldo': '2500.00'})
        # El detalle pedido por la raíz (la de la línea del asiento y del recurso de la bandeja) es el del sucesor, en la
        # apertura confirmada.
        detalle = leer(web, f'{API}{factura.pk}/', empresa)
        assert (detalle['apertura']['id'], detalle['apertura']['estado'], detalle['auxiliar']['id'],
                detalle['auxiliar']['linea']['cuenta']['codigo'], detalle['auxiliar']['saldo']) == (
            nueva['apertura'].pk, 'confirmada', sucesor.pk, '1.1.06', '1500.00')
        assert detalle['aplicaciones'][0]['capacidades']['recontabilizar'] is True
        respuesta = enviar(web, f'{API}aplicaciones/{aplicacion_id}/recontabilizar/', empresa,
                           {'clave': ac.clave('recontabilizar'), 'motivo': 'La sustituta movió la factura.'})
        assert respuesta.status_code == 200, respuesta.content
        hecho = respuesta.json()
        assert [linea[:3] for linea in lineas_del(empresa, hecho['asiento']['id'])] == [
            ('1.1.02', Decimal('500.00'), Decimal('0.00')), ('1.1.06', Decimal('0.00'), Decimal('500.00'))]
        assert hecho['auxiliar'] == {'id': sucesor.pk, 'saldo_inicial': '2000.00', 'aplicado': '500.00', 'saldo': '1500.00'}
        assert hecho['cartera'] == {'tipo': 'cliente', **importes(lista['totales'])}


# ---------------------------------------------------------------- consulta

class TestConsulta:

    def test_la_lista_por_defecto(self, web, empresa, cuentas, cartera, factura):
        datos = leer(web, API, empresa)
        assert list(datos) == ['tipo', 'estado', 'q', 'corte', 'apertura', 'cartera', 'totales', 'capacidades', 'paginacion']
        assert (datos['tipo'], datos['estado'], datos['corte']) == ('cliente', 'todas', '2025-12-31')
        assert datos['capacidades'] == {'cobrar': True, 'anular': True}
        fila = next(d for d in datos['cartera'] if d['id'] == factura.pk)
        assert list(fila) == ['id', 'naturaleza', 'estado', 'raiz', 'apertura_id', 'linea', 'tercero', 'documento',
                              'saldo_inicial', 'aplicado', 'saldo', 'aplicaciones_sin_respaldo', 'vinculo', 'url', 'recurso',
                              'capacidades']
        assert fila['linea']['cuenta'] == {'id': cuentas['clientes'].pk, 'codigo': '1.1.03', 'nombre': 'Clientes'}
        assert fila['recurso'] == {'tipo': 'auxiliar_apertura', 'id': factura.pk, 'api': f'{API}{factura.pk}/'}
        assert fila['capacidades'] == {'cobrar': True, 'descargar_saldo': True} and fila['vinculo'] is None
        assert datos['paginacion'] == {'pagina': 1, 'por_pagina': 100, 'total': 2, 'paginas': 1}
        proveedores = leer(web, f'{API}?tipo=proveedor', empresa)
        assert proveedores['cartera'] == [] and proveedores['totales'] == {
            'documentos': 0, 'saldo_inicial': '0.00', 'aplicado': '0.00', 'saldo': '0.00', 'sin_detalle': '2500.00'}

    def test_filtros_busqueda_y_paginas(self, web, empresa, cuentas, cartera, factura):
        segunda = cartera['facturas'][1]
        cobrado(web, empresa, segunda, cobro(cuentas, importe='1000.00'))
        assert [d['id'] for d in leer(web, f'{API}?estado=pendiente', empresa)['cartera']] == [factura.pk]
        assert [d['id'] for d in leer(web, f'{API}?estado=saldada', empresa)['cartera']] == [segunda.pk]
        buscado = leer(web, f'{API}?q={segunda.documento_numero[-5:]}', empresa)
        assert [d['id'] for d in buscado['cartera']] == [segunda.pk] and buscado['totales']['documentos'] == 2
        todos = [d['id'] for d in leer(web, API, empresa)['cartera']]
        pagina = leer(web, f'{API}?por_pagina=1&pagina=2', empresa)
        assert [d['id'] for d in pagina['cartera']] == todos[1:] and pagina['paginacion']['paginas'] == 2
        malos = errores(web.get(con_empresa(f'{API}?tipo=banco&estado=x&pagina=0&q={"z" * 101}', empresa)))
        assert set(malos) == {'tipo', 'estado', 'pagina', 'q'}

    def test_el_detalle_con_sus_aplicaciones(self, web, empresa, cuentas, factura):
        cobrado(web, empresa, factura, cobro(cuentas, importe='300.00'))
        cobrado(web, empresa, factura, cobro(cuentas, importe='200.00', cuenta_contrapartida_id=None))
        datos = leer(web, f'{API}{factura.pk}/', empresa)
        assert list(datos) == ['tipo', 'corte', 'apertura', 'auxiliar', 'aplicaciones', 'capacidades']
        assert datos['apertura']['estado'] == 'confirmada' and datos['auxiliar']['saldo'] == '1500.00'
        primera = datos['aplicaciones'][0]
        assert list(primera) == ['id', 'auxiliar_id', 'raiz', 'tipo', 'subtipo', 'fecha', 'importe', 'medio', 'referencia',
                                 'nota', 'estado', 'cuenta_contrapartida', 'archivo', 'sin_respaldo', 'contabilidad', 'avisos',
                                 'registrado_por', 'registrado_en', 'anulado_por', 'anulado_en', 'motivo_anulacion',
                                 'capacidades']
        assert list(primera['contabilidad']) == ['estado', 'expediente_id', 'asiento', 'reverso', 'divergente',
                                                 'anulacion_pendiente', 'excepciones']
        assert [a['contabilidad']['estado'] for a in datos['aplicaciones']] == ['confirmado', 'con_excepcion']
        assert primera['registrado_por'] == f'cartera.{empresa.pk}.propietario'


# ---------------------------------------------------------------- permisos, licencia y empresa

class TestAcceso:

    @pytest.mark.parametrize('rol, ver, cobrar_, anular_', [
        (ROLE_OWNER, 200, 201, 200), (ROLE_ADMIN, 200, 201, 200), (ROLE_ACCOUNTANT, 200, 201, 200),
        (ROLE_READONLY, 200, 403, 403), (ROLE_SELLER, 403, 403, 403), (ROLE_CLIENT, 403, 403, 403)])
    def test_matriz_de_roles(self, client, empresa, cuentas, factura, rol, ver, cobrar_, anular_):
        aplicacion_id = acart.registrar(empresa, factura, '100.00', cuentas['bancos'])[0]['aplicacion']['id']
        entrar(client, empresa, rol)
        assert client.get(con_empresa(API, empresa)).status_code == ver
        assert client.get(con_empresa(f'{API}{factura.pk}/', empresa)).status_code == ver
        respuesta = cobrar(client, empresa, factura, cobro(cuentas))
        assert respuesta.status_code == cobrar_, respuesta.content
        if cobrar_ == 403:
            assert respuesta.json()['codigo'] == 'sin_permiso'
        anulada = enviar(client, f'{API}aplicaciones/{aplicacion_id}/anular/', empresa, {'motivo': 'Por rol.'})
        assert anulada.status_code == anular_, anulada.content
        if rol == ROLE_READONLY:
            datos = leer(client, API, empresa)
            assert datos['capacidades'] == {'cobrar': False, 'anular': False}
            assert not any(datos['cartera'][0]['capacidades'].values())

    def test_plan_vencido_solo_consulta(self, web, empresa, cuentas, factura):
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        assert leer(web, API, empresa)['capacidades'] == {'cobrar': False, 'anular': False}
        respuesta = cobrar(web, empresa, factura, cobro(cuentas))
        assert respuesta.status_code == 403 and respuesta.json()['codigo'] == 'plan'
        assert en(empresa, AplicacionAuxiliar.objects.count) == 0

    def test_cambio_de_empresa(self, web, empresa, otra, cuentas, factura):
        """La pestaña armada para otra empresa recibe 409 `empresa_cambiada` y no escribe nada; un documento de otra
        empresa no existe para esta."""
        respuesta = web.post(f'{API}{factura.pk}/aplicaciones/?empresa={otra.pk}',
                             json.dumps({'empresa': otra.pk, **cobro(cuentas)}), content_type='application/json')
        rechazo(respuesta, 409, 'empresa_cambiada')
        rechazo(web.get(f'{API}?empresa={otra.pk}'), 409, 'empresa_cambiada')
        sin_empresa = web.post(f'{API}{factura.pk}/aplicaciones/', json.dumps(cobro(cuentas)), content_type='application/json')
        rechazo(sin_empresa, 409, 'sin_empresa')
        assert en(empresa, AplicacionAuxiliar.objects.count) == 0
        de_otra = ac.plan_minimo(otra)
        ajena = ac.apertura_con_cartera(otra, de_otra)
        acart.registrar(otra, ajena['facturas'][0], '700.00', de_otra['bancos'])
        assert sorted(d['saldo'] for d in leer(web, API, empresa)['cartera']) == ['1000.00', '2000.00']
        assert en(otra, lambda: AplicacionAuxiliar.objects.count()) == 1
        assert en(otra, lambda: AplicacionAuxiliar.objects.filter(raiz_id=factura.pk).count()) == 0


# ---------------------------------------------------------------- capacidades y apertura

class TestCapacidades:

    def test_la_funcion_y_la_accion_de_la_apertura(self, web, empresa, cuentas, cartera, factura):
        funcion = leer(web, CAPACIDADES, empresa)['funciones']['cartera_inicial']
        assert (funcion['estado'], funcion['acciones'], funcion['avisos']) == (
            'disponible', {'ver': True, 'cobrar': True, 'anular': True}, [])
        assert leer(web, APERTURA, empresa)['capacidades']['cobrar'] is True
        cobrado(web, empresa, factura, cobro(cuentas, referencia='', cuenta_contrapartida_id=None))
        avisos = leer(web, CAPACIDADES, empresa)['funciones']['cartera_inicial']['avisos']
        assert [(a['codigo'], a['cantidad'], a['url']) for a in avisos] == [
            ('aplicaciones_sin_contabilizar', 1, '/contabilidad/apertura/cartera/'),
            ('aplicaciones_sin_respaldo', 1, '/contabilidad/apertura/cartera/')]

    def test_sin_apertura_confirmada_es_un_dato_por_completar(self, web, empresa, cuentas):
        ac.apertura_con_cartera(empresa, cuentas, confirmada=False)
        funcion = leer(web, CAPACIDADES, empresa)['funciones']['cartera_inicial']
        assert (funcion['estado'], [f['codigo'] for f in funcion['faltan']]) == ('datos_por_completar', ['apertura_sin_confirmar'])
        assert leer(web, APERTURA, empresa)['capacidades']['cobrar'] is False
