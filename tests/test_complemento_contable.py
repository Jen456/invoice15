"""Acceso al Complemento Contable en el servidor (core/suscripciones): /tributario/ y /contabilidad/ exigen, además del plan
pagado, que la empresa activa esté en la lista de revisión FPA_COMPLEMENTO_CONTABLE_REVISION (D9 pendiente: no se habilita
comercialmente). Páginas, API, descargas y envíos; cambio de empresa; resumen del contador; «*» solo en local; la captura
rápida de recibos no se bloquea. El resto de las pruebas corre con «*» (conftest).

Única ruta de esos dos prefijos que responde con el complemento cerrado: GET /contabilidad/api/capacidades/, que explica el
bloqueo sin dar datos contables (tests/test_capacidades.py, que además recorre todas las demás y comprueba que siguen cerradas)."""
import pytest
from django.contrib.auth.models import Group

from core.suscripciones import reglas
from core.suscripciones.templatetags.suscripciones import bloqueado_por_plan
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, Membership
from tests import helpers

pytestmark = pytest.mark.django_db

PAGINAS = ('/tributario/libros/', '/tributario/revision/', '/tributario/empresas/', '/tributario/ats/', '/tributario/formularios/',
           '/contabilidad/kardex/', '/contabilidad/inventario/',
           # Páginas del recorrido contable (core/contabilidad/paginas.py)
           '/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/cuentas/importar/', '/contabilidad/apertura/',
           '/contabilidad/apertura/cartera/', '/contabilidad/apertura/historico/', '/contabilidad/diario/',
           '/contabilidad/diario/1/', '/contabilidad/mayor/', '/contabilidad/balance/', '/contabilidad/asientos/',
           '/contabilidad/asientos/nuevo/')
JSON = ('/contabilidad/api/diario/', '/contabilidad/api/diario/1/', '/contabilidad/api/integridad/',   # libro diario (bloque 2)
        '/tributario/api/libros/ventas/', '/tributario/api/revision/', '/tributario/api/empresas/', '/tributario/api/ats/',
        '/tributario/api/formularios/', '/tributario/libros/exportar/', '/tributario/ats/descargar/', '/tributario/formularios/exportar/',
        '/contabilidad/api/inventario/', '/contabilidad/api/kardex/productos/', '/contabilidad/inventario/exportar/',
        '/contabilidad/api/cuentas/', '/contabilidad/api/cuentas/importar/1/', '/contabilidad/api/inicio/',
        # Bloque 2 · Parte B (apertura en preparación)
        '/contabilidad/api/apertura/', '/contabilidad/api/apertura/1/', '/contabilidad/api/apertura/1/lineas/',
        '/contabilidad/api/apertura/importar/1/', '/contabilidad/api/apertura/respaldos/1/descargar/')


@pytest.fixture
def entrar(client, empresa, admin):
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


def bloqueada(respuesta):
    return respuesta.status_code == 403 and respuesta.json()['codigo'] == 'complemento_pendiente' \
        and respuesta.json()['plan'] == 'complemento_contable' and 'por anunciar' in respuesta.json()['error']


class TestCerrado:

    @pytest.fixture(autouse=True)
    def sin_lista(self, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []

    def test_paginas_vuelven_al_inicio_con_el_aviso(self, entrar):
        for url in PAGINAS:
            respuesta = entrar.get(url)
            assert respuesta.status_code == 302 and respuesta['Location'] == '/dashboard/', url
        mensajes = [str(m) for m in entrar.get('/dashboard/').context['messages']]
        assert any(reglas.MENSAJE_COMPLEMENTO == m for m in mensajes)

    def test_api_descargas_y_envios_responden_403(self, entrar, empresa):
        for url in JSON:
            assert bloqueada(entrar.get(f'{url}?empresa={empresa.pk}')), url
        assert bloqueada(entrar.post('/contabilidad/api/kardex/movimientos/', {'clave': 'complemento-0001'}))
        assert bloqueada(entrar.post('/contabilidad/kardex/', {'accion': 'registrar'}))
        assert bloqueada(entrar.post('/contabilidad/api/kardex/movimientos/1/anular/', {'motivo': 'x'}))
        # plan de cuentas: el alta y el cambio de una cuenta (envíos JSON con la empresa de la pestaña)
        assert bloqueada(entrar.post('/contabilidad/api/cuentas/', {'empresa': empresa.pk, 'clave': 'complemento-0002'},
                                     content_type='application/json'))
        assert bloqueada(entrar.patch('/contabilidad/api/cuentas/1/', {'empresa': empresa.pk, 'version': 1},
                                      content_type='application/json'))
        assert bloqueada(entrar.post('/contabilidad/api/cuentas/clasificar/', {'empresa': empresa.pk, 'cuenta_id': 1, 'version': 1,
                                                                             'clase': 'activo'}, content_type='application/json'))
        # importación del plan: la subida (formulario con el archivo), el mapeo y la confirmación
        assert bloqueada(entrar.post('/contabilidad/api/cuentas/importar/', {'empresa': empresa.pk, 'clave': 'complemento-0003'}))
        for paso in ('mapeo', 'confirmar'):
            assert bloqueada(entrar.post(f'/contabilidad/api/cuentas/importar/1/{paso}/', {'empresa': empresa.pk, 'clave': 'complemento-0004'},
                                         content_type='application/json'))

    def test_rutas_del_bloque_2_responden_403_con_causa_licencia(self, entrar, empresa):
        """Libro diario y apertura (bloque 2, corte 1): cada consulta y cada envío de sus rutas, con la causa del contrato de
        capacidades. Los envíos llevan la empresa de la pestaña en la consulta y en el cuerpo, como los manda la interfaz;
        la importación y los respaldos, como formulario multipart."""
        def cerrada(respuesta, url):
            assert bloqueada(respuesta) and respuesta.json()['causa'] == 'licencia', url
        consultas = [u for u in JSON if u.startswith(('/contabilidad/api/diario/', '/contabilidad/api/integridad/',
                                                      '/contabilidad/api/apertura/'))]
        assert len(consultas) == 8
        for url in consultas:
            cerrada(entrar.get(f'{url}?empresa={empresa.pk}'), url)
        envios = [('post', '/contabilidad/api/cuentas/clasificar/'), ('post', '/contabilidad/api/apertura/'),
                  ('patch', '/contabilidad/api/apertura/1/'), ('post', '/contabilidad/api/apertura/respaldos/1/anular/')] + [
            ('post', f'/contabilidad/api/apertura/1/{paso}/')
            for paso in ('mapear', 'descartar', 'validar', 'enviar', 'devolver', 'confirmar')]
        for metodo, url in envios:
            cerrada(getattr(entrar, metodo)(f'{url}?empresa={empresa.pk}', {'empresa': empresa.pk, 'version': 1,
                                                                            'clave': 'complemento-0005', 'revisado': True},
                                            content_type='application/json'), url)
        for url in ('/contabilidad/api/apertura/1/importar/', '/contabilidad/api/apertura/1/respaldos/'):
            cerrada(entrar.post(f'{url}?empresa={empresa.pk}', {'empresa': empresa.pk, 'clave': 'complemento-0006'}), url)

    def test_rutas_del_recorrido_responden_403_con_causa_licencia(self, entrar, empresa):
        """Las API que cada paquete del recorrido publica en la lista `RUTAS` de su módulo de vistas
        (core/contabilidad/urls.py, MODULOS_DE_RUTAS) y las páginas: cada consulta y cada envío, cerrados. Recorre lo que
        haya publicado: quien añade una ruta no edita esta prueba."""
        from core.contabilidad import paginas, urls as rutas

        def cerrada(respuesta, url):
            assert bloqueada(respuesta) and respuesta.json()['causa'] == 'licencia', url
        import re
        caminos = ['/contabilidad/' + re.sub(r'<(?:\w+:)?\w+>', '1', str(ruta.pattern))   # cada parámetro, con un 1
                   for modulo in rutas.MODULOS_DE_RUTAS for ruta in modulo.RUTAS]
        assert len(caminos) == len(set(caminos))
        for url in caminos:
            cerrada(entrar.get(f'{url}?empresa={empresa.pk}'), url)
            for metodo in ('post', 'patch'):
                cerrada(getattr(entrar, metodo)(f'{url}?empresa={empresa.pk}', {'empresa': empresa.pk, 'version': 1,
                                                                             'clave': 'complemento-0007'},
                                                content_type='application/json'), url)
            cerrada(entrar.post(f'{url}?empresa={empresa.pk}', {'empresa': empresa.pk, 'clave': 'complemento-0008'}), url)
        # Las páginas vuelven al inicio en un GET; un envío a su URL, 403.
        assert {p.url.replace('{id}', '1') for p in paginas.PAGINAS} == {u for u in PAGINAS if u not in (
            '/tributario/libros/', '/tributario/revision/', '/tributario/empresas/', '/tributario/ats/',
            '/tributario/formularios/', '/contabilidad/kardex/', '/contabilidad/inventario/')}
        for pagina in paginas.PAGINAS:
            url = pagina.url.replace('{id}', '1')
            cerrada(entrar.post(url, {'empresa': empresa.pk}), url)

    def test_la_captura_rapida_y_lo_demas_siguen_abiertos(self, entrar):
        assert entrar.get('/adjuntos/capturas/').status_code == 200
        assert entrar.get('/adjuntos/api/capturas/').status_code == 200
        assert entrar.get('/adjuntos/').status_code == 200
        assert entrar.get('/pos/sale/admin/').status_code == 200

    def test_comodin_no_vale_en_un_despliegue(self, entrar, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = ['*']
        settings.FPA_ENTORNO = 'pruebas'   # el sitio publicado se llama así: el comodín no lo abre
        assert entrar.get('/tributario/libros/').status_code == 302
        settings.FPA_ENTORNO = 'produccion'
        assert bloqueada(entrar.get('/tributario/api/revision/'))

    def test_el_menu_muestra_el_candado(self, entrar):
        estado = entrar.get('/dashboard/').context['fpa_plan']
        assert estado.complemento is False and bloqueado_por_plan('/tributario/libros/', estado)
        assert bloqueado_por_plan('/contabilidad/kardex/', estado) and not bloqueado_por_plan('/adjuntos/capturas/', estado)

    def test_el_menu_no_muestra_los_modulos_del_recorrido(self, entrar):
        """El kardex y el inventario siguen con su candado; los módulos nuevos del recorrido contable no aparecen."""
        pagina = entrar.get('/dashboard/').content.decode()
        assert 'href="/contabilidad/kardex/"' in pagina and 'href="/contabilidad/inventario/"' in pagina
        for url in ('/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/', '/contabilidad/diario/',
                    '/contabilidad/mayor/', '/contabilidad/balance/'):
            assert f'href="{url}"' not in pagina, url


class TestRevision:

    def test_empresa_de_la_lista(self, entrar, empresa, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        for url in PAGINAS:
            assert entrar.get(url).status_code == 200, url
        assert entrar.get('/tributario/api/revision/').status_code == 200
        assert entrar.get('/dashboard/').context['fpa_plan'].complemento is True

    def test_sin_lista_ni_el_plan_gratuito_ve_una_oferta(self, client, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        gratuita = helpers.crear_empresa('GRATIS SIN COMPLEMENTO', plan=None)
        dueno = helpers.crear_usuario('dueno.sin.complemento', gratuita, ROLE_OWNER)
        helpers.iniciar_sesion(client, dueno, empresa=gratuita)
        respuesta = client.get('/tributario/libros/')
        assert respuesta.status_code == 302 and respuesta['Location'] == '/dashboard/'   # no lleva a comprar un plan

    def test_la_lista_no_salta_el_plan_pagado(self, client, settings):
        gratuita = helpers.crear_empresa('GRATIS COMPLEMENTO', plan=None)
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [gratuita.ruc]
        dueno = helpers.crear_usuario('dueno.complemento.gratis', gratuita, ROLE_OWNER)
        helpers.iniciar_sesion(client, dueno, empresa=gratuita)
        respuesta = client.get('/tributario/libros/')
        assert respuesta.status_code == 302 and '/suscripcion/' in respuesta['Location']

    def test_cambio_de_empresa_y_resumen_del_contador(self, client, empresa, empresa_b, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        contador = helpers.crear_usuario('contador.complemento', empresa, ROLE_ACCOUNTANT)
        Membership.objects.create(user=contador, company=empresa_b, group=Group.objects.get(name=ROLE_ACCOUNTANT))
        helpers.iniciar_sesion(client, contador, empresa=empresa)
        datos = client.get('/tributario/api/empresas/').json()
        assert [e['empresa_id'] for e in datos['empresas']] == [empresa.pk]   # la otra empresa no está cubierta
        client.post('/empresas/cambiar/', {'company': empresa_b.pk, 'next': '/tributario/revision/'})
        assert client.get('/tributario/revision/').status_code == 302
        assert bloqueada(client.get('/tributario/api/revision/'))
        assert client.get('/adjuntos/capturas/').status_code == 200

    def test_comodin_solo_en_local(self, entrar, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = ['*']
        settings.FPA_ENTORNO = 'pruebas_automaticas'
        assert entrar.get('/contabilidad/inventario/').status_code == 200


class TestRucDeLaLista:

    def test_un_ruc_compartido_no_abre_el_complemento(self, empresa, empresa_b, settings):
        from core.pos.models import Company
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        assert reglas.complemento_habilitado(empresa) is True
        Company.objects.filter(pk=empresa_b.pk).update(ruc=empresa.ruc)   # como si otra empresa copiara el RUC
        assert reglas.complemento_habilitado(Company.objects.get(pk=empresa_b.pk)) is False
        assert reglas.complemento_habilitado(empresa) is False

    def test_la_empresa_no_toma_el_ruc_de_otra(self, empresa, empresa_b):
        from core.pos.forms import CompanyForm
        form = CompanyForm(data={'ruc': empresa.ruc}, instance=empresa_b)
        assert not form.is_valid() and form.errors['ruc'] == ['Ya existe una empresa con este RUC o cédula. Pide acceso a su propietario.']

    def test_pestana_de_una_empresa_cubierta_tras_cambiar_a_otra(self, client, empresa, empresa_b, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        contador = helpers.crear_usuario('contador.pestana', empresa, ROLE_ACCOUNTANT)
        Membership.objects.create(user=contador, company=empresa_b, group=Group.objects.get(name=ROLE_ACCOUNTANT))
        helpers.iniciar_sesion(client, contador, empresa=empresa)
        assert client.get(f'/tributario/api/revision/?empresa={empresa.pk}').status_code == 200
        client.post('/empresas/cambiar/', {'company': empresa_b.pk, 'next': '/'})
        r = client.get(f'/tributario/api/revision/?empresa={empresa.pk}')   # la pestaña vieja
        assert r.status_code == 409 and r.json()['codigo'] == 'empresa_cambiada'
        assert bloqueada(client.get('/tributario/api/revision/'))           # sin `empresa`: el complemento sigue cerrado

    def test_menu_dice_por_anunciar(self, entrar, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        pagina = entrar.get('/dashboard/').content.decode()
        assert '(Complemento Contable, por anunciar)' in pagina
