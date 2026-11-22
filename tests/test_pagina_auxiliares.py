"""Detalle de los saldos (auxiliares) dentro del asistente de la apertura y lo que el asistente pinta del servidor unido
(paquete U4): #fpAperturaAuxiliares en /contabilidad/apertura/ (apertura_auxiliares.js, auxiliares_comun.js, la hoja
apertura_auxiliares.css) y lo nuevo de apertura.js (productos del inventario, cuentas de control, «la cuenta declara hoy»,
vincular desde el bloqueo, la guarda de la importación, la historia).

Lo común de las páginas (tabla, permisos para abrirlas, el contrato de eventos con su último estado, la hoja bajo el panel)
lo prueba tests/test_paginas_contables.py, y lo del asistente de U2, tests/test_pagina_apertura.py; aquí va lo propio:

- el marcado fijo del panel lleva los nombres de campo de la API de P1 (filtro, captura, importar, aplicar) y los guiones
  van en su orden; los valores del modelo y las columnas de la importación son los del servidor;
- las rutas que consume el JavaScript (auxiliares_comun.js, `RUTAS`) son las de P1, la importación, los productos del
  kardex y la guarda (P7);
- lo que arma el JavaScript (la captura a mano de cada naturaleza, vincular o declarar distinto tras el 409, completar,
  partidas de banco, aplicar un lote con sus decisiones, desvincular con la cuenta ya saldada declarando que es otro
  documento, la guarda) lo acepta la API real, y lo que responde (errores por fila y por campo, el 409
  `auxiliar_duplica_operativo`, archivos inválidos, el resumen de un lote aplicado, los bloqueos y advertencias de P1, P2 y
  P3, `detalle_difiere` de P8) es lo que la pantalla sabe llevar a su fila, a su campo y a su texto (con Node; sin él se
  omiten);
- Consulta solo lee; la pestaña de la empresa anterior no escribe (409 `empresa_cambiada`; en PostgreSQL, con la seguridad
  por filas: `pytest_pg.sh … tests/test_pagina_auxiliares.py`).

Cómo se ve y se usa de verdad lo comprueba el guion de navegador de contable/entrega-recorrido/registros-u4/. Datos
ficticios: DEMOSTRACIÓN y OTRA-DEMO."""
import json
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from itertools import count
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.urls import resolve

from core.contabilidad import auxiliares, auxiliares_importar, views, vistas_apertura, vistas_auxiliares, vistas_guarda
from core.contabilidad.modelos_apertura import CONCEPTOS_TRIBUTARIOS, NATURALEZAS, SENTIDOS, TIPOS_PARTIDA
from core.contabilidad.models import AuxiliarApertura, Cuenta
from core.pos.models import CtasCollect
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER, ROLE_READONLY, Membership
from tests import ayuda_compras
from tests import ayudas_auxiliares as aa
from tests import ayudas_contables as ac
from tests import ayudas_inventario as ai
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
PLANTILLA = RAIZ / 'core/contabilidad/templates/contabilidad/apertura.html'
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE, PANEL, ASISTENTE = JS / 'auxiliares_comun.js', JS / 'api.js', JS / 'apertura_auxiliares.js', JS / 'apertura.js'
PAGINA, API = '/contabilidad/apertura/', '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)
_claves = count(1)


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la plantilla por su atributo `data-fp-…`: `{form: [control]}`."""

    def __init__(self):
        super().__init__()
        self.formularios, self.actual, self.atributos = {}, None, []

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        self.atributos.append((etiqueta, a))
        if etiqueta == 'form':
            self.actual = next((k for k in a if k.startswith('data-fp-')), None)
            self.formularios[self.actual] = []
        elif self.actual is not None and etiqueta in ('input', 'select', 'textarea'):
            self.formularios[self.actual].append(a)

    def handle_endtag(self, etiqueta):
        if etiqueta == 'form':
            self.actual = None


def leida():
    lector = Formularios()
    lector.feed(PLANTILLA.read_text(encoding='utf-8'))
    return lector


def nombres(controles):
    return {c['name'] for c in controles if 'name' in c}


def sin_comentarios(ruta):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', ruta.read_text(encoding='utf-8'), flags=re.S)


def js(expresion):
    """Evalúa `expresion` en Node con `X` = auxiliares_comun.js y `F` = api.js (el cliente común) y devuelve su JSON."""
    guion = (f'const X = require({json.dumps(str(COMUN))}); const F = require({json.dumps(str(CLIENTE))});'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(salida.stdout)


def j(valor):
    return json.dumps(valor, ensure_ascii=False, default=str)


def clave():
    return f'u4-aux-{next(_claves):06d}'


def datos_de(respuesta):
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u4a.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def agregar(client, empresa, apertura, linea, naturaleza, filas, *, productos=(), modo='agregar', clave_=None):
    """POST apertura/<id>/auxiliares/ con lo que arma la captura de la pantalla (`X.cuerpoDeAgregar`). Devuelve `(respuesta,
    armado)`."""
    armado = js(f'X.cuerpoDeAgregar({j(naturaleza)}, {j(filas)}, {j(list(productos))})')
    assert armado['errores'] == {}, armado
    respuesta = aa.enviar(client, f'{aa.API}{apertura.pk}/auxiliares/', empresa, {
        'version': aa.version(empresa, apertura), 'clave': clave_ or clave(), 'linea_id': linea.pk, 'modo': modo,
        'auxiliares': armado['auxiliares']})
    return respuesta, armado


def clasificada(respuesta):
    """La respuesta como la deja el cliente común (`F.clasificar`)."""
    return js(f'F.clasificar({{estado: {respuesta.status_code}, datos: {j(respuesta.json())}}})')


def factura(identificacion='0912345678', nombre='CLIENTE FICTICIO', numero='001-001-000000101', saldo='2000.00', **extra):
    """Una fila de la captura de cartera con los nombres de la pantalla."""
    return {'tercero_identificacion': identificacion, 'tercero_nombre': nombre, 'documento_numero': numero,
            'documento_fecha': '30/11/2025', 'documento_vencimiento': '2026-01-30', 'saldo_inicial': saldo, **extra}


@pytest.fixture
def empresa(db):
    return helpers.crear_empresa('DEMOSTRACIÓN')


@pytest.fixture
def otra(db):
    return helpers.crear_empresa('OTRA-DEMO')


@pytest.fixture
def cuentas(empresa):
    return ac.plan_minimo(empresa)


@pytest.fixture
def web(client, empresa, cuentas):
    entrar(client, empresa)
    return client


# ---------------------------------------------------------------- la plantilla y el guion

class TestPlantilla:

    def test_el_panel_lleva_los_campos_de_la_api(self):
        f = leida().formularios
        assert nombres(f['data-fp-aux-filtro']) == {'estado', 'q'}            # GET auxiliares/?estado=&q=
        assert nombres(f['data-fp-aux-captura']) == {'modo'}                  # las filas las pone el guion (X.CAMPOS)
        assert nombres(f['data-fp-aux-importar']) == {'archivo'}              # con tipo=auxiliares y linea_id
        assert nombres(f['data-fp-aux-aplicar']) == {'modo'}                  # columnas.<dato> y omitir/motivo, el guion
        archivo = f['data-fp-aux-importar'][0]
        assert (archivo['type'], archivo['accept']) == ('file', '.csv,.xlsx')
        fuente = PLANTILLA.read_text(encoding='utf-8')
        panel = fuente[fuente.index('id="fpAperturaAuxiliares"'):fuente.index('data-panel="revisar"')]
        for trozo in ('data-lista="auxiliares"', '<tbody data-lista="filas">', 'data-fp-limite="auxiliares"', 'data-campo="columnas"',
                      'id="auxProductos"', 'data-fp-aux-lineas', 'data-fp-aux-archivos', 'data-fp-aux-lote-generales'):
            assert trozo in panel, trozo
        guion = sin_comentarios(PANEL)
        for campo in ("name: 'motivo'", "name: 'nota'", "name: 'distinto_de_operativo'", "name: 'omitir'", "'columnas.' + campo",
                      "name: c[0]", "name: 'tipo'", "name: 'sentido'", "name: 'importe'"):
            assert campo in guion, campo

    def test_los_guiones_en_su_orden_y_el_contrato_de_eventos(self):
        fuente = PLANTILLA.read_text(encoding='utf-8')
        orden = [fuente.index("{% static 'contabilidad/js/" + nombre + "' %}") for nombre in
                 ('apertura_comun.js', 'auxiliares_comun.js', 'apertura.js', 'apertura_auxiliares.js')]
        assert orden == sorted(orden)
        guion = sin_comentarios(PANEL)
        assert "new CustomEvent('fp-apertura:cambio', {detail: {apertura_id:" in guion
        assert "if (detalle.paso !== 'auxiliares') return;" in guion   # fuera de su paso no lee nada
        assert 'limites.auxiliares' in guion and 'limites.tabla' not in guion   # el límite de los auxiliares, no el de la tabla
        asistente = sin_comentarios(ASISTENTE)
        for trozo in ('X.filasDeProductos(aviso, conocidos)', 'X.productosConocidos(advertencias.concat(bloqueos))', 'X.movimientosAnulables(aviso)', 'X.cuentasDeControl(', 'X.textoDetalleDifiere(l',
                      'X.textoDelKardex(d.kardex', 'X.textoDelEvento(evento', "X.ruta('guarda')", "X.ruta('vincular', documento.auxiliar_id)",
                      'pintarGuarda($(\'[data-fp-guarda="revisar"]\'))', 'pintarGuarda($(\'[data-fp-guarda="resultado"]\'))'):
            assert trozo in asistente, trozo
        assert 'data-fp-guarda="revisar"' in fuente and 'data-fp-guarda="resultado"' in fuente

    @con_node
    def test_valores_del_modelo(self):
        assert [tuple(p) for p in js('X.NATURALEZAS')] == list(NATURALEZAS)
        assert [tuple(p) for p in js('X.CONCEPTOS')] == list(CONCEPTOS_TRIBUTARIOS)
        assert [tuple(p) for p in js('X.TIPOS_PARTIDA')] == list(TIPOS_PARTIDA)
        assert [tuple(p) for p in js('X.SENTIDOS')] == list(SENTIDOS)
        assert js('X.IMPORTABLES') == list(auxiliares_importar.IMPORTABLES)
        assert [p[0] for p in js('X.COMPLETABLES')] == list(auxiliares.COMPLETABLES)
        assert [p[0] for p in js('X.TIPOS_IDENTIFICACION') if p[0]] == list(auxiliares.TIPOS_IDENTIFICACION)
        assert {g: [p[0] for p in c] for g, c in js('X.COLUMNAS').items()} == {g: list(c) for g, c in auxiliares_importar.COLUMNAS.items()}
        assert [p[0] for p in js('X.MODOS')] == list(auxiliares.MODOS)
        assert [p[0] for p in js('X.ESTADOS_LISTA')] == list(auxiliares.ESTADOS_LISTA)

    @con_node
    def test_rutas_del_javascript(self):
        v = vistas_auxiliares
        esperadas = {'auxiliares': v.AuxiliaresApi, 'anular': v.AnularApi, 'vincular': v.VincularApi, 'desvincular': v.DesvincularApi,
                     'completar': v.CompletarApi, 'partidas': v.PartidasApi, 'partida_anular': v.AnularPartidaApi,
                     'importar': vistas_apertura.ImportarApi, 'lote': vistas_apertura.LoteApi, 'productos': views.ProductosApi,
                     'guarda': vistas_guarda.GuardaImportacionApi}
        rutas = js('Object.fromEntries(Object.keys(X.RUTAS).map(n => [n, X.ruta(n, 1)]))')
        assert set(rutas) == set(esperadas)
        for nombre, ruta in rutas.items():
            assert resolve(API + ruta).func.view_class is esperadas[nombre], nombre


# ---------------------------------------------------------------- lo que arma el panel, contra la API real

@con_node
class TestCaptura:

    def test_dos_facturas_explican_clientes_y_los_errores_van_a_su_fila(self, web, empresa, cuentas):
        apertura, lineas = aa.borrador(empresa, cuentas)
        mal = [factura(), factura(numero='1-1-102', saldo='0', documento_fecha='01/02/2026', tercero_identificacion='')]
        respuesta, armado = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', mal)
        assert respuesta.status_code == 400, respuesta.content
        errores = js(f'X.erroresDeLaCaptura("cliente", {j(respuesta.json()["errores"])}, {j(armado["posiciones"])})')
        nombres_de_fila = {c[0] for c in js('X.camposDe("cliente")')}
        assert {k.split('.', 2)[2] for k in errores} <= nombres_de_fila | {'fila'}
        assert {'auxiliares.1.saldo_inicial', 'auxiliares.1.documento_fecha', 'auxiliares.1.tercero_identificacion'} <= set(errores)
        assert aa.vigentes(empresa, apertura) == []   # nada se escribió
        bien = [factura(), factura(identificacion='0987654321', nombre='CLIENTE DOS', numero='1-1-102', saldo='1.000,00')]
        respuesta, _ = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', bien)
        assert respuesta.status_code == 201, respuesta.content
        conciliacion = respuesta.json()['conciliacion']
        assert (conciliacion['estado'], conciliacion['detallado']) == ('conciliada', '3000.00')
        assert js(f'X.textoDeDiferencia({j(conciliacion)}, F.formato.importe)') == 'Detalle completo'
        lista = aa.lista(web, empresa, apertura)
        filas = js(f'X.lineasConDetalle({j(_lineas(web, empresa, apertura))}, {j(lista["conciliacion"])})')
        clientes = next(f for f in filas if f['linea']['id'] == lineas['clientes'].pk)
        assert clientes['conciliacion']['estado'] == 'conciliada'

    def test_ya_esta_en_la_aplicacion_vincular_o_declarar_distinto(self, web, empresa, cuentas):
        """El 409 `auxiliar_duplica_operativo` del alta llega a su fila; vincular con la cuenta (su `cxc_id`) o declarar que es
        otro documento (con su nota) y volver a guardar."""
        usuario = helpers.crear_usuario(f'u4a.empleado.{empresa.pk}', empresa, ROLE_OWNER)
        cxc, numero = aa.cuenta_por_cobrar(empresa, usuario, '0912345678', '2000.00')
        otra_cxc, otro_numero = aa.cuenta_por_cobrar(empresa, usuario, '0987654321', '1000.00', usuario='cliente.dos')
        apertura, lineas = aa.borrador(empresa, cuentas)
        filas = [factura(numero=numero), factura(identificacion='0987654321', nombre='DOS', numero=otro_numero, saldo='1000.00')]
        respuesta, armado = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', filas)
        assert respuesta.status_code == 409 and respuesta.json()['codigo'] == 'auxiliar_duplica_operativo', respuesta.content
        duplicados = js(f'X.duplicadosDeLaCaptura({j(respuesta.json())}, {j(armado["posiciones"])})')
        assert duplicados == {'0': {'campo': 'cxc_id', 'id': cxc.pk, 'numero': numero},
                              '1': {'campo': 'cxc_id', 'id': otra_cxc.pk, 'numero': otro_numero}}
        # la primera se vincula; la segunda es otro documento, con su nota (sin nota, la pantalla no la envía)
        filas[0]['cxc_id'] = duplicados['0']['id']
        filas[1].update(distinto_de_operativo=True, nota='')
        assert js(f'X.cuerpoDeAgregar("cliente", {j(filas)}, []).errores') == {'auxiliares.1.nota': [
            'Escribe en la nota por qué este documento es distinto del que ya tiene la aplicación.']}
        filas[1]['nota'] = 'La de la aplicación es otra factura del mismo número (ficticio).'
        respuesta, _ = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', filas)
        assert respuesta.status_code == 201, respuesta.content
        primera, segunda = aa.lista(web, empresa, apertura)['auxiliares']
        assert (primera['vinculo']['id'], segunda['distinto_de_operativo']) == (cxc.pk, True)
        vinculo = js(f'X.textoDeVinculo({j(primera["vinculo"])}, F.formato.importe)')
        assert vinculo['url'] == '/pos/ctas/collect/'

    def test_inventario_y_banco_con_sus_partidas(self, web, empresa, cuentas):
        producto = ayuda_compras.crear_producto(empresa, 'INV1', stock=10)
        apertura, lineas = aa.borrador(empresa, cuentas)
        productos = web.get(f'{API}kardex/productos/', {'q': 'INV1', 'empresa': empresa.pk}).json()['productos']
        assert js(f'X.resolverProducto("INV1 · PRODUCTO INV1", {j(productos)})') == producto.pk
        r, _ = agregar(web, empresa, apertura, lineas['inventario'], 'inventario', [
            {'inventario_producto': 'INV1 · PRODUCTO INV1', 'inventario_cantidad': '10', 'inventario_costo_unitario': '200'}],
            productos=productos)
        assert r.status_code == 201 and r.json()['conciliacion']['estado'] == 'conciliada', r.content
        r, _ = agregar(web, empresa, apertura, lineas['bancos'], 'banco', [
            {'banco_nombre': 'BANCO FICTICIO', 'banco_numero': '2200112233', 'saldo_inicial': '5000', 'banco_saldo_extracto': '5200',
             'banco_fecha_extracto': '2025-12-31'}])
        assert r.status_code == 201, r.content
        banco = aa.lista(web, empresa, apertura, linea=lineas['bancos'].pk)['auxiliares'][0]
        assert banco['banco']['conciliacion']['estado'] == 'no_concilia'
        # el cheque pendiente de 200 explica la diferencia entre el extracto y los libros
        armado = js('X.cuerpoDePartidas([{tipo: "cheque_pendiente", fecha: "2025-12-30", referencia: "CH-1", importe: "200"}, {}])')
        partidas = aa.sobre(web, empresa, banco['id'], 'partidas', {'clave': clave(), 'partidas': armado['partidas']}, apertura)
        assert partidas.status_code == 201, partidas.content
        assert partidas.json()['auxiliar']['banco']['conciliacion']['estado'] == 'conciliada'
        mal = aa.sobre(web, empresa, banco['id'], 'partidas', {'clave': clave(), 'partidas': [{'tipo': 'deposito_transito', 'importe': 'x'}]},
                       apertura)
        assert mal.status_code == 400
        assert set(js(f'X.erroresDePartidas({j(mal.json()["errores"])}, [3])')) == {'partidas.3.importe'}

    def test_activo_y_saldo_tributario(self, web, empresa, cuentas):
        filas = (('equipos', '1200.00', None), ('credito_iva', '80.00', None), ('capital', None, '1280.00'))
        apertura, lineas = aa.borrador(empresa, cuentas, filas=filas)
        r, _ = agregar(web, empresa, apertura, lineas['equipos'], 'activo', [
            {'activo_descripcion': 'Computadora ficticia', 'activo_fecha_adquisicion': '2024-03-01', 'activo_costo': '1500',
             'activo_depreciacion_acumulada': '300', 'activo_vida_util_meses': '36', 'saldo_inicial': '1200'}])
        assert r.status_code == 201 and r.json()['conciliacion']['estado'] == 'conciliada', r.content
        r, _ = agregar(web, empresa, apertura, lineas['credito_iva'], 'tributario', [
            {'tributario_concepto': 'credito_iva_adquisiciones', 'tributario_periodo': '2025-12', 'tributario_formulario': '104',
             'tributario_casillero': '615', 'saldo_inicial': '80'}])
        assert r.status_code == 201 and r.json()['conciliacion']['estado'] == 'conciliada', r.content
        mal, armado = agregar(web, empresa, apertura, lineas['credito_iva'], 'tributario', [
            {'tributario_concepto': '', 'tributario_periodo': '2026-02', 'saldo_inicial': '1'}])
        assert mal.status_code == 400
        assert {'auxiliares.0.tributario_concepto', 'auxiliares.0.tributario_periodo'} <= set(
            js(f'X.erroresDeLaCaptura("tributario", {j(mal.json()["errores"])}, {j(armado["posiciones"])})'))

    def test_completar_solo_lo_vacio(self, web, empresa, cuentas):
        apertura, lineas = aa.confirmada(empresa, cuentas)
        r, _ = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', [factura(documento_vencimiento='')])
        assert r.status_code == 201, r.content
        auxiliar = aa.lista(web, empresa, apertura)['auxiliares'][0]
        assert 'vencimiento' in auxiliar['pendiente']
        cuerpo = js(f'X.cuerpoDeCompletar({j(auxiliar["pendiente"])}, {{vencimiento: "2026-02-28", clave_acceso: " "}})')
        assert cuerpo == {'campos': {'vencimiento': '2026-02-28'}}
        hecho = aa.sobre(web, empresa, auxiliar['id'], 'completar', cuerpo, apertura)
        assert hecho.status_code == 200 and hecho.json()['cambios'] == {'vencimiento': [None, '2026-02-28']}, hecho.content
        otra_vez = aa.sobre(web, empresa, auxiliar['id'], 'completar', {'campos': {'vencimiento': '2026-03-01'}}, apertura)
        assert otra_vez.status_code == 400 and 'campos.vencimiento' in otra_vez.json()['errores']   # el guion quita «campos.»


def _lineas(client, empresa, apertura):
    return client.get(f'{API}apertura/{apertura.pk}/lineas/', {'empresa': empresa.pk, 'por_pagina': 500}).json()['lineas']


@con_node
class TestImportacion:

    def test_vista_previa_omitir_con_motivo_aplicar_y_el_lote_aplicado(self, web, empresa, cuentas):
        apertura, lineas = aa.borrador(empresa, cuentas)
        contenido = aa.csv_de(*aa.CARTERA, ('', 'TOTAL', '', '', '', '3.000,00'))
        lote = aa.subido(web, empresa, apertura, lineas['clientes'], contenido)
        assert lote['tipo'] == 'auxiliares' and [f['fila'] for f in lote['filas']] == [4]
        assert js(f'X.textoDelLote({j(lote)}, F.formato.fechaHora, F.formato.importe)').startswith('3 filas leídas: 2 filas listas, 1 con error')
        # omitir sin motivo: el error de la decisión vuelve a la fila 4
        armado = js('X.decisionesDelLote({4: {omitir: true, motivo: ""}})')
        cuerpo = {'version': aa.version(empresa, apertura), 'clave': clave(), 'lote_id': lote['id'], 'modo': 'agregar',
                  'decisiones': armado['decisiones']}
        mal = aa.enviar(web, f'{aa.API}{apertura.pk}/auxiliares/', empresa, cuerpo)
        assert mal.status_code == 400, mal.content
        assert js(f'X.erroresDelLote({j(mal.json()["errores"])}, {j(armado["posiciones"])})') == {
            'filas.4.motivo': [auxiliares_importar.TEXTOS['motivo_omitir']]}
        armado = js('X.decisionesDelLote({4: {omitir: true, motivo: "Fila del total"}})')
        bien = aa.enviar(web, f'{aa.API}{apertura.pk}/auxiliares/', empresa, {**cuerpo, 'clave': clave(), 'decisiones': armado['decisiones']})
        assert bien.status_code == 201 and bien.json()['creados'] == 2, bien.content
        aplicado = aa.leer(web, f'{aa.API}importar/{lote["id"]}/', empresa)['lote']
        assert js(f'X.aplicado({j(aplicado)})') is True
        texto = js(f'X.textoDelLote({j(aplicado)}, F.formato.fechaHora, F.formato.importe)')
        assert re.match(r'Aplicado por \S+ el \d\d/\d\d/\d{4} \d\d:\d\d \(agregado al detalle\): 2 auxiliares creados, 1 fila omitida; suma 3\.000,00\.$', texto), texto
        otra = aa.enviar(web, f'{aa.API}{apertura.pk}/auxiliares/', empresa, {**cuerpo, 'clave': clave(), 'decisiones': armado['decisiones'],
                                                                               'version': aa.version(empresa, apertura)})
        assert otra.status_code == 409 and otra.json()['codigo'] == 'lote_aplicado'
        archivos = aa.leer(web, f'{aa.API}{apertura.pk}/', empresa)['archivos']
        assert [a['id'] for a in js(f'X.lotesDeAuxiliares({j(archivos)})')] == [lote['id']]

    def test_archivos_invalidos_con_el_error_en_su_campo(self, web, empresa, cuentas):
        apertura, lineas = aa.borrador(empresa, cuentas)
        casos = [(b'%PDF-1.4 no es una tabla', 'cartera.csv'), (aa.csv_de(*aa.CARTERA, separador='\t'), 'cartera.csv')]
        for contenido, nombre in casos:
            respuesta = aa.subir(web, empresa, apertura, lineas['clientes'], contenido, nombre=nombre)
            assert respuesta.status_code == 400, respuesta.content
            errores = js(f'X.erroresDelArchivo({j(clasificada(respuesta))})')
            assert errores['archivo'], errores
        # una línea que no se importa (bancos): el error en `linea_id`
        banco = aa.subir(web, empresa, apertura, lineas['bancos'], aa.csv_de(*aa.CARTERA))
        assert banco.status_code == 400 and 'linea_id' in banco.json()['errores']
        assert js('X.importable("banco")') is False and js('X.importable("proveedor")') is True
        with company_context(empresa):
            assert not AuxiliarApertura.objects.exists()


@con_node
class TestDesvincular:

    def test_con_la_cuenta_ya_saldada_se_declara_que_es_otro_documento(self, web, empresa, cuentas, monkeypatch):
        """Decisión del orquestador (ola 3): con la cuenta de la aplicación abierta o ya saldada, desvincular es 409
        `auxiliar_duplica_operativo`; la pantalla ofrece «es un documento distinto» con su nota y lo reenvía."""
        usuario = helpers.crear_usuario(f'u4a.dueno2.{empresa.pk}', empresa, ROLE_OWNER)
        cxc, numero = aa.cuenta_por_cobrar(empresa, usuario, '0912345678', '2000.00')
        apertura, lineas = aa.confirmada(empresa, cuentas)
        r, _ = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', [factura(numero=numero, cxc_id=cxc.pk)])
        uno = r.json()['ids'][0]
        with company_context(empresa):
            CtasCollect.objects.filter(pk=cxc.pk).update(saldo=Decimal('0'))
        negado = aa.sobre(web, empresa, uno, 'desvincular', js('X.cuerpoDeDesvincular({motivo: "Ya se cobró en la aplicación."})'), apertura)
        assert negado.status_code == 409, negado.content
        duplicado = js(f'X.duplicadoDeDesvincular({j(clasificada(negado))})')
        assert duplicado == {'campo': 'cxc_id', 'id': cxc.pk, 'numero': numero}
        assert clasificada(negado)['texto'] == auxiliares.TEXTOS['desvincular_saldada'].format(numero=numero)
        cuerpo = js('X.cuerpoDeDesvincular({motivo: "Vinculada por error.", distinto: true, nota: "Es otra factura (ficticio)."})')
        hecho = aa.sobre(web, empresa, uno, 'desvincular', cuerpo, apertura)
        assert hecho.status_code == 200, hecho.content
        assert (hecho.json()['auxiliar']['vinculo'], hecho.json()['auxiliar']['distinto_de_operativo']) == (None, True)
        evento = aa.eventos(empresa, apertura, 'auxiliar_desvinculado')[-1]
        texto = js(f'X.textoDelEvento({j({"accion": evento.accion, "detalle": evento.detalle})})')
        assert 'Declarado distinto del documento de la aplicación' in texto


# ---------------------------------------------------------------- lo que el asistente pinta del servidor unido

@con_node
class TestAsistente:

    def test_bloqueos_y_advertencias_del_inventario(self, web, empresa, cuentas):
        """P2: el bloqueo `saldo_inicial_posterior` (con `reiniciar_kardex`) trae ids: «Anular en el kardex» solo para los
        movimientos que no son de otra apertura; las advertencias traen sus productos con su texto."""
        producto = ayuda_compras.crear_producto(empresa, 'INV1', stock=10)
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        manual = ai.saldo_manual(empresa, producto, 8, '150', date(2026, 1, 5))
        datos = aa.enviar(web, f'{aa.API}{apertura.pk}/validar/', empresa, {'version': aa.version(empresa, apertura)}).json()
        bloqueo = next(b for b in datos['bloqueos'] if b['codigo'] == 'saldo_inicial_posterior')
        assert js(f'X.movimientosAnulables({j(bloqueo)})') == [manual.pk]
        filas = js(f'X.filasDeProductos({j(bloqueo)})')
        assert [(f['id'], f['kardex']) for f in filas] == [(producto.pk, f'/contabilidad/kardex/?producto={producto.pk}')]
        for advertencia in (a for a in datos['advertencias'] if isinstance(a.get('productos'), list)):
            for fila in js(f'X.filasDeProductos({j(advertencia)})'):
                assert fila['id'] == producto.pk and (fila['texto'] or fila['codigo'])

    def test_cuentas_de_control_de_la_cobertura(self, web, empresa, cuentas):
        """P3: lo que falta o sobra de cada cuenta de control (en GET apertura/ y en validar)."""
        apertura, lineas = aa.borrador(empresa, cuentas)
        agregar(web, empresa, apertura, lineas['clientes'], 'cliente', [factura()])
        cobertura = aa.leer(web, aa.API, empresa)['cobertura']
        cartera = js(f'X.cuentasDeControl({{cuentas: {j(cobertura["cartera"]["cuentas"])}.filter(c => c.ambito === "clientes")}}, F.formato.importe)')
        assert [f['texto'] for f in cartera] == ['Falta detallar 1.000,00: al confirmar hay que aceptarla incompleta']
        assert js(f'X.textoFaltaSobra({j(cobertura["inventario"])}, F.formato.importe)').startswith('Falta detallar 2.000,00')

    def test_la_cuenta_declara_hoy_otro_auxiliar(self, web, empresa, cuentas):
        """P8: en una apertura confirmada, una cuenta que cambia su auxiliar marca la línea con `detalle_difiere`; la pantalla
        dice qué declara hoy y la historia lo cuenta."""
        apertura, lineas = aa.confirmada(empresa, cuentas)
        resultados = cuentas['resultados']
        version = en(empresa, lambda: Cuenta.objects.get(pk=resultados.pk).version)
        cambio = aa.enviar(web, f'{API}cuentas/{resultados.pk}/', empresa, {'version': version, 'auxiliar': 'proveedor',
                                                                           'motivo': 'Prueba ficticia.'}, metodo='patch')
        assert cambio.status_code == 200, cambio.content
        linea = next(l for l in _lineas(web, empresa, apertura) if l['cuenta'] and l['cuenta']['id'] == resultados.pk)
        texto = js(f'X.textoDetalleDifiere({j(linea)}, {{proveedor: "Proveedores"}})')
        assert texto.startswith('La cuenta declara hoy: Proveedores.')
        evento = aa.leer(web, f'{aa.API}{apertura.pk}/', empresa)['historial'][-1]
        assert evento['accion'] == 'auxiliar_de_cuenta_cambiado'
        assert '3.1.02' in js(f'X.textoDelEvento({j(evento)})')

    def test_la_guarda_de_la_importacion(self, web, empresa, cuentas):
        """P7: el interruptor con su motivo; la versión de la configuración hace de candado."""
        aa.confirmada(empresa, cuentas)
        configuracion = aa.leer(web, aa.API, empresa)['configuracion']
        sin_motivo = aa.enviar(web, f'{API}apertura/guarda-importacion/', empresa,
                               js(f'X.cuerpoDeGuarda({j(configuracion)}, {{activa: true, motivo: " "}})'))
        assert sin_motivo.status_code == 400 and 'motivo' in sin_motivo.json()['errores']
        hecho = aa.enviar(web, f'{API}apertura/guarda-importacion/', empresa,
                          js(f'X.cuerpoDeGuarda({j(configuracion)}, {{activa: true, motivo: "Documentos del año anterior (ficticio)."}})'))
        assert hecho.status_code == 200 and hecho.json()['cambiada'] is True, hecho.content
        assert hecho.json()['configuracion']['guarda_importacion'] is True
        viejo = aa.enviar(web, f'{API}apertura/guarda-importacion/', empresa,
                          js(f'X.cuerpoDeGuarda({j(configuracion)}, {{activa: false, motivo: "Con la versión vieja."}})'))
        assert viejo.status_code == 409 and clasificada(viejo)['tipo'] == 'version'

    def test_vincular_desde_el_bloqueo_del_duplicado(self, web, empresa, cuentas):
        """P1: el bloqueo `auxiliar_duplica_operativo` de validar trae `{auxiliar_id, cxc_id, numero}`: lo que envía el botón
        «Vincular con la cuenta …» del asistente lo acepta la API y el bloqueo desaparece."""
        apertura, lineas = aa.borrador(empresa, cuentas)
        r, _ = agregar(web, empresa, apertura, lineas['clientes'], 'cliente', [factura(numero='001-001-000000001')])
        usuario = helpers.crear_usuario(f'u4a.otro.{empresa.pk}', empresa, ROLE_OWNER)
        cxc, numero = aa.cuenta_por_cobrar(empresa, usuario, '0912345678', '2000.00')
        assert numero == '001-001-000000001'
        validar = aa.enviar(web, f'{aa.API}{apertura.pk}/validar/', empresa, {'version': aa.version(empresa, apertura)}).json()
        documento = next(b for b in validar['bloqueos'] if b['codigo'] == 'auxiliar_duplica_operativo')['documentos'][0]
        hecho = aa.sobre(web, empresa, documento['auxiliar_id'], 'vincular', {'cxc_id': documento['cxc_id']}, apertura)
        assert hecho.status_code == 200, hecho.content
        otra = aa.enviar(web, f'{aa.API}{apertura.pk}/validar/', empresa, {'version': aa.version(empresa, apertura)}).json()
        assert 'auxiliar_duplica_operativo' not in {b['codigo'] for b in otra['bloqueos']}


def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


# ---------------------------------------------------------------- permisos y empresas

@con_node
class TestPermisosYEmpresas:

    def test_consulta_solo_lee_el_detalle(self, client, empresa, cuentas):
        apertura, lineas = aa.borrador(empresa, cuentas)
        entrar(client, empresa, ROLE_READONLY)
        funcion = datos_de(client.get(PAGINA))['funciones']['apertura']
        lista = aa.lista(client, empresa, apertura)
        assert js(f'X.acciones({j(funcion)}, {j(lista["capacidades"])})') == {'agregar': False, 'reemplazar': False, 'importar': False}
        negado, _ = agregar(client, empresa, apertura, lineas['clientes'], 'cliente', [factura()])
        assert negado.status_code == 403 and clasificada(negado)['tipo'] == 'permiso'

    def test_la_pestana_de_la_empresa_anterior_no_escribe(self, client, empresa, otra, cuentas):
        """Tras cambiar de empresa en otra pestaña, lo que manda el panel de la pestaña vieja (la captura, el archivo,
        desvincular) es 409 `empresa_cambiada` («Recargar la empresa activa») y nada se escribe."""
        ac.plan_minimo(otra)
        apertura, lineas = aa.borrador(empresa, cuentas)
        usuario = entrar(client, empresa)
        Membership.objects.create(user=usuario, company=otra, group=Group.objects.get(name=ROLE_OWNER))
        assert client.post('/empresas/cambiar/', {'company': otra.pk}).status_code in (200, 302)
        captura, _ = agregar(client, empresa, apertura, lineas['clientes'], 'cliente', [factura()])
        archivo = aa.subir(client, empresa, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA))
        lista = client.get(f'{aa.API}{apertura.pk}/auxiliares/', {'empresa': empresa.pk})
        for respuesta in (captura, archivo, lista):
            assert respuesta.status_code == 409 and respuesta.json()['codigo'] == 'empresa_cambiada', respuesta.content
        tipo = clasificada(captura)
        assert (tipo['tipo'], tipo['recargar']) == ('empresa', True)
        with company_context(empresa):
            assert not AuxiliarApertura.objects.exists()
        assert client.get(f'{aa.API}{apertura.pk}/auxiliares/', {'empresa': otra.pk}).status_code == 404
