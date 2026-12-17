"""Auxiliares de la apertura (bloque 2, Parte C; paquete P1 del recorrido contable): core/contabilidad/auxiliares.py,
auxiliares_importar.py, saldos_operativos.py y sus rutas (vistas_auxiliares.py; la importación por
`POST apertura/<id>/importar/` con `tipo=auxiliares`).

- alta por lista: la cartera didáctica de C6-A §4 (2 000 y 1 000) explica los 3 000 de clientes sin crear asiento, venta ni
  cuenta por cobrar; la misma clave → `repetido` (también con la versión vieja); otra cosa con esa clave → `clave_usada`;
  A > I + J → 409 `auxiliar_no_concilia` y nada escrito; `reemplazar` en borrador; estados; naturaleza de la línea;
  errores por posición con su texto;
- inventario (aceptación 5, la parte de los auxiliares): 10 × 200 concilia con 2 000, mismo producto y almacén dos veces
  rechazado, dos almacenes del mismo producto, el valor es cantidad × costo, `Product.stock` y el kardex no cambian;
- bancos con sus partidas (la ecuación del extracto), activos y saldos tributarios;
- después de confirmar: agregar sin asiento nuevo, anular con y sin aplicaciones, completar solo campos vacíos (con su
  evento de valor anterior y nuevo); importe, tercero y naturaleza no cambian por ninguna ruta;
- cartera sin duplicar: `auxiliar_duplica_operativo` al escribir y al validar hasta vincular o declarar distinto;
  vincular con su saldo operativo al corte (`vinculo_no_concilia` con un abono anterior al corte; uno posterior no
  cuenta); borrar la cuenta vinculada (por el servicio de la vista y por SQL) deja `vinculo_roto`, que bloquea validar,
  deja su evento una sola vez, impide cobrar y solo se resuelve con `desvincular` y motivo; desvincular un vínculo que
  no está roto, con la cuenta abierta **o ya saldada** (decisión del orquestador, ola 3, U4), es
  `auxiliar_duplica_operativo` salvo que el mismo envío lo declare distinto con su nota (también si ya se había
  declarado distinto antes de vincularlo);
- proveedores: lo mismo con las cuentas por pagar (número estab-pto-secuencial; saldo al corte con pagos, retenciones
  emitidas autorizadas y notas de crédito, que solo cuentan con base «total»; borrar la compra vinculada);
- linaje en una sustituta (clave natural y `sucede_a`) y en un ajuste (`crear(..., ajuste=…)`);
- importación por archivo: vista previa con errores por fila, aplicar, omitir filas con motivo, lote aplicado, inventario
  por código, negativas del archivo con `errores.archivo` y nada guardado;
- permisos, cambio de empresa, la confirmación anota el detalle, y consultas que no crecen con los auxiliares.

La seguridad por filas, las carreras y la medida de los topes (K8) van en tests/test_zz_auxiliares_pg.py. Datos
ficticios: DEMOSTRACIÓN y OTRA-DEMO."""
from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.contabilidad import auxiliares, saldos_operativos
from core.contabilidad.models import (AjusteApertura, Apertura, Asiento, AuxiliarApertura, Cuenta,
                                      EventoApertura, ImportacionApertura, LineaApertura, LineaAsiento, MovimientoManual,
                                      PartidaBancoApertura)
from core.pos.models import CtasCollect, DebtsPay, Product, Purchase, Sale
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog
from tests import ayudas_auxiliares as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

T = auxiliares.TEXTOS
en, rechazo, errores = aa.en, aa.rechazo, aa.errores


@pytest.fixture
def demo(db):
    return helpers.crear_empresa('DEMOSTRACIÓN')


@pytest.fixture
def otra(db):
    return helpers.crear_empresa('OTRA-DEMO')


@pytest.fixture
def cuentas(demo):
    return ac.plan_minimo(demo)


@pytest.fixture
def propietario(demo):
    return helpers.crear_usuario(f'propietario.demo.{demo.pk}', demo, ROLE_OWNER)


@pytest.fixture
def web(client, demo, propietario, cuentas):
    helpers.iniciar_sesion(client, propietario, empresa=demo)
    return client


def entrar_como(client, empresa, rol):
    usuario = helpers.crear_usuario(f'aux.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def dos_facturas():
    return [aa.documento('2000.00'),
            aa.documento('1000.00', identificacion='0987654321', nombre='CLIENTE DOS', numero='1-1-102')]


def validar(client, empresa, apertura):
    respuesta = aa.enviar(client, f'{aa.API}{apertura.pk}/validar/', empresa, {'version': aa.version(empresa, apertura)})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def codigos(lista):
    return [e['codigo'] for e in lista]


# ---------------------------------------------------------------- alta por lista

class TestAlta:

    def test_dos_facturas_explican_la_cuenta_de_clientes(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        antes = aa.version(demo, apertura)
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], dos_facturas())
        assert (datos['creados'], datos['anulados'], datos['modo'], datos['repetido'], datos['avisos']) == (
            2, 0, 'agregar', False, [])
        assert datos['apertura'] == {'id': apertura.pk, 'version': antes + 1, 'estado': 'borrador'}
        assert datos['conciliacion'] == {
            'linea_id': lineas['clientes'].pk, 'cuenta': {'id': cuentas['clientes'].pk, 'codigo': '1.1.03', 'nombre': 'Clientes'},
            'naturaleza': 'cliente', 'importe': '3000.00', 'ajustes': '0.00', 'detallado': '3000.00', 'filas': 2,
            'diferencia': '0.00', 'estado': 'conciliada'}
        lista = aa.lista(web, demo, apertura, linea=lineas['clientes'].pk)
        assert lista['paginacion'] == {'pagina': 1, 'por_pagina': 100, 'total': 2, 'paginas': 1}
        segundo = lista['auxiliares'][1]
        assert segundo['tercero'] == {'tipo_identificacion': '05', 'identificacion': '0987654321', 'nombre': 'CLIENTE DOS',
                                      'cliente_id': None}
        assert segundo['documento'] == {'tipo': '01', 'numero': '001-001-000000102', 'fecha': '2025-11-30',
                                        'vencimiento': '2026-01-30', 'clave_acceso': '', 'total': None}
        assert [segundo[b] for b in ('inventario', 'banco', 'activo', 'tributario', 'vinculo')] == [None] * 5
        assert (segundo['saldo_inicial'], segundo['aplicado'], segundo['saldo']) == ('1000.00', '0.00', '1000.00')
        assert segundo['linaje'] == {'raiz_id': segundo['id'], 'antecesor_id': None, 'ajuste_id': None}
        assert segundo['pendiente'] == ['clave_acceso', 'documento_total']
        assert segundo['capacidades'] == {'cobrar': False, 'anular': True, 'vincular': True, 'desvincular': False,
                                          'completar': True, 'partidas': False}
        assert lista['conciliacion'] == [datos['conciliacion']]
        # Explican, no contabilizan: ningún asiento, venta, cuenta por cobrar ni movimiento del kardex.
        assert en(demo, lambda: (Asiento.objects.count(), Sale.objects.count(), CtasCollect.objects.count(),
                                 MovimientoManual.objects.count())) == (0, 0, 0, 0)
        evento = aa.eventos(demo, apertura, 'auxiliares_agregados')[0]
        assert {k: evento.detalle[k] for k in ('version', 'linea_id', 'modo', 'creados', 'anulados', 'saldo', 'ids')} == {
            'version': antes + 1, 'linea_id': lineas['clientes'].pk, 'modo': 'agregar', 'creados': 2, 'anulados': 0,
            'saldo': '3000.00', 'ids': datos['ids']}
        auditoria = AuditLog.objects.get(company=demo, action='apertura_auxiliar_agregado')
        assert (auditoria.detail['creados'], auditoria.detail['linea']) == (2, lineas['clientes'].pk)
        # La línea de clientes deja de estar incompleta al validar.
        incompletas = [a.get('linea_id') for a in validar(web, demo, apertura)['advertencias'] if a['codigo'] == 'auxiliar_incompleto']
        assert lineas['clientes'].pk not in incompletas and lineas['bancos'].pk in incompletas

    def test_la_misma_clave_y_otra_cosa_con_ella(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        clave, vieja = ac.clave('aux'), aa.version(demo, apertura)
        primero = aa.agregados(web, demo, apertura, lineas['clientes'], dos_facturas(), clave=clave)
        # el reintento trae la versión vieja: la clave va antes que la versión
        otra_vez = aa.agregar(web, demo, apertura, lineas['clientes'], dos_facturas(), clave=clave, version_=vieja)
        assert otra_vez.status_code == 200 and otra_vez.json() == {**primero, 'repetido': True}
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('5.00')], clave=clave), 409,
                         'clave_usada')
        assert cuerpo['accion'] == 'apertura_auxiliares'
        assert len(aa.vigentes(demo, apertura)) == 2 and aa.version(demo, apertura) == vieja + 1

    def test_el_detalle_no_pasa_del_saldo_de_la_cuenta(self, web, demo, cuentas, monkeypatch):
        apertura, lineas = aa.borrador(demo, cuentas)
        antes = aa.version(demo, apertura)
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('2000.00'), aa.documento(
            '1500.00', identificacion='0987654321', numero='001-001-000000102')]), 409, 'auxiliar_no_concilia')
        assert {k: cuerpo[k] for k in ('linea_id', 'importe', 'ajustes', 'detallado')} == {
            'linea_id': lineas['clientes'].pk, 'importe': '3000.00', 'ajustes': '0.00', 'detallado': '3500.00'}
        assert cuerpo['error'] == T['no_concilia'].format(codigo='1.1.03', detallado='3500.00', importe='3000.00')
        assert aa.vigentes(demo, apertura) == [] and aa.version(demo, apertura) == antes
        assert not aa.eventos(demo, apertura, 'auxiliares_agregados')
        # con un ajuste de la cuenta (J, Parte E) el tope sube
        from core.contabilidad import apertura_cambios
        monkeypatch.setattr(apertura_cambios, 'ajustes_por_cuenta', lambda a: {cuentas['clientes'].pk: Decimal('500.00')})
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('3500.00')])
        assert (datos['conciliacion']['ajustes'], datos['conciliacion']['estado']) == ('500.00', 'conciliada')

    def test_reemplazar_anula_el_detalle_de_la_linea(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        primero = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('2000.00')])
        otra = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('3000.00')], modo='reemplazar')
        assert (otra['creados'], otra['anulados'], otra['conciliacion']['estado']) == (1, 1, 'conciliada')
        anulado = en(demo, lambda: AuxiliarApertura.objects.get(pk=primero['ids'][0]))
        assert (anulado.estado, anulado.motivo_anulacion) == ('anulado', auxiliares.MOTIVO_REEMPLAZO)
        assert aa.eventos(demo, apertura, 'auxiliares_reemplazados')[0].detalle['ids_anulados'] == primero['ids']
        assert [a['id'] for a in aa.lista(web, demo, apertura, estado='todos')['auxiliares']] == primero['ids'] + otra['ids']

    def test_estados(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        aa.enviar_a_revision(demo, apertura)
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('10.00')]), 409, 'estado')
        assert (cuerpo['estado'], cuerpo['permitidos']) == ('en_revision', ['borrador', 'confirmada'])
        ac.confirmar(demo, en(demo, lambda: Apertura.objects.get(pk=apertura.pk)))
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('10.00')], modo='reemplazar'),
                         409, 'estado')
        assert (cuerpo['permitidos'], cuerpo['error']) == (['borrador'], T['reemplazar_confirmada'])
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('10.00')], modo='otro'))['modo'] == [
            T['modo']]
        # un modo que no es texto (lista u objeto JSON) es el mismo error de campo, no un 500
        for modo in (['agregar'], {'a': 1}):
            assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('10.00')], modo=modo)) == {
                'modo': [T['modo']]}

    def test_la_naturaleza_es_la_de_la_linea(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['capital'], [aa.documento('10.00')]), 409,
                         'auxiliar_no_concilia')
        assert cuerpo['error'] == T['sin_detalle'].format(codigo='3.1.01') and cuerpo['naturaleza'] is None
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [
            aa.documento('10.00'), {**aa.documento('5.00'), 'naturaleza': 'proveedor'}]), 409, 'auxiliar_no_concilia')
        assert (cuerpo['naturaleza'], cuerpo['posiciones']) == ('cliente', [1])
        assert aa.vigentes(demo, apertura) == []
        otra_linea = en(demo, lambda: LineaApertura.objects.exclude(apertura=apertura).first())
        assert otra_linea is None
        assert errores(aa.enviar(web, f'{aa.API}{apertura.pk}/auxiliares/', demo, {
            'version': aa.version(demo, apertura), 'clave': ac.clave('aux'), 'linea_id': 999_999,
            'auxiliares': [aa.documento('1.00')]}))['linea_id'] == [T['linea_no_existe']]

    def test_errores_por_posicion_con_su_texto(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('10.00', numero='001-001-000000900')])
        lista = [
            {'tercero': {'identificacion': '', 'nombre': ''}, 'saldo_inicial': '0'},
            aa.documento('10.00', numero='001-001-000000201', fecha='2026-01-05'),
            aa.documento('10.00', numero='001-001-000000101', total='5.00', clave_acceso='123'),
            aa.documento('10.00', numero='001-001-000000101'),
            aa.documento('10.00', numero='1-1-900'),
            aa.documento('10,555', numero='001-001-000000103', vencimiento='2025-10-01'),
            {**aa.documento('10.00', numero='001-001-000000104'), 'distinto_de_operativo': True, 'cxp_id': 5},
            'no es un objeto',
        ]
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], lista)) == {
            'auxiliares.0.tercero.identificacion': [T['identificacion']],
            'auxiliares.0.tercero.nombre': [T['nombre_tercero']],
            'auxiliares.0.saldo_inicial': [T['positivo']],
            'auxiliares.1.documento.fecha': [T['documento_posterior'].format(fecha=date(2026, 1, 5))],
            'auxiliares.2.documento.clave_acceso': [T['clave_acceso']],
            'auxiliares.2.documento.total': [T['total_menor'].format(saldo='10.00', total='5.00')],
            'auxiliares.3.documento.numero': [T['repetido_lista'].format(posicion=2)],
            'auxiliares.4.documento.numero': [T['repetido_apertura'].format(id=aa.vigentes(demo, apertura)[0].pk)],
            'auxiliares.5.saldo_inicial': ['Usa dos decimales.'],
            'auxiliares.5.documento.vencimiento': [T['vencimiento_anterior']],
            'auxiliares.6.nota': [T['distinto_con_nota']],
            'auxiliares.6.cxp_id': [T['cxp_de_proveedor']],
            'auxiliares.7': [T['auxiliar']],
        }
        assert len(aa.vigentes(demo, apertura)) == 1
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], []))['auxiliares'] == [T['sin_auxiliares']]
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], {'no': 'lista'}))['auxiliares'] == [T['auxiliares']]


# ---------------------------------------------------------------- inventario, bancos, activos y tributario

class TestInventario:

    def test_diez_a_doscientos_concilian_y_no_tocan_el_kardex(self, web, demo, otra, cuentas):
        producto = helpers.crear_producto(demo, 'INV-01')
        ajeno = helpers.crear_producto(otra, 'INV-01')
        apertura, lineas = aa.borrador(demo, cuentas)
        stock = en(demo, lambda: Product.objects.get(pk=producto.pk).stock)
        cuerpo = errores(aa.agregar(web, demo, apertura, lineas['inventario'], [
            aa.producto(producto, 10, '200'), aa.producto(producto, 1, '5'), aa.producto(ajeno, 1, '1'),
            {**aa.producto(producto, 2, '3', almacen='otro'), 'saldo_inicial': '7.00'}, aa.producto(producto, 3, '0', almacen='tercero')]))
        assert cuerpo == {'auxiliares.1.inventario.almacen': [T['repetido_lista'].format(posicion=0)],
                          'auxiliares.2.inventario.producto_id': [T['producto_no_existe']],
                          'auxiliares.3.saldo_inicial': [T['valor_distinto'].format(calculado='6.00')],
                          'auxiliares.4.inventario.costo_unitario': [T['valor_cero']]}
        datos = aa.agregados(web, demo, apertura, lineas['inventario'], [
            aa.producto(producto, 6, '200'), aa.producto(producto, 4, '200.000000', almacen='bodega 2')])
        assert datos['conciliacion']['estado'] == 'conciliada' and datos['conciliacion']['detallado'] == '2000.00'
        fila = aa.lista(web, demo, apertura, naturaleza='inventario')['auxiliares'][0]
        assert fila['inventario'] == {'producto': {'id': producto.pk, 'codigo': 'INV-01', 'nombre': 'PRODUCTO INV-01',
                                                   'existe': True},
                                      'almacen': 'principal', 'cantidad': 6, 'costo_unitario': '200.000000',
                                      'movimiento_kardex_id': None}
        assert en(demo, lambda: (Product.objects.get(pk=producto.pk).stock, MovimientoManual.objects.count())) == (stock, 0)
        # mismo producto y almacén que uno ya escrito: rechazado
        assert errores(aa.agregar(web, demo, apertura, lineas['inventario'], [aa.producto(producto, 1, '1')])) == {
            'auxiliares.0.inventario.almacen': [T['repetido_apertura'].format(id=datos['ids'][0])]}


class TestBancosActivosTributario:

    FILAS = (('bancos', '5000.00', None), ('equipos', '1200.00', None), ('credito_iva', '300.00', None),
             ('capital', None, '6500.00'))

    def test_banco_con_sus_partidas(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas, self.FILAS)
        datos = aa.agregados(web, demo, apertura, lineas['bancos'], [{
            'banco': {'nombre': 'BANCO FICTICIO', 'numero': '000 123', 'saldo_extracto': '4800.00',
                      'fecha_extracto': '2025-12-31'}, 'saldo_inicial': '5000.00'}])
        banco_id = datos['ids'][0]
        fila = aa.lista(web, demo, apertura, naturaleza='banco')['auxiliares'][0]
        assert fila['banco']['numero'] == '000123' and fila['banco']['conciliacion'] == {
            'estado': 'no_concilia', 'ingresos_en_transito': '0.00', 'egresos_pendientes': '0.00', 'diferencia': '200.00'}
        clave = ac.clave('partidas')
        partidas = [{'tipo': 'deposito_transito', 'fecha': '2025-12-30', 'referencia': 'DEP-1', 'importe': '300.00'},
                    {'tipo': 'cheque_pendiente', 'fecha': '2025-12-29', 'referencia': 'CH-7', 'importe': '100.00'}]
        respuesta = aa.sobre(web, demo, banco_id, 'partidas', {'clave': clave, 'partidas': partidas}, apertura)
        assert respuesta.status_code == 201, respuesta.content
        cuerpo = respuesta.json()
        assert [p['sentido'] for p in cuerpo['partidas']] == ['ingreso', 'egreso']
        assert cuerpo['auxiliar']['banco']['conciliacion'] == {
            'estado': 'conciliada', 'ingresos_en_transito': '300.00', 'egresos_pendientes': '100.00', 'diferencia': '0.00'}
        repetido = aa.sobre(web, demo, banco_id, 'partidas', {'clave': clave, 'partidas': partidas, 'version': 1})
        assert repetido.status_code == 200 and repetido.json()['repetido'] is True
        assert en(demo, PartidaBancoApertura.objects.count) == 2
        assert errores(aa.sobre(web, demo, banco_id, 'partidas', {'clave': ac.clave('p'), 'partidas': [
            {'tipo': 'cheque_pendiente', 'sentido': 'ingreso', 'fecha': '2026-01-02', 'importe': '0'}]}, apertura)) == {
            'partidas.0.sentido': [T['sentido_del_tipo'].format(tipo='cheque pendiente de cobro', sentido='egreso')],
            'partidas.0.fecha': [T['partida_posterior']], 'partidas.0.importe': [T['positivo']]}
        # anular una partida: la ecuación vuelve a no cuadrar; dos veces, 409
        partida = cuerpo['partidas'][1]['id']
        anulada = aa.enviar(web, f'{aa.API}partidas/{partida}/anular/', demo, {'motivo': 'Se cobró antes del corte.'})
        assert anulada.status_code == 200, anulada.content
        assert anulada.json()['auxiliar']['banco']['conciliacion']['diferencia'] == '-100.00'
        rechazo(aa.enviar(web, f'{aa.API}partidas/{partida}/anular/', demo, {'motivo': 'otra vez'}), 409, 'ya_anulado')
        assert aa.eventos(demo, apertura, 'partida_anulada')[0].detalle['partida_id'] == partida
        # solo un banco lleva partidas
        otro = aa.agregados(web, demo, apertura, lineas['equipos'], [
            {'activo': {'descripcion': 'Computadora'}, 'saldo_inicial': '1200.00'}])['ids'][0]
        rechazo(aa.sobre(web, demo, otro, 'partidas', {'clave': ac.clave('p'), 'partidas': partidas}, apertura), 409,
                'no_es_banco')

    def test_un_envio_admite_hasta_mil_partidas(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas, self.FILAS)
        banco_id = aa.agregados(web, demo, apertura, lineas['bancos'], [
            {'banco': {'nombre': 'BANCO FICTICIO', 'numero': '1'}, 'saldo_inicial': '5000.00'}])['ids'][0]
        partida = {'tipo': 'deposito_transito', 'fecha': '2025-12-30', 'importe': '1.00'}
        assert errores(aa.sobre(web, demo, banco_id, 'partidas', {
            'clave': ac.clave('p'), 'partidas': [partida] * (auxiliares.MAX_PARTIDAS + 1)}, apertura)) == {
            'partidas': ['Un envío admite hasta 1 000 partidas: divídelo.']}
        assert T['demasiadas_partidas'] == 'Un envío admite hasta 1 000 partidas: divídelo.'
        assert en(demo, PartidaBancoApertura.objects.count) == 0

    def test_activo_y_tributario(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas, self.FILAS)
        assert errores(aa.agregar(web, demo, apertura, lineas['credito_iva'], [
            {'tributario': {'concepto': 'inventado', 'periodo': '2026-01'}, 'saldo_inicial': '300.00'}])) == {
            'auxiliares.0.tributario.concepto': [T['concepto']],
            'auxiliares.0.tributario.periodo': [T['periodo_posterior']]}
        aa.agregados(web, demo, apertura, lineas['credito_iva'], [
            {'tributario': {'concepto': 'credito_iva_adquisiciones', 'periodo': '2025-12', 'formulario': '104',
                            'casillero': '615', 'fuente': 'Declaración de diciembre'}, 'saldo_inicial': '300.00'}])
        aa.agregados(web, demo, apertura, lineas['equipos'], [
            {'activo': {'descripcion': 'Equipos de oficina', 'fecha_adquisicion': '2024-03-01', 'costo': '2000.00',
                        'depreciacion_acumulada': '800.00', 'vida_util_meses': 60}, 'saldo_inicial': '1200.00'}])
        trib, activo = (aa.lista(web, demo, apertura, naturaleza=n)['auxiliares'][0] for n in ('tributario', 'activo'))
        assert trib['tributario'] == {'concepto': 'credito_iva_adquisiciones', 'periodo': '2025-12', 'formulario': '104',
                                      'casillero': '615', 'fuente': 'Declaración de diciembre'}
        assert activo['activo'] == {'descripcion': 'Equipos de oficina', 'fecha_adquisicion': '2024-03-01',
                                    'costo': '2000.00', 'depreciacion_acumulada': '800.00', 'vida_util_meses': 60}
        # la cobertura tributaria ya tiene sus saldos anteriores
        datos = validar(web, demo, apertura)
        assert datos['cobertura']['tributario']['saldos_anteriores'] == '300.00'
        assert 'tributario_sin_saldos' not in codigos(datos['advertencias'])


# ---------------------------------------------------------------- después de confirmar

class TestDespuesDeConfirmar:

    def test_agregar_sin_asiento_nuevo(self, web, demo, cuentas):
        apertura, lineas = aa.confirmada(demo, cuentas)
        asiento = en(demo, lambda: (list(Asiento.objects.values_list('id', 'huella')),
                                    list(LineaAsiento.objects.order_by('id').values_list('id', 'debe', 'haber'))))
        antes = aa.version(demo, apertura)
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('2000.00')])
        assert datos['apertura'] == {'id': apertura.pk, 'version': antes + 1, 'estado': 'confirmada'}
        assert datos['conciliacion']['estado'] == 'incompleto' and datos['conciliacion']['diferencia'] == '1000.00'
        assert en(demo, lambda: (list(Asiento.objects.values_list('id', 'huella')),
                                 list(LineaAsiento.objects.order_by('id').values_list('id', 'debe', 'haber')))) == asiento
        # A ≤ I + J sigue valiendo después de confirmar
        rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [aa.documento('1000.01', numero='001-001-000000555')]),
                409, 'auxiliar_no_concilia')
        # la línea conserva su detalle fijado al confirmar
        assert en(demo, lambda: LineaApertura.objects.get(pk=lineas['clientes'].pk).detalle) == 'cliente'

    def test_anular_con_y_sin_aplicaciones(self, web, demo, cuentas):
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno, dos = aa.agregados(web, demo, apertura, lineas['clientes'], dos_facturas())['ids']
        ac.aplicacion(demo, en(demo, lambda: AuxiliarApertura.objects.get(pk=uno)), '500.00')
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'anular', {'motivo': 'Error de carga'}, apertura), 409,
                         'auxiliar_con_aplicaciones')
        assert cuerpo['aplicado'] == '500.00'
        fila = next(a for a in aa.lista(web, demo, apertura)['auxiliares'] if a['id'] == uno)
        assert (fila['aplicado'], fila['saldo'], fila['capacidades']['anular'], fila['capacidades']['vincular']) == (
            '500.00', '1500.00', False, False)
        assert errores(aa.sobre(web, demo, dos, 'anular', {}, apertura))['motivo'] == ['Escribe el motivo.']
        respuesta = aa.sobre(web, demo, dos, 'anular', {'motivo': 'La factura se cobró antes del corte'}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['auxiliar']['estado'] == 'anulado'
        assert respuesta.json()['conciliacion']['detallado'] == '2000.00'
        evento = aa.eventos(demo, apertura, 'auxiliar_anulado')[0].detalle
        assert {k: evento[k] for k in ('auxiliar_id', 'campo', 'anterior', 'nuevo', 'motivo')} == {
            'auxiliar_id': dos, 'campo': 'estado', 'anterior': 'vigente', 'nuevo': 'anulado',
            'motivo': 'La factura se cobró antes del corte'}
        rechazo(aa.sobre(web, demo, dos, 'anular', {'motivo': 'otra vez'}, apertura), 409, 'ya_anulado')
        rechazo(aa.sobre(web, demo, dos, 'anular', {'motivo': 'x', 'version': 1}), 409, 'version')

    def test_completar_solo_campos_vacios(self, web, demo, cuentas):
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('2000.00')])['ids'][0]
        antes = aa.version(demo, apertura)
        clave = '1' * 49
        respuesta = aa.sobre(web, demo, uno, 'completar', {'campos': {'documento_total': '2300.00', 'clave_acceso': clave}},
                             apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['cambios'] == {'documento_total': [None, '2300.00'], 'clave_acceso': ['', clave]}
        assert respuesta.json()['auxiliar']['pendiente'] == [] and aa.version(demo, apertura) == antes + 1
        completados = [e.detalle for e in aa.eventos(demo, apertura, 'auxiliar_completado')]
        assert [(e['campo'], e['anterior'], e['nuevo'], e['origen']) for e in completados] == [
            ('documento_total', None, '2300.00', {'tipo': 'manual'}), ('clave_acceso', '', clave, {'tipo': 'manual'})]
        # con valor: 400 campo_con_valor; el mismo valor no cambia nada
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'completar', {'campos': {'vencimiento': '2026-03-01'}}, apertura), 400,
                         'campo_con_valor')
        assert cuerpo['errores'] == {'campos.vencimiento': [T['campo_con_valor'].format(valor='2026-01-30')]}
        igual = aa.sobre(web, demo, uno, 'completar', {'campos': {'documento_total': '2300.00'}}, apertura)
        assert igual.status_code == 200 and igual.json()['cambios'] == {} and aa.version(demo, apertura) == antes + 1
        # importe, tercero y naturaleza no cambian por ninguna ruta
        assert errores(aa.sobre(web, demo, uno, 'completar', {'campos': {
            'saldo_inicial': '1.00', 'tercero_identificacion': '0900000000', 'naturaleza': 'proveedor'}}, apertura)) == {
            'campos.saldo_inicial': [T['campo_no_completable']],
            'campos.tercero_identificacion': [T['campo_no_completable']],
            'campos.naturaleza': [T['campo_no_completable']]}
        guardado = en(demo, lambda: AuxiliarApertura.objects.get(pk=uno))
        assert (guardado.saldo_inicial, guardado.tercero_identificacion, guardado.naturaleza) == (
            Decimal('2000.00'), '0912345678', 'cliente')

    def test_completar_campos_desde_otro_paquete(self, demo, cuentas, propietario):
        """La firma que usa P11 (documentos anteriores al corte): valores ya leídos y el documento importado."""
        apertura, lineas = aa.borrador(demo, cuentas)
        auxiliar = ac.auxiliar_de_cartera(demo, lineas['clientes'], '1000.00', documento_fecha=None)
        with company_context(demo):
            auxiliar = AuxiliarApertura.objects.select_related('apertura').get(pk=auxiliar.pk)
            cambios = auxiliares.completar_campos(ac.peticion(propietario, demo), auxiliar, {
                'documento_fecha': date(2025, 10, 1), 'documento_total': Decimal('1150.00'), 'documento_importado_id': 77},
                origen={'tipo': 'documento_importado', 'id': 77})
            assert cambios == {'documento_fecha': [None, '2025-10-01'], 'documento_total': [None, '1150.00'],
                               'documento_importado_id': [None, 77]}
            assert auxiliares.completar_campos(ac.peticion(propietario, demo), auxiliar, {'documento_importado_id': 77},
                                               origen={'tipo': 'documento_importado', 'id': 77}) == {}
        assert aa.version(demo, apertura) == 3
        assert aa.eventos(demo, apertura, 'auxiliar_completado')[2].detalle['origen'] == {'tipo': 'documento_importado',
                                                                                         'id': 77}


# ---------------------------------------------------------------- cartera sin duplicar y vínculos

class TestCartera:

    def test_duplicado_con_la_aplicacion_al_escribir(self, web, demo, cuentas, propietario):
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        apertura, lineas = aa.borrador(demo, cuentas)
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], [
            aa.documento('1000.00', identificacion='0987654321', numero='001-001-000000700'),
            aa.documento('2000.00', numero=numero)]), 409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'posicion': 1, 'cxc_id': cxc.pk, 'numero': numero}]
        assert cuerpo['error'] == T['duplica_operativo'].format(n=1) and aa.vigentes(demo, apertura) == []
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'distinto_de_operativo': True}]))['auxiliares.0.nota'] == [
            T['distinto_con_nota']]
        aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'distinto_de_operativo': True,
             'nota': 'La factura de la aplicación es otra, del mismo número en otro punto.'}])
        # vinculado en el alta: tampoco es un duplicado
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('1000.00', numero=numero + '9'), 'cxc_id': cxc.pk}], modo='reemplazar')
        assert datos['avisos'][0]['codigo'] == 'vinculo_no_concilia'
        assert (datos['avisos'][0]['saldo_inicial'], datos['avisos'][0]['saldo_operativo_al_corte']) == ('1000.00', '2000.00')

    def test_duplicado_al_validar_hasta_vincular(self, web, demo, cuentas, propietario):
        apertura, lineas = aa.borrador(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('2000.00', numero='001-001-000000001')])
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        assert numero == '001-001-000000001'
        datos = validar(web, demo, apertura)
        bloqueo = next(b for b in datos['bloqueos'] if b['codigo'] == 'auxiliar_duplica_operativo')
        assert bloqueo['documentos'] == [{'auxiliar_id': uno['ids'][0], 'cxc_id': cxc.pk, 'numero': numero}]
        rechazo(aa.enviar(web, f'{aa.API}{apertura.pk}/enviar/', demo, {'version': aa.version(demo, apertura)}), 409,
                'auxiliar_duplica_operativo')
        respuesta = aa.sobre(web, demo, uno['ids'][0], 'vincular', {'cxc_id': cxc.pk}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['avisos'] == []
        assert respuesta.json()['auxiliar']['vinculo'] == {
            'tipo': 'cxc', 'id': cxc.pk, 'numero': numero, 'estado': 'vigente', 'saldo_operativo_al_corte': '2000.00',
            'saldo_al_vincular': '2000.00', 'url': '/pos/ctas/collect/'}
        assert 'auxiliar_duplica_operativo' not in codigos(validar(web, demo, apertura)['bloqueos'])

    def test_vincular_con_su_saldo_al_corte(self, web, demo, cuentas, propietario):
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        ajena, _ = aa.cuenta_por_cobrar(demo, propietario, '0911111111', '50.00', usuario='otro.cliente')
        aa.abono(demo, cxc, '300.00', date(2025, 12, 20))   # anterior al corte: el saldo al corte es 1 700
        aa.abono(demo, cxc, '100.00', date(2026, 1, 5))     # posterior: no cuenta
        assert en(demo, lambda: saldos_operativos.cxc_a_fecha([cxc.pk, 999_999], date(2025, 12, 31))) == {
            cxc.pk: Decimal('1700.00')}
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'distinto_de_operativo': True, 'nota': 'Se vincula después.'}])['ids'][0]
        assert errores(aa.sobre(web, demo, uno, 'vincular', {'cxc_id': ajena.pk}, apertura))['cxc_id'] == [
            T['otro_tercero'].format(cuenta=en(demo, lambda: ajena.sale.voucher_number_full), tercero='cliente',
                                     identificacion='0911111111')]
        assert errores(aa.sobre(web, demo, uno, 'vincular', {'cxc_id': 999_999}, apertura))['cxc_id'] == [
            T['cxc_no_existe']]
        assert errores(aa.sobre(web, demo, uno, 'vincular', {}, apertura))['cxc_id'] == [T['falta_cuenta']]
        antes = aa.version(demo, apertura)
        respuesta = aa.sobre(web, demo, uno, 'vincular', {'cxc_id': cxc.pk}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        aviso = respuesta.json()['avisos'][0]
        assert (aviso['codigo'], aviso['saldo_inicial'], aviso['saldo_operativo_al_corte']) == (
            'vinculo_no_concilia', '2000.00', '1700.00')
        assert respuesta.json()['auxiliar']['vinculo']['estado'] == 'no_concilia'
        assert respuesta.json()['apertura']['version'] == antes + 1
        evento = aa.eventos(demo, apertura, 'auxiliar_vinculado')[0].detalle
        assert (evento['campo'], evento['anterior'], evento['nuevo'], evento['saldo_operativo_al_corte']) == (
            'cxc_id', None, cxc.pk, '1700.00')
        rechazo(aa.sobre(web, demo, uno, 'vincular', {'cxc_id': cxc.pk}, apertura), 409, 'ya_vinculado')
        assert AuditLog.objects.get(company=demo, action='apertura_auxiliar_vinculado').detail['accion'] == 'vinculado'

    @pytest.mark.parametrize('como', ['servicio', 'sql'])
    def test_borrar_la_cuenta_vinculada_deja_el_vinculo_roto(self, web, demo, cuentas, propietario, como, monkeypatch):
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        apertura, lineas = aa.borrador(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'cxc_id': cxc.pk}])['ids'][0]
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0])
        if como == 'servicio':   # el de la vista de cuentas por cobrar
            from core.pos import cxc as servicio_cxc
            en(demo, lambda: servicio_cxc.eliminar_cxc(cxc.pk))
        else:                    # por SQL directo, sin los modelos de la contabilidad (en PostgreSQL, con la empresa de la
            with company_context(demo), connection.cursor() as cursor:   # seguridad por filas puesta)
                cursor.execute(f'DELETE FROM {CtasCollect._meta.db_table} WHERE id = %s', [cxc.pk])
                assert cursor.rowcount == 1
        assert en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]) == antes   # no cambia el auxiliar
        datos = validar(web, demo, apertura)
        assert next(b for b in datos['bloqueos'] if b['codigo'] == 'vinculo_roto')['auxiliares'] == [uno]
        validar(web, demo, apertura)   # la segunda detección no deja otro evento
        rotos = [e.detalle for e in aa.eventos(demo, apertura, 'vinculo_roto')]
        assert rotos == [{'auxiliar_id': uno, 'campo': 'cxc_id', 'id': cxc.pk, 'vinculo_numero': numero}]
        from core.contabilidad import vistas_cartera_inicial
        monkeypatch.setattr(vistas_cartera_inicial, 'CONSTRUIDO', ('cartera_inicial', 'cobrar'))
        fila = aa.lista(web, demo, apertura)['auxiliares'][0]
        assert (fila['vinculo']['estado'], fila['vinculo']['url'], fila['capacidades']['cobrar']) == ('roto', None, False)
        assert errores(aa.sobre(web, demo, uno, 'desvincular', {}, apertura))['motivo'] == ['Escribe el motivo.']
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'La factura se borró en la aplicación.'}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['auxiliar']['vinculo'] is None
        evento = aa.eventos(demo, apertura, 'auxiliar_desvinculado')[0].detalle
        assert (evento['anterior'], evento['nuevo'], evento['roto'], evento['numero']) == (cxc.pk, None, True, numero)
        assert 'vinculo_roto' not in codigos(validar(web, demo, apertura)['bloqueos'])
        rechazo(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'otra vez'}, apertura), 409, 'sin_vinculo')

    def vinculado_en_una_confirmada(self, web, demo, cuentas, propietario, monkeypatch):
        """Una factura de la cartera inicial vinculada con su cuenta por cobrar, todavía abierta, en la apertura confirmada
        (con la ruta de cobro de la cartera inicial, P4, encendida)."""
        from core.contabilidad import vistas_cartera_inicial
        monkeypatch.setattr(vistas_cartera_inicial, 'CONSTRUIDO', ('cartera_inicial', 'cobrar'))
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'cxc_id': cxc.pk}])['ids'][0]
        return cxc, numero, apertura, uno

    def test_desvincular_con_la_cuenta_abierta_duplicaria_el_documento(self, web, demo, cuentas, propietario, monkeypatch):
        """Confirmada la apertura, validar ya no corre: si desvincular dejara el documento propio con la cuenta por cobrar
        abierta, se cobraría dos veces (por /pos/ctas/collect/ y por la cartera inicial). Es la regla 4: 409 y nada cambia."""
        cxc, numero, apertura, uno = self.vinculado_en_una_confirmada(web, demo, cuentas, propietario, monkeypatch)
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Se cobra por la cartera inicial.'}, apertura),
                         409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'auxiliar_id': uno, 'cxc_id': cxc.pk, 'numero': numero}]
        assert cuerpo['error'] == T['desvincular_duplica'].format(numero=numero)
        assert (en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)) == antes
        assert not aa.eventos(demo, apertura, 'auxiliar_desvinculado')
        assert not AuditLog.objects.filter(company=demo, action='apertura_auxiliar_vinculado').exists()
        fila = aa.lista(web, demo, apertura)['auxiliares'][0]
        assert (fila['vinculo']['id'], fila['vinculo']['estado'], fila['capacidades']['cobrar']) == (cxc.pk, 'vigente', False)
        # declararlo distinto pide su nota (400 antes de mirar la cartera de la aplicación)
        assert errores(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.',
                                                                'distinto_de_operativo': True}, apertura)) == {
            'nota': [T['distinto_con_nota']]}
        assert en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]) == antes[0]

    def test_desvincular_declarando_que_es_distinto(self, web, demo, cuentas, propietario, monkeypatch):
        cxc, numero, apertura, uno = self.vinculado_en_una_confirmada(web, demo, cuentas, propietario, monkeypatch)
        nota = 'La factura de la aplicación es otra: el mismo número en otro punto de emisión.'
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.', 'distinto_de_operativo': True,
                                                             'nota': nota}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        auxiliar = respuesta.json()['auxiliar']
        assert (auxiliar['vinculo'], auxiliar['distinto_de_operativo'], auxiliar['nota']) == (None, True, nota)
        assert auxiliar['capacidades']['cobrar'] is True   # propio por decisión expresa: se cobra por la cartera inicial
        evento = aa.eventos(demo, apertura, 'auxiliar_desvinculado')[0].detalle
        assert (evento['campo'], evento['anterior'], evento['nuevo'], evento['roto'], evento['motivo']) == (
            'cxc_id', cxc.pk, None, False, 'Vinculada por error.')
        assert evento['cambios'] == [{'campo': 'distinto_de_operativo', 'anterior': False, 'nuevo': True},
                                     {'campo': 'nota', 'anterior': '', 'nuevo': nota}]
        auditoria = AuditLog.objects.get(company=demo, action='apertura_auxiliar_vinculado').detail
        assert (auditoria['accion'], auditoria['distinto']) == ('desvinculado', True)

    def test_desvincular_con_la_cuenta_ya_saldada_tambien_duplicaria(self, web, demo, cuentas, propietario, monkeypatch):
        """Decisión del orquestador (ola 3, U4): una cuenta por cobrar ya saldada en la aplicación también es el mismo
        documento. Sin el vínculo, la factura volvería a ser propia con su saldo inicial y se cobraría otra vez por la
        cartera inicial: 409 y nada cambia, salvo declararlo distinto en el mismo envío."""
        cxc, numero, apertura, uno = self.vinculado_en_una_confirmada(web, demo, cuentas, propietario, monkeypatch)
        en(demo, lambda: CtasCollect.objects.filter(pk=cxc.pk).update(saldo=Decimal('0')))   # cobrada en la aplicación
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Ya se cobró en la aplicación.'}, apertura),
                         409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'auxiliar_id': uno, 'cxc_id': cxc.pk, 'numero': numero}]
        assert cuerpo['error'] == T['desvincular_saldada'].format(numero=numero)
        assert (en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)) == antes
        assert not aa.eventos(demo, apertura, 'auxiliar_desvinculado')
        assert not AuditLog.objects.filter(company=demo, action='apertura_auxiliar_vinculado').exists()
        fila = aa.lista(web, demo, apertura)['auxiliares'][0]
        assert (fila['vinculo']['id'], fila['vinculo']['estado'], fila['capacidades']['cobrar']) == (cxc.pk, 'vigente', False)
        # declarado distinto en el mismo envío, con su nota: queda propio y se cobra por la cartera inicial
        nota = 'La de la aplicación es otra factura con el mismo número (ficticio).'
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.', 'distinto_de_operativo': True,
                                                             'nota': nota}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        auxiliar = respuesta.json()['auxiliar']
        assert (auxiliar['vinculo'], auxiliar['distinto_de_operativo'], auxiliar['nota'], auxiliar['capacidades']['cobrar']) == (
            None, True, nota, True)
        evento = aa.eventos(demo, apertura, 'auxiliar_desvinculado')[0].detalle
        assert (evento['roto'], evento['cambios'][0]) == (False, {'campo': 'distinto_de_operativo', 'anterior': False,
                                                                 'nuevo': True})

    def test_declarado_distinto_antes_de_vincularlo_se_declara_otra_vez(self, web, demo, cuentas, propietario, monkeypatch):
        """Un documento declarado distinto en el alta y vinculado después (con eso se dijo que es el mismo): para
        desvincularlo, el mismo envío lo vuelve a declarar distinto con su nota; si no, 409 y nada cambia."""
        from core.contabilidad import vistas_cartera_inicial
        monkeypatch.setattr(vistas_cartera_inicial, 'CONSTRUIDO', ('cartera_inicial', 'cobrar'))
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('2000.00', numero=numero), 'distinto_de_operativo': True, 'nota': 'Se vincula después.'}])['ids'][0]
        assert aa.sobre(web, demo, uno, 'vincular', {'cxc_id': cxc.pk}, apertura).status_code == 200
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0])
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Se cobra por la cartera inicial.'}, apertura),
                         409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'auxiliar_id': uno, 'cxc_id': cxc.pk, 'numero': numero}]
        assert en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]) == antes
        nota = 'Revisado con el cliente: es otra factura (ficticio).'
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.', 'distinto_de_operativo': True,
                                                             'nota': nota}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert (respuesta.json()['auxiliar']['vinculo'], respuesta.json()['auxiliar']['nota']) == (None, nota)
        assert aa.eventos(demo, apertura, 'auxiliar_desvinculado')[0].detalle['cambios'] == [
            {'campo': 'nota', 'anterior': 'Se vincula después.', 'nuevo': nota}]

    def test_cobrar_solo_un_documento_propio_con_saldo(self, web, demo, cuentas, propietario, monkeypatch):
        from core.contabilidad import vistas_cartera_inicial
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno, dos = aa.agregados(web, demo, apertura, lineas['clientes'], dos_facturas())['ids']
        cobrar = lambda: {a['id']: a['capacidades']['cobrar'] for a in aa.lista(web, demo, apertura)['auxiliares']}  # noqa: E731
        # P4 ya está unido y deja encendido su interruptor: se apaga aquí para comprobar el caso sin su ruta
        monkeypatch.setattr(vistas_cartera_inicial, 'CONSTRUIDO', ())
        assert cobrar() == {uno: False, dos: False}   # sin la ruta de la cartera inicial (P4), nada se anuncia
        monkeypatch.setattr(vistas_cartera_inicial, 'CONSTRUIDO', ('cartera_inicial', 'cobrar'))
        assert cobrar() == {uno: True, dos: True}
        ac.aplicacion(demo, en(demo, lambda: AuxiliarApertura.objects.get(pk=dos)), '1000.00')
        assert cobrar() == {uno: True, dos: False}   # saldado


def de_proveedor(saldo, numero, ruc=aa.RUC_PROVEEDOR, **extra):
    return {**aa.documento(saldo, identificacion=ruc, nombre='PROVEEDOR FICTICIO S.A.', numero=numero), **extra}


class TestProveedores:
    """El lado de los proveedores de la cartera sin duplicar: las cuentas por pagar (`DebtsPay`) de la aplicación, su
    número estab-pto-secuencial, su saldo al corte (pagos, retenciones emitidas y notas de crédito) y el vínculo roto al
    borrar la compra."""

    def test_duplicado_con_una_cuenta_por_pagar_al_escribir_y_al_validar(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', '1-2-271')])['ids'][0]
        cxp, numero = aa.cuenta_por_pagar(demo, '2500.00')   # la compra se registra después en la aplicación
        assert numero == '001-002-000000271'
        bloqueo = next(b for b in validar(web, demo, apertura)['bloqueos'] if b['codigo'] == 'auxiliar_duplica_operativo')
        assert bloqueo['documentos'] == [{'auxiliar_id': uno, 'cxp_id': cxp.pk, 'numero': numero}]
        # escribirlo otra vez es 409 con la cuenta por pagar que hay que vincular
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero)],
                                    modo='reemplazar'), 409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'posicion': 0, 'cxp_id': cxp.pk, 'numero': numero}]
        # otro proveedor con el mismo número no es el mismo documento; una cuenta ya pagada tampoco duplica
        aa.agregados(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero, ruc='0990000002001')],
                     modo='reemplazar')
        en(demo, lambda: DebtsPay.objects.filter(pk=cxp.pk).update(saldo=Decimal('0')))
        aa.agregados(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero)], modo='reemplazar')
        assert 'auxiliar_duplica_operativo' not in codigos(validar(web, demo, apertura)['bloqueos'])

    def test_vincular_con_su_saldo_al_corte(self, web, demo, cuentas, propietario):
        corte = aa.CORTE
        # base «total»: 2 500 − pago 300 − retención 50 − nota de crédito 150 = 2 000 al corte; lo posterior no cuenta
        cxp, numero = aa.cuenta_por_pagar(demo, '2500.00')
        aa.pago(demo, cxp, '300.00', date(2025, 12, 20))
        aa.pago(demo, cxp, '100.00', date(2026, 1, 5))
        aa.retencion(demo, propietario, cxp, '50.00', date(2025, 12, 15), numero='000000001')
        aa.retencion(demo, propietario, cxp, '70.00', date(2026, 1, 3), numero='000000002')
        aa.retencion(demo, propietario, cxp, '25.00', date(2025, 12, 16), numero='000000003', estado='without_authorizing')
        aa.nota_de_credito(demo, cxp, '150.00', date(2025, 12, 28), secuencial='000000900')
        aa.nota_de_credito(demo, cxp, '40.00', date(2026, 1, 2), secuencial='000000901')
        # base «subtotal» (compra anterior a la Etapa 2): solo sus pagos, 1 000 − 200 = 800
        antigua, numero_antigua = aa.cuenta_por_pagar(demo, '1000.00', ruc='0990000002001', secuencial='000000272',
                                                      base='subtotal')
        aa.pago(demo, antigua, '200.00', date(2025, 12, 10))
        aa.retencion(demo, propietario, antigua, '30.00', date(2025, 12, 15), numero='000000004')
        aa.nota_de_credito(demo, antigua, '60.00', date(2025, 12, 20), secuencial='000000902')
        assert en(demo, lambda: saldos_operativos.cxp_a_fecha([cxp.pk, antigua.pk, 999_999], corte)) == {
            cxp.pk: Decimal('2000.00'), antigua.pk: Decimal('800.00')}
        apertura, lineas = aa.borrador(demo, cuentas)
        datos = aa.agregados(web, demo, apertura, lineas['proveedores'], [
            de_proveedor('1700.00', numero, distinto_de_operativo=True, nota='Se vincula después.'),
            de_proveedor('800.00', numero_antigua, ruc='0990000002001', cxp_id=antigua.pk)])   # vinculado en el alta
        uno, dos = datos['ids']
        assert datos['avisos'] == []   # la compra antigua concilia: 800 al corte
        assert errores(aa.sobre(web, demo, uno, 'vincular', {'cxp_id': antigua.pk}, apertura))['cxp_id'] == [
            T['otro_tercero'].format(cuenta=numero_antigua, tercero='proveedor', identificacion='0990000002001')]
        assert errores(aa.sobre(web, demo, uno, 'vincular', {'cxc_id': 1}, apertura))['cxc_id'] == [T['cxc_de_cliente']]
        respuesta = aa.sobre(web, demo, uno, 'vincular', {'cxp_id': cxp.pk}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        aviso = respuesta.json()['avisos'][0]
        assert (aviso['codigo'], aviso['vinculo'], aviso['saldo_inicial'], aviso['saldo_operativo_al_corte']) == (
            'vinculo_no_concilia', {'tipo': 'cxp', 'id': cxp.pk}, '1700.00', '2000.00')
        assert respuesta.json()['auxiliar']['vinculo'] == {
            'tipo': 'cxp', 'id': cxp.pk, 'numero': numero, 'estado': 'no_concilia', 'saldo_operativo_al_corte': '2000.00',
            'saldo_al_vincular': '2000.00', 'url': '/pos/debts/pay/'}
        evento = aa.eventos(demo, apertura, 'auxiliar_vinculado')[0].detalle
        assert (evento['campo'], evento['nuevo'], evento['saldo_operativo_al_corte']) == ('cxp_id', cxp.pk, '2000.00')
        segundo = next(a for a in aa.lista(web, demo, apertura)['auxiliares'] if a['id'] == dos)
        assert (segundo['vinculo']['estado'], segundo['vinculo']['saldo_operativo_al_corte']) == ('vigente', '800.00')
        advertencia = next(a for a in validar(web, demo, apertura)['advertencias'] if a['codigo'] == 'vinculo_no_concilia')
        assert advertencia['auxiliares'] == [{'auxiliar_id': uno, 'saldo_inicial': '1700.00',
                                              'saldo_operativo_al_corte': '2000.00'}]

    @pytest.mark.parametrize('como', ['servicio', 'sql'])
    def test_borrar_la_compra_vinculada_deja_el_vinculo_roto(self, web, demo, cuentas, propietario, como):
        cxp, numero = aa.cuenta_por_pagar(demo, '2500.00')
        apertura, lineas = aa.borrador(demo, cuentas)
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero)]), 409,
                         'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'posicion': 0, 'cxp_id': cxp.pk, 'numero': numero}]
        uno = aa.agregados(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero, cxp_id=cxp.pk)])['ids'][0]
        assert aa.lista(web, demo, apertura)['auxiliares'][0]['vinculo'] == {
            'tipo': 'cxp', 'id': cxp.pk, 'numero': numero, 'estado': 'vigente', 'saldo_operativo_al_corte': '2500.00',
            'saldo_al_vincular': '2500.00', 'url': '/pos/debts/pay/'}
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0])
        if como == 'servicio':   # el de la vista de compras: borra la cuenta por pagar y la compra
            from core.pos import compras
            en(demo, lambda: compras.eliminar_compra(Purchase.objects.get(pk=cxp.purchase_id), propietario))
            assert en(demo, lambda: (DebtsPay.objects.filter(pk=cxp.pk).exists(),
                                     Purchase.objects.filter(pk=cxp.purchase_id).exists())) == (False, False)
        else:                    # por SQL directo (en PostgreSQL, con la empresa de la seguridad por filas puesta)
            with company_context(demo), connection.cursor() as cursor:
                cursor.execute(f'DELETE FROM {DebtsPay._meta.db_table} WHERE id = %s', [cxp.pk])
                assert cursor.rowcount == 1
        assert en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]) == antes   # no cambia el auxiliar
        datos = validar(web, demo, apertura)
        assert next(b for b in datos['bloqueos'] if b['codigo'] == 'vinculo_roto')['auxiliares'] == [uno]
        validar(web, demo, apertura)   # la segunda detección no deja otro evento
        assert [e.detalle for e in aa.eventos(demo, apertura, 'vinculo_roto')] == [
            {'auxiliar_id': uno, 'campo': 'cxp_id', 'id': cxp.pk, 'vinculo_numero': numero}]
        fila = aa.lista(web, demo, apertura)['auxiliares'][0]
        assert (fila['vinculo']['estado'], fila['vinculo']['url'], fila['vinculo']['saldo_operativo_al_corte']) == (
            'roto', None, None)
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'La compra se borró en la aplicación.'}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['auxiliar']['vinculo'] is None
        evento = aa.eventos(demo, apertura, 'auxiliar_desvinculado')[0].detalle
        assert (evento['campo'], evento['anterior'], evento['roto'], evento['numero']) == ('cxp_id', cxp.pk, True, numero)
        assert 'vinculo_roto' not in codigos(validar(web, demo, apertura)['bloqueos'])


    def test_desvincular_con_la_cuenta_por_pagar_ya_saldada(self, web, demo, cuentas):
        """Lo mismo del lado de los proveedores: la cuenta por pagar ya pagada en la aplicación sigue siendo el mismo
        documento (decisión del orquestador, ola 3): 409 hasta declararlo distinto en el mismo envío."""
        cxp, numero = aa.cuenta_por_pagar(demo, '2500.00')
        apertura, lineas = aa.confirmada(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['proveedores'], [de_proveedor('2500.00', numero, cxp_id=cxp.pk)])['ids'][0]
        en(demo, lambda: DebtsPay.objects.filter(pk=cxp.pk).update(saldo=Decimal('0')))   # pagada en la aplicación
        antes = en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)
        cuerpo = rechazo(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Ya se pagó en la aplicación.'}, apertura),
                         409, 'auxiliar_duplica_operativo')
        assert cuerpo['documentos'] == [{'auxiliar_id': uno, 'cxp_id': cxp.pk, 'numero': numero}]
        assert cuerpo['error'] == T['desvincular_saldada'].format(numero=numero)
        assert (en(demo, lambda: AuxiliarApertura.objects.filter(pk=uno).values()[0]), aa.version(demo, apertura)) == antes
        assert errores(aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.',
                                                                'distinto_de_operativo': True}, apertura)) == {
            'nota': [T['distinto_con_nota']]}
        respuesta = aa.sobre(web, demo, uno, 'desvincular', {'motivo': 'Vinculada por error.', 'distinto_de_operativo': True,
                                                             'nota': 'La de la aplicación es otra compra (ficticio).'}, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['auxiliar']['vinculo'] is None


# ---------------------------------------------------------------- linaje

class TestLinaje:

    def sustituta(self, demo, cuentas, vigente):
        """Un borrador que sustituye a `vigente`, con sus mismas líneas (lo que hará la Parte E, P12), por ORM."""
        with company_context(demo):
            nueva = Apertura.objects.create(fecha_corte=vigente.fecha_corte, fuente='balance_comprobacion',
                                            clave=ac.clave('sustituta'), sustituye=vigente, creado_por_nombre='prueba')
            lineas = {}
            for linea in LineaApertura.objects.filter(apertura=vigente).select_related('cuenta').order_by('orden'):
                lineas[linea.cuenta.codigo] = LineaApertura.objects.create(
                    apertura=nueva, orden=linea.orden, cuenta=linea.cuenta, debe=linea.debe, haber=linea.haber,
                    detalle=linea.cuenta.auxiliar)
        return nueva, lineas

    def test_en_una_sustituta_por_clave_natural_y_por_sucede_a(self, web, demo, cuentas):
        vigente, lineas = aa.confirmada(demo, cuentas)
        uno, dos = aa.agregados(web, demo, vigente, lineas['clientes'], dos_facturas())['ids']
        nueva, nuevas = self.sustituta(demo, cuentas, vigente)
        clientes = nuevas['1.1.03']
        assert errores(aa.agregar(web, demo, nueva, clientes, [{**aa.documento('100.00', numero='001-001-000000999'),
                                                                'sucede_a': clientes.pk}]))['auxiliares.0.sucede_a'] == [
            T['sucede_a_otra']]
        datos = aa.agregados(web, demo, nueva, clientes, [
            aa.documento('1800.00'),                                                   # mismo documento que `uno`
            {**aa.documento('1000.00', identificacion='0987654321', nombre='CLIENTE DOS', numero='001-001-000000202'),
             'sucede_a': dos}])                                                       # otro número, sucede a `dos`
        primero, segundo = (en(demo, lambda i=i: AuxiliarApertura.objects.get(pk=i)) for i in datos['ids'])
        assert (primero.antecesor_id, primero.raiz_id, segundo.antecesor_id, segundo.raiz_id) == (uno, uno, dos, dos)
        # el antecesor ya tiene sucesor vigente
        assert errores(aa.agregar(web, demo, nueva, clientes, [
            {**aa.documento('10.00', identificacion='0987654321', numero='001-001-000000303'), 'sucede_a': dos}]))[
            'auxiliares.0.sucede_a'] == [T['sucede_a_con_sucesor']]
        # otro tercero: no es su sucesor
        tres = ac.auxiliar_de_cartera(demo, lineas['clientes'], '1.00', identificacion='0955555555')
        assert errores(aa.agregar(web, demo, nueva, clientes, [
            {**aa.documento('10.00', identificacion='0900000001', numero='001-001-000000304'), 'sucede_a': tres.pk}]))[
            'auxiliares.0.sucede_a'] == [T['sucede_a_distinto']]

    def test_sucede_a_fuera_de_una_sustituta(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('100.00')])['ids'][0]
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], [
            {**aa.documento('100.00', numero='001-001-000000555'), 'sucede_a': uno}]))['auxiliares.0.sucede_a'] == [
            T['sucede_a_sin_anterior']]

    def test_en_un_ajuste(self, demo, cuentas, propietario):
        """La firma que usa P12: el sucesor de un documento anulado por el ajuste hereda su raíz."""
        apertura, lineas = aa.confirmada(demo, cuentas)
        original = ac.auxiliar_de_cartera(demo, lineas['clientes'], '2000.00')
        asiento = ac.asiento_directo(demo, [(cuentas['clientes'], '0', '200.00'), (cuentas['resultados'], '200.00', '0')],
                                     fecha=date(2026, 1, 20), tipo='ajuste')
        with company_context(demo):
            ajuste = AjusteApertura.objects.create(apertura=apertura, numero=1, fecha=date(2026, 1, 20), motivo='Corrección',
                                                   asiento=asiento, clave=ac.clave('ajuste'), creado_por_nombre='prueba')
            AuxiliarApertura.objects.filter(pk=original.pk).update(estado='anulado', anulado_en=apertura.confirmado_en,
                                                                   motivo_anulacion='ajuste', anulado_por_ajuste=ajuste)
            apertura = Apertura.objects.get(pk=apertura.pk)
            creados = auxiliares.crear(ac.peticion(propietario, demo), apertura, [{
                'linea_id': lineas['clientes'].pk, 'sucede_a': original.pk, 'saldo_inicial': '1800.00',
                'tercero': {'identificacion': original.tercero_identificacion, 'nombre': original.tercero_nombre},
                'documento': {'numero': original.documento_numero}}], ajuste=ajuste)
            assert [(a.antecesor_id, a.raiz_id, a.ajuste_id) for a in creados] == [(original.pk, original.pk, ajuste.pk)]
            with pytest.raises(auxiliares.api.ErrorApi) as error:
                auxiliares.crear(ac.peticion(propietario, demo), apertura, [{'linea_id': lineas['clientes'].pk,
                                                                             'saldo_inicial': '-1'}])
            assert error.value.errores['auxiliares.0.saldo_inicial'] == [T['no_negativo']]


# ---------------------------------------------------------------- importación por archivo

class TestImportacion:

    def test_vista_previa_aplicar_y_lote_aplicado(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        antes = aa.version(demo, apertura)
        lote = aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA))
        assert (lote['tipo'], lote['naturaleza'], lote['linea_id'], lote['estado']) == (
            'auxiliares', 'cliente', lineas['clientes'].pk, 'vista_previa')
        assert {k: v for k, v in lote['columnas'].items() if v} == {
            'identificacion': 'Identificación', 'nombre': 'Nombre', 'numero': 'Número', 'fecha': 'Fecha',
            'vencimiento': 'Vencimiento', 'saldo': 'Saldo'}
        assert (lote['resumen']['validas'], lote['resumen']['con_error'], lote['resumen']['saldo']) == (2, 0, '3000.00')
        assert lote['filas'] == [] and [f['fila'] for f in lote['validas_muestra']] == [2, 3]
        assert aa.vigentes(demo, apertura) == [] and aa.version(demo, apertura) == antes   # nada escrito hasta aplicar
        assert aa.leer(web, f'{aa.API}importar/{lote["id"]}/', demo)['lote']['resumen']['validas'] == 2
        clave = ac.clave('aplicar')
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'], clave=clave)
        assert (datos['creados'], datos['lote_id'], datos['conciliacion']['estado']) == (2, lote['id'], 'conciliada')
        guardado = en(demo, lambda: ImportacionApertura.objects.get(pk=lote['id']))
        assert (guardado.estado, guardado.aplicado_por_nombre) == ('aplicado', f'propietario.demo.{demo.pk}')
        repetido = aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'], clave=clave, version_=1)
        assert repetido.status_code == 200 and repetido.json()['repetido'] is True
        rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id']), 409, 'lote_aplicado')
        assert [a.documento_numero for a in aa.vigentes(demo, apertura)] == ['001-001-000000101', '001-001-000000102']

    def test_errores_por_fila_y_omitir_con_motivo(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        filas = (*aa.CARTERA, ('0911111111', 'CLIENTE TRES', '001-001-000000103', '05/01/2026', '', '10.00'),
                 ('', 'TOTAL', '', '', '', 'abc'))
        lote = aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(*filas))
        assert (lote['resumen']['validas'], lote['resumen']['con_error']) == (2, 2)
        assert lote['filas'] == [
            {'fila': 4, 'estado': 'error', 'errores': [T['documento_posterior'].format(fecha=date(2026, 1, 5))],
             'datos': {'identificacion': '0911111111', 'nombre': 'CLIENTE TRES', 'numero': '001-001-000000103',
                       'fecha': '05/01/2026', 'vencimiento': '', 'saldo': '10.00'}, 'saldo_inicial': None},
            {'fila': 5, 'estado': 'error', 'errores': ['Escribe un importe válido.', T['identificacion']],
             'datos': {'identificacion': '', 'nombre': 'TOTAL', 'numero': '', 'fecha': '', 'vencimiento': '', 'saldo': 'abc'},
             'saldo_inicial': None}]
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'])) == {
            'filas.4.documento.fecha': [T['documento_posterior'].format(fecha=date(2026, 1, 5))],
            'filas.5.tercero.identificacion': [T['identificacion']], 'filas.5.saldo_inicial': ['Escribe un importe válido.']}
        assert aa.vigentes(demo, apertura) == []
        # todos los errores a la vez: los de las decisiones y los de las filas que no se omiten
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'], decisiones=[
            {'fila': 4, 'omitir': True}, {'fila': 9, 'omitir': True, 'motivo': 'x'}])) == {
            'decisiones.0.motivo': ['Escribe por qué se omite la fila (por ejemplo, «fila del total»).'],
            'decisiones.1.fila': ['Esa fila no está en el archivo.'],
            'filas.5.tercero.identificacion': [T['identificacion']], 'filas.5.saldo_inicial': ['Escribe un importe válido.']}
        decisiones = [{'fila': 4, 'omitir': True, 'motivo': 'Es de enero: no es saldo inicial.'},
                      {'fila': 5, 'omitir': True, 'motivo': 'Fila del total.'}]
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'], decisiones=decisiones)
        assert datos['creados'] == 2
        mapeo = en(demo, lambda: ImportacionApertura.objects.get(pk=lote['id']).mapeo)
        assert mapeo['decisiones'] == decisiones
        vista = aa.leer(web, f'{aa.API}importar/{lote["id"]}/', demo)['lote']
        assert [(f['fila'], f['estado']) for f in vista['filas']] == [(4, 'omitida'), (5, 'omitida')]

    def test_inventario_por_codigo(self, web, demo, cuentas):
        helpers.crear_producto(demo, 'INV-01')
        apertura, lineas = aa.borrador(demo, cuentas)
        contenido = aa.csv_de(('Código', 'Bodega', 'Cantidad', 'Costo unitario'), ('INV-01', 'principal', '10', '200'),
                              ('NO-EXISTE', '', '1', '1'), ('INV-01', 'principal', 'diez', '1'))
        lote = aa.subido(web, demo, apertura, lineas['inventario'], contenido, nombre='inventario.csv')
        assert lote['columnas'] == {'codigo': 'Código', 'almacen': 'Bodega', 'cantidad': 'Cantidad', 'costo': 'Costo unitario'}
        assert [(f['fila'], f['errores']) for f in lote['filas']] == [
            (3, ['No hay ningún producto con el código NO-EXISTE en el catálogo.']),
            (4, [auxiliares.TEXTOS['entero'], auxiliares.TEXTOS['repetido_lista'].format(posicion=2)])]
        datos = aa.agregados(web, demo, apertura, lineas['inventario'], None, lote_id=lote['id'], decisiones=[
            {'fila': 3, 'omitir': True, 'motivo': 'Producto dado de baja'}, {'fila': 4, 'omitir': True, 'motivo': 'Repetida'}])
        assert (datos['creados'], datos['conciliacion']['estado']) == (1, 'conciliada')

    def test_negativas_del_archivo_sin_guardar_nada(self, web, demo, cuentas, monkeypatch):
        apertura, lineas = aa.borrador(demo, cuentas)
        clave = ac.clave('lote')
        assert errores(aa.subir(web, demo, apertura, None, aa.csv_de(*aa.CARTERA), clave=clave))['linea_id'] == [
            'Elige la línea de la apertura cuyo detalle se importa.']
        assert errores(aa.subir(web, demo, apertura, lineas['bancos'], aa.csv_de(*aa.CARTERA), clave=clave))['linea_id'] == [
            'El detalle de bancos se escribe uno por uno: la importación por archivo es para clientes, proveedores e '
            'inventario.']
        tabuladores = aa.csv_de(*aa.CARTERA, separador='\t')
        cuerpo = rechazo(aa.subir(web, demo, apertura, lineas['clientes'], tabuladores, clave=clave), 400, 'formato')
        assert cuerpo['errores'] == {'archivo': [cuerpo['error']]} and 'tabuladores' in cuerpo['error']
        monkeypatch.setattr(auxiliares, 'MAX_BYTES', 100)
        cuerpo = rechazo(aa.subir(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA), clave=clave), 400,
                         'archivo_grande')
        assert cuerpo['errores'] == {'archivo': [cuerpo['error']]}
        monkeypatch.setattr(auxiliares, 'MAX_BYTES', 5 * auxiliares.MB)
        monkeypatch.setattr(auxiliares, 'MAX_FILAS', 1)
        rechazo(aa.subir(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA), clave=clave), 400,
                'demasiadas_filas')
        monkeypatch.setattr(auxiliares, 'MAX_FILAS', 20000)
        assert en(demo, ImportacionApertura.objects.count) == 0
        # la misma clave sirve después con un archivo bueno
        assert aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA), clave=clave)['resumen']['validas'] == 2

    def test_faltan_columnas(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        lote = aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(('Cliente', 'Importe'), ('X', '1.00')))
        assert lote['resumen']['faltan_columnas'] == ['Elige qué columna trae la identificación.']
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id']))['columnas'] == [
            'Elige qué columna trae la identificación.']
        assert errores(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'],
                                  columnas={'identificacion': 'No está'}))['columnas.identificacion'] == [
            'Esa columna no está en el archivo.']

    def test_en_revision_no_se_importa_y_confirmada_si(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        aa.enviar_a_revision(demo, apertura)
        rechazo(aa.subir(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA)), 409, 'estado')
        assert en(demo, ImportacionApertura.objects.count) == 0
        ac.confirmar(demo, en(demo, lambda: Apertura.objects.get(pk=apertura.pk)))
        lote = aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA))
        assert (lote['resumen']['validas'], lote['resumen']['en_la_linea']) == (2, 0)
        datos = aa.agregados(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id'])
        assert (datos['creados'], datos['apertura']['estado']) == (2, 'confirmada')
        # aplicado, el lote no se compara otra vez con la apertura (sus filas ya son suyas: saldrían «ya está en la
        # apertura»): trae lo que se aplicó
        vista = aa.leer(web, f'{aa.API}importar/{lote["id"]}/', demo)['lote']
        assert vista['estado'] == 'aplicado'
        assert {k: vista['resumen'][k] for k in ('filas', 'validas', 'con_error', 'omitidas', 'saldo', 'creados', 'anulados',
                                                 'modo', 'errores_generales')} == {
            'filas': 2, 'validas': 2, 'con_error': 0, 'omitidas': 0, 'saldo': '3000.00', 'creados': 2, 'anulados': 0,
            'modo': 'agregar', 'errores_generales': []}
        assert (vista['filas'], vista['validas_muestra']) == ([], [])
        assert vista['resumen']['linea'] == datos['conciliacion']

    def test_la_linea_deja_de_admitir_el_lote(self, web, demo, cuentas):
        """En preparación la cuenta puede cambiar su auxiliar después de subir el lote (Parte A): cada fila dice por qué
        ya no vale, y aplicar lo rechaza igual."""
        apertura, lineas = aa.borrador(demo, cuentas)
        lote = aa.subido(web, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA))
        ruta = f'{aa.API}importar/{lote["id"]}/'
        en(demo, lambda: Cuenta.objects.filter(pk=cuentas['clientes'].pk).update(auxiliar=''))
        texto = T['sin_detalle'].format(codigo='1.1.03')
        vista = aa.leer(web, ruta, demo)['lote']
        assert (vista['resumen']['validas'], vista['resumen']['con_error'], vista['resumen']['errores_generales']) == (
            0, 2, [texto])
        assert [(f['fila'], f['estado'], f['errores']) for f in vista['filas']] == [(2, 'error', [texto]),
                                                                                  (3, 'error', [texto])]
        assert rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id']), 409,
                       'auxiliar_no_concilia')['error'] == texto
        # declara ahora otro auxiliar: un archivo de clientes no explica una cuenta de proveedores
        en(demo, lambda: Cuenta.objects.filter(pk=cuentas['clientes'].pk).update(auxiliar='proveedor'))
        texto = T['naturaleza'].format(nombre='clientes', detalle='proveedores')
        vista = aa.leer(web, ruta, demo)['lote']
        assert (vista['resumen']['errores_generales'], [f['errores'] for f in vista['filas']]) == ([texto], [[texto], [texto]])
        cuerpo = rechazo(aa.agregar(web, demo, apertura, lineas['clientes'], None, lote_id=lote['id']), 409,
                         'auxiliar_no_concilia')
        assert (cuerpo['naturaleza'], cuerpo['posiciones']) == ('proveedor', [2, 3])
        assert aa.vigentes(demo, apertura) == []


# ---------------------------------------------------------------- permisos y empresas

class TestAcceso:

    def test_permisos_por_rol(self, client, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        entrar_como(client, demo, ROLE_READONLY)
        assert aa.lista(client, demo, apertura)['capacidades'] == {'agregar': False, 'reemplazar': False, 'importar': False}
        rechazo(aa.agregar(client, demo, apertura, lineas['clientes'], [aa.documento('10.00')]), 403, 'sin_permiso')
        rechazo(aa.subir(client, demo, apertura, lineas['clientes'], aa.csv_de(*aa.CARTERA)), 403, 'sin_permiso')
        entrar_como(client, demo, ROLE_SELLER)
        assert client.get(aa.con_empresa(f'{aa.API}{apertura.pk}/auxiliares/', demo)).status_code == 403
        entrar_como(client, demo, ROLE_ACCOUNTANT)
        datos = aa.agregados(client, demo, apertura, lineas['clientes'], [aa.documento('10.00')])
        assert aa.lista(client, demo, apertura)['auxiliares'][0]['capacidades']['anular'] is True
        assert aa.sobre(client, demo, datos['ids'][0], 'anular', {'motivo': 'Prueba de permisos'}, apertura).status_code == 200

    def test_otra_empresa_y_la_pestana_vieja(self, client, web, demo, otra, cuentas, propietario):
        apertura, lineas = aa.borrador(demo, cuentas)
        uno = aa.agregados(web, demo, apertura, lineas['clientes'], [aa.documento('10.00')])['ids'][0]
        from django.contrib.auth.models import Group

        from core.tenancy.models import Membership
        Membership.objects.create(user=propietario, company=otra, group=Group.objects.get(name=ROLE_OWNER))
        ac.plan_minimo(otra)
        client.post('/empresas/cambiar/', {'company': otra.pk})
        # la pestaña de DEMOSTRACIÓN, con OTRA-DEMO activa: 409 y nada escrito
        rechazo(aa.agregar(client, demo, apertura, lineas['clientes'], [aa.documento('5.00', numero='9')]), 409,
                'empresa_cambiada')
        # desde OTRA-DEMO, lo de DEMOSTRACIÓN no existe
        rechazo(client.get(aa.con_empresa(f'{aa.API}{apertura.pk}/auxiliares/', otra)), 404, 'no_existe')
        rechazo(aa.sobre(client, otra, uno, 'anular', {'motivo': 'De otra empresa', 'version': 1}), 404, 'no_existe')
        assert len(aa.vigentes(demo, apertura)) == 1


# ---------------------------------------------------------------- validar y confirmar

class TestGanchos:

    def test_validar_solo_escribe_el_evento_del_vinculo_roto(self, web, demo, cuentas, propietario):
        cxc, numero = aa.cuenta_por_cobrar(demo, propietario, '0912345678', '2000.00')
        apertura, lineas = aa.borrador(demo, cuentas)
        aa.agregados(web, demo, apertura, lineas['clientes'], [{**aa.documento('2000.00', numero=numero), 'cxc_id': cxc.pk}])
        en(demo, lambda: CtasCollect.objects.filter(pk=cxc.pk).delete())

        def foto():
            with company_context(demo):
                return {'apertura': list(Apertura.objects.filter(pk=apertura.pk).values()),
                        'lineas': list(LineaApertura.objects.filter(apertura=apertura).order_by('id').values()),
                        'auxiliares': list(AuxiliarApertura.objects.filter(apertura=apertura).order_by('id').values()),
                        'historia': list(EventoApertura.objects.order_by('id').values_list('accion', flat=True)),
                        'auditoria': list(AuditLog.objects.filter(company=demo).order_by('id').values_list('id', flat=True))}
        antes = foto()
        validar(web, demo, apertura)
        despues = foto()
        assert despues['historia'] == antes['historia'] + ['vinculo_roto']
        assert {k: v for k, v in despues.items() if k != 'historia'} == {k: v for k, v in antes.items() if k != 'historia'}
        validar(web, demo, apertura)
        assert foto() == despues

    def test_la_confirmacion_anota_con_que_detalle_se_confirmo(self, web, demo, cuentas):
        apertura, lineas = aa.borrador(demo, cuentas)
        aa.agregados(web, demo, apertura, lineas['clientes'], dos_facturas())
        aa.enviar_a_revision(demo, apertura)
        ac.confirmar(demo, en(demo, lambda: Apertura.objects.get(pk=apertura.pk)))
        detalle = aa.eventos(demo, apertura, 'confirmada')[0].detalle
        assert detalle['auxiliares'] == {'vigentes': 2, 'lineas': 1, 'detallado': '3000.00', 'naturalezas': ['cliente']}
        assert lineas['clientes'].pk not in detalle['incompletos_aceptados']
        # sin auxiliares, la clave no aparece
        otra = helpers.crear_empresa('OTRA-DEMO')
        _, sin = ac.apertura_confirmada(otra, ac.plan_minimo(otra))
        assert 'auxiliares' not in aa.eventos(otra, sin, 'confirmada')[0].detalle


# ---------------------------------------------------------------- consultas

def consultas(funcion):
    with CaptureQueriesContext(connection) as capturadas:
        resultado = funcion()
    return len(capturadas), resultado


class TestConsultas:

    def test_lista_y_alta_sin_una_consulta_por_auxiliar(self, web, demo, cuentas, monkeypatch):
        filas = (('clientes', '100000.00', None), ('capital', None, '100000.00'))
        apertura, lineas = aa.borrador(demo, cuentas, filas)

        def documentos(desde, n):
            return [aa.documento('10.00', identificacion=f'09{i:08d}', numero=f'001-001-{i:09d}') for i in range(desde, desde + n)]
        n_poco, r = consultas(lambda: aa.agregar(web, demo, apertura, lineas['clientes'], documentos(1, 3)))
        assert r.status_code == 201, r.content
        n_mucho, r = consultas(lambda: aa.agregar(web, demo, apertura, lineas['clientes'], documentos(100, 300)))
        assert r.status_code == 201, r.content
        # SQLite parte cada inserción por su límite de variables por sentencia (999); PostgreSQL, por lotes de 1 000 filas.
        campos = len(AuxiliarApertura._meta.concrete_fields)
        tandas = 0 if connection.vendor == 'postgresql' else 300 * campos // 999 + 1
        assert n_mucho <= n_poco + tandas, (n_poco, n_mucho)
        n_lista_poco, _ = consultas(lambda: aa.lista(web, demo, apertura, por_pagina=3))
        n_lista, datos = consultas(lambda: aa.lista(web, demo, apertura, por_pagina=300))
        assert len(datos['auxiliares']) == 300 and n_lista == n_lista_poco, (n_lista_poco, n_lista)
