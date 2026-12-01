"""«Configuración → Numeración» (piloto FPA_NUMERACION_PILOTO, core/configuracion/numeracion.py): tabla de establecimientos y
puntos × documentos con el PRÓXIMO número, revisión y confirmación en lote (todo o nada), no retroceso, idempotencia,
«Empezar en 1 los vacíos», confirmación según el asistente, piloto sí/no (las pantallas de siempre no cambian fuera del
piloto), permisos y empresa activa (404), agregar punto, menú y migración. Empresas ficticias y SRI simulado."""
import importlib

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from core.configuracion import numeracion as nm
from core.configuracion import puntos as pt
from core.configuracion import servicios as sv
from core.pos.models import BillingSetup, EmissionPoint, Establishment, Receipt
from core.security.models import Module
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog
from core.tenancy.pestanas import EMPRESA_CAMBIADA
from tests import helpers
from tests.test_b0_contratos import estado_menu
from tests.test_emision_sri import comprador, dueno, empresa, leer, p12, producto, sri, vender, web  # noqa: F401
from tests.test_puntos_por_usuario import centro, crear_local, entrar, norte  # noqa: F401

pytestmark = pytest.mark.django_db
URL = '/configuracion/numeracion/'
ESTADO = URL + 'estado.json'
JSON = {'HTTP_ACCEPT': 'application/json'}


@pytest.fixture
def piloto(settings, empresa):  # noqa: F811
    settings.FPA_NUMERACION_PILOTO = [empresa.ruc]
    return empresa


def seq(empresa, estab, pto, tipo, ambiente=2):  # noqa: F811
    return leer(empresa, lambda: Receipt.objects.filter(establishment_code=estab, issuing_point_code=pto, voucher_type=tipo,
                                                        environment_type=ambiente).first())


def revisar(cliente, celdas, json=True, **extra):
    return cliente.post(URL, {'action': 'revisar', 'ambiente': '2', **celdas, **extra}, **(JSON if json else {}))


def aplicar(cliente, celdas, json=True, confirmo=True, **extra):
    datos = {'action': 'aplicar', 'ambiente': '2', **celdas, **extra}
    if confirmo:
        datos['confirmo'] = 'on'
    return cliente.post(URL, datos, **(JSON if json else {}))


def c(punto, tipo):
    return f'c-{punto.pk}-{tipo}'


def auditorias(empresa, accion):  # noqa: F811
    return list(AuditLog.objects.filter(company=empresa, action=accion).order_by('pk').values_list('detail', flat=True))


# ---------------------------------------------------------------- piloto: sí y no

class TestPiloto:

    def test_fuera_del_piloto_todo_sigue_igual(self, web, empresa, centro, norte):  # noqa: F811
        r = web.get(URL)
        assert r.status_code == 302 and r['Location'] == pt.URL
        assert web.get(ESTADO).status_code == 404 and web.get(URL + 'sri.json').status_code == 404
        assert web.get(URL + 'sri/').status_code == 302
        assert revisar(web, {c(norte, '07'): '5'}).status_code == 404
        assert aplicar(web, {c(norte, '07'): '5'}).status_code == 404
        assert web.get('/configuracion/facturacion/paso/3/').status_code == 200
        assert web.get('/configuracion/facturacion/otros/').status_code == 200
        html = web.get(pt.URL).content.decode()
        assert 'Guardar y confirmar numeración' in html and URL not in html and 'Traer establecimientos del SRI' not in html
        r = web.post(pt.URL, {'action': 'numeracion', 'n-point': norte.pk, 'n-tipo': '07', 'n-ambiente': '2',
                              'n-mode': 'nuevo', 'n-confirm': 'on'}, **JSON)
        assert r.status_code == 200 and seq(empresa, '002', '001', '07').confirmed_at is not None
        faltan = leer(empresa, lambda: sv.requisitos_de_emision(empresa, '03', False, norte))
        assert faltan[0]['url'] == sv.URL_PUNTOS and '«Locales y puntos de emisión»' in faltan[0]['mensaje']
        assert URL not in web.get('/dashboard/').content.decode()   # el menú no lo muestra

    def test_en_el_piloto_las_pantallas_anteriores_llevan_aqui(self, web, piloto, centro, norte):  # noqa: F811
        for ruta in ('/configuracion/facturacion/paso/3/', '/configuracion/facturacion/otros/'):
            r = web.get(ruta)
            assert r.status_code == 302 and r['Location'] == URL, ruta
        assert nm.MENSAJES['usa_numeracion'] in web.get(URL).content.decode()   # el aviso de la redirección
        r = web.post('/configuracion/facturacion/paso/3/', {'ambiente': '2', '01-mode': 'mantener'})
        assert r.status_code == 302 and r['Location'] == URL
        r = web.post('/configuracion/facturacion/otros/', {'tipo': '07', '07-mode': 'nuevo', '07-confirm': 'on'})
        assert r.status_code == 302 and r['Location'] == URL and seq(piloto, '001', '002', '07') is None
        r = web.post(pt.URL, {'action': 'numeracion', 'n-point': norte.pk, 'n-tipo': '07', 'n-ambiente': '2',
                              'n-mode': 'nuevo', 'n-confirm': 'on'}, **JSON)
        assert r.status_code == 400 and r.json() == {'ok': False, 'mensaje': nm.MENSAJES['usa_numeracion'], 'url': URL}
        assert seq(piloto, '002', '001', '07') is None
        html = web.get(pt.URL).content.decode()
        assert 'Ir a Numeración' in html and 'Guardar y confirmar numeración' not in html and f'{URL}sri/' in html
        faltan = leer(piloto, lambda: sv.requisitos_de_emision(piloto, '03', False, norte))
        assert faltan[0]['url'] == URL and faltan[0]['paso'] == 'numeracion' and '«Numeración»' in faltan[0]['mensaje']
        assert f'href="{URL}"' in web.get('/dashboard/').content.decode()   # el menú lo muestra

    def test_lista_de_ruc_y_asterisco(self, settings, empresa):  # noqa: F811
        settings.FPA_NUMERACION_PILOTO = []
        assert not nm.numeracion_habilitada(empresa) and not nm.numeracion_habilitada(None)
        settings.FPA_NUMERACION_PILOTO = ['0999999999001', f' {empresa.ruc} ']
        assert nm.numeracion_habilitada(empresa)
        settings.FPA_NUMERACION_PILOTO = ['*']
        assert nm.numeracion_habilitada(empresa)
        otra = helpers.crear_empresa('GEMELA')
        from core.pos.models import Company
        Company.objects.filter(pk=otra.pk).update(ruc=empresa.ruc)   # un RUC compartido no habilita (como el diseño)
        settings.FPA_NUMERACION_PILOTO = [empresa.ruc]
        assert not nm.numeracion_habilitada(empresa)


# ---------------------------------------------------------------- tabla y JSON de estado

class TestTabla:

    def test_estado_por_establecimiento_punto_y_documento(self, web, piloto, centro, norte):  # noqa: F811
        crear_local(piloto, estab='003', punto='001', nombre='Sur', confirmar=False)
        leer(piloto, lambda: Establishment.objects.filter(code='002').update(tradename='FacturaPorAquí'))
        estado = web.get(ESTADO).json()
        assert estado['ambiente'] == {'codigo': 2, 'nombre': 'PRODUCCIÓN'} == estado['ambiente_empresa']
        assert [t['tipo'] for t in estado['tipos']] == ['01', '04', '07', '03', '05', '06']
        assert estado['setup_completo'] is True and estado['confirma_al_guardar'] is True
        assert [(e['codigo'], [p['codigo_completo'] for p in e['puntos']]) for e in estado['establecimientos']] == [
            ('001', ['001-002']), ('002', ['002-001']), ('003', ['003-001'])]
        assert estado['establecimientos'][1]['etiqueta'] == 'FacturaPorAquí'
        factura = estado['establecimientos'][0]['puntos'][0]['celdas'][0]
        assert {k: factura[k] for k in ('campo', 'estado', 'proximo', 'proximo_completo', 'ultimo_emitido', 'minimo',
                                         'origen', 'confirmada')} == {
            'campo': c(centro, '01'), 'estado': 'confirmada', 'proximo': 271, 'proximo_completo': '001-002-000000271',
            'ultimo_emitido': None, 'minimo': 271, 'origen': 'nuevo', 'confirmada': True}
        retencion = estado['establecimientos'][0]['puntos'][0]['celdas'][2]
        assert (retencion['estado'], retencion['proximo'], retencion['minimo']) == ('sin_configurar', None, 1)
        assert estado['establecimientos'][0]['puntos'][0]['vacias'] == 4
        assert estado['establecimientos'][2]['puntos'][0]['vacias'] == 6
        pruebas = web.get(ESTADO + '?ambiente=1').json()
        assert pruebas['ambiente']['codigo'] == 1 and pruebas['establecimientos'][0]['puntos'][0]['celdas'][0]['estado'] == 'sin_configurar'
        assert web.get(ESTADO + '?ambiente=9').json()['ambiente']['codigo'] == 2

    def test_en_uso_muestra_el_ultimo_emitido_y_el_minimo(self, web, piloto, comprador, producto, sri, centro):  # noqa: F811
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        leer(piloto, lambda: Receipt.objects.filter(voucher_type='01', establishment_code='001', environment_type=2)
             .update(sequence=100))   # aunque la secuencia quedara atrás, lo emitido manda
        factura = web.get(ESTADO).json()['establecimientos'][0]['puntos'][0]['celdas'][0]
        assert (factura['estado'], factura['ultimo_emitido'], factura['ultimo_emitido_completo'], factura['minimo']) == (
            'en_uso', 271, '001-002-000000271', 272)
        r = seq(piloto, '001', '002', '01')
        assert leer(piloto, lambda: (nm.maximos_usados(piloto)[0][r.pk], r.max_used(), r.is_used)) == (271, 271, True)

    def test_la_pantalla_html_funciona_sin_js(self, web, piloto, centro, norte):  # noqa: F811
        html = web.get(URL).content.decode()
        assert f'name="{c(centro, "01")}" value="271"' in html and f'name="o-{centro.pk}-01" value="271"' in html
        assert '001-002-' in html and 'Empezar en 1 los vacíos' in html and 'Revisar cambios' in html
        assert 'Traer establecimientos del SRI' in html and 'Agregar punto a 002' in html
        assert f'value="{piloto.pk}"' in html   # campo empresa (pestaña que cambió de empresa)

    def test_abrir_y_revisar_no_consumen_ni_guardan(self, web, piloto, centro, norte):  # noqa: F811
        antes = leer(piloto, lambda: sorted(Receipt.objects.values_list('pk', 'sequence', 'confirmed_at')))
        web.get(URL), web.get(ESTADO)
        assert revisar(web, {c(norte, '07'): '9', c(centro, '01'): '300'}).status_code == 200
        assert leer(piloto, lambda: sorted(Receipt.objects.values_list('pk', 'sequence', 'confirmed_at'))) == antes
        assert not AuditLog.objects.filter(action__in=['billing_sequence_change', 'billing_setup_confirm']).exists()


# ---------------------------------------------------------------- lote: revisión y confirmación

class TestLote:

    def test_revision_y_aplicacion_en_lote(self, web, piloto, dueno, centro, norte):  # noqa: F811
        celdas = {c(norte, '07'): '10', c(norte, '03'): '1', c(centro, '01'): '300', c(centro, '04'): '5',
                  f'o-{centro.pk}-04': '5', c(norte, '05'): ''}
        r = revisar(web, celdas)
        assert r.status_code == 200 and r.json()['ok'] is True, r.content
        rev = r.json()['revision']
        assert rev['resumen'] == 'Vas a configurar 3 numeraciones en PRODUCCIÓN:' == r.json()['mensaje']
        assert [a['texto'] for a in rev['acciones']] == ['001-002 Factura → próxima 001-002-000000300',
                                                          '002-001 Retención → próxima 002-001-000000010',
                                                          '002-001 Liquidación de compra → próxima 002-001-000000001']
        assert rev['notas'] == [nm.MENSAJES['revision_confirma'], nm.MENSAJES['revision_ticket']]
        assert rev['errores'] == {} and '_punto' not in rev['acciones'][0]
        r = aplicar(web, celdas, confirmo=False)
        assert r.status_code == 400 and r.json()['mensaje'] == nm.MENSAJES['confirmar_lote']
        assert seq(piloto, '002', '001', '07') is None
        r = aplicar(web, celdas)
        assert r.status_code == 200 and r.json()['ok'] is True and r.json()['aplicadas'] == 3, r.content
        assert r.json()['mensaje'] == 'Numeración guardada en PRODUCCIÓN: 3 numeraciones.'
        factura, ret, liq = seq(piloto, '001', '002', '01'), seq(piloto, '002', '001', '07'), seq(piloto, '002', '001', '03')
        # Igual que por las vías anteriores (configurar_y_confirmar): último = próximo − 1, origen, punto y confirmación.
        assert (factura.sequence, factura.origin, factura.emission_point_id, factura.confirmed_by_id) == (299, 'otro_sistema', centro.pk, dueno.pk)
        assert (ret.sequence, ret.origin, ret.emission_point_id) == (9, 'otro_sistema', norte.pk)
        assert (liq.sequence, liq.origin, liq.emission_point_id) == (0, 'nuevo', norte.pk)
        assert all(x.confirmed_at is not None for x in (factura, ret, liq))
        assert seq(piloto, '001', '002', '04').sequence == 4 and seq(piloto, '002', '001', '05') is None
        cambios = auditorias(piloto, 'billing_sequence_change')
        assert [(d['punto'], d['tipo'], d['antes'], d['ultimo'], d['proximo'], d['origen']) for d in cambios] == [
            ('001-002', '01', 270, 299, 300, 'otro_sistema'), ('002-001', '07', None, 9, 10, 'otro_sistema'),
            ('002-001', '03', None, 0, 1, 'nuevo')]
        assert [(d['punto'], d['tipo']) for d in auditorias(piloto, 'billing_setup_confirm')] == [
            ('001-002', '01'), ('002-001', '07'), ('002-001', '03')]
        assert r.json()['estado']['establecimientos'][0]['puntos'][0]['celdas'][0]['proximo'] == 300

    def test_mismo_resultado_que_locales_y_puntos(self, settings, web, piloto, centro, norte):  # noqa: F811
        """La pantalla nueva deja la secuencia igual que «Locales y puntos» (fuera del piloto) con el mismo número."""
        assert aplicar(web, {c(norte, '06'): '41'}).status_code == 200
        nueva = seq(piloto, '002', '001', '06')
        leer(piloto, lambda: Receipt.objects.filter(pk=nueva.pk).delete())
        settings.FPA_NUMERACION_PILOTO = []
        r = web.post(pt.URL, {'action': 'numeracion', 'n-point': norte.pk, 'n-tipo': '06', 'n-ambiente': '2',
                              'n-mode': 'otro_sistema', 'n-last_number': '40', 'n-confirm': 'on'}, **JSON)
        assert r.status_code == 200
        vieja = seq(piloto, '002', '001', '06')
        campos = ('sequence', 'origin', 'emission_point_id', 'environment_type', 'voucher_type', 'establishment_code',
                  'issuing_point_code', 'confirmed_by_id')
        assert [getattr(nueva, f) for f in campos] == [getattr(vieja, f) for f in campos]
        assert nueva.confirmed_at is not None and vieja.confirmed_at is not None

    def test_factura_de_un_punto_nuevo_confirma_tambien_el_ticket(self, web, piloto, centro):  # noqa: F811
        sur = crear_local(piloto, estab='003', punto='001', nombre='Sur', confirmar=False)
        assert aplicar(web, {c(sur, '01'): '1'}).status_code == 200
        ticket = seq(piloto, '003', '001', '08')
        assert ticket is not None and ticket.sequence == 0 and ticket.confirmed_at is not None
        assert leer(piloto, lambda: sv.secuencia_configurada(piloto, '01', sur)) is not None   # ya se puede facturar desde 003-001

    def test_todo_o_nada(self, web, piloto, centro, norte):  # noqa: F811
        celdas = {c(norte, '07'): '10', c(centro, '01'): '5'}   # la factura de 001-002 ya llegó a 270
        r = aplicar(web, celdas)
        assert r.status_code == 400 and r.json()['ok'] is False
        errores = r.json()['revision']['errores']
        assert errores == {c(centro, '01'): nm.MENSAJES['proximo_retroceso'].format(ultimo='001-002-000000270', minimo=271)}
        assert r.json()['mensaje'] == 'Revisa 1 numeración: no se guardó nada.'
        assert seq(piloto, '002', '001', '07') is None and seq(piloto, '001', '002', '01').sequence == 270
        assert not AuditLog.objects.filter(action__in=['billing_sequence_change', 'billing_setup_confirm']).exists()

    def test_si_falla_a_mitad_no_queda_nada(self, web, piloto, centro, norte, monkeypatch):  # noqa: F811
        original, llamadas = sv.configurar_secuencia, []

        def segunda_falla(*args, **kwargs):   # cambio concurrente detectado con la fila bloqueada (simulado)
            llamadas.append(args[3])
            if len(llamadas) == 2:
                raise sv.ErrorConfiguracion(sv.MENSAJES['retroceso'].format(minimo=50))
            return original(*args, **kwargs)
        monkeypatch.setattr(sv, 'configurar_secuencia', segunda_falla)
        r = aplicar(web, {c(norte, '07'): '10', c(norte, '03'): '3'})
        assert r.status_code == 400 and llamadas == ['07', '03']
        assert 'No se guardó nada' in r.json()['revision']['errores'][c(norte, '03')]
        assert seq(piloto, '002', '001', '07') is None and seq(piloto, '002', '001', '03') is None
        assert not AuditLog.objects.filter(action__in=['billing_sequence_change', 'billing_setup_confirm']).exists()

    def test_idempotente(self, web, piloto, centro, norte):  # noqa: F811
        celdas = {c(norte, '07'): '10', c(centro, '01'): '300'}
        assert aplicar(web, celdas).json()['aplicadas'] == 2
        cuenta = AuditLog.objects.count()
        estado = leer(piloto, lambda: sorted(Receipt.objects.values_list('pk', 'sequence', 'origin', 'confirmed_at')))
        r = aplicar(web, celdas)
        assert r.status_code == 200 and r.json()['aplicadas'] == 0 and r.json()['mensaje'] == nm.MENSAJES['sin_cambios']
        assert AuditLog.objects.count() == cuenta
        assert leer(piloto, lambda: sorted(Receipt.objects.values_list('pk', 'sequence', 'origin', 'confirmed_at'))) == estado
        assert revisar(web, celdas).json()['revision']['resumen'] == nm.MENSAJES['sin_cambios']

    def test_no_retrocede_ni_reinicia_lo_emitido(self, web, piloto, comprador, producto, sri, centro):  # noqa: F811
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)   # 001-002-000000271
        leer(piloto, lambda: Receipt.objects.filter(voucher_type='01', establishment_code='001', environment_type=2)
             .update(sequence=100))
        for valor in ('1', '200', '271'):
            r = revisar(web, {c(centro, '01'): valor})
            assert r.status_code == 400 and r.json()['revision']['errores'][c(centro, '01')] == nm.MENSAJES[
                'proximo_retroceso'].format(ultimo='001-002-000000271', minimo=272), valor
        assert aplicar(web, {c(centro, '01'): '272'}).status_code == 200
        assert seq(piloto, '001', '002', '01').sequence == 271

    def test_valor_original_evita_un_falso_retroceso(self, web, piloto, centro):  # noqa: F811
        """La pantalla mostraba 271; mientras tanto la secuencia avanzó: reenviar 271 sin tocarlo no es un cambio."""
        leer(piloto, lambda: Receipt.objects.filter(voucher_type='01', establishment_code='001', environment_type=2)
             .update(sequence=280))
        r = aplicar(web, {c(centro, '01'): '271', f'o-{centro.pk}-01': '271'})
        assert r.status_code == 200 and r.json()['aplicadas'] == 0
        assert seq(piloto, '001', '002', '01').sequence == 280
        r = revisar(web, {c(centro, '01'): '271'})   # sin el original sí es un retroceso
        assert r.status_code == 400

    @pytest.mark.parametrize('valor, clave', [('abc', 'proximo_formato'), ('1.5', 'proximo_formato'), ('-3', 'proximo_formato'),
                                              ('1234567890', 'proximo_formato'), ('０１', 'proximo_formato'),
                                              ('0', 'proximo_rango'), ('000000000', 'proximo_rango')])
    def test_formato_y_rango(self, web, piloto, norte, valor, clave):  # noqa: F811
        r = revisar(web, {c(norte, '07'): valor})
        assert r.status_code == 400 and r.json()['revision']['errores'][c(norte, '07')] == nm.MENSAJES[clave].format(
            prefijo='002-001')

    def test_limites_validos(self, web, piloto, norte):  # noqa: F811
        assert aplicar(web, {c(norte, '07'): '999999999', c(norte, '03'): '000000007'}).status_code == 200
        assert seq(piloto, '002', '001', '07').sequence == 999999998 and seq(piloto, '002', '001', '03').sequence == 6

    def test_punto_inactivo_y_tipo_no_configurable(self, web, piloto, norte):  # noqa: F811
        leer(piloto, lambda: EmissionPoint.objects.filter(pk=norte.pk).update(is_active=False))
        r = revisar(web, {c(norte, '07'): '3', c(norte, '08'): '3'})
        errores = r.json()['revision']['errores']
        assert errores == {c(norte, '07'): nm.MENSAJES['punto_inactivo'].format(punto='002-001'),
                           c(norte, '08'): nm.MENSAJES['tipo_desconocido']}
        assert norte.pk not in [p['id'] for e in web.get(ESTADO).json()['establecimientos'] for p in e['puntos']]

    def test_empezar_en_1_los_vacios(self, web, piloto, centro, norte):  # noqa: F811
        r = revisar(web, {c(norte, '07'): '15'}, uno_en_vacios=str(norte.pk))
        acciones = r.json()['revision']['acciones']
        assert [(a['tipo'], a['proximo_completo']) for a in acciones] == [
            ('07', '002-001-000000015'), ('03', '002-001-000000001'), ('05', '002-001-000000001'), ('06', '002-001-000000001')]
        assert r.json()['revision']['valores'][c(norte, '03')] == '1'
        assert seq(piloto, '002', '001', '03') is None   # revisar no guarda
        r = aplicar(web, {}, uno_en_vacios=str(norte.pk))
        assert r.status_code == 200 and r.json()['aplicadas'] == 4
        assert [(x.voucher_type, x.sequence, x.origin) for x in leer(piloto, lambda: list(
            Receipt.objects.filter(establishment_code='002', voucher_type__in=['07', '03', '05', '06']).order_by('voucher_type')))] == [
            ('03', 0, 'nuevo'), ('05', 0, 'nuevo'), ('06', 0, 'nuevo'), ('07', 0, 'nuevo')]
        assert aplicar(web, {}, uno_en_vacios=str(norte.pk)).json()['aplicadas'] == 0   # ya no hay vacíos

    def test_ambiente_pruebas_independiente(self, web, piloto, centro):  # noqa: F811
        r = aplicar(web, {c(centro, '01'): '8'}, ambiente='1')
        assert r.status_code == 200 and r.json()['revision']['ambiente'] == {'codigo': 1, 'nombre': 'PRUEBAS'}
        assert seq(piloto, '001', '002', '01', ambiente=1).sequence == 7
        assert seq(piloto, '001', '002', '01', ambiente=2).sequence == 270

    def test_flujo_html_revisar_confirmar(self, web, piloto, norte):  # noqa: F811
        r = revisar(web, {c(norte, '07'): '10', f'o-{norte.pk}-07': ''}, json=False, empresa=piloto.pk)
        html = r.content.decode()
        assert r.status_code == 200 and 'Vas a configurar 1 numeración en PRODUCCIÓN:' in html
        assert '002-001 Retención → próxima 002-001-000000010' in html and 'Confirmar y guardar' in html
        assert f'<input type="hidden" name="{c(norte, "07")}" value="10">' in html
        r = aplicar(web, {c(norte, '07'): '10'}, json=False, confirmo=False)
        assert r.status_code == 400 and nm.MENSAJES['confirmar_lote'] in r.content.decode()
        r = aplicar(web, {c(norte, '07'): '10'}, json=False, empresa=piloto.pk)
        assert r.status_code == 302 and r['Location'] == f'{URL}?ambiente=2'
        assert 'Numeración guardada en PRODUCCIÓN: 1 numeración.' in web.get(r['Location']).content.decode()
        r = revisar(web, {c(norte, '03'): 'x'}, json=False)
        html = r.content.decode()
        assert r.status_code == 400 and 'no se guardó nada' in html and 'aria-invalid="true"' in html
        assert 'Confirmar y guardar' not in html


# ---------------------------------------------------------------- asistente sin confirmar

class TestAsistentePendiente:

    def test_queda_por_confirmar_y_completa_el_paso_3(self, settings, client):
        from tests.test_configuracion_facturacion import completar_pasos_1_y_2
        nueva = helpers.crear_empresa('NUEVA', establishment_code='', issuing_point_code='', establishment_address='')
        dueno_n = helpers.crear_usuario('dueno.nueva', nueva, ROLE_OWNER)
        helpers.iniciar_sesion(client, dueno_n, empresa=nueva)
        pto = completar_pasos_1_y_2(client, nueva, estab='002', punto='001')
        assert client.post('/configuracion/facturacion/paso/2/', {'action': 'confirmar', 'point': pto.pk, 'confirm': 'on'}).status_code == 302
        nueva.refresh_from_db()
        settings.FPA_NUMERACION_PILOTO = [nueva.ruc]
        assert client.get('/configuracion/facturacion/paso/3/')['Location'] == URL
        estado = client.get(ESTADO).json()
        assert estado['setup_completo'] is False and estado['ambiente']['codigo'] == 1
        r = client.post(URL, {'action': 'revisar', c(pto, '01'): '126', c(pto, '04'): '1'}, **JSON)
        assert r.json()['revision']['notas'][0] == nm.MENSAJES['revision_sin_confirmar']
        r = client.post(URL, {'action': 'aplicar', 'confirmo': 'on', c(pto, '01'): '126', c(pto, '04'): '1'}, **JSON)
        assert r.status_code == 200 and r.json()['paso_3'] is True and r.json()['url_siguiente'] == '/configuracion/facturacion/paso/4/'
        factura, nota = seq(nueva, '002', '001', '01', 1), seq(nueva, '002', '001', '04', 1)
        assert (factura.sequence, factura.origin, factura.confirmed_at) == (125, 'otro_sistema', None)
        assert (nota.sequence, nota.origin, nota.confirmed_at) == (0, 'nuevo', None)
        assert leer(nueva, lambda: (sv.paso_completo(nueva, BillingSetup.objects.get(), 3),
                                    BillingSetup.objects.get().completed_at)) == (True, None)
        # Confirmar como siempre en el paso 5 (después del 4): quedan confirmadas.
        assert client.post('/configuracion/facturacion/paso/4/', {'environment_type': '1'}).status_code == 302
        assert client.post('/configuracion/facturacion/paso/5/', {'confirm': 'on'}).status_code == 302
        assert seq(nueva, '002', '001', '01', 1).confirmed_at is not None
        # Con el asistente confirmado, una numeración por confirmar se confirma sin cambiar el número.
        client.post(URL, {'action': 'aplicar', 'confirmo': 'on', 'ambiente': '1', c(pto, '07'): '4'}, **JSON)
        leer(nueva, lambda: Receipt.objects.filter(voucher_type='07').update(confirmed_at=None))
        r = client.post(URL, {'action': 'revisar', 'ambiente': '1', c(pto, '07'): '4'}, **JSON)
        accion = r.json()['revision']['acciones'][0]
        assert accion['accion'] == 'confirmar' and 'confirmar, sin cambiar el número' in accion['texto']
        client.post(URL, {'action': 'aplicar', 'confirmo': 'on', 'ambiente': '1', c(pto, '07'): '4'}, **JSON)
        assert seq(nueva, '002', '001', '07', 1).confirmed_at is not None and seq(nueva, '002', '001', '07', 1).sequence == 3


class TestPaso3SinCambios:
    """Números escritos antes de elegir el punto predeterminado (o secuencias anteriores al asistente): «usar estos
    números» sin cambios completa el paso 3, que en el piloto se hace en «Numeración» (antes el asistente quedaba atascado)."""

    def test_numeros_antes_del_punto_predeterminado(self, settings, client):
        from tests.test_configuracion_facturacion import completar_pasos_1_y_2
        nueva = helpers.crear_empresa('NUEVA', establishment_code='', issuing_point_code='', establishment_address='')
        helpers.iniciar_sesion(client, helpers.crear_usuario('dueno.nueva', nueva, ROLE_OWNER), empresa=nueva)
        pto = completar_pasos_1_y_2(client, nueva, estab='002', punto='001')   # punto agregado, aún SIN confirmar
        nueva.refresh_from_db()
        settings.FPA_NUMERACION_PILOTO = [nueva.ruc]
        celdas = {c(pto, '01'): '126', c(pto, '04'): '1'}
        r = client.post(URL, {'action': 'aplicar', 'confirmo': 'on', **celdas}, **JSON)
        assert r.status_code == 200 and r.json()['aplicadas'] == 2 and r.json()['paso_3'] is False   # sin predeterminado
        assert client.post('/configuracion/facturacion/paso/2/', {'action': 'confirmar', 'point': pto.pk, 'confirm': 'on'}).status_code == 302
        assert client.get('/configuracion/facturacion/paso/3/')['Location'] == URL
        datos = {**celdas, f'o-{pto.pk}-01': '126', f'o-{pto.pk}-04': '1'}
        r = client.post(URL, {'action': 'revisar', **datos}, **JSON)
        rev = r.json()['revision']
        assert rev['acciones'] == [] and rev['completa_paso_3'] is True and nm.MENSAJES['revision_paso_3'] in rev['notas']
        html = client.post(URL, {'action': 'revisar', **datos}).content.decode()
        assert 'Confirmar y guardar' in html and nm.MENSAJES['revision_paso_3'] in html
        r = client.post(URL, {'action': 'aplicar', 'confirmo': 'on', **datos}, **JSON)
        assert r.status_code == 200 and r.json()['aplicadas'] == 0 and r.json()['paso_3'] is True
        assert r.json()['url_siguiente'] == '/configuracion/facturacion/paso/4/'
        assert leer(nueva, lambda: sv.paso_completo(nueva, BillingSetup.objects.get(), 3))
        assert client.post('/configuracion/facturacion/paso/4/', {'environment_type': '1'}).status_code == 302
        assert client.post('/configuracion/facturacion/paso/5/', {'confirm': 'on'}).status_code == 302
        assert leer(nueva, lambda: BillingSetup.objects.get().completed_at) is not None
        assert seq(nueva, '002', '001', '01', 1).confirmed_at is not None
        # Ya confirmado: el mismo envío no vuelve a tocar el paso 3 ni audita nada.
        cuenta = AuditLog.objects.count()
        r = client.post(URL, {'action': 'aplicar', 'confirmo': 'on', **datos}, **JSON)
        assert r.json()['aplicadas'] == 0 and r.json()['paso_3'] is False and AuditLog.objects.count() == cuenta

    def test_secuencias_existentes_anteriores_al_asistente(self, settings, web, piloto, centro):  # noqa: F811
        leer(piloto, lambda: BillingSetup.objects.update(completed_at=None, completed_steps=[1, 2, 4]))
        leer(piloto, lambda: Receipt.objects.filter(establishment_code='001').update(origin='existente', confirmed_at=None))
        rev = revisar(web, {c(centro, '01'): '271', c(centro, '04'): '5'}).json()['revision']
        assert rev['completa_paso_3'] is True
        r = aplicar(web, {c(centro, '01'): '271', c(centro, '04'): '5'})
        assert r.json()['paso_3'] is True and seq(piloto, '001', '002', '01').origin == 'existente'
        assert leer(piloto, lambda: 3 in BillingSetup.objects.get().completed_steps)


class TestConfirmacionConEmisionEnMedio:

    def test_una_celda_no_tocada_que_avanza_no_rechaza_el_lote(self, web, piloto, centro, norte):  # noqa: F811
        import re as _re
        html = web.get(URL).content.decode()
        datos = dict(_re.findall(r'name="([co]-\d+-\d{2})" value="([^"]*)"', html))
        datos[c(norte, '07')] = '10'                     # el único cambio
        r = web.post(URL, {'action': 'revisar', 'ambiente': '2', 'empresa': piloto.pk, **datos})
        formulario = r.content.decode().split('fp-numeracion-confirmar', 1)[1].split('</form>', 1)[0]
        confirmar = dict(_re.findall(r'name="([^"]+)" value="([^"]*)"', formulario))
        assert confirmar[f'o-{centro.pk}-01'] == '271' and confirmar[c(centro, '01')] == '271'
        # Entre revisar y confirmar alguien emite con 001-002: su factura avanza.
        leer(piloto, lambda: Receipt.objects.filter(voucher_type='01', establishment_code='001', environment_type=2)
             .update(sequence=275))
        confirmar.pop('csrfmiddlewaretoken', None)
        r = web.post(URL, {**confirmar, 'confirmo': 'on'})
        assert r.status_code == 302, r.content.decode()[:500]
        assert seq(piloto, '002', '001', '07').sequence == 9 and seq(piloto, '001', '002', '01').sequence == 275

    def test_al_repintar_con_errores_se_conservan_los_originales(self, web, piloto, centro, norte):  # noqa: F811
        r = web.post(URL, {'action': 'revisar', 'ambiente': '2', c(norte, '07'): 'x', c(centro, '01'): '271',
                           f'o-{centro.pk}-01': '260'})
        assert f'name="o-{centro.pk}-01" value="260"' in r.content.decode()


class TestCamposYEnviosSimultaneos:

    @pytest.mark.parametrize('nombre', ['c-0{pk}-07', 'c-{pk}-٠٧', 'c-١-07'])
    def test_nombres_de_celda_no_ascii_o_con_ceros_se_ignoran(self, web, piloto, norte, nombre):  # noqa: F811
        rev = revisar(web, {nombre.format(pk=norte.pk): '5'}).json()['revision']
        assert rev['acciones'] == [] and rev['errores'] == {}

    def test_envio_simultaneo_no_da_500(self, web, piloto, norte, monkeypatch):  # noqa: F811
        from django.db import IntegrityError

        def choca(*args, **kwargs):   # otra transacción creó la misma secuencia (restricción única)
            raise IntegrityError('secuencia_unica_por_ambiente_punto_y_tipo')
        monkeypatch.setattr(sv, 'configurar_y_confirmar', choca)
        r = aplicar(web, {c(norte, '07'): '10'})
        assert r.status_code == 409 and r.json() == {'ok': False, 'codigo': 'envio_simultaneo',
                                                     'mensaje': nm.MENSAJES['envio_simultaneo']}
        r = aplicar(web, {c(norte, '07'): '10'}, json=False)
        assert r.status_code == 302 and nm.MENSAJES['envio_simultaneo'] in web.get(r['Location']).content.decode()
        assert seq(piloto, '002', '001', '07') is None


# ---------------------------------------------------------------- permisos y empresa activa

class TestPermisos:

    @pytest.mark.parametrize('rol, puede', [(ROLE_ADMIN, True), (ROLE_SELLER, False), (ROLE_READONLY, False),
                                            (ROLE_ACCOUNTANT, False)])
    def test_solo_propietario_y_administrador(self, piloto, norte, rol, puede):  # noqa: F811
        cli = entrar(helpers.crear_usuario('usuario.rol', piloto, rol), piloto)
        assert (cli.get(URL).status_code == 200) == puede
        assert (cli.get(ESTADO).status_code == 200) == puede
        r = aplicar(cli, {c(norte, '07'): '3'})
        assert r.status_code == (200 if puede else 403)
        assert (seq(piloto, '002', '001', '07') is not None) == puede

    def test_punto_de_otra_empresa_es_404(self, web, piloto, norte):  # noqa: F811
        otra = helpers.crear_empresa('OTRA')
        ajeno = helpers.configurar_facturacion(otra)
        for celdas, extra in (({c(ajeno, '07'): '3'}, {}), ({c(norte, '07'): '3'}, {'uno_en_vacios': str(ajeno.pk)}),
                              ({'c-99999999-07': '3'}, {}), ({}, {'uno_en_vacios': 'abc'})):
            r = aplicar(web, celdas, **extra)
            assert r.status_code == 404 and r.json() == {'ok': False, 'mensaje': pt.MENSAJES['punto_desconocido']}
            assert revisar(web, celdas, json=False, **extra).status_code == 404
        assert seq(piloto, '002', '001', '07') is None and leer(otra, lambda: Receipt.objects.filter(voucher_type='07').count()) == 0
        assert ajeno.pk not in [p['id'] for e in web.get(ESTADO).json()['establecimientos'] for p in e['puntos']]

    def test_pestana_de_otra_empresa(self, web, piloto, norte):  # noqa: F811
        r = aplicar(web, {c(norte, '07'): '3'}, empresa=piloto.pk + 1000)
        assert r.status_code == 409 and r.json()['codigo'] == 'empresa_cambiada'
        r = aplicar(web, {c(norte, '07'): '3'}, json=False, empresa=piloto.pk + 1000)
        assert r.status_code == 302 and EMPRESA_CAMBIADA in web.get(URL).content.decode()
        assert seq(piloto, '002', '001', '07') is None


# ---------------------------------------------------------------- agregar punto

class TestAgregarPunto:

    def test_agregar_punto_a_un_establecimiento(self, web, piloto, dueno, norte):  # noqa: F811
        est = leer(piloto, lambda: Establishment.objects.get(code='002'))
        r = web.post(URL, {'action': 'agregar_punto', 'p-establishment': est.pk, 'p-code': '002', 'p-description': 'Caja 2'}, **JSON)
        assert r.status_code == 200 and r.json()['mensaje'] == nm.MENSAJES['punto_agregado'].format(punto='002-002')
        assert [p['codigo_completo'] for p in r.json()['estado']['establecimientos'][1]['puntos']] == ['002-001', '002-002']
        assert AuditLog.objects.filter(action='billing_point_change', detail__punto='002-002', detail__accion='agregar').exists()
        r = web.post(URL, {'action': 'agregar_punto', 'p-establishment': est.pk, 'p-code': '002'}, **JSON)
        assert r.status_code == 400 and 'ya existe' in r.json()['mensaje']
        r = web.post(URL, {'action': 'agregar_punto', 'p-establishment': est.pk, 'p-code': '000'}, json=False)
        assert r.status_code == 400 and 'Revisa los datos del punto de emisión' in r.content.decode()
        otra = helpers.crear_empresa('OTRA')
        helpers.configurar_facturacion(otra)
        ajeno = leer(otra, lambda: Establishment.objects.get())
        r = web.post(URL, {'action': 'agregar_punto', 'p-establishment': ajeno.pk, 'p-code': '005'}, **JSON)
        assert r.status_code == 400 and leer(otra, lambda: EmissionPoint.objects.count()) == 1
        r = web.post(URL, {'action': 'agregar_punto', 'p-establishment': est.pk, 'p-code': '003'})
        assert r.status_code == 302 and leer(piloto, lambda: EmissionPoint.objects.filter(establishment=est).count()) == 3


# ---------------------------------------------------------------- menú y migración

class TestModulo:

    def test_modulo_en_el_menu_y_migracion_reversible(self):
        instalado = estado_menu()
        modulo = Module.objects.get(url=URL)
        assert (modulo.module_type.name, modulo.orden, modulo.name) == ('Configuración', 5, 'Numeración')
        assert Module.objects.get(url='/importacion/reglas/').orden == 6 and Module.objects.get(url='/pos/receipt/').orden == 7
        for rol, tiene in ((ROLE_OWNER, True), (ROLE_ADMIN, True), (ROLE_SELLER, False), (ROLE_READONLY, False),
                           (ROLE_ACCOUNTANT, False)):
            assert (URL in instalado[2][rol][0]) == tiene, rol
        loader = MigrationExecutor(connection).loader
        migracion = importlib.import_module('core.configuracion.migrations.0007_modulo_numeracion')
        apps_hist = loader.project_state(('configuracion', '0007_modulo_numeracion')).apps
        migracion.backwards(apps_hist, None)
        _, modulos, grupos = estado_menu()
        assert URL not in modulos and all(URL not in urls for urls, _ in grupos.values())
        assert modulos['/importacion/reglas/'][3] == 5 and modulos['/pos/receipt/'][3] == 6
        migracion.forwards(apps_hist, None)
        assert estado_menu() == instalado
