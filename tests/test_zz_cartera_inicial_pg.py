"""Cartera inicial en PostgreSQL con transacciones reales (paquete P4; bloque 2, Parte D): el registro bloquea la fila raíz
del linaje del documento antes de mirar su saldo y la clave, así que

- dos cobros a la vez que juntos superan el saldo: entra uno y el otro recibe 400 `importe_excede`, con un solo asiento;
- la misma clave dos veces a la vez: un cobro, un expediente y un asiento (el segundo es `repetido`);
- dos anulaciones a la vez: una anula y reversa, la otra recibe 409 `ya_anulado` (un solo reverso);
- lo que escribe la cartera de DEMOSTRACIÓN no se ve ni se cambia desde OTRA-DEMO (seguridad por filas, por SQL sin filtro).

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api
from core.contabilidad import cartera_inicial as servicio
from core.contabilidad.models import AplicacionAuxiliar, Asiento, Contabilizacion
from core.tenancy.context import company_context, platform_scope
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'add_aplicacionauxiliar',
           'change_aplicacionauxiliar', 'view_cuenta')


def preparar(nombre='DEMOSTRACIÓN'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'cartera.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    cuentas = ac.plan_minimo(empresa)
    cartera = ac.apertura_con_cartera(empresa, cuentas, usuario=usuarios[0])
    return empresa, usuarios, cuentas, cartera


def resultado(funcion):
    """('ok', repetido) o el `codigo` de la negativa del servicio."""
    try:
        datos = funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return ('ok', datos[1]) if isinstance(datos, tuple) else 'ok'


def registrar(empresa, usuario, auxiliar, datos):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: servicio.registrar(ac.peticion(usuario, empresa), auxiliar.pk, datos))
    return tarea


def anular(empresa, usuario, aplicacion_id):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: servicio.anular(ac.peticion(usuario, empresa), aplicacion_id,
                                                     {'motivo': 'Se registró dos veces.'}))
    return tarea


def cobro(cuentas, clave, importe):
    return {'clave': clave, 'fecha': '2026-01-15', 'importe': importe, 'medio': 'transferencia', 'referencia': 'TRX-PG',
            'cuenta_contrapartida_id': cuentas['bancos'].pk}


def como_quedo(empresa):
    with company_context(empresa):
        return (AplicacionAuxiliar.objects.filter(estado='vigente').count(),
                Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar').count(),
                Asiento.objects.filter(tipo='origen').count(), Asiento.objects.filter(tipo='reverso').count())


def test_dos_cobros_a_la_vez_que_juntos_superan_el_saldo():
    empresa, usuarios, cuentas, cartera = preparar()
    factura = cartera['facturas'][0]   # 2 000
    resultados, errores = ac.en_paralelo([registrar(empresa, usuarios[0], factura, cobro(cuentas, 'cartera-pg-1', '1500.00')),
                                          registrar(empresa, usuarios[1], factura, cobro(cuentas, 'cartera-pg-2', '1500.00'))])
    assert errores == [], errores
    assert sorted(map(str, resultados)) == ["('ok', False)", 'importe_excede'], resultados
    assert como_quedo(empresa) == (1, 1, 1, 0)
    with company_context(empresa):
        assert servicio.saldo_de(factura)[1] == 500


def test_la_misma_clave_a_la_vez_es_un_solo_cobro():
    empresa, usuarios, cuentas, cartera = preparar()
    factura = cartera['facturas'][0]
    envio = cobro(cuentas, 'cartera-pg-3', '500.00')
    resultados, errores = ac.en_paralelo([registrar(empresa, usuarios[0], factura, envio),
                                          registrar(empresa, usuarios[0], factura, envio)])
    assert errores == [], errores
    assert sorted(resultados) == [('ok', False), ('ok', True)], resultados
    assert como_quedo(empresa) == (1, 1, 1, 0)
    with company_context(empresa):
        assert Contabilizacion.objects.get(origen_tipo='aplicacion_auxiliar').estado == 'confirmado'


def test_dos_anulaciones_a_la_vez_un_solo_reverso():
    empresa, usuarios, cuentas, cartera = preparar()
    with company_context(empresa):
        datos, _ = servicio.registrar(ac.peticion(usuarios[0], empresa), cartera['facturas'][0].pk,
                                      cobro(cuentas, 'cartera-pg-4', '500.00'))
    aplicacion_id = datos['aplicacion']['id']
    resultados, errores = ac.en_paralelo([anular(empresa, usuarios[0], aplicacion_id), anular(empresa, usuarios[1], aplicacion_id)])
    assert errores == [], errores
    assert sorted(resultados) == ['ok', 'ya_anulado'], resultados
    assert como_quedo(empresa) == (0, 1, 1, 1)
    with company_context(empresa):
        expediente = Contabilizacion.objects.get(origen_tipo='aplicacion_auxiliar')
        assert (expediente.estado, expediente.anulacion_pendiente) == ('anulado', False)


def test_cada_empresa_solo_ve_y_cambia_su_cartera():
    demo, usuarios, cuentas, cartera = preparar('DEMOSTRACIÓN')
    otra, otros, de_otra, cartera_otra = preparar('OTRA-DEMO')
    with company_context(demo):
        propio, _ = servicio.registrar(ac.peticion(usuarios[0], demo), cartera['facturas'][0].pk,
                                       cobro(cuentas, 'cartera-pg-5', '500.00'))
    with company_context(otra):
        ajeno, _ = servicio.registrar(ac.peticion(otros[0], otra), cartera_otra['facturas'][1].pk,
                                      cobro(de_otra, 'cartera-pg-6', '300.00'))
    aplicacion = propio['aplicacion']['id']
    with platform_scope(), connection.cursor() as cursor:
        cursor.execute('SELECT company_id, count(*) FROM contabilidad_aplicacionauxiliar GROUP BY company_id')
        assert dict(cursor.fetchall()) == {demo.pk: 1, otra.pk: 1}
    with company_context(otra), connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM contabilidad_aplicacionauxiliar')   # sin filtro de empresa
        assert cursor.fetchone() == (1,)
        cursor.execute('SELECT count(*) FROM contabilidad_contabilizacion WHERE origen_id = %s', [aplicacion])
        assert cursor.fetchone() == (0,)
        cursor.execute('UPDATE contabilidad_aplicacionauxiliar SET referencia = %s WHERE id = %s', ['cambiada', aplicacion])
        assert cursor.rowcount == 0
        # Ni el servicio la encuentra: 404, y el saldo de su documento no cambia.
        for funcion in (lambda: servicio.anular(ac.peticion(otros[0], otra), aplicacion, {'motivo': 'Ajena.'}),
                        lambda: servicio.registrar(ac.peticion(otros[0], otra), cartera['facturas'][0].pk,
                                                   cobro(de_otra, 'cartera-pg-7', '1.00')),
                        lambda: servicio.documento(ac.peticion(otros[0], otra, 'get'), cartera['facturas'][0].pk)):
            assert resultado(funcion) == 'no_existe'
        lista = servicio.cartera(ac.peticion(otros[0], otra, 'get'), {})
        assert sorted(d['saldo'] for d in lista['cartera']) == ['700.00', '2000.00']
        assert lista['totales']['aplicado'] == '300.00'
    with company_context(demo):
        assert AplicacionAuxiliar.objects.get(pk=aplicacion).referencia == 'TRX-PG'
        assert servicio.saldo_de(cartera['facturas'][0])[1] == 1500
        assert AplicacionAuxiliar.objects.filter(pk=ajeno['aplicacion']['id']).first() is None
