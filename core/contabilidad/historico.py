"""Documentos importados anteriores al corte (bloque 2, Parte F de contable/bloque-2-especificacion.md; corte 2).

Paquete P7 del recorrido contable: la **guarda de la importación** (regla 4). El resto de la Parte F (la lista con
candidatos, destinar y anular un vínculo) es de P11, que lo añade después en este mismo archivo.

Una empresa que trae sus estados financieros no registra sus años anteriores: sus documentos históricos completan el
respaldo y el detalle de la apertura, sin volver a crear ventas, compras, cartera ni inventario. La importación (XML
subido, lista de claves o reporte del portal del SRI en TXT o Excel: todos terminan en un `DocumentoImportado`) crea
compras con su cuenta por pagar y su stock (`crear_compra`) y registra retenciones recibidas que descuentan la cartera del
cliente (`registrar_retencion`). La guarda se pone delante de esas dos acciones, en sus tres caminos (la ficha de la compra,
la ficha del 07 y la incorporación en lote), con una llamada por punto desde `core/importacion`:

- **Apagada (por defecto, `InicioContable.guarda_importacion = false`) o sin inicio contable:** nada cambia; la
  importación se comporta exactamente como antes (solo una consulta de más: leer el inicio).
- **Encendida** (`POST /contabilidad/api/apertura/guarda-importacion/`, con motivo, evento y auditoría):
  - un documento que **respalda la apertura** queda **bloqueado** (`vinculado`): tiene un `VinculoHistorico` vigente
    (lo destinó P11) o está en un auxiliar vigente de la apertura confirmada: por su clave de acceso, por su id o, en uno
    de proveedores, por el RUC del emisor, el tipo y el número (lo que identifica el comprobante ante el SRI; así quedan
    los auxiliares importados de un Excel, sin la clave). No se incorpora ni confirmándolo: el vínculo se anula antes (P11);
  - un documento **emitido hasta el corte, inclusive**, se marca **«Incluido en la apertura»** (`anterior_al_corte`) y
    pide la confirmación expresa `confirmar_anterior_al_corte`: en la ficha, una casilla; en el lote, el documento queda
    `requiere_datos` y la casilla es global, como las otras tres. Sin ella no se crea nada. Uno ya incorporado o bloqueado
    por otra causa no lleva la marca ni la casilla: no hay nada que confirmar;
  - un documento emitido después del corte no cambia.
- **Nunca lanza ni estropea la transacción que la llama** (regla 4): sus lecturas van en un punto de guardado propio y,
  ante cualquier error (también uno de la base, que en PostgreSQL abortaría la transacción de fuera), deja pasar y lo
  registra en el log. Lo que sí lanza `exigir` es la negativa (ErrorImportacion), que es su trabajo.

Lo que la guarda no cubre (Parte F, regla 5): una compra anterior al corte registrada en /pos/purchase/add/ o desde una
captura no se bloquea ni se avisa; lo verán los bloques 3 y 4. Vincular un documento con una compra o una venta que ya
existen no crea nada: no pasa por la guarda."""
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date

from django.db import transaction
from django.db.models import Q

from core.contabilidad.modelos_apertura import CONFIRMADA, VIGENTE
from core.contabilidad.models import AuxiliarApertura, InicioContable, VinculoHistorico

logger = logging.getLogger(__name__)

ANTERIOR_AL_CORTE, VINCULADO = 'anterior_al_corte', 'vinculado'
CONFIRMACION = 'confirmar_anterior_al_corte'
# Las acciones de la importación que crean operación (compra con su cuenta por pagar y su stock; retención recibida que
# descuenta la cartera del cliente). Vincular con una compra o una venta que ya existen no crea nada.
CREAR_COMPRA, REGISTRAR_RETENCION = 'crear_compra', 'registrar_retencion'
ACCIONES = (CREAR_COMPRA, REGISTRAR_RETENCION)
# Código de la negativa de un documento que respalda la apertura (bloqueo de la ficha y del lote, y error al incorporar).
BLOQUEO = 'vinculado_a_la_apertura'
URL_HISTORICO = '/contabilidad/apertura/historico/'   # «Documentos anteriores al corte» (paginas.PAGINAS, U6)
MARCAS = {ANTERIOR_AL_CORTE: 'Incluido en la apertura', VINCULADO: 'Respalda la apertura'}

# Por acción y tipo de comprobante: (lo que se haría, su efecto repetido, el verbo y su objeto en la negativa, lo que
# nombra la casilla). Las notas de crédito y de débito recibidas también pasan por crear la compra, pero no mueven stock:
# la de crédito descuenta la cuenta por pagar de la compra que modifica y la de débito la suma.
_QUE = {(CREAR_COMPRA, '01'): ('Crear la compra', 'volvería a sumar la cuenta por pagar y el stock', 'crear', 'la compra',
                               'esta compra'),
        (CREAR_COMPRA, '04'): ('Registrar la nota de crédito', 'volvería a descontar la cuenta por pagar del proveedor',
                               'registrar', 'la nota de crédito', 'esta nota de crédito'),
        (CREAR_COMPRA, '05'): ('Registrar la nota de débito', 'volvería a sumar la cuenta por pagar', 'registrar',
                               'la nota de débito', 'esta nota de débito'),
        (REGISTRAR_RETENCION, '07'): ('Registrar la retención', 'volvería a descontar la cartera del cliente y a sumar el '
                                      'crédito tributario', 'registrar', 'la retención', 'esta retención')}
_TIPO_DE = {CREAR_COMPRA: '01', REGISTRAR_RETENCION: '07'}   # el de cada acción si el documento trae otro


def _que(accion, cod_doc):
    return _QUE.get((accion, cod_doc)) or _QUE[(accion, _TIPO_DE[accion])]


# La guarda cuenta el día del corte como incluido (fecha de emisión <= corte): los textos dicen «hasta el corte, inclusive».
TEXTOS = {
    'anterior': ('Emitido el {emision}, hasta el corte de la apertura contable ({corte}, inclusive): su efecto ya está en '
                 'los saldos de la apertura. {accion} {efecto}. Hazlo solo si la apertura no lo incluye; si lo incluye, '
                 'déjalo como respaldo en «Documentos anteriores al corte».'),
    'sin_confirmar': ('Este comprobante se emitió hasta el corte de la apertura contable ({corte}, inclusive) y su efecto ya '
                      'está en los saldos de la apertura: confirma que la apertura no lo incluye para {verbo} {cosa}, o '
                      'déjalo como respaldo en «Documentos anteriores al corte».'),
    'vinculo': ('Este documento respalda la apertura contable (destino «{destino}»): no se incorpora, para no duplicar lo '
                'que ya está en los saldos iniciales. Si el vínculo no correspondía, anúlalo en «Documentos anteriores al '
                'corte» para incorporarlo.'),
    'auxiliar': ('Este comprobante está en el detalle de la apertura contable (cuenta {cuenta}{tercero}{numero}): su saldo '
                 'ya se registró al abrir la contabilidad y no se incorpora otra vez.'),
    'casilla': 'Confirmo que la apertura contable no incluye {esta} (emitida hasta el corte del {corte})',
    'casilla_lote': ('Incorporar también las emitidas hasta el corte de la apertura ({corte}): solo las que la apertura no '
                     'incluye (si no, se duplican cuentas por pagar, stock y retenciones)'),
    'requiere': 'confirmar que la apertura no lo incluye',
}


def _fecha(valor):
    return f'{valor:%d/%m/%Y}' if isinstance(valor, date) else '—'


@dataclass(frozen=True)
class Guarda:
    """Lo que la guarda dice de un documento (solo cuando lo detiene): `codigo` ANTERIOR_AL_CORTE o VINCULADO; `motivo`
    `fecha`, `vinculo` o `auxiliar`; `detalle`, lo que lo vincula (el vínculo `{id, destino}` o el auxiliar `{id, cuenta,
    tercero, numero}`); `cod_doc`, el tipo del comprobante (elige el texto: factura, nota de crédito o de débito, 07)."""
    codigo: str
    motivo: str
    fecha_corte: date
    fecha_emision: date | None
    detalle: dict = field(default_factory=dict)
    cod_doc: str = '01'

    @property
    def bloquea(self):
        return self.codigo == VINCULADO

    def texto(self, accion=CREAR_COMPRA):
        """Lo que ve la usuaria junto al documento (ficha y lote)."""
        if self.motivo == 'vinculo':
            return TEXTOS['vinculo'].format(destino=self.detalle.get('destino_nombre') or self.detalle.get('destino', ''))
        if self.motivo == 'auxiliar':
            d = self.detalle
            return TEXTOS['auxiliar'].format(
                cuenta=' '.join(x for x in (d.get('cuenta_codigo'), d.get('cuenta_nombre')) if x),
                tercero=f', {d["tercero"]}' if d.get('tercero') else '',
                numero=f', documento {d["numero"]}' if d.get('numero') else '')
        accion_texto, efecto, *_ = _que(accion, self.cod_doc)
        return TEXTOS['anterior'].format(emision=_fecha(self.fecha_emision), corte=_fecha(self.fecha_corte),
                                         accion=accion_texto, efecto=efecto)

    def negativa(self, accion=CREAR_COMPRA):
        """El error de incorporar sin la confirmación (anterior al corte)."""
        _, _, verbo, cosa, _ = _que(accion, self.cod_doc)
        return TEXTOS['sin_confirmar'].format(corte=_fecha(self.fecha_corte), verbo=verbo, cosa=cosa)

    def como_dict(self, accion=CREAR_COMPRA):
        """`apertura` de la propuesta de la compra, del ítem del lote y de la ficha del 07."""
        return {'codigo': self.codigo, 'motivo': self.motivo, 'marca': MARCAS[self.codigo], 'texto': self.texto(accion),
                'fecha_corte': self.fecha_corte.isoformat(),
                'fecha_emision': self.fecha_emision.isoformat() if self.fecha_emision else None,
                'confirmacion': None if self.bloquea else CONFIRMACION,
                'casilla': None if self.bloquea else TEXTOS['casilla'].format(esta=_que(accion, self.cod_doc)[4],
                                                                              corte=_fecha(self.fecha_corte)),
                'vinculo': ({'id': self.detalle.get('id'), 'destino': self.detalle.get('destino')}
                            if self.motivo == 'vinculo' else None),
                'auxiliar': ({'id': self.detalle.get('id'), 'cuenta': self.detalle.get('cuenta_codigo')}
                             if self.motivo == 'auxiliar' else None),
                'url': URL_HISTORICO}


# ---------------------------------------------------------------- lectura (nunca lanza)

# Lo leído para un lote entero (plan de la incorporación): {company_id, ids, guardas} mientras dura `lectura_de_lote`.
_lote = ContextVar('fpa_guarda_lote', default=None)


def _id_de(company):
    return getattr(company, 'pk', company)


def _inicio(company_id):
    """`(fecha_corte, guarda_importacion)` del inicio contable de la empresa, o None."""
    return (InicioContable.all_companies.filter(company_id=company_id)
            .values_list('fecha_corte', 'guarda_importacion').first())


def _leer(company_id, documentos, inicio):
    """{documento.pk: Guarda} de los documentos que la guarda detiene (inicio ya leído y con la guarda encendida). Dos
    consultas, sean cuantos sean los documentos.

    Un auxiliar vigente de la apertura confirmada respalda el documento por su id, por su clave de acceso o, si es de
    proveedores, por el RUC del emisor, el tipo y el número: los auxiliares importados de un Excel traen el tercero y el
    número sin la clave, y ante el SRI ese trío es único. Solo los de proveedores: el documento de un auxiliar de clientes
    lo emitió la empresa, no el tercero, y una factura recibida de ese mismo RUC con el mismo número es otra."""
    corte = inicio[0]
    ids = [d.pk for d in documentos]
    claves = {d.clave_acceso for d in documentos if d.clave_acceso}
    rucs = {d.emisor_ruc for d in documentos if d.emisor_ruc}
    numeros = {d.numero for d in documentos if d.numero}
    vinculos = {v['documento_importado_id']: v for v in VinculoHistorico.all_companies.filter(
        company_id=company_id, estado=VIGENTE, documento_importado_id__in=ids).values('id', 'documento_importado_id', 'destino')}
    por_id, por_clave, por_numero = {}, {}, {}
    condicion = Q(documento_importado_id__in=ids)
    if claves:
        condicion |= Q(clave_acceso__in=claves)
    if rucs and numeros:   # en la misma consulta: el cruce exacto (RUC, tipo, número) se hace abajo
        condicion |= Q(naturaleza='proveedor', tercero_identificacion__in=rucs, documento_numero__in=numeros)
    for a in (AuxiliarApertura.all_companies.filter(company_id=company_id, estado=VIGENTE, apertura__estado=CONFIRMADA)
              .filter(condicion).order_by('id')
              .values('id', 'documento_importado_id', 'clave_acceso', 'naturaleza', 'cuenta__codigo', 'cuenta__nombre',
                      'tercero_identificacion', 'tercero_nombre', 'documento_tipo', 'documento_numero')):
        if a['documento_importado_id'] is not None:
            por_id.setdefault(a['documento_importado_id'], a)
        if a['clave_acceso']:
            por_clave.setdefault(a['clave_acceso'], a)
        if a['naturaleza'] == 'proveedor' and a['tercero_identificacion'] and a['documento_numero']:
            por_numero.setdefault((a['tercero_identificacion'], a['documento_tipo'], a['documento_numero']), a)
    destinos = dict(VinculoHistorico._meta.get_field('destino').choices)
    guardas = {}
    for d in documentos:
        vinculo = vinculos.get(d.pk)
        auxiliar = (por_id.get(d.pk) or (por_clave.get(d.clave_acceso) if d.clave_acceso else None)
                    or por_numero.get((d.emisor_ruc, d.cod_doc, d.numero)))
        if vinculo is not None:
            guardas[d.pk] = Guarda(VINCULADO, 'vinculo', corte, d.fecha_emision,
                                   {**vinculo, 'destino_nombre': destinos.get(vinculo['destino'], vinculo['destino'])},
                                   cod_doc=d.cod_doc)
        elif auxiliar is not None:
            guardas[d.pk] = Guarda(VINCULADO, 'auxiliar', corte, d.fecha_emision,
                                   {'id': auxiliar['id'], 'cuenta_codigo': auxiliar['cuenta__codigo'],
                                    'cuenta_nombre': auxiliar['cuenta__nombre'], 'tercero': auxiliar['tercero_nombre'],
                                    'numero': auxiliar['documento_numero']}, cod_doc=d.cod_doc)
        elif d.fecha_emision is not None and d.fecha_emision <= corte:
            guardas[d.pk] = Guarda(ANTERIOR_AL_CORTE, 'fecha', corte, d.fecha_emision, cod_doc=d.cod_doc)
    return guardas


def _revisar(company_id, documentos):
    """(inicio o None, {pk: Guarda}). Un punto de guardado propio y, ante cualquier error, deja pasar: (None, {})."""
    try:
        with transaction.atomic():
            inicio = _inicio(company_id)
            if inicio is None or not inicio[1]:
                return None, {}
            return inicio, _leer(company_id, documentos, inicio)
    except Exception:   # noqa: BLE001 - regla 4: la guarda nunca impide importar por un fallo propio
        logger.exception('Guarda de la importación: no se pudo comprobar %s documento(s) de la empresa %s; se dejan pasar',
                         len(documentos), company_id)
        return None, {}


def guardas(company, documentos):
    """{documento.pk: Guarda} de los documentos que la guarda detiene (los demás no aparecen). Dentro de
    `lectura_de_lote` no consulta nada para los documentos del lote."""
    company_id = _id_de(company)
    leido = _lote.get()
    if leido is not None and leido['company_id'] == company_id and all(d.pk in leido['ids'] for d in documentos):
        return {d.pk: leido['guardas'][d.pk] for d in documentos if d.pk in leido['guardas']}
    return _revisar(company_id, list(documentos))[1]


def guarda(company, documento):
    """La Guarda del documento, o None si no lo detiene (apagada, sin inicio, emitido después del corte o error)."""
    return guardas(company, [documento]).get(documento.pk)


def guarda_incorporacion(company, documento):
    """La forma de la especificación (Parte F, regla 4): `None | 'anterior_al_corte' | 'vinculado'`."""
    resultado = guarda(company, documento)
    return resultado.codigo if resultado else None


@contextmanager
def lectura_de_lote(company, documentos):
    """Para el plan de la incorporación en lote: lee una vez (el inicio y, encendida, los vínculos y los auxiliares de
    todos los documentos: tres consultas) y deja la lectura a mano de `guardas` mientras dura. Devuelve la fecha de corte
    si la guarda actúa, o None."""
    documentos = [d for d in documentos if d is not None]
    company_id = _id_de(company)
    inicio, leidas = _revisar(company_id, documentos)
    token = _lote.set({'company_id': company_id, 'ids': {d.pk for d in documentos}, 'guardas': leidas})
    try:
        yield inicio[0] if inicio else None
    finally:
        _lote.reset(token)


# ---------------------------------------------------------------- lo que usa core/importacion (una llamada por punto)

def marcar(destino, documento, accion):
    """Añade a `destino` (la propuesta de la compra o el ítem del plan del lote: un dict con `bloqueos` y `confirmaciones`)
    lo que dice la guarda, y deja en `destino['apertura']` su marca (o None): bloqueado, el bloqueo (si no está ya);
    anterior al corte, la confirmación, salvo que `destino` ya traiga un bloqueo (ya incorporado, ya registrado u otra
    causa): entonces no hay nada que confirmar y no lleva la marca ni la casilla. Devuelve la Guarda o None.

    Quien añade un bloqueo después (el lote, `sin_permiso`) quita también la marca de un anterior al corte
    (`importacion.servicios._plan_documento`)."""
    resultado = guarda(documento.company_id, documento) if accion in ACCIONES else None
    destino['apertura'] = resultado.como_dict(accion) if resultado else None
    if resultado is None:
        return None
    if resultado.bloquea:
        if not any(b.get('codigo') == BLOQUEO for b in destino['bloqueos']):
            destino['bloqueos'].append({'codigo': BLOQUEO, 'texto': resultado.texto(accion), 'compra_id': None})
    elif destino['bloqueos']:
        destino['apertura'] = None
        return None
    elif CONFIRMACION not in destino['confirmaciones']:
        destino['confirmaciones'].append(CONFIRMACION)
    return resultado


def confirmado(valor):
    """La casilla marcada: un booleano de JSON o «si», «sí», «true», «1», «on» de un formulario."""
    if isinstance(valor, bool):
        return valor
    return str(valor or '').strip().lower() in ('si', 'sí', 'true', '1', 'on')


def exigir(documento, confirmacion, accion=CREAR_COMPRA, *, bloquear=False):
    """Punto de comprobación al incorporar (dentro de la transacción que crea la compra o registra la retención): lanza
    ErrorImportacion con `vinculado_a_la_apertura` si el documento respalda la apertura, o con
    `confirmar_anterior_al_corte` si es anterior al corte y no viene confirmado. `bloquear`: toma antes el documento (el
    paso 0 de la Parte F, el mismo que toma `destinar`), para quien llama sin tenerlo bloqueado; solo con la guarda
    encendida. Lee siempre de nuevo (nunca lo de un lote)."""
    from core.importacion.models import DocumentoImportado
    from core.importacion.servicios import ErrorImportacion
    resultado = None
    try:
        with transaction.atomic():
            inicio = _inicio(documento.company_id)
            if inicio is not None and inicio[1]:
                if bloquear:
                    list(DocumentoImportado.objects.select_for_update(of=('self',)).filter(pk=documento.pk)
                         .values_list('pk', flat=True))
                resultado = _leer(documento.company_id, [documento], inicio).get(documento.pk)
    except Exception:   # noqa: BLE001 - regla 4
        logger.exception('Guarda de la importación: no se pudo comprobar el documento %s; se deja pasar', documento.pk)
        return
    if resultado is None:
        return
    if resultado.bloquea:
        raise ErrorImportacion(resultado.texto(accion), BLOQUEO)
    if not confirmado(confirmacion):
        raise ErrorImportacion(resultado.negativa(accion), CONFIRMACION)


def del_plan(fecha_corte):
    """`guarda` del plan del lote: None si no actúa; si actúa, lo que la pantalla necesita para pintar la casilla global."""
    if fecha_corte is None:
        return None
    return {'activa': True, 'fecha_corte': fecha_corte.isoformat(), 'confirmacion': CONFIRMACION,
            'casilla': TEXTOS['casilla_lote'].format(corte=_fecha(fecha_corte)), 'requiere': TEXTOS['requiere'],
            'url': URL_HISTORICO}


# ======================================================================================================================
# P11 · Documentos anteriores al corte (Parte F, reglas 1 a 3, e I3 del cierre del corte 1): la lista con sus candidatos,
# destinar un documento y anular su vínculo. Lo de arriba (la guarda, P7) no cambia: esto lo usa (`guarda`, `guardas`,
# `lectura_de_lote`) y la guarda ve lo que esto escribe (el `VinculoHistorico` vigente y el `documento_importado_id` del
# auxiliar completado).
#
# Una empresa que trae sus estados financieros no registra sus años anteriores: el XML de una factura que está en la
# cartera inicial completa ese documento (clave de acceso, fecha y total, solo en los campos vacíos) y queda vinculado a
# él (`auxiliar_apertura`); uno que no está en el detalle queda como respaldo de la apertura (`consulta`); en la
# reconstrucción histórica, uno emitido dentro del historial espera al motor de reglas del bloque 3 (`reconstruccion`).
# Destinar nunca crea venta, compra, cuenta por cobrar o por pagar, impuestos, asiento, stock ni kardex, y no toma el
# candado del libro.
#
# Bloqueos, en el orden global (decisión común 4): el documento importado (paso 0, el mismo que toma la importación al
# crear la compra o registrar el 07: así una incorporación que llega a la vez espera y ve el vínculo) → la apertura
# confirmada → el auxiliar. Idempotente por `clave` (VinculoHistorico.clave, UNIQUE por empresa) y por el UNIQUE parcial
# de un vínculo vigente por documento y por auxiliar.

from django.db import IntegrityError  # noqa: E402
from django.db.models import Count, Exists, OuterRef  # noqa: E402
from django.http import JsonResponse  # noqa: E402
from django.utils import timezone  # noqa: E402

from core.contabilidad import api, auxiliares, inicio_contable, paginacion  # noqa: E402
from core.contabilidad import apertura as aperturas  # noqa: E402
from core.contabilidad import capacidades as cap  # noqa: E402
from core.contabilidad.modelos_apertura import ANULADO, DE_TERCERO, DESTINOS, NATURALEZAS  # noqa: E402
from core.contabilidad.models import Apertura  # noqa: E402
from core.importacion.models import DocumentoImportado  # noqa: E402
from core.tenancy.models import audit  # noqa: E402

# Permisos: se piden TODOS (especificación, Parte F: ver = view_apertura + view_documentoimportado; destinar y anular un
# vínculo = add_apertura + view_documentoimportado). El de la importación no se añade a nadie: el Contador lo tiene por
# los módulos de /importacion/. Revisar el documento en la importación (marcarlo aprobado) pide además el suyo.
VER_HISTORICO = ('view_apertura', 'view_documentoimportado')
DESTINAR = ('add_apertura', 'view_documentoimportado')
REVISAR_IMPORTADO = 'change_documentoimportado'

CONSULTA, AUXILIAR_APERTURA, RECONSTRUCCION = 'consulta', 'auxiliar_apertura', 'reconstruccion'
VALORES_DESTINO = tuple(d for d, _ in DESTINOS)
NOMBRE_DESTINO = dict(DESTINOS)
ESTADOS_DE_LA_LISTA = ('pendiente', 'destinado', 'todos')
# Lo que puede ser un documento de la cartera inicial (facturas y notas). Un 07 respalda o se reconstruye, nunca es cartera.
DE_CARTERA = ('01', '04', '05')
DE_LA_EMPRESA = ('emitido', 'recibido')
NOTA_MAX = 300
# Lo que el XML completa en el documento de la cartera inicial (solo si está vacío; auxiliares.completar_campos).
CAMPOS_DEL_XML = ('documento_importado_id', 'clave_acceso', 'documento_fecha', 'documento_total')
# Ya está en la operación (compra creada, venta vinculada, 07 registrado o vinculado a mano) o descartado: no se destina.
INCORPORADO = Q(compra__isnull=False) | Q(venta__isnull=False) | Q(estado_revision__in=('vinculado', 'descartado'))
URL_DOCUMENTO_API = '/importacion/api/documentos/{id}/'

T = {
    'no_existe': 'El documento importado no existe o es de otra empresa.',
    'vinculo_no_existe': 'El vínculo no existe o es de otra empresa.',
    'estado_lista': 'Elige qué documentos ver: pendiente, destinado o todos.',
    'destino': 'Elige el destino: consulta, auxiliar de la apertura o reconstrucción.',
    'nota': 'Escribe la nota como texto.',
    'nota_larga': f'La nota admite hasta {NOTA_MAX} caracteres.',
    'caracteres': aperturas.TEXTOS['caracteres_de_control'],
    'auxiliar_id': 'Elige el documento de la cartera inicial (el número de su auxiliar).',
    'auxiliar_sin_destino': 'Solo el destino «Auxiliar de la apertura» lleva un documento de la cartera inicial.',
    'booleano': 'Indica verdadero o falso.',
    'inicio_sin_configurar': inicio_contable.TEXTOS['inicio_sin_configurar'],
    'apertura_sin_confirmar': 'Confirma la apertura contable: los documentos anteriores al corte respaldan o detallan sus '
                              'saldos iniciales.',
    'ya_destinado': 'Este documento ya tiene destino («{destino}»): anula ese vínculo para darle otro.',
    'sin_xml': 'Este documento todavía no tiene su XML autorizado: no se puede destinar.',
    'sin_clasificar': 'Este documento no está clasificado como emitido ni recibido por la empresa («{clasificacion}»): '
                      'clasifícalo en la importación antes de destinarlo.',
    'con_compra': 'Este documento ya se incorporó como compra: su efecto está en la operación y no respalda la apertura.',
    'con_venta': 'Este documento está vinculado con una venta de la aplicación: su efecto está en la operación y no '
                 'respalda la apertura.',
    'registrado': 'Este documento ya está vinculado a un registro de la aplicación: su efecto está en la operación y no '
                  'respalda la apertura.',
    'descartado': 'Este documento está descartado en la importación: reábrelo allí para darle un destino.',
    'verificacion': 'No se puede destinar: {frase}. Un comprobante que el SRI no autoriza no respalda la apertura.',
    'sin_fecha': 'El documento no tiene fecha de emisión: no se sabe si es anterior al corte.',
    'posterior': 'El documento es del {fecha}, posterior al corte de la apertura ({corte}): no está en los saldos '
                 'iniciales; se incorpora por la importación.',
    'posterior_historial': 'El documento es del {fecha}, posterior al historial ({hasta}): es operación de la aplicación; '
                           'se incorpora por la importación.',
    'rango_solapado': 'El documento es del {fecha}, hasta el corte de la apertura ({corte}, inclusive): su efecto ya está en '
                      'los saldos iniciales. La reconstrucción es solo para el historial, después del corte: déjalo como '
                      'consulta o completa con él un documento de la cartera inicial.',
    'no_es_cartera': 'Un comprobante de retención no es un documento de la cartera inicial: déjalo como consulta.',
    'sin_candidato': 'Ningún documento de la cartera inicial coincide con este comprobante (por la clave de acceso, o por el '
                     'tercero y el número): elige el documento o déjalo como consulta.',
    'candidato_ambiguo': '{n} documentos de la cartera inicial coinciden con este comprobante: elige cuál es.',
    'confirmar_coincidencia': 'Confirma que el documento {numero} de la cartera inicial es este comprobante: coinciden el '
                              'tercero y el número, no la clave de acceso.',
    'auxiliar_no_existe': 'El auxiliar no es un documento vigente de la apertura confirmada.',
    'auxiliar_no_coincide': 'Lo que trae el XML no coincide con el documento de la cartera inicial: revisa los campos '
                            'marcados. Nada se cambió.',
    'naturaleza': 'El comprobante es de {doc} y el documento de la cartera inicial es de {aux}.',
    'tercero_otro': 'El comprobante es de {doc} y el documento de la cartera inicial, de {aux}.',
    'tipo_otro': 'El comprobante es del tipo {doc} y el documento de la cartera inicial, del {aux}.',
    'numero_otro': 'El comprobante es el {doc} y el documento de la cartera inicial, el {aux}.',
    'campo_otro': 'El documento de la cartera inicial ya tiene {aux} y el XML trae {doc}: solo se completa un campo vacío; '
                  'un cambio es un ajuste de la apertura.',
    'otro_importado': 'El documento de la cartera inicial ya está completado con otro documento importado (n.º {id}).',
    'vencimiento_antes': 'El vencimiento del documento ({vencimiento}) es anterior a la fecha del XML ({fecha}).',
    'en_otro_auxiliar': 'Este comprobante ya está en el auxiliar {id} de la apertura (misma clave de acceso): destínalo a ese.',
    'auxiliar_vinculado': 'El documento de la cartera inicial ya está vinculado con otro documento importado (n.º {id}): '
                          'anula ese vínculo antes.',
    'no_concilia': 'El total del comprobante ({total}) es menor que el saldo inicial del documento en la apertura ({saldo}): '
                   'un saldo no pasa del total del documento. Revisa cuál de los dos corregir (un cambio del saldo es un '
                   'ajuste de la apertura).',
    'clave_usada': aperturas.TEXTOS['clave_usada'],
    'ya_anulado': 'Este vínculo ya está anulado.',
    'conserva': 'El auxiliar {id} conserva lo que completó este documento ({campos}): anular el vínculo no lo vacía y la '
                'importación lo sigue tratando como parte de la apertura. Un cambio es un ajuste de la apertura.',
    # revisión del documento en la importación (regla 3)
    'revision_aprobada': 'El documento queda aprobado en la importación. Su propuesta contable de la importación no se '
                         'contabiliza: la apertura ya tiene su efecto.',
    'revision_ya': 'El documento ya estaba aprobado en la importación.',
    'revision_sin_permiso': 'La revisión del documento en la importación queda pendiente: la hace quien puede revisar '
                            'documentos importados. El destino ya está guardado.',
    'revision_rechazada': 'La revisión del documento en la importación queda pendiente: {motivo} El destino ya está guardado.',
    # efectos previstos (lo que la pantalla dice antes de elegir)
    'efecto_consulta': 'Queda como respaldo de la apertura, sin efecto propio: no crea venta, compra, cuenta por cobrar o '
                       'por pagar, impuestos, asiento, stock ni kardex. Con la guarda encendida, la importación ya no lo '
                       'incorpora.',
    'efecto_auxiliar': 'Completa el documento de la cartera inicial con lo que trae el XML (clave de acceso, fecha y '
                       'total), solo en sus campos vacíos, y lo vincula: no cambia su saldo ni crea venta, compra, cuenta '
                       'por cobrar o por pagar, impuestos, asiento ni stock.',
    'efecto_reconstruccion': 'Lo destina a la reconstrucción del historial ({desde} a {hasta}): sus asientos los producirá '
                             'el motor de reglas cuando su regla esté aprobada; hasta entonces no se contabiliza nada.',
    # razones de un candidato
    'razon_clave': 'Misma clave de acceso',
    'razon_numero': 'Mismo {tercero} ({identificacion}) y número ({numero})',
}
NOMBRE_NATURALEZA = {'cliente': 'clientes', 'proveedor': 'proveedores'}
NOMBRE_CAMPO = {'clave_acceso': 'la clave de acceso', 'documento_fecha': 'la fecha', 'documento_total': 'el total',
                'documento_importado_id': 'el documento importado'}


def _iso(valor):
    return valor.isoformat() if valor is not None else None


def _texto_de(campo, valor):
    if valor is None or valor == '':
        return '—'
    if campo == 'documento_fecha' or isinstance(valor, date):
        return _fecha(valor)
    if campo == 'documento_total':
        return aperturas.importe_texto(valor)
    return str(valor)


def tiene_todos(request, permisos):
    """El rol tiene todos esos permisos (api.ApiContable y capacidades leen una tupla como «basta uno»)."""
    return all(cap.tiene(request, p) for p in permisos)


def faltan_permisos(request, permisos):
    return [p for p in permisos if not cap.tiene(request, p)]


def exigir_todos(request, permisos):
    """403 `sin_permiso` con los permisos que faltan (en estas rutas hacen falta todos)."""
    faltan = faltan_permisos(request, permisos)
    if faltan:
        raise api.Rechazo(cap.rechazo_sin_permiso(faltan))


def _naturaleza_de(documento):
    """La cartera a la que pertenecería: lo emitido por la empresa es de clientes; lo recibido, de proveedores."""
    return 'cliente' if documento.clasificacion == 'emitido' else 'proveedor'


def _tercero_de(documento):
    """(identificación, nombre) del otro: el receptor de lo emitido, el emisor de lo recibido."""
    if documento.clasificacion == 'emitido':
        return documento.receptor_identificacion, documento.receptor_razon_social
    return documento.emisor_ruc, documento.emisor_razon_social


def _limite(inicio):
    """Hasta qué fecha llega lo que esta parte trata: el corte o, en la modalidad por historial, el final del historial."""
    if inicio.modalidad == inicio_contable.HISTORIAL and inicio.historial_hasta:
        return inicio.historial_hasta
    return inicio.fecha_corte


def _alcance(inicio):
    """Los documentos que esta parte trata: procesados, de la empresa (emitidos o recibidos) y emitidos hasta el corte o,
    en la modalidad por historial, hasta el final del historial."""
    return Q(estado_procesamiento='procesado', clasificacion__in=DE_LA_EMPRESA, fecha_emision__isnull=False,
             fecha_emision__lte=_limite(inicio))


def _con_vinculo():
    return Exists(VinculoHistorico.objects.filter(documento_importado_id=OuterRef('pk'), estado=VIGENTE))


def _faltan(inicio, apertura):
    if inicio is None:
        return [cap.dato('inicio_sin_configurar', T['inicio_sin_configurar'], cap.URL_APERTURA)]
    if apertura is None:
        return [cap.dato('apertura_sin_confirmar', T['apertura_sin_confirmar'], cap.URL_APERTURA)]
    return []


def _estado_del_documento(documento):
    """(código, texto) si el documento no se puede destinar por su estado en la importación (409 `estado`), o None."""
    d = documento
    if d.estado_procesamiento != 'procesado':
        return 'sin_xml', T['sin_xml']
    if d.clasificacion not in DE_LA_EMPRESA:
        return 'sin_clasificar', T['sin_clasificar'].format(clasificacion=d.get_clasificacion_display())
    if d.compra_id is not None:
        return 'con_compra', T['con_compra']
    if d.venta_id is not None:
        return 'con_venta', T['con_venta']
    if d.estado_revision == 'vinculado':
        return 'registrado', T['registrado']
    if d.estado_revision == 'descartado':
        return 'descartado', T['descartado']
    return None


def _bloqueo_de(documento):
    """Por qué no se destina (`{codigo, texto}`), o None: su estado en la importación o, I3, un rechazo del SRI
    (DocumentoImportado.VERIFICACION_BLOQUEA, la constante del modelo; el texto distingue `rechazo_anterior`)."""
    estado = _estado_del_documento(documento)
    if estado is not None:
        return {'codigo': estado[0], 'texto': estado[1]}
    if documento.estado_verificacion in DocumentoImportado.VERIFICACION_BLOQUEA:
        return {'codigo': 'verificacion', 'texto': T['verificacion'].format(frase=documento.verificacion_en_frase())}
    return None


def _destinos_de(documento, inicio):
    """Los destinos que admite por su fecha y su tipo (regla 1)."""
    fecha, corte = documento.fecha_emision, inicio.fecha_corte
    if fecha is None or fecha > _limite(inicio):
        return []
    destinos = [CONSULTA]
    if fecha <= corte and documento.cod_doc in DE_CARTERA:
        destinos.append(AUXILIAR_APERTURA)
    if inicio.modalidad == inicio_contable.HISTORIAL and fecha > corte:
        destinos.append(RECONSTRUCCION)
    return destinos


# ---------------------------------------------------------------- candidatos (regla 2)

def _auxiliares_de(apertura, documentos):
    """Los documentos de cartera vigentes de la apertura confirmada que pueden ser alguno de estos comprobantes: por su
    clave de acceso, por el tercero y el número, o porque uno de ellos ya los completó. Una consulta para todos."""
    documentos = [d for d in documentos if d.cod_doc in DE_CARTERA]
    if apertura is None or not documentos:
        return []
    claves = {d.clave_acceso for d in documentos if d.clave_acceso}
    terceros = {_tercero_de(d)[0] for d in documentos if _tercero_de(d)[0]}
    numeros = {d.numero for d in documentos if d.numero}
    condicion = Q(documento_importado_id__in=[d.pk for d in documentos])
    if claves:
        condicion |= Q(clave_acceso__in=claves)
    if terceros and numeros:
        condicion |= Q(tercero_identificacion__in=terceros, documento_numero__in=numeros)
    return list(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE, naturaleza__in=DE_TERCERO)
                .filter(condicion).select_related('cuenta').order_by('id'))


def _es_el_mismo(documento, auxiliar):
    """El auxiliar ya es este comprobante: tiene su clave de acceso o lo completó él."""
    return (bool(auxiliar.clave_acceso) and auxiliar.clave_acceso == documento.clave_acceso) or (
        auxiliar.documento_importado_id == documento.pk)


def _coincidencias(documento, filas, ocupados):
    """`[(auxiliar, exacto, razones)]` del comprobante. Por clave de acceso, si un documento de la cartera la tiene
    (coincidencia exacta: ese, y ningún otro); si no, los del mismo tercero, misma naturaleza y mismo número (y tipo, si
    el auxiliar lo trae), sin otra clave ni otro documento importado. `ocupados`: `{auxiliar_id: documento_importado_id}`
    de los vínculos vigentes (uno con otro documento no es candidato). No se inventa una clave."""
    if documento.cod_doc not in DE_CARTERA:
        return []
    exactos = [(a, True, ['clave_acceso']) for a in filas if _es_el_mismo(documento, a)
               and ocupados.get(a.pk) in (None, documento.pk)]
    if exactos:
        return exactos
    naturaleza = _naturaleza_de(documento)
    identificacion, _ = _tercero_de(documento)
    encontrados = []
    for a in filas:
        if (a.naturaleza != naturaleza or not identificacion or a.tercero_identificacion != identificacion
                or not documento.numero or a.documento_numero != documento.numero or a.documento_tipo not in ('', documento.cod_doc)
                or a.clave_acceso or a.documento_importado_id is not None or ocupados.get(a.pk) not in (None, documento.pk)):
            continue
        razones = ['tercero', 'numero'] + (['tipo'] if a.documento_tipo == documento.cod_doc else [])
        razones += ['fecha'] if a.documento_fecha is not None and a.documento_fecha == documento.fecha_emision else []
        razones += ['total'] if a.documento_total is not None and a.documento_total == documento.importe_total else []
        encontrados.append((a, False, razones))
    return encontrados


def _dict_candidato(auxiliar, exacto, razones):
    a = auxiliar
    texto = T['razon_clave'] if exacto else T['razon_numero'].format(
        tercero='cliente' if a.naturaleza == 'cliente' else 'proveedor', identificacion=a.tercero_identificacion,
        numero=a.documento_numero)
    return {'auxiliar_id': a.pk, 'exacto': exacto, 'razones': razones, 'texto': texto,
            'saldo_inicial': aperturas.importe_texto(a.saldo_inicial), 'linea_id': a.linea_id, 'naturaleza': a.naturaleza,
            'cuenta': {'id': a.cuenta_id, 'codigo': a.cuenta.codigo, 'nombre': a.cuenta.nombre},
            'tercero': {'identificacion': a.tercero_identificacion, 'nombre': a.tercero_nombre},
            'documento': {'tipo': a.documento_tipo, 'numero': a.documento_numero, 'fecha': _iso(a.documento_fecha),
                          'total': aperturas.importe_texto(a.documento_total), 'clave_acceso': a.clave_acceso},
            'pendiente': auxiliares.pendiente_de(a)}


# ---------------------------------------------------------------- lectura

def dict_vinculo(vinculo):
    v = vinculo
    return {'id': v.pk, 'documento_id': v.documento_importado_id, 'destino': v.destino,
            'destino_nombre': NOMBRE_DESTINO.get(v.destino, v.destino), 'auxiliar_id': v.auxiliar_id,
            'apertura_id': v.apertura_id, 'coincidencia': v.coincidencia, 'estado': v.estado, 'nota': v.nota,
            'documento': {'clave_acceso': v.clave_acceso, 'tipo': v.documento_tipo, 'numero': v.documento_numero,
                          'fecha_emision': _iso(v.fecha_emision)},
            'decidido_por': v.decidido_por_nombre or None, 'decidido_en': _iso(v.decidido_en),
            'anulado_por': v.anulado_por_nombre or None, 'anulado_en': _iso(v.anulado_en),
            'motivo_anulacion': v.motivo_anulacion}


@dataclass
class _Lectura:
    """Lo que la lista necesita de una página entera, leído con consultas agregadas (no una por documento)."""
    inicio: object
    apertura: object
    vinculos: dict        # {documento_id: VinculoHistorico vigente}
    auxiliares: list      # documentos de cartera de la apertura confirmada que pueden ser alguno de la página
    ocupados: dict        # {auxiliar_id: documento_importado_id} de sus vínculos vigentes
    acciones: dict


def _acciones(request):
    """Lo que el rol y la licencia dejan hacer (antes de mirar cada documento)."""
    destinar = not cap.licencia(request)['solo_consulta'] and tiene_todos(request, DESTINAR)
    return {'destinar': destinar, 'aprobar': destinar and cap.tiene(request, REVISAR_IMPORTADO)}


def _lectura(request, inicio, apertura, documentos, acciones=None):
    ids = [d.pk for d in documentos]
    filas = _auxiliares_de(apertura, documentos)
    vinculos, ocupados = {}, {}
    if ids:
        for v in VinculoHistorico.objects.filter(estado=VIGENTE).filter(
                Q(documento_importado_id__in=ids) | Q(auxiliar_id__in=[a.pk for a in filas])).order_by('id'):
            if v.documento_importado_id in ids:
                vinculos[v.documento_importado_id] = v
            if v.auxiliar_id is not None:
                ocupados[v.auxiliar_id] = v.documento_importado_id
    return _Lectura(inicio=inicio, apertura=apertura, vinculos=vinculos, auxiliares=filas, ocupados=ocupados,
                    acciones=acciones if acciones is not None else _acciones(request))


def _efectos(destinos, inicio):
    return {CONSULTA: T['efecto_consulta'] if CONSULTA in destinos else None,
            AUXILIAR_APERTURA: T['efecto_auxiliar'] if AUXILIAR_APERTURA in destinos else None,
            RECONSTRUCCION: T['efecto_reconstruccion'].format(desde=_fecha(inicio.historial_desde),
                                                              hasta=_fecha(inicio.historial_hasta))
            if RECONSTRUCCION in destinos else None}


def dict_documento(documento, lectura):
    """Un documento de la lista (forma de la especificación, Parte F, más lo que la pantalla necesita para explicarlo)."""
    d, lect = documento, lectura
    vinculo = lect.vinculos.get(d.pk)
    bloqueo = _bloqueo_de(d)
    destinos = _destinos_de(d, lect.inicio)
    candidatos = []
    if AUXILIAR_APERTURA in destinos and vinculo is None and bloqueo is None:
        candidatos = [_dict_candidato(*c) for c in _coincidencias(d, lect.auxiliares, lect.ocupados)]
    identificacion, nombre = _tercero_de(d)
    libre = vinculo is None and bloqueo is None and bool(destinos)
    return {
        'id': d.pk, 'tipo': d.cod_doc, 'tipo_nombre': d.get_cod_doc_display(), 'numero': d.numero,
        'fecha_emision': _iso(d.fecha_emision), 'clasificacion': d.clasificacion,
        'tercero': {'identificacion': identificacion, 'nombre': nombre},
        'total': aperturas.importe_texto(d.importe_total), 'clave_acceso': d.clave_acceso,
        'anterior_al_corte': d.fecha_emision is not None and d.fecha_emision <= lect.inicio.fecha_corte,
        'verificacion': {'estado': d.estado_verificacion, 'nombre': d.get_estado_verificacion_display(),
                         'bloquea': d.estado_verificacion in DocumentoImportado.VERIFICACION_BLOQUEA},
        'revision': {'estado': d.estado_revision, 'nombre': d.get_estado_revision_display()},
        'destino': dict_vinculo(vinculo) if vinculo is not None else None,
        'destinos': destinos if vinculo is None and bloqueo is None else [],
        'candidatos': candidatos,
        'efectos_previstos': _efectos(destinos, lect.inicio),
        'bloqueo': bloqueo,
        'recurso': {'tipo': 'documento_importado', 'id': d.pk, 'api': URL_DOCUMENTO_API.format(id=d.pk)},
        'capacidades': {'destinar': bool(lect.acciones['destinar'] and lect.apertura is not None and libre),
                        'anular': bool(lect.acciones['destinar'] and vinculo is not None),
                        'aprobar_revision': bool(lect.acciones['aprobar'] and lect.apertura is not None and libre
                                                 and d.estado_revision == 'pendiente')},
    }


def _apertura_corta(apertura):
    if apertura is None:
        return None
    return {'id': apertura.pk, 'estado': apertura.estado, 'version': apertura.version,
            'fecha_corte': _iso(apertura.fecha_corte)}


def _documentos(inicio, estado):
    filas = DocumentoImportado.objects.filter(_alcance(inicio))
    if estado == 'pendiente':
        filas = filas.filter(~_con_vinculo()).exclude(INCORPORADO)
    elif estado == 'destinado':
        filas = filas.filter(_con_vinculo())
    return filas.order_by('fecha_emision', 'id')


def _resumen(inicio):
    """Cuántos hay sin destino y con destino (las dos pestañas de la lista). Una consulta."""
    return (DocumentoImportado.objects.filter(_alcance(inicio)).annotate(con_vinculo=_con_vinculo())
            .aggregate(pendientes=Count('pk', filter=Q(con_vinculo=False) & ~INCORPORADO),
                       destinados=Count('pk', filter=Q(con_vinculo=True))))


def lista(request, consulta):
    """GET apertura/historico/?estado=pendiente|destinado|todos&pagina=&por_pagina=: los documentos importados de la
    empresa emitidos hasta el corte (y, por historial, hasta el final del historial), sin `estado` los que no tienen
    destino. Responde 200 también sin inicio contable (`documentos: []`) o sin apertura confirmada (se ven, no se
    destinan): `faltan` dice qué completar. Consultas constantes por página: inicio, apertura, el resumen, el conteo, la
    página, los candidatos y los vínculos (ninguna por documento)."""
    errores = api.Errores()
    estado = consulta.get('estado') or 'pendiente'
    if estado not in ESTADOS_DE_LA_LISTA:
        errores.agregar('estado', T['estado_lista'])
    pagina, por_pagina = paginacion.pedida(consulta, errores)
    errores.comprobar()
    inicio = InicioContable.objects.first()
    apertura = Apertura.objects.filter(estado=CONFIRMADA).first()
    acciones = _acciones(request)
    datos = {'corte': _iso(inicio.fecha_corte) if inicio else None,
             'configuracion': inicio_contable.dict_configuracion(inicio), 'apertura': _apertura_corta(apertura),
             'estado': estado, 'faltan': _faltan(inicio, apertura),
             'guarda_importacion': bool(inicio is not None and inicio.guarda_importacion),
             'capacidades': {'destinar': bool(acciones['destinar'] and apertura is not None)}}
    if inicio is None:
        return {**datos, 'resumen': {'pendientes': 0, 'destinados': 0}, 'documentos': [],
                'paginacion': paginacion.datos(pagina, por_pagina, 0)}
    filas = _documentos(inicio, estado)
    total = filas.count()
    documentos = list(filas[paginacion.tramo(pagina, por_pagina)]) if total else []
    lectura = _lectura(request, inicio, apertura, documentos, acciones)
    return {**datos, 'resumen': _resumen(inicio), 'documentos': [dict_documento(d, lectura) for d in documentos],
            'paginacion': paginacion.datos(pagina, por_pagina, total)}


def documento_de_la_lista(request, documento):
    """Un documento con la forma de la lista (para la respuesta de destinar y de anular), o None si ya no existe."""
    if documento is None:
        return None
    inicio = InicioContable.objects.first()
    if inicio is None:
        return None
    apertura = Apertura.objects.filter(estado=CONFIRMADA).first()
    return dict_documento(documento, _lectura(request, inicio, apertura, [documento]))


# ---------------------------------------------------------------- destinar (reglas 1 a 3)

def _leer_envio(datos, errores):
    destino = datos.get('destino')
    if destino not in VALORES_DESTINO:
        errores.agregar('destino', T['destino'])
        destino = None
    auxiliar_id = None
    if datos.get('auxiliar_id') not in (None, ''):
        auxiliar_id = aperturas._entero(datos.get('auxiliar_id'))
        if auxiliar_id is None:
            errores.agregar('auxiliar_id', T['auxiliar_id'])
        elif destino is not None and destino != AUXILIAR_APERTURA:
            errores.agregar('auxiliar_id', T['auxiliar_sin_destino'])
    confirmar = aperturas._booleano(datos, 'confirmar_coincidencia', errores, T['booleano'])
    nota = aperturas._texto(datos.get('nota'))
    if nota is None:
        errores.agregar('nota', T['nota'])
        nota = ''
    elif len(nota) > NOTA_MAX:
        errores.agregar('nota', T['nota_larga'])
    elif aperturas.con_control(nota):
        errores.agregar('nota', T['caracteres'])
    return {'destino': destino, 'auxiliar_id': auxiliar_id, 'confirmar': confirmar, 'nota': nota}


def _bloquear_documento(pk):
    """El documento importado de la empresa activa, bloqueado (paso 0). 404 si no existe o es de otra empresa."""
    documento = (DocumentoImportado.objects.select_for_update(of=('self',)).filter(pk=pk).first()
                 if aperturas._entero(pk) is not None else None)
    if documento is None:
        raise api.ErrorApi('no_existe', T['no_existe'], 404)
    return documento


def _documento_corto(documento):
    return {'id': documento.pk, 'procesamiento': documento.estado_procesamiento, 'clasificacion': documento.clasificacion,
            'revision': documento.estado_revision, 'compra_id': documento.compra_id, 'venta_id': documento.venta_id}


def _exigir_destinable(documento):
    """409 `estado` (procesado, de la empresa y sin incorporar) o `verificacion` (I3: rechazo del SRI)."""
    estado = _estado_del_documento(documento)
    if estado is not None:
        raise api.Rechazo(JsonResponse({'error': estado[1], 'codigo': 'estado', 'estado': estado[0],
                                        'documento': _documento_corto(documento)}, status=409))
    if documento.estado_verificacion in DocumentoImportado.VERIFICACION_BLOQUEA:
        raise api.ErrorApi('verificacion', T['verificacion'].format(frase=documento.verificacion_en_frase()), 409,
                           verificacion={'estado': documento.estado_verificacion,
                                         'nombre': documento.get_estado_verificacion_display(),
                                         'resultado': documento.ultima_consulta_resultado})


def _exigir_en_rango(documento, inicio, destino):
    """Regla 1: la fecha de emisión y el destino. 409 `rango_solapado` (reconstrucción hasta el corte), 409
    `posterior_al_corte` (fuera de lo que trata esta parte) o 400 en `destino` (un 07 no es cartera)."""
    fecha, corte = documento.fecha_emision, inicio.fecha_corte
    historial = inicio.modalidad == inicio_contable.HISTORIAL
    fechas = {'fecha_emision': _iso(fecha), 'fecha_corte': _iso(corte), 'historial_hasta': _iso(inicio.historial_hasta)}
    if fecha is None:
        raise api.ErrorApi('posterior_al_corte', T['sin_fecha'], 409, **fechas)
    if destino == RECONSTRUCCION and fecha <= corte:
        raise api.ErrorApi('rango_solapado', T['rango_solapado'].format(fecha=_fecha(fecha), corte=_fecha(corte)), 409,
                           **fechas)
    if destino == AUXILIAR_APERTURA and documento.cod_doc not in DE_CARTERA:
        raise api.ErrorApi('validacion', errores={'destino': [T['no_es_cartera']]})
    if destino == AUXILIAR_APERTURA or (destino == RECONSTRUCCION and not historial) or (
            destino == CONSULTA and not historial):
        if fecha > corte:
            raise api.ErrorApi('posterior_al_corte', T['posterior'].format(fecha=_fecha(fecha), corte=_fecha(corte)), 409,
                               **fechas)
    elif fecha > inicio.historial_hasta:
        raise api.ErrorApi('posterior_al_corte', T['posterior_historial'].format(
            fecha=_fecha(fecha), hasta=_fecha(inicio.historial_hasta)), 409, **fechas)


def _contradicciones(documento, auxiliar, filas, ocupado):
    """Lo que el XML dice distinto de lo escrito en el documento de la cartera inicial (`{campo: [texto]}`): naturaleza,
    tercero, tipo y número; un campo completable que ya tiene otro valor; el comprobante ya en otro auxiliar; el auxiliar
    ya vinculado con otro documento importado."""
    d, a = documento, auxiliar
    errores = api.Errores()
    naturaleza = _naturaleza_de(d)
    identificacion, _ = _tercero_de(d)
    if a.naturaleza != naturaleza:
        errores.agregar('naturaleza', T['naturaleza'].format(doc=NOMBRE_NATURALEZA[naturaleza],
                                                             aux=dict(NATURALEZAS).get(a.naturaleza, a.naturaleza).lower()))
    else:
        if a.tercero_identificacion and a.tercero_identificacion != identificacion:
            errores.agregar('tercero.identificacion', T['tercero_otro'].format(doc=identificacion, aux=a.tercero_identificacion))
        if a.documento_tipo and a.documento_tipo != d.cod_doc:
            errores.agregar('documento.tipo', T['tipo_otro'].format(doc=d.cod_doc, aux=a.documento_tipo))
        if a.documento_numero and a.documento_numero != d.numero:
            errores.agregar('documento.numero', T['numero_otro'].format(doc=d.numero, aux=a.documento_numero))
    nuevos = {'clave_acceso': d.clave_acceso, 'documento_fecha': d.fecha_emision, 'documento_total': d.importe_total}
    for campo, nuevo in nuevos.items():
        actual = getattr(a, campo)
        if actual not in (None, '') and actual != nuevo:
            errores.agregar(f'campos.{campo}', T['campo_otro'].format(aux=f'{NOMBRE_CAMPO[campo]} {_texto_de(campo, actual)}',
                                                                     doc=_texto_de(campo, nuevo)))
    if a.documento_importado_id not in (None, d.pk):
        errores.agregar('campos.documento_importado_id', T['otro_importado'].format(id=a.documento_importado_id))
    if a.documento_fecha is None and a.vencimiento is not None and d.fecha_emision is not None and a.vencimiento < d.fecha_emision:
        errores.agregar('campos.vencimiento', T['vencimiento_antes'].format(vencimiento=_fecha(a.vencimiento),
                                                                           fecha=_fecha(d.fecha_emision)))
    for otro in filas:
        if otro.pk != a.pk and _es_el_mismo(d, otro):
            errores.agregar('auxiliar_id', T['en_otro_auxiliar'].format(id=otro.pk))
    if ocupado not in (None, d.pk):
        errores.agregar('auxiliar_id', T['auxiliar_vinculado'].format(id=ocupado))
    return dict(errores)


def _elegir_auxiliar(documento, apertura, pedido):
    """(auxiliar bloqueado, coincidencia) para `auxiliar_apertura` (regla 2), con la apertura ya bloqueada: se lee con
    ella tomada, así que dos documentos para el mismo auxiliar a la vez se ponen en fila y el segundo ve al primero."""
    filas = _auxiliares_de(apertura, [documento])
    ocupados = dict(VinculoHistorico.objects.filter(estado=VIGENTE, auxiliar_id__in=[a.pk for a in filas])
                    .values_list('auxiliar_id', 'documento_importado_id')) if filas else {}
    coincidencias = _coincidencias(documento, filas, ocupados)
    exactos = [c for c in coincidencias if c[1]]
    if pedido['auxiliar_id'] is None:
        if exactos:
            elegido = exactos[0][0]
        elif not coincidencias:
            raise api.ErrorApi('sin_candidato', T['sin_candidato'], 409, candidatos=[])
        elif len(coincidencias) > 1:
            raise api.ErrorApi('candidato_ambiguo', T['candidato_ambiguo'].format(n=len(coincidencias)), 409,
                               candidatos=[_dict_candidato(*c) for c in coincidencias])
        else:
            elegido = coincidencias[0][0]
    else:
        elegido = AuxiliarApertura.objects.filter(pk=pedido['auxiliar_id'], apertura=apertura, estado=VIGENTE).first()
        if elegido is None:
            raise api.ErrorApi('validacion', errores={'auxiliar_id': [T['auxiliar_no_existe']]})
    exacto = any(c[0].pk == elegido.pk and c[1] for c in coincidencias)
    auxiliar = AuxiliarApertura.objects.select_for_update(of=('self',)).get(pk=elegido.pk)
    auxiliar.apertura = apertura   # completar_campos sube la versión de esta (ya bloqueada)
    ocupado = (ocupados[auxiliar.pk] if auxiliar.pk in ocupados else VinculoHistorico.objects.filter(
        estado=VIGENTE, auxiliar_id=auxiliar.pk).values_list('documento_importado_id', flat=True).first())
    errores = _contradicciones(documento, auxiliar, filas, ocupado)
    if errores:
        raise api.ErrorApi('auxiliar_no_coincide', T['auxiliar_no_coincide'], 409, errores=errores, auxiliar_id=auxiliar.pk)
    if not exacto and not pedido['confirmar']:
        raise api.ErrorApi('validacion', errores={'confirmar_coincidencia': [T['confirmar_coincidencia'].format(
            numero=auxiliar.documento_numero or f'n.º {auxiliar.pk}')]},
            candidatos=[_dict_candidato(*c) for c in coincidencias])
    if documento.importe_total < auxiliar.saldo_inicial:
        raise api.ErrorApi('auxiliar_no_concilia', T['no_concilia'].format(
            total=aperturas.importe_texto(documento.importe_total), saldo=aperturas.importe_texto(auxiliar.saldo_inicial)),
            409, auxiliar_id=auxiliar.pk, total=aperturas.importe_texto(documento.importe_total),
            saldo_inicial=aperturas.importe_texto(auxiliar.saldo_inicial))
    return auxiliar, ('clave_acceso' if exacto else 'revisada')


CAMPO_CON_VALOR = 'campo_con_valor'   # código con que auxiliares.completar_campos rechaza un campo ya escrito


def _completar(request, auxiliar, documento, vinculo):
    """Los campos vacíos del documento de la cartera inicial con lo que trae el XML (P1: un evento por campo, con su
    origen; sube la versión de la apertura una vez si algo cambió). Nunca el saldo."""
    campos = {'documento_importado_id': documento.pk, 'clave_acceso': documento.clave_acceso,
              'documento_fecha': documento.fecha_emision}
    if documento.importe_total is not None and documento.importe_total > 0:
        campos['documento_total'] = documento.importe_total
    try:
        return auxiliares.completar_campos(request, auxiliar, campos, origen={
            'tipo': 'documento_importado', 'id': documento.pk, 'vinculo_id': vinculo.pk})
    except api.ErrorApi as e:
        if e.codigo == CAMPO_CON_VALOR:   # lo que un envío simultáneo dejó escrito: es una contradicción
            raise api.ErrorApi('auxiliar_no_coincide', T['auxiliar_no_coincide'], 409, errores=e.errores,
                               auxiliar_id=auxiliar.pk) from None
        raise


def _propuesta(documento):
    return 'no_contabilizada' if documento.estado_contable == 'propuesta' else None


def _revision(request, documento, vinculo):
    """Regla 3: el destino no exige `change_documentoimportado`; solo con él, y con el documento pendiente de revisión, lo
    marca aprobado con el servicio de la importación (que guarda su propuesta contable, no contabilizada). Si no se puede
    (sin el permiso, o `revisar` lo rechaza: p. ej. exige verificarlo en el SRI), el destino se conserva."""
    from core.importacion import servicios as importacion
    if documento.estado_revision == 'aprobado':
        return {'estado': 'aprobado', 'texto': T['revision_ya'], 'propuesta_de_importacion': _propuesta(documento)}
    if not cap.tiene(request, REVISAR_IMPORTADO):
        return {'estado': 'pendiente', 'texto': T['revision_sin_permiso'], 'propuesta_de_importacion': None}
    try:
        revisado = importacion.revisar(documento, request.user, 'aprobar', {'origen': 'contabilidad',
                                                                            'vinculo_historico': vinculo.pk})
    except importacion.ErrorImportacion as e:
        motivo = str(e).strip()
        return {'estado': 'pendiente', 'texto': T['revision_rechazada'].format(motivo=motivo if motivo.endswith('.')
                                                                              else motivo + '.'),
                'propuesta_de_importacion': None}
    return {'estado': 'aprobado', 'texto': T['revision_aprobada'], 'propuesta_de_importacion': _propuesta(revisado)}


def _revision_actual(documento):
    if documento is None:
        return None
    if documento.estado_revision == 'aprobado':
        return {'estado': 'aprobado', 'texto': T['revision_ya'], 'propuesta_de_importacion': _propuesta(documento)}
    return {'estado': documento.estado_revision, 'texto': None, 'propuesta_de_importacion': None}


def _respuesta(request, vinculo, auxiliar, cambios, revision, repetido):
    apertura = Apertura.objects.filter(pk=vinculo.apertura_id).first() if vinculo.apertura_id else None
    documento = DocumentoImportado.objects.filter(pk=vinculo.documento_importado_id).first()
    return {'vinculo': dict_vinculo(vinculo),
            'auxiliar': auxiliares.uno(request, apertura, auxiliar) if auxiliar is not None and apertura is not None else None,
            'cambios': cambios, 'revision': revision, 'documento': documento_de_la_lista(request, documento),
            'repetido': repetido}


def _repetido(request, existente, documento_id, pedido):
    """El mismo envío ya aplicado (misma clave, mismo documento, mismo destino): su resultado, `repetido`. Otra cosa con
    esa clave: 409 `clave_usada`."""
    if (existente.documento_importado_id != aperturas._entero(documento_id) or existente.destino != pedido['destino']
            or (pedido['auxiliar_id'] is not None and existente.auxiliar_id != pedido['auxiliar_id'])):
        raise api.ErrorApi('clave_usada', T['clave_usada'], 409, vinculo={'id': existente.pk,
                                                                          'documento_id': existente.documento_importado_id})
    documento = DocumentoImportado.objects.filter(pk=existente.documento_importado_id).first()
    auxiliar = AuxiliarApertura.objects.filter(pk=existente.auxiliar_id).first() if existente.auxiliar_id else None
    return _respuesta(request, existente, auxiliar, {}, _revision_actual(documento), True), True


def destinar(request, documento_id, datos):
    """POST apertura/historico/<documento_id>/destino/ `{empresa, clave, destino, auxiliar_id?, confirmar_coincidencia?,
    nota?}` → `(respuesta, repetido)`; 201 la primera vez, 200 `repetido` con la misma clave.

    Negativas (decisión común 6): 403 `sin_permiso` (add_apertura y view_documentoimportado) → 409 `datos_por_completar`
    (inicio contable, apertura confirmada) → 400 `clave` → 404 `no_existe` → 409 `ya_destinado` (con el vínculo), `estado`
    (sin XML, sin clasificar, ya incorporado o descartado) y `verificacion` (I3) → 400 `validacion` de forma → 409
    `rango_solapado` / `posterior_al_corte` (regla 1) → con `auxiliar_apertura`: 409 `sin_candidato`, `candidato_ambiguo`
    (con `candidatos`), `auxiliar_no_coincide` (con `errores` por campo), 400 en `confirmar_coincidencia` y 409
    `auxiliar_no_concilia` → 409 `clave_usada`. Nada se escribe en ninguna de ellas."""
    exigir_todos(request, DESTINAR)
    faltan = _faltan(InicioContable.objects.first(), Apertura.objects.filter(estado=CONFIRMADA).first())
    if faltan:
        raise api.Rechazo(cap.rechazo_datos(faltan))
    clave = api.clave_de(datos)
    errores = api.Errores()
    pedido = _leer_envio(datos, errores)
    existente = VinculoHistorico.objects.filter(clave=clave).first()
    if existente is not None:
        return _repetido(request, existente, documento_id, pedido)
    try:
        with transaction.atomic():
            return _destinar(request, documento_id, clave, pedido, errores)
    except IntegrityError:
        existente = VinculoHistorico.objects.filter(clave=clave).first()
        if existente is None:
            raise
        return _repetido(request, existente, documento_id, pedido)


def _destinar(request, documento_id, clave, pedido, errores):
    documento = _bloquear_documento(documento_id)                  # paso 0
    otra = VinculoHistorico.objects.filter(clave=clave).first()     # la misma clave, que esperaba a este documento
    if otra is not None:
        return _repetido(request, otra, documento_id, pedido)
    apertura = Apertura.objects.select_for_update(of=('self',)).filter(estado=CONFIRMADA).first()
    inicio = InicioContable.objects.first()
    faltan = _faltan(inicio, apertura)
    if faltan:
        raise api.Rechazo(cap.rechazo_datos(faltan))
    vigente = VinculoHistorico.objects.filter(documento_importado_id=documento.pk, estado=VIGENTE).first()
    if vigente is not None:
        raise api.ErrorApi('ya_destinado', T['ya_destinado'].format(destino=NOMBRE_DESTINO.get(vigente.destino)), 409,
                           vinculo=dict_vinculo(vigente))
    _exigir_destinable(documento)
    errores.comprobar()
    destino = pedido['destino']
    _exigir_en_rango(documento, inicio, destino)
    auxiliar, coincidencia = None, ''
    if destino == AUXILIAR_APERTURA:
        auxiliar, coincidencia = _elegir_auxiliar(documento, apertura, pedido)
    por_id, por_nombre = inicio_contable.autor(request)
    vinculo = VinculoHistorico.objects.create(
        company=request.company, documento_importado_id=documento.pk, clave_acceso=documento.clave_acceso[:49],
        documento_tipo=documento.cod_doc[:2], documento_numero=documento.numero[:40], fecha_emision=documento.fecha_emision,
        destino=destino, auxiliar=auxiliar, apertura=apertura, coincidencia=coincidencia, nota=pedido['nota'], clave=clave,
        decidido_por_id=por_id, decidido_por_nombre=por_nombre)
    cambios = _completar(request, auxiliar, documento, vinculo) if auxiliar is not None else {}
    revision = _revision(request, documento, vinculo)
    aperturas.evento(request, apertura, 'historico_destinado', detalle={
        'version': apertura.version, 'vinculo_id': vinculo.pk, 'documento_importado_id': documento.pk, 'destino': destino,
        'auxiliar_id': vinculo.auxiliar_id, 'coincidencia': coincidencia,
        'documento': {'tipo': documento.cod_doc, 'numero': documento.numero, 'fecha_emision': _iso(documento.fecha_emision),
                      'clave_acceso': documento.clave_acceso, 'total': aperturas.importe_texto(documento.importe_total)},
        'campos': sorted(cambios), 'nota': pedido['nota'], 'revision': revision['estado']})
    audit(request, 'historico_destinado', company=request.company, vinculo=vinculo.pk, documento=documento.pk,
          destino=destino, auxiliar=vinculo.auxiliar_id, apertura=apertura.pk, coincidencia=coincidencia,
          campos=sorted(cambios), revision=revision['estado'])
    return _respuesta(request, vinculo, auxiliar, cambios, revision, False), False


# ---------------------------------------------------------------- anular un vínculo

def _conserva(vinculo):
    """Los campos del XML que el auxiliar del vínculo sigue teniendo (anular no los vacía)."""
    if vinculo.auxiliar_id is None:
        return []
    auxiliar = AuxiliarApertura.objects.filter(pk=vinculo.auxiliar_id).first()
    return [c for c in CAMPOS_DEL_XML if auxiliar is not None and getattr(auxiliar, c) not in (None, '')]


def anular_vinculo(request, vinculo_id, datos):
    """POST apertura/historico/vinculos/<id>/anular/ `{empresa, motivo}` → 200 `{vinculo, auxiliar, documento, avisos}`.
    El vínculo queda anulado con autor, fecha y motivo; no vacía los campos ya completados del auxiliar (el aviso
    `auxiliar_conserva_documento` lo dice); deja el evento `historico_vinculo_anulado` en su apertura y la auditoría del
    mismo nombre. Bloqueos: documento (paso 0) → apertura → vínculo. 409 `ya_anulado` con el vínculo; 404 `no_existe`;
    400 `motivo`."""
    exigir_todos(request, DESTINAR)
    errores = api.Errores()
    motivo = aperturas._motivo(datos, errores)
    with transaction.atomic():
        fila = (VinculoHistorico.objects.filter(pk=vinculo_id).values('documento_importado_id', 'apertura_id').first()
                if aperturas._entero(vinculo_id) is not None else None)
        if fila is None:
            raise api.ErrorApi('no_existe', T['vinculo_no_existe'], 404)
        list(DocumentoImportado.objects.select_for_update(of=('self',)).filter(pk=fila['documento_importado_id'])
             .values_list('pk', flat=True))
        apertura = (Apertura.objects.select_for_update(of=('self',)).filter(pk=fila['apertura_id']).first()
                    if fila['apertura_id'] else None)
        vinculo = VinculoHistorico.objects.select_for_update(of=('self',)).get(pk=vinculo_id)
        if vinculo.estado != VIGENTE:
            raise api.ErrorApi('ya_anulado', T['ya_anulado'], 409, vinculo=dict_vinculo(vinculo))
        errores.comprobar()
        vinculo.estado, vinculo.anulado_en, vinculo.motivo_anulacion = ANULADO, timezone.now(), motivo
        vinculo.anulado_por_id, vinculo.anulado_por_nombre = inicio_contable.autor(request)
        vinculo.save(update_fields=['estado', 'anulado_en', 'motivo_anulacion', 'anulado_por_id', 'anulado_por_nombre'])
        conserva = _conserva(vinculo)
        if apertura is not None:
            aperturas.evento(request, apertura, 'historico_vinculo_anulado', detalle={
                'vinculo_id': vinculo.pk, 'documento_importado_id': vinculo.documento_importado_id,
                'destino': vinculo.destino, 'auxiliar_id': vinculo.auxiliar_id, 'motivo': motivo, 'conserva': conserva,
                'documento': {'tipo': vinculo.documento_tipo, 'numero': vinculo.documento_numero,
                              'clave_acceso': vinculo.clave_acceso}})
        audit(request, 'historico_vinculo_anulado', company=request.company, vinculo=vinculo.pk,
              documento=vinculo.documento_importado_id, destino=vinculo.destino, auxiliar=vinculo.auxiliar_id,
              apertura=vinculo.apertura_id, motivo=motivo, conserva=conserva)
        avisos = [cap.aviso('auxiliar_conserva_documento', T['conserva'].format(
            id=vinculo.auxiliar_id, campos=', '.join(NOMBRE_CAMPO[c] for c in conserva)), len(conserva),
            recurso={'tipo': 'auxiliar', 'id': vinculo.auxiliar_id,
                     'api': f'/contabilidad/api/apertura/{vinculo.apertura_id}/auxiliares/'})] if conserva else []
        auxiliar = AuxiliarApertura.objects.filter(pk=vinculo.auxiliar_id).first() if vinculo.auxiliar_id else None
        documento = DocumentoImportado.objects.filter(pk=vinculo.documento_importado_id).first()
        return {'vinculo': dict_vinculo(vinculo),
                'auxiliar': auxiliares.uno(request, apertura, auxiliar) if auxiliar is not None and apertura else None,
                'documento': documento_de_la_lista(request, documento), 'avisos': avisos}


# ---------------------------------------------------------------- la marca en la ficha del documento y en sus bandejas

def _incorporable(documento):
    """La importación todavía podría incorporarlo como compra o registrar el 07 (lo que la guarda detiene)."""
    d = documento
    if d.estado_procesamiento != 'procesado' or d.clasificacion != 'recibido' or (
            d.estado_verificacion in DocumentoImportado.VERIFICACION_BLOQUEA):
        return False
    if d.cod_doc == '07':
        return d.estado_revision in ('pendiente', 'aprobado')
    return d.cod_doc in DE_CARTERA and d.compra_id is None and d.estado_revision == 'pendiente'


def marca(documento):
    """`apertura` de la ficha del documento importado y de sus bandejas (lista única de la interfaz, entrada 19): la marca
    de la guarda con la forma de la propuesta de la compra (Guarda.como_dict), o None. «Respalda la apertura» siempre que
    la guarda lo detenga; «Incluido en la apertura» solo si la importación todavía podría incorporarlo (como en la ficha
    de la compra y en el lote: lo ya incorporado o bloqueado por otra causa no lleva la marca). Apagada la guarda, None.
    Para una página entera, dentro de `lectura_de_lote` (tres consultas en total); suelto, las de `guarda`."""
    resultado = guarda(documento.company_id, documento)
    if resultado is None or (not resultado.bloquea and not _incorporable(documento)):
        return None
    return resultado.como_dict(REGISTRAR_RETENCION if documento.cod_doc == '07' else CREAR_COMPRA)
