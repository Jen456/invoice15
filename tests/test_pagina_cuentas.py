"""Pantallas del plan de cuentas (paquete U1): /contabilidad/cuentas/ y /contabilidad/cuentas/importar/.

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de estas dos:

- los formularios llevan los nombres de campo y los valores de la API (C2 y C3 del contrato v9) y del modelo, y ninguno
  que la API no lea;
- las rutas que consume el JavaScript (cuentas_comun.js, `RUTAS`) son las de C2 y C3;
- lo que arma el JavaScript (el alta, la clase y el auxiliar después del alta, un cambio, el mapeo y la confirmación) lo
  acepta la API real, y lo que la API responde a un archivo inválido (P9: `errores.archivo`), a un 413 de nginx y a la
  vista previa es lo que la pantalla pinta (con Node; sin él se omiten);
- con dos empresas, la pantalla de una ni ve ni cambia lo de la otra, y lo que envía la pestaña de la empresa anterior
  después de un cambio de empresa es 409 `empresa_cambiada` (en PostgreSQL, con la seguridad por filas:
  `pytest_pg.sh … tests/test_pagina_cuentas.py`);
- la hoja propia, toda bajo la raíz de su página.

Cómo se ven y se usan de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada) lo comprueba el guion de
navegador de contable/entrega-recorrido/registros-u1/. Datos ficticios."""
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
from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import resolve

from core.contabilidad import importar_cuentas, lectura_tabular, paginas
from core.contabilidad.models import (AUXILIARES_CUENTA, CLASES_CUENTA, CODIGO_CUENTA_MAX, DUPLICADAS_IMPORTACION,
                                      NOMBRE_CUENTA_MAX, TIPOS_CUENTA, Cuenta, ImportacionCuentas)
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE = JS / 'cuentas_comun.js', JS / 'api.js'
CUENTAS, IMPORTAR = '/contabilidad/cuentas/', '/contabilidad/cuentas/importar/'
API = '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
# Lo que lee la API de cada envío (core/contabilidad/cuentas.py: `crear` y `_cambios`; `motivo`, opcional, lo lee la
# trazabilidad del auxiliar de P8 y, sin ella, el PATCH lo ignora).
CAMPOS_DEL_ALTA = {'codigo', 'nombre', 'tipo', 'padre_id'}
CAMPOS_DEL_CAMBIO = {'nombre', 'tipo', 'padre_id', 'clase', 'auxiliar', 'activa', 'motivo'}
_claves = count(1)


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la página, por el atributo `data-fp-…` del formulario: `{form: [control]}`, con
    cada control `{etiqueta, atributos, opciones: [(valor, texto)]}`. Y los `data-campo` de cada formulario."""

    def __init__(self):
        super().__init__()
        self.formularios, self.actual, self.opcion, self.select = {}, None, None, None

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == 'form':
            nombre = next((k for k in a if k.startswith('data-fp-')), None)
            self.actual = nombre
            self.formularios[nombre] = []
            return
        if self.actual is None:
            return
        if etiqueta in ('input', 'select', 'textarea') or 'data-campo' in a:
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


def opciones(control):
    return [tuple(o) for o in control['opciones']]


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u1.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def pagina(client, url):
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def enviar(client, empresa, ruta, datos, metodo='post'):
    return getattr(client, metodo)(f'{API}{ruta}?empresa={empresa.pk}', json.dumps({**datos, 'empresa': empresa.pk}),
                                   content_type='application/json')


def subir(client, empresa, contenido, nombre='plan.csv'):
    return client.post(f'{API}cuentas/importar/?empresa={empresa.pk}', {
        'empresa': empresa.pk, 'clave': f'u1-subida-{next(_claves):05d}',
        'archivo': SimpleUploadedFile(nombre, contenido, content_type='application/octet-stream')})


def js(expresion):
    """Evalúa `expresion` en Node con `C` = cuentas_comun.js y `A` = api.js (el cliente común) y devuelve su JSON."""
    guion = (f'const C = require({json.dumps(str(COMUN))}); const A = require({json.dumps(str(CLIENTE))});'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(salida.stdout)


def clasificada(respuesta):
    """La respuesta HTTP de la API como la ve la pantalla: `FpContable.clasificar` (api.js) con su estado y su JSON."""
    datos = respuesta.json() if 'json' in respuesta['Content-Type'] else None
    return f'A.clasificar({json.dumps({"estado": respuesta.status_code, "datos": datos})})'


def codigo_sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


# ---------------------------------------------------------------- las plantillas

class TestPlanDeCuentas:

    def test_la_pagina_carga_su_logica_su_guion_y_su_hoja(self, client, empresa):
        entrar(client, empresa)
        html = pagina(client, CUENTAS)
        assert 'data-fp-esqueleto' not in html   # ya no es el esqueleto de P0
        assert html.index('contabilidad/js/api.js') < html.index('contabilidad/js/cuentas_comun.js') \
            < html.index('contabilidad/js/cuentas.js')
        assert 'contabilidad/css/cuentas.css' in html and finders.find('contabilidad/css/cuentas.css')
        for marca in ('data-fp-lista', 'data-fp-editor', 'data-fp-filas', 'data-fp-buscar', 'data-fp-clasificar',
                      'data-accion="nueva"', 'data-accion="importar"', 'data-fp-vacio', 'data-fp-editor-mensaje'):
            assert marca in html, marca

    def test_el_formulario_de_la_cuenta_usa_los_campos_de_la_api(self, client, empresa):
        entrar(client, empresa)
        campos = por_nombre(formularios_de(pagina(client, CUENTAS))['data-fp-cuenta'])
        assert set(campos) == CAMPOS_DEL_ALTA | CAMPOS_DEL_CAMBIO
        assert campos['codigo']['atributos']['maxlength'] == str(CODIGO_CUENTA_MAX)
        assert campos['nombre']['atributos']['maxlength'] == str(NOMBRE_CUENTA_MAX)
        assert campos['motivo']['atributos']['maxlength'] == '300'   # MOTIVO_MAX de la trazabilidad del auxiliar (P8)
        assert campos['activa']['atributos']['type'] == 'checkbox'
        assert {valor for valor, _ in opciones(campos['tipo'])} == {valor for valor, _ in TIPOS_CUENTA}
        # Clase y auxiliar: los valores y los nombres del modelo, con «sin clase» y «sin auxiliar» (vacío) primero.
        assert opciones(campos['clase']) == list(CLASES_CUENTA)
        assert opciones(campos['auxiliar']) == list(AUXILIARES_CUENTA)
        assert opciones(campos['padre_id'])[0][0] == ''   # la raíz; los grupos los pone el guion

    def test_clasificar_pide_una_clase_y_los_descendientes(self, client, empresa):
        entrar(client, empresa)
        campos = por_nombre(formularios_de(pagina(client, CUENTAS))['data-fp-clasificar'])
        assert set(campos) == {'clase', 'incluir_descendientes'}
        assert opciones(campos['clase']) == [c for c in CLASES_CUENTA if c[0]]   # clasificar es declarar: vacía no vale
        assert campos['incluir_descendientes']['atributos']['type'] == 'checkbox'

    def test_sin_clase_frena_la_apertura_solo_si_una_linea_va_a_esa_cuenta(self, client, empresa):
        """Lo que dicen la ayuda de la clase y la cifra «De movimiento sin clase» es lo que hace el servidor: el bloqueo
        `cuenta_sin_clase` de la apertura mira las cuentas de sus líneas, no todo el plan. Una cuenta de movimiento sin
        clase que no está en la apertura no impide enviarla a revisión."""
        plan = ac.plan_minimo(empresa)
        with company_context(empresa):
            Cuenta.objects.create(codigo='7.1', nombre='Otra cuenta', tipo='movimiento', clase='')
        apertura = ac.apertura_en_revision(empresa, [(plan['bancos'], '100.00', None), (plan['capital'], None, '100.00')])
        assert apertura.estado == 'en_revision'
        entrar(client, empresa)
        ayuda = re.search(r'id="fpCuentaClaseAyuda"[^>]*>([^<]*)<', pagina(client, CUENTAS)).group(1)
        assert ayuda.endswith('Si esta cuenta lleva saldo en la apertura, sin clase la apertura no se puede enviar a revisión.')
        assert "'Si una línea de la apertura va a una cuenta sin clase, la apertura no se envía a revisión.'" in \
            (JS / 'cuentas.js').read_text(encoding='utf-8')   # la nota de la cifra

    def test_la_busqueda_va_por_la_api(self, client, empresa):
        entrar(client, empresa)
        campos = por_nombre(formularios_de(pagina(client, CUENTAS))['data-fp-buscar'])
        assert campos['q']['atributos']['maxlength'] == '200'   # cuentas.BUSQUEDA_MAX
        assert {valor for valor, _ in opciones(campos['filtro'])} == {'activas', 'todas', 'sin_clase', 'inactivas'}


class TestImportacion:

    def test_la_pagina_carga_su_logica_su_guion_y_su_hoja(self, client, empresa):
        entrar(client, empresa, ROLE_ACCOUNTANT)
        html = pagina(client, IMPORTAR)
        assert 'data-fp-esqueleto' not in html
        assert html.index('contabilidad/js/api.js') < html.index('contabilidad/js/cuentas_comun.js') \
            < html.index('contabilidad/js/cuentas_importar.js')
        assert 'contabilidad/css/cuentas.css' in html
        for paso in ('subir', 'columnas', 'revisar', 'resultado'):
            assert f'data-fp-paso="{paso}"' in html

    def test_el_archivo_se_sube_en_el_campo_que_lee_la_api(self, client, empresa):
        entrar(client, empresa)
        controles = formularios_de(pagina(client, IMPORTAR))
        campos = por_nombre(controles['data-fp-subir'])
        assert set(campos) == {'archivo'}
        archivo = campos['archivo']['atributos']
        assert archivo['type'] == 'file'
        aceptados = set(archivo['accept'].split(','))
        assert set(paginas.LIMITES['tabla']['extensiones']) <= aceptados and '.xls' not in aceptados   # no se lee .xls

    def test_un_select_por_cada_dato_del_mapeo(self, client, empresa):
        entrar(client, empresa)
        controles = formularios_de(pagina(client, IMPORTAR))['data-fp-mapeo']
        assert [c['atributos']['name'] for c in controles if c['etiqueta'] == 'select'] == list(importar_cuentas.CAMPOS)

    def test_las_cuentas_repetidas_con_las_dos_opciones_de_la_api(self, client, empresa):
        entrar(client, empresa)
        controles = formularios_de(pagina(client, IMPORTAR))['data-fp-confirmar']
        radios = [c['atributos'] for c in controles if c['atributos'].get('type') == 'radio']
        assert [r['value'] for r in radios] == [valor for valor, _ in DUPLICADAS_IMPORTACION]
        # El error de `duplicadas` va junto al grupo (data-campo), no tras el primer botón: los botones no se llaman así.
        assert any(c['atributos'].get('data-campo') == 'duplicadas' for c in controles)
        assert all(r['name'] != 'duplicadas' for r in radios)


class TestGuiones:

    def test_las_rutas_del_guion_son_las_de_c2_y_c3(self):
        bloque = re.search(r'const RUTAS = \{(.*?)\};', COMUN.read_text(encoding='utf-8'), re.S).group(1)
        rutas = dict(re.findall(r"(\w+): '([^']+)'", bloque))
        esperadas = {'cuentas': 'contabilidad_cuentas', 'cuenta': 'contabilidad_cuenta',
                     'clasificar': 'contabilidad_cuentas_clasificar', 'importar': 'contabilidad_cuentas_importar',
                     'lote': 'contabilidad_cuentas_importacion', 'mapeo': 'contabilidad_cuentas_importacion_mapeo',
                     'confirmar': 'contabilidad_cuentas_importacion_confirmar'}
        assert set(rutas) == set(esperadas)
        for nombre, ruta in rutas.items():
            assert resolve(API + ruta.replace('{id}', '1')).url_name == esperadas[nombre], nombre

    def test_los_datos_del_mapeo_son_los_de_la_importacion(self):
        lista = re.search(r'const CAMPOS_DEL_MAPEO = \[([^\]]*)\]', COMUN.read_text(encoding='utf-8')).group(1)
        assert re.findall(r"'(\w+)'", lista) == list(importar_cuentas.CAMPOS)

    @pytest.mark.parametrize('guion', ['cuentas.js', 'cuentas_importar.js'])
    def test_las_pantallas_piden_las_rutas_por_su_nombre(self, guion):
        """Ninguna ruta de la API escrita a mano en la pantalla: todas salen de RUTAS (la prueba de arriba las fija)."""
        codigo = codigo_sin_comentarios(JS / guion)
        assert not re.search(r"'cuentas/", codigo), guion
        assert 'C.ruta(' in codigo and 'window.FpCuentas' in codigo

    def test_los_cambios_van_en_patch_y_el_archivo_en_multipart(self):
        plan, importar = codigo_sin_comentarios(JS / 'cuentas.js'), codigo_sin_comentarios(JS / 'cuentas_importar.js')
        assert "metodo: 'PATCH'" in plan and "C.ruta('cuenta'" in plan and "C.ruta('clasificar')" in plan
        assert "fp.subir(C.ruta('importar')" in importar and 'C.erroresDelArchivo(' in importar


class TestHoja:

    def test_todo_bajo_la_raiz_de_su_pagina(self):
        hoja = (RAIZ / 'static/contabilidad/css/cuentas.css').read_text(encoding='utf-8')
        sin_comentarios = re.sub(r'/\*.*?\*/', '', hoja, flags=re.S)
        selectores = re.findall(r'([^{}]+)\{', sin_comentarios)
        assert selectores
        for selector in selectores:
            for parte in selector.split(','):
                parte = parte.strip()
                assert parte.startswith(('.fp-cuentas ', '.fp-cuentas-importar ', '@')), parte


# ---------------------------------------------------------------- lo que arma el guion, contra la API real

@con_node
class TestConLaApi:

    def test_el_alta_y_su_clase_y_auxiliar_los_acepta_la_api(self, client, empresa):
        entrar(client, empresa)
        grupo = js("C.datosDelAlta({codigo: '1', nombre: 'ACTIVO', tipo: 'grupo', padre_id: '', clase: 'activo'})")
        assert grupo == {'codigo': '1', 'nombre': 'ACTIVO', 'tipo': 'grupo', 'padre_id': None}
        r = enviar(client, empresa, 'cuentas/', {**grupo, 'clave': 'u1-alta-grupo-1'})
        assert r.status_code == 201, r.content
        activo = r.json()['cuenta']
        valores = {'codigo': '1.1.02', 'nombre': 'Bancos', 'tipo': 'movimiento', 'padre_id': str(activo['id']),
                   'clase': 'activo', 'auxiliar': 'banco'}
        alta = js(f'C.datosDelAlta({json.dumps(valores)})')
        r = enviar(client, empresa, 'cuentas/', {**alta, 'clave': 'u1-alta-bancos-1'})
        assert r.status_code == 201, r.content
        bancos = r.json()['cuenta']
        assert (bancos['padre_id'], bancos['clase'], bancos['auxiliar']) == (activo['id'], '', '')   # el alta no los lee
        resto = js(f'C.clasificacionDelAlta({json.dumps(valores)})')
        r = enviar(client, empresa, f'cuentas/{bancos["id"]}/', {**resto, 'version': bancos['version']}, 'patch')
        assert r.status_code == 200, r.content
        assert (r.json()['cuenta']['clase'], r.json()['cuenta']['auxiliar'], r.json()['cuenta']['version']) == ('activo', 'banco', 2)

    def test_un_cambio_manda_solo_lo_que_cambio(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        lista = client.get(f'{API}cuentas/?empresa={empresa.pk}').json()['cuentas']
        caja = next(c for c in lista if c['codigo'] == '1.1.01')
        formulario = {'codigo': caja['codigo'], 'nombre': f' {caja["nombre"]} ', 'tipo': caja['tipo'],
                      'padre_id': str(caja['padre_id']), 'clase': caja['clase'], 'auxiliar': caja['auxiliar'],
                      'activa': True, 'motivo': ''}
        assert js(f'C.cambios({json.dumps(caja)}, {json.dumps(formulario)})') == {}   # nada que enviar
        datos = js(f'C.cambios({json.dumps(caja)}, {json.dumps({**formulario, "nombre": "Caja general", "clase": "activo", "activa": False})})')
        assert datos == {'nombre': 'Caja general', 'activa': False}
        r = enviar(client, empresa, f'cuentas/{caja["id"]}/', {**datos, 'version': caja['version']}, 'patch')
        assert r.status_code == 200, r.content
        assert (r.json()['cuenta']['nombre'], r.json()['cuenta']['activa']) == ('Caja general', False)

    def test_pasar_a_grupo_una_cuenta_con_auxiliar(self, client, empresa):
        """El guion vacía el auxiliar en el mismo envío: sin eso, la API rechaza el cambio (un grupo no lleva auxiliar)."""
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        lista = client.get(f'{API}cuentas/?empresa={empresa.pk}').json()['cuentas']
        bancos = next(c for c in lista if c['codigo'] == '1.1.02')
        sin_vaciar = enviar(client, empresa, f'cuentas/{bancos["id"]}/', {'tipo': 'grupo', 'version': bancos['version']}, 'patch')
        assert sin_vaciar.status_code == 400 and 'auxiliar' in sin_vaciar.json()['errores']
        datos = js(f"C.cambios({json.dumps(bancos)}, {{tipo: 'grupo', auxiliar: 'banco'}})")
        assert datos == {'tipo': 'grupo', 'auxiliar': ''}
        r = enviar(client, empresa, f'cuentas/{bancos["id"]}/', {**datos, 'version': bancos['version']}, 'patch')
        assert r.status_code == 200, r.content
        assert (r.json()['cuenta']['tipo'], r.json()['cuenta']['auxiliar']) == ('grupo', '')

    def test_subir_mapear_y_confirmar_con_lo_que_arma_la_pantalla(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        contenido = 'Cuenta;Descripción;Grupo\r\n1;ACTIVO;G\r\n1.1.06;Caja chica;M\r\n1.1.07;Fondo rotativo;X\r\n'.encode()
        r = subir(client, empresa, contenido)
        assert r.status_code == 200, r.content
        lote = r.json()['lote']
        # «Grupo» no es un encabezado que se reconozca: el tipo queda sin columna y el filtro abre en lo que hay.
        assert lote['columnas']['tipo'] is None
        assert js(f'C.filtroInicial({json.dumps(lote)})') == 'todas'
        cuerpo = js(f"C.cuerpoDelMapeo({{codigo: 'Cuenta', nombre: 'Descripción', padre: '', tipo: 'Grupo', clase: ''}})")
        assert cuerpo == {'codigo': 'Cuenta', 'nombre': 'Descripción', 'padre': None, 'tipo': 'Grupo', 'clase': None}
        r = enviar(client, empresa, f'cuentas/importar/{lote["id"]}/mapeo/', cuerpo)
        assert r.status_code == 200, r.content
        lote = r.json()['lote']
        assert lote['resumen'] == {'validas': 1, 'con_error': 1, 'duplicadas': 1, 'faltan_columnas': [], 'texto': None}
        assert js(f'C.filtroInicial({json.dumps(lote)})') == 'error'
        assert js(f'C.filasDe({json.dumps(lote)}, "error")')[0]['errores'] == [
            'Tipo no reconocido («X»): escribe grupo o movimiento.']
        assert js(f'C.confirmable({json.dumps(lote)})')['puede'] is False
        # Corregido el archivo: se confirma con la elección de las repetidas.
        r = subir(client, empresa, contenido.replace(b';X\r\n', b';M\r\n'))
        lote = enviar(client, empresa, f'cuentas/importar/{r.json()["lote"]["id"]}/mapeo/', cuerpo).json()['lote']
        assert js(f'C.confirmable({json.dumps(lote)})') == {'puede': True, 'texto': ''}
        assert js(f'C.textoDelBoton({json.dumps(lote)})') == 'Crear 2 cuentas'
        r = enviar(client, empresa, f'cuentas/importar/{lote["id"]}/confirmar/', {'duplicadas': 'omitir', 'clave': 'u1-confirma-1'})
        assert r.status_code == 200, r.content
        assert js(f'C.textoDelResultado({json.dumps(r.json()["lote"])})') == 'Se crearon 2 cuentas y se omitió 1 que ya existía.'

    def test_sin_eleccion_de_repetidas_el_error_va_al_grupo_de_botones(self, client, empresa):
        ac.plan_minimo(empresa)
        entrar(client, empresa)
        lote = subir(client, empresa, 'Código;Nombre\r\n1;ACTIVO\r\n1.1.06;Caja chica\r\n'.encode()).json()['lote']
        r = enviar(client, empresa, f'cuentas/importar/{lote["id"]}/confirmar/', {'duplicadas': None, 'clave': 'u1-confirma-2'})
        assert r.status_code == 400 and set(r.json()['errores']) == {'duplicadas'}
        # FpContable.pintarErrores lo pone junto a `[data-campo="duplicadas"]` (el grupo de opciones de la plantilla).
        html = pagina(client, IMPORTAR)
        assert re.search(r'<fieldset[^>]*data-campo="duplicadas"', html) and 'name="duplicadas"' not in html

    @pytest.mark.parametrize('caso', ['codificacion', 'separador', 'grande', 'sin_archivo', 'xls'])
    def test_un_archivo_invalido_se_pinta_junto_a_su_campo(self, client, empresa, caso):
        """La respuesta real de la API a un archivo inválido, clasificada por el cliente común, deja en `archivo` el mismo
        texto que dice el servidor (P9: `errores.archivo`): la pantalla lo pinta ahí y no toca el resto del formulario."""
        entrar(client, empresa)
        contenidos = {'codificacion': 'Código;Nombre\r\n1;Año\r\n'.encode('cp1252'),
                      'separador': 'Código\tNombre\r\n1\tActivo\r\n'.encode(),
                      'grande': b'Codigo;Nombre\r\n' + b'1;' + b'x' * (lectura_tabular.MAX_BYTES + 1) + b'\r\n',
                      'xls': b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\0' * 512}
        if caso == 'sin_archivo':
            r = client.post(f'{API}cuentas/importar/?empresa={empresa.pk}', {'empresa': empresa.pk, 'clave': 'u1-sin-archivo'})
        else:
            r = subir(client, empresa, contenidos[caso], 'plan.xls' if caso == 'xls' else 'plan.csv')
        assert r.status_code == 400
        texto = r.json()['errores']['archivo']
        assert js(f'C.erroresDelArchivo({clasificada(r)})') == {'archivo': texto}
        assert js(f'{clasificada(r)}.tipo') == 'validacion'

    def test_dos_empresas_cada_pantalla_ve_y_cambia_solo_lo_suyo(self, client, empresa, empresa_b):
        """La lista que pinta la pantalla de una empresa no trae nada de la otra, y un cambio armado por el guion con el id
        de una cuenta de la otra es 404, que la pantalla trata como «no existe» (con PostgreSQL, la seguridad por filas)."""
        plan_a = ac.plan_minimo(empresa)
        ac.plan_minimo(empresa_b)
        entrar(client, empresa_b)
        lista = client.get(f'{API}cuentas/?empresa={empresa_b.pk}').json()['cuentas']
        assert len(lista) == len(ac.PLAN_MINIMO) and not {c['id'] for c in lista} & {c.pk for c in plan_a.values()}
        caja = plan_a['caja']
        ajena = {'id': caja.pk, 'codigo': caja.codigo, 'nombre': caja.nombre, 'padre_id': caja.padre_id, 'tipo': caja.tipo,
                 'activa': True, 'clase': caja.clase, 'auxiliar': caja.auxiliar, 'hijas': 0, 'version': caja.version}
        datos = js(f"C.cambios({json.dumps(ajena)}, {{nombre: 'Caja de otra empresa'}})")
        r = enviar(client, empresa_b, f'cuentas/{caja.pk}/', {**datos, 'version': caja.version}, 'patch')
        assert (r.status_code, r.json()['codigo']) == (404, 'cuenta')
        assert js(f'{clasificada(r)}.tipo') == 'no_existe'
        with company_context(empresa):
            assert Cuenta.objects.get(pk=caja.pk).nombre == 'Caja'

    def test_un_envio_de_la_pestana_de_otra_empresa_es_409_y_no_se_pinta_en_el_archivo(self, client, empresa, empresa_b):
        """Cambio de empresa: la pestaña de DEMOSTRACIÓN envía (alta y subida) después de que otra pestaña pasó a OTRA-DEMO.
        La API responde 409 `empresa_cambiada` sin guardar nada; la pantalla ofrece recargar la empresa activa y no lo
        toma por un error del archivo."""
        usuario = entrar(client, empresa)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        alta = js("C.datosDelAlta({codigo: '9', nombre: 'Cuenta ficticia', tipo: 'grupo', padre_id: ''})")
        r = enviar(client, empresa, 'cuentas/', {**alta, 'clave': 'u1-otra-pestana-1'})   # la empresa de su pestaña: A
        subida = subir(client, empresa, 'Código;Nombre\r\n9;Cuenta ficticia\r\n'.encode())
        for respuesta in (r, subida):
            assert (respuesta.status_code, respuesta.json()['codigo']) == (409, 'empresa_cambiada')
            assert js(f'(r => [r.tipo, r.recargar])({clasificada(respuesta)})') == ['empresa', True]
        assert js(f'C.erroresDelArchivo({clasificada(subida)})') is None
        for una in (empresa, empresa_b):
            with company_context(una):
                assert not Cuenta.objects.exists() and not ImportacionCuentas.objects.exists()

    def test_el_413_de_nginx_tambien_se_pinta_en_el_archivo(self):
        texto = js("A.TEXTOS.grande")
        assert js("C.erroresDelArchivo(A.clasificar({estado: 413, datos: null}))") == {'archivo': [texto]}
