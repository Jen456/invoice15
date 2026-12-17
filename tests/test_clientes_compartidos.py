"""Directorio de clientes compartido entre los RUC de un plan Multiempresa (piloto FPA_CLIENTES_COMPARTIDOS): crear, editar
y borrar en un RUC se refleja en los demás del grupo; cada RUC conserva su propia ficha, sus ventas y sus proformas."""
from datetime import date, timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from core.pos import clientes_compartidos as cc
from core.pos.clientes import consumidor_final
from core.pos.models import Client
from core.proformas.models import Proforma
from core.suscripciones import servicios as sv
from core.tenancy.context import company_context, platform_scope
from core.tenancy.models import ROLE_OWNER
from tests import helpers

pytestmark = pytest.mark.django_db

ALTA = '/pos/client/add/'
FICHA = {'names': 'COMPRADOR COMPARTIDO', 'email': 'comprador@example.com', 'extra_emails': '', 'dni': 'PA12345',
         'identification_type': '08', 'mobile': '0991112233', 'birthdate': '', 'address': 'Guayaquil',
         'send_email_invoice': 'on'}


def datos_ruc(ruc):
    return {'ruc': ruc, 'business_name': f'ADICIONAL {ruc[-6:]}', 'tradename': '', 'main_address': 'Guayaquil',
            'email': 'adicional@example.com', 'mobile': '0990000000'}


@pytest.fixture
def titular():
    empresa = helpers.crear_empresa('TITULAR', plan=None)
    helpers.dar_plan(empresa, 'multiempresa')
    return empresa


@pytest.fixture
def dueno(titular):
    return helpers.crear_usuario('dueno.grupo', titular, ROLE_OWNER)


@pytest.fixture
def grupo(titular, dueno):
    """Titular + 2 RUC adicionales (el dueño es Propietario de los tres)."""
    return [titular, sv.agregar_empresa(titular, dueno, datos_ruc('0990000011001')),
            sv.agregar_empresa(titular, dueno, datos_ruc('0990000012001'))]


@pytest.fixture
def piloto(settings, titular):
    settings.FPA_CLIENTES_COMPARTIDOS = [titular.ruc]


def clientes(empresa):
    with company_context(empresa):
        return {c.dni: c for c in Client.objects.select_related('user')}


def entrar(client, usuario, empresa):
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return client


def alta(client, **cambios):
    respuesta = client.post(ALTA, {'action': 'add', **FICHA, **cambios}).json()
    assert 'error' not in respuesta, respuesta
    return respuesta


class TestGrupo:

    def test_sin_piloto_cada_ruc_sigue_con_sus_clientes(self, client, grupo, dueno):
        titular, a, b = grupo
        alta(entrar(client, dueno, a))
        assert 'PA12345' in clientes(a)
        assert 'PA12345' not in clientes(titular) and 'PA12345' not in clientes(b)
        assert cc.grupo_de(a) == []

    def test_el_grupo_es_el_titular_y_sus_adicionales(self, piloto, grupo):
        titular, a, b = grupo
        ajena = helpers.crear_empresa('AJENA')
        for empresa in grupo:
            assert [e.pk for e in cc.grupo_de(empresa)] == sorted(e.pk for e in grupo)
        assert cc.grupo_de(ajena) == [] and cc.titular_de(b) == titular

    def test_un_ruc_de_adicional_en_la_lista_no_habilita(self, settings, grupo):
        settings.FPA_CLIENTES_COMPARTIDOS = [grupo[1].ruc]
        assert cc.grupo_de(grupo[1]) == []

    def test_titular_sin_adicionales_no_comparte(self, settings):
        sola = helpers.crear_empresa('SOLA')
        settings.FPA_CLIENTES_COMPARTIDOS = [sola.ruc]
        assert cc.grupo_de(sola) == []


class TestSincronizar:

    def test_crear_en_un_ruc_lo_crea_en_los_demas(self, client, piloto, grupo, dueno):
        titular, a, b = grupo
        ajena = helpers.crear_empresa('AJENA')
        alta(entrar(client, dueno, a))
        original = clientes(a)['PA12345']
        assert original.user.is_active   # la ficha original sigue entrando al portal del comprador
        for empresa in (titular, b):
            copia = clientes(empresa)['PA12345']
            assert copia.pk != original.pk and copia.user_id != original.user_id and copia.company_id == empresa.pk
            assert (copia.user.names, copia.user.email, copia.mobile, copia.address, copia.identification_type) == \
                   ('COMPRADOR COMPARTIDO', 'comprador@example.com', '0991112233', 'Guayaquil', '08')
            assert not copia.user.is_active and not copia.user.has_usable_password()
        assert 'PA12345' not in clientes(ajena)

    def test_editar_en_un_ruc_actualiza_los_demas_incluso_la_identificacion(self, client, piloto, grupo, dueno):
        titular, a, b = grupo
        alta(entrar(client, dueno, a))
        entrar(client, dueno, b)
        copia_b = clientes(b)['PA12345']
        respuesta = client.post(f'/pos/client/update/{copia_b.pk}/', {
            'action': 'edit', **FICHA, 'names': 'NOMBRE CORREGIDO', 'dni': 'PA99999', 'address': 'Quito',
            'email': 'nuevo@example.com'}).json()
        assert 'error' not in respuesta, respuesta
        for empresa in grupo:
            fichas = clientes(empresa)
            assert 'PA12345' not in fichas
            assert (fichas['PA99999'].user.names, fichas['PA99999'].address, fichas['PA99999'].user.email) == \
                   ('NOMBRE CORREGIDO', 'Quito', 'nuevo@example.com')

    def test_editar_sin_cambios_no_toca_las_copias(self, piloto, grupo):
        titular, a, b = grupo
        with company_context(a):
            usuario = helpers.crear_usuario('comprador.x')
            cliente = Client.objects.create(user=usuario, dni='PA1', address='X')
        assert set(cc.propagar(cliente).values()) == {'creado'}
        assert set(cc.propagar(cliente).values()) == {'igual'}

    def test_el_consumidor_final_no_se_comparte(self, piloto, grupo):
        titular, a, b = grupo
        with company_context(a):
            final = consumidor_final(a)
        assert cc.propagar(final) == {} and cc.propagar_borrado(a, final.dni) == {}
        assert final.dni not in clientes(b)

    def test_alta_rapida_desde_ventas(self, client, piloto, grupo, dueno):
        titular, a, b = grupo
        entrar(client, dueno, a)
        respuesta = client.post('/pos/sale/admin/add/', {'action': 'create_client', **FICHA, 'empresa': a.pk}).json()
        assert 'error' not in respuesta, respuesta
        assert all('PA12345' in clientes(e) for e in grupo)

    def test_aviso_en_el_formulario(self, client, piloto, grupo, dueno):
        entrar(client, dueno, grupo[1])
        html = client.get(ALTA).content.decode()
        assert 'data-directorio-compartido="3"' in html and 'los 3 RUC de tu plan' in html

    def test_sin_piloto_no_hay_aviso(self, client, grupo, dueno):
        entrar(client, dueno, grupo[1])
        assert 'data-directorio-compartido' not in client.get(ALTA).content.decode()


class TestBorrar:

    def test_borrar_lo_quita_donde_no_tiene_facturas_ni_proformas(self, client, piloto, grupo, dueno):
        titular, a, b = grupo
        alta(entrar(client, dueno, a))
        producto = helpers.crear_producto(titular)
        helpers.crear_venta(titular, clientes(titular)['PA12345'], dueno, producto)
        with company_context(b):
            Proforma.objects.create(cliente=clientes(b)["PA12345"], cliente_nombre="COMPRADOR COMPARTIDO", numero=1,
                                    valida_hasta=date.today() + timedelta(days=15))
        tercera = sv.agregar_empresa(titular, dueno, datos_ruc('0990000013001'))
        assert 'PA12345' in clientes(tercera)   # al sumarse al plan recibió el directorio
        respuesta = client.post(f'/pos/client/delete/{clientes(a)["PA12345"].pk}/').json()
        assert 'error' not in respuesta, respuesta
        assert 'PA12345' not in clientes(a) and 'PA12345' not in clientes(tercera)
        assert 'PA12345' in clientes(titular) and 'PA12345' in clientes(b)

    def test_si_no_se_puede_borrar_en_el_ruc_actual_no_se_borra_en_ninguno(self, client, piloto, grupo, dueno):
        titular, a, b = grupo
        alta(entrar(client, dueno, a))
        helpers.crear_venta(a, clientes(a)['PA12345'], dueno, helpers.crear_producto(a))
        respuesta = client.post(f'/pos/client/delete/{clientes(a)["PA12345"].pk}/').json()
        assert 'error' in respuesta
        assert all('PA12345' in clientes(e) for e in grupo)


class TestUnificar:

    @pytest.fixture
    def repetidos(self, grupo):
        """PA1 en los tres RUC con datos distintos (la más reciente, en b); PA2 solo en el titular."""
        titular, a, b = grupo
        for empresa, nombre, direccion in ((a, 'NOMBRE VIEJO', 'Dirección vieja'), (titular, 'NOMBRE MEDIO', 'Medio'),
                                           (b, 'NOMBRE NUEVO', 'Dirección nueva')):
            with company_context(empresa):
                usuario = helpers.crear_usuario(f'pa1.{empresa.pk}')
                usuario.names = nombre
                usuario.save()
                Client.objects.create(user=usuario, dni='PA1', address=direccion)
        with company_context(titular):
            Client.objects.create(user=helpers.crear_usuario('pa2'), dni='PA2', address='Solo titular')
            consumidor_final(titular)
        return grupo

    def test_simulacion_no_cambia_nada(self, piloto, repetidos, tmp_path):
        titular, a, b = repetidos
        informe = tmp_path / 'informe.csv'
        salida = StringIO()
        call_command('unificar_clientes_grupo', '--titular', titular.ruc, '--informe', str(informe), stdout=salida)
        assert 'SIMULACIÓN' in salida.getvalue() and 'a crear 2, a actualizar 2, iguales 2' in salida.getvalue()
        assert clientes(a)['PA1'].address == 'Dirección vieja' and 'PA2' not in clientes(a)
        texto = informe.read_text(encoding='utf-8')
        assert 'NOMBRE VIEJO' in texto and 'NOMBRE NUEVO' in texto and 'Dirección vieja' in texto

    def test_aplicar_copia_y_gana_la_ficha_mas_reciente(self, piloto, repetidos):
        titular, a, b = repetidos
        call_command('unificar_clientes_grupo', '--titular', titular.ruc, '--aplicar', stdout=StringIO())
        for empresa in repetidos:
            fichas = clientes(empresa)
            assert (fichas['PA1'].user.names, fichas['PA1'].address) == ('NOMBRE NUEVO', 'Dirección nueva')
            assert fichas['PA2'].address == 'Solo titular'
            assert sum(1 for dni in fichas if dni == '9999999999999') == (1 if empresa == titular else 0)
        salida = StringIO()
        call_command('unificar_clientes_grupo', '--titular', titular.ruc, stdout=salida)
        assert 'a crear 0, a actualizar 0, iguales 6' in salida.getvalue()

    def test_errores_del_comando(self, piloto, grupo, settings):
        with pytest.raises(CommandError, match='no es la empresa titular'):
            call_command('unificar_clientes_grupo', '--titular', grupo[1].ruc)
        with pytest.raises(CommandError, match='No hay una empresa'):
            call_command('unificar_clientes_grupo', '--titular', '0999999999001')
        settings.FPA_CLIENTES_COMPARTIDOS = []
        with pytest.raises(CommandError, match='no comparte clientes'):
            call_command('unificar_clientes_grupo', '--titular', grupo[0].ruc)


def test_las_demas_empresas_no_ven_las_copias(piloto, grupo):
    """Cada copia es una fila de su RUC: con la empresa activa solo se ve la propia (RLS en PostgreSQL)."""
    titular, a, b = grupo
    with company_context(a):
        cliente = Client.objects.create(user=helpers.crear_usuario('aislado'), dni='PA7', address='X')
    cc.propagar(cliente)
    with company_context(b):
        assert list(Client.objects.filter(dni='PA7').values_list('company_id', flat=True)) == [b.pk]
    with platform_scope():
        assert Client.all_companies.filter(dni='PA7').count() == 3
