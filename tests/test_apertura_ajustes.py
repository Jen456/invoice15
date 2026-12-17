"""Parte E del bloque 2 (paquete P12 del recorrido contable): ajuste y su reverso, sustitución, reverso e impacto de la
apertura confirmada. La aceptación 9 de C6-A en sus tres caminos (sustitución con un cobro aplicado, ajuste con un mes
cerrado y un cobro, reverso con aplicaciones o ajustes), por las rutas y con los servicios, y lo que la rodea: el libro de
solo inserción (todo por reverso), los linajes de los auxiliares, el kardex, los expedientes divergentes, la trampa §2.7
(los auxiliares de la sustituida o de la reversada no quedan vigentes), T2 (el corte de una sustituta), los dependientes,
el respaldo de P14, los permisos y el cambio de empresa. Datos ficticios (DEMOSTRACIÓN, OTRA-DEMO)."""
from datetime import date
from decimal import Decimal

import pytest

from core.contabilidad import api, apertura_cambios, construccion, dependientes, inventario_inicial, reportes
from core.contabilidad import vistas_apertura_cambios
from core.contabilidad.models import (AjusteApertura, AplicacionAuxiliar, Apertura, Asiento, AuxiliarApertura,
                                      Contabilizacion, Cuenta, EventoApertura, InicioContable, LineaApertura, LineaAsiento,
                                      MovimientoManual, RespaldoApertura, SaldoCuentaMes, VinculoHistorico)
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog
from tests import ayudas_ajustes as aj
from tests import ayudas_auxiliares as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

API, CARTERA = aj.API, aj.CARTERA
en, enviar, leer, rechazo, errores = aj.en, aj.enviar, aj.leer, aj.rechazo, aj.errores
CLAVES_DEL_IMPACTO = ['apertura', 'aplicaciones', 'asientos_posteriores', 'primera_fecha', 'periodos_cerrados',
                      'ejercicio_del_corte_cerrado', 'ajustes_vigentes', 'ultimo_ajuste', 'movimientos_kardex',
                      'auxiliares_vigentes', 'vinculos_historicos', 'divergentes', 'dependientes', 'sustitucion_en_curso',
                      'puede_ajustar', 'puede_sustituir', 'puede_reversar', 'motivos']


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
def escena(empresa, cuentas):
    return aj.escena(empresa, cuentas)


@pytest.fixture
def apertura(escena):
    return escena['apertura']


@pytest.fixture
def factura(escena):
    return escena['facturas'][0]   # la de 2 000


@pytest.fixture
def web(client, empresa):
    aj.entrar(client, empresa)
    return client


def codigos(respuesta_o_lista):
    lista = respuesta_o_lista if isinstance(respuesta_o_lista, list) else respuesta_o_lista['motivos']
    return [m['codigo'] for m in lista]


def eventos(empresa, apertura, accion=None):
    return [(e.accion, e.de_estado, e.a_estado) for e in aa.eventos(empresa, apertura, accion)]


def validar(web, empresa, apertura):
    respuesta = enviar(web, f'{API}{apertura.pk}/validar/', empresa, {'version': aj.version(empresa, apertura)})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def bloqueos(web, empresa, apertura):
    return {b['codigo']: b for b in validar(web, empresa, apertura)['bloqueos']}


def libro(empresa):
    """(asientos, reversados, saldos por cuenta y mes) del libro: lo que no cambia por lo que no se contabiliza."""
    with company_context(empresa):
        return (Asiento.objects.count(), Asiento.objects.filter(reversado_por__isnull=False).count(),
                sorted(SaldoCuentaMes.objects.values_list('cuenta_id', 'anio', 'mes', 'debe', 'haber')))


# ---------------------------------------------------------------- interruptor y rutas

class TestInterruptor:

    def test_enciende_las_tres_acciones_con_sus_rutas(self, web, empresa, apertura):
        """Con las cinco rutas publicadas, la apertura confirmada anuncia sustituir, ajustar y reversar (P0 las dejaba
        apagadas: `construccion.acciones_sin_construir()` solo dejaba pasar `cobrar`)."""
        assert vistas_apertura_cambios.CONSTRUIDO == ('sustituir', 'ajustar', 'reversar')
        assert construccion.acciones_sin_construir() == frozenset()
        assert [r.name for r in vistas_apertura_cambios.RUTAS] == [
            'contabilidad_apertura_impacto', 'contabilidad_apertura_ajustes', 'contabilidad_apertura_ajuste_reversar',
            'contabilidad_apertura_sustituir', 'contabilidad_apertura_reversar']
        capacidades = leer(web, f'{API}{apertura.pk}/', empresa)['capacidades']
        assert {k: capacidades[k] for k in ('sustituir', 'ajustar', 'reversar', 'cobrar')} == dict.fromkeys(
            ('sustituir', 'ajustar', 'reversar', 'cobrar'), True)

    @pytest.mark.parametrize('rol, puede', [(ROLE_OWNER, True), (ROLE_ACCOUNTANT, True), (ROLE_READONLY, False)])
    def test_capacidades_por_rol(self, client, empresa, apertura, rol, puede):
        aj.entrar(client, empresa, rol)
        capacidades = leer(client, f'{API}{apertura.pk}/', empresa)['capacidades']
        assert [capacidades[k] for k in ('sustituir', 'ajustar', 'reversar')] == [puede] * 3

    def test_permisos_de_las_rutas(self, client, empresa, cuentas, apertura, factura):
        """Ver el impacto: `view_apertura` (también Consulta); ajustar, sustituir y reversar: `change_confirmacion_apertura`
        (Consulta y Vendedor, 403 `sin_permiso`; al Vendedor tampoco se le muestra el impacto). Nada se escribe."""
        antes = libro(empresa)
        aj.entrar(client, empresa, ROLE_READONLY)
        assert aj.impacto(client, empresa, apertura)['puede_ajustar'] is True   # los datos lo permiten; el rol, no
        for respuesta in (aj.ajustar(client, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura)),
                          aj.sustituir(client, empresa, apertura), aj.reversar(client, empresa, apertura),
                          aj.reversar_ajuste(client, empresa, 1)):
            rechazo(respuesta, 403, 'sin_permiso')
        aj.entrar(client, empresa, ROLE_SELLER)
        assert client.get(f'{API}{apertura.pk}/impacto/?empresa={empresa.pk}').status_code == 403
        assert libro(empresa) == antes
        assert en(empresa, lambda: (AjusteApertura.objects.count(), Apertura.objects.count())) == (0, 1)


# ---------------------------------------------------------------- impacto

class TestImpacto:

    def test_la_forma_de_una_apertura_sin_nada_colgado(self, web, empresa, apertura):
        datos = aj.impacto(web, empresa, apertura)
        assert list(datos) == CLAVES_DEL_IMPACTO
        assert datos['apertura'] == {'id': apertura.pk, 'estado': 'confirmada', 'version': aj.version(empresa, apertura),
                                     'fecha_corte': '2025-12-31', 'sustituye': None}
        assert (datos['aplicaciones'], datos['asientos_posteriores'], datos['primera_fecha'], datos['periodos_cerrados'],
                datos['ejercicio_del_corte_cerrado'], datos['ajustes_vigentes'], datos['ultimo_ajuste'],
                datos['movimientos_kardex'], datos['auxiliares_vigentes'], datos['vinculos_historicos'],
                datos['divergentes'], datos['dependientes'], datos['sustitucion_en_curso']) == (
            [], 0, None, [], False, 0, None, 0, 2, 0, [], [], None)
        assert (datos['puede_ajustar'], datos['puede_sustituir'], datos['puede_reversar'], datos['motivos']) == (
            True, True, True, [])

    def test_coincide_con_los_rechazos_del_reverso(self, web, empresa, cuentas, apertura, factura):
        """Un cobro y un ajuste: el impacto lo dice (y no deja reversar), y reversar responde lo mismo, en el orden de
        sus comprobaciones. Anulado el cobro y reversado el ajuste, la apertura se reversa."""
        aplicacion = aj.cobrar(empresa, factura, cuentas)
        hecho = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        datos = aj.impacto(web, empresa, apertura)
        sucesor = aj.de_la_raiz(empresa, apertura, factura.pk)
        assert datos['aplicaciones'] == [{'auxiliar_id': sucesor.pk, 'raiz_id': factura.pk, 'numero': factura.documento_numero,
                                          'aplicado': '500.00'}]
        assert (datos['ajustes_vigentes'], datos['ultimo_ajuste']['id'], datos['asientos_posteriores'],
                datos['primera_fecha']) == (1, hecho['ajuste']['id'], 2, '2026-01-15')
        assert codigos(datos) == ['auxiliar_con_aplicaciones', 'apertura_con_ajustes']
        assert (datos['puede_ajustar'], datos['puede_sustituir'], datos['puede_reversar']) == (True, True, False)
        rechazo(aj.reversar(web, empresa, apertura), 409, 'auxiliar_con_aplicaciones')
        aa.enviar(web, f'{CARTERA}aplicaciones/{aplicacion}/anular/', empresa, {'motivo': 'Se registró por error.'})
        assert codigos(aj.impacto(web, empresa, apertura)) == ['apertura_con_ajustes']
        rechazo(aj.reversar(web, empresa, apertura), 409, 'apertura_con_ajustes')
        assert aj.reversar_ajuste(web, empresa, hecho['ajuste']['id']).status_code == 200
        assert aj.impacto(web, empresa, apertura)['puede_reversar'] is True
        assert aj.reversar(web, empresa, apertura).status_code == 200

    def test_otra_empresa_y_cambio_de_empresa(self, client, empresa, otra, apertura):
        """El impacto de una apertura de otra empresa es 404 (no existe para quien pregunta); una pestaña que se preparó
        para otra empresa, 409 `empresa_cambiada`."""
        ac.plan_minimo(otra)
        aj.entrar(client, otra, nombre='ajustes.otra.propietario')
        rechazo(client.get(f'{API}{apertura.pk}/impacto/?empresa={otra.pk}'), 404, 'no_existe')
        rechazo(client.get(f'{API}{apertura.pk}/impacto/?empresa={empresa.pk}'), 409, 'empresa_cambiada')
        rechazo(aj.sustituir(client, otra, apertura), 404, 'no_existe')
        rechazo(aj.reversar(client, otra, apertura, version=1), 404, 'no_existe')
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura.pk).estado) == 'confirmada'


# ---------------------------------------------------------------- ajuste

class TestAjuste:

    def test_con_un_mes_cerrado_y_un_cobro_aplicado(self, web, empresa, cuentas, apertura, factura):
        """Aceptación 9, ajuste: enero cerrado, un cobro de 500 y el ajuste del documento de 2 000 a 1 800 fechado en
        febrero. El asiento inicial y enero no cambian, el sucesor conserva el cobro (saldo 1 300) y el mayor de Clientes
        iguala al detalle."""
        aplicacion = aj.cobrar(empresa, factura, cuentas)
        aj.periodo_cerrado(empresa, 2026, 1)
        with company_context(empresa):
            inicial = Asiento.objects.get(pk=apertura.asiento_id)
            enero = sorted(SaldoCuentaMes.objects.filter(anio__in=(2025, 2026), mes__in=(12, 1)).values_list(
                'cuenta_id', 'anio', 'mes', 'debe', 'haber'))
        version = aj.version(empresa, apertura)
        respuesta = aj.ajustar(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['ajuste', 'apertura', 'auxiliares', 'conciliacion', 'divergentes', 'repetido']
        ajuste = datos['ajuste']
        assert (ajuste['numero'], ajuste['fecha'], ajuste['motivo'], ajuste['estado'], ajuste['asiento_reverso']) == (
            1, '2026-02-10', aj.MOTIVO, 'vigente', None)
        assert datos['apertura'] == {'id': apertura.pk, 'version': version + 1} and datos['repetido'] is False
        assert (datos['auxiliares']['creados'], datos['auxiliares']['anulados'], datos['auxiliares']['ids_anulados']) == (
            1, 1, [factura.pk])
        clientes = next(c for c in datos['conciliacion'] if c['cuenta']['id'] == cuentas['clientes'].pk)
        assert (clientes['importe'], clientes['ajustes'], clientes['detallado'], clientes['estado']) == (
            '3000.00', '-200.00', '2800.00', 'conciliada')
        with company_context(empresa):
            sucesor = AuxiliarApertura.objects.get(pk=datos['auxiliares']['ids_creados'][0])
            anterior = AuxiliarApertura.objects.get(pk=factura.pk)
            asiento = Asiento.objects.get(pk=ajuste['asiento']['id'])
            # el asiento inicial y enero, intactos; el ajuste, en febrero con su origen
            assert Asiento.objects.get(pk=inicial.pk).huella == inicial.huella and inicial.reversado_por_id is None
            assert sorted(SaldoCuentaMes.objects.filter(anio__in=(2025, 2026), mes__in=(12, 1)).values_list(
                'cuenta_id', 'anio', 'mes', 'debe', 'haber')) == enero
            assert (asiento.tipo, asiento.fecha, asiento.origen_tipo, asiento.origen_id, asiento.evento, asiento.motivo) == (
                'ajuste', date(2026, 2, 10), 'apertura', apertura.pk, 'ajuste-1', aj.MOTIVO)
            # el linaje: el anterior anulado por el ajuste, el sucesor con su raíz y los datos del documento
            assert (anterior.estado, anterior.anulado_por_ajuste_id) == ('anulado', ajuste['id'])
            assert (sucesor.antecesor_id, sucesor.raiz_id, sucesor.ajuste_id, sucesor.saldo_inicial, sucesor.documento_numero,
                    sucesor.tercero_identificacion, sucesor.linea_id) == (
                factura.pk, factura.pk, ajuste['id'], Decimal('1800.00'), factura.documento_numero,
                factura.tercero_identificacion, factura.linea_id)
            assert AplicacionAuxiliar.objects.get(pk=aplicacion).raiz_id == factura.pk
            assert apertura_cambios.ajustes_por_cuenta(Apertura.objects.get(pk=apertura.pk)) == {
                cuentas['clientes'].pk: Decimal('-200.00'), cuentas['resultados'].pk: Decimal('-200.00')}
        documento = leer(web, f'{CARTERA}{factura.pk}/', empresa)['auxiliar']
        assert (documento['id'], documento['saldo_inicial'], documento['aplicado'], documento['saldo']) == (
            sucesor.pk, '1800.00', '500.00', '1300.00')
        # El mayor de Clientes (3 000 − 500 − 200) es el detalle vigente menos lo aplicado (1 800 + 1 000 − 500).
        assert aj.saldo_contable(empresa, cuentas['clientes']) == Decimal('2300.00')
        assert eventos(empresa, apertura, 'ajustada') == [('ajustada', '', '')]
        assert AuditLog.objects.filter(company=empresa, action='apertura_ajustada').count() == 1

    def test_a_menos_de_lo_aplicado_no_se_escribe_nada(self, web, empresa, cuentas, apertura, factura):
        aj.cobrar(empresa, factura, cuentas)
        antes = libro(empresa)
        rechazado = rechazo(aj.ajustar(web, empresa, apertura, aj.cuerpo_de_ajuste(
            empresa, apertura, cuentas, factura, saldo='300.00', diferencia='1700.00')), 409, 'auxiliar_con_aplicaciones')
        assert rechazado['documentos'] == [{'auxiliar_id': factura.pk, 'raiz_id': factura.pk,
                                            'numero': factura.documento_numero, 'aplicado': '500.00',
                                            'saldo_nuevo': '300.00'}]
        assert libro(empresa) == antes
        assert en(empresa, lambda: (AjusteApertura.objects.count(), AuxiliarApertura.objects.get(pk=factura.pk).estado)) == (
            0, 'vigente')
        # anular un documento con cobros, sin sucesor, tampoco
        datos = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, saldo='0', diferencia='2000.00')
        datos['auxiliares'] = {'anular': [factura.pk]}
        rechazo(aj.ajustar(web, empresa, apertura, datos), 409, 'auxiliar_con_aplicaciones')
        assert libro(empresa) == antes

    def test_periodo_cerrado_y_anterior_al_corte(self, web, empresa, cuentas, apertura, factura):
        aj.periodo_cerrado(empresa, 2026, 1)
        antes = libro(empresa)
        rechazo(aj.ajustar(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura,
                                                                         fecha='2026-01-20')), 409, 'periodo_cerrado')
        rechazo(aj.ajustar(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura,
                                                                         fecha='2025-12-31')), 409, 'anterior_al_corte')
        # Antes que la validación: un conflicto de la fecha se responde aunque las líneas estén mal.
        datos = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, fecha='2026-01-20')
        datos['lineas'] = 'mal'
        rechazo(aj.ajustar(web, empresa, apertura, datos), 409, 'periodo_cerrado')
        assert libro(empresa) == antes

    def test_doble_envio_es_repetido(self, web, empresa, cuentas, apertura, factura):
        datos = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura)
        primero = aj.ajustada(web, empresa, apertura, datos)
        segundo = aj.ajustar(web, empresa, apertura, datos)   # la misma clave y la versión que se leyó
        assert segundo.status_code == 200, segundo.content
        assert segundo.json()['repetido'] is True and segundo.json()['ajuste'] == primero['ajuste']
        assert en(empresa, lambda: (AjusteApertura.objects.count(), Asiento.objects.filter(tipo='ajuste').count())) == (1, 1)
        otro = {**datos, 'motivo': 'Otro motivo para el mismo envío.'}
        rechazo(aj.ajustar(web, empresa, apertura, otro), 409, 'clave_usada')

    def test_conciliacion_de_las_lineas_tocadas(self, web, empresa, cuentas, apertura, factura):
        """A ≤ I + J: bajar Clientes sin tocar su detalle es `auxiliar_no_concilia`; subirlo deja incompleta una línea
        que estaba conciliada, que hay que aceptar (el conjunto exacto)."""
        baja = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura)
        del baja['auxiliares']
        rechazado = rechazo(aj.ajustar(web, empresa, apertura, baja), 409, 'auxiliar_no_concilia')
        linea = ac.linea_de(empresa, apertura, cuentas['clientes'])
        assert (rechazado['linea_id'], rechazado['importe'], rechazado['ajustes'], rechazado['detallado']) == (
            linea.pk, '3000.00', '-200.00', '3000.00')
        sube = {**baja, 'clave': ac.clave('ajuste'), 'lineas': [
            {'cuenta_id': cuentas['clientes'].pk, 'debe': '500.00'}, {'cuenta_id': cuentas['capital'].pk, 'haber': '500.00'}]}
        assert rechazo(aj.ajustar(web, empresa, apertura, sube), 409, 'auxiliar_incompleto')['lineas'] == [linea.pk]
        sobran = rechazo(aj.ajustar(web, empresa, apertura, {**sube, 'clave': ac.clave('ajuste'),
                                                             'incompletos_aceptados': [linea.pk, 999999]}),
                         409, 'auxiliar_incompleto')
        assert (sobran['lineas'], sobran['sobran']) == ([], [999999])
        hecho = aj.ajustada(web, empresa, apertura, {**sube, 'clave': ac.clave('ajuste'), 'incompletos_aceptados': [linea.pk]})
        assert hecho['ajuste']['incompletos_aceptados'] == [linea.pk]
        clientes = next(c for c in hecho['conciliacion'] if c['linea_id'] == linea.pk)
        assert (clientes['ajustes'], clientes['detallado'], clientes['estado']) == ('500.00', '3000.00', 'incompleto')

    def test_validacion_por_posicion(self, web, empresa, cuentas, apertura, factura):
        def con(**cambios):
            return {**aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura), **cambios}
        assert set(errores(aj.ajustar(web, empresa, apertura, con(motivo='', fecha='31/02/2026', lineas=[{}])))) == {
            'motivo', 'fecha', 'lineas'}
        fuera = con(lineas=[{'cuenta_id': cuentas['caja'].pk, 'debe': '200.00'},
                            {'cuenta_id': cuentas['gastos_generales'].pk, 'haber': '200.00'}])
        assert errores(aj.ajustar(web, empresa, apertura, fuera)) == {'lineas': [apertura_cambios.TEXTOS['sin_cuenta_de_la_apertura']]}
        malas = con(lineas=[{'cuenta_id': 'x', 'debe': '-1'}, {'cuenta_id': cuentas['clientes'].pk, 'haber': '200.00'}])
        assert set(errores(aj.ajustar(web, empresa, apertura, malas))) == {'lineas.0.cuenta_id', 'lineas.0.debe'}
        descuadrado = con(lineas=[{'cuenta_id': cuentas['resultados'].pk, 'debe': '150.00'},
                                  {'cuenta_id': cuentas['clientes'].pk, 'haber': '200.00'}])
        rechazo(aj.ajustar(web, empresa, apertura, descuadrado), 400, 'asiento_descuadrado')
        de_grupo = con(lineas=[{'cuenta_id': cuentas['patrimonio'].pk, 'debe': '200.00'},
                               {'cuenta_id': cuentas['clientes'].pk, 'haber': '200.00'}])
        assert 'lineas.0.cuenta_id' in rechazo(aj.ajustar(web, empresa, apertura, de_grupo), 400, 'cuenta_de_grupo')['errores']
        vinculo = con(auxiliares={'agregar': [{'sucede_a': factura.pk, 'saldo_inicial': '1800.00', 'cxc_id': 5}],
                                  'anular': ['x', factura.pk, factura.pk]})
        assert set(errores(aj.ajustar(web, empresa, apertura, vinculo))) == {
            'auxiliares.agregar.0.cxc_id', 'auxiliares.anular.0', 'auxiliares.anular.2'}
        ajeno = con(auxiliares={'agregar': [{'sucede_a': factura.pk, 'saldo_inicial': 'mil'}]})
        assert 'auxiliares.agregar.0.saldo_inicial' in errores(aj.ajustar(web, empresa, apertura, ajeno))
        assert en(empresa, lambda: AjusteApertura.objects.count()) == 0

    def test_estado_version_y_sin_saldos(self, web, empresa, cuentas, apertura, factura):
        rechazo(aj.ajustar(web, empresa, apertura, {**aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura),
                                                    'version': 1}), 409, 'version')
        borrador = aj.sustituida(web, empresa, apertura)
        estado = rechazo(aj.ajustar(web, empresa, borrador, aj.cuerpo_de_ajuste(empresa, borrador, cuentas, factura)),
                         409, 'estado')
        assert (estado['estado'], estado['permitidos']) == ('borrador', ['confirmada'])

    def test_sin_saldos_no_tiene_asiento_que_ajustar(self, client, otra):
        cuentas = ac.plan_minimo(otra)
        vacia = ac.apertura_en_revision(otra, [], sin_saldos=True, fuente='inicio_actividades',
                                        fuente_detalle='La empresa empieza sus actividades en 2026.')
        vacia, _ = ac.confirmar(otra, vacia)
        aj.entrar(client, otra, nombre='ajustes.otra.sin-saldos')
        datos = aj.impacto(client, otra, vacia)
        assert (datos['puede_ajustar'], codigos(datos)) == (False, ['sin_asiento'])
        rechazo(aj.ajustar(client, otra, vacia, {'version': aj.version(otra, vacia), 'clave': ac.clave('ajuste'),
                                                 'motivo': 'Prueba', 'fecha': '2026-02-10', 'lineas': [
            {'cuenta_id': cuentas['caja'].pk, 'debe': '1.00'}, {'cuenta_id': cuentas['capital'].pk, 'haber': '1.00'}]}),
            409, 'sin_asiento')

    def test_el_diario_no_reversa_un_ajuste(self, web, empresa, cuentas, apertura, factura):
        hecho = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        respuesta = enviar(web, f'/contabilidad/api/diario/{hecho["ajuste"]["asiento"]["id"]}/reversar/', empresa,
                           {'clave': ac.clave('diario'), 'motivo': 'Desde el diario.'})
        rechazo(respuesta, 409, 'no_reversable')

    def test_un_documento_nuevo_y_otro_anulado(self, web, empresa, cuentas, escena, apertura, factura):
        """Agregar un documento olvidado (sin `sucede_a`) y anular otro sin cobros en el mismo ajuste."""
        segunda = escena['facturas'][1]   # la de 1 000
        linea = ac.linea_de(empresa, apertura, cuentas['clientes'])
        datos = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, diferencia='500.00')
        datos['lineas'] = [{'cuenta_id': cuentas['clientes'].pk, 'debe': '500.00'},
                           {'cuenta_id': cuentas['resultados'].pk, 'haber': '500.00'}]
        datos['auxiliares'] = {'agregar': [{**aa.documento('1500.00', numero='001-001-000000777'), 'linea_id': linea.pk}],
                               'anular': [segunda.pk]}
        hecho = aj.ajustada(web, empresa, apertura, datos)
        assert (hecho['auxiliares']['creados'], hecho['auxiliares']['ids_anulados']) == (1, [segunda.pk])
        with company_context(empresa):
            nuevo = AuxiliarApertura.objects.get(pk=hecho['auxiliares']['ids_creados'][0])
            assert (nuevo.antecesor_id, nuevo.raiz_id, nuevo.saldo_inicial) == (None, None, Decimal('1500.00'))
            assert AuxiliarApertura.objects.get(pk=segunda.pk).anulado_por_ajuste_id == hecho['ajuste']['id']
        clientes = next(c for c in hecho['conciliacion'] if c['linea_id'] == linea.pk)
        assert (clientes['ajustes'], clientes['detallado'], clientes['estado']) == ('500.00', '3500.00', 'conciliada')


# ---------------------------------------------------------------- reverso de un ajuste

class TestReversoDeAjuste:

    def test_restituye_con_filas_nuevas(self, web, empresa, cuentas, apertura, factura):
        aj.cobrar(empresa, factura, cuentas)
        hecho = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        sucesor_id = hecho['auxiliares']['ids_creados'][0]
        respuesta = aj.reversar_ajuste(web, empresa, hecho['ajuste']['id'])
        assert respuesta.status_code == 200, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['ajuste', 'apertura', 'auxiliares', 'conciliacion', 'divergentes', 'repetido']
        assert (datos['ajuste']['estado'], datos['auxiliares']['anulados'], datos['auxiliares']['restituidos']) == (
            'reversado', 1, 1)
        with company_context(empresa):
            restituido = AuxiliarApertura.objects.get(pk=datos['auxiliares']['ids_restituidos'][0])
            # nunca se reactiva una fila: el original y el sucesor siguen anulados; el restituido es nuevo
            assert [AuxiliarApertura.objects.get(pk=i).estado for i in (factura.pk, sucesor_id)] == ['anulado', 'anulado']
            assert (restituido.estado, restituido.antecesor_id, restituido.raiz_id, restituido.saldo_inicial,
                    restituido.ajuste_id) == ('vigente', sucesor_id, factura.pk, Decimal('2000.00'), None)
            ajuste = AjusteApertura.objects.get(pk=hecho['ajuste']['id'])
            reverso = Asiento.objects.get(pk=ajuste.asiento_reverso_id)
            assert (reverso.tipo, reverso.reversa_de_id, reverso.fecha) == ('reverso', ajuste.asiento_id, date(2026, 2, 10))
            assert apertura_cambios.ajustes_por_cuenta(Apertura.objects.get(pk=apertura.pk)) == {}
        documento = leer(web, f'{CARTERA}{factura.pk}/', empresa)['auxiliar']
        assert (documento['id'], documento['saldo']) == (restituido.pk, '1500.00')
        assert aj.saldo_contable(empresa, cuentas['clientes']) == Decimal('2500.00')
        assert eventos(empresa, apertura, 'ajuste_reversado') == [('ajuste_reversado', '', '')]
        assert AuditLog.objects.filter(company=empresa, action='apertura_ajuste_reversado').count() == 1

    def test_solo_el_ultimo_y_el_repetido(self, web, empresa, cuentas, apertura, factura):
        primero = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        sucesor = primero['auxiliares']['ids_creados'][0]
        segundo = aj.ajustada(web, empresa, apertura, {
            **aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, saldo='1700.00', diferencia='100.00'),
            'auxiliares': {'agregar': [{'sucede_a': sucesor, 'saldo_inicial': '1700.00'}]}})
        assert segundo['ajuste']['numero'] == 2
        fuera = rechazo(aj.reversar_ajuste(web, empresa, primero['ajuste']['id']), 409, 'ajuste_fuera_de_orden')
        assert fuera['ultimo']['id'] == segundo['ajuste']['id']
        clave = ac.clave('reverso-ajuste')
        assert aj.reversar_ajuste(web, empresa, segundo['ajuste']['id'], clave=clave).status_code == 200
        repetido = aj.reversar_ajuste(web, empresa, segundo['ajuste']['id'], clave=clave)
        assert repetido.status_code == 200 and repetido.json()['repetido'] is True
        ya = rechazo(aj.reversar_ajuste(web, empresa, segundo['ajuste']['id']), 409, 'estado')
        assert ya['estado'] == 'reversado'
        assert aj.reversar_ajuste(web, empresa, primero['ajuste']['id']).status_code == 200
        assert aj.de_la_raiz(empresa, apertura, factura.pk).saldo_inicial == Decimal('2000.00')
        assert en(empresa, lambda: Asiento.objects.filter(tipo='reverso').count()) == 2

    def test_con_su_periodo_cerrado_pide_otra_fecha(self, web, empresa, cuentas, apertura, factura):
        hecho = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        aj.periodo_cerrado(empresa, 2026, 2)
        rechazo(aj.reversar_ajuste(web, empresa, hecho['ajuste']['id']), 409, 'periodo_cerrado')
        respuesta = aj.reversar_ajuste(web, empresa, hecho['ajuste']['id'], fecha='2026-03-05')
        assert respuesta.status_code == 200, respuesta.content
        assert en(empresa, lambda: Asiento.objects.get(pk=respuesta.json()['ajuste']['asiento_reverso']['id']).fecha) == date(
            2026, 3, 5)

    def test_un_cobro_que_ya_consumio_el_saldo_nuevo_lo_impide(self, web, empresa, cuentas, apertura, factura):
        """Un ajuste que sube el documento (2 000 → 2 500) y un cobro de 2 200 después: reversarlo dejaría el documento en
        2 000 con 2 200 aplicados."""
        datos = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, saldo='2500.00')
        datos['lineas'] = [{'cuenta_id': cuentas['clientes'].pk, 'debe': '500.00'},
                           {'cuenta_id': cuentas['resultados'].pk, 'haber': '500.00'}]
        hecho = aj.ajustada(web, empresa, apertura, datos)
        aj.cobrar(empresa, aj.de_la_raiz(empresa, apertura, factura.pk), cuentas, importe='2200.00')
        rechazado = rechazo(aj.reversar_ajuste(web, empresa, hecho['ajuste']['id']), 409, 'auxiliar_con_aplicaciones')
        assert (rechazado['documentos'][0]['aplicado'], rechazado['documentos'][0]['saldo_nuevo']) == ('2200.00', '2000.00')
        assert en(empresa, lambda: AjusteApertura.objects.get(pk=hecho['ajuste']['id']).estado) == 'vigente'


# ---------------------------------------------------------------- sustitución

class TestSustitucion:

    def test_copia_y_la_vigente_sigue_vigente(self, web, empresa, cuentas, escena, apertura, factura):
        respuesta = aj.sustituir(web, empresa, apertura)
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['apertura', 'vigente', 'copiado', 'repetido']
        assert (datos['apertura']['estado'], datos['apertura']['sustituye'], datos['apertura']['fecha_corte'],
                datos['vigente']['id'], datos['copiado'], datos['repetido']) == (
            'borrador', apertura.pk, '2025-12-31', apertura.pk,
            {'lineas': 6, 'auxiliares': 2, 'partidas': 0, 'respaldos': 0}, False)
        nueva = aj.releer(empresa, datos['apertura']['id'])
        with company_context(empresa):
            copias = list(AuxiliarApertura.objects.filter(apertura=nueva).order_by('id'))
            assert [(c.antecesor_id, c.raiz_id, c.saldo_inicial, c.estado) for c in copias] == [
                (f.pk, f.pk, f.saldo_inicial, 'vigente') for f in escena['facturas']]
            assert all(c.linea.apertura_id == nueva.pk and c.cuenta_id == cuentas['clientes'].pk for c in copias)
            assert [(l.cuenta_id, l.debe, l.haber) for l in LineaApertura.objects.filter(apertura=nueva).order_by('orden')] == [
                (l.cuenta_id, l.debe, l.haber) for l in LineaApertura.objects.filter(apertura=apertura).order_by('orden')]
            assert Apertura.objects.get(pk=apertura.pk).estado == 'confirmada'
        assert eventos(empresa, nueva, 'creada') == [('creada', '', 'borrador')]
        assert eventos(empresa, apertura, 'sustitucion_iniciada') == [('sustitucion_iniciada', '', '')]
        # La vigente se sigue cobrando mientras se prepara la sustituta; el impacto dice que hay una en curso.
        aj.cobrar(empresa, factura, cuentas)
        en_curso = aj.impacto(web, empresa, apertura)
        assert en_curso['sustitucion_en_curso']['id'] == nueva.pk
        assert (en_curso['puede_ajustar'], en_curso['puede_sustituir'], en_curso['puede_reversar']) == (False, False, False)
        # Otra sustitución, 409 `apertura_existente`; la misma (la misma clave), repetida.
        rechazo(aj.sustituir(web, empresa, apertura), 409, 'apertura_existente')
        rechazo(aj.sustituir(web, empresa, nueva), 409, 'estado')
        clave = ac.clave('sustituir')
        en(empresa, lambda: Apertura.objects.filter(pk=nueva.pk).update(clave=clave))
        rechazo(aj.sustituir(web, empresa, apertura, clave=clave, motivo='Otro motivo.'), 409, 'clave_usada')

    def test_con_una_sustituta_en_curso_la_vigente_no_se_ajusta(self, web, empresa, cuentas, apertura, factura):
        """Las copias de la sustituta son los sucesores vivos de los auxiliares de la vigente: un ajuste de la vigente (o
        el reverso de uno) daría al mismo auxiliar un segundo sucesor vigente. 409 `sustitucion_en_curso`, sin escribir."""
        hecho = aj.ajustada(web, empresa, apertura, aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura))
        nueva = aj.sustituida(web, empresa, apertura)
        sucesor = aj.de_la_raiz(empresa, apertura, factura.pk)
        antes = libro(empresa)
        otro = aj.cuerpo_de_ajuste(empresa, apertura, cuentas, factura, saldo='1700.00', diferencia='100.00')
        otro['auxiliares'] = {'agregar': [{'sucede_a': sucesor.pk, 'saldo_inicial': '1700.00'}]}
        en_curso = rechazo(aj.ajustar(web, empresa, apertura, otro), 409, 'sustitucion_en_curso')
        assert en_curso['sustituta'] == {'id': nueva.pk, 'estado': 'borrador'}
        rechazo(aj.reversar_ajuste(web, empresa, hecho['ajuste']['id']), 409, 'sustitucion_en_curso')
        assert libro(empresa) == antes
        assert en(empresa, lambda: AjusteApertura.objects.get(pk=hecho['ajuste']['id']).estado) == 'vigente'

    def test_la_misma_clave_es_repetida(self, web, empresa, apertura):
        clave = ac.clave('sustituir')
        primera = aj.sustituir(web, empresa, apertura, clave=clave)
        segunda = aj.sustituir(web, empresa, apertura, clave=clave)
        assert (primera.status_code, segunda.status_code) == (201, 200)
        assert segunda.json()['repetido'] is True and segunda.json()['apertura']['id'] == primera.json()['apertura']['id']
        assert segunda.json()['copiado'] == primera.json()['copiado']
        assert en(empresa, lambda: Apertura.objects.count()) == 2

    def test_solo_cambia_el_corte(self, web, empresa, apertura):
        malos = errores(aj.sustituir(web, empresa, apertura, cambios={'modalidad': 'historial', 'historial_hasta': '2026-06-30',
                                                                     'fecha_corte': '2030-01-01'}))
        assert set(malos) == {'cambios.modalidad', 'cambios.historial_hasta', 'cambios.fecha_corte'}
        assert errores(aj.sustituir(web, empresa, apertura, cambios=[1])) == {'cambios': [apertura_cambios.TEXTOS['cambios']]}
        assert en(empresa, lambda: Apertura.objects.count()) == 1

    def test_aceptacion_9_reemplazar_2000_por_1800_conserva_el_cobro(self, web, empresa, cuentas, escena, apertura, factura):
        """En el borrador se reemplaza el documento de 2 000 por 1 800 (hereda el linaje por su clave natural): se
        confirma, el cobro sigue y el saldo es 1 300. El asiento de la sustituida queda en el libro con su reverso, en su
        corte; sus auxiliares, anulados (trampa §2.7); la configuración no cambia (mismo corte)."""
        aplicacion = aj.cobrar(empresa, factura, cuentas)
        segunda = escena['facturas'][1]
        nueva = aj.sustituida(web, empresa, apertura)
        aj.mapear(empresa, nueva, [(cuentas['bancos'], '5000.00', None), (cuentas['clientes'], '2800.00', None),
                                   (cuentas['inventario'], '2000.00', None), (cuentas['proveedores'], None, '2500.00'),
                                   (cuentas['capital'], None, '6500.00'), (cuentas['resultados'], None, '800.00')])
        aj.reemplazar(web, empresa, nueva, cuentas['clientes'], [aj.forma(factura, '1800.00'), aj.forma(segunda)])
        assert aj.de_la_raiz(empresa, nueva, factura.pk).saldo_inicial == Decimal('1800.00')
        inicio_antes = en(empresa, lambda: InicioContable.objects.get().version)
        confirmada = aj.confirmar_sustituta(empresa, nueva)
        assert confirmada.estado == 'confirmada'
        with company_context(empresa):
            anterior = Apertura.objects.get(pk=apertura.pk)
            reverso = Asiento.objects.get(pk=anterior.asiento_reverso_id)
            assert (anterior.estado, anterior.motivo.startswith(f'Sustituida por la apertura {nueva.pk}')) == ('sustituida', True)
            assert (reverso.reversa_de_id, reverso.fecha, Asiento.objects.get(pk=apertura.asiento_id).reversado_por_id) == (
                apertura.asiento_id, date(2025, 12, 31), reverso.pk)
            assert not AuxiliarApertura.objects.filter(apertura=apertura, estado='vigente').exists()
            assert AplicacionAuxiliar.objects.get(pk=aplicacion).estado == 'vigente'
            assert InicioContable.objects.get().version == inicio_antes   # el mismo corte: la configuración no cambia
            evento = EventoApertura.objects.get(apertura=confirmada, accion='confirmada')
            assert (evento.detalle['sustitucion']['sustituida'], evento.detalle['sustitucion']['auxiliares_anulados'],
                    evento.detalle['sustitucion']['divergentes']) == (apertura.pk, 2, [])
        documento = leer(web, f'{CARTERA}{factura.pk}/', empresa)
        assert (documento['apertura']['id'], documento['auxiliar']['saldo_inicial'], documento['auxiliar']['aplicado'],
                documento['auxiliar']['saldo']) == (nueva.pk, '1800.00', '500.00', '1300.00')
        totales = leer(web, CARTERA, empresa)['totales']
        assert (totales['saldo_inicial'], totales['aplicado'], totales['saldo']) == ('2800.00', '500.00', '2300.00')
        # El libro: la apertura sustituida y su reverso se anulan entre sí; queda la nueva y el cobro.
        assert aj.saldo_contable(empresa, cuentas['clientes']) == Decimal('2300.00')
        assert eventos(empresa, apertura, 'sustituida') == [('sustituida', 'confirmada', 'sustituida')]
        assert AuditLog.objects.filter(company=empresa, action='apertura_sustituida').count() == 1

    @pytest.mark.parametrize('detalle, nuevo', [('300', '300.00'), ('sin', None)])
    def test_sin_sucesor_suficiente_no_se_envia(self, web, empresa, cuentas, escena, apertura, factura, detalle, nuevo):
        """A 300 (menos de lo aplicado) o sin el documento: validar lo dice y enviar lo impide."""
        aj.cobrar(empresa, factura, cuentas)
        nueva = aj.sustituida(web, empresa, apertura)
        documentos = [aj.forma(escena['facturas'][1])] + ([aj.forma(factura, '300.00')] if detalle == '300' else [])
        aj.reemplazar(web, empresa, nueva, cuentas['clientes'], documentos)
        bloqueo = bloqueos(web, empresa, nueva)['auxiliar_con_aplicaciones']
        assert [(d['auxiliar_id'], d['aplicado'], d['saldo_nuevo']) for d in bloqueo['documentos']] == [
            (factura.pk, '500.00', nuevo)]
        respuesta = enviar(web, f'{API}{nueva.pk}/enviar/', empresa, {'version': aj.version(empresa, nueva)})
        rechazo(respuesta, 409, 'auxiliar_con_aplicaciones')

    def test_un_cobro_en_la_revision_impide_confirmar(self, web, empresa, cuentas, escena, apertura, factura):
        """Con la sustituta en revisión la vigente se sigue cobrando: un cobro que deja lo aplicado por encima del sucesor
        impide confirmar (409 `auxiliar_con_aplicaciones`), y no cambia nada."""
        aj.cobrar(empresa, factura, cuentas)
        nueva = aj.sustituida(web, empresa, apertura)
        aj.reemplazar(web, empresa, nueva, cuentas['clientes'], [aj.forma(factura, '600.00'), aj.forma(escena['facturas'][1])])
        aa.enviar_a_revision(empresa, nueva)
        aj.cobrar(empresa, factura, cuentas, importe='300.00')
        antes = libro(empresa)
        with pytest.raises(api.ErrorApi) as error:
            ac.confirmar(empresa, nueva)
        assert error.value.codigo == 'auxiliar_con_aplicaciones'
        assert libro(empresa)[:2] == antes[:2]
        assert [aj.releer(empresa, a).estado for a in (apertura, nueva)] == ['confirmada', 'en_revision']

    def test_sustituir_descartar_y_sustituir_otra_vez(self, web, empresa, cuentas, escena, apertura, factura):
        """Sustituir → descartar → sustituir otra vez → cambiar 2 000 por 1 800 → confirmar, sin choque de las UNIQUE (la
        sustituta descartada anuló sus copias y liberó su lugar)."""
        aj.cobrar(empresa, factura, cuentas)
        primera = aj.sustituida(web, empresa, apertura)
        descartada = enviar(web, f'{API}{primera.pk}/descartar/', empresa,
                            {'version': aj.version(empresa, primera), 'motivo': 'Empiezo de nuevo.'})
        assert descartada.status_code == 200, descartada.content
        segunda = aj.sustituida(web, empresa, apertura)
        aj.reemplazar(web, empresa, segunda, cuentas['clientes'], [aj.forma(factura, '1800.00'), aj.forma(escena['facturas'][1])])
        assert aj.confirmar_sustituta(empresa, segunda).estado == 'confirmada'
        assert leer(web, f'{CARTERA}{factura.pk}/', empresa)['auxiliar']['saldo'] == '1300.00'
        assert [aj.releer(empresa, a).estado for a in (apertura, primera, segunda)] == ['sustituida', 'descartada', 'confirmada']

    def test_cambio_de_cuenta_deja_el_cobro_divergente_y_se_recontabiliza(self, web, empresa, cuentas, escena, apertura,
                                                                         factura):
        """La sustituta lleva la factura de 2 000 a «Clientes relacionados»: el expediente del cobro queda divergente
        (`cuenta_de_apertura_cambiada`), sale en el impacto y recontabilizar deja el reverso y un asiento nuevo en la
        cuenta nueva, con el saldo del sucesor y los totales de la cartera."""
        aplicacion = aj.cobrar(empresa, factura, cuentas)
        relacionados = aj.relacionados(empresa, cuentas)
        nueva = aj.sustituida(web, empresa, apertura)
        aj.mapear(empresa, nueva, [(cuentas['bancos'], '5000.00', None), (cuentas['clientes'], '1000.00', None),
                                   (relacionados, '2000.00', None), (cuentas['inventario'], '2000.00', None),
                                   (cuentas['proveedores'], None, '2500.00'), (cuentas['capital'], None, '6500.00'),
                                   (cuentas['resultados'], None, '1000.00')])
        aj.reemplazar(web, empresa, nueva, cuentas['clientes'], [aj.forma(escena['facturas'][1])])
        aj.agregar(web, empresa, nueva, relacionados, [aj.forma(factura)])
        aj.confirmar_sustituta(empresa, nueva)
        expediente = en(empresa, lambda: Contabilizacion.objects.get(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion))
        assert (expediente.divergente, [x['codigo'] for x in expediente.excepciones]) == (True, ['cuenta_de_apertura_cambiada'])
        divergentes = aj.impacto(web, empresa, nueva)['divergentes']
        assert [(d['expediente'], d['aplicacion'], d['cuenta_anterior']['codigo'], d['cuenta_nueva']['codigo'], d['marcado'])
                for d in divergentes] == [(expediente.pk, aplicacion, '1.1.03', '1.1.06', True)]
        cartera = leer(web, CARTERA, empresa)
        respuesta = enviar(web, f'{CARTERA}aplicaciones/{aplicacion}/recontabilizar/', empresa,
                           {'clave': ac.clave('recontabilizar'), 'motivo': 'La sustituta movió la factura.'})
        assert respuesta.status_code == 200, respuesta.content
        hecho = respuesta.json()
        sucesor = aj.de_la_raiz(empresa, nueva, factura.pk)
        assert hecho['auxiliar'] == {'id': sucesor.pk, 'saldo_inicial': '2000.00', 'aplicado': '500.00', 'saldo': '1500.00'}
        assert hecho['cartera'] == {'tipo': 'cliente', **{k: cartera['totales'][k] for k in ('saldo_inicial', 'aplicado', 'saldo')}}
        with company_context(empresa):
            nuevas = list(LineaAsiento.objects.filter(asiento_id=hecho['asiento']['id']).values_list('cuenta__codigo', 'debe',
                                                                                                   'haber'))
        assert nuevas == [('1.1.02', Decimal('500.00'), Decimal('0.00')), ('1.1.06', Decimal('0.00'), Decimal('500.00'))]
        por_la_raiz = leer(web, f'{CARTERA}{factura.pk}/', empresa)
        assert (por_la_raiz['apertura']['id'], por_la_raiz['auxiliar']['id'], por_la_raiz['auxiliar']['linea']['cuenta']['codigo'],
                por_la_raiz['auxiliar']['saldo']) == (nueva.pk, sucesor.pk, '1.1.06', '1500.00')
        assert aj.impacto(web, empresa, nueva)['divergentes'] == []
        assert aj.saldo_contable(empresa, relacionados) == Decimal('1500.00')
        assert aj.saldo_contable(empresa, cuentas['clientes']) == Decimal('1000.00')

    def test_el_kardex_reiniciado_se_anula_y_se_recrea(self, web, empresa, cuentas):
        producto = helpers.crear_producto(empresa, 'KDX1')
        escena = aj.escena(empresa, cuentas, producto=producto, inventario_modo='reiniciar_kardex')
        apertura = escena['apertura']
        with company_context(empresa):
            assert inventario_inicial.movimientos_de(apertura).filter(anulado_en__isnull=True).count() == 1
        assert aj.impacto(web, empresa, apertura)['movimientos_kardex'] == 1
        nueva = aj.sustituida(web, empresa, apertura)
        aj.confirmar_sustituta(empresa, nueva)
        with company_context(empresa):
            viejos = list(inventario_inicial.movimientos_de(apertura))
            nuevos = list(inventario_inicial.movimientos_de(nueva))
            assert [m.anulado_en is not None for m in viejos] == [True]
            assert [(m.anulado_en, m.cantidad, m.costo_unitario, m.fecha) for m in nuevos] == [
                (None, 10, Decimal('200.000000'), date(2026, 1, 1))]
            assert MovimientoManual.objects.filter(anulado_en__isnull=True, tipo='saldo_inicial').count() == 1
            producto.refresh_from_db()
            assert producto.stock == 100   # Product.stock no se toca nunca
        assert aj.impacto(web, empresa, nueva)['movimientos_kardex'] == 1

    def test_un_dependiente_registrado_aborta(self, web, empresa, cuentas, apertura, monkeypatch):
        """Un bloque registrado (aquí, uno de prueba con el código de bancos) dice su impacto y aborta la sustitución y el
        reverso con su 409: nada cambia."""
        monkeypatch.setattr(dependientes, 'REGISTRO', {})

        def abortar(*_):
            raise api.ErrorApi('conciliacion_cerrada', 'El libro bancos tiene una conciliación cerrada desde el corte.', 409)
        dependientes.registrar('bancos_prueba', impacto=lambda a: {'codigo': 'conciliacion_cerrada', 'texto': 'Conciliación '
                               'cerrada.', 'cantidad': 1, 'bloquea': True}, al_sustituir=abortar, al_reversar=abortar)
        with pytest.raises(ValueError):
            dependientes.registrar('bancos_prueba', impacto=lambda a: None)
        datos = aj.impacto(web, empresa, apertura)
        assert datos['dependientes'] == [{'nombre': 'bancos_prueba', 'codigo': 'conciliacion_cerrada',
                                          'texto': 'Conciliación cerrada.', 'cantidad': 1, 'bloquea': True}]
        assert (datos['puede_sustituir'], datos['puede_reversar'], datos['puede_ajustar']) == (False, False, True)
        antes = libro(empresa)
        rechazo(aj.reversar(web, empresa, apertura), 409, 'conciliacion_cerrada')
        nueva = aj.sustituida(web, empresa, apertura)
        aa.enviar_a_revision(empresa, nueva)
        with pytest.raises(api.ErrorApi) as error:
            ac.confirmar(empresa, nueva)
        assert error.value.codigo == 'conciliacion_cerrada'
        assert libro(empresa) == antes
        assert [aj.releer(empresa, a).estado for a in (apertura, nueva)] == ['confirmada', 'en_revision']

    def test_la_sustituta_necesita_su_respaldo_o_lo_copia(self, web, empresa, apertura):
        """P14: los respaldos de la sustituida son de otra apertura. Sin respaldo propio (ni excepción) confirmar es 400 y
        la sustituida no se reversa; con `copiar_respaldos`, la sustituta lleva una copia validada y guardada aparte."""
        nueva = aj.sustituida(web, empresa, apertura)
        aa.enviar_a_revision(empresa, nueva)
        with pytest.raises(api.ErrorApi) as error:
            ac.confirmar(empresa, nueva, respaldo=False)
        assert (error.value.codigo, list(error.value.errores)) == ('validacion', ['excepcion_respaldo'])
        assert aj.releer(empresa, apertura).estado == 'confirmada'
        descartada = enviar(web, f'{API}{nueva.pk}/descartar/', empresa,
                            {'version': aj.version(empresa, nueva), 'motivo': 'Sin respaldo.'})
        assert descartada.status_code == 200
        respuesta = aj.sustituir(web, empresa, apertura, copiar_respaldos=True)
        assert respuesta.status_code == 201, respuesta.content
        assert (respuesta.json()['copiado']['respaldos'], respuesta.json()['copiado']['respaldos_no_disponibles']) == (1, [])
        copia = aj.releer(empresa, respuesta.json()['apertura']['id'])
        with company_context(empresa):
            original = RespaldoApertura.objects.get(apertura=apertura)
            copiado = RespaldoApertura.objects.get(apertura=copia)
            assert (copiado.sha256, copiado.nombre, copiado.archivo.name != original.archivo.name) == (
                original.sha256, original.nombre, True)
        assert aj.confirmar_sustituta(empresa, copia, respaldo=False).estado == 'confirmada'

    def test_el_corte_de_la_sustituta_llega_al_inicio_al_confirmar(self, web, empresa, cuentas, apertura):
        """T2: el corte nuevo vive en la sustituta; el inicio contable sigue en el de la vigente hasta confirmarla. Un
        corte sobre un asiento ordinario es `rango_solapado`; el historial no cambia en una sustitución."""
        ac.asiento_manual(empresa, [(cuentas['caja'], '100.00', '0'), (cuentas['capital'], '0', '100.00')], confirmado=True)
        rechazo(aj.sustituir(web, empresa, apertura, cambios={'fecha_corte': '2026-01-31'}), 409, 'rango_solapado')
        respuesta = aj.sustituir(web, empresa, apertura, cambios={'fecha_corte': '2025-11-30'})
        assert respuesta.status_code == 201, respuesta.content
        nueva = aj.releer(empresa, respuesta.json()['apertura']['id'])
        assert nueva.fecha_corte == date(2025, 11, 30)
        inicio = en(empresa, lambda: InicioContable.objects.get())
        assert (inicio.fecha_corte, inicio.contabilidad_desde) == (date(2025, 12, 31), date(2026, 1, 1))
        parche = lambda datos: enviar(web, f'{API}{nueva.pk}/', empresa, {'version': aj.version(empresa, nueva), **datos},
                                      metodo='patch')
        rechazo(parche({'fecha_corte': '2026-02-28'}), 409, 'rango_solapado')
        assert set(errores(parche({'historial_hasta': '2026-06-30'}))) == {'historial_hasta'}
        # A fin de año (a mitad de año, la apertura pide declarar dónde está el resultado del ejercicio).
        movido = parche({'fecha_corte': '2024-12-31'})
        assert movido.status_code == 200, movido.content
        assert (movido.json()['apertura']['fecha_corte'], movido.json()['configuracion']['fecha_corte']) == (
            '2024-12-31', '2025-12-31')
        assert en(empresa, lambda: InicioContable.objects.get().version) == inicio.version
        confirmada = aj.confirmar_sustituta(empresa, nueva)
        with company_context(empresa):
            inicio = InicioContable.objects.get()
            assert (inicio.fecha_corte, inicio.contabilidad_desde) == (date(2024, 12, 31), date(2025, 1, 1))
            assert Asiento.objects.get(pk=confirmada.asiento_id).fecha == date(2024, 12, 31)
            assert Asiento.objects.get(pk=Apertura.objects.get(pk=apertura.pk).asiento_reverso_id).fecha == date(2025, 12, 31)

    def test_los_periodos_cerrados_se_cuentan_desde_su_corte(self, web, empresa, apertura):
        """T2 en validar: con la sustituta al 30/11/2025, diciembre de 2025 cerrado la bloquea (para la vigente, al
        31/12, ese mes no se gestiona: su impacto no lo cuenta)."""
        nueva = aj.sustituida(web, empresa, apertura, cambios={'fecha_corte': '2025-11-30'})
        aj.periodo_cerrado(empresa, 2025, 12)
        assert bloqueos(web, empresa, nueva)['periodo_cerrado']['periodos'] == ['2025-12']
        assert aj.impacto(web, empresa, apertura)['periodos_cerrados'] == []
        aj.periodo_cerrado(empresa, 2026, 3)
        assert bloqueos(web, empresa, nueva)['periodo_cerrado']['periodos'] == ['2025-12', '2026-03']

    def test_el_ejercicio_del_corte_cerrado(self, web, empresa, apertura):
        nueva = aj.sustituida(web, empresa, apertura)
        aj.ejercicio_cerrado(empresa, 2025)
        assert bloqueos(web, empresa, nueva)['ejercicio_cerrado']['ejercicios'] == [2025]
        datos = aj.impacto(web, empresa, apertura)
        assert (datos['ejercicio_del_corte_cerrado'], 'ejercicio_cerrado' in codigos(datos)) == (True, True)


# ---------------------------------------------------------------- reverso de la apertura

class TestReverso:

    def test_deja_la_empresa_sin_apertura(self, web, empresa, cuentas, apertura):
        clave = ac.clave('reversar')
        respuesta = aj.reversar(web, empresa, apertura, clave=clave)
        assert respuesta.status_code == 200, respuesta.content
        datos = respuesta.json()
        assert (datos['repetido'], datos['apertura']['estado'], datos['apertura']['motivo'], datos['apertura']['anulados']) == (
            False, 'reversada', 'La empresa empezará con la reconstrucción histórica.',
            {'auxiliares_anulados': 2, 'kardex_anulados': 0, 'vinculos_anulados': 0})
        with company_context(empresa):
            original = Asiento.objects.get(pk=apertura.asiento_id)
            reverso = Asiento.objects.get(pk=datos['apertura']['asiento_reverso']['id'])
            # el libro de solo inserción: el asiento original sigue, con su reverso en el corte
            assert (original.reversado_por_id, reverso.reversa_de_id, reverso.fecha) == (reverso.pk, original.pk,
                                                                                         date(2025, 12, 31))
            assert not AuxiliarApertura.objects.filter(estado='vigente').exists()
            _, causas, detalle = reportes.provisionalidad('balance', date(2026, 1, 1), date(2026, 1, 31))
            assert 'apertura_sin_confirmar' in [c['codigo'] for c in detalle]
        assert leer(web, API, empresa)['vigente'] is None
        assert eventos(empresa, apertura, 'reversada') == [('reversada', 'confirmada', 'reversada')]
        repetido = aj.reversar(web, empresa, apertura, clave=clave, version=1)
        assert repetido.status_code == 200 and repetido.json()['repetido'] is True
        rechazo(aj.reversar(web, empresa, apertura), 409, 'apertura_reversada')
        # Trampa §2.7: sin auxiliares vigentes de la reversada, la cuenta puede volver a cambiar de auxiliar.
        version_cuenta = en(empresa, lambda: Cuenta.objects.get(pk=cuentas['clientes'].pk).version)
        cambio = enviar(web, f'/contabilidad/api/cuentas/{cuentas["clientes"].pk}/', empresa,
                        {'version': version_cuenta, 'auxiliar': ''}, metodo='patch')
        assert cambio.status_code == 200, cambio.content
        # Y la empresa puede empezar otra apertura.
        nueva = enviar(web, API, empresa, {'clave': ac.clave('apertura'), **ac.DATOS_DE_APERTURA, 'fecha_corte': '2025-12-31'})
        assert nueva.status_code == 201, nueva.content

    def test_anula_el_kardex_y_los_vinculos_historicos(self, web, empresa, cuentas):
        producto = helpers.crear_producto(empresa, 'KDX2')
        apertura = aj.escena(empresa, cuentas, producto=producto, inventario_modo='reiniciar_kardex')['apertura']
        with company_context(empresa):
            vinculo = VinculoHistorico.objects.create(documento_importado_id=900_123, destino='consulta', apertura=apertura,
                                                      clave=ac.clave('historico'), decidido_por_nombre=ac.AUTOR[1])
        assert aj.impacto(web, empresa, apertura)['vinculos_historicos'] == 1
        datos = aj.reversar(web, empresa, apertura).json()
        assert datos['apertura']['anulados'] == {'auxiliares_anulados': 3, 'kardex_anulados': 1, 'vinculos_anulados': 1}
        with company_context(empresa):
            assert inventario_inicial.movimientos_de(apertura).filter(anulado_en__isnull=True).count() == 0
            vinculo.refresh_from_db()
            assert (vinculo.estado, vinculo.motivo_anulacion.startswith('Apertura reversada')) == ('anulado', True)

    def test_rechazos(self, web, empresa, cuentas, apertura):
        rechazo(aj.reversar(web, empresa, apertura, version=1), 409, 'version')
        assert set(errores(aj.reversar(web, empresa, apertura, motivo=''))) == {'motivo'}
        aj.periodo_cerrado(empresa, 2026, 3)
        rechazo(aj.reversar(web, empresa, apertura), 409, 'periodo_cerrado')
        nueva = aj.sustituida(web, empresa, apertura)
        rechazo(aj.reversar(web, empresa, apertura), 409, 'sustitucion_en_curso')
        estado = rechazo(aj.reversar(web, empresa, nueva), 409, 'estado')
        assert (estado['estado'], estado['permitidos']) == ('borrador', ['confirmada'])
        assert aj.releer(empresa, apertura).estado == 'confirmada'
