"""Parte E en PostgreSQL con transacciones reales (paquete P12; bloque 2, Parte E): los bloqueos de los linajes y del
candado, y la seguridad por filas de lo que escribe.

- un cobro de la cartera inicial que compite con la confirmación de la sustituta espera a que termine (la confirmación
  tiene bloqueada la raíz del documento) y después ve el documento anulado: 409 `estado`, sin aplicación;
- reversar la apertura y cobrar a la vez: entra uno de los dos, y lo que queda es coherente (reversada sin cobros, o
  confirmada con el cobro y el reverso rechazado por `auxiliar_con_aplicaciones`);
- el mismo ajuste dos veces a la vez es uno solo (el segundo, `repetido`); dos ajustes distintos sobre la misma versión:
  uno entra y el otro recibe 409 `version`;
- lo que la Parte E escribe en DEMOSTRACIÓN no se ve ni se cambia desde OTRA-DEMO (seguridad por filas, por SQL sin filtro).

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json
import threading
import time

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, apertura_cambios, cartera_inicial, dependientes
from core.contabilidad.models import AjusteApertura, AplicacionAuxiliar, Apertura, Asiento, AuxiliarApertura
from core.tenancy.context import company_context, platform_scope
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_ajustes as aj
from tests import ayudas_auxiliares as aa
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
    usuarios = [helpers.crear_usuario(f'ajustes.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    cuentas = ac.plan_minimo(empresa)
    return empresa, usuarios, cuentas, aj.escena(empresa, cuentas, usuario=usuarios[0])


def resultado(funcion):
    """'ok', ('ok', repetido) o el `codigo` de la negativa del servicio."""
    try:
        datos = funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return ('ok', datos[-1]) if isinstance(datos, tuple) and isinstance(datos[-1], bool) else 'ok'


def cobro(cuentas, clave, importe='300.00'):
    return {'clave': clave, 'fecha': '2026-01-15', 'importe': importe, 'medio': 'transferencia', 'referencia': 'TRX-PG',
            'cuenta_contrapartida_id': cuentas['bancos'].pk}


def ajuste(empresa, escena, cuentas, clave):
    datos = aj.cuerpo_de_ajuste(empresa, escena['apertura'], cuentas, escena['facturas'][0])
    datos['clave'] = clave
    return datos


def test_un_cobro_que_compite_con_la_sustitucion(monkeypatch):
    """La confirmación de la sustituta bloquea las raíces de los linajes de la sustituida antes de anular sus auxiliares:
    un cobro que llega mientras tanto espera y después ve el documento anulado (409 `estado`, «registra sobre el que lo
    sustituye»). Para ordenarlos sin depender del reloj, un dependiente de prueba detiene la confirmación después de sus
    pasos, con todo bloqueado, hasta que el cobro ya empezó."""
    empresa, usuarios, cuentas, escena = preparar()
    factura = escena['facturas'][0]
    with company_context(empresa):
        nueva, _, _, _ = apertura_cambios.sustituir(ac.peticion(usuarios[0], empresa), escena['apertura'].pk, {
            'clave': 'sustituir-pg-cobro', 'motivo': 'Rehacer la apertura.'})
    aa.enviar_a_revision(empresa, nueva, usuarios[0])
    ac.subir_respaldo(empresa, nueva, usuario=usuarios[0])
    detenida, cobrando = threading.Event(), threading.Event()

    def detener(paso):
        detenida.set()
        assert cobrando.wait(30)
        time.sleep(1.0)   # el cobro ya está esperando la raíz del documento
    monkeypatch.setattr(dependientes, 'REGISTRO', {})
    dependientes.registrar('espera_de_prueba', impacto=lambda apertura: None, al_sustituir=detener)
    esperas = []

    def confirmar():
        return resultado(lambda: ac.confirmar(empresa, nueva, usuario=usuarios[0]))

    def cobrar():
        assert detenida.wait(30)
        with company_context(empresa):
            cobrando.set()
            desde = time.monotonic()
            hecho = resultado(lambda: cartera_inicial.registrar(ac.peticion(usuarios[1], empresa), factura.pk,
                                                                cobro(cuentas, 'cobro-pg-sustitucion')))
            esperas.append(time.monotonic() - desde)
            return hecho
    resultados, errores = ac.en_paralelo([confirmar, cobrar])
    assert errores == [], errores
    assert sorted(map(str, resultados)) == ["('ok', False)", 'estado'], resultados
    assert esperas[0] > 0.5, esperas   # esperó a que la confirmación terminara
    with company_context(empresa):
        assert (Apertura.objects.get(pk=escena['apertura'].pk).estado, Apertura.objects.get(pk=nueva.pk).estado) == (
            'sustituida', 'confirmada')
        assert AplicacionAuxiliar.objects.count() == 0
        assert AuxiliarApertura.objects.get(pk=factura.pk).estado == 'anulado'


def test_reversar_y_cobrar_a_la_vez():
    empresa, usuarios, cuentas, escena = preparar()
    apertura, factura = escena['apertura'], escena['facturas'][0]

    def reversar():
        with company_context(empresa):
            version = Apertura.objects.get(pk=apertura.pk).version
            return resultado(lambda: apertura_cambios.reversar(ac.peticion(usuarios[0], empresa), apertura.pk, {
                'version': version, 'clave': 'reversar-pg-cobro', 'motivo': 'Empezar por la reconstrucción.'}))

    def cobrar():
        with company_context(empresa):
            return resultado(lambda: cartera_inicial.registrar(ac.peticion(usuarios[1], empresa), factura.pk,
                                                               cobro(cuentas, 'cobro-pg-reverso')))
    resultados, errores = ac.en_paralelo([reversar, cobrar])
    assert errores == [], errores
    with company_context(empresa):
        estado = Apertura.objects.get(pk=apertura.pk).estado
        vigentes = AplicacionAuxiliar.objects.filter(estado='vigente').count()
    if estado == 'reversada':
        assert sorted(map(str, resultados)) == ["('ok', False)", 'estado'] and vigentes == 0, resultados
    else:
        assert sorted(map(str, resultados)) == ["('ok', False)", 'auxiliar_con_aplicaciones'] and vigentes == 1, resultados


def test_el_mismo_ajuste_a_la_vez_es_uno_solo():
    empresa, usuarios, cuentas, escena = preparar()
    datos = ajuste(empresa, escena, cuentas, 'ajuste-pg-misma-clave')

    def ajustar(usuario):
        def tarea():
            with company_context(empresa):
                return resultado(lambda: apertura_cambios.ajustar(ac.peticion(usuario, empresa), escena['apertura'].pk, datos))
        return tarea
    resultados, errores = ac.en_paralelo([ajustar(usuarios[0]), ajustar(usuarios[0])])
    assert errores == [], errores
    assert sorted(resultados) == [('ok', False), ('ok', True)], resultados
    with company_context(empresa):
        assert (AjusteApertura.objects.count(), Asiento.objects.filter(tipo='ajuste').count()) == (1, 1)


def test_dos_ajustes_sobre_la_misma_version():
    empresa, usuarios, cuentas, escena = preparar()

    def ajustar(usuario, clave):
        datos = ajuste(empresa, escena, cuentas, clave)

        def tarea():
            with company_context(empresa):
                return resultado(lambda: apertura_cambios.ajustar(ac.peticion(usuario, empresa), escena['apertura'].pk, datos))
        return tarea
    resultados, errores = ac.en_paralelo([ajustar(usuarios[0], 'ajuste-pg-uno'), ajustar(usuarios[1], 'ajuste-pg-dos')])
    assert errores == [], errores
    assert sorted(map(str, resultados)) == ["('ok', False)", 'version'], resultados
    with company_context(empresa):
        assert AjusteApertura.objects.count() == 1
        assert AuxiliarApertura.objects.filter(estado='vigente', raiz_id=escena['facturas'][0].pk).count() == 1


def test_cada_empresa_solo_ve_y_cambia_lo_suyo():
    demo, usuarios, cuentas, escena = preparar('DEMOSTRACIÓN')
    otra, otros, _, escena_otra = preparar('OTRA-DEMO')
    with company_context(demo):
        hecho, _ = apertura_cambios.ajustar(ac.peticion(usuarios[0], demo), escena['apertura'].pk,
                                            ajuste(demo, escena, cuentas, 'ajuste-pg-aislado'))
        nueva, _, _, _ = apertura_cambios.sustituir(ac.peticion(usuarios[0], demo), escena['apertura'].pk, {
            'clave': 'sustituir-pg-aislado', 'motivo': 'Rehacer la apertura.'})
    ajuste_id = hecho['ajuste']['id']
    with platform_scope(), connection.cursor() as cursor:
        cursor.execute('SELECT company_id, count(*) FROM contabilidad_ajusteapertura GROUP BY company_id')
        assert dict(cursor.fetchall()) == {demo.pk: 1}
        cursor.execute('SELECT company_id, count(*) FROM contabilidad_auxiliarapertura WHERE antecesor_id IS NOT NULL '
                       'GROUP BY company_id')
        assert dict(cursor.fetchall()) == {demo.pk: 3}   # el sucesor del ajuste y las dos copias de la sustituta
    with company_context(otra), connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM contabilidad_ajusteapertura')   # sin filtro de empresa
        assert cursor.fetchone() == (0,)
        cursor.execute('SELECT count(*) FROM contabilidad_apertura WHERE sustituye_id IS NOT NULL')
        assert cursor.fetchone() == (0,)
        cursor.execute('UPDATE contabilidad_ajusteapertura SET motivo = %s WHERE id = %s', ['cambiado', ajuste_id])
        assert cursor.rowcount == 0
        peticion = ac.peticion(otros[0], otra)
        for funcion in (lambda: apertura_cambios.impacto(peticion, escena['apertura'].pk),
                        lambda: apertura_cambios.reversar_ajuste(peticion, ajuste_id, {'clave': 'reverso-pg-ajeno',
                                                                                       'motivo': 'Ajeno.'}),
                        lambda: apertura_cambios.sustituir(peticion, escena['apertura'].pk, {'clave': 'sustituir-pg-ajeno',
                                                                                              'motivo': 'Ajeno.'}),
                        lambda: apertura_cambios.reversar(peticion, nueva.pk, {'version': 1, 'clave': 'reversar-pg-ajeno',
                                                                               'motivo': 'Ajeno.'})):
            assert resultado(funcion) == 'no_existe'
        # Lo de OTRA-DEMO sigue a su aire: su impacto no ve el ajuste ni la sustituta de DEMOSTRACIÓN.
        datos = apertura_cambios.impacto(peticion, escena_otra['apertura'].pk)
        assert (datos['ajustes_vigentes'], datos['sustitucion_en_curso'], datos['puede_sustituir']) == (0, None, True)
    with company_context(demo):
        assert AjusteApertura.objects.get(pk=ajuste_id).motivo == aj.MOTIVO
