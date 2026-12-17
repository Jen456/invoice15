"""Inventario inicial de la apertura (paquete P2; bloque 2, Parte C regla 5 y aceptación 5 de C6-A §8): cómo se carga,
cómo se cruza con el kardex y con el stock, y qué sale si no cuadran, sin registrar nada dos veces.

- Validar (y enviar y confirmar, que revalidan): `kardex_difiere` (cantidad y valor iniciales frente al kardex al corte),
  `stock_no_concilia` (el stock de hoy frente a lo inicial más los movimientos desde el corte: una venta posterior no
  avisa; una compra registrada con fecha anterior al corte que el stock suma otra vez, sí, con sus tres cifras),
  `compra_anterior_al_corte` (una compra emitida hasta el corte y registrada después, lo normal: el kardex y el stock la
  cuentan después del corte y las otras dos no la ven), `un_solo_almacen` y `producto_no_inventariado`; con
  `reiniciar_kardex`, los bloqueos `saldo_inicial_posterior` (manual o de otra apertura, cada uno con su texto; una clave
  antigua que solo empieza por «apertura-» es manual) y `producto_no_inventariado`.
- Confirmar: con `solo_conciliar` nada en el kardex; con `reiniciar_kardex` un saldo inicial por producto (Σ almacenes) con
  fecha `contabilidad_desde` y clave reservada; repetir no añade; `Product.stock` no cambia en ningún modo.
- Después: los saldos de la apertura se anulan solo por su camino (`anular_del_kardex`) y se sabe cuándo otro saldo
  inicial los reemplazó (`saldos_sin_efecto`); 5 000 productos sin N+1; nada se lee ni se escribe en otra empresa.

Datos ficticios. Las pruebas con transacciones reales (el candado del libro frente a un saldo inicial manual, la seguridad
por filas) van en tests/test_zz_inventario_inicial_pg.py; el prefijo reservado del kardex, en tests/test_kardex.py."""
import json
import math
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.utils import timezone

from core.contabilidad import api, ganchos, inventario_inicial, lotes
from core.contabilidad import kardex as kx
from core.contabilidad import apertura as servicio
from core.contabilidad.models import (Apertura, AuxiliarApertura, EventoApertura, InicioContable, LineaApertura,
                                      MovimientoManual)
from core.pos import compras
from core.pos.models import Category, Product, Purchase
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER, AuditLog
from tests import ayuda_compras, helpers
from tests import ayudas_contables as ac
from tests import ayudas_inventario as ai
from tests.ayudas_ventas import factura_autorizada

pytestmark = pytest.mark.django_db
API = '/contabilidad/api/'
CORTE, DESDE = ai.CORTE, ai.DESDE
VENTA = date(2026, 2, 10)        # una venta posterior al corte (hoy es posterior: la entrega corre en noviembre de 2026)


def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


@pytest.fixture
def cuentas(empresa):
    return ac.plan_minimo(empresa)


@pytest.fixture
def producto(empresa):
    return ayuda_compras.crear_producto(empresa, 'INV1', stock=10)


@pytest.fixture
def otro(empresa):
    return ayuda_compras.crear_producto(empresa, 'INV2', stock=5)


@pytest.fixture
def cliente(empresa):
    return helpers.crear_cliente('cliente.inventario', empresa, '0912345678', '0990000001')


def stock(empresa, producto_):
    return en(empresa, lambda: Product.objects.get(pk=producto_.pk).stock)


def kardex_de(empresa, producto_, desde=date(2025, 1, 1)):
    return en(empresa, lambda: kx.kardex(Product.objects.get(pk=producto_.pk), desde, timezone.localdate()))


def vender(empresa, cliente_, producto_, cantidad, fecha=VENTA):
    return factura_autorizada(empresa, cliente_, ac.confirmador(empresa), producto_, cantidad=cantidad, fecha=fecha)


def comprar(empresa, producto_, cantidad, precio, fecha, registrada=None):
    """Una compra emitida el `fecha` y registrada (date_joined: el día en que el kardex y el stock la cuentan) el
    `registrada`, o el mismo día."""
    proveedor = ayuda_compras.crear_proveedor(empresa)
    datos = ayuda_compras.datos_compra(proveedor, fecha_emision=fecha.isoformat(),
                                       date_joined=(registrada or fecha).isoformat(), confirmar_plazo_ats='si')
    with company_context(empresa):
        return compras.crear_compra(empresa, ac.confirmador(empresa), datos,
                                    [ayuda_compras.linea_producto(producto_, cant=cantidad, price=precio)])


def evento_confirmada(empresa, apertura):
    return en(empresa, lambda: EventoApertura.objects.get(apertura_id=apertura.pk, accion='confirmada').detalle)


class TestCarga:

    def test_saldo_por_cantidad_por_costo_redondeado(self):
        assert inventario_inicial.saldo_inicial(10, '200') == Decimal('2000.00')
        assert inventario_inicial.saldo_inicial(5, '33.333333') == Decimal('166.67')   # 166.666665 → mitad hacia arriba
        assert inventario_inicial.saldo_inicial(3, Decimal('0.005')) == Decimal('0.02')

    def test_los_almacenes_de_un_producto_se_suman(self, empresa, cuentas, producto, otro):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [
            (producto, 6, '200', 'principal'), (producto, 4, '200', 'bodega norte'), (otro, 5, '33.333333')])
        productos = en(empresa, lambda: inventario_inicial.existencias(apertura))
        a, b = productos[producto.pk], productos[otro.pk]
        assert (a.cantidad, a.valor, [x['almacen'] for x in a.almacenes], a.existe, a.stock) == (
            10, Decimal('2000.00'), ['bodega norte', 'principal'], True, 10)
        assert (b.cantidad, b.valor, b.costo) == (5, Decimal('166.67'), Decimal('33.334000'))

    def test_el_mismo_producto_y_almacen_dos_veces_lo_rechaza_la_base(self, empresa, cuentas, producto):
        from django.db import IntegrityError, transaction
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        linea = ac.linea_de(empresa, apertura, cuentas['inventario'])
        with company_context(empresa), pytest.raises(IntegrityError), transaction.atomic():   # en PostgreSQL, por sentencia
            AuxiliarApertura.objects.create(
                apertura=apertura, linea=linea, cuenta=cuentas['inventario'], naturaleza='inventario', saldo_inicial=Decimal('200.00'),
                producto_id=producto.pk, producto_codigo=producto.code, producto_nombre=producto.name, cantidad=1,
                costo_unitario=Decimal('200'), creado_por_nombre='prueba')


class TestCruce:
    """Lo que validar (y enviar y confirmar) dicen del inventario inicial frente al kardex y al stock."""

    def test_sin_inventario_no_se_dice_nada(self, empresa, cuentas):
        apertura = ac.apertura_en_revision(empresa, [(cuentas['caja'], '100.00', None), (cuentas['capital'], None, '100.00')],
                                           inventario_modo='reiniciar_kardex')
        bloqueos, advertencias = ai.evaluar(empresa, apertura)
        assert not {'kardex_difiere', 'stock_no_concilia', 'un_solo_almacen', 'producto_no_inventariado',
                    'saldo_inicial_posterior'} & (set(bloqueos) | set(advertencias))

    def test_kardex_difiere_con_sus_cifras(self, empresa, cuentas, producto):
        ai.saldo_manual(empresa, producto, 8, '150', date(2025, 6, 30))   # el kardex al corte: 8 unidades por 1 200
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        _, advertencias = ai.evaluar(empresa, apertura)
        aviso = advertencias['kardex_difiere']
        assert aviso['texto'].startswith('1 producto(s) del inventario inicial no coinciden con el kardex al 31/12/2025.')
        assert aviso['productos'] == [{
            'producto': {'id': producto.pk, 'codigo': 'INV1', 'nombre': 'PRODUCTO INV1'},
            'apertura': {'cantidad': 10, 'valor': '2000.00'}, 'kardex': {'cantidad': 8, 'valor': '1200.00', 'conocido': True},
            'texto': 'INV1: la apertura trae 10 unidad(es) por 2000.00 y el kardex al corte 8 unidad(es) por 1200.00.'}]
        # Con el kardex igual al corte, nada; un saldo inicial posterior al corte no es el del corte
        ai.saldo_manual(empresa, producto, 10, '200', date(2025, 7, 1))
        assert 'kardex_difiere' not in ai.evaluar(empresa, apertura)[1]

    def test_kardex_sin_costo_conocido_tambien_difiere(self, empresa, cuentas, producto, cliente):
        vender(empresa, cliente, producto, 2, fecha=date(2025, 11, 3))   # salida sin entradas: costo desconocido
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        item = ai.evaluar(empresa, apertura)[1]['kardex_difiere']['productos'][0]
        assert item['kardex'] == {'cantidad': -2, 'valor': None, 'conocido': False}
        assert item['texto'].endswith('y el kardex al corte -2 unidad(es) por sin costo conocido.')

    def test_una_venta_posterior_al_corte_no_da_aviso_de_stock(self, empresa, cuentas, producto, cliente):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        vender(empresa, cliente, producto, 3)
        assert stock(empresa, producto) == 7
        assert 'stock_no_concilia' not in ai.evaluar(empresa, apertura)[1]

    def test_una_diferencia_real_da_las_tres_cifras(self, empresa, cuentas, producto, cliente):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        vender(empresa, cliente, producto, 3)
        en(empresa, lambda: Product.objects.filter(pk=producto.pk).update(stock=12))   # 5 unidades que nada explica
        aviso = ai.evaluar(empresa, apertura)[1]['stock_no_concilia']
        assert aviso['texto'] == ('El stock de hoy de 1 producto(s) no es el inventario inicial más los movimientos del kardex '
                                  'desde el 01/01/2026: revisa cada diferencia y, si es real, regístrala con un ajuste de '
                                  'stock. La apertura no cambia el stock.')
        item, = aviso['productos']
        assert {k: item[k] for k in ('inicial', 'movimientos_posteriores', 'esperado', 'stock', 'diferencia')} == {
            'inicial': 10, 'movimientos_posteriores': -3, 'esperado': 7, 'stock': 12, 'diferencia': 5}
        assert 'el stock difiere en 5 unidad(es) de lo esperado' in item['texto'] and 'ajuste de stock por 5' in item['texto']
        assert 'igual' not in item['texto']   # nunca «igualarlo al inicial»

    def test_una_compra_anterior_al_corte_registrada_otra_vez_se_ve(self, empresa, cuentas, producto):
        """El inventario inicial ya trae las 10 unidades; una compra anterior al corte que se registra después (p. ej.
        desde un XML histórico) las suma otra vez al stock: el kardex al corte cuadra, el stock no."""
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        en(empresa, lambda: Product.objects.filter(pk=producto.pk).update(stock=0))   # la empresa lleva el stock por el kardex
        comprar(empresa, producto, 10, '200.00', date(2025, 11, 20))
        assert stock(empresa, producto) == 10
        en(empresa, lambda: Product.objects.filter(pk=producto.pk).update(stock=20))  # y las 10 del inventario inicial
        _, advertencias = ai.evaluar(empresa, apertura)
        assert 'kardex_difiere' not in advertencias
        item, = advertencias['stock_no_concilia']['productos']
        assert (item['inicial'], item['movimientos_posteriores'], item['esperado'], item['stock']) == (10, 0, 10, 20)
        assert 'compra_anterior_al_corte' not in advertencias   # registrada antes del corte: la cuenta el kardex al corte

    @pytest.mark.parametrize('modo', ['solo_conciliar', 'reiniciar_kardex'])
    def test_una_compra_emitida_antes_del_corte_y_registrada_despues_avisa(self, empresa, cuentas, producto, modo):
        """Lo normal: la compra de diciembre se registra hoy (date_joined, por defecto hoy en /pos/purchase/add/ y en la
        incorporación de XML). El kardex y el stock la cuentan el día de su registro, después del corte: el esperado sube
        igual que el stock y ni `kardex_difiere` ni `stock_no_concilia` la ven. Si esa mercadería ya está en el inventario
        inicial, está contada dos veces: lo dice `compra_anterior_al_corte`, en los dos modos."""
        ai.saldo_manual(empresa, producto, 10, '200', date(2025, 6, 30))   # el kardex al corte coincide con la apertura
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo=modo)
        hoy = timezone.localdate()
        compra = comprar(empresa, producto, 10, '200.00', date(2025, 12, 20), registrada=hoy)
        numero = en(empresa, lambda: Purchase.objects.get(pk=compra.pk).numero_comprobante)
        assert stock(empresa, producto) == 20
        bloqueos, advertencias = ai.evaluar(empresa, apertura)
        assert not bloqueos and not {'kardex_difiere', 'stock_no_concilia'} & set(advertencias)   # lo que no la ve
        aviso = advertencias['compra_anterior_al_corte']
        reinicia = modo == 'reiniciar_kardex'
        assert aviso['texto'] == (
            '1 producto(s) del inventario inicial tienen compras emitidas hasta el 31/12/2025 y registradas desde el '
            '01/01/2026: el kardex y el stock las cuentan después del corte. Si esa mercadería ya está en el inventario '
            'inicial, está contada dos veces: corrige la compra o el inventario inicial antes de confirmar.'
            + (' Con «reiniciar el kardex», el kardex las sumará al saldo inicial de la apertura.' if reinicia else ''))
        compras_ = [{'id': compra.pk, 'numero': numero, 'fecha_emision': '2025-12-20', 'fecha_registro': hoy.isoformat(),
                     'cantidad': 10}]
        assert aviso['productos'] == [{
            'producto': {'id': producto.pk, 'codigo': 'INV1', 'nombre': 'PRODUCTO INV1'}, 'compras': compras_, 'cantidad': 10,
            'texto': f'INV1: la compra {numero} emitida el 20/12/2025 y registrada el {hoy:%d/%m/%Y} suma 10 unidad(es) '
                     'después del corte: si esa mercadería ya está en el inventario inicial, está contada dos veces.'
                     + (' El kardex la sumará al saldo inicial.' if reinicia else '')}]
        # Es un aviso: confirmar sigue; la conciliación de después (P3) trae las mismas compras
        apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada'
        cruce = en(empresa, lambda: inventario_inicial.conciliacion(apertura))[producto.pk]
        assert (cruce['compras_anteriores_al_corte'], cruce['diferencia']) == (compras_, 0)

    @pytest.mark.parametrize('emitida, registrada, avisa', [
        (DESDE, None, False),   # emitida después del corte: es una compra del período
        (CORTE, CORTE, False),  # registrada hasta el corte: la cuenta el kardex al corte (kardex_difiere)
        (CORTE, DESDE, True),   # los dos bordes
    ])
    def test_solo_las_emitidas_hasta_el_corte_y_registradas_despues(self, empresa, cuentas, producto, otro, emitida,
                                                                      registrada, avisa):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200'), (otro, 5, '10')])
        comprar(empresa, producto, 4, '200.00', emitida, registrada=registrada or timezone.localdate())
        comprar(empresa, otro, 3, '10.00', date(2026, 2, 1), registrada=timezone.localdate())   # del período: nunca avisa
        aviso = ai.evaluar(empresa, apertura)[1].get('compra_anterior_al_corte')
        assert ([p['producto']['codigo'] for p in aviso['productos']] if aviso else []) == (['INV1'] if avisa else [])
        cruce = en(empresa, lambda: inventario_inicial.conciliacion(apertura))
        assert ([c['cantidad'] for c in cruce[producto.pk]['compras_anteriores_al_corte']],
                cruce[otro.pk]['compras_anteriores_al_corte']) == ([4] if avisa else [], [])

    def test_varios_almacenes(self, empresa, cuentas, producto, otro):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [
            (producto, 6, '200', 'principal'), (producto, 4, '200', 'bodega norte'), (otro, 5, '10')])
        aviso = ai.evaluar(empresa, apertura)[1]['un_solo_almacen']
        assert aviso['texto'].startswith('La aplicación lleva un solo stock por producto: 1 producto(s) del inventario inicial')
        assert aviso['productos'] == [{'producto': {'id': producto.pk, 'codigo': 'INV1', 'nombre': 'PRODUCTO INV1'},
                                       'almacenes': [{'almacen': 'bodega norte', 'cantidad': 4},
                                                     {'almacen': 'principal', 'cantidad': 6}], 'cantidad': 10}]
        # el stock (10 y 5) se compara con la suma de los almacenes: cuadra
        assert 'stock_no_concilia' not in ai.evaluar(empresa, apertura)[1]

    @pytest.mark.parametrize('modo', ['solo_conciliar', 'reiniciar_kardex'])
    def test_producto_que_ya_no_es_inventariado_o_es_de_otra_empresa(self, empresa, empresa_b, cuentas, producto, modo):
        ajeno = ayuda_compras.crear_producto(empresa_b, 'AJENO', stock=3)
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200'), (ajeno, 1, '5')], modo=modo)
        en(empresa, lambda: Product.objects.filter(pk=producto.pk).update(inventoried=False))
        bloqueos, advertencias = ai.evaluar(empresa, apertura)
        ids = sorted([producto.pk, ajeno.pk])
        if modo == 'reiniciar_kardex':
            assert bloqueos['producto_no_inventariado']['productos'] == ids
            assert 'producto_no_inventariado' not in advertencias
        else:
            assert 'producto_no_inventariado' not in bloqueos
            assert sorted(p['id'] for p in advertencias['producto_no_inventariado']['productos']) == ids
        # ninguno se compara: ni con el kardex ni con el stock (el ajeno, ni se ve)
        assert 'kardex_difiere' not in advertencias and 'stock_no_concilia' not in advertencias


class TestSaldoInicialPosterior:

    def test_bloquea_validar_y_confirmar_con_reiniciar_kardex(self, client, empresa, cuentas, producto):
        manual = ai.saldo_manual(empresa, producto, 7, '150', date(2026, 3, 1))
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        bloqueos, _ = ai.evaluar(empresa, apertura)
        assert bloqueos['saldo_inicial_posterior'] == {
            'codigo': 'saldo_inicial_posterior', 'productos': [producto.pk], 'movimientos': [manual.pk],
            'de_otra_apertura': [],
            'texto': '1 producto(s) del inventario inicial tienen en el kardex un saldo inicial registrado a mano desde el '
                     '01/01/2026: el kardex cuenta desde el último, así que el de la apertura no tendría efecto. Anúlalo en '
                     'el kardex o elige «solo conciliar».'}
        # por la ruta: 409 con el código, la lista completa y nada escrito
        ac.subir_respaldo(empresa, apertura)
        usuario = helpers.crear_usuario(f'inventario.{empresa.pk}', empresa, ROLE_OWNER)
        helpers.iniciar_sesion(client, usuario, empresa=empresa)
        apertura = en(empresa, lambda: Apertura.objects.get(pk=apertura.pk))
        respuesta = client.post(f'{API}apertura/{apertura.pk}/confirmar/?empresa={empresa.pk}', json.dumps({
            'empresa': empresa.pk, 'version': apertura.version, 'clave': ac.clave('confirmar'), 'revisado': True, 'nota': '',
            'incompletos_aceptados': []}), content_type='application/json')
        cuerpo = respuesta.json()
        assert (respuesta.status_code, cuerpo['codigo'], cuerpo['productos']) == (409, 'saldo_inicial_posterior', [producto.pk])
        assert en(empresa, lambda: (Apertura.objects.get(pk=apertura.pk).estado, MovimientoManual.objects.count())) == (
            'en_revision', 1)
        # anulado el saldo manual, confirma
        en(empresa, lambda: MovimientoManual.objects.filter(pk=manual.pk).update(
            anulado_en=timezone.now(), motivo_anulacion='Era el conteo del inventario inicial'))
        apertura, repetido = ac.confirmar(empresa, apertura)
        assert (apertura.estado, repetido, len(ai.movimientos(empresa, apertura))) == ('confirmada', False, 1)

    @pytest.mark.parametrize('fecha, bloquea', [(DESDE, True), (CORTE, False)])
    def test_desde_contabilidad_desde_incluido(self, empresa, cuentas, producto, fecha, bloquea):
        ai.saldo_manual(empresa, producto, 7, '150', fecha)
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        assert ('saldo_inicial_posterior' in ai.evaluar(empresa, apertura)[0]) is bloquea

    def test_con_solo_conciliar_no_bloquea(self, empresa, cuentas, producto):
        ai.saldo_manual(empresa, producto, 7, '150', date(2026, 3, 1))
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        assert 'saldo_inicial_posterior' not in ai.evaluar(empresa, apertura)[0]

    def test_otras_salidas_y_entradas_manuales_no_bloquean(self, empresa, cuentas, producto):
        ai.saldo_manual(empresa, producto, 2, None, date(2026, 3, 1), tipo='salida')
        ai.saldo_manual(empresa, producto, 2, '10', date(2026, 3, 2), tipo='entrada')
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        assert 'saldo_inicial_posterior' not in ai.evaluar(empresa, apertura)[0]

    def test_los_saldos_de_la_apertura_sustituida_no_cuentan(self, empresa, cuentas, producto):
        """En una sustituta, los saldos iniciales que creó la apertura que sustituye los anula el flujo de la apertura
        (Parte E): no son un saldo «manual» posterior."""
        vigente, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        vigente, _ = ac.confirmar(empresa, vigente)
        assert len(ai.movimientos(empresa, vigente)) == 1
        sustituta = ac.apertura_directa(empresa, sustituye=vigente, inventario_modo='reiniciar_kardex')
        with company_context(empresa):
            linea = LineaApertura.objects.create(apertura=sustituta, orden=1, cuenta=cuentas['inventario'],
                                                 debe=Decimal('1800.00'), haber=Decimal('0'), detalle='inventario')
        ac.auxiliar_de_inventario(empresa, linea, producto, 9, '200')
        assert 'saldo_inicial_posterior' not in ai.evaluar(empresa, sustituta)[0]
        ai.saldo_manual(empresa, producto, 7, '150', date(2026, 3, 1))    # uno manual, sí
        assert ai.evaluar(empresa, sustituta)[0]['saldo_inicial_posterior']['productos'] == [producto.pk]

    def test_una_clave_antigua_con_el_prefijo_es_un_saldo_manual(self, client, empresa, cuentas, producto):
        """Antes de reservar el prefijo la API aceptaba claves como «apertura-conteo-marzo»: ese saldo es manual. El
        bloqueo dice «anúlalo en el kardex», el kardex lo anula y entonces se confirma."""
        manual = ai.saldo_manual(empresa, producto, 7, '150', date(2026, 3, 1), clave='apertura-conteo-marzo')
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        bloqueo = ai.evaluar(empresa, apertura)[0]['saldo_inicial_posterior']
        assert (bloqueo['movimientos'], bloqueo['de_otra_apertura']) == ([manual.pk], [])
        assert bloqueo['texto'].endswith('Anúlalo en el kardex o elige «solo conciliar».')
        helpers.iniciar_sesion(client, ac.confirmador(empresa), empresa=empresa)
        respuesta = client.post(f'/contabilidad/api/kardex/movimientos/{manual.pk}/anular/',
                                {'motivo': 'Era el conteo del inventario inicial'})
        assert respuesta.status_code == 200, respuesta.content
        assert 'saldo_inicial_posterior' not in ai.evaluar(empresa, apertura)[0]
        apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada' and len(ai.movimientos(empresa, apertura)) == 1

    def test_un_saldo_de_otra_apertura_tiene_su_propio_texto(self, empresa, cuentas, producto):
        """Un saldo inicial vigente que registró otra apertura (ni esta ni la que sustituye) no se anula desde el kardex:
        el bloqueo lo separa (`de_otra_apertura`) y no dice «anúlalo en el kardex»."""
        otra, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        otra, _ = ac.confirmar(empresa, otra)
        suyo, = ai.movimientos(empresa, otra)
        nueva = ac.apertura_directa(empresa, inventario_modo='reiniciar_kardex')
        with company_context(empresa):
            linea = LineaApertura.objects.create(apertura=nueva, orden=1, cuenta=cuentas['inventario'],
                                                 debe=Decimal('1800.00'), haber=Decimal('0'), detalle='inventario')
        ac.auxiliar_de_inventario(empresa, linea, producto, 9, '200')
        bloqueo = ai.evaluar(empresa, nueva)[0]['saldo_inicial_posterior']
        assert bloqueo == {
            'codigo': 'saldo_inicial_posterior', 'productos': [producto.pk], 'movimientos': [suyo.pk],
            'de_otra_apertura': [suyo.pk],
            'texto': '1 producto(s) del inventario inicial tienen en el kardex un saldo inicial de otra apertura contable '
                     'desde el 01/01/2026: el kardex cuenta desde el último, así que el de esta no tendría efecto. Ese '
                     'saldo no se anula desde el kardex, sino reversando o sustituyendo la apertura que lo registró; o '
                     'elige «solo conciliar».'}
        manual = ai.saldo_manual(empresa, producto, 7, '150', date(2026, 3, 1))   # y uno manual: los dos textos
        bloqueo = ai.evaluar(empresa, nueva)[0]['saldo_inicial_posterior']
        assert (bloqueo['movimientos'], bloqueo['de_otra_apertura']) == (sorted([suyo.pk, manual.pk]), [suyo.pk])
        assert bloqueo['texto'].startswith('1 producto(s) del inventario inicial tienen en el kardex un saldo inicial '
                                           'registrado a mano') and 'de otra apertura contable' in bloqueo['texto']


class TestConfirmar:

    def test_solo_conciliar_no_escribe_en_el_kardex(self, empresa, cuentas, producto, cliente):
        vender(empresa, cliente, producto, 3)
        antes = kardex_de(empresa, producto)
        apertura, auxiliares = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada'
        assert kardex_de(empresa, producto) == antes and stock(empresa, producto) == 7
        assert ai.movimientos(empresa) == []
        assert en(empresa, lambda: AuxiliarApertura.objects.get(pk=auxiliares[0].pk).movimiento_kardex_id) is None
        assert evento_confirmada(empresa, apertura)['kardex'] == {'modo': 'solo_conciliar', 'productos': 1, 'movimientos': 0}

    def test_reiniciar_kardex_un_saldo_inicial_por_producto(self, empresa, cuentas, producto, otro, cliente):
        """Aceptación 5: 6 + 4 unidades a 200 en dos almacenes concilian con 2 000 y dan **un** saldo inicial de 10 con
        fecha 01/01/2026; el kardex da la cantidad y el costo; el stock no cambia; una venta posterior sigue en el kardex."""
        apertura, auxiliares = ai.apertura_con_inventario(empresa, cuentas, [
            (producto, 6, '200', 'principal'), (producto, 4, '200', 'bodega norte'), (otro, 5, '33.333333')],
            modo='reiniciar_kardex')
        usuario = ac.confirmador(empresa)
        apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada' and apertura.total_debe == Decimal('2166.67')
        creados = ai.movimientos(empresa, apertura)
        assert [(m.producto_id, m.clave, m.tipo, m.fecha, m.cantidad, m.costo_unitario, m.creado_por_id) for m in creados] == [
            (producto.pk, f'apertura-{apertura.pk}-{producto.pk}', 'saldo_inicial', DESDE, 10, Decimal('200.000000'), usuario.pk),
            (otro.pk, f'apertura-{apertura.pk}-{otro.pk}', 'saldo_inicial', DESDE, 5, Decimal('33.334000'), usuario.pk)]
        assert creados[0].documento == 'Apertura contable al 31/12/2025'
        assert creados[0].nota == f'Saldo inicial de la apertura contable {apertura.pk} (almacenes: bodega norte, principal).'
        enlazados = en(empresa, lambda: dict(AuxiliarApertura.objects.filter(apertura=apertura).values_list('id', 'movimiento_kardex_id')))
        assert enlazados == {auxiliares[0].pk: creados[0].pk, auxiliares[1].pk: creados[0].pk, auxiliares[2].pk: creados[1].pk}
        assert (stock(empresa, producto), stock(empresa, otro)) == (10, 5)
        k = kardex_de(empresa, producto, desde=DESDE)
        inicial = k['movimientos'][0]
        assert (inicial['tipo'], inicial['fecha'], inicial['saldo_cantidad'], inicial['saldo_valor']) == (
            'saldo_inicial', DESDE, 10, Decimal('2000.00'))
        assert kardex_de(empresa, otro, desde=DESDE)['saldo_final']['valor'] == Decimal('166.67')
        detalle = evento_confirmada(empresa, apertura)['kardex']
        assert detalle == {'modo': 'reiniciar_kardex', 'fecha': '2026-01-01', 'productos': 2, 'movimientos': 2, 'unidades': 15,
                           'valor': '2166.67', 'clave': f'apertura-{apertura.pk}-'}
        auditorias = list(AuditLog.objects.filter(company=empresa, action='kardex_movimiento').values_list('detail', flat=True))
        assert auditorias == [{'origen': 'apertura', 'apertura': apertura.pk, 'tipo': 'saldo_inicial', 'fecha': '2026-01-01',
                               'movimientos': 2, 'productos': 2, 'cantidad': 15}]
        # Operación posterior: una venta de 3 sale del saldo inicial y el kardex cuadra con el stock
        vender(empresa, cliente, producto, 3)
        final = kardex_de(empresa, producto, desde=DESDE)
        assert (final['saldo_final']['cantidad'], final['saldo_final']['valor'], final['diferencia_stock']) == (
            7, Decimal('1400.00'), 0)

    def test_confirmar_otra_vez_no_crea_otro(self, empresa, cuentas, producto):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        ac.subir_respaldo(empresa, apertura)
        clave = ac.clave('confirmar')
        confirmada, repetido = ac.confirmar(empresa, apertura, clave_confirmacion=clave)
        assert repetido is False
        otra_vez, repetido = ac.confirmar(empresa, apertura, clave_confirmacion=clave)   # doble clic: la misma clave
        assert repetido is True and otra_vez.pk == confirmada.pk
        with pytest.raises(api.ErrorApi) as rechazo:   # otro envío: ya está confirmada
            ac.confirmar(empresa, apertura)
        assert rechazo.value.codigo == 'apertura_confirmada'
        primeros = ai.movimientos(empresa)
        assert len(primeros) == 1
        # el gancho otra vez (idempotente por la clave y por movimiento_kardex): no añade
        with company_context(empresa):
            paso = ganchos.Confirmando(request=ac.peticion(ac.confirmador(empresa), empresa), inicio=InicioContable.objects.get(),
                                       apertura=Apertura.objects.get(pk=apertura.pk), sustituida=None, evaluacion=None)
            inventario_inicial.al_confirmar(paso)
        assert ai.movimientos(empresa) == primeros and paso.detalle['kardex']['movimientos'] == 0
        assert AuditLog.objects.filter(company=empresa, action='kardex_movimiento').count() == 1

    def test_una_clave_reservada_ocupada_por_otro_movimiento_no_se_toma_por_buena(self, empresa, cuentas, producto, otro):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        # un movimiento anterior al prefijo reservado con la clave que tocaría, de otro producto
        ai.saldo_manual(empresa, otro, 1, '1', date(2025, 1, 2), clave=f'apertura-{apertura.pk}-{producto.pk}')
        with pytest.raises(api.ErrorApi) as rechazo:
            ac.confirmar(empresa, apertura)
        assert (rechazo.value.codigo, rechazo.value.estado, rechazo.value.extra) == ('kardex_clave_ocupada', 409,
                                                                                    {'productos': [producto.pk]})
        assert en(empresa, lambda: (Apertura.objects.get(pk=apertura.pk).estado, MovimientoManual.objects.count())) == (
            'en_revision', 1)

    def test_no_exige_registrar_movimientos_del_kardex(self, empresa, cuentas, producto):
        """Los saldos iniciales son parte de confirmar (change_confirmacion_apertura), no un registro del kardex."""
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        Group.objects.get(name=ROLE_OWNER).permissions.remove(Permission.objects.get(codename='add_movimientomanual'))
        apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada' and len(ai.movimientos(empresa, apertura)) == 1

    def test_sin_respaldo_no_queda_ningun_movimiento(self, empresa, cuentas, producto):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')], modo='reiniciar_kardex')
        with pytest.raises(api.ErrorApi) as rechazo:
            ac.confirmar(empresa, apertura, respaldo=False)
        assert rechazo.value.errores and 'excepcion_respaldo' in rechazo.value.errores
        assert ai.movimientos(empresa) == []

    def test_un_producto_de_otra_empresa_no_entra_aunque_evaluar_no_lo_viera(self, empresa, empresa_b, cuentas, producto,
                                                                             monkeypatch):
        ajeno = ayuda_compras.crear_producto(empresa_b, 'AJENO', stock=3)
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200'), (ajeno, 1, '5')],
                                                 modo='reiniciar_kardex')
        monkeypatch.setattr(inventario_inicial, 'evaluar', lambda ev: None)   # sin el bloqueo de validar
        with pytest.raises(api.ErrorApi) as rechazo:
            ac.confirmar(empresa, apertura)
        assert (rechazo.value.codigo, rechazo.value.extra) == ('producto_no_inventariado', {'productos': [ajeno.pk]})
        assert ai.movimientos(empresa) == [] and en(empresa_b, lambda: MovimientoManual.objects.count()) == 0


class TestDespuesDeConfirmar:

    def confirmada(self, empresa, cuentas, existencias):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, existencias, modo='reiniciar_kardex')
        return ac.confirmar(empresa, apertura)[0]

    def test_anular_del_kardex_es_el_unico_camino(self, empresa, cuentas, producto, otro):
        apertura = self.confirmada(empresa, cuentas, [(producto, 10, '200'), (otro, 5, '10')])
        # un movimiento antiguo cuya clave solo empieza como las de esta apertura no es de ella: no se anula con ella
        antiguo = ai.saldo_manual(empresa, producto, 1, '1', CORTE, tipo='entrada', clave=f'apertura-{apertura.pk}-conteo')
        with company_context(empresa):
            anulados = inventario_inicial.anular_del_kardex(ac.peticion(ac.confirmador(empresa), empresa), apertura,
                                                            'Apertura reversada (prueba)')
            otra_vez = inventario_inicial.anular_del_kardex(ac.peticion(ac.confirmador(empresa), empresa), apertura, 'Otra')
        assert sorted(anulados) == sorted(m.pk for m in ai.movimientos(empresa, apertura)) and otra_vez == []
        assert len(anulados) == 2 and antiguo.pk not in anulados
        assert en(empresa, lambda: MovimientoManual.objects.get(pk=antiguo.pk).anulado_en) is None
        assert all(m.anulado_en is not None and m.motivo_anulacion == 'Apertura reversada (prueba)'
                   for m in ai.movimientos(empresa, apertura))
        assert kardex_de(empresa, producto, desde=DESDE)['movimientos'] == []   # el kardex ya no los cuenta
        assert stock(empresa, producto) == 10
        assert list(AuditLog.objects.filter(company=empresa, action='kardex_movimiento_anulado').values_list('detail', flat=True)) == [
            {'origen': 'apertura', 'apertura': apertura.pk, 'movimientos': 2, 'motivo': 'Apertura reversada (prueba)'}]

    def test_saldos_sin_efecto(self, empresa, cuentas, producto, otro):
        apertura = self.confirmada(empresa, cuentas, [(producto, 10, '200'), (otro, 5, '10')])
        sin_efecto = lambda: en(empresa, lambda: inventario_inicial.saldos_sin_efecto(apertura))  # noqa: E731
        assert sin_efecto() == {'anulados': [], 'reemplazados': [], 'desfasados': []}
        ai.saldo_manual(empresa, producto, 3, '100', DESDE)   # el mismo día, registrado después: el kardex usa este
        ai.saldo_manual(empresa, otro, 3, '100', CORTE)        # anterior: no lo reemplaza
        assert sin_efecto() == {'anulados': [], 'reemplazados': [producto.pk], 'desfasados': []}
        # una clave antigua que solo empieza como las de esta apertura es un saldo manual más: también lo reemplaza
        ai.saldo_manual(empresa, otro, 3, '100', date(2026, 1, 2), clave=f'apertura-{apertura.pk}-conteo')
        assert sin_efecto() == {'anulados': [], 'reemplazados': sorted([producto.pk, otro.pk]), 'desfasados': []}
        with company_context(empresa):
            inventario_inicial.anular_del_kardex(ac.peticion(ac.confirmador(empresa), empresa), apertura, 'Prueba')
        assert sin_efecto() == {'anulados': sorted([producto.pk, otro.pk]), 'reemplazados': [], 'desfasados': []}

    def test_el_detalle_cambiado_despues_de_confirmar_queda_desfasado(self, empresa, cuentas, producto, otro):
        """Agregar o anular un auxiliar después de confirmar no toca el kardex (Parte C, regla 1): se sabe qué saldo
        inicial de la apertura ya no dice lo que dice el detalle."""
        apertura = self.confirmada(empresa, cuentas, [(producto, 6, '200'), (otro, 5, '10')])
        tercero = ayuda_compras.crear_producto(empresa, 'INV3', stock=2)
        linea = ac.linea_de(empresa, apertura, cuentas['inventario'])
        antes = [(m.pk, m.cantidad) for m in ai.movimientos(empresa, apertura)]
        ac.auxiliar_de_inventario(empresa, linea, producto, 4, '200', almacen='bodega norte')   # otro almacén
        ac.auxiliar_de_inventario(empresa, linea, tercero, 2, '50')                             # otro producto
        with company_context(empresa):
            AuxiliarApertura.objects.filter(apertura=apertura, producto_id=otro.pk).update(
                estado='anulado', anulado_en=timezone.now(), anulado_por_nombre='prueba', motivo_anulacion='No estaba')
            desfase = inventario_inicial.saldos_sin_efecto(apertura)
        assert desfase == {'anulados': [], 'reemplazados': [], 'desfasados': sorted([producto.pk, otro.pk, tercero.pk])}
        assert [(m.pk, m.cantidad) for m in ai.movimientos(empresa, apertura)] == antes   # el kardex no cambió

    def test_sin_reiniciar_el_kardex_no_hay_saldos_que_vigilar(self, empresa, cuentas, producto):
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, '200')])
        apertura, _ = ac.confirmar(empresa, apertura)
        assert en(empresa, lambda: inventario_inicial.saldos_sin_efecto(apertura)) == {
            'anulados': [], 'reemplazados': [], 'desfasados': []}

    def test_conciliacion_despues_de_confirmar(self, empresa, cuentas, producto, cliente):
        apertura = self.confirmada(empresa, cuentas, [(producto, 10, '200')])
        vender(empresa, cliente, producto, 4)
        cruce = en(empresa, lambda: inventario_inicial.conciliacion(apertura))
        assert cruce[producto.pk] == {'kardex': {'cantidad': 0, 'valor': Decimal('0.00'), 'conocido': True}, 'inicial': 10,
                                      'movimientos_posteriores': -4, 'esperado': 6, 'stock': 6, 'diferencia': 0,
                                      'compras_anteriores_al_corte': []}


class TestRendimiento:

    def test_cinco_mil_productos_sin_consultas_por_producto(self, empresa, cuentas, django_assert_max_num_queries):
        n = 5000
        with company_context(empresa):
            categoria, _ = Category.objects.get_or_create(name='CATEGORÍA DE INVENTARIO')
            Product.objects.bulk_create([Product(company_id=empresa.pk, name=f'PRODUCTO {i}', code=f'M{i:05d}', category=categoria,
                                                 stock=1, inventoried=True) for i in range(n)])
            productos = list(Product.objects.filter(code__startswith='M').order_by('id'))
        apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [], modo='reiniciar_kardex', linea_inventario=f'{n}.00')
        linea = ac.linea_de(empresa, apertura, cuentas['inventario'])
        with company_context(empresa):
            AuxiliarApertura.objects.bulk_create([AuxiliarApertura(
                company_id=empresa.pk, apertura=apertura, linea=linea, cuenta=cuentas['inventario'], naturaleza='inventario',
                saldo_inicial=Decimal('1.00'), producto_id=p.pk, producto_codigo=p.code, producto_nombre=p.name, cantidad=1,
                costo_unitario=Decimal('1'), creado_por_nombre='prueba') for p in productos])
        with company_context(empresa):
            inicio = InicioContable.objects.get()
            # por cada 1 000 productos, un kardex.cargar (7) y una lectura de las compras anteriores al corte (54 en SQLite)
            with django_assert_max_num_queries(60):
                evaluacion = servicio.evaluar(apertura, inicio)
        assert evaluacion.valida, evaluacion.bloqueos
        ac.subir_respaldo(empresa, apertura)
        # Confirmar entero: unas 50 sin inventario, la validación otra vez (unas 40) y el gancho: 5 lecturas y la auditoría
        # más los INSERT por lotes (lotes.TAMANO_LOTE filas; SQLite parte cada lote por su tope de parámetros: unos 71).
        campos = [f for f in MovimientoManual._meta.concrete_fields if not f.primary_key]
        por_insert = min(lotes.TAMANO_LOTE, connection.ops.bulk_batch_size(campos, productos) or lotes.TAMANO_LOTE)
        with django_assert_max_num_queries(110 + math.ceil(n / por_insert)):
            apertura, _ = ac.confirmar(empresa, apertura)
        assert apertura.estado == 'confirmada'
        assert en(empresa, lambda: (MovimientoManual.objects.filter(clave__startswith=f'apertura-{apertura.pk}-').count(),
                                    AuxiliarApertura.objects.filter(apertura=apertura, movimiento_kardex__isnull=True).count())) == (n, 0)
