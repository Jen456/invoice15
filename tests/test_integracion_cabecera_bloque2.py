"""Integración de fase/primera-entrega con el bloque 1 y el corte 1 del bloque 2 (decisión común 20b): la cabecera
X-FPA-Empresa que jQuery manda sola (static/js/functions.js) produce en las rutas nuevas del plan de cuentas, del libro
diario y de la apertura el mismo 409 `empresa_cambiada` que `?empresa=`, en GET incluido, antes que el 403 del complemento
(PlanMiddleware) y que la vista, y sin escribir nada. La cabecera no sustituye a `empresa` del cuerpo: un envío con la
cabecera de la empresa activa y sin `empresa` sigue recibiendo 409 `sin_empresa`."""
import pytest

from core.contabilidad.models import Apertura, Cuenta, InicioContable
from core.tenancy import pestanas
from core.tenancy.context import company_context
from tests import helpers
from tests.test_complemento_contable import JSON

pytestmark = pytest.mark.django_db

CONSULTAS = [u for u in JSON if u.startswith('/contabilidad/api/')] + ['/contabilidad/api/capacidades/']
ENVIOS_JSON = [('post', '/contabilidad/api/cuentas/'), ('patch', '/contabilidad/api/cuentas/1/'),
               ('post', '/contabilidad/api/cuentas/clasificar/'), ('post', '/contabilidad/api/cuentas/importar/1/mapeo/'),
               ('post', '/contabilidad/api/cuentas/importar/1/confirmar/'), ('post', '/contabilidad/api/apertura/'),
               ('patch', '/contabilidad/api/apertura/1/'), ('post', '/contabilidad/api/apertura/respaldos/1/anular/')] + [
    ('post', f'/contabilidad/api/apertura/1/{paso}/')
    for paso in ('mapear', 'descartar', 'validar', 'enviar', 'devolver', 'confirmar')]
ENVIOS_MULTIPART = ['/contabilidad/api/cuentas/importar/', '/contabilidad/api/apertura/1/importar/',
                    '/contabilidad/api/apertura/1/respaldos/']


def cambiada(respuesta):
    return respuesta.status_code == 409 and respuesta.json() == {'error': pestanas.EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}


@pytest.fixture
def entrar(client, empresa, admin):
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def nada_escrito(empresa):
    with company_context(empresa):
        return (Cuenta.objects.count(), Apertura.objects.count(), InicioContable.objects.count()) == (0, 0, 0)


@pytest.mark.parametrize('complemento', ['abierto', 'cerrado'])
def test_cabecera_de_otra_empresa_en_las_rutas_nuevas(entrar, empresa, empresa_b, settings, complemento):
    if complemento == 'cerrado':
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
    otra = {'HTTP_X_FPA_EMPRESA': str(empresa_b.pk)}
    assert len(CONSULTAS) >= 14
    for url in CONSULTAS:
        assert cambiada(entrar.get(url, **otra)), url
    cuerpo = {'empresa': empresa.pk, 'version': 1, 'clave': 'cabecera-0001', 'revisado': True, 'modalidad': 'saldos',
              'fecha_corte': '2025-12-31'}
    for metodo, url in ENVIOS_JSON:
        assert cambiada(getattr(entrar, metodo)(f'{url}?empresa={empresa.pk}', cuerpo, content_type='application/json',
                                                **otra)), url
    for url in ENVIOS_MULTIPART:
        assert cambiada(entrar.post(f'{url}?empresa={empresa.pk}', {'empresa': empresa.pk, 'clave': 'cabecera-0002'},
                                    **otra)), url
    assert nada_escrito(empresa)


def test_cabecera_de_la_activa_no_sustituye_a_empresa(entrar, empresa):
    propia = {'HTTP_X_FPA_EMPRESA': str(empresa.pk)}
    assert entrar.get('/contabilidad/api/apertura/', **propia).status_code == 200
    assert entrar.get('/contabilidad/api/diario/', **propia).status_code == 200
    sin = entrar.post('/contabilidad/api/apertura/', {'clave': 'cabecera-0003', 'modalidad': 'saldos',
                                                      'fecha_corte': '2025-12-31'}, content_type='application/json', **propia)
    assert sin.status_code == 409 and sin.json()['codigo'] == 'sin_empresa', sin.content
    sin = entrar.post('/contabilidad/api/cuentas/', {'clave': 'cabecera-0004', 'codigo': '1', 'nombre': 'Activo',
                                                     'tipo': 'grupo'}, content_type='application/json', **propia)
    assert sin.status_code == 409 and sin.json()['codigo'] == 'sin_empresa', sin.content
    assert nada_escrito(empresa)
