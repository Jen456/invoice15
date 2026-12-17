"""Usuarios de la empresa: a un Propietario solo lo gestiona otro Propietario (o la plataforma) y la empresa no se queda
sin Propietario activo (core/tenancy/users.py). Antes, un Administrador con permiso de usuarios podía cambiarle la clave
al Propietario y entrar con su cuenta, bajarle el rol, desactivarlo o quitarlo de la empresa."""
import pytest
from crum import set_current_request
from django.contrib.auth.models import Group

from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ADMIN, ROLE_OWNER, ROLE_SELLER, Membership
from core.tenancy.users import MENSAJE_PROPIETARIO, MENSAJE_SIN_PROPIETARIO
from core.user.forms import UserForm
from tests import helpers

pytestmark = pytest.mark.django_db


def editar(client, usuario, rol, activo=True):
    datos = {'action': 'edit', 'names': usuario.names, 'username': usuario.username, 'email': usuario.email,
             'groups': Group.objects.get(name=rol).pk, 'password': ''}
    if activo:
        datos['is_active'] = 'on'
    return client.post(f'/user/update/{usuario.pk}/', datos)


def membresia(usuario, empresa):
    return Membership.objects.get(user=usuario, company=empresa)


@pytest.fixture
def administrador(empresa):
    return helpers.crear_usuario('administrador.a', empresa, ROLE_ADMIN)


@pytest.fixture
def vendedor(empresa):
    return helpers.crear_usuario('vendedor.a', empresa, ROLE_SELLER)


class TestAdministradorNoGestionaPropietarios:

    @pytest.mark.parametrize('accion', ['reset_password', 'update_password'])
    def test_no_cambia_la_clave_del_propietario(self, client, admin, administrador, accion):
        helpers.iniciar_sesion(client, administrador)
        r = client.post('/user/', {'action': accion, 'id': admin.pk, 'password': 'Otra-clave-segura-987'})
        assert r.status_code == 403 and r.json()['error'] == MENSAJE_PROPIETARIO
        admin.refresh_from_db()
        assert admin.check_password(helpers.CLAVE)

    def test_no_edita_ni_baja_de_rol_al_propietario(self, client, admin, administrador, empresa):
        helpers.iniciar_sesion(client, administrador)
        assert client.get(f'/user/update/{admin.pk}/').status_code == 404
        assert editar(client, admin, ROLE_SELLER, activo=False).status_code == 404
        m = membresia(admin, empresa)
        assert m.group.name == ROLE_OWNER and m.is_active

    def test_no_quita_al_propietario(self, client, admin, administrador, empresa):
        helpers.iniciar_sesion(client, administrador)
        assert 'error' in client.post(f'/user/delete/{admin.pk}/').json()   # la vista responde los errores en JSON
        assert membresia(admin, empresa).group.name == ROLE_OWNER

    def test_sigue_gestionando_al_resto(self, client, administrador, vendedor, empresa):
        helpers.iniciar_sesion(client, administrador)
        r = client.post('/user/', {'action': 'update_password', 'id': vendedor.pk, 'password': 'Otra-clave-segura-987'})
        assert r.status_code == 200 and 'error' not in r.json()
        vendedor.refresh_from_db()
        assert vendedor.check_password('Otra-clave-segura-987')
        assert 'error' not in editar(client, vendedor, ROLE_SELLER, activo=False).json()
        assert membresia(vendedor, empresa).is_active is False

    def test_listado_marca_quien_es_gestionable(self, client, admin, administrador, vendedor):
        helpers.iniciar_sesion(client, administrador)
        filas = {u['username']: u['gestionable'] for u in client.post('/user/', {'action': 'search'}).json()}
        assert filas == {admin.username: False, administrador.username: True, vendedor.username: True}
        client.logout()
        helpers.iniciar_sesion(client, admin)
        assert all(u['gestionable'] for u in client.post('/user/', {'action': 'search'}).json())


class TestPropietarios:

    def test_un_propietario_gestiona_a_otro(self, client, admin, empresa):
        socio = helpers.crear_usuario('socio.a', empresa, ROLE_OWNER)
        helpers.iniciar_sesion(client, admin)
        r = client.post('/user/', {'action': 'update_password', 'id': socio.pk, 'password': 'Otra-clave-segura-987'})
        assert 'error' not in r.json()
        assert 'error' not in editar(client, socio, ROLE_ADMIN).json()
        assert membresia(socio, empresa).group.name == ROLE_ADMIN

    def test_el_unico_propietario_no_se_baja_de_rol_ni_se_desactiva(self, client, admin, empresa):
        helpers.iniciar_sesion(client, admin)
        for rol, activo in ((ROLE_ADMIN, True), (ROLE_OWNER, False)):
            error = editar(client, admin, rol, activo=activo).json()['error']
            assert MENSAJE_SIN_PROPIETARIO in str(error)
        m = membresia(admin, empresa)
        assert m.group.name == ROLE_OWNER and m.is_active

    def test_con_otro_propietario_activo_si_puede_cambiarse(self, client, admin, empresa):
        helpers.crear_usuario('socio.a', empresa, ROLE_OWNER)
        helpers.iniciar_sesion(client, admin)
        assert 'error' not in editar(client, admin, ROLE_ADMIN).json()
        assert membresia(admin, empresa).group.name == ROLE_ADMIN

    def test_al_guardar_se_repite_la_comprobacion(self, rf, admin, empresa):
        """Dos Propietarios que se bajan a la vez: el segundo validó su formulario cuando el otro aún era Propietario."""
        socio = helpers.crear_usuario('socio.a', empresa, ROLE_OWNER)
        peticion = rf.post(f'/user/update/{admin.pk}/')
        peticion.user, peticion.company, peticion.membership = admin, empresa, membresia(admin, empresa)
        set_current_request(peticion)
        try:
            with company_context(empresa):
                form = UserForm(data={'names': admin.names, 'username': admin.username, 'email': admin.email,
                                      'groups': Group.objects.get(name=ROLE_ADMIN).pk, 'password': '', 'is_active': 'on'},
                                instance=admin)
                assert form.is_valid()   # con el socio activo, bajarse de rol se permite
                Membership.objects.filter(user=socio, company=empresa).update(group=Group.objects.get(name=ROLE_ADMIN))
                assert form.save()['error'] == MENSAJE_SIN_PROPIETARIO
        finally:
            set_current_request(None)
        assert membresia(admin, empresa).group.name == ROLE_OWNER

    def test_la_plataforma_no_quita_al_unico_propietario(self, client, admin, superusuario, empresa):
        helpers.iniciar_sesion(client, superusuario, empresa=empresa)
        r = client.post(f'/user/delete/{admin.pk}/')
        assert r.json()['error'] == MENSAJE_SIN_PROPIETARIO
        assert membresia(admin, empresa).group.name == ROLE_OWNER


class TestAislamiento:

    def test_propietario_de_otra_empresa_no_se_gestiona(self, client, admin, empresa_b):
        ajeno = helpers.crear_usuario('propietario.b', empresa_b, ROLE_OWNER)
        helpers.iniciar_sesion(client, admin)
        assert client.post('/user/', {'action': 'update_password', 'id': ajeno.pk, 'password': 'X-clave-987654'}).status_code == 404
        assert client.get(f'/user/update/{ajeno.pk}/').status_code == 404
        assert 'error' in client.post(f'/user/delete/{ajeno.pk}/').json()
        ajeno.refresh_from_db()
        assert ajeno.check_password(helpers.CLAVE) and membresia(ajeno, empresa_b).group.name == ROLE_OWNER
