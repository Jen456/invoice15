"""Emisión electrónica de facturas y notas de crédito en dos fases (auditoría SRI, oct-2026).

1. preparar(comprobante): dentro de la transacción que crea el comprobante. Fija UNA sola vez la
   fecha de emisión y la clave de acceso, genera y firma el XML y lo guarda. Si algo falla, la
   transacción se deshace y nada salió hacia el SRI.
2. emitir(comprobante): después de confirmar esa transacción. Envía el XML firmado guardado y
   consulta la autorización con la misma clave. Un comprobante que pudo llegar al SRI nunca se
   borra ni se renumera: si el SRI tarda, queda «En proceso en el SRI» y se vuelve a consultar
   (botón del listado y tarea periódica `consultar_sri`).

Reenviar el mismo XML es seguro: si el SRI ya lo tiene responde 43 o 70 y se sigue consultando.
"""
import logging
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from lxml import etree

from core.login.identificacion import ruc_valido
from core.pos.senales_comprobantes import comprobante_autorizado
from core.pos.utilities.firma import ErrorFirma, firmar_xml

logger = logging.getLogger(__name__)

PRODUCCION = 2
SIN_ENVIAR = 'without_authorizing'
AUTORIZADA = 'authorized'
ENVIADA = 'authorized_and_sent_by_email'
ANULADA = 'canceled'
SECUENCIAL_REGISTRADO = 'sequential_registered_error'
EN_PROCESO = 'in_process'
DEVUELTA = 'returned'
NO_AUTORIZADA = 'not_authorized'
AUTORIZADOS = (AUTORIZADA, ENVIADA)
# Estados en los que el SRI tiene (o pudo tener) el comprobante: no se borra ni se renumera.
BLOQUEAN_BORRADO = (EN_PROCESO, AUTORIZADA, ENVIADA, ANULADA)

URL_SRI = {1: 'https://celcer.sri.gob.ec/comprobantes-electronicos-ws/',
           2: 'https://cel.sri.gob.ec/comprobantes-electronicos-ws/'}
TIEMPO_RECEPCION = 20       # segundos por llamada (conexión y lectura)
TIEMPO_AUTORIZACION = 10
ESPERAS_AL_EMITIR = (1, 2, 3)   # consultas de autorización dentro de la misma petición
ESPERAS_AL_CONSULTAR = (2,)
YA_RECIBIDO = {'43', '70'}      # clave de acceso registrada / en procesamiento: el SRI ya lo tiene
SECUENCIAL_YA_REGISTRADO = '45'

MENSAJE_SIN_RUC_PROVEEDOR = ('La plataforma aún no tiene configurado el RUC del proveedor del sistema de facturación, '
                             'que el SRI exige en cada comprobante (Res. NAC-DGERCGC26-00000027). Escribe a soporte de '
                             'FacturaPorAquí; mientras tanto no se emite en Producción.')


class ErrorEmision(Exception):
    """El comprobante no se pudo preparar o enviar; el mensaje es para el usuario."""


def ruc_proveedor():
    """RUC del proveedor del sistema (Anexo 26 de la ficha técnica); vacío si falta o no es válido."""
    ruc = (getattr(settings, 'FPA_RUC_PROVEEDOR', '') or '').strip()
    if ruc and not ruc_valido(ruc):
        logger.error('FPA_RUC_PROVEEDOR no es un RUC válido; no se incluye en los comprobantes.')
        return ''
    return ruc


def datos_proveedor():
    """Proveedor del sistema para los documentos impresos (None si aún no hay RUC Proveedor)."""
    ruc = ruc_proveedor()
    if not ruc:
        return None
    return {'ruc': ruc, 'nombre': settings.FPA_PROVEEDOR_NOMBRE, 'email': settings.FPA_PROVEEDOR_EMAIL,
            'direccion': settings.FPA_PROVEEDOR_DIRECCION}


def _nombre(comprobante):
    return f'{comprobante.receipt.name.lower()} {comprobante.voucher_number_full}'


def _femenino(comprobante):
    return comprobante.receipt.name.lower().startswith(('factura', 'nota', 'liquidación', 'guía'))


def _la(comprobante):
    """«la factura 001-…» / «el comprobante de retención 001-…»."""
    return f'{"la" if _femenino(comprobante) else "el"} {_nombre(comprobante)}'


def _autorizado(comprobante):
    return 'autorizada' if _femenino(comprobante) else 'autorizado'


# ------------------------------------------------------------------ fase 1: preparar

def _fecha_de_clave(clave):
    if clave and len(clave) == 49:
        try:
            return datetime.strptime(clave[:8], '%d%m%Y').date()
        except ValueError:
            return None
    return None


def preparar(comprobante):
    """Fija fecha y clave (si aún no las tiene), genera el XML y lo guarda firmado. Lanza ErrorEmision o PlanRequerido."""
    from core.suscripciones.cupo import verificar_disponible
    verificar_disponible(comprobante)
    if comprobante.environment_type == PRODUCCION and not ruc_proveedor():
        raise ErrorEmision(MENSAJE_SIN_RUC_PROVEEDOR)
    company = comprobante.company
    if not company.electronic_signature:
        raise ErrorEmision('Sube tu firma electrónica (.p12) en «Configuración de facturación», paso 4.')
    primera_firma = comprobante.signed_at is None
    if comprobante.emission_date is None:
        comprobante.emission_date = _fecha_de_clave(comprobante.access_code) or timezone.localdate()
    xml, clave = comprobante.generate_xml()
    if not clave or len(clave) != 49:
        raise ErrorEmision('No se pudo generar la clave de acceso del comprobante; revisa el RUC y la numeración.')
    try:
        with company.electronic_signature.open('rb') as archivo:
            firmado = firmar_xml(xml, archivo.read(), company.electronic_signature_key)
    except ErrorFirma as e:
        raise ErrorEmision(str(e))
    comprobante.access_code, comprobante.xml_signed, comprobante.signed_at = clave, firmado, timezone.now()
    campos = {'emission_date': comprobante.emission_date, 'access_code': clave, 'xml_signed': firmado,
              'signed_at': comprobante.signed_at}
    if primera_firma and comprobante._meta.model_name == 'sale' and comprobante.ride_diseno is None:
        copia = _copia_del_diseno(comprobante)
        if copia is not None:
            comprobante.ride_diseno = campos['ride_diseno'] = copia
    type(comprobante).all_companies.filter(pk=comprobante.pk).update(**campos)
    return comprobante


def _copia_del_diseno(factura):
    """Diseño de factura vigente del comercio (core/configuracion/diseno.py) para guardarlo en la factura en su primera
    firma; los reintentos no lo cambian. Solo presentación del RIDE: el XML ya está firmado y no lo incluye. Si no se
    pudiera leer, la factura sigue con el RIDE original: nunca frena la emisión."""
    from core.configuracion.diseno import diseno_efectivo
    try:
        with transaction.atomic():
            return diseno_efectivo(factura.company)
    except Exception:
        logger.exception('Diseño de factura no leído para %s; se usa el RIDE original', factura.access_code)
        return None


# ------------------------------------------------------------------ servicios web del SRI

def _cliente(url, timeout):
    from suds.client import Client
    return Client(url, timeout=timeout)


def _lista(valor):
    if valor is None:
        return []
    return list(valor) if isinstance(valor, (list, tuple)) else [valor]


def _mensajes(nodo):
    salida = []
    for m in _lista(getattr(getattr(nodo, 'mensajes', None), 'mensaje', None)):
        salida.append({k: str(getattr(m, k, '') or '') for k in ('identificador', 'mensaje', 'informacionAdicional', 'tipo')})
    return salida


def _texto_mensajes(mensajes):
    return '; '.join(f"[{m['identificador']}] {m['mensaje']}" + (f" ({m['informacionAdicional']})" if m['informacionAdicional'] else '')
                     for m in mensajes) or 'sin detalle'


def _recepcion(comprobante):
    """('recibida' | 'ya_recibida' | 'devuelta' | 'secuencial' | 'sin_respuesta', mensajes)."""
    import base64
    url = URL_SRI[comprobante.environment_type] + 'RecepcionComprobantesOffline?wsdl'
    try:
        respuesta = _cliente(url, TIEMPO_RECEPCION).service.validarComprobante(
            base64.b64encode(comprobante.xml_signed.encode('utf-8')).decode('ascii'))
    except Exception as e:   # red, tiempo de espera o respuesta inválida: el SRI pudo recibirlo
        logger.warning('Recepción SRI sin respuesta para %s: %s', comprobante.access_code, e.__class__.__name__)
        return 'sin_respuesta', [{'identificador': '', 'mensaje': 'Sin respuesta del SRI', 'informacionAdicional': e.__class__.__name__, 'tipo': ''}]
    estado = str(getattr(respuesta, 'estado', '') or '')
    mensajes = []
    for comp in _lista(getattr(getattr(respuesta, 'comprobantes', None), 'comprobante', None)):
        mensajes.extend(_mensajes(comp))
    if estado == 'RECIBIDA':
        return 'recibida', mensajes
    codigos = {m['identificador'] for m in mensajes}
    if codigos & YA_RECIBIDO:
        return 'ya_recibida', mensajes
    if SECUENCIAL_YA_REGISTRADO in codigos:
        return 'secuencial', mensajes
    return 'devuelta', mensajes


def _autorizacion(comprobante):
    """Primera autorización definitiva (AUTORIZADO / NO AUTORIZADO) o None si aún no hay respuesta."""
    url = URL_SRI[comprobante.environment_type] + 'AutorizacionComprobantesOffline?wsdl'
    try:
        respuesta = _cliente(url, TIEMPO_AUTORIZACION).service.autorizacionComprobante(comprobante.access_code)
    except Exception as e:
        logger.warning('Autorización SRI sin respuesta para %s: %s', comprobante.access_code, e.__class__.__name__)
        return None
    autorizaciones = _lista(getattr(getattr(respuesta, 'autorizaciones', None), 'autorizacion', None))
    for aut in autorizaciones:
        if str(getattr(aut, 'estado', '')) == 'AUTORIZADO':
            return aut
    for aut in autorizaciones:
        if str(getattr(aut, 'estado', '')) in ('NO AUTORIZADO', 'RECHAZADO'):
            return aut
    return None


# ------------------------------------------------------------------ fase 2: enviar y consultar

def _registrar_error(comprobante, etapa, detalle):
    from core.pos.utilities.sri import SRI
    SRI().create_voucher_errors(comprobante, {'stage': etapa, 'error': detalle})


def _guardar_autorizado(comprobante, aut):
    """XML autorizado (formato <autorizacion> con el comprobante en CDATA) y estado AUTORIZADA."""
    raiz = etree.Element('autorizacion')
    etree.SubElement(raiz, 'estado').text = str(aut.estado)
    etree.SubElement(raiz, 'numeroAutorizacion').text = str(getattr(aut, 'numeroAutorizacion', '') or comprobante.access_code)
    fecha = getattr(aut, 'fechaAutorizacion', None) or timezone.now()
    etree.SubElement(raiz, 'fechaAutorizacion').text = timezone.localtime(fecha).strftime('%d/%m/%Y %H:%M:%S') if timezone.is_aware(fecha) else fecha.strftime('%d/%m/%Y %H:%M:%S')
    etree.SubElement(raiz, 'ambiente').text = str(getattr(aut, 'ambiente', '') or '')
    etree.SubElement(raiz, 'comprobante').text = etree.CDATA(str(getattr(aut, 'comprobante', '') or comprobante.xml_signed))
    contenido = etree.tostring(raiz, encoding='UTF-8', xml_declaration=True)
    comprobante.xml_authorized.save(f'xml/{comprobante.receipt.get_name_xml()}_{comprobante.access_code}.xml', ContentFile(contenido), save=False)
    comprobante.authorization_date = fecha
    comprobante.status = AUTORIZADA
    type(comprobante).all_companies.filter(pk=comprobante.pk).update(
        xml_authorized=comprobante.xml_authorized.name, authorization_date=fecha, status=AUTORIZADA)


def _aplicar_autorizacion(comprobante, aut):
    estado = str(aut.estado)
    if estado == 'AUTORIZADO':
        _guardar_autorizado(comprobante, aut)
        return {'resp': True, 'estado': AUTORIZADA, 'mensaje': f'{_nombre(comprobante).capitalize()} {_autorizado(comprobante)} por el SRI.'}
    mensajes = _mensajes(aut)
    comprobante.status = NO_AUTORIZADA
    type(comprobante).all_companies.filter(pk=comprobante.pk).update(status=NO_AUTORIZADA)
    _registrar_error(comprobante, 'xml_authorized', {'access_code': comprobante.access_code, 'stage': estado, 'errors': mensajes})
    return {'resp': False, 'estado': NO_AUTORIZADA,
            'error': f'El SRI no autorizó {_la(comprobante)}: {_texto_mensajes(mensajes)}. Corrige los datos y '
                     'reenvíala desde el listado: se conservan el número y la clave de acceso.'}


def _en_proceso(comprobante):
    return {'resp': True, 'estado': EN_PROCESO, 'en_proceso': True,
            'mensaje': f'El SRI recibió {_la(comprobante)} y aún lo está autorizando. Quedó guardado como «En proceso en el SRI»: '
                       'consulta su estado en el listado. No lo vuelvas a emitir.'}


def _procesar(comprobante, esperas):
    """Con la fila del comprobante bloqueada: consulta, envía si hace falta y aplica la respuesta."""
    if comprobante.status == EN_PROCESO:
        aut = _autorizacion(comprobante)
        if aut is not None:
            return _aplicar_autorizacion(comprobante, aut)
    resultado, mensajes = _recepcion(comprobante)
    if resultado == 'devuelta':
        comprobante.status = DEVUELTA
        type(comprobante).all_companies.filter(pk=comprobante.pk).update(status=DEVUELTA)
        _registrar_error(comprobante, 'xml_validation', {'access_code': comprobante.access_code, 'errors': mensajes})
        return {'resp': False, 'estado': DEVUELTA,
                'error': f'El SRI devolvió {_la(comprobante)}: {_texto_mensajes(mensajes)}. Corrige los datos y reenvíalo '
                         'desde el listado: se conservan el número y la clave de acceso.'}
    if resultado == 'secuencial':
        comprobante.status = SECUENCIAL_REGISTRADO
        type(comprobante).all_companies.filter(pk=comprobante.pk).update(status=SECUENCIAL_REGISTRADO)
        _registrar_error(comprobante, 'xml_validation', {'access_code': comprobante.access_code, 'errors': mensajes})
        return {'resp': False, 'estado': SECUENCIAL_REGISTRADO,
                'error': f'El SRI ya tiene registrado el número {comprobante.voucher_number_full} con otra clave de acceso '
                         '(por ejemplo, emitido desde otro sistema). Revisa la numeración en «Configuración de facturación» '
                         'y escribe a soporte antes de volver a emitir.'}
    # recibida, ya recibida o sin respuesta: el SRI lo tiene o pudo tenerlo; nunca se deshace
    ahora = timezone.now()
    comprobante.status = EN_PROCESO
    comprobante.sri_sent_at = comprobante.sri_sent_at or ahora
    type(comprobante).all_companies.filter(pk=comprobante.pk).update(status=EN_PROCESO, sri_sent_at=comprobante.sri_sent_at)
    for espera in esperas:
        time.sleep(espera)
        aut = _autorizacion(comprobante)
        if aut is not None:
            return _aplicar_autorizacion(comprobante, aut)
    return _en_proceso(comprobante)


def _ejecutar(comprobante, esperas):
    Modelo = type(comprobante)
    with transaction.atomic():
        # Bloquea este comprobante (no la numeración ni el cupo): dos envíos a la vez no se pisan. Al reenviar una retención
        # o liquidación devuelta o no autorizada, _no_se_reenvia bloquea también su compra hasta el final del envío.
        actual = Modelo.all_companies.select_for_update().get(pk=comprobante.pk)
        motivo = _no_se_reenvia(actual) if actual.status in (DEVUELTA, NO_AUTORIZADA) else ''
        if actual.status in AUTORIZADOS:
            resultado = {'resp': True, 'estado': actual.status, 'mensaje': 'Ya estaba autorizada por el SRI.'}
        elif actual.status == ANULADA:
            resultado = {'resp': False, 'estado': ANULADA, 'error': 'Este comprobante está anulado.'}
        elif actual.status == SECUENCIAL_REGISTRADO:
            resultado = {'resp': False, 'estado': SECUENCIAL_REGISTRADO,
                         'error': f'El SRI ya tiene registrado el número {actual.voucher_number_full} con otra clave de acceso. '
                                  'Escribe a soporte antes de volver a emitir.'}
        elif motivo:
            resultado = {'resp': False, 'estado': actual.status, 'error': motivo}
        else:
            if not actual.xml_signed or actual.status in (DEVUELTA, NO_AUTORIZADA):
                preparar(actual)   # misma fecha y clave; el XML refleja los datos corregidos
            resultado = _procesar(actual, esperas)
    comprobante.refresh_from_db()
    if comprobante.status == AUTORIZADA:
        _despues_de_autorizar(comprobante)
    return resultado


def _no_se_reenvia(comprobante):
    """Motivo para no reenviar una retención o liquidación devuelta o no autorizada (vacío si se puede reenviar).

    Esas no cuentan como vigentes, así que mientras tanto su compra pudo recibir otra vigente (retenciones.crear y
    liquidaciones.crear lo permiten) o pasar a nota de crédito del proveedor, 04 (X-R1). Reenviarla dejaría dos
    autorizadas sobre la misma compra (la cuenta por pagar abonaría las dos) o una retención sobre una 04. La compra se
    lee bloqueada, como en crear() y en compras.completar_datos(). Nada se anula ni se cambia.
    """
    modelo = comprobante._meta.model_name
    if modelo == 'creditnote':
        return _no_se_reenvia_nota_credito(comprobante)
    if modelo == 'guiaremision':
        return _no_se_reenvia_guia(comprobante)
    if modelo not in ('retencion', 'liquidacioncompra') or not comprobante.purchase_id:
        return ''
    from core.comprobantes import liquidaciones, retenciones
    from core.pos.compras import admite_retencion
    from core.pos.models import Purchase
    # NO KEY: choca con el FOR UPDATE de crear() y completar_datos(), pero no frena los INSERT con FK a la compra
    compra = Purchase.all_companies.select_for_update(no_key=True).get(pk=comprobante.purchase_id,
                                                                       company_id=comprobante.company_id)
    if modelo == 'retencion' and not admite_retencion(compra):
        return (f'La compra #{compra.pk} es una nota de crédito del proveedor (04): sobre ella no se emite comprobante de '
                f'retención, así que {_la(comprobante)} no se reenvió al SRI. No se anuló ni se cambió nada.')
    if modelo == 'liquidacioncompra' and compra.tipo_comprobante not in ('', '03'):
        # «Completar datos» la tipificó mientras la liquidación estaba devuelta; autorizarla dejaría una liquidación sobre una 04
        # (o sobre otro comprobante), porque al autorizar solo se pone 03 a las compras sin tipo.
        return (f'La compra #{compra.pk} ya es un comprobante {compra.tipo_comprobante} ({compra.get_tipo_comprobante_display()}) y no '
                f'una compra pendiente de liquidar, así que {_la(comprobante)} no se reenvió al SRI. No se anuló ni se cambió nada.')
    if modelo == 'retencion' and comprobante.cod_doc_sustento == '03':
        from core.comprobantes.models import LiquidacionCompra
        numero = (comprobante.num_doc_sustento or '').replace('-', '')
        anulada = next((l for l in LiquidacionCompra.all_companies.filter(company_id=comprobante.company_id, purchase_id=compra.pk,
                                                                         anulado_sri_fecha__isnull=False)
                        if (l.voucher_number_full or '').replace('-', '') == numero), None)
        if anulada is not None:
            return (f'La liquidación {anulada.voucher_number_full}, sustento de {_la(comprobante)}, está anulada en el SRI, así que '
                    f'la retención no se reenvió. Elimínala y, si corresponde, emite otra sobre la liquidación vigente. No se anuló '
                    'ni se cambió nada.')
    no_cuentan = retenciones.NO_CUENTAN if modelo == 'retencion' else liquidaciones.NO_CUENTAN
    # el filtro de retencion_vigente / liquidacion_vigente, con la empresa explícita como la compra
    otra = (type(comprobante).all_companies.filter(company_id=comprobante.company_id, purchase_id=compra.pk,
                                                   anulado_sri_fecha__isnull=True)
            .exclude(status__in=no_cuentan).exclude(pk=comprobante.pk).first())
    if otra is not None:
        return (f'La compra #{compra.pk} ya tiene {_la(otra)} vigente ({otra.get_status_display()}), así que '
                f'{_la(comprobante)} no se reenvió al SRI. No se anuló ni se cambió nada.')
    return ''


def _venta_bloqueada(comprobante):
    from core.pos.models import Sale
    # NO KEY: como la compra en _no_se_reenvia; no frena los INSERT con FK a la venta.
    return Sale.all_companies.select_for_update(no_key=True).get(pk=comprobante.sale_id, company_id=comprobante.company_id)


def _no_se_reenvia_nota_credito(nota):
    """Motivo para no reenviar una nota de crédito devuelta o no autorizada: su factura se anuló en el SRI, u otra nota
    vigente ya acreditó esas líneas (la devuelta no cuenta como vigente, así que se pudo emitir otra; reenviarla acreditaría
    dos veces). Nada se anula ni se cambia."""
    from django.db.models import Sum
    from core.pos.models import CreditNoteDetail
    from core.pos.notas_credito import NO_CUENTAN
    venta = _venta_bloqueada(nota)
    if venta.anulado_sri_fecha is not None:
        return (f'La factura {venta.voucher_number_full} está anulada en el SRI, así que la nota de crédito {nota.voucher_number_full} '
                'no se reenvió. No se anuló ni se cambió nada.')
    acreditado = {f['sale_detail_id']: f['cantidad'] or 0 for f in
                  CreditNoteDetail.all_companies.filter(sale_detail__sale_id=venta.pk, credit_note__company_id=nota.company_id,
                                                        credit_note__anulado_sri_fecha__isnull=True)
                  .exclude(credit_note__status__in=NO_CUENTAN).exclude(credit_note_id=nota.pk)
                  .values('sale_detail_id').annotate(cantidad=Sum('cant'))}
    for d in CreditNoteDetail.all_companies.filter(credit_note_id=nota.pk).select_related('sale_detail__product'):
        if acreditado.get(d.sale_detail_id, 0) + d.cant > d.sale_detail.cant:
            return (f'Otra nota de crédito vigente ya acreditó «{d.sale_detail.product.name}» de la factura {venta.voucher_number_full}, '
                    f'así que la nota de crédito {nota.voucher_number_full} no se reenvió al SRI: la acreditaría dos veces. '
                    'No se anuló ni se cambió nada.')
    return ''


def _no_se_reenvia_guia(guia):
    """Motivo para no reenviar una guía devuelta o no autorizada: su factura se anuló en el SRI, u otra guía vigente ya
    trasladó esas cantidades. Nada se anula ni se cambia."""
    from django.db.models import Sum
    from core.comprobantes.guias import NO_CUENTAN
    from core.comprobantes.models import GuiaDetalle
    venta = _venta_bloqueada(guia)
    if venta.anulado_sri_fecha is not None:
        return (f'La factura {venta.voucher_number_full} está anulada en el SRI, así que la guía de remisión {guia.voucher_number_full} '
                'no se reenvió. No se anuló ni se cambió nada.')
    trasladado = {f['sale_detail_id']: f['cantidad'] or 0 for f in
                  GuiaDetalle.all_companies.filter(sale_detail__sale_id=venta.pk, guia__company_id=guia.company_id,
                                                   guia__anulado_sri_fecha__isnull=True)
                  .exclude(guia__status__in=NO_CUENTAN).exclude(guia_id=guia.pk)
                  .values('sale_detail_id').annotate(cantidad=Sum('cantidad'))}
    for d in GuiaDetalle.all_companies.filter(guia_id=guia.pk).select_related('sale_detail__product'):
        if trasladado.get(d.sale_detail_id, 0) + d.cantidad > d.sale_detail.cant:
            return (f'Otra guía vigente ya trasladó «{d.sale_detail.product.name}» de la factura {venta.voucher_number_full}, así que '
                    f'la guía {guia.voucher_number_full} no se reenvió al SRI: ampararía dos veces el traslado. No se anuló ni se cambió nada.')
    return ''


def _destinatario(comprobante):
    """Quien recibe el comprobante por correo, con la forma de un cliente de ventas (send_email_invoice, user.names,
    user.email): el cliente de la factura o de la nota de crédito, o el de get_destinatario() en los adicionales."""
    if comprobante._meta.model_name == 'creditnote':
        return comprobante.sale.client
    if hasattr(comprobante, 'get_destinatario'):
        # Comprobantes adicionales (retención…): el destinatario no es un cliente de ventas.
        from types import SimpleNamespace
        nombre, correo, enviar = comprobante.get_destinatario()
        return SimpleNamespace(send_email_invoice=enviar, user=SimpleNamespace(names=nombre, email=correo))
    return comprobante.client


def _despues_de_autorizar(comprobante):
    """RIDE, nota de crédito sobre la factura, señal comprobante_autorizado y correo.

    Sus fallos no cambian el estado autorizado. _ejecutar la vuelve a llamar cuando se reenvía o consulta un comprobante
    que ya estaba AUTORIZADA (no si ya se envió por correo): los receptores de la señal deben ser idempotentes
    (core/pos/senales_comprobantes.py).
    """
    from core.pos.utilities.sri import SRI
    try:
        comprobante.generate_pdf_authorized()
        type(comprobante).all_companies.filter(pk=comprobante.pk).update(pdf_authorized=comprobante.pdf_authorized.name)
    except Exception as e:
        logger.exception('RIDE no generado para %s', comprobante.access_code)
        _registrar_error(comprobante, 'xml_authorized', f'Autorizada, pero no se pudo generar el RIDE ({e.__class__.__name__}).')
    if comprobante._meta.model_name == 'creditnote':
        from core.pos.notas_credito import actualizar_factura
        actualizar_factura(comprobante.sale_id)
    cliente = _destinatario(comprobante)
    # Ajustes de otros módulos (cuentas por cobrar y por pagar…), ya con el RIDE y la factura de la nota actualizados.
    # Un receptor que falla queda en «Errores de comprobantes»: el comprobante sigue autorizado y el correo sale igual.
    for receptor, resultado in comprobante_autorizado.send_robust(sender=type(comprobante), comprobante=comprobante):
        if isinstance(resultado, Exception):
            logger.exception('Ajuste posterior (%s) fallido para %s', getattr(receptor, '__qualname__', receptor),
                             comprobante.access_code, exc_info=resultado)
            _registrar_error(comprobante, 'xml_authorized',
                             f'Autorizada, pero un ajuste posterior quedó pendiente ({resultado.__class__.__name__}).')
    SRI().notify_by_email(instance=comprobante, company=comprobante.company, client=cliente)


def emitir(comprobante):
    """Envía (o reenvía) el comprobante; si ya está en proceso, solo consulta. Respuesta para la vista."""
    from core.suscripciones import cupo
    if comprobante.status == EN_PROCESO:
        resultado = _ejecutar(comprobante, ESPERAS_AL_CONSULTAR)
        cupo.cerrar_segun_estado(comprobante)
    else:
        resultado = cupo.emitir_con_cupo(comprobante, lambda: _ejecutar(comprobante, ESPERAS_AL_EMITIR))
    if resultado.get('resp') and comprobante.status in AUTORIZADOS:
        resultado['print_url'] = comprobante.get_pdf_authorized()
    return resultado


def reenviar_correo(comprobante):
    """Reenvío explícito del XML autorizado y el RIDE a su destinatario (acción del listado). No consulta ni envía nada
    al SRI y no cambia el comprobante: solo marca «enviada por correo» si el correo sale (SRI.notify_by_email, que
    también rechaza los anulados en el SRI y los que aún no tienen XML autorizado y RIDE)."""
    from core.pos.utilities.sri import SRI
    if comprobante.status not in AUTORIZADOS:
        return {'resp': False, 'error': f'Solo se reenvían por correo los comprobantes autorizados por el SRI; '
                                        f'{_la(comprobante)} está «{comprobante.get_status_display()}».'}
    return SRI().notify_by_email(instance=comprobante, company=comprobante.company, client=_destinatario(comprobante))


CON_ERROR = (DEVUELTA, NO_AUTORIZADA, SECUENCIAL_REGISTRADO)


def _causa(registro):
    """Texto de un registro de «Errores de comprobantes»: los mensajes del SRI o el detalle guardado."""
    detalle = registro.get('error') if isinstance(registro, dict) else registro
    if isinstance(detalle, dict):
        try:
            return _texto_mensajes(detalle.get('errors') or [])
        except (KeyError, TypeError):
            pass
    return str(detalle or 'sin detalle')[:500]


def ultimos_errores(comprobantes):
    """{pk: causa} del último error registrado de cada comprobante devuelto, no autorizado o con el secuencial ya
    registrado, en UNA consulta para todo el listado. Los errores se guardan por número, secuencia y ambiente
    (_registrar_error); la consulta va por el gestor de la empresa activa."""
    from core.pos.models import VoucherErrors
    claves = {(c.receipt_id, c.voucher_number_full, c.environment_type): c.pk for c in comprobantes if c.status in CON_ERROR}
    if not claves:
        return {}
    causas = {}
    for e in (VoucherErrors.objects.filter(receipt_id__in={k[0] for k in claves}, reference__in={k[1] for k in claves})
              .order_by('-id').values_list('receipt_id', 'reference', 'environment_type', 'errors')):
        pk = claves.get(e[:3])
        if pk is not None and pk not in causas:
            causas[pk] = _causa(e[3])
    return causas


def consultar_pendientes(limite=200):
    """Para la tarea periódica: comprobantes en proceso o firmados sin enviar (todas las empresas)."""
    from core.comprobantes.models import GuiaRemision, LiquidacionCompra, NotaDebito, Retencion
    from core.pos.models import CreditNote, Sale
    from core.tenancy.context import company_context, platform_scope
    resumen = {'consultados': 0, 'autorizados': 0, 'pendientes': 0, 'con_error': 0}
    hace_un_rato = timezone.now() - timedelta(minutes=2)
    for Modelo in (Sale, CreditNote, Retencion, LiquidacionCompra, NotaDebito, GuiaRemision):
        with platform_scope():   # la lista abarca todas las empresas; cada comprobante se procesa en la suya
            pendientes = list(Modelo.all_companies.select_related('company')
                              .filter(create_electronic_invoice=True)
                              .filter(models_q_pendientes(hace_un_rato))
                              .order_by('pk')[:limite])
        for comprobante in pendientes:
            resumen['consultados'] += 1
            try:
                with company_context(comprobante.company):
                    resultado = emitir(comprobante)
            except Exception:
                logger.exception('Consulta SRI fallida para %s', comprobante.pk)
                resumen['con_error'] += 1
                continue
            if comprobante.status in AUTORIZADOS:
                resumen['autorizados'] += 1
            elif resultado.get('resp'):
                resumen['pendientes'] += 1
            else:
                resumen['con_error'] += 1
    return resumen


def models_q_pendientes(antes_de):
    from django.db.models import Q
    # En proceso (siempre) o firmados que no llegaron a enviarse (la petición murió tras confirmar la venta).
    return Q(status=EN_PROCESO) | Q(status=SIN_ENVIAR, xml_signed__isnull=False, sri_sent_at__isnull=True, signed_at__lt=antes_de)
