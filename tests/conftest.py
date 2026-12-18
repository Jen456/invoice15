import ipaddress
import socket

import pytest
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command

from core.tenancy.models import ROLE_OWNER
from tests import helpers


# ------------------------------------------------------------------ sin red externa
# Ninguna prueba sale de la máquina: ni al SRI, ni a PayPhone, ni a un servidor de correo. El cierre va en socket y no en
# monkeypatch para que siga en pie aunque una prueba deshaga sus simulaciones (monkeypatch.undo() quita también el SRI
# simulado del fixture «sri»). pytest.fail no es una Exception: los «except Exception» del envío al SRI no lo tapan.
_CONECTAR, _CONECTAR_EX, _RESOLVER = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
_salidas = []


def _ip(anfitrion):
    try:
        return ipaddress.ip_address(str(anfitrion).split('%')[0])
    except ValueError:
        return None


def _salida_bloqueada(destino):
    _salidas.append(destino)
    pytest.fail(f'Una prueba intentó salir a la red ({destino}). Las pruebas no llaman al SRI ni a ningún servicio real: '
                'simula el servicio (el SRI, con el fixture «sri») y no deshagas la simulación con monkeypatch.undo().')


def _solo_local(real):
    def conectar(self, direccion, *args):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            ip = _ip(direccion[0])
            if not (ip.is_loopback if ip else direccion[0] == 'localhost'):
                _salida_bloqueada(direccion[:2])
        return real(self, direccion, *args)
    return conectar


def _resolver_solo_local(anfitrion, *args, **kwargs):
    nombre = anfitrion.decode('ascii', 'replace') if isinstance(anfitrion, bytes) else anfitrion
    if nombre and nombre != 'localhost' and _ip(nombre) is None:   # una IP no consulta al DNS: la frena la conexión
        _salida_bloqueada(nombre)
    return _RESOLVER(anfitrion, *args, **kwargs)


socket.socket.connect, socket.socket.connect_ex = _solo_local(_CONECTAR), _solo_local(_CONECTAR_EX)
socket.getaddrinfo = _resolver_solo_local


@pytest.fixture(autouse=True)
def sin_red_externa():
    """Falla la prueba que intentó salir de la máquina, aunque el intento fuera en otro hilo o alguien tapara el fallo.
    Entrega la lista de intentos (tests/test_sin_red_externa.py la vacía tras provocarlos a propósito)."""
    _salidas.clear()
    yield _salidas
    intentos = list(_salidas)
    _salidas.clear()
    assert not intentos, f'La prueba intentó salir a la red: {intentos}'


@pytest.fixture(scope='session')
def django_db_setup(django_db_setup, django_db_blocker, tmp_path_factory):
    """Instalación base (módulos, roles y administrador de plataforma) una vez por sesión."""
    credenciales = tmp_path_factory.mktemp('cred') / 'admin.txt'
    with django_db_blocker.unblock():
        call_command('start_installation', admin_correo='admin@example.com', archivo_credenciales=str(credenciales))


@pytest.fixture(autouse=True)
def complemento_en_revision(settings):
    """Las pruebas abren el Complemento Contable con «*» (solo vale en local y en pruebas automáticas);
    tests/test_complemento_contable.py comprueba el cierre por defecto y la lista de revisión."""
    settings.FPA_COMPLEMENTO_CONTABLE_REVISION = ['*']


@pytest.fixture(autouse=True)
def diseno_piloto_apagado(settings):
    """Diseño de factura fuera del piloto aunque el entorno exporte FPA_DISENO_FACTURA_PILOTO (FPA_ENV_FILE=/dev/null solo
    anula el archivo .env); las pruebas que lo necesitan lo encienden con el fixture `piloto` de test_diseno_factura."""
    settings.FPA_DISENO_FACTURA_PILOTO = []


@pytest.fixture(autouse=True)
def numeracion_piloto_apagado(settings):
    """«Numeración» fuera del piloto aunque el entorno exporte FPA_NUMERACION_PILOTO: las empresas fuera del piloto ven lo de
    siempre; tests/test_numeracion.py lo enciende donde hace falta."""
    settings.FPA_NUMERACION_PILOTO = []


@pytest.fixture(autouse=True)
def limpiar_cache(request):
    if 'django_db' not in request.keywords and 'db' not in request.fixturenames:
        yield
        return
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def grupo_cliente(db):
    return Group.objects.get(name='Cliente')


@pytest.fixture
def empresa(db):
    return helpers.crear_empresa('EMPRESA A')


@pytest.fixture
def empresa_b(db):
    return helpers.crear_empresa('EMPRESA B')


@pytest.fixture
def admin(db, empresa):
    """Propietario de la empresa A (no es superusuario)."""
    return helpers.crear_usuario('propietario.a', empresa, ROLE_OWNER)


@pytest.fixture
def superusuario(db):
    return helpers.crear_usuario('plataforma', superusuario=True)
