"""Pantallas del inicio contable, del libro diario y de la ficha del asiento (paquete U3): /contabilidad/inicio/,
/contabilidad/diario/ y /contabilidad/diario/<id>/.

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de estas tres:

- los filtros del diario y el formulario del reverso llevan los nombres que lee la API (y ninguno más), los tipos son los
  del modelo y las rutas del guion (libro_comun.js, `RUTAS`) son las del servidor; la del reverso, la reservada a P6;
- la regla del botón «Reversar» (`reversable`, `puedeReversar` y lo que pinta la ficha, `accionesDeLaFicha`) da lo mismo
  que el servidor con asientos reales (apertura, cobro de la cartera inicial, manual, reverso, reversado, ajuste) y con cada
  rol (que asiento.js la aplica lo prueba tests/frontend/libro.test.cjs, con la pantalla cargada); con la ruta de P6 unida,
  lo que arma la pantalla lo acepta la ruta y lo que rechaza va al campo o a la caja de mensajes que toca (sin P6 esas
  pruebas se omiten: se comprueban al unir);
- los pasos del inicio salen de GET inicio/ en cada etapa de la apertura y cada enlace lleva a una página que el rol abre;
  el del asiento inicial, al diario del corte con solo la apertura; con una apertura sin saldos confirmada (sin asiento
  inicial) no se dice que la confirmación lo registró;
- con dos empresas, la pantalla de una ni ve ni pide lo de la otra, y lo que pide la pestaña de la empresa anterior después
  de un cambio de empresa es 409 `empresa_cambiada` (en PostgreSQL, con la seguridad por filas:
  `pytest_pg.sh … tests/test_pagina_diario.py`);
- la hoja propia, toda bajo la raíz de su página.

Cómo se ven y se usan de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada) lo comprueba el guion de
navegador de contable/entrega-recorrido/registros-u3/. Datos ficticios."""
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
from django.urls import NoReverseMatch, resolve, reverse
from django.utils import timezone

from core.contabilidad import paginacion, paginas
from core.contabilidad.modelos_libro import TIPOS_ASIENTO
from core.contabilidad.models import Asiento
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
JS = RAIZ / 'static/contabilidad/js'
LIBRO, CLIENTE = JS / 'libro_comun.js', JS / 'api.js'
PLANTILLAS = RAIZ / 'core/contabilidad/templates/contabilidad'
HOJA = RAIZ / 'static/contabilidad/css/libro.css'
INICIO, DIARIO = '/contabilidad/inicio/', '/contabilidad/diario/'
API = '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
PAGINAS = {'inicio': 'fpInicio', 'diario': 'fpDiario', 'asiento': 'fpAsiento'}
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
    usuario = helpers.crear_usuario(f'u3.{empresa.pk}.{rol.lower()}.{next(_claves)}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def pagina(client, url):
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.content.decode()


def datos_de(respuesta):
    """Lo que la página pasa a su JavaScript (json_script)."""
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


def leer(client, empresa, ruta, **consulta):
    return client.get(f'{API}{ruta}', {**consulta, 'empresa': empresa.pk})


def enviar(client, empresa, ruta, datos):
    return client.post(f'{API}{ruta}?empresa={empresa.pk}', json.dumps({**datos, 'empresa': empresa.pk}),
                       content_type='application/json')


def js(expresion):
    """Evalúa `expresion` en Node con `L` = libro_comun.js y `A` = api.js (el cliente común) y devuelve su JSON."""
    guion = (f'const L = require({json.dumps(str(LIBRO))}); const A = require({json.dumps(str(CLIENTE))});'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(salida.stdout)


def clasificada(respuesta):
    """La respuesta HTTP de la API como la ve la pantalla: `FpContable.clasificar` (api.js) con su estado y su JSON."""
    datos = respuesta.json() if 'json' in respuesta['Content-Type'] else None
    return f'A.clasificar({json.dumps({"estado": respuesta.status_code, "datos": datos})})'


def codigo_sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


def rutas_del_guion():
    bloque = re.search(r'const RUTAS = \{(.*?)\};', LIBRO.read_text(encoding='utf-8'), re.S).group(1)
    return dict(re.findall(r"(\w+): '([^']+)'", bloque))


def reverso_publicado():
    """La ruta del reverso de P6 (`contabilidad_diario_reversar`) está en el árbol: sin P6 unido, no."""
    try:
        reverse('contabilidad_diario_reversar', args=[1])
    except NoReverseMatch:
        return False
    return True


def exigir_p6():
    if not reverso_publicado():
        pytest.skip('sin la ruta del reverso de P6 (rec/p6-asientos): se comprueba al unir')


def url(codigo, consulta=None, **parametros):
    """La URL de una página del recorrido como la arma `fp.paginaUrl` (consulta sin vacíos)."""
    destino = paginas.URLS[codigo]
    for clave, valor in parametros.items():
        destino = destino.replace('{' + clave + '}', str(valor))
    partes = [f'{k}={v}' for k, v in (consulta or {}).items() if v not in (None, '')]
    return destino + ('?' + '&'.join(partes) if partes else '')


def libro(empresa):
    """Un libro con un asiento de cada clase que la ficha distingue: la apertura didáctica de C6-A §4 confirmada (asiento
    inicial al 31/12/2025), un cobro de 500 de la cartera inicial (tipo `origen`, con origen), un manual de 100 vigente, un
    manual de 40 reversado con su reverso y un ajuste de 10 sin origen."""
    plan = ac.plan_minimo(empresa)
    cartera = ac.apertura_con_cartera(empresa, plan)
    _, cobro = ac.cobro_contabilizado(empresa, cartera['facturas'][0], '500.00', plan['bancos'], fecha=date(2026, 1, 10))
    manual = ac.asiento_manual(empresa, [(plan['bancos'], '100.00', 0), (plan['capital'], 0, '100.00')], confirmado=True).asiento
    otro = ac.asiento_manual(empresa, [(plan['gastos_generales'], '40.00', 0), (plan['bancos'], 0, '40.00')], confirmado=True,
                             fecha=date(2026, 1, 20)).asiento
    reverso, _ = ac.reversar(empresa, otro, fecha=date(2026, 1, 21))
    ajuste = ac.contabilizar(empresa, [(plan['gastos_generales'], '10.00', 0), (plan['bancos'], 0, '10.00')], tipo='ajuste',
                             fecha=date(2026, 1, 25), motivo='Ajuste de prueba')
    with company_context(empresa):
        apertura = Asiento.objects.get(tipo='apertura')
    return {'plan': plan, 'cartera': cartera, 'apertura': apertura, 'cobro': cobro, 'manual': manual, 'reversado': otro,
            'reverso': reverso, 'ajuste': ajuste}


def asiento_de(client, empresa, asiento):
    respuesta = leer(client, empresa, f'diario/{asiento.pk}/')
    assert respuesta.status_code == 200
    return respuesta.json()['asiento']


# ---------------------------------------------------------------- las plantillas y el guion

class TestPlantillas:

    @pytest.mark.parametrize('codigo', list(PAGINAS))
    def test_cada_pagina_carga_la_logica_comun_su_guion_y_la_hoja(self, client, empresa, codigo):
        entrar(client, empresa)
        html = pagina(client, url(codigo, id=1))
        comun = html.index("contabilidad/js/libro_comun.js")
        assert comun < html.index(f"contabilidad/js/{codigo}.js") and html.index('contabilidad/js/api.js') < comun
        assert re.search(r'<script src="[^"]*libro_comun\.js" defer>', html)
        assert 'contabilidad/css/libro.css' in html and f'id="{PAGINAS[codigo]}"' in html
        assert 'data-fp-esqueleto' not in html
        for archivo in ('contabilidad/js/libro_comun.js', 'contabilidad/css/libro.css'):
            assert finders.find(archivo), archivo

    def test_los_filtros_del_diario_son_los_de_la_api(self, client, empresa):
        """Cada filtro se llama como lo lee GET diario/ (un valor malo en cada uno vuelve con su error en ese campo) y los
        tipos son los del modelo, con sus nombres."""
        entrar(client, empresa)
        formularios = formularios_de(pagina(client, DIARIO))
        filtros = por_nombre(formularios['data-fp-filtros'])
        assert set(filtros) == {'desde', 'hasta', 'tipo', 'cuenta'}
        assert filtros['desde']['atributos']['type'] == filtros['hasta']['atributos']['type'] == 'date'
        assert [tuple(o) for o in filtros['tipo']['opciones']] == [('', 'Todos')] + [tuple(t) for t in TIPOS_ASIENTO]
        r = leer(client, empresa, 'diario/', desde='31/12/2025', hasta='x', tipo='otro', cuenta='abc')
        assert r.status_code == 400 and set(r.json()['errores']) == set(filtros)
        assert set(por_nombre(formularios['data-fp-integridad'])) == {'anio'}
        assert set(leer(client, empresa, 'integridad/', anio='19').json()['errores']) == {'anio'}

    def test_el_reverso_envia_solo_el_motivo_y_la_fecha(self, client, empresa):
        entrar(client, empresa)
        reverso = por_nombre(formularios_de(pagina(client, url('asiento', id=1)))['data-fp-reverso'])
        assert set(reverso) == {'motivo', 'fecha'}
        assert reverso['motivo']['etiqueta'] == 'textarea' and reverso['motivo']['atributos']['maxlength'] == '300'
        assert reverso['fecha']['atributos']['type'] == 'date'

    @con_node
    def test_los_tipos_del_guion_son_los_del_modelo(self):
        assert js('Object.entries(L.TIPOS)') == [list(t) for t in TIPOS_ASIENTO]

    def test_las_rutas_del_guion_son_las_del_servidor(self):
        rutas = rutas_del_guion()
        esperadas = {'inicio': 'contabilidad_inicio', 'diario': 'contabilidad_diario', 'asiento': 'contabilidad_asiento',
                     'integridad': 'contabilidad_integridad', 'cuentas': 'contabilidad_cuentas'}
        assert set(rutas) == set(esperadas) | {'reversar'}
        for nombre, nombre_de_ruta in esperadas.items():
            assert resolve(API + rutas[nombre].replace('{id}', '1')).url_name == nombre_de_ruta, nombre

    def test_la_ruta_del_reverso_es_la_reservada_a_p6(self):
        """La del reparto de rutas del andamiaje (vistas_asientos, de P6) y, si ya está unida, la que publica P6."""
        from tests.test_andamiaje_recorrido import PREFIJOS
        assert 'api/' + rutas_del_guion()['reversar'].replace('{id}', '<n>') in PREFIJOS['vistas_asientos']
        if reverso_publicado():
            assert resolve(API + 'diario/1/reversar/').url_name == 'contabilidad_diario_reversar'

    @pytest.mark.parametrize('guion', ['inicio.js', 'diario.js', 'asiento.js'])
    def test_las_pantallas_piden_las_rutas_por_su_nombre(self, guion):
        """Ninguna ruta de la API escrita a mano en la pantalla: todas salen de RUTAS (las pruebas de arriba las fijan)."""
        codigo = codigo_sin_comentarios(JS / guion)
        assert not re.search(r"'(?:inicio|diario|integridad|cuentas)/", codigo), guion
        assert 'L.ruta(' in codigo and 'window.FpLibro' in codigo

    def test_el_reverso_va_con_su_clave_y_el_boton_con_su_regla(self):
        codigo = codigo_sin_comentarios(JS / 'asiento.js')
        assert "fp.enviar(L.ruta('reversar', id)" in codigo and 'clavero: clavero' in codigo
        assert 'L.accionesDeLaFicha(funciones, a)' in codigo and 'L.erroresDelReverso(r)' in codigo
        assert 'fp.ocupado(formulario' in codigo   # el doble clic no manda dos

    @con_node
    def test_el_tamano_de_pagina_lo_admite_la_api(self):
        assert 1 <= js('L.POR_PAGINA') <= paginacion.POR_PAGINA_MAX


class TestHoja:

    def test_todo_bajo_la_raiz_de_su_pagina(self):
        sin_comentarios = re.sub(r'/\*.*?\*/', '', HOJA.read_text(encoding='utf-8'), flags=re.S)
        selectores = [s for s in re.findall(r'([^{}]+)\{', sin_comentarios) if not s.strip().startswith('@')]
        assert selectores
        for selector in selectores:
            for parte in selector.split(','):
                assert parte.strip().startswith(('.fp-inicio ', '.fp-diario ', '.fp-asiento ')), parte


# ---------------------------------------------------------------- el botón «Reversar»: la regla contra el servidor

@con_node
class TestBotonReversar:

    def test_la_regla_con_los_asientos_reales(self, client, empresa):
        """Solo el manual vigente y el ajuste sin origen admiten el botón; el asiento inicial, el cobro de la cartera
        inicial (con origen), el reverso y el reversado, no, cada uno con su explicación."""
        hechos = libro(empresa)
        entrar(client, empresa)
        esperado = {'apertura': False, 'cobro': False, 'manual': True, 'reversado': False, 'reverso': False, 'ajuste': True}
        for clave, admite in esperado.items():
            asiento = json.dumps(asiento_de(client, empresa, hechos[clave]))
            reversable, razon = js(f'[L.reversable({asiento}), L.porQueNoSeReversa({asiento})]')
            assert reversable is admite and (razon is None) is admite, (clave, razon)
        assert 'reversado por el asiento N.º ' + hechos['reverso'].numero_completo in js(
            f'L.porQueNoSeReversa({json.dumps(asiento_de(client, empresa, hechos["reversado"]))})')

    @pytest.mark.parametrize('rol, puede', [(ROLE_OWNER, True), (ROLE_ACCOUNTANT, True), (ROLE_READONLY, False)])
    def test_la_accion_del_rol_llega_a_la_pagina(self, client, empresa, monkeypatch, rol, puede):
        """Con `asientos_manuales` encendida (como la deja P6), la ficha recibe la acción `reversar` del rol y el botón
        sale en el manual y nunca en el asiento inicial; sin encender (P6 sin unir), en ninguno."""
        from core.contabilidad import vistas_asientos
        hechos = libro(empresa)
        entrar(client, empresa, rol)
        manual, apertura = asiento_de(client, empresa, hechos['manual']), asiento_de(client, empresa, hechos['apertura'])
        monkeypatch.setattr(vistas_asientos, 'CONSTRUIDO', ('asientos_manuales',), raising=False)
        funciones = datos_de(client.get(url('asiento', id=hechos['manual'].pk)))['funciones']
        assert funciones['asientos_manuales']['acciones']['reversar'] is puede
        assert js(f'L.puedeReversar({json.dumps(funciones)}, {json.dumps(manual)})') is puede
        assert js(f'L.puedeReversar({json.dumps(funciones)}, {json.dumps(apertura)})') is False
        monkeypatch.setattr(vistas_asientos, 'CONSTRUIDO', (), raising=False)
        funciones = datos_de(client.get(url('asiento', id=hechos['manual'].pk)))['funciones']
        assert funciones['asientos_manuales']['estado'] == 'modulo_pendiente'
        assert js(f'L.puedeReversar({json.dumps(funciones)}, {json.dumps(manual)})') is False

    @pytest.mark.parametrize('construido', [True, False], ids=['con_p6', 'sin_p6'])
    @pytest.mark.parametrize('rol', [ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_READONLY])
    def test_lo_que_pinta_la_ficha_con_cada_asiento_y_cada_rol(self, client, empresa, monkeypatch, rol, construido):
        """`accionesDeLaFicha` (lo que asiento.js aplica) con las funciones que recibe la página y los asientos de GET
        diario/<id>/: el botón solo en el manual vigente y en el ajuste sin origen, y solo con la acción `reversar`; el
        porqué en los demás si el rol reversa; sin P6, el texto «en construcción» solo donde habría botón; Consulta, nada."""
        from core.contabilidad import vistas_asientos
        hechos = libro(empresa)
        entrar(client, empresa, rol)
        monkeypatch.setattr(vistas_asientos, 'CONSTRUIDO', ('asientos_manuales',) if construido else (), raising=False)
        funciones = datos_de(client.get(url('asiento', id=hechos['manual'].pk)))['funciones']
        manuales = funciones['asientos_manuales']
        reversa = bool(manuales['acciones'].get('reversar'))
        assert reversa is (construido and rol != ROLE_READONLY)
        admite = {'apertura': False, 'cobro': False, 'manual': True, 'reversado': False, 'reverso': False, 'ajuste': True}
        for clave, lo_admite in admite.items():
            asiento = json.dumps(asiento_de(client, empresa, hechos[clave]))
            acciones, porque = js(f'[L.accionesDeLaFicha({json.dumps(funciones)}, {asiento}), L.porQueNoSeReversa({asiento})]')
            assert acciones['boton'] is (reversa and lo_admite), (clave, acciones)
            if reversa:
                esperado = None if lo_admite else porque
            elif manuales['estado'] == 'modulo_pendiente' and lo_admite:
                esperado = manuales['texto']
            else:
                esperado = None
            assert acciones['texto'] == esperado, (clave, acciones)
        if not construido:
            assert manuales['estado'] == 'modulo_pendiente' and manuales['texto']

    def test_con_el_plan_vencido_no_hay_boton(self, client, empresa, monkeypatch):
        from core.contabilidad import vistas_asientos
        hechos = libro(empresa)
        entrar(client, empresa)
        monkeypatch.setattr(vistas_asientos, 'CONSTRUIDO', ('asientos_manuales',), raising=False)
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        respuesta = client.get(url('asiento', id=hechos['manual'].pk))
        datos = datos_de(respuesta)
        assert datos['licencia']['solo_consulta'] is True
        manual = asiento_de(client, empresa, hechos['manual'])   # se sigue consultando
        assert js(f'L.puedeReversar({json.dumps(datos["funciones"])}, {json.dumps(manual)})') is False


@con_node
class TestReversoConP6:
    """Lo que arma la ficha contra la ruta de P6 (`POST diario/<id>/reversar/`). Se omiten sin P6 unido."""

    @pytest.fixture(autouse=True)
    def _p6(self):
        exigir_p6()

    def test_lo_que_arma_la_pantalla_lo_acepta_la_ruta_y_repetirlo_no_duplica(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        cuerpo = js("L.datosDelReverso({motivo: 'Cuenta equivocada', fecha: ''})")
        assert cuerpo == {'motivo': 'Cuenta equivocada'}
        ruta = js(f"L.ruta('reversar', {hechos['manual'].pk})")
        primera = enviar(client, empresa, ruta, {**cuerpo, 'clave': 'u3-reverso-0001'})
        assert primera.status_code == 201 and js(f'{clasificada(primera)}.tipo') == 'ok'
        reverso = primera.json()['reverso']
        assert reverso['tipo'] == 'reverso' and reverso['reversa_de']['id'] == hechos['manual'].pk
        otra_vez = enviar(client, empresa, ruta, {**cuerpo, 'clave': 'u3-reverso-0001'})   # la misma clave: repetido
        assert otra_vez.status_code == 200 and otra_vez.json()['repetido'] is True
        ahora = asiento_de(client, empresa, hechos['manual'])
        assert ahora['estado'] == 'reversado' and ahora['reversado_por']['id'] == reverso['id']
        assert js(f'L.reversable({json.dumps(ahora)})') is False
        with company_context(empresa):
            assert Asiento.objects.filter(reversa_de_id=hechos['manual'].pk).count() == 1

    def test_lo_que_la_regla_no_admite_la_ruta_lo_rechaza_y_va_a_la_caja_de_mensajes(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        for clave, codigo in (('apertura', 'no_reversable'), ('cobro', 'no_reversable'), ('reverso', 'no_reversable'),
                              ('reversado', 'ya_reversado')):
            asiento = asiento_de(client, empresa, hechos[clave])
            assert js(f'L.reversable({json.dumps(asiento)})') is False, clave
            r = enviar(client, empresa, f'diario/{hechos[clave].pk}/reversar/',
                       {'motivo': 'Prueba de la regla', 'clave': f'u3-regla-{clave}'})
            assert (r.status_code, r.json()['codigo']) == (409, codigo), clave
            assert js(f'L.erroresDelReverso({clasificada(r)})') is None, clave
        r = enviar(client, empresa, f'diario/{hechos["ajuste"].pk}/reversar/', {'motivo': 'Ajuste mal hecho', 'clave': 'u3-ajuste-1'})
        assert r.status_code == 201

    def test_sin_motivo_o_con_una_fecha_anterior_el_error_va_a_su_campo(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        ruta = f'diario/{hechos["manual"].pk}/reversar/'
        sin_motivo = enviar(client, empresa, ruta, {**js("L.datosDelReverso({motivo: '', fecha: ''})"), 'clave': 'u3-campo-1'})
        assert sin_motivo.status_code == 400
        assert list(js(f'L.erroresDelReverso({clasificada(sin_motivo)})')) == ['motivo']
        anterior = enviar(client, empresa, ruta, {'motivo': 'Fecha imposible', 'fecha': '2026-01-01', 'clave': 'u3-campo-2'})
        assert anterior.status_code == 400
        assert list(js(f'L.erroresDelReverso({clasificada(anterior)})')) == ['fecha']
        assert asiento_de(client, empresa, hechos['manual'])['estado'] == 'vigente'   # nada se escribió

    def test_consulta_no_reversa(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa, ROLE_READONLY)
        r = enviar(client, empresa, f'diario/{hechos["manual"].pk}/reversar/', {'motivo': 'No debería', 'clave': 'u3-consulta-1'})
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'


# ---------------------------------------------------------------- el inicio: pasos y enlaces contra GET inicio/

@con_node
class TestInicio:

    def test_los_pasos_siguen_a_la_apertura_en_cada_etapa(self, client, empresa):
        entrar(client, empresa)

        def siguiente():
            datos = leer(client, empresa, 'inicio/').json()
            return [p['codigo'] for p in js(f'L.pasos({json.dumps(datos)})') if p['estado'] == 'siguiente']

        assert siguiente() == ['plan_cuentas']
        plan = ac.plan_minimo(empresa)
        assert siguiente() == ['inicio']
        cartera = ac.apertura_con_cartera(empresa, plan, confirmada=False)
        assert siguiente() == ['confirmar']
        ac.confirmar(empresa, cartera['apertura'])
        pasos = {p['codigo']: p for p in js(f"L.pasos({json.dumps(leer(client, empresa, 'inicio/').json())})")}
        assert [c for c, p in pasos.items() if p['estado'] == 'hecho'] == ['plan_cuentas', 'inicio', 'saldos', 'confirmar',
                                                                           'libro']

    def test_sin_saldos_el_inicio_no_dice_que_la_confirmacion_registro_el_asiento_inicial(self, client, empresa):
        """Una empresa que empieza sin saldos (inicio de actividades) confirma su apertura sin asiento inicial
        (apertura.confirmar, paso 6). GET inicio/ no lo distingue de una con saldos: el paso del libro sale hecho, pero no
        afirma que hubo asiento ni saldos cargados, y su enlace al diario del corte no promete un asiento."""
        ac.plan_minimo(empresa)
        apertura = ac.apertura_en_revision(empresa, [], fuente='inicio_actividades', sin_saldos=True,
                                           fuente_detalle='Inicio de actividades (ficticio)')
        apertura, _ = ac.confirmar(empresa, apertura)
        with company_context(empresa):
            assert apertura.estado == 'confirmada' and apertura.sin_saldos and apertura.asiento_id is None
            assert not Asiento.objects.exists()
        entrar(client, empresa)
        pasos = {p['codigo']: p for p in js(f"L.pasos({json.dumps(leer(client, empresa, 'inicio/').json())})")}
        assert pasos['libro']['estado'] == 'hecho' and pasos['confirmar']['estado'] == 'hecho'
        for codigo in ('libro', 'confirmar', 'saldos'):
            assert 'registró el asiento inicial' not in pasos[codigo]['texto'], codigo
            assert 'saldos al corte cargados' not in pasos[codigo]['texto'].lower(), codigo
        enlace = pasos['libro']['enlaces'][0]
        assert enlace['texto'] == 'Diario del corte' and 'asiento inicial' not in enlace['texto'].lower()

    def test_el_enlace_del_asiento_inicial_lleva_al_diario_del_corte_con_solo_la_apertura(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        pasos = js(f"L.pasos({json.dumps(leer(client, empresa, 'inicio/').json())})")
        enlace = next(p for p in pasos if p['codigo'] == 'libro')['enlaces'][0]
        assert enlace['codigo'] == 'diario' and enlace['consulta'] == {'tipo': 'apertura', 'desde': '2025-12-31',
                                                                       'hasta': '2025-12-31'}
        consulta = js(f"L.consultaDelDiario(L.consultaDesde({json.dumps(url('diario', enlace['consulta']).split('?')[1])}), {{}}, 1)")
        diario = leer(client, empresa, 'diario/', **consulta).json()
        assert [a['id'] for a in diario['asientos']] == [hechos['apertura'].pk]

    @pytest.mark.parametrize('rol', [ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_READONLY])
    def test_cada_enlace_de_los_pasos_y_de_los_avisos_abre_para_ese_rol(self, client, empresa, rol, monkeypatch):
        from core.contabilidad import vistas_asientos
        monkeypatch.setattr(vistas_asientos, 'CONSTRUIDO', ('asientos_manuales',), raising=False)
        plan = ac.plan_minimo(empresa)
        ac.apertura_con_cartera(empresa, plan, confirmada=False)
        entrar(client, empresa, rol)
        for etapa in ('en_revision', 'confirmada'):
            if etapa == 'confirmada':
                with company_context(empresa):
                    from core.contabilidad.models import Apertura
                    apertura = Apertura.objects.get(estado='en_revision')
                ac.confirmar(empresa, apertura)
            datos = leer(client, empresa, 'inicio/').json()
            enlaces = [e for p in js(f'L.pasos({json.dumps(datos)})') for e in p['enlaces']]
            assert enlaces, etapa
            for e in enlaces:
                assert client.get(url(e['codigo'], e['consulta'])).status_code == 200, (rol, etapa, e)
            for aviso in js(f"L.avisos({json.dumps(datos['acceso'])})"):
                if aviso['url']:
                    assert client.get(aviso['url']).status_code == 200, aviso
            if rol == ROLE_READONLY:
                assert not [e for e in enlaces if e['codigo'] in ('cuentas_importar', 'asiento_nuevo')]

    def test_vendedor_no_abre_el_inicio(self, client, empresa):
        entrar(client, empresa, ROLE_SELLER)
        assert client.get(INICIO).status_code == 302
        r = leer(client, empresa, 'inicio/')
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'


# ---------------------------------------------------------------- el diario: la consulta de la pantalla contra la API

@con_node
class TestDiario:

    def test_la_consulta_de_la_url_llega_a_la_api_sin_la_empresa_de_la_url(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        consulta = js("L.consultaDelDiario(L.consultaDesde('?tipo=manual&desde=2026-01-01&hasta=2026-01-31&empresa=999'), {}, 1)")
        assert 'empresa' not in consulta
        diario = leer(client, empresa, 'diario/', **consulta).json()
        assert {a['tipo'] for a in diario['asientos']} == {'manual'}
        assert {a['id'] for a in diario['asientos']} == {hechos['manual'].pk, hechos['reversado'].pk}
        assert diario['paginacion']['por_pagina'] == js('L.POR_PAGINA')

    def test_el_filtro_de_cuenta_y_el_de_origen(self, client, empresa):
        hechos = libro(empresa)
        entrar(client, empresa)
        capital = hechos['plan']['capital'].pk
        diario = leer(client, empresa, 'diario/', **js(f"L.consultaDelDiario({{desde: '2025-12-01', hasta: '2026-01-31', "
                                                        f"cuenta: '{capital}'}}, {{}}, 1)")).json()
        assert [a['id'] for a in diario['asientos']] == [hechos['apertura'].pk, hechos['manual'].pk]
        origen = js(f"L.consultaDesde('?origen_tipo=aplicacion_auxiliar&origen_id={hechos['cobro'].origen_id}')")
        diario = leer(client, empresa, 'diario/', **js(f"L.consultaDelDiario({{desde: '2026-01-01', hasta: '2026-01-31'}}, "
                                                        f"{json.dumps(origen)}, 1)")).json()
        assert [a['id'] for a in diario['asientos']] == [hechos['cobro'].pk]

    def test_los_errores_de_los_filtros_van_a_sus_campos(self, client, empresa):
        entrar(client, empresa)
        r = leer(client, empresa, 'diario/', **js("L.consultaDelDiario({desde: '2026-02-01', hasta: '2026-01-31', tipo: 'x'}, {}, 1)"))
        assert r.status_code == 400 and js(f'{clasificada(r)}.tipo') == 'validacion'
        assert set(r.json()['errores']) == {'hasta', 'tipo'}

    def test_provisional_con_sus_causas_y_donde_se_resuelven(self, client, empresa):
        """Sin inicio contable el diario llega vacío y provisional: la causa lleva a la apertura. Con la apertura confirmada,
        un rango posterior al corte sigue provisional (`motor_pendiente`, sin página) y un borrador del mes lleva a los
        borradores solo si el rol ve los asientos manuales."""
        entrar(client, empresa)
        diario = leer(client, empresa, 'diario/').json()
        funciones = datos_de(client.get(DIARIO))['funciones']
        assert diario['asientos'] == [] and diario['provisional'] is True
        causas = {c['codigo']: c['pagina'] for c in js(f'L.causas({json.dumps(diario)}, {json.dumps(funciones)})')}
        assert causas['inicio_sin_configurar'] == 'apertura' and causas['motor_pendiente'] is None
        assert client.get(url('apertura')).status_code == 200
        plan = ac.plan_minimo(empresa)
        ac.apertura_confirmada(empresa, plan)
        ac.asiento_manual(empresa, [(plan['bancos'], '5.00', 0), (plan['capital'], 0, '5.00')], fecha=date(2026, 1, 5))
        diario = leer(client, empresa, 'diario/', desde='2026-01-01', hasta='2026-01-31').json()
        sin_p6 = {c['codigo']: c['pagina'] for c in js(f'L.causas({json.dumps(diario)}, {json.dumps(funciones)})')}
        assert 'inicio_sin_configurar' not in sin_p6 and sin_p6['pendientes_de_confirmar'] is None
        con_p6 = {**funciones, 'asientos_manuales': {**funciones['asientos_manuales'], 'acciones': {'ver': True}}}
        con = {c['codigo']: c['pagina'] for c in js(f'L.causas({json.dumps(diario)}, {json.dumps(con_p6)})')}
        assert con['pendientes_de_confirmar'] == 'asientos' and con['motor_pendiente'] is None

    def test_la_ficha_del_asiento_inexistente_es_no_existe(self, client, empresa):
        entrar(client, empresa)
        assert client.get(url('asiento', id=999999)).status_code == 200   # la página abre; la API dice que no existe
        r = leer(client, empresa, 'diario/999999/')
        assert r.status_code == 404 and js(f'{clasificada(r)}.tipo') == 'no_existe'


# ---------------------------------------------------------------- dos empresas y cambio de empresa

@con_node
class TestDosEmpresas:

    def test_cada_empresa_ve_solo_su_libro_y_su_etapa(self, client, empresa, empresa_b):
        """La pantalla de B no trae nada del libro de A, ni con el id de un asiento de A (404, «no existe»), y su inicio
        sigue en el primer paso aunque A ya confirmó (con PostgreSQL, la seguridad por filas)."""
        hechos = libro(empresa)
        entrar(client, empresa_b)
        diario = leer(client, empresa_b, 'diario/', desde='2025-01-01', hasta='2026-12-31').json()
        assert diario['asientos'] == [] and diario['totales']['asientos'] == 0
        r = leer(client, empresa_b, f'diario/{hechos["manual"].pk}/')
        assert (r.status_code, r.json()['codigo']) == (404, 'no_existe') and js(f'{clasificada(r)}.tipo') == 'no_existe'
        inicio = leer(client, empresa_b, 'inicio/').json()
        assert inicio['empresa']['id'] == empresa_b.pk and inicio['etapas']['apertura']['estado'] == 'sin_configurar'
        assert [p['codigo'] for p in js(f'L.pasos({json.dumps(inicio)})') if p['estado'] == 'siguiente'] == ['plan_cuentas']

    def test_la_pestana_de_la_empresa_anterior_recibe_409_y_no_cambia_nada(self, client, empresa, empresa_b):
        hechos = libro(empresa)
        usuario = entrar(client, empresa)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        for ruta in ('inicio/', 'diario/', f'diario/{hechos["manual"].pk}/', 'integridad/'):
            r = leer(client, empresa, ruta)   # la pestaña de A, con la empresa activa ya en B
            assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada'), ruta
            assert js(f'(r => [r.tipo, r.recargar])({clasificada(r)})') == ['empresa', True]
        if reverso_publicado():
            r = enviar(client, empresa, f'diario/{hechos["manual"].pk}/reversar/', {'motivo': 'Otra pestaña', 'clave': 'u3-pestana-1'})
            assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada')
            assert js(f'L.erroresDelReverso({clasificada(r)})') is None
        with company_context(empresa):
            assert Asiento.objects.get(pk=hechos['manual'].pk).reversado_por_id is None
