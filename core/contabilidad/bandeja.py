"""Bandeja de asientos (bloque 3, Parte D, en lo mínimo del recorrido contable; paquete P6): los expedientes de
contabilización (`Contabilizacion`) con la forma de V9 C4 ampliada por la Parte D. Solo lee: lo que escribe está en
asientos_manuales.py.

- `listar(request, consulta)` → lo que responde GET /contabilidad/api/asientos/: los expedientes del mes (sin `mes`, el mes
  en curso; `mes=todos`, todos), con filtros, un resumen y la paginación;
- `detalle(request, pk)` → GET /contabilidad/api/asientos/<id>/: un expediente con su `hecho` y su `historial`;
- `uno(request, expediente)` → la forma de un expediente en las respuestas de alta, edición, descarte, confirmación y
  reverso.

Los id son de **expediente**, nunca de asiento (el asiento vigente o el último va en `asiento`). La bandeja lista todos los
expedientes que existan: los asientos manuales (`origen: "manual"`) y los de los cobros y pagos de la cartera inicial
(`origen: "aplicacion_auxiliar"`, que crea la Parte D del bloque 2): estos últimos se contabilizan en su flujo, así que
aquí llevan todas sus capacidades en falso, `sin_respaldo: null` (su marca la da la cartera) y su `documento.recurso`
hacia la cartera. Lo que es del motor de reglas, que todavía no existe, va en `null` o en falso: `regla`,
`resumen.sin_expediente`, `resumen.sin_procesar`, `resumen.no_contabilizables`, `motor`, `capacidades.procesar`. `null` es
«no se calcula todavía», nunca cero.

Consultas por página constantes: los expedientes con su asiento y su reverso (una), el total (una), el resumen (cuatro
agregadas), las cuentas de las líneas de la página (una), los auxiliares de los cobros de la página (una) y las
capacidades del rol (las de capacidades.py)."""
import calendar
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q
from django.db.models.functions import ExtractMonth, ExtractYear
from django.utils import timezone

from core.contabilidad import api, paginacion, respaldo_exigido
from core.contabilidad import capacidades as cap
from core.contabilidad.diario import importe, referencia
from core.contabilidad.modelos_libro import CONFIRMADO, ESTADOS_EXPEDIENTE
from core.contabilidad.models import AUXILIARES_CUENTA, AplicacionAuxiliar, Asiento, Contabilizacion, Cuenta

FUNCION = 'asientos_manuales'
MANUAL = respaldo_exigido.MANUAL
APLICACION = 'aplicacion_auxiliar'
BORRADOR, DESCARTADO, ANULADO = 'borrador', 'descartado', 'anulado'
ESTADOS = tuple(estado for estado, _ in ESTADOS_EXPEDIENTE)
TODOS = 'todos'
MES = re.compile(r'[0-9]{4}-[0-9]{2}')
CERO = Decimal('0')
API_CARTERA = '/contabilidad/api/apertura/cartera/'

TEXTOS = {
    'mes': 'Escribe el mes como AAAA-MM (o «todos»).',
    'estado': 'Estado no reconocido.',
    'texto': 'Admite hasta {maximo} caracteres.',
    'id': 'Escribe un número entero.',
    'sin_respaldo': 'Indica 1 (solo los que no tienen respaldo) o 0 (solo los que sí).',
    'no_existe': 'El asiento no existe o es de otra empresa.',
    # H7: `{auxiliar}` es la etiqueta del detalle (models.AUXILIARES_CUENTA: Bancos, Clientes, Activos…), no su código.
    'cuenta_con_detalle': 'La cuenta {codigo} {nombre} lleva detalle ({auxiliar}): este asiento cambia su saldo en el libro, '
                          'pero no el de su detalle.',
    'cuenta_con_detalle_cartera': 'La cuenta {codigo} {nombre} lleva detalle ({auxiliar}): este asiento cambia su saldo en el '
                                  'libro, pero no el de su detalle. El cobro o el pago de un saldo inicial se registra en '
                                  'Cartera inicial.',
    'cuenta_con_detalle_inventario': 'La cuenta {codigo} {nombre} lleva detalle ({auxiliar}): este asiento cambia su saldo en '
                                     'el libro, pero no el kardex: las cantidades y el costo de los productos no cambian.',
}
ETIQUETAS_AUXILIAR = dict(AUXILIARES_CUENTA)
# El texto del aviso H7 según el detalle de la cuenta: la cartera inicial solo es de clientes y proveedores.
AVISO_POR_AUXILIAR = {'cliente': 'cuenta_con_detalle_cartera', 'proveedor': 'cuenta_con_detalle_cartera',
                      'inventario': 'cuenta_con_detalle_inventario'}
# Los expedientes cuyas excepciones siguen pendientes (`resumen.por_excepcion` y el filtro `codigo`): un descartado conserva
# la suya, pero ya no está pendiente.
CON_EXCEPCION_PENDIENTE = (BORRADOR, 'con_excepcion')
# Capacidades de un expediente (las de la Parte D; `reversar` es aditivo: el reverso de su asiento desde el diario).
CAPACIDADES = ('resolver', 'confirmar', 'reprocesar', 'sin_efecto', 'editar_lineas', 'recontabilizar', 'descartar', 'reversar')


# ---------------------------------------------------------------- piezas de la forma

def acciones_de(request):
    """Lo que el rol puede hacer con los asientos manuales ahora (`{ver, registrar, confirmar, reversar}`), ya con licencia
    (plan vencido: solo ver), permiso y datos por completar. Una vez por respuesta."""
    acciones = cap.acciones(request, FUNCION)
    return {accion: bool(acciones.get(accion)) for accion in ('ver', 'registrar', 'confirmar', 'reversar')}


def _decimal(valor):
    try:
        return Decimal(str(valor)) if valor not in (None, '') else CERO
    except (InvalidOperation, ValueError):
        return CERO


def _ref_asiento(asiento):
    return None if asiento is None else {**referencia(asiento), 'fecha': asiento.fecha.isoformat()}


def _cuentas_de(expedientes):
    """`{id: {id, codigo, nombre, auxiliar}}` de las cuentas de las líneas (y de tesorería) de los expedientes: una
    consulta. `objects` solo ve las de la empresa activa."""
    ids = set()
    for expediente in expedientes:
        for linea in expediente.propuesta or []:
            if isinstance(linea, dict) and isinstance(linea.get('cuenta_id'), int):
                ids.add(linea['cuenta_id'])
        if expediente.tesoreria_cuenta_id:
            ids.add(expediente.tesoreria_cuenta_id)
    if not ids:
        return {}
    return {c['id']: c for c in Cuenta.objects.filter(pk__in=ids).values('id', 'codigo', 'nombre', 'auxiliar')}


def auxiliares_de(expedientes):
    """`{aplicacion_id: auxiliar_id}` de los expedientes de cobros y pagos de la cartera inicial: una consulta."""
    ids = [e.origen_id for e in expedientes if e.origen_tipo == APLICACION and e.origen_id is not None]
    if not ids:
        return {}
    return dict(AplicacionAuxiliar.objects.filter(pk__in=ids).values_list('pk', 'auxiliar_id'))


def _cuenta(cuentas, cuenta_id):
    cuenta = cuentas.get(cuenta_id)
    return None if cuenta is None else {'id': cuenta['id'], 'codigo': cuenta['codigo'], 'nombre': cuenta['nombre']}


def _lineas(expediente, cuentas):
    """Las líneas de la propuesta del expediente con la forma de la Parte D (más `tercero`)."""
    lineas = []
    for n, linea in enumerate(expediente.propuesta or [], 1):
        if not isinstance(linea, dict):
            continue
        lineas.append({
            'linea': linea.get('linea') or n, 'cuenta': _cuenta(cuentas, linea.get('cuenta_id')),
            'concepto': linea.get('concepto') or '', 'debe': importe(_decimal(linea.get('debe'))),
            'haber': importe(_decimal(linea.get('haber'))), 'tercero': linea.get('tercero') or None,
            'selector': linea.get('selector') or '', 'dimension': linea.get('dimension') or '', 'clave': linea.get('clave') or '',
            'concepto_tributario': linea.get('concepto_tributario') or ''})
    return lineas


def totales(lineas):
    """`{debe, haber, cuadra}`: cuadra si hay al menos dos líneas, todas con cuenta, y el debe iguala al haber (mayor que
    cero). «Cuadra» no es «contabilizado»: eso lo dice `estado`."""
    debe = sum((_decimal(linea['debe']) for linea in lineas), CERO)
    haber = sum((_decimal(linea['haber']) for linea in lineas), CERO)
    cuadra = len(lineas) >= 2 and all(linea['cuenta'] is not None for linea in lineas) and debe == haber and debe > 0
    return {'debe': importe(debe), 'haber': importe(haber), 'cuadra': cuadra}


def _excepciones(expediente):
    salida = []
    for excepcion in expediente.excepciones or []:
        if isinstance(excepcion, dict):
            salida.append({'codigo': excepcion.get('codigo'), 'texto': excepcion.get('texto'), 'linea': excepcion.get('linea'),
                           'nivel': excepcion.get('nivel') or 'bloquea', 'detalle': excepcion.get('detalle') or {}})
    return salida


def bloqueantes(expediente):
    """Las excepciones que impiden confirmar el expediente (nivel `bloquea`)."""
    return [e for e in _excepciones(expediente) if e['nivel'] == 'bloquea']


def avisos_de_lineas(cuentas_ids, cuentas):
    """H7 de critico.md: un aviso `cuenta_con_detalle` por cada cuenta de las líneas que declara auxiliar (clientes,
    proveedores, bancos, inventario…): el asiento manual mueve el libro y no los auxiliares. No impide guardar ni
    confirmar. El texto nombra el detalle por su etiqueta y solo remite a Cartera inicial en clientes y proveedores; en
    inventario dice que el kardex no cambia."""
    avisos, vistas = [], set()
    for cuenta_id in cuentas_ids:
        cuenta = cuentas.get(cuenta_id)
        if cuenta is None or not cuenta['auxiliar'] or cuenta_id in vistas:
            continue
        vistas.add(cuenta_id)
        texto = TEXTOS[AVISO_POR_AUXILIAR.get(cuenta['auxiliar'], 'cuenta_con_detalle')]
        avisos.append({'codigo': 'cuenta_con_detalle', 'cuenta_id': cuenta_id,
                       'texto': texto.format(codigo=cuenta['codigo'], nombre=cuenta['nombre'],
                                             auxiliar=ETIQUETAS_AUXILIAR.get(cuenta['auxiliar'], cuenta['auxiliar']))})
    return avisos


def documento_de(expediente, auxiliares):
    if expediente.origen_tipo == MANUAL:
        return None
    documento = {'tipo': expediente.origen_tipo, 'id': expediente.origen_id, 'numero': expediente.origen_numero or None,
                 'url': None}
    if expediente.origen_tipo == APLICACION:
        auxiliar_id = auxiliares.get(expediente.origen_id)
        documento['recurso'] = {'tipo': 'auxiliar_apertura', 'id': auxiliar_id,
                                'api': f'{API_CARTERA}{auxiliar_id}/' if auxiliar_id is not None else API_CARTERA}
    return documento


def capacidades_de(expediente, acciones):
    """Lo que el rol puede hacer con este expediente. Solo los manuales se editan, se descartan, se confirman o se
    reversan desde aquí; los de la cartera inicial, en su flujo (todas en falso)."""
    capacidades = dict.fromkeys(CAPACIDADES, False)
    if expediente.origen_tipo != MANUAL:
        return capacidades
    if expediente.estado == BORRADOR:
        capacidades['editar_lineas'] = capacidades['descartar'] = acciones['registrar']
        capacidades['confirmar'] = acciones['confirmar'] and not bloqueantes(expediente)
    elif expediente.estado == CONFIRMADO and expediente.asiento is not None:
        capacidades['reversar'] = acciones['reversar'] and expediente.asiento.reversado_por_id is None
    return capacidades


def dict_expediente(expediente, cuentas, acciones, auxiliares=None):
    """Un expediente con la forma de la bandeja. Aditivos respecto de la Parte D: `concepto`, `motivo`, `referencia`,
    `sin_respaldo` (P14), `lineas[].tercero`, `reverso`, `avisos`, `capacidades.reversar`, `creado_por`, `creado_en`,
    `confirmado_por`, `confirmado_en` y `descarte`."""
    lineas = _lineas(expediente, cuentas)
    hecho = expediente.hecho if isinstance(expediente.hecho, dict) else {}
    manual = expediente.origen_tipo == MANUAL
    asiento = expediente.asiento if expediente.asiento_id else None
    reverso = asiento.reversado_por if asiento is not None and asiento.reversado_por_id else None
    return {
        'id': expediente.pk, 'version': expediente.version,
        'fecha': expediente.fecha_contable.isoformat() if expediente.fecha_contable else None,
        'origen': expediente.origen_tipo, 'evento': expediente.evento,
        'concepto': hecho.get('concepto') or '', 'motivo': expediente.motivo,
        'referencia': (hecho.get('referencia') or '') if manual else None,
        'sin_respaldo': respaldo_exigido.expediente_sin_respaldo(expediente),
        'documento': documento_de(expediente, auxiliares or {}), 'tercero': expediente.tercero_nombre,
        'importe': importe(expediente.importe), 'estado': expediente.estado,
        'lineas': lineas, 'totales': totales(lineas), 'excepciones': _excepciones(expediente), 'regla': None,
        'asiento': _ref_asiento(asiento), 'reverso': _ref_asiento(reverso),
        'divergente': expediente.divergente, 'anulacion_pendiente': expediente.anulacion_pendiente,
        'capacidades': capacidades_de(expediente, acciones),
        'avisos': avisos_de_lineas([linea['cuenta']['id'] for linea in lineas if linea['cuenta']], cuentas) if manual else [],
        'creado_por': expediente.creado_por_nombre, 'creado_en': expediente.creado_en.isoformat(),
        'confirmado_por': expediente.confirmado_por_nombre or None,
        'confirmado_en': expediente.confirmado_en.isoformat() if expediente.confirmado_en else None,
        'descarte': hecho.get('descarte') if expediente.estado == DESCARTADO else None,
    }


def _expedientes():
    return Contabilizacion.objects.select_related('asiento', 'asiento__reversado_por')


def obtener(pk):
    """El expediente de la empresa activa con su asiento y su reverso (404 `no_existe` si no es de la empresa)."""
    expediente = _expedientes().filter(pk=pk).first()
    if expediente is None:
        raise api.ErrorApi('no_existe', TEXTOS['no_existe'], 404)
    return expediente


def uno(request, expediente, acciones=None):
    """La forma de un expediente para una respuesta (relee su asiento y su reverso: dos consultas más las cuentas)."""
    expediente = obtener(expediente.pk)
    return dict_expediente(expediente, _cuentas_de([expediente]), acciones or acciones_de(request),
                           auxiliares_de([expediente]))


# ---------------------------------------------------------------- GET asientos/<id>/

def _historial(expediente):
    """Los asientos del expediente, con sus reversos, por número: el suyo (y su reverso) o, si nació de un hecho con id,
    los de ese hecho."""
    if expediente.origen_id is not None:
        asientos = Asiento.objects.filter(origen_tipo=expediente.origen_tipo, origen_id=expediente.origen_id,
                                          evento=expediente.evento)
    elif expediente.asiento_id:
        asientos = Asiento.objects.filter(Q(pk=expediente.asiento_id) | Q(reversa_de_id=expediente.asiento_id))
    else:
        return []
    salida = []
    for asiento in asientos.order_by('anio', 'numero'):
        estado = 'reverso' if asiento.tipo == 'reverso' else 'reversado' if asiento.reversado_por_id else 'vigente'
        salida.append({**referencia(asiento), 'fecha': asiento.fecha.isoformat(), 'tipo': asiento.tipo, 'estado': estado,
                       'concepto': asiento.concepto, 'motivo': asiento.motivo,
                       'reversa_de': asiento.reversa_de_id, 'creado_por': asiento.creado_por_nombre,
                       'creado_en': asiento.creado_en.isoformat()})
    return salida


def detalle(request, pk):
    """`{"asiento": {…expediente…, "hecho", "huella_origen", "tesoreria_cuenta", "historial"}}`."""
    expediente = obtener(pk)
    cuentas = _cuentas_de([expediente])
    datos = dict_expediente(expediente, cuentas, acciones_de(request), auxiliares_de([expediente]))
    datos.update(hecho=expediente.hecho if isinstance(expediente.hecho, dict) else {},
                 huella_origen=expediente.huella_origen or None,
                 tesoreria_cuenta=_cuenta(cuentas, expediente.tesoreria_cuenta_id),
                 historial=_historial(expediente))
    return {'asiento': datos}


# ---------------------------------------------------------------- GET asientos/

def _mes(consulta, errores):
    """`(etiqueta, desde, hasta)` del mes pedido: sin `mes`, el mes en curso; `todos` = sin filtro de mes."""
    texto = (consulta.get('mes') or '').strip()
    if texto == TODOS:
        return TODOS, None, None
    if not texto:
        hoy = timezone.localdate()
        anio, mes = hoy.year, hoy.month
    elif MES.fullmatch(texto) and 2000 <= int(texto[:4]) <= 2100 and 1 <= int(texto[5:]) <= 12:
        anio, mes = int(texto[:4]), int(texto[5:])
    else:
        errores.agregar('mes', TEXTOS['mes'])
        hoy = timezone.localdate()
        anio, mes = hoy.year, hoy.month
    return f'{anio:04d}-{mes:02d}', date(anio, mes, 1), date(anio, mes, calendar.monthrange(anio, mes)[1])


def _texto(consulta, campo, maximo, errores):
    texto = (consulta.get(campo) or '').strip()
    if len(texto) > maximo:
        errores.agregar(campo, TEXTOS['texto'].format(maximo=maximo))
    return texto


def _con_excepcion(consulta):
    """Los expedientes con una excepción pendiente: en borrador o `con_excepcion` (un descartado conserva su
    `codigo_excepcion`, pero ya no está pendiente). Lo usan el filtro `codigo` y `resumen.por_excepcion`."""
    return consulta.filter(estado__in=CON_EXCEPCION_PENDIENTE).exclude(codigo_excepcion='')


def _sin_respaldo(consulta):
    """Los manuales sin respaldo que cuentan: no los descartados, que nunca llegaron al libro. Lo usan el filtro
    `sin_respaldo=1` y `resumen.sin_respaldo`."""
    return consulta.filter(respaldo_exigido.SIN_RESPALDO_MANUAL).exclude(estado=DESCARTADO)


def _filtros(consulta):
    """`(etiqueta del mes, consulta del mes, consulta filtrada, pagina, por_pagina)` o el 400 con todos los errores.
    `codigo` y `sin_respaldo` siguen la regla de su contador del resumen: ni los descartados ni lo que ya no está
    pendiente; `sin_respaldo=0`, los manuales con referencia que no se descartaron."""
    errores = api.Errores()
    etiqueta, desde, hasta = _mes(consulta, errores)
    del_mes = _expedientes()
    if desde is not None:
        del_mes = del_mes.filter(fecha_contable__gte=desde, fecha_contable__lte=hasta)
    filtrados = del_mes
    estado = (consulta.get('estado') or '').strip()
    if estado:
        if estado not in ESTADOS:
            errores.agregar('estado', TEXTOS['estado'])
        filtrados = filtrados.filter(estado=estado)
    for campo, columna, maximo in (('evento', 'evento', 30), ('origen_tipo', 'origen_tipo', 30)):
        valor = _texto(consulta, campo, maximo, errores)
        if valor:
            filtrados = filtrados.filter(**{columna: valor})
    # Los dos filtros que tienen contador en el resumen cuentan lo mismo que él (_con_excepcion, _sin_respaldo).
    codigo = _texto(consulta, 'codigo', 40, errores)
    if codigo:
        filtrados = _con_excepcion(filtrados).filter(codigo_excepcion=codigo)
    texto = (consulta.get('origen_id') or '').strip()
    if texto:
        if texto.isascii() and texto.isdigit() and len(texto) <= 18:
            filtrados = filtrados.filter(origen_id=int(texto))
        else:
            errores.agregar('origen_id', TEXTOS['id'])
    marca = (consulta.get('sin_respaldo') or '').strip().lower()
    if marca in ('1', 'true'):
        filtrados = _sin_respaldo(filtrados)
    elif marca in ('0', 'false'):
        filtrados = (filtrados.filter(origen_tipo=MANUAL).exclude(estado=DESCARTADO)
                     .exclude(respaldo_exigido.SIN_RESPALDO_MANUAL))
    elif marca:
        errores.agregar('sin_respaldo', TEXTOS['sin_respaldo'])
    pagina, por_pagina = paginacion.pedida(consulta, errores)
    errores.comprobar()
    return etiqueta, del_mes, filtrados, pagina, por_pagina


def _resumen(del_mes):
    """Cuatro consultas agregadas: por estado y por excepción (del mes), los manuales sin respaldo del mes (sin los
    descartados) y los borradores pendientes de confirmar de **todos** los meses, por mes (lo que la bandeja tiene
    pendiente aunque el mes mirado sea otro)."""
    por_estado = dict.fromkeys(ESTADOS, 0)
    por_estado.update(dict(del_mes.order_by().values('estado').annotate(n=Count('id')).values_list('estado', 'n')))
    por_excepcion = [{'codigo': f['codigo_excepcion'], 'evento': f['evento'], 'cantidad': f['n']}
                     for f in _con_excepcion(del_mes)
                     .order_by().values('codigo_excepcion', 'evento').annotate(n=Count('id'))
                     .order_by('codigo_excepcion', 'evento')]
    sin_respaldo = _sin_respaldo(del_mes).count()
    pendientes = [{'mes': f'{f["a"]:04d}-{f["m"]:02d}', 'cantidad': f['n']}
                  for f in Contabilizacion.objects.filter(estado=BORRADOR, fecha_contable__isnull=False).order_by()
                  .annotate(a=ExtractYear('fecha_contable'), m=ExtractMonth('fecha_contable')).values('a', 'm')
                  .annotate(n=Count('id')).order_by('a', 'm')]
    return {'por_estado': por_estado, 'por_excepcion': por_excepcion, 'sin_respaldo': sin_respaldo, 'pendientes': pendientes,
            'sin_expediente': None, 'sin_procesar': None,
            'no_contabilizables': {'pruebas_o_sin_autorizar': None, 'calculado_en': None}}


def listar(request, consulta):
    """GET /contabilidad/api/asientos/?mes=&estado=&evento=&codigo=&origen_tipo=&origen_id=&sin_respaldo=&pagina=&por_pagina=
    → `{"mes", "asientos": [expedientes], "resumen", "motor": null, "capacidades", "paginacion"}`, por fecha contable e
    id."""
    etiqueta, del_mes, filtrados, pagina, por_pagina = _filtros(consulta)
    total = filtrados.count()
    pagina_ = list(filtrados.order_by('fecha_contable', 'id')[paginacion.tramo(pagina, por_pagina)])
    acciones = acciones_de(request)
    cuentas, auxiliares = _cuentas_de(pagina_), auxiliares_de(pagina_)
    return {
        'mes': etiqueta,
        'asientos': [dict_expediente(e, cuentas, acciones, auxiliares) for e in pagina_],
        'resumen': _resumen(del_mes),
        'motor': None,
        'capacidades': {'registrar': acciones['registrar'], 'confirmar': acciones['confirmar'],
                        'reversar': acciones['reversar'], 'procesar': False},
        'paginacion': paginacion.datos(pagina, por_pagina, total),
    }
