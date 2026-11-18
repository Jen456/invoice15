"""Cartera inicial: cobros, pagos y otros descargos sobre los saldos iniciales propios de la apertura confirmada (bloque 2,
Parte D de contable/bloque-2-especificacion.md; aceptación 3 de C6-A; paquete P4 del recorrido contable). Las rutas están
en vistas_cartera_inicial.py.

Qué es un documento de la cartera inicial: un `AuxiliarApertura` de naturaleza `cliente` (en una línea al debe) o
`proveedor` (en una línea al haber) de la apertura **confirmada**, **propio** (sin vínculo con una cuenta por cobrar o por
pagar de la aplicación: esos se cobran por el flujo de siempre). Su saldo es su `saldo_inicial` menos lo aplicado a **todo
su linaje** (las aplicaciones vigentes con su `raiz`), en una consulta agregada.

Reglas (Parte D):

1. Solo sobre un auxiliar vigente y propio de la apertura confirmada: vinculado a una cuenta por cobrar o por pagar → 409
   `auxiliar_vinculado` con la URL donde se cobra; con un vínculo roto → 409 `vinculo_roto` (primero se desvincula);
   anulado → 409 `estado`; de una apertura que ya no es la vigente → 409 `apertura_no_vigente`; sin saldo → 409
   `auxiliar_saldado`. Un cliente se cobra (o se descarga) y un proveedor se paga (o se descarga): lo demás, 400
   `aplicacion_no_soportada`, igual que un subtipo desconocido.
2. Las reglas del cobro de siempre (`core/pos/cxc.py`, `core/pos/cuentas_por_pagar.py`): importe mayor que cero con dos
   decimales y no mayor que el saldo (400 `importe_excede`, con el saldo); fecha no futura y desde `contabilidad_desde`;
   medio de `MEDIOS_DE_PAGO`, obligatorio en cobros y pagos; el cheque, con referencia. `clave` de idempotencia (la misma
   clave con el mismo contenido devuelve el registro, `repetido`; con otro, 409 `clave_usada`).
3. **Respaldo** (respuesta 3 de la propietaria, construida por P14 en respaldo_exigido.py): se pide el archivo o la
   referencia; si faltan los dos, el cobro se guarda igual y lleva `sin_respaldo: true` (la nota no respalda). El archivo,
   PDF, JPG o PNG de hasta 5 MB, se valida por su contenido (`respaldos.validar`); uno que no vale es un 400 en
   `errores.archivo` y no se guarda nada.
4. El asiento es **estructural** (sin reglas ni D7), de tipo `origen` con origen `('aplicacion_auxiliar', id,
   'registro')`, y lo confirma quien registra: cobro = debe la contrapartida (caja, bancos…) y haber la cuenta de la línea
   del auxiliar; pago, al revés. La línea de cartera lleva el tercero y el documento (`documento_tipo='auxiliar_apertura'`,
   `documento_id` = la raíz). Ninguna cuenta de resultados en un cobro o un pago, y ninguna `Sale`, `CtasCollect`,
   `PaymentsCtaCollect`, `RespaldoCobro`, `Purchase`, fila de libros ni movimiento de stock.
5. **Otro descargo** (`otro_descargo`, subtipos `retencion_recibida` —solo de clientes—, `nota_credito` y `ajuste`): no
   es tesorería, así que no lleva medio de pago; exige motivo (`nota`) y archivo; su asiento es el mismo espejo contra la
   cuenta que elija quien lo registra. Avisa de que no genera el registro tributario (`retencion_sobre_saldo_inicial`,
   `nota_credito_sobre_saldo_inicial`).
6. **El cobro se registra siempre.** Sin cuenta de contrapartida, con una cuenta desactivada, con el período o el
   ejercicio cerrados (o con cualquier otro rechazo del diario), la aplicación queda guardada y su expediente
   `con_excepcion` con su código hasta resolverlo (`contabilizar`); los reportes lo dicen con la causa
   `aplicaciones_sin_contabilizar`.
7. Anular (motivo obligatorio; nunca se borra) devuelve el saldo y reversa el asiento si lo había; si su período está
   cerrado, el expediente queda con `anulacion_pendiente` y `contabilizar` hace el reverso cuando se pueda.

Transacciones y bloqueos (decisión común 4: candado → apertura → auxiliar raíz → expediente → asiento → ejercicio →
período → acumulados):

- `registrar` va en **dos transacciones** en la misma petición. 1, sin candado: bloquea la fila **raíz** del linaje,
  relee el auxiliar y su apertura, comprueba el saldo, inserta la aplicación (con su archivo) y su expediente `pendiente`
  y audita `apertura_cobro`. 2, después de confirmar la primera (`procesar`): toma el candado del libro, bloquea el
  expediente y contabiliza o deja `con_excepcion`; un fallo inesperado deja el expediente `pendiente` y va al registro:
  el cobro ya está guardado, y repetir el mismo envío (la misma clave) vuelve a intentarlo.
- `anular`, también en dos: 1, raíz → aplicación → expediente (la marca, y `anulacion_pendiente` si hay asiento); 2, con
  el candado, el reverso.
- `contabilizar` y `recontabilizar`, en una sola, con el candado primero: todo o nada (409 con el código del rechazo).

El expediente que nace aquí (`Contabilizacion`, origen `aplicacion_auxiliar`, evento `registro`) lleva `hecho`,
`huella_origen`, `propuesta` (las dos líneas, con la forma del modelo), `tesoreria_cuenta`, `origen_numero` (el número
del documento), `tercero_nombre` e `importe`: lo lista la bandeja del bloque 3 (P6), con sus capacidades en falso y su
`recurso` hacia la cartera."""
import hashlib
import json
import logging

from django.core.files.base import ContentFile
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, models, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.utils import timezone

from core.contabilidad import api, candado, cobertura, diario, inicio_contable, paginacion, registro_clave, respaldos
from core.contabilidad import apertura as aperturas
from core.contabilidad import capacidades as cap
from core.contabilidad.modelos_apertura import ANULADO, CONFIRMADA, VIGENTE
from core.contabilidad.modelos_libro import CONFIRMADO
from core.contabilidad.models import (AplicacionAuxiliar, Apertura, AuxiliarApertura, Contabilizacion, Cuenta,
                                      InicioContable, LineaApertura)
from core.contabilidad.respaldo_exigido import SIN_RESPALDO_APLICACION, aplicacion_sin_respaldo, leer_referencia
from core.pos.choices import MEDIOS_DE_PAGO
from core.tenancy.models import audit

logger = logging.getLogger(__name__)

VER, COBRAR, ANULAR = 'view_apertura', 'add_aplicacionauxiliar', 'change_aplicacionauxiliar'
FUNCION = 'cartera_inicial'
ORIGEN, EVENTO = 'aplicacion_auxiliar', 'registro'
COBRO, PAGO, DESCARGO = 'cobro', 'pago', 'otro_descargo'
TIPOS = (COBRO, PAGO, DESCARGO)
RETENCION, NOTA_CREDITO, AJUSTE = 'retencion_recibida', 'nota_credito', 'ajuste'
SUBTIPOS = (RETENCION, NOTA_CREDITO, AJUSTE)
MEDIOS = tuple(medio for medio, _ in MEDIOS_DE_PAGO)
# Naturaleza del documento → (lo que se registra sobre él, lado de su línea de apertura). Regla 1.
DE_LA_NATURALEZA = {'cliente': (COBRO, 'debe'), 'proveedor': (PAGO, 'haber')}
NATURALEZAS = tuple(DE_LA_NATURALEZA)
ESTADOS_LISTA = ('todas', 'pendiente', 'saldada')
MAX_BYTES = 5 * respaldos.MB
ADMITIDOS = (respaldos.PDF, respaldos.JPG, respaldos.PNG)
NOTA_MAX, BUSQUEDA_MAX = 500, 100
DE_RESULTADOS = ('ingreso', 'costo', 'gasto')
PENDIENTE, CON_EXCEPCION, ANULADO_EXPEDIENTE = 'pendiente', 'con_excepcion', 'anulado'
CERO, CENTAVO = aperturas.CERO, aperturas.CENTAVO
API = '/contabilidad/api/apertura/cartera/'
URL_CARTERA = '/contabilidad/apertura/cartera/'
ACCION_RECONTABILIZAR = 'cartera_recontabilizar'
NOMBRE_TIPO = {COBRO: 'Cobro', PAGO: 'Pago', DESCARGO: 'Descargo'}
NOMBRE_SUBTIPO = {RETENCION: 'retención recibida', NOTA_CREDITO: 'nota de crédito', AJUSTE: 'ajuste acordado'}
# Dónde se cobra o se paga lo vinculado (páginas que ya existen) y dónde está un documento importado.
VINCULOS = (('cxc_id', 'cxc', '/pos/ctas/collect/'), ('cxp_id', 'cxp', '/pos/debts/pay/'),
            ('documento_importado_id', 'documento_importado', '/importacion/documentos/{id}/'))

TEXTOS = {
    'no_existe': 'El documento no existe en la cartera inicial o es de otra empresa.',
    'aplicacion_no_existe': 'El cobro, pago o descargo no existe o es de otra empresa.',
    'tipo_lista': 'Elige la cartera: clientes (cliente) o proveedores (proveedor).',
    'estado_lista': 'Elige qué documentos ver: todas, pendiente o saldada.',
    'busqueda': f'La búsqueda admite hasta {BUSQUEDA_MAX} caracteres.',
    'tipo': 'Elige qué se registra: cobro, pago u otro descargo.',
    'tipo_cliente': 'Un documento de clientes se cobra o se descarga: no se paga.',
    'tipo_proveedor': 'Un documento de proveedores se paga o se descarga: no se cobra.',
    'lado': 'Este saldo inicial está en el lado contrario al de su cartera (un anticipo): no admite cobros, pagos ni '
            'descargos aquí.',
    'no_soportada': 'Esta aplicación no se puede registrar sobre este documento: revisa el tipo y el subtipo.',
    'subtipo': 'Elige qué descarga el saldo: una retención recibida, una nota de crédito o un ajuste acordado.',
    'subtipo_proveedor': 'Una retención recibida solo descarga un documento de clientes.',
    'subtipo_sobra': 'Solo un otro descargo lleva subtipo.',
    'fecha': 'Escribe la fecha (AAAA-MM-DD).',
    'fecha_futura': 'La fecha no puede ser futura.',
    'fecha_anterior': 'La fecha es anterior al inicio de la contabilidad ({desde:%d/%m/%Y}): lo anterior al corte ya está '
                      'en la apertura.',
    'importe': 'Escribe el importe, mayor que cero y con dos decimales.',
    'importe_excede': 'El importe ({importe}) supera el saldo del documento ({saldo}).',
    'medio': 'Elige el medio de pago.',
    'medio_sobra': 'Un otro descargo no es un movimiento de caja ni de bancos: no lleva medio de pago.',
    'referencia_cheque': 'Escribe el número del cheque en la referencia.',
    'nota_larga': f'La nota admite hasta {NOTA_MAX} caracteres.',
    'nota_descargo': 'Escribe en la nota el motivo del descargo.',
    'archivo_descargo': 'Adjunta el respaldo del descargo (la retención, la nota de crédito o el acuerdo).',
    'archivo_grande': f'El archivo pesa más de {MAX_BYTES // respaldos.MB} MB: comprime el PDF o reduce la imagen.',
    'cuenta': 'Elige una cuenta del plan.',
    'cuenta_obligatoria': 'Elige la cuenta de contrapartida para contabilizar.',
    'cuenta_no_existe': 'La cuenta no existe o es de otra empresa.',
    'cuenta_de_grupo': 'La cuenta {codigo} es un grupo: elige una cuenta de movimiento.',
    'cuenta_desactivada': 'La cuenta {codigo} está desactivada: actívala o elige otra.',
    'cuenta_misma': 'La contrapartida no puede ser la cuenta del propio documento ({codigo}).',
    'cuenta_de_resultados': 'Un cobro o un pago de un saldo inicial no lleva cuentas de resultados ({codigo}): elige la cuenta '
                            'de caja o de bancos por donde entró o salió el dinero.',
    'fecha_reverso': 'Escribe la fecha del reverso (AAAA-MM-DD) o déjala vacía para usar la del asiento.',
    'auxiliar_saldado': 'El documento ya no tiene saldo: no queda nada que cobrar, pagar ni descargar.',
    'auxiliar_vinculado': 'Este documento está vinculado a una cuenta por {que} de la aplicación: se registra allí, por el '
                          'flujo de siempre.',
    'vinculo_roto': 'El documento está vinculado a algo que ya no existe: desvincúlalo primero, con su motivo.',
    'apertura_no_vigente': 'Este documento no es de la apertura vigente (se sustituyó, se reversó o no está confirmada): '
                           'vuelve a cargar la cartera.',
    'estado_auxiliar': 'Este documento está anulado: registra sobre el que lo sustituye.',
    'clave_usada': 'Esta clave ya se usó para otro envío: vuelve a cargar la página e inténtalo de nuevo.',
    'ya_anulado': 'Este cobro, pago o descargo ya está anulado.',
    'ya_confirmado': 'Ya está contabilizado.',
    'no_divergente': 'Solo se recontabiliza lo que quedó divergente (la apertura movió su documento a otra cuenta).',
}
EXCEPCIONES = {
    'cuenta_sin_configurar': 'Falta la cuenta de contrapartida (caja, bancos o la que corresponda): elígela para contabilizar.',
    'cuenta_inactiva': 'La cuenta {codigo} está desactivada: actívala o elige otra para contabilizar.',
}
AVISOS = {
    RETENCION: ('retencion_sobre_saldo_inicial',
                'Este descargo no genera el registro tributario de la retención: no entra en el libro de retenciones '
                'recibidas ni en el formulario 104 (casillero 609). Si corresponde, anótala como valor manual en la '
                'preparación tributaria con este respaldo.'),
    NOTA_CREDITO: ('nota_credito_sobre_saldo_inicial',
                   'Este descargo no genera la nota de crédito: no entra en los libros del mes ni en los formularios. Si '
                   'corresponde, regístrala aparte con este respaldo.'),
}


def _error(codigo, http=400, texto=None, **extra):
    return api.ErrorApi(codigo, texto or TEXTOS[codigo], http, **extra)


def _rechazo_de_estado(estado, permitidos, texto):
    """409 `estado` con la forma de la decisión común 7 (`estado` y `permitidos` en el cuerpo)."""
    return api.Rechazo(JsonResponse({'error': texto, 'codigo': 'estado', 'estado': estado, 'permitidos': list(permitidos)},
                                    status=409))


importe_texto = aperturas.importe_texto


def _instante(valor):
    return valor.isoformat() if valor is not None else None


def raiz_de(auxiliar):
    """La raíz del linaje del auxiliar (él mismo si no tiene antecesor)."""
    return auxiliar.raiz_id or auxiliar.pk


def _redondo(valor):
    return (valor or CERO).quantize(CENTAVO)


def _lado(debe, haber):
    if (debe or CERO) > 0:
        return 'debe'
    if (haber or CERO) > 0:
        return 'haber'
    return None


def _autor(request):
    return inicio_contable.autor(request)


# ---------------------------------------------------------------- lectura

def obtener_auxiliar(pk):
    """El documento de cartera (auxiliar de cliente o de proveedor) de la empresa activa, con su apertura, su línea y su
    cuenta; 404 si no existe, es de otra empresa o no es de cartera."""
    encontrado = (AuxiliarApertura.objects.select_related('apertura', 'linea', 'cuenta')
                  .filter(pk=pk, naturaleza__in=NATURALEZAS).first() if aperturas._entero(pk) is not None else None)
    if encontrado is None:
        raise _error('no_existe', 404)
    return encontrado


def obtener_aplicacion(pk):
    encontrada = (AplicacionAuxiliar.objects.select_related('cuenta_contrapartida').filter(pk=pk).first()
                  if aperturas._entero(pk) is not None else None)
    if encontrada is None:
        raise _error('no_existe', 404, TEXTOS['aplicacion_no_existe'])
    return encontrada


def _bloquear_raiz(raiz_id):
    """Paso 3 del orden de bloqueos: la fila raíz del linaje."""
    return AuxiliarApertura.objects.select_for_update(of=('self',)).filter(pk=raiz_id).first()


def _bloquear_aplicacion(pk):
    return AplicacionAuxiliar.objects.select_for_update(of=('self',)).get(pk=pk)


def _bloquear_expediente(aplicacion_id):
    """Paso 4 del orden de bloqueos: el expediente de la aplicación (o None)."""
    return (Contabilizacion.objects.select_for_update(of=('self',))
            .filter(origen_tipo=ORIGEN, origen_id=aplicacion_id, evento=EVENTO).first())


def aplicado_por_raiz(raices):
    """`{raiz_id: Σ importe de las aplicaciones vigentes del linaje}` (con dos decimales): una consulta agregada."""
    raices = [r for r in raices if r is not None]
    if not raices:
        return {}
    return {fila['raiz']: _redondo(fila['total']) for fila in AplicacionAuxiliar.objects.filter(
        estado=VIGENTE, raiz_id__in=raices).values('raiz').annotate(total=Sum('importe')).order_by()}


def _sin_respaldo_por_raiz(raices):
    """`{raiz_id: cuántas aplicaciones vigentes del linaje no tienen respaldo}`: una consulta agregada."""
    raices = [r for r in raices if r is not None]
    if not raices:
        return {}
    return dict(AplicacionAuxiliar.objects.filter(SIN_RESPALDO_APLICACION, estado=VIGENTE, raiz_id__in=raices)
                .values('raiz').annotate(n=Count('id')).order_by().values_list('raiz', 'n'))


def saldo_de(auxiliar, aplicado=None):
    """`(aplicado, saldo)` del documento: su saldo inicial menos lo aplicado a todo su linaje."""
    if aplicado is None:
        aplicado = aplicado_por_raiz([raiz_de(auxiliar)]).get(raiz_de(auxiliar), CERO)
    return aplicado, auxiliar.saldo_inicial - aplicado


def _raices_de(consulta):
    return consulta.annotate(raiz_efectiva=Coalesce('raiz', 'id', output_field=models.BigIntegerField())).values(
        'raiz_efectiva')


def _del_lado(naturaleza):
    """Los documentos de esa naturaleza en el lado de su cartera (regla 1): clientes en una línea al debe, proveedores en
    una al haber. Uno en el lado contrario (un anticipo) no se cobra ni se paga aquí y no es cartera por cobrar ni por
    pagar: se lista, pero no suma en los totales ni sale entre los pendientes."""
    return Q(**{f'linea__{DE_LA_NATURALEZA[naturaleza][1]}__gt': 0})


def totales_de(apertura, naturaleza):
    """`{"tipo", "saldo_inicial", "aplicado", "saldo"}` de la cartera inicial de esa naturaleza en la apertura (solo los
    documentos de su lado, `_del_lado`): dos consultas agregadas. Sin apertura confirmada, importes desconocidos (null)."""
    if apertura is None or apertura.estado != CONFIRMADA:
        return {'tipo': naturaleza, 'saldo_inicial': None, 'aplicado': None, 'saldo': None}
    documentos = AuxiliarApertura.objects.filter(_del_lado(naturaleza), apertura=apertura, estado=VIGENTE,
                                                 naturaleza=naturaleza)
    inicial = _redondo(documentos.aggregate(total=Sum('saldo_inicial'))['total'])
    aplicado = _redondo(AplicacionAuxiliar.objects.filter(estado=VIGENTE, raiz_id__in=_raices_de(documentos))
                        .aggregate(total=Sum('importe'))['total'])
    return {'tipo': naturaleza, 'saldo_inicial': importe_texto(inicial), 'aplicado': importe_texto(aplicado),
            'saldo': importe_texto(inicial - aplicado)}


def _sin_detalle(apertura, naturaleza):
    """Lo que las líneas de esa naturaleza no tienen detallado en auxiliares (Σ por línea de importe − detallado): dos
    consultas. Desconocido (null) si alguna línea tiene su importe pendiente."""
    lineas = list(LineaApertura.objects.filter(apertura=apertura, retirada=False, detalle=naturaleza)
                  .values_list('id', 'debe', 'haber'))
    if not lineas:
        return CERO
    detallado = dict(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE, linea_id__in=[l[0] for l in lineas])
                     .values('linea').annotate(total=Sum('saldo_inicial')).order_by().values_list('linea', 'total'))
    total = CERO
    for pk, debe, haber in lineas:
        importe = cobertura.importe_de(debe, haber)
        if importe is None:
            return None
        total += max(importe - _redondo(detallado.get(pk)), CERO)
    return total


def _vinculo(auxiliar, rotos):
    """El vínculo del documento: el de la operación (cuenta por cobrar o por pagar) o, si no lo tiene, el documento
    importado que lo completa; `roto` si algo de lo que enlaza ya no existe. None si es propio y sin vínculos."""
    for campo, tipo, url in VINCULOS:
        valor = getattr(auxiliar, campo)
        if valor is not None:
            roto = auxiliar.pk in rotos
            return {'tipo': tipo, 'id': valor, 'numero': auxiliar.vinculo_numero, 'roto': roto,
                    'url': None if roto else url.format(id=valor)}
    return None


def _roto(auxiliar):
    """El documento enlaza a una cuenta por cobrar, una por pagar o un documento importado que ya no existe (la regla de
    cobertura.vinculos_rotos, para un solo auxiliar): una consulta por vínculo."""
    from core.importacion.models import DocumentoImportado
    from core.pos.models import CtasCollect, DebtsPay
    for campo, modelo in (('cxc_id', CtasCollect), ('cxp_id', DebtsPay), ('documento_importado_id', DocumentoImportado)):
        valor = getattr(auxiliar, campo)
        if valor is not None and not modelo.objects.filter(pk=valor).exists():
            return True
    return False


def acciones(request):
    """Lo que el rol puede hacer en la función `cartera_inicial` ahora (licencia, permiso y datos ya mirados)."""
    return cap.estado_de(request, FUNCION)['acciones']


def _puede_aplicar(permitidas, auxiliar, saldo, rotos):
    tipo_ok, lado = DE_LA_NATURALEZA[auxiliar.naturaleza]
    return bool(permitidas.get('cobrar') and auxiliar.estado == VIGENTE and auxiliar.apertura.estado == CONFIRMADA
                and auxiliar.cxc_id is None and auxiliar.cxp_id is None and auxiliar.pk not in rotos and saldo > 0
                and _lado(auxiliar.linea.debe, auxiliar.linea.haber) == lado)


def dict_documento(auxiliar, aplicado, sin_respaldo, rotos, permitidas):
    """Un documento de la cartera inicial con su saldo (la fila de GET apertura/cartera/)."""
    aplicado, saldo = saldo_de(auxiliar, aplicado)
    puede = _puede_aplicar(permitidas, auxiliar, saldo, rotos)
    cuenta = auxiliar.cuenta
    return {
        'id': auxiliar.pk, 'naturaleza': auxiliar.naturaleza, 'estado': auxiliar.estado, 'raiz': raiz_de(auxiliar),
        'apertura_id': auxiliar.apertura_id,
        'linea': {'id': auxiliar.linea_id, 'cuenta': {'id': cuenta.pk, 'codigo': cuenta.codigo, 'nombre': cuenta.nombre}},
        'tercero': {'tipo_identificacion': auxiliar.tercero_tipo_identificacion,
                    'identificacion': auxiliar.tercero_identificacion, 'nombre': auxiliar.tercero_nombre,
                    'id': auxiliar.cliente_id if auxiliar.naturaleza == 'cliente' else auxiliar.proveedor_id},
        'documento': {'tipo': auxiliar.documento_tipo, 'numero': auxiliar.documento_numero,
                      'fecha': auxiliar.documento_fecha.isoformat() if auxiliar.documento_fecha else None,
                      'vencimiento': auxiliar.vencimiento.isoformat() if auxiliar.vencimiento else None,
                      'clave_acceso': auxiliar.clave_acceso, 'total': importe_texto(auxiliar.documento_total)},
        'saldo_inicial': importe_texto(auxiliar.saldo_inicial), 'aplicado': importe_texto(aplicado),
        'saldo': importe_texto(saldo),
        # Cuántos cobros, pagos o descargos vigentes del documento quedaron «sin respaldo» (respuesta 3; el detalle de cada
        # uno, en GET apertura/cartera/<id>/).
        'aplicaciones_sin_respaldo': sin_respaldo,
        'vinculo': _vinculo(auxiliar, rotos),
        'url': None, 'recurso': {'tipo': 'auxiliar_apertura', 'id': auxiliar.pk, 'api': f'{API}{auxiliar.pk}/'},
        'capacidades': {'cobrar': puede, 'descargar_saldo': puede},
    }


def _saldo_del_auxiliar(auxiliar):
    aplicado, saldo = saldo_de(auxiliar)
    return {'id': auxiliar.pk, 'saldo_inicial': importe_texto(auxiliar.saldo_inicial), 'aplicado': importe_texto(aplicado),
            'saldo': importe_texto(saldo)}


def _expedientes(ids):
    """`{aplicacion_id: expediente}` con su asiento y el reverso de ese asiento: una consulta."""
    if not ids:
        return {}
    return {e.origen_id: e for e in Contabilizacion.objects.filter(origen_tipo=ORIGEN, evento=EVENTO, origen_id__in=list(ids))
            .select_related('asiento', 'asiento__reversado_por')}


def _contabilidad(expediente):
    if expediente is None:
        return {'estado': None, 'expediente_id': None, 'asiento': None, 'reverso': None, 'divergente': False,
                'anulacion_pendiente': False, 'excepciones': []}
    asiento = expediente.asiento
    reverso = asiento.reversado_por if asiento is not None and asiento.reversado_por_id is not None else None
    return {'estado': expediente.estado, 'expediente_id': expediente.pk,
            'asiento': diario.referencia(asiento) if asiento is not None else None,
            'reverso': diario.referencia(reverso) if reverso is not None else None,
            'divergente': expediente.divergente, 'anulacion_pendiente': expediente.anulacion_pendiente,
            'excepciones': [{'codigo': e.get('codigo'), 'texto': e.get('texto')} for e in expediente.excepciones or []]}


def _avisos_de(aplicacion):
    if aplicacion.tipo != DESCARGO or aplicacion.subtipo not in AVISOS:
        return []
    codigo, texto = AVISOS[aplicacion.subtipo]
    return [{'codigo': codigo, 'texto': texto}]


def dict_aplicacion(aplicacion, expediente, permitidas):
    """Un cobro, pago u otro descargo con su contabilidad y su marca «sin respaldo» (C6-A §6.10)."""
    cuenta = aplicacion.cuenta_contrapartida
    vigente = aplicacion.estado == VIGENTE
    estado = expediente.estado if expediente is not None else None
    pendiente_de_reverso = (not vigente and estado == CONFIRMADO and expediente.anulacion_pendiente)
    gestiona = bool(permitidas.get('anular'))
    archivo = None
    if aplicacion.archivo:
        archivo = {'nombre': aplicacion.archivo_nombre, 'tipo': aplicacion.archivo_tipo, 'tamano': aplicacion.archivo_bytes,
                   'sha256': aplicacion.archivo_sha256, 'url': None,
                   'recurso': {'tipo': 'aplicacion_auxiliar', 'id': aplicacion.pk,
                               'api': f'{API}aplicaciones/{aplicacion.pk}/descargar/'}}
    return {
        'id': aplicacion.pk, 'auxiliar_id': aplicacion.auxiliar_id, 'raiz': aplicacion.raiz_id, 'tipo': aplicacion.tipo,
        'subtipo': aplicacion.subtipo, 'fecha': aplicacion.fecha.isoformat(), 'importe': importe_texto(aplicacion.importe),
        'medio': aplicacion.medio, 'referencia': aplicacion.referencia, 'nota': aplicacion.nota, 'estado': aplicacion.estado,
        'cuenta_contrapartida': {'id': cuenta.pk, 'codigo': cuenta.codigo, 'nombre': cuenta.nombre} if cuenta else None,
        'archivo': archivo,
        'sin_respaldo': aplicacion_sin_respaldo(aplicacion),
        'contabilidad': _contabilidad(expediente),
        'avisos': _avisos_de(aplicacion),
        'registrado_por': aplicacion.registrado_por_nombre or None, 'registrado_en': _instante(aplicacion.registrado_en),
        'anulado_por': aplicacion.anulado_por_nombre or None, 'anulado_en': _instante(aplicacion.anulado_en),
        'motivo_anulacion': aplicacion.motivo_anulacion,
        'capacidades': {
            'anular': gestiona and vigente,
            'contabilizar': gestiona and ((vigente and estado in (PENDIENTE, CON_EXCEPCION)) or pendiente_de_reverso),
            'recontabilizar': gestiona and vigente and estado == CONFIRMADO and bool(expediente.divergente),
        },
    }


def _respuesta(request, aplicacion, repetido=None, **extra):
    """El cuerpo de las respuestas de escritura: la aplicación, el saldo de su documento y el de su cartera. El documento
    es el vigente de su linaje en la apertura confirmada (`_cartera_vigente`): tras un ajuste o una sustitución (Parte
    E), el sucesor, no el auxiliar sobre el que se registró."""
    aplicacion = AplicacionAuxiliar.objects.select_related('cuenta_contrapartida').get(pk=aplicacion.pk)
    auxiliar = _cartera_vigente(aplicacion)
    datos = {'aplicacion': dict_aplicacion(aplicacion, _expedientes([aplicacion.pk]).get(aplicacion.pk), acciones(request)),
             'auxiliar': _saldo_del_auxiliar(auxiliar),
             'cartera': totales_de(auxiliar.apertura, auxiliar.naturaleza), **extra}
    if repetido is not None:
        datos['repetido'] = repetido
    return datos


def cartera(request, consulta):
    """El cuerpo de GET apertura/cartera/?tipo=cliente|proveedor&estado=todas|pendiente|saldada&q=&pagina=&por_pagina=.

    Sin apertura confirmada: 200 con `corte: null`, `cartera: []` y los totales desconocidos. `totales` son los de toda la
    cartera de ese tipo (sin los filtros de estado ni de búsqueda) en el lado de su cartera (`_del_lado`): un documento en
    el lado contrario (un anticipo) se lista con `todas`, sin `capacidades.cobrar`, pero no suma en `totales` ni sale con
    `pendiente`. `paginacion.total`, los documentos que pasan los filtros. Consultas fijas: la apertura vigente, los
    documentos (solo sus claves), lo aplicado y lo sin respaldo por raíz, lo no detallado, la página entera de documentos y
    los vínculos rotos, más las de capacidades."""
    errores = api.Errores()
    tipo = (consulta.get('tipo') or 'cliente').strip()
    if tipo not in NATURALEZAS:
        errores.agregar('tipo', TEXTOS['tipo_lista'])
    estado = (consulta.get('estado') or 'todas').strip()
    if estado not in ESTADOS_LISTA:
        errores.agregar('estado', TEXTOS['estado_lista'])
    busqueda = aperturas._texto(consulta.get('q'))
    if busqueda is None or len(busqueda) > BUSQUEDA_MAX:
        errores.agregar('q', TEXTOS['busqueda'])
        busqueda = ''
    pagina, por_pagina = paginacion.pedida(consulta, errores)
    errores.comprobar()
    permitidas = acciones(request)
    vigente = Apertura.objects.filter(estado=CONFIRMADA).first()
    datos = {'tipo': tipo, 'estado': estado, 'q': busqueda, 'corte': None, 'apertura': None, 'cartera': [],
             'totales': {'documentos': 0, 'saldo_inicial': None, 'aplicado': None, 'saldo': None, 'sin_detalle': None},
             'capacidades': {'cobrar': bool(permitidas.get('cobrar')), 'anular': bool(permitidas.get('anular'))},
             'paginacion': paginacion.datos(pagina, por_pagina, 0)}
    if vigente is None:
        return datos
    _, lado = DE_LA_NATURALEZA[tipo]
    claves = list(AuxiliarApertura.objects.filter(apertura=vigente, estado=VIGENTE, naturaleza=tipo)
                  .order_by('tercero_nombre', F('documento_fecha').asc(nulls_last=True), 'documento_numero', 'id')
                  .values_list('id', 'raiz_id', 'saldo_inicial', 'tercero_nombre', 'tercero_identificacion',
                               'documento_numero', 'linea__debe', 'linea__haber'))
    raices = {raiz or pk for pk, raiz, *_ in claves}
    aplicado = aplicado_por_raiz(raices)
    # Los totales, solo con los documentos del lado de la cartera (los mismos que totales_de).
    de_la_cartera = [(pk, raiz, saldo) for pk, raiz, saldo, *_, debe, haber in claves if _lado(debe, haber) == lado]
    inicial_total = sum((saldo for _, _, saldo in de_la_cartera), CERO)
    aplicado_total = sum((aplicado.get(r, CERO) for r in {raiz or pk for pk, raiz, _ in de_la_cartera}), CERO)
    buscada = busqueda.casefold()
    elegidos = []
    for pk, raiz, saldo_inicial, nombre, identificacion, numero, debe, haber in claves:
        saldo = saldo_inicial - aplicado.get(raiz or pk, CERO)
        if estado == 'pendiente' and (saldo <= 0 or _lado(debe, haber) != lado) or estado == 'saldada' and saldo > 0:
            continue
        if buscada and not any(buscada in (texto or '').casefold() for texto in (nombre, identificacion, numero)):
            continue
        elegidos.append(pk)
    ids = elegidos[paginacion.tramo(pagina, por_pagina)]
    filas = {a.pk: a for a in AuxiliarApertura.objects.filter(pk__in=ids).select_related('apertura', 'linea', 'cuenta')}
    con_vinculo = any(f.cxc_id or f.cxp_id or f.documento_importado_id for f in filas.values())
    rotos = set(cobertura.vinculos_rotos(vigente.pk)) if con_vinculo else set()
    sin_respaldo = _sin_respaldo_por_raiz({raiz_de(f) for f in filas.values()})
    sin_detalle = _sin_detalle(vigente, tipo)
    datos.update(
        corte=vigente.fecha_corte.isoformat(),
        apertura={'id': vigente.pk, 'version': vigente.version, 'fecha_corte': vigente.fecha_corte.isoformat()},
        cartera=[dict_documento(filas[pk], aplicado.get(raiz_de(filas[pk]), CERO), sin_respaldo.get(raiz_de(filas[pk]), 0),
                                rotos, permitidas) for pk in ids],
        totales={'documentos': len(de_la_cartera), 'saldo_inicial': importe_texto(inicial_total),
                 'aplicado': importe_texto(aplicado_total), 'saldo': importe_texto(inicial_total - aplicado_total),
                 'sin_detalle': importe_texto(sin_detalle)},
        paginacion=paginacion.datos(pagina, por_pagina, len(elegidos)))
    return datos


def documento(request, auxiliar_id):
    """El cuerpo de GET apertura/cartera/<id>/: el documento con su saldo y todas las aplicaciones de su linaje (también
    las anuladas), cada una con su contabilidad y su marca «sin respaldo».

    Pedido por un id que ya no vale (un antecesor que anuló un ajuste, el de la apertura sustituida, o la raíz a la que
    apuntan la línea del asiento y el recurso de la bandeja), responde el documento vigente de su linaje en la apertura
    confirmada, con el saldo de hoy (`auxiliar.id` dice cuál es); si el linaje no tiene ninguno, el pedido."""
    auxiliar = obtener_auxiliar(auxiliar_id)
    if auxiliar.estado != VIGENTE or auxiliar.apertura.estado != CONFIRMADA:
        auxiliar = _vigente_del_linaje(raiz_de(auxiliar)) or auxiliar
    permitidas = acciones(request)
    raiz = raiz_de(auxiliar)
    rotos = {auxiliar.pk} if _roto(auxiliar) else set()
    aplicaciones = list(AplicacionAuxiliar.objects.filter(raiz_id=raiz).select_related('cuenta_contrapartida')
                        .order_by('fecha', 'id'))
    expedientes = _expedientes([a.pk for a in aplicaciones])
    sin_respaldo = sum(1 for a in aplicaciones if a.estado == VIGENTE and aplicacion_sin_respaldo(a))
    return {'tipo': auxiliar.naturaleza,
            'corte': auxiliar.apertura.fecha_corte.isoformat(),
            'apertura': {'id': auxiliar.apertura_id, 'estado': auxiliar.apertura.estado,
                         'fecha_corte': auxiliar.apertura.fecha_corte.isoformat()},
            'auxiliar': dict_documento(auxiliar, None, sin_respaldo, rotos, permitidas),
            'aplicaciones': [dict_aplicacion(a, expedientes.get(a.pk), permitidas) for a in aplicaciones],
            'capacidades': {'cobrar': bool(permitidas.get('cobrar')), 'anular': bool(permitidas.get('anular'))}}


def obtener_archivo(aplicacion_id):
    """La aplicación con archivo de la empresa activa (404 si no existe, es de otra o no tiene archivo)."""
    aplicacion = obtener_aplicacion(aplicacion_id)
    if not aplicacion.archivo:
        raise _error('no_existe', 404, 'Este cobro, pago o descargo no tiene archivo de respaldo.')
    return aplicacion


# ---------------------------------------------------------------- avisos de la función (capacidades)

def avisos(request):
    """Lo pendiente de la cartera inicial que no impide usarla: los cobros, pagos y descargos vigentes sin contabilizar
    (o anulados con el reverso pendiente) y los vigentes sin respaldo. Dos consultas."""
    contabilizado = Contabilizacion.objects.filter(origen_tipo=ORIGEN, origen_id=OuterRef('pk'), evento=EVENTO,
                                                   estado=CONFIRMADO)
    cuentas = AplicacionAuxiliar.objects.filter(estado=VIGENTE).annotate(contabilizada=Exists(contabilizado)).aggregate(
        sin_contabilizar=Count('id', filter=Q(contabilizada=False)), sin_respaldo=Count('id', filter=SIN_RESPALDO_APLICACION))
    reversos = Contabilizacion.objects.filter(origen_tipo=ORIGEN, evento=EVENTO, estado=CONFIRMADO,
                                              anulacion_pendiente=True).count()
    resultado = []
    pendientes = cuentas['sin_contabilizar'] + reversos
    if pendientes:
        resultado.append(cap.aviso('aplicaciones_sin_contabilizar', f'{pendientes} cobro(s), pago(s) o descargo(s) de la '
                                   'cartera inicial sin contabilizar o con el reverso pendiente: elige su cuenta de '
                                   'contrapartida o revisa el período.', pendientes, url=URL_CARTERA))
    if cuentas['sin_respaldo']:
        resultado.append(cap.aviso('aplicaciones_sin_respaldo', f'{cuentas["sin_respaldo"]} cobro(s), pago(s) o descargo(s) '
                                   'de la cartera inicial no tienen respaldo (archivo o referencia).', cuentas['sin_respaldo'],
                                   url=URL_CARTERA))
    return resultado


# ---------------------------------------------------------------- campos de un envío

def _fecha(datos, campo, errores, texto, obligatoria=True):
    valor = datos.get(campo)
    if valor in (None, '') and not obligatoria:
        return None
    fecha = inicio_contable.fecha_de(valor)
    if fecha is None:
        errores.agregar(campo, texto)
    return fecha


def _cuenta(cuenta_id, errores, campo='cuenta_contrapartida_id'):
    """La cuenta pedida de la empresa activa o None (con su error). Que sea de movimiento lo exige aquí; si está activa,
    lo decide quien llama (en un cobro una cuenta desactivada deja el expediente con excepción)."""
    pk = aperturas._entero(cuenta_id)
    if pk is None:
        errores.agregar(campo, TEXTOS['cuenta'])
        return None
    cuenta = Cuenta.objects.filter(pk=pk).first()
    if cuenta is None:
        errores.agregar(campo, TEXTOS['cuenta_no_existe'])
    elif cuenta.tipo != 'movimiento':
        errores.agregar(campo, TEXTOS['cuenta_de_grupo'].format(codigo=cuenta.codigo))
        cuenta = None
    return cuenta


def _opcional(datos, campo, errores, texto):
    """Un campo de texto opcional del envío, sin espacios en los extremos: '' si no vino; si no es texto (un número o un
    booleano en JSON), su error y ''. Así nunca se guarda como «0» o «False»."""
    valor = datos.get(campo)
    if valor is None:
        return ''
    if not isinstance(valor, str):
        errores.agregar(campo, texto)
        return ''
    return valor.strip()


def _leer(datos, archivo, errores):
    """Los campos del registro (sin mirar el documento todavía) y el archivo validado. Devuelve `(pedido, validado,
    contenido)`; los errores de cada campo quedan en `errores`."""
    tipo = datos.get('tipo')
    tipo = tipo.strip() if isinstance(tipo, str) else tipo
    if tipo in (None, ''):
        tipo = None
    elif tipo not in TIPOS:
        errores.agregar('tipo', TEXTOS['tipo'])
    # Un subtipo o un medio que no son texto: el mismo error que daría un texto equivocado para ese tipo.
    descargo = tipo == DESCARGO
    subtipo = _opcional(datos, 'subtipo', errores, TEXTOS['subtipo' if descargo else 'subtipo_sobra'])
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha'])
    if fecha is not None and fecha > inicio_contable.hoy():
        errores.agregar('fecha', TEXTOS['fecha_futura'])
    try:
        importe = aperturas.leer_importe(datos.get('importe'))
    except ValueError:
        importe = None
    if importe is None or importe <= 0:
        errores.agregar('importe', TEXTOS['importe'])
        importe = None
    medio = _opcional(datos, 'medio', errores, TEXTOS['medio_sobra' if descargo else 'medio'])
    referencia = leer_referencia(datos, errores)
    nota = aperturas._texto(datos.get('nota'))
    if nota is None or len(nota) > NOTA_MAX:
        errores.agregar('nota', TEXTOS['nota_larga'])
        nota = ''
    elif aperturas.con_control(nota):
        errores.agregar('nota', aperturas.TEXTOS['caracteres_de_control'])
    cuenta = None
    if datos.get('cuenta_contrapartida_id') not in (None, ''):
        cuenta = _cuenta(datos.get('cuenta_contrapartida_id'), errores)
    contenido, validado = b'', None
    if archivo is not None:
        if archivo.size > MAX_BYTES:   # antes de leerlo: no se carga en memoria lo que no se va a aceptar
            raise api.ErrorApi('archivo_grande', TEXTOS['archivo_grande'], errores={'archivo': [TEXTOS['archivo_grande']]})
        contenido = archivo.read()
        try:
            validado = respaldos.validar(getattr(archivo, 'name', ''), contenido, admitidos=ADMITIDOS)
        except respaldos.ArchivoInvalido as e:
            errores.agregar('archivo', str(e))
    pedido = {'tipo': tipo, 'subtipo': subtipo, 'fecha': fecha, 'importe': importe, 'medio': medio, 'referencia': referencia,
              'nota': nota or '', 'cuenta': cuenta, 'sha256': hashlib.sha256(contenido).hexdigest() if archivo is not None
              else ''}
    return pedido, validado, contenido


def _contra_el_documento(auxiliar, pedido, errores):
    """Lo que depende del documento: tipo y subtipo frente a su naturaleza y su lado (400 `aplicacion_no_soportada`), la
    fecha frente al inicio de la contabilidad, el medio, el motivo y el archivo de un descargo y la cuenta de
    contrapartida. Devuelve True si la aplicación no es de las que admite el documento."""
    natural, lado = DE_LA_NATURALEZA[auxiliar.naturaleza]
    tipo = pedido['tipo'] = pedido['tipo'] or natural
    no_soportada = False
    if tipo in (COBRO, PAGO) and tipo != natural:
        errores.agregar('tipo', TEXTOS['tipo_cliente' if auxiliar.naturaleza == 'cliente' else 'tipo_proveedor'])
        no_soportada = True
    if _lado(auxiliar.linea.debe, auxiliar.linea.haber) != lado:
        errores.agregar('tipo', TEXTOS['lado'])
        no_soportada = True
    # Un subtipo o un medio que no eran texto ya tienen su error (_leer): no se repite.
    if tipo == DESCARGO:
        if pedido['subtipo'] not in SUBTIPOS:
            if 'subtipo' not in errores:
                errores.agregar('subtipo', TEXTOS['subtipo'])
            no_soportada = True
        elif pedido['subtipo'] == RETENCION and auxiliar.naturaleza != 'cliente':
            errores.agregar('subtipo', TEXTOS['subtipo_proveedor'])
            no_soportada = True
        if pedido['medio']:
            errores.agregar('medio', TEXTOS['medio_sobra'])
        if not pedido['nota']:
            errores.agregar('nota', TEXTOS['nota_descargo'])
        if not pedido['sha256']:
            errores.agregar('archivo', TEXTOS['archivo_descargo'])
    elif tipo in TIPOS:
        if pedido['subtipo']:
            errores.agregar('subtipo', TEXTOS['subtipo_sobra'])
        if pedido['medio'] not in MEDIOS:
            if 'medio' not in errores:
                errores.agregar('medio', TEXTOS['medio'])
        elif pedido['medio'] == 'cheque' and not pedido['referencia']:
            errores.agregar('referencia', TEXTOS['referencia_cheque'])
    inicio = InicioContable.objects.first()
    if pedido['fecha'] is not None and inicio is not None and pedido['fecha'] < inicio.contabilidad_desde:
        errores.agregar('fecha', TEXTOS['fecha_anterior'].format(desde=inicio.contabilidad_desde))
    _exigir_contrapartida(auxiliar, tipo, pedido['cuenta'], errores, activa=False)
    return no_soportada


def _exigir_contrapartida(auxiliar, tipo, cuenta, errores, activa):
    """La contrapartida no es la cuenta del propio documento y, en un cobro o un pago, no es de resultados. Con `activa`,
    además debe estar activa (al contabilizar a pedido)."""
    if cuenta is None:
        return
    if cuenta.pk == auxiliar.cuenta_id:
        errores.agregar('cuenta_contrapartida_id', TEXTOS['cuenta_misma'].format(codigo=cuenta.codigo))
    elif tipo in (COBRO, PAGO) and cuenta.clase in DE_RESULTADOS:
        errores.agregar('cuenta_contrapartida_id', TEXTOS['cuenta_de_resultados'].format(codigo=cuenta.codigo))
    elif activa and not cuenta.activa:
        errores.agregar('cuenta_contrapartida_id', TEXTOS['cuenta_desactivada'].format(codigo=cuenta.codigo))


def _exigir_aplicable(auxiliar):
    """Los 409 del documento, en el orden de la regla 1: estado, apertura vigente, vínculo con la operación, vínculo roto."""
    if auxiliar.estado != VIGENTE:
        raise _rechazo_de_estado(auxiliar.estado, (VIGENTE,), TEXTOS['estado_auxiliar'])
    if auxiliar.apertura.estado != CONFIRMADA:
        raise _error('apertura_no_vigente', 409, apertura={'id': auxiliar.apertura_id, 'estado': auxiliar.apertura.estado})
    for campo, tipo, url in VINCULOS[:2]:
        if getattr(auxiliar, campo) is not None:
            if _roto(auxiliar):
                break
            raise _error('auxiliar_vinculado', 409, TEXTOS['auxiliar_vinculado'].format(
                que='cobrar' if tipo == 'cxc' else 'pagar'), vinculo={'tipo': tipo, 'id': getattr(auxiliar, campo), 'url': url})
    if _roto(auxiliar):
        raise _error('vinculo_roto', 409, vinculo=_vinculo(auxiliar, {auxiliar.pk}))


def _repetida(request, existente, auxiliar_id, pedido):
    """La misma clave: si es el mismo envío (el documento y lo pedido), el registro que ya existe; si no, 409
    `clave_usada` con él."""
    tipo = pedido['tipo'] or (DE_LA_NATURALEZA.get(existente.auxiliar.naturaleza, (None,))[0])
    cuenta_id = pedido['cuenta'].pk if pedido['cuenta'] is not None else None
    igual = (existente.auxiliar_id == aperturas._entero(auxiliar_id) and existente.tipo == tipo
             and existente.subtipo == pedido['subtipo'] and existente.fecha == pedido['fecha']
             and existente.importe == pedido['importe'] and existente.medio == pedido['medio']
             and existente.referencia == pedido['referencia'] and existente.nota == pedido['nota']
             and existente.cuenta_contrapartida_id == cuenta_id and existente.archivo_sha256 == pedido['sha256'])
    if not igual:
        raise _error('clave_usada', 409, aplicacion=dict_aplicacion(
            existente, _expedientes([existente.pk]).get(existente.pk), acciones(request)))
    return existente


# ---------------------------------------------------------------- registrar (transacción 1)

def registrar(request, auxiliar_id, datos, archivo=None):
    """POST apertura/cartera/<id>/aplicaciones/ (JSON, o multipart con `archivo`): `{clave, tipo?, subtipo?, fecha, importe,
    medio?, referencia?, nota?, cuenta_contrapartida_id?}`. Guarda el cobro, el pago o el descargo (transacción 1) y lo
    contabiliza o lo deja con excepción (transacción 2, `procesar`). Devuelve `(cuerpo de la respuesta, repetido)`."""
    api.exigir_permiso(request, COBRAR)
    faltan = cap.faltantes(request, FUNCION)
    if faltan:
        raise api.Rechazo(cap.rechazo_datos(faltan))
    clave = api.clave_de(datos)
    errores = api.Errores()
    pedido, validado, contenido = _leer(datos, archivo, errores)
    existente = AplicacionAuxiliar.objects.select_related('auxiliar').filter(clave=clave).first()
    if existente is not None:
        aplicacion, repetido = _repetida(request, existente, auxiliar_id, pedido), True
    else:
        aplicacion, repetido = _guardar(request, auxiliar_id, clave, pedido, validado, contenido, errores)
    # Transacción 2. Con un envío repetido vuelve a intentarlo si quedó pendiente (un fallo inesperado la primera vez).
    procesar_sin_fallar(request, aplicacion.pk)
    return _respuesta(request, aplicacion, repetido), repetido


def _guardar(request, auxiliar_id, clave, pedido, validado, contenido, errores):
    guardado, aplicacion = None, None
    try:
        with transaction.atomic():
            auxiliar = obtener_auxiliar(auxiliar_id)
            raiz = raiz_de(auxiliar)
            _bloquear_raiz(raiz)
            # Con la raíz bloqueada: un envío con la misma clave que esperaba a este mismo documento ya ve el primero.
            otra = AplicacionAuxiliar.objects.select_related('auxiliar').filter(clave=clave).first()
            if otra is not None:
                return _repetida(request, otra, auxiliar_id, pedido), True
            auxiliar = obtener_auxiliar(auxiliar.pk)   # releído con la raíz bloqueada (y su apertura, por si se sustituyó)
            _exigir_aplicable(auxiliar)
            _, saldo = saldo_de(auxiliar)
            if saldo <= 0:
                raise _error('auxiliar_saldado', 409, auxiliar=_saldo_del_auxiliar(auxiliar))
            no_soportada = _contra_el_documento(auxiliar, pedido, errores)
            if no_soportada:
                raise api.ErrorApi('aplicacion_no_soportada', TEXTOS['no_soportada'], errores=dict(errores))
            errores.comprobar()
            if pedido['importe'] > saldo:
                texto = TEXTOS['importe_excede'].format(importe=importe_texto(pedido['importe']), saldo=importe_texto(saldo))
                raise api.ErrorApi('importe_excede', texto, errores={'importe': [texto]}, saldo=importe_texto(saldo))
            por_id, por_nombre = _autor(request)
            cuenta = pedido['cuenta']
            aplicacion = AplicacionAuxiliar(
                company=request.company, auxiliar=auxiliar, raiz_id=raiz, tipo=pedido['tipo'], subtipo=pedido['subtipo'],
                fecha=pedido['fecha'], importe=pedido['importe'], medio=pedido['medio'], referencia=pedido['referencia'],
                nota=pedido['nota'], cuenta_contrapartida=cuenta, clave=clave, registrado_por_id=por_id,
                registrado_por_nombre=por_nombre)
            if validado is not None:
                nombre, tipo_mime, sha256 = validado
                aplicacion.archivo_nombre, aplicacion.archivo_tipo = nombre, tipo_mime
                aplicacion.archivo_bytes, aplicacion.archivo_sha256 = len(contenido), sha256
                aplicacion.archivo.save(f'cartera.{nombre.rsplit(".", 1)[-1]}', ContentFile(contenido), save=False)
                guardado = aplicacion.archivo.name
            aplicacion.save()
            Contabilizacion.objects.create(
                origen_tipo=ORIGEN, origen_id=aplicacion.pk, evento=EVENTO, estado=PENDIENTE, fecha_contable=aplicacion.fecha,
                origen_numero=auxiliar.documento_numero[:60], origen_fecha=aplicacion.fecha,
                tercero_nombre=auxiliar.tercero_nombre[:200], importe=aplicacion.importe, tesoreria_cuenta=cuenta,
                creado_por_id=por_id, creado_por_nombre=por_nombre)
            audit(request, 'apertura_cobro', company=request.company, accion='registrado', aplicacion=aplicacion.pk,
                  auxiliar=auxiliar.pk, raiz=raiz, tipo=aplicacion.tipo, subtipo=aplicacion.subtipo,
                  importe=importe_texto(aplicacion.importe), sin_respaldo=aplicacion_sin_respaldo(aplicacion),
                  sha256=aplicacion.archivo_sha256 or None,
                  cuenta_contrapartida=cuenta.pk if cuenta is not None else None)   # la declarada, aunque luego cambie
        return aplicacion, False
    except IntegrityError:
        if guardado:
            aplicacion.archivo.storage.delete(guardado)
        existente = AplicacionAuxiliar.objects.select_related('auxiliar').filter(clave=clave).first()
        if existente is None:
            raise
        return _repetida(request, existente, auxiliar_id, pedido), True
    except Exception:
        if guardado:   # la transacción se deshizo: el archivo no queda huérfano en el disco
            aplicacion.archivo.storage.delete(guardado)
        raise


# ---------------------------------------------------------------- contabilizar (transacción 2)

def _vigente_del_linaje(raiz):
    """El documento vigente del linaje en la apertura confirmada (tras un ajuste o una sustitución, el sucesor), con su
    apertura, su línea y su cuenta; None si no lo hay."""
    return (AuxiliarApertura.objects.select_related('apertura', 'linea', 'cuenta')
            .filter(Q(pk=raiz) | Q(raiz_id=raiz), estado=VIGENTE, apertura__estado=CONFIRMADA).order_by('-id').first())


def _cartera_vigente(aplicacion):
    """El documento del linaje que vale para contabilizar y para responder: el vigente de la apertura confirmada (tras un
    ajuste o una sustitución, su sucesor) o, si no lo hay, aquel sobre el que se registró."""
    return (_vigente_del_linaje(aplicacion.raiz_id)
            or AuxiliarApertura.objects.select_related('apertura', 'linea', 'cuenta').get(pk=aplicacion.auxiliar_id))


def _concepto(aplicacion, auxiliar):
    que = NOMBRE_TIPO.get(aplicacion.tipo, aplicacion.tipo)
    if aplicacion.subtipo:
        que = f'{que} ({NOMBRE_SUBTIPO.get(aplicacion.subtipo, aplicacion.subtipo)})'
    documento_ = auxiliar.documento_numero or f'n.º {aplicacion.raiz_id}'
    return f'{que} del saldo inicial {documento_} · {auxiliar.tercero_nombre}'[:300]


def lineas_del_asiento(aplicacion, auxiliar, contrapartida_id):
    """Las dos líneas del asiento estructural (regla 4): la de cartera, con su tercero y su documento (la raíz), y la de
    la contrapartida. Cliente: debe la contrapartida, haber la cartera; proveedor: al revés."""
    importe = aplicacion.importe
    concepto = _concepto(aplicacion, auxiliar)[:200]
    tercero = {'tipo': auxiliar.naturaleza,
               'id': auxiliar.cliente_id if auxiliar.naturaleza == 'cliente' else auxiliar.proveedor_id,
               'identificacion': auxiliar.tercero_identificacion[:20], 'nombre': auxiliar.tercero_nombre[:200]}
    documento_ = {'tipo': 'auxiliar_apertura', 'id': aplicacion.raiz_id, 'numero': auxiliar.documento_numero[:60]}
    cartera_ = {'cuenta_id': auxiliar.cuenta_id, 'concepto': concepto, 'tercero': tercero, 'documento': documento_}
    contra = {'cuenta_id': contrapartida_id, 'concepto': concepto}
    if auxiliar.naturaleza == 'cliente':
        return [{**contra, 'debe': importe, 'haber': CERO}, {**cartera_, 'debe': CERO, 'haber': importe}]
    return [{**cartera_, 'debe': importe, 'haber': CERO}, {**contra, 'debe': CERO, 'haber': importe}]


def _propuesta(lineas):
    return [{'linea': n, 'cuenta_id': linea['cuenta_id'], 'concepto': linea['concepto'], 'debe': importe_texto(linea['debe']),
             'haber': importe_texto(linea['haber']), 'tercero': linea.get('tercero'), 'documento': linea.get('documento'),
             'componente': '', 'selector': '', 'dimension': '', 'clave': '', 'concepto_tributario': ''}
            for n, linea in enumerate(lineas, 1)]


def _hecho(aplicacion, auxiliar, contrapartida_id):
    return {'tipo': aplicacion.tipo, 'subtipo': aplicacion.subtipo, 'fecha': aplicacion.fecha.isoformat(),
            'importe': importe_texto(aplicacion.importe), 'medio': aplicacion.medio, 'referencia': aplicacion.referencia,
            'auxiliar_id': auxiliar.pk, 'raiz_id': aplicacion.raiz_id, 'naturaleza': auxiliar.naturaleza,
            'cuenta_cartera_id': auxiliar.cuenta_id, 'cuenta_contrapartida_id': contrapartida_id,
            'documento': {'tipo': auxiliar.documento_tipo, 'numero': auxiliar.documento_numero},
            'tercero': {'identificacion': auxiliar.tercero_identificacion, 'nombre': auxiliar.tercero_nombre}}


def _huella(hecho):
    texto = json.dumps(hecho, cls=DjangoJSONEncoder, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(texto.encode('ascii')).hexdigest()


def _excepcion(codigo, texto, linea=None, detalle=None):
    return {'codigo': codigo, 'texto': texto, 'linea': linea, 'nivel': 'bloquea', 'detalle': detalle or {}}


def _fijar(expediente, aplicacion, auxiliar, lineas, contrapartida_id):
    """Lo que el expediente guarda del hecho evaluado (antes de confirmar: después queda congelado)."""
    hecho = _hecho(aplicacion, auxiliar, contrapartida_id)
    expediente.hecho, expediente.huella_origen, expediente.propuesta = hecho, _huella(hecho), _propuesta(lineas)
    expediente.tesoreria_cuenta_id = contrapartida_id
    expediente.fecha_contable, expediente.importe = aplicacion.fecha, aplicacion.importe
    expediente.intentos += 1
    expediente.procesado_en = timezone.now()
    expediente.version += 1


def _excepciones_previas(aplicacion, auxiliar, contrapartida):
    """Lo que impide contabilizar antes de pedírselo al diario, con un texto que dice qué hacer (regla 6)."""
    linea_contra = 1 if auxiliar.naturaleza == 'cliente' else 2
    if contrapartida is None:
        return [_excepcion('cuenta_sin_configurar', EXCEPCIONES['cuenta_sin_configurar'], linea_contra)]
    malas = []
    if not contrapartida.activa:
        malas.append(_excepcion('cuenta_inactiva', EXCEPCIONES['cuenta_inactiva'].format(codigo=contrapartida.codigo),
                                linea_contra))
    if not auxiliar.cuenta.activa:
        malas.append(_excepcion('cuenta_inactiva', EXCEPCIONES['cuenta_inactiva'].format(codigo=auxiliar.cuenta.codigo),
                                3 - linea_contra))
    return malas


def _intentar(request, aplicacion, expediente, estricto=False, auditoria=None):
    """Contabiliza la aplicación (con el candado y el expediente bloqueado) o deja el expediente `con_excepcion`. Con
    `estricto` (las rutas a pedido) no guarda la excepción: la lanza como 409 y la transacción se deshace. `auditoria`:
    lo que quien llama añade a la auditoría (contabilizar a pedido: la cuenta de antes y la nueva)."""
    auxiliar = _cartera_vigente(aplicacion)
    contrapartida = (Cuenta.objects.filter(pk=aplicacion.cuenta_contrapartida_id).first()
                     if aplicacion.cuenta_contrapartida_id is not None else None)
    contrapartida_id = contrapartida.pk if contrapartida is not None else None
    lineas = lineas_del_asiento(aplicacion, auxiliar, contrapartida_id)
    excepciones = _excepciones_previas(aplicacion, auxiliar, contrapartida)
    asiento = None
    if not excepciones:
        try:
            with transaction.atomic():
                asiento = diario.contabilizar(
                    tipo='origen', fecha=aplicacion.fecha, concepto=_concepto(aplicacion, auxiliar), lineas=lineas,
                    origen=(ORIGEN, aplicacion.pk, EVENTO, auxiliar.documento_numero[:60], aplicacion.fecha),
                    autor=_autor(request))
        except diario.ErrorDiario as e:
            if estricto:
                raise
            excepciones = [_excepcion(e.codigo, str(e), detalle=e.detalle)]
    if excepciones and estricto:
        raise api.ErrorApi(excepciones[0]['codigo'], excepciones[0]['texto'], 409,
                           excepciones=[{'codigo': x['codigo'], 'texto': x['texto']} for x in excepciones])
    _fijar(expediente, aplicacion, auxiliar, lineas, contrapartida_id)
    if asiento is None:
        expediente.estado, expediente.excepciones = CON_EXCEPCION, excepciones
        expediente.codigo_excepcion = excepciones[0]['codigo'][:40]
    else:
        expediente.estado, expediente.asiento, expediente.excepciones, expediente.codigo_excepcion = (
            CONFIRMADO, asiento, [], '')
        expediente.confirmado_por_id, expediente.confirmado_por_nombre = _autor(request)
        expediente.confirmado_en = timezone.now()
    expediente.save()
    audit(request, 'apertura_cobro', company=request.company, aplicacion=aplicacion.pk,
          accion='contabilizado' if asiento is not None else 'con_excepcion',
          asiento=asiento.pk if asiento is not None else None,
          excepciones=[x['codigo'] for x in excepciones], **(auditoria or {}))
    return expediente


def procesar(request, aplicacion_id):
    """Transacción 2 del registro: con el candado del libro y el expediente bloqueado, contabiliza la aplicación vigente
    cuyo expediente sigue `pendiente` (o la deja `con_excepcion`). Lo demás no lo toca."""
    with candado.libro():
        expediente = _bloquear_expediente(aplicacion_id)
        if expediente is None or expediente.estado != PENDIENTE:
            return expediente
        aplicacion = AplicacionAuxiliar.objects.get(pk=aplicacion_id)
        if aplicacion.estado != VIGENTE:
            return expediente
        return _intentar(request, aplicacion, expediente)


def procesar_sin_fallar(request, aplicacion_id):
    """`procesar` sin que un fallo inesperado deshaga lo que ya está guardado: el expediente queda `pendiente` (lo cuenta
    la causa `aplicaciones_sin_contabilizar`), se registra el error y el mismo envío lo vuelve a intentar."""
    try:
        return procesar(request, aplicacion_id)
    except Exception:   # noqa: BLE001 - el cobro ya está guardado; el expediente sigue pendiente
        logger.exception('No se pudo contabilizar la aplicación %s sobre un saldo inicial: queda pendiente', aplicacion_id)
        return None


# ---------------------------------------------------------------- contabilizar a pedido

def contabilizar(request, aplicacion_id, datos):
    """POST apertura/cartera/aplicaciones/<id>/contabilizar/ `{cuenta_contrapartida_id?, fecha?}`: fija la cuenta de
    contrapartida de una aplicación con excepción (o pendiente) y la contabiliza, en una transacción con el candado: si
    el diario la rechaza (período cerrado…), 409 con su código y no cambia nada. Sobre una anulada con el reverso
    pendiente, hace ese reverso (`fecha`: la del reverso, si la del asiento ya no vale)."""
    api.exigir_permiso(request, ANULAR)
    errores = api.Errores()
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha_reverso'], obligatoria=False)
    pedida = datos.get('cuenta_contrapartida_id')
    with candado.libro():
        aplicacion = obtener_aplicacion(aplicacion_id)
        _bloquear_raiz(aplicacion.raiz_id)
        aplicacion = _bloquear_aplicacion(aplicacion.pk)
        expediente = _bloquear_expediente(aplicacion.pk)
        if expediente is None:
            raise _error('no_existe', 404, TEXTOS['aplicacion_no_existe'])
        if aplicacion.estado == ANULADO:
            if not (expediente.estado == CONFIRMADO and expediente.anulacion_pendiente):
                raise _error('ya_anulado', 409)
            errores.comprobar()
            _reversar(request, aplicacion, expediente, fecha, aplicacion.motivo_anulacion, estricto=True)
            return _respuesta(request, aplicacion)
        if expediente.estado == CONFIRMADO:
            raise _error('ya_confirmado', 409, asiento=diario.referencia(expediente.asiento))
        if expediente.estado not in (PENDIENTE, CON_EXCEPCION):
            raise _rechazo_de_estado(expediente.estado, (PENDIENTE, CON_EXCEPCION), TEXTOS['ya_confirmado'])
        cuenta = None
        if pedida not in (None, ''):
            cuenta = _cuenta(pedida, errores)
        elif aplicacion.cuenta_contrapartida_id is None:
            errores.agregar('cuenta_contrapartida_id', TEXTOS['cuenta_obligatoria'])
        else:
            cuenta = Cuenta.objects.get(pk=aplicacion.cuenta_contrapartida_id)
        _exigir_contrapartida(_cartera_vigente(aplicacion), aplicacion.tipo, cuenta, errores, activa=True)
        errores.comprobar()
        # La cuenta declarada al registrar se reemplaza: queda en la auditoría (la del registro y esta).
        anterior = aplicacion.cuenta_contrapartida_id
        if cuenta.pk != anterior:
            aplicacion.cuenta_contrapartida = cuenta
            aplicacion.save(update_fields=['cuenta_contrapartida'])
        _intentar(request, aplicacion, expediente, estricto=True,
                  auditoria={'cuenta_anterior': anterior, 'cuenta_nueva': cuenta.pk})
    return _respuesta(request, aplicacion)


# ---------------------------------------------------------------- anular

def anular(request, aplicacion_id, datos):
    """POST apertura/cartera/aplicaciones/<id>/anular/ `{motivo, fecha?}`: la marca anulada (devuelve el saldo) y, si
    tenía asiento, lo reversa (`fecha`: la del reverso; sin ella, la del asiento). Transacción 1: raíz → aplicación →
    expediente; transacción 2, con el candado: el reverso. Con el período cerrado (o un fallo) el expediente queda con
    `anulacion_pendiente` y el reverso lo hace después `contabilizar`."""
    api.exigir_permiso(request, ANULAR)
    errores = api.Errores()
    motivo = aperturas._motivo(datos, errores)
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha_reverso'], obligatoria=False)
    with transaction.atomic():
        aplicacion = obtener_aplicacion(aplicacion_id)
        _bloquear_raiz(aplicacion.raiz_id)
        aplicacion = _bloquear_aplicacion(aplicacion.pk)
        if aplicacion.estado == ANULADO:
            raise _error('ya_anulado', 409, aplicacion=dict_aplicacion(
                aplicacion, _expedientes([aplicacion.pk]).get(aplicacion.pk), acciones(request)))
        errores.comprobar()
        aplicacion.estado, aplicacion.anulado_en, aplicacion.motivo_anulacion = ANULADO, timezone.now(), motivo
        aplicacion.anulado_por_id, aplicacion.anulado_por_nombre = _autor(request)
        aplicacion.save(update_fields=['estado', 'anulado_en', 'motivo_anulacion', 'anulado_por_id', 'anulado_por_nombre'])
        expediente = _bloquear_expediente(aplicacion.pk)
        con_asiento = expediente is not None and expediente.estado == CONFIRMADO
        if expediente is not None:
            if con_asiento:
                expediente.anulacion_pendiente = True
            else:
                # Lo anulado sin asiento ya no pide nada (como en _reversar): no conserva la excepción.
                expediente.estado = ANULADO_EXPEDIENTE
                expediente.excepciones, expediente.codigo_excepcion = [], ''
            expediente.version += 1
            expediente.save(update_fields=['anulacion_pendiente', 'estado', 'excepciones', 'codigo_excepcion', 'version'])
        audit(request, 'apertura_cobro_anulado', company=request.company, aplicacion=aplicacion.pk, motivo=motivo,
              importe=importe_texto(aplicacion.importe), asiento=expediente.asiento_id if con_asiento else None)
    if con_asiento:
        try:
            with candado.libro():
                pendiente = _bloquear_expediente(aplicacion.pk)
                _reversar(request, aplicacion, pendiente, fecha, motivo)
        except Exception:   # noqa: BLE001 - la anulación ya está guardada; el reverso queda pendiente
            logger.exception('No se pudo reversar el asiento de la aplicación anulada %s: queda pendiente', aplicacion.pk)
    return _respuesta(request, aplicacion)


def _reversar(request, aplicacion, expediente, fecha, motivo, estricto=False):
    """Con el candado y el expediente bloqueado: el reverso del asiento de una aplicación anulada. Si el diario lo
    rechaza (período cerrado…), el expediente sigue con `anulacion_pendiente` y anota la excepción (o, con `estricto`, el
    rechazo sale como su 409)."""
    if expediente is None or expediente.estado != CONFIRMADO or not expediente.anulacion_pendiente:
        return expediente
    asiento = expediente.asiento
    reverso = None
    if asiento.reversado_por_id is None:
        try:
            with transaction.atomic():
                reverso, _ = diario.reversar(asiento.pk, fecha=fecha, autor=_autor(request), motivo=(
                    f'Anulación del {NOMBRE_TIPO.get(aplicacion.tipo, aplicacion.tipo).lower()} {aplicacion.pk} del saldo '
                    f'inicial: {motivo}')[:300])
        except diario.ErrorDiario as e:
            if estricto:
                raise
            expediente.excepciones = [_excepcion(e.codigo, str(e), detalle=e.detalle)]
            expediente.codigo_excepcion = e.codigo[:40]
            expediente.version += 1
            expediente.save(update_fields=['excepciones', 'codigo_excepcion', 'version'])
            return expediente
    expediente.estado, expediente.anulacion_pendiente = ANULADO_EXPEDIENTE, False
    expediente.excepciones, expediente.codigo_excepcion = [], ''
    expediente.version += 1
    expediente.save(update_fields=['estado', 'anulacion_pendiente', 'excepciones', 'codigo_excepcion', 'version'])
    audit(request, 'apertura_cobro_anulado', company=request.company, aplicacion=aplicacion.pk, accion='reversado',
          asiento=asiento.pk, reverso=reverso.pk if reverso is not None else asiento.reversado_por_id)
    return expediente


# ---------------------------------------------------------------- recontabilizar

def recontabilizar(request, aplicacion_id, datos):
    """POST apertura/cartera/aplicaciones/<id>/recontabilizar/ `{clave, motivo, fecha?}`: para un expediente `divergente`
    (la sustitución de la apertura movió su documento a otra cuenta, Parte E), el reverso del asiento y uno nuevo con la
    cuenta que hoy tiene el documento, en la misma transacción y en un período abierto (`fecha`: la de los dos; sin ella,
    la del cobro). Idempotente por `clave` (RegistroClave). 409 `estado` si no está divergente."""
    api.exigir_permiso(request, ANULAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    motivo = aperturas._motivo(datos, errores)
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha_reverso'], obligatoria=False)
    contenido = {'motivo': motivo, 'fecha': fecha.isoformat() if fecha else None}
    with candado.libro():
        aplicacion = obtener_aplicacion(aplicacion_id)
        _bloquear_raiz(aplicacion.raiz_id)
        aplicacion = _bloquear_aplicacion(aplicacion.pk)
        expediente = _bloquear_expediente(aplicacion.pk)
        hecho = registro_clave.previo(clave, ACCION_RECONTABILIZAR, ORIGEN, aplicacion.pk, contenido)
        if hecho is not None:
            return _respuesta(request, aplicacion, True, **hecho)
        if aplicacion.estado != VIGENTE or expediente is None or expediente.estado != CONFIRMADO or not expediente.divergente:
            raise _rechazo_de_estado(expediente.estado if expediente is not None else None, ('divergente',),
                                     TEXTOS['no_divergente'])
        errores.comprobar()
        autor = _autor(request)
        anterior = expediente.asiento
        reverso, _ = diario.reversar(anterior.pk, fecha=fecha, autor=autor, motivo=(
            f'Recontabilización del {NOMBRE_TIPO.get(aplicacion.tipo, aplicacion.tipo).lower()} {aplicacion.pk}: {motivo}')[:300])
        auxiliar = _cartera_vigente(aplicacion)
        contrapartida_id = aplicacion.cuenta_contrapartida_id
        lineas = lineas_del_asiento(aplicacion, auxiliar, contrapartida_id)
        nuevo = diario.contabilizar(tipo='origen', fecha=fecha or aplicacion.fecha, concepto=_concepto(aplicacion, auxiliar),
                                    lineas=lineas, origen=(ORIGEN, aplicacion.pk, EVENTO, auxiliar.documento_numero[:60],
                                                           aplicacion.fecha), autor=autor)
        # Lo congelado al confirmar (hecho, propuesta, huella, tesorería) solo lo reemplaza recontabilizar, junto al reverso
        # (bloque 3): el expediente deja de estar confirmado dentro de esta misma transacción y vuelve a estarlo con lo nuevo.
        Contabilizacion.objects.filter(pk=expediente.pk).update(estado=PENDIENTE)
        _fijar(expediente, aplicacion, auxiliar, lineas, contrapartida_id)
        expediente.fecha_contable = nuevo.fecha
        expediente.estado, expediente.asiento, expediente.divergente = CONFIRMADO, nuevo, False
        expediente.huella_actual, expediente.hecho_actual, expediente.excepciones, expediente.codigo_excepcion = '', None, [], ''
        expediente.confirmado_por_id, expediente.confirmado_por_nombre = autor
        expediente.confirmado_en = timezone.now()
        expediente.save()
        resultado = {'reverso': diario.referencia(reverso), 'asiento': diario.referencia(nuevo)}
        audit(request, 'apertura_cobro_recontabilizado', company=request.company, aplicacion=aplicacion.pk, motivo=motivo,
              anterior=anterior.pk, reverso=reverso.pk, asiento=nuevo.pk)
        registro_clave.guardar(clave, ACCION_RECONTABILIZAR, ORIGEN, aplicacion.pk, contenido, resultado, autor)
    return _respuesta(request, aplicacion, False, **resultado)
