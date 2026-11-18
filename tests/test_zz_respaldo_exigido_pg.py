"""Respaldo exigido en PostgreSQL con transacciones reales (paquete P14; respuesta 3 de la propietaria): confirmar una
apertura con saldos cuenta sus respaldos vigentes con la apertura bloqueada, y anular un respaldo bloquea antes la
apertura, así que nunca queda confirmada «con respaldo» una apertura cuyo único respaldo se anuló mientras tanto:

- anular el único respaldo a la vez que se confirma: o confirma (y anular recibe 409 `estado`, con el respaldo vigente) o
  se anula (y confirmar recibe 400 `validacion` en `excepcion_respaldo`, sin asiento); nunca las dos;
- con la confirmación ya en curso (contó el respaldo), la anulación espera a que termine y recibe 409 `estado`;
- lo que lee y escribe la regla (el respaldo contado, la excepción del evento) queda en su empresa.

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json
import threading
import time

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, respaldo_exigido
from core.contabilidad import apertura as servicio
from core.contabilidad.models import Apertura, Asiento, EventoApertura, RespaldoApertura
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_contables as ayudas
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta')
MOTIVO = 'El contador entrega el balance firmado la próxima semana.'


def preparar(nombre='RESPALDO PG'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'respaldo.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    cuentas = ayudas.plan_minimo(empresa)
    apertura = ayudas.apertura_en_revision(empresa, [(cuentas['caja'], '10000.00', None), (cuentas['capital'], None, '10000.00')],
                                           usuario=usuarios[0])
    respaldo = ayudas.subir_respaldo(empresa, apertura, usuario=usuarios[0])
    return empresa, usuarios, apertura, respaldo


def resultado(funcion):
    """'ok' o el `codigo` de la negativa del servicio (el de un rechazo ya armado, de su cuerpo)."""
    try:
        funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'ok'


def confirmar(empresa, usuario, apertura, clave):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: servicio.confirmar(ayudas.peticion(usuario, empresa), apertura.pk, {
                'version': apertura.version, 'clave': clave, 'revisado': True, 'incompletos_aceptados': []}))
    return tarea


def anular(empresa, usuario, respaldo):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: servicio.anular_respaldo(ayudas.peticion(usuario, empresa), respaldo.pk,
                                                              {'motivo': 'Era del año anterior.'}))
    return tarea


def como_quedo(empresa, apertura, respaldo):
    with company_context(empresa):
        return (Apertura.objects.get(pk=apertura.pk).estado, Asiento.objects.count(),
                RespaldoApertura.objects.get(pk=respaldo.pk).anulado_en is None,
                list(EventoApertura.objects.filter(apertura_id=apertura.pk, accion='confirmada')
                     .values_list('detalle__respaldos', flat=True)))


def test_anular_el_unico_respaldo_a_la_vez_que_se_confirma():
    empresa, usuarios, apertura, respaldo = preparar()
    resultados, errores = ayudas.en_paralelo([confirmar(empresa, usuarios[0], apertura, 'confirmar-respaldo-pg-1'),
                                              anular(empresa, usuarios[1], respaldo)])
    assert errores == [], errores
    quedo = como_quedo(empresa, apertura, respaldo)
    # en_paralelo devuelve en el orden en que terminan: se mira el conjunto
    if 'validacion' in resultados:   # se anuló antes: confirmar no encontró respaldo
        assert sorted(resultados) == ['ok', 'validacion'] and quedo == ('en_revision', 0, False, [])
    else:                            # se confirmó antes: la apertura ya no está en preparación
        assert sorted(resultados) == ['estado', 'ok'] and quedo == ('confirmada', 1, True, [1])


@pytest.mark.tiempos
def test_con_la_confirmacion_en_curso_la_anulacion_espera(monkeypatch):
    empresa, usuarios, apertura, respaldo = preparar()
    contado, intentando = threading.Event(), threading.Event()
    vigentes = respaldo_exigido.vigentes

    def despacio(apertura_):
        n = vigentes(apertura_)
        contado.set()   # confirmar ya tiene la apertura bloqueada y contó el respaldo…
        assert intentando.wait(30)
        time.sleep(1.0)   # …y, si la anulación no esperara a la apertura, terminaría aquí
        return n
    monkeypatch.setattr(respaldo_exigido, 'vigentes', despacio)
    esperas = []

    def anular_despues():
        assert contado.wait(30)
        intentando.set()
        desde = time.monotonic()
        hecho = anular(empresa, usuarios[1], respaldo)()
        esperas.append(time.monotonic() - desde)
        return hecho
    resultados, errores = ayudas.en_paralelo([confirmar(empresa, usuarios[0], apertura, 'confirmar-respaldo-pg-2'),
                                              anular_despues])
    assert errores == [] and sorted(resultados) == ['estado', 'ok']
    assert como_quedo(empresa, apertura, respaldo) == ('confirmada', 1, True, [1])
    assert esperas[0] > 0.5, esperas   # esperó a que la confirmación soltara la apertura


def test_lo_que_lee_y_escribe_la_regla_queda_en_su_empresa():
    empresa, usuarios, apertura, respaldo = preparar()
    otra, otros, de_otra, _ = preparar('OTRA RESPALDO PG')
    # el respaldo de una empresa no se ve desde la otra (seguridad por filas), ni cuenta para su apertura
    with company_context(otra):
        assert RespaldoApertura.objects.filter(pk=respaldo.pk).first() is None
        assert respaldo_exigido.vigentes(Apertura.objects.get(pk=de_otra.pk)) == 1
    with company_context(empresa):
        RespaldoApertura.objects.filter(pk=respaldo.pk).update(anulado_en=respaldo.subido_en, anulado_por_nombre='x',
                                                               motivo_anulacion='Prueba')
        assert respaldo_exigido.vigentes(Apertura.objects.get(pk=apertura.pk)) == 0
    assert confirmar(empresa, usuarios[0], apertura, 'confirmar-respaldo-pg-3')() == 'validacion'
    with company_context(empresa):
        servicio.confirmar(ayudas.peticion(usuarios[0], empresa), apertura.pk, {
            'version': apertura.version, 'clave': 'confirmar-respaldo-pg-4', 'revisado': True, 'incompletos_aceptados': [],
            'excepcion_respaldo': True, 'excepcion_motivo': MOTIVO})
        excepcion = respaldo_exigido.excepcion_de(Apertura.objects.get(pk=apertura.pk))
    assert excepcion['motivo'] == MOTIVO and excepcion['por'] == usuarios[0].username
    with company_context(otra):
        assert EventoApertura.objects.filter(apertura_id=apertura.pk).count() == 0
        assert Apertura.objects.get(pk=de_otra.pk).estado == 'en_revision'
