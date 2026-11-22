"""Asientos manuales y reverso desde el diario (bloque 3, Parte D «Manuales» y «Reverso», en lo mínimo del recorrido
contable; paquete P6). Es la «operación posterior» del paso 6 junto con el cobro de cartera inicial: un asiento que una
persona escribe con su motivo después del corte y que entra al libro por diario.contabilizar.

Un asiento manual es un **expediente** (`Contabilizacion`), no un asiento: `origen_tipo='manual'`, `origen_id` nulo,
`evento` = el tipo del asiento (`manual` o `ajuste`), `fecha_contable`, `hecho = {"concepto", "referencia"}`, `propuesta` =
sus líneas, `motivo`, `importe` = Σ debe y, si no cuadra, la excepción `asiento_descuadrado`. Estados: `borrador →
confirmado → anulado` (reversado desde el diario) y `borrador → descartado`. Su id no es el del asiento.

- `crear` (POST asientos/manuales/, `add_asiento`): guarda el borrador. Sin inicio contable, 409 `datos_por_completar`.
  La `clave` del alta va en el expediente: repetida con el mismo contenido devuelve el mismo expediente (`repetido`); con
  otro, 409 `clave_usada` (si es la de un manual, «este formulario ya se guardó» y el `asiento` para abrirlo). Se compara
  con el expediente como está ahora (como el alta de una cuenta).
- `editar` (PATCH asientos/manuales/<id>/, `add_asiento`): `{version, …}` con lo que cambia; `lineas` sustituye el
  conjunto. Sin cambios no sube la versión. Con una versión vieja y un contenido que ya es el guardado (el doble clic en
  «Guardar»: la primera petición subió la versión y la segunda llega con la que tenía la pantalla), tampoco: 200 sin
  cambios ni auditoría; un cambio distinto con una versión vieja sigue siendo 409 `version` (decisión del orquestador,
  paquete U5).
- `descartar` (POST asientos/manuales/<id>/descartar/, `add_asiento`): `{version, motivo}` → `descartado`.
- `confirmar` (POST asientos/<id>/confirmar/, `change_asiento`): `{version, clave}`, con el candado del libro; repetir la
  misma clave devuelve lo mismo (`repetido`) y nunca hace un segundo asiento.
- `reversar` (POST diario/<id>/reversar/, `change_reverso_asiento`): `{clave, motivo, fecha?}`. Solo un asiento
  `manual`, `historico` o `ajuste` sin origen (bloque 3, decisión propia 9); el libro es de solo inserción: nada se edita
  ni se borra, el reverso es otro asiento y el expediente pasa a `anulado`.

Reglas del borrador (alta y edición; no toman el candado porque no cambian el libro, y la edición bloquea su fila): 400
con todos los errores de campo a la vez: `tipo`; `fecha` (formato, futura o anterior al inicio de la contabilidad);
`concepto` y `motivo` (1 a 300); `referencia` (P14: hasta 100; sin ella el asiento queda «sin respaldo», no es un error);
`lineas` (dos a LINEAS_MAX) con las reglas y los textos del diario (diario.limpiar_lineas: cuentas inexistentes, de otra
empresa, de grupo o desactivadas; importes en un solo lado, sin negativos ni más de dos decimales) y, además, sin
`documento` ni `componente` (el asiento de un documento lo hace su flujo), tercero sin `id` (identificación y nombre) y
`concepto_tributario` del vocabulario cerrado (conceptos.py). El descuadre no es un error: el borrador se guarda con la
excepción y no se puede confirmar; nada se añade ni se redondea para cuadrar.

Respaldo (respuesta 3 de la propietaria; P14): la `referencia` se lee con respaldo_exigido.leer_referencia y se guarda
siempre en `hecho['referencia']` (`''` si no vino); al confirmar queda congelada con el resto de `hecho`.

Auditoría, dentro de la transacción de cada acción: `asiento_manual_guardado` (con `accion`: `alta`, `edicion` o
`descarte`), `asiento_confirmado` y `asiento_reversado`. diario.py no audita (decisión común 11).

Orden de bloqueos (decisión común 4): confirmar y reversar toman el candado (1), después el expediente (4) y, al reversar,
el asiento original (5, en diario.reversar); el ejercicio y los acumulados los toma diario.py. Editar y descartar solo
bloquean el expediente: no esperan al libro ni el libro a ellos."""

from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone

from core.contabilidad import api, bandeja, candado, conceptos, diario, inicio_contable, respaldo_exigido
from core.contabilidad import capacidades as cap
from core.contabilidad.modelos_libro import CONFIRMADO
from core.contabilidad.models import Asiento, Contabilizacion, InicioContable
from core.tenancy.models import audit

FUNCION = bandeja.FUNCION


def _disponible():
    """La cara disponible de la función `asientos_manuales` (capacidades.DelRecorrido), sin pasar por su interruptor: se
    lee al importar, y el interruptor importa vistas_asientos, que importa este módulo."""
    return next(f.disponible for f in cap.FUNCIONES if isinstance(f, cap.DelRecorrido) and f.pendiente.codigo == FUNCION)


PERMISOS = _disponible().permisos
VER, REGISTRAR, CONFIRMAR, REVERSAR = (PERMISOS[a] for a in ('ver', 'registrar', 'confirmar', 'reversar'))
MANUAL, BORRADOR, DESCARTADO, ANULADO = bandeja.MANUAL, bandeja.BORRADOR, bandeja.DESCARTADO, bandeja.ANULADO
TIPOS = ('manual', 'ajuste')
# Tipos que se reversan desde el diario, siempre sin origen (bloque 3, decisión propia 9).
REVERSABLES = ('manual', 'historico', 'ajuste')
TEXTO_MAX, LINEAS_MAX = 300, 500
DESCUADRADO = 'asiento_descuadrado'

TEXTOS = {
    'tipo': 'Elige el tipo de asiento: manual o de ajuste.',
    'fecha': 'Escribe la fecha como AAAA-MM-DD, entre los años 2000 y 2100.',
    'concepto': diario.TEXTOS['concepto'],
    'motivo': diario.TEXTOS['motivo'],
    'motivo_descarte': 'Indica por qué se descarta el borrador (hasta 300 caracteres).',
    'motivo_reverso': 'Indica por qué se reversa el asiento (hasta 300 caracteres).',
    'version_falta': 'Falta la versión del asiento que estás editando: vuelve a cargar la página.',
    'version': 'Otra persona cambió este asiento mientras lo editabas: revisa cómo quedó y vuelve a intentarlo.',
    'lineas': f'Las líneas van en una lista, de dos a {LINEAS_MAX}.',
    'documento': 'Un asiento manual no lleva documento: el asiento de un documento lo registra su propio flujo.',
    'componente': 'Un asiento manual no lleva componente.',
    'tercero_id': 'En un asiento manual el tercero va por su tipo, identificación y nombre, sin id.',
    'concepto_tributario': 'Elige un concepto tributario de la lista o déjalo vacío.',
    'caracteres_de_control': 'Quita los caracteres de control o no válidos de este texto (suelen llegar al copiarlo de otro '
                             'programa).',
    'clave_usada': 'Esta clave ya se usó para otro asiento: vuelve a cargar la página e inténtalo de nuevo.',
    # La clave del alta es la del formulario: si ya guardó un manual, es este mismo formulario (la respuesta se perdió, o
    # se corrigió algo y se volvió a enviar). Recargar y escribirlo otra vez dejaría dos borradores del mismo asiento.
    'formulario_guardado': 'Este formulario ya se guardó como borrador: ábrelo para revisarlo o corregirlo.',
    'no_es_manual': 'Este expediente no es un asiento manual: se contabiliza en su propio flujo.',
    'no_es_manual_cartera': 'Este expediente es de un cobro o un pago de la cartera inicial: se contabiliza y se anula '
                            'desde Cartera inicial.',
    'ya_confirmado': 'Este asiento ya está confirmado: para cambiarlo, revérsalo desde el diario y registra otro.',
    'estado': 'Este asiento ya no está en borrador: vuelve a cargar la página para ver cómo quedó.',
    'con_excepciones': 'El asiento no se puede confirmar todavía: revisa lo que falta.',
    'no_existe_asiento': 'El asiento no existe o es de otra empresa.',
    'no_reversable_apertura': 'El asiento de apertura no se reversa desde el diario: se corrige con un ajuste o una '
                              'sustitución de la apertura.',
    'no_reversable_cierre': 'El asiento de cierre no se reversa desde el diario: se deshace reabriendo el ejercicio.',
    'no_reversable_reverso': diario.TEXTOS['no_reversable'],
    'no_reversable_apertura_ajuste': 'Los ajustes de la apertura se reversan desde la apertura.',
    'no_reversable_cartera': 'Este asiento es de un cobro o un pago de la cartera inicial: se anula desde Cartera inicial.',
    'no_reversable_origen': 'Este asiento salió de un documento o de un hecho de la aplicación: se anula desde su propio '
                            'flujo, no desde el diario.',
}


# ---------------------------------------------------------------- lectura de un envío

def _texto(valor, maximo):
    """`(texto con los espacios colapsados, None)` o `(None, 'largo' | 'control' | 'tipo')`."""
    if valor is None:
        return '', None
    if not isinstance(valor, str):
        return None, 'tipo'
    valor = ' '.join(valor.split())
    if len(valor) > maximo:
        return None, 'largo'
    from core.contabilidad.apertura import CONTROL   # apertura es pesado y no hace falta al importar
    if CONTROL.search(valor):
        return None, 'control'
    return valor, None


def _obligatorio(datos, campo, errores, texto):
    valor, falla = _texto(datos.get(campo), TEXTO_MAX)
    if falla == 'control':
        errores.agregar(campo, TEXTOS['caracteres_de_control'])
    elif falla or not valor:
        errores.agregar(campo, texto)
    return valor or ''


def _fecha_de(valor):
    """Una fecha `AAAA-MM-DD` escrita como texto, de 2000 a 2100; None si no lo es."""
    fecha = inicio_contable.fecha_de(valor)
    return fecha if fecha is not None and diario.ANIO_MIN <= fecha.year <= diario.ANIO_MAX else None


def _fecha(datos, errores, inicio):
    """La fecha del asiento: escrita, no futura y desde el inicio de la contabilidad (lo anterior al corte va en la
    apertura)."""
    fecha = _fecha_de(datos.get('fecha'))
    if fecha is None:
        errores.agregar('fecha', TEXTOS['fecha'])
    elif fecha > timezone.localdate():
        errores.agregar('fecha', diario.TEXTOS['fecha_futura'])
    elif fecha < inicio.contabilidad_desde:
        errores.agregar('fecha', diario.TEXTOS['anterior_al_corte'].format(desde=inicio.contabilidad_desde))
    return fecha


def _entero(valor):
    """Un id o una versión (entero mayor que cero, como número o como texto de cifras) o None."""
    if isinstance(valor, str) and valor.strip().isascii() and valor.strip().isdigit() and len(valor.strip()) <= 18:
        valor = int(valor.strip())
    if isinstance(valor, bool) or not isinstance(valor, int) or not 0 < valor < 2 ** 63:
        return None
    return valor


def _version(datos, errores):
    version = _entero(datos.get('version'))
    if version is None:
        errores.agregar('version', TEXTOS['version_falta'])
    return version


def _lineas(valor, errores):
    """`(propuesta, debe, haber)` de las líneas del envío o None con sus errores (`lineas.N.campo`, base 0) en `errores`.
    Primero lo propio del asiento manual (documento, componente, id del tercero, vocabulario tributario); después las
    reglas del diario sin el cuadre (diario.limpiar_lineas), y todos los errores juntos."""
    if not isinstance(valor, list) or len(valor) > LINEAS_MAX:
        errores.agregar('lineas', TEXTOS['lineas'])
        return None
    propios, entradas = api.Errores(), []
    for posicion, linea in enumerate(valor):
        if not isinstance(linea, dict):
            entradas.append(linea)   # el diario lo marca en su posición
            continue
        if linea.get('documento') not in (None, '', {}):
            propios.agregar(f'lineas.{posicion}.documento', TEXTOS['documento'])
        if linea.get('componente') not in (None, ''):
            propios.agregar(f'lineas.{posicion}.componente', TEXTOS['componente'])
        tercero = linea.get('tercero')
        if isinstance(tercero, dict) and tercero.get('id') not in (None, ''):
            propios.agregar(f'lineas.{posicion}.tercero', TEXTOS['tercero_id'])
            tercero = {k: v for k, v in tercero.items() if k != 'id'}
        tributario = linea.get('concepto_tributario')
        tributario = tributario.strip() if isinstance(tributario, str) else tributario
        if tributario not in (None, '') and not (isinstance(tributario, str) and conceptos.valido(tributario)):
            propios.agregar(f'lineas.{posicion}.concepto_tributario', TEXTOS['concepto_tributario'])
            tributario = ''
        cuenta_id = linea.get('cuenta_id')
        entradas.append({'cuenta_id': _entero(cuenta_id) or cuenta_id, 'debe': linea.get('debe'), 'haber': linea.get('haber'),
                         'concepto': linea.get('concepto'), 'tercero': tercero, 'concepto_tributario': tributario or ''})
    try:
        limpias, debe, haber = diario.limpiar_lineas(entradas)
    except diario.ErrorDiario as error:
        limpias = None
        for campo, textos in (error.errores or {'lineas': [str(error)]}).items():
            for texto in textos:
                propios.agregar(campo, texto)
    for campo, textos in propios.items():
        for texto in textos:
            errores.agregar(campo, texto)
    if propios or limpias is None:
        return None
    propuesta = [{
        'linea': linea['orden'], 'cuenta_id': linea['cuenta_id'], 'concepto': linea['concepto'],
        'debe': diario.importe(linea['debe']), 'haber': diario.importe(linea['haber']),
        'tercero': ({'tipo': linea['tercero_tipo'], 'id': None, 'identificacion': linea['tercero_identificacion'],
                     'nombre': linea['tercero_nombre']} if linea['tercero_tipo'] else None),
        'documento': None, 'componente': '', 'selector': '', 'dimension': '', 'clave': '',
        'concepto_tributario': linea['concepto_tributario']} for linea in limpias]
    return propuesta, debe, haber


def _actual(expediente):
    """Lo que el expediente tiene guardado, con las claves del envío (para editar solo lo que cambia)."""
    hecho = expediente.hecho if isinstance(expediente.hecho, dict) else {}
    return {'tipo': expediente.evento, 'fecha': expediente.fecha_contable.isoformat() if expediente.fecha_contable else None,
            'concepto': hecho.get('concepto', ''), 'motivo': expediente.motivo, 'referencia': hecho.get('referencia', ''),
            'lineas': [{'cuenta_id': linea.get('cuenta_id'), 'debe': linea.get('debe'), 'haber': linea.get('haber'),
                        'concepto': linea.get('concepto'), 'tercero': linea.get('tercero'),
                        'concepto_tributario': linea.get('concepto_tributario')}
                       for linea in expediente.propuesta or [] if isinstance(linea, dict)]}


def leer(datos, errores, inicio, actual=None):
    """El borrador pedido, ya limpio: `{tipo, fecha, concepto, motivo, referencia, propuesta, debe, haber}` (None en lo
    que tiene error, que queda en `errores`). `actual`: lo guardado, para una edición (lo que el envío no trae, sigue)."""
    datos = {**(actual or {}), **{k: v for k, v in datos.items() if k in (
        'tipo', 'fecha', 'concepto', 'motivo', 'referencia', 'lineas')}}
    tipo = datos.get('tipo')
    if tipo not in TIPOS:
        errores.agregar('tipo', TEXTOS['tipo'])
        tipo = None
    fecha = _fecha(datos, errores, inicio)
    concepto = _obligatorio(datos, 'concepto', errores, TEXTOS['concepto'])
    motivo = _obligatorio(datos, 'motivo', errores, TEXTOS['motivo'])
    referencia = respaldo_exigido.leer_referencia(datos, errores)
    lineas = _lineas(datos.get('lineas'), errores)
    propuesta, debe, haber = lineas if lineas is not None else (None, None, None)
    return {'tipo': tipo, 'fecha': fecha, 'concepto': concepto, 'motivo': motivo, 'referencia': referencia,
            'propuesta': propuesta, 'debe': debe, 'haber': haber}


def _excepciones(debe, haber):
    if debe == haber:
        return []
    return [{'codigo': DESCUADRADO, 'linea': None, 'nivel': 'bloquea',
             'texto': diario.TEXTOS[DESCUADRADO].format(debe=diario.importe(debe), haber=diario.importe(haber)),
             'detalle': {'debe': diario.importe(debe), 'haber': diario.importe(haber),
                         'diferencia': diario.importe(abs(debe - haber))}}]


def _contenido(expediente):
    """Lo que decide si un envío es «el mismo» (las líneas como quedan guardadas)."""
    hecho = expediente.hecho if isinstance(expediente.hecho, dict) else {}
    return (expediente.evento, expediente.fecha_contable, hecho.get('concepto'), expediente.motivo, hecho.get('referencia', ''),
            [(l.get('cuenta_id'), l.get('debe'), l.get('haber'), l.get('concepto'), l.get('tercero'),
              l.get('concepto_tributario')) for l in expediente.propuesta or [] if isinstance(l, dict)])


def _contenido_pedido(pedido):
    return (pedido['tipo'], pedido['fecha'], pedido['concepto'], pedido['motivo'], pedido['referencia'],
            [(l['cuenta_id'], l['debe'], l['haber'], l['concepto'], l['tercero'], l['concepto_tributario'])
             for l in pedido['propuesta'] or []])


def _aplicar(expediente, pedido):
    """Copia el borrador pedido en el expediente (sin guardarlo)."""
    hecho = expediente.hecho if isinstance(expediente.hecho, dict) else {}
    expediente.evento, expediente.fecha_contable, expediente.motivo = pedido['tipo'], pedido['fecha'], pedido['motivo']
    expediente.hecho = {**hecho, 'concepto': pedido['concepto'], 'referencia': pedido['referencia']}
    expediente.propuesta, expediente.importe = pedido['propuesta'], pedido['debe']
    expediente.excepciones = _excepciones(pedido['debe'], pedido['haber'])
    expediente.codigo_excepcion = expediente.excepciones[0]['codigo'] if expediente.excepciones else ''


CAMPOS_DEL_BORRADOR = ['evento', 'fecha_contable', 'motivo', 'hecho', 'propuesta', 'importe', 'excepciones', 'codigo_excepcion']


def _auditar_borrador(request, expediente, accion, **extra):
    audit(request, 'asiento_manual_guardado', company=request.company, accion=accion, expediente=expediente.pk,
          version=expediente.version, tipo=expediente.evento, estado=expediente.estado,
          fecha=expediente.fecha_contable.isoformat() if expediente.fecha_contable else None,
          importe=diario.importe(expediente.importe), excepciones=[e['codigo'] for e in expediente.excepciones or []],
          sin_respaldo=respaldo_exigido.expediente_sin_respaldo(expediente), **extra)


# ---------------------------------------------------------------- comprobaciones comunes

def _faltan(request):
    """Datos por completar de la función (sin inicio contable el libro no admite asientos): 409 con su `url`."""
    faltan = [d for requisito in _disponible().requisitos for d in requisito(request)]
    if faltan:
        raise api.Rechazo(cap.rechazo_datos(faltan))


def _bloqueado(pk):
    """El expediente de la empresa activa, con su fila bloqueada (paso 4 del orden de bloqueos); 404 si no existe."""
    expediente = Contabilizacion.objects.select_for_update(of=('self',)).filter(pk=pk).first()
    if expediente is None:
        raise api.ErrorApi('no_existe', bandeja.TEXTOS['no_existe'], 404)
    return expediente


def _exigir_manual(expediente):
    if expediente.origen_tipo == MANUAL:
        return
    if expediente.origen_tipo == bandeja.APLICACION:
        raise api.ErrorApi('no_es_manual', TEXTOS['no_es_manual_cartera'], 409,
                           recurso=bandeja.documento_de(expediente, bandeja.auxiliares_de([expediente]))['recurso'])
    raise api.ErrorApi('no_es_manual', TEXTOS['no_es_manual'], 409)


def _rechazo_de_version(request, expediente):
    return api.ErrorApi('version', TEXTOS['version'], 409, asiento=bandeja.uno(request, expediente))


def _exigir_borrador(request, expediente):
    """409 `ya_confirmado` (con su asiento) si está confirmado; 409 `estado` si no está en borrador."""
    if expediente.estado == CONFIRMADO:
        raise api.ErrorApi('ya_confirmado', TEXTOS['ya_confirmado'], 409, asiento=bandeja.uno(request, expediente))
    if expediente.estado != BORRADOR:
        raise api.Rechazo(JsonResponse({'error': TEXTOS['estado'], 'codigo': 'estado', 'estado': expediente.estado,
                                        'permitidos': [BORRADOR], 'asiento': bandeja.uno(request, expediente)}, status=409))


# ---------------------------------------------------------------- alta, edición y descarte del borrador

def _repetido(request, existente, pedido, errores):
    """La clave del alta ya está en un expediente: el mismo contenido → `(existente, True)`; si no, 409 `clave_usada`. Si
    ese expediente es un manual, con su texto (`formulario_guardado`) y el `asiento` para abrirlo."""
    if existente.origen_tipo != MANUAL:
        raise api.ErrorApi('clave_usada', TEXTOS['clave_usada'], 409)
    if not errores and _contenido(existente) == _contenido_pedido(pedido):
        return existente, True
    raise api.ErrorApi('clave_usada', TEXTOS['formulario_guardado'], 409, asiento=bandeja.uno(request, existente))


def crear(request, datos):
    """POST asientos/manuales/ `{clave, tipo, fecha, concepto, motivo, referencia?, lineas}` → `(expediente, repetido)`."""
    api.exigir_permiso(request, REGISTRAR)
    _faltan(request)
    clave = api.clave_de(datos)
    errores = api.Errores()
    inicio = InicioContable.objects.first()
    pedido = leer(datos, errores, inicio)
    existente = Contabilizacion.objects.filter(clave=clave).first()
    if existente is not None:
        return _repetido(request, existente, pedido, errores)
    errores.comprobar()
    por_id, por_nombre = inicio_contable.autor(request)
    try:
        with transaction.atomic():
            expediente = Contabilizacion(company=request.company, origen_tipo=MANUAL, origen_id=None, estado=BORRADOR,
                                         clave=clave, hecho={}, creado_por_id=por_id, creado_por_nombre=por_nombre)
            _aplicar(expediente, pedido)
            expediente.save()
            _auditar_borrador(request, expediente, 'alta')
    except IntegrityError:
        # Otra petición guardó a la vez la misma clave: decide la restricción única (expediente_clave_unica).
        existente = Contabilizacion.objects.filter(clave=clave).first()
        if existente is None:
            raise
        return _repetido(request, existente, pedido, errores)
    return expediente, False


def _ya_guardado(datos, inicio, expediente):
    """El envío, completado con lo guardado (lo que no trae, sigue), es válido y es justo lo que el expediente ya tiene."""
    errores = api.Errores()
    pedido = leer(datos, errores, inicio, actual=_actual(expediente))
    return not errores and _contenido_pedido(pedido) == _contenido(expediente)


def editar(request, pk, datos):
    """PATCH asientos/manuales/<id>/ `{version, tipo?, fecha?, concepto?, motivo?, referencia?, lineas?}` →
    `(expediente, cambiado)`. Con una versión que ya no es la del expediente: si lo pedido ya es lo guardado (el doble
    clic en «Guardar», o el reintento de un envío cuya respuesta se perdió), `(expediente, False)` sin subir la versión ni
    auditar; si pide otra cosa (o no es válido), 409 `version` con el expediente de ahora."""
    api.exigir_permiso(request, REGISTRAR)
    _faltan(request)
    errores = api.Errores()
    version = _version(datos, errores)
    inicio = InicioContable.objects.first()
    with transaction.atomic():
        expediente = _bloqueado(pk)
        _exigir_manual(expediente)
        _exigir_borrador(request, expediente)   # antes que la versión: lo ya confirmado o descartado lo dice tal cual
        if version is not None and version != expediente.version:
            if _ya_guardado(datos, inicio, expediente):
                return expediente, False
            raise _rechazo_de_version(request, expediente)
        pedido = leer(datos, errores, inicio, actual=_actual(expediente))
        errores.comprobar()
        if _contenido_pedido(pedido) == _contenido(expediente):
            return expediente, False
        _aplicar(expediente, pedido)
        expediente.version += 1
        expediente.save(update_fields=[*CAMPOS_DEL_BORRADOR, 'version'])
        _auditar_borrador(request, expediente, 'edicion')
    return expediente, True


def descartar(request, pk, datos):
    """POST asientos/manuales/<id>/descartar/ `{version, motivo}` → el expediente `descartado` (con quién, cuándo y por
    qué en `hecho['descarte']`)."""
    api.exigir_permiso(request, REGISTRAR)
    errores = api.Errores()
    version = _version(datos, errores)
    motivo = _obligatorio(datos, 'motivo', errores, TEXTOS['motivo_descarte'])
    with transaction.atomic():
        expediente = _bloqueado(pk)
        _exigir_manual(expediente)
        _exigir_borrador(request, expediente)   # el doble clic: «ya no está en borrador», no «otra persona lo cambió»
        if version is not None and version != expediente.version:
            raise _rechazo_de_version(request, expediente)
        errores.comprobar()
        _, por_nombre = inicio_contable.autor(request)
        hecho = expediente.hecho if isinstance(expediente.hecho, dict) else {}
        expediente.hecho = {**hecho, 'descarte': {'motivo': motivo, 'por': por_nombre or None, 'en': timezone.now().isoformat()}}
        expediente.estado = DESCARTADO
        expediente.version += 1
        expediente.save(update_fields=['estado', 'hecho', 'version'])
        _auditar_borrador(request, expediente, 'descarte', motivo=motivo)
    return expediente


# ---------------------------------------------------------------- confirmar

def _lineas_del_libro(propuesta):
    """La propuesta guardada → las líneas que recibe diario.contabilizar (que las vuelve a validar con el candado)."""
    return [{'cuenta_id': linea.get('cuenta_id'), 'debe': linea.get('debe'), 'haber': linea.get('haber'),
             'concepto': linea.get('concepto') or '', 'tercero': linea.get('tercero') or None,
             'concepto_tributario': linea.get('concepto_tributario') or ''}
            for linea in propuesta or [] if isinstance(linea, dict)]


def confirmar(request, pk, datos):
    """POST asientos/<id>/confirmar/ `{version, clave}` → `(expediente, repetido)`. Con el candado del libro:

    1. ya confirmado con la misma `clave` → lo mismo, `repetido` (también si después se reversó);
    2. no es un manual → 409 `no_es_manual` (el de un cobro de cartera inicial, con `recurso` hacia la cartera), esté
       en el estado que esté: lo mismo que responden la edición y el descarte;
    3. ya confirmado (con otra clave) → 409 `ya_confirmado` con su asiento; no está en borrador → 409 `estado` (antes
       que la versión, como en la edición y el descarte); la clave ya confirmó otro expediente → 409 `clave_usada`;
       `version` → 409;
    4. con excepciones que bloquean (descuadrado) → 409 `con_excepciones` con ellas;
    5. diario.contabilizar (sin origen; tipo = evento; motivo; autor = quien confirma; la clave del envío): cualquier
       rechazo del libro (409 `periodo_cerrado`, `anterior_al_corte`, `ejercicio_cerrado`, `clave_usada`; 400
       `cuenta_inactiva`, `cuenta_de_grupo`…) sale tal cual, la transacción se deshace y el borrador sigue igual;
    6. el expediente `confirmado` con su asiento, quién y cuándo, la clave y la versión; su auditoría."""
    api.exigir_permiso(request, CONFIRMAR)
    _faltan(request)
    clave = api.clave_de(datos)
    errores = api.Errores()
    version = _version(datos, errores)
    errores.comprobar()
    bandeja.obtener(pk)   # 404 antes de tomar el candado
    with candado.libro():
        expediente = _bloqueado(pk)
        if expediente.clave_confirmacion is not None and expediente.clave_confirmacion == clave:
            return expediente, True
        _exigir_manual(expediente)
        _exigir_borrador(request, expediente)
        otro = Contabilizacion.objects.filter(clave_confirmacion=clave).exclude(pk=expediente.pk).first()
        if otro is not None:
            raise api.ErrorApi('clave_usada', TEXTOS['clave_usada'], 409, recurso={'tipo': 'expediente', 'id': otro.pk})
        if version != expediente.version:
            raise _rechazo_de_version(request, expediente)
        excepciones = bandeja.bloqueantes(expediente)
        if excepciones:
            raise api.ErrorApi('con_excepciones', TEXTOS['con_excepciones'], 409, excepciones=excepciones)
        autor = inicio_contable.autor(request)
        asiento = diario.contabilizar(
            tipo=expediente.evento, fecha=expediente.fecha_contable, concepto=(expediente.hecho or {}).get('concepto'),
            lineas=_lineas_del_libro(expediente.propuesta), origen=None, autor=autor, motivo=expediente.motivo, clave=clave)
        expediente.estado, expediente.asiento = CONFIRMADO, asiento
        expediente.confirmado_por_id, expediente.confirmado_por_nombre = autor
        expediente.confirmado_en, expediente.clave_confirmacion = timezone.now(), clave
        expediente.version += 1
        expediente.save(update_fields=['estado', 'asiento', 'confirmado_por_id', 'confirmado_por_nombre', 'confirmado_en',
                                       'clave_confirmacion', 'version'])
        audit(request, 'asiento_confirmado', company=request.company, expediente=expediente.pk, version=expediente.version,
              asiento={'id': asiento.pk, 'numero': asiento.numero_completo}, tipo=asiento.tipo,
              fecha=asiento.fecha.isoformat(), importe=diario.importe(asiento.total_debe),
              sin_respaldo=respaldo_exigido.expediente_sin_respaldo(expediente))
    return expediente, False


# ---------------------------------------------------------------- reversar desde el diario

def _exigir_reversable(asiento):
    """409 `no_reversable` (con su texto) si el asiento no se reversa desde el diario, o `ya_reversado` (con su
    reverso)."""
    if asiento.tipo == diario.REVERSO:
        raise api.ErrorApi('no_reversable', TEXTOS['no_reversable_reverso'], 409, asiento=diario.referencia(asiento))
    if asiento.tipo == diario.APERTURA:
        raise api.ErrorApi('no_reversable', TEXTOS['no_reversable_apertura'], 409, asiento=diario.referencia(asiento))
    if asiento.tipo == diario.CIERRE:
        raise api.ErrorApi('no_reversable', TEXTOS['no_reversable_cierre'], 409, asiento=diario.referencia(asiento))
    if asiento.origen_tipo or asiento.tipo not in REVERSABLES:
        expediente = Contabilizacion.objects.filter(asiento_id=asiento.pk).values_list('pk', flat=True).first()
        texto = (TEXTOS['no_reversable_apertura_ajuste'] if asiento.origen_tipo == diario.APERTURA
                 else TEXTOS['no_reversable_cartera'] if asiento.origen_tipo == bandeja.APLICACION
                 else TEXTOS['no_reversable_origen'])
        raise api.ErrorApi('no_reversable', texto, 409, asiento=diario.referencia(asiento), expediente=expediente)
    if asiento.reversado_por_id is not None:
        raise api.ErrorApi('ya_reversado', diario.TEXTOS['ya_reversado'], 409,
                           reverso=diario.referencia(Asiento.objects.get(pk=asiento.reversado_por_id)))


def reversar(request, pk, datos):
    """POST diario/<id>/reversar/ `{clave, motivo, fecha?}` (id de **asiento**) → `(asiento, reverso, expediente,
    repetido)`. Con el candado del libro: el asiento (404) → la misma clave ya reversó este asiento → lo mismo,
    `repetido`; usada en otro → 409 `clave_usada` → `no_reversable` / `ya_reversado` → el expediente del asiento,
    bloqueado (paso 4, antes de que diario.reversar bloquee el original) → los 400 (`motivo`, `fecha`) → diario.reversar
    (sin `fecha`, la del original; 409 `periodo_cerrado`; 400 `fecha_del_reverso`, `fecha_futura`) → el expediente
    `anulado` → su auditoría."""
    api.exigir_permiso(request, REVERSAR)
    _faltan(request)
    clave = api.clave_de(datos)
    errores = api.Errores()
    motivo = _obligatorio(datos, 'motivo', errores, TEXTOS['motivo_reverso'])
    fecha = None
    if datos.get('fecha') not in (None, ''):
        fecha = _fecha_de(datos.get('fecha'))
        if fecha is None:
            errores.agregar('fecha', TEXTOS['fecha'])
    with candado.libro():
        asiento = Asiento.objects.filter(pk=pk).first()
        if asiento is None:
            raise api.ErrorApi('no_existe', TEXTOS['no_existe_asiento'], 404)
        con_clave = Asiento.objects.filter(clave=clave).first()
        if con_clave is not None and con_clave.reversa_de_id == asiento.pk:
            expediente = Contabilizacion.objects.filter(asiento_id=asiento.pk).first()
            return asiento, con_clave, expediente, True
        if con_clave is not None:
            raise api.ErrorApi('clave_usada', diario.TEXTOS['clave_usada'], 409, asiento=diario.referencia(con_clave))
        _exigir_reversable(asiento)
        expediente = Contabilizacion.objects.select_for_update(of=('self',)).filter(asiento_id=asiento.pk).first()
        errores.comprobar()
        autor = inicio_contable.autor(request)
        reverso, repetido = diario.reversar(asiento.pk, fecha=fecha, motivo=motivo, autor=autor, clave=clave)
        if repetido:   # con el candado no ocurre (la clave ya se miró arriba); si ocurre, nada más que escribir
            return Asiento.objects.get(pk=asiento.pk), reverso, expediente, True
        if expediente is not None and expediente.estado == CONFIRMADO:
            expediente.estado = ANULADO
            expediente.version += 1
            expediente.save(update_fields=['estado', 'version'])
        audit(request, 'asiento_reversado', company=request.company,
              asiento={'id': asiento.pk, 'numero': asiento.numero_completo}, tipo=asiento.tipo,
              reverso={'id': reverso.pk, 'numero': reverso.numero_completo, 'fecha': reverso.fecha.isoformat()},
              expediente=expediente.pk if expediente is not None else None, motivo=motivo)
    return Asiento.objects.get(pk=asiento.pk), reverso, expediente, repetido


def respuesta_de_reverso(request, asiento, reverso, expediente, repetido):
    """`{"reverso": {id, numero, fecha, tipo, reversa_de}, "asiento": {id, numero, estado, reversado_por}, "expediente":
    {…} | null, "repetido"}`."""
    return {
        'reverso': {**diario.referencia(reverso), 'fecha': reverso.fecha.isoformat(), 'tipo': reverso.tipo,
                    'reversa_de': diario.referencia(asiento)},
        'asiento': {**diario.referencia(asiento), 'estado': 'reversado', 'reversado_por': diario.referencia(reverso)},
        'expediente': bandeja.uno(request, expediente) if expediente is not None else None,
        'repetido': repetido,
    }
