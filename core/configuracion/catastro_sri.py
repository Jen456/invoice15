"""Establecimientos de un RUC en el catastro público del SRI (solo lectura), para «Numeración → Traer establecimientos del
SRI» (piloto FPA_NUMERACION_PILOTO).

- Servicio: GET {URL_CATASTRO}?numeroRuc=<RUC>. Devuelve una lista JSON con numeroEstablecimiento, nombreFantasiaComercial,
  tipoEstablecimiento, direccionCompleta, estado (ABIERTO / CERRADO) y matriz (SI / NO); 204 = sin datos.
- Sin cabecera User-Agent de navegador el SRI no responde: se manda una. Tiempo máximo TIEMPO segundos.
- Solo se consulta el RUC de la empresa activa (la vista nunca acepta otro). Caché breve (CACHE_SEGUNDOS) por RUC, solo de
  respuestas buenas; si la caché no está disponible se consulta igual.
- Las pruebas automáticas NUNCA llaman al SRI real: simulan _pedir().
"""
import logging

import requests
from django.core.cache import cache
from django.db import IntegrityError, transaction

from core.pos.models import BillingSetup, EmissionPoint, Establishment, codigo_sri
from core.tenancy.models import audit

log = logging.getLogger(__name__)

URL_CATASTRO = ('https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet/rest/Establecimiento/'
                'consultarPorNumeroRuc')
CABECERAS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                   'Chrome/131.0 Safari/537.36'),
    'Accept': 'application/json, text/plain, */*',
}
TIEMPO = 8
CACHE_SEGUNDOS = 300
DIRECCION_MAX = Establishment._meta.get_field('address').max_length
SIN_DIRECCION = 'Dirección no registrada en el SRI'

# Mensajes exactos (contrato en entregas/facturaporaqui/HANDOFF.md).
MENSAJES = {
    'sri_tiempo': 'El SRI no respondió a tiempo. Intenta de nuevo en unos minutos.',
    'sri_conexion': 'No se pudo conectar con el SRI. Revisa tu conexión e intenta de nuevo en unos minutos.',
    'sri_respuesta': 'El SRI respondió con un error (código {codigo}). Intenta de nuevo más tarde.',
    'sri_formato': 'El SRI devolvió una respuesta que no se pudo leer. Intenta de nuevo más tarde.',
    'sri_ruc': 'El RUC de la empresa no es válido: corrígelo en los datos de la empresa antes de consultar el SRI.',
    'sri_sin_datos': 'El SRI no tiene establecimientos registrados para el RUC {ruc}.',
    'sri_cerrado': 'El SRI lo registra como CERRADO: los comprobantes emitidos desde él serán rechazados.',
    'sri_existe': 'Ya está registrado en FacturaPorAquí.',
    'sri_nada_elegido': 'Marca al menos un establecimiento para crearlo.',
    'sri_no_listado': 'El establecimiento {codigo} no está en la lista del SRI para tu RUC; vuelve a consultarla.',
    'sri_creados': 'Establecimientos creados desde el SRI: {codigos} (cada uno con su punto de emisión 001).',
    'sri_concurrente': 'Otro envío creó establecimientos al mismo tiempo y este no se aplicó. Vuelve a consultar la lista.',
    'sri_ya_existian': 'Ya existían y no se tocaron: {codigos}.',
}


class ErrorSRI(Exception):
    """La consulta al SRI falló (mensaje para el usuario y código para el frontend)."""

    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo = codigo


def _pedir(ruc):
    """La única llamada de red (las pruebas la simulan)."""
    return requests.get(URL_CATASTRO, params={'numeroRuc': ruc}, headers=CABECERAS, timeout=TIEMPO)


def _texto(valor):
    return ' '.join(str(valor or '').split())


def normalizar(item):
    """Un establecimiento del SRI en el formato de FacturaPorAquí, o None si no trae un código válido."""
    if not isinstance(item, dict):
        return None
    numero = _texto(item.get('numeroEstablecimiento'))
    codigo = numero.zfill(3) if numero.isdigit() and len(numero) <= 3 else ''
    try:
        codigo_sri(codigo)
    except Exception:   # noqa: BLE001 - código ausente, 000 o con letras: se descarta
        return None
    estado = _texto(item.get('estado')).upper()
    nombre = _texto(item.get('nombreFantasiaComercial'))
    return {
        'codigo': codigo,
        'nombre_comercial': nombre or None,   # solo referencia en la lista: no se guarda
        'tipo': _texto(item.get('tipoEstablecimiento')) or None,
        'direccion': _texto(item.get('direccionCompleta'))[:DIRECCION_MAX] or None,
        'estado': estado or None,
        'abierto': estado == 'ABIERTO',
        'matriz': _texto(item.get('matriz')).upper() == 'SI',
    }


def consultar(ruc):
    """Establecimientos del RUC en el SRI (lista ordenada por código; vacía si el SRI no tiene datos). ErrorSRI si falla."""
    ruc = str(ruc or '').strip()
    if not (len(ruc) == 13 and ruc.isascii() and ruc.isdigit()):
        raise ErrorSRI('sri_ruc', MENSAJES['sri_ruc'])
    clave = f'fpa:catastro-sri:{ruc}'
    try:
        guardado = cache.get(clave)
    except Exception:   # noqa: BLE001 - sin caché se consulta igual
        guardado = None
    if guardado is not None:
        return guardado
    try:
        respuesta = _pedir(ruc)
    except requests.Timeout:
        raise ErrorSRI('sri_tiempo', MENSAJES['sri_tiempo']) from None
    except requests.RequestException:
        raise ErrorSRI('sri_conexion', MENSAJES['sri_conexion']) from None
    if respuesta.status_code == 204:
        lista = []
    elif respuesta.status_code != 200:
        log.warning('Catastro del SRI: HTTP %s', respuesta.status_code)
        raise ErrorSRI('sri_respuesta', MENSAJES['sri_respuesta'].format(codigo=respuesta.status_code))
    else:
        try:
            datos = respuesta.json() if (respuesta.content or b'').strip() else []
        except ValueError:
            raise ErrorSRI('sri_formato', MENSAJES['sri_formato']) from None
        if not isinstance(datos, list):
            raise ErrorSRI('sri_formato', MENSAJES['sri_formato'])
        lista = {}
        for item in datos:
            normal = normalizar(item)
            if normal is not None:
                lista.setdefault(normal['codigo'], normal)
        lista = [lista[c] for c in sorted(lista)]
    try:
        cache.set(clave, lista, CACHE_SEGUNDOS)
    except Exception:   # noqa: BLE001
        pass
    return lista


def lista_para(company):
    """Establecimientos del SRI del RUC de la empresa, marcando los que ya existen en FacturaPorAquí y cuáles van marcados
    por defecto (los abiertos que no existen; los cerrados van desmarcados y con aviso)."""
    existentes = set(Establishment.all_companies.filter(company=company).values_list('code', flat=True))
    filas = []
    for e in consultar(company.ruc):
        existe = e['codigo'] in existentes
        filas.append({**e, 'existe': existe, 'marcado': e['abierto'] and not existe,
                      'aviso': MENSAJES['sri_existe'] if existe else (None if e['abierto'] else MENSAJES['sri_cerrado'])})
    return filas


def crear_desde_sri(request, codigos):
    """Crea los establecimientos elegidos con su dirección del SRI y su punto 001. El nombre comercial del SRI NO se copia
    (decisión del 01/12/2026): cambiaría el nombre del RIDE sin que el usuario lo pida; la lista lo muestra como referencia
    y el usuario lo pone, si quiere, en «Locales y puntos de emisión». Los ya existentes no se tocan. Todo en una
    transacción, con la fila de configuración de la empresa bloqueada (dos envíos a la vez se ordenan). Devuelve
    (creados, ya_existian) como listas de códigos."""
    company = request.company
    pedidos = sorted({str(c or '').strip() for c in codigos if str(c or '').strip()})
    if not pedidos:
        raise ErrorSRI('sri_nada_elegido', MENSAJES['sri_nada_elegido'])
    del_sri = {e['codigo']: e for e in consultar(company.ruc)}
    for codigo in pedidos:
        if codigo not in del_sri:
            raise ErrorSRI('sri_no_listado', MENSAJES['sri_no_listado'].format(codigo=codigo[:10]))
    from core.configuracion.servicios import obtener_setup
    obtener_setup(company)   # la fila que se bloquea existe antes de la transacción
    creados, ya = [], []
    try:
        with transaction.atomic():
            BillingSetup.all_companies.select_for_update().get(company=company)
            existentes = set(Establishment.all_companies.filter(company=company).values_list('code', flat=True))
            for codigo in pedidos:
                if codigo in existentes:
                    ya.append(codigo)
                    continue
                e = del_sri[codigo]
                est = Establishment(company=company, code=codigo, address=e['direccion'] or SIN_DIRECCION)
                est.save()
                punto = EmissionPoint(company=company, establishment=est, code='001')
                punto.save()
                audit(request, 'billing_point_change', company=company, establecimiento=codigo, accion='agregar',
                      origen='sri', estado_sri=e['estado'])
                audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar',
                      origen='sri')
                creados.append(codigo)
    except IntegrityError:
        raise ErrorSRI('sri_concurrente', MENSAJES['sri_concurrente']) from None
    return creados, ya
