"""Trazabilidad del auxiliar de una cuenta después de confirmar la apertura (P8, decisión C5 del recorrido contable) en
PostgreSQL, con transacciones reales y la seguridad por filas forzada:

- el rastro (`auxiliar_de_cuenta_cambiado`) queda en la empresa de la cuenta: la otra empresa no lo ve ni por SQL, no
  recibe su aviso y no encuentra la cuenta (404);
- un fallo después del evento no deja ni el cambio ni el evento, con la transacción confirmada de verdad (en SQLite lo
  prueba tests/test_apertura.py::TestDetalleDeLaCuenta::test_el_rastro_y_el_cambio_van_juntos, dentro de un punto de
  guardado);
- el cambio que llega mientras se confirma la apertura espera al candado del libro y deja su rastro en la apertura recién
  confirmada, con el detalle que esta acaba de fijar: la apertura confirmada se lee con el candado tomado, así que ninguna
  confirmación se cuela entre esa lectura y el evento.

El resto (forma del evento, avisos, lista de líneas, nada escrito cambia, permisos, pestaña vieja) va en
tests/test_apertura.py::TestDetalleDeLaCuenta. Va al final (test_zz_*) y crea todos sus datos: las pruebas
transaccionales vacían la base. Datos ficticios (DEMOSTRACIÓN y OTRA-DEMO de prueba)."""
import json
import threading
import time

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, apertura as servicio, cuentas as servicio_cuentas
from core.contabilidad.models import Apertura, Cuenta, EventoApertura, LineaApertura
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_contables as ayudas
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Transacciones y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta', 'change_cuenta')
EVENTO = servicio_cuentas.EVENTO_AUXILIAR


def preparar(nombre='DEMOSTRACIÓN P8'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'trazabilidad.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    return empresa, usuarios, ayudas.plan_minimo(empresa)


def resultado(funcion):
    """El código de lo que respondió el servicio: 'ok' o el `codigo` de su negativa."""
    try:
        funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'ok'


def rastros_por_sql():
    """Cuántos eventos de rastro ve la empresa activa, por SQL y sin filtro de empresa (lo filtra la seguridad por filas)."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM contabilidad_eventoapertura WHERE accion = %s', [EVENTO])
        return cursor.fetchone()[0]


def cambiar(usuario, empresa, cuenta, auxiliar, **extra):
    version = Cuenta.objects.get(pk=cuenta.pk).version
    return servicio_cuentas.modificar_con_avisos(ayudas.peticion(usuario, empresa, 'patch'), cuenta.pk,
                                                 {'version': version, 'auxiliar': auxiliar, **extra})


def test_el_rastro_queda_en_su_empresa():
    empresa, (usuario, _), cuentas = preparar()
    otra, (usuario_b, _), cuentas_b = preparar('OTRA-DEMO P8')
    _, apertura = ayudas.apertura_confirmada(empresa, cuentas, usuario=usuario)
    ayudas.apertura_confirmada(otra, cuentas_b, usuario=usuario_b)
    with company_context(empresa):
        _, avisos = cambiar(usuario, empresa, cuentas['caja'], 'cliente', motivo='Prueba de aislamiento.')
    assert [(a['codigo'], a['apertura_id']) for a in avisos] == [('apertura_conserva_detalle', apertura.pk)]
    with company_context(empresa):
        assert rastros_por_sql() == 1
        assert [a['codigo'] for a in servicio_cuentas.avisos_de_la_apertura(None)] == ['detalle_distinto_de_la_cuenta']
    with company_context(otra):
        assert rastros_por_sql() == 0
        assert servicio_cuentas.avisos_de_la_apertura(None) == []
        assert Apertura.objects.filter(pk=apertura.pk).first() is None
        # la cuenta de la otra empresa no existe desde aquí, ni con su versión
        assert resultado(lambda: servicio_cuentas.modificar_con_avisos(
            ayudas.peticion(usuario_b, otra, 'patch'), cuentas['caja'].pk, {'version': 2, 'auxiliar': ''})) == 'cuenta'
        assert rastros_por_sql() == 0
    with company_context(empresa):
        assert Cuenta.objects.get(pk=cuentas['caja'].pk).auxiliar == 'cliente' and rastros_por_sql() == 1


def test_un_fallo_despues_del_evento_no_deja_ni_el_cambio_ni_el_evento(monkeypatch):
    empresa, (usuario, _), cuentas = preparar()
    ayudas.apertura_confirmada(empresa, cuentas, usuario=usuario)
    vistos = []

    def falla(*args, **kwargs):
        vistos.append(rastros_por_sql())
        raise RuntimeError('Fallo provocado después del evento.')
    monkeypatch.setattr(servicio_cuentas, 'audit', falla)
    with company_context(empresa), pytest.raises(RuntimeError):
        cambiar(usuario, empresa, cuentas['caja'], 'cliente', motivo='No debe quedar.')
    assert vistos == [1]   # dentro de la transacción el evento ya estaba escrito
    with company_context(empresa):
        assert rastros_por_sql() == 0
        assert Cuenta.objects.filter(pk=cuentas['caja'].pk).values_list('auxiliar', 'version').get() == ('', 1)


def test_el_cambio_que_espera_a_la_confirmacion_deja_su_rastro_en_ella(monkeypatch):
    empresa, usuarios, cuentas = preparar()
    caja = cuentas['caja']
    apertura = ayudas.apertura_en_revision(empresa, [(caja, '10000.00', None), (cuentas['capital'], None, '10000.00')],
                                           usuario=usuarios[0])
    ayudas.subir_respaldo(empresa, apertura, usuario=usuarios[0])   # con saldos, confirmar exige un respaldo (P14)
    validada, intentando = threading.Event(), threading.Event()
    asiento_de_apertura = servicio._asiento_de_apertura

    def despacio(*args, **kwargs):
        validada.set()   # confirmar ya tiene el candado y lo validado (caja sin auxiliar: nada que aceptar)
        assert intentando.wait(30)   # el cambio del auxiliar ya empezó…
        time.sleep(1.0)   # …y, si no esperara al candado, leería la apertura todavía en revisión y no dejaría rastro
        return asiento_de_apertura(*args, **kwargs)
    monkeypatch.setattr(servicio, '_asiento_de_apertura', despacio)
    avisos = []

    def confirmar():
        with company_context(empresa):
            return resultado(lambda: servicio.confirmar(ayudas.peticion(usuarios[0], empresa), apertura.pk, {
                'version': apertura.version, 'clave': 'confirmar-pg-rastro', 'revisado': True, 'incompletos_aceptados': []}))

    def cambiar_el_auxiliar():
        assert validada.wait(30)
        with company_context(empresa):
            version = Cuenta.objects.get(pk=caja.pk).version
            intentando.set()

            def hacer():
                avisos.extend(servicio_cuentas.modificar_con_avisos(ayudas.peticion(usuarios[1], empresa, 'patch'), caja.pk, {
                    'version': version, 'auxiliar': 'cliente', 'motivo': 'Llega mientras se confirma.'})[1])
            return resultado(hacer)
    resultados, errores = ayudas.en_paralelo([confirmar, cambiar_el_auxiliar])
    assert errores == [] and resultados == ['ok', 'ok']
    with company_context(empresa):
        assert Apertura.objects.get(pk=apertura.pk).estado == 'confirmada'
        linea = LineaApertura.objects.get(apertura_id=apertura.pk, cuenta=caja)
        assert (linea.detalle, Cuenta.objects.get(pk=caja.pk).auxiliar) == ('', 'cliente')
        rastros = list(EventoApertura.objects.filter(accion=EVENTO).values_list('apertura_id', 'usuario_nombre', 'detalle'))
    assert rastros == [(apertura.pk, usuarios[1].username, {
        'cuenta_id': caja.pk, 'codigo': '1.1.01', 'linea_id': linea.pk, 'anterior': '', 'nuevo': 'cliente',
        'detalle_fijado': '', 'difiere': True, 'version_cuenta': 2, 'motivo': 'Llega mientras se confirma.'})]
    assert [(a['codigo'], a['apertura_id'], a['linea_id']) for a in avisos] == [
        ('apertura_conserva_detalle', apertura.pk, linea.pk)]
