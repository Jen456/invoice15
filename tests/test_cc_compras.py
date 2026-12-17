"""Cierre comercial, paquete compras: consultas que no crecen con las filas en los recibos por completar y en el lote de
claves de acceso, claves ya importadas que no vuelven a la cola, permisos y aislamiento entre empresas. Todos los datos son
ficticios y el SRI es simulado."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.adjuntos.models import Captura
from core.importacion import reporte_sri, servicios as sv, sri_autorizacion
from core.importacion.models import DocumentoImportado, EntradaLote, EventoImportacion
from core.pos import emision
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_SELLER
from tests import ayuda_compras, fabricas_recibidos as r, fabricas_sri as f, helpers
from tests.test_importacion_xml_pdf import SRISimulado

pytestmark = pytest.mark.django_db
API_CAPTURAS = '/adjuntos/api/capturas/'
A = f.clave()                                   # factura ficticia 001-002-000000271 que el SRI simulado tiene
B = f.clave(secuencial='000000272')
C = f.clave(secuencial='000000273')             # el SRI simulado no la tiene


@pytest.fixture(autouse=True)
def archivos_temporales(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)


def leer(empresa, consulta):
    with company_context(empresa):
        return consulta()


def capturas(empresa, usuario, cantidad, prefijo, **datos):
    with company_context(empresa):
        return [Captura.objects.create(company=empresa, clave=f'{prefijo}-{i:04d}', nota=f'Recibo {prefijo} {i}', creado_por=usuario,
                                       **datos) for i in range(cantidad)]


def consultas(funcion):
    with CaptureQueriesContext(connection) as capturadas:
        resultado = funcion()
    return resultado, len(capturadas)


# ---------------------------------------------------------------- recibos por completar

class TestRecibosPorCompletar:

    def test_las_consultas_no_crecen_con_los_recibos(self, client, empresa, admin):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        capturas(empresa, admin, 2, 'pocas')
        respuesta, pocas = consultas(lambda: client.get(API_CAPTURAS))
        assert respuesta.status_code == 200 and len(respuesta.json()['capturas']) == 2
        capturas(empresa, admin, 30, 'muchas')
        respuesta, muchas = consultas(lambda: client.get(API_CAPTURAS))
        assert len(respuesta.json()['capturas']) == 32
        assert muchas <= pocas, f'{pocas} consultas con 2 recibos y {muchas} con 32'

    def test_capacidades_por_fila_sin_tocar_las_del_rol(self, client, empresa, admin):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        pendiente, = capturas(empresa, admin, 1, 'pend')
        descartada, = capturas(empresa, admin, 1, 'desc', estado='descartada', motivo='Repetido')
        datos = client.get(API_CAPTURAS, {'estado': 'todas'}).json()
        por_id = {c['id']: c['capacidades'] for c in datos['capturas']}
        assert por_id[pendiente.pk]['descartar'] and por_id[pendiente.pk]['editar_nota']
        assert not por_id[descartada.pk]['descartar'] and not por_id[descartada.pk]['editar_nota']
        assert not any(por_id[descartada.pk]['vincular'].values()) and any(por_id[pendiente.pk]['vincular'].values())
        assert datos['capacidades']['descartar'] and any(datos['capacidades']['vincular'].values())   # la fila no cambió el rol

    def test_el_vendedor_solo_ve_lo_suyo_y_cada_empresa_lo_propio(self, client, empresa, empresa_b, admin):
        vendedor = helpers.crear_usuario('vendedor.cc', empresa, ROLE_SELLER)
        dueno_b = helpers.crear_usuario('dueno.cc.b', empresa_b, ROLE_OWNER)
        del_admin = capturas(empresa, admin, 3, 'admin')
        propias = capturas(empresa, vendedor, 2, 'vend')
        de_b = capturas(empresa_b, dueno_b, 4, 'otra')
        helpers.iniciar_sesion(client, vendedor, empresa=empresa)
        datos = client.get(API_CAPTURAS).json()
        assert sorted(c['id'] for c in datos['capturas']) == sorted(c.pk for c in propias) and datos['pendientes'] == 2
        assert all(c['capacidades']['editar_nota'] for c in datos['capturas'])
        client.logout()
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        ids = {c['id'] for c in client.get(API_CAPTURAS).json()['capturas']}
        assert ids == {c.pk for c in del_admin + propias} and not ids & {c.pk for c in de_b}
        assert client.get(f'/adjuntos/api/capturas/{de_b[0].pk}/').status_code == 404


    def test_vinculadas_sin_una_consulta_por_documento(self, client, empresa, empresa_b, admin):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        proveedor = ayuda_compras.crear_proveedor(empresa)
        compra_b = ayuda_compras.compra_antigua(empresa_b, ayuda_compras.crear_proveedor(empresa_b), '7.00')

        def vinculadas(cantidad, prefijo):
            for i in range(cantidad):
                compra = ayuda_compras.compra_antigua(empresa, proveedor, '10.00')
                capturas(empresa, admin, 1, f'{prefijo}{i}', estado='vinculada', documento_tipo='compra', documento_id=compra.pk)

        vinculadas(2, 'vpocas')
        _, pocas = consultas(lambda: client.get(API_CAPTURAS, {'estado': 'todas'}))
        vinculadas(20, 'vmuchas')
        # una captura que apunta a la compra de otra empresa (dato inconsistente): no se describe
        ajena, = capturas(empresa, admin, 1, 'ajena', estado='vinculada', documento_tipo='compra', documento_id=compra_b.pk)
        respuesta, muchas = consultas(lambda: client.get(API_CAPTURAS, {'estado': 'todas'}))
        assert muchas <= pocas, f'{pocas} consultas con 2 vinculadas y {muchas} con 23'
        filas = {c['id']: c['documento'] for c in respuesta.json()['capturas']}
        assert len(filas) == 23 and filas[ajena.pk]['existe'] is False and filas[ajena.pk]['titulo'] == ''
        propias = [d for i, d in filas.items() if i != ajena.pk]
        assert all(d['existe'] and d['titulo'].startswith('Compra ') and d['tipo'] == 'compra' for d in propias)
        una = next(c for c in respuesta.json()['capturas'] if c['id'] != ajena.pk)
        assert client.get(f'/adjuntos/api/capturas/{una["id"]}/').json()['captura']['documento'] == una['documento']


# ---------------------------------------------------------------- listado de compras (sin cambios: se fija lo medido)

class TestListadoDeCompras:

    def test_el_listado_no_consulta_por_fila_ni_mezcla_empresas(self, client, empresa, empresa_b, admin):
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        proveedor = ayuda_compras.crear_proveedor(empresa)
        ajena = ayuda_compras.compra_antigua(empresa_b, ayuda_compras.crear_proveedor(empresa_b), '9.00')

        def compras(cantidad):
            for i in range(cantidad):
                ayuda_compras.compra_antigua(empresa, proveedor, '10.00', credito=bool(i % 2))

        def listado():
            return client.post('/pos/purchase/', {'action': 'search'})

        compras(2)
        _, pocas = consultas(listado)
        compras(20)
        respuesta, muchas = consultas(listado)
        filas = respuesta.json()
        assert respuesta.status_code == 200 and len(filas) == 22 and ajena.pk not in {f['id'] for f in filas}
        assert muchas <= pocas, f'{pocas} consultas con 2 compras y {muchas} con 22'


# ---------------------------------------------------------------- lote de claves de acceso

@pytest.fixture
def sri(monkeypatch):
    simulado = SRISimulado({A: r.factura(), B: r.factura(secuencial='000000272')})
    monkeypatch.setattr(emision, '_cliente', simulado)
    return simulado


@pytest.fixture
def receptora():
    return helpers.crear_empresa('RECEPTORA CC', ruc=f.RUC_RECEPTOR)


@pytest.fixture
def dueno(receptora):
    return helpers.crear_usuario('dueno.cc', receptora, ROLE_OWNER)


def lote_de_texto(empresa, usuario, texto):
    with company_context(empresa):
        return sv.crear_lote_de_claves(empresa, usuario, reporte_sri.filas_de_texto(texto), 'claves')


def procesar(empresa, lote, usuario):
    with company_context(empresa):
        lote = sv.procesar_lote(lote, usuario, maximo=50, presupuesto=None)
        return lote, list(lote.entradas.select_related('documento').order_by('orden'))


def entradas_de(empresa, lote):
    return leer(empresa, lambda: list(lote.entradas.select_related('documento').order_by('orden')))


class TestLoteDeClaves:

    def test_las_consultas_no_crecen_con_las_claves(self, receptora, dueno):
        pocas = '\n'.join(f.clave(secuencial=f'{i:09d}') for i in range(1, 4))
        muchas = '\n'.join(f.clave(secuencial=f'{i:09d}') for i in range(100, 220))
        lote, n_pocas = consultas(lambda: lote_de_texto(receptora, dueno, pocas))
        lote_grande, n_muchas = consultas(lambda: lote_de_texto(receptora, dueno, muchas))
        # 120 claves: el INSERT por lotes puede partirse según el límite de parámetros del motor (SQLite), nunca una por clave
        assert n_muchas <= n_pocas + 2, f'{n_pocas} consultas con 3 claves y {n_muchas} con 120'
        assert leer(receptora, lambda: lote_grande.entradas.filter(estado='en_cola').count()) == 120
        assert lote_grande.total_archivos == 120 and lote_grande.estado == 'procesando'

    def test_la_clave_ya_importada_queda_duplicada_al_crear_el_lote(self, receptora, dueno, sri):
        primero, _ = procesar(receptora, lote_de_texto(receptora, dueno, f'{A}\n{C}'), dueno)
        llamadas = len(sri.llamadas)
        segundo = lote_de_texto(receptora, dueno, f'{A}\n{B}\n{C}')
        a, b, c = entradas_de(receptora, segundo)
        documento = leer(receptora, lambda: DocumentoImportado.objects.get(clave_acceso=A))
        assert (a.estado, a.documento_id, a.advertencias[-1]['codigo']) == ('duplicado', documento.pk, 'ya_importada')
        assert a.procesado_en is not None and a.intentos == 0
        assert (b.estado, c.estado) == ('en_cola', 'en_cola')   # C esperaba su XML: se vuelve a pedir al SRI
        assert len(sri.llamadas) == llamadas                       # crear el lote no consulta al SRI
        assert leer(receptora, lambda: EventoImportacion.objects.filter(lote=segundo, tipo='duplicado', documento=documento).count()) == 1
        segundo, entradas = procesar(receptora, segundo, dueno)
        assert [e.estado for e in entradas] == ['duplicado', 'procesado', 'pendiente_xml']
        assert len(sri.llamadas) == llamadas + 2                   # solo B y C
        assert leer(receptora, lambda: DocumentoImportado.objects.filter(clave_acceso=A).count()) == 1

    def test_todo_ya_importado_termina_el_lote_sin_cola(self, receptora, dueno, sri):
        procesar(receptora, lote_de_texto(receptora, dueno, A), dueno)
        lote = lote_de_texto(receptora, dueno, f'{A}\n{A}')
        assert [e.estado for e in entradas_de(receptora, lote)] == ['duplicado', 'duplicado'] and lote.estado == 'terminado'

    def test_lo_importado_en_otra_empresa_no_cuenta(self, receptora, dueno, sri):
        otra = helpers.crear_empresa('OTRA RECEPTORA CC', ruc='0990000009001')
        dueno_otra = helpers.crear_usuario('dueno.otra.cc', otra, ROLE_OWNER)
        procesar(otra, lote_de_texto(otra, dueno_otra, A), dueno_otra)
        assert leer(otra, lambda: DocumentoImportado.objects.filter(clave_acceso=A, estado_procesamiento='procesado').count()) == 1
        lote = lote_de_texto(receptora, dueno, A)
        entrada, = entradas_de(receptora, lote)
        assert entrada.estado == 'en_cola' and entrada.documento_id is None
        assert leer(otra, lambda: EntradaLote.objects.filter(lote_id=lote.pk).count()) == 0

    def test_api_de_claves_con_permiso_y_sin_el(self, client, receptora, dueno, sri):
        procesar(receptora, lote_de_texto(receptora, dueno, A), dueno)
        contador = helpers.crear_usuario('conta.claves.cc', receptora, ROLE_ACCOUNTANT)
        helpers.iniciar_sesion(client, contador, empresa=receptora)
        assert client.post('/importacion/api/lotes/claves/', {'texto': A}).status_code == 403
        client.logout()
        helpers.iniciar_sesion(client, dueno, empresa=receptora)
        respuesta = client.post('/importacion/api/lotes/claves/', {'texto': A})
        assert respuesta.status_code == 201, respuesta.content[:300]
        lote = respuesta.json()['lote']
        assert lote['estado']['id'] == 'terminado' and leer(receptora, lambda: EntradaLote.objects.filter(lote_id=lote['id']).get().estado) == 'duplicado'


# ---------------------------------------------------------------- listado de lotes

CAMPOS_RESUMEN = ('por_estado', 'pendientes', 'sin_xml', 'reintentables', 'progreso', 'estado', 'total_archivos')


class TestListadoDeLotes:

    def test_consultas_constantes_y_mismo_resumen_que_el_detalle(self, client, receptora, dueno, sri):
        helpers.iniciar_sesion(client, dueno, empresa=receptora)
        procesar(receptora, lote_de_texto(receptora, dueno, f'{A}\n{C}'), dueno)   # C queda sin XML y se puede reintentar
        _, pocas = consultas(lambda: client.get('/importacion/api/lotes/'))
        for i in range(8):
            lote_de_texto(receptora, dueno, f.clave(secuencial=f'{500 + i:09d}'))
        respuesta, muchas = consultas(lambda: client.get('/importacion/api/lotes/'))
        assert muchas <= pocas, f'{pocas} consultas con 1 lote y {muchas} con 9'
        lotes = respuesta.json()['lotes']
        assert len(lotes) == 9 and (lotes[-1]['sin_xml'], lotes[-1]['reintentables']) == (1, 1)
        for lote in lotes:
            detalle = client.get(f'/importacion/api/lotes/{lote["id"]}/').json()['lote']
            assert {c: lote[c] for c in CAMPOS_RESUMEN} == {c: detalle[c] for c in CAMPOS_RESUMEN}
        _, pagina_pocas = consultas(lambda: client.get('/importacion/lotes/'))
        lote_de_texto(receptora, dueno, f.clave(secuencial='000000900'))
        pagina, pagina_muchas = consultas(lambda: client.get('/importacion/lotes/'))
        assert pagina.status_code == 200 and pagina_muchas <= pagina_pocas

    def test_cada_empresa_ve_sus_lotes(self, client, receptora, dueno, sri):
        otra = helpers.crear_empresa('OTRA LOTES CC', ruc='0990000008001')
        dueno_otra = helpers.crear_usuario('dueno.lotes.cc', otra, ROLE_OWNER)
        ajeno = lote_de_texto(otra, dueno_otra, A)
        propio = lote_de_texto(receptora, dueno, B)
        helpers.iniciar_sesion(client, dueno, empresa=receptora)
        assert [l['id'] for l in client.get('/importacion/api/lotes/').json()['lotes']] == [propio.pk]
        assert client.get(f'/importacion/api/lotes/{ajeno.pk}/').status_code == 404
