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
