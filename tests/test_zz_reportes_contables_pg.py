"""Libro mayor y balance de comprobación en PostgreSQL (core/contabilidad/mayor.py), con transacciones reales
(transaction=True) y una conexión por hilo; va al final (test_zz_*) y crea todos sus datos, porque las pruebas
transaccionales vacían la base. Empresas y usuarios ficticios: DEMOSTRACIÓN y OTRA-DEMO.

- una sola foto del libro (`mayor.instantanea`, REPEATABLE READ de solo lectura): un asiento que otra conexión confirma
  mientras se arma el mayor no entra a medias (en el conteo y no en la página), y uno que se confirma mientras se arma el
  balance no aparece en sus meses de borde sin estar en los enteros; la consulta siguiente ya lo ve;
- seguridad por filas: aunque las consultas del mayor y del balance no filtraran por empresa (los gestores sin el filtro
  del ORM), la base solo deja ver la empresa activa; y el cambio de empresa en otra pestaña responde 409.

El resto (formas, cuadre, coherencia con SaldoCuentaMes y el diario, provisionalidad, roles) corre en las dos bases con
tests/test_reportes_contables.py."""
import threading
from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection, connections

from core.contabilidad import mayor
from core.contabilidad.models import Cuenta, InicioContable, LineaAsiento, SaldoCuentaMes
from core.tenancy.models import ROLE_OWNER, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Transacciones y seguridad por filas reales: solo PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]

MAYOR, BALANCE = '/contabilidad/api/mayor/', '/contabilidad/api/balance/'
ENERO = {'desde': '2026-01-01', 'hasta': '2026-01-31'}


@pytest.fixture
def propietario():
    """El rol con lo que estas rutas piden: una prueba transaccional anterior vació la base (planes, roles y repartos de
    las migraciones incluidos; los permisos los vuelve a crear la propia limpieza)."""
    helpers.restaurar_planes()
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename='view_asiento'))
    return grupo


@pytest.fixture
def libro(client, propietario):
    """DEMOSTRACIÓN con el plan mínimo, su inicio por saldos y 100 en Bancos el 05/01/2026, y su propietario en sesión."""
    empresa = helpers.crear_empresa('DEMOSTRACIÓN')
    cuentas = ac.plan_minimo(empresa)
    ac.inicio_directo(empresa)
    ac.contabilizar(empresa, [(cuentas['bancos'], 100, 0), (cuentas['capital'], 0, 100)], fecha=date(2026, 1, 5))
    usuario = helpers.crear_usuario('mayor.pg.demostracion', empresa, propietario)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return SimpleNamespace(empresa=empresa, c=cuentas, usuario=usuario, client=client, propietario=propietario)


def leer(f, ruta, empresa=None, **consulta):
    respuesta = f.client.get(ruta, {'empresa': (empresa or f.empresa).pk, **consulta})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def en_otra_conexion(tarea):
    """Corre `tarea` en otro hilo (otra conexión, que confirma al terminar) y espera a que termine."""
    errores = []

    def correr():
        try:
            tarea()
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            errores.append(e)
        finally:
            connections.close_all()
    hilo = threading.Thread(target=correr)
    hilo.start()
    hilo.join(timeout=60)
    assert not hilo.is_alive() and not errores, errores


def test_el_mayor_es_una_sola_foto(libro, monkeypatch):
    f = libro
    pagina = mayor._pagina

    def con_un_asiento_confirmado_en_medio(*args, **kwargs):
        # Ya se contaron los movimientos y los totales; otra conexión confirma un asiento antes de leer la página.
        en_otra_conexion(lambda: ac.contabilizar(f.empresa, [(f.c['bancos'], 7, 0), (f.c['capital'], 0, 7)],
                                                 fecha=date(2026, 1, 20)))
        return pagina(*args, **kwargs)
    monkeypatch.setattr(mayor, '_pagina', con_un_asiento_confirmado_en_medio)
    datos = leer(f, MAYOR, cuenta=f.c['bancos'].pk, **ENERO)
    assert datos['paginacion']['total'] == len(datos['movimientos']) == 1
    assert datos['movimientos'][-1]['saldo'] == datos['saldo_final'] == '100.00'
    assert datos['totales'] == {'debe': '100.00', 'haber': '0.00'}
    monkeypatch.setattr(mayor, '_pagina', pagina)
    despues = leer(f, MAYOR, cuenta=f.c['bancos'].pk, **ENERO)   # la consulta siguiente ya lo ve
    assert (despues['paginacion']['total'], despues['movimientos'][-1]['saldo'], despues['saldo_final']) == (2, '107.00', '107.00')


def test_el_balance_es_una_sola_foto(libro, monkeypatch):
    f = libro
    rango = {'desde': '2026-01-01', 'hasta': '2026-02-20'}   # enero entero (acumulados) y febrero cortado (líneas)
    antes = leer(f, BALANCE, **rango)
    bordes = mayor._de_los_bordes

    def con_asientos_confirmados_en_medio(*args, **kwargs):
        # Ya se leyeron los acumulados de enero; otra conexión confirma un asiento en enero y otro en febrero.
        def confirmar():
            for fecha in (date(2026, 1, 25), date(2026, 2, 10)):
                ac.contabilizar(f.empresa, [(f.c['caja'], 30, 0), (f.c['ventas'], 0, 30)], fecha=fecha)
        en_otra_conexion(confirmar)
        return bordes(*args, **kwargs)
    monkeypatch.setattr(mayor, '_de_los_bordes', con_asientos_confirmados_en_medio)
    datos = leer(f, BALANCE, **rango)
    assert (datos['filas'], datos['totales'], datos['cuadra']) == (antes['filas'], antes['totales'], True)
    monkeypatch.setattr(mayor, '_de_los_bordes', bordes)
    despues = leer(f, BALANCE, **rango)
    assert (despues['totales']['debe'], despues['totales']['haber'], despues['cuadra']) == ('160.00', '160.00', True)


def test_seguridad_por_filas_y_cambio_de_empresa(libro, monkeypatch):
    f = libro
    otra = helpers.crear_empresa('OTRA-DEMO')
    otras = ac.plan_minimo(otra)
    ac.inicio_directo(otra)
    ac.contabilizar(otra, [(otras['bancos'], 900, 0), (otras['capital'], 0, 900)], fecha=date(2026, 1, 5))
    Membership.objects.create(user=f.usuario, company=otra, group=f.propietario)
    # Sin el filtro de empresa del ORM: lo que se lee, lo decide la seguridad por filas de la base.
    for nombre, modelo in (('Cuenta', Cuenta), ('InicioContable', InicioContable), ('LineaAsiento', LineaAsiento),
                           ('SaldoCuentaMes', SaldoCuentaMes)):
        monkeypatch.setattr(mayor, nombre, SimpleNamespace(objects=modelo.all_companies))
    balance = leer(f, BALANCE, **ENERO)
    assert {fila['cuenta']['id'] for fila in balance['filas']} == {c.pk for c in f.c.values()}
    assert (balance['totales']['debe'], balance['totales']['haber']) == ('100.00', '100.00')
    assert leer(f, MAYOR, cuenta=f.c['bancos'].pk, **ENERO)['saldo_final'] == '100.00'
    # Otra pestaña cambia a OTRA-DEMO: la de DEMOSTRACIÓN recibe 409; la nueva ve solo lo suyo.
    f.client.post('/empresas/cambiar/', {'company': otra.pk})
    for url, consulta in ((MAYOR, {'cuenta': f.c['bancos'].pk}), (BALANCE, {})):
        respuesta = f.client.get(url, {'empresa': f.empresa.pk, **consulta, **ENERO})
        assert respuesta.status_code == 409 and respuesta.json()['codigo'] == 'empresa_cambiada', url
    balance = leer(f, BALANCE, empresa=otra, **ENERO)
    assert {fila['cuenta']['id'] for fila in balance['filas']} == {c.pk for c in otras.values()}
    assert (balance['totales']['debe'], balance['totales']['haber']) == ('900.00', '900.00')
    assert leer(f, MAYOR, empresa=otra, cuenta=otras['bancos'].pk, **ENERO)['saldo_final'] == '900.00'
