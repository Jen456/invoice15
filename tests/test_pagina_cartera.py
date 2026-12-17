"""Pantalla «Cartera inicial» (paquete U4): /contabilidad/apertura/cartera/ (cartera.html, cartera.js, cartera_comun.js).

Lo común de toda página del recorrido (tabla de páginas, permisos para abrirla, licencia, dos empresas, migas) lo prueba
tests/test_paginas_contables.py; aquí va lo propio de esta:

- el formulario lleva los nombres de campo de la API de P4 y los valores del modelo (tipos, subtipos, medios, límite del
  respaldo, cuentas de resultados), y ninguno que la API no lea; la hoja va toda bajo `.fp-cartera`;
- las rutas que consume el JavaScript (cartera_comun.js, `RUTAS`) son las de P4 y la lista de cuentas;
- lo que arma el JavaScript (cobro, pago, otro descargo con su archivo, anular, contabilizar) lo acepta la API real; lo que
  responde (errores de campo, `importe_excede`, archivo inválido, documento vinculado, «sin respaldo», documento vigente
  del linaje con sus totales sin el lado contrario) es lo que la pantalla sabe llevar a su campo, a su fila y a sus totales
  (con Node; sin él se omiten);
- Consulta solo lee; sin apertura confirmada, la página dice qué falta; con dos empresas, lo que envía la pestaña de la
  empresa anterior es 409 `empresa_cambiada` y no escribe nada (en PostgreSQL, con la seguridad por filas:
  `pytest_pg.sh … tests/test_pagina_cartera.py`).

Cómo se ve y se usa de verdad (360 y 1280 px, errores, 413, sesión caducada, empresa cambiada, 403) lo comprueba el guion
de navegador de contable/entrega-recorrido/registros-u4/. Datos ficticios: DEMOSTRACIÓN y OTRA-DEMO."""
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
from django.utils import timezone

from core.contabilidad import cartera_inicial as servicio
from core.contabilidad import vistas_cartera_inicial, vistas_cuentas
from core.contabilidad.models import AplicacionAuxiliar, AuxiliarApertura, Contabilizacion
from core.pos.choices import MEDIOS_DE_PAGO
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, Membership
from tests import ayudas_auxiliares as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

RAIZ = Path(settings.BASE_DIR)
PLANTILLA = RAIZ / 'core/contabilidad/templates/contabilidad/cartera.html'
JS = RAIZ / 'static/contabilidad/js'
COMUN, CLIENTE, PANTALLA = JS / 'cartera_comun.js', JS / 'api.js', JS / 'cartera.js'
PAGINA, API = '/contabilidad/apertura/cartera/', '/contabilidad/api/'
NODE = shutil.which('node')
con_node = pytest.mark.skipif(NODE is None, reason='sin node: la lógica de la pantalla se prueba con tests/frontend/')
ESCRIPT = re.compile(r'<script id="fp-contable-pagina" type="application/json">(.*?)</script>', re.S)
_claves = count(1)


# ---------------------------------------------------------------- ayudas

class Formularios(HTMLParser):
    """Los controles de cada formulario de la página por su atributo `data-fp-…`: `{form: [control]}`."""

    def __init__(self):
        super().__init__()
        self.formularios, self.actual = {}, None

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == 'form':
            self.actual = next((k for k in a if k.startswith('data-fp-')), None)
            self.formularios[self.actual] = []
        elif self.actual is not None and etiqueta in ('input', 'select', 'textarea'):
            self.formularios[self.actual].append(a)

    def handle_endtag(self, etiqueta):
        if etiqueta == 'form':
            self.actual = None


def formularios():
    lector = Formularios()
    lector.feed(PLANTILLA.read_text(encoding='utf-8'))
    return lector.formularios


def nombres(controles):
    return {c['name'] for c in controles if 'name' in c}


def js(expresion):
    """Evalúa `expresion` en Node con `C` = cartera_comun.js y `F` = api.js (el cliente común) y devuelve su JSON."""
    guion = (f'const C = require({json.dumps(str(COMUN))}); const F = require({json.dumps(str(CLIENTE))});'
             f'process.stdout.write(JSON.stringify({expresion}));')
    salida = subprocess.run([NODE, '-e', guion], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(salida.stdout)


def j(valor):
    return json.dumps(valor, ensure_ascii=False)


def entrar(client, empresa, rol=ROLE_OWNER):
    usuario = helpers.crear_usuario(f'u4c.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def datos_de(respuesta):
    return json.loads(ESCRIPT.search(respuesta.content.decode()).group(1))


def clave():
    return f'u4-cartera-{next(_claves):06d}'


def enviar(client, empresa, ruta, datos, empresa_cuerpo=None):
    cuerpo = {**datos, 'empresa': (empresa_cuerpo or empresa).pk}
    return client.post(f'{API}{ruta}?empresa={empresa.pk}', json.dumps(cuerpo), content_type='application/json')


def leer(client, empresa, ruta, **consulta):
    return client.get(f'{API}{ruta}', {**consulta, 'empresa': empresa.pk})


def registrar(client, empresa, auxiliar_id, valores, naturaleza='cliente', archivo=None, clave_=None):
    """POST apertura/cartera/<id>/aplicaciones/ con el cuerpo que arma la pantalla (`C.cuerpoDeAplicacion`): JSON o, con
    archivo, multipart (como `fp.subir`)."""
    cuerpo = {**js(f'C.cuerpoDeAplicacion({j(naturaleza)}, {j(valores)})'), 'clave': clave_ or clave()}
    ruta = f'apertura/cartera/{auxiliar_id}/aplicaciones/'
    if archivo is None:
        return enviar(client, empresa, ruta, cuerpo)
    return client.post(f'{API}{ruta}?empresa={empresa.pk}', {**cuerpo, 'empresa': empresa.pk, 'archivo': archivo})


def pdf(nombre='retencion.pdf'):
    return SimpleUploadedFile(nombre, ac.PDF_RESPALDO, content_type='application/pdf')


COBRO = {'tipo': 'cobro', 'fecha': '2026-01-15', 'importe': '500,00', 'medio': 'transferencia', 'referencia': 'TRX-DEMO-1'}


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
def cartera(empresa, cuentas):
    """La apertura didáctica confirmada con sus dos facturas de clientes (2 000 y 1 000)."""
    return ac.apertura_con_cartera(empresa, cuentas)


# ---------------------------------------------------------------- la plantilla

class TestPlantilla:

    def test_el_registro_lleva_los_campos_de_la_api(self):
        """Los del POST de P4 (cartera_inicial._leer) y nada más; el filtro, los de la lista."""
        f = formularios()
        assert nombres(f['data-fp-aplicar']) == {'tipo', 'subtipo', 'fecha', 'importe', 'medio', 'referencia', 'nota',
                                                 'cuenta_contrapartida_id', 'archivo'}
        assert nombres(f['data-fp-filtro']) == {'estado', 'q'}
        archivo = next(c for c in f['data-fp-aplicar'] if c.get('name') == 'archivo')
        assert (archivo['type'], archivo['accept']) == ('file', '.pdf,.jpg,.jpeg,.png')
        tipos = sorted(c['value'] for c in f['data-fp-aplicar'] if c.get('name') == 'tipo')
        assert tipos == ['cobro', 'otro_descargo']   # el de la naturaleza lo pone el guion (cobro o pago)
        referencia = next(c for c in f['data-fp-aplicar'] if c.get('name') == 'referencia')
        assert referencia['maxlength'] == '100'
        assert next(c for c in f['data-fp-aplicar'] if c.get('name') == 'nota')['maxlength'] == str(servicio.NOTA_MAX)

    def test_las_acciones_de_un_cobro_y_lo_que_se_marca(self):
        """Anular `{motivo, fecha?}`, contabilizar `{cuenta_contrapartida_id?, fecha?}` y recontabilizar `{clave, motivo,
        fecha?}` los arma el guion; la marca «Sin respaldo» sale de `aplicaciones_sin_respaldo` y de `sin_respaldo`."""
        guion = re.sub(r'/\*.*?\*/|//[^\n]*', '', PANTALLA.read_text(encoding='utf-8'), flags=re.S)
        for trozo in ("entradaDe('motivo'", "entradaDe('fecha'", "name: 'cuenta_contrapartida_id'", 'C.sinRespaldo(ap)',
                      'C.marcaDeLaFila(fila)', 'C.casar(filas, datos)', 'C.totalesActualizados(', "fp.subir(ruta",
                      "{clavero: claveros.recontabilizar}", "getElementById('fpCartera')"):
            assert trozo in guion, trozo
        fuente = PLANTILLA.read_text(encoding='utf-8')
        assert fuente.index("{% static 'contabilidad/js/cartera_comun.js' %}") < fuente.index("{% static 'contabilidad/js/cartera.js' %}")
        assert "{% static 'contabilidad/css/cartera.css' %}" in fuente

    def test_la_hoja_va_bajo_su_pagina(self):
        hoja = Path(finders.find('contabilidad/css/cartera.css')).read_text(encoding='utf-8')
        sin_comentarios = re.sub(r'/\*.*?\*/', '', hoja, flags=re.S)
        for selector in re.findall(r'([^{}]+)\{', sin_comentarios):
            assert all(parte.strip().startswith(('.fp-cartera', '@')) for parte in selector.split(',')), selector

    @con_node
    def test_valores_del_modelo(self):
        assert [tuple(p) for p in js('C.MEDIOS')] == list(MEDIOS_DE_PAGO)
        assert [p[0] for p in js('C.SUBTIPOS')] == list(servicio.SUBTIPOS)
        assert [p[0] for p in js('C.TIPOS')] == list(servicio.TIPOS)
        assert [p[0] for p in js('C.ESTADOS_LISTA')] == list(servicio.ESTADOS_LISTA)
        assert js('C.DE_RESULTADOS') == list(servicio.DE_RESULTADOS)
        assert {k: v['tipo'] for k, v in js('C.DE_LA_NATURALEZA').items()} == {
            n: tipo for n, (tipo, _) in servicio.DE_LA_NATURALEZA.items()}
        assert js('C.LIMITE_RESPALDO.bytes') == servicio.MAX_BYTES
        assert js('[C.NOTA_MAX, C.REFERENCIA_MAX]') == [servicio.NOTA_MAX, 100]

    @con_node
    def test_rutas_del_javascript(self):
        v = vistas_cartera_inicial
        esperadas = {'cartera': v.CarteraApi, 'documento': v.DocumentoApi, 'aplicaciones': v.AplicacionesApi,
                     'anular': v.AnularApi, 'contabilizar': v.ContabilizarApi, 'recontabilizar': v.RecontabilizarApi,
                     'descargar': v.DescargarApi, 'cuentas': vistas_cuentas.CuentasApi}
        rutas = js('Object.fromEntries(Object.keys(C.RUTAS).map(n => [n, C.ruta(n, 1)]))')
        assert set(rutas) == set(esperadas)
        for nombre, ruta in rutas.items():
            assert resolve(API + ruta).func.view_class is esperadas[nombre], nombre


# ---------------------------------------------------------------- lo que arma la pantalla, contra la API real

@con_node
class TestContraLaApi:

    def test_cobrar_casar_la_fila_y_los_totales(self, client, empresa, cuentas, cartera):
        """El cobro de la aceptación 3 (500 de la factura de 2 000 por transferencia a Bancos) con el cuerpo de la pantalla:
        contabilizado, con respaldo; la respuesta casa con su fila y deja los totales de la cartera."""
        entrar(client, empresa)
        lista = leer(client, empresa, 'apertura/cartera/').json()
        assert lista['corte'] == '2025-12-31' and [d['saldo'] for d in lista['cartera']] == ['2000.00', '1000.00']
        factura = cartera['facturas'][0]
        respuesta = registrar(client, empresa, factura.pk, {**COBRO, 'cuenta_contrapartida_id': str(cuentas['bancos'].pk)})
        assert respuesta.status_code == 201, respuesta.content
        datos = respuesta.json()
        assert (datos['aplicacion']['contabilidad']['estado'], datos['aplicacion']['sin_respaldo']) == ('confirmado', False)
        assert js(f'C.casar({j(lista["cartera"])}, {j(datos)})') == 0
        fila = js(f'C.filaActualizada({j(lista["cartera"][0])}, {j(datos["auxiliar"])})')
        assert (fila['aplicado'], fila['saldo']) == ('500.00', '1500.00')
        totales = js(f'C.totalesActualizados({j(lista["totales"])}, {j(datos["cartera"])}, "cliente")')
        assert totales == {**lista['totales'], 'aplicado': '500.00', 'saldo': '2500.00'}
        assert totales == leer(client, empresa, 'apertura/cartera/').json()['totales']   # lo mismo que la lista leída otra vez
        assert js(f'C.textoDelRegistro({j(datos)}, "cliente", F.formato.importe)').startswith('Cobro de 500,00 registrado y contabilizado')
        # otro cobro y el mismo envío otra vez (doble clic: la misma clave): uno solo más
        segundo = {**COBRO, 'importe': '100', 'cuenta_contrapartida_id': str(cuentas['bancos'].pk)}
        assert registrar(client, empresa, factura.pk, segundo, clave_='u4-cartera-doble-clic').status_code == 201
        otra_vez = registrar(client, empresa, factura.pk, segundo, clave_='u4-cartera-doble-clic')
        assert (otra_vez.status_code, otra_vez.json()['repetido']) == (200, True)
        assert js(f'C.textoDelRegistro({j(otra_vez.json())}, "cliente", F.formato.importe)').startswith('Ese registro ya estaba guardado')
        with company_context(empresa):
            assert AplicacionAuxiliar.objects.filter(raiz_id=factura.pk, estado='vigente').count() == 2

    def test_sin_respaldo_sin_cuenta_contabilizar_y_anular(self, client, empresa, cuentas, cartera):
        """Sin referencia, archivo ni cuenta se guarda igual: con la excepción y «Sin respaldo» en la lista y el detalle.
        Contabilizar con la cuenta y anular con su motivo, con los cuerpos de la pantalla."""
        entrar(client, empresa)
        factura = cartera['facturas'][1]
        sin = {**COBRO, 'importe': '200', 'medio': 'efectivo', 'referencia': ''}
        assert 'Sin respaldo' in js(f'C.avisoDeRespaldo({j(sin)}, null)')
        datos = registrar(client, empresa, factura.pk, sin).json()
        aplicacion = datos['aplicacion']
        assert (aplicacion['sin_respaldo'], aplicacion['contabilidad']['estado']) == (True, 'con_excepcion')
        assert js(f'C.contabilidadDe({j(aplicacion)}).excepciones') == [servicio.EXCEPCIONES['cuenta_sin_configurar']]
        fila = next(d for d in leer(client, empresa, 'apertura/cartera/').json()['cartera'] if d['id'] == factura.pk)
        assert js(f'C.marcaDeLaFila({j(fila)})') == 'Sin respaldo (1)'
        detalle = leer(client, empresa, f'apertura/cartera/{factura.pk}/').json()
        assert js(f'C.sinRespaldo({j(detalle["aplicaciones"][0])})') is True
        funcion = {'acciones': {'ver': True, 'cobrar': True, 'anular': True}}
        assert js(f'C.accionesDeLaAplicacion({j(funcion)}, {j(detalle["aplicaciones"][0])})') == {
            'anular': True, 'contabilizar': True, 'recontabilizar': False}
        cuerpo = js(f'C.cuerpoDeContabilizar({{cuenta_contrapartida_id: "{cuentas["caja"].pk}", fecha: ""}})')
        hecho = enviar(client, empresa, f'apertura/cartera/aplicaciones/{aplicacion["id"]}/contabilizar/', cuerpo)
        assert hecho.status_code == 200 and hecho.json()['aplicacion']['contabilidad']['estado'] == 'confirmado', hecho.content
        sin_motivo = enviar(client, empresa, f'apertura/cartera/aplicaciones/{aplicacion["id"]}/anular/', js('C.cuerpoDeAnular({motivo: ""})'))
        assert sin_motivo.status_code == 400 and 'motivo' in sin_motivo.json()['errores'], sin_motivo.content
        anulada = enviar(client, empresa, f'apertura/cartera/aplicaciones/{aplicacion["id"]}/anular/',
                         js('C.cuerpoDeAnular({motivo: " Se registró dos veces. ", fecha: ""})'))
        assert anulada.status_code == 200, anulada.content
        contabilidad = anulada.json()['aplicacion']['contabilidad']
        assert (contabilidad['estado'], contabilidad['reverso'] is not None, anulada.json()['auxiliar']['saldo']) == (
            'anulado', True, '1000.00')

    def test_otro_descargo_con_su_archivo(self, client, empresa, cuentas, cartera):
        entrar(client, empresa)
        valores = {'tipo': 'otro_descargo', 'subtipo': 'retencion_recibida', 'fecha': '2026-01-21', 'importe': '20',
                   'medio': 'transferencia', 'referencia': 'RET-001-0001', 'nota': 'Retención del 1 % entregada en enero (ficticia).',
                   'cuenta_contrapartida_id': str(cuentas['credito_iva'].pk)}
        assert 'medio' not in js(f'C.cuerpoDeAplicacion("cliente", {j(valores)})')
        respuesta = registrar(client, empresa, cartera['facturas'][0].pk, valores, archivo=pdf())
        assert respuesta.status_code == 201, respuesta.content
        aplicacion = respuesta.json()['aplicacion']
        assert aplicacion['archivo']['recurso']['api'].endswith(f'/aplicaciones/{aplicacion["id"]}/descargar/')
        assert [a['codigo'] for a in aplicacion['avisos']] == ['retencion_sobre_saldo_inicial']
        assert js(f'C.queEs({j(aplicacion)})') == 'Otro descargo · Retención recibida · RET-001-0001'
        descarga = client.get(aplicacion['archivo']['recurso']['api'], {'empresa': empresa.pk})
        assert descarga.status_code == 200 and descarga['Content-Disposition'].startswith('attachment')

    def test_los_errores_van_a_su_campo_del_formulario(self, client, empresa, cuentas, cartera):
        """Lo que responde el servidor cuando algo está mal llega a un campo que la pantalla tiene; nada se guarda."""
        entrar(client, empresa)
        campos = nombres(formularios()['data-fp-aplicar'])
        factura = cartera['facturas'][0]
        casos = [
            ({**COBRO, 'importe': '2500'}, None, {'importe'}),                                      # importe_excede
            ({**COBRO, 'medio': 'cheque', 'referencia': '', 'importe': 'x', 'fecha': '2025-12-01'}, None,
             {'importe', 'referencia', 'fecha'}),
            ({**COBRO, 'cuenta_contrapartida_id': str(cuentas['ventas'].pk)}, None, {'cuenta_contrapartida_id'}),
            ({'tipo': 'otro_descargo', 'subtipo': '', 'fecha': '2026-01-21', 'importe': '20'}, None, {'subtipo', 'nota', 'archivo'}),
            (COBRO, SimpleUploadedFile('cobro.pdf', b'no es un pdf', content_type='application/pdf'), {'archivo'}),
        ]
        for valores, archivo, esperados in casos:
            respuesta = registrar(client, empresa, factura.pk, valores, archivo=archivo)
            assert respuesta.status_code == 400, (valores, respuesta.content)
            clasificada = js(f'F.clasificar({{estado: 400, datos: {j(respuesta.json())}}})')
            errores = js(f'C.erroresDeAplicacion({j(clasificada)})')
            assert esperados <= set(errores), (valores, errores)
            assert set(errores) <= campos, errores   # cada error tiene su campo en el formulario
        with company_context(empresa):
            assert not AplicacionAuxiliar.objects.exists()
        # el 413 de nginx (no es JSON) va al campo del archivo
        assert js("C.erroresDeAplicacion(F.clasificar({estado: 413, datos: null}))") == {'archivo': [js('F.TEXTOS.grande')]}

    def test_contrapartidas_que_ofrece(self, client, empresa, cuentas, cartera):
        entrar(client, empresa)
        todas = leer(client, empresa, 'cuentas/').json()['cuentas']
        clientes = cuentas['clientes'].pk
        ofrecidas = {c['codigo'] for c in js(f'C.contrapartidas({j(todas)}, "cobro", {clientes})')}
        assert '1.1.02' in ofrecidas and '1.1.01' in ofrecidas
        assert not ofrecidas & {'1.1.03', '4.1.01', '5.1.01', '6.1.01', '1', '2'}   # la propia, de resultados y grupos
        assert '6.1.01' in {c['codigo'] for c in js(f'C.contrapartidas({j(todas)}, "otro_descargo", {clientes})')}

    def test_un_documento_vinculado_se_cobra_en_la_aplicacion(self, client, empresa, cuentas):
        """Un auxiliar vinculado a su cuenta por cobrar no se cobra aquí: sin botón, y el envío es 409 con dónde."""
        usuario = entrar(client, empresa)
        cxc, numero = aa.cuenta_por_cobrar(empresa, usuario, '0912345678', '2000.00')
        apertura, lineas = aa.confirmada(empresa, cuentas)
        uno = aa.agregados(client, empresa, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'cxc_id': cxc.pk}])['ids'][0]
        fila = next(d for d in leer(client, empresa, 'apertura/cartera/').json()['cartera'] if d['id'] == uno)
        funcion = datos_de(client.get(PAGINA))['funciones']['cartera_inicial']
        assert js(f'C.accionesDeLaFila({j(funcion)}, {j(fila)})') == {'cobrar': False, 'descargar': False}
        assert js(f'C.textoDeVinculo({j(fila["vinculo"])})') == {'texto': f'Se cobra en Cuentas por cobrar ({numero}).',
                                                                'url': '/pos/ctas/collect/'}
        negado = registrar(client, empresa, uno, COBRO)
        assert negado.status_code == 409 and negado.json()['codigo'] == 'auxiliar_vinculado'
        assert negado.json()['vinculo']['url'] == '/pos/ctas/collect/'

    def test_la_respuesta_trae_el_documento_vigente_del_linaje(self, client, empresa, cuentas, cartera):
        """Tras un ajuste (Parte E, simulado por ORM como en tests/test_cartera_inicial.py::TestLinaje) la lista muestra el
        sucesor y la respuesta de escritura sobre un cobro del antecesor también: la pantalla casa la fila por `id` o por
        `raiz`, y los totales son los de la cartera sin el lado contrario."""
        entrar(client, empresa)
        factura = cartera['facturas'][0]
        sin_cuenta = registrar(client, empresa, factura.pk, {**COBRO, 'importe': '300'}).json()['aplicacion']['id']
        with company_context(empresa):
            AuxiliarApertura.objects.filter(pk=factura.pk).update(estado='anulado', anulado_en=timezone.now(),
                                                                  motivo_anulacion='Ajuste ficticio')
        sucesor = ac.auxiliar_de_cartera(empresa, cartera['lineas']['clientes'], '1800.00', antecesor=factura, raiz_id=factura.pk,
                                         identificacion=factura.tercero_identificacion, nombre=factura.tercero_nombre,
                                         numero=factura.documento_numero)
        vieja = [{'id': factura.pk, 'raiz': factura.pk, 'saldo': '1700.00'}, {'id': cartera['facturas'][1].pk,
                                                                              'raiz': cartera['facturas'][1].pk}]
        hecho = enviar(client, empresa, f'apertura/cartera/aplicaciones/{sin_cuenta}/contabilizar/',
                       {'cuenta_contrapartida_id': cuentas['caja'].pk})
        assert hecho.status_code == 200, hecho.content
        assert hecho.json()['auxiliar']['id'] == sucesor.pk
        assert js(f'C.casar({j(vieja)}, {j(hecho.json())})') == 0   # por la raíz: la lista vieja todavía tenía el antecesor
        lista = leer(client, empresa, 'apertura/cartera/').json()
        assert js(f'C.casar({j(lista["cartera"])}, {j(hecho.json())})') == next(
            i for i, d in enumerate(lista['cartera']) if d['id'] == sucesor.pk)
        totales = js(f'C.totalesActualizados({j(lista["totales"])}, {j(hecho.json()["cartera"])}, "cliente")')
        assert totales == lista['totales']
        # el detalle pedido por la raíz es el del sucesor
        assert leer(client, empresa, f'apertura/cartera/{factura.pk}/').json()['auxiliar']['id'] == sucesor.pk


# ---------------------------------------------------------------- permisos y empresas

@con_node
class TestPermisosYEmpresas:

    def test_consulta_solo_lee(self, client, empresa, cuentas, cartera):
        entrar(client, empresa, ROLE_READONLY)
        funcion = datos_de(client.get(PAGINA))['funciones']['cartera_inicial']
        assert js(f'C.acciones({j(funcion)})') == {'ver': True, 'cobrar': False, 'anular': False}
        fila = leer(client, empresa, 'apertura/cartera/').json()['cartera'][0]
        assert js(f'C.accionesDeLaFila({j(funcion)}, {j(fila)})') == {'cobrar': False, 'descargar': False}
        negado = registrar(client, empresa, fila['id'], COBRO)
        assert negado.status_code == 403
        assert js(f'F.clasificar({{estado: 403, datos: {j(negado.json())}}}).tipo') == 'permiso'

    def test_el_contador_cobra(self, client, empresa, cuentas, cartera):
        entrar(client, empresa, ROLE_ACCOUNTANT)
        funcion = datos_de(client.get(PAGINA))['funciones']['cartera_inicial']
        fila = leer(client, empresa, 'apertura/cartera/').json()['cartera'][0]
        assert js(f'C.accionesDeLaFila({j(funcion)}, {j(fila)})') == {'cobrar': True, 'descargar': True}
        assert registrar(client, empresa, fila['id'], COBRO).status_code == 201

    def test_sin_apertura_confirmada_dice_que_falta(self, client, otra):
        ac.plan_minimo(otra)
        entrar(client, otra)
        pagina = client.get(PAGINA)
        assert pagina.status_code == 200
        # la pantalla tiene dónde decirlo y lo dice con `corte: null` (no un error)
        assert 'data-fp-sin-apertura' in pagina.content.decode()
        guion = PANTALLA.read_text(encoding='utf-8')
        assert 'const sin = estado.datos && !estado.datos.corte;' in guion and 'enlaceDeFalta(f)' in guion
        funcion = datos_de(pagina)['funciones']['cartera_inicial']
        assert [f['url'] for f in funcion['faltan']] == ['/contabilidad/apertura/']
        datos = leer(client, otra, 'apertura/cartera/').json()
        assert (datos['corte'], datos['cartera'], datos['totales']['saldo']) == (None, [], None)

    def test_la_pestana_de_la_empresa_anterior_no_escribe(self, client, empresa, otra, cuentas, cartera):
        """Tras cambiar de empresa en otra pestaña, el cobro que manda la pestaña vieja es 409 `empresa_cambiada` («Recargar
        la empresa activa») y no se guarda nada; el documento de A no se ve desde B."""
        ac.plan_minimo(otra)
        usuario = entrar(client, empresa)
        factura = cartera['facturas'][0]
        Membership.objects.create(user=usuario, company=otra, group=Group.objects.get(name=ROLE_OWNER))
        assert client.post('/empresas/cambiar/', {'company': otra.pk}).status_code in (200, 302)
        respuestas = [leer(client, empresa, 'apertura/cartera/'), registrar(client, empresa, factura.pk, COBRO),
                      registrar(client, empresa, factura.pk, {**COBRO, 'referencia': ''}, archivo=pdf())]
        for r in respuestas:
            assert r.status_code == 409 and r.json()['codigo'] == 'empresa_cambiada', r.content
        tipo = js(f'F.clasificar({{estado: 409, datos: {j(respuestas[1].json())}}})')
        assert (tipo['tipo'], tipo['recargar']) == ('empresa', True)
        with company_context(empresa):
            assert not AplicacionAuxiliar.objects.exists() and not Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar').exists()
        assert leer(client, otra, f'apertura/cartera/{factura.pk}/').status_code == 404
        assert leer(client, otra, 'apertura/cartera/').json()['cartera'] == []
