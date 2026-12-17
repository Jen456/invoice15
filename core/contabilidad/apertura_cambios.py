"""Cambios de una apertura confirmada (bloque 2, Parte E; corte 2): impacto, ajuste y su reverso, sustitución y reverso.
La sustitución está acotada a «mismo inicio o solo otro corte» (sin columna nueva): cambiar de modalidad es reversar y
crear una apertura nueva.

Paquete P12 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Rellena los cuatro
ganchos que apertura.py ya llama (core/contabilidad/ganchos.py) y escribe los servicios de las cinco rutas de
vistas_apertura_cambios.py; lo que solo lee (el impacto, el registro de dependientes) está en dependientes.py. Las
inserciones por lotes están permitidas aquí (lotes.MODULOS_CON_LOTES: la sustituta copia líneas y auxiliares).

El libro es de solo inserción: nada de esto edita ni borra un asiento. Cada corrección es un asiento nuevo (el ajuste) o
un reverso (del ajuste, de la apertura sustituida o de la reversada), y los auxiliares nunca cambian: el que deja de valer
se anula (con autor, fecha y motivo) y, si sigue el mismo documento, su sucesor hereda la raíz del linaje. Las aplicaciones
(cobros, pagos y descargos de la cartera inicial) siguen unidas por la raíz y no se tocan.

- **Ajuste** (`ajustar`, `POST apertura/<id>/ajustes/`, con el candado): un asiento `ajuste` con origen `('apertura', id,
  'ajuste-<n>')` en un período abierto, con las líneas que escribe quien ajusta (la contrapartida la elige el contador) y,
  en la misma transacción, los cambios del detalle: `anular` (sin aplicaciones) y `agregar` (P1, `auxiliares.crear` con
  `ajuste`); cambiar el importe de un documento es `agregar` con `sucede_a` (el antecesor queda anulado por el ajuste, el
  sucesor hereda la raíz, el vínculo con la aplicación y lo que no se envía, y su saldo no baja de lo aplicado). Después,
  cada línea tocada cumple A ≤ I + J; la que estaba conciliada y queda incompleta se acepta en `incompletos_aceptados`.
  J (`ajustes_por_cuenta`) son los ajustes vigentes de la apertura y de las que sustituyó, por cuenta.
- **Reverso de un ajuste** (`reversar_ajuste`, `POST apertura/ajustes/<id>/reversar/`): solo el último vigente; el reverso
  de su asiento y la restitución del detalle **insertando sucesores** en la apertura vigente (lo que el ajuste creó se
  anula; lo que anuló vuelve como fila nueva con sus valores; nunca se reactiva una fila).
- **Sustitución** (`sustituir`, `POST apertura/<id>/sustituir/`, sin el candado): un borrador que `sustituye` a la vigente
  con copia de sus líneas, sus auxiliares vigentes (cada copia con `antecesor` y `raiz`) y sus partidas de banco; opcional,
  copia de sus respaldos con apertura.subir_respaldo. La vigente sigue vigente y se sigue cobrando. Solo puede cambiar el
  corte (`cambios.fecha_corte`; también por PATCH: apertura.editar, rama de la sustituta). La sustitución real ocurre al
  confirmar ese borrador (`al_confirmar_sustituta`, paso 5 de apertura.confirmar, **antes** de mover el corte): los
  linajes de la sustituida bloqueados, un sucesor con saldo suficiente por cada documento con aplicaciones, el reverso de
  su asiento en su corte, sus saldos iniciales del kardex anulados, sus auxiliares anulados (si quedaran vigentes, la cuenta
  ya no podría cambiar de auxiliar: trampa §2.7 de mapas/archivos-auxiliares.md) y ella `sustituida`; después del asiento
  nuevo (`al_confirmar`), los expedientes de los cobros cuyo documento cambió de cuenta, `divergentes`, y los dependientes.
- **Reverso** (`reversar`, `POST apertura/<id>/reversar/`, con el candado): sin aplicaciones vigentes, sin ajustes
  vigentes, sin períodos cerrados desde el inicio, sin el ejercicio del corte cerrado y sin una sustituta en preparación;
  reversa el asiento inicial, anula sus saldos iniciales del kardex, sus vínculos históricos y sus auxiliares, y deja la
  apertura `reversada`. Los asientos ordinarios posteriores no se tocan; los reportes dicen `apertura_sin_confirmar`.

Orden global de bloqueos (decisión común 4): candado → aperturas (por id) → auxiliares (las raíces de los linajes, por id)
→ expediente → asiento → ejercicio → período → acumulados. Un cobro de la cartera inicial bloquea la raíz de su documento:
mientras uno de estos cambios tiene bloqueadas las raíces, el cobro espera, y después ve lo que quedó.

Negativas en el orden de la decisión común 6: permiso → clave → versión → estado → conflicto (409) → validación (400, por
posición). Cada cambio deja su EventoApertura y su auditoría (`apertura_ajustada`, `apertura_ajuste_reversado`,
`apertura_sustituida`, `apertura_reversada`; el borrador de la sustituta, `apertura_creada` con `sustituye`)."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.contabilidad import api, auxiliares, dependientes, diario, inicio_contable, inventario_inicial, lotes, periodos
from core.contabilidad import apertura as servicio
from core.contabilidad import registro_clave
from core.contabilidad.modelos_apertura import (ANULADO, BORRADOR, CON_CONFIRMACION, CONFIRMADA, DE_TERCERO,
                                                EN_PREPARACION, REVERSADA, SUSTITUIDA, VIGENTE)
from core.contabilidad.models import (AjusteApertura, Apertura, AuxiliarApertura, EventoApertura, InicioContable,
                                      LineaApertura, LineaAsiento, PartidaBancoApertura, RespaldoApertura)
from core.tenancy.models import audit

VER, CONFIRMAR, PREPARAR = servicio.VER, servicio.CONFIRMAR, servicio.PREPARAR
CERO = servicio.CERO
MOTIVO_MAX = servicio.MOTIVO_MAX
MAX_LINEAS = 500          # líneas del asiento de ajuste (las de un asiento manual: asientos_manuales)
MAX_AUXILIARES = 1000     # cambios del detalle en un ajuste
CONCEPTO_MAX = 200
REVERSADO = 'reversado'   # AjusteApertura.estado
ACCION_REVERSAR_AJUSTE = 'apertura_ajuste_reversar'   # RegistroClave
# Campos de un auxiliar que no se copian a su sucesor (la sustituta, la restitución de un ajuste): los que dicen de qué
# apertura, línea y ajuste es, quién y cuándo lo creó o lo anuló, y su linaje (los fija quien copia).
NO_SE_COPIAN = {'id', 'company', 'apertura', 'linea', 'cuenta', 'estado', 'ajuste', 'anulado_por_ajuste', 'creado_por_id',
                'creado_por_nombre', 'creado_en', 'anulado_por_id', 'anulado_por_nombre', 'anulado_en', 'motivo_anulacion',
                'antecesor', 'raiz', 'movimiento_kardex'}
VINCULOS = ('cxc_id', 'cxp_id', 'documento_importado_id', 'vinculo_numero', 'vinculo_saldo_corte')
CAMPOS_DE_LINEA = ('cuenta_id', 'codigo_origen', 'rubro_origen', 'debe', 'haber', 'detalle', 'es_resultado_ejercicio',
                   'filas_origen', 'nota')

TEXTOS = {
    'no_existe_ajuste': 'El ajuste no existe o es de otra empresa.',
    'estado': dependientes.TEXTOS['estado'],
    'sin_asiento': dependientes.TEXTOS['sin_asiento'],
    'fecha': 'Escribe la fecha del ajuste (AAAA-MM-DD).',
    'fecha_reverso': 'Escribe la fecha del reverso (AAAA-MM-DD) o déjala vacía para usar la del ajuste.',
    'fecha_futura': 'La fecha no puede ser futura.',
    'lineas': 'Envía las líneas del asiento de ajuste como una lista.',
    'lineas_cantidad': f'El asiento de ajuste lleva de 2 a {MAX_LINEAS} líneas.',
    'linea': 'Cada línea es un objeto con su cuenta y su importe al debe o al haber.',
    'cuenta_id': 'Elige la cuenta de la línea.',
    'concepto_largo': f'El concepto de la línea admite hasta {CONCEPTO_MAX} caracteres.',
    'sin_cuenta_de_la_apertura': 'Al menos una línea del ajuste va a una cuenta de la apertura (es la que se corrige); la '
                                 'contrapartida la eliges tú: el sistema no añade ninguna.',
    'auxiliares': 'Envía los cambios del detalle como un objeto {agregar: [...], anular: [ids]}.',
    'agregar': 'Envía los auxiliares que se agregan como una lista.',
    'anular': 'Envía los auxiliares que se anulan como una lista de ids.',
    'demasiados': f'Un ajuste cambia hasta {MAX_AUXILIARES} auxiliares: divídelo.',
    'auxiliar_ajuste': 'Cada auxiliar es un objeto con su línea, sus datos y su saldo (o, para cambiar el importe de un '
                       'documento, `sucede_a` con el auxiliar que reemplaza y lo que cambia).',
    'anular_id': 'Escribe el id del auxiliar que se anula.',
    'anular_no_existe': 'El auxiliar no es de esta apertura.',
    'anular_anulado': 'El auxiliar ya está anulado.',
    'anular_repetido': 'Ese auxiliar ya está en la lista.',
    'vinculo_en_ajuste': 'Un ajuste no vincula documentos con la aplicación: el sucesor conserva el vínculo del documento '
                         'que reemplaza; para vincular uno nuevo, agrégalo y vincúlalo después.',
    'incompletos': 'Envía las líneas aceptadas como incompletas como una lista de ids.',
    'con_aplicaciones': '{n} documento(s) tienen cobros, pagos o descargos vigentes por más de lo que quedaría de su saldo: el '
                        'saldo de un documento no baja de lo ya aplicado (anula antes lo aplicado que sobra).',
    'no_concilia': 'El detalle de la cuenta {codigo} sumaría {detallado} y su saldo con los ajustes es {importe}: el detalle '
                   'no puede pasar del saldo de la cuenta.',
    'incompleto': 'El ajuste deja con el detalle incompleto {n} cuenta(s) que estaban conciliadas: acéptalas una por una '
                  '(incompletos_aceptados) o completa su detalle en el mismo ajuste.',
    'ajuste_fuera_de_orden': 'Solo se reversa el último ajuste vigente (el {numero}): revérsalos del último al primero.',
    'ajuste_reversado': 'Este ajuste ya está reversado.',
    'ajuste_de_otra_apertura': 'Este ajuste es de una apertura que ya no es la vigente ni una de las que esta sustituyó.',
    'linea_restituida': 'La cuenta {codigo} ya no tiene línea en la apertura vigente: no se puede restituir su detalle.',
    'restitucion_repetida': 'El detalle que se restituye ya está en la apertura (otro auxiliar vigente con el mismo documento, '
                            'producto o cuenta bancaria): anúlalo antes de reversar el ajuste.',
    'concepto_ajuste': 'Ajuste {numero} de la apertura al {corte:%d/%m/%Y}: {motivo}',
    'motivo_reverso_ajuste': 'Reverso del ajuste {numero} de la apertura: {motivo}',
    'motivo_auxiliar_ajuste': 'Ajuste {numero} de la apertura: {motivo}',
    'motivo_auxiliar_reverso': 'Reverso del ajuste {numero} de la apertura: {motivo}',
    # sustitución
    'cambios': 'Envía los cambios como un objeto {fecha_corte}.',
    'cambio_de_modalidad': 'La sustitución conserva el inicio contable y solo puede cambiar el corte: cambiar de modalidad o el '
                           'rango del historial es reversar la apertura y crear una nueva.',
    'solo_corte': 'En una apertura que sustituye a otra solo cambia el corte: cambiar el historial es reversar la apertura y '
                  'crear una nueva.',
    'copiar_respaldos': 'Indica si se copian los respaldos de la apertura vigente: verdadero o falso.',
    'sustituida_no_vigente': 'La apertura que esta sustituye ya no es la vigente (se reversó o se sustituyó): descarta esta y '
                             'vuelve a empezar desde la vigente.',
    'sin_sucesor': '{n} documento(s) con cobros, pagos o descargos vigentes no tienen en la sustituta un sucesor con saldo '
                   'suficiente: cada uno debe seguir en ella con un saldo inicial que no baje de lo ya aplicado.',
    'motivo_sustituida': 'Sustituida por la apertura {id}: {motivo}',
    'motivo_reverso_sustituida': 'Sustitución de la apertura {id} por la {nueva}: {motivo}',
    'descripcion_respaldo': 'Copia del respaldo {id} de la apertura {apertura}',
    # reverso
    'sustitucion_en_curso': dependientes.TEXTOS['sustitucion_en_curso'],
    'auxiliar_con_aplicaciones': dependientes.TEXTOS['auxiliar_con_aplicaciones'],
    'apertura_con_ajustes': dependientes.TEXTOS['apertura_con_ajustes'],
    'periodo_cerrado': dependientes.TEXTOS['periodo_cerrado'],
    'ejercicio_cerrado': dependientes.TEXTOS['ejercicio_cerrado'],
    'apertura_reversada': 'La apertura ya está reversada con otro envío: vuelve a cargarla.',
    'motivo_reversada': 'Apertura reversada: {motivo}',
    'motivo_reverso_apertura': 'Reverso de la apertura {id}: {motivo}',
}


def _error(codigo, http=409, texto=None, **extra):
    return api.ErrorApi(codigo, texto or TEXTOS.get(codigo) or servicio.TEXTOS[codigo], http, **extra)


def _texto(valor):
    return servicio.importe_texto(valor)


def _raiz(auxiliar):
    return auxiliar.raiz_id or auxiliar.pk


def _ahora_y_autor(request):
    return timezone.now(), inicio_contable.autor(request)


# ---------------------------------------------------------------- lectura de un envío

def _fecha(datos, campo, errores, texto, obligatoria=True):
    valor = datos.get(campo)
    if valor in (None, ''):
        if obligatoria:
            errores.agregar(campo, texto)
        return None
    fecha = inicio_contable.fecha_de(valor) if isinstance(valor, str) else None
    if fecha is None:
        errores.agregar(campo, texto)
    elif fecha > inicio_contable.hoy():
        errores.agregar(campo, TEXTOS['fecha_futura'])
        return None
    return fecha


def _lineas_del_ajuste(enviadas, errores):
    """Las líneas del asiento de ajuste: `[{cuenta_id, debe | null, haber | null, concepto?}]` → `[{cuenta_id, debe, haber,
    concepto}]` con Decimal (vacío = 0). Lo demás (cuenta de movimiento, activa y de la empresa; un solo lado; el cuadre)
    lo valida diario.contabilizar con sus textos, por posición (`lineas.<n>.<campo>`)."""
    if not isinstance(enviadas, list):
        errores.agregar('lineas', TEXTOS['lineas'])
        return []
    if not 2 <= len(enviadas) <= MAX_LINEAS:
        errores.agregar('lineas', TEXTOS['lineas_cantidad'])
        return []
    lineas = []
    for i, enviada in enumerate(enviadas):
        prefijo = f'lineas.{i}'
        if not isinstance(enviada, dict):
            errores.agregar(prefijo, TEXTOS['linea'])
            continue
        cuenta_id = servicio._entero(enviada.get('cuenta_id'))
        if cuenta_id is None:
            errores.agregar(f'{prefijo}.cuenta_id', TEXTOS['cuenta_id'])
        lados = {}
        for lado in ('debe', 'haber'):
            try:
                valor = servicio.leer_importe(enviada.get(lado))
            except ValueError as e:
                errores.agregar(f'{prefijo}.{lado}', str(e))
                valor = None
            if valor is not None and valor < 0:
                errores.agregar(f'{prefijo}.{lado}', servicio.TEXTOS['negativo'])
                valor = None
            lados[lado] = valor or CERO
        concepto = servicio._texto(enviada.get('concepto'))
        if concepto is None or len(concepto) > CONCEPTO_MAX:
            errores.agregar(f'{prefijo}.concepto', TEXTOS['concepto_largo'])
            concepto = ''
        elif servicio.con_control(concepto):
            errores.agregar(f'{prefijo}.concepto', servicio.TEXTOS['caracteres_de_control'])
            concepto = ''
        lineas.append({'cuenta_id': cuenta_id, 'debe': lados['debe'], 'haber': lados['haber'], 'concepto': concepto})
    return lineas


def _auxiliares_del_ajuste(enviados, errores):
    """`(agregar, anular)` de `auxiliares: {agregar: [{…}], anular: [ids]}` (opcional). `agregar` se valida después con
    auxiliares.crear; aquí solo su forma y que no traiga un vínculo nuevo."""
    if enviados in (None, ''):
        return [], []
    if not isinstance(enviados, dict):
        errores.agregar('auxiliares', TEXTOS['auxiliares'])
        return [], []
    agregar, anular = enviados.get('agregar') or [], enviados.get('anular') or []
    if not isinstance(agregar, list):
        errores.agregar('auxiliares.agregar', TEXTOS['agregar'])
        agregar = []
    if not isinstance(anular, list):
        errores.agregar('auxiliares.anular', TEXTOS['anular'])
        anular = []
    if len(agregar) + len(anular) > MAX_AUXILIARES:
        errores.agregar('auxiliares', TEXTOS['demasiados'])
        return [], []
    for i, item in enumerate(agregar):
        if not isinstance(item, dict):
            errores.agregar(f'auxiliares.agregar.{i}', TEXTOS['auxiliar_ajuste'])
            continue
        for campo in ('cxc_id', 'cxp_id'):
            if item.get(campo) not in (None, ''):
                errores.agregar(f'auxiliares.agregar.{i}.{campo}', TEXTOS['vinculo_en_ajuste'])
        if item.get('sucede_a') not in (None, '') and servicio._entero(item.get('sucede_a')) is None:
            errores.agregar(f'auxiliares.agregar.{i}.sucede_a', auxiliares.TEXTOS['id'])
        if item.get('sucede_a') in (None, '') and item.get('linea_id') in (None, ''):
            errores.agregar(f'auxiliares.agregar.{i}.linea_id', auxiliares.TEXTOS['linea_id'])
    ids, vistos = [], set()
    for i, valor in enumerate(anular):
        pk = servicio._entero(valor)
        if pk is None:
            errores.agregar(f'auxiliares.anular.{i}', TEXTOS['anular_id'])
        elif pk in vistos:
            errores.agregar(f'auxiliares.anular.{i}', TEXTOS['anular_repetido'])
        else:
            vistos.add(pk)
            ids.append(pk)
    return [a for a in agregar if isinstance(a, dict)], ids


def _ids(datos, campo, errores, texto):
    pedidos = datos.get(campo, [])
    if pedidos in (None, ''):
        return []
    ids = [servicio._entero(i) for i in pedidos] if isinstance(pedidos, list) else None
    if ids is None or None in ids:
        errores.agregar(campo, texto)
        return []
    return ids


# ---------------------------------------------------------------- ganchos de la apertura

def ajustes_por_cuenta(apertura):
    """J de la regla «auxiliar ≤ cuenta» (A ≤ I + J): `{cuenta_id: Decimal}` con lo que los ajustes vigentes de la
    apertura suman (positivo) o restan (negativo) al importe de la línea de esa cuenta, en el lado de la línea. Una
    consulta agregada sobre las líneas de los asientos de ajuste vigentes. Sin ajustes, `{}` (ganchos.AJUSTES; lo lee
    apertura.evaluar).

    Cuentan los ajustes de la apertura y los de las que sustituyó (dependientes.cadena): sus asientos siguen en el libro.
    Una apertura en preparación que no sustituye a otra no tiene ajustes: sin consultas. Con ajustes, una consulta más
    para el lado de las líneas de esas cuentas (una cuenta sin línea en la apertura no es J de ninguna)."""
    if apertura is None or apertura.pk is None or (apertura.sustituye_id is None and apertura.estado not in CON_CONFIRMACION):
        return {}
    filas = list(LineaAsiento.objects.filter(asiento_id__in=dependientes.ajustes_vigentes(apertura).values('asiento_id'))
                 .values('cuenta_id').annotate(debe=Sum('debe'), haber=Sum('haber')).order_by())
    if not filas:
        return {}
    lados = {cuenta: (debe or CERO, haber or CERO) for cuenta, debe, haber in LineaApertura.objects.filter(
        apertura=apertura, retirada=False, cuenta_id__in=[f['cuenta_id'] for f in filas]).values_list('cuenta_id', 'debe',
                                                                                                     'haber')}
    j = {}
    for fila in filas:
        lado = lados.get(fila['cuenta_id'])
        if lado is None or (lado[0] <= 0 and lado[1] <= 0):
            continue
        neto = (fila['debe'] or CERO) - (fila['haber'] or CERO)
        j[fila['cuenta_id']] = neto if lado[0] > 0 else -neto
    return j


def faltantes_de_la_sustituta(nueva, vigentes):
    """Paso 5 (b): por cada linaje de la sustituida con aplicaciones vigentes (`vigentes`: `{raíz: auxiliar}` de sus
    auxiliares vigentes), la sustituta debe traer un sucesor vigente con saldo inicial ≥ lo aplicado. Devuelve los que no
    lo cumplen: `[{auxiliar_id, raiz_id, numero, aplicado, saldo_nuevo, sucesor_id}]`. Dos consultas."""
    aplicado = dependientes.aplicado_por_raiz(vigentes)
    if not aplicado:
        return []
    sucesores = dependientes.vigentes_por_raiz(nueva, aplicado)
    faltan = []
    for raiz, total in sorted(aplicado.items()):
        sucesor = sucesores.get(raiz)
        if sucesor is None or sucesor.saldo_inicial < total:
            faltan.append({'auxiliar_id': vigentes[raiz].pk, 'raiz_id': raiz, 'numero': vigentes[raiz].documento_numero,
                           'aplicado': _texto(total), 'saldo_nuevo': _texto(sucesor.saldo_inicial) if sucesor else None,
                           'sucesor_id': sucesor.pk if sucesor else None})
    return faltan


def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando). Lo que solo sabe la Parte E de una
    apertura que sustituye a otra (`ev.apertura.sustituye_id`). Solo lee; sin sustitución no consulta nada.

    - Los períodos cerrados se cuentan desde **su** corte (trampa T2: mientras se prepara, el inicio contable sigue en el de
      la vigente): reemplaza el bloqueo `periodo_cerrado` que puso apertura.evaluar.
    - `ejercicio_cerrado` `{ejercicios}`: el ejercicio de su corte, cerrado (su asiento de cierre lleva la fecha de corte).
    - `auxiliar_con_aplicaciones` `{documentos: [{auxiliar_id, raiz_id, numero, aplicado, saldo_nuevo, sucesor_id}]}`: un
      documento de la vigente con cobros, pagos o descargos sin un sucesor con saldo suficiente en la sustituta. Confirmar lo
      vuelve a mirar con los linajes bloqueados (`al_confirmar_sustituta`)."""
    apertura = ev.apertura
    if apertura.sustituye_id is None:
        return
    cerrados = dependientes.periodos_cerrados(ev.corte)
    ev.bloqueos[:] = [b for b in ev.bloqueos if b['codigo'] != 'periodo_cerrado']
    if cerrados:
        ev.bloqueo('periodo_cerrado', servicio.TEXTOS_VALIDACION['periodo_cerrado'].format(periodos=', '.join(cerrados)),
                   periodos=cerrados)
    if dependientes.ejercicio_cerrado(ev.corte.year):
        ev.bloqueo('ejercicio_cerrado', TEXTOS['ejercicio_cerrado'].format(anio=ev.corte.year), ejercicios=[ev.corte.year])
    faltan = faltantes_de_la_sustituta(apertura, dependientes.vigentes_por_raiz(apertura.sustituye_id))
    if faltan:
        ev.bloqueo('auxiliar_con_aplicaciones', TEXTOS['sin_sucesor'].format(n=len(faltan)), documentos=faltan)


def _bloquear(ids):
    """Bloquea esas filas de AuxiliarApertura, por id (un paso del orden global de bloqueos), por tandas."""
    ids = sorted({i for i in ids if i is not None})
    for desde in range(0, len(ids), lotes.TAMANO_LOTE):
        list(AuxiliarApertura.objects.select_for_update(of=('self',)).filter(pk__in=ids[desde:desde + lotes.TAMANO_LOTE])
             .order_by('id').values_list('id', flat=True))


def bloquear_linajes(apertura):
    """Bloquea los auxiliares vigentes de la apertura y las raíces de sus linajes (la fila que bloquea un cobro de la
    cartera inicial) y devuelve `{raíz: auxiliar vigente}`, leído después del bloqueo."""
    filas = list(dependientes.raiz_efectiva(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE))
                 .values_list('id', 'raiz_efectiva'))
    _bloquear({i for i, _ in filas} | {r for _, r in filas})
    return dependientes.vigentes_por_raiz(apertura)


def _anular(request, ids, motivo, ahora, ajuste=None):
    """Anula esos auxiliares vigentes (con autor, fecha y motivo; `ajuste`: el que los anula). Devuelve cuántos."""
    por_id, por_nombre = inicio_contable.autor(request)
    ids, n = sorted(ids), 0
    for desde in range(0, len(ids), lotes.TAMANO_LOTE):
        n += AuxiliarApertura.objects.filter(pk__in=ids[desde:desde + lotes.TAMANO_LOTE], estado=VIGENTE).update(
            estado=ANULADO, anulado_en=ahora, anulado_por_id=por_id, anulado_por_nombre=por_nombre,
            motivo_anulacion=motivo[:MOTIVO_MAX], anulado_por_ajuste=ajuste)
    return n


def _anular_los_de(request, apertura, motivo, ahora):
    """Anula todos los auxiliares vigentes de la apertura (sustituida o reversada: trampa §2.7 de
    mapas/archivos-auxiliares.md, si quedaran vigentes la cuenta ya no podría cambiar de auxiliar). Devuelve cuántos."""
    ids = list(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE).values_list('id', flat=True))
    return _anular(request, ids, motivo, ahora)


def marcar_divergentes(apertura):
    """Los expedientes confirmados de cobros y pagos de la cartera inicial cuyo asiento está en otra cuenta que la del
    documento vigente de su linaje pasan a `divergente` con la excepción `cuenta_de_apertura_cambiada` (se recontabilizan
    desde la cartera inicial); los que vuelven a coincidir (un ajuste reversado) la pierden. Con el expediente bloqueado
    (después de los auxiliares, en el orden global). Devuelve los que quedan divergentes, con la forma de `impacto`."""
    from core.contabilidad.models import Contabilizacion
    filas = dependientes.divergencias(apertura)
    marcar = [d for d in filas if d['difiere']]
    limpiar = [d for d in filas if not d['difiere'] and d['divergente']]
    if marcar or limpiar:
        expedientes = {e.pk: e for e in Contabilizacion.objects.select_for_update(of=('self',)).filter(
            pk__in=sorted(d['expediente'] for d in marcar + limpiar)).order_by('id')}
        for d in marcar:
            expediente = expedientes[d['expediente']]
            otras = [x for x in expediente.excepciones or [] if x.get('codigo') != dependientes.CUENTA_CAMBIADA]
            expediente.excepciones, expediente.divergente = otras + [dependientes.excepcion_de_cuenta(d)], True
            expediente.version += 1
            expediente.save(update_fields=['excepciones', 'divergente', 'version'])
        for d in limpiar:
            expediente = expedientes[d['expediente']]
            otras = [x for x in expediente.excepciones or [] if x.get('codigo') != dependientes.CUENTA_CAMBIADA]
            if len(otras) == len(expediente.excepciones or []):
                continue   # su divergencia no la puso la Parte E: no se toca
            expediente.excepciones, expediente.divergente = otras, False
            expediente.version += 1
            expediente.save(update_fields=['excepciones', 'divergente', 'version'])
    return [{'expediente': d['expediente'], 'aplicacion': d['aplicacion'], 'auxiliar_id': d['auxiliar_id'],
             'raiz_id': d['raiz_id'], 'asiento': d['asiento'], 'cuenta_anterior': d['cuenta_anterior'],
             'cuenta_nueva': d['cuenta_nueva']} for d in marcar]


def al_confirmar_sustituta(paso):
    """Gancho de apertura.confirmar antes de mover el corte y de contabilizar el asiento inicial
    (ganchos.ANTES_DEL_ASIENTO; `paso` es un ganchos.Confirmando con `paso.sustituida` ya bloqueada, o None). Paso 5 de la
    especificación: auxiliares de la sustituida, sucesores con saldo ≥ lo aplicado (409 `auxiliar_con_aplicaciones`),
    reverso del asiento de la sustituida y su paso a `sustituida`. Sin sustituida, nada.

    En orden: (a) los auxiliares vigentes de la sustituida y las raíces de sus linajes, bloqueados (un cobro que llega
    ahora espera y después ve el documento anulado); (b) un sucesor con saldo suficiente por cada linaje con aplicaciones;
    (c) ninguna aplicación con fecha hasta el corte nuevo, mirado con las raíces bloqueadas (409 `rango_solapado`; los
    asientos ya los mira apertura.evaluar con el candado, y los períodos y el ejercicio cerrados, `evaluar`); (d) el reverso
    del asiento de la sustituida en su corte (trampa T1: antes de `_sincronizar_inicio`, que lo juzgaría como ordinario, y
    antes del asiento nuevo, que el diario no admite con otra apertura vigente); (f) sus saldos iniciales del kardex
    anulados (la nueva crea los suyos después, inventario_inicial.al_confirmar); sus auxiliares vigentes anulados (trampa
    §2.7); (e) ella `sustituida` antes de que la nueva se confirme (el UNIQUE de una confirmada por empresa)."""
    sustituida = paso.sustituida
    if sustituida is None:
        return
    nueva, request = paso.apertura, paso.request
    if sustituida.estado != CONFIRMADA:
        raise _error('apertura_no_vigente', texto=TEXTOS['sustituida_no_vigente'],
                     apertura={'id': sustituida.pk, 'estado': sustituida.estado})
    vigentes = bloquear_linajes(sustituida)
    faltan = faltantes_de_la_sustituta(nueva, vigentes)
    if faltan:
        raise _error('auxiliar_con_aplicaciones', texto=TEXTOS['sin_sucesor'].format(n=len(faltan)), documentos=faltan)
    solape = inicio_contable.solapamiento(nueva.fecha_corte)
    if solape['asientos'] or solape['aplicaciones']:
        raise _error('rango_solapado', texto=inicio_contable.TEXTOS['rango_solapado'], **solape)
    ahora, autor = _ahora_y_autor(request)
    motivo = TEXTOS['motivo_sustituida'].format(id=nueva.pk, motivo=nueva.motivo or 'sin motivo escrito')[:MOTIVO_MAX]
    reverso = None
    if sustituida.asiento_id is not None:
        reverso, _ = diario.reversar(sustituida.asiento_id, fecha=sustituida.fecha_corte, autor=autor, motivo=(
            TEXTOS['motivo_reverso_sustituida'].format(id=sustituida.pk, nueva=nueva.pk, motivo=nueva.motivo))[:MOTIVO_MAX])
    kardex = inventario_inicial.anular_del_kardex(request, sustituida, motivo)
    anulados = _anular_los_de(request, sustituida, motivo, ahora)
    sustituida.estado, sustituida.asiento_reverso, sustituida.motivo = SUSTITUIDA, reverso, motivo
    sustituida.cerrado_por_id, sustituida.cerrado_por_nombre = autor
    sustituida.cerrado_en = ahora
    sustituida.version += 1
    sustituida.save(update_fields=['estado', 'asiento_reverso', 'motivo', 'cerrado_por_id', 'cerrado_por_nombre',
                                   'cerrado_en', 'version'])
    del_reverso = diario.referencia(reverso) if reverso is not None else None
    detalle = {'sustituida': sustituida.pk, 'sustituta': nueva.pk, 'motivo': nueva.motivo, 'asiento_reverso': del_reverso,
               'auxiliares_anulados': anulados, 'kardex_anulados': len(kardex),
               'fecha_corte': [sustituida.fecha_corte.isoformat(), nueva.fecha_corte.isoformat()]}
    servicio.evento(request, sustituida, 'sustituida', de_estado=CONFIRMADA, a_estado=SUSTITUIDA,
                    detalle={'version': sustituida.version, **detalle})
    audit(request, 'apertura_sustituida', company=request.company, apertura=sustituida.pk, sustituta=nueva.pk,
          asiento_reverso=del_reverso, auxiliares_anulados=anulados, kardex_anulados=len(kardex))
    paso.detalle['sustitucion'] = detalle


def al_confirmar(paso):
    """Gancho de apertura.confirmar con el asiento inicial de la nueva ya hecho (ganchos.DESPUES_DEL_ASIENTO): lo que la
    sustitución deja para después del asiento (expedientes divergentes, dependientes). Sin sustituida, nada.

    (g) los expedientes de los cobros y pagos cuyo documento pasó a otra cuenta, `divergentes` (`cuenta_de_apertura_cambiada`;
    se recontabilizan a pedido, desde la cartera inicial); (h) los dependientes registrados (`al_sustituir`), que pueden
    abortar con su 409. Lo hecho queda en el evento `confirmada` (`sustitucion.divergentes`)."""
    if paso.sustituida is None:
        return
    divergentes = marcar_divergentes(paso.apertura)
    paso.detalle.setdefault('sustitucion', {})['divergentes'] = divergentes
    dependientes.al_sustituir(paso)


# ---------------------------------------------------------------- impacto

def impacto(request, pk):
    """El cuerpo de GET apertura/<id>/impacto/ (dependientes.impacto): para cualquier apertura de la empresa (404 si es de
    otra); de una que no es la confirmada vigente, todo `puede_*` en falso con el motivo `estado`."""
    api.exigir_permiso(request, VER)
    return dependientes.impacto(servicio.obtener(pk))


# ---------------------------------------------------------------- ajuste

def dict_ajuste(ajuste):
    resumen = ajuste.resumen or {}
    reverso = ajuste.asiento_reverso
    return {'id': ajuste.pk, 'numero': ajuste.numero, 'apertura_id': ajuste.apertura_id, 'fecha': ajuste.fecha.isoformat(),
            'motivo': ajuste.motivo, 'estado': ajuste.estado, 'asiento': diario.referencia(ajuste.asiento),
            'asiento_reverso': diario.referencia(reverso) if reverso is not None else None,
            'auxiliares': {'creados': len(resumen.get('creados') or []), 'anulados': len(resumen.get('anulados') or [])},
            'incompletos_aceptados': resumen.get('incompletos_aceptados') or [],
            'creado_por': ajuste.creado_por_nombre or None, 'creado_en': ajuste.creado_en.isoformat(),
            'reversado_por': ajuste.reversado_por_nombre or None,
            'reversado_en': ajuste.reversado_en.isoformat() if ajuste.reversado_en else None,
            'motivo_reverso': ajuste.motivo_reverso}


def _exigir_sin_sustitucion_en_curso(apertura):
    """Con una sustituta en preparación, la vigente no se ajusta ni se le reversa un ajuste (409 `sustitucion_en_curso`):
    la sustituta ya copió su detalle (cada copia es el sucesor vivo de un auxiliar de la vigente) y un sucesor más del mismo
    auxiliar chocaría con la UNIQUE de un sucesor vigente por fila. Se corrige en la sustituta, o se descarta antes."""
    en_curso = dependientes.sustitucion_en_curso(apertura)
    if en_curso is not None:
        raise _error('sustitucion_en_curso', texto=TEXTOS['sustitucion_en_curso'].format(id=en_curso.pk),
                     sustituta={'id': en_curso.pk, 'estado': en_curso.estado})


def _exigir_fecha(inicio, fecha):
    """La fecha del ajuste (o de su reverso) frente al corte, al período y al ejercicio (409 con los códigos y los textos del
    diario), antes de la validación (decisión común 6). El diario lo vuelve a mirar al contabilizar."""
    if fecha < inicio.contabilidad_desde:
        raise diario.ErrorDiario('anterior_al_corte', diario.TEXTOS['anterior_al_corte'].format(desde=inicio.contabilidad_desde),
                                 fecha_corte=inicio.fecha_corte.isoformat(),
                                 contabilidad_desde=inicio.contabilidad_desde.isoformat())
    periodos.exigir_abierto(fecha)
    if dependientes.ejercicio_cerrado(fecha.year):
        raise diario.ErrorDiario('ejercicio_cerrado', diario.TEXTOS['ejercicio_cerrado'].format(anio=fecha.year),
                                 ejercicios=[fecha.year])


def _forma(auxiliar):
    """El auxiliar con la forma de POST apertura/<id>/auxiliares/ (la que lee auxiliares._leer): con ella se completa el
    sucesor de un documento con lo que no se envía (un cambio de importe solo manda `sucede_a` y `saldo_inicial`)."""
    def iso(valor):
        return valor.isoformat() if valor else None

    def texto(valor):
        return str(valor) if valor is not None else None
    forma = {'linea_id': auxiliar.linea_id, 'nota': auxiliar.nota, 'saldo_inicial': texto(auxiliar.saldo_inicial)}
    naturaleza = auxiliar.naturaleza
    if naturaleza in DE_TERCERO:
        forma['tercero'] = {'tipo_identificacion': auxiliar.tercero_tipo_identificacion,
                            'identificacion': auxiliar.tercero_identificacion, 'nombre': auxiliar.tercero_nombre}
        forma['documento'] = {'tipo': auxiliar.documento_tipo, 'numero': auxiliar.documento_numero,
                              'fecha': iso(auxiliar.documento_fecha), 'vencimiento': iso(auxiliar.vencimiento),
                              'clave_acceso': auxiliar.clave_acceso, 'total': texto(auxiliar.documento_total)}
        forma['distinto_de_operativo'] = auxiliar.distinto_de_operativo
    elif naturaleza == 'inventario':
        del forma['saldo_inicial']   # es cantidad × costo
        forma['inventario'] = {'producto_id': auxiliar.producto_id, 'almacen': auxiliar.almacen, 'cantidad': auxiliar.cantidad,
                               'costo_unitario': texto(auxiliar.costo_unitario)}
    elif naturaleza == 'banco':
        forma['banco'] = {'nombre': auxiliar.banco_nombre, 'numero': auxiliar.banco_numero,
                          'saldo_extracto': texto(auxiliar.saldo_extracto), 'fecha_extracto': iso(auxiliar.fecha_extracto)}
    elif naturaleza == 'activo':
        forma['activo'] = {'descripcion': auxiliar.descripcion, 'fecha_adquisicion': iso(auxiliar.fecha_adquisicion),
                           'costo': texto(auxiliar.costo), 'depreciacion_acumulada': texto(auxiliar.depreciacion_acumulada),
                           'vida_util_meses': auxiliar.vida_util_meses}
    elif naturaleza == 'tributario':
        forma['tributario'] = {'concepto': auxiliar.concepto, 'periodo': f'{auxiliar.periodo:%Y-%m}' if auxiliar.periodo else None,
                               'formulario': auxiliar.formulario, 'casillero': auxiliar.casillero,
                               'fuente': auxiliar.fuente_texto}
    return forma


def _completar(item, antecesor):
    """El auxiliar pedido, con lo que no trae tomado del documento que reemplaza (los objetos anidados, campo por campo)."""
    if antecesor is None:
        return dict(item)
    completo = _forma(antecesor)
    for campo, valor in item.items():
        if isinstance(valor, dict) and isinstance(completo.get(campo), dict):
            completo[campo] = {**completo[campo], **valor}
        else:
            completo[campo] = valor
    if antecesor.naturaleza == 'inventario' and 'inventario' in item and 'saldo_inicial' not in item:
        completo.pop('saldo_inicial', None)
    return completo


def _con_otra_clave(error, prefijo_viejo, prefijo_nuevo):
    """El mismo ErrorApi con sus errores de campo bajo otro prefijo (`auxiliares.3` → `auxiliares.agregar.3`)."""
    errores = {(prefijo_nuevo + k[len(prefijo_viejo):] if k.startswith(prefijo_viejo) else k): v
               for k, v in (error.errores or {}).items()} if error.errores else error.errores
    return api.ErrorApi(error.codigo, str(error), error.estado, errores, **error.extra)


def _exigir_que_no_baje_de_lo_aplicado(vigente, raices, antecesores=None):
    """Después de escribir: el documento vigente de cada linaje (`raices`) en la apertura tiene saldo inicial ≥ lo aplicado
    a su linaje (sin documento vigente, nada aplicado); si no, 409 `auxiliar_con_aplicaciones` `{documentos: [{auxiliar_id,
    raiz_id, numero, aplicado, saldo_nuevo}]}`."""
    aplicado = dependientes.aplicado_por_raiz(raices)
    if not aplicado:
        return
    actuales = dependientes.vigentes_por_raiz(vigente, aplicado)
    antecesores = antecesores or {}
    faltan = []
    for raiz, total in sorted(aplicado.items()):
        actual = actuales.get(raiz)
        if actual is None or actual.saldo_inicial < total:
            anterior = antecesores.get(raiz)
            faltan.append({'auxiliar_id': anterior.pk if anterior is not None else (actual.pk if actual else raiz),
                           'raiz_id': raiz, 'numero': (actual or anterior).documento_numero if (actual or anterior) else '',
                           'aplicado': _texto(total), 'saldo_nuevo': _texto(actual.saldo_inicial) if actual else None})
    if faltan:
        raise _error('auxiliar_con_aplicaciones', texto=TEXTOS['con_aplicaciones'].format(n=len(faltan)), documentos=faltan)


def _conciliacion(apertura, lineas_ids, antes, aceptadas):
    """Después de escribir: cada línea tocada cumple A ≤ I + J (409 `auxiliar_no_concilia` `{linea_id, importe, ajustes,
    detallado}`) y la que estaba conciliada y queda incompleta viene aceptada (409 `auxiliar_incompleto` `{lineas,
    sobran?}`: el conjunto exacto, como al confirmar). Devuelve la conciliación de las líneas tocadas."""
    conciliacion = auxiliares.conciliacion(apertura, lineas_ids) if lineas_ids else []
    for fila in conciliacion:
        if fila['estado'] == 'no_concilia':
            raise _error('auxiliar_no_concilia', texto=TEXTOS['no_concilia'].format(
                codigo=fila['cuenta']['codigo'], detallado=fila['detallado'],
                importe=_texto(Decimal(fila['importe'] or '0') + Decimal(fila['ajustes'] or '0'))),
                linea_id=fila['linea_id'], importe=fila['importe'], ajustes=fila['ajustes'], detallado=fila['detallado'])
    pedidas = {f['linea_id'] for f in conciliacion if f['estado'] == 'incompleto' and antes.get(f['linea_id']) == 'conciliada'}
    if pedidas != set(aceptadas):
        extra = {'lineas': sorted(pedidas - set(aceptadas))}
        if set(aceptadas) - pedidas:
            extra['sobran'] = sorted(set(aceptadas) - pedidas)
        raise _error('auxiliar_incompleto', texto=TEXTOS['incompleto'].format(n=len(pedidas)), **extra)
    return conciliacion


def _respuesta_ajuste(apertura, ajuste, conciliacion, divergentes, repetido):
    resumen = ajuste.resumen or {}
    return {'ajuste': dict_ajuste(ajuste), 'apertura': {'id': apertura.pk, 'version': apertura.version},
            'auxiliares': {'creados': len(resumen.get('creados') or []), 'anulados': len(resumen.get('anulados') or []),
                           'ids_creados': resumen.get('creados') or [], 'ids_anulados': resumen.get('anulados') or []},
            'conciliacion': conciliacion, 'divergentes': divergentes, 'repetido': repetido}


def _contenido_del_ajuste(motivo, fecha, lineas, agregar, anular, aceptadas):
    return {'motivo': motivo, 'fecha': fecha.isoformat() if fecha else None,
            'lineas': [{**linea, 'debe': _texto(linea['debe']), 'haber': _texto(linea['haber'])} for linea in lineas],
            'agregar': agregar, 'anular': sorted(anular), 'incompletos_aceptados': sorted(aceptadas)}


def _lineas_tocadas(apertura, por_cuenta, lineas, afectados, agregar):
    """Las líneas de la apertura que el ajuste toca: las de sus cuentas, las de los auxiliares que anula o reemplaza y las
    de los que agrega."""
    tocadas = {por_cuenta[linea['cuenta_id']].pk for linea in lineas if linea['cuenta_id'] in por_cuenta}
    tocadas |= {a.linea_id for a in afectados.values()}
    validas = {linea.pk for linea in por_cuenta.values()}
    for item in agregar:
        linea_id = servicio._entero(item.get('linea_id'))
        if linea_id in validas:
            tocadas.add(linea_id)
    return tocadas


def ajustar(request, pk, datos):
    """POST apertura/<id>/ajustes/ `{empresa, version, clave, motivo, fecha, lineas: [{cuenta_id, debe | null, haber | null,
    concepto?}], auxiliares?: {agregar: [{linea_id, …según naturaleza…, saldo_inicial, sucede_a?}], anular: [auxiliar_id]},
    incompletos_aceptados?: [linea_id]}` → `(cuerpo, repetido)`, el cuerpo `{ajuste, apertura: {id, version}, auxiliares:
    {creados, anulados, ids_creados, ids_anulados}, conciliacion, divergentes}`.

    Con el candado del libro y la apertura bloqueada (y después las raíces de los linajes que toca). La misma `clave` con
    el mismo contenido devuelve el ajuste (`repetido`); con otro, 409 `clave_usada`. 409 `version`, `estado` (solo la
    confirmada), `sin_asiento`, `sustitucion_en_curso`, `anterior_al_corte`, `periodo_cerrado`, `ejercicio_cerrado`, `auxiliar_con_aplicaciones`,
    `auxiliar_no_concilia`, `auxiliar_incompleto`, `auxiliar_duplica_operativo`; 400 por posición (`lineas.<n>.<campo>`,
    `auxiliares.agregar.<n>.<campo>`, `auxiliares.anular.<n>`). Nada se escribe si algo falla."""
    api.exigir_permiso(request, CONFIRMAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    motivo = servicio._motivo(datos, errores)
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha'])
    lineas = _lineas_del_ajuste(datos.get('lineas'), errores)
    agregar, anular = _auxiliares_del_ajuste(datos.get('auxiliares'), errores)
    aceptadas = _ids(datos, 'incompletos_aceptados', errores, TEXTOS['incompletos'])
    contenido = _contenido_del_ajuste(motivo, fecha, lineas, agregar, anular, aceptadas)
    servicio.obtener(pk)   # 404 antes de tomar el candado
    with inicio_contable.libro() as inicio:
        apertura = servicio.obtener(pk, bloqueada=True)
        existente = AjusteApertura.objects.select_related('asiento', 'asiento_reverso').filter(clave=clave).first()
        if existente is not None:
            if existente.apertura_id != apertura.pk or (existente.resumen or {}).get('huella') != registro_clave.huella(contenido):
                raise _error('clave_usada', texto=servicio.TEXTOS['clave_usada'], ajuste=dict_ajuste(existente))
            conciliacion = auxiliares.conciliacion(apertura, (existente.resumen or {}).get('lineas_tocadas') or [])
            return _respuesta_ajuste(apertura, existente, conciliacion, (existente.resumen or {}).get('divergentes') or [],
                                     True), True
        if version is not None and version != apertura.version:
            raise servicio._error('version', 409, apertura=servicio.dict_apertura(apertura))
        if apertura.estado != CONFIRMADA:
            raise servicio.rechazo_de_estado(apertura, [CONFIRMADA], TEXTOS['estado'])
        if apertura.asiento_id is None:
            raise _error('sin_asiento')
        _exigir_sin_sustitucion_en_curso(apertura)
        if fecha is not None:
            _exigir_fecha(inicio, fecha)
        errores.comprobar()
        por_cuenta = {linea.cuenta_id: linea for linea in LineaApertura.objects.filter(
            apertura=apertura, retirada=False, cuenta__isnull=False).select_related('cuenta')}
        if not any(linea['cuenta_id'] in por_cuenta for linea in lineas):
            errores.agregar('lineas', TEXTOS['sin_cuenta_de_la_apertura'])
            errores.comprobar()

        # Los auxiliares que el ajuste anula o reemplaza, con las raíces de sus linajes, bloqueados (un cobro espera).
        sucede = {servicio._entero(item.get('sucede_a')) for item in agregar} - {None}
        afectados = {a.pk: a for a in AuxiliarApertura.objects.filter(apertura=apertura, pk__in=sorted(set(anular) | sucede))}
        _bloquear(set(afectados) | {_raiz(a) for a in afectados.values()})
        afectados = {a.pk: a for a in AuxiliarApertura.objects.filter(pk__in=sorted(afectados))}
        for i, pk_anular in enumerate(anular):
            auxiliar = afectados.get(pk_anular)
            if auxiliar is None:
                errores.agregar(f'auxiliares.anular.{i}', TEXTOS['anular_no_existe'])
            elif auxiliar.estado != VIGENTE:
                errores.agregar(f'auxiliares.anular.{i}', TEXTOS['anular_anulado'])
        errores.comprobar()
        tocadas = _lineas_tocadas(apertura, por_cuenta, lineas, afectados, agregar)
        antes = {f['linea_id']: f['estado'] for f in auxiliares.conciliacion(apertura, tocadas)} if tocadas else {}

        # El asiento de ajuste (el diario valida las líneas, su cuadre y la fecha) y el ajuste.
        ahora, autor = _ahora_y_autor(request)
        numero = (AjusteApertura.objects.filter(apertura=apertura).aggregate(n=Max('numero'))['n'] or 0) + 1
        asiento = diario.contabilizar(
            tipo='ajuste', fecha=fecha, autor=autor, motivo=motivo, origen=('apertura', apertura.pk, f'ajuste-{numero}'),
            concepto=TEXTOS['concepto_ajuste'].format(numero=numero, corte=apertura.fecha_corte, motivo=motivo)[:300],
            lineas=[{'cuenta_id': linea['cuenta_id'], 'debe': linea['debe'], 'haber': linea['haber'],
                     'concepto': linea['concepto'] or motivo[:CONCEPTO_MAX]} for linea in lineas])
        ajuste = AjusteApertura.objects.create(
            apertura=apertura, numero=numero, fecha=fecha, motivo=motivo, asiento=asiento, clave=clave,
            resumen={'huella': registro_clave.huella(contenido)}, creado_por_id=autor[0], creado_por_nombre=autor[1],
            creado_en=ahora)

        # El detalle: se anulan los pedidos y los antecesores vigentes de los sucesores; después, los nuevos.
        reemplazados = {pk_ for pk_ in sucede if pk_ in afectados and afectados[pk_].estado == VIGENTE}
        solo_anulados = set(anular) - reemplazados
        _exigir_que_no_baje_de_lo_aplicado_al_anular(solo_anulados, afectados)
        motivo_auxiliar = TEXTOS['motivo_auxiliar_ajuste'].format(numero=numero, motivo=motivo)
        _anular(request, set(anular) | reemplazados, motivo_auxiliar, ahora, ajuste=ajuste)
        items = [_completar(item, afectados.get(servicio._entero(item.get('sucede_a')))) for item in agregar]
        try:
            creados = auxiliares.crear(request, apertura, items, ajuste=ajuste) if items else []
        except api.ErrorApi as e:
            raise _con_otra_clave(e, 'auxiliares.', 'auxiliares.agregar.') from None
        _heredar_vinculos(creados, afectados)
        _exigir_que_no_duplique(creados)
        antecesores = {_raiz(afectados[a.antecesor_id]): afectados[a.antecesor_id] for a in creados
                       if a.antecesor_id in afectados}
        _exigir_que_no_baje_de_lo_aplicado(apertura, {_raiz(a) for a in creados} | {_raiz(afectados[i]) for i in reemplazados},
                                           antecesores)
        tocadas |= {a.linea_id for a in creados}
        conciliacion = _conciliacion(apertura, tocadas, antes, aceptadas)
        divergentes = marcar_divergentes(apertura) if any(a.antecesor_id for a in creados) else []

        ids_creados, ids_anulados = [a.pk for a in creados], sorted(set(anular) | reemplazados)
        ajuste.resumen = {'huella': registro_clave.huella(contenido), 'creados': ids_creados, 'anulados': ids_anulados,
                          'lineas_tocadas': sorted(tocadas), 'incompletos_aceptados': sorted(aceptadas),
                          'divergentes': divergentes}
        ajuste.save(update_fields=['resumen'])
        apertura.version += 1
        apertura.save(update_fields=['version'])
        servicio.evento(request, apertura, 'ajustada', detalle={
            'version': apertura.version, 'ajuste_id': ajuste.pk, 'numero': numero, 'fecha': fecha.isoformat(),
            'motivo': motivo, 'asiento': diario.resumen(asiento), 'auxiliares_creados': ids_creados,
            'auxiliares_anulados': ids_anulados, 'incompletos_aceptados': sorted(aceptadas),
            'divergentes': [d['expediente'] for d in divergentes]})
        audit(request, 'apertura_ajustada', company=request.company, apertura=apertura.pk, ajuste=ajuste.pk, numero=numero,
              asiento=asiento.pk, version=apertura.version, motivo=motivo, creados=len(ids_creados),
              anulados=len(ids_anulados))
        return _respuesta_ajuste(apertura, ajuste, conciliacion, divergentes, False), False


def _exigir_que_no_baje_de_lo_aplicado_al_anular(ids, afectados):
    """Un auxiliar que se anula sin sucesor no tiene aplicaciones vigentes en su linaje (409 `auxiliar_con_aplicaciones`)."""
    if not ids:
        return
    aplicado = dependientes.aplicado_por_raiz({_raiz(afectados[i]) for i in ids})
    faltan = [{'auxiliar_id': i, 'raiz_id': _raiz(afectados[i]), 'numero': afectados[i].documento_numero,
               'aplicado': _texto(aplicado[_raiz(afectados[i])]), 'saldo_nuevo': None}
              for i in sorted(ids) if _raiz(afectados[i]) in aplicado]
    if faltan:
        raise _error('auxiliar_con_aplicaciones', texto=TEXTOS['con_aplicaciones'].format(n=len(faltan)), documentos=faltan)


def _heredar_vinculos(creados, afectados):
    """El sucesor de un documento vinculado con la aplicación (o con un documento importado) conserva ese vínculo: es el
    mismo documento con otro importe. Una sentencia por sucesor vinculado."""
    for auxiliar in creados:
        anterior = afectados.get(auxiliar.antecesor_id)
        if anterior is None or not any(getattr(anterior, campo) for campo in VINCULOS[:3]):
            continue
        valores = {campo: getattr(anterior, campo) for campo in VINCULOS}
        AuxiliarApertura.objects.filter(pk=auxiliar.pk).update(**valores)
        for campo, valor in valores.items():
            setattr(auxiliar, campo, valor)


def _exigir_que_no_duplique(creados):
    """Un documento propio que el ajuste agrega y que ya está en la aplicación con su cuenta abierta es
    `auxiliar_duplica_operativo` (Parte C, regla 4: como al agregarlo por su ruta)."""
    propios = [(a.pk, a.naturaleza, a.tercero_identificacion, a.documento_numero) for a in creados
               if a.naturaleza in DE_TERCERO and a.cxc_id is None and a.cxp_id is None and not a.distinto_de_operativo]
    encontrados = auxiliares.duplicados_operativos(propios) if propios else []
    if encontrados:
        raise _error('auxiliar_duplica_operativo', texto=auxiliares.TEXTOS['duplica_operativo'].format(n=len(encontrados)),
                     documentos=[{'auxiliar_id': referencia, **cuenta} for referencia, cuenta in encontrados])


# ---------------------------------------------------------------- reverso de un ajuste

def obtener_ajuste(pk):
    encontrado = AjusteApertura.objects.filter(pk=pk).first() if servicio._entero(pk) is not None else None
    if encontrado is None:
        raise _error('no_existe', 404, TEXTOS['no_existe_ajuste'])
    return encontrado


def _copia(auxiliar, **campos):
    """Un AuxiliarApertura nuevo con los datos de `auxiliar` (sin su apertura, su línea, su estado ni su linaje: los
    pone `campos`)."""
    datos = {f.attname: getattr(auxiliar, f.attname) for f in AuxiliarApertura._meta.concrete_fields
             if f.name not in NO_SE_COPIAN}
    return AuxiliarApertura(**{**datos, **campos})


def _restituir(request, vigente, ajuste, motivo, ahora):
    """La restitución del detalle de un ajuste que se reversa, en la apertura vigente y por linaje (el ajuste puede ser de
    una apertura que esta sustituyó): la fila vigente de cada linaje que el ajuste creó se anula, y cada auxiliar que anuló
    recibe un sucesor vigente con sus valores (en la línea de su misma cuenta). Devuelve `(anulados, restituidos, líneas
    tocadas, raíces)`."""
    resumen = ajuste.resumen or {}
    creados, anulados = resumen.get('creados') or [], resumen.get('anulados') or []
    filas = {a.pk: a for a in AuxiliarApertura.objects.filter(pk__in=sorted(set(creados) | set(anulados)))}
    raices = {_raiz(a) for a in filas.values()}
    actuales = dependientes.vigentes_por_raiz(vigente, raices)
    a_anular = {actuales[_raiz(filas[c])].pk: actuales[_raiz(filas[c])] for c in creados
                if c in filas and _raiz(filas[c]) in actuales}
    por_cuenta = {linea.cuenta_id: linea for linea in LineaApertura.objects.filter(
        apertura=vigente, retirada=False, cuenta__isnull=False).select_related('cuenta')}
    por_id, por_nombre = inicio_contable.autor(request)
    nuevos = []
    for pk_ in anulados:
        anterior = filas.get(pk_)
        if anterior is None:
            continue
        linea = por_cuenta.get(anterior.cuenta_id)
        if linea is None:
            raise _error('linea_restituida', texto=TEXTOS['linea_restituida'].format(codigo=anterior.cuenta.codigo),
                         auxiliar_id=anterior.pk)
        if servicio.detalle_de(linea, False) != anterior.naturaleza:
            raise _error('auxiliar_no_concilia', texto=auxiliares.TEXTOS['naturaleza'].format(
                nombre=anterior.get_naturaleza_display().lower(), detalle=linea.detalle or 'ninguno'), linea_id=linea.pk)
        actual = actuales.get(_raiz(anterior))
        antecesor = actual if actual is not None and actual.pk in a_anular else anterior
        nuevos.append(_copia(anterior, company_id=vigente.company_id, apertura_id=vigente.pk, linea_id=linea.pk,
                             cuenta_id=linea.cuenta_id, estado=VIGENTE, antecesor_id=antecesor.pk, raiz_id=_raiz(anterior),
                             movimiento_kardex_id=anterior.movimiento_kardex_id, creado_por_id=por_id,
                             creado_por_nombre=por_nombre, creado_en=ahora))
    n_anulados = _anular(request, a_anular, motivo, ahora, ajuste=ajuste)
    try:
        with transaction.atomic():
            restituidos = AuxiliarApertura.objects.bulk_create(nuevos, batch_size=lotes.TAMANO_LOTE)
    except IntegrityError:
        raise _error('restitucion_repetida') from None
    tocadas = {a.linea_id for a in a_anular.values()} | {a.linea_id for a in restituidos}
    return n_anulados, restituidos, tocadas, raices


def reversar_ajuste(request, pk, datos):
    """POST apertura/ajustes/<id>/reversar/ `{empresa, clave, motivo, fecha?, version?}` → `(cuerpo, repetido)`: el cuerpo
    `{ajuste, apertura: {id, version}, auxiliares: {anulados, restituidos, ids_restituidos}, conciliacion, divergentes}`.

    Solo el último ajuste vigente de la apertura vigente y de las que sustituyó (409 `ajuste_fuera_de_orden`), con el
    candado: `diario.reversar` de su asiento (`fecha`: la del reverso; sin ella, la del ajuste, que vale si su período sigue
    abierto: si no, 409 `periodo_cerrado`) y la restitución del detalle insertando sucesores (`_restituir`), con la misma
    condición sobre lo aplicado y A ≤ I + J en las líneas tocadas. Idempotente por `clave` (RegistroClave): el mismo envío
    devuelve lo mismo con `repetido`. 409 `estado` (ya reversado), `version` (si se envía), `ajuste_de_otra_apertura`,
    `sustitucion_en_curso`."""
    api.exigir_permiso(request, CONFIRMAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    motivo = servicio._motivo(datos, errores)
    fecha = _fecha(datos, 'fecha', errores, TEXTOS['fecha_reverso'], obligatoria=False)
    version = servicio._entero(datos.get('version')) if datos.get('version') not in (None, '') else None
    if datos.get('version') not in (None, '') and version is None:
        errores.agregar('version', servicio.TEXTOS['version_falta'])
    contenido = {'motivo': motivo, 'fecha': fecha.isoformat() if fecha else None}
    obtener_ajuste(pk)   # 404 antes de tomar el candado
    with inicio_contable.libro() as inicio:
        vigente_id = Apertura.objects.filter(estado=CONFIRMADA).values_list('id', flat=True).first()
        vigente = servicio.obtener(vigente_id, bloqueada=True) if vigente_id is not None else None
        ajuste = AjusteApertura.objects.select_for_update(of=('self',)).get(pk=pk)
        hecho = registro_clave.previo(clave, ACCION_REVERSAR_AJUSTE, 'ajuste_apertura', ajuste.pk, contenido)
        if hecho is not None:
            return {**hecho, 'repetido': True}, True
        if vigente is not None and version is not None and version != vigente.version:
            raise servicio._error('version', 409, apertura=servicio.dict_apertura(vigente))
        if ajuste.estado != VIGENTE:
            raise servicio.rechazo_de_estado(ajuste, [VIGENTE], TEXTOS['ajuste_reversado'])
        cadena = dependientes.cadena(vigente) if vigente is not None else []
        if ajuste.apertura_id not in cadena:
            raise _error('ajuste_de_otra_apertura', apertura={'id': ajuste.apertura_id})
        ultimo = AjusteApertura.objects.filter(apertura_id__in=cadena, estado=VIGENTE).order_by('-id').first()
        if ultimo.pk != ajuste.pk:
            raise _error('ajuste_fuera_de_orden', texto=TEXTOS['ajuste_fuera_de_orden'].format(numero=ultimo.numero),
                         ultimo={'id': ultimo.pk, 'numero': ultimo.numero, 'apertura_id': ultimo.apertura_id})
        _exigir_sin_sustitucion_en_curso(vigente)
        if fecha is not None:
            _exigir_fecha(inicio, fecha)
        errores.comprobar()

        resumen = ajuste.resumen or {}
        lineas_ajuste = {c for c in LineaAsiento.objects.filter(asiento_id=ajuste.asiento_id).values_list('cuenta_id', flat=True)}
        filas = AuxiliarApertura.objects.filter(pk__in=sorted(set(resumen.get('creados') or []) | set(resumen.get('anulados') or [])))
        raices = {r or i for i, r in filas.values_list('id', 'raiz_id')}
        actuales = dependientes.vigentes_por_raiz(vigente, raices)
        _bloquear(raices | {a.pk for a in actuales.values()})
        por_cuenta = {linea.cuenta_id: linea.pk for linea in LineaApertura.objects.filter(apertura=vigente, retirada=False,
                                                                                          cuenta__isnull=False)}
        tocadas = {por_cuenta[c] for c in lineas_ajuste if c in por_cuenta} | {a.linea_id for a in actuales.values()}

        ahora, autor = _ahora_y_autor(request)
        reverso, _ = diario.reversar(ajuste.asiento_id, fecha=fecha, autor=autor, motivo=TEXTOS['motivo_reverso_ajuste'].format(
            numero=ajuste.numero, motivo=motivo)[:MOTIVO_MAX])
        ajuste.estado, ajuste.asiento_reverso, ajuste.clave_reverso = REVERSADO, reverso, clave
        ajuste.reversado_por_id, ajuste.reversado_por_nombre = autor
        ajuste.reversado_en, ajuste.motivo_reverso = ahora, motivo
        ajuste.save(update_fields=['estado', 'asiento_reverso', 'clave_reverso', 'reversado_por_id', 'reversado_por_nombre',
                                   'reversado_en', 'motivo_reverso'])
        n_anulados, restituidos, tocadas_nuevas, raices = _restituir(
            request, vigente, ajuste, TEXTOS['motivo_auxiliar_reverso'].format(numero=ajuste.numero, motivo=motivo), ahora)
        _exigir_que_no_baje_de_lo_aplicado(vigente, raices)
        tocadas |= tocadas_nuevas
        # Lo que el reverso deja incompleto no se acepta aquí: vuelve a como estaba antes del ajuste (si lo estaba, lo
        # sigue estando); solo un detalle que pasa del saldo lo impide.
        conciliacion = _conciliacion(vigente, tocadas, {}, [])
        divergentes = marcar_divergentes(vigente)
        ajuste.resumen = {**resumen, 'reverso': {'anulados': n_anulados, 'restituidos': [a.pk for a in restituidos],
                                                 'asiento': diario.referencia(reverso)}}
        ajuste.save(update_fields=['resumen'])
        vigente.version += 1
        vigente.save(update_fields=['version'])
        servicio.evento(request, vigente, 'ajuste_reversado', detalle={
            'version': vigente.version, 'ajuste_id': ajuste.pk, 'numero': ajuste.numero, 'apertura_del_ajuste': ajuste.apertura_id,
            'motivo': motivo, 'asiento_reverso': diario.resumen(reverso), 'auxiliares_anulados': n_anulados,
            'auxiliares_restituidos': [a.pk for a in restituidos], 'divergentes': [d['expediente'] for d in divergentes]})
        audit(request, 'apertura_ajuste_reversado', company=request.company, apertura=vigente.pk, ajuste=ajuste.pk,
              numero=ajuste.numero, asiento_reverso=reverso.pk, version=vigente.version, motivo=motivo)
        ajuste = AjusteApertura.objects.select_related('asiento', 'asiento_reverso').get(pk=ajuste.pk)
        cuerpo = {'ajuste': dict_ajuste(ajuste), 'apertura': {'id': vigente.pk, 'version': vigente.version},
                  'auxiliares': {'anulados': n_anulados, 'restituidos': len(restituidos),
                                 'ids_restituidos': [a.pk for a in restituidos]},
                  'conciliacion': conciliacion, 'divergentes': divergentes}
        registro_clave.guardar(clave, ACCION_REVERSAR_AJUSTE, 'ajuste_apertura', ajuste.pk, contenido, cuerpo, autor)
        return {**cuerpo, 'repetido': False}, False


# ---------------------------------------------------------------- sustitución

def corte_de_la_sustituta(inicio, apertura, datos, errores, prefijo=''):
    """El corte nuevo de una apertura que sustituye a otra (PATCH del borrador: apertura.editar, rama de la sustituta; o
    `cambios` de `sustituir`). Trampa T2: se guarda solo en la apertura y llega al inicio contable al confirmarla
    (apertura._sincronizar_inicio): aquí no se toma el candado ni se toca el inicio, que sigue siendo el de la vigente.
    Solo cambia el corte (`historial_hasta` → 400 `solo_corte`). Las fechas, con las reglas de inicio_contable.cambiar
    (en historial, el inicio del historial se mueve con el corte); un corte igual o posterior a un asiento ordinario o a
    una aplicación es 409 `rango_solapado`. Devuelve la configuración que resultaría (`fecha_corte`…) o None si el corte
    no cambia."""
    if 'historial_hasta' in datos:
        errores.agregar(f'{prefijo}historial_hasta', TEXTOS['solo_corte'])
    if 'fecha_corte' not in datos:
        return None
    propios = api.Errores()
    config = inicio_contable.cambiar(inicio, {'fecha_corte': datos.get('fecha_corte')}, propios)
    for campo, textos in propios.items():
        for texto in textos:
            errores.agregar(f'{prefijo}{campo}', texto)
    if config is None or config['fecha_corte'] == apertura.fecha_corte:
        return None
    solape = inicio_contable.solapamiento(config['fecha_corte'])
    if solape['asientos'] or solape['aplicaciones']:
        raise _error('rango_solapado', texto=inicio_contable.TEXTOS['rango_solapado'], **solape)
    return config


def _copiar(request, vigente, nueva, ahora):
    """Las líneas no retiradas de la vigente, sus auxiliares vigentes (cada copia con `antecesor` = el de la vigente y su
    misma `raiz`; sin el movimiento del kardex, que la nueva crea al confirmar) y las partidas de banco no anuladas de esos
    auxiliares, por lotes. Devuelve los conteos."""
    por_id, por_nombre = inicio_contable.autor(request)
    lineas = list(LineaApertura.objects.filter(apertura=vigente, retirada=False).order_by('orden'))
    copias = [LineaApertura(company_id=nueva.company_id, apertura_id=nueva.pk, orden=n,
                            **{campo: getattr(linea, campo) for campo in CAMPOS_DE_LINEA})
              for n, linea in enumerate(lineas, 1)]
    copias = LineaApertura.objects.bulk_create(copias, batch_size=lotes.TAMANO_LOTE)
    de_linea = {linea.pk: copia for linea, copia in zip(lineas, copias)}
    originales = list(AuxiliarApertura.objects.filter(apertura=vigente, estado=VIGENTE, linea_id__in=list(de_linea))
                      .order_by('id'))
    nuevos = AuxiliarApertura.objects.bulk_create(
        [_copia(a, company_id=nueva.company_id, apertura_id=nueva.pk, linea_id=de_linea[a.linea_id].pk,
                cuenta_id=de_linea[a.linea_id].cuenta_id, estado=VIGENTE, antecesor_id=a.pk, raiz_id=_raiz(a),
                creado_por_id=por_id, creado_por_nombre=por_nombre, creado_en=ahora) for a in originales],
        batch_size=lotes.TAMANO_LOTE)
    de_auxiliar = {a.pk: n for a, n in zip(originales, nuevos)}
    bancos = [a.pk for a in originales if a.naturaleza == 'banco']
    partidas = list(PartidaBancoApertura.objects.filter(auxiliar_id__in=bancos).exclude(estado='anulada').order_by('id')) \
        if bancos else []
    PartidaBancoApertura.objects.bulk_create(
        [PartidaBancoApertura(company_id=nueva.company_id, auxiliar_id=de_auxiliar[p.auxiliar_id].pk, tipo=p.tipo,
                              sentido=p.sentido, fecha=p.fecha, referencia=p.referencia, descripcion=p.descripcion,
                              importe=p.importe, estado=p.estado, creado_por_id=por_id, creado_por_nombre=por_nombre,
                              creado_en=ahora) for p in partidas], batch_size=lotes.TAMANO_LOTE)
    return {'lineas': len(copias), 'auxiliares': len(nuevos), 'partidas': len(partidas), 'respaldos': 0}


def _copiar_respaldos(request, vigente, nueva, clave):
    """Los respaldos vigentes de la vigente, copiados a la sustituta con apertura.subir_respaldo (validados otra vez por su
    contenido y guardados como archivos nuevos de la sustituta; P14: la sustituta necesita su propio respaldo). Un archivo
    que ya no está en el almacén no se copia: queda en `no_disponibles`. Devuelve `(copiados, no_disponibles)`."""
    copiados, no_disponibles = 0, []
    for respaldo in RespaldoApertura.objects.filter(apertura=vigente, anulado_en__isnull=True).order_by('id'):
        try:
            with respaldo.archivo.open('rb') as archivo:
                contenido = archivo.read()
        except (FileNotFoundError, OSError, ValueError):
            no_disponibles.append(respaldo.pk)
            continue
        subido = SimpleUploadedFile(respaldo.nombre, contenido, content_type=respaldo.tipo_mime)
        servicio.subir_respaldo(request, nueva.pk, subido, {
            'clave': f'{clave[:24]}-r{respaldo.pk}'[:40],
            'descripcion': (respaldo.descripcion or TEXTOS['descripcion_respaldo'].format(id=respaldo.pk, apertura=vigente.pk))
            [:servicio.DESCRIPCION_MAX]})
        copiados += 1
    return copiados, no_disponibles


def _sustitucion_repetida(existente, vigente, contenido):
    """El envío con la clave de una apertura que ya existe: la misma sustitución (de esta vigente, con el mismo contenido)
    → la misma respuesta con `repetido`; si no, 409 `clave_usada`."""
    creada = EventoApertura.objects.filter(apertura=existente, accion='creada').values_list('detalle', flat=True).first() or {}
    if existente.sustituye_id != vigente.pk or creada.get('huella') != registro_clave.huella(contenido):
        raise _error('clave_usada', texto=servicio.TEXTOS['clave_usada'], apertura=servicio.dict_apertura(existente))
    return existente, vigente, creada.get('copiado') or {}, True


def sustituir(request, pk, datos):
    """POST apertura/<id>/sustituir/ `{empresa, clave, motivo, cambios?: {fecha_corte?}, copiar_respaldos?}` → `(nueva,
    vigente, copiado, repetido)`. Sin el candado del libro (no cambia el libro ni la configuración): con la vigente
    bloqueada (lo que copia no cambia mientras tanto), crea el borrador que la `sustituye` con copia de sus líneas, sus
    auxiliares vigentes y sus partidas de banco (y, con `copiar_respaldos`, de sus respaldos: hace falta además
    `add_apertura`). La vigente sigue vigente.

    Acotada (decisión C4): solo puede cambiar el corte; `modalidad`, `historial_desde` o `historial_hasta` en `cambios` → 400
    `cambio_de_modalidad` (es reversar y crear una apertura nueva). 409 `estado` (solo la confirmada), `apertura_existente`
    (ya hay una en preparación, también otra sustituta), `rango_solapado` (el corte nuevo), `clave_usada`."""
    api.exigir_permiso(request, CONFIRMAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    motivo = servicio._motivo(datos, errores)
    cambios = datos.get('cambios')
    if cambios in (None, ''):
        cambios = {}
    if not isinstance(cambios, dict):
        errores.agregar('cambios', TEXTOS['cambios'])
        cambios = {}
    for campo in cambios:
        if campo != 'fecha_corte':
            errores.agregar(f'cambios.{campo}', TEXTOS['cambio_de_modalidad'])
    copiar = servicio._booleano(datos, 'copiar_respaldos', errores, TEXTOS['copiar_respaldos'])
    if copiar:
        api.exigir_permiso(request, PREPARAR)
    contenido = {'motivo': motivo, 'cambios': {k: v for k, v in cambios.items() if k == 'fecha_corte'},
                 'copiar_respaldos': copiar}
    servicio.obtener(pk)   # 404 antes de bloquear
    try:
        with transaction.atomic():
            vigente = servicio.obtener(pk, bloqueada=True)
            existente = Apertura.objects.filter(clave=clave).first()
            if existente is not None:
                return _sustitucion_repetida(existente, vigente, contenido)
            if vigente.estado != CONFIRMADA:
                raise servicio.rechazo_de_estado(vigente, [CONFIRMADA], TEXTOS['estado'])
            otra = Apertura.objects.filter(estado__in=EN_PREPARACION).first()
            if otra is not None:
                raise servicio._error('apertura_existente', 409, apertura=servicio.dict_apertura(otra))
            inicio = InicioContable.objects.first()
            config = corte_de_la_sustituta(inicio, vigente, contenido['cambios'], errores, prefijo='cambios.')
            errores.comprobar()
            ahora, (por_id, por_nombre) = _ahora_y_autor(request)
            nueva = Apertura(
                company=request.company, clave=clave, fecha_corte=config['fecha_corte'] if config else vigente.fecha_corte,
                moneda=vigente.moneda, fuente=vigente.fuente, fuente_detalle=vigente.fuente_detalle,
                sin_saldos=vigente.sin_saldos, resultado_ejercicio=vigente.resultado_ejercicio,
                resultado_acumulado=vigente.resultado_acumulado, inventario_modo=vigente.inventario_modo,
                ambitos_no_aplican=[{'ambito': d.get('ambito'), 'nota': d.get('nota')}
                                    for d in vigente.ambitos_no_aplican or [] if isinstance(d, dict)],
                sustituye=vigente, motivo=motivo, creado_por_id=por_id, creado_por_nombre=por_nombre, creado_en=ahora)
            nueva.save()
            copiado = _copiar(request, vigente, nueva, ahora)
            if copiar:
                copiado['respaldos'], copiado['respaldos_no_disponibles'] = _copiar_respaldos(request, vigente, nueva, clave)
            servicio.evento(request, nueva, 'creada', a_estado=BORRADOR, detalle={
                'sustituye': vigente.pk, 'motivo': motivo, 'fuente': nueva.fuente, 'sin_saldos': nueva.sin_saldos,
                'fecha_corte': nueva.fecha_corte.isoformat(), 'modalidad': inicio.modalidad if inicio else None,
                'cambios': {'fecha_corte': [vigente.fecha_corte.isoformat(), nueva.fecha_corte.isoformat()]} if config else {},
                'copiado': copiado, 'huella': registro_clave.huella(contenido)})
            servicio.evento(request, vigente, 'sustitucion_iniciada', detalle={'sustituta_id': nueva.pk, 'motivo': motivo})
            audit(request, 'apertura_creada', company=request.company, apertura=nueva.pk, sustituye=vigente.pk,
                  fecha_corte=nueva.fecha_corte.isoformat(), fuente=nueva.fuente, sin_saldos=nueva.sin_saldos,
                  motivo=motivo, **{k: v for k, v in copiado.items() if k != 'respaldos_no_disponibles'})
            return nueva, vigente, copiado, False
    except IntegrityError:
        # Otra sustitución (u otra apertura en preparación) ganó la carrera: decide la base.
        existente = Apertura.objects.filter(clave=clave).first()
        vigente = Apertura.objects.filter(pk=pk).first()
        if existente is not None and vigente is not None:
            return _sustitucion_repetida(existente, vigente, contenido)
        otra = Apertura.objects.filter(estado__in=EN_PREPARACION).first()
        if otra is not None:
            raise servicio._error('apertura_existente', 409, apertura=servicio.dict_apertura(otra)) from None
        raise


# ---------------------------------------------------------------- reverso de la apertura

def reversar(request, pk, datos):
    """POST apertura/<id>/reversar/ `{empresa, version, clave, motivo}` → `(apertura, reverso, rastro, repetido)`.

    Con el candado del libro, la apertura bloqueada y después los linajes de sus auxiliares: exige que no haya aplicaciones
    vigentes en ningún linaje (409 `auxiliar_con_aplicaciones` `{documentos}`), ni ajustes vigentes (`apertura_con_ajustes`
    `{ajustes}`), ni períodos cerrados desde el inicio de la contabilidad (`periodo_cerrado`), ni el ejercicio del corte
    cerrado (`ejercicio_cerrado`), ni una sustituta en preparación (`sustitucion_en_curso`). Reversa el asiento inicial en
    su corte (sin saldos, no hay asiento), anula los saldos iniciales del kardex que creó, los destinos de documentos
    históricos que apuntan a ella o a sus auxiliares y sus auxiliares vigentes (trampa §2.7), la deja `reversada` y recorre
    los dependientes (`al_reversar`, que pueden abortar con su 409). Los asientos ordinarios posteriores no se tocan.
    Idempotente por `clave_reverso`: el mismo envío devuelve lo mismo con `repetido`."""
    api.exigir_permiso(request, CONFIRMAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    motivo = servicio._motivo(datos, errores)
    servicio.obtener(pk)   # 404 antes de tomar el candado
    with inicio_contable.libro():
        apertura = servicio.obtener(pk, bloqueada=True)
        if apertura.clave_reverso is not None and apertura.clave_reverso == clave:
            evento = EventoApertura.objects.filter(apertura=apertura, accion='reversada').values_list('detalle', flat=True).first()
            return apertura, apertura.asiento_reverso, (evento or {}).get('rastro') or {}, True
        otra = Apertura.objects.filter(clave_reverso=clave).exclude(pk=apertura.pk).first()
        if otra is not None:
            raise _error('clave_usada', texto=servicio.TEXTOS['clave_usada'], apertura={'id': otra.pk, 'estado': otra.estado})
        if apertura.estado == REVERSADA:
            raise _error('apertura_reversada', apertura=servicio.dict_apertura(apertura))
        if version is not None and version != apertura.version:
            raise servicio._error('version', 409, apertura=servicio.dict_apertura(apertura))
        if apertura.estado != CONFIRMADA:
            raise servicio.rechazo_de_estado(apertura, [CONFIRMADA], TEXTOS['estado'])
        en_curso = dependientes.sustitucion_en_curso(apertura)
        if en_curso is not None:
            raise _error('sustitucion_en_curso', texto=TEXTOS['sustitucion_en_curso'].format(id=en_curso.pk),
                         sustituta={'id': en_curso.pk, 'estado': en_curso.estado})
        vigentes = bloquear_linajes(apertura)
        con_aplicaciones = dependientes.aplicaciones(apertura, vigentes)
        if con_aplicaciones:
            raise _error('auxiliar_con_aplicaciones', texto=TEXTOS['auxiliar_con_aplicaciones'].format(n=len(con_aplicaciones)),
                         documentos=con_aplicaciones)
        ajustes = list(dependientes.ajustes_vigentes(apertura).order_by('id'))
        if ajustes:
            raise _error('apertura_con_ajustes', texto=TEXTOS['apertura_con_ajustes'].format(n=len(ajustes)),
                         ajustes=[{'id': a.pk, 'numero': a.numero, 'apertura_id': a.apertura_id} for a in ajustes])
        cerrados = dependientes.periodos_cerrados(apertura.fecha_corte)
        if cerrados:
            raise _error('periodo_cerrado', texto=TEXTOS['periodo_cerrado'].format(periodos=', '.join(cerrados)),
                         periodos=cerrados)
        if dependientes.ejercicio_cerrado(apertura.fecha_corte.year):
            raise _error('ejercicio_cerrado', texto=TEXTOS['ejercicio_cerrado'].format(anio=apertura.fecha_corte.year),
                         ejercicios=[apertura.fecha_corte.year])
        errores.comprobar()

        ahora, autor = _ahora_y_autor(request)
        texto_motivo = TEXTOS['motivo_reversada'].format(motivo=motivo)[:MOTIVO_MAX]
        reverso = None
        if apertura.asiento_id is not None:
            reverso, _ = diario.reversar(apertura.asiento_id, fecha=apertura.fecha_corte, autor=autor, motivo=(
                TEXTOS['motivo_reverso_apertura'].format(id=apertura.pk, motivo=motivo))[:MOTIVO_MAX])
        kardex = inventario_inicial.anular_del_kardex(request, apertura, texto_motivo)
        vinculos = list(dependientes.vinculos_historicos(apertura).select_for_update(of=('self',)).order_by('id')
                        .values_list('id', flat=True))
        if vinculos:
            from core.contabilidad.models import VinculoHistorico
            VinculoHistorico.objects.filter(pk__in=vinculos).update(
                estado=ANULADO, anulado_en=ahora, anulado_por_id=autor[0], anulado_por_nombre=autor[1],
                motivo_anulacion=texto_motivo)
        anulados = _anular_los_de(request, apertura, texto_motivo, ahora)
        apertura.estado, apertura.asiento_reverso, apertura.clave_reverso, apertura.motivo = REVERSADA, reverso, clave, motivo
        apertura.cerrado_por_id, apertura.cerrado_por_nombre = autor
        apertura.cerrado_en = ahora
        apertura.version += 1
        apertura.save(update_fields=['estado', 'asiento_reverso', 'clave_reverso', 'motivo', 'cerrado_por_id',
                                     'cerrado_por_nombre', 'cerrado_en', 'version'])
        dependientes.al_reversar(request, apertura)
        del_reverso = diario.referencia(reverso) if reverso is not None else None
        rastro = {'auxiliares_anulados': anulados, 'kardex_anulados': len(kardex), 'vinculos_anulados': len(vinculos)}
        servicio.evento(request, apertura, 'reversada', de_estado=CONFIRMADA, a_estado=REVERSADA, detalle={
            'version': apertura.version, 'motivo': motivo, 'asiento_reverso': del_reverso, 'rastro': rastro})
        audit(request, 'apertura_reversada', company=request.company, apertura=apertura.pk, version=apertura.version,
              asiento_reverso=del_reverso, motivo=motivo, **rastro)
        return apertura, reverso, rastro, False


def dict_reversada(apertura, reverso, rastro):
    """`apertura` de la respuesta de reversar: la de GET apertura/ con su reverso y lo que se anuló."""
    return {**servicio.dict_apertura(apertura), 'asiento_reverso': diario.referencia(reverso) if reverso is not None else None,
            'anulados': rastro}
