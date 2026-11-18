"""Respaldo exigido (respuesta 3 de la propietaria, 17/11/2026: «trata de respaldar todo»; paquete P14 del recorrido).

Dos reglas. Su forma está en C6-A (`CONTRATO-APERTURA-CONTABLE.md`: §6.6, confirmar, y §6.10) y en
`contable/entrega-recorrido/puntos-de-extension.md` §4.

**1. Confirmar una apertura con saldos exige respaldo.** Al menos un `RespaldoApertura` vigente de esa apertura (el balance
firmado, los estados financieros, el acta u otro documento del que salen los saldos) o una **excepción expresa**: la
casilla `excepcion_respaldo: true` con `excepcion_motivo`, un texto de `MOTIVO_MIN` a `MOTIVO_MAX` caracteres (contados
con los espacios colapsados) sin caracteres de control. No respaldan el archivo de saldos importado (es el dato, no su
justificación) ni un lote de auxiliares (detalla los saldos). Una apertura sin saldos (`sin_saldos`, inicio de
actividades) no tiene qué respaldar. La reconstrucción histórica sigue la misma regla: su apertura es el saldo anterior al
rango, y la especificación (bloque 2, Parte B, regla 1) no le pide nada distinto.

- La forma de la casilla y del motivo se revisa antes del candado, con los demás 400 de confirmar (`leer_excepcion`).
- Lo que depende de lo guardado se decide con la apertura bloqueada, después de revalidarla (los 409 de los bloqueos van
  antes): sin respaldo vigente ni excepción, 400 `validacion` con `errores.excepcion_respaldo`; con una excepción que no
  hace falta (hay un respaldo vigente o la apertura no lleva saldos), también 400 en `errores.excepcion_respaldo`, para
  que no quede registrada una excepción que no lo es (`exigir`). Nada cambia: ni la apertura ni su versión, así que el
  mismo envío, completado, se repite con la misma `version` y la misma `clave`.
- La excepción queda, con quien confirma y la hora, en el evento `confirmada` (`excepcion_respaldo: {motivo, por, en}`,
  `registro`) y en la auditoría `apertura_confirmada` (`excepcion_respaldo`: el motivo); la apertura la muestra
  (`excepcion_de`, en `dict_apertura` y `dict_confirmada`) leyéndola de ese evento, que es de solo inserción (disparador
  `fpa_evento_solo_insercion` de contabilidad 0014): sin columna nueva ni migración.

**2. Marca «sin respaldo» del cobro o pago de cartera inicial (P4) y del asiento manual (P6).** Se pide el respaldo o la
referencia; si falta, el registro se guarda igual y lleva `"sin_respaldo": true` en la respuesta, en sus listados y en su
detalle (las claves de `puntos-de-extension.md` §4):

- cobro, pago u otro descargo (`AplicacionAuxiliar`): respalda el archivo (`archivo*`, validado con `respaldos.validar`) o
  la `referencia` no vacía; la `nota` no cuenta (`aplicacion_sin_respaldo`, y `SIN_RESPALDO_APLICACION` para filtrar o
  anotar una lista con una sola consulta). Un `otro_descargo` sigue exigiendo su archivo (Parte D, regla 5);
- asiento manual (expediente `Contabilizacion` con `origen_tipo='manual'`): respalda `hecho['referencia']` no vacía (sin
  archivo en esta entrega; `expediente_sin_respaldo`, `SIN_RESPALDO_MANUAL`). En un expediente que no es manual, la marca
  es `None` (la de un cobro la da su aplicación);
- la referencia se lee igual en los dos (`leer_referencia`: hasta `REFERENCIA_MAX` caracteres, espacios colapsados, sin
  caracteres de control), así una referencia de solo espacios no respalda y las dos expresiones de lista bastan.

El módulo no escribe nada: confirmar (apertura.py) llama a `leer_excepcion`, `vigentes`, `exigir` y `registro`; P4 y P6
llaman a lo de la marca desde sus servicios y sus vistas."""
from django.db.models import Q

from core.contabilidad import api
from core.contabilidad.modelos_apertura import CON_CONFIRMACION

MOTIVO_MIN, MOTIVO_MAX = 20, 500
REFERENCIA_MAX = 100
MANUAL = 'manual'   # Contabilizacion.origen_tipo de un asiento manual (bloque 3)

TEXTOS = {
    'exigido': 'La apertura lleva saldos y no tiene ningún respaldo vigente: sube el balance firmado, los estados '
               'financieros, el acta u otro documento del que salen los saldos, o marca la excepción y escribe por qué se '
               'confirma sin respaldo.',
    'con_respaldo': 'La apertura ya tiene un respaldo vigente: la excepción no hace falta. Desmárcala para confirmar.',
    'sin_saldos': 'La apertura no lleva saldos: no hay nada que respaldar. Desmarca la excepción para confirmar.',
    'casilla': 'Indica si confirmas sin respaldo: verdadero o falso.',
    'motivo': f'Escribe por qué se confirma sin respaldo, con al menos {MOTIVO_MIN} caracteres.',
    'motivo_largo': f'El motivo de la excepción admite hasta {MOTIVO_MAX} caracteres.',
    'referencia': f'La referencia es un texto de hasta {REFERENCIA_MAX} caracteres.',
}


# ---------------------------------------------------------------- 1. la apertura

def leer_excepcion(datos, errores):
    """Paso 1 de confirmar (antes del candado): la casilla `excepcion_respaldo` (booleano de JSON o, en un formulario,
    «true»/«false»/«1»/«0»/«on») y, si viene marcada, `excepcion_motivo`. Devuelve el motivo (texto con los espacios
    colapsados) o None si la casilla no viene marcada; sin la casilla, el motivo no se lee. Los errores van en
    `excepcion_respaldo` y en `excepcion_motivo`."""
    from core.contabilidad import apertura   # apertura importa este módulo
    if datos.get('excepcion_respaldo') is None:   # no vino, o vino vacía (null): sin excepción
        return None
    if not apertura._booleano(datos, 'excepcion_respaldo', errores, TEXTOS['casilla']):
        return None
    motivo = apertura._texto(datos.get('excepcion_motivo'))
    if not motivo or len(motivo) < MOTIVO_MIN:
        errores.agregar('excepcion_motivo', TEXTOS['motivo'])
    elif len(motivo) > MOTIVO_MAX:
        errores.agregar('excepcion_motivo', TEXTOS['motivo_largo'])
    elif apertura.con_control(motivo):
        errores.agregar('excepcion_motivo', apertura.TEXTOS['caracteres_de_control'])
    return motivo or ''


def vigentes(apertura):
    """Cuántos respaldos vigentes (sin anular) tiene la apertura: una consulta."""
    from core.contabilidad.models import RespaldoApertura
    return RespaldoApertura.objects.filter(apertura=apertura, anulado_en__isnull=True).count()


def tiene_respaldo(apertura):
    """La apertura tiene al menos un respaldo vigente: una consulta."""
    from core.contabilidad.models import RespaldoApertura
    return RespaldoApertura.objects.filter(apertura=apertura, anulado_en__isnull=True).exists()


def exigir(apertura, motivo, respaldos):
    """Dentro de la transacción de confirmar, con la apertura bloqueada y ya revalidada: 400 `validacion` con
    `errores.excepcion_respaldo` si la apertura lleva saldos y no tiene respaldo vigente (`respaldos` = `vigentes`) ni
    excepción (`motivo` = lo que devolvió `leer_excepcion`), o si trae una excepción que no hace falta. Devuelve el motivo
    de la excepción que se registra, o None."""
    errores = api.Errores()
    if motivo is not None and apertura.sin_saldos:
        errores.agregar('excepcion_respaldo', TEXTOS['sin_saldos'])
    elif motivo is not None and respaldos:
        errores.agregar('excepcion_respaldo', TEXTOS['con_respaldo'])
    elif motivo is None and not apertura.sin_saldos and not respaldos:
        errores.agregar('excepcion_respaldo', TEXTOS['exigido'])
    errores.comprobar()
    return motivo


def registro(motivo, por, en):
    """Lo que el evento `confirmada` guarda en `excepcion_respaldo`: `{motivo, por, en}` (quien confirma y la hora de la
    confirmación, en ISO 8601) o None si se confirmó con respaldo o sin saldos."""
    if motivo is None:
        return None
    return {'motivo': motivo, 'por': por or None, 'en': en.isoformat()}


def excepcion_de(apertura):
    """La excepción con que se confirmó la apertura (`registro`) o None. En preparación (o descartada sin confirmar) es
    None sin consultar; si pasó por confirmar, una consulta que lee del evento `confirmada` solo esa clave (el detalle
    entero puede llevar miles de líneas fijadas)."""
    if apertura.estado not in CON_CONFIRMACION:
        return None
    from core.contabilidad.models import EventoApertura
    return (EventoApertura.objects.filter(apertura=apertura, accion='confirmada').order_by('-id')
            .values_list('detalle__excepcion_respaldo', flat=True).first())


# ---------------------------------------------------------------- 2. la marca de cobros y asientos manuales

# Para filtrar o anotar una lista (`.annotate(sin_respaldo=ExpressionWrapper(…))`, `.filter(…)`): las aplicaciones sin
# archivo ni referencia y los expedientes manuales sin referencia. Suponen la referencia guardada con `leer_referencia`.
SIN_RESPALDO_APLICACION = Q(archivo='') & Q(referencia='')
SIN_RESPALDO_MANUAL = Q(origen_tipo=MANUAL) & (Q(hecho__referencia__isnull=True) | Q(hecho__referencia=''))


def aplicacion_sin_respaldo(aplicacion):
    """`sin_respaldo` de un cobro, pago u otro descargo de cartera inicial (`AplicacionAuxiliar`): True si no trae archivo
    ni referencia. La nota no respalda."""
    return not aplicacion.archivo and not (aplicacion.referencia or '').strip()


def expediente_sin_respaldo(expediente):
    """`sin_respaldo` de un expediente (`Contabilizacion`): en el de un asiento manual, True si `hecho['referencia']` está
    vacía (o no está); en cualquier otro, None (la marca de un cobro la da su aplicación; U5 no la pinta)."""
    if expediente.origen_tipo != MANUAL:
        return None
    referencia = (expediente.hecho or {}).get('referencia')
    return not (isinstance(referencia, str) and referencia.strip())


def leer_referencia(datos, errores, campo='referencia'):
    """La referencia de un cobro, pago o asiento manual: texto con los espacios colapsados, de hasta `REFERENCIA_MAX`
    caracteres y sin caracteres de control; '' si no viene (entonces el registro queda «sin respaldo»). Los errores, en
    `campo`."""
    from core.contabilidad import apertura
    referencia = apertura._texto(datos.get(campo))
    if referencia is None or len(referencia) > REFERENCIA_MAX:
        errores.agregar(campo, TEXTOS['referencia'])
        return ''
    if apertura.con_control(referencia):
        errores.agregar(campo, apertura.TEXTOS['caracteres_de_control'])
        return ''
    return referencia
