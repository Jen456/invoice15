"""Pantalla del asistente de la apertura (paquete U2): /contabilidad/apertura/.

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas, la hoja bajo
`.fp-apertura` y el contrato de eventos con el panel de auxiliares) lo prueba tests/test_paginas_contables.py; aquí va lo
propio de esta:

- los formularios llevan los nombres de campo de la API (C6-A §6.6) y los valores del modelo, y ninguno que la API no lea;
- las rutas que consume el JavaScript (apertura_comun.js, `RUTAS`) son las del corte 1 y la lista de cuentas;
- lo que arma el JavaScript (crear por saldos y por historial, el encabezado, la captura directa, mapear desde un lote con
  las decisiones por fila, confirmar con respaldo o con la excepción de P14) lo acepta la API real; lo que responde la API
  cuando algo está mal (errores de campo, de fila y de decisión, archivo inválido, apertura descuadrada, doble
  confirmación, auxiliares incompletos) es lo que la pantalla sabe llevar a su campo o a su fila (con Node; sin él se
  omiten);
- Consulta solo lee; con dos empresas, lo que envía la pestaña de la empresa anterior después de un cambio de empresa es
  409 `empresa_cambiada` y no escribe nada (en PostgreSQL, con la seguridad por filas:
  `pytest_pg.sh … tests/test_pagina_apertura.py`).

Cómo se ve y se usa de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada) lo comprueba el guion de
navegador de contable/entrega-recorrido/registros-u2/. Datos ficticios."""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from itertools import count
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import resolve

from core.contabilidad import apertura as servicio
from core.contabilidad import apertura_importar, cobertura, inicio_contable, vistas_apertura, vistas_cuentas
from core.contabilidad.modelos_apertura import FUENTES, MODOS_INVENTARIO, RESULTADOS_EJERCICIO
from core.contabilidad.models import Apertura, Asiento, ImportacionApertura, LineaApertura
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
PLANTILLA = RAIZ / 'core/contabilidad/templates/contabilidad/apertura.html'
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE, PANTALLA = JS / 'apertura_comun.js', JS / 'api.js', JS / 'apertura.js'
PAGINA, API = '/contabilidad/apertura/', '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)
_claves = count(1)

# El balance didáctico de C6-A §4 con su fila de grupo (fila 2, un subtotal) y una cuenta que no está en el plan mínimo
# (fila 8): lo que se corrige por fila antes de llevarlo a la apertura.
BALANCE = ('Código;Nombre;Debe;Haber\r\n1;ACTIVO;10000,00;\r\n1.1.02;Bancos;5000,00;\r\n1.1.03;Clientes;3000,00;\r\n'
           '1.1.04;Inventario de mercaderías;2000,00;\r\n2.1.01;Proveedores;;2500,00\r\n3.1.01;Capital social;;6500,00\r\n'
           '3.9.99;Utilidades de años anteriores;;1000,00\r\n').encode()
MOTIVO = 'El contador entrega el balance firmado la próxima semana.'


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la página, por su atributo `data-fp-…`: `{form: [control]}`, con cada control
    `{etiqueta, atributos, opciones}`; y los `data-campo`, `data-lista`, `data-panel` y `data-paso` de toda la página."""

    def __init__(self):
        super().__init__()
        self.formularios, self.actual, self.select = {}, None, None
        self.atributos = []

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        self.atributos.append((etiqueta, a))
        if etiqueta == 'form':
            self.actual = next((k for k in a if k.startswith('data-fp-')), None)
            self.formularios[self.actual] = []
            return
        if self.actual is None:
            return
        if etiqueta in ('input', 'select', 'textarea') or 'data-campo' in a:
            control = {'etiqueta': etiqueta, 'atributos': a, 'opciones': []}
            self.formularios[self.actual].append(control)
            if etiqueta == 'select':
                self.select = control

    def handle_endtag(self, etiqueta):
        if etiqueta == 'select':
            self.select = None
        elif etiqueta == 'form':
            self.actual = None


def leida(html=None):
    lector = Formularios()
    lector.feed(html if html is not None else PLANTILLA.read_text(encoding='utf-8'))
    return lector


def nombres(controles):
    return {c['atributos']['name'] for c in controles if 'name' in c['atributos']}


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u2.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def datos_de(respuesta):
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


def clave():
    return f'u2-envio-{next(_claves):06d}'


def enviar(client, empresa, ruta, datos, metodo='post', empresa_cuerpo=None):
    cuerpo = {**datos, 'empresa': (empresa_cuerpo or empresa).pk}
    return getattr(client, metodo)(f'{API}{ruta}?empresa={empresa.pk}', json.dumps(cuerpo), content_type='application/json')


def leer(client, empresa, ruta, **consulta):
    return client.get(f'{API}{ruta}', {**consulta, 'empresa': empresa.pk})


def subir(client, empresa, ruta, contenido, nombre, **campos):
    return client.post(f'{API}{ruta}?empresa={empresa.pk}', {
        'empresa': empresa.pk, 'clave': campos.pop('clave', clave()), **campos,
        'archivo': SimpleUploadedFile(nombre, contenido, content_type='application/octet-stream')})


def js(expresion):
    """Evalúa `expresion` en Node con `A` = apertura_comun.js y `F` = api.js (el cliente común) y devuelve su JSON."""
    guion = (f'const A = require({json.dumps(str(COMUN))}); const F = require({json.dumps(str(CLIENTE))});'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(salida.stdout)


def j(valor):
    return json.dumps(valor, ensure_ascii=False)


def crear(client, empresa, valores):
    """POST apertura/ con el cuerpo que arma la pantalla (`A.cuerpoDeCrear`) y una clave de formulario."""
    return enviar(client, empresa, 'apertura/', {**js(f'A.cuerpoDeCrear({j(valores)})'), 'clave': clave()})


SALDOS = {'modalidad': 'saldos', 'fecha_corte': '2025-12-31', 'fuente': 'balance_comprobacion',
          'fuente_detalle': 'Balance de comprobación ficticio al 31/12/2025'}


def capturar(client, empresa, apertura_, filas):
    """Mapear por captura directa con las líneas que arma la pantalla (`A.lineasDeCaptura`)."""
    return enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/',
                  {'version': apertura_['version'], 'lineas': js(f'A.lineasDeCaptura({j(filas)})')})


def en_revision(client, empresa, cuentas, haber_capital='10000.00'):
    """Apertura creada, capturada (caja al debe y capital al haber) y enviada, como lo hace la pantalla."""
    creada = crear(client, empresa, SALDOS).json()['apertura']
    mapeada = capturar(client, empresa, creada, [
        {'cuenta_id': cuentas['caja'].pk, 'rubro': 'Caja', 'debe': '10.000,00', 'haber': ''},
        {'cuenta_id': cuentas['capital'].pk, 'rubro': 'Capital', 'debe': '', 'haber': haber_capital}]).json()['apertura']
    return enviar(client, empresa, f'apertura/{creada["id"]}/enviar/', {'version': mapeada['version']})


def confirmacion(client, empresa, apertura_, valores, clave_=None):
    cuerpo = js(f'A.cuerpoDeConfirmar({j(valores)})')
    return enviar(client, empresa, f'apertura/{apertura_["id"]}/confirmar/',
                  {**cuerpo, 'version': apertura_['version'], 'clave': clave_ or clave()})


def asientos(empresa):
    with company_context(empresa):
        return Asiento.objects.count()


# ---------------------------------------------------------------- la plantilla

class TestPlantilla:

    def test_pasos_y_paneles(self):
        """Un panel y un botón por paso del asistente, con los códigos de `FpApertura.PASOS` (`?paso=` y `detail.paso`)."""
        lector = leida()
        paneles = [a['data-panel'] for e, a in lector.atributos if 'data-panel' in a]
        pasos = [a['data-paso'] for e, a in lector.atributos if 'data-paso' in a]
        assert paneles == pasos == ['elegir', 'saldos', 'auxiliares', 'revisar', 'resultado']

    @con_node
    def test_los_pasos_son_los_del_javascript(self):
        assert js('A.PASOS') == ['elegir', 'saldos', 'auxiliares', 'revisar', 'resultado']

    def test_crear_lleva_los_campos_de_post_apertura(self):
        controles = leida().formularios['data-fp-crear']
        assert nombres(controles) == {'modalidad', 'fecha_corte', 'historial_desde', 'historial_hasta', 'fuente',
                                      'fuente_detalle', 'sin_saldos'}
        modalidades = sorted(c['atributos']['value'] for c in controles if c['atributos'].get('name') == 'modalidad')
        assert modalidades == sorted(inicio_contable.MODALIDADES)
        assert {c['atributos'].get('data-campo') for c in controles} >= {'modalidad'}   # el error de la modalidad, en su grupo

    def test_el_encabezado_lleva_los_campos_del_patch(self):
        """Lo que el PATCH lee (apertura._cambios) y nada más; los ámbitos los pinta el guion en su lista."""
        controles = leida().formularios['data-fp-encabezado']
        assert nombres(controles) == {'fecha_corte', 'historial_hasta', 'fuente', 'fuente_detalle', 'resultado_ejercicio',
                                      'resultado_acumulado', 'inventario_modo'}
        fuente = PLANTILLA.read_text(encoding='utf-8')
        assert 'data-lista="ambitos_no_aplican"' in fuente and 'data-campo="ambitos_no_aplican"' in fuente
        guion = PANTALLA.read_text(encoding='utf-8')
        assert "name: 'ambito'" in guion and "name: 'nota'" in guion

    def test_confirmar_lleva_los_campos_de_confirmar_y_de_la_excepcion(self):
        controles = leida().formularios['data-fp-confirmar']
        assert nombres(controles) == {'revisado', 'nota', 'excepcion_respaldo', 'excepcion_motivo'}
        assert 'incompletos_aceptados' in {c['atributos'].get('data-campo') for c in controles}
        assert "name: 'incompletos_aceptados'" in PANTALLA.read_text(encoding='utf-8')

    def test_archivos_y_motivos(self):
        f = leida().formularios
        assert nombres(f['data-fp-importar']) == {'archivo'}
        assert nombres(f['data-fp-respaldo']) == {'archivo', 'descripcion'}
        assert nombres(f['data-fp-devolver']) == nombres(f['data-fp-descartar']) == {'motivo'}
        assert nombres(f['data-fp-enviar']) == set()

    def test_columnas_del_lote_y_listas_de_filas(self):
        """Las columnas se eligen con un select por dato (sus errores llegan como `columnas.<dato>`); las filas del lote y
        las de la captura van en `data-lista` para que `pintarErrores` lleve `filas.<n>.<campo>` y `lineas.<i>.<campo>` a
        su fila."""
        controles = leida().formularios['data-fp-mapear']
        assert {n for n in nombres(controles) if n.startswith('columnas.')} == {f'columnas.{c}' for c in apertura_importar.COLUMNAS}
        fuente = PLANTILLA.read_text(encoding='utf-8')
        assert '<tbody data-lista="filas">' in fuente and '<tbody data-lista="lineas">' in fuente
        guion = PANTALLA.read_text(encoding='utf-8')
        for campo in ('cuenta_id', 'omitir', 'motivo', 'agrupar', 'es_resultado_ejercicio'):
            assert f"name: '{campo}'" in guion, campo
        for campo in ('fila', 'codigo', 'rubro', 'cuenta', 'debe', 'haber', 'saldo'):
            assert f"'data-campo': '{campo}'" in guion, campo

    def test_el_panel_de_auxiliares_esta_dentro_del_asistente(self):
        """U4 pinta en #fpAperturaAuxiliares; U2 lo pone en su paso y lo muestra solo en él."""
        fuente = PLANTILLA.read_text(encoding='utf-8')
        auxiliares = fuente.index('id="fpAperturaAuxiliares"')
        assert fuente.index('data-panel="auxiliares"') < auxiliares < fuente.index('data-panel="revisar"')
        assert 'aria-label="Detalle de los saldos" hidden' in fuente
        assert fuente.index('contabilidad/js/apertura_comun.js') < fuente.index("contabilidad/js/apertura.js' %}")
        guion = re.sub(r'/\*.*?\*/|//[^\n]*', '', PANTALLA.read_text(encoding='utf-8'), flags=re.S)
        assert "panelAuxiliares.hidden = paso !== 'auxiliares'" in guion
        assert "addEventListener('fp-apertura:cambio'" in guion
        # el último estado se guarda antes de emitirlo, y se publica también al cambiar de paso
        assert guion.index('raiz.fpEstado = detalle') < guion.index("new CustomEvent('fp-apertura:estado'")
        assert re.search(r'function irA\(.*?publicar\(\);', guion, re.S)

    def test_repintar_y_enlazar_como_lo_comprobo_el_navegador(self):
        """Guardas de lo que solo se ve en un navegador (registros-u2/navegador/revision_u2.mjs lo comprueba de verdad):
        - REV-U2-2: al rehacer las filas del lote se vuelve a enfocar por su id el control que tenía el foco, y el cambio de
          cuenta repinta después de que el Tab mueva el foco (se pinta ya antes de enviar, para no borrar las marcas);
        - REV-U2-3: anular un respaldo olvida la validación (anular no cambia la versión) y el paso 4 vuelve a validar;
        - REV-U2-7: el diario, el mayor y el balance del asiento inicial van con el rango del corte, y «Registrar un asiento
          manual» pasa por `siguiente` con la acción `registrar`."""
        guion = re.sub(r'/\*.*?\*/|//[^\n]*', '', PANTALLA.read_text(encoding='utf-8'), flags=re.S)
        pintar = re.search(r'function pintarLote\(\) \{(.*?)\n    \}\n', guion, re.S).group(1)
        assert pintar.index('formMapear.contains(activo)') < pintar.index("vaciar($('tbody[data-lista=\"filas\"]'") < pintar.index('.focus()')
        cambio = re.search(r"campo\.name === 'cuenta_id'\) \{(.*?)\n        \}", guion, re.S).group(1)
        assert 'repintarLoteDespues()' in cambio and 'pintarLote()' not in cambio
        assert re.search(r'fp\.ocupado\(formMapear, async function \(\) \{\s*repintarLoteYa\(\);', guion)
        anular = re.search(r"Respaldo anulado: el archivo se conserva con su motivo\.'.*?await cargar\('revisar'\);", guion, re.S).group(0)
        assert 'estado.validacion = null;' in anular
        for pagina in ('diario', 'mayor', 'balance'):
            assert f"fp.paginaUrl('{pagina}', {{}}, consulta)" in guion, pagina
        assert "siguiente('asientos_manuales', 'asiento_nuevo', 'Registrar un asiento manual', 'registrar')" in guion
        assert "paginaUrl('asiento_nuevo')" not in guion

    @con_node
    def test_valores_del_modelo(self):
        assert [tuple(p) for p in js('A.FUENTES')] == list(FUENTES)
        assert [tuple(p) for p in js('A.RESULTADOS')] == list(RESULTADOS_EJERCICIO)
        assert [tuple(p) for p in js('A.MODOS_INVENTARIO')] == list(MODOS_INVENTARIO)
        assert [p[0] for p in js('A.AMBITOS')] == list(cobertura.AMBITOS_DECLARABLES)
        assert [p[0] for p in js('A.MODALIDADES')] == list(inicio_contable.MODALIDADES)
        assert set(js('Object.keys(A.ESTADOS_DE_FILA)')) == {apertura_importar.VALIDA, apertura_importar.SIN_CUENTA,
                                                            apertura_importar.DE_GRUPO, apertura_importar.DUPLICADA,
                                                            apertura_importar.OMITIDA, apertura_importar.ERROR}
        assert js('[A.MOTIVO_EXCEPCION_MIN, A.MOTIVO_EXCEPCION_MAX]') == [20, 500]

    @con_node
    def test_rutas_del_javascript(self):
        esperadas = {
            'apertura': vistas_apertura.AperturaApi, 'detalle': vistas_apertura.AperturaDetalleApi,
            'lineas': vistas_apertura.LineasApi, 'importar': vistas_apertura.ImportarApi, 'lote': vistas_apertura.LoteApi,
            'mapear': vistas_apertura.MapearApi, 'respaldos': vistas_apertura.RespaldosApi,
            'respaldo_anular': vistas_apertura.AnularRespaldoApi, 'respaldo_descargar': vistas_apertura.DescargarRespaldoApi,
            'descartar': vistas_apertura.DescartarApi, 'validar': vistas_apertura.ValidarApi,
            'enviar': vistas_apertura.EnviarApi, 'devolver': vistas_apertura.DevolverApi,
            'confirmar': vistas_apertura.ConfirmarApi, 'cuentas': vistas_cuentas.CuentasApi}
        rutas = js('Object.fromEntries(Object.keys(A.RUTAS).map(n => [n, A.ruta(n, 1)]))')
        assert set(rutas) == set(esperadas)
        for nombre, ruta in rutas.items():
            assert resolve(API + ruta).func.view_class is esperadas[nombre], nombre


# ---------------------------------------------------------------- lo que arma la pantalla, contra la API real

@con_node
class TestElegir:

    def test_crear_por_saldos_y_repetir_el_envio(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        cuerpo = {**js(f'A.cuerpoDeCrear({j(SALDOS)})'), 'clave': clave()}
        primera = enviar(client, empresa, 'apertura/', cuerpo)
        assert primera.status_code == 201, primera.json()
        assert primera.json()['configuracion']['operaciones_desde'] == js("A.operacionesDesde('saldos', {fecha_corte: '2025-12-31'})")
        repetida = enviar(client, empresa, 'apertura/', cuerpo)   # doble clic o reintento: la misma clave del formulario
        assert repetida.status_code == 200 and repetida.json()['repetido'] is True
        with company_context(empresa):
            assert Apertura.objects.count() == 1

    def test_crear_por_historial(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        valores = {'modalidad': 'historial', 'historial_desde': '2025-01-01', 'historial_hasta': '2025-06-30',
                   'fecha_corte': '2030-01-01', 'fuente': 'sistema_anterior', 'fuente_detalle': 'Libros del sistema anterior'}
        r = crear(client, empresa, valores)
        assert r.status_code == 201, r.json()
        config = r.json()['configuracion']
        assert config['fecha_corte'] == js("A.corteDelHistorial('2025-01-01')") == '2024-12-31'
        assert config['operaciones_desde'] == js(f'A.operacionesDesde("historial", {j(valores)})') == '2025-07-01'
        datos = leer(client, empresa, 'apertura/').json()
        causas = [c['codigo'] for c in datos['cobertura']['contabilidad']['causas_detalle']]
        assert causas == ['saldo_anterior_sin_confirmar']   # lo que el paso 2 avisa: no se supone cero
        assert js(f'A.pasoInicial({j(datos)})') == 'saldos'

    def test_inicio_de_actividades_sin_saldos(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        r = crear(client, empresa, {'modalidad': 'saldos', 'fecha_corte': '2025-12-31', 'fuente': 'inicio_actividades',
                                    'fuente_detalle': 'La empresa se constituyó el 31/12/2025', 'sin_saldos': True})
        assert r.status_code == 201 and r.json()['apertura']['sin_saldos'] is True
        assert js(f'A.pasoInicial({j(leer(client, empresa, "apertura/").json())})') == 'revisar'

    def test_los_errores_de_crear_tienen_su_campo(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        r = crear(client, empresa, {'modalidad': 'saldos', 'fecha_corte': '2099-01-01', 'fuente': '', 'fuente_detalle': ''})
        assert r.status_code == 400
        errores = r.json()['errores']
        assert set(errores) == {'fecha_corte', 'fuente'}
        assert set(errores) <= nombres(leida().formularios['data-fp-crear'])
        sin_saldos = crear(client, empresa, {'modalidad': 'saldos', 'fecha_corte': '2025-12-31', 'fuente': 'inicio_actividades',
                                             'fuente_detalle': '', 'sin_saldos': True})
        assert set(sin_saldos.json()['errores']) == {'fuente_detalle'}

    def test_otra_en_preparacion_y_plan_vacio(self, client, empresa, empresa_b):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        assert crear(client, empresa, SALDOS).status_code == 201
        otra = crear(client, empresa, SALDOS)
        assert otra.status_code == 409 and otra.json()['codigo'] == 'apertura_existente' and otra.json()['apertura']['id']
        entrar(client, empresa_b)
        vacia = crear(client, empresa_b, SALDOS)
        assert vacia.status_code == 409 and vacia.json()['faltan'][0]['codigo'] == 'plan_cuentas_vacio'
        assert js(f'F.clasificar({{estado: 409, datos: {j(vacia.json())}}}).tipo') == 'datos'


@con_node
class TestSaldos:

    def test_el_encabezado_envia_solo_lo_que_cambio(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        creada = crear(client, empresa, SALDOS).json()
        apertura_, config = creada['apertura'], creada['configuracion']
        valores = {'fecha_corte': '2025-11-30', 'fuente': 'balance_comprobacion', 'fuente_detalle': SALDOS['fuente_detalle'],
                   'resultado_ejercicio': 'en_cuentas_nominales', 'resultado_acumulado': '', 'inventario_modo': 'solo_conciliar',
                   'ambitos': [{'ambito': 'activos', 'nota': 'Sin activos fijos al corte (acta ficticia)'}]}
        cambios = js(f'A.cambiosDelEncabezado({j(apertura_)}, {j(config)}, {j(valores)})')
        assert set(cambios) == {'fecha_corte', 'resultado_ejercicio', 'ambitos_no_aplican'}
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/', {'version': apertura_['version'], **cambios}, metodo='patch')
        assert r.status_code == 200, r.json()
        despues = r.json()['apertura']
        assert despues['fecha_corte'] == '2025-11-30' and despues['ambitos_no_aplican'][0]['ambito'] == 'activos'
        assert js(f'A.cambiosDelEncabezado({j(despues)}, {j(r.json()["configuracion"])}, {j(valores)})') == {}

    def test_el_error_de_un_ambito_vuelve_a_su_fila(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/', {'version': apertura_['version'],
                   'ambitos_no_aplican': [{'ambito': 'activos', 'nota': ''}]}, metodo='patch')
        assert r.status_code == 400
        assert js(f'F.listaDeErrores({j(r.json()["errores"])})') == [
            {'campo': 'ambitos_no_aplican.0.nota', 'textos': ['Escribe por qué no aplica.'],
             'fila': {'lista': 'ambitos_no_aplican', 'indice': 0, 'campo': 'nota'}}]

    def test_captura_directa_cuadrada_y_sus_errores_por_linea(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        mal = capturar(client, empresa, apertura_, [
            {'cuenta_id': cuentas['activo'].pk, 'rubro': 'Activo', 'debe': '100.555', 'haber': ''},
            {'cuenta_id': cuentas['capital'].pk, 'rubro': 'Capital', 'debe': '5', 'haber': '5'}])
        assert mal.status_code == 400 and mal.json()['codigo'] == 'cuenta_de_grupo'
        filas = js(f'F.listaDeErrores({j(mal.json()["errores"])})')
        assert {(f['fila']['lista'], f['fila']['indice'], f['fila']['campo']) for f in filas} == {
            ('lineas', 0, 'debe'), ('lineas', 0, 'cuenta_id'), ('lineas', 1, 'haber')}
        bien = capturar(client, empresa, apertura_, [
            {'cuenta_id': cuentas['caja'].pk, 'rubro': ' Caja ', 'debe': '10.000,00', 'haber': ''},
            {'cuenta_id': cuentas['capital'].pk, 'rubro': 'Capital', 'debe': '', 'haber': '10000'}])
        assert bien.status_code == 200, bien.json()
        assert (bien.json()['apertura']['debe'], bien.json()['apertura']['diferencia']) == ('10000.00', '0.00')
        # sin un importe: queda pendiente (null), nunca cero
        pendiente = capturar(client, empresa, bien.json()['apertura'], [
            {'cuenta_id': cuentas['caja'].pk, 'rubro': 'Caja', 'debe': '', 'haber': ''}])
        assert pendiente.json()['apertura']['debe'] is None and pendiente.json()['apertura']['pendientes']['importe_pendiente'] == 1
        assert len(js(f'A.vigentes({j(pendiente.json()["lineas"])})')) == 1 == pendiente.json()['retiradas']

    def test_lote_corregido_por_fila(self, client, empresa):
        """Subir el balance, corregir sus filas (omitir el subtotal con su motivo, elegir la cuenta de la que no está en el
        plan) y llevarlo a la apertura, con las decisiones que arma la pantalla. Antes, la decisión incompleta vuelve a su
        fila y no se escribe nada."""
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        subida = subir(client, empresa, f'apertura/{apertura_["id"]}/importar/', BALANCE, 'balance-2025.csv', tipo='saldos')
        assert subida.status_code == 200, subida.json()
        lote = subida.json()['lote']
        estados = {f['fila']: f['estado'] for f in lote['filas']}
        assert (estados[2], estados[8]) == ('de_grupo', 'sin_cuenta')
        assert [f['fila'] for f in lote['filas'] if js(f'A.filaPorCorregir({j(f)})')] == [2, 8]
        incompleta = js(f'A.decisionesDelLote({j({2: {"omitir": True, "motivo": "  "}})})')
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/', {
            'version': apertura_['version'], 'lote_id': lote['id'], 'decisiones': incompleta['decisiones']})
        assert r.status_code == 400 and set(r.json()['errores']) == {'decisiones.0.motivo'}
        assert js(f'A.erroresDelLote({j(r.json()["errores"])}, {j(incompleta["posiciones"])})') == {
            'filas.2.motivo': r.json()['errores']['decisiones.0.motivo']}
        assert leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['apertura']['lineas'] == 0   # nada escrito
        locales = {2: {'omitir': True, 'motivo': 'Subtotal del grupo ACTIVO'}, 8: {'cuenta_id': cuentas['resultados'].pk}}
        armado = js(f'A.decisionesDelLote({j(locales)})')
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/', {
            'version': apertura_['version'], 'lote_id': lote['id'], 'decisiones': armado['decisiones']})
        assert r.status_code == 200, r.json()
        datos = r.json()
        assert (datos['apertura']['debe'], datos['apertura']['haber'], datos['apertura']['diferencia']) == ('10000.00', '10000.00', '0.00')
        assert len(js(f'A.vigentes({j(datos["lineas"])})')) == 6
        archivos = leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['archivos']
        assert [a['estado'] for a in archivos if a['clase'] == 'importacion'] == ['aplicado']
        assert js(f'A.necesitaExcepcion({j(datos["apertura"])}, {j(archivos)})') is True   # el archivo de saldos no respalda

    def test_solo_se_ofrece_el_ultimo_archivo_de_saldos_sin_llevar(self, client, empresa):
        """REV-U2-1 y REV-U2-4, con los `archivos` reales de GET apertura/<id>/: lo que la pantalla ofrece volver a revisar
        y llevar (`A.lotePendiente`) y lista como archivo de saldos (`A.lotesDeSaldos`). Un archivo que quedó sin llevar
        deja de ofrecerse cuando se lleva uno más reciente (llevarlo sustituiría las líneas); un lote de auxiliares (el que
        sube P1, `tipo='auxiliares'`, aquí escrito por ORM) no es de saldos: mapear no lo admite."""
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        importar, detalle = f'apertura/{apertura_["id"]}/importar/', f'apertura/{apertura_["id"]}/'
        viejo = subir(client, empresa, importar, BALANCE, 'balance-2025.csv', tipo='saldos').json()['lote']
        assert js(f'A.lotePendiente({j(leer(client, empresa, detalle).json()["archivos"])}).id') == viejo['id']
        nuevo = subir(client, empresa, importar, BALANCE, 'balance-2025.csv', tipo='saldos').json()['lote']
        locales = {2: {'omitir': True, 'motivo': 'Subtotal del grupo ACTIVO'}, 8: {'cuenta_id': cuentas['resultados'].pk}}
        armado = js(f'A.decisionesDelLote({j(locales)})')
        llevado = enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/', {
            'version': apertura_['version'], 'lote_id': nuevo['id'], 'decisiones': armado['decisiones']})
        assert llevado.status_code == 200, llevado.json()
        archivos = leer(client, empresa, detalle).json()['archivos']
        assert [(a['id'], a['estado']) for a in js(f'A.lotesDeSaldos({j(archivos)})')] == [(nuevo['id'], 'aplicado'),
                                                                                           (viejo['id'], 'vista_previa')]
        assert js(f'A.lotePendiente({j(archivos)})') is None
        pequeno = subir(client, empresa, importar, 'Código;Nombre;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n'.encode(), 'saldos-pequeno.csv',
                        tipo='saldos').json()['lote']
        with company_context(empresa):
            linea = LineaApertura.objects.get(apertura_id=apertura_['id'], cuenta=cuentas['clientes'], retirada=False)
            auxiliar = ImportacionApertura.objects.create(
                company=empresa, apertura_id=apertura_['id'], tipo='auxiliares', naturaleza='cliente', linea=linea,
                nombre='cartera-clientes.csv', tamano=120, sha256='0' * 64, clave='u2-auxiliares-clientes')
        archivos = leer(client, empresa, detalle).json()['archivos']
        assert (archivos[0]['id'], archivos[0]['tipo'], archivos[0]['estado']) == (auxiliar.pk, 'auxiliares', 'vista_previa')
        assert js(f'A.lotePendiente({j(archivos)}).id') == pequeno['id']
        assert auxiliar.pk not in [a['id'] for a in js(f'A.lotesDeSaldos({j(archivos)})')]
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/', {
            'version': llevado.json()['apertura']['version'], 'lote_id': auxiliar.pk, 'decisiones': []})
        assert r.status_code == 404   # «Llevar a la apertura» con el de auxiliares: por eso no se ofrece

    def test_otras_columnas_y_un_control_en_una_fila(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        contenido = 'Código;Nombre;Debe;Haber\r\n1.1.01;Caja\u0007chica;100,00;\r\n3.1.01;Capital social;;100,00\r\n'.encode()
        lote = subir(client, empresa, f'apertura/{apertura_["id"]}/importar/', contenido, 'saldos.csv', tipo='saldos').json()['lote']
        columnas = js(f'A.columnasCambiadas({j(lote)}, {j({"codigo": "Código", "rubro": "Nombre", "debe": "", "haber": "", "saldo": "Debe"})})')
        r = enviar(client, empresa, f'apertura/{apertura_["id"]}/mapear/', {
            'version': apertura_['version'], 'lote_id': lote['id'], 'columnas': columnas, 'decisiones': []})
        assert r.status_code == 400 and 'filas.2.rubro' in r.json()['errores']
        assert 'filas.2.rubro' in js(f'A.erroresDelLote({j(r.json()["errores"])}, [])')

    def test_archivo_invalido_vuelve_al_campo(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        r = subir(client, empresa, f'apertura/{apertura_["id"]}/importar/', ac.PDF_RESPALDO, 'balance.pdf', tipo='saldos')
        assert r.status_code == 400 and r.json()['codigo'] == 'formato'
        errores = js(f'A.erroresDelArchivo(F.clasificar({{estado: 400, datos: {j(r.json())}}}))')
        assert errores == {'archivo': r.json()['errores']['archivo']} and errores['archivo']
        assert 'archivo' in nombres(leida().formularios['data-fp-importar'])
        assert leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['archivos'] == []   # ni lote ni archivo

    def test_un_respaldo_invalido_tambien(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = crear(client, empresa, SALDOS).json()['apertura']
        r = subir(client, empresa, f'apertura/{apertura_["id"]}/respaldos/', b'RIFF0000WEBPVP8 ', 'foto.webp', descripcion='Foto')
        assert r.status_code == 400 and 'WEBP' in r.json()['errores']['archivo'][0]
        assert js(f'A.erroresDelArchivo(F.clasificar({{estado: 400, datos: {j(r.json())}}}))') == r.json()['errores']


@con_node
class TestRevisarYConfirmar:

    def test_descuadrada_no_se_envia(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        r = en_revision(client, empresa, cuentas, haber_capital='9950')
        assert r.status_code == 409 and r.json()['codigo'] == 'apertura_desbalanceada'
        assert js(f'F.clasificar({{estado: 409, datos: {j(r.json())}}}).tipo') == 'conflicto'
        bloqueo = r.json()['bloqueos'][0]
        assert (bloqueo['diferencia'], js(f'A.arreglo({j(bloqueo)}, [])')) == ('50.00', None)

    def test_confirmar_con_la_excepcion_y_doble_confirmacion(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = en_revision(client, empresa, cuentas).json()['apertura']
        archivos = leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['archivos']
        assert js(f'A.necesitaExcepcion({j(apertura_)}, {j(archivos)})') is True
        sin = confirmacion(client, empresa, apertura_, {'revisado': True, 'nota': 'Revisada', 'aceptadas': []})
        assert sin.status_code == 400 and set(sin.json()['errores']) == {'excepcion_respaldo'}
        clave_ = clave()   # la del formulario: la misma en cada reintento
        corta = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': 'Llega después'},
                             clave_)
        assert corta.status_code == 400 and set(corta.json()['errores']) == {'excepcion_motivo'}
        assert set(sin.json()['errores']) | set(corta.json()['errores']) <= nombres(leida().formularios['data-fp-confirmar'])
        assert asientos(empresa) == 0
        bien = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': MOTIVO}, clave_)
        assert bien.status_code == 200 and bien.json()['repetido'] is False, bien.json()
        excepcion = bien.json()['apertura']['excepcion_respaldo']
        assert js(f'A.textoDeExcepcion({j(excepcion)}, F.formato.fechaHora)').endswith(': ' + MOTIVO)
        otra_vez = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': MOTIVO}, clave_)
        assert otra_vez.status_code == 200 and otra_vez.json()['repetido'] is True
        otra_clave = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': MOTIVO})
        assert otra_clave.status_code == 409 and otra_clave.json()['codigo'] == 'apertura_confirmada'
        assert asientos(empresa) == 1
        datos = leer(client, empresa, 'apertura/').json()
        assert js(f'A.pasoInicial({j(datos)})') == 'resultado' and datos['apertura']['excepcion_respaldo']['motivo'] == MOTIVO
        assert js(f'A.consultaDelDiario({j(datos["vigente"])})') == {'desde': '2025-12-31', 'hasta': '2025-12-31'}

    def test_confirmar_con_respaldo_no_pide_la_excepcion(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = en_revision(client, empresa, cuentas).json()['apertura']
        respaldo = subir(client, empresa, f'apertura/{apertura_["id"]}/respaldos/', ac.PDF_RESPALDO, 'balance-firmado.pdf',
                         descripcion='Balance firmado (ficticio)')
        assert respaldo.status_code == 201, respaldo.json()
        archivos = leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['archivos']
        assert js(f'A.necesitaExcepcion({j(apertura_)}, {j(archivos)})') is False
        de_mas = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': MOTIVO})
        assert de_mas.status_code == 400 and set(de_mas.json()['errores']) == {'excepcion_respaldo'}
        r = confirmacion(client, empresa, apertura_, {'revisado': True, 'nota': 'Revisada contra el balance', 'aceptadas': []})
        assert r.status_code == 200 and r.json()['apertura']['excepcion_respaldo'] is None
        assert r.json()['apertura']['asiento']['debe'] == '10000.00'

    def test_las_incompletas_se_aceptan_una_por_una(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        creada = crear(client, empresa, SALDOS).json()['apertura']
        mapeada = capturar(client, empresa, creada, [
            {'cuenta_id': cuentas['bancos'].pk, 'rubro': 'Bancos', 'debe': '5000', 'haber': ''},
            {'cuenta_id': cuentas['clientes'].pk, 'rubro': 'Clientes', 'debe': '5000', 'haber': ''},
            {'cuenta_id': cuentas['capital'].pk, 'rubro': 'Capital', 'debe': '', 'haber': '10000'}]).json()['apertura']
        apertura_ = enviar(client, empresa, f'apertura/{creada["id"]}/enviar/', {'version': mapeada['version']}).json()['apertura']
        validacion = enviar(client, empresa, f'apertura/{creada["id"]}/validar/', {'version': apertura_['version']}).json()
        ids = js(f'A.incompletas({j(validacion["advertencias"])})')
        with company_context(empresa):
            assert ids == ac.lineas_incompletas(empresa, Apertura.objects.get(pk=creada['id'])) and len(ids) == 2
        subir(client, empresa, f'apertura/{creada["id"]}/respaldos/', ac.PDF_RESPALDO, 'balance.pdf', descripcion='Balance')
        falta = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': ids[:1]})
        assert falta.status_code == 409 and falta.json()['codigo'] == 'auxiliar_incompleto' and falta.json()['lineas'] == ids[1:]
        r = confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [str(i) for i in ids]})
        assert r.status_code == 200, r.json()

    def test_devolver_y_descartar(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa)
        apertura_ = en_revision(client, empresa, cuentas).json()['apertura']
        sin_motivo = enviar(client, empresa, f'apertura/{apertura_["id"]}/devolver/', {'version': apertura_['version'], 'motivo': ''})
        assert sin_motivo.status_code == 400 and set(sin_motivo.json()['errores']) == {'motivo'}
        devuelta = enviar(client, empresa, f'apertura/{apertura_["id"]}/devolver/', {'version': apertura_['version'],
                          'motivo': 'Falta el respaldo del inventario'}).json()['apertura']
        assert devuelta['estado'] == 'borrador'
        historial = leer(client, empresa, f'apertura/{apertura_["id"]}/').json()['historial']
        assert historial[-1]['accion'] == 'devuelta' and historial[-1]['detalle']['motivo'] == 'Falta el respaldo del inventario'
        assert set(js('Object.keys(A.ACCIONES_DEL_HISTORIAL)')) >= {e['accion'] for e in historial}
        descartada = enviar(client, empresa, f'apertura/{apertura_["id"]}/descartar/', {'version': devuelta['version'],
                            'motivo': 'Se cargó con el balance equivocado'})
        assert descartada.status_code == 200 and descartada.json()['apertura']['estado'] == 'descartada'
        assert js(f'A.pasoInicial({j(leer(client, empresa, "apertura/").json())})') == 'elegir'


# ---------------------------------------------------------------- permisos y empresas

@con_node
class TestPermisosYEmpresas:

    def test_consulta_solo_lee(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        ac.apertura_en_revision(empresa, [(cuentas['caja'], '100.00', None), (cuentas['capital'], None, '100.00')])
        entrar(client, empresa, ROLE_READONLY)
        funcion = datos_de(client.get(PAGINA))['funciones']['apertura']
        datos = leer(client, empresa, 'apertura/').json()
        assert all(v is False for v in js(f'Object.values(A.acciones({j(funcion)}, {j(datos["capacidades"])}))'))
        negado = enviar(client, empresa, f'apertura/{datos["apertura"]["id"]}/validar/', {'version': datos['apertura']['version']})
        assert negado.status_code == 403 and js(f'F.clasificar({{estado: 403, datos: {j(negado.json())}}}).tipo') == 'permiso'

    def test_contador_prepara_y_confirma(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        entrar(client, empresa, ROLE_ACCOUNTANT)
        funcion = datos_de(client.get(PAGINA))['funciones']['apertura']
        assert js(f'A.acciones({j(funcion)}, {{}}).crear') is True
        apertura_ = en_revision(client, empresa, cuentas).json()['apertura']
        capacidades = leer(client, empresa, 'apertura/').json()['capacidades']
        acciones = js(f'A.acciones({j(funcion)}, {j(capacidades)})')
        assert (acciones['confirmar'], acciones['devolver'], acciones['editar'], acciones['respaldar']) == (True, True, False, True)
        assert apertura_['estado'] == 'en_revision'

    def test_la_pestana_de_la_empresa_anterior_no_escribe(self, client, empresa, empresa_b):
        """Tras cambiar de empresa en otra pestaña, lo que manda la pestaña vieja (la empresa en la consulta y en el
        cuerpo) es 409 `empresa_cambiada`, que el cliente común convierte en «Recargar la empresa activa»; nada cambia."""
        cuentas = ac.plan_minimo(empresa)
        ac.plan_minimo(empresa_b)
        usuario = entrar(client, empresa)
        apertura_ = en_revision(client, empresa, cuentas).json()['apertura']
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        assert client.post('/empresas/cambiar/', {'company': empresa_b.pk}).status_code in (200, 302)
        respuestas = [
            leer(client, empresa, 'apertura/'),
            enviar(client, empresa, 'apertura/', {**js(f'A.cuerpoDeCrear({j(SALDOS)})'), 'clave': clave()}),
            enviar(client, empresa, f'apertura/{apertura_["id"]}/validar/', {'version': apertura_['version']}),
            confirmacion(client, empresa, apertura_, {'revisado': True, 'aceptadas': [], 'excepcion': True, 'motivo': MOTIVO}),
            subir(client, empresa, f'apertura/{apertura_["id"]}/respaldos/', ac.PDF_RESPALDO, 'balance.pdf', descripcion='Balance'),
        ]
        for r in respuestas:
            assert r.status_code == 409 and r.json()['codigo'] == 'empresa_cambiada', r.content
        tipo = js(f'F.clasificar({{estado: 409, datos: {j(respuestas[0].json())}}})')
        assert (tipo['tipo'], tipo['recargar']) == ('empresa', True)
        with company_context(empresa):
            assert Apertura.objects.get().estado == 'en_revision' and Asiento.objects.count() == 0
        with company_context(empresa_b):
            assert not Apertura.objects.exists()
        # la apertura de A no se ve desde B ni con su id
        assert leer(client, empresa_b, f'apertura/{apertura_["id"]}/').status_code == 404
        assert leer(client, empresa_b, 'apertura/').json()['apertura'] is None

    def test_cada_empresa_su_apertura(self, client, empresa, empresa_b):
        cuentas_a, cuentas_b = ac.plan_minimo(empresa), ac.plan_minimo(empresa_b)
        usuario = entrar(client, empresa)
        a = en_revision(client, empresa, cuentas_a).json()['apertura']
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        b = en_revision(client, empresa_b, cuentas_b, haber_capital='9950')
        assert b.status_code == 409 and b.json()['codigo'] == 'apertura_desbalanceada'
        # una cuenta de A en la captura de B: 404, de otra empresa
        con_ajena = capturar(client, empresa_b, b.json()['apertura'], [{'cuenta_id': cuentas_a['caja'].pk, 'rubro': 'x', 'debe': '1', 'haber': ''}])
        assert con_ajena.status_code == 404 and 'lineas.0.cuenta_id' in con_ajena.json()['errores']
        assert leer(client, empresa_b, f'apertura/{a["id"]}/lineas/').status_code == 404
        with company_context(empresa):
            assert Apertura.objects.get().pk == a['id']
