"""«Configuración → Numeración» (piloto FPA_NUMERACION_PILOTO): una sola pantalla para la numeración de todos los
establecimientos, puntos y documentos de la empresa, con guardado en lote.

Hasta ahora la numeración se configuraba en tres sitios (asistente paso 3: punto predeterminado, factura y nota de crédito;
«Otros comprobantes»: punto predeterminado y ambiente actual; «Locales y puntos»: un punto × un documento × un ambiente por
envío). Para las empresas del piloto esos tres sitios llevan aquí; fuera del piloto nada cambia.

Reglas (no se duplican: todo pasa por core/configuracion/servicios.py):
- El usuario escribe el PRÓXIMO número a emitir (solo el número; el prefijo est-pto es fijo). Se guarda como siempre:
  Receipt.sequence = último usado = próximo − 1, con configurar_secuencia (próximo 1 = modo «nuevo», origen `nuevo`;
  próximo N > 1 = modo «otro_sistema» con último N − 1, origen `otro_sistema`). El próximo nunca baja de
  servicios.ultimo_minimo() + 1 (lo ya alcanzado o emitido) y una serie usada no se reinicia.
- Guardado en lote: un envío con todas las celdas → revisión (resumen legible y errores por celda, sin guardar nada) →
  confirmación única que aplica todo en UNA transacción (todo o nada) y vuelve a validar con las filas bloqueadas.
  Repetir el mismo envío no cambia nada (las celdas iguales a lo guardado no son cambios).
- Confirmación: con la configuración de facturación ya confirmada (paso 5), cada numeración se configura y confirma en un
  paso (servicios.configurar_y_confirmar: lo mismo que «Locales y puntos» y «Otros comprobantes»; con la factura, también el
  ticket). Mientras el asistente no esté confirmado, las numeraciones quedan configuradas sin confirmar (confirmed_at
  None, como el paso 3) y el paso 5 confirma las del punto predeterminado, como siempre; si el lote toca la factura o la
  nota de crédito del punto predeterminado en el ambiente actual, el paso 3 queda hecho.
- Auditoría por secuencia: billing_sequence_change (configurar_secuencia) y billing_setup_confirm (al confirmar).
"""
import re

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max

from core.configuracion import servicios as sv
from core.pos.choices import ENVIRONMENT_TYPE
from core.pos.models import MAX_SECUENCIAL, BillingSetup, EmissionPoint, Establishment, Receipt

URL = '/configuracion/numeracion/'
URL_ESTADO = URL + 'estado.json'
URL_SRI = URL + 'sri/'
URL_SRI_JSON = URL + 'sri.json'

# Documentos con numeración propia, en el orden de las columnas. El ticket de venta sigue a la factura.
TIPOS = ((sv.FACTURA, 'Factura'), (sv.NOTA_CREDITO, 'Nota de crédito'), (sv.RETENCION, 'Retención'),
         (sv.LIQUIDACION, 'Liquidación de compra'), (sv.NOTA_DEBITO, 'Nota de débito'), (sv.GUIA, 'Guía de remisión'))
NOMBRE_TIPO = dict(TIPOS)
ORDEN_TIPO = {t: i for i, (t, _) in enumerate(TIPOS)}
ESTADOS = {'sin_configurar': 'Sin configurar', 'por_confirmar': 'Por confirmar', 'confirmada': 'Confirmada',
           'en_uso': 'En uso'}
ORIGENES = {'nuevo': 'Nuevo', 'otro_sistema': 'Otro sistema', 'existente': 'Anterior al asistente'}
# c-<id del punto>-<tipo>; el valor que mostraba la pantalla va en o-<id>-<tipo>. Solo dígitos ASCII, sin ceros a la izquierda.
CAMPO = re.compile(r'^c-([1-9][0-9]{0,9})-([0-9]{2})$', re.ASCII)
ORIGINAL = re.compile(r'^o-([1-9][0-9]{0,9})-([0-9]{2})$', re.ASCII)

# Mensajes exactos (contrato en entregas/facturaporaqui/HANDOFF.md).
MENSAJES = {
    'no_disponible': 'La pantalla «Numeración» aún no está disponible para esta empresa.',
    'usa_numeracion': 'La numeración de tus establecimientos y puntos se configura ahora en «Numeración».',
    'proximo_formato': 'Escribe solo el número (por ejemplo 10): el prefijo {prefijo} ya está puesto.',
    'proximo_rango': 'El próximo número debe estar entre 1 y 999999999.',
    'proximo_retroceso': 'Esta numeración ya llegó a {ultimo}: el próximo número no puede ser menor que {minimo}.',
    'punto_inactivo': 'El punto de emisión {punto} está inactivo: actívalo en «Locales y puntos de emisión» para configurarlo.',
    'tipo_desconocido': 'Ese documento no se configura aquí.',
    'confirmar_lote': 'Marca la confirmación de los números revisados.',
    'sin_cambios': 'No hay cambios: la numeración ya está así.',
    'revision': 'Vas a configurar {cantidad} en {ambiente}:',
    'revision_confirma': 'Al confirmar quedarán listas para emitir.',
    'revision_sin_confirmar': ('Quedarán configuradas, por confirmar: termina el asistente de configuración (paso 5) para '
                               'emitir con ellas.'),
    'revision_ticket': 'El ticket de venta de cada punto sigue a su factura.',
    'revision_errores': 'Revisa {cantidad}: no se guardó nada.',
    'guardado': 'Numeración guardada en {ambiente}: {cantidad}.',
    'paso_3_listo': 'Numeración del punto predeterminado lista. Sigue con el paso 4 del asistente (firma electrónica y ambiente).',
    'cambio_concurrente': 'No se guardó nada: {mensaje} Vuelve a revisar los números.',
    'envio_simultaneo': 'Otro envío guardó cambios al mismo tiempo y este no se aplicó. Vuelve a revisar los números.',
    'revision_paso_3': ('Al confirmar, la numeración de factura y nota de crédito del punto predeterminado queda lista '
                        'para seguir con el paso 4 del asistente.'),
    'punto_agregado': 'Punto de emisión {punto} agregado.',
}


class NoEncontrado(Exception):
    """El envío nombra un punto que no es de la empresa activa (o no existe): 404."""


class LoteSimultaneo(Exception):
    """Otro envío creó a la vez las mismas filas (restricción única): no se guardó nada; hay que volver a revisar."""


class ErrorLote(Exception):
    """El lote tiene errores; no se guardó nada. `revision` lleva los errores por celda."""

    def __init__(self, revision):
        super().__init__(MENSAJES['revision_errores'].format(cantidad=cantidad(len(revision['errores']))))
        self.revision = revision


def cantidad(n):
    return f'{n} numeración' if n == 1 else f'{n} numeraciones'


# ---------------------------------------------------------------- piloto

def numeracion_habilitada(company):
    """La empresa usa la pantalla «Numeración»: FPA_NUMERACION_PILOTO es «*» (todas) o incluye su RUC. Misma regla que el
    piloto de «Diseño de factura» (core/configuracion/diseno.py): un RUC de la lista que comparte otra empresa no habilita."""
    if company is None:
        return False
    lista = {str(x).strip() for x in getattr(settings, 'FPA_NUMERACION_PILOTO', None) or [] if str(x).strip()}
    if '*' in lista:
        return True
    if not company.ruc or company.ruc not in lista:
        return False
    from core.pos.models import Company
    return not Company.objects.filter(ruc=company.ruc).exclude(pk=company.pk).exists()


# ---------------------------------------------------------------- lectura

def ambiente_de(valor, company):
    """Ambiente pedido (1 PRUEBAS, 2 PRODUCCIÓN) o, si no viene o no vale, el actual de la empresa."""
    texto = str(valor or '').strip()
    return int(texto) if texto in ('1', '2') else company.environment_type


def maximos_usados(company):
    """({receipt_id: mayor secuencial registrado}, {receipt_id con comprobantes}) de toda la empresa en una consulta por tipo
    de comprobante. Mismo cálculo que Receipt.max_used() y Receipt.is_used, para todas las secuencias de una vez."""
    maximos, usadas = {}, set()
    for modelo in Receipt.modelos_con_numero():
        filas = (modelo.all_companies.filter(company=company, receipt_id__isnull=False)
                 .values('receipt_id').annotate(n=Max('voucher_number')))
        for fila in filas:
            usadas.add(fila['receipt_id'])
            n = fila['n']
            if n and str(n).isdigit():
                maximos[fila['receipt_id']] = max(maximos.get(fila['receipt_id'], 0), int(n))
    return maximos, usadas


def secuencias_de(company, ambiente):
    return {(r.establishment_code, r.issuing_point_code, r.voucher_type): r
            for r in Receipt.all_companies.filter(company=company, environment_type=ambiente)}


def puntos_de_la_tabla(company):
    """Establecimientos activos con sus puntos activos, en el orden de sus códigos."""
    puntos = {}
    for p in (EmissionPoint.all_companies.filter(company=company, is_active=True, establishment__is_active=True)
              .select_related('establishment').order_by('establishment__code', 'code')):
        puntos.setdefault(p.establishment_id, []).append(p)
    return [(est, puntos.get(est.pk, [])) for est in
            Establishment.all_companies.filter(company=company, is_active=True).order_by('code')]


def campo(punto, tipo):
    return f'c-{punto.pk}-{tipo}'


def celda(punto, tipo, r, maximos, usadas):
    """Estado de una celda (punto × documento) en el ambiente de la tabla."""
    usado = maximos.get(r.pk, 0) if r is not None else 0
    minimo = sv.ultimo_minimo(r, usado) + 1
    if r is None:
        estado = 'sin_configurar'
    elif r.pk in usadas:
        estado = 'en_uso'
    else:
        estado = 'confirmada' if r.confirmed_at else 'por_confirmar'
    prefijo = punto.full_code
    return {
        'campo': campo(punto, tipo), 'original': f'o-{punto.pk}-{tipo}', 'tipo': tipo, 'documento': NOMBRE_TIPO[tipo],
        'prefijo': prefijo, 'estado': estado, 'estado_texto': ESTADOS[estado], 'confirmada': bool(r and r.confirmed_at),
        'proximo': r.next_number if r is not None else None,
        'proximo_completo': r.next_number_full() if r is not None else '',
        'ultimo_emitido': usado or None, 'ultimo_emitido_completo': f'{prefijo}-{usado:09d}' if usado else '',
        'minimo': minimo, 'minimo_completo': f'{prefijo}-{minimo:09d}',
        'origen': r.origin if r is not None else None, 'origen_texto': ORIGENES.get(r.origin) if r is not None else None,
    }


def estado(company, ambiente):
    """Tabla completa para el frontend y la vista HTML. Nunca reserva números."""
    secuencias = secuencias_de(company, ambiente)
    maximos, usadas = maximos_usados(company)
    setup = sv.obtener_setup(company)
    establecimientos = []
    for est, puntos in puntos_de_la_tabla(company):
        filas = []
        for p in puntos:
            celdas = [celda(p, t, secuencias.get((est.code, p.code, t)), maximos, usadas) for t, _ in TIPOS]
            filas.append({'id': p.pk, 'codigo': p.code, 'codigo_completo': p.full_code, 'descripcion': p.description,
                          'predeterminado': p.is_default, 'celdas': celdas,
                          'vacias': sum(1 for c in celdas if c['estado'] == 'sin_configurar')})
        establecimientos.append({'id': est.pk, 'codigo': est.code, 'nombre': est.name, 'nombre_comercial': est.tradename or None,
                                 'direccion': est.address, 'etiqueta': est.tradename or est.name or est.address,
                                 'puntos': filas})
    return {
        'piloto': True,
        'setup_completo': setup.completed_at is not None,
        'confirma_al_guardar': setup.completed_at is not None,
        'ambiente': {'codigo': ambiente, 'nombre': sv.AMBIENTES.get(ambiente)},
        'ambiente_empresa': {'codigo': company.environment_type, 'nombre': sv.AMBIENTES.get(company.environment_type)},
        'ambientes': [{'codigo': c, 'nombre': n} for c, n in ENVIRONMENT_TYPE],
        'tipos': [{'tipo': t, 'nombre': n} for t, n in TIPOS],
        'estados': ESTADOS, 'origenes': ORIGENES,
        'establecimientos': establecimientos,
        'mensajes': MENSAJES,
        'urls': {'pantalla': URL, 'estado': URL_ESTADO, 'sri': URL_SRI, 'sri_json': URL_SRI_JSON,
                 'asistente': sv.URL, 'puntos': sv.URL_PUNTOS},
    }


# ---------------------------------------------------------------- revisión del lote

def _lista(datos, clave):
    if hasattr(datos, 'getlist'):
        return datos.getlist(clave)
    valor = datos.get(clave)
    return valor if isinstance(valor, (list, tuple)) else ([] if valor in (None, '') else [valor])


def revisar(company, ambiente, datos):
    """Revisión de un envío (QueryDict o dict): qué se va a configurar y los errores por celda. No guarda nada.

    Celdas: `c-<punto>-<tipo>` = próximo número (vacío = sin cambio); `o-<punto>-<tipo>` = el valor que mostraba la
    pantalla (opcional: si coincide, la celda no cambia aunque otro usuario haya emitido mientras tanto). `uno_en_vacios`
    (repetible) = id de un punto cuyas celdas sin numeración, y sin nada escrito, empiezan en 1.
    NoEncontrado si algún punto no es de la empresa activa."""
    campos = {}
    for clave in datos.keys():
        m = CAMPO.match(str(clave))
        if m:
            campos[clave] = (int(m.group(1)), m.group(2))
    uno = set()
    for valor in _lista(datos, 'uno_en_vacios'):
        texto = str(valor or '').strip()
        if not (texto.isascii() and texto.isdigit()):
            raise NoEncontrado
        uno.add(int(texto))
    ids = {pid for pid, _ in campos.values()} | uno
    puntos = {p.pk: p for p in EmissionPoint.all_companies.filter(company=company, pk__in=ids).select_related('establishment')}
    if ids - set(puntos):
        raise NoEncontrado
    secuencias = secuencias_de(company, ambiente)
    maximos, _ = maximos_usados(company)
    valores = {clave: str(datos.get(clave) or '').strip() for clave in campos}
    for pid in sorted(uno):
        p = puntos[pid]
        for tipo, _ in TIPOS:
            clave = campo(p, tipo)
            if (p.establishment.code, p.code, tipo) not in secuencias and not valores.get(clave):
                valores[clave], campos[clave] = '1', (pid, tipo)
    confirma = sv.obtener_setup(company).completed_at is not None
    acciones, errores = [], {}

    def orden(clave):
        pid, tipo = campos[clave]
        p = puntos[pid]
        return p.establishment.code, p.code, ORDEN_TIPO.get(tipo, 99), tipo

    for clave in sorted(campos, key=orden):
        texto = valores[clave]
        if not texto:
            continue
        pid, tipo = campos[clave]
        punto = puntos[pid]
        prefijo = punto.full_code
        if tipo not in NOMBRE_TIPO:
            errores[clave] = MENSAJES['tipo_desconocido']
            continue
        if not (punto.is_active and punto.establishment.is_active):
            errores[clave] = MENSAJES['punto_inactivo'].format(punto=prefijo)
            continue
        if not re.fullmatch(r'\d{1,9}', texto) or not texto.isascii():
            errores[clave] = MENSAJES['proximo_formato'].format(prefijo=prefijo)
            continue
        numero = int(texto)
        if not 1 <= numero <= MAX_SECUENCIAL:
            errores[clave] = MENSAJES['proximo_rango']
            continue
        r = secuencias.get((punto.establishment.code, punto.code, tipo))
        original = str(datos.get(f'o-{pid}-{tipo}') or '').strip()
        igual = r is not None and (numero == r.next_number or (original.isdigit() and original.isascii() and int(original) == numero))
        base = {'campo': clave, 'punto_id': pid, 'punto': prefijo, 'tipo': tipo, 'documento': NOMBRE_TIPO[tipo],
                '_punto': punto}
        if igual:
            if confirma and r.confirmed_at is None:   # sin cambiar el número: solo falta confirmarla
                acciones.append({**base, 'accion': 'confirmar', 'modo': 'mantener', 'ultimo_texto': '',
                                 'proximo': r.next_number, 'proximo_completo': r.next_number_full(),
                                 'antes': r.next_number_full(), 'origen': r.origin,
                                 'texto': f'{prefijo} {NOMBRE_TIPO[tipo]} → próxima {r.next_number_full()} (confirmar, sin cambiar el número)'})
            continue
        minimo = sv.ultimo_minimo(r, maximos.get(r.pk, 0) if r is not None else 0) + 1
        if numero < minimo:
            errores[clave] = MENSAJES['proximo_retroceso'].format(ultimo=f'{prefijo}-{minimo - 1:09d}', minimo=minimo)
            continue
        completo = f'{prefijo}-{numero:09d}'
        acciones.append({**base, 'accion': 'configurar', 'modo': 'nuevo' if numero == 1 else 'otro_sistema',
                         'ultimo_texto': '' if numero == 1 else str(numero - 1), 'proximo': numero,
                         'proximo_completo': completo, 'antes': r.next_number_full() if r is not None else None,
                         'origen': 'nuevo' if numero == 1 else 'otro_sistema',
                         'texto': f'{prefijo} {NOMBRE_TIPO[tipo]} → próxima {completo}'})
    nombre_ambiente = sv.AMBIENTES.get(ambiente)
    paso_3 = completa_paso_3(company, ambiente, acciones, confirma)
    notas = []
    if acciones:
        notas.append(MENSAJES['revision_confirma'] if confirma else MENSAJES['revision_sin_confirmar'])
        if any(a['tipo'] == sv.FACTURA for a in acciones):
            notas.append(MENSAJES['revision_ticket'])
    if paso_3:
        notas.append(MENSAJES['revision_paso_3'])
    originales = {str(k): str(datos.get(k) or '').strip() for k in datos.keys() if ORIGINAL.match(str(k))}
    return {
        'ambiente': {'codigo': ambiente, 'nombre': nombre_ambiente},
        'acciones': acciones, 'errores': errores, 'valores': valores, 'originales': originales, 'confirma': confirma,
        'completa_paso_3': paso_3,
        'resumen': (MENSAJES['revision'].format(cantidad=cantidad(len(acciones)), ambiente=nombre_ambiente)
                    if acciones else MENSAJES['sin_cambios']),
        'notas': notas,
        'uno_en_vacios': sorted(uno),
    }


def completa_paso_3(company, ambiente, acciones, confirma):
    """Con el asistente sin confirmar y en el ambiente actual: True si, aplicado el lote, la factura y la nota de crédito
    del punto predeterminado tienen numeración y el paso 3 falta o el lote las cambia. Así el paso 3 (que en el piloto se
    hace aquí) se completa también con «usar estos números» sin cambios: números escritos antes de elegir el punto
    predeterminado, establecimientos traídos del SRI o secuencias anteriores al asistente (origen «existente»)."""
    if confirma or ambiente != company.environment_type:
        return False
    predeterminado = sv.punto_predeterminado(company)
    if predeterminado is None:
        return False
    tocadas = {a['tipo'] for a in acciones if a['_punto'].pk == predeterminado.pk}
    documentos = (sv.FACTURA, sv.NOTA_CREDITO)
    if not all(t in tocadas or sv.secuencia(company, predeterminado, ambiente, t) is not None for t in documentos):
        return False
    return bool(tocadas & set(documentos)) or 3 not in (sv.obtener_setup(company).completed_steps or [])


def revision_json(revision):
    """La revisión sin los objetos internos (para JsonResponse)."""
    return {**{k: v for k, v in revision.items() if k != 'acciones'},
            'acciones': [{k: v for k, v in a.items() if not k.startswith('_') and k not in ('modo', 'ultimo_texto')}
                         for a in revision['acciones']]}


# ---------------------------------------------------------------- aplicar (todo o nada)

def aplicar(request, ambiente, datos):
    """Aplica el lote en UNA transacción: bloquea primero la fila de configuración de la empresa (dos envíos a la vez se
    ordenan: el segundo ve lo que guardó el primero), vuelve a revisar dentro de ella y, si algo falla (incluido un cambio
    concurrente que detecte configurar_secuencia con la fila bloqueada), no guarda nada (ErrorLote). Si aun así otra
    transacción creó las mismas filas, LoteSimultaneo. Devuelve la revisión aplicada; sin acciones ni paso 3 que completar,
    no hizo nada (envío repetido)."""
    company = request.company
    sv.obtener_setup(company)   # la fila que se bloquea existe antes de la transacción
    try:
        with transaction.atomic():
            BillingSetup.all_companies.select_for_update().get(company=company)
            revision = revisar(company, ambiente, datos)
            if revision['errores']:
                raise ErrorLote(revision)
            accion = None
            try:
                for accion in revision['acciones']:
                    punto = accion['_punto']
                    if revision['confirma']:
                        sv.configurar_y_confirmar(company, punto, ambiente, accion['tipo'], accion['modo'],
                                                  accion['ultimo_texto'], request.user, request)
                    else:
                        sv.configurar_secuencia(company, punto, ambiente, accion['tipo'], accion['modo'],
                                                accion['ultimo_texto'], True, request.user, request)
            except sv.ErrorConfiguracion as e:
                revision['errores'][accion['campo']] = MENSAJES['cambio_concurrente'].format(mensaje=str(e))
                raise ErrorLote(revision)
            revision['paso_3'] = False
            if revision['completa_paso_3']:
                predeterminado = sv.punto_predeterminado(company)
                toca = any(a['_punto'].pk == predeterminado.pk and a['tipo'] in (sv.FACTURA, sv.NOTA_CREDITO)
                           for a in revision['acciones'])
                setup = sv.marcar_paso(company, 3, request, invalida=toca)
                revision['paso_3'] = sv.paso_completo(company, setup, 3, predeterminado)
    except IntegrityError:
        raise LoteSimultaneo(MENSAJES['envio_simultaneo']) from None
    revision['mensaje'] = (MENSAJES['guardado'].format(ambiente=revision['ambiente']['nombre'],
                                                       cantidad=cantidad(len(revision['acciones'])))
                           if revision['acciones'] else MENSAJES['sin_cambios'])
    return revision


# ---------------------------------------------------------------- vínculos desde las pantallas anteriores

def url_para(company, por_defecto):
    """URL de configuración de la numeración para `company`: la pantalla «Numeración» en el piloto; si no, `por_defecto`."""
    return URL if numeracion_habilitada(company) else por_defecto
