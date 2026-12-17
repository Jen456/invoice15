"""Apertura en preparación en PostgreSQL con transacciones reales (bloque 2, Parte B, primera mitad): la seguridad por filas
de lo que escriben los servicios (también las líneas que mapear inserta por lotes, que no pasan por `TenantModel.save`) y
la concurrencia de crear y mapear:

- dos creaciones a la vez, sin inicio contable todavía, con claves distintas: una crea el inicio y el borrador y la otra
  recibe `apertura_existente` (el candado del libro las pone en fila; la carrera por crear la fila del candado la resuelve
  su UNIQUE);
- dos creaciones a la vez con la misma clave: una apertura y la otra `repetido`;
- dos mapeos a la vez con la misma versión: uno escribe y el otro recibe `version`, sin líneas de más;
- lo que escribe la confirmación (asiento, líneas, acumulados, ejercicio, historia) queda en su empresa;
- dos confirmaciones a la vez, con la misma clave y con claves distintas (aceptación 1, doble clic o dos personas): una
  sola apertura confirmada y un solo asiento; la otra recibe `repetido` o `apertura_confirmada` (el candado del libro las
  pone en fila);
- el auxiliar de una cuenta que cambia mientras se confirma (B2-AP-1): confirmar valida con el auxiliar de cada cuenta y
  lo fija en sus líneas con el candado tomado; cuentas.modificar toma el mismo candado antes de cambiarlo, así que espera
  a que la confirmación termine y no se cuela entre la validación y la escritura.

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json
import threading
import time

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import DatabaseError, connection, transaction

from core.contabilidad import api, apertura as servicio, cuentas as servicio_cuentas
from core.contabilidad.models import Apertura, Asiento, Cuenta, EventoApertura, InicioContable, LineaApertura
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER, AuditLog
from tests import ayudas_contables as ayudas
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta')
DATOS = {'modalidad': 'saldos', 'fecha_corte': '2025-12-31', 'fuente': 'balance_comprobacion', 'fuente_detalle': 'Balance'}


def preparar(nombre='APERTURA PG'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'apertura.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    return empresa, usuarios, ayudas.plan_minimo(empresa)


def resultado(funcion):
    """El código de lo que respondió el servicio: 'ok', 'repetido' o el `codigo` de su negativa."""
    try:
        valor = funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'repetido' if isinstance(valor, tuple) and valor[-1] is True else 'ok'


def contar(tabla):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT count(*) FROM {connection.ops.quote_name(tabla)}')   # sin filtro de empresa, a propósito
        return cursor.fetchone()[0]


def test_lo_que_escribe_la_preparacion_queda_en_su_empresa():
    empresa, (usuario, _), cuentas = preparar()
    otra, _, cuentas_b = preparar('OTRA PG')
    with company_context(empresa):
        _, apertura, _ = servicio.crear(ayudas.peticion(usuario, empresa), {'clave': ayudas.clave('rls'), **DATOS})
        servicio.mapear(ayudas.peticion(usuario, empresa), apertura.pk, {'version': 1, 'lineas': [
            {'cuenta_id': cuentas['caja'].pk, 'debe': '10.00'}, {'cuenta_id': cuentas['capital'].pk, 'haber': '10.00'}]})
    tablas = ('contabilidad_iniciocontable', 'contabilidad_apertura', 'contabilidad_lineaapertura', 'contabilidad_eventoapertura')
    with company_context(empresa):
        assert [contar(t) for t in tablas] == [1, 1, 2, 3]
    with company_context(otra):
        assert [contar(t) for t in tablas] == [0, 0, 0, 0]
        assert Apertura.objects.filter(pk=apertura.pk).first() is None
    # una línea de otra empresa no entra, ni por SQL ni por el lote de mapear (bulk_create no pasa por TenantModel.save)
    with company_context(otra):
        with pytest.raises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO contabilidad_lineaapertura (company_id, apertura_id, orden, cuenta_id, codigo_origen, '
                               'rubro_origen, detalle, es_resultado_ejercicio, incompleto_aceptado, retirada, filas_origen, nota) '
                               "VALUES (%s, %s, 9, %s, '', '', '', false, false, false, '[]', '')",
                               [empresa.pk, apertura.pk, cuentas['ventas'].pk])
        with pytest.raises(DatabaseError), transaction.atomic():
            LineaApertura.objects.bulk_create([LineaApertura(company_id=empresa.pk, apertura_id=apertura.pk, orden=10,
                                                             cuenta_id=cuentas['ventas'].pk)])
    with company_context(empresa):
        assert contar('contabilidad_lineaapertura') == 2


def test_dos_creaciones_a_la_vez_con_claves_distintas():
    empresa, usuarios, _ = preparar()

    def crear(usuario, n):
        def tarea():
            with company_context(empresa):
                return resultado(lambda: servicio.crear(ayudas.peticion(usuario, empresa), {'clave': f'crear-pg-{n:04d}', **DATOS}))
        return tarea
    resultados, errores = ayudas.en_paralelo([crear(usuario, n) for n, usuario in enumerate(usuarios)])
    assert errores == [] and sorted(resultados) == ['apertura_existente', 'ok']
    with company_context(empresa):
        assert InicioContable.objects.count() == 1 and Apertura.objects.count() == 1
        assert list(EventoApertura.objects.order_by('id').values_list('accion', flat=True)) == ['inicio_configurado', 'creada']


def test_dos_creaciones_a_la_vez_con_la_misma_clave():
    empresa, usuarios, _ = preparar()

    def crear(usuario):
        def tarea():
            with company_context(empresa):
                return resultado(lambda: servicio.crear(ayudas.peticion(usuario, empresa), {'clave': 'crear-pg-misma', **DATOS}))
        return tarea
    resultados, errores = ayudas.en_paralelo([crear(usuario) for usuario in usuarios])
    assert errores == [] and sorted(resultados) == ['ok', 'repetido']
    with company_context(empresa):
        assert Apertura.objects.count() == 1 and InicioContable.objects.count() == 1


def test_dos_mapeos_a_la_vez_con_la_misma_version():
    empresa, usuarios, cuentas = preparar()
    with company_context(empresa):
        _, apertura, _ = servicio.crear(ayudas.peticion(usuarios[0], empresa), {'clave': ayudas.clave('mapeo'), **DATOS})

    def mapear(usuario, importe):
        def tarea():
            with company_context(empresa):
                return resultado(lambda: servicio.mapear(ayudas.peticion(usuario, empresa), apertura.pk, {'version': 1, 'lineas': [
                    {'cuenta_id': cuentas['caja'].pk, 'debe': importe}, {'cuenta_id': cuentas['capital'].pk, 'haber': importe}]}))
        return tarea
    resultados, errores = ayudas.en_paralelo([mapear(usuarios[0], '10.00'), mapear(usuarios[1], '20.00')])
    assert errores == [] and sorted(resultados) == ['ok', 'version']
    with company_context(empresa):
        assert Apertura.objects.get(pk=apertura.pk).version == 2
        assert LineaApertura.objects.filter(apertura_id=apertura.pk).count() == 2
        assert EventoApertura.objects.filter(apertura_id=apertura.pk, accion='mapeada').count() == 1


def test_lo_que_escribe_la_confirmacion_queda_en_su_empresa():
    empresa, (usuario, _), cuentas = preparar()
    otra, _, _ = preparar('OTRA PG')
    ayudas.apertura_confirmada(empresa, cuentas, usuario=usuario)   # con el respaldo ficticio de las ayudas (P14)
    tablas = ('contabilidad_asiento', 'contabilidad_lineaasiento', 'contabilidad_saldocuentames',
              'contabilidad_ejerciciocontable', 'contabilidad_eventoapertura', 'contabilidad_respaldoapertura')
    with company_context(empresa):
        # historia: inicio, creada, mapeada, enviada, respaldo_subido y confirmada
        assert [contar(t) for t in tablas] == [1, 2, 2, 1, 6, 1]
        assert Asiento.objects.get().sellado is True
    with company_context(otra):
        assert [contar(t) for t in tablas] == [0, 0, 0, 0, 0, 0]


@pytest.mark.parametrize('misma_clave', [True, False])
def test_dos_confirmaciones_a_la_vez(misma_clave):
    empresa, usuarios, cuentas = preparar()
    apertura = ayudas.apertura_en_revision(empresa, [(cuentas['caja'], '10000.00', None), (cuentas['capital'], None, '10000.00')],
                                           usuario=usuarios[0])
    ayudas.subir_respaldo(empresa, apertura, usuario=usuarios[0])   # con saldos, confirmar exige un respaldo (P14)
    claves = ['confirmar-pg-misma'] * 2 if misma_clave else ['confirmar-pg-0001', 'confirmar-pg-0002']

    def confirmar(usuario, clave):
        def tarea():
            with company_context(empresa):
                return resultado(lambda: servicio.confirmar(ayudas.peticion(usuario, empresa), apertura.pk, {
                    'version': apertura.version, 'clave': clave, 'revisado': True, 'incompletos_aceptados': []}))
        return tarea
    resultados, errores = ayudas.en_paralelo([confirmar(u, c) for u, c in zip(usuarios, claves)])
    assert errores == []
    assert sorted(resultados) == sorted(['ok', 'repetido' if misma_clave else 'apertura_confirmada'])
    with company_context(empresa):
        assert list(Apertura.objects.values_list('estado', flat=True)) == ['confirmada']
        assert list(Asiento.objects.values_list('tipo', 'numero', 'total_debe')) == [('apertura', 1, 10000)]
        assert EventoApertura.objects.filter(accion='confirmada').count() == 1


@pytest.mark.tiempos
def test_el_auxiliar_de_una_cuenta_espera_a_que_termine_la_confirmacion(monkeypatch):
    empresa, usuarios, cuentas = preparar()
    Group.objects.get(name=ROLE_OWNER).permissions.add(Permission.objects.get(codename='change_cuenta'))
    caja = cuentas['caja']
    apertura = ayudas.apertura_en_revision(empresa, [(caja, '10000.00', None), (cuentas['capital'], None, '10000.00')],
                                           usuario=usuarios[0])
    ayudas.subir_respaldo(empresa, apertura, usuario=usuarios[0])   # con saldos, confirmar exige un respaldo (P14)
    validada, intentando = threading.Event(), threading.Event()
    asiento_de_apertura = servicio._asiento_de_apertura

    def despacio(*args, **kwargs):
        validada.set()   # confirmar ya tiene el candado y lo validado (caja sin auxiliar: nada que aceptar)
        assert intentando.wait(30)   # el cambio del auxiliar ya empezó…
        time.sleep(1.0)   # …y, si no esperara al candado, terminaría aquí
        return asiento_de_apertura(*args, **kwargs)
    monkeypatch.setattr(servicio, '_asiento_de_apertura', despacio)
    esperas = []

    def confirmar():
        with company_context(empresa):
            return resultado(lambda: servicio.confirmar(ayudas.peticion(usuarios[0], empresa), apertura.pk, {
                'version': apertura.version, 'clave': 'confirmar-pg-auxiliar', 'revisado': True, 'incompletos_aceptados': []}))

    def cambiar_el_auxiliar():
        assert validada.wait(30)
        with company_context(empresa):
            version = Cuenta.objects.get(pk=caja.pk).version
            intentando.set()
            desde = time.monotonic()
            hecho = resultado(lambda: servicio_cuentas.modificar(ayudas.peticion(usuarios[1], empresa, 'patch'), caja.pk, {
                'version': version, 'auxiliar': 'cliente'}))
            esperas.append(time.monotonic() - desde)
            return hecho
    resultados, errores = ayudas.en_paralelo([confirmar, cambiar_el_auxiliar])
    assert errores == [] and resultados == ['ok', 'ok']
    with company_context(empresa):
        assert Apertura.objects.get(pk=apertura.pk).estado == 'confirmada'
        linea = LineaApertura.objects.get(apertura_id=apertura.pk, cuenta=caja)
        # la línea quedó con el auxiliar con que se validó, y la cuenta cambió después (lo permite la Parte A)
        assert (linea.detalle, linea.incompleto_aceptado, Cuenta.objects.get(pk=caja.pk).auxiliar) == ('', False, 'cliente')
        orden = list(AuditLog.objects.filter(company=empresa, action__in=('apertura_confirmada', 'cuenta_modificada'))
                     .order_by('id').values_list('action', flat=True))
    assert orden == ['apertura_confirmada', 'cuenta_modificada']
    assert esperas[0] > 0.5, esperas   # esperó al candado
