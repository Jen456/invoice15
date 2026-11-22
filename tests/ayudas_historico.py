"""Ayudas de las pruebas de los documentos anteriores al corte (paquete P11 del recorrido contable; bloque 2, Parte F
reglas 1 a 3). Datos ficticios: DEMOSTRACIÓN (RUC del receptor de las fábricas de comprobantes), OTRA-DEMO y los usuarios
que crea cada prueba. Las usan tests/test_apertura_historico.py y tests/test_zz_apertura_historico_pg.py.

Las fechas van respecto de hoy, como las de la guarda (tests/ayudas_guarda.py): corte hace 60 días, un comprobante 10 días
antes y otro 10 días después."""
from datetime import timedelta

from django.utils import timezone

from core.contabilidad import historico
from core.tenancy.context import company_context
from tests import ayudas_contables as ac, ayudas_guarda as ag, fabricas_recibidos as r

API = '/contabilidad/api/apertura/historico/'
RUC_OTRA = '0990000077001'          # OTRA-DEMO (receptor de sus comprobantes)
CLIENTE = '0990000333'              # cédula ficticia del cliente de la cartera inicial
CLIENTE_NOMBRE = 'CLIENTE FICTICIO UNO'
PROVEEDOR_NOMBRE = 'PROVEEDOR FICTICIO S.A.'
FACTURA_1, FACTURA_2 = '001-001-000000101', '001-001-000000102'   # las dos facturas de la cartera inicial (2 000 y 1 000)
DEUDA = '001-002-000000801'                                       # la factura del proveedor (2 500)


def numero(secuencial, estab='001', pto='001'):
    return f'{estab}-{pto}-{secuencial}'


def apertura_historica(empresa, *, cuentas=None, confirmada=True, usuario=None, **campos):
    """La apertura didáctica de C6-A §4 al corte de estas pruebas (Bancos 5 000, Clientes 3 000, Inventario 2 000;
    Proveedores 2 500, Capital 6 500, Resultados acumulados 1 000) con su detalle de cartera: dos facturas del mismo cliente
    (FACTURA_1 de 2 000 y FACTURA_2 de 1 000, sin clave de acceso, fecha ni total) y la deuda con el proveedor de las
    fábricas (DEUDA, 2 500). `campos`: los del encabezado de la apertura (p. ej. la modalidad por historial). Devuelve
    `{"cuentas", "apertura", "lineas", "facturas", "deuda"}`."""
    cuentas = cuentas or ac.plan_minimo(empresa)
    filas = [(cuentas[nombre], debe, haber) for nombre, debe, haber in ac.APERTURA_DIDACTICA]
    apertura = ac.apertura_en_revision(empresa, filas, usuario=usuario, fecha_corte=ag.corte(), resultado_ejercicio='no_aplica',
                                       **campos)
    lineas = {nombre: ac.linea_de(empresa, apertura, cuentas[nombre]) for nombre, _, _ in ac.APERTURA_DIDACTICA}
    facturas = [ac.auxiliar_de_cartera(empresa, lineas['clientes'], saldo, identificacion=CLIENTE, nombre=CLIENTE_NOMBRE,
                                       numero=numero_)
                for saldo, numero_ in (('2000.00', FACTURA_1), ('1000.00', FACTURA_2))]
    deuda = ac.auxiliar_de_cartera(empresa, lineas['proveedores'], '2500.00', identificacion=r.RUC_EMISOR,
                                   nombre=PROVEEDOR_NOMBRE, numero=DEUDA)
    if confirmada:
        apertura, _ = ag.confirmar(empresa, apertura)
    return {'cuentas': cuentas, 'apertura': apertura, 'lineas': lineas, 'facturas': facturas, 'deuda': deuda}


def factura_emitida(empresa, secuencial='000000101', total='2000.00', fecha=None, cliente=CLIENTE, nombre=CLIENTE_NOMBRE):
    """El XML de una factura que la empresa emitió a su cliente (la que está en la cartera inicial), sin IVA: su importe
    total es `total`."""
    return r.factura(lineas=[r.linea('S1', 'Servicio ficticio', precio=total, iva='0')], ruc=empresa.ruc,
                     razon=empresa.business_name, receptor_tipo='05', receptor_id=cliente, receptor_nombre=nombre,
                     fecha=fecha or ag.antes(), estab='001', pto='001', secuencial=secuencial)


def factura_recibida(secuencial='000000801', total='2500.00', fecha=None, receptor=r.RUC_RECEPTOR):
    """El XML de la factura del proveedor de las fábricas (la deuda de la cartera inicial), sin IVA."""
    return r.factura(lineas=[r.linea('P9', 'Mercadería ficticia', precio=total, iva='0')], receptor_id=receptor,
                     fecha=fecha or ag.antes(), estab='001', pto='002', secuencial=secuencial)


def importar(empresa, usuario, xml, verificado=True):
    """Un XML subido y procesado (verificado en el SRI por ORM, sin llamar a nadie): ag.importar."""
    return ag.importar(empresa, usuario, xml, verificado=verificado)


def destinar(empresa, usuario, documento, destino='consulta', **campos):
    """historico.destinar con una petición del usuario (sin HTTP). Devuelve `(respuesta, repetido)`."""
    datos = {'clave': ac.clave('destino'), 'destino': destino, **campos}
    with company_context(empresa):
        return historico.destinar(ac.peticion(usuario, empresa), documento.pk, datos)


def anular(empresa, usuario, vinculo_id, motivo='El comprobante no respalda la apertura.'):
    with company_context(empresa):
        return historico.anular_vinculo(ac.peticion(usuario, empresa), vinculo_id, {'motivo': motivo})


def hace(dias):
    return timezone.localdate() - timedelta(days=dias)
