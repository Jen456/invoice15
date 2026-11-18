"""Fábricas de prueba de los auxiliares de la apertura (paquete P1 del recorrido contable). Las compartidas siguen en
tests/ayudas_contables.py (sección «recorrido»); aquí, lo que solo usan las pruebas de los auxiliares: la apertura
didáctica de C6-A §4 en borrador o confirmada por los servicios, los envíos por las rutas, la cartera de la aplicación
(cuentas por cobrar y por pagar ficticias, con sus abonos, pagos, retenciones y notas de crédito) y los archivos de
detalle. Datos ficticios (DEMOSTRACIÓN, OTRA-DEMO)."""
import csv
import io
import json
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from core.contabilidad import apertura as servicio
from core.contabilidad.models import Apertura, AuxiliarApertura, EventoApertura, LineaApertura
from core.tenancy.context import company_context
from tests import ayudas_contables as ac
from tests import helpers

API = '/contabilidad/api/apertura/'
CORTE = date(2025, 12, 31)


def en(empresa, funcion):
    with company_context(empresa):
        return funcion()


def con_empresa(ruta, empresa):
    return f'{ruta}{"&" if "?" in ruta else "?"}empresa={empresa.pk}'


def enviar(client, ruta, empresa, datos=None, metodo='post'):
    cuerpo = {'empresa': empresa.pk, **(datos or {})}
    return getattr(client, metodo)(con_empresa(ruta, empresa), json.dumps(cuerpo, default=str), content_type='application/json')


def leer(client, ruta, empresa):
    respuesta = client.get(con_empresa(ruta, empresa))
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def rechazo(respuesta, estado, codigo):
    assert respuesta.status_code == estado, respuesta.content
    assert respuesta.json()['codigo'] == codigo, respuesta.json()
    return respuesta.json()


def errores(respuesta, codigo='validacion'):
    return rechazo(respuesta, 400, codigo)['errores']


# ---------------------------------------------------------------- aperturas

def borrador(empresa, cuentas, filas=ac.APERTURA_DIDACTICA, *, usuario=None, **creacion):
    """La apertura didáctica de C6-A §4 (Bancos 5 000, Clientes 3 000, Inventario 2 000; Proveedores 2 500, Capital 6 500,
    Resultados acumulados 1 000; corte 31/12/2025) creada y mapeada con los servicios, en borrador. Devuelve
    `(apertura, {clave de la cuenta: línea})`."""
    usuario = usuario or ac.confirmador(empresa)
    datos = {'clave': ac.clave('apertura'), **ac.DATOS_DE_APERTURA, 'fecha_corte': CORTE.isoformat(), **creacion}
    with company_context(empresa):
        _, apertura, _ = servicio.crear(ac.peticion(usuario, empresa), datos)
        lineas = [{'cuenta_id': cuentas[nombre].pk, 'debe': debe, 'haber': haber} for nombre, debe, haber in filas]
        apertura, _, _ = servicio.mapear(ac.peticion(usuario, empresa), apertura.pk, {'version': apertura.version,
                                                                                     'lineas': lineas})
        return apertura, {nombre: LineaApertura.objects.get(apertura=apertura, cuenta=cuentas[nombre])
                          for nombre, _, _ in filas}


def enviar_a_revision(empresa, apertura, usuario=None):
    usuario = usuario or ac.confirmador(empresa)
    with company_context(empresa):
        apertura = Apertura.objects.get(pk=apertura.pk)
        return servicio.enviar(ac.peticion(usuario, empresa), apertura.pk, {'version': apertura.version})


def confirmada(empresa, cuentas, filas=ac.APERTURA_DIDACTICA, **kw):
    """La apertura didáctica confirmada (con el respaldo ficticio de las ayudas y las líneas con detalle aceptadas como
    incompletas). Devuelve `(apertura, lineas)`."""
    apertura, lineas = borrador(empresa, cuentas, filas, **kw)
    enviar_a_revision(empresa, apertura)
    apertura, _ = ac.confirmar(empresa, apertura)
    return apertura, lineas


def version(empresa, apertura):
    return en(empresa, lambda: Apertura.objects.get(pk=apertura.pk).version)


def eventos(empresa, apertura, accion=None):
    def leer_():
        consulta = EventoApertura.objects.filter(apertura_id=apertura.pk).order_by('id')
        return list(consulta.filter(accion=accion) if accion else consulta)
    return en(empresa, leer_)


def vigentes(empresa, apertura):
    return en(empresa, lambda: list(AuxiliarApertura.objects.filter(apertura_id=apertura.pk, estado='vigente').order_by('id')))


# ---------------------------------------------------------------- envíos

def documento(saldo, *, identificacion='0912345678', nombre='CLIENTE FICTICIO', numero='001-001-000000101', **doc):
    """Un documento de cartera con la forma del envío."""
    return {'tercero': {'identificacion': identificacion, 'nombre': nombre},
            'documento': {'numero': numero, 'fecha': '2025-11-30', 'vencimiento': '2026-01-30', **doc},
            'saldo_inicial': saldo}


def producto(producto_, cantidad, costo, almacen='principal'):
    return {'inventario': {'producto_id': producto_.pk, 'almacen': almacen, 'cantidad': cantidad, 'costo_unitario': costo}}


def agregar(client, empresa, apertura, linea, auxiliares=None, *, modo='agregar', clave=None, version_=None, **extra):
    datos = {'version': version_ if version_ is not None else version(empresa, apertura), 'clave': clave or ac.clave('aux'),
             'linea_id': linea.pk, 'modo': modo, **extra}
    if auxiliares is not None:
        datos['auxiliares'] = auxiliares
    return enviar(client, f'{API}{apertura.pk}/auxiliares/', empresa, datos)


def agregados(client, empresa, apertura, linea, auxiliares, **kw):
    respuesta = agregar(client, empresa, apertura, linea, auxiliares, **kw)
    assert respuesta.status_code == 201, respuesta.content
    return respuesta.json()


def sobre(client, empresa, auxiliar_id, que, datos=None, apertura=None):
    """POST apertura/auxiliares/<id>/<que>/ con la versión de la apertura (si se pasa)."""
    datos = dict(datos or {})
    if apertura is not None and 'version' not in datos:
        datos['version'] = version(empresa, apertura)
    return enviar(client, f'{API}auxiliares/{auxiliar_id}/{que}/', empresa, datos)


def lista(client, empresa, apertura, **filtros):
    consulta = '&'.join(f'{k}={v}' for k, v in filtros.items())
    return leer(client, f'{API}{apertura.pk}/auxiliares/' + (f'?{consulta}' if consulta else ''), empresa)


# ---------------------------------------------------------------- la cartera de la aplicación

def cuenta_por_cobrar(empresa, empleado, dni, saldo, *, fecha=date(2025, 11, 30), usuario='cliente.aux'):
    """Una venta ficticia con su cuenta por cobrar abierta por `saldo` (como la deja la aplicación). Devuelve
    `(CtasCollect, número de la factura)`."""
    from core.pos.models import CtasCollect, Sale
    cliente = helpers.crear_cliente(f'{usuario}.{empresa.pk}.{dni}', empresa, dni, '0990000003')
    venta = helpers.crear_venta(empresa, cliente, empleado, helpers.crear_producto(empresa, f'AUX{dni[-4:]}'))
    with company_context(empresa):
        Sale.objects.filter(pk=venta.pk).update(emission_date=fecha)
        cxc = CtasCollect.objects.create(sale=venta, debt=Decimal(saldo), saldo=Decimal(saldo), date_joined=fecha)
    return cxc, venta.voucher_number_full


def abono(empresa, cxc, valor, fecha):
    from core.pos.models import PaymentsCtaCollect
    with company_context(empresa):
        PaymentsCtaCollect.objects.create(ctas_collect=cxc, valor=Decimal(valor), date_joined=fecha, tipo='cobro',
                                          medio_pago='efectivo')


RUC_PROVEEDOR = '0990000001001'


def cuenta_por_pagar(empresa, deuda, *, ruc=RUC_PROVEEDOR, secuencial='000000271', base='total',
                     fecha=date(2025, 11, 30), nombre=None):
    """Una factura de compra ficticia a crédito (001-002-`secuencial`) con su cuenta por pagar abierta por `deuda`, como la
    deja la aplicación. `base`: «total» (la de las compras completas, que reciben los abonos automáticos de retenciones y
    notas de crédito) o «subtotal» (la de las anteriores, solo sus pagos). Devuelve `(DebtsPay, número de la factura)`."""
    from core.pos.models import DebtsPay, Provider, Purchase
    with company_context(empresa):
        proveedor = Provider.objects.filter(ruc=ruc).first() or Provider.objects.create(   # nombre y móvil, únicos por empresa
            name=nombre or f'PROVEEDOR FICTICIO {ruc}', ruc=ruc, mobile=f'09{ruc[2:10]}', email=f'{ruc}@example.com',
            address='Av. Ficticia 100')
        compra = Purchase.objects.create(provider=proveedor, number=secuencial, tipo_comprobante='01', estab='001',
                                         pto_emi='002', secuencial=secuencial, fecha_emision=fecha, date_joined=fecha,
                                         end_credit=fecha, payment_type='credito', subtotal=Decimal(deuda),
                                         total=Decimal(deuda))
        cxp = DebtsPay.objects.create(purchase=compra, date_joined=fecha, end_date=fecha, debt=Decimal(deuda),
                                      saldo=Decimal(deuda), base_calculo=base)
    return cxp, f'001-002-{secuencial}'


def pago(empresa, cxp, valor, fecha):
    from core.pos.models import PaymentsDebtsPay
    with company_context(empresa):
        PaymentsDebtsPay.objects.create(debts_pay=cxp, valor=Decimal(valor), date_joined=fecha, medio_pago='efectivo')


def retencion(empresa, empleado, cxp, valor, fecha, *, numero, estado='authorized'):
    """Un comprobante de retención emitido sobre la compra de `cxp` (estado del SRI `estado`, emitido el `fecha`), por ORM:
    sin firma ni envío."""
    from core.comprobantes.models import Retencion
    from core.pos.models import Purchase, Receipt
    with company_context(empresa):
        compra = Purchase.objects.select_related('provider').get(pk=cxp.purchase_id)
        receipt, _ = Receipt.objects.get_or_create(voucher_type='07', establishment_code='001', issuing_point_code='001',
                                                   defaults={'sequence': 0})
        return Retencion.objects.create(
            receipt=receipt, voucher_number=numero, voucher_number_full=f'001-001-{numero}', employee=empleado,
            environment_type=1, status=estado, emission_date=fecha, date_joined=fecha, purchase=compra,
            provider=compra.provider, tipo_identificacion='04', identificacion=compra.provider.ruc,
            razon_social=compra.provider.name, num_doc_sustento=f'001002{compra.secuencial}', fecha_doc_sustento=fecha,
            aut_doc_sustento='1' * 49, total_retenido=Decimal(valor))


def nota_de_credito(empresa, cxp, valor, fecha, *, secuencial):
    """Una nota de crédito del proveedor (tipo 04) sobre la compra de `cxp`, emitida el `fecha`."""
    from core.pos.models import Purchase
    with company_context(empresa):
        compra = Purchase.objects.get(pk=cxp.purchase_id)
        return Purchase.objects.create(provider_id=compra.provider_id, number=secuencial, tipo_comprobante='04', estab='001',
                                       pto_emi='002', secuencial=secuencial, fecha_emision=fecha, date_joined=fecha,
                                       end_credit=fecha, subtotal=Decimal(valor), total=Decimal(valor),
                                       compra_modificada=compra)


# ---------------------------------------------------------------- archivos de detalle

def csv_de(*filas, separador=';'):
    salida = io.StringIO()
    csv.writer(salida, delimiter=separador, lineterminator='\r\n').writerows(filas)
    return salida.getvalue().encode('utf-8')


CARTERA = (('Identificación', 'Nombre', 'Número', 'Fecha', 'Vencimiento', 'Saldo'),
           ('0912345678', 'CLIENTE UNO', '001-001-000000101', '30/11/2025', '30/01/2026', '2.000,00'),
           ('0987654321', 'CLIENTE DOS', '001-001-000000102', '2025-12-15', '2026-02-15', '1000.00'))


def subir(client, empresa, apertura, linea, contenido, *, nombre='cartera.csv', clave=None, **extra):
    datos = {'empresa': empresa.pk, 'clave': clave or ac.clave('lote'), 'tipo': 'auxiliares', **extra}
    if linea is not None:
        datos['linea_id'] = linea.pk
    if contenido is not None:
        datos['archivo'] = SimpleUploadedFile(nombre, contenido)
    return client.post(con_empresa(f'{API}{apertura.pk}/importar/', empresa), datos)


def subido(client, empresa, apertura, linea, contenido, **kw):
    respuesta = subir(client, empresa, apertura, linea, contenido, **kw)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()['lote']
