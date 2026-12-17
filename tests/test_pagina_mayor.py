"""Pantallas del libro mayor y del balance de comprobación (paquete U5): /contabilidad/mayor/ y /contabilidad/balance/,
sobre la API de P5 (core/contabilidad/vistas_mayor.py y mayor.py).

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de estas dos:

- los filtros se llaman como la consulta que lee la API (y ninguno más), los tipos y terceros del guion son los del modelo
  y las rutas del guion (mayor_comun.js, `RUTAS`) son las del servidor;
- el mayor lee `?cuenta=&desde=&hasta=` de la URL (los enlaces que arman el diario y la ficha del asiento, U3, y el
  asistente de apertura, U2) y no pide nada sin cuenta; el saldo inicial de la apertura es `apertura.debe −
  apertura.haber` (también con una apertura sustituida: reverso y otra apertura), con su frase según dónde cae el corte;
  con filtro de tercero, en lugar de la frase, el aviso `tercero_sin_apertura`; la paginación sigue el saldo corrido;
- el balance de comprobación cuadrado con la marca de provisional y sus causas (`pendientes_de_confirmar` con su enlace a
  los borradores, `motor_pendiente`); las columnas de la apertura solo con el corte en el rango; cada cuenta de
  movimiento enlaza a su mayor del mismo rango y ese mayor termina en el saldo de la fila (mayor = balance);
- quién lo ve (Propietario, Contador, Consulta; con el plan vencido, también) y quién no (Vendedor);
- con dos empresas, una no ve el libro de la otra, y la pestaña de la empresa anterior recibe 409 `empresa_cambiada` (en
  PostgreSQL, con la seguridad por filas: `pytest_pg.sh … tests/test_pagina_mayor.py`);
- la hoja propia, toda bajo la raíz de su página.

Cómo se ven y se usan de verdad (360 y 1280 px, errores, sesión caducada, empresa cambiada) lo comprueba el guion de
navegador de contable/entrega-recorrido/registros-u5/. Datos ficticios."""
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from itertools import count
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.staticfiles import finders
from django.urls import resolve
from django.utils import timezone

from core.contabilidad import mayor, paginacion, paginas, vistas_mayor
from core.contabilidad.modelos_libro import TIPOS_ASIENTO, TIPOS_TERCERO
from core.suscripciones.models import SubscriptionPeriod
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, Membership
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE, LIBRO = JS / 'mayor_comun.js', JS / 'api.js', JS / 'libro_comun.js'
HOJA = RAIZ / 'static/contabilidad/css/mayor.css'
API = '/contabilidad/api/'
MAYOR, BALANCE = '/contabilidad/mayor/', '/contabilidad/balance/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
PAGINAS = {'mayor': 'fpMayor', 'balance': 'fpBalance'}
CORTE = date(2025, 12, 31)
ENERO = {'desde': '2026-01-01', 'hasta': '2026-01-31'}
_claves = count(1)


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la página, por su atributo `data-fp-…`."""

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


def filtros_de(html):
    lector = Formularios()
    lector.feed(html)
    return {c['atributos']['name']: c for c in lector.formularios['data-fp-filtros'] if 'name' in c['atributos']}


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u5m.{empresa.pk}.{rol.lower()}.{next(_claves)}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def pagina(client, url):
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.content.decode()


def leer(client, empresa, ruta, **consulta):
    return client.get(f'{API}{ruta}', {**consulta, 'empresa': empresa.pk})


def datos(client, empresa, ruta, **consulta):
    r = leer(client, empresa, ruta, **consulta)
    assert r.status_code == 200, r.content
    return r.json()


def js(expresion):
    """Evalúa `expresion` en Node con `M` = mayor_comun.js, `C` = api.js (el cliente común; `F` su formato) y `L` =
    libro_comun.js (U3, el que arma los enlaces al mayor), y devuelve su JSON."""
    guion = (f'const M = require({json.dumps(str(COMUN))}); const C = require({json.dumps(str(CLIENTE))});'
             f'const L = require({json.dumps(str(LIBRO))}); const F = C.formato;'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(salida.stdout)


def clasificada(respuesta):
    datos_ = respuesta.json() if 'json' in respuesta['Content-Type'] else None
    return f'C.clasificar({json.dumps({"estado": respuesta.status_code, "datos": datos_})})'


def codigo_sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


def rutas_del_guion():
    bloque = re.search(r'const RUTAS = \{(.*?)\};', COMUN.read_text(encoding='utf-8'), re.S).group(1)
    return dict(re.findall(r"(\w+): '([^']+)'", bloque))


def url(codigo, consulta=None):
    partes = [f'{k}={v}' for k, v in (consulta or {}).items() if v not in (None, '')]
    return paginas.URLS[codigo] + ('?' + '&'.join(partes) if partes else '')


def escena(empresa):
    """La apertura didáctica de C6-A §4 confirmada al 31/12/2025 con su cartera inicial; en enero de 2026, el cobro de 500
    de la factura de 2 000 (Bancos / Clientes, con su tercero) y el asiento manual de 100 (Bancos / Capital social)."""
    plan = ac.plan_minimo(empresa)
    cartera = ac.apertura_con_cartera(empresa, plan)
    aplicacion, cobro = ac.cobro_contabilizado(empresa, cartera['facturas'][0], '500.00', plan['bancos'], fecha=date(2026, 1, 10))
    manual = ac.asiento_manual(empresa, [(plan['bancos'], 100, 0), (plan['capital'], 0, 100)], fecha=date(2026, 1, 15),
                               concepto='Aporte de capital', confirmado=True)
    return {'plan': plan, 'cartera': cartera, 'cobro': cobro, 'manual': manual.asiento}


def del_mayor(client, empresa, valores, extra=None, pagina_=1):
    """GET mayor/ con la consulta que arma la pantalla (FpMayor.consultaDelMayor) con esos valores del formulario."""
    consulta = js(f'M.consultaDelMayor({json.dumps(valores)}, {json.dumps(extra or {})}, {pagina_})')
    assert 'empresa' not in consulta
    return datos(client, empresa, 'mayor/', **consulta)


# ---------------------------------------------------------------- plantillas, guiones y hoja

class TestPlantillas:

    @pytest.mark.parametrize('codigo', list(PAGINAS))
    def test_cada_pagina_carga_su_logica_su_guion_y_su_hoja(self, client, empresa, codigo):
        entrar(client, empresa)
        html = pagina(client, url(codigo))
        comun = html.index('contabilidad/js/mayor_comun.js')
        assert html.index('contabilidad/js/api.js') < comun < html.index(f'contabilidad/js/{codigo}.js')
        assert re.search(r'<script src="[^"]*mayor_comun\.js" defer>', html)
        assert 'contabilidad/css/mayor.css' in html and f'id="{PAGINAS[codigo]}"' in html
        assert 'data-fp-esqueleto' not in html
        for archivo in ('contabilidad/js/mayor_comun.js', 'contabilidad/css/mayor.css'):
            assert finders.find(archivo), archivo

    def test_los_filtros_del_mayor_son_los_de_la_api(self, client, empresa):
        """Cada filtro se llama como lo lee GET mayor/ (un valor malo en cada uno vuelve con su error en ese campo) y los
        tipos de tercero son los del modelo."""
        entrar(client, empresa)
        filtros = filtros_de(pagina(client, MAYOR))
        assert set(filtros) == {'cuenta', 'desde', 'hasta', 'tercero_tipo', 'tercero_identificacion'}
        assert filtros['desde']['atributos']['type'] == filtros['hasta']['atributos']['type'] == 'date'
        assert [tuple(o) for o in filtros['tercero_tipo']['opciones'][1:]] == [t for t in TIPOS_TERCERO if t[0]]
        assert filtros['tercero_identificacion']['atributos']['maxlength'] == str(vistas_mayor.IDENTIFICACION_MAX)
        r = leer(client, empresa, 'mayor/', cuenta='abc', desde='31/12/2025', hasta='x', tercero_tipo='socio',
                 tercero_identificacion='1' * 21)
        assert r.status_code == 400 and set(r.json()['errores']) == set(filtros)

    def test_los_filtros_del_balance_son_los_de_la_api(self, client, empresa):
        entrar(client, empresa)
        filtros = filtros_de(pagina(client, BALANCE))
        assert set(filtros) == {'desde', 'hasta', 'nivel', 'solo_con_saldo'}
        assert filtros['solo_con_saldo']['atributos'] == {'type': 'checkbox', 'id': 'fpBalanceSoloConSaldo',
                                                          'name': 'solo_con_saldo', 'value': '1', 'class': 'form-check-input'}
        r = leer(client, empresa, 'balance/', desde='x', hasta='y', nivel='0', solo_con_saldo='quizas')
        assert r.status_code == 400 and set(r.json()['errores']) == set(filtros)

    def test_las_rutas_del_guion_son_las_del_servidor(self):
        esperadas = {'mayor': 'contabilidad_mayor', 'balance': 'contabilidad_balance', 'cuentas': 'contabilidad_cuentas'}
        rutas = rutas_del_guion()
        assert set(rutas) == set(esperadas)
        for nombre, nombre_de_ruta in esperadas.items():
            assert resolve(API + rutas[nombre]).url_name == nombre_de_ruta, nombre

    @pytest.mark.parametrize('guion', ['mayor.js', 'balance.js'])
    def test_las_pantallas_piden_las_rutas_por_su_nombre(self, guion):
        codigo = codigo_sin_comentarios(JS / guion)
        assert not re.search(r"'(?:mayor|balance|cuentas)/", codigo), guion
        assert 'M.ruta(' in codigo and 'window.FpMayor' in codigo

    def test_sin_cuenta_el_mayor_no_se_pide_y_dice_lo_mismo_que_la_api(self, client, empresa):
        """Sin cuenta la API responde 400 «Elige la cuenta del mayor.»: la pantalla no la pide y pinta ese mismo texto."""
        assert f"cuenta: ['{vistas_mayor.TEXTOS['sin_cuenta']}']" in codigo_sin_comentarios(JS / 'mayor.js')
        entrar(client, empresa)
        r = leer(client, empresa, 'mayor/')
        assert r.status_code == 400 and r.json()['errores'] == {'cuenta': [vistas_mayor.TEXTOS['sin_cuenta']]}

    @con_node
    def test_tipos_estados_y_terceros_del_guion_son_los_del_modelo(self):
        assert js('Object.entries(M.TIPOS)') == [list(t) for t in TIPOS_ASIENTO]
        assert js('Object.entries(M.TERCEROS)') == [list(t) for t in TIPOS_TERCERO if t[0]]
        assert set(js('Object.keys(M.ESTADOS)')) == {'reversado', 'reverso'}   # los de mayor._estado, menos `vigente`
        assert 1 <= js('M.POR_PAGINA') <= paginacion.POR_PAGINA_MAX

    @con_node
    def test_los_filtros_de_la_url_son_los_de_la_api(self):
        assert js('M.FILTROS_MAYOR') == ['cuenta', 'desde', 'hasta', 'tercero_tipo', 'tercero_id', 'tercero_identificacion',
                                         'pagina']
        assert js('M.FILTROS_BALANCE') == ['desde', 'hasta', 'nivel', 'solo_con_saldo']


class TestHoja:

    def test_todo_bajo_la_raiz_de_su_pagina(self):
        sin_comentarios = re.sub(r'/\*.*?\*/', '', HOJA.read_text(encoding='utf-8'), flags=re.S)
        selectores = [s for s in re.findall(r'([^{}]+)\{', sin_comentarios) if not s.strip().startswith('@')]
        assert selectores
        for selector in selectores:
            for parte in selector.split(','):
                assert parte.strip().startswith(('.fp-mayor ', '.fp-balance ')), parte


# ---------------------------------------------------------------- el mayor

@con_node
class TestMayor:

    def test_los_enlaces_del_diario_y_del_asistente_llegan_a_la_api(self, client, empresa):
        """El diario y la ficha del asiento (U3) enlazan con `FpLibro.consultaDelMayor`; la página lee esa URL con
        `FpMayor.consultaDesde` (sin la empresa de la URL) y pide ese mayor."""
        e = escena(empresa)
        entrar(client, empresa)
        bancos = e['plan']['bancos'].pk
        enlace = url('mayor', js(f"L.consultaDelMayor({bancos}, '2026-01-01', '2026-01-31')"))
        assert enlace == f'/contabilidad/mayor/?cuenta={bancos}&desde=2026-01-01&hasta=2026-01-31'
        alEntrar = js(f"M.consultaDesde({json.dumps(enlace.split('?')[1] + '&empresa=999&otro=1')}, M.FILTROS_MAYOR)")
        assert alEntrar == {'cuenta': str(bancos), 'desde': '2026-01-01', 'hasta': '2026-01-31'}
        respuesta = del_mayor(client, empresa, alEntrar, alEntrar)
        assert (respuesta['cuenta']['id'], respuesta['desde'], respuesta['hasta']) == (bancos, '2026-01-01', '2026-01-31')
        assert [m['asiento']['id'] for m in respuesta['movimientos']] == [e['cobro'].pk, e['manual'].pk]
        # Del asistente de apertura (U2) llega solo el rango, sin cuenta: la pantalla no pide nada (400 en `cuenta`).
        assert 'cuenta' not in js("M.consultaDelMayor(M.consultaDesde('?desde=2025-12-31&hasta=2025-12-31', M.FILTROS_MAYOR), {}, 1)")

    def test_la_frase_de_la_apertura_en_cada_caso(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa)
        bancos, caja = str(e['plan']['bancos'].pk), str(e['plan']['caja'].pk)

        def frase(cuenta, desde, hasta):
            respuesta = del_mayor(client, empresa, {'cuenta': cuenta, 'desde': desde, 'hasta': hasta})
            return js(f'M.fraseDeLaApertura({json.dumps(respuesta)}, F)'), respuesta

        enero, r = frase(bancos, '2026-01-01', '2026-01-31')   # el corte es anterior: ya está en el saldo anterior
        assert enero == {'codigo': 'en_saldo_anterior', 'importe': '5000.00',
                         'texto': 'Saldo inicial de la apertura al 31/12/2025: 5.000,00 deudor (incluido en el saldo anterior).'}
        assert r['saldo_anterior'] == '5000.00'
        diciembre, r = frase(bancos, '2025-12-01', '2026-01-31')   # el corte en el rango: su línea es un movimiento
        assert diciembre['codigo'] == 'en_rango' and diciembre['importe'] == '5000.00' and r['apertura']['en_rango'] is True
        assert r['movimientos'][0]['asiento']['tipo'] == 'apertura'
        antes, _ = frase(bancos, '2025-11-01', '2025-11-30')   # el corte después del rango: sin frase
        assert antes is None
        sin_saldo, _ = frase(caja, '2026-01-01', '2026-01-31')   # Caja no está en la apertura didáctica
        assert sin_saldo['codigo'] == 'sin_saldo'
        capital, _ = frase(str(e['plan']['capital'].pk), '2026-01-01', '2026-01-31')
        assert (capital['importe'], 'acreedor' in capital['texto']) == ('-6500.00', True)

    def test_sin_inicio_contable_no_hay_frase(self, client, empresa):
        plan = ac.plan_minimo(empresa)
        entrar(client, empresa)
        respuesta = del_mayor(client, empresa, {'cuenta': str(plan['bancos'].pk)})
        assert respuesta['fecha_corte'] is None and js(f'M.fraseDeLaApertura({json.dumps(respuesta)}, F)') is None

    def test_con_la_apertura_sustituida_el_saldo_inicial_es_debe_menos_haber(self, client, empresa):
        """Cambiar de modalidad es reverso y apertura nueva: `apertura.debe` suma las dos (10 200) y `haber` lleva el
        reverso (5 000); la pantalla dice 5 200, nunca 10 200."""
        c = ac.plan_minimo(empresa)
        ac.inicio_directo(empresa, CORTE)
        primera = ac.contabilizar(empresa, [(c['bancos'], 5000, 0), (c['capital'], 0, 5000)], tipo='apertura', fecha=CORTE,
                                  concepto='Apertura ficticia', motivo='', origen=('apertura', 1, 'confirmacion'))
        ac.reversar(empresa, primera, fecha=CORTE)
        ac.contabilizar(empresa, [(c['bancos'], 5200, 0), (c['capital'], 0, 5200)], tipo='apertura', fecha=CORTE,
                        concepto='Apertura ficticia', motivo='', origen=('apertura', 2, 'confirmacion'))
        entrar(client, empresa)
        for desde, hasta, codigo in (('2026-01-01', '2026-01-31', 'en_saldo_anterior'), ('2025-12-01', '2025-12-31', 'en_rango')):
            respuesta = del_mayor(client, empresa, {'cuenta': str(c['bancos'].pk), 'desde': desde, 'hasta': hasta})
            assert respuesta['apertura']['debe'] == '10200.00' and respuesta['apertura']['haber'] == '5000.00'
            assert js(f'M.saldoInicialDeLaApertura({json.dumps(respuesta)})') == '5200.00'
            frase = js(f'M.fraseDeLaApertura({json.dumps(respuesta)}, F)')
            assert frase['codigo'] == codigo and '5.200,00' in frase['texto'] and '10.200' not in frase['texto']
            if codigo == 'en_rango':   # reversado, reverso y vigente, cada uno con su marca
                assert [js(f'M.marcaDelAsiento({json.dumps(m)})') for m in respuesta['movimientos']] == [
                    {'estado': 'reversado', 'texto': 'Reversado'}, {'estado': 'reverso', 'texto': 'Reverso'}, None]

    def test_con_tercero_va_su_aviso_y_no_la_frase(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa)
        factura = e['cartera']['facturas'][0]
        respuesta = del_mayor(client, empresa, {'cuenta': str(e['plan']['clientes'].pk), 'desde': '2025-12-01', 'hasta': '2026-01-31',
                                                'tercero_tipo': 'cliente', 'tercero_identificacion': factura.tercero_identificacion})
        assert js(f'M.fraseDeLaApertura({json.dumps(respuesta)}, F)') is None
        assert js(f'M.avisos({json.dumps(respuesta)})') == [{'codigo': 'tercero_sin_apertura',
                                                             'texto': mayor.AVISOS['tercero_sin_apertura']}]
        assert [m['haber'] for m in respuesta['movimientos']] == ['500.00']
        assert js(f"M.textoDelTercero({json.dumps(respuesta['tercero'])})") == f'Cliente {factura.tercero_identificacion}'
        # El id de tercero de la URL solo viaja con su tipo (sin tipo la API respondería 400).
        assert 'tercero_id' not in js("M.consultaDelMayor({cuenta: '3'}, {tercero_id: '7'}, 1)")
        assert js("M.consultaDelMayor({cuenta: '3', tercero_tipo: 'cliente'}, {tercero_id: '7'}, 1).tercero_id") == '7'

    def test_los_errores_de_los_filtros_van_a_sus_campos(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa)
        consulta = js(f"M.consultaDelMayor({{cuenta: '{e['plan']['activo'].pk}', desde: 'x'}}, {{}}, 1)")
        r = leer(client, empresa, 'mayor/', **consulta)
        assert r.status_code == 400 and set(r.json()['errores']) == {'cuenta', 'desde'}
        assert js(f'{clasificada(r)}.tipo') == 'validacion'

    def test_la_pagina_siguiente_empieza_con_el_saldo_de_la_anterior(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa)
        valores = {'cuenta': str(e['plan']['bancos'].pk), 'desde': '2025-12-01', 'hasta': '2026-01-31'}
        consulta = js(f'M.consultaDelMayor({json.dumps(valores)}, {{}}, 1)')
        primera = datos(client, empresa, 'mayor/', **{**consulta, 'por_pagina': 2})
        segunda = datos(client, empresa, 'mayor/', **{**consulta, 'por_pagina': 2, 'pagina': 2})
        assert js(f'M.saldoDeEntrada({json.dumps(primera)})') == primera['saldo_anterior']
        assert js(f'M.saldoDeEntrada({json.dumps(segunda)})') == primera['movimientos'][-1]['saldo'] == '5500.00'
        assert js(f"M.paginas({json.dumps(segunda['paginacion'])})") == {
            'pagina': 2, 'paginas': 2, 'anterior': 1, 'siguiente': None, 'texto': 'Página 2 de 2 · 3 movimientos'}


# ---------------------------------------------------------------- el balance

@con_node
class TestBalance:

    def balance(self, client, empresa, valores):
        consulta = js(f'M.consultaDelBalance({json.dumps(valores)})')
        return datos(client, empresa, 'balance/', **consulta)

    def test_cuadrado_con_la_marca_de_provisional_y_sus_causas(self, client, empresa):
        """Enero de 2026 tras la operación posterior y con un borrador sin confirmar: cuadra en 10 100 y es provisional
        por el borrador (que lleva a la bandeja) y por el motor de reglas pendiente."""
        e = escena(empresa)
        ac.asiento_manual(empresa, [(e['plan']['gastos_generales'], '7.00', 0), (e['plan']['bancos'], 0, '7.00')],
                          fecha=date(2026, 1, 20))
        entrar(client, empresa)
        enero = self.balance(client, empresa, {**ENERO, 'solo_con_saldo': True})
        assert enero['cuadra'] is True and enero['provisional'] is True
        cuadre = js(f'M.cuadre({json.dumps(enero)}, F)')
        assert cuadre['cuadra'] is True and [p['ok'] for p in cuadre['partes']] == [True, True, True]
        assert cuadre['texto'].startswith('El balance cuadra')
        assert (enero['totales']['saldo_deudor'], enero['totales']['saldo_acreedor']) == ('10100.00', '10100.00')
        causas = js(f'M.causas({json.dumps(enero)})')
        assert [(c['codigo'], c['pagina'], c['cantidad']) for c in causas] == [
            ('pendientes_de_confirmar', 'asientos', 1), ('motor_pendiente', None, None)]
        assert client.get(url('asientos')).status_code == 200

    def test_el_descuadre_dice_que_parte_no_cuadra(self):
        roto = {'cuadra': False, 'totales': {'saldo_anterior_deudor': '10.00', 'saldo_anterior_acreedor': '10.00',
                                             'apertura_debe': '0.00', 'apertura_haber': '0.00', 'debe': '5.00', 'haber': '4.00',
                                             'saldo_deudor': '11.00', 'saldo_acreedor': '10.00'}}
        cuadre = js(f'M.cuadre({json.dumps(roto)}, F)')
        assert cuadre['cuadra'] is False and [p['ok'] for p in cuadre['partes']] == [False, True, False]
        assert cuadre['texto'] == 'El balance no cuadra: revisa el debe y el haber del rango, los saldos finales.'

    def test_las_columnas_de_la_apertura_solo_con_el_corte_en_el_rango(self, client, empresa):
        escena(empresa)
        entrar(client, empresa)
        assert js(f'M.conApertura({json.dumps(self.balance(client, empresa, ENERO))})') is False
        diciembre = self.balance(client, empresa, {'desde': '2025-12-01', 'hasta': '2026-01-31'})
        assert js(f'M.conApertura({json.dumps(diciembre)})') is True
        assert (diciembre['totales']['apertura_debe'], diciembre['totales']['apertura_haber']) == ('10000.00', '10000.00')

    def test_cada_cuenta_de_movimiento_enlaza_a_su_mayor_y_termina_en_su_saldo(self, client, empresa):
        """El enlace de cada fila de movimiento es el mayor de esa cuenta en el mismo rango, y ese mayor termina en el
        saldo de la fila (mayor = balance); los grupos no enlazan."""
        escena(empresa)
        entrar(client, empresa)
        for rango in (ENERO, {'desde': '2025-12-01', 'hasta': '2026-01-31'}):
            balance = self.balance(client, empresa, {**rango, 'solo_con_saldo': True})
            for fila in balance['filas']:
                d = js(f'M.filaDelBalance({json.dumps(fila)}, {json.dumps(balance)})')
                if fila['cuenta']['tipo'] == 'grupo':
                    assert d['mayor'] is None and d['grupo'] is True
                    continue
                assert d['mayor'] == {'cuenta': str(fila['cuenta']['id']), **rango}
                assert client.get(url('mayor', d['mayor'])).status_code == 200
                del_rango = datos(client, empresa, 'mayor/', **d['mayor'])
                assert Decimal(del_rango['saldo_final']) == Decimal(fila['saldo_deudor']) - Decimal(fila['saldo_acreedor']), fila
                assert Decimal(del_rango['saldo_anterior']) == Decimal(fila['saldo_anterior'])
                assert d['sangria'] == fila['cuenta']['nivel'] - 1

    def test_nivel_y_solo_con_saldo_desde_la_url(self, client, empresa):
        escena(empresa)
        entrar(client, empresa)
        alEntrar = js("M.consultaDesde('?desde=2026-01-01&hasta=2026-01-31&nivel=1&solo_con_saldo=1&empresa=9', M.FILTROS_BALANCE)")
        assert alEntrar == {'desde': '2026-01-01', 'hasta': '2026-01-31', 'nivel': '1', 'solo_con_saldo': '1'}
        balance = self.balance(client, empresa, {**alEntrar, 'solo_con_saldo': alEntrar['solo_con_saldo'] == '1'})
        assert {f['cuenta']['nivel'] for f in balance['filas']} == {1} and balance['solo_con_saldo'] is True
        assert [f['cuenta']['codigo'] for f in balance['filas']] == ['1', '2', '3']
        assert js(f'M.niveles({json.dumps(balance)})') == [1, 2]
        assert js("M.consultaDelBalance({desde: '', nivel: '', solo_con_saldo: false})") == {}

    def test_sin_fechas_el_mes_en_curso(self, client, empresa):
        escena(empresa)
        entrar(client, empresa)
        hoy = timezone.localdate()
        balance = self.balance(client, empresa, {})
        assert balance['desde'] == hoy.replace(day=1).isoformat()


# ---------------------------------------------------------------- quién lo ve

@con_node
class TestPermisos:

    @pytest.mark.parametrize('rol', [ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_READONLY])
    def test_los_que_ven_el_libro(self, client, empresa, rol):
        e = escena(empresa)
        entrar(client, empresa, rol)
        assert client.get(MAYOR).status_code == client.get(BALANCE).status_code == 200
        assert leer(client, empresa, 'mayor/', cuenta=e['plan']['bancos'].pk).status_code == 200
        assert leer(client, empresa, 'balance/').status_code == 200
        assert leer(client, empresa, 'cuentas/').status_code == 200   # el selector de cuenta

    def test_vendedor_no(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa, ROLE_SELLER)
        assert client.get(MAYOR).status_code == 302 and client.get(BALANCE).status_code == 302
        for r in (leer(client, empresa, 'mayor/', cuenta=e['plan']['bancos'].pk), leer(client, empresa, 'balance/')):
            assert r.status_code == 403 and js(f'{clasificada(r)}.tipo') == 'permiso'

    def test_con_el_plan_vencido_se_consulta(self, client, empresa):
        e = escena(empresa)
        entrar(client, empresa)
        SubscriptionPeriod.objects.filter(company=empresa).update(ends_at=timezone.now() - timedelta(days=1))
        assert del_mayor(client, empresa, {'cuenta': str(e['plan']['bancos'].pk), **ENERO})['saldo_final'] == '5600.00'
        assert datos(client, empresa, 'balance/', **ENERO)['cuadra'] is True


# ---------------------------------------------------------------- dos empresas y cambio de empresa

@con_node
class TestDosEmpresas:

    def test_cada_empresa_ve_solo_su_libro(self, client, empresa, empresa_b):
        e = escena(empresa)
        plan_b = ac.plan_minimo(empresa_b)
        entrar(client, empresa_b)
        r = leer(client, empresa_b, 'mayor/', cuenta=e['plan']['bancos'].pk, **ENERO)   # una cuenta de A, desde B
        assert r.status_code == 400 and r.json()['errores'] == {'cuenta': [vistas_mayor.TEXTOS['cuenta']]}
        propio = del_mayor(client, empresa_b, {'cuenta': str(plan_b['bancos'].pk), **ENERO})
        assert (propio['movimientos'], propio['saldo_anterior'], propio['fecha_corte']) == ([], '0.00', None)
        balance = datos(client, empresa_b, 'balance/', desde='2025-01-01', hasta='2026-12-31', solo_con_saldo=1)
        assert balance['filas'] == [] and balance['totales']['debe'] == '0.00'
        assert {c['id'] for c in leer(client, empresa_b, 'cuentas/').json()['cuentas']}.isdisjoint(
            {c.pk for c in e['plan'].values()})

    def test_la_pestana_de_la_empresa_anterior_recibe_409(self, client, empresa, empresa_b):
        e = escena(empresa)
        usuario = entrar(client, empresa)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        for ruta, consulta in (('mayor/', {'cuenta': e['plan']['bancos'].pk}), ('balance/', {}), ('cuentas/', {})):
            r = leer(client, empresa, ruta, **consulta)   # la pestaña de A, con la empresa activa ya en B
            assert (r.status_code, r.json()['codigo']) == (409, 'empresa_cambiada'), ruta
            assert js(f'(r => [r.tipo, r.recargar])({clasificada(r)})') == ['empresa', True]
