"""Pantallas de los asientos manuales (paquete U5): la bandeja /contabilidad/asientos/ y «Nuevo asiento»
/contabilidad/asientos/nuevo/ (con ?expediente=<id>, el borrador o el asiento ya registrado), sobre la API de P6.

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de estas dos:

- la decisión del orquestador que U5 construye en el servidor (core/contabilidad/asientos_manuales.py, `editar`): el
  doble clic en «Guardar» de un borrador (dos PATCH con la misma versión y el mismo contenido) responde 200 sin cambios,
  sin subir la versión ni auditar, en vez de 409 `version`; un cambio distinto con una versión vieja sigue siendo 409;
- los campos de los formularios se llaman como la API (y ninguno más), los estados, tipos y conceptos tributarios del
  guion son los del modelo, las rutas del guion (asientos_comun.js, `RUTAS`) son las del servidor y los límites, los suyos;
- lo que arma la pantalla (las líneas con sus importes por `fp.formato.importeEscrito`, la referencia) lo acepta la API;
  sus errores van a la fila de la línea (`lineas.N.campo` ↔ `[data-lista="lineas"] [data-fila="N"]`); un 409
  `clave_usada` con `asiento` abre ese borrador y el siguiente «Guardar» lo edita, sin otro borrador; el aviso
  `cuenta_con_detalle` llega con su texto; el descuadrado se guarda y no se confirma; guardar y confirmar deja un solo
  asiento en el libro aunque se repita, y el mayor lo muestra (operación posterior con el saldo actualizado);
- la bandeja: `mes=todos`, `resumen.pendientes` (los borradores de otros meses), `resumen.sin_respaldo` y la marca «Sin
  respaldo» en los expedientes y en las filas, nunca en los descartados ni en los cobros de la cartera (`null`);
- quién puede qué (`funciones.asientos_manuales.acciones`: ver, registrar, confirmar, reversar, y las capacidades del
  expediente) con cada rol y con el plan vencido;
- con dos empresas, una ni ve ni toca lo de la otra, y la pestaña de la empresa anterior recibe 409 `empresa_cambiada`
  sin escribir nada (en PostgreSQL, con la seguridad por filas: `pytest_pg.sh … tests/test_pagina_asientos.py`);
- la hoja propia, toda bajo la raíz de su página.

Cómo se ven y se usan de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada, 403) lo comprueba el
guion de navegador de contable/entrega-recorrido/registros-u5/. Datos ficticios."""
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


# ---------------------------------------------------------------- plantillas, guiones y hoja

class TestPlantillas:

    @pytest.mark.parametrize('codigo', list(PAGINAS))
    def test_cada_pagina_carga_su_logica_su_guion_y_su_hoja(self, client, empresa, codigo):
        entrar(client, empresa)
        html = pagina(client, url(codigo))
        comun = html.index('contabilidad/js/asientos_comun.js')
        assert html.index('contabilidad/js/api.js') < comun < html.index(f'contabilidad/js/{codigo}.js')
        assert re.search(r'<script src="[^"]*asientos_comun\.js" defer>', html)
        assert 'contabilidad/css/asientos.css' in html and f'id="{PAGINAS[codigo]}"' in html
        assert 'data-fp-esqueleto' not in html
        for archivo in ('contabilidad/js/asientos_comun.js', 'contabilidad/css/asientos.css'):
            assert finders.find(archivo), archivo
        if codigo == 'asiento_nuevo':   # el reverso usa la lógica de U3 (FpLibro)
            assert html.index('contabilidad/js/libro_comun.js') < comun

    def test_el_asiento_nuevo_envia_los_campos_de_la_api(self, client, empresa):
        """Encabezado: tipo, fecha, concepto, motivo, referencia (los del cuerpo de POST y PATCH asientos/manuales/); los
        tipos son los del servidor; descartar envía el motivo; el reverso, motivo y fecha."""
        entrar(client, empresa)
        formularios = formularios_de(pagina(client, NUEVO))
        cabecera = por_nombre(formularios['data-fp-borrador'])
        assert set(cabecera) == {'tipo', 'fecha', 'concepto', 'motivo', 'referencia'}
        assert [o[0] for o in cabecera['tipo']['opciones']] == list(asientos_manuales.TIPOS)
        assert cabecera['fecha']['atributos']['type'] == 'date'
        assert cabecera['concepto']['atributos']['maxlength'] == cabecera['motivo']['atributos']['maxlength'] == str(
            asientos_manuales.TEXTO_MAX)
        assert cabecera['referencia']['atributos']['maxlength'] == '100'
        assert set(por_nombre(formularios['data-fp-descarte'])) == {'motivo'}
        assert set(por_nombre(formularios['data-fp-reverso'])) == {'motivo', 'fecha'}
        html = pagina(client, NUEVO)
        assert '<tbody data-lista="lineas">' in html and 'id="fpAsientoCuentas"' in html

    def test_las_lineas_se_llaman_como_la_api(self):
        """Las filas las arma el guion: cada control se llama como el campo de la línea (o lleva `data-campo` con la clave
        del error: `cuenta_id`, `tercero`), para que `lineas.N.<campo>` vaya a su fila."""
        codigo = codigo_sin_comentarios(JS / 'asiento_nuevo.js')
        for nombre in ('cuenta', 'debe', 'haber', 'concepto', 'tercero_tipo', 'tercero_identificacion', 'tercero_nombre',
                       'concepto_tributario'):
            assert f"name: '{nombre}'" in codigo, nombre
        assert "'data-campo': 'cuenta_id'" in codigo and "'data-campo': 'tercero'" in codigo
        assert "'data-fila'" in codigo and 'numerarFilas' in codigo

    def test_los_filtros_de_la_bandeja_son_los_de_la_api(self, client, empresa):
        entrar(client, empresa)
        filtros = por_nombre(formularios_de(pagina(client, BANDEJA))['data-fp-filtros'])
        assert set(filtros) == {'mes', 'todos', 'estado', 'origen_tipo', 'sin_respaldo'}   # «todos» es mes=todos
        assert filtros['mes']['atributos']['type'] == 'month'
        assert {o[0] for o in filtros['estado']['opciones']} == {''} | {e for e, _ in ESTADOS_EXPEDIENTE}
        assert [o[0] for o in filtros['origen_tipo']['opciones']] == ['', 'manual', 'aplicacion_auxiliar']
        assert [o[0] for o in filtros['sin_respaldo']['opciones']] == ['', '1', '0']
        r = leer(client, empresa, 'asientos/', mes='enero', estado='otro', origen_tipo='x' * 31, sin_respaldo='quizas')
        assert r.status_code == 400 and set(r.json()['errores']) == {'mes', 'estado', 'origen_tipo', 'sin_respaldo'}

    def test_las_rutas_del_guion_son_las_del_servidor(self):
        esperadas = {'asientos': 'contabilidad_asientos', 'expediente': 'contabilidad_asientos_expediente',
                     'manuales': 'contabilidad_asientos_manuales', 'manual': 'contabilidad_asientos_manual',
                     'descartar': 'contabilidad_asientos_manual_descartar', 'confirmar': 'contabilidad_asientos_confirmar',
                     'reversar': 'contabilidad_diario_reversar', 'cuentas': 'contabilidad_cuentas'}
        rutas = rutas_del_guion()
        assert set(rutas) == set(esperadas)
        for nombre, nombre_de_ruta in esperadas.items():
            assert resolve(API + rutas[nombre].replace('{id}', '1')).url_name == nombre_de_ruta, nombre

    @pytest.mark.parametrize('guion', ['asientos.js', 'asiento_nuevo.js'])
    def test_las_pantallas_piden_las_rutas_por_su_nombre(self, guion):
        codigo = codigo_sin_comentarios(JS / guion)
        assert not re.search(r"'(?:asientos|diario|cuentas)/", codigo), guion
        assert 'A.ruta(' in codigo and 'window.FpAsientos' in codigo

    def test_los_envios_van_con_su_clave_y_contra_el_doble_clic(self):
        codigo = codigo_sin_comentarios(JS / 'asiento_nuevo.js')
        assert 'fp.clavero(fp.pagina.clave_sugerida)' in codigo
        assert "fp.enviar(A.ruta('manuales'), datos, {clavero: claveroAlta})" in codigo
        assert "{metodo: 'PATCH'}" in codigo and "{clavero: claveroConfirmar}" in codigo and '{clavero: claveroReverso}' in codigo
        for contenedor in ('formulario', 'descarte', 'reverso'):
            assert f'fp.ocupado({contenedor}' in codigo, contenedor
        assert 'importeEscrito' not in codigo   # los importes los lee asientos_comun.js (lineasDelEnvio), con el del cliente
        assert 'A.lineasDelEnvio(filas, indice, f)' in codigo

    @con_node
    def test_estados_tipos_terceros_y_conceptos_del_guion_son_los_del_servidor(self):
        assert js('Object.keys(A.ESTADOS)') == [e for e, _ in ESTADOS_EXPEDIENTE]
        assert js('Object.keys(A.MARCAS)') == [e for e, _ in ESTADOS_EXPEDIENTE]
        assert js('Object.keys(A.TIPOS)') == list(asientos_manuales.TIPOS)
        assert js('Object.keys(A.TERCEROS)') == [t for t, _ in TIPOS_TERCERO if t]
        assert js('A.CONCEPTOS_TRIBUTARIOS') == [list(c) for c in conceptos.CONCEPTOS_TRIBUTARIOS]
        assert js('Object.keys(A.ORIGENES)') == [bandeja.MANUAL, bandeja.APLICACION]

    @con_node
    def test_los_limites_del_guion_son_los_del_servidor(self):
        from core.contabilidad import paginacion
        limites = js('A.LIMITES')
        assert (limites['texto'], limites['lineas']) == (asientos_manuales.TEXTO_MAX, asientos_manuales.LINEAS_MAX)
        assert limites['referencia'] == respaldo_exigido.REFERENCIA_MAX
        assert (limites['concepto_linea'], limites['identificacion'], limites['nombre']) == (200, 20, 200)
        assert 1 <= js('A.POR_PAGINA') <= paginacion.POR_PAGINA_MAX


class TestHoja:

    def test_todo_bajo_la_raiz_de_su_pagina(self):
        sin_comentarios = re.sub(r'/\*.*?\*/', '', HOJA.read_text(encoding='utf-8'), flags=re.S)
        selectores = [s for s in re.findall(r'([^{}]+)\{', sin_comentarios) if not s.strip().startswith('@')]
        assert selectores
        for selector in selectores:
            for parte in selector.split(','):
                assert parte.strip().startswith(('.fp-asientos ', '.fp-asiento-nuevo ')), parte


# ---------------------------------------------------------------- el asiento nuevo contra la API de P6

@con_node
class TestAsientoNuevo:

    @pytest.fixture
    def f(self, client, empresa):
        plan, cartera = libro(empresa)
        entrar(client, empresa)
        with company_context(empresa):
            yield {'client': client, 'empresa': empresa, 'plan': plan, 'cartera': cartera}

    def test_lo_que_arma_la_pantalla_lo_acepta_la_api_y_repetirlo_no_duplica(self, f):
        armado = armar(f['client'], f['empresa'], FILAS)
        plan = f['plan']
        assert armado['errores'] == {}
        assert armado['lineas'] == [
            {'cuenta_id': plan['bancos'].pk, 'debe': '100.00', 'haber': None, 'concepto': 'Depósito del socio (ficticio)',
             'tercero': None, 'concepto_tributario': ''},
            {'cuenta_id': plan['capital'].pk, 'debe': None, 'haber': '100.00', 'concepto': '', 'tercero': None,
             'concepto_tributario': ''}]
        datos = {**armado['datos'], 'clave': 'u5-alta-repetida-1'}
        primera = enviar(f['client'], f['empresa'], 'asientos/manuales/', datos)
        assert primera.status_code == 201, primera.content
        e = primera.json()['asiento']
        assert (e['estado'], e['importe'], e['totales']['cuadra'], e['sin_respaldo']) == ('borrador', '100.00', True, False)
        assert [l['cuenta']['codigo'] for l in e['lineas']] == ['1.1.02', '3.1.01']
        otra_vez = enviar(f['client'], f['empresa'], 'asientos/manuales/', datos)   # la respuesta se perdió: mismo envío
        assert otra_vez.status_code == 200 and otra_vez.json()['repetido'] is True
        assert Contabilizacion.objects.filter(origen_tipo='manual').count() == 1

    def test_lo_que_no_se_puede_enviar_se_marca_en_su_fila_sin_enviar(self, f):
        filas = [{'cuenta': '1.1.02 · Bancos', 'debe': '1.234,50'},   # separador de miles: no es un importe
                 {},                                                   # fila vacía
                 {'cuenta': '9.9.99 · Cuenta que no existe', 'haber': '10'},
                 {'debe': '5'},                                        # sin cuenta
                 {'cuenta': '3.1.01', 'haber': '5', 'tercero_identificacion': '0912345678'}]   # tercero sin tipo
        errores = armar(f['client'], f['empresa'], filas)['errores']
        assert errores == {'lineas.0.debe': [js('A.TEXTOS.importe')], 'lineas.1.cuenta_id': [js('A.TEXTOS.fila_vacia')],
                           'lineas.2.cuenta_id': [js('A.TEXTOS.cuenta_desconocida')],
                           'lineas.3.cuenta_id': [js('A.TEXTOS.sin_cuenta')],
                           'lineas.4.tercero': [js('A.TEXTOS.tercero_sin_tipo')]}
        # Cada clave cae en una fila de la lista de líneas y en el control que la pantalla marca (name o data-campo).
        filas_de_error = js(f'C.listaDeErrores({json.dumps(errores)}).map(e => [e.fila.lista, e.fila.indice, e.fila.campo])')
        assert filas_de_error == [['lineas', 0, 'debe'], ['lineas', 1, 'cuenta_id'], ['lineas', 2, 'cuenta_id'],
                                  ['lineas', 3, 'cuenta_id'], ['lineas', 4, 'tercero']]

    def test_los_errores_del_servidor_vuelven_a_la_fila_de_cada_linea(self, f):
        """Una cuenta de grupo (se escribe por su código: el servidor dice por qué no vale) y una línea con debe y haber:
        el 400 trae `lineas.0.cuenta_id` y `lineas.1.debe`, en el mismo orden de las filas de la pantalla."""
        filas = [{'cuenta': '1', 'debe': '10'}, {'cuenta': '3.1.01', 'debe': '10', 'haber': '10'}]
        armado = armar(f['client'], f['empresa'], filas)
        assert armado['errores'] == {}
        r = enviar(f['client'], f['empresa'], 'asientos/manuales/', {**armado['datos'], 'clave': 'u5-alta-errores-1'})
        assert r.status_code == 400
        assert set(r.json()['errores']) == {'lineas.0.cuenta_id', 'lineas.1.debe'}
        assert js(f'A.queHacerCon({clasificada(r)}).accion') == 'errores'
        assert sorted(js(f'C.listaDeErrores(A.queHacerCon({clasificada(r)}).errores).map(e => [e.fila.indice, e.fila.campo])')) == [
            [0, 'cuenta_id'], [1, 'debe']]
        assert not Contabilizacion.objects.exists()

    def test_la_fecha_anterior_al_corte_va_a_su_campo(self, f):
        r = borrador_por_la_pantalla(f['client'], f['empresa'], fecha='2025-12-20')
        assert r.status_code == 400 and 'fecha' in r.json()['errores']
        assert list(js(f'A.queHacerCon({clasificada(r)}).errores')) == ['fecha']

    def test_un_409_clave_usada_con_asiento_abre_ese_borrador_y_el_siguiente_guardar_lo_edita(self, f):
        """La respuesta del alta se perdió y la persona corrigió algo antes de volver a guardar: la misma clave con otro
        contenido es 409 `clave_usada` con el `asiento`; la pantalla lo abre (no recarga ni pide escribirlo de nuevo) y su
        siguiente «Guardar» es el PATCH de ese borrador con lo escrito: un solo borrador."""
        primera = borrador_por_la_pantalla(f['client'], f['empresa'], clave='u5-alta-perdida-1')
        assert primera.status_code == 201
        corregido = armar(f['client'], f['empresa'], FILAS, concepto='Aporte de capital corregido')
        r = enviar(f['client'], f['empresa'], 'asientos/manuales/', {**corregido['datos'], 'clave': 'u5-alta-perdida-1'})
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada'
        assert r.json()['error'] == asientos_manuales.TEXTOS['formulario_guardado']
        que = js(f'A.queHacerCon({clasificada(r)})')
        assert que['accion'] == 'abrir' and que['expediente']['id'] == primera.json()['asiento']['id']
        assert js(f"A.modo({{asientos_manuales: {{estado: 'disponible', acciones: {{registrar: true}}}}}}, {json.dumps(que['expediente'])})") == 'editar'
        editado = enviar(f['client'], f['empresa'], f'asientos/manuales/{que["expediente"]["id"]}/',
                         {**corregido['datos'], 'version': que['expediente']['version']}, 'patch')
        assert editado.status_code == 200 and editado.json()['asiento']['concepto'] == 'Aporte de capital corregido'
        assert Contabilizacion.objects.filter(origen_tipo='manual').count() == 1
        # La clave de otro expediente (no de un manual) no trae `asiento`: aviso y recargar.
        sin = js(f"A.queHacerCon(C.clasificar({{estado: 409, datos: {{error: 'x', codigo: 'clave_usada'}}}})).accion")
        assert sin == 'aviso'

    def test_el_aviso_de_la_cuenta_con_detalle_llega_con_su_texto(self, f):
        e = borrador_por_la_pantalla(f['client'], f['empresa']).json()['asiento']
        avisos = js(f'A.avisosPorCuenta({json.dumps(e)})')
        bancos = f['plan']['bancos']
        assert avisos == {str(bancos.pk): [bandeja.TEXTOS['cuenta_con_detalle'].format(codigo='1.1.02', nombre='Bancos',
                                                                                       auxiliar='Bancos')]}

    def test_sin_referencia_se_guarda_y_queda_sin_respaldo(self, f):
        e = borrador_por_la_pantalla(f['client'], f['empresa'], referencia='').json()['asiento']
        assert (e['referencia'], e['sin_respaldo']) == ('', True) and js(f'A.sinRespaldo({json.dumps(e)})') is True

    def test_el_descuadrado_se_guarda_y_no_se_confirma(self, f):
        filas = [{'cuenta': '1.1.02', 'debe': '100'}, {'cuenta': '3.1.01', 'haber': '90'}]
        assert js(f'A.totalesEscritos({json.dumps(filas)}, F)') == {'debe': '100.00', 'haber': '90.00', 'diferencia': '10.00',
                                                                   'cuadra': False, 'completos': True}
        r = borrador_por_la_pantalla(f['client'], f['empresa'], filas)
        e = r.json()['asiento']
        assert r.status_code == 201 and e['totales']['cuadra'] is False and e['capacidades']['confirmar'] is False
        confirmar = enviar(f['client'], f['empresa'], f'asientos/{e["id"]}/confirmar/', {'version': e['version'], 'clave': 'u5-conf-desc'})
        que = js(f'A.queHacerCon({clasificada(confirmar)})')
        assert confirmar.status_code == 409 and que['accion'] == 'excepciones'
        assert [x['codigo'] for x in que['excepciones']] == ['asiento_descuadrado']
        assert not Asiento.objects.filter(tipo='manual').exists()

    def test_guardar_y_confirmar_una_sola_vez_y_el_mayor_lo_muestra(self, f):
        """Operación posterior del paso 6: el manual de 100 entra al libro una vez aunque se repita la confirmación, y el
        mayor de Bancos pasa de 5 000 a 5 100 en enero."""
        e = borrador_por_la_pantalla(f['client'], f['empresa']).json()['asiento']
        # Lo escrito ya es lo guardado: «Guardar y confirmar» no vuelve a editarlo.
        indice = f"A.indiceDeCuentas({json.dumps(cuentas_de(f['client'], f['empresa']))})"
        valores = {'tipo': 'manual', 'fecha': '2026-01-15', 'concepto': 'Aporte de capital ficticio',
                   'motivo': 'Aporte del socio según acta ficticia', 'referencia': 'Acta ficticia 01/2026'}
        assert js(f'A.mismoContenido({json.dumps(valores)}, {json.dumps(FILAS)}, {json.dumps(e)}, {indice}, F)') is True
        assert js(f'A.mismoContenido({json.dumps({**valores, "concepto": "Otro"})}, {json.dumps(FILAS)}, {json.dumps(e)}, {indice}, F)') is False
        datos = {'version': e['version'], 'clave': 'u5-confirmar-1'}
        primera = enviar(f['client'], f['empresa'], f'asientos/{e["id"]}/confirmar/', datos)
        otra_vez = enviar(f['client'], f['empresa'], f'asientos/{e["id"]}/confirmar/', datos)
        assert (primera.status_code, otra_vez.status_code, otra_vez.json()['repetido']) == (200, 200, True)
        confirmado = primera.json()['asiento']
        assert confirmado['estado'] == 'confirmado' and confirmado['asiento']['numero']
        assert Asiento.objects.filter(tipo='manual').count() == 1
        assert js(f"A.botones({{asientos_manuales: {{estado: 'disponible', acciones: {{ver: true, registrar: true, confirmar: true, reversar: true}}}}}}, {json.dumps(confirmado)})") == {
            'guardar': False, 'confirmar': False, 'descartar': False, 'reversar': True}
        mayor = leer(f['client'], f['empresa'], 'mayor/', cuenta=f['plan']['bancos'].pk, desde='2026-01-01', hasta='2026-01-31').json()
        assert (mayor['saldo_anterior'], mayor['saldo_final']) == ('5000.00', '5100.00')
        assert [m['asiento']['id'] for m in mayor['movimientos']] == [confirmado['asiento']['id']]
        # Los enlaces al mayor del asiento: la cuenta y el mes del asiento.
        assert js(f"A.mesDe({json.dumps(confirmado['asiento']['fecha'])})") == {'desde': '2026-01-01', 'hasta': '2026-01-31'}

    def test_editar_lo_que_se_abre_con_el_expediente(self, f):
        """La pantalla abre el borrador (GET asientos/<id>/), lo pinta con `valoresDe` y lo vuelve a armar igual; un
        cambio va por PATCH con su versión; la versión vieja con otro cambio, 409 `version` con el de ahora."""
        e = borrador_por_la_pantalla(f['client'], f['empresa']).json()['asiento']
        abierto = leer(f['client'], f['empresa'], f'asientos/{e["id"]}/').json()['asiento']
        valores = js(f'A.valoresDe({json.dumps(abierto)})')
        assert valores['lineas'][0] == {'cuenta': '1.1.02 · Bancos', 'debe': '100.00', 'haber': '', 'concepto': 'Depósito del socio (ficticio)',
                                        'tercero_tipo': '', 'tercero_identificacion': '', 'tercero_nombre': '',
                                        'concepto_tributario': ''}
        armado = armar(f['client'], f['empresa'], valores['lineas'], concepto='Aporte corregido')
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{e["id"]}/', {**armado['datos'], 'version': 1}, 'patch')
        assert r.status_code == 200 and r.json()['asiento']['version'] == 2
        otro = armar(f['client'], f['empresa'], valores['lineas'], concepto='Otra corrección')
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{e["id"]}/', {**otro['datos'], 'version': 1}, 'patch')
        que = js(f'A.queHacerCon({clasificada(r)})')
        assert r.status_code == 409 and que['accion'] == 'version' and que['expediente']['version'] == 2

    def test_lo_confirmado_lo_descartado_y_lo_de_la_cartera(self, f):
        confirmado = borrador_por_la_pantalla(f['client'], f['empresa']).json()['asiento']
        confirmado = enviar(f['client'], f['empresa'], f'asientos/{confirmado["id"]}/confirmar/',
                            {'version': 1, 'clave': 'u5-conf-2'}).json()['asiento']
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{confirmado["id"]}/', {'version': 1, 'concepto': 'x'}, 'patch')
        assert js(f'A.queHacerCon({clasificada(r)}).accion') == 'releer'   # ya_confirmado
        descartado = borrador_por_la_pantalla(f['client'], f['empresa']).json()['asiento']
        enviar(f['client'], f['empresa'], f'asientos/manuales/{descartado["id"]}/descartar/', {'version': 1, 'motivo': 'Duplicado'})
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{descartado["id"]}/descartar/', {'version': 1, 'motivo': 'Otra vez'})
        assert js(f'A.queHacerCon({clasificada(r)}).accion') == 'releer'   # estado
        aplicacion = ac.aplicacion(f['empresa'], f['cartera']['facturas'][0], '200.00', contrapartida=f['plan']['bancos'])
        de_cartera = ac.expediente_de(f['empresa'], aplicacion)
        r = enviar(f['client'], f['empresa'], f'asientos/manuales/{de_cartera.pk}/', {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and js(f'A.queHacerCon({clasificada(r)}).accion') == 'cartera'
        expediente = leer(f['client'], f['empresa'], f'asientos/{de_cartera.pk}/').json()['asiento']
        assert js(f"A.modo({{asientos_manuales: {{estado: 'disponible', acciones: {{registrar: true}}}}}}, {json.dumps(expediente)})") == 'ver'
        assert js(f'A.enlaceDe({json.dumps(expediente)}).codigo') == 'cartera'


# ---------------------------------------------------------------- la bandeja

@con_node
class TestBandeja:

    @pytest.fixture
    def f(self, client, empresa):
        """Enero de 2026: un borrador sin referencia, un confirmado con referencia, un descartado sin referencia y un
        cobro de la cartera inicial; febrero: un borrador con referencia."""
        plan, cartera = libro(empresa)
        entrar(client, empresa)
        with company_context(empresa):
            sin = borrador_por_la_pantalla(client, empresa, referencia='').json()['asiento']
            con = borrador_por_la_pantalla(client, empresa, fecha='2026-01-20').json()['asiento']
            enviar(client, empresa, f'asientos/{con["id"]}/confirmar/', {'version': 1, 'clave': 'u5-bandeja-conf'})
            descartado = borrador_por_la_pantalla(client, empresa, referencia='', fecha='2026-01-21').json()['asiento']
            enviar(client, empresa, f'asientos/manuales/{descartado["id"]}/descartar/', {'version': 1, 'motivo': 'Duplicado'})
            febrero = borrador_por_la_pantalla(client, empresa, fecha='2026-02-03').json()['asiento']
            aplicacion = ac.aplicacion(empresa, cartera['facturas'][0], '200.00', contrapartida=plan['bancos'],
                                       fecha=date(2026, 1, 12))
            cobro = ac.expediente_de(empresa, aplicacion)
            yield {'client': client, 'empresa': empresa, 'sin': sin['id'], 'con': con['id'], 'descartado': descartado['id'],
                   'febrero': febrero['id'], 'cobro': cobro.pk}

    def bandeja(self, f, valores, extra=None, pagina=1):
        consulta = js(f'A.consultaDeLaBandeja({json.dumps(valores)}, {json.dumps(extra or {})}, {pagina})')
        r = leer(f['client'], f['empresa'], 'asientos/', **consulta)
        assert r.status_code == 200, r.content
        return r.json()

    def test_sin_respaldo_en_expedientes_y_filas_pero_no_en_los_descartados(self, f):
        datos = self.bandeja(f, {'mes': '2026-01'})
        marcas = {e['id']: js(f'A.sinRespaldo({json.dumps(e)})') for e in datos['asientos']}
        assert marcas == {f['sin']: True, f['con']: False, f['descartado']: False, f['cobro']: False}
        api = {e['id']: e['sin_respaldo'] for e in datos['asientos']}
        assert api[f['descartado']] is True and api[f['cobro']] is None   # la API lo dice; la pantalla no lo pinta
        assert datos['resumen']['sin_respaldo'] == 1 == sum(marcas.values())
        detalle = leer(f['client'], f['empresa'], f'asientos/{f["descartado"]}/').json()['asiento']
        assert js(f'A.sinRespaldo({json.dumps(detalle)})') is False
        solo_sin = self.bandeja(f, {'mes': '2026-01', 'sin_respaldo': '1'})
        assert [e['id'] for e in solo_sin['asientos']] == [f['sin']]

    def test_mes_todos_y_los_borradores_de_otros_meses(self, f):
        enero = self.bandeja(f, {'mes': '2026-01'})
        assert enero['resumen']['pendientes'] == [{'mes': '2026-01', 'cantidad': 1}, {'mes': '2026-02', 'cantidad': 1}]
        assert js(f"A.pendientesDeOtrosMeses({json.dumps(enero['resumen'])}, '2026-01')") == [
            {'mes': '2026-02', 'cantidad': 1, 'texto': '1 borrador en febrero de 2026'}]
        todos = self.bandeja(f, {'todos': True, 'mes': '2026-01'})
        assert todos['mes'] == 'todos'
        assert {e['id'] for e in todos['asientos']} == {f['sin'], f['con'], f['descartado'], f['febrero'], f['cobro']}
        assert len(js(f"A.pendientesDeOtrosMeses({json.dumps(todos['resumen'])}, 'todos')")) == 2
        assert js(f"A.contadores({json.dumps(enero['resumen'])}).map(c => [c.estado, c.cantidad])") == [
            ['pendiente', 1], ['borrador', 1], ['confirmado', 1], ['descartado', 1]]

    def test_los_filtros_de_la_url_llegan_a_la_api(self, f):
        alEntrar = js("A.consultaDesde('?mes=todos&estado=borrador&sin_respaldo=0&empresa=999&otro=1&pagina=')")
        assert alEntrar == {'mes': 'todos', 'estado': 'borrador', 'sin_respaldo': '0'}
        datos = self.bandeja(f, {'todos': alEntrar['mes'] == 'todos', 'estado': alEntrar['estado'], 'sin_respaldo': alEntrar['sin_respaldo']})
        assert [e['id'] for e in datos['asientos']] == [f['febrero']]

    def test_cada_fila_abre_su_pagina(self, f):
        datos = self.bandeja(f, {'todos': True})
        for e in datos['asientos']:
            enlace = js(f'A.enlaceDe({json.dumps(e)})')
            assert f['client'].get(url(enlace['codigo'], enlace['consulta'])).status_code == 200, enlace
            if e['origen'] == 'manual':
                assert enlace['consulta'] == {'expediente': e['id']}
                assert enlace['texto'] == ('Abrir el borrador' if e['estado'] == 'borrador' else 'Ver el asiento')
            else:
                assert enlace['codigo'] == 'cartera' and e['capacidades'] == dict.fromkeys(bandeja.CAPACIDADES, False)


# ---------------------------------------------------------------- quién puede qué

@con_node
class TestPermisos:

    @pytest.mark.parametrize('rol, registra, confirma', [(ROLE_OWNER, True, True), (ROLE_ACCOUNTANT, True, True),
                                                         (ROLE_READONLY, False, False)])
    def test_lo_que_recibe_la_pagina_y_lo_que_pinta(self, client, empresa, rol, registra, confirma):
        plan, _ = libro(empresa)
        borrador = ac.asiento_manual(empresa, [(plan['caja'], '5.00', 0), (plan['capital'], 0, '5.00')])
        entrar(client, empresa, rol)
        funciones = datos_de(client.get(NUEVO))['funciones']
        acciones = js(f'A.acciones({json.dumps(funciones)})')
        assert acciones == {'ver': True, 'registrar': registra, 'confirmar': confirma, 'reversar': registra}
        assert js(f'A.modo({json.dumps(funciones)}, null)') == ('nuevo' if registra else 'sin_permiso')
        expediente = leer(client, empresa, f'asientos/{borrador.pk}/').json()['asiento']
        botones = js(f'A.botones({json.dumps(funciones)}, {json.dumps(expediente)})')
        assert js(f'A.modo({json.dumps(funciones)}, {json.dumps(expediente)})') == ('editar' if registra else 'ver')
        assert botones == {'guardar': registra, 'confirmar': confirma, 'descartar': registra, 'reversar': False}
        r = enviar(client, empresa, 'asientos/manuales/', {'clave': f'u5-rol-{next(_claves)}', 'tipo': 'manual'})
        if not registra:
            assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'

    def test_vendedor_no_abre_ni_lee(self, client, empresa):
        libro(empresa)
        entrar(client, empresa, ROLE_SELLER)
        assert client.get(NUEVO).status_code == 302 and client.get(BANDEJA).status_code == 302
        r = leer(client, empresa, 'asientos/')
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'

    def test_con_el_plan_vencido_se_consulta_y_no_se_escribe(self, client, empresa):
        plan, _ = libro(empresa)
        borrador = ac.asiento_manual(empresa, [(plan['caja'], '5.00', 0), (plan['capital'], 0, '5.00')])
        entrar(client, empresa)
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        funciones = datos_de(client.get(NUEVO))['funciones']
        assert js(f'A.modo({json.dumps(funciones)}, null)') == 'sin_permiso'
        expediente = leer(client, empresa, f'asientos/{borrador.pk}/').json()['asiento']   # se sigue consultando
        assert js(f'A.botones({json.dumps(funciones)}, {json.dumps(expediente)})') == {
            'guardar': False, 'confirmar': False, 'descartar': False, 'reversar': False}
        r = enviar(client, empresa, f'asientos/manuales/{borrador.pk}/', {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'licencia'

    def test_sin_inicio_contable_la_pagina_no_ofrece_el_alta(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        datos = datos_de(client.get(NUEVO))
        assert datos['acceso']['estado'] == 'datos_por_completar'
        assert js(f"A.modo({json.dumps(datos['funciones'])}, null)") == 'sin_permiso'
        r = enviar(client, empresa, 'asientos/manuales/', {'clave': 'u5-sin-inicio-1', 'tipo': 'manual'})
        assert r.status_code == 409 and js(f'{clasificada(r)}.tipo') == 'datos'


# ---------------------------------------------------------------- dos empresas y cambio de empresa

@con_node
class TestDosEmpresas:

    def test_cada_empresa_ve_solo_sus_asientos(self, client, empresa, empresa_b):
        plan, _ = libro(empresa)
        borrador = ac.asiento_manual(empresa, [(plan['caja'], '5.00', 0), (plan['capital'], 0, '5.00')])
        libro(empresa_b)
        entrar(client, empresa_b)
        datos = leer(client, empresa_b, 'asientos/', mes='todos').json()
        assert datos['asientos'] == [] and datos['resumen']['pendientes'] == []
        r = leer(client, empresa_b, f'asientos/{borrador.pk}/')
        assert (r.status_code, js(f'{clasificada(r)}.tipo')) == (404, 'no_existe')
        r = enviar(client, empresa_b, f'asientos/manuales/{borrador.pk}/', {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 404
        # Una cuenta de A escrita por su código en B no es la de A: la pantalla la busca en las cuentas de B.
        cuentas_b = cuentas_de(client, empresa_b)
        assert plan['caja'].pk not in {c['id'] for c in cuentas_b}
        with company_context(empresa):
            assert Contabilizacion.objects.get(pk=borrador.pk).hecho['concepto'] == 'Asiento manual de prueba'

    def test_la_pestana_de_la_empresa_anterior_recibe_409_y_no_escribe(self, client, empresa, empresa_b):
        plan, _ = libro(empresa)
        borrador = ac.asiento_manual(empresa, [(plan['caja'], '5.00', 0), (plan['capital'], 0, '5.00')])
        usuario = entrar(client, empresa)
        armado = armar(client, empresa, FILAS)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        for ruta, datos, metodo in (('asientos/manuales/', {**armado['datos'], 'clave': 'u5-pestana-1'}, 'post'),
                                    (f'asientos/manuales/{borrador.pk}/', {'version': 1, 'concepto': 'x'}, 'patch'),
                                    (f'asientos/{borrador.pk}/confirmar/', {'version': 1, 'clave': 'u5-pestana-2'}, 'post'),
                                    (f'asientos/manuales/{borrador.pk}/descartar/', {'version': 1, 'motivo': 'x'}, 'post')):
            r = enviar(client, empresa, ruta, datos, metodo)   # la pestaña de A, con la empresa activa ya en B
            assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada'), ruta
            assert js(f'(r => [r.tipo, r.recargar, A.queHacerCon(r).accion])({clasificada(r)})') == ['empresa', True, 'aviso']
        r = leer(client, empresa, 'asientos/')
        assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada')
        with company_context(empresa):
            assert Contabilizacion.objects.count() == 1
            e = Contabilizacion.objects.get(pk=borrador.pk)
            assert (e.version, e.estado) == (1, 'borrador')
