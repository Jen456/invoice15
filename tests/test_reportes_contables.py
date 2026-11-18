"""Libro mayor y balance de comprobación (paquete P5 del recorrido contable: core/contabilidad/mayor.py y vistas_mayor.py;
M1 y M2 de contable/entrega-recorrido/mapas/bloque3-minimo.md, Parte E de contable/bloque-3-especificacion.md sin
exportaciones ni `mayor/terceros/`). Datos ficticios: la apertura didáctica de C6-A §4 confirmada con los servicios
(Bancos 5 000, Clientes 3 000 e Inventario 2 000; Proveedores 2 500, Capital 6 500 y Resultados acumulados 1 000; corte
31/12/2025) y, como operación posterior, el cobro de 500 de la factura de 2 000 de la cartera inicial (auxiliar propio) el
10/01/2026 y un asiento manual de 100 (Bancos / Capital social) el 15/01/2026.

- mayor: forma exacta; saldo anterior con la apertura antes del rango; rango que incluye el corte (`apertura.en_rango` y
  su línea entre los movimientos); rango anterior al corte (`apertura` en cero y `en_rango` falso); apertura sustituida
  (reverso y otra apertura: `apertura` bruta, saldo inicial = debe − haber, igual en el balance); rango que empieza a
  mitad de mes; saldo corrido que sigue en la página siguiente; filtro por tercero (sin el saldo inicial, con su aviso, y
  `en_rango` falso aunque el corte caiga en el rango); cuenta sin movimientos; cuenta desactivada; sin inicio contable;
  sin fechas, el mes en curso; 400 por campo, todos a la vez;
- balance: forma exacta y cuadre tras la operación posterior; apertura en columna propia cuando el rango incluye el corte
  y dentro del saldo anterior cuando no; corte a mitad de mes (la apertura en un mes de borde); grupos = suma de sus
  hijas y totales solo de las cuentas de movimiento; orden de árbol; `nivel`; `solo_con_saldo`; rango a mitad de mes;
  400 por campo;
- coherencia: para cada cuenta, mayor = fila del balance = SaldoCuentaMes = líneas del diario, también tras un reverso;
  propiedad con secuencias aleatorias (asientos, reversos, la apertura reversada y otra vez) contra un cálculo hecho aquí
  con las líneas;
- provisionalidad: `motor_pendiente` tras el corte, nada antes; `apertura_sin_confirmar`; `pendientes_de_confirmar` con un
  borrador en el rango, que se va al descartarlo;
- número de consultas constante con 10 y con 1 000 asientos;
- roles, dos empresas, pestaña vieja (409 `empresa_cambiada`), método, plan vencido (se consulta) y complemento cerrado
  (403 JSON).

Corre en SQLite y en PostgreSQL. La foto única de las consultas (REPEATABLE READ) y la seguridad por filas sin el filtro
del ORM, en tests/test_zz_reportes_contables_pg.py."""
import random
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import connection
from django.db.models import Sum
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import mayor, reportes
from core.contabilidad.models import Asiento, Contabilizacion, Cuenta, LineaAsiento, SaldoCuentaMes
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

MAYOR, BALANCE, DIARIO = '/contabilidad/api/mayor/', '/contabilidad/api/balance/', '/contabilidad/api/diario/'
CORTE = date(2025, 12, 31)
ENERO = {'desde': '2026-01-01', 'hasta': '2026-01-31'}
MOTOR = reportes.CAUSAS['motor_pendiente'].texto
CERO = Decimal('0')


@pytest.fixture
def r(empresa):
    """La apertura didáctica confirmada (con su cartera inicial) en la empresa A, con la empresa activa."""
    cuentas = ac.plan_minimo(empresa)
    datos = ac.apertura_con_cartera(empresa, cuentas)
    with company_context(empresa):
        yield SimpleNamespace(empresa=empresa, c=cuentas, **datos)


def operacion_posterior(r):
    """El cobro de 500 de la factura de 2 000 (cartera inicial) y el asiento manual de 100. Devuelve `(aplicacion, cobro,
    manual)` (los dos últimos, asientos)."""
    aplicacion, cobro = ac.cobro_contabilizado(r.empresa, r.facturas[0], '500.00', r.c['bancos'], fecha=date(2026, 1, 10))
    manual = ac.asiento_manual(r.empresa, [(r.c['bancos'], 100, 0), (r.c['capital'], 0, 100)], fecha=date(2026, 1, 15),
                               concepto='Aporte de capital', confirmado=True)
    return aplicacion, cobro, manual.asiento


def entrar(client, empresa, rol=ROLE_OWNER, nombre=None):
    usuario = helpers.crear_usuario(nombre or f'mayor.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


@pytest.fixture
def api(client, r):
    entrar(client, r.empresa)
    return SimpleNamespace(**vars(r), client=client)


def leer(f, ruta, **consulta):
    respuesta = f.client.get(ruta, {'empresa': f.empresa.pk, **consulta})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def del_mayor(f, cuenta, **consulta):
    return leer(f, MAYOR, cuenta=f.c[cuenta].pk if isinstance(cuenta, str) else cuenta.pk, **consulta)


def por_codigo(balance):
    return {fila['cuenta']['codigo']: fila for fila in balance['filas']}


def saldo_de(fila):
    return Decimal(fila['saldo_deudor']) - Decimal(fila['saldo_acreedor'])


def importes(fila):
    return tuple(fila[campo] for campo in ('saldo_anterior', 'apertura_debe', 'apertura_haber', 'debe', 'haber', 'saldo_deudor',
                                           'saldo_acreedor'))


# ---------------------------------------------------------------- mayor

class TestMayor:

    def test_forma_tras_la_operacion_posterior(self, api):
        aplicacion, cobro, manual = operacion_posterior(api)
        datos = del_mayor(api, 'bancos', **ENERO)
        assert datos == {
            'cuenta': {'id': api.c['bancos'].pk, 'codigo': '1.1.02', 'nombre': 'Bancos', 'clase': 'activo', 'auxiliar': 'banco',
                       'activa': True},
            'desde': '2026-01-01', 'hasta': '2026-01-31', 'tercero': None, 'fecha_corte': '2025-12-31',
            'saldo_anterior': '5000.00',
            'apertura': {'debe': '5000.00', 'haber': '0.00', 'en_rango': False},
            'movimientos': [
                {'fecha': '2026-01-10', 'asiento': {'id': cobro.pk, 'numero': '2026-000001', 'tipo': 'origen', 'estado': 'vigente'},
                 'linea': 1, 'concepto': 'Cobro de saldo inicial',
                 'origen': {'tipo': 'aplicacion_auxiliar', 'id': aplicacion.pk, 'evento': 'registro', 'numero': None, 'url': None},
                 'tercero': None, 'documento': None, 'debe': '500.00', 'haber': '0.00', 'saldo': '5500.00'},
                {'fecha': '2026-01-15', 'asiento': {'id': manual.pk, 'numero': '2026-000002', 'tipo': 'manual', 'estado': 'vigente'},
                 'linea': 1, 'concepto': 'Aporte de capital', 'origen': None, 'tercero': None, 'documento': None,
                 'debe': '100.00', 'haber': '0.00', 'saldo': '5600.00'}],
            'totales': {'debe': '600.00', 'haber': '0.00'}, 'saldo_final': '5600.00', 'avisos': [],
            'provisional': True, 'causas': [MOTOR], 'causas_detalle': [{'codigo': 'motor_pendiente', 'texto': MOTOR}],
            'paginacion': {'pagina': 1, 'por_pagina': 100, 'total': 2, 'paginas': 1},
        }

    def test_clientes_baja_con_el_cobro_de_la_cartera_inicial(self, api):
        _, cobro, _ = operacion_posterior(api)
        factura = api.facturas[0]
        datos = del_mayor(api, 'clientes', **ENERO)
        assert (datos['saldo_anterior'], datos['totales'], datos['saldo_final']) == (
            '3000.00', {'debe': '0.00', 'haber': '500.00'}, '2500.00')
        [movimiento] = datos['movimientos']
        assert movimiento['asiento']['id'] == cobro.pk and movimiento['linea'] == 2 and movimiento['saldo'] == '2500.00'
        assert movimiento['tercero'] == {'tipo': 'cliente', 'id': None, 'identificacion': factura.tercero_identificacion,
                                         'nombre': factura.tercero_nombre, 'url': None}
        assert movimiento['documento'] == {'tipo': 'auxiliar_apertura', 'id': factura.pk, 'numero': factura.documento_numero,
                                           'url': None}

    def test_rango_que_incluye_el_corte(self, api):
        operacion_posterior(api)
        datos = del_mayor(api, 'bancos', desde='2025-12-01', hasta='2026-01-31')
        assert datos['saldo_anterior'] == '0.00' and datos['apertura'] == {'debe': '5000.00', 'haber': '0.00', 'en_rango': True}
        assert [(m['fecha'], m['asiento']['tipo'], m['debe'], m['saldo']) for m in datos['movimientos']] == [
            ('2025-12-31', 'apertura', '5000.00', '5000.00'), ('2026-01-10', 'origen', '500.00', '5500.00'),
            ('2026-01-15', 'manual', '100.00', '5600.00')]
        assert datos['movimientos'][0]['asiento']['id'] == api.apertura.asiento_id
        assert (datos['totales'], datos['saldo_final']) == ({'debe': '5600.00', 'haber': '0.00'}, '5600.00')
        # Solo diciembre: la apertura en el rango, nada provisional (la apertura está confirmada).
        diciembre = del_mayor(api, 'bancos', desde='2025-12-01', hasta='2025-12-31')
        assert (diciembre['saldo_final'], diciembre['apertura']['en_rango'], diciembre['provisional']) == ('5000.00', True, False)

    def test_rango_anterior_al_corte(self, api):
        # Regla 4 de M1: `apertura` suma solo hasta `hasta`, y `en_rango` es falso si el corte cae después del rango.
        operacion_posterior(api)
        for desde, hasta in (('2025-11-01', '2025-11-30'), ('2025-12-01', '2025-12-30')):
            datos = del_mayor(api, 'bancos', desde=desde, hasta=hasta)
            assert (datos['apertura'], datos['saldo_anterior'], datos['saldo_final'], datos['movimientos']) == (
                {'debe': '0.00', 'haber': '0.00', 'en_rango': False}, '0.00', '0.00', []), (desde, hasta)

    def test_apertura_sustituida_con_reverso_y_otra_apertura(self, client, empresa):
        """Cambiar de modalidad es reverso y apertura nueva (decisiones del recorrido): `apertura` es bruta, con las dos
        aperturas y el reverso de la primera dentro (como las columnas de SaldoCuentaMes); el saldo inicial es debe − haber."""
        c = ac.plan_minimo(empresa)
        ac.inicio_directo(empresa, CORTE)
        primera = ac.contabilizar(empresa, [(c['bancos'], 5000, 0), (c['capital'], 0, 5000)], tipo='apertura', fecha=CORTE,
                                  concepto='Apertura de prueba', motivo='', origen=('apertura', 1, 'confirmacion'))
        reverso, _ = ac.reversar(empresa, primera, fecha=CORTE)
        segunda = ac.contabilizar(empresa, [(c['bancos'], 5200, 0), (c['capital'], 0, 5200)], tipo='apertura', fecha=CORTE,
                                  concepto='Apertura de prueba', motivo='', origen=('apertura', 2, 'confirmacion'))
        entrar(client, empresa)
        f = SimpleNamespace(client=client, empresa=empresa, c=c)
        enero = del_mayor(f, 'bancos', **ENERO)
        assert (enero['apertura'], enero['saldo_anterior'], enero['saldo_final']) == (
            {'debe': '10200.00', 'haber': '5000.00', 'en_rango': False}, '5200.00', '5200.00')
        assert Decimal(enero['apertura']['debe']) - Decimal(enero['apertura']['haber']) == Decimal(enero['saldo_anterior'])
        diciembre = del_mayor(f, 'bancos', desde='2025-12-01', hasta='2025-12-31')
        assert diciembre['apertura'] == {'debe': '10200.00', 'haber': '5000.00', 'en_rango': True}
        assert [(m['asiento']['id'], m['asiento']['estado'], m['debe'], m['haber'], m['saldo'])
                for m in diciembre['movimientos']] == [
            (primera.pk, 'reversado', '5000.00', '0.00', '5000.00'), (reverso.pk, 'reverso', '0.00', '5000.00', '0.00'),
            (segunda.pk, 'vigente', '5200.00', '0.00', '5200.00')]
        fila = por_codigo(leer(f, BALANCE, desde='2025-12-01', hasta='2025-12-31'))['1.1.02']
        assert importes(fila) == ('0.00', '10200.00', '5000.00', '0.00', '0.00', '5200.00', '0.00')
        assert Decimal(fila['apertura_debe']) - Decimal(fila['apertura_haber']) == saldo_de(fila) == Decimal('5200')

    def test_rango_que_empieza_a_mitad_de_mes(self, api):
        operacion_posterior(api)
        datos = del_mayor(api, 'bancos', desde='2026-01-12', hasta='2026-01-31')
        assert datos['saldo_anterior'] == '5500.00'   # diciembre (acumulados) + el cobro del 10 (líneas del mes)
        assert [(m['fecha'], m['saldo']) for m in datos['movimientos']] == [('2026-01-15', '5600.00')]
        assert del_mayor(api, 'bancos', desde='2026-02-01', hasta='2026-02-28')['saldo_anterior'] == '5600.00'
        assert del_mayor(api, 'bancos', desde='2025-12-31', hasta='2026-01-11')['saldo_final'] == '5500.00'
        hasta_el_dia = del_mayor(api, 'capital', desde='2026-01-01', hasta='2026-01-14')
        assert (hasta_el_dia['saldo_anterior'], hasta_el_dia['movimientos'], hasta_el_dia['saldo_final']) == (
            '-6500.00', [], '-6500.00')

    def test_saldo_corrido_que_sigue_en_la_pagina_siguiente(self, api):
        for dia, importe in ((5, 10), (5, 20), (6, 30), (8, 40), (8, 50)):
            ac.contabilizar(api.empresa, [(api.c['bancos'], importe, 0), (api.c['capital'], 0, importe)], fecha=date(2026, 2, dia))
        ac.contabilizar(api.empresa, [(api.c['caja'], 25, 0), (api.c['bancos'], 0, 25)], fecha=date(2026, 2, 6))
        febrero = {'desde': '2026-02-01', 'hasta': '2026-02-28'}
        entero = del_mayor(api, 'bancos', **febrero)
        assert [m['saldo'] for m in entero['movimientos']] == ['5010.00', '5030.00', '5060.00', '5035.00', '5075.00', '5125.00']
        paginas = [del_mayor(api, 'bancos', por_pagina=4, pagina=n, **febrero) for n in (1, 2, 3)]
        assert [m for p in paginas for m in p['movimientos']] == entero['movimientos']
        assert [len(p['movimientos']) for p in paginas] == [4, 2, 0]
        assert paginas[1]['paginacion'] == {'pagina': 2, 'por_pagina': 4, 'total': 6, 'paginas': 2}
        assert {(p['saldo_anterior'], p['saldo_final'], p['totales']['debe'], p['totales']['haber']) for p in paginas} == {
            ('5000.00', '5125.00', '150.00', '25.00')}

    def test_filtro_por_tercero(self, api):
        operacion_posterior(api)
        primera, segunda = api.facturas
        tercero = {'tipo': 'cliente', 'id': 77, 'identificacion': '0999999999', 'nombre': 'CLIENTE FICTICIO 77'}
        for fecha, importe in ((date(2026, 1, 20), 40), (date(2026, 2, 3), 15)):
            ac.contabilizar(api.empresa, [(api.c['clientes'], importe, 0, {'tercero': tercero}), (api.c['ventas'], 0, importe)],
                            fecha=fecha)
        datos = del_mayor(api, 'clientes', tercero_tipo='cliente', tercero_identificacion=primera.tercero_identificacion, **ENERO)
        assert datos['tercero'] == {'tipo': 'cliente', 'id': None, 'identificacion': primera.tercero_identificacion}
        assert (datos['saldo_anterior'], datos['apertura'], datos['saldo_final']) == (
            '0.00', {'debe': '0.00', 'haber': '0.00', 'en_rango': False}, '-500.00')
        assert [(m['haber'], m['saldo']) for m in datos['movimientos']] == [('500.00', '-500.00')]
        assert [a['codigo'] for a in datos['avisos']] == ['tercero_sin_apertura']
        # Con el corte en el rango, tampoco: la línea de la apertura no lleva tercero y no está entre los movimientos.
        con_el_corte = del_mayor(api, 'clientes', tercero_tipo='cliente', tercero_identificacion=primera.tercero_identificacion,
                                 desde='2025-12-01', hasta='2026-01-31')
        assert (con_el_corte['apertura'], [m['asiento']['tipo'] for m in con_el_corte['movimientos']]) == (
            {'debe': '0.00', 'haber': '0.00', 'en_rango': False}, ['origen'])
        assert [a['codigo'] for a in con_el_corte['avisos']] == ['tercero_sin_apertura']
        otra = del_mayor(api, 'clientes', tercero_tipo='cliente', tercero_identificacion=segunda.tercero_identificacion, **ENERO)
        assert (otra['movimientos'], otra['saldo_final']) == ([], '0.00')
        por_id = del_mayor(api, 'clientes', tercero_tipo='cliente', tercero_id=77, desde='2026-02-01', hasta='2026-02-28')
        assert (por_id['saldo_anterior'], [m['debe'] for m in por_id['movimientos']], por_id['saldo_final']) == (
            '40.00', ['15.00'], '55.00')
        assert del_mayor(api, 'clientes', tercero_tipo='proveedor', **ENERO)['movimientos'] == []
        sin_filtro = del_mayor(api, 'clientes', **ENERO)
        assert (sin_filtro['saldo_final'], sin_filtro['avisos'], sin_filtro['tercero']) == ('2540.00', [], None)

    def test_cuenta_sin_movimientos(self, api):
        datos = del_mayor(api, 'ventas', **ENERO)
        assert (datos['saldo_anterior'], datos['movimientos'], datos['totales'], datos['saldo_final']) == (
            '0.00', [], {'debe': '0.00', 'haber': '0.00'}, '0.00')
        assert datos['apertura'] == {'debe': '0.00', 'haber': '0.00', 'en_rango': False}
        assert datos['paginacion'] == {'pagina': 1, 'por_pagina': 100, 'total': 0, 'paginas': 1}

    def test_cuenta_desactivada_con_historia_se_consulta(self, api):
        operacion_posterior(api)
        Cuenta.objects.filter(pk=api.c['bancos'].pk).update(activa=False)
        datos = del_mayor(api, 'bancos', **ENERO)
        assert datos['cuenta']['activa'] is False and datos['saldo_final'] == '5600.00'
        assert por_codigo(leer(api, BALANCE, **ENERO))['1.1.02']['cuenta']['activa'] is False

    def test_sin_fechas_el_mes_en_curso(self, api):
        hoy = timezone.localdate()
        datos = del_mayor(api, 'bancos')
        assert datos['desde'] == hoy.replace(day=1).isoformat() and datos['hasta'] == mayor.ultimo_del_mes(hoy).isoformat()
        assert datos['saldo_anterior'] == datos['saldo_final'] == '5000.00'
        balance = leer(api, BALANCE)
        assert (balance['desde'], balance['hasta']) == (datos['desde'], datos['hasta'])

    def test_sin_inicio_contable(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        f = SimpleNamespace(client=client, empresa=empresa, c=cuentas)
        datos = del_mayor(f, 'caja', **ENERO)
        assert (datos['fecha_corte'], datos['saldo_final'], datos['apertura']['en_rango']) == (None, '0.00', False)
        assert [d['codigo'] for d in datos['causas_detalle']] == ['inicio_sin_configurar', 'motor_pendiente']
        balance = leer(f, BALANCE, **ENERO)
        assert len(balance['filas']) == len(ac.PLAN_MINIMO) and balance['cuadra'] is True and balance['niveles'] == 2
        assert {importes(fila) for fila in balance['filas']} == {('0.00',) * 7}
        assert [d['codigo'] for d in balance['causas_detalle']] == ['inicio_sin_configurar', 'motor_pendiente']

    @pytest.mark.parametrize('consulta, campos', [
        ('', ['cuenta']), ('cuenta=abc', ['cuenta']), ('cuenta=999999', ['cuenta']), ('cuenta={activo}', ['cuenta']),
        ('cuenta={bancos}&desde=2026-13-01', ['desde']), ('cuenta={bancos}&hasta=31/01/2026', ['hasta']),
        ('cuenta={bancos}&desde=2026-02-01&hasta=2026-01-01', ['hasta']),
        ('cuenta={bancos}&tercero_tipo=socio', ['tercero_tipo']), ('cuenta={bancos}&tercero_id=5', ['tercero_tipo']),
        ('cuenta={bancos}&tercero_identificacion=0912345678', ['tercero_tipo']),
        ('cuenta={bancos}&tercero_tipo=cliente&tercero_id=x', ['tercero_id']),
        ('cuenta={bancos}&tercero_tipo=cliente&tercero_identificacion=' + '9' * 21, ['tercero_identificacion']),
        ('cuenta={bancos}&pagina=0&por_pagina=501', ['pagina', 'por_pagina']),
        ('desde=x&tercero_tipo=y&pagina=0', ['cuenta', 'desde', 'pagina', 'tercero_tipo']),
    ])
    def test_400_por_campo(self, api, consulta, campos):
        url = f'{MAYOR}?' + consulta.format(bancos=api.c['bancos'].pk, activo=api.c['activo'].pk)
        respuesta = api.client.get(url)
        assert respuesta.status_code == 400 and respuesta.json()['codigo'] == 'validacion', respuesta.content
        assert sorted(respuesta.json()['errores']) == campos

    def test_textos_de_la_cuenta(self, api):
        def errores(consulta):
            return api.client.get(f'{MAYOR}?{consulta}').json()['errores']
        assert errores('') == {'cuenta': ['Elige la cuenta del mayor.']}
        assert errores('cuenta=999999') == {'cuenta': ['La cuenta no existe o es de otra empresa.']}
        assert errores(f'cuenta={api.c["activo"].pk}') == {'cuenta': ['Es una cuenta de grupo: elige una cuenta de movimiento.']}


# ---------------------------------------------------------------- balance de comprobación

ENERO_CON_SALDO = (   # (código, saldo anterior, apertura debe, apertura haber, debe, haber, deudor, acreedor)
    ('1', '10000.00', '0.00', '0.00', '600.00', '500.00', '10100.00', '0.00'),
    ('1.1.02', '5000.00', '0.00', '0.00', '600.00', '0.00', '5600.00', '0.00'),
    ('1.1.03', '3000.00', '0.00', '0.00', '0.00', '500.00', '2500.00', '0.00'),
    ('1.1.04', '2000.00', '0.00', '0.00', '0.00', '0.00', '2000.00', '0.00'),
    ('2', '-2500.00', '0.00', '0.00', '0.00', '0.00', '0.00', '2500.00'),
    ('2.1.01', '-2500.00', '0.00', '0.00', '0.00', '0.00', '0.00', '2500.00'),
    ('3', '-7500.00', '0.00', '0.00', '0.00', '100.00', '0.00', '7600.00'),
    ('3.1.01', '-6500.00', '0.00', '0.00', '0.00', '100.00', '0.00', '6600.00'),
    ('3.1.02', '-1000.00', '0.00', '0.00', '0.00', '0.00', '0.00', '1000.00'),
)


class TestBalance:

    def test_forma_y_cuadre_tras_la_operacion_posterior(self, api):
        operacion_posterior(api)
        datos = leer(api, BALANCE, solo_con_saldo='1', **ENERO)
        assert [(fila['cuenta']['codigo'], *importes(fila)) for fila in datos['filas']] == list(ENERO_CON_SALDO)
        bancos = por_codigo(datos)['1.1.02']
        assert bancos['cuenta'] == {'id': api.c['bancos'].pk, 'codigo': '1.1.02', 'nombre': 'Bancos', 'tipo': 'movimiento',
                                    'nivel': 2, 'clase': 'activo', 'padre_id': api.c['activo'].pk, 'activa': True}
        assert por_codigo(datos)['1']['cuenta'] == {'id': api.c['activo'].pk, 'codigo': '1', 'nombre': 'ACTIVO', 'tipo': 'grupo',
                                                    'nivel': 1, 'clase': 'activo', 'padre_id': None, 'activa': True}
        assert {clave: valor for clave, valor in datos.items() if clave != 'filas'} == {
            'desde': '2026-01-01', 'hasta': '2026-01-31', 'nivel': None, 'niveles': 2, 'solo_con_saldo': True,
            'fecha_corte': '2025-12-31',
            'totales': {'saldo_anterior_deudor': '10000.00', 'saldo_anterior_acreedor': '10000.00', 'apertura_debe': '0.00',
                        'apertura_haber': '0.00', 'debe': '600.00', 'haber': '600.00', 'saldo_deudor': '10100.00',
                        'saldo_acreedor': '10100.00'},
            'cuadra': True, 'provisional': True, 'causas': [MOTOR],
            'causas_detalle': [{'codigo': 'motor_pendiente', 'texto': MOTOR}]}

    def test_apertura_en_columna_propia_si_el_rango_incluye_el_corte(self, api):
        operacion_posterior(api)
        datos = leer(api, BALANCE, desde='2025-12-01', hasta='2026-01-31', solo_con_saldo='1')
        filas = por_codigo(datos)
        assert importes(filas['1.1.02']) == ('0.00', '5000.00', '0.00', '600.00', '0.00', '5600.00', '0.00')
        assert importes(filas['3.1.01']) == ('0.00', '0.00', '6500.00', '0.00', '100.00', '0.00', '6600.00')
        assert importes(filas['1']) == ('0.00', '10000.00', '0.00', '600.00', '500.00', '10100.00', '0.00')
        assert datos['totales'] == {'saldo_anterior_deudor': '0.00', 'saldo_anterior_acreedor': '0.00',
                                    'apertura_debe': '10000.00', 'apertura_haber': '10000.00', 'debe': '600.00', 'haber': '600.00',
                                    'saldo_deudor': '10100.00', 'saldo_acreedor': '10100.00'}
        assert datos['cuadra'] is True
        # Sin el corte en el rango, la apertura está en el saldo anterior y sus columnas van en cero.
        enero = leer(api, BALANCE, **ENERO)
        assert {(f['apertura_debe'], f['apertura_haber']) for f in enero['filas']} == {('0.00', '0.00')}

    def test_corte_a_mitad_de_mes(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        # A mitad de año la apertura dice dónde está el resultado del ejercicio: aquí, 1 000 en patrimonio.
        ac.apertura_confirmada(empresa, cuentas, fecha_corte=date(2026, 3, 15), filas=[
            (cuentas['caja'], '10000.00', None), (cuentas['capital'], None, '9000.00'),
            (cuentas['resultados'], None, '1000.00', {'es_resultado_ejercicio': True})])
        for fecha, filas in ((date(2026, 3, 20), [(cuentas['gastos_generales'], 50, 0), (cuentas['caja'], 0, 50)]),
                             (date(2026, 4, 5), [(cuentas['caja'], 30, 0), (cuentas['capital'], 0, 30)])):
            ac.contabilizar(empresa, filas, fecha=fecha)
        entrar(client, empresa)
        f = SimpleNamespace(client=client, empresa=empresa, c=cuentas)
        with company_context(empresa):
            # Los dos bordes cortados, en meses distintos: la apertura del 15/03 en el de marzo.
            filas = por_codigo(leer(f, BALANCE, desde='2026-03-10', hasta='2026-04-02'))
            assert importes(filas['1.1.01']) == ('0.00', '10000.00', '0.00', '0.00', '50.00', '9950.00', '0.00')
            assert importes(filas['3.1.01']) == ('0.00', '0.00', '9000.00', '0.00', '0.00', '0.00', '9000.00')
            assert importes(filas['6.1.01']) == ('0.00', '0.00', '0.00', '50.00', '0.00', '50.00', '0.00')
            # Desde el día siguiente al corte: la apertura ya está en el saldo anterior (líneas del 1 al 15 de marzo).
            filas = por_codigo(leer(f, BALANCE, desde='2026-03-16', hasta='2026-04-30'))
            assert importes(filas['1.1.01']) == ('10000.00', '0.00', '0.00', '30.00', '50.00', '9980.00', '0.00')
            assert importes(filas['3.1.01']) == ('-9000.00', '0.00', '0.00', '0.00', '30.00', '0.00', '9030.00')
            # Marzo entero, por los acumulados.
            filas = por_codigo(leer(f, BALANCE, desde='2026-03-01', hasta='2026-03-31'))
            assert importes(filas['1.1.01']) == ('0.00', '10000.00', '0.00', '0.00', '50.00', '9950.00', '0.00')
            datos = del_mayor(f, 'caja', desde='2026-03-10', hasta='2026-03-31')
            assert datos['apertura'] == {'debe': '10000.00', 'haber': '0.00', 'en_rango': True}
            assert [(m['asiento']['tipo'], m['saldo']) for m in datos['movimientos']] == [('apertura', '10000.00'),
                                                                                          ('manual', '9950.00')]

    def test_grupos_suman_a_sus_hijas_y_los_totales_solo_las_de_movimiento(self, api):
        operacion_posterior(api)
        datos = leer(api, BALANCE, **ENERO)
        filas = datos['filas']
        assert len(filas) == len(ac.PLAN_MINIMO)
        for grupo in (f for f in filas if f['cuenta']['tipo'] == 'grupo'):
            hijas = [f for f in filas if f['cuenta']['padre_id'] == grupo['cuenta']['id']]
            assert hijas, grupo['cuenta']['codigo']
            for campo in ('saldo_anterior', 'apertura_debe', 'apertura_haber', 'debe', 'haber'):
                assert Decimal(grupo[campo]) == sum((Decimal(h[campo]) for h in hijas), CERO), (grupo['cuenta']['codigo'], campo)
            assert saldo_de(grupo) == sum((saldo_de(h) for h in hijas), CERO)
        de_movimiento = [f for f in filas if f['cuenta']['tipo'] == 'movimiento']
        for campo in ('debe', 'haber', 'saldo_deudor', 'saldo_acreedor'):
            assert Decimal(datos['totales'][campo]) == sum((Decimal(f[campo]) for f in de_movimiento), CERO)
        assert Decimal(datos['totales']['debe']) * 2 == sum((Decimal(f['debe']) for f in filas), CERO)

    def test_orden_de_arbol_y_nivel(self, api):
        operacion_posterior(api)
        grupo = Cuenta.objects.create(codigo='ZZ', nombre='CUENTAS DE ORDEN FICTICIAS', tipo='grupo', clase='activo')
        Cuenta.objects.create(codigo='AA.01', nombre='Orden ficticia', tipo='movimiento', clase='activo', padre=grupo)
        datos = leer(api, BALANCE, **ENERO)
        codigos = [f['cuenta']['codigo'] for f in datos['filas']]
        assert codigos == [c for _, c, *_ in ac.PLAN_MINIMO] + ['ZZ', 'AA.01']   # la hija debajo de su grupo, no por código
        assert [f['cuenta']['nivel'] for f in datos['filas']][-2:] == [1, 2]
        raices = leer(api, BALANCE, nivel='1', **ENERO)
        assert [f['cuenta']['codigo'] for f in raices['filas']] == ['1', '2', '3', '4', '5', '6', 'ZZ']
        assert (raices['nivel'], raices['niveles'], raices['totales'], raices['cuadra']) == (1, 2, datos['totales'], True)
        assert leer(api, BALANCE, nivel='2', **ENERO)['filas'] == datos['filas']

    def test_solo_con_saldo(self, api):
        operacion_posterior(api)
        # Caja: saldo anterior cero, un movimiento en enero que la deja en cero: tiene movimientos, se muestra.
        ac.contabilizar(api.empresa, [(api.c['caja'], 70, 0), (api.c['bancos'], 0, 70)], fecha=date(2026, 1, 20))
        ac.contabilizar(api.empresa, [(api.c['bancos'], 70, 0), (api.c['caja'], 0, 70)], fecha=date(2026, 1, 21))
        todas = leer(api, BALANCE, **ENERO)
        con_saldo = leer(api, BALANCE, solo_con_saldo='1', **ENERO)
        assert [f['cuenta']['codigo'] for f in con_saldo['filas']] == [
            '1', '1.1.01', '1.1.02', '1.1.03', '1.1.04', '2', '2.1.01', '3', '3.1.01', '3.1.02']
        assert importes(por_codigo(con_saldo)['1.1.01']) == ('0.00', '0.00', '0.00', '70.00', '70.00', '0.00', '0.00')
        assert con_saldo['totales'] == todas['totales'] and len(todas['filas']) == len(ac.PLAN_MINIMO)
        assert leer(api, BALANCE, solo_con_saldo='0', **ENERO)['filas'] == todas['filas']
        assert leer(api, BALANCE, solo_con_saldo='true', **ENERO)['filas'] == con_saldo['filas']
        # Un grupo cuyas hijas se compensan (+50 y −50, sin movimientos en el rango) suma cero, pero se muestra con ellas.
        grupo = Cuenta.objects.create(codigo='9', nombre='ORDEN FICTICIO', tipo='grupo', clase='activo')
        deudora = Cuenta.objects.create(codigo='9.01', nombre='Orden deudora', tipo='movimiento', clase='activo', padre=grupo)
        acreedora = Cuenta.objects.create(codigo='9.02', nombre='Orden acreedora', tipo='movimiento', clase='activo', padre=grupo)
        ac.contabilizar(api.empresa, [(deudora, 50, 0), (acreedora, 0, 50)], fecha=date(2026, 1, 25))
        febrero = por_codigo(leer(api, BALANCE, solo_con_saldo='1', desde='2026-02-01', hasta='2026-02-28'))
        assert importes(febrero['9']) == ('0.00',) * 7
        assert (febrero['9.01']['saldo_anterior'], febrero['9.02']['saldo_anterior']) == ('50.00', '-50.00')

    def test_rango_a_mitad_de_mes(self, api):
        operacion_posterior(api)
        filas = por_codigo(leer(api, BALANCE, desde='2026-01-12', hasta='2026-01-31'))
        assert importes(filas['1.1.02']) == ('5500.00', '0.00', '0.00', '100.00', '0.00', '5600.00', '0.00')
        assert importes(filas['1.1.03']) == ('2500.00', '0.00', '0.00', '0.00', '0.00', '2500.00', '0.00')
        datos = leer(api, BALANCE, desde='2026-01-01', hasta='2026-01-12')
        filas = por_codigo(datos)
        assert importes(filas['1.1.02']) == ('5000.00', '0.00', '0.00', '500.00', '0.00', '5500.00', '0.00')
        assert importes(filas['3.1.01']) == ('-6500.00', '0.00', '0.00', '0.00', '0.00', '0.00', '6500.00')
        assert (datos['totales']['debe'], datos['totales']['haber'], datos['cuadra']) == ('500.00', '500.00', True)
        # Los dos bordes en el mismo mes, sin nada dentro.
        dentro = leer(api, BALANCE, desde='2026-01-11', hasta='2026-01-14')
        assert importes(por_codigo(dentro)['1.1.02']) == ('5500.00', '0.00', '0.00', '0.00', '0.00', '5500.00', '0.00')
        assert (dentro['totales']['debe'], dentro['cuadra']) == ('0.00', True)
        # Varios meses con los dos bordes cortados.
        largo = por_codigo(leer(api, BALANCE, desde='2025-12-15', hasta='2026-02-10'))
        assert importes(largo['1.1.02']) == ('0.00', '5000.00', '0.00', '600.00', '0.00', '5600.00', '0.00')

    @pytest.mark.parametrize('consulta, campos', [
        ('nivel=0', ['nivel']), ('nivel=abc', ['nivel']), ('nivel=100', ['nivel']), ('solo_con_saldo=quizas', ['solo_con_saldo']),
        ('desde=2026-02-30', ['desde']), ('desde=2026-02-01&hasta=2026-01-31', ['hasta']),
        ('desde=x&nivel=-1&solo_con_saldo=2', ['desde', 'nivel', 'solo_con_saldo']),
    ])
    def test_400_por_campo(self, api, consulta, campos):
        respuesta = api.client.get(f'{BALANCE}?{consulta}')
        assert respuesta.status_code == 400 and respuesta.json()['codigo'] == 'validacion', respuesta.content
        assert sorted(respuesta.json()['errores']) == campos


# ---------------------------------------------------------------- coherencia

RANGOS = (('2026-01-01', '2026-01-31'), ('2025-12-01', '2026-01-31'), ('2026-01-12', '2026-02-28'), ('2025-12-31', '2026-01-10'),
          ('2025-11-01', '2025-12-30'), ('2026-01-01', '2026-12-31'))


def acumulado_hasta(cuenta, hasta):
    """Σ(debe − haber) de SaldoCuentaMes de la cuenta hasta el mes de `hasta` (un fin de mes)."""
    meses = SaldoCuentaMes.objects.filter(cuenta=cuenta).filter(mayor._hasta_el_mes(hasta))
    total = meses.aggregate(d=Sum('debe'), h=Sum('haber'))
    return mayor.centavos(total['d']) - mayor.centavos(total['h'])


def comprobar_coherencia(f):
    for desde, hasta in RANGOS:
        balance = leer(f, BALANCE, desde=desde, hasta=hasta)
        assert balance['cuadra'] is True, (desde, hasta)
        diario = leer(f, DIARIO, desde=desde, hasta=hasta, por_pagina=500)
        filas = {fila['cuenta']['id']: fila for fila in balance['filas']}
        for cuenta in Cuenta.objects.filter(tipo='movimiento'):
            fila, datos = filas[cuenta.pk], leer(f, MAYOR, cuenta=cuenta.pk, desde=desde, hasta=hasta, por_pagina=500)
            assert Decimal(datos['saldo_final']) == saldo_de(fila), (cuenta.codigo, desde, hasta)
            assert datos['saldo_anterior'] == fila['saldo_anterior'], (cuenta.codigo, desde, hasta)
            assert Decimal(datos['totales']['debe']) == Decimal(fila['debe']) + Decimal(fila['apertura_debe'])
            assert Decimal(datos['totales']['haber']) == Decimal(fila['haber']) + Decimal(fila['apertura_haber'])
            if datos['movimientos']:
                assert datos['movimientos'][-1]['saldo'] == datos['saldo_final']
            del_diario = [linea for asiento in diario['asientos'] for linea in asiento['lineas'] if linea['cuenta']['id'] == cuenta.pk]
            assert sum((Decimal(l['debe']) for l in del_diario), CERO) == Decimal(datos['totales']['debe'])
            assert sum((Decimal(l['haber']) for l in del_diario), CERO) == Decimal(datos['totales']['haber'])
            if date.fromisoformat(hasta) == mayor.ultimo_del_mes(date.fromisoformat(hasta)):
                assert Decimal(datos['saldo_final']) == acumulado_hasta(cuenta, date.fromisoformat(hasta)), cuenta.codigo


class TestCoherencia:

    def test_mayor_balance_acumulados_y_diario_tras_la_operacion_posterior_y_un_reverso(self, api):
        _, _, manual = operacion_posterior(api)
        comprobar_coherencia(api)
        reverso, _ = ac.reversar(api.empresa, manual, fecha=date(2026, 1, 20))
        comprobar_coherencia(api)
        bancos = del_mayor(api, 'bancos', **ENERO)
        assert [(m['asiento']['estado'], m['saldo']) for m in bancos['movimientos']] == [
            ('vigente', '5500.00'), ('reversado', '5600.00'), ('reverso', '5500.00')]
        assert bancos['movimientos'][-1]['asiento']['id'] == reverso.pk
        filas = por_codigo(leer(api, BALANCE, **ENERO))
        assert (saldo_de(filas['1.1.02']), saldo_de(filas['3.1.01'])) == (Decimal('5500'), Decimal('-6500'))


def esperado(lineas, cuenta_id, desde, hasta):
    """El balance de una cuenta calculado aquí, línea por línea: `(anterior, apertura_debe, apertura_haber, debe, haber)`."""
    anterior = apertura_debe = apertura_haber = debe = haber = CERO
    for linea in lineas:
        if linea.cuenta_id != cuenta_id or linea.fecha > hasta:
            continue
        if linea.fecha < desde:
            anterior += linea.debe - linea.haber
            continue
        asiento = linea.asiento
        if asiento.tipo == 'apertura' or (asiento.tipo == 'reverso' and asiento.reversa_de.tipo == 'apertura'):
            apertura_debe, apertura_haber = apertura_debe + linea.debe, apertura_haber + linea.haber
        else:
            debe, haber = debe + linea.debe, haber + linea.haber
    return tuple(f'{v:.2f}' for v in (anterior, apertura_debe, apertura_haber, debe, haber))


@pytest.mark.parametrize('semilla', [5, 2026])
def test_propiedad_secuencia_aleatoria(client, empresa, semilla):
    """Asientos, reversos y la apertura reversada y vuelta a contabilizar, al azar entre noviembre de 2025 y octubre de 2026;
    para rangos al azar (a mitad de mes, entre meses, con el corte dentro o fuera), cada fila del balance es lo que dicen
    las líneas, el balance cuadra y el mayor de cada cuenta termina donde su fila."""
    azar = random.Random(semilla)
    c = ac.plan_minimo(empresa)
    ac.inicio_directo(empresa, CORTE)
    movimiento = [c[n] for n in ('caja', 'bancos', 'clientes', 'inventario', 'proveedores', 'capital', 'ventas', 'gastos_generales')]

    def apertura():
        importe = Decimal(azar.randint(100, 900000)) / 100
        return ac.contabilizar(empresa, [(c['caja'], importe, 0), (c['bancos'], importe, 0), (c['capital'], 0, importe * 2)],
                               tipo='apertura', fecha=CORTE, concepto='Apertura de prueba', motivo='',
                               origen=('apertura', azar.randint(1, 10 ** 6), 'confirmacion'))
    abierta = apertura()
    for paso in range(45):
        accion = azar.random()
        with company_context(empresa):
            vigentes = list(Asiento.objects.filter(reversado_por__isnull=True).exclude(tipo__in=('reverso', 'apertura'))
                            .values_list('pk', flat=True))
        if accion < 0.06 or paso == 20:   # al menos una vez: la apertura reversada y otra vez contabilizada
            ac.reversar(empresa, abierta, fecha=date(2026, azar.randint(1, 10), azar.randint(1, 28)))
            abierta = apertura()
            continue
        if accion < 0.25 and vigentes:
            with company_context(empresa):
                original = Asiento.objects.get(pk=azar.choice(vigentes))
            ac.reversar(empresa, original, fecha=original.fecha + timedelta(days=azar.randint(0, 20)))
            continue
        cuentas_del_asiento = azar.sample(movimiento, azar.randint(2, 4))
        importes_ = [Decimal(azar.randint(1, 100000)) / 100 for _ in cuentas_del_asiento[1:]]
        filas = [(cuenta, imp, 0) for cuenta, imp in zip(cuentas_del_asiento[1:], importes_)]
        filas.append((cuentas_del_asiento[0], 0, sum(importes_)))
        ac.contabilizar(empresa, filas, tipo=azar.choice(['manual', 'ajuste']), fecha=date(2026, azar.randint(1, 10), azar.randint(1, 28)))
    entrar(client, empresa)
    f = SimpleNamespace(client=client, empresa=empresa, c=c)
    with company_context(empresa):
        lineas = list(LineaAsiento.objects.select_related('asiento__reversa_de'))
        assert any(l.asiento.tipo == 'reverso' and l.asiento.reversa_de.tipo == 'apertura' for l in lineas)
        for _ in range(12):
            desde = date(2025, 11, 1) + timedelta(days=azar.randint(0, 340))
            hasta = desde + timedelta(days=azar.randint(0, 200))
            balance = leer(f, BALANCE, desde=desde.isoformat(), hasta=hasta.isoformat())
            assert balance['cuadra'] is True, (desde, hasta)
            for fila in balance['filas']:
                if fila['cuenta']['tipo'] == 'movimiento':
                    assert importes(fila)[:5] == esperado(lineas, fila['cuenta']['id'], desde, hasta), (fila['cuenta'], desde, hasta)
            for cuenta in azar.sample(movimiento, 2):
                datos = leer(f, MAYOR, cuenta=cuenta.pk, desde=desde.isoformat(), hasta=hasta.isoformat(), por_pagina=7,
                             pagina=azar.randint(1, 3))
                assert Decimal(datos['saldo_final']) == saldo_de(por_codigo(balance)[cuenta.codigo]), (cuenta.codigo, desde, hasta)


# ---------------------------------------------------------------- provisionalidad

def causas(datos):
    return [d['codigo'] for d in datos['causas_detalle']]


class TestProvisionalidad:

    def test_tras_el_corte_motor_pendiente_y_antes_nada(self, api):
        operacion_posterior(api)
        for ruta, extra in ((MAYOR, {'cuenta': api.c['bancos'].pk}), (BALANCE, {})):
            assert causas(leer(api, ruta, **extra, **ENERO)) == ['motor_pendiente']
            antes = leer(api, ruta, desde='2025-12-01', hasta='2025-12-31', **extra)
            assert (antes['provisional'], antes['causas'], antes['causas_detalle']) == (False, [], [])

    def test_apertura_sin_confirmar(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        ac.apertura_con_cartera(empresa, cuentas, confirmada=False)
        entrar(client, empresa)
        f = SimpleNamespace(client=client, empresa=empresa, c=cuentas)
        assert causas(leer(f, BALANCE, **ENERO)) == ['apertura_sin_confirmar', 'motor_pendiente']
        diciembre = del_mayor(f, 'bancos', desde='2025-12-01', hasta='2025-12-31')
        assert (causas(diciembre), diciembre['saldo_final'], diciembre['movimientos']) == (['apertura_sin_confirmar'], '0.00', [])

    def test_un_borrador_en_el_rango_y_al_descartarlo(self, api):
        borrador = ac.asiento_manual(api.empresa, [(api.c['bancos'], 80, 0), (api.c['capital'], 0, 80)], fecha=date(2026, 1, 20))
        for ruta, extra in ((MAYOR, {'cuenta': api.c['bancos'].pk}), (BALANCE, {})):
            datos = leer(api, ruta, **extra, **ENERO)
            assert causas(datos) == ['pendientes_de_confirmar', 'motor_pendiente']
            assert datos['causas_detalle'][0] == {'codigo': 'pendientes_de_confirmar', 'cantidad': 1,
                                                  'texto': reportes.CAUSAS['pendientes_de_confirmar'].texto}
            assert causas(leer(api, ruta, desde='2026-02-01', hasta='2026-02-28', **extra)) == ['motor_pendiente']
        assert del_mayor(api, 'bancos', **ENERO)['saldo_final'] == '5000.00'   # un borrador no está en el libro
        Contabilizacion.objects.filter(pk=borrador.pk).update(estado='descartado')
        assert causas(leer(api, BALANCE, **ENERO)) == ['motor_pendiente']


# ---------------------------------------------------------------- consultas

def consultas(f, ruta, **consulta):
    with CaptureQueriesContext(connection) as capturadas:
        leer(f, ruta, **consulta)
    return len(capturadas.captured_queries)


def test_numero_de_consultas_constante_con_10_y_con_1000_asientos(api):
    def medir():
        bancos = api.c['bancos'].pk
        return (consultas(api, MAYOR, cuenta=bancos, desde='2026-01-01', hasta='2026-03-31'),
                consultas(api, MAYOR, cuenta=bancos, desde='2026-01-15', hasta='2026-03-31', por_pagina=5, pagina=2),
                consultas(api, BALANCE, desde='2026-01-01', hasta='2026-03-31'),
                consultas(api, BALANCE, desde='2026-01-15', hasta='2026-03-20'))

    def asientos(n, desde):
        for i in range(desde, desde + n):
            contrapartida = api.c['capital'] if i % 2 else api.c['ventas']
            ac.contabilizar(api.empresa, [(api.c['bancos'], 1 + i % 7, 0), (contrapartida, 0, 1 + i % 7)],
                            fecha=date(2026, 1 + i % 3, 1 + i % 28))
    asientos(10, 0)
    con_diez = medir()
    asientos(990, 10)
    assert medir() == con_diez
    assert Asiento.objects.exclude(tipo='apertura').count() == 1000


# ---------------------------------------------------------------- roles y negativas comunes

class TestRolesYNegativas:

    @pytest.mark.parametrize('rol, estado', [
        (ROLE_OWNER, 200), (ROLE_ADMIN, 200), (ROLE_ACCOUNTANT, 200), (ROLE_READONLY, 200), (ROLE_SELLER, 403), (ROLE_CLIENT, 403),
    ])
    def test_matriz_de_roles(self, client, r, rol, estado):
        entrar(client, r.empresa, rol)
        for url in (f'{MAYOR}?cuenta={r.c["bancos"].pk}', BALANCE):
            respuesta = client.get(f'{url}{"&" if "?" in url else "?"}empresa={r.empresa.pk}')
            assert respuesta.status_code == estado, (rol, url)
            if estado == 403:
                assert respuesta.json()['codigo'] == 'sin_permiso' and respuesta.json()['permisos'] == ['view_asiento']

    def test_dos_empresas_y_pestana_vieja(self, api, empresa_b):
        from django.contrib.auth.models import Group
        operacion_posterior(api)
        otras = ac.plan_minimo(empresa_b)
        ac.apertura_confirmada(empresa_b, otras, importe='777.00')
        usuario = helpers.crear_usuario('mayor.dos.empresas', api.empresa, ROLE_OWNER)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        helpers.iniciar_sesion(api.client, usuario, empresa=api.empresa)
        # La empresa A no ve nada de la B: ni su cuenta, ni sus importes.
        respuesta = api.client.get(MAYOR, {'cuenta': otras['caja'].pk, 'empresa': api.empresa.pk})
        assert respuesta.status_code == 400 and respuesta.json()['errores'] == {'cuenta': ['La cuenta no existe o es de otra empresa.']}
        a = leer(api, BALANCE, **ENERO)
        assert {f['cuenta']['id'] for f in a['filas']} == {c.pk for c in api.c.values()}
        assert a['totales']['saldo_deudor'] == '10100.00'
        # Otra pestaña cambia a la B: la de A recibe 409 y no ve datos de ninguna.
        api.client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        for url, consulta in ((MAYOR, {'cuenta': api.c['bancos'].pk}), (BALANCE, {})):
            respuesta = api.client.get(url, {'empresa': api.empresa.pk, **consulta, **ENERO})
            assert respuesta.status_code == 409 and respuesta.json()['codigo'] == 'empresa_cambiada', url
        b = SimpleNamespace(client=api.client, empresa=empresa_b, c=otras)
        balance_b = leer(b, BALANCE, desde='2025-12-01', hasta='2026-01-31')
        assert {f['cuenta']['id'] for f in balance_b['filas']} == {c.pk for c in otras.values()}
        assert balance_b['totales']['apertura_debe'] == balance_b['totales']['saldo_deudor'] == '777.00'
        assert del_mayor(b, 'caja', desde='2025-12-01', hasta='2026-01-31')['saldo_final'] == '777.00'
        respuesta = api.client.get(MAYOR, {'cuenta': api.c['bancos'].pk, 'empresa': empresa_b.pk})
        assert respuesta.status_code == 400 and 'cuenta' in respuesta.json()['errores']

    def test_metodo(self, api):
        for url in (MAYOR, BALANCE):
            respuesta = api.client.post(f'{url}?empresa={api.empresa.pk}', {'empresa': api.empresa.pk})
            assert respuesta.status_code == 405 and respuesta.json()['codigo'] == 'metodo' and respuesta['Allow'] == 'GET', url

    def test_plan_vencido_se_consulta(self, api):
        from core.suscripciones.models import SubscriptionPeriod
        SubscriptionPeriod.objects.filter(company=api.empresa).update(ends_at=timezone.now() - timedelta(days=1))
        assert del_mayor(api, 'bancos', **ENERO)['saldo_final'] == '5000.00'
        assert leer(api, BALANCE, **ENERO)['cuadra'] is True

    def test_complemento_cerrado(self, api, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        for url in (f'{MAYOR}?cuenta={api.c["bancos"].pk}&empresa={api.empresa.pk}', f'{BALANCE}?empresa={api.empresa.pk}'):
            respuesta = api.client.get(url)
            assert respuesta.status_code == 403 and respuesta['Content-Type'].startswith('application/json'), url
            assert respuesta.json()['codigo'] == 'complemento_pendiente' and respuesta.json()['causa'] == 'licencia', url
