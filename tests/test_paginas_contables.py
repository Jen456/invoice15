"""Páginas del recorrido contable (core/contabilidad/paginas.py y core/contabilidad/templates/contabilidad/): lo que es
igual para todas y que el paquete de cada pantalla no vuelve a probar ni puede romper al rellenar su plantilla.

- La tabla `PAGINAS`, exacta: código, URL, nombre de ruta, módulo del menú, permiso, funciones y paquete dueño.
- Cada página: su plantilla extiende la base, carga el cliente común y su JavaScript, lleva la raíz con la empresa de la
  pestaña, el encabezado, el CSRF y los datos para el JavaScript (json_script); nada de `|safe` ni de recursos externos.
- Quién la abre: los cuatro roles con lectura; Vendedor y Cliente, no. Complemento cerrado, sin plan y plan vencido.
- Empresa vacía: 200. Dos empresas: la página de una no trae nada de la otra. Módulo activo y migas.

Las pruebas propias de cada pantalla van en el archivo de su paquete (tests/test_pagina_*.py). Datos ficticios."""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import resolve, reverse
from django.utils import timezone

from core.contabilidad import paginas
from core.suscripciones import reglas
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
PLANTILLAS = RAIZ / 'core/contabilidad/templates/contabilidad'
INICIO, CUENTAS, APERTURA = '/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/'
DIARIO, MAYOR, BALANCE = '/contabilidad/diario/', '/contabilidad/mayor/', '/contabilidad/balance/'
# (código, URL, módulo del menú, permiso, funciones, paquete, id del contenedor). Lista exacta: son los nombres decididos
# para toda la entrega.
TABLA = [
    ('inicio', '/contabilidad/inicio/', INICIO, ('view_kardex', 'view_revision', 'view_cuenta'), ('inicio',), 'U3', 'fpInicio'),
    ('cuentas', '/contabilidad/cuentas/', CUENTAS, 'view_cuenta', ('plan_cuentas', 'importar_cuentas'), 'U1', 'fpCuentas'),
    ('cuentas_importar', '/contabilidad/cuentas/importar/', CUENTAS, 'add_cuenta', ('importar_cuentas', 'plan_cuentas'), 'U1',
     'fpCuentasImportar'),
    ('apertura', '/contabilidad/apertura/', APERTURA, 'view_apertura',
     ('apertura', 'cartera_inicial', 'historico', 'plan_cuentas'), 'U2', 'fpApertura'),
    ('cartera', '/contabilidad/apertura/cartera/', APERTURA, 'view_apertura', ('cartera_inicial', 'apertura'), 'U4', 'fpCartera'),
    ('historico', '/contabilidad/apertura/historico/', APERTURA, frozenset({'view_apertura', 'view_documentoimportado'}),
     ('historico', 'apertura'), 'U6', 'fpHistorico'),
    ('diario', '/contabilidad/diario/', DIARIO, 'view_asiento', ('diario_mayor', 'asientos_manuales'), 'U3', 'fpDiario'),
    ('asiento', '/contabilidad/diario/{id}/', DIARIO, 'view_asiento', ('diario_mayor', 'asientos_manuales'), 'U3', 'fpAsiento'),
    ('mayor', '/contabilidad/mayor/', MAYOR, 'view_asiento', ('diario_mayor',), 'U5', 'fpMayor'),
    ('balance', '/contabilidad/balance/', BALANCE, 'view_asiento', ('diario_mayor',), 'U5', 'fpBalance'),
    ('asientos', '/contabilidad/asientos/', DIARIO, 'view_asiento', ('asientos_manuales', 'diario_mayor'), 'U5', 'fpAsientos'),
    ('asiento_nuevo', '/contabilidad/asientos/nuevo/', DIARIO, 'view_asiento', ('asientos_manuales', 'diario_mayor'), 'U5',
     'fpAsientoNuevo'),
]
CODIGOS = [fila[0] for fila in TABLA]
CONTENEDOR = {fila[0]: fila[6] for fila in TABLA}
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)


def url_de(codigo):
    return paginas.URLS[codigo].replace('{id}', '1')


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'pagina.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def datos_de(respuesta):
    """Lo que la página pasa a su JavaScript (json_script)."""
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


class TestTabla:

    def test_paginas_exactas(self):
        assert [(p.codigo, p.url, p.modulo, p.permiso, p.funciones, p.paquete) for p in paginas.PAGINAS] == [
            fila[:6] for fila in TABLA]
        assert len(paginas.PAGINAS) == 12 == len(set(CODIGOS))

    def test_rutas_y_nombres(self):
        from core.contabilidad import urls as rutas
        for pagina in paginas.PAGINAS:
            assert pagina.nombre == f'contabilidad_pagina_{pagina.codigo}'
            argumentos = [1] if '{id}' in pagina.url else []
            assert reverse(pagina.nombre, args=argumentos) == url_de(pagina.codigo)
            encontrada = resolve(url_de(pagina.codigo))
            assert encontrada.func.view_class is paginas.PaginaContable and encontrada.func.view_initkwargs == {'pagina': pagina}
            # Página y no API ni descarga: cerrada, redirige con su aviso; y su nombre no pisa al de una API.
            assert not any(parte in pagina.url for parte in ('/api/', '/exportar/', '/descargar/')), pagina.url
            assert pagina.url.startswith('/contabilidad/')
        nombres = [r.name for r in rutas.urlpatterns]
        assert all(nombres.count(p.nombre) == 1 for p in paginas.PAGINAS)

    def test_cada_pagina_cuelga_de_un_modulo_del_menu(self):
        from core.security.menu import URLS_DEL_RECORRIDO
        from core.security.models import Module
        assert {p.modulo for p in paginas.PAGINAS} == set(URLS_DEL_RECORRIDO)
        for pagina in paginas.PAGINAS:
            modulo = Module.objects.get(url=pagina.modulo)
            codigos = set(modulo.permissions.values_list('codename', flat=True))
            permisos = {pagina.permiso} if isinstance(pagina.permiso, str) else set(pagina.permiso)
            assert permisos & codigos, pagina.codigo   # quien tiene el módulo puede abrir la página…
            if isinstance(pagina.permiso, frozenset):   # …o, con TODOS, el módulo y el que da lo demás (historico: importación)
                otros = set(Module.objects.filter(permissions__codename__in=permisos - codigos)
                            .values_list('permissions__codename', flat=True))
                assert permisos - codigos <= otros, pagina.codigo
            assert pagina.url.startswith(pagina.modulo) or pagina.modulo == DIARIO, pagina.codigo
        # Las que son un módulo del menú se llaman como él.
        for pagina in paginas.PAGINAS:
            if pagina.url == pagina.modulo:
                assert Module.objects.get(url=pagina.modulo).name == pagina.titulo == paginas.NOMBRE_DEL_MODULO[pagina.modulo]

    def test_funciones_del_contrato_de_capacidades(self):
        from core.contabilidad import capacidades
        for pagina in paginas.PAGINAS:
            for codigo in pagina.funciones:
                assert capacidades.funcion_de(codigo).codigo == codigo

    def test_limites_de_archivos(self):
        from core.contabilidad import lectura_tabular, respaldos
        assert paginas.LIMITES['tabla'] == {'bytes': lectura_tabular.MAX_BYTES, 'filas': lectura_tabular.MAX_FILAS,
                                            'extensiones': ['.csv', '.xlsx'],
                                            'texto': 'CSV (UTF-8) o XLSX, hasta 2 MB y 5 000 filas.'}
        assert paginas.LIMITES['respaldo']['bytes'] == respaldos.MAX_BYTES == 8 * 1024 * 1024
        assert paginas.LIMITES['respaldo']['texto'] == 'PDF, JPG, PNG, XLSX o CSV, hasta 8 MB.'
        assert paginas.LIMITES['peticion'] == {'bytes': 10 * 1024 * 1024}

    def test_limite_de_la_importacion_de_auxiliares(self):
        """El de `tipo=auxiliares` (U4) sale de auxiliares.py, donde P1 lo fija tras la medida K8; no del de la tabla."""
        from core.contabilidad import auxiliares
        mb = 1024 * 1024
        limite = paginas.LIMITES['auxiliares']
        assert (limite['bytes'], limite['filas'], limite['extensiones']) == (
            auxiliares.MAX_BYTES, auxiliares.MAX_FILAS, ['.csv', '.xlsx'])
        assert limite['texto'] == (f'CSV (UTF-8) o XLSX, hasta {auxiliares.MAX_BYTES // mb} MB y '
                                   + f'{auxiliares.MAX_FILAS:,}'.replace(',', ' ') + ' filas.')


class TestPlantillas:

    @pytest.mark.parametrize('codigo', CODIGOS)
    def test_esqueleto_de_la_plantilla(self, codigo):
        fuente = (PLANTILLAS / f'{codigo}.html').read_text(encoding='utf-8')
        assert fuente.startswith("{% extends 'contabilidad/_recorrido.html' %}")
        assert f"{{% static 'contabilidad/js/{codigo}.js' %}}" in fuente and 'defer' in fuente
        assert finders.find(f'contabilidad/js/{codigo}.js')
        assert f'id="{CONTENEDOR[codigo]}"' in fuente
        assert '|safe' not in fuente and not re.search(r'(?:src|href)="https?://', fuente) and '<style' not in fuente
        guion = Path(finders.find(f'contabilidad/js/{codigo}.js')).read_text(encoding='utf-8')
        assert 'window.FpContable' in guion and f"getElementById('{CONTENEDOR[codigo]}')" in guion
        assert 'fetch(' not in guion and 'XMLHttpRequest' not in guion and '$.ajax' not in guion, 'la pantalla usa el cliente común'

    def test_la_base_lleva_lo_compartido(self):
        base = (PLANTILLAS / '_recorrido.html').read_text(encoding='utf-8')
        assert base.startswith("{% extends 'fp_contable_base.html' %}")
        for trozo in ("{% static 'contabilidad/js/api.js' %}", '{% csrf_token %}', '{{ pagina|json_script:"fp-contable-pagina" }}',
                      'id="fpContableMensaje"', 'class="fp-work-header"', 'data-empresa="{{ request.company.pk }}"',
                      '{% block fp_js %}', '{% block fp_css %}', '{% block fp_intro %}', '{% block fp_contenido %}',
                      '{% block fp_acceso %}', '{{ block.super }}'):
            assert trozo in base, trozo
        assert '|safe' not in base and not re.search(r'(?:src|href)="https?://', base)
        # el cliente común va antes que el JavaScript de la página (los dos con defer: se ejecutan en ese orden)
        assert base.index("contabilidad/js/api.js") < base.index('{% block fp_js %}')

    def test_ningun_guion_del_recorrido_llama_a_fetch_salvo_el_cliente(self):
        guiones = sorted((RAIZ / 'static/contabilidad/js').glob('*.js'))
        assert len(guiones) >= 14
        con_fetch = [g.name for g in guiones if re.search(r'\bfetch\(', g.read_text(encoding='utf-8'))]
        assert con_fetch == ['api.js']

    def test_la_apertura_carga_sus_auxiliares_y_su_hoja(self):
        fuente = (PLANTILLAS / 'apertura.html').read_text(encoding='utf-8')
        assert fuente.index("contabilidad/js/apertura.js") < fuente.index("contabilidad/js/apertura_auxiliares.js")
        assert "{% static 'contabilidad/css/apertura.css' %}" in fuente and 'id="fpAperturaAuxiliares"' in fuente
        assert finders.find('contabilidad/js/apertura_auxiliares.js') and finders.find('contabilidad/css/apertura.css')
        hoja = Path(finders.find('contabilidad/css/apertura.css')).read_text(encoding='utf-8')
        sin_comentarios = re.sub(r'/\*.*?\*/', '', hoja, flags=re.S)
        for selector in re.findall(r'([^{}]+)\{', sin_comentarios):   # todo bajo .fp-apertura: nada global
            assert all(parte.strip().startswith(('.fp-apertura', '@')) for parte in selector.split(',')), selector

    def test_los_auxiliares_de_la_apertura_tienen_su_hoja(self):
        """U4 pinta dentro de apertura.html (de U2): su hoja la carga la plantilla y todo va bajo su panel."""
        fuente = (PLANTILLAS / 'apertura.html').read_text(encoding='utf-8')
        assert fuente.index("contabilidad/css/apertura.css") < fuente.index("contabilidad/css/apertura_auxiliares.css")
        assert "{% static 'contabilidad/css/apertura_auxiliares.css' %}" in fuente
        hoja = Path(finders.find('contabilidad/css/apertura_auxiliares.css')).read_text(encoding='utf-8')
        sin_comentarios = re.sub(r'/\*.*?\*/', '', hoja, flags=re.S)
        for selector in re.findall(r'([^{}]+)\{', sin_comentarios):
            assert all(parte.strip().startswith(('.fp-apertura #fpAperturaAuxiliares', '@'))
                       for parte in selector.split(',')), selector

    def test_el_panel_de_auxiliares_recibe_el_ultimo_estado(self):
        """Los dos guiones van con defer: la primera respuesta de `apertura/` puede llegar entre uno y otro. apertura.js
        guarda el último estado en `#fpApertura` (`fpEstado`) antes de emitir `fp-apertura:estado`, y
        apertura_auxiliares.js, además de escuchar, pinta al arrancar el que ya hubiera."""
        def codigo(nombre):
            texto = Path(finders.find(f'contabilidad/js/{nombre}')).read_text(encoding='utf-8')
            return re.sub(r'/\*.*?\*/|//[^\n]*', '', texto, flags=re.S)
        u2, u4 = codigo('apertura.js'), codigo('apertura_auxiliares.js')
        assert re.search(r'\.fpEstado\s*=[^=]', u2) and "'fp-apertura:estado'" in u2
        assert re.search(r'\.fpEstado\b(?!\s*=[^=])', u4) and "'fp-apertura:estado'" in u4


class TestAcceso:

    @pytest.mark.parametrize('codigo', CODIGOS)
    def test_abre_con_la_empresa_vacia(self, client, empresa, codigo):
        """Sin plan de cuentas, sin inicio contable y sin apertura: 200, con su raíz, su encabezado y sus datos."""
        entrar(client, empresa)
        respuesta = client.get(url_de(codigo))
        assert respuesta.status_code == 200
        pagina = paginas.POR_CODIGO[codigo]
        html = respuesta.content.decode()
        assert f'<title>{pagina.titulo}</title>' in html and f'<h1 class="h3">{pagina.titulo}</h1>' in html
        assert re.search(rf'<div id="fpContable" class="fp-contable fp-{codigo.replace("_", "-")} fp-workspace" '
                         rf'data-empresa="{empresa.pk}" data-pagina="{codigo}">', html)
        assert '<header class="fp-work-header">' in html and 'name="csrfmiddlewaretoken"' in html
        assert f'id="{CONTENEDOR[codigo]}"' in html and 'id="fpContableMensaje"' in html
        assert html.index('contabilidad/js/api.js') < html.index(f'contabilidad/js/{codigo}.js')
        assert 'js/fp-contable.js' in html   # la base contable: descargas con la empresa de la pestaña
        datos = datos_de(respuesta)
        assert set(datos) == {'codigo', 'titulo', 'empresa', 'api', 'parametros', 'paginas', 'licencia', 'funciones', 'acceso',
                              'clave_sugerida', 'limites'}
        assert (datos['codigo'], datos['titulo'], datos['empresa'], datos['api']) == (
            codigo, pagina.titulo, empresa.pk, '/contabilidad/api/')
        assert datos['parametros'] == ({'id': 1} if codigo == 'asiento' else {})
        assert datos['paginas'] == paginas.URLS and list(datos['funciones']) == list(pagina.funciones)
        assert datos['acceso'] == datos['funciones'][pagina.funciones[0]]
        assert datos['licencia']['estado'] == 'activa' and re.fullmatch(r'[0-9a-f]{32}', datos['clave_sugerida'])
        assert datos['limites']['tabla']['filas'] == 5000

    def test_cada_carga_sugiere_otra_clave(self, client, empresa):
        entrar(client, empresa)
        claves = {datos_de(client.get(CUENTAS))['clave_sugerida'] for _ in range(3)}
        assert len(claves) == 3

    @pytest.mark.parametrize('rol, abre', [(ROLE_OWNER, True), (ROLE_ADMIN, True), (ROLE_ACCOUNTANT, True),
                                           (ROLE_READONLY, True), (ROLE_SELLER, False), (ROLE_CLIENT, False)])
    def test_matriz_de_roles(self, client, empresa, rol, abre):
        entrar(client, empresa, rol)
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            if codigo == 'cuentas_importar' and rol == ROLE_READONLY:
                assert respuesta.status_code == 302, codigo   # importar es crear cuentas: Consulta no
                continue
            assert respuesta.status_code == (200 if abre else 302), (rol, codigo)
            if abre:
                acceso = datos_de(respuesta)['acceso']
                escribe = [a for a, puede in acceso['acciones'].items() if a != 'ver' and puede]
                assert not (rol == ROLE_READONLY and escribe), (codigo, escribe)

    def test_sin_sesion(self, client):
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            assert respuesta.status_code == 302 and respuesta['Location'].startswith('/login/'), codigo

    def test_solo_get(self, client, empresa):
        entrar(client, empresa)
        for codigo in CODIGOS:
            assert client.post(url_de(codigo), {'empresa': empresa.pk}).status_code == 405, codigo

    def test_complemento_cerrado(self, client, empresa, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        entrar(client, empresa)
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            assert respuesta.status_code == 302 and respuesta['Location'] == '/dashboard/', codigo
            envio = client.post(url_de(codigo), {'empresa': empresa.pk})
            assert envio.status_code == 403 and envio.json()['codigo'] == 'complemento_pendiente', codigo
        mensajes = [str(m) for m in client.get('/dashboard/').context['messages']]
        assert reglas.MENSAJE_COMPLEMENTO in mensajes

    def test_sin_plan_pagado(self, client, settings):
        gratuita = helpers.crear_empresa('GRATIS PAGINAS', plan=None)
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [gratuita.ruc]
        entrar(client, gratuita)
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            assert respuesta.status_code == 302 and respuesta['Location'] == '/suscripcion/', codigo

    def test_plan_vencido_abre_en_solo_consulta(self, client, empresa):
        entrar(client, empresa, ROLE_ACCOUNTANT)
        assert 'data-fp-solo-consulta' not in client.get(CUENTAS).content.decode()
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            assert respuesta.status_code == 200, codigo
            datos = datos_de(respuesta)
            assert datos['licencia']['solo_consulta'] is True and datos['licencia']['estado'] == 'plan_vencido'
            assert not any(puede for accion, puede in datos['acceso']['acciones'].items() if accion != 'ver'), codigo
            html = respuesta.content.decode()
            assert 'data-fp-solo-consulta' in html and 'venció' in html

    def test_dos_empresas(self, client, empresa, empresa_b):
        """La página de una empresa no trae nada de la otra, y lleva la empresa activa para el cliente."""
        ac.apertura_confirmada(empresa, ac.plan_minimo(empresa))
        entrar(client, empresa_b)
        for codigo in CODIGOS:
            respuesta = client.get(url_de(codigo))
            datos = datos_de(respuesta)
            assert datos['empresa'] == empresa_b.pk and f'data-empresa="{empresa_b.pk}"' in respuesta.content.decode()
            assert empresa.ruc not in respuesta.content.decode() and empresa.business_name not in respuesta.content.decode()
        # la apertura de A no cuenta para B: su función sigue pidiendo el plan de cuentas
        assert datos_de(client.get(APERTURA))['acceso']['estado'] == 'datos_por_completar'

    def test_pestana_de_otra_empresa(self, client, empresa, empresa_b):
        from django.contrib.auth.models import Group

        from core.tenancy.models import Membership
        usuario = entrar(client, empresa)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        respuesta = client.get(f'{CUENTAS}?empresa={empresa.pk}')   # un enlace armado para la empresa anterior
        assert respuesta.status_code == 200 and datos_de(respuesta)['empresa'] == empresa_b.pk
        assert 'La empresa activa cambió en otra pestaña' in respuesta.content.decode()
        assert 'La empresa activa cambió en otra pestaña' not in client.get(CUENTAS).content.decode()


class TestMenuYMigas:

    @pytest.mark.parametrize('codigo', CODIGOS)
    def test_modulo_activo_y_migas(self, client, empresa, codigo):
        """El módulo activo es el de la página (por URL, no por permiso: `view_asiento` cuelga de tres) y las migas
        llevan a él desde una subpágina."""
        from core.security.models import Module
        entrar(client, empresa)
        pagina = paginas.POR_CODIGO[codigo]
        html = client.get(url_de(codigo)).content.decode()
        modulo = Module.objects.get(url=pagina.modulo)
        assert client.session['module_id'] == modulo.pk
        if pagina.url == pagina.modulo:
            assert f'<li class="breadcrumb-item active" aria-current="page">{modulo.name}</li>' in html
        else:
            assert f'<li class="breadcrumb-item"><a href="{modulo.url}">{modulo.name}</a></li>' in html
            assert f'<li class="breadcrumb-item active" aria-current="page">{pagina.titulo}</li>' in html

    def test_subpaginas_del_mismo_modulo(self, client, empresa):
        entrar(client, empresa)

        def pestanas(url):
            html = client.get(url).content.decode()
            return re.findall(r'href="([^"]+)"( aria-current="page")? data-pagina="(\w+)"', html)
        assert pestanas(APERTURA) == [(APERTURA, ' aria-current="page"', 'apertura'),
                                      ('/contabilidad/apertura/cartera/', '', 'cartera'),
                                      ('/contabilidad/apertura/historico/', '', 'historico')]
        assert pestanas('/contabilidad/asientos/nuevo/') == [(DIARIO, '', 'diario'), ('/contabilidad/asientos/', '', 'asientos'),
                                                              ('/contabilidad/asientos/nuevo/', ' aria-current="page"', 'asiento_nuevo')]
        assert [p[2] for p in pestanas(CUENTAS)] == ['cuentas', 'cuentas_importar']
        assert pestanas(MAYOR) == [] == pestanas(INICIO)   # sin subpáginas no hay pestañas
        client.logout()
        entrar(client, empresa, ROLE_READONLY)
        assert pestanas(CUENTAS) == []   # Consulta no importa el plan: una sola página, sin pestañas

    def test_estado_de_la_funcion_a_la_vista(self, client, empresa):
        """Lo que impide usar la pantalla se dice arriba, con el texto del contrato de capacidades y sus enlaces."""
        from core.contabilidad import capacidades, construccion
        entrar(client, empresa)
        html = client.get(APERTURA).content.decode()
        assert 'data-fp-acceso="datos_por_completar"' in html and 'data-falta="plan_cuentas_vacio"' in html
        assert '<a href="/contabilidad/cuentas/">' in html
        ac.plan_minimo(empresa)
        assert 'data-fp-acceso' not in client.get(APERTURA).content.decode()
        if not construccion.construido('cartera_inicial'):
            html = client.get('/contabilidad/apertura/cartera/').content.decode()
            assert 'data-fp-acceso="modulo_pendiente"' in html
            assert capacidades.funcion_de('cartera_inicial').que_falta in html
