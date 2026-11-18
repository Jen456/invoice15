"""Cobertura (paquete P3 del recorrido contable) en PostgreSQL con transacciones reales y la seguridad por filas forzada:

- lo que la cobertura calcula y lo que se declara queda en su empresa: dos empresas ficticias (DEMOSTRACIÓN y OTRA-DEMO)
  con su apertura y su cartera; las consultas agregadas (conteos con filtro, el saldo inicial del kardex con `Exists` sobre
  el kardex, las partidas del extracto, los hechos por mes) de una no ven nada de la otra, y lo declarado en una no se ve
  ni se cuenta en la otra, tampoco por SQL sin filtro de empresa;
- el saldo al corte de una cuenta por cobrar vinculada (`vinculo_no_concilia`, saldos_operativos) se lee en su empresa:
  la de otra empresa no se ve y es un vínculo roto;
- dos declaraciones a la vez del mismo mes y ámbito con la misma versión: una escribe y la otra recibe `version` (el
  candado del libro las pone en fila), con una sola fila y una sola auditoría;
- dos declaraciones a la vez de meses distintos: las dos escriben.

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base. Datos ficticios."""
import json
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, cobertura
from core.contabilidad.models import AuxiliarApertura, CoberturaPeriodo, MovimientoManual, PartidaBancoApertura
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER, AuditLog
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta')


def preparar(nombre):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'cobertura.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    return empresa, usuarios, ac.plan_minimo(empresa)


def resultado(funcion):
    """'ok' o el `codigo` de la negativa del servicio."""
    try:
        funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'ok'


def contar(tabla):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT count(*) FROM {connection.ops.quote_name(tabla)}')   # sin filtro de empresa, a propósito
        return cursor.fetchone()[0]


def consultar(empresa, usuario):
    with company_context(empresa):
        return cobertura.consultar(ac.peticion(usuario, empresa, 'get'), {'anio': '2026'})


def declarar(empresa, usuario, **datos):
    cuerpo = {'version': 0, 'mes': '2026-02', 'ambito': 'inventario', 'estado': 'parcial', 'fuente_tipo': 'aplicacion',
              'fuente': 'Kardex de la aplicación', **datos}
    with company_context(empresa):
        return cobertura.declarar(ac.peticion(usuario, empresa), cuerpo)


def test_lo_calculado_y_lo_declarado_quedan_en_su_empresa():
    demo, (usuario, _), cuentas = preparar('DEMOSTRACIÓN')
    otra, (usuario_b, _), cuentas_b = preparar('OTRA-DEMO')
    producto, producto_b = helpers.crear_producto(demo, 'PGC01'), helpers.crear_producto(otra, 'PGC01')
    de_demo = ac.apertura_con_cartera(demo, cuentas, producto=producto)
    de_otra = ac.apertura_con_cartera(otra, cuentas_b, producto=producto_b)
    # En DEMOSTRACIÓN: el banco con su extracto y una partida que lo explica, el saldo inicial del kardex reemplazado por
    # otro posterior y un cobro de febrero sin contabilizar. En OTRA-DEMO, nada de eso.
    aux = ac.auxiliar_de_banco(demo, de_demo['lineas']['bancos'], '5000.00', saldo_extracto=Decimal('4800.00'),
                               fecha_extracto=date(2025, 12, 31))
    with company_context(demo):
        PartidaBancoApertura.objects.create(auxiliar=aux, tipo='deposito_transito', sentido='ingreso', fecha=date(2025, 12, 30),
                                            importe=Decimal('200.00'), creado_por_nombre='x')
        movimientos = [MovimientoManual.objects.create(clave=ac.clave('kardex'), producto=producto, tipo='saldo_inicial',
                                                       fecha=fecha, cantidad=10, costo_unitario=Decimal('200'),
                                                       documento='Apertura (ficticia)')
                       for fecha in (date(2026, 1, 1), date(2026, 3, 1))]
        AuxiliarApertura.objects.filter(pk=de_demo['producto'].pk).update(movimiento_kardex=movimientos[0])
    ac.auxiliar_de_banco(otra, de_otra['lineas']['bancos'], '5000.00')
    ac.aplicacion(demo, de_demo['facturas'][0], '100.00', fecha=date(2026, 2, 10), contrapartida=cuentas['caja'])

    datos, datos_b = consultar(demo, usuario), consultar(otra, usuario_b)
    assert (datos['ambitos']['bancos']['estado'], datos_b['ambitos']['bancos']['estado']) == ('conciliada', 'parcial')
    assert [c['codigo'] for c in datos_b['ambitos']['bancos']['causas_detalle']] == ['extracto_faltante']
    assert [c['codigo'] for c in datos['ambitos']['inventario']['causas_detalle']] == ['kardex_reemplazado']
    assert datos_b['ambitos']['inventario']['estado'] == 'conciliada'
    febrero, febrero_b = datos['periodos'][1]['ambitos']['cartera'], datos_b['periodos'][1]['ambitos']['cartera']
    assert (febrero['hechos']['aplicaciones_sin_contabilizar'], febrero_b['hechos']['aplicaciones_sin_contabilizar']) == (1, 0)
    assert (febrero['contradicen'], febrero_b['contradicen']) == (['aplicaciones_sin_contabilizar'], [])
    assert datos['ambitos']['cartera']['cuentas'][0]['linea_id'] == de_demo['lineas']['clientes'].pk
    assert datos_b['ambitos']['cartera']['cuentas'][0]['linea_id'] == de_otra['lineas']['clientes'].pk

    # lo declarado en DEMOSTRACIÓN no se ve ni se cuenta en OTRA-DEMO (tampoco la versión), ni por SQL sin filtro
    assert declarar(demo, usuario)['declaracion']['version'] == 1
    assert resultado(lambda: declarar(otra, usuario_b, version=1)) == 'version'
    assert declarar(otra, usuario_b, estado='pendiente')['declaracion']['version'] == 1
    with company_context(demo):
        assert contar('contabilidad_coberturaperiodo') == 1
        propia = CoberturaPeriodo.objects.get()
        assert (propia.estado, propia.version) == ('parcial', 1)
    with company_context(otra):
        assert contar('contabilidad_coberturaperiodo') == 1
        assert CoberturaPeriodo.objects.filter(pk=propia.pk).first() is None
        with connection.cursor() as cursor:
            cursor.execute('UPDATE contabilidad_coberturaperiodo SET estado = %s WHERE id = %s', ['conciliada', propia.pk])
            assert cursor.rowcount == 0
    assert consultar(otra, usuario_b)['periodos'][1]['ambitos']['inventario']['estado'] == 'pendiente'
    assert consultar(demo, usuario)['periodos'][1]['ambitos']['inventario']['estado'] == 'parcial'
    assert [AuditLog.objects.filter(company=e, action='cobertura_declarada').count() for e in (demo, otra)] == [1, 1]


def test_el_saldo_al_corte_de_un_vinculo_se_lee_en_su_empresa():
    """`vinculo_no_concilia` lee la cuenta por cobrar en la operación (saldos_operativos) con la seguridad por filas: en
    DEMOSTRACIÓN, la factura de 1 000 vinculada a una cuenta con un abono de 100 anterior al corte no concilia; en OTRA-DEMO,
    la misma cuenta (de DEMOSTRACIÓN) no se ve: es un vínculo roto, no uno que no concilia."""
    from core.pos.models import CtasCollect, PaymentsCtaCollect
    from core.tenancy.models import ROLE_CLIENT
    demo, (usuario, _), cuentas = preparar('DEMOSTRACIÓN')
    otra, (usuario_b, _), cuentas_b = preparar('OTRA-DEMO')
    Group.objects.get_or_create(name=ROLE_CLIENT)
    de_demo = ac.apertura_con_cartera(demo, cuentas, confirmada=False)
    de_otra = ac.apertura_con_cartera(otra, cuentas_b, confirmada=False)
    cliente = helpers.crear_cliente(f'cobertura.pg.cliente.{demo.pk}', demo, '0912345672', '0990000007')
    venta = helpers.crear_venta(demo, cliente, usuario, helpers.crear_producto(demo, 'PGC02'))
    with company_context(demo):
        cxc = CtasCollect.objects.create(sale=venta, debt=Decimal('1000.00'), saldo=Decimal('1000.00'))
        PaymentsCtaCollect.objects.create(ctas_collect=cxc, valor=Decimal('100.00'), date_joined=date(2025, 12, 15),
                                          tipo='cobro', medio_pago='efectivo')
        AuxiliarApertura.objects.filter(pk=de_demo['facturas'][1].pk).update(cxc_id=cxc.pk,
                                                                             vinculo_saldo_corte=Decimal('1000.00'))
    with company_context(otra):
        AuxiliarApertura.objects.filter(pk=de_otra['facturas'][1].pk).update(cxc_id=cxc.pk,
                                                                             vinculo_saldo_corte=Decimal('1000.00'))

    def causas(empresa, usuario_):
        return [c['codigo'] for c in consultar(empresa, usuario_)['ambitos']['cartera']['cuentas'][0]['causas']]
    assert causas(demo, usuario) == ['vencimiento_faltante', 'vinculo_no_concilia']
    assert causas(otra, usuario_b) == ['vencimiento_faltante', 'vinculo_roto']


def test_dos_declaraciones_a_la_vez_del_mismo_mes():
    empresa, usuarios, cuentas = preparar('DEMOSTRACIÓN')
    ac.apertura_confirmada(empresa, cuentas)

    def declarar_(usuario, estado):
        return lambda: resultado(lambda: declarar(empresa, usuario, estado=estado))
    resultados, errores = ac.en_paralelo([declarar_(usuarios[0], 'parcial'), declarar_(usuarios[1], 'conciliada')])
    assert errores == [] and sorted(resultados) == ['ok', 'version']
    with company_context(empresa):
        assert list(CoberturaPeriodo.objects.values_list('version', flat=True)) == [1]
    assert AuditLog.objects.filter(company=empresa, action='cobertura_declarada').count() == 1


def test_dos_declaraciones_a_la_vez_de_meses_distintos():
    empresa, usuarios, cuentas = preparar('DEMOSTRACIÓN')
    ac.apertura_confirmada(empresa, cuentas)

    def declarar_(usuario, mes):
        return lambda: resultado(lambda: declarar(empresa, usuario, mes=mes))
    resultados, errores = ac.en_paralelo([declarar_(usuarios[0], '2026-02'), declarar_(usuarios[1], '2026-03')])
    assert errores == [] and resultados == ['ok', 'ok']
    with company_context(empresa):
        assert sorted(CoberturaPeriodo.objects.values_list('mes', 'version')) == [(2, 1), (3, 1)]
