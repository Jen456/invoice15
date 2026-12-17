"""Andamiaje del recorrido contable (paquete P0): los puntos de extensión que dejan a cada paquete escribir solo en sus
archivos. Guardianes con listas exactas; un paquete que necesite cambiar una de estas listas lo pide al orquestador.

- Rutas: core/contabilidad/urls.py suma la lista `RUTAS` de cada módulo de vistas; cada módulo publica solo bajo sus
  prefijos, sin nombres repetidos y sin tapar una ruta anterior.
- Construcción: una función del contrato de capacidades o una acción de la apertura se enciende con una línea en el
  módulo de vistas de su paquete (`CONSTRUIDO`), y solo se anuncia con su ruta publicada.
- Capacidades: licencia adicional por función (plan Ilimitado en los documentos anteriores al corte), la función nueva
  `asientos_manuales` y la causa `pendientes_de_confirmar`.
- Ganchos de la apertura (core/contabilidad/ganchos.py): evaluar, J de «auxiliar ≤ cuenta», antes y después del asiento
  al confirmar, la línea y los avisos; la advertencia `sin_respaldo`.
- Menú y permisos: MODULOS_DEL_RECORRIDO aparte, ocultos a quien no tiene el complemento; reparto exacto por rol; las
  migraciones contabilidad 0018 (ida y vuelta) y tenancy 0016 (detrás de lo publicado: 0013_acciones_borrador_factura).
- Fábricas compartidas de tests/ayudas_contables.py.
- El cliente JavaScript común (static/contabilidad/js/api.js) con `node --test`.

Las páginas van en tests/test_paginas_contables.py; las tres migraciones en PostgreSQL (0017 frente a la tabla
temporal y su coste por fila, y los bloqueos de las tres), en tests/test_zz_recorrido_migraciones_pg.py."""
import importlib
import json
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.apps import apps as registro
from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.http import JsonResponse
from django.urls import Resolver404, URLPattern, path, resolve

from config.urls import urlpatterns as rutas_del_proyecto
from core.contabilidad import api, apertura as servicio, capacidades, construccion, ganchos, lotes, reportes
from core.contabilidad import urls as rutas
from core.contabilidad.models import (Apertura, Asiento, Contabilizacion, EventoApertura, ImportacionApertura, InicioContable,
                                      LineaApertura, RespaldoApertura)
from core.security import menu
from core.security.models import GroupModule, Module, ModuleType, urls_ocultas
from core.tenancy import roles
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog,
                                 Membership)
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
API = '/contabilidad/api/'
CAPACIDADES = f'{API}capacidades/'

# Módulo de vistas → prefijos bajo los que publica (camino desde /contabilidad/; `<n>` es un parámetro de la ruta, se
# llame como se llame). Lista exacta: es el reparto de rutas entre paquetes.
PREFIJOS = {
    'vistas_auxiliares': ('api/apertura/<n>/auxiliares/', 'api/apertura/auxiliares/', 'api/apertura/partidas/'),
    'vistas_cobertura': ('api/apertura/cobertura/',),
    'vistas_cartera_inicial': ('api/apertura/cartera/',),
    'vistas_apertura_cambios': ('api/apertura/<n>/impacto/', 'api/apertura/<n>/ajustes/', 'api/apertura/ajustes/',
                                'api/apertura/<n>/sustituir/', 'api/apertura/<n>/reversar/'),
    'vistas_guarda': ('api/apertura/guarda-importacion/',),
    'vistas_historico': ('api/apertura/historico/',),
    'vistas_mayor': ('api/mayor/', 'api/balance/'),
    'vistas_asientos': ('api/asientos/', 'api/diario/<n>/reversar/'),
}
PARAMETRO = re.compile(r'<(?:\w+:)?\w+>')   # `<int:pk>`, `<int:documento_id>`, `<str:libro>`…
RECORRIDO = ['/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/', '/contabilidad/diario/',
             '/contabilidad/mayor/', '/contabilidad/balance/']
DEL_ASIENTO = {'add_asiento', 'change_asiento', 'change_reverso_asiento'}


def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'andamiaje.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def enviar(client, ruta, empresa, datos=None, metodo='post'):
    return getattr(client, metodo)(f'{ruta}?empresa={empresa.pk}', json.dumps({'empresa': empresa.pk, **(datos or {})}),
                                   content_type='application/json')


@pytest.fixture
def cuentas(empresa):
    return ac.plan_minimo(empresa)


def encender(monkeypatch, modulo, *codigos):
    """Como lo hará el paquete dueño: una línea en su módulo de vistas."""
    monkeypatch.setattr(importlib.import_module(f'core.contabilidad.{modulo}'), 'CONSTRUIDO', tuple(codigos))


# ---------------------------------------------------------------- rutas

class TestRutas:

    def test_modulos_de_vistas_y_sus_listas(self):
        assert [m.__name__.rsplit('.', 1)[1] for m in rutas.MODULOS_DE_RUTAS] == list(PREFIJOS)
        for modulo in rutas.MODULOS_DE_RUTAS:
            assert isinstance(modulo.RUTAS, list), modulo.__name__
            assert modulo.__doc__ and 'RUTAS' in modulo.__doc__, modulo.__name__
        # Las rutas de los módulos van detrás de las de página y de las anteriores, en el orden de MODULOS_DE_RUTAS.
        from core.contabilidad import paginas
        esperadas = list(paginas.RUTAS) + [r for m in rutas.MODULOS_DE_RUTAS for r in m.RUTAS]
        assert rutas.urlpatterns[-len(esperadas):] == esperadas

    @staticmethod
    def fuera_de_sitio(modulo):
        """Lo que un módulo de vistas publica mal: fuera de sus prefijos, sin nombre `contabilidad_…` o sin ApiContable."""
        nombre, malas = modulo.__name__.rsplit('.', 1)[1], []
        for ruta in modulo.RUTAS:
            camino = PARAMETRO.sub('<n>', str(ruta.pattern)) if isinstance(ruta, URLPattern) else None
            if (camino is None or not camino.startswith(PREFIJOS[nombre]) or not (ruta.name or '').startswith('contabilidad_')
                    or not issubclass(getattr(ruta.callback, 'view_class', object), api.ApiContable)):
                malas.append(str(getattr(ruta, 'pattern', ruta)))
        return malas

    def test_cada_modulo_publica_solo_bajo_sus_prefijos(self):
        for modulo in rutas.MODULOS_DE_RUTAS:
            assert self.fuera_de_sitio(modulo) == [], modulo.__name__

    def test_el_guardian_de_prefijos_ve_lo_que_publicara_un_paquete(self, monkeypatch):
        """Con rutas como las que publicará un paquete (el nombre del parámetro es suyo): las que caen bajo sus prefijos
        pasan; una bajo el prefijo de otro módulo, una sin nombre de contabilidad y una vista que no es ApiContable, no."""
        from django.views import View

        from core.contabilidad import vistas_asientos
        vista = Historico.as_view()
        buenas = [path('api/asientos/', vista, name='contabilidad_asientos'),
                  path('api/asientos/<int:expediente_id>/confirmar/', vista, name='contabilidad_asientos_confirmar'),
                  path('api/diario/<int:asiento_id>/reversar/', vista, name='contabilidad_diario_reversar')]
        monkeypatch.setattr(vistas_asientos, 'RUTAS', buenas)
        assert self.fuera_de_sitio(vistas_asientos) == []
        malas = [path('api/mayor/', vista, name='contabilidad_mayor'),                       # prefijo de vistas_mayor
                 path('api/asientos/manuales/', vista, name='asientos_manuales'),             # nombre sin `contabilidad_`
                 path('api/asientos/<int:pk>/', View.as_view(), name='contabilidad_asiento_x'),   # no es ApiContable
                 path('api/diario/<int:pk>/', vista, name='contabilidad_diario_x')]           # solo …/reversar/ es suyo
        monkeypatch.setattr(vistas_asientos, 'RUTAS', buenas + malas)
        assert self.fuera_de_sitio(vistas_asientos) == ['api/mayor/', 'api/asientos/manuales/', 'api/asientos/<int:pk>/',
                                                        'api/diario/<int:pk>/']

    def test_prefijos_sin_solaparse(self):
        """Dos módulos no pueden publicar el mismo camino: ningún prefijo de uno empieza por el de otro."""
        todos = [(nombre, prefijo) for nombre, prefijos in PREFIJOS.items() for prefijo in prefijos]
        for nombre, prefijo in todos:
            for otro, otro_prefijo in todos:
                assert nombre == otro or not prefijo.startswith(otro_prefijo), (nombre, prefijo, otro, otro_prefijo)

    def test_nombres_unicos_y_ninguna_ruta_tapada(self):
        nombres = [r.name for r in rutas.urlpatterns]
        assert len(nombres) == len(set(nombres)), sorted(n for n in set(nombres) if nombres.count(n) > 1)
        # Cada ruta se resuelve a sí misma: ninguna anterior responde en su lugar (cada parámetro, con un 1).
        for ruta in rutas.urlpatterns:
            camino = '/contabilidad/' + PARAMETRO.sub('1', str(ruta.pattern))
            assert resolve(camino).url_name == ruta.name, camino

    def test_esperados_de_las_rutas_que_vienen(self):
        """Lo que no responderá 200 a un GET sin parámetros ya está en ESPERADOS de tests/test_rutas.py: el paquete que
        publique la ruta no edita ese archivo."""
        from tests.test_rutas import ESPERADOS
        assert {r: ESPERADOS[r] for r in ('/contabilidad/api/mayor/', '/contabilidad/api/asientos/manuales/',
                                         '/contabilidad/api/apertura/guarda-importacion/')} == {
            '/contabilidad/api/mayor/': 400, '/contabilidad/api/asientos/manuales/': 405,
            '/contabilidad/api/apertura/guarda-importacion/': 405}


# ---------------------------------------------------------------- interruptores de construcción

class TestConstruccion:

    def test_tabla_de_interruptores(self):
        assert construccion.DE_FUNCIONES == {
            'cartera_inicial': 'core.contabilidad.vistas_cartera_inicial',
            'historico': 'core.contabilidad.vistas_historico',
            'asientos_manuales': 'core.contabilidad.vistas_asientos'}
        assert construccion.DE_ACCIONES == {
            'cobrar': 'core.contabilidad.vistas_cartera_inicial',
            'sustituir': 'core.contabilidad.vistas_apertura_cambios',
            'ajustar': 'core.contabilidad.vistas_apertura_cambios',
            'reversar': 'core.contabilidad.vistas_apertura_cambios'}
        assert set(construccion.DE_ACCIONES) < set(servicio.REGLAS_CAPACIDAD)
        with pytest.raises(KeyError):
            construccion.construido('no_existe')

    def test_cada_modulo_solo_enciende_lo_suyo(self):
        """`CONSTRUIDO` es una tupla del módulo dueño y solo lleva códigos que la tabla le asigna."""
        por_modulo = {}
        for codigo, modulo in construccion.INTERRUPTORES.items():
            por_modulo.setdefault(modulo, set()).add(codigo)
        assert len(por_modulo) == 4
        for modulo, codigos in por_modulo.items():
            encendidos = importlib.import_module(modulo).CONSTRUIDO
            assert isinstance(encendidos, tuple) and set(encendidos) <= codigos, modulo

    def test_encender_una_linea_no_enciende_nada_mas(self, monkeypatch):
        antes = {codigo: construccion.construido(codigo) for codigo in construccion.INTERRUPTORES}
        encender(monkeypatch, 'vistas_cartera_inicial', 'cartera_inicial', 'cobrar')
        despues = {codigo: construccion.construido(codigo) for codigo in construccion.INTERRUPTORES}
        assert despues == {**antes, 'cartera_inicial': True, 'cobrar': True}
        assert 'cobrar' not in servicio.sin_construir() and 'cobrar' not in construccion.acciones_sin_construir()
        assert capacidades.funcion_de('cartera_inicial').construccion == capacidades.DISPONIBLE
        assert capacidades.funcion_de('historico').construccion == ('disponible' if antes['historico'] else 'pendiente')

    def test_la_accion_de_la_apertura_se_anuncia_al_encenderla(self, client, empresa, cuentas, monkeypatch):
        ac.apertura_confirmada(empresa, cuentas)
        entrar(client, empresa)
        if not construccion.construido('cobrar'):
            assert client.get(f'{API}apertura/?empresa={empresa.pk}').json()['capacidades']['cobrar'] is False
        encender(monkeypatch, 'vistas_cartera_inicial', 'cartera_inicial', 'cobrar')
        assert client.get(f'{API}apertura/?empresa={empresa.pk}').json()['capacidades']['cobrar'] is True


# ---------------------------------------------------------------- capacidades

class TestCapacidades:

    def test_las_dos_caras_de_cada_funcion_del_recorrido(self):
        del_recorrido = {f.pendiente.codigo: f for f in capacidades.FUNCIONES if isinstance(f, capacidades.DelRecorrido)}
        assert list(del_recorrido) == ['cartera_inicial', 'historico', 'asientos_manuales'] == list(construccion.DE_FUNCIONES)
        # `historico` pide además el de la importación (documentos anteriores al corte: capacidades.TODOS).
        existentes = set(Permission.objects.filter(content_type__app_label__in=('contabilidad', 'importacion'))
                         .values_list('codename', flat=True))
        esperado = {
            'cartera_inicial': ('/contabilidad/api/apertura/cartera/', '',
                                {'ver': 'view_apertura', 'cobrar': 'add_aplicacionauxiliar',
                                 'anular': 'change_aplicacionauxiliar'}),
            'historico': ('/contabilidad/api/apertura/historico/', 'ilimitado',
                          {'ver': capacidades.TODOS('view_apertura', 'view_documentoimportado'),
                           'destinar': capacidades.TODOS('add_apertura', 'view_documentoimportado')}),
            'asientos_manuales': ('/contabilidad/api/asientos/', '',
                                  {'ver': 'view_asiento', 'registrar': 'add_asiento', 'confirmar': 'change_asiento',
                                   'reversar': 'change_reverso_asiento'}),
        }
        for codigo, funcion in del_recorrido.items():
            pendiente, disponible = funcion.pendiente, funcion.disponible
            assert (pendiente.construccion, pendiente.permisos, pendiente.ruta) == ('pendiente', {'ver': None}, '')
            assert pendiente.que_falta and 'en construcción' in pendiente.que_falta and not pendiente.decision
            assert (disponible.construccion, disponible.que_falta, disponible.decision) == ('disponible', '', '')
            assert (disponible.ruta, disponible.licencia, disponible.permisos) == esperado[codigo], codigo
            assert {c for p in disponible.permisos.values() for c in ([p] if isinstance(p, str) else p)} <= existentes, codigo
            assert pendiente.nombre == disponible.nombre and pendiente.ambito == disponible.ambito == 'contabilidad'
            # Se lee como la cara que toca, sin que quien recorre FUNCIONES las distinga.
            vigente = disponible if construccion.construido(codigo) else pendiente
            assert (funcion.codigo, funcion.ruta, funcion.permisos, funcion.construccion) == (
                codigo, vigente.ruta, vigente.permisos, vigente.construccion)
        with pytest.raises(ValueError):
            capacidades.DelRecorrido(del_recorrido['historico'].disponible, del_recorrido['historico'].pendiente)

    def test_asientos_sigue_pendiente_con_su_decision(self):
        """La función nueva es `asientos_manuales`; `asientos` (la contabilización de los comprobantes) sigue pendiente
        de la matriz del contador (D7) y sin ruta."""
        asientos = capacidades.funcion_de('asientos')
        assert (asientos.construccion, asientos.ruta) == ('pendiente', '') and 'matriz de asientos' in asientos.decision
        assert not isinstance(asientos, capacidades.DelRecorrido)

    def test_una_funcion_encendida_se_resuelve_con_sus_permisos_y_requisitos(self, client, empresa, cuentas, monkeypatch):
        encender(monkeypatch, 'vistas_cartera_inicial', 'cartera_inicial', 'cobrar')
        entrar(client, empresa, ROLE_READONLY)
        funcion = client.get(CAPACIDADES).json()['funciones']['cartera_inicial']
        assert (funcion['estado'], funcion['causa'], funcion['acciones']) == (
            'datos_por_completar', 'datos', {'ver': False, 'cobrar': False, 'anular': False})
        assert funcion['faltan'] == [{'codigo': 'apertura_sin_confirmar', 'url': '/contabilidad/apertura/',
                                      'texto': funcion['faltan'][0]['texto']}]
        ac.apertura_confirmada(empresa, cuentas)
        funcion = client.get(CAPACIDADES).json()['funciones']['cartera_inicial']
        assert (funcion['estado'], funcion['acciones']) == ('disponible', {'ver': True, 'cobrar': False, 'anular': False})
        client.logout()
        entrar(client, empresa, ROLE_ACCOUNTANT)
        assert client.get(CAPACIDADES).json()['funciones']['cartera_inicial']['acciones'] == {
            'ver': True, 'cobrar': True, 'anular': True}

    def test_requisitos_y_avisos_del_modulo_del_paquete(self, client, empresa, cuentas, monkeypatch):
        """Lo que el paquete declara en `requisitos` y `avisos` de su módulo de vistas se suma a lo de capacidades.py."""
        from core.contabilidad import vistas_asientos
        assert vistas_asientos.requisitos(None) == [] and vistas_asientos.avisos(None) == []
        encender(monkeypatch, 'vistas_asientos', 'asientos_manuales')
        ac.inicio_directo(empresa)
        entrar(client, empresa)
        funcion = client.get(CAPACIDADES).json()['funciones']['asientos_manuales']
        assert (funcion['estado'], funcion['acciones']) == (
            'disponible', {'ver': True, 'registrar': True, 'confirmar': True, 'reversar': True})
        assert [(a['codigo'], a['decision']) for a in funcion['avisos']] == [('motor_pendiente', None)]
        monkeypatch.setattr(vistas_asientos, 'avisos', lambda request: [capacidades.aviso('del_paquete', 'Aviso del paquete.', 2)])
        assert [a['codigo'] for a in client.get(CAPACIDADES).json()['funciones']['asientos_manuales']['avisos']] == [
            'motor_pendiente', 'del_paquete']
        monkeypatch.setattr(vistas_asientos, 'requisitos',
                            lambda request: [capacidades.dato('del_paquete', 'Falta algo del paquete.')])
        funcion = client.get(CAPACIDADES).json()['funciones']['asientos_manuales']
        assert (funcion['estado'], [f['codigo'] for f in funcion['faltan']], funcion['avisos']) == (
            'datos_por_completar', ['del_paquete'], [])

    def test_asientos_manuales_sin_inicio_contable(self, client, empresa, monkeypatch):
        encender(monkeypatch, 'vistas_asientos', 'asientos_manuales')
        entrar(client, empresa)
        funcion = client.get(CAPACIDADES).json()['funciones']['asientos_manuales']
        assert (funcion['estado'], [(f['codigo'], f['url']) for f in funcion['faltan']]) == (
            'datos_por_completar', [('inicio_sin_configurar', '/contabilidad/apertura/')])

    def test_lo_que_falta_y_los_avisos_llevan_a_su_pagina(self, client, empresa, cuentas):
        """`url` solo en `faltan` y `avisos` de capacidades, con la página que ya existe; `recurso` se conserva."""
        from core.contabilidad.models import Cuenta
        entrar(client, empresa)
        en(empresa, lambda: Cuenta.objects.create(codigo='1.1.50', nombre='Sin clase', tipo='movimiento'))
        avisos = {a['codigo']: a for a in client.get(CAPACIDADES).json()['funciones']['apertura']['avisos']}
        assert avisos['cuentas_sin_clase']['url'] == '/contabilidad/cuentas/'
        assert avisos['cuentas_sin_clase']['recurso'] == {'tipo': 'plan_cuentas', 'id': None, 'api': '/contabilidad/api/cuentas/'}
        for url in {a['url'] for a in avisos.values()}:
            assert resolve(url).url_name.startswith('contabilidad_pagina_')
        client.logout()
        entrar(client, helpers.crear_empresa('SIN PLAN DE CUENTAS'))
        falta = client.get(CAPACIDADES).json()['funciones']['apertura']['faltan']
        assert [(f['codigo'], f['url']) for f in falta] == [('plan_cuentas_vacio', '/contabilidad/cuentas/')]


class Historico(api.ApiContable):
    """Una ruta como las de los documentos anteriores al corte: declara su función y con eso pide su licencia adicional."""
    permisos = {'GET': 'view_apertura', 'POST': 'add_apertura'}
    funcion = 'historico'

    def get(self, request):
        return JsonResponse({'ok': True})

    def post(self, request):
        return JsonResponse({'ok': True}, status=201)


urlpatterns = [path('contabilidad/api/pruebas/historico/', Historico.as_view())] + list(rutas_del_proyecto)
con_ruta_de_prueba = pytest.mark.urls(__name__)
HISTORICO = '/contabilidad/api/pruebas/historico/'


class TestLicenciaAdicional:

    @pytest.fixture
    def plan_1000(self, db):
        return helpers.crear_empresa('PLAN MIL', plan='plan-1000')

    def test_el_campo_y_quien_lo_declara(self):
        assert capacidades.ILIMITADO == 'ilimitado'
        assert [f.codigo for f in capacidades.FUNCIONES if getattr(f, 'disponible', f).licencia] == ['historico']
        assert capacidades.Funcion('x', 'X', 'contabilidad', {'ver': 'view_kardex'}).licencia == ''
        assert capacidades.TEXTO_SOLO_ILIMITADO.startswith('La importación de comprobantes recibidos')

    def test_sin_el_plan_la_funcion_es_sin_licencia(self, client, plan_1000, empresa, monkeypatch):
        encender(monkeypatch, 'vistas_historico', 'historico')
        entrar(client, plan_1000)
        funcion = client.get(CAPACIDADES).json()['funciones']['historico']
        assert (funcion['estado'], funcion['causa'], funcion['texto'], funcion['acciones'], funcion['avisos']) == (
            'sin_licencia', 'licencia', capacidades.TEXTO_SOLO_ILIMITADO, {'ver': False, 'destinar': False}, [])
        # Las demás funciones no cambian: la licencia adicional es solo de quien la declara.
        assert client.get(CAPACIDADES).json()['funciones']['apertura']['estado'] != 'sin_licencia'
        client.logout()
        entrar(client, empresa)   # plan Ilimitado
        funcion = client.get(CAPACIDADES).json()['funciones']['historico']
        assert (funcion['estado'], funcion['acciones']) == ('disponible', {'ver': True, 'destinar': True})

    def test_aviso_de_la_guarda_apagada(self, client, empresa, monkeypatch):
        encender(monkeypatch, 'vistas_historico', 'historico')
        entrar(client, empresa)
        assert client.get(CAPACIDADES).json()['funciones']['historico']['avisos'] == []   # sin inicio contable
        inicio = ac.inicio_directo(empresa)
        aviso = client.get(CAPACIDADES).json()['funciones']['historico']['avisos']
        assert [(a['codigo'], a['recurso']['api']) for a in aviso] == [
            ('guarda_importacion_apagada', '/contabilidad/api/apertura/guarda-importacion/')]
        en(empresa, lambda: InicioContable.objects.filter(pk=inicio.pk).update(guarda_importacion=True))
        assert client.get(CAPACIDADES).json()['funciones']['historico']['avisos'] == []

    @con_ruta_de_prueba
    def test_la_ruta_responde_403_de_plan_antes_que_el_permiso(self, client, plan_1000, empresa, monkeypatch):
        """El orden de la decisión común 6: empresa → licencia (complemento y plan; después la adicional de la función) →
        permiso. Con la función sin encender no hay licencia adicional que pedir."""
        entrar(client, plan_1000, ROLE_SELLER)   # sin permiso y sin plan Ilimitado
        sin_encender = client.get(f'{HISTORICO}?empresa={plan_1000.pk}')
        if not construccion.construido('historico'):
            assert (sin_encender.status_code, sin_encender.json()['codigo']) == (403, 'sin_permiso')
        encender(monkeypatch, 'vistas_historico', 'historico')
        for respuesta in (client.get(f'{HISTORICO}?empresa={plan_1000.pk}'), enviar(client, HISTORICO, plan_1000)):
            assert respuesta.status_code == 403
            assert respuesta.json() == {'error': capacidades.TEXTO_SOLO_ILIMITADO, 'plan': 'ilimitado', 'codigo': 'plan',
                                        'causa': 'licencia', 'licencia': client.get(CAPACIDADES).json()['licencia']}
        # la pestaña de otra empresa va antes
        vieja = client.get(f'{HISTORICO}?empresa={empresa.pk}')
        assert (vieja.status_code, vieja.json()['codigo']) == (409, 'empresa_cambiada')
        client.logout()
        entrar(client, empresa, ROLE_SELLER)   # con el plan, el permiso
        respuesta = client.get(f'{HISTORICO}?empresa={empresa.pk}')
        assert (respuesta.status_code, respuesta.json()['codigo']) == (403, 'sin_permiso')
        client.logout()
        entrar(client, empresa)
        assert client.get(f'{HISTORICO}?empresa={empresa.pk}').json() == {'ok': True}

    def test_una_vista_sin_funcion_no_pide_licencia_adicional(self):
        assert api.ApiContable.funcion is None
        for ruta in rutas.urlpatterns:
            vista = getattr(ruta.callback, 'view_class', None)
            if vista is not None and issubclass(vista, api.ApiContable) and vista.funcion:
                assert capacidades.funcion_de(vista.funcion) is not None and PARAMETRO.sub('<n>', str(ruta.pattern)).startswith(
                    PREFIJOS['vistas_historico']), ruta.pattern


# ---------------------------------------------------------------- provisionalidad

class TestPendientesDeConfirmar:

    def test_registrada_antes_del_motor(self):
        codigos = list(reportes.CAUSAS)
        assert codigos.index('pendientes_de_confirmar') == codigos.index('motor_pendiente') - 1
        assert reportes.CAUSAS['pendientes_de_confirmar'].reportes == ()

    def test_cuenta_los_borradores_del_rango(self, empresa, cuentas):
        ac.inicio_directo(empresa)
        filas = [(cuentas['caja'], '100.00', 0), (cuentas['capital'], 0, '100.00')]

        def causa(desde, hasta):
            with company_context(empresa):
                _, _, detalle = reportes.provisionalidad('diario', desde, hasta)
            return next((d for d in detalle if d['codigo'] == 'pendientes_de_confirmar'), None)
        enero = (date(2026, 1, 1), date(2026, 1, 31))
        assert causa(*enero) is None
        borrador = ac.asiento_manual(empresa, filas, fecha=date(2026, 1, 15))
        ac.asiento_manual(empresa, filas, fecha=date(2026, 2, 3))
        assert causa(*enero) == {'codigo': 'pendientes_de_confirmar', 'cantidad': 1,
                                 'texto': reportes.CAUSAS['pendientes_de_confirmar'].texto}
        assert causa(date(2026, 1, 1), date(2026, 2, 28))['cantidad'] == 2 and causa(None, None)['cantidad'] == 2
        assert causa(date(2026, 3, 1), date(2026, 3, 31)) is None
        en(empresa, lambda: Contabilizacion.objects.filter(pk=borrador.pk).update(estado='descartado'))
        assert causa(*enero) is None
        ac.asiento_manual(empresa, filas, fecha=date(2026, 1, 20), confirmado=True)   # ya está en el libro: no cuenta
        assert causa(*enero) is None


# ---------------------------------------------------------------- ganchos de la apertura

def borrador(empresa, filas):
    """Una apertura en borrador mapeada con `filas`, con los servicios."""
    usuario = ac.confirmador(empresa)
    datos = {'clave': ac.clave('apertura'), **ac.DATOS_DE_APERTURA, 'fecha_corte': '2025-12-31'}
    with company_context(empresa):
        _, apertura, _ = servicio.crear(ac.peticion(usuario, empresa), datos)
        lineas = [{'cuenta_id': cuenta.pk, 'debe': debe, 'haber': haber} for cuenta, debe, haber in filas]
        apertura, _, _ = servicio.mapear(ac.peticion(usuario, empresa), apertura.pk, {'version': apertura.version, 'lineas': lineas})
    return apertura


def validar(client, empresa, apertura):
    apertura = en(empresa, lambda: Apertura.objects.get(pk=apertura.pk))
    respuesta = enviar(client, f'{API}apertura/{apertura.pk}/validar/', empresa, {'version': apertura.version})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


CUADRADA = lambda c: [(c['caja'], '10000.00', None), (c['capital'], None, '10000.00')]   # noqa: E731


class TestGanchos:

    def test_tabla_de_ganchos(self):
        de = 'core.contabilidad.'
        assert ganchos.AJUSTES == (de + 'apertura_cambios', 'ajustes_por_cuenta')
        assert ganchos.EVALUAR == ((de + 'auxiliares', 'evaluar'), (de + 'inventario_inicial', 'evaluar'),
                                   (de + 'cobertura', 'evaluar_apertura'), (de + 'apertura_cambios', 'evaluar'))
        assert ganchos.ANTES_DEL_ASIENTO == ((de + 'apertura_cambios', 'al_confirmar_sustituta'),)
        assert ganchos.DESPUES_DEL_ASIENTO == ((de + 'auxiliares', 'al_confirmar'), (de + 'inventario_inicial', 'al_confirmar'),
                                               (de + 'apertura_cambios', 'al_confirmar'))
        assert ganchos.LINEA == ((de + 'cuentas', 'completar_linea_de_apertura'),)
        assert ganchos.AVISOS == ((de + 'auxiliares', 'avisos_de_la_apertura'), (de + 'cuentas', 'avisos_de_la_apertura'))
        assert len(ganchos.TODOS) == 12 == len(set(ganchos.TODOS))

    def test_todas_las_funciones_existen_y_documentan_su_gancho(self):
        for modulo, nombre in ganchos.TODOS:
            funcion = getattr(importlib.import_module(modulo), nombre)
            assert callable(funcion) and funcion.__doc__, (modulo, nombre)
            assert 'ganchos.' in funcion.__doc__ or 'Gancho' in funcion.__doc__, (modulo, nombre)

    def test_una_funcion_que_falta_no_se_calla(self, empresa, cuentas, monkeypatch):
        from core.contabilidad import inventario_inicial
        monkeypatch.delattr(inventario_inicial, 'evaluar')
        apertura = borrador(empresa, CUADRADA(cuentas))
        with company_context(empresa), pytest.raises(AttributeError):
            servicio.evaluar(apertura, InicioContable.objects.first())

    def test_modulos_con_lotes_de_los_paquetes(self):
        for modulo in ('core.contabilidad.auxiliares', 'core.contabilidad.inventario_inicial', 'core.contabilidad.apertura_cambios'):
            assert modulo in lotes.MODULOS_CON_LOTES and importlib.import_module(modulo).__doc__

    def test_evaluar_recibe_lo_leido_y_anade_bloqueos_y_advertencias(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import auxiliares, inventario_inicial
        recibido = []

        def de_auxiliares(ev):
            recibido.append(ev)
            ev.advertencia('vinculo_no_concilia', 'Un vínculo no concilia.', auxiliares=[7])

        def de_inventario(ev):
            ev.bloqueo('saldo_inicial_posterior', 'Hay un saldo inicial posterior.', productos=[3])
            ev.bloqueo('codigo_nuevo_de_un_paquete', 'Un bloqueo que no está en el orden de la regla 5.')
        monkeypatch.setattr(auxiliares, 'evaluar', de_auxiliares)
        monkeypatch.setattr(inventario_inicial, 'evaluar', de_inventario)
        apertura = borrador(empresa, [(cuentas['caja'], '10000.00', None), (cuentas['capital'], None, '9950.00')])
        usuario = entrar(client, empresa)
        cuerpo = validar(client, empresa, apertura)
        # En el orden de la regla 5: el descuadre antes; el código que no está en ORDEN_BLOQUEOS, al final.
        assert [b['codigo'] for b in cuerpo['bloqueos']] == ['apertura_desbalanceada', 'saldo_inicial_posterior',
                                                            'codigo_nuevo_de_un_paquete']
        assert cuerpo['bloqueos'][1] == {'codigo': 'saldo_inicial_posterior', 'texto': 'Hay un saldo inicial posterior.',
                                         'productos': [3]}
        assert {'codigo': 'vinculo_no_concilia', 'texto': 'Un vínculo no concilia.', 'auxiliares': [7]} in cuerpo['advertencias']
        assert cuerpo['valida'] is False
        ev = recibido[0]
        assert isinstance(ev, ganchos.Evaluando) and ev.apertura.pk == apertura.pk and ev.request.user == usuario
        assert (ev.al_confirmar, ev.corte, ev.ajustes, ev.auxiliares) == (False, date(2025, 12, 31), {}, {})
        assert [f['cuenta__codigo'] for f in ev.filas] == ['1.1.01', '3.1.01'] and ev.inicio.fecha_corte == ev.corte
        # enviar exige la apertura sin bloqueos: también sin los de los ganchos
        rechazo = enviar(client, f'{API}apertura/{apertura.pk}/enviar/', empresa, {'version': apertura.version})
        assert (rechazo.status_code, rechazo.json()['codigo']) == (409, 'apertura_desbalanceada')

    def test_un_bloqueo_de_un_gancho_impide_enviar_y_confirmar(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import apertura_cambios
        en_revision = ac.apertura_en_revision(empresa, CUADRADA(cuentas))
        monkeypatch.setattr(apertura_cambios, 'evaluar', lambda ev: ev.bloqueo('auxiliar_duplica_operativo', 'Duplica.'))
        entrar(client, empresa)
        rechazo = enviar(client, f'{API}apertura/{en_revision.pk}/confirmar/', empresa, {
            'version': en_revision.version, 'clave': ac.clave('confirmar'), 'revisado': True, 'nota': '',
            'incompletos_aceptados': []})
        assert (rechazo.status_code, rechazo.json()['codigo']) == (409, 'auxiliar_duplica_operativo')
        assert en(empresa, lambda: (Apertura.objects.get(pk=en_revision.pk).estado, Asiento.objects.count())) == ('en_revision', 0)

    def test_ajustes_por_cuenta_es_j_de_la_regla_auxiliar_cuenta(self, empresa, cuentas, monkeypatch):
        """A ≤ I + J: con un auxiliar de 3 500 en una línea de 3 000, sin ajustes no concilia; con J = 500, concilia; con
        J = 1 000, queda incompleto."""
        from core.contabilidad import apertura_cambios
        apertura = borrador(empresa, [(cuentas['clientes'], '3000.00', None), (cuentas['capital'], None, '3000.00')])
        linea = ac.linea_de(empresa, apertura, cuentas['clientes'])
        ac.auxiliar_de_cartera(empresa, linea, '3500.00')

        def evaluado(ajustes):
            monkeypatch.setattr(apertura_cambios, 'ajustes_por_cuenta', lambda apertura: ajustes)
            with company_context(empresa):
                ev = servicio.evaluar(apertura, InicioContable.objects.first())
            return [b['codigo'] for b in ev.bloqueos], [a['codigo'] for a in ev.advertencias if a['codigo'] == 'auxiliar_incompleto']
        assert apertura_cambios.ajustes_por_cuenta(apertura) == {}
        assert evaluado({}) == (['auxiliar_no_concilia'], [])
        assert evaluado(None) == (['auxiliar_no_concilia'], [])
        assert evaluado({cuentas['clientes'].pk: Decimal('500.00')}) == ([], [])
        assert evaluado({cuentas['clientes'].pk: Decimal('1000.00')}) == ([], ['auxiliar_incompleto'])
        assert evaluado({cuentas['capital'].pk: Decimal('500.00')}) == (['auxiliar_no_concilia'], [])

    def test_confirmar_llama_antes_y_despues_del_asiento(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import apertura_cambios, auxiliares, inventario_inicial
        en_revision = ac.apertura_en_revision(empresa, CUADRADA(cuentas))
        pasos = []

        def antes(paso):
            pasos.append(('antes', paso.asiento, Asiento.objects.count(), paso.sustituida, paso.apertura.estado,
                          len(paso.evaluacion.lineas)))

        def despues(nombre):
            def gancho(paso):
                pasos.append((nombre, paso.asiento.numero_completo, Asiento.objects.count(), paso.apertura.estado))
                paso.detalle[nombre] = [1, 2]
            return gancho
        monkeypatch.setattr(apertura_cambios, 'al_confirmar_sustituta', antes)
        monkeypatch.setattr(auxiliares, 'al_confirmar', despues('auxiliares'))
        monkeypatch.setattr(inventario_inicial, 'al_confirmar', despues('kardex'))
        ac.subir_respaldo(empresa, en_revision)   # con saldos, confirmar exige un respaldo (respuesta 3 de la propietaria)
        entrar(client, empresa)
        respuesta = enviar(client, f'{API}apertura/{en_revision.pk}/confirmar/', empresa, {
            'version': en_revision.version, 'clave': ac.clave('confirmar'), 'revisado': True, 'nota': '',
            'incompletos_aceptados': []})
        assert respuesta.status_code == 200, respuesta.content
        numero = respuesta.json()['apertura']['asiento']['numero']
        assert pasos == [('antes', None, 0, None, 'en_revision', 2), ('auxiliares', numero, 1, 'en_revision'),
                         ('kardex', numero, 1, 'en_revision')]
        evento = en(empresa, lambda: EventoApertura.objects.get(apertura_id=en_revision.pk, accion='confirmada'))
        assert (evento.detalle['auxiliares'], evento.detalle['kardex'], evento.detalle['respaldos']) == ([1, 2], [1, 2], 1)

    def test_un_gancho_que_rechaza_deshace_la_confirmacion_entera(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import inventario_inicial

        def rechazar(paso):
            raise api.ErrorApi('saldo_inicial_posterior', 'El kardex cambió mientras se confirmaba.', 409)
        monkeypatch.setattr(inventario_inicial, 'al_confirmar', rechazar)
        en_revision = ac.apertura_en_revision(empresa, CUADRADA(cuentas))
        ac.subir_respaldo(empresa, en_revision)
        entrar(client, empresa)
        respuesta = enviar(client, f'{API}apertura/{en_revision.pk}/confirmar/', empresa, {
            'version': en_revision.version, 'clave': ac.clave('confirmar'), 'revisado': True, 'nota': '',
            'incompletos_aceptados': []})
        assert (respuesta.status_code, respuesta.json()['codigo']) == (409, 'saldo_inicial_posterior')
        estado = en(empresa, lambda: (Apertura.objects.get(pk=en_revision.pk).estado, Asiento.objects.count(),
                                     EventoApertura.objects.filter(accion='confirmada').count()))
        assert estado == ('en_revision', 0, 0)
        assert not AuditLog.objects.filter(company=empresa, action='apertura_confirmada').exists()

    def test_la_linea_admite_claves_de_otros_modulos(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import cuentas as plan
        apertura = borrador(empresa, CUADRADA(cuentas))
        entrar(client, empresa)
        antes = client.get(f'{API}apertura/{apertura.pk}/lineas/?empresa={empresa.pk}').json()['lineas']
        assert plan.completar_linea_de_apertura({}, None, True) is None and all('detalle_difiere' not in l for l in antes)

        def completar(datos, linea, en_preparacion):
            datos['detalle_difiere'] = (linea.cuenta.codigo, en_preparacion)
        monkeypatch.setattr(plan, 'completar_linea_de_apertura', completar)
        despues = client.get(f'{API}apertura/{apertura.pk}/lineas/?empresa={empresa.pk}').json()['lineas']
        assert [l['detalle_difiere'] for l in despues] == [['1.1.01', True], ['3.1.01', True]]
        assert [{k: v for k, v in l.items() if k != 'detalle_difiere'} for l in despues] == antes

    def test_los_avisos_de_la_apertura_admiten_los_de_los_paquetes(self, client, empresa, cuentas, monkeypatch):
        from core.contabilidad import auxiliares, cuentas as plan
        assert auxiliares.avisos_de_la_apertura(None) == [] == plan.avisos_de_la_apertura(None)
        entrar(client, empresa)
        antes = client.get(CAPACIDADES).json()['funciones']['apertura']['avisos']
        monkeypatch.setattr(plan, 'avisos_de_la_apertura',
                            lambda request: [capacidades.aviso('detalle_distinto_de_la_cuenta', 'Una cuenta cambió.', 1)])
        despues = client.get(CAPACIDADES).json()['funciones']['apertura']['avisos']
        assert [a['codigo'] for a in despues] == [a['codigo'] for a in antes] + ['detalle_distinto_de_la_cuenta']

    def test_firmas_que_cruzan_paquetes(self):
        """`auxiliares.crear` y `auxiliares.completar_campos` las usan otros paquetes: su firma está fijada."""
        import inspect

        from core.contabilidad import auxiliares
        assert str(inspect.signature(auxiliares.crear)) == '(request, apertura, auxiliares, *, ajuste=None)'
        assert str(inspect.signature(auxiliares.completar_campos)) == '(request, auxiliar, campos, *, origen)'


# ---------------------------------------------------------------- advertencia sin_respaldo

class TestSinRespaldo:

    def advertencias(self, empresa, apertura):
        with company_context(empresa):
            evaluacion = servicio.evaluar(Apertura.objects.get(pk=apertura.pk), InicioContable.objects.first())
        return [a['codigo'] for a in evaluacion.advertencias], evaluacion.bloqueos

    def respaldo(self, empresa, apertura, **campos):
        with company_context(empresa):
            return RespaldoApertura.objects.create(
                apertura=apertura, archivo='privado/empresas/prueba/apertura/balance.pdf', nombre='balance.pdf',
                tipo_mime='application/pdf', tamano=10, sha256='1' * 64, clave=ac.clave('respaldo'),
                subido_por_nombre=ac.AUTOR[1], **campos)

    def test_es_advertencia_y_no_bloqueo(self, client, empresa, cuentas):
        apertura = borrador(empresa, CUADRADA(cuentas))
        codigos, bloqueos = self.advertencias(empresa, apertura)
        assert codigos[-1] == 'sin_respaldo' and bloqueos == [] and 'sin_respaldo' not in servicio.ORDEN_BLOQUEOS
        entrar(client, empresa)
        cuerpo = validar(client, empresa, apertura)
        assert cuerpo['valida'] is True
        assert cuerpo['advertencias'][-1] == {'codigo': 'sin_respaldo', 'texto': servicio.TEXTOS_VALIDACION['sin_respaldo']}

    def test_con_un_respaldo_vigente_no_sale(self, empresa, cuentas):
        from django.utils import timezone
        apertura = borrador(empresa, CUADRADA(cuentas))
        respaldo = self.respaldo(empresa, apertura)
        assert 'sin_respaldo' not in self.advertencias(empresa, apertura)[0]
        en(empresa, lambda: RespaldoApertura.objects.filter(pk=respaldo.pk).update(
            anulado_en=timezone.now(), anulado_por_nombre=ac.AUTOR[1], motivo_anulacion='Era de otro año'))
        assert 'sin_respaldo' in self.advertencias(empresa, apertura)[0]   # el anulado no respalda

    def test_un_archivo_de_saldos_importado_no_respalda(self, empresa, cuentas):
        """Respuesta 3 de la propietaria (P14): el archivo de saldos es el dato, no su justificación. Ni en vista previa ni
        aplicado apaga `sin_respaldo` (antes, aplicado, la apagaba)."""
        apertura = borrador(empresa, CUADRADA(cuentas))
        with company_context(empresa):
            lote = ImportacionApertura.objects.create(
                apertura=apertura, tipo='saldos', archivo='privado/empresas/prueba/apertura/saldos.csv', nombre='saldos.csv',
                tamano=10, sha256='0' * 64, clave=ac.clave('importacion'), creado_por_nombre=ac.AUTOR[1])
        assert 'sin_respaldo' in self.advertencias(empresa, apertura)[0]
        en(empresa, lambda: ImportacionApertura.objects.filter(pk=lote.pk).update(estado='aplicado'))
        assert 'sin_respaldo' in self.advertencias(empresa, apertura)[0]
        self.respaldo(empresa, apertura)
        assert 'sin_respaldo' not in self.advertencias(empresa, apertura)[0]

    def lote(self, empresa, apertura, tipo):
        with company_context(empresa):
            return ImportacionApertura.objects.create(
                apertura=apertura, tipo=tipo, estado='aplicado', archivo=f'privado/empresas/prueba/apertura/{tipo}.csv',
                nombre=f'{tipo}.csv', tamano=10, sha256='2' * 64, clave=ac.clave('importacion'), creado_por_nombre=ac.AUTOR[1])

    def test_un_lote_de_auxiliares_no_respalda_los_saldos(self, empresa, cuentas):
        """Saldos escritos a mano (mapear con `lineas`) y la cartera importada (`tipo=auxiliares`, P1): el lote detalla
        los saldos, no los respalda."""
        apertura = borrador(empresa, CUADRADA(cuentas))
        self.lote(empresa, apertura, 'auxiliares')
        assert 'sin_respaldo' in self.advertencias(empresa, apertura)[0]

    def test_una_apertura_sin_saldos_no_tiene_que_respaldar(self, empresa, cuentas):
        usuario = ac.confirmador(empresa)
        datos = {'clave': ac.clave('apertura'), 'modalidad': 'saldos', 'fecha_corte': '2025-12-31',
                 'fuente': 'inicio_actividades', 'fuente_detalle': 'La empresa empieza en enero de 2026', 'sin_saldos': True}
        with company_context(empresa):
            _, apertura, _ = servicio.crear(ac.peticion(usuario, empresa), datos)
        assert 'sin_respaldo' not in self.advertencias(empresa, apertura)[0]

    def test_la_confirmacion_anota_cuantos_respaldos_habia(self, empresa, cuentas):
        en_revision = ac.apertura_en_revision(empresa, CUADRADA(cuentas))
        self.respaldo(empresa, en_revision)
        self.respaldo(empresa, en_revision)
        ac.confirmar(empresa, en_revision)
        evento = en(empresa, lambda: EventoApertura.objects.get(apertura_id=en_revision.pk, accion='confirmada'))
        assert evento.detalle['respaldos'] == 2 and 'sin_respaldo' not in evento.detalle['advertencias']
        assert evento.detalle['lotes_de_saldos'] == 0 and evento.detalle['excepcion_respaldo'] is None
        # Sin ningún respaldo solo se confirma con la excepción expresa (P14), y entonces `sin_respaldo` queda advertido.
        otra = helpers.crear_empresa('SIN RESPALDO')
        _, confirmada = ac.apertura_confirmada(otra, ac.plan_minimo(otra), excepcion='El balance firmado llega después.')
        evento = en(otra, lambda: EventoApertura.objects.get(apertura_id=confirmada.pk, accion='confirmada'))
        assert (evento.detalle['respaldos'], evento.detalle['lotes_de_saldos']) == (0, 0)
        assert 'sin_respaldo' in evento.detalle['advertencias']
        assert evento.detalle['excepcion_respaldo']['motivo'] == 'El balance firmado llega después.'

    def test_la_confirmacion_anota_los_archivos_de_saldos_aplicados(self, empresa, cuentas):
        """El evento cuenta los archivos de saldos aplicados (el de auxiliares no cuenta), que no respaldan: aquí ningún
        respaldo, un archivo de saldos aplicado y la excepción expresa (P14), con `sin_respaldo` advertido."""
        en_revision = ac.apertura_en_revision(empresa, CUADRADA(cuentas))
        self.lote(empresa, en_revision, 'saldos')
        self.lote(empresa, en_revision, 'auxiliares')
        with pytest.raises(api.ErrorApi):   # el archivo de saldos no respalda: sin excepción, 400
            ac.confirmar(empresa, en_revision, respaldo=False)
        ac.confirmar(empresa, en_revision, excepcion='Solo tenemos el archivo exportado del sistema anterior.')
        detalle = en(empresa, lambda: EventoApertura.objects.get(apertura_id=en_revision.pk, accion='confirmada').detalle)
        assert (detalle['respaldos'], detalle['lotes_de_saldos'], 'sin_respaldo' in detalle['advertencias']) == (0, 1, True)


# ---------------------------------------------------------------- menú, roles y migraciones

def del_recorrido():
    return {m.url: m for m in Module.objects.filter(url__in=RECORRIDO).select_related('module_type')}


def reparto():
    """Módulos de /contabilidad/ con sus permisos y, por rol, sus módulos de /contabilidad/ y sus permisos de la app."""
    modulos = {m.url: (m.name, m.orden, m.icon, m.module_type.name, sorted(m.permissions.values_list('codename', flat=True)))
               for m in Module.objects.filter(url__startswith='/contabilidad/').select_related('module_type')}
    por_rol = {g.name: (sorted(g.groupmodule_set.filter(module__url__startswith='/contabilidad/')
                               .values_list('module__url', flat=True)),
                        sorted(g.permissions.filter(content_type__app_label='contabilidad').values_list('codename', flat=True)))
               for g in Group.objects.order_by('name')}
    return modulos, por_rol


class TestMenuYRoles:

    def test_modulos_del_recorrido_declarados_aparte(self):
        assert [(m[0], m[1], m[4]) for m in menu.MODULOS_DEL_RECORRIDO] == [
            ('contabilidad', '/contabilidad/inicio/', ('view_kardex', 'view_cuenta')),
            ('contabilidad', '/contabilidad/cuentas/', ('view_cuenta', 'add_cuenta', 'change_cuenta')),
            ('contabilidad', '/contabilidad/apertura/', ('view_apertura', 'add_apertura', 'change_confirmacion_apertura',
                                                         'add_aplicacionauxiliar', 'change_aplicacionauxiliar')),
            ('contabilidad', '/contabilidad/diario/', ('view_asiento', 'add_asiento', 'change_asiento',
                                                       'change_reverso_asiento')),
            ('contabilidad', '/contabilidad/mayor/', ('view_asiento',)),
            ('contabilidad', '/contabilidad/balance/', ('view_asiento',))]
        assert list(menu.URLS_DEL_RECORRIDO) == RECORRIDO
        assert not set(RECORRIDO) & {m[1] for m in menu.MODULOS_NUEVOS}
        for _, url, icono, descripcion, _ in menu.MODULOS_DEL_RECORRIDO:
            assert len(icono) <= 30 and len(descripcion) <= 200 and icono.startswith('fas fa-'), url
        contabilidad = next(modulos for nombre, _, _, modulos in menu.ESTRUCTURA if nombre == 'Contabilidad')
        assert contabilidad == (
            ('/contabilidad/kardex/', 'Kardex por producto', 1), ('/contabilidad/inventario/', 'Inventario valorizado', 2),
            ('/contabilidad/inicio/', 'Inicio contable', 3), ('/contabilidad/cuentas/', 'Plan de cuentas', 4),
            ('/contabilidad/apertura/', 'Apertura contable', 5), ('/contabilidad/diario/', 'Libro diario', 6),
            ('/contabilidad/mayor/', 'Libro mayor', 7), ('/contabilidad/balance/', 'Balance de comprobación', 8))
        # los iconos existen en la copia local de Font Awesome
        hoja = RAIZ.joinpath('static/lib/fontawesome-6.1.1/css/all.min.css').read_text()
        for _, _, icono, _, _ in menu.MODULOS_DEL_RECORRIDO:
            assert f'.{icono.split()[1]}:before' in hoja, icono

    def test_la_instalacion_los_crea_con_su_nombre_orden_y_permisos(self):
        modulos = del_recorrido()
        assert [(u, modulos[u].name, modulos[u].orden, modulos[u].module_type.name) for u in RECORRIDO] == [
            ('/contabilidad/inicio/', 'Inicio contable', 3, 'Contabilidad'),
            ('/contabilidad/cuentas/', 'Plan de cuentas', 4, 'Contabilidad'),
            ('/contabilidad/apertura/', 'Apertura contable', 5, 'Contabilidad'),
            ('/contabilidad/diario/', 'Libro diario', 6, 'Contabilidad'),
            ('/contabilidad/mayor/', 'Libro mayor', 7, 'Contabilidad'),
            ('/contabilidad/balance/', 'Balance de comprobación', 8, 'Contabilidad')]
        for _, url, icono, descripcion, codigos in menu.MODULOS_DEL_RECORRIDO:
            modulo = modulos[url]
            assert (modulo.icon, modulo.description) == (icono, descripcion)
            assert set(modulo.permissions.values_list('codename', flat=True)) == set(codigos), url
        # Los tres permisos de escritura del asiento cuelgan solo de «Libro diario»; la tupla del kardex no cambió.
        assert list(Module.objects.filter(permissions__codename__in=DEL_ASIENTO).distinct().values_list('url', flat=True)) == [
            '/contabilidad/diario/']
        kardex = Module.objects.get(url='/contabilidad/kardex/')
        assert (kardex.orden, Module.objects.get(url='/contabilidad/inventario/').orden) == (1, 2)
        assert not set(kardex.permissions.values_list('codename', flat=True)) & DEL_ASIENTO

    def test_reparto_exacto_por_rol(self):
        _, por_rol = reparto()
        todos = sorted(['/contabilidad/kardex/', '/contabilidad/inventario/', *RECORRIDO])
        lectura = ['view_apertura', 'view_asiento', 'view_cuenta', 'view_kardex']
        escritura = sorted([*lectura, 'add_movimientomanual', 'change_movimientomanual', 'add_cuenta', 'change_cuenta',
                            'add_apertura', 'change_confirmacion_apertura', 'add_aplicacionauxiliar',
                            'change_aplicacionauxiliar', *DEL_ASIENTO])
        assert por_rol[ROLE_OWNER] == por_rol[ROLE_ADMIN] == por_rol[ROLE_ACCOUNTANT] == (todos, escritura)
        assert por_rol[ROLE_READONLY] == (todos, lectura)
        assert por_rol[ROLE_SELLER] == por_rol[ROLE_CLIENT] == ([], [])
        assert set(RECORRIDO) <= roles.ACCOUNTANT_URLS and DEL_ASIENTO <= roles.ACCOUNTANT_WRITE
        assert not set(RECORRIDO) & roles.SELLER_URLS

    def test_organizar_menu_solo_los_crea_cuando_se_le_pide(self):
        """Lo que hacen las migraciones anteriores a 0018 (contabilidad 0003, 0006, 0015…) con el código de hoy: nada."""
        Module.objects.filter(url__in=RECORRIDO).delete()
        menu.organizar_menu(ModuleType, Module, Permission)
        roles.sync_roles(Group, Module, GroupModule)
        assert not Module.objects.filter(url__in=RECORRIDO).exists()
        assert Module.objects.filter(url='/contabilidad/kardex/').exists()
        menu.organizar_menu(ModuleType, Module, Permission, recorrido=True)
        assert set(Module.objects.filter(url__in=RECORRIDO).values_list('url', flat=True)) == set(RECORRIDO)

    def test_ocultos_para_quien_no_tiene_el_complemento(self, client, empresa, settings):
        from types import SimpleNamespace
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        cerrada = urls_ocultas(SimpleNamespace(company=empresa))
        assert set(RECORRIDO) <= set(cerrada)
        assert '/contabilidad/kardex/' not in cerrada and '/contabilidad/inventario/' not in cerrada
        assert set(RECORRIDO) <= set(urls_ocultas(None))   # sin petición no se enseña nada de más
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        assert not set(RECORRIDO) & set(urls_ocultas(SimpleNamespace(company=empresa)))

    def test_el_menu_pintado(self, client, empresa, settings):
        """Cerrado: ninguna entrada nueva, y el kardex y el inventario siguen con su candado. Abierto: las seis, en orden."""
        import re
        entrar(client, empresa)

        def enlaces():
            pagina = client.get('/dashboard/').content.decode()
            return pagina, [u for u in re.findall(r'href="(/contabilidad/[a-z/]+)"', pagina)]
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        pagina, urls = enlaces()
        assert set(urls) == {'/contabilidad/kardex/', '/contabilidad/inventario/'}
        assert '(Complemento Contable, por anunciar)' in pagina and 'Libro diario' not in pagina
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        pagina, urls = enlaces()
        vistos = list(dict.fromkeys(urls))
        assert vistos == ['/contabilidad/kardex/', '/contabilidad/inventario/', *RECORRIDO]
        for nombre in ('Inicio contable', 'Plan de cuentas', 'Apertura contable', 'Libro diario', 'Libro mayor',
                       'Balance de comprobación'):
            assert nombre in pagina
        assert '(Complemento Contable, por anunciar)' not in pagina

    def test_el_vendedor_no_los_ve(self, client, empresa, settings):
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = [empresa.ruc]
        entrar(client, empresa, ROLE_SELLER)
        assert '/contabilidad/' not in client.get('/dashboard/').content.decode()


class TestMigraciones:

    def test_contabilidad_0018_de_vuelta_y_de_ida(self):
        """Con el registro real: la vuelta borra los seis módulos y quita de los roles los tres permisos del asiento, sin
        tocar el módulo del kardex ni lo que los roles reciben de él; la ida los repone, y repetirla no cambia nada."""
        migracion = importlib.import_module('core.contabilidad.migrations.0018_modulos_del_recorrido')
        assert list(migracion.URLS) == RECORRIDO and set(migracion.CODIGOS) == DEL_ASIENTO
        assert migracion.Migration.dependencies[0] == ('contabilidad', '0017_funciones_libro_search_path')
        instalado = reparto()
        modulos = Module.objects.count()
        migracion.backwards(registro, None)
        sin_modulos, sin_roles = reparto()
        assert set(sin_modulos) == {'/contabilidad/kardex/', '/contabilidad/inventario/'}
        assert sin_modulos['/contabilidad/kardex/'] == instalado[0]['/contabilidad/kardex/']
        assert Module.objects.count() == modulos - 6 and not GroupModule.objects.filter(module__url__in=RECORRIDO).exists()
        for rol, (urls, codigos) in sin_roles.items():
            assert urls == [u for u in instalado[1][rol][0] if u not in RECORRIDO], rol
            assert codigos == [c for c in instalado[1][rol][1] if c not in DEL_ASIENTO], rol
        assert Permission.objects.filter(codename__in=DEL_ASIENTO).count() == 3   # los Permission se dejan
        migracion.backwards(registro, None)   # repetir la vuelta no falla
        for _ in range(2):
            migracion.forwards(registro, None)
            assert reparto() == instalado and Module.objects.count() == modulos
        assert registro.get_app_config('contabilidad').models_module is importlib.import_module('core.contabilidad.models')

    def test_las_migraciones_anteriores_no_crean_los_modulos(self):
        """K2: 0015 (y las demás que llaman a organizar_menu) corren con el código de hoy y no deben crear nada del
        recorrido; solo 0018."""
        Module.objects.filter(url__in=RECORRIDO).delete()
        for nombre in ('0003_modulo_kardex', '0006_permisos_plan_cuentas', '0015_permisos_apertura'):
            importlib.import_module(f'core.contabilidad.migrations.{nombre}').forwards(registro, None)
            assert not Module.objects.filter(url__in=RECORRIDO).exists(), nombre
        importlib.import_module('core.contabilidad.migrations.0018_modulos_del_recorrido').forwards(registro, None)
        assert Module.objects.filter(url__in=RECORRIDO).count() == 6

    def test_cadena_y_operaciones_de_las_tres(self):
        from django.db import migrations
        busqueda = importlib.import_module('core.contabilidad.migrations.0017_funciones_libro_search_path')
        modulos = importlib.import_module('core.contabilidad.migrations.0018_modulos_del_recorrido')
        acciones = importlib.import_module('core.tenancy.migrations.0016_acciones_asientos')
        assert busqueda.Migration.dependencies == [('contabilidad', '0016_claves_hacia_tablas_anteriores')]
        assert acciones.Migration.dependencies == [('tenancy', '0015_acciones_apertura')]
        for migracion in (busqueda, modulos):   # sin esquema, reversibles
            (operacion,) = migracion.Migration.operations
            assert isinstance(operacion, migrations.RunPython) and operacion.reverse_code is not None
        (operacion,) = acciones.Migration.operations
        assert isinstance(operacion, migrations.AlterField) and (operacion.model_name, operacion.name) == ('auditlog', 'action')
        # Las seis funciones de 0014, ni una más ni una menos.
        libro = importlib.import_module('core.contabilidad.migrations.0014_libro_inmutable')
        assert set(busqueda.FUNCIONES) == set(libro.FUNCIONES) and len(busqueda.FUNCIONES) == 6

    def test_acciones_de_auditoria_de_los_asientos(self, empresa):
        acciones = dict(AuditLog.ACTIONS)
        nuevas = ('asiento_manual_guardado', 'asiento_confirmado', 'asiento_reversado')
        assert all(c in acciones and len(c) <= 40 and acciones[c] != c for c in nuevas)
        migracion = importlib.import_module('core.tenancy.migrations.0016_acciones_asientos').Migration
        assert dict(migracion.operations[0].field.choices) == acciones
        anterior = importlib.import_module('core.tenancy.migrations.0015_acciones_apertura').Migration
        assert set(acciones) - set(dict(anterior.operations[0].field.choices)) == set(nuevas)
        from core.tenancy.models import audit
        audit(None, 'asiento_confirmado', company=empresa, expediente=1, asiento={'id': 1, 'numero': '2026-000001'})
        assert AuditLog.objects.get(action='asiento_confirmado', company=empresa).get_action_display() == 'Asiento manual confirmado'


# ---------------------------------------------------------------- fábricas compartidas

class TestFabricas:

    def test_apertura_con_cartera(self, empresa, cuentas):
        producto = helpers.crear_producto(empresa)
        f = ac.apertura_con_cartera(empresa, cuentas, producto=producto)
        apertura, facturas = f['apertura'], f['facturas']
        assert (apertura.estado, apertura.total_debe, apertura.total_haber) == ('confirmada', Decimal('10000.00'), Decimal('10000.00'))
        assert [a.saldo_inicial for a in facturas] == [Decimal('2000.00'), Decimal('1000.00')]
        assert all((a.naturaleza, a.estado, a.cxc_id, a.raiz_id) == ('cliente', 'vigente', None, None) for a in facturas)
        assert (f['producto'].saldo_inicial, f['producto'].cantidad, f['producto'].producto_id) == (Decimal('2000.00'), 10, producto.pk)
        with company_context(empresa):
            aceptadas = set(LineaApertura.objects.filter(apertura=apertura, incompleto_aceptado=True).values_list('cuenta__codigo', flat=True))
            assert aceptadas == {'1.1.02', '2.1.01'}   # bancos y proveedores; clientes e inventario concilian
            assert f['inicio'].fecha_corte == date(2025, 12, 31) and Asiento.objects.filter(tipo='apertura').count() == 1
            assert LineaApertura.objects.get(pk=f['lineas']['clientes'].pk).detalle == 'cliente'   # la copia, ya fijada

    def test_apertura_con_cartera_en_revision(self, empresa, cuentas):
        f = ac.apertura_con_cartera(empresa, cuentas, confirmada=False)
        assert f['apertura'].estado == 'en_revision' and f['producto'] is None
        assert set(ac.lineas_incompletas(empresa, f['apertura'])) == {
            f['lineas']['bancos'].pk, f['lineas']['inventario'].pk, f['lineas']['proveedores'].pk}

    def test_aplicacion_con_su_expediente(self, empresa, cuentas):
        f = ac.apertura_con_cartera(empresa, cuentas)
        cobro = ac.aplicacion(empresa, f['facturas'][0], '500.00')
        expediente = ac.expediente_de(empresa, cobro)
        assert (cobro.tipo, cobro.raiz_id, cobro.estado, cobro.medio) == ('cobro', f['facturas'][0].pk, 'vigente', 'transferencia')
        assert (expediente.estado, expediente.origen_tipo, expediente.evento, expediente.importe) == (
            'pendiente', 'aplicacion_auxiliar', 'registro', Decimal('500.00'))
        with company_context(empresa):
            _, _, detalle = reportes.provisionalidad('diario', date(2026, 1, 1), date(2026, 1, 31))
        assert {'codigo': 'aplicaciones_sin_contabilizar', 'cantidad': 1,
                'texto': reportes.CAUSAS['aplicaciones_sin_contabilizar'].texto} in detalle
        sin_expediente = ac.aplicacion(empresa, f['facturas'][1], '100.00', expediente=None)
        assert ac.expediente_de(empresa, sin_expediente) is None
        descargo = ac.aplicacion(empresa, f['facturas'][1], '50.00', tipo='otro_descargo')
        assert (descargo.medio, descargo.subtipo) == ('', 'ajuste')

    def test_cobro_contabilizado(self, empresa, cuentas):
        from core.contabilidad.models import LineaAsiento, SaldoCuentaMes
        f = ac.apertura_con_cartera(empresa, cuentas)
        cobro, asiento = ac.cobro_contabilizado(empresa, f['facturas'][0], '500.00', cuentas['bancos'])
        expediente = ac.expediente_de(empresa, cobro)
        assert (expediente.estado, expediente.asiento_id) == ('confirmado', asiento.pk)
        with company_context(empresa):
            lineas = list(LineaAsiento.objects.filter(asiento=asiento).order_by('orden').values_list(
                'cuenta__codigo', 'debe', 'haber', 'tercero_tipo', 'documento_tipo', 'documento_id'))
            assert lineas == [('1.1.02', Decimal('500.00'), Decimal('0.00'), '', '', None),
                              ('1.1.03', Decimal('0.00'), Decimal('500.00'), 'cliente', 'auxiliar_apertura', f['facturas'][0].pk)]
            enero = {s.cuenta.codigo: (s.debe, s.haber) for s in SaldoCuentaMes.objects.filter(anio=2026, mes=1).select_related('cuenta')}
            assert enero == {'1.1.02': (Decimal('500.00'), Decimal('0.00')), '1.1.03': (Decimal('0.00'), Decimal('500.00'))}
            _, _, detalle = reportes.provisionalidad('diario', date(2026, 1, 1), date(2026, 1, 31))
        assert 'aplicaciones_sin_contabilizar' not in [d['codigo'] for d in detalle]

    def test_asiento_manual(self, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        filas = [(cuentas['bancos'], '100.00', 0), (cuentas['capital'], 0, '100.00')]
        en_borrador = ac.asiento_manual(empresa, filas)
        assert (en_borrador.estado, en_borrador.origen_tipo, en_borrador.origen_id, en_borrador.evento, en_borrador.asiento_id) == (
            'borrador', 'manual', None, 'manual', None)
        assert en_borrador.hecho == {'concepto': 'Asiento manual de prueba'} and en_borrador.excepciones == []
        assert [(l['linea'], l['cuenta_id'], l['debe'], l['haber']) for l in en_borrador.propuesta] == [
            (1, cuentas['bancos'].pk, '100.00', '0'), (2, cuentas['capital'].pk, '0', '100.00')]
        descuadrado = ac.asiento_manual(empresa, [(cuentas['bancos'], '100.00', 0), (cuentas['capital'], 0, '90.00')])
        assert (descuadrado.codigo_excepcion, descuadrado.excepciones[0]['detalle']['diferencia']) == ('asiento_descuadrado', '10.00')
        confirmado = ac.asiento_manual(empresa, filas, confirmado=True, tipo='ajuste', motivo='Regularización')
        with company_context(empresa):
            asiento = Asiento.objects.get(pk=confirmado.asiento_id)
            assert (confirmado.estado, asiento.tipo, asiento.origen_tipo, asiento.motivo, asiento.total_debe) == (
                'confirmado', 'ajuste', '', 'Regularización', Decimal('100.00'))
            assert Asiento.objects.count() == 2   # el de la apertura y este: los borradores no están en el libro

    def test_auxiliares_de_inventario_y_de_banco(self, empresa, cuentas):
        f = ac.apertura_con_cartera(empresa, cuentas, confirmada=False)
        producto = helpers.crear_producto(empresa, codigo='P777')
        del_producto = ac.auxiliar_de_inventario(empresa, f['lineas']['inventario'], producto, 3, '33.335')
        assert (del_producto.saldo_inicial, del_producto.costo_unitario, del_producto.producto_codigo) == (
            Decimal('100.01'), Decimal('33.335'), 'P777')
        banco = ac.auxiliar_de_banco(empresa, f['lineas']['bancos'], '5000.00', saldo_extracto=Decimal('5200.00'))
        assert (banco.naturaleza, banco.saldo_inicial, banco.saldo_extracto) == ('banco', Decimal('5000.00'), Decimal('5200.00'))
        proveedor = ac.auxiliar_de_cartera(empresa, f['lineas']['proveedores'], '2500.00')
        assert (proveedor.naturaleza, proveedor.tercero_tipo_identificacion) == ('proveedor', '04')
        assert ac.lineas_incompletas(empresa, f['apertura']) == [f['lineas']['inventario'].pk]


# ---------------------------------------------------------------- cliente JavaScript común

@pytest.mark.skipif(shutil.which('node') is None, reason='Requiere Node.js')
def test_cliente_javascript_comun():
    """tests/frontend/api.test.cjs con `node --test`: empresa en la consulta y en el cuerpo, CSRF de la cookie, FormData,
    respuestas que no son JSON, 409, errores por campo, claves y formato."""
    resultado = subprocess.run(['node', '--test', str(RAIZ / 'tests/frontend/api.test.cjs')], capture_output=True, text=True,
                               timeout=120, cwd=RAIZ)
    assert resultado.returncode == 0, resultado.stdout[-6000:] + resultado.stderr[-2000:]
    assert '# fail 0' in resultado.stdout and '# pass 0' not in resultado.stdout
