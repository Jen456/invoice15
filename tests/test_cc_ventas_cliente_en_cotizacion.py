"""Cierre comercial (ventas): registrar al cliente sin salir de la cotización.

El editor de cotizaciones (`/proformas/add/` y `/proformas/update/<pk>/`) atiende `create_client` y `validate_client` con la
misma alta rápida de la factura (core/pos/clientes.py): exige `add_client`, solo crea en la empresa en que se abrió el
editor y, si la identificación ya es de un cliente de la empresa, lo devuelve para usarlo. Datos ficticios.
"""
import pytest
from django.test import Client as ClienteWeb

from core.pos import clientes
from core.pos.models import Client
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_READONLY, Membership
from core.user.models import User
from tests import helpers

pytestmark = pytest.mark.django_db
COTIZACION, FACTURA = '/proformas/add/', '/pos/sale/admin/add/'
RUC, RUC_ESCRITO = '0992560541001', ' 0992560541 001 '
CLIENTE = {'identification_type': '04', 'dni': RUC, 'names': 'CLIENTE FICTICIO DE LA COTIZACION', 'address': 'Direccion ficticia',
           'mobile': '0990000021', 'email': 'cliente.cotizacion@example.test', 'birthdate': '', 'extra_emails': ''}
OTRO = {'names': 'OTRO NOMBRE FICTICIO', 'email': 'otro.cotizacion@example.test', 'mobile': '0990000022'}


@pytest.fixture
def web(client, empresa, admin):
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def alta(web, empresa, url=COTIZACION, **cambios):
    return web.post(url, {**CLIENTE, 'action': 'create_client', 'empresa': empresa.pk, **cambios})


def cuenta(empresa):
    with company_context(empresa):
        return Client.objects.count()


def test_crea_el_cliente_y_queda_en_el_buscador(web, empresa):
    r = alta(web, empresa)
    assert r.status_code == 200, r.content[:300]
    creado = r.json()
    assert creado['dni'] == RUC and creado['text'] == 'CLIENTE FICTICIO DE LA COTIZACION (0992560541001)'
    # El mismo objeto que da el buscador del editor: la pantalla lo selecciona sin otra consulta.
    assert web.post(COTIZACION, {'action': 'search_client', 'term': RUC}).json() == [creado]
    assert cuenta(empresa) == 1


@pytest.mark.parametrize('carrera', [False, True])
def test_repetido_devuelve_el_existente(web, empresa, monkeypatch, carrera):
    primero = alta(web, empresa).json()
    usuarios = User.objects.count()
    if carrera:   # la otra pestaña guarda entre la validación y el guardado
        real, llamadas = clientes.con_identificacion, []
        monkeypatch.setattr(clientes, 'con_identificacion',
                            lambda numero, excluir=None: llamadas.append(numero) or (None if len(llamadas) == 1 else real(numero, excluir)))
    r = alta(web, empresa, dni=RUC_ESCRITO, **OTRO)
    repetido = r.json()
    assert (r.status_code, repetido['codigo'], repetido['error']) == (409, 'cliente_repetido', clientes.REPETIDO)
    assert repetido['campos']['dni'] == [clientes.REPETIDO] and repetido['existente'] == primero
    assert cuenta(empresa) == 1 and User.objects.count() == usuarios   # ni cliente ni usuario de más


def test_datos_incompletos_responden_por_campo(web, empresa):
    r = web.post(COTIZACION, {'action': 'create_client', 'email': 'no-es-correo', 'empresa': empresa.pk})
    assert r.status_code == 400 and r.json()['error'] == 'Revisa los datos del cliente.'
    assert {'email', 'dni'} <= set(r.json()['campos']) and 'codigo' not in r.json()
    assert cuenta(empresa) == 0


def test_la_validacion_remota_normaliza_y_ofrece_el_existente(web, empresa):
    primero = alta(web, empresa).json()
    validar = {'action': 'validate_client', 'pattern': 'dni', 'empresa': empresa.pk}
    assert web.post(COTIZACION, {**validar, 'parameter': RUC_ESCRITO}).json() == \
        {'valid': False, 'message': clientes.REPETIDO, 'codigo': 'cliente_repetido', 'existente': primero}
    assert web.post(COTIZACION, {**validar, 'parameter': '0990000001001'}).json() == {'valid': True}
    assert web.post(COTIZACION, {**validar, 'pattern': 'mobile', 'parameter': CLIENTE['mobile']}).json() == {'valid': False}
    assert web.post(COTIZACION, {**validar, 'pattern': 'email', 'parameter': OTRO['email']}).json() == {'valid': True}


def test_exige_el_permiso_de_crear_clientes(web, empresa):
    grupo = helpers.crear_grupo('COTIZA SIN CLIENTES', ['add_proforma', 'view_proforma'])
    cotizador = helpers.crear_usuario('cotiza.sin.clientes', empresa, grupo)
    web_c = ClienteWeb()
    helpers.iniciar_sesion(web_c, cotizador, empresa=empresa)
    r = alta(web_c, empresa)
    assert (r.status_code, r.json()) == (403, {'error': 'Tu perfil no puede crear clientes.'})
    lector = helpers.crear_usuario('cotiza.solo.consulta', empresa, ROLE_READONLY)
    web_l = ClienteWeb()
    helpers.iniciar_sesion(web_l, lector, empresa=empresa)
    alta(web, empresa)   # ya existe: quien no puede cotizar tampoco se entera
    for datos in ({**CLIENTE, 'action': 'create_client', 'empresa': empresa.pk},
                  {'action': 'validate_client', 'pattern': 'dni', 'parameter': RUC, 'empresa': empresa.pk}):
        r = web_l.post(COTIZACION, datos)
        assert r.status_code in (302, 403) and b'existente' not in r.content, r.status_code
    assert cuenta(empresa) == 1


def test_la_identificacion_de_otra_empresa_no_cuenta(web, empresa, empresa_b):
    helpers.crear_cliente('cc.ajeno.cotizacion', empresa_b, RUC, '0990000031')
    validar = {'action': 'validate_client', 'pattern': 'dni', 'parameter': RUC, 'empresa': empresa.pk}
    assert web.post(COTIZACION, validar).json() == {'valid': True}
    r = alta(web, empresa)
    assert r.status_code == 200 and r.json()['dni'] == RUC
    assert (cuenta(empresa), cuenta(empresa_b)) == (1, 1)


def test_solo_crea_en_la_empresa_en_que_se_abrio_el_editor(client, empresa, empresa_b, admin):
    Membership.objects.create(user=admin, company=empresa_b, group=Membership.objects.get(user=admin, company=empresa).group)
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    sin_empresa = client.post(COTIZACION, {**CLIENTE, 'action': 'create_client'})
    assert (sin_empresa.status_code, sin_empresa.json()['codigo']) == (409, 'sin_empresa')
    client.post('/empresas/cambiar/', {'company': empresa_b.pk})   # otra pestaña cambia la empresa activa
    usuarios, membresias = User.objects.count(), Membership.objects.count()
    for accion in ('create_client', 'validate_client'):
        r = client.post(COTIZACION, {**CLIENTE, 'action': accion, 'pattern': 'dni', 'parameter': RUC, 'empresa': empresa.pk})
        assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada')
    assert (cuenta(empresa), cuenta(empresa_b)) == (0, 0)
    assert (User.objects.count(), Membership.objects.count()) == (usuarios, membresias)


def test_la_factura_responde_como_siempre(web, empresa):
    """La alta rápida es una sola: la de la factura conserva su mensaje y su forma de error."""
    primero = alta(web, empresa, url=FACTURA).json()
    repetido = alta(web, empresa, url=FACTURA, **OTRO).json()
    assert repetido == {'error': {'dni': ['Ya existe un cliente con esta identificación. Puedes buscarlo aquí.']},
                        'codigo': 'cliente_repetido', 'existente': primero}
    assert alta(web, empresa, url=COTIZACION, **OTRO).json()['existente'] == primero   # y es el mismo cliente para las dos
