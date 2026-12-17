"""Cierre comercial (ventas): un cliente y un proveedor por identificación y empresa, con respuesta para «usar el existente».

La identificación se compara normalizada (con o sin espacios, en cualquier caja) dentro de la empresa activa. Cuando ya
existe, la respuesta lleva `codigo` y `existente` para que la pantalla ofrezca usarlo en vez de crear otro: en la factura
y en la pantalla de clientes, en la pantalla de proveedores y en el alta desde la compra. Datos ficticios.
"""
import pytest

from core.pos import clientes
from core.pos.models import Client, Provider
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_READONLY
from core.user.models import User
from tests import helpers

pytestmark = pytest.mark.django_db
VENTAS, CLIENTES, PROVEEDORES, COMPRAS = '/pos/sale/admin/add/', '/pos/client/', '/pos/provider/', '/pos/purchase/add/'
RUC, RUC_ESCRITO, OTRO_RUC = '0992560541001', ' 0992560541 001 ', '0990000001001'
CLIENTE = {'identification_type': '04', 'dni': RUC, 'names': 'CLIENTE FICTICIO DEL CIERRE', 'address': 'Direccion ficticia',
           'mobile': '0990000011', 'email': 'cliente.cierre@example.test', 'birthdate': '', 'extra_emails': ''}
OTRO = {'names': 'OTRO NOMBRE FICTICIO', 'email': 'otro.cierre@example.test', 'mobile': '0990000012'}
PROVEEDOR = {'name': 'PROVEEDOR FICTICIO DEL CIERRE S.A.', 'tipo_identificacion': '04', 'ruc': OTRO_RUC, 'tipo_sujeto': '',
             'parte_relacionada': 'no', 'mobile': '0991112233', 'email': 'proveedor.cierre@example.com',
             'address': 'Av. Ficticia 1'}
OTRO_PROVEEDOR = {'name': 'OTRA RAZON SOCIAL FICTICIA', 'mobile': '0991112244', 'email': 'otra.razon@example.com'}
EN_LA_FACTURA = 'Ya existe un cliente con esta identificación. Puedes buscarlo aquí.'


@pytest.fixture
def web(client, empresa, admin):
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def alta_en_factura(web, empresa, **cambios):
    return web.post(VENTAS, {**CLIENTE, 'action': 'create_client', 'empresa': empresa.pk, **cambios}).json()


def cuenta(empresa, Modelo=Client):
    with company_context(empresa):
        return Modelo.objects.count()


def a_la_vez(monkeypatch):
    """La otra pestaña guarda entre la validación y el guardado: la primera comprobación todavía no ve al cliente."""
    real, llamadas = clientes.con_identificacion, []

    def primero_no_lo_ve(numero, excluir=None):
        llamadas.append(numero)
        return None if len(llamadas) == 1 else real(numero, excluir)
    monkeypatch.setattr(clientes, 'con_identificacion', primero_no_lo_ve)


class TestClienteRepetido:

    @pytest.mark.parametrize('carrera', [False, True])
    def test_la_factura_devuelve_el_existente(self, web, empresa, monkeypatch, carrera):
        primero = alta_en_factura(web, empresa)
        assert primero['id'] and primero['dni'] == RUC
        usuarios = User.objects.count()
        if carrera:
            a_la_vez(monkeypatch)
        repetido = alta_en_factura(web, empresa, dni=RUC_ESCRITO, **OTRO)
        assert repetido['error']['dni'] == [EN_LA_FACTURA] and repetido['codigo'] == 'cliente_repetido'
        # El mismo objeto que da el buscador de la factura: la pantalla lo selecciona sin otra consulta.
        assert repetido['existente'] == primero
        assert cuenta(empresa) == 1 and User.objects.count() == usuarios   # ni cliente ni usuario de más

    def test_la_validacion_de_la_factura_normaliza(self, web, empresa):
        primero = alta_en_factura(web, empresa)
        for escrito in (RUC, RUC_ESCRITO):
            r = web.post(VENTAS, {'action': 'validate_client', 'pattern': 'dni', 'parameter': escrito, 'empresa': empresa.pk}).json()
            assert (r['valid'], r['message'], r['codigo']) == (False, EN_LA_FACTURA, 'cliente_repetido')
            assert r['existente']['id'] == primero['id'] and r['existente']['text'] == primero['text']
        libre = web.post(VENTAS, {'action': 'validate_client', 'pattern': 'dni', 'parameter': OTRO_RUC, 'empresa': empresa.pk})
        assert libre.json() == {'valid': True}

    @pytest.mark.parametrize('carrera', [False, True])
    def test_la_pantalla_de_clientes_devuelve_el_existente(self, web, empresa, monkeypatch, carrera):
        primero = alta_en_factura(web, empresa)
        esperado = {'id': primero['id'], 'text': primero['text'], 'url': f"/pos/client/update/{primero['id']}/"}
        validacion = web.post(f'{CLIENTES}add/', {'action': 'validate_data', 'pattern': 'dni', 'parameter': RUC_ESCRITO}).json()
        assert validacion == {'valid': False, 'codigo': 'cliente_repetido', 'existente': esperado}
        usuarios = User.objects.count()
        if carrera:
            a_la_vez(monkeypatch)
        r = web.post(f'{CLIENTES}add/', {**CLIENTE, 'action': 'add', 'dni': RUC_ESCRITO, **OTRO}).json()
        # Mensaje junto al campo (no el texto de la base de datos) y el cliente que ya existe.
        assert r == {'error': {'dni': ['Ya existe un cliente con esta identificación en tu empresa.']},
                     'codigo': 'cliente_repetido', 'existente': esperado}
        assert cuenta(empresa) == 1 and User.objects.count() == usuarios

    def test_editar_no_choca_consigo_mismo_y_si_con_otro(self, web, empresa):
        primero = alta_en_factura(web, empresa)
        segundo = alta_en_factura(web, empresa, dni=OTRO_RUC, **OTRO)
        editar = f"{CLIENTES}update/{segundo['id']}/"
        assert web.post(editar, {'action': 'validate_data', 'pattern': 'dni', 'parameter': OTRO_RUC}).json() == {'valid': True}
        assert web.post(editar, {**CLIENTE, 'action': 'edit', 'dni': OTRO_RUC, **OTRO, 'address': 'Otra direccion'}).json() == {}
        r = web.post(editar, {**CLIENTE, 'action': 'edit', 'dni': RUC_ESCRITO, **OTRO}).json()
        assert r['codigo'] == 'cliente_repetido' and r['existente']['id'] == primero['id'] and 'dni' in r['error']
        with company_context(empresa):
            guardado = Client.objects.get(pk=segundo['id'])
        assert (guardado.dni, guardado.address) == (OTRO_RUC, 'Otra direccion')

    def test_la_identificacion_de_otra_empresa_no_cuenta(self, web, empresa, empresa_b):
        ajeno = helpers.crear_cliente('cc.cliente.de.b', empresa_b, RUC, '0990000003')
        libre = {'valid': True}
        assert web.post(VENTAS, {'action': 'validate_client', 'pattern': 'dni', 'parameter': RUC, 'empresa': empresa.pk}).json() == libre
        assert web.post(f'{CLIENTES}add/', {'action': 'validate_data', 'pattern': 'dni', 'parameter': RUC}).json() == libre
        creado = alta_en_factura(web, empresa)   # la empresa A crea el suyo; nada de B viaja en la respuesta
        assert creado['id'] != ajeno.pk and creado['user']['names'] == CLIENTE['names']
        assert (cuenta(empresa), cuenta(empresa_b)) == (1, 1)

    def test_sin_permiso_no_se_informa_del_existente(self, client, empresa, admin):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        alta_en_factura(client, empresa)
        client.post('/logout/')
        lector = helpers.crear_usuario('cc.solo.consulta', empresa, ROLE_READONLY)
        helpers.iniciar_sesion(client, lector, empresa=empresa)
        for url, datos in ((VENTAS, {'action': 'validate_client', 'pattern': 'dni', 'parameter': RUC, 'empresa': empresa.pk}),
                           (VENTAS, {**CLIENTE, 'action': 'create_client', 'empresa': empresa.pk}),
                           (f'{CLIENTES}add/', {'action': 'validate_data', 'pattern': 'dni', 'parameter': RUC}),
                           (f'{PROVEEDORES}add/', {'action': 'validate_data', 'pattern': 'ruc', 'parameter': RUC})):
            r = client.post(url, datos)
            assert r.status_code in (302, 403) and b'existente' not in r.content, (url, r.status_code)


class TestProveedorRepetido:

    def test_la_pantalla_y_la_compra_devuelven_el_existente(self, web, empresa):
        primero = web.post(f'{PROVEEDORES}add/', {**PROVEEDOR, 'action': 'add'}).json()
        assert primero['id'] and primero['ruc'] == OTRO_RUC
        escrito = ' 0990000001 001 '
        validacion = web.post(f'{PROVEEDORES}add/', {'action': 'validate_data', 'pattern': 'ruc', 'parameter': escrito}).json()
        assert (validacion['valid'], validacion['codigo'], validacion['existente']['id']) == (False, 'proveedor_repetido', primero['id'])
        for url, accion in ((f'{PROVEEDORES}add/', 'add'), (COMPRAS, 'create_provider')):
            r = web.post(url, {**PROVEEDOR, **OTRO_PROVEEDOR, 'ruc': escrito, 'action': accion}).json()
            assert r['error']['ruc'] == ['Ya existe un proveedor con esta identificación en tu empresa.']
            assert r['codigo'] == 'proveedor_repetido' and r['existente']['id'] == primero['id']
            assert r['existente']['text'] == primero['text']   # el mismo objeto que da el buscador de la compra
        assert cuenta(empresa, Provider) == 1

    def test_editar_no_choca_consigo_mismo_y_otros_errores_no_avisan(self, web, empresa):
        primero = web.post(f'{PROVEEDORES}add/', {**PROVEEDOR, 'action': 'add'}).json()
        editar = f"{PROVEEDORES}update/{primero['id']}/"
        assert web.post(editar, {'action': 'validate_data', 'pattern': 'ruc', 'parameter': OTRO_RUC}).json() == {'valid': True}
        assert web.post(editar, {**PROVEEDOR, 'action': 'edit', 'address': 'Otra direccion'}).json()['address'] == 'Otra direccion'
        # Otro proveedor con la misma razón social pero otra identificación: error del campo, sin «usar el existente».
        r = web.post(f'{PROVEEDORES}add/', {**PROVEEDOR, **OTRO_PROVEEDOR, 'name': PROVEEDOR['name'], 'ruc': RUC, 'action': 'add'}).json()
        assert 'name' in r['error'] and 'codigo' not in r and 'existente' not in r

    def test_el_guardado_compara_como_la_validacion_remota(self, web, empresa):
        """Pasaporte escrito con espacio: si la validación remota dice «repetido», el guardado tampoco crea otro."""
        pasaporte = {**PROVEEDOR, 'tipo_identificacion': '06', 'tipo_sujeto': '01', 'ruc': 'AB123456'}
        primero = web.post(f'{PROVEEDORES}add/', {**pasaporte, 'action': 'add'}).json()
        assert primero['id'] and primero['ruc'] == 'AB123456'
        validacion = web.post(f'{PROVEEDORES}add/', {'action': 'validate_data', 'pattern': 'ruc', 'parameter': 'ab 123456'}).json()
        assert (validacion['valid'], validacion['codigo']) == (False, 'proveedor_repetido')
        r = web.post(f'{PROVEEDORES}add/', {**pasaporte, **OTRO_PROVEEDOR, 'ruc': 'ab 123456', 'action': 'add'}).json()
        assert r['error']['ruc'] == ['Ya existe un proveedor con esta identificación en tu empresa.']
        assert r['codigo'] == 'proveedor_repetido' and r['existente']['id'] == primero['id']
        assert cuenta(empresa, Provider) == 1

    def test_la_identificacion_de_otra_empresa_no_cuenta(self, web, empresa, empresa_b):
        with company_context(empresa_b):
            Provider.objects.create(name='PROVEEDOR DE B', ruc=OTRO_RUC, mobile='0991112255', email='de.b@example.com')
        r = web.post(f'{PROVEEDORES}add/', {'action': 'validate_data', 'pattern': 'ruc', 'parameter': OTRO_RUC}).json()
        assert r == {'valid': True}
        creado = web.post(f'{PROVEEDORES}add/', {**PROVEEDOR, 'action': 'add'}).json()
        assert creado['id'] and 'error' not in creado
        assert (cuenta(empresa, Provider), cuenta(empresa_b, Provider)) == (1, 1)


class TestFichasAntiguas:
    """Fichas guardadas antes del cierre con el mismo pasaporte escrito con y sin espacio (el índice único las admite):
    editar otro dato sin tocar la identificación sigue funcionando."""

    def test_el_cliente_se_sigue_editando(self, web, empresa):
        helpers.crear_cliente('cc.pasaporte.a', empresa, 'AB123456', '0990000041')
        antiguo = helpers.crear_cliente('cc.pasaporte.b', empresa, 'AB 123456', '0990000042')
        r = web.post(f'{CLIENTES}update/{antiguo.pk}/', {
            **CLIENTE, 'action': 'edit', 'identification_type': '06', 'dni': 'AB 123456', 'names': 'cc.pasaporte.b',
            'email': 'cc.pasaporte.b@example.com', 'mobile': '0990000042', 'address': 'Otra direccion'})
        assert r.json() == {}, r.content[:300]
        with company_context(empresa):
            assert Client.objects.get(pk=antiguo.pk).address == 'Otra direccion'
        # Cambiar a la identificación del otro sí se rechaza.
        r = web.post(f'{CLIENTES}update/{antiguo.pk}/', {
            **CLIENTE, 'action': 'edit', 'identification_type': '06', 'dni': 'ab123456', 'names': 'cc.pasaporte.b',
            'email': 'cc.pasaporte.b@example.com', 'mobile': '0990000042'}).json()
        assert r['codigo'] == 'cliente_repetido' and 'dni' in r['error']

    def test_el_proveedor_se_sigue_editando(self, web, empresa):
        with company_context(empresa):
            Provider.objects.create(name='PROVEEDOR PASAPORTE A', tipo_identificacion='06', tipo_sujeto='01', ruc='AB123456',
                                    mobile='0991112266', email='pasaporte.a@example.com')
            antiguo = Provider.objects.create(name='PROVEEDOR PASAPORTE B', tipo_identificacion='06', tipo_sujeto='01',
                                              ruc='AB 123456', mobile='0991112277', email='pasaporte.b@example.com')
        r = web.post(f'{PROVEEDORES}update/{antiguo.pk}/', {
            **PROVEEDOR, 'action': 'edit', 'name': antiguo.name, 'tipo_identificacion': '06', 'tipo_sujeto': '01',
            'ruc': 'AB 123456', 'mobile': antiguo.mobile, 'email': antiguo.email, 'address': 'Otra direccion'}).json()
        assert r.get('address') == 'Otra direccion' and 'codigo' not in r, r


class TestPerfilDelCliente:

    def test_guardar_el_perfil_conserva_la_identificacion(self, client, empresa):
        """El portal muestra identificación, tipo y «enviar factura» desactivados: el navegador no los envía."""
        cliente = helpers.crear_cliente('cc.cliente.portal', empresa, '0912345675', '0990000003')
        with company_context(empresa):
            Client.objects.filter(pk=cliente.pk).update(identification_type='05', send_email_invoice=True)
        helpers.iniciar_sesion(client, cliente.user, empresa=empresa)
        r = client.post(f'{CLIENTES}update/profile/', {'action': 'edit', 'names': 'cc.cliente.portal', 'mobile': '0990000099',
                                                       'email': 'cc.cliente.portal@example.com', 'address': 'Nueva direccion',
                                                       'birthdate': '', 'extra_emails': ''})
        assert r.status_code == 200 and r.json() == {}, r.content[:300]
        with company_context(empresa):
            guardado = Client.objects.get(pk=cliente.pk)
        assert (guardado.mobile, guardado.address) == ('0990000099', 'Nueva direccion')
        assert (guardado.dni, guardado.identification_type, guardado.send_email_invoice) == ('0912345675', '05', True)
        assert cuenta(empresa) == 1   # edita su ficha: antes creaba otro cliente, con la identificación vacía
        # Y no puede cambiarlos aunque los envíe a mano.
        client.post(f'{CLIENTES}update/profile/', {'action': 'edit', 'names': 'cc.cliente.portal', 'mobile': '0990000099',
                                                   'email': 'cc.cliente.portal@example.com', 'address': 'Nueva direccion',
                                                   'birthdate': '', 'extra_emails': '', 'dni': RUC, 'identification_type': '04'})
        with company_context(empresa):
            assert Client.objects.get(pk=cliente.pk).dni == '0912345675'
        validacion = client.post(f'{CLIENTES}update/profile/', {'action': 'validate_data', 'pattern': 'mobile', 'parameter': '0990000099'})
        assert validacion.json() == {'valid': True}
