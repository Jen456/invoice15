"""Pantallas de los asientos manuales (paquete U5): la bandeja /contabilidad/asientos/ y «Nuevo asiento»
/contabilidad/asientos/nuevo/. En este primer paso, solo la decisión del orquestador que U5 construye en el servidor
(core/contabilidad/asientos_manuales.py, `editar`): el doble clic en «Guardar» de un borrador (dos PATCH con la misma
versión y el mismo contenido) responde 200 sin cambios, sin subir la versión ni auditar, en vez de 409 `version`; un
cambio distinto con una versión vieja sigue siendo 409. Las pruebas de las pantallas llegan con ellas. Datos ficticios."""
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from html.parser import HTMLParser
from itertools import count
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.staticfiles import finders
from django.urls import resolve
from django.utils import timezone

from core.contabilidad import asientos_manuales, bandeja, conceptos, respaldo_exigido
from core.contabilidad.modelos_libro import ESTADOS_EXPEDIENTE, TIPOS_TERCERO
from core.contabilidad.models import Asiento, Contabilizacion
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE, LIBRO = JS / 'asientos_comun.js', JS / 'api.js', JS / 'libro_comun.js'
PLANTILLAS = RAIZ / 'core/contabilidad/templates/contabilidad'
HOJA = RAIZ / 'static/contabilidad/css/asientos.css'
API = '/contabilidad/api/'
BANDEJA, NUEVO = '/contabilidad/asientos/', '/contabilidad/asientos/nuevo/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
PAGINAS = {'asientos': 'fpAsientos', 'asiento_nuevo': 'fpAsientoNuevo'}
CORTE = date(2025, 12, 31)
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)
_claves = count(1)


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la página, por su atributo `data-fp-…`: `{form: [control]}`, con cada control
    `{etiqueta, atributos, opciones: [(valor, texto)]}`."""

    def __init__(self):
        super().__init__()
        self.formularios, self.actual, self.opcion, self.select = {}, None, None, None

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == 'form':
            self.actual = next((k for k in a if k.startswith('data-fp-')), None)
            self.formularios[self.actual] = []
            return
        if self.actual is None:
            return
        if etiqueta in ('input', 'select', 'textarea'):
            control = {'etiqueta': etiqueta, 'atributos': a, 'opciones': []}
            self.formularios[self.actual].append(control)
            if etiqueta == 'select':
                self.select = control
        if etiqueta == 'option' and self.select is not None:
            self.opcion = [a.get('value', ''), '']
            self.select['opciones'].append(self.opcion)

    def handle_data(self, datos):
        if self.opcion is not None:
            self.opcion[1] += datos

    def handle_endtag(self, etiqueta):
        if etiqueta == 'option' and self.opcion is not None:
            self.opcion[1] = self.opcion[1].strip()
            self.opcion = None
        elif etiqueta == 'select':
            self.select = None
        elif etiqueta == 'form':
            self.actual = None


def formularios_de(html):
    lector = Formularios()
    lector.feed(html)
    return lector.formularios


def por_nombre(controles):
    return {c['atributos']['name']: c for c in controles if 'name' in c['atributos']}


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u5a.{empresa.pk}.{rol.lower()}.{next(_claves)}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def pagina(client, url):
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.content.decode()


def datos_de(respuesta):
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


def leer(client, empresa, ruta, **consulta):
    return client.get(f'{API}{ruta}', {**consulta, 'empresa': empresa.pk})


def enviar(client, empresa, ruta, datos, metodo='post'):
    return getattr(client, metodo)(f'{API}{ruta}?empresa={empresa.pk}', json.dumps({**datos, 'empresa': empresa.pk}),
                                   content_type='application/json')


def js(expresion):
    """Evalúa `expresion` en Node con `A` = asientos_comun.js, `C` = api.js (el cliente común) y `L` = libro_comun.js, y
    devuelve su JSON."""
    guion = (f'const A = require({json.dumps(str(COMUN))}); const C = require({json.dumps(str(CLIENTE))});'
             f'const L = require({json.dumps(str(LIBRO))}); const F = C.formato;'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(salida.stdout)


def clasificada(respuesta):
    """La respuesta HTTP de la API como la ve la pantalla: `FpContable.clasificar` (api.js) con su estado y su JSON."""
    datos = respuesta.json() if 'json' in respuesta['Content-Type'] else None
    return f'C.clasificar({json.dumps({"estado": respuesta.status_code, "datos": datos})})'


def codigo_sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


def rutas_del_guion():
    bloque = re.search(r'const RUTAS = \{(.*?)\};', COMUN.read_text(encoding='utf-8'), re.S).group(1)
    return dict(re.findall(r"(\w+): '([^']+)'", bloque))


def url(codigo, consulta=None):
    from core.contabilidad import paginas
    partes = [f'{k}={v}' for k, v in (consulta or {}).items() if v not in (None, '')]
    return paginas.URLS[codigo] + ('?' + '&'.join(partes) if partes else '')


def libro(empresa):
    """El plan mínimo y la apertura didáctica de C6-A §4 confirmada al 31/12/2025, con su cartera inicial."""
    plan = ac.plan_minimo(empresa)
    cartera = ac.apertura_con_cartera(empresa, plan)
    return plan, cartera


def cuentas_de(client, empresa):
    r = leer(client, empresa, 'cuentas/')
    assert r.status_code == 200
    return r.json()['cuentas']


def armar(client, empresa, filas, **cabecera):
    """Lo que la pantalla envía (FpAsientos.lineasDelEnvio y datosDelBorrador con las cuentas de GET cuentas/) para unas
    filas escritas y una cabecera. Devuelve `{lineas, errores, datos}`."""
    valores = {'tipo': 'manual', 'fecha': '2026-01-15', 'concepto': 'Aporte de capital ficticio',
               'motivo': 'Aporte del socio según acta ficticia', 'referencia': 'Acta ficticia 01/2026', **cabecera}
    indice = f'A.indiceDeCuentas({json.dumps(cuentas_de(client, empresa))})'
    return js(f'(() => {{ const r = A.lineasDelEnvio({json.dumps(filas)}, {indice}, F);'
              f' return {{lineas: r.lineas, errores: r.errores, datos: A.datosDelBorrador({json.dumps(valores)}, r.lineas)}}; }})()')


FILAS = [{'cuenta': '1.1.02 · Bancos', 'debe': '100,00', 'concepto': 'Depósito del socio (ficticio)'},
         {'cuenta': '3.1.01', 'haber': '100'}]


def borrador_por_la_pantalla(client, empresa, filas=None, clave=None, **cabecera):
    armado = armar(client, empresa, filas or FILAS, **cabecera)
    assert armado['errores'] == {}, armado['errores']
    return enviar(client, empresa, 'asientos/manuales/', {**armado['datos'], 'clave': clave or f'u5-alta-{next(_claves):06d}'})


def auditorias(accion='asiento_manual_guardado'):
    return list(AuditLog.objects.filter(action=accion).order_by('id').values_list('detail', flat=True))


# ---------------------------------------------------------------- el doble clic en «Guardar» (servidor, U5)

class TestDobleGuardar:
    """Decisión del orquestador para U5 (puntos-de-extension.md §17.3; P6 la dejó abierta): en asientos_manuales.editar,
    una versión vieja con un contenido que ya es el guardado responde 200 sin cambios; otra cosa sigue siendo 409."""

    @pytest.fixture
    def f(self, client, empresa):
        plan = ac.plan_minimo(empresa)
        ac.inicio_directo(empresa, CORTE)
        entrar(client, empresa)
        with company_context(empresa):
            r = enviar(client, empresa, 'asientos/manuales/', {
                'clave': 'u5-doble-0001', 'tipo': 'manual', 'fecha': '2026-01-15', 'concepto': 'Aporte de capital',
                'motivo': 'Aporte del socio (ficticio)', 'referencia': 'Acta ficticia',
                'lineas': [{'cuenta_id': plan['caja'].pk, 'debe': '100.00', 'haber': None},
                           {'cuenta_id': plan['capital'].pk, 'debe': None, 'haber': '100.00'}]})
            assert r.status_code == 201, r.content
            yield {'client': client, 'empresa': empresa, 'plan': plan, 'e': r.json()['asiento']}

    def patch(self, f, datos):
        return enviar(f['client'], f['empresa'], f'asientos/manuales/{f["e"]["id"]}/', datos, 'patch')

    def test_el_doble_clic_con_la_misma_version_y_el_mismo_cambio_no_es_un_conflicto(self, f):
        cambio = {'version': 1, 'concepto': 'Aporte de capital del socio'}
        primera = self.patch(f, cambio)
        assert primera.status_code == 200 and primera.json()['asiento']['version'] == 2
        segunda = self.patch(f, cambio)   # el segundo clic llega con la versión que tenía la pantalla
        assert segunda.status_code == 200, segunda.content
        assert segunda.json()['asiento'] == primera.json()['asiento']   # sin cambios: la misma versión, lo mismo
        assert Contabilizacion.objects.get(pk=f['e']['id']).version == 2
        assert [d['accion'] for d in auditorias()] == ['alta', 'edicion']   # ninguna auditoría nueva

    def test_el_formulario_entero_dos_veces_con_la_version_que_tenia_la_pantalla(self, f):
        """Lo que manda la pantalla en cada «Guardar» (todos los campos), dos veces con la versión 1: la segunda, 200."""
        plan = f['plan']
        entero = {'version': 1, 'tipo': 'ajuste', 'fecha': '2026-01-16', 'concepto': 'Ajuste ficticio',
                  'motivo': 'Corrección ficticia', 'referencia': '',
                  'lineas': [{'cuenta_id': plan['caja'].pk, 'debe': '60.00', 'haber': None, 'concepto': '', 'tercero': None,
                              'concepto_tributario': ''},
                             {'cuenta_id': plan['bancos'].pk, 'debe': '40.00', 'haber': None, 'concepto': 'Línea dos',
                              'tercero': {'tipo': 'otro', 'identificacion': '0912345678', 'nombre': 'SOCIO FICTICIO'},
                              'concepto_tributario': ''},
                             {'cuenta_id': str(plan['capital'].pk), 'debe': '', 'haber': '100.00', 'concepto': '',
                              'tercero': None, 'concepto_tributario': 'iva_ventas'}]}
        primera, segunda = self.patch(f, entero), self.patch(f, entero)
        assert (primera.status_code, segunda.status_code) == (200, 200), segunda.content
        assert segunda.json()['asiento']['version'] == primera.json()['asiento']['version'] == 2
        assert segunda.json()['asiento']['sin_respaldo'] is True
        assert len(auditorias()) == 2

    def test_un_cambio_distinto_con_la_version_vieja_sigue_siendo_409(self, f):
        assert self.patch(f, {'version': 1, 'concepto': 'Primer cambio'}).status_code == 200
        r = self.patch(f, {'version': 1, 'concepto': 'Otro cambio'})
        assert r.status_code == 409 and r.json()['codigo'] == 'version'
        assert (r.json()['asiento']['version'], r.json()['asiento']['concepto']) == (2, 'Primer cambio')
        # Lo que la versión vieja no trae, sigue: «lo mismo» se compara con lo guardado completo.
        r = self.patch(f, {'version': 1, 'concepto': 'Primer cambio', 'motivo': 'Otro motivo'})
        assert r.status_code == 409 and r.json()['codigo'] == 'version'
        guardado = Contabilizacion.objects.get(pk=f['e']['id'])
        assert (guardado.version, guardado.hecho['concepto'], guardado.motivo) == (2, 'Primer cambio', 'Aporte del socio (ficticio)')

    def test_con_la_version_vieja_un_envio_que_no_vale_es_409_y_no_400(self, f):
        assert self.patch(f, {'version': 1, 'concepto': 'Primer cambio'}).status_code == 200
        r = self.patch(f, {'version': 1, 'concepto': 'Primer cambio', 'motivo': ''})
        assert r.status_code == 409 and r.json()['codigo'] == 'version'

    def test_lo_que_no_esta_en_borrador_sigue_diciendo_su_estado(self, f):
        """El estado va antes que la versión (REV-P6-5): el doble clic sobre un descartado no se vuelve 200."""
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{f["e"]["id"]}/descartar/', {'version': 1, 'motivo': 'Duplicado'})
        assert r.status_code == 200
        r = self.patch(f, {'version': 1, 'concepto': 'Aporte de capital'})   # el mismo contenido que tenía
        assert r.status_code == 409 and r.json()['codigo'] == 'estado'
