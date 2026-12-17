"""Pantalla «Documentos anteriores al corte» y cobertura por mes (paquete U6): /contabilidad/apertura/historico/.

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de esta:

- los formularios llevan los nombres que lee su API (y ninguno más), sus opciones son las del servidor y las rutas del
  guion (historico.js, `RUTAS`) son las suyas; las de los documentos (P11), las reservadas a vistas_historico;
- los nombres de ámbitos, estados, fuentes, hechos, destinos y clasificaciones y los textos de lo que contradice declarar
  un mes conciliado son los del servidor (cobertura.TEXTOS_PERIODO, reportes.CAUSAS, modelos_apertura);
- cobertura por mes (P3) contra la ruta: lo que la pantalla anuncia que impide conciliar es lo que la ruta rechaza; lo que
  arma el formulario lo acepta; los errores van a sus campos; un 409 `version` trae el mes como quedó; un mes conciliado es
  de solo lectura para quien no tiene `change_confirmacion_apertura`; Consulta y el plan vencido solo leen;
- guarda de la importación (P7) contra la ruta: lo que arma el formulario, la versión, el motivo y quién la ve;
- documentos anteriores al corte (P11): sin P11 unido la función llega `modulo_pendiente` y no se pide la lista; sin plan
  Ilimitado o Multiempresa, `sin_licencia` (y la API, 403 `licencia`): un estado de la sección, no un error. Con la ruta de
  P11 unida, lo que arma la pantalla lo acepta la ruta (sin P11 esas pruebas se omiten: se comprueban al unir);
- dos empresas y cambio de empresa: 409 `empresa_cambiada` y nada escrito (en PostgreSQL, con la seguridad por filas:
  `pytest_pg.sh … tests/test_pagina_historico.py`);
- la hoja propia, toda bajo la raíz de la página.

Cómo se ve y se usa de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada, licencia) lo comprueba el
guion de navegador de contable/entrega-recorrido/registros-u6/. Datos ficticios."""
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

from core.contabilidad import capacidades, cobertura, reportes
from core.contabilidad.modelos_apertura import AMBITOS, DESTINOS, ESTADOS_COBERTURA
from core.contabilidad.models import CoberturaPeriodo, InicioContable
from core.suscripciones.models import SubscriptionPeriod
from core.suscripciones.reglas import URL_SUSCRIPCION
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, AuditLog, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
GUION, CLIENTE = RAIZ / 'static/contabilidad/js/historico.js', RAIZ / 'static/contabilidad/js/api.js'
PLANTILLA = RAIZ / 'core/contabilidad/templates/contabilidad/historico.html'
HOJA = RAIZ / 'static/contabilidad/css/historico.css'
HISTORICO, API = '/contabilidad/apertura/historico/', '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)
FEBRERO = '2026-02'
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
    usuario = helpers.crear_usuario(f'u6.{empresa.pk}.{str(rol).lower()}.{next(_claves)}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def entrar_sin_confirmar(client, empresa):
    """Un usuario ficticio que prepara la apertura (ver y añadir) pero no la confirma (no concilia ni cambia la guarda)."""
    grupo = helpers.crear_grupo(f'PREPARA SIN CONFIRMAR U6 {next(_claves)} (ficticio)', ['view_apertura', 'add_apertura'])
    usuario = helpers.crear_usuario(f'u6.{empresa.pk}.prepara.{next(_claves)}', empresa, grupo)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def pagina(client, url=HISTORICO):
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
    """Evalúa `expresion` en Node con `H` = historico.js (su lógica, sin pantalla), `A` = api.js (el cliente común) y
    `F` = su formato, y devuelve su JSON."""
    guion = (f'const H = require({json.dumps(str(GUION))}); const A = require({json.dumps(str(CLIENTE))});'
             f'const F = A.formato; process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(salida.stdout)


def clasificada(respuesta):
    """La respuesta HTTP de la API como la ve la pantalla: `FpContable.clasificar` (api.js) con su estado y su JSON."""
    datos = respuesta.json() if 'json' in respuesta['Content-Type'] else None
    return f'A.clasificar({json.dumps({"estado": respuesta.status_code, "datos": datos})})'


def codigo_sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


def rutas_del_guion():
    bloque = re.search(r'const RUTAS = \{(.*?)\};', GUION.read_text(encoding='utf-8'), re.S).group(1)
    return dict(re.findall(r"(\w+): '([^']+)'", bloque))


def p11_publicado():
    """La lista de P11 (`contabilidad_historico`) está en el árbol: sin P11 unido, no."""
    try:
        reverse('contabilidad_historico')
    except NoReverseMatch:
        return False
    return True


def exigir_p11():
    if not p11_publicado():
        pytest.skip('sin las rutas de los documentos anteriores al corte de P11 (rec/p11-historico): se comprueban al unir')


def historico_en_construccion(monkeypatch, construido):
    """La función `historico` como la deja P11 (`CONSTRUIDO`), encendida o apagada solo para esta prueba."""
    from core.contabilidad import vistas_historico
    monkeypatch.setattr(vistas_historico, 'CONSTRUIDO', ('historico',) if construido else (), raising=False)


def cobertura_de(client, empresa, anio=2026):
    r = leer(client, empresa, 'apertura/cobertura/', anio=anio)
    assert r.status_code == 200, r.content
    return r.json()


def declaracion(datos, mes, ambito):
    return next(p for p in datos['periodos'] if p['mes'] == mes)['ambitos'][ambito]


def formulario(declarado, mes, ambito, **cambios):
    """Lo que el formulario del panel envía: los valores con que abre (`detalleDelMes`) con lo que se cambió."""
    valores = js(f"H.detalleDelMes({json.dumps(declarado)}, {json.dumps(ambito)}, {json.dumps(mes)}, "
                 f"{{declarar: true, conciliar: true}}, F).valores")
    return js(f'H.datosDeLaDeclaracion({json.dumps({**valores, **cambios})})')


def campos_de_la_declaracion(client):
    return set(por_nombre(formularios_de(pagina(client))['data-fp-declarar']))


def vencer(empresa):
    SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))


@pytest.fixture
def apertura(empresa):
    """La apertura didáctica de C6-A §4 confirmada al 31/12/2025, con sus dos facturas de clientes; en febrero de 2026,
    un cobro de 100 sobre la primera, sin contabilizar (`aplicaciones_sin_contabilizar`)."""
    plan = ac.plan_minimo(empresa)
    cartera = ac.apertura_con_cartera(empresa, plan)
    ac.aplicacion(empresa, cartera['facturas'][0], '100.00', fecha=date(2026, 2, 10), contrapartida=plan['bancos'])
    return {'plan': plan, **cartera}


# ---------------------------------------------------------------- la plantilla y el guion

class TestPlantilla:

    def test_carga_su_guion_y_su_hoja_y_conserva_el_contenedor(self, client, empresa):
        entrar(client, empresa)
        html = pagina(client)
        assert html.index('contabilidad/js/api.js') < html.index('contabilidad/js/historico.js')
        assert re.search(r'<script src="[^"]*historico\.js" defer>', html)
        assert 'contabilidad/css/historico.css' in html and 'id="fpHistorico"' in html
        assert 'data-fp-esqueleto' not in html
        assert finders.find('contabilidad/css/historico.css')

    @pytest.mark.parametrize('construido, plan, estado', [(False, 'ilimitado', 'modulo_pendiente'),
                                                         (True, 'plan-1000', 'sin_licencia')])
    def test_el_estado_de_los_documentos_va_en_su_seccion(self, client, monkeypatch, construido, plan, estado):
        """Sin P11 (o sin plan Ilimitado) lo que falta se dice en la sección de los documentos, no arriba: la guarda y la
        cobertura por mes son de la apertura y la página las ofrece igual. Lo pinta el servidor (sin JavaScript se lee)."""
        historico_en_construccion(monkeypatch, construido)
        empresa = helpers.crear_empresa('DEMOSTRACIÓN U6', plan=plan)
        entrar(client, empresa)
        respuesta = client.get(HISTORICO)
        html = respuesta.content.decode()
        funcion = datos_de(respuesta)['funciones']['historico']
        assert funcion['estado'] == estado
        marca = f'data-fp-acceso="{estado}"'
        assert html.count(marca) == 1 and html.index('id="fpHistorico"') < html.index(marca)
        assert html.index('id="fpHistoricoDocumentosTitulo"') < html.index(marca) < html.index('data-fp-cobertura-seccion')
        texto = (capacidades.funcion_de('historico').que_falta if estado == 'modulo_pendiente'
                 else capacidades.TEXTO_SOLO_ILIMITADO)
        assert funcion['texto'] == texto and texto in html
        assert 'data-fp-anio' in html and 'data-fp-declarar' in html   # la cobertura por mes sigue

    def test_los_campos_de_la_cobertura_son_los_de_la_api(self, client, empresa):
        entrar(client, empresa)
        formularios = formularios_de(pagina(client))
        declarar = por_nombre(formularios['data-fp-declarar'])
        assert set(declarar) == {'mes', 'ambito', 'version', 'estado', 'fuente_tipo', 'fuente', 'causas'}
        assert {c: declarar[c]['atributos']['type'] for c in ('mes', 'ambito', 'version')} == dict.fromkeys(
            ('mes', 'ambito', 'version'), 'hidden')
        assert [tuple(o) for o in declarar['estado']['opciones']] == list(ESTADOS_COBERTURA)
        assert [o[0] for o in declarar['estado']['opciones']] == list(cobertura.ESTADOS_DECLARABLES)
        assert [o[0] for o in declarar['fuente_tipo']['opciones']] == [''] + list(cobertura.FUENTES_TIPO)
        assert declarar['fuente']['atributos']['maxlength'] == str(cobertura.FUENTE_MAX)
        assert declarar['causas']['etiqueta'] == 'textarea'
        assert set(por_nombre(formularios['data-fp-anio'])) == {'anio'}
        # lo que la API rechaza de esos campos vuelve a uno de ellos (las causas, al de las causas)
        ac.inicio_directo(empresa)
        r = enviar(client, empresa, 'apertura/cobertura/', {'mes': 'x', 'ambito': 'otro', 'estado': 'nada'})
        assert r.status_code == 400 and set(r.json()['errores']) == {'mes', 'ambito', 'estado'}
        r = enviar(client, empresa, 'apertura/cobertura/', {'mes': FEBRERO, 'ambito': 'cartera', 'estado': 'parcial',
                                                            'fuente_tipo': 'x', 'fuente': 'f' * 201, 'causas': ['', 'c' * 201]})
        assert r.status_code == 400 and set(r.json()['errores']) == {'fuente_tipo', 'fuente', 'causas.0', 'causas.1', 'version'}
        assert set(js(f'H.erroresDelFormulario({json.dumps(r.json()["errores"])})')) <= set(declarar)

    def test_los_campos_de_la_guarda_y_de_los_documentos(self, client, empresa):
        entrar(client, empresa)
        formularios = formularios_de(pagina(client))
        assert set(por_nombre(formularios['data-fp-guarda'])) == {'activa', 'motivo'}
        assert por_nombre(formularios['data-fp-guarda'])['activa']['atributos']['type'] == 'checkbox'
        filtro = por_nombre(formularios['data-fp-filtro-documentos'])
        assert set(filtro) == {'estado'} and [o[0] for o in filtro['estado']['opciones']] == js('H.FILTROS')
        assert js('H.FILTROS') == ['pendiente', 'destinado', 'todos']   # GET apertura/historico/?estado= (Parte F)
        # el destino (radios) y los candidatos (opciones) los pone el guion con lo que trae cada documento
        destino = por_nombre(formularios['data-fp-destino'])
        assert set(destino) == {'auxiliar_id', 'confirmar_coincidencia', 'nota'}
        assert destino['nota']['atributos']['maxlength'] == '300'
        assert "name: 'destino'" in codigo_sin_comentarios(GUION)
        anular = por_nombre(formularios['data-fp-anular'])
        assert set(anular) == {'motivo'} and anular['motivo']['atributos']['maxlength'] == '300'

    def test_las_rutas_del_guion_son_las_del_servidor(self):
        """Las de la cobertura (P3) y la guarda (P7), publicadas; las de los documentos, las reservadas a vistas_historico
        (P11) y, si ya está unido, las que publica."""
        from tests.test_andamiaje_recorrido import PREFIJOS
        rutas = rutas_del_guion()
        assert set(rutas) == {'cobertura', 'guarda', 'historico', 'destino', 'anular'}
        assert resolve(API + rutas['cobertura']).url_name == 'contabilidad_apertura_cobertura'
        assert resolve(API + rutas['guarda']).url_name == 'contabilidad_apertura_guarda_importacion'
        de_p11 = {'historico': 'contabilidad_historico', 'destino': 'contabilidad_historico_destino',
                  'anular': 'contabilidad_historico_vinculo_anular'}
        for nombre in de_p11:
            assert any(('api/' + rutas[nombre]).startswith(p) for p in PREFIJOS['vistas_historico']), nombre
        # los caminos del reparto de rutas (puntos-de-extension.md §2), con el parámetro donde lo pone P11
        assert [rutas[n].replace('{id}', '<n>') for n in de_p11] == [
            'apertura/historico/', 'apertura/historico/<n>/destino/', 'apertura/historico/vinculos/<n>/anular/']
        if p11_publicado():
            for nombre, nombre_de_ruta in de_p11.items():
                assert resolve(API + rutas[nombre].replace('{id}', '1')).url_name == nombre_de_ruta, nombre

    def test_la_pantalla_pide_las_rutas_por_su_nombre(self):
        """Ninguna ruta de la API escrita a mano fuera de RUTAS; los envíos de la cobertura y de la guarda sin clave (la
        versión hace de guarda); el destino y la anulación, con la suya; el doble clic no manda dos."""
        codigo = codigo_sin_comentarios(GUION)
        sin_rutas = codigo.replace(re.search(r'const RUTAS = \{.*?\};', codigo, re.S).group(0), '')
        assert not re.search(r"'apertura/", sin_rutas)
        assert "fp.leer(ruta('cobertura')" in codigo and "fp.leer(ruta('historico')" in codigo
        assert "fp.enviar(ruta('cobertura'), datosDeLaDeclaracion(valores))" in codigo
        assert "fp.enviar(ruta('guarda'), datosDeLaGuarda(estado.configuracion, valores))" in codigo
        assert "fp.enviar(ruta('destino', d.id), datosDelDestino(valores, d), {clavero: claveroDestino})" in codigo
        assert "{clavero: claveroAnular}" in codigo
        for formulario_ in ('formDeclarar', 'formGuarda', 'formDestino', 'formAnular'):
            assert f'fp.ocupado({formulario_}' in codigo, formulario_

    @con_node
    def test_nombres_y_textos_son_los_del_servidor(self):
        from core.importacion.models import DocumentoImportado
        assert js('H.AMBITOS') == [list(a) for a in AMBITOS]
        assert js('H.DECLARABLES') == list(cobertura.ESTADOS_DECLARABLES)
        assert [js('H.ESTADOS')[e] for e, _ in ESTADOS_COBERTURA] == [n for _, n in ESTADOS_COBERTURA]
        assert [f[0] for f in js('H.FUENTES')] == list(cobertura.FUENTES_TIPO)
        assert js('H.DE_ASIENTOS') == list(cobertura.DE_ASIENTOS)
        assert [h[0] for h in js('H.HECHOS')] == list(cobertura.HECHOS_ORDEN)
        assert js('H.DESTINOS') == [list(d) for d in DESTINOS]
        assert js('H.CLASIFICACIONES') == dict(DocumentoImportado.CLASIFICACION)
        from django.contrib.auth.models import Permission
        assert set(js('H.PERMISOS')) <= set(Permission.objects.values_list('codename', flat=True))
        assert js('H.URL_SUSCRIPCION') == URL_SUSCRIPCION
        # lo que contradice conciliar: los textos de cobertura.TEXTOS_PERIODO con su cantidad, y el del registro
        de_hechos = list(cobertura.CONTRADICEN)
        assert set(js('H.CONTRADICEN')) == set(de_hechos) | {'asientos', 'motor_pendiente'}
        for codigo in de_hechos:
            assert js(f"H.textoDeContradiccion('{codigo}', {{{codigo}: 3}})") == cobertura.TEXTOS_PERIODO[codigo].format(n=3)
        assert js("H.textoDeContradiccion('asientos', {asientos: 0})") == cobertura.TEXTOS_PERIODO['asientos']
        assert js("H.textoDeContradiccion('motor_pendiente', {})") == reportes.CAUSAS['motor_pendiente'].texto
        assert 'otro_codigo' in js("H.textoDeContradiccion('otro_codigo', {})")   # uno nuevo no se calla


class TestHoja:

    def test_todo_bajo_la_raiz_de_su_pagina(self):
        sin_comentarios = re.sub(r'/\*.*?\*/', '', HOJA.read_text(encoding='utf-8'), flags=re.S)
        selectores = [s for s in re.findall(r'([^{}]+)\{', sin_comentarios) if not s.strip().startswith('@')]
        assert selectores
        for selector in selectores:
            for parte in selector.split(','):
                assert parte.strip().startswith('.fp-historico '), parte


# ---------------------------------------------------------------- cobertura por mes contra la ruta de P3

@con_node
class TestCobertura:

    def test_sin_inicio_no_hay_meses_y_la_pantalla_lleva_a_la_apertura(self, client, empresa):
        entrar(client, empresa)
        datos = leer(client, empresa, 'apertura/cobertura/').json()
        assert datos['configuracion'] is None and datos['periodos'] == []
        assert datos['capacidades'] == {'declarar': False, 'conciliar': False}
        assert js(f"H.resumenDelInicio({json.dumps(datos['configuracion'])}, F)") == []
        assert js(f"H.filasDeMeses({json.dumps(datos['periodos'])}, {json.dumps(datos['capacidades'])}, F)") == []
        assert js(f"H.textoSinCobertura({json.dumps(datos)}, F)") == ''
        assert client.get(datos_de(client.get(HISTORICO))['paginas']['apertura']).status_code == 200
        # sin inicio no hay formulario de la guarda (ni con el permiso de confirmar y el plan de cuentas hecho)
        ac.plan_minimo(empresa)
        funciones = datos_de(client.get(HISTORICO))['funciones']
        assert funciones['apertura']['acciones']['confirmar'] is True
        assert js(f"H.puedeCambiarLaGuarda({json.dumps(funciones)}, null)") is False

    def test_la_tabla_trae_cada_mes_y_ambito_desde_el_primero_de_la_contabilidad(self, client, empresa, apertura):
        entrar(client, empresa)
        datos = cobertura_de(client, empresa)
        filas = js(f"H.filasDeMeses({json.dumps(datos['periodos'])}, {json.dumps(datos['capacidades'])}, F)")
        assert [f['mes'] for f in filas] == [p['mes'] for p in datos['periodos']]
        assert filas[0]['mes'] == '2026-01' and filas[0]['nombre'] == 'enero de 2026'
        assert [c['ambito'] for c in filas[0]['celdas']] == [a for a, _ in AMBITOS]
        assert {(c['estado'], c['etiqueta'], c['accion'], c['editable']) for f in filas for c in f['celdas']} == {
            ('sin_cobertura', 'Sin cobertura', 'Declarar', True)}
        assert js(f"H.textoSinCobertura({json.dumps(datos)}, F)") == 'Ningún mes del año tiene una declaración: todos están sin cobertura.'
        resumen = dict(js(f"H.resumenDelInicio({json.dumps(datos['configuracion'])}, F)"))
        assert resumen['Fecha de corte'] == '31/12/2025' and resumen['La contabilidad empieza'] == '01/01/2026'
        assert resumen['Guarda de la importación'] == 'Apagada'
        ambitos = js(f"H.ambitosDeLaApertura({json.dumps(datos['ambitos'])})")
        assert [a['codigo'] for a in ambitos] == list(datos['ambitos'])   # todos los de la apertura, en su orden
        assert ambitos[0]['causas'] == datos['ambitos']['contabilidad']['causas']
        # los hechos de febrero: el cobro sin contabilizar; los que nadie registró todavía, «sin dato» (nunca cero)
        hechos = {h['codigo']: h['valor'] for h in js(f"H.hechosDelMes({json.dumps(declaracion(datos, FEBRERO, 'cartera')['hechos'])})")}
        assert hechos['aplicaciones_sin_contabilizar'] == '1' and hechos['asientos_importados'] == 'sin dato'

    @pytest.mark.parametrize('ambito, fuente_tipo', [('cartera', 'aplicacion'), ('contabilidad', 'asientos_manuales'),
                                                     ('inventario', 'asientos_manuales'), ('bancos', 'documentos_importados')])
    def test_lo_que_la_pantalla_dice_que_impide_conciliar_es_lo_que_la_ruta_rechaza(self, client, empresa, apertura,
                                                                                     ambito, fuente_tipo):
        """Con la fuente elegida en el formulario (también una de asientos en un mes sin asientos), lo que el panel anuncia
        es, en el mismo orden y con los mismos textos, lo que responde el 409 `periodo_con_pendientes`; y si no anuncia
        nada, la ruta lo concilia."""
        entrar(client, empresa)
        declarado = declaracion(cobertura_de(client, empresa), FEBRERO, ambito)
        anunciado = js(f"H.contradiccionesPara({json.dumps(declarado)}, {json.dumps(fuente_tipo)})")
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, ambito, estado='conciliada',
                                                                      fuente_tipo=fuente_tipo))
        if not anunciado:
            assert r.status_code == 200 and r.json()['declaracion']['estado'] == 'conciliada', r.content
            return
        assert r.status_code == 409 and r.json()['codigo'] == 'periodo_con_pendientes', r.content
        assert [c['codigo'] for c in anunciado] == r.json()['contradicen']
        rechazo = js(f'H.rechazoDeLaDeclaracion({clasificada(r)})')
        assert rechazo['detalle'] == [c['texto'] for c in anunciado] and rechazo['errores'] == {}
        assert rechazo['texto'] == r.json()['error']
        with company_context(empresa):
            assert not CoberturaPeriodo.objects.exists()
        esperado = {('cartera', 'aplicacion'): ['aplicaciones_sin_contabilizar'],
                    ('contabilidad', 'asientos_manuales'): ['aplicaciones_sin_contabilizar', 'asientos', 'motor_pendiente'],
                    ('inventario', 'asientos_manuales'): ['asientos']}
        assert [c['codigo'] for c in anunciado] == esperado[(ambito, fuente_tipo)]

    def test_declarar_con_lo_que_arma_el_formulario(self, client, empresa, apertura):
        entrar(client, empresa)
        datos = cobertura_de(client, empresa)
        declarado = declaracion(datos, FEBRERO, 'cartera')
        cuerpo = formulario(declarado, FEBRERO, 'cartera', estado='parcial', fuente_tipo='aplicacion',
                            fuente='Cobros de la aplicación (ficticio)', causas='Falta el cobro de una factura\n\n   \n  Otra causa  ')
        assert cuerpo == {'version': 0, 'mes': FEBRERO, 'ambito': 'cartera', 'estado': 'parcial', 'fuente_tipo': 'aplicacion',
                          'fuente': 'Cobros de la aplicación (ficticio)',
                          'causas': ['Falta el cobro de una factura', 'Otra causa']}
        r = enviar(client, empresa, 'apertura/cobertura/', cuerpo)
        assert r.status_code == 200 and js(f'{clasificada(r)}.tipo') == 'ok', r.content
        nueva = js(f"H.conMes({json.dumps(datos)}, {json.dumps(r.json()['periodo'])})")
        assert FEBRERO not in nueva['sin_cobertura'] and len(nueva['sin_cobertura']) == len(datos['sin_cobertura']) - 1
        assert nueva == cobertura_de(client, empresa)   # lo que pinta la pantalla después es lo que diría otra lectura
        celda = js(f"H.celda({json.dumps(declaracion(nueva, FEBRERO, 'cartera'))}, {json.dumps(nueva['capacidades'])})")
        assert (celda['estado'], celda['etiqueta'], celda['fuente'], celda['accion']) == ('parcial', 'Parcial', 'La aplicación', 'Cambiar')
        detalle = js(f"H.detalleDelMes({json.dumps(declaracion(nueva, FEBRERO, 'cartera'))}, 'cartera', '{FEBRERO}', "
                     f"{json.dumps(nueva['capacidades'])}, F)")
        assert detalle['titulo'] == 'Cartera · febrero de 2026'
        assert detalle['valores'] == {'mes': FEBRERO, 'ambito': 'cartera', 'version': 1, 'estado': 'parcial',
                                      'fuente_tipo': 'aplicacion', 'fuente': 'Cobros de la aplicación (ficticio)',
                                      'causas': 'Falta el cobro de una factura\nOtra causa'}
        assert dict(detalle['datos'])['Causas'] == 'Falta el cobro de una factura · Otra causa'
        assert 'Declarado' in dict(detalle['datos'])

    def test_los_errores_van_a_sus_campos(self, client, empresa, apertura):
        entrar(client, empresa)
        campos = campos_de_la_declaracion(client)
        declarado = declaracion(cobertura_de(client, empresa), FEBRERO, 'bancos')
        larga = 'x' * (cobertura.CAUSA_MAX + 1)
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'bancos', estado='parcial',
                                                                      fuente_tipo='', fuente='f' * 201, causas='bien\n' + larga))
        assert r.status_code == 400
        assert set(r.json()['errores']) == {'fuente_tipo', 'fuente', 'causas.1'}
        rechazo = js(f'H.rechazoDeLaDeclaracion({clasificada(r)})')
        assert set(rechazo['errores']) == {'fuente_tipo', 'fuente', 'causas'} and set(rechazo['errores']) <= campos
        assert rechazo['errores']['causas'] == ['Causa 2: ' + cobertura.TEXTOS_PERIODO['causa_larga']]
        demasiadas = '\n'.join(f'causa {i}' for i in range(cobertura.CAUSAS_MAX + 1))
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'bancos', estado='parcial',
                                                                      fuente_tipo='otra', causas=demasiadas))
        assert r.status_code == 400 and r.json()['errores'] == {'causas': [cobertura.TEXTOS_PERIODO['demasiadas_causas']]}
        # el mes que termina el día del corte: 400 en el mes (el panel nunca lo ofrece: la tabla empieza después)
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, '2025-12', 'bancos', estado='parcial',
                                                                      fuente_tipo='otra'))
        assert r.status_code == 400 and list(js(f'H.rechazoDeLaDeclaracion({clasificada(r)})')['errores']) == ['mes']
        with company_context(empresa):
            assert not CoberturaPeriodo.objects.exists()

    def test_otra_persona_cambio_el_mes(self, client, empresa, apertura):
        """Dos pestañas abren febrero sin declarar; la segunda en guardar recibe 409 `version` con el mes como quedó: la
        pantalla lo repinta y su formulario pasa a la versión nueva (lo escrito se conserva en la pantalla)."""
        entrar(client, empresa)
        declarado = declaracion(cobertura_de(client, empresa), FEBRERO, 'inventario')
        primera = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'inventario', estado='parcial',
                                                                             fuente_tipo='otra', causas='Primera pestaña'))
        assert primera.status_code == 200
        segunda = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'inventario', estado='pendiente',
                                                                             fuente_tipo='otra', causas='Segunda pestaña'))
        assert segunda.status_code == 409 and segunda.json()['codigo'] == 'version'
        rechazo = js(f'H.rechazoDeLaDeclaracion({clasificada(segunda)})')
        assert rechazo['texto'] == js('H.TEXTOS.version') and rechazo['errores'] == {}
        ahora = rechazo['periodo']['ambitos']['inventario']
        assert (ahora['estado'], ahora['version'], ahora['causas']) == ('parcial', 1, ['Primera pestaña'])
        assert js(f"H.detalleDelMes({json.dumps(ahora)}, 'inventario', '{FEBRERO}', {{declarar: true, conciliar: true}}, F)"
                  f".valores.version") == 1
        with company_context(empresa):
            assert list(CoberturaPeriodo.objects.values_list('estado', 'version')) == [('parcial', 1)]

    def test_un_mes_conciliado_es_de_solo_lectura_para_quien_no_confirma(self, client, empresa, apertura):
        from django.test import Client
        entrar(client, empresa)
        declarado = declaracion(cobertura_de(client, empresa), FEBRERO, 'inventario')
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'inventario', estado='conciliada',
                                                                      fuente_tipo='aplicacion'))
        assert r.status_code == 200, r.content
        prepara = Client()
        entrar_sin_confirmar(prepara, empresa)
        datos = cobertura_de(prepara, empresa)
        assert datos['capacidades'] == {'declarar': True, 'conciliar': False}
        conciliada = declaracion(datos, FEBRERO, 'inventario')
        celda = js(f"H.celda({json.dumps(conciliada)}, {json.dumps(datos['capacidades'])})")
        assert (celda['editable'], celda['accion']) == (False, 'Ver')
        otra = js(f"H.celda({json.dumps(declaracion(datos, FEBRERO, 'bancos'))}, {json.dumps(datos['capacidades'])})")
        assert (otra['editable'], otra['accion']) == (True, 'Declarar')
        detalle = js(f"H.detalleDelMes({json.dumps(conciliada)}, 'inventario', '{FEBRERO}', {json.dumps(datos['capacidades'])}, F)")
        assert detalle['editable'] is False and detalle['lectura'] == js('H.TEXTOS.conciliada_solo_lectura')
        assert js(f"H.opcionesDeEstado({json.dumps(datos['capacidades'])})") == ['pendiente', 'parcial']   # sin conciliada
        # lo que la pantalla no ofrece, la ruta lo rechaza: bajar la conciliada y declarar otra conciliada
        for ambito, estado in (('inventario', 'pendiente'), ('bancos', 'conciliada')):
            r = enviar(prepara, empresa, 'apertura/cobertura/', formulario(
                declaracion(datos, FEBRERO, ambito), FEBRERO, ambito, estado=estado, fuente_tipo='aplicacion'))
            assert r.status_code == 403 and r.json()['permisos'] == ['change_confirmacion_apertura'], ambito
            assert js(f'H.rechazoDeLaDeclaracion({clasificada(r)}).texto') == r.json()['error']
        r = enviar(prepara, empresa, 'apertura/cobertura/', formulario(
            declaracion(datos, FEBRERO, 'bancos'), FEBRERO, 'bancos', estado='parcial', fuente_tipo='otra'))
        assert r.status_code == 200   # parcial sí la declara
        # ni cambia la guarda (pide `change_confirmacion_apertura`)
        r = enviar(prepara, empresa, 'apertura/guarda-importacion/',
                   js(f"H.datosDeLaGuarda({json.dumps(datos['configuracion'])}, {{activa: true, motivo: 'Sin permiso'}})"))
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'
        assert js(f"H.puedeCambiarLaGuarda({{apertura: {{acciones: {{ver: true, preparar: true, confirmar: false}}}}}}, "
                  f"{json.dumps(datos['configuracion'])})") is False

    def test_consulta_solo_lee(self, client, empresa, apertura):
        entrar(client, empresa, ROLE_READONLY)
        datos = cobertura_de(client, empresa)
        assert datos['capacidades'] == {'declarar': False, 'conciliar': False}
        filas = js(f"H.filasDeMeses({json.dumps(datos['periodos'])}, {json.dumps(datos['capacidades'])}, F)")
        assert {(c['editable'], c['accion']) for f in filas for c in f['celdas']} == {(False, 'Ver')}
        detalle = js(f"H.detalleDelMes({json.dumps(declaracion(datos, FEBRERO, 'cartera'))}, 'cartera', '{FEBRERO}', "
                     f"{json.dumps(datos['capacidades'])}, F)")
        assert detalle['editable'] is False and detalle['lectura'] == js('H.TEXTOS.solo_lectura')
        r = enviar(client, empresa, 'apertura/cobertura/', formulario(declaracion(datos, FEBRERO, 'cartera'), FEBRERO, 'cartera',
                                                                      estado='parcial', fuente_tipo='otra'))
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'
        funciones = datos_de(client.get(HISTORICO))['funciones']
        assert js(f"H.puedeCambiarLaGuarda({json.dumps(funciones)}, {json.dumps(datos['configuracion'])})") is False

    def test_con_el_plan_vencido_solo_consulta(self, client, empresa, apertura):
        entrar(client, empresa)
        vencer(empresa)
        respuesta = client.get(HISTORICO)
        assert respuesta.status_code == 200 and datos_de(respuesta)['licencia']['solo_consulta'] is True
        datos = cobertura_de(client, empresa)
        assert datos['capacidades'] == {'declarar': False, 'conciliar': False}
        assert js(f"H.puedeCambiarLaGuarda({json.dumps(datos_de(respuesta)['funciones'])}, "
                  f"{json.dumps(datos['configuracion'])})") is False
        assert enviar(client, empresa, 'apertura/cobertura/', {'mes': FEBRERO}).status_code == 403

    def test_los_anios_y_el_error_del_anio(self, client, empresa):
        entrar(client, empresa)
        ac.inicio_directo(empresa, corte=date(2024, 12, 31))
        datos = leer(client, empresa, 'apertura/cobertura/').json()
        hoy = timezone.localdate()
        assert datos['anio'] == hoy.year
        assert js(f"H.anios({json.dumps(datos['configuracion'])}, {datos['anio']})") == list(range(2025, hoy.year + 1))
        assert [p['mes'] for p in cobertura_de(client, empresa, 2025)['periodos']][0] == '2025-01'
        assert cobertura_de(client, empresa, 2019)['periodos'] == []   # antes de la contabilidad: sin meses
        r = leer(client, empresa, 'apertura/cobertura/', anio='19')
        assert r.status_code == 400 and list(r.json()['errores']) == ['anio']
        assert set(r.json()['errores']) <= set(por_nombre(formularios_de(pagina(client))['data-fp-anio']))
        assert js("H.consultaDesde('?anio=2025&estado=destinado&pagina=2&empresa=9&otro=1')") == {
            'anio': '2025', 'estado': 'destinado', 'pagina': '2'}

    def test_la_reconstruccion_historica(self, client, empresa):
        entrar(client, empresa)
        ac.inicio_directo(empresa, corte=date(2024, 12, 31), modalidad='historial', historial_hasta=date(2025, 6, 30))
        datos = cobertura_de(client, empresa, 2025)
        resumen = dict(js(f"H.resumenDelInicio({json.dumps(datos['configuracion'])}, F)"))
        assert resumen['Cómo empieza'] == 'Reconstrucción histórica'
        assert resumen['Historial'] == 'Del 01/01/2025 al 30/06/2025'
        assert resumen['Saldo anterior al historial'] == 'La apertura al 31/12/2024'
        assert resumen['La operación empieza'] == '01/07/2025'
        assert [p['mes'] for p in datos['periodos']][:2] == ['2025-01', '2025-02']   # también los meses del rango


# ---------------------------------------------------------------- guarda de la importación contra la ruta de P7

@con_node
class TestGuarda:

    def test_lo_que_arma_el_formulario_lo_acepta_la_ruta(self, client, empresa):
        entrar(client, empresa)
        ac.inicio_directo(empresa)
        configuracion = leer(client, empresa, 'apertura/cobertura/').json()['configuracion']
        assert 'apagada' in js(f'H.textoDeLaGuarda({json.dumps(configuracion)}, F)').lower()
        assert '(31/12/2025)' in js(f'H.textoDeLaGuarda({json.dumps(configuracion)}, F)')
        cuerpo = js(f"H.datosDeLaGuarda({json.dumps(configuracion)}, {{activa: true, motivo: 'Encender en la empresa ficticia'}})")
        assert cuerpo == {'version': configuracion['version'], 'activa': True, 'motivo': 'Encender en la empresa ficticia'}
        r = enviar(client, empresa, 'apertura/guarda-importacion/', cuerpo)
        assert r.status_code == 200 and r.json()['cambiada'] is True, r.content
        assert js(f'H.textoDelCambioDeLaGuarda({json.dumps(r.json())})') == 'Guarda de la importación encendida.'
        nueva = r.json()['configuracion']
        assert nueva['guarda_importacion'] is True and nueva['version'] == configuracion['version'] + 1
        assert '31/12/2025, inclusive' in js(f'H.textoDeLaGuarda({json.dumps(nueva)}, F)')
        otra_vez = enviar(client, empresa, 'apertura/guarda-importacion/',
                          js(f"H.datosDeLaGuarda({json.dumps(nueva)}, {{activa: true, motivo: 'Otra vez'}})"))
        assert otra_vez.status_code == 200 and otra_vez.json()['cambiada'] is False
        assert js(f'H.textoDelCambioDeLaGuarda({json.dumps(otra_vez.json())})') == 'La guarda ya estaba encendida: no se cambió nada.'
        # con la versión vieja: 409 `version` con la configuración de ahora
        vieja = enviar(client, empresa, 'apertura/guarda-importacion/', {**cuerpo, 'activa': False})
        assert vieja.status_code == 409 and js(f'{clasificada(vieja)}.tipo') == 'version'
        assert vieja.json()['configuracion']['guarda_importacion'] is True
        # sin motivo: al campo del motivo
        sin_motivo = enviar(client, empresa, 'apertura/guarda-importacion/',
                            js(f"H.datosDeLaGuarda({json.dumps(nueva)}, {{activa: false, motivo: '  '}})"))
        assert sin_motivo.status_code == 400 and set(sin_motivo.json()['errores']) == {'motivo'}
        assert set(sin_motivo.json()['errores']) <= set(por_nombre(formularios_de(pagina(client))['data-fp-guarda']))
        with company_context(empresa):
            assert InicioContable.objects.get().guarda_importacion is True
        assert AuditLog.objects.filter(company=empresa, action='guarda_importacion_cambiada').count() == 1

    @pytest.mark.parametrize('rol, puede', [(ROLE_OWNER, True), (ROLE_ACCOUNTANT, True), (ROLE_READONLY, False)])
    def test_solo_quien_confirma_la_apertura_ve_el_formulario(self, client, empresa, rol, puede):
        entrar(client, empresa, rol)
        ac.plan_minimo(empresa)
        ac.inicio_directo(empresa)
        funciones = datos_de(client.get(HISTORICO))['funciones']
        configuracion = leer(client, empresa, 'apertura/cobertura/').json()['configuracion']
        assert js(f'H.puedeCambiarLaGuarda({json.dumps(funciones)}, {json.dumps(configuracion)})') is puede
        r = enviar(client, empresa, 'apertura/guarda-importacion/',
                   js(f"H.datosDeLaGuarda({json.dumps(configuracion)}, {{activa: true, motivo: 'Prueba de rol'}})"))
        assert r.status_code == (200 if puede else 403)
        if not puede:
            assert js(f'{clasificada(r)}.tipo') == 'permiso'


# ---------------------------------------------------------------- documentos anteriores al corte (P11)

@con_node
class TestDocumentos:

    def test_sin_p11_no_se_pide_la_lista(self, client, empresa, monkeypatch):
        historico_en_construccion(monkeypatch, False)
        entrar(client, empresa)
        datos = datos_de(client.get(HISTORICO))
        estado = js(f"H.estadoDeDocumentos({json.dumps(datos['funciones'])}, {json.dumps(datos['licencia'])})")
        assert estado == {'estado': 'modulo_pendiente', 'leer': False, 'destinar': False,
                          'texto': capacidades.funcion_de('historico').que_falta, 'faltan': [], 'planes': None}

    @pytest.mark.parametrize('rol, planes', [(ROLE_OWNER, URL_SUSCRIPCION), (ROLE_ACCOUNTANT, None)])
    def test_sin_plan_ilimitado_es_un_estado_de_la_pantalla(self, client, monkeypatch, rol, planes):
        """Plan 1000 con el complemento abierto: la función llega `sin_licencia` con el texto que el usuario ya conoce y
        el enlace a los planes solo para quien gestiona el plan; la lista no se pide. Con P11 unido, la API responde 403
        `licencia` (GET y envíos) y la pantalla lo pinta como el mismo estado, no como un error."""
        historico_en_construccion(monkeypatch, True)
        empresa = helpers.crear_empresa('DEMOSTRACIÓN PLAN 1000', plan='plan-1000')
        entrar(client, empresa, rol)
        datos = datos_de(client.get(HISTORICO))
        estado = js(f"H.estadoDeDocumentos({json.dumps(datos['funciones'])}, {json.dumps(datos['licencia'])})")
        assert estado == {'estado': 'sin_licencia', 'leer': False, 'destinar': False,
                          'texto': capacidades.TEXTO_SOLO_ILIMITADO, 'faltan': [], 'planes': planes}
        # la cobertura por mes no pide el plan Ilimitado
        assert leer(client, empresa, 'apertura/cobertura/').status_code == 200
        if not p11_publicado():
            return
        r = leer(client, empresa, 'apertura/historico/')
        assert r.status_code == 403 and r.json()['causa'] == 'licencia'
        como_estado = js(f"H.estadoDelRechazo({clasificada(r)}, {json.dumps(datos['licencia'])})")
        assert (como_estado['estado'], como_estado['texto'], como_estado['planes']) == ('sin_licencia', r.json()['error'], planes)
        envio = enviar(client, empresa, 'apertura/historico/1/destino/', {'destino': 'consulta', 'clave': 'u6-licencia-0001'})
        assert envio.status_code == 403
        assert js(f"H.rechazoDelDocumento({clasificada(envio)}, {json.dumps(datos['licencia'])}).estado.estado") == 'sin_licencia'

    def test_las_respuestas_de_seccion_y_las_de_la_caja_comun(self):
        """403 `licencia` y `sin_permiso` y 409 `datos_por_completar` de la lista son estados de la sección; 413, sesión,
        CSRF y empresa cambiada, de la caja de mensajes común (con su botón de recargar)."""
        assert js("H.estadoDelRechazo(A.clasificar({estado: 403, datos: {error: 'x', plan: 'ilimitado', codigo: 'plan', "
                  "causa: 'licencia'}}), {puede_gestionar: false}).estado") == 'sin_licencia'
        assert js("H.estadoDelRechazo(A.clasificar({estado: 403, datos: {error: 'x', codigo: 'sin_permiso'}}), {}).estado") == 'sin_permiso'
        assert js("H.estadoDelRechazo(A.clasificar({estado: 409, datos: {error: 'x', codigo: 'datos_por_completar', "
                  "faltan: [{codigo: 'inicio_sin_configurar', texto: 't', url: '/contabilidad/apertura/'}]}}), {}).faltan[0].url") == \
            '/contabilidad/apertura/'
        for respuesta in ("{estado: 413, datos: null}", "{estado: 200, redirigida: true, datos: null}",
                          "{estado: 403, datos: null}", "{estado: 409, datos: {error: 'x', codigo: 'empresa_cambiada'}}"):
            assert js(f'H.estadoDelRechazo(A.clasificar({respuesta}), {{}})') is None, respuesta
            assert js(f'H.rechazoDelDocumento(A.clasificar({respuesta}), {{}})') is None, respuesta
            assert js(f'H.rechazoDeLaDeclaracion(A.clasificar({respuesta}))') is None, respuesta
        # un 403 de permiso al destinar no tapa la lista: va al formulario
        rechazo = js("H.rechazoDelDocumento(A.clasificar({estado: 403, datos: {error: 'Sin permiso.', codigo: 'sin_permiso'}}), {})")
        assert rechazo['estado'] is None and rechazo['texto'] == 'Sin permiso.'


@con_node
class TestDocumentosConP11:
    """Lo que arma la pantalla contra las rutas de P11 (`GET apertura/historico/`, `POST …/<doc>/destino/`, `POST
    …/vinculos/<id>/anular/`), con la forma de la Parte F de la especificación. Se omiten sin P11 unido."""

    @pytest.fixture(autouse=True)
    def _p11(self, settings, tmp_path, monkeypatch):
        exigir_p11()
        from core.importacion import sri_autorizacion
        from core.pos import emision
        from tests.test_importacion_xml_pdf import SRISimulado
        settings.MEDIA_ROOT = str(tmp_path / 'media')
        monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
        monkeypatch.setattr(emision, '_cliente', SRISimulado())

    @pytest.fixture
    def escena(self, client):
        """DEMOSTRACIÓN con su apertura didáctica confirmada al corte de la guarda (hoy − 60 días) y una factura de
        proveedor importada, emitida 10 días antes del corte (procesada y verificada por ORM, sin SRI)."""
        from tests import ayudas_guarda as ag, fabricas_recibidos as r
        empresa = helpers.crear_empresa('DEMOSTRACIÓN HISTÓRICO', ruc=r.RUC_RECEPTOR)
        dueno = entrar(client, empresa)
        plan = ac.plan_minimo(empresa)
        apertura = ag.apertura_con_cartera(empresa, plan)
        ag.confirmar(empresa, apertura['apertura'])
        documento = ag.importar(empresa, dueno, r.factura(fecha=ag.antes(), secuencial='000000901'))
        return {'empresa': empresa, 'dueno': dueno, 'documento': documento}

    def lista(self, client, empresa, estado='todos'):
        r = leer(client, empresa, 'apertura/historico/', **js(f"H.consultaDeDocumentos('{estado}', 1)"))
        assert r.status_code == 200, r.content
        return r.json()

    def test_la_lista_trae_lo_que_pinta_la_pantalla(self, client, escena):
        empresa, documento = escena['empresa'], escena['documento']
        datos = self.lista(client, empresa, 'pendiente')
        assert {'documentos', 'paginacion'} <= set(datos)
        d = next(d for d in datos['documentos'] if d['id'] == documento.pk)
        # lo que lee la pantalla (Parte F y lo que P11 añade para explicarlo: destinos, bloqueo, verificación, anular)
        assert {'id', 'tipo', 'tipo_nombre', 'numero', 'fecha_emision', 'tercero', 'total', 'clave_acceso', 'destino',
                'destinos', 'candidatos', 'efectos_previstos', 'bloqueo', 'verificacion', 'capacidades'} <= set(d)
        assert {'destinar', 'anular'} <= set(d['capacidades']) and {'nombre', 'bloquea'} <= set(d['verificacion'])
        assert set(d['destinos']) <= {v for v, _ in DESTINOS} and 'consulta' in d['destinos']
        assert {'resumen', 'faltan'} <= set(datos) and datos['faltan'] == []
        assert js(f"H.resumenDeLaLista({json.dumps(datos)}).conteo").startswith(f"{datos['resumen']['pendientes']} sin destino")
        fila = js(f"H.filaDeDocumento({json.dumps(d)}, true, F)")
        assert fila['destino'] is None and fila['destinar'] is True and fila['comprobante'] == f'Factura {documento.numero}'
        assert fila['bloqueo'] is None and fila['verificacion'] == d['verificacion']['nombre']
        assert fila['fecha'] == f'{documento.fecha_emision:%d/%m/%Y}'
        assert client.get(fila['url']).status_code == 200   # la ficha del documento en la importación
        assert js(f"H.destinosPosibles({json.dumps(d)})")[0]['valor'] == 'consulta'
        assert js(f"H.paginas({json.dumps(datos['paginacion'])}).pagina") == 1

    def test_destinar_y_anular_con_lo_que_arma_la_pantalla(self, client, escena):
        empresa, documento = escena['empresa'], escena['documento']
        d = next(d for d in self.lista(client, empresa, 'pendiente')['documentos'] if d['id'] == documento.pk)
        cuerpo = js(f"H.datosDelDestino({{destino: 'consulta', nota: '  Respaldo ficticio  '}}, {json.dumps(d)})")
        assert cuerpo == {'destino': 'consulta', 'nota': 'Respaldo ficticio'}
        r = enviar(client, empresa, f'apertura/historico/{documento.pk}/destino/', {**cuerpo, 'clave': 'u6-destino-0001'})
        assert r.status_code in (200, 201) and js(f'{clasificada(r)}.tipo') == 'ok', r.content
        assert js(f"H.textoDelDestino({json.dumps(r.json())}, {json.dumps(d)})").startswith('Destino de ')
        repetido = enviar(client, empresa, f'apertura/historico/{documento.pk}/destino/', {**cuerpo, 'clave': 'u6-destino-0001'})
        assert repetido.status_code in (200, 201) and repetido.json().get('repetido') is True
        destinado = next(x for x in self.lista(client, empresa, 'destinado')['documentos'] if x['id'] == documento.pk)
        fila = js(f"H.filaDeDocumento({json.dumps(destinado)}, true, F)")
        assert fila['destino']['codigo'] == 'consulta' and fila['anular'] is True and fila['destinar'] is False
        assert documento.pk not in [x['id'] for x in self.lista(client, empresa, 'pendiente')['documentos']]
        r = enviar(client, empresa, f"apertura/historico/vinculos/{fila['destino']['vinculo']}/anular/",
                   {'motivo': 'Vínculo de prueba', 'clave': 'u6-anular-0001'})
        assert r.status_code == 200 and js(f'{clasificada(r)}.tipo') == 'ok', r.content
        assert documento.pk in [x['id'] for x in self.lista(client, empresa, 'pendiente')['documentos']]

    def test_consulta_ve_la_lista_y_no_destina(self, client, escena):
        from django.test import Client
        empresa, documento = escena['empresa'], escena['documento']
        consulta = Client()
        entrar(consulta, empresa, ROLE_READONLY)
        funciones = datos_de(consulta.get(HISTORICO))['funciones']
        estado = js(f"H.estadoDeDocumentos({json.dumps(funciones)}, {{}})")
        assert estado['leer'] is True and estado['destinar'] is False
        d = next(d for d in self.lista(consulta, empresa)['documentos'] if d['id'] == documento.pk)
        assert js(f"H.filaDeDocumento({json.dumps(d)}, false, F).destinar") is False
        r = enviar(consulta, empresa, f'apertura/historico/{documento.pk}/destino/', {'destino': 'consulta', 'clave': 'u6-consulta-01'})
        assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'

    def test_dos_empresas_y_cambio_de_empresa(self, client, escena):
        from tests import fabricas_recibidos as r
        empresa, documento, dueno = escena['empresa'], escena['documento'], escena['dueno']
        otra = helpers.crear_empresa('OTRA-DEMO HISTÓRICO', ruc='0990000222001')
        Membership.objects.create(user=dueno, company=otra, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': otra.pk})
        respuesta = leer(client, otra, 'apertura/historico/', estado='todos')
        if respuesta.status_code == 200:
            assert documento.pk not in [x['id'] for x in respuesta.json()['documentos']]
        for pedido in (leer(client, empresa, 'apertura/historico/'),
                       enviar(client, empresa, f'apertura/historico/{documento.pk}/destino/',
                              {'destino': 'consulta', 'clave': 'u6-pestana-0001'})):
            assert (pedido.status_code, pedido.json()['codigo']) == (409, 'empresa_cambiada')
            assert js(f'(r => [r.tipo, r.recargar])({clasificada(pedido)})') == ['empresa', True]
        from core.contabilidad.models import VinculoHistorico
        with company_context(empresa):
            assert not VinculoHistorico.objects.exists()
        assert r.RUC_RECEPTOR != otra.ruc


# ---------------------------------------------------------------- dos empresas y cambio de empresa

@con_node
class TestDosEmpresas:

    def test_cada_empresa_ve_solo_su_cobertura(self, client, empresa, empresa_b, apertura):
        """B no ve lo que A declaró ni su guarda (con PostgreSQL, la seguridad por filas)."""
        usuario = entrar(client, empresa)
        declarado = declaracion(cobertura_de(client, empresa), FEBRERO, 'cartera')
        assert enviar(client, empresa, 'apertura/cobertura/', formulario(declarado, FEBRERO, 'cartera', estado='parcial',
                                                                         fuente_tipo='otra')).status_code == 200
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        sin_inicio = leer(client, empresa_b, 'apertura/cobertura/', anio=2026).json()
        assert sin_inicio['configuracion'] is None and sin_inicio['periodos'] == []
        ac.inicio_directo(empresa_b)
        de_b = cobertura_de(client, empresa_b)
        assert declaracion(de_b, FEBRERO, 'cartera')['estado'] == 'sin_cobertura'
        assert declaracion(de_b, FEBRERO, 'cartera')['hechos']['aplicaciones_sin_contabilizar'] == 0
        assert FEBRERO in de_b['sin_cobertura']

    def test_la_pestana_de_la_empresa_anterior_recibe_409_y_no_cambia_nada(self, client, empresa, empresa_b, apertura):
        usuario = entrar(client, empresa)
        datos = cobertura_de(client, empresa)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        pedidos = (leer(client, empresa, 'apertura/cobertura/'),
                   enviar(client, empresa, 'apertura/cobertura/', formulario(declaracion(datos, FEBRERO, 'cartera'), FEBRERO,
                                                                             'cartera', estado='parcial', fuente_tipo='otra')),
                   enviar(client, empresa, 'apertura/guarda-importacion/',
                          js(f"H.datosDeLaGuarda({json.dumps(datos['configuracion'])}, {{activa: true, motivo: 'Otra pestaña'}})")))
        for r in pedidos:
            assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada')
            assert js(f'(r => [r.tipo, r.recargar])({clasificada(r)})') == ['empresa', True]
            assert js(f'H.rechazoDeLaDeclaracion({clasificada(r)})') is None   # a la caja común, con «Recargar la empresa activa»
        with company_context(empresa):
            assert not CoberturaPeriodo.objects.exists()
            assert InicioContable.objects.get().guarda_importacion is False
