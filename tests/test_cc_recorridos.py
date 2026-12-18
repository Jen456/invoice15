"""Cierre comercial · los siete recorridos entre módulos, de extremo a extremo y por las mismas entradas de la aplicación
(vistas con el cliente de pruebas o los servicios que esas vistas llaman), con datos ficticios y el SRI simulado.

En cada recorrido se comprueba: (a) el paso siguiente reutiliza los datos del anterior sin volver a digitarlos; (b) cada
hecho económico queda registrado una sola vez aunque se repita la acción (doble clic, reintento, doble confirmación);
(c) la trazabilidad en los dos sentidos; (d) que saldos y existencias cuadran; (e) que nada aparece en otra empresa.

Tramos contables: el motor de asientos por comprobante sigue apagado a la espera de la matriz del contador (decisión D7,
`capacidades.funcion_de('asientos')`); el tramo «→ Contabilidad» comprueba lo que existe de verdad (saldo operativo que
leen la apertura y la conciliación contable, kardex valorizado y costo de las salidas) y que no nace ningún asiento.
Bitácora: entregas/facturaporaqui/cierre-comercial/recorridos.md."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.test import Client as ClienteWeb
from django.utils import timezone

from core.cobros.models import RespaldoCobro
from core.comprobantes.models import Retencion
from core.configuracion import servicios as cfg
from core.contabilidad import capacidades, kardex, saldos_operativos
from core.contabilidad.models import Asiento
from core.importacion import servicios as sv_importacion, sri_autorizacion
from core.importacion.models import DocumentoImportado
from core.pos import compras, cxc, emision
from core.pos.models import (CreditNote, CreditNoteDetail, CtasCollect, DebtsPay, PaymentsCtaCollect, PaymentsDebtsPay, Product,
                             Purchase, Sale, SaleDetail)
from core.proformas.models import Proforma
from core.suscripciones import payphone, servicios as sv_suscripciones
from core.suscripciones.models import Payment, SubscriptionPeriod
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER, AuditLog
from core.tributario import ats, formularios, libros, revision
from tests import ayuda_compras as ayuda, fabricas_recibidos as recibidos, helpers
from tests.ayudas_proformas import crear_proforma, datos_ejemplo, productos_por_tarifa
from tests.test_emision_sri import comprador, dueno, empresa, p12, sri, web  # noqa: F401 (empresa firmada en producción)
from tests.test_importacion_xml_pdf import SRISimulado
from tests.test_proformas_conversion import a_credito, emitir as emitir_proforma, manual, secuencia
from tests.test_retenciones import codigos, emitir as emitir_retencion, formulario as formulario_retencion  # noqa: F401
from tests.test_suscripciones import dueno_gratuita, gratuita, payphone_configurado, respuesta_confirm  # noqa: F401

pytestmark = pytest.mark.django_db
HOY = timezone.localdate()
INICIO = HOY.replace(day=1)
VENTAS = '/pos/sale/admin/'


def en(empresa, funcion):  # noqa: F811
    with company_context(empresa):
        return funcion()


def sesion_de(empresa, nombre):  # noqa: F811
    """Navegador aparte con el propietario de `empresa` (para comprobar el aislamiento por las mismas vistas)."""
    navegador = ClienteWeb()
    helpers.iniciar_sesion(navegador, helpers.crear_usuario(nombre, empresa, ROLE_OWNER), empresa=empresa)
    return navegador


def sin_asientos(empresa):  # noqa: F811
    """Tramo contable: el hecho no genera asientos (motor por comprobante pendiente de la matriz del contador, D7)."""
    asientos = capacidades.funcion_de('asientos')
    assert asientos.construccion == 'pendiente' and 'matriz de asientos' in asientos.decision
    assert en(empresa, Asiento.objects.count) == 0


def compra_de_mercaderia(empresa, usuario, producto, cantidad, costo, **cambios):  # noqa: F811
    proveedor = ayuda.crear_proveedor(empresa)
    with company_context(empresa):
        return compras.crear_compra(empresa, usuario, ayuda.datos_compra(proveedor, **cambios),
                                    [ayuda.linea_producto(producto, cant=cantidad, price=costo)])


def vender_lineas(web, cliente, lineas, credito=False, **extra):  # noqa: F811
    """POST «Emitir factura» de la pantalla de venta con [(producto, cantidad)] al precio del catálogo (11,50 con IVA).
    `extra`: más campos del formulario (p. ej. clave_envio)."""
    datos = {'action': 'add', 'receipt': '01', 'client': cliente.pk, 'payment_type': 'efectivo', 'time_limit': '0',
             'date_joined': HOY.isoformat(), 'payment_method': '01', 'additional_info': '[]',
             'products': json.dumps([{'id': p.pk, 'cant': c, 'precio_con_iva': '11.50', 'dscto': 0} for p, c in lineas])}
    if credito:
        datos.update(payment_type='credito', end_credit=(HOY + timedelta(days=30)).isoformat())
    datos.update(extra)
    return web.post(f'{VENTAS}add/', datos).json()


def acreditar(web, venta, cantidades, **extra):  # noqa: F811
    """POST «Nota de crédito» de la pantalla con {detalle de la venta: cantidad}; `extra`: más campos (clave_envio)."""
    productos = [{'id': detalle, 'quantity': cantidad} for detalle, cantidad in cantidades.items()]
    return web.post('/pos/credit/note/admin/add/', {'action': 'add', 'sale': venta.pk, 'motive': 'Devolución ficticia',
                                                     'products': json.dumps(productos), **extra}).json()


def stock(empresa, producto):  # noqa: F811
    return en(empresa, lambda: Product.objects.get(pk=producto.pk).stock)


def kardex_de(empresa, producto):  # noqa: F811
    return en(empresa, lambda: kardex.kardex(Product.objects.get(pk=producto.pk), INICIO, HOY))


# ---------------------------------------------------------------- 1. cotización → factura → cobro → contabilidad

def test_cotizacion_factura_cobro_contabilidad(web, empresa, dueno, comprador, sri, empresa_b):  # noqa: F811
    productos = productos_por_tarifa(empresa)
    cotizacion = crear_proforma(empresa, dueno, datos_ejemplo(productos, cliente=comprador), estado='aceptada')
    cotizado = en(empresa, lambda: list(cotizacion.detalles.order_by('id').values_list('product_id', 'cant', 'dscto')))
    existencias = en(empresa, lambda: dict(Product.objects.values_list('pk', 'stock')))

    sri.respuestas_autorizacion = ['AUTORIZADO']
    respuesta = emitir_proforma(web, cotizacion, comprador, **a_credito())        # líneas tomadas de la precarga
    assert 'error' not in respuesta, respuesta
    venta = en(empresa, lambda: Sale.objects.get())
    assert venta.status == 'authorized' and secuencia(empresa) == 271
    # (a) la factura lleva el cliente y las líneas de la cotización sin volver a escribirlos
    assert venta.client_id == cotizacion.cliente_id == comprador.pk
    assert en(empresa, lambda: list(SaleDetail.objects.filter(sale=venta).order_by('id')
                                     .values_list('product_id', 'cant', 'dscto'))) == cotizado
    # (b) «Emitir» otra vez sobre la misma cotización: ni otra factura, ni número, ni stock, ni cuenta por cobrar
    repetida = emitir_proforma(web, cotizacion, comprador, datos=manual(productos), **a_credito())
    assert 'error' in repetida
    assert (en(empresa, Sale.objects.count), en(empresa, CtasCollect.objects.count), secuencia(empresa)) == (1, 1, 271)
    assert en(empresa, lambda: dict(Product.objects.values_list('pk', 'stock'))) == {
        pk: antes - dict((p, c) for p, c, _ in cotizado).get(pk, 0) for pk, antes in existencias.items()}

    cuenta = en(empresa, lambda: CtasCollect.objects.get(sale=venta))
    assert cuenta.debt == venta.total == Decimal('75.24')
    # Cobro por «Cuentas por cobrar» con su respaldo; el doble envío lleva la misma clave del formulario
    cobro = {'action': 'add', 'ctas_collect': cuenta.pk, 'date_joined': HOY.isoformat(), 'valor': '20.00',
             'medio_pago': 'transferencia', 'referencia': 'TRX-REC-1', 'description': 'Abono del recorrido',
             'clave': 'recorrido-cobro-0001'}
    assert web.post('/pos/ctas/collect/add/', cobro).json() == {}
    assert web.post('/pos/ctas/collect/add/', cobro).json() == {}
    [abono] = en(empresa, lambda: list(PaymentsCtaCollect.objects.filter(ctas_collect=cuenta)))
    [respaldo] = en(empresa, lambda: list(RespaldoCobro.objects.filter(sale=venta)))
    assert (abono.tipo, abono.valor, respaldo.abono_id, respaldo.importe) == ('cobro', Decimal('20.00'), abono.pk, Decimal('20.00'))
    # (d) saldo = total − abonos, igual en la cuenta y en el saldo operativo que lee la contabilidad
    cuenta = en(empresa, lambda: CtasCollect.objects.get(pk=cuenta.pk))
    assert cuenta.saldo == Decimal('55.24') == en(empresa, lambda: saldos_operativos.cxc_a_fecha([cuenta.pk], HOY))[cuenta.pk]
    # (c) del cobro a la cotización y de la cotización a la factura
    origen = en(empresa, lambda: PaymentsCtaCollect.objects.select_related('ctas_collect__sale__proforma').get(pk=abono.pk))
    assert origen.ctas_collect.sale.proforma.pk == cotizacion.pk
    assert en(empresa, lambda: Proforma.objects.get(pk=cotizacion.pk)).venta_id == venta.pk
    assert AuditLog.objects.filter(company=empresa, action='proforma_facturada').count() == 1
    assert AuditLog.objects.filter(company=empresa, action='cobro_respaldo_registro').count() == 1
    assert [(f['tipo'], f['id']) for f in en(empresa, lambda: libros.libro_ventas(INICIO)).filas] == [('factura', venta.pk)]
    sin_asientos(empresa)
    # (e) la otra empresa no cobra sobre esta cuenta ni ve nada del recorrido
    otra = sesion_de(empresa_b, 'dueno.b.recorrido1')
    assert 'error' in otra.post('/pos/ctas/collect/add/', {**cobro, 'clave': 'recorrido-cobro-0002'}).json()
    assert en(empresa, lambda: PaymentsCtaCollect.objects.count()) == 1
    assert [en(empresa_b, m.objects.count) for m in (Proforma, Sale, CtasCollect, PaymentsCtaCollect, RespaldoCobro)] == [0] * 5


# ---------------------------------------------------------------- 2. compra → retención → cuenta por pagar → pago

def test_compra_retencion_cuenta_por_pagar_pago(web, empresa, dueno, sri, codigos, empresa_b):  # noqa: F811
    en(empresa, lambda: cfg.configurar_otro_documento(empresa, '07', 'otro_sistema', '001-002-000000040', True))
    proveedor = ayuda.crear_proveedor(empresa, tipo='04', correo='sin-correo-proveedor')
    datos = ayuda.datos_compra(proveedor, payment_type='credito', end_credit=(HOY + timedelta(days=30)).isoformat())
    formulario = {**datos, 'action': 'add', 'lineas': json.dumps([ayuda.linea_gasto(price='100.00')])}
    assert 'error' not in web.post('/pos/purchase/add/', formulario).json()
    assert 'error' in web.post('/pos/purchase/add/', formulario).json()               # el mismo comprobante otra vez
    compra = en(empresa, lambda: Purchase.objects.get())
    deuda = en(empresa, lambda: DebtsPay.objects.get())
    assert (compra.total, deuda.purchase_id, deuda.debt, deuda.base_calculo) == (Decimal('115.00'), compra.pk, Decimal('115.00'), 'total')

    url = f'/comprobantes/retenciones/nueva/{compra.pk}/'
    inicial = web.get(url).context['form'].initial
    # (a) el sustento de la retención sale de la compra
    assert (inicial['num_doc_sustento'], inicial['aut_doc_sustento'], inicial['base_iva']) == (
        f'{compra.estab}{compra.pto_emi}{compra.secuencial}', compra.autorizacion, Decimal('100.00'))
    sustento = {k: inicial[k] for k in ('num_doc_sustento', 'aut_doc_sustento', 'fecha_doc_sustento', 'base_0', 'base_iva',
                                        'tarifa_iva', 'valor_iva', 'cod_sustento', 'forma_pago') if k in inicial}
    post = formulario_retencion([(codigos['bienes'], '', ''), (codigos['iva30'], '', '')], **sustento)
    sri.respuestas_autorizacion = ['AUTORIZADO']
    emitir_retencion(web, url, post)
    emitir_retencion(web, url, post)                                                  # «Emitir» otra vez
    [retencion] = en(empresa, lambda: list(Retencion.objects.filter(purchase=compra)))
    assert (retencion.status, retencion.total_retenido, retencion.voucher_number_full) == (
        'authorized', Decimal('6.50'), '001-002-000000041')
    with company_context(empresa):
        assert 'Ya estaba autorizada' in emision.emitir(retencion)['mensaje']        # la señal de autorizada se repite
    assert en(empresa, lambda: DebtsPay.objects.get(pk=deuda.pk)).saldo == Decimal('108.50')

    pago = {'action': 'add', 'debts_pay': deuda.pk, 'date_joined': HOY.isoformat(), 'valor': '50.00',
            'medio_pago': 'transferencia', 'referencia': 'TRX-PAG-1', 'description': 'Pago del recorrido',
            'clave': 'recorrido-pago-0001'}
    assert web.post('/pos/debts/pay/add/', pago).json() == {}
    assert web.post('/pos/debts/pay/add/', pago).json() == {}
    [pagado] = en(empresa, lambda: list(PaymentsDebtsPay.objects.select_related('debts_pay').filter(debts_pay=deuda)))
    # (d) saldo = total − retención − pago, igual en la cuenta y en el saldo operativo
    detalle = en(empresa, lambda: DebtsPay.objects.get(pk=deuda.pk).toJSON(detalle=True))
    assert [(a['tipo'], a['valor']) for a in detalle['abonos']] == [('retencion', '6.50')]
    assert en(empresa, lambda: DebtsPay.objects.get(pk=deuda.pk)).saldo == Decimal('58.50') == en(
        empresa, lambda: saldos_operativos.cxp_a_fecha([deuda.pk], HOY))[deuda.pk]
    # (c) del pago y de la retención a la compra; la compra en el libro con su retención, una vez
    assert (pagado.debts_pay.purchase_id, retencion.purchase_id, pagado.valor) == (compra.pk, compra.pk, Decimal('50.00'))
    [fila] = en(empresa, lambda: libros.libro_compras(INICIO)).filas
    assert (fila['id'], fila['retenciones']) == (compra.pk, retencion.voucher_number_full)
    efectuadas = en(empresa, lambda: libros.libro_retenciones_efectuadas(INICIO)).filas
    assert {f['id'] for f in efectuadas} == {retencion.pk} and len(efectuadas) == 2   # una fila por impuesto retenido
    sin_asientos(empresa)
    # (e) aislamiento
    otra = sesion_de(empresa_b, 'dueno.b.recorrido2')
    assert 'error' in otra.post('/pos/debts/pay/add/', {**pago, 'clave': 'recorrido-pago-0002'}).json()
    assert otra.get(url).status_code in (302, 404)
    assert en(empresa, PaymentsDebtsPay.objects.count) == 1
    assert [en(empresa_b, m.objects.count) for m in (Purchase, DebtsPay, Retencion, PaymentsDebtsPay)] == [0] * 4


# ---------------------------------------------------------------- 3. compra de mercadería → inventario → kardex → contabilidad

def test_compra_de_mercaderia_inventario_kardex_contabilidad(web, empresa, dueno, empresa_b):  # noqa: F811
    proveedor = ayuda.crear_proveedor(empresa)
    producto = ayuda.crear_producto(empresa, 'REC-MER', stock=0)
    formulario = {**ayuda.datos_compra(proveedor), 'action': 'add',
                  'lineas': json.dumps([ayuda.linea_producto(producto, cant=10, price='6.00')])}
    assert 'error' not in web.post('/pos/purchase/add/', formulario).json()
    assert 'error' in web.post('/pos/purchase/add/', formulario).json()
    compra = en(empresa, lambda: Purchase.objects.get())
    assert stock(empresa, producto) == 10                                             # la entrada, una sola vez
    # (a)(c) el kardex toma cantidad y costo de la línea de la compra y enlaza con ella
    k = kardex_de(empresa, producto)
    [entrada] = k['movimientos']
    assert (entrada['tipo'], entrada['entrada'], entrada['costo_unitario'], entrada['costo_total']) == (
        'compra', 10, Decimal('6.000000'), Decimal('60.00'))
    assert entrada['documento'] == {'tipo': 'compra', 'id': compra.pk, 'numero': compra.numero_comprobante,
                                    'url': f'/pos/purchase/complete/{compra.pk}/'}
    # (d) existencia = entradas − salidas = stock, valorizada
    assert (k['saldo_final']['cantidad'], k['saldo_final']['valor'], k['diferencia_stock']) == (10, Decimal('60.00'), 0)
    [fila] = en(empresa, lambda: kardex.inventario(HOY))['filas']
    assert (fila['producto']['id'], fila['cantidad'], fila['valor'], fila['diferencia_stock']) == (
        producto.pk, 10, Decimal('60.00'), 0)
    sin_asientos(empresa)
    # (e) aislamiento
    assert en(empresa_b, lambda: kardex.inventario(HOY))['filas'] == []
    assert en(empresa_b, lambda: kardex.cargar([producto.pk], HOY)) == {}
    assert sesion_de(empresa_b, 'dueno.b.recorrido3').get(f'/pos/purchase/complete/{compra.pk}/').status_code in (302, 404)


# ---------------------------------------------------------------- 4. venta → salida de inventario → costo de ventas

def test_venta_salida_de_inventario_costo_de_ventas(web, empresa, dueno, comprador, sri, empresa_b):  # noqa: F811
    producto = ayuda.crear_producto(empresa, 'REC-VEN', stock=0)
    compra_de_mercaderia(empresa, dueno, producto, 10, '6.00')
    compra_de_mercaderia(empresa, dueno, producto, 10, '9.00')                       # costo promedio 7,50
    sri.respuestas_autorizacion = ['AUTORIZADO']
    assert 'error' not in vender_lineas(web, comprador, [(producto, 4)])
    venta = en(empresa, lambda: Sale.objects.get())
    assert venta.status == 'authorized' and stock(empresa, producto) == 16
    # (b) reintento del envío al SRI: ni otra salida ni otra línea
    assert web.post(VENTAS, {'action': 'generate_invoice', 'id': venta.pk}).status_code == 200
    assert stock(empresa, producto) == 16 and en(empresa, SaleDetail.objects.count) == 1
    # (a)(c) la salida toma la cantidad de la factura y su costo del promedio de las compras; enlaza con la factura
    k = kardex_de(empresa, producto)
    salida = k['movimientos'][-1]
    assert (salida['tipo'], salida['salida'], salida['costo_unitario'], salida['costo_total']) == (
        'venta', 4, Decimal('7.500000'), Decimal('30.00'))                           # costo de ventas de la factura
    assert (salida['documento']['tipo'], salida['documento']['id'], salida['documento']['numero']) == (
        'venta', venta.pk, venta.voucher_number_full)
    # (d) existencia = 20 − 4 = stock; valor = 150 − 30
    assert (k['saldo_final']['cantidad'], k['saldo_final']['valor'], k['diferencia_stock']) == (16, Decimal('120.00'), 0)
    assert sum(m['entrada'] for m in k['movimientos']) - sum(m['salida'] for m in k['movimientos']) == 16
    sin_asientos(empresa)
    # (e) aislamiento
    assert en(empresa_b, lambda: kardex.cargar([producto.pk], HOY)) == {} and en(empresa_b, Sale.objects.count) == 0


# ---------------------------------------------------------------- 5. nota de crédito → ajuste económico → devolución física

def test_nota_de_credito_ajuste_economico_y_devolucion(web, empresa, dueno, comprador, sri, empresa_b):  # noqa: F811
    producto = ayuda.crear_producto(empresa, 'REC-DEV', stock=0)
    servicio = ayuda.crear_producto(empresa, 'REC-SER', inventariado=False, stock=0)
    compra_de_mercaderia(empresa, dueno, producto, 10, '6.00')
    sri.respuestas_autorizacion = ['AUTORIZADO']
    assert 'error' not in vender_lineas(web, comprador, [(producto, 3), (servicio, 1)], credito=True)
    venta = en(empresa, lambda: Sale.objects.get())
    cuenta = en(empresa, lambda: CtasCollect.objects.get(sale=venta))
    detalles = en(empresa, lambda: dict(SaleDetail.objects.filter(sale=venta).values_list('product_id', 'pk')))
    assert (cuenta.debt, stock(empresa, producto)) == (Decimal('46.00'), 7)

    sri.respuestas_autorizacion.append('AUTORIZADO')
    respuesta = acreditar(web, venta, {detalles[producto.pk]: 1, detalles[servicio.pk]: 1})
    assert respuesta.get('resp') is True, respuesta
    nota = en(empresa, lambda: CreditNote.objects.get())
    # (a) la nota toma precio y cantidad de la factura: 2 × 11,50
    assert (nota.status, nota.total, nota.cxc_ajuste) == ('authorized', Decimal('23.00'), 'aplicada')
    # (b) reenvío de la nota autorizada y nueva aplicación: un solo abono y una sola devolución
    with company_context(empresa):
        assert 'Ya estaba autorizada' in emision.emitir(nota)['mensaje']
        assert cxc.aplicar_nota_credito(nota.pk) == 'aplicada'
    [abono] = en(empresa, lambda: list(PaymentsCtaCollect.objects.filter(ctas_collect=cuenta)))
    assert (abono.tipo, abono.valor, abono.pk) == ('nota_credito', Decimal('23.00'), nota.abono_cxc_id)
    # devolución física solo de lo inventariado
    assert (stock(empresa, producto), stock(empresa, servicio)) == (8, 0)
    assert en(empresa, lambda: kardex.cargar([servicio.pk], HOY)) == {}
    k = kardex_de(empresa, producto)
    devolucion = k['movimientos'][-1]
    assert (devolucion['tipo'], devolucion['entrada'], devolucion['costo_unitario']) == ('devolucion', 1, Decimal('6.000000'))
    assert (devolucion['documento']['tipo'], devolucion['documento']['id']) == ('nota_credito', nota.pk)
    # (d) saldos y existencias
    assert en(empresa, lambda: CtasCollect.objects.get(pk=cuenta.pk)).saldo == Decimal('23.00') == en(
        empresa, lambda: saldos_operativos.cxc_a_fecha([cuenta.pk], HOY))[cuenta.pk]
    assert (k['saldo_final']['cantidad'], k['saldo_final']['valor'], k['diferencia_stock']) == (8, Decimal('48.00'), 0)
    # (c) de la nota a la factura y a sus líneas; del abono a la nota
    lineas = en(empresa, lambda: dict(CreditNoteDetail.objects.filter(credit_note=nota).values_list('product_id', 'sale_detail_id')))
    assert (nota.sale_id, lineas) == (venta.pk, detalles)
    assert abono.description == f'Nota de crédito {nota.voucher_number_full}'
    assert sorted((f['tipo'], f['id']) for f in en(empresa, lambda: libros.libro_ventas(INICIO)).filas) == [
        ('factura', venta.pk), ('nota_credito', nota.pk)]
    sin_asientos(empresa)
    # (e) aislamiento
    otra = sesion_de(empresa_b, 'dueno.b.recorrido5')
    assert 'error' in otra.post('/pos/credit/note/admin/add/', {'action': 'add', 'sale': venta.pk, 'motive': 'Ajena',
                                                                'products': json.dumps([{'id': detalles[producto.pk], 'quantity': 1}])}).json()
    assert (en(empresa, CreditNote.objects.count), stock(empresa, producto)) == (1, 8)
    assert [en(empresa_b, m.objects.count) for m in (CreditNote, PaymentsCtaCollect)] == [0, 0]


@pytest.mark.parametrize('documento', ['factura', 'nota_de_credito'])
def test_doble_envio_de_la_pantalla_no_duplica_el_comprobante(web, empresa, comprador, sri, documento):  # noqa: F811
    """Los dos POST llevan la misma clave del envío (campo oculto de la pantalla, core/pos/clave_envio.py)."""
    producto = ayuda.crear_producto(empresa, 'REC-DOB', stock=10)
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 4
    vender_lineas(web, comprador, [(producto, 3)], clave_envio='recorrido-factura-0001')
    if documento == 'factura':
        assert vender_lineas(web, comprador, [(producto, 3)], clave_envio='recorrido-factura-0001')['repetido'] is True
        assert (en(empresa, Sale.objects.count), stock(empresa, producto), len(sri.recepciones)) == (1, 7, 1)
    else:
        venta = en(empresa, lambda: Sale.objects.get())
        detalle = en(empresa, lambda: SaleDetail.objects.get(sale=venta).pk)
        acreditar(web, venta, {detalle: 1}, clave_envio='recorrido-nota-0001')
        assert acreditar(web, venta, {detalle: 1}, clave_envio='recorrido-nota-0001')['repetido'] is True
        assert (en(empresa, CreditNote.objects.count), stock(empresa, producto), len(sri.recepciones)) == (1, 8, 2)


# ---------------------------------------------------------------- 6. recibidos → libros → conciliación → ATS y formularios

@pytest.fixture
def importacion(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
    monkeypatch.setattr(emision, '_cliente', SRISimulado())


def test_recibidos_libros_conciliacion_ats_y_formularios(web, empresa, dueno, empresa_b, importacion):  # noqa: F811
    ayuda.crear_proveedor(empresa, tipo='04', ruc=recibidos.RUC_EMISOR, nombre='PROVEEDOR FICTICIO S.A.')   # ya registrado
    xml = recibidos.autorizacion(recibidos.factura(receptor_id=empresa.ruc, fecha=INICIO, secuencial='000000777')).encode()
    with company_context(empresa):
        documento = sv_importacion.crear_lote(empresa, dueno, [('recibida.xml', xml)]).documentos.get()
        sv_importacion.crear_lote(empresa, dueno, [('otra-vez.xml', xml)])          # el mismo XML importado otra vez
        assert DocumentoImportado.objects.count() == 1
        DocumentoImportado.objects.filter(pk=documento.pk).update(estado_verificacion='verificada_sri')
    documento = en(empresa, lambda: DocumentoImportado.objects.get(pk=documento.pk))
    assert documento.clasificacion == 'recibido'
    # Antes de registrarlo: la conciliación lo señala y no está en el libro, el ATS ni el 104
    observaciones = en(empresa, lambda: revision.revisar(INICIO, empresa))['observaciones']
    assert [(o['codigo'], o['documento']['id']) for o in observaciones if o['categoria'] == 'conciliacion'] == [
        ('recibido_sin_compra', documento.pk)]
    assert en(empresa, lambda: libros.libro_compras(INICIO)).filas == []

    cuerpo = json.dumps({'cod_sustento': '06', 'parte_relacionada': 'no',
                         'lineas': [{'indice': 0, 'modo': 'gasto'}, {'indice': 1, 'modo': 'gasto'}]})
    url = f'/importacion/api/documentos/{documento.pk}/compra/'
    creada = web.post(url, cuerpo, content_type='application/json')
    assert creada.status_code == 201, creada.json()
    repetida = web.post(url, cuerpo, content_type='application/json')                # doble clic
    assert repetida.status_code == 400 and 'Ya se creó la compra' in repetida.json()['error']
    compra = en(empresa, lambda: Purchase.objects.get())
    documento = en(empresa, lambda: DocumentoImportado.objects.get(pk=documento.pk))
    # (a)(c) la compra lleva el comprobante y los importes del XML; el documento enlaza con la compra
    assert (compra.autorizacion, compra.secuencial, compra.total, compra.origen) == (
        documento.clave_acceso, '000000777', documento.importe_total, 'importacion')
    assert (documento.compra_id, documento.estado_revision) == (compra.pk, 'vinculado')
    # (d) libro, conciliación, ATS y 104: el documento una sola vez
    [fila] = en(empresa, lambda: libros.libro_compras(INICIO)).filas
    assert (fila['id'], fila['total'], fila['autorizacion']) == (compra.pk, documento.importe_total, documento.clave_acceso)
    observaciones = en(empresa, lambda: revision.revisar(INICIO, empresa))['observaciones']
    assert [o for o in observaciones if o['categoria'] == 'conciliacion'] == []
    anexo = en(empresa, lambda: ats.generar(INICIO, empresa))
    assert ([c['id'] for c in anexo['incluidas']], anexo['excluidas']) == ([compra.pk], [])
    assert anexo['xml'].decode().count('<detalleCompras>') == 1 and '<secuencial>777</secuencial>' in anexo['xml'].decode()
    hoja = en(empresa, lambda: formularios.hoja_104(INICIO))
    referencias = [[d['id'] for d in c['documentos'] if d['libro'] == 'compras'] for c in hoja.casilleros.values()]
    assert any(ids == [compra.pk] for ids in referencias) and all(ids in ([], [compra.pk]) for ids in referencias)
    # (e) aislamiento
    assert en(empresa_b, lambda: libros.libro_compras(INICIO)).filas == []
    assert en(empresa_b, lambda: ats.generar(INICIO, empresa_b))['incluidas'] == []
    assert en(empresa_b, lambda: revision.conciliacion(INICIO)) == []
    assert sesion_de(empresa_b, 'dueno.b.recorrido6').get(f'/importacion/api/documentos/{documento.pk}/').status_code == 404


# ---------------------------------------------------------------- 7. suscripción → pago confirmado → activación → solicitud de factura

def test_suscripcion_pago_activacion_y_solicitud_de_factura(client, gratuita, dueno_gratuita, payphone_configurado,  # noqa: F811
                                                           empresa_b, django_capture_on_commit_callbacks):
    gratuita.ruc = '0912345675001'   # RUC ficticio con dígito verificador válido (persona natural): la solicitud lo valida
    gratuita.save(update_fields=['ruc'])
    helpers.iniciar_sesion(client, dueno_gratuita, empresa=gratuita)
    assert client.get(f'{VENTAS}add/').status_code == 302                             # sin plan no se factura
    with mock.patch.object(payphone, 'preparar', return_value={
            'paymentId': 'pp-rec', 'payWithCard': 'https://pay.payphonetodoesposible.com/PayPhone/Index?paymentId=pp-rec'}):
        assert client.post('/suscripcion/pagar/', {'plan': 'plan-1000', 'modo': 'inmediato'}).status_code == 302
    pago = Payment.objects.get(company=gratuita)
    retorno = {'id': '777001', 'clientTransactionId': pago.client_tx_id}
    with mock.patch.object(payphone, 'confirmar', return_value=respuesta_confirm(pago)) as confirmar, \
            django_capture_on_commit_callbacks(execute=True):
        client.get('/suscripcion/pago/retorno/', retorno)
        client.get('/suscripcion/pago/retorno/', retorno)                              # doble retorno del navegador
        assert sv_suscripciones.confirmar_pago(pago.client_tx_id, '777001').status == 'aprobado'   # aviso repetido
    assert confirmar.call_count == 1
    pago.refresh_from_db()
    [periodo] = SubscriptionPeriod.objects.filter(payment=pago)
    # (a) el período toma plan, límite y duración del pago, sin volver a elegirlos
    assert (pago.status, periodo.company_id, periodo.plan_id, periodo.status) == ('aprobado', gratuita.pk, pago.plan_id, 'activa')
    assert periodo.document_limit == pago.plan.document_limit == 1000
    assert pago.events.filter(kind='periodo_activado').count() == 1
    assert sv_suscripciones.estado_empresa(gratuita).codigo == 'activa' and client.get(f'{VENTAS}add/').status_code == 200

    url = f'/suscripcion/pago/{pago.uuid}/'
    inicial = client.get(url).context['form'].initial                                   # datos de la empresa, ya escritos
    assert (inicial['razon_social'], inicial['identificacion']) == (gratuita.business_name, gratuita.ruc)
    datos = {campo: inicial[campo] for campo in ('razon_social', 'identificacion', 'direccion', 'correo')}
    with django_capture_on_commit_callbacks(execute=True):
        primera = client.post(url, datos)
        assert primera.status_code == 302, primera.context['form'].errors
        client.post(url, datos)                                                         # doble clic
    pago.refresh_from_db()
    assert pago.invoice_requested and pago.invoice_data == datos and not pago.invoice_number
    assert pago.events.filter(kind='factura_solicitada').count() == 1
    assert not pago.events.filter(kind='factura_corregida').exists()
    assert AuditLog.objects.filter(company=gratuita, action='plan_invoice_request').count() == 1
    # (c) del período al pago y del pago a su período, su transacción y su solicitud
    assert (periodo.payment_id, pago.period.pk, pago.payphone_transaction_id) == (pago.pk, periodo.pk, '777001')
    # (e) aislamiento
    otra = sesion_de(empresa_b, 'dueno.b.recorrido7')
    assert otra.get(url).status_code == 404 and otra.post(url, datos).status_code == 404
    assert not SubscriptionPeriod.objects.filter(company=empresa_b, payment=pago).exists()
    assert Payment.objects.filter(company=empresa_b).count() == 0
