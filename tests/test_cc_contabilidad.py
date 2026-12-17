"""Cierre del recorrido contable (paquete P13 del cierre comercial): las costuras entre los paquetes de la ola 3.

- `apertura.ORDEN_BLOQUEOS`: `producto_no_inventariado` (P2) va detrás de `saldo_inicial_posterior`, no al final;
- `capacidades._cuentas_sin_auxiliar` cuenta también el detalle que la apertura confirmada fijó en sus líneas (P8), sin
  mirar las de otra empresa ni las de una apertura reversada;
- `capacidades` de la apertura: con una sustituta en preparación, `sustituir`, `ajustar` y `reversar` en falso (P12; las
  rutas responden 409 `apertura_existente` o `sustitucion_en_curso`);
- prueba cruzada P4 × P6 con un cobro real de la cartera inicial (servicio de P4): la bandeja lo muestra sin acciones, las
  rutas del asiento manual responden `no_es_manual` con el recurso hacia su auxiliar, el diario `no_reversable`, y el
  hecho económico queda registrado una sola vez; otra empresa no lo ve.

Los permisos «todos» de `historico` (REV-P0-4) se prueban en tests/test_apertura_historico.py
(`test_ver_pide_tambien_view_documentoimportado`). Datos ficticios."""
from decimal import Decimal

import pytest

from core.contabilidad import apertura as servicio
from core.contabilidad import asientos_manuales
from core.contabilidad.models import Asiento, Contabilizacion, Cuenta, LineaAsiento
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_ajustes as aj
from tests import ayudas_asientos as aa
from tests import ayudas_contables as ac

CAPACIDADES = '/contabilidad/api/capacidades/'
APERTURA = '/contabilidad/api/apertura/'
T = asientos_manuales.TEXTOS

pytestmark = pytest.mark.django_db


@pytest.fixture
def cuentas(empresa):
    return ac.plan_minimo(empresa)


@pytest.fixture
def escena(empresa, cuentas):
    """La apertura didáctica confirmada con sus dos facturas de clientes (2 000 y 1 000)."""
    return ac.apertura_con_cartera(empresa, cuentas)


def avisos_de_la_apertura(client):
    return {a['codigo']: a for a in client.get(CAPACIDADES).json()['funciones']['apertura']['avisos']}


def test_producto_no_inventariado_va_detras_de_saldo_inicial_posterior():
    bloqueos = [{'codigo': 'codigo_nuevo_de_un_paquete'}, {'codigo': 'rango_solapado'},
                {'codigo': 'producto_no_inventariado'}, {'codigo': 'saldo_inicial_posterior'}]
    assert [b['codigo'] for b in sorted(bloqueos, key=servicio._orden_del_bloqueo)] == [
        'saldo_inicial_posterior', 'producto_no_inventariado', 'rango_solapado', 'codigo_nuevo_de_un_paquete']


class TestCuentasSinAuxiliar:
    def test_cuenta_el_detalle_fijado_por_la_apertura_confirmada(self, client, empresa, cuentas, escena):
        aa.entrar(client, empresa)
        assert 'cuentas_sin_auxiliar' not in avisos_de_la_apertura(client)
        with company_context(empresa):
            Cuenta.objects.filter(pk=cuentas['clientes'].pk).update(auxiliar='')
        # La línea de Clientes de la apertura confirmada conserva `cliente`: el ámbito sigue cubierto (lo que cambió lo
        # explica `detalle_distinto_de_la_cuenta`, no «ninguna cuenta está declarada»).
        assert 'cuentas_sin_auxiliar' not in avisos_de_la_apertura(client)
        with company_context(empresa):
            Cuenta.objects.filter(pk=cuentas['bancos'].pk).update(auxiliar='')
        # Bancos también lo fijó la apertura; activos fijos no está en ella: ese sí falta.
        assert 'cuentas_sin_auxiliar' not in avisos_de_la_apertura(client)
        with company_context(empresa):
            Cuenta.objects.filter(pk=cuentas['equipos'].pk).update(auxiliar='')
        aviso = avisos_de_la_apertura(client)['cuentas_sin_auxiliar']
        assert (aviso['cantidad'], aviso['texto'].startswith('Ninguna cuenta está declarada como de activos fijos:')) == (1, True)

    def test_no_cuenta_el_detalle_de_una_apertura_reversada(self, client, empresa, cuentas, escena):
        aj.entrar(client, empresa)
        respuesta = aj.reversar(client, empresa, escena['apertura'])
        assert (respuesta.status_code, respuesta.json()['apertura']['estado']) == (200, 'reversada')
        assert 'cuentas_sin_auxiliar' not in avisos_de_la_apertura(client)
        with company_context(empresa):
            Cuenta.objects.filter(pk=cuentas['clientes'].pk).update(auxiliar='')
        # Las líneas de la reversada conservan `cliente`, pero ya no fijan nada: el ámbito queda sin cuenta declarada.
        aviso = avisos_de_la_apertura(client)['cuentas_sin_auxiliar']
        assert aviso['cantidad'] == 1 and 'de clientes' in aviso['texto']

    def test_no_cuenta_el_detalle_de_otra_empresa(self, client, empresa, empresa_b, cuentas, escena):
        de_b = ac.plan_minimo(empresa_b)
        with company_context(empresa_b):
            Cuenta.objects.filter(pk=de_b['clientes'].pk).update(auxiliar='')
        aa.entrar(client, empresa_b)
        aviso = avisos_de_la_apertura(client)['cuentas_sin_auxiliar']
        assert aviso['cantidad'] == 1 and 'de clientes' in aviso['texto']


class TestSustitutaEnCurso:
    def test_sin_sustituir_ajustar_ni_reversar_con_una_sustituta_en_preparacion(self, client, empresa, escena):
        vigente = escena['apertura']
        aj.entrar(client, empresa)
        antes = aa.leer(client, APERTURA, empresa).json()['capacidades']
        assert (antes['sustituir'], antes['ajustar'], antes['reversar'], antes['cobrar']) == (True, True, True, True)
        sustituta = aj.sustituida(client, empresa, vigente)
        empresa_ = aa.leer(client, APERTURA, empresa).json()
        assert empresa_['apertura']['id'] == sustituta.pk
        de_la_vigente = aa.leer(client, f'{APERTURA}{vigente.pk}/', empresa).json()['capacidades']
        for capacidades in (empresa_['capacidades'], de_la_vigente):
            assert (capacidades['sustituir'], capacidades['ajustar'], capacidades['reversar']) == (False, False, False)
            assert capacidades['cobrar'] is True
        # lo que anuncia es lo que las rutas hacen: no abre otra, no reversa la vigente
        respuesta = aj.sustituir(client, empresa, vigente)
        assert (respuesta.status_code, respuesta.json()['codigo']) == (409, 'apertura_existente')
        respuesta = aj.reversar(client, empresa, vigente)
        assert (respuesta.status_code, respuesta.json()['codigo']) == (409, 'sustitucion_en_curso')


class TestCobroDeCarteraEnLaBandeja:
    """P4 registra el cobro (y su asiento) con su servicio; P6 no lo edita, no lo confirma ni lo reversa."""

    @pytest.fixture
    def cobro(self, empresa, cuentas, escena):
        factura = escena['facturas'][0]
        aplicacion_id = aj.cobrar(empresa, factura, cuentas, '500.00')
        with company_context(empresa):
            expediente = Contabilizacion.objects.get(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion_id)
        return {'factura': factura, 'aplicacion_id': aplicacion_id, 'expediente': expediente}

    def test_un_solo_registro_y_ninguna_ruta_manual_lo_toca(self, client, empresa, cuentas, cobro):
        expediente, factura = cobro['expediente'], cobro['factura']
        assert expediente.estado == 'confirmado' and expediente.asiento_id is not None
        aa.entrar(client, empresa)
        with company_context(empresa):
            asientos_antes = Asiento.objects.count()
            lineas_del_cobro = LineaAsiento.objects.filter(asiento_id=expediente.asiento_id).count()
        fila = next(a for a in aa.leer(client, aa.ASIENTOS, empresa, 'mes=todos').json()['asientos']
                    if a['id'] == expediente.pk)
        assert fila['documento']['recurso'] == {'tipo': 'auxiliar_apertura', 'id': factura.pk,
                                                'api': f'/contabilidad/api/apertura/cartera/{factura.pk}/'}
        assert not any(fila['capacidades'].values())
        esperado = {'error': T['no_es_manual_cartera'], 'codigo': 'no_es_manual', 'recurso': fila['documento']['recurso']}
        for respuesta in (aa.confirmar(client, empresa, expediente),
                          aa.enviar(client, f'{aa.MANUALES}{expediente.pk}/', empresa, {'version': expediente.version,
                                                                                         'concepto': 'x'}, 'patch'),
                          aa.enviar(client, f'{aa.MANUALES}{expediente.pk}/descartar/', empresa,
                                    {'version': expediente.version, 'motivo': 'x'})):
            assert (respuesta.status_code, respuesta.json()) == (409, esperado)
        respuesta = aa.reversar(client, empresa, expediente.asiento_id)
        assert (respuesta.status_code, respuesta.json()['codigo'], respuesta.json()['error']) == (
            409, 'no_reversable', T['no_reversable_cartera'])
        with company_context(empresa):
            assert Asiento.objects.count() == asientos_antes
            assert Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar',
                                                  origen_id=cobro['aplicacion_id']).count() == 1
            guardado = Contabilizacion.objects.get(pk=expediente.pk)
            assert (guardado.estado, guardado.version, guardado.asiento_id) == ('confirmado', expediente.version,
                                                                                expediente.asiento_id)
            assert LineaAsiento.objects.filter(asiento_id=expediente.asiento_id).count() == lineas_del_cobro
            importes = LineaAsiento.objects.filter(asiento_id=expediente.asiento_id).values_list('debe', flat=True)
            assert sum(importes, Decimal('0')) == Decimal('500.00')

    def test_otra_empresa_no_lo_ve_ni_lo_alcanza(self, client, empresa, empresa_b, cobro):
        expediente = cobro['expediente']
        ac.plan_minimo(empresa_b)
        ac.inicio_directo(empresa_b)
        aa.entrar(client, empresa_b, ROLE_OWNER, nombre='duena.otra')
        ids = [a['id'] for a in aa.leer(client, aa.ASIENTOS, empresa_b, 'mes=todos').json()['asientos']]
        assert expediente.pk not in ids
        assert aa.leer(client, f'{aa.ASIENTOS}{expediente.pk}/', empresa_b).status_code == 404
        assert aa.confirmar(client, empresa_b, expediente).status_code == 404
        assert aa.reversar(client, empresa_b, expediente.asiento_id).status_code == 404


class TestConsultasPorPagina:
    """Medición reproducible (bitácora, «Mediciones»): el diario y la bandeja de asientos responden con un número de
    consultas que no crece con los asientos (mayor y balance ya lo vigila tests/test_reportes_contables.py)."""

    def test_diario_y_bandeja_con_5_y_con_120_asientos(self, client, empresa, cuentas):
        from datetime import date

        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        ac.inicio_directo(empresa)
        aa.entrar(client, empresa)

        def consultas(url, consulta):
            with CaptureQueriesContext(connection) as capturadas:
                assert aa.leer(client, url, empresa, consulta).status_code == 200
            return len(capturadas.captured_queries)

        def medir():
            return (consultas(aa.DIARIO, 'desde=2026-01-01&hasta=2026-03-31'),
                    consultas(aa.DIARIO, 'desde=2026-01-01&hasta=2026-03-31&por_pagina=2&pagina=2'),
                    consultas(aa.ASIENTOS, 'mes=todos'))

        def asientos(n, desde):
            for i in range(desde, desde + n):
                ac.contabilizar(empresa, [(cuentas['bancos'], 1 + i % 7, 0), (cuentas['capital'], 0, 1 + i % 7)],
                                fecha=date(2026, 1 + i % 3, 1 + i % 28))
                ac.asiento_manual(empresa, [(cuentas['caja'], 2, 0), (cuentas['capital'], 0, 2)],
                                  fecha=date(2026, 1 + i % 3, 1 + i % 28))
        asientos(5, 0)
        con_cinco = medir()
        asientos(115, 5)
        assert medir() == con_cinco
