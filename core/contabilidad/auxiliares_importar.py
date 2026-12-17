"""Importación del detalle (auxiliares) de una línea de la apertura, con vista previa (bloque 2, Parte C): el archivo de la
cartera de clientes o de proveedores, o del inventario, que explica el saldo de una línea. Nada se escribe en los auxiliares
hasta aplicarlo.

- `subir` (`POST apertura/<id>/importar/` con `tipo=auxiliares` y `linea_id`; apertura_importar.subir lo llama): lee el CSV o
  el XLSX con el lector común (lectura_tabular.leer, con los topes de la importación de auxiliares: `auxiliares.MAX_BYTES`
  y `auxiliares.MAX_FILAS`), lo guarda en la carpeta privada de la empresa con su huella y deja el lote
  `ImportacionApertura(tipo='auxiliares')` con su línea, su naturaleza, los encabezados, las filas leídas y las columnas
  elegidas por su encabezado. En borrador y en la apertura confirmada (donde se agrega detalle); no en revisión;
- `dict_lote` (la respuesta de subir y de `GET apertura/importar/<lote>/`): la vista previa de cada fila contra la apertura y
  el catálogo de ese momento: `valida`, `error` (con los textos de cada campo; si la línea ya no admite el detalle del
  lote, ese texto en cada fila y en `errores_generales`) u `omitida`. Un lote aplicado no se recalcula: trae lo que se
  aplicó;
- aplicar es `POST apertura/<id>/auxiliares/` con `lote_id` (auxiliares.agregar): las filas pasan por las mismas reglas que
  una lista enviada, con sus errores en `filas.<n>.<campo>` (la fila de encabezados es la 1); con cualquier error no se
  escribe nada. `columnas` y `decisiones` (`[{fila, omitir: true, motivo}]`, para dejar fuera, por ejemplo, la fila del
  total) pueden venir en el envío; si no, valen las del lote. Aplicado, el lote queda `aplicado` con quien lo aplicó.

Columnas (por su encabezado, sin tildes ni mayúsculas; una columna sirve para un solo dato):

- cartera (cuentas que declaran `cliente` o `proveedor`): identificación, nombre, tipo de identificación, tipo y número de
  documento, fecha, vencimiento, saldo, total y clave de acceso. Obligatorias: identificación, nombre y saldo;
- inventario: código de producto, almacén, cantidad y costo unitario (el saldo es cantidad × costo). Obligatorias: código,
  cantidad y costo. El código se busca en el catálogo de la empresa (uno solo con ese código).

Bancos, activos y saldos tributarios no se importan: son pocos y se escriben uno por uno. Un archivo que no se acepta
responde 400 con el error en `error` y en `errores.archivo` (lectura_tabular.error_de_archivo), y no se guarda nada."""
import hashlib

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction

from core.contabilidad import api
from core.contabilidad import apertura as servicio
from core.contabilidad import auxiliares, inicio_contable, lectura_tabular
from core.contabilidad.modelos_apertura import CONFIRMADA, EN_PREPARACION
from core.contabilidad.models import ImportacionApertura, LineaApertura
from core.importacion.reporte_sri import normalizar_encabezado
from core.tenancy.models import audit

AUXILIARES, APLICADO = 'auxiliares', 'aplicado'
IMPORTABLES = ('cliente', 'proveedor', 'inventario')
GRUPO = {'cliente': 'cartera', 'proveedor': 'cartera', 'inventario': 'inventario'}
COLUMNAS = {
    'cartera': ('identificacion', 'nombre', 'tipo_identificacion', 'documento_tipo', 'numero', 'fecha', 'vencimiento', 'saldo',
                'total', 'clave_acceso'),
    'inventario': ('codigo', 'almacen', 'cantidad', 'costo'),
}
OBLIGATORIAS = {'cartera': ('identificacion', 'nombre', 'saldo'), 'inventario': ('codigo', 'cantidad', 'costo')}
NOMBRES = {'identificacion': 'la identificación', 'nombre': 'el nombre', 'saldo': 'el saldo', 'codigo': 'el código del producto',
           'cantidad': 'la cantidad', 'costo': 'el costo unitario'}
# Por orden de preferencia (normalizar_encabezado: sin tildes, en mayúsculas, con guiones bajos).
SINONIMOS = {
    'identificacion': ('IDENTIFICACION', 'RUC_CEDULA', 'RUC_O_CEDULA', 'CEDULA_RUC', 'CI_RUC', 'RUC', 'CEDULA', 'DNI',
                       'NUMERO_IDENTIFICACION', 'ID'),
    'nombre': ('NOMBRE', 'RAZON_SOCIAL', 'NOMBRES', 'CLIENTE', 'PROVEEDOR', 'TERCERO', 'NOMBRE_CLIENTE', 'NOMBRE_PROVEEDOR'),
    'tipo_identificacion': ('TIPO_IDENTIFICACION', 'TIPO_DE_IDENTIFICACION', 'TIPO_ID'),
    'documento_tipo': ('TIPO_DOCUMENTO', 'TIPO_DE_DOCUMENTO', 'TIPO_COMPROBANTE', 'COD_DOC', 'TIPO'),
    'numero': ('NUMERO', 'NUMERO_DOCUMENTO', 'NUMERO_DE_DOCUMENTO', 'NUMERO_FACTURA', 'DOCUMENTO', 'FACTURA', 'COMPROBANTE',
               'NO_DOCUMENTO', 'N_DOCUMENTO'),
    'fecha': ('FECHA', 'FECHA_EMISION', 'FECHA_DE_EMISION', 'EMISION', 'FECHA_DOCUMENTO'),
    'vencimiento': ('VENCIMIENTO', 'FECHA_VENCIMIENTO', 'FECHA_DE_VENCIMIENTO', 'VENCE'),
    'saldo': ('SALDO', 'SALDO_PENDIENTE', 'SALDO_AL_CORTE', 'PENDIENTE', 'POR_COBRAR', 'POR_PAGAR', 'VALOR', 'IMPORTE'),
    'total': ('TOTAL', 'TOTAL_DOCUMENTO', 'VALOR_TOTAL', 'MONTO'),
    'clave_acceso': ('CLAVE_ACCESO', 'CLAVE_DE_ACCESO', 'AUTORIZACION', 'NUMERO_AUTORIZACION'),
    'codigo': ('CODIGO', 'CODIGO_PRODUCTO', 'COD_PRODUCTO', 'PRODUCTO', 'SKU', 'COD'),
    'almacen': ('ALMACEN', 'BODEGA', 'UBICACION'),
    'cantidad': ('CANTIDAD', 'UNIDADES', 'EXISTENCIA', 'EXISTENCIAS', 'STOCK'),
    'costo': ('COSTO_UNITARIO', 'COSTO', 'COSTO_PROMEDIO', 'COSTO_UNIT', 'PRECIO_COSTO'),
}
# Columnas donde una celda que la hoja convirtió (en fecha, o un número de más de 15 cifras) ya no dice lo escrito.
NO_ALTERABLES = ('identificacion', 'numero', 'saldo', 'total', 'clave_acceso', 'codigo', 'cantidad', 'costo')
TIPOS_ESCRITOS = {'RUC': '04', 'CEDULA': '05', 'PASAPORTE': '06', 'CONSUMIDOR_FINAL': '07', 'EXTERIOR': '08',
                  'IDENTIFICACION_DEL_EXTERIOR': '08'}
MUESTRA, VALIDAS_MUESTRA = 5, 20

TEXTOS_LECTOR = {
    'archivo_grande': f'El archivo pesa más de {auxiliares.MAX_BYTES // auxiliares.MB} MB: divide el detalle en varios '
                      'archivos y súbelos uno tras otro.',
    'descomprimido': 'El XLSX ocupa demasiado al abrirlo: copia el detalle a un libro nuevo y sube ese.',
    'demasiadas_celdas': 'El archivo tiene demasiadas celdas fuera de la tabla del detalle: copia solo la tabla a un archivo '
                         'nuevo y sube ese.',
    'demasiadas_filas': f'El archivo tiene más de {auxiliares.MAX_FILAS:,} filas: divide el detalle en varios archivos y '
                        'súbelos uno tras otro.'.replace(',', ' '),
    'demasiadas_columnas': 'El archivo tiene demasiadas columnas: deja solo las del detalle (identificación, nombre, número, '
                           'fecha, vencimiento, saldo…).',
    'demasiado_texto': 'El archivo trae demasiado texto para una tabla de detalle: deja solo sus columnas y súbelo de nuevo.',
    'sin_filas': 'El archivo solo tiene la fila de encabezados: no trae ningún documento ni producto.',
}
TEXTOS = {
    'archivo': 'Elige el archivo del detalle (CSV o XLSX).',
    'linea_id': 'Elige la línea de la apertura cuyo detalle se importa.',
    'linea_no_existe': 'La línea no es de esta apertura o fue retirada.',
    'no_importable': 'El detalle de {nombre} se escribe uno por uno: la importación por archivo es para clientes, '
                     'proveedores e inventario.',
    'sin_detalle': 'La cuenta {codigo} no declara auxiliar: declárala en el plan de cuentas antes de importar su detalle.',
    'clave_usada': 'Esta clave ya se usó para subir otro archivo: vuelve a cargar la página e inténtalo de nuevo.',
    'lote': 'El lote no existe o es de otra apertura.',
    'otra_linea': 'El lote es del detalle de otra línea.',
    'lote_aplicado': 'El lote ya se aplicó: sube el archivo otra vez para volver a importarlo.',
    'columnas': 'Envía las columnas como un objeto {dato: encabezado}.',
    'columna': 'Esa columna no está en el archivo.',
    'columna_repetida': 'Esa columna ya está elegida para otro dato.',
    'columna_desconocida': 'Ese dato no se importa en este detalle.',
    'faltan': 'Elige qué columna trae {datos}.',
    'decisiones': 'Envía las decisiones como una lista de {fila, omitir, motivo}.',
    'decision': 'Cada decisión es un objeto con su fila.',
    'fila': 'Esa fila no está en el archivo.',
    'fila_repetida': 'Ya hay otra decisión para la fila {fila}.',
    'omitir': 'Indica si se omite la fila: verdadero o falso.',
    'motivo_omitir': 'Escribe por qué se omite la fila (por ejemplo, «fila del total»).',
    'sobran': 'La fila tiene más celdas que columnas el encabezado: revisa si un texto con el separador va sin comillas.',
    'alterada': 'La hoja de cálculo cambió este dato (lo guardó como fecha o redondeó sus cifras): escríbelo como texto.',
    'codigo_no_existe': 'No hay ningún producto con el código {codigo} en el catálogo.',
    'codigo_repetido': 'Hay {n} productos con el código {codigo}: deja uno solo con ese código.',
}


# ---------------------------------------------------------------- columnas

def grupo_de(naturaleza):
    return GRUPO.get(naturaleza)


def detectar(encabezados, grupo):
    """Qué columna trae cada dato del grupo, por su encabezado: `{dato: encabezado o None}`."""
    normales = [normalizar_encabezado(e) for e in encabezados]
    mapeo, usadas = {}, set()
    for campo in COLUMNAS[grupo]:
        mapeo[campo] = None
        for sinonimo in SINONIMOS[campo]:
            columna = next((i for i, normal in enumerate(normales) if normal == sinonimo and i not in usadas), None)
            if columna is not None:
                mapeo[campo] = encabezados[columna]
                usadas.add(columna)
                break
    return mapeo


def faltan_columnas(mapeo, grupo):
    faltan = [NOMBRES[campo] for campo in OBLIGATORIAS[grupo] if not mapeo.get(campo)]
    return [TEXTOS['faltan'].format(datos=', '.join(faltan))] if faltan else []


def _columnas(valor, lote, grupo, errores):
    if not isinstance(valor, dict):
        errores.agregar('columnas', TEXTOS['columnas'])
        return None
    mapeo = {campo: None for campo in COLUMNAS[grupo]}
    for campo, pedido in valor.items():
        if campo not in mapeo:
            errores.agregar(f'columnas.{campo}', TEXTOS['columna_desconocida'])
            continue
        if pedido in (None, ''):
            continue
        if not isinstance(pedido, str) or pedido not in lote.encabezados:
            errores.agregar(f'columnas.{campo}', TEXTOS['columna'])
        elif pedido in mapeo.values():
            errores.agregar(f'columnas.{campo}', TEXTOS['columna_repetida'])
        else:
            mapeo[campo] = pedido
    for texto in faltan_columnas(mapeo, grupo):
        errores.agregar('columnas', texto)
    return mapeo


def _decisiones(valor, lote, errores):
    """`{fila: {fila, omitir, motivo}}` de las decisiones enviadas (solo omitir, con su motivo), con sus errores."""
    if valor is None:
        return {}
    if not isinstance(valor, list):
        errores.agregar('decisiones', TEXTOS['decisiones'])
        return {}
    numeros = {fila['n'] for fila in lote.filas}
    decisiones = {}
    for i, enviada in enumerate(valor):
        prefijo = f'decisiones.{i}'
        if not isinstance(enviada, dict):
            errores.agregar(prefijo, TEXTOS['decision'])
            continue
        fila = servicio._entero(enviada.get('fila'))
        if fila is None or fila not in numeros:
            errores.agregar(f'{prefijo}.fila', TEXTOS['fila'])
            continue
        if fila in decisiones:
            errores.agregar(f'{prefijo}.fila', TEXTOS['fila_repetida'].format(fila=fila))
            continue
        omitir = servicio._booleano(enviada, 'omitir', errores, TEXTOS['omitir'], clave=f'{prefijo}.omitir')
        motivo = servicio._texto(enviada.get('motivo')) or ''
        if omitir and not motivo:
            errores.agregar(f'{prefijo}.motivo', TEXTOS['motivo_omitir'])
        elif len(motivo) > servicio.MOTIVO_MAX:
            errores.agregar(f'{prefijo}.motivo', servicio.TEXTOS['motivo_largo'])
        elif servicio.con_control(motivo):
            errores.agregar(f'{prefijo}.motivo', servicio.TEXTOS['caracteres_de_control'])
        decisiones[fila] = {'fila': fila, 'omitir': omitir, 'motivo': motivo}
    return decisiones


def _guardadas(lote):
    mapeo = lote.mapeo or {}
    grupo = grupo_de(lote.naturaleza)
    columnas = mapeo.get('columnas') or {campo: None for campo in COLUMNAS[grupo]}
    return columnas, {d['fila']: d for d in mapeo.get('decisiones') or []}


# ---------------------------------------------------------------- de las filas a los auxiliares

def _tipo_identificacion(texto):
    if not texto:
        return None
    if texto.isdigit() and len(texto) <= 2:
        return texto.zfill(2)
    return TIPOS_ESCRITOS.get(normalizar_encabezado(texto), texto)


def _tipo_documento(texto):
    if texto and texto.isdigit() and len(texto) == 1:
        return texto.zfill(2)
    return texto or None


def _items(lote, columnas, decisiones, errores):
    """`(items, omitidas, celdas)`: cada fila no omitida como un auxiliar con la forma de POST apertura/<id>/auxiliares/
    (`[(fila, "filas.<fila>", dict)]`, con la naturaleza del lote: si la línea declara ahora otro detalle, la fila no es
    suya y auxiliares.preparar la aparta), los números de las omitidas y lo que dice cada fila en las columnas elegidas
    (para mostrarlo). Los errores de forma de la fila van a `errores` con su fila. Una consulta: el catálogo por código."""
    from core.pos.models import Product
    grupo = grupo_de(lote.naturaleza)
    posicion = {campo: lote.encabezados.index(columnas[campo]) if columnas.get(campo) in lote.encabezados else None
                for campo in COLUMNAS[grupo]}
    productos = {}
    if grupo == 'inventario' and posicion['codigo'] is not None:
        codigos = {cruda['c'][posicion['codigo']].strip() for cruda in lote.filas} - {''}
        for pk, codigo in Product.objects.filter(code__in=sorted(codigos)).values_list('id', 'code'):
            productos.setdefault(codigo, []).append(pk)
    items, omitidas, celdas_ = [], [], {}
    for cruda in lote.filas:
        n, celdas, alteradas = cruda['n'], cruda['c'], set(cruda.get('f', ()))

        def celda(campo):
            return celdas[posicion[campo]].strip() if posicion[campo] is not None else ''
        celdas_[n] = {campo: celda(campo) for campo in COLUMNAS[grupo] if posicion[campo] is not None}
        decision = decisiones.get(n)
        if decision is not None and decision['omitir']:
            omitidas.append(n)
            continue
        prefijo = f'filas.{n}'
        if cruda.get('s'):
            errores.agregar(prefijo, TEXTOS['sobran'])
        for campo in NO_ALTERABLES:
            if posicion.get(campo) is not None and posicion[campo] in alteradas:
                errores.agregar(f'{prefijo}.{campo}', TEXTOS['alterada'])
        if grupo == 'cartera':
            item = {'linea_id': lote.linea_id, 'naturaleza': lote.naturaleza,
                    'tercero': {'identificacion': celda('identificacion'), 'nombre': celda('nombre'),
                                'tipo_identificacion': _tipo_identificacion(celda('tipo_identificacion'))},
                    'documento': {'tipo': _tipo_documento(celda('documento_tipo')), 'numero': celda('numero'),
                                  'fecha': celda('fecha'), 'vencimiento': celda('vencimiento'), 'total': celda('total'),
                                  'clave_acceso': celda('clave_acceso')},
                    'saldo_inicial': celda('saldo')}
        else:
            codigo = celda('codigo')
            encontrados = productos.get(codigo, [])
            if not codigo:
                errores.agregar(f'{prefijo}.codigo', auxiliares.TEXTOS['producto_id'])
                continue
            if len(encontrados) != 1:
                errores.agregar(f'{prefijo}.codigo', TEXTOS['codigo_repetido'].format(n=len(encontrados), codigo=codigo)
                                if encontrados else TEXTOS['codigo_no_existe'].format(codigo=codigo))
                continue
            item = {'linea_id': lote.linea_id, 'naturaleza': lote.naturaleza,
                    'inventario': {'producto_id': encontrados[0], 'almacen': celda('almacen'), 'cantidad': celda('cantidad'),
                                   'costo_unitario': celda('costo')}}
        items.append((n, prefijo, item))
    return items, omitidas, celdas_


def items_del_lote(lote, datos, errores):
    """Lo que `auxiliares.agregar` escribe desde el lote: `(items, decisiones guardables)`. Las columnas y las decisiones
    del envío (si no vienen, las del lote) se validan; sin columnas suficientes, el error en `columnas` y ningún item. Un
    lote ya aplicado → 409 `lote_aplicado`."""
    if lote.estado == APLICADO:
        raise api.ErrorApi('lote_aplicado', TEXTOS['lote_aplicado'], 409, lote={'id': lote.pk, 'estado': lote.estado})
    grupo = grupo_de(lote.naturaleza)
    guardadas, decisiones_guardadas = _guardadas(lote)
    columnas = _columnas(datos['columnas'], lote, grupo, errores) if datos.get('columnas') is not None else guardadas
    decisiones = _decisiones(datos['decisiones'], lote, errores) if 'decisiones' in datos else decisiones_guardadas
    if columnas is None or faltan_columnas(columnas, grupo):
        if columnas is not None and datos.get('columnas') is None:
            for texto in faltan_columnas(columnas, grupo):
                errores.agregar('columnas', texto)
        return [], {'columnas': columnas, 'decisiones': list(decisiones.values())}
    items, _, _ = _items(lote, columnas, decisiones, errores)
    return items, {'columnas': columnas, 'decisiones': [decisiones[f] for f in sorted(decisiones)]}


def aplicado(request, lote, mapeo, ahora, *, creados, anulados, modo, linea):
    """El lote, aplicado: con las columnas y las decisiones con que se aplicó, quién, cuándo y el resumen de lo que se
    escribió (`creados`: los AuxiliarApertura; `anulados`: cuántos anuló el reemplazo; `linea`: la conciliación de la línea
    después de aplicar). dict_lote devuelve ese resumen tal cual: las filas de un lote aplicado ya están en la apertura y
    compararlas otra vez con ella las daría todas por repetidas."""
    omitidas = [d['fila'] for d in mapeo.get('decisiones') or [] if d.get('omitir')]
    lote.estado, lote.mapeo = APLICADO, mapeo
    lote.resumen = {'filas': len(lote.filas), 'validas': len(creados), 'con_error': 0, 'omitidas': len(omitidas),
                    'saldo': auxiliares.texto_importe(sum((a.saldo_inicial for a in creados), auxiliares.CERO)),
                    'faltan_columnas': [], 'linea': linea, 'errores_generales': [], 'creados': len(creados),
                    'anulados': anulados, 'modo': modo}
    lote.aplicado_por_id, lote.aplicado_por_nombre = inicio_contable.autor(request)
    lote.aplicado_en = ahora
    lote.save(update_fields=['estado', 'mapeo', 'resumen', 'aplicado_por_id', 'aplicado_por_nombre', 'aplicado_en'])


# ---------------------------------------------------------------- vista previa

def _problema_de_la_linea(apertura, linea, naturaleza):
    """Por qué las filas del lote ya no valen para su línea, o None: la línea se retiró, o su cuenta dejó de declarar el
    auxiliar del lote (en preparación la cuenta puede cambiarlo: Parte A). Es el texto de cada fila y de
    `errores_generales`; al aplicar, auxiliares.agregar responde lo mismo como 400 en `linea_id` o 409
    `auxiliar_no_concilia`."""
    if linea is None:
        return auxiliares.TEXTOS['linea_no_existe']
    ahora = auxiliares.naturaleza_de(apertura, linea)
    if not ahora:
        return auxiliares.TEXTOS['sin_detalle'].format(codigo=linea.cuenta.codigo)
    if ahora != naturaleza:
        nombres = dict(auxiliares.NATURALEZAS)
        return auxiliares.TEXTOS['naturaleza'].format(nombre=nombres[naturaleza].lower(), detalle=nombres[ahora].lower())
    return None


def vista_previa(lote, columnas, decisiones):
    """`(filas, resumen)`: cada fila del lote contra la apertura y el catálogo de ahora, con las reglas de un alta (las de
    auxiliares.preparar), sin escribir nada. Mientras la apertura está en borrador, el detalle vigente de la misma línea no
    cuenta como repetido (`reemplazar` lo anularía); al aplicar con `agregar` sí cuenta. Si la línea ya no admite el
    detalle del lote (retirada, o su cuenta declara ahora otro auxiliar o ninguno), cada fila lleva ese texto y también
    `errores_generales`."""
    from core.contabilidad.models import AuxiliarApertura
    grupo = grupo_de(lote.naturaleza)
    apertura = servicio.obtener(lote.apertura_id)
    faltan = faltan_columnas(columnas, grupo)
    total_filas = len(lote.filas)
    if faltan:
        return [], {'filas': total_filas, 'validas': 0, 'con_error': 0, 'omitidas': 0, 'saldo': None,
                    'faltan_columnas': faltan, 'linea': None}
    errores = api.Errores()
    items, omitidas, celdas = _items(lote, columnas, decisiones, errores)
    problema = _problema_de_la_linea(apertura, auxiliares._lineas_de(apertura, [lote.linea_id]).get(lote.linea_id),
                                     lote.naturaleza)
    anulables = (list(AuxiliarApertura.objects.filter(linea_id=lote.linea_id, estado='vigente').values_list('id', flat=True))
                 if apertura.estado != CONFIRMADA and problema is None else [])
    if problema is None:
        pedidos, distintas = auxiliares.preparar(apertura, items, errores, anulables=anulables, importado=True)
    else:
        pedidos, distintas = [], []
        for _, prefijo, _item in items:
            errores.agregar(prefijo, problema)
    por_fila = {}
    for clave, textos in errores.items():
        partes = clave.split('.')
        fila = int(partes[1]) if len(partes) > 1 and partes[0] == 'filas' and partes[1].isdigit() else None
        por_fila.setdefault(fila, []).extend(textos)
    distinta = {posicion for posicion, _ in distintas}
    validas = {p.posicion: p for p in pedidos if p.posicion not in por_fila and p.posicion not in distinta}
    filas = []
    for cruda in lote.filas:
        n = cruda['n']
        if n in omitidas:
            estado = 'omitida'
        elif n in validas:
            estado = 'valida'
        else:
            estado = 'error'
        filas.append({'fila': n, 'estado': estado, 'errores': por_fila.get(n, []), 'datos': celdas.get(n, {}),
                      'saldo_inicial': auxiliares.texto_importe(validas[n].campos['saldo_inicial']) if n in validas else None})
    saldo = sum((p.campos['saldo_inicial'] for p in validas.values()), auxiliares.CERO)
    linea = next(iter(auxiliares.conciliacion(apertura, [lote.linea_id])), None)
    return filas, {'filas': total_filas, 'validas': len(validas), 'con_error': sum(1 for f in filas if f['estado'] == 'error'),
                   'omitidas': len(omitidas), 'saldo': auxiliares.texto_importe(saldo), 'faltan_columnas': [],
                   'en_la_linea': len(anulables), 'linea': linea,
                   'errores_generales': por_fila.get(None, []) + ([problema] if problema else [])}


def _filas_omitidas(lote, columnas, decisiones):
    """Las filas que la decisión dejó fuera, con lo que decían en las columnas elegidas (la forma de las de vista_previa)."""
    grupo = grupo_de(lote.naturaleza)
    posicion = {campo: lote.encabezados.index(columnas[campo]) for campo in COLUMNAS[grupo]
                if columnas.get(campo) in lote.encabezados}
    return [{'fila': cruda['n'], 'estado': 'omitida', 'errores': [],
             'datos': {campo: cruda['c'][i].strip() for campo, i in posicion.items()}, 'saldo_inicial': None}
            for cruda in lote.filas if (decisiones.get(cruda['n']) or {}).get('omitir')]


def dict_lote(lote):
    """El lote de auxiliares como lo devuelven la subida y `GET apertura/importar/<lote>/`, con su vista previa de ahora.
    `filas` trae las filas con error y las omitidas (para corregirlas), `validas_muestra` las primeras válidas. Un lote
    `aplicado` no se compara otra vez con la apertura (sus filas ya son suyas y saldrían todas repetidas): trae el resumen
    que guardó `aplicado()`, en `filas` solo las omitidas y `validas_muestra` vacía."""
    columnas, decisiones = _guardadas(lote)
    calculada = getattr(lote, 'vista_previa_calculada', None)
    if lote.estado == APLICADO:
        filas, resumen = _filas_omitidas(lote, columnas, decisiones), lote.resumen
    else:
        filas, resumen = calculada if calculada is not None else vista_previa(lote, columnas, decisiones)
    grupo = grupo_de(lote.naturaleza)
    return {'id': lote.pk, 'apertura_id': lote.apertura_id, 'estado': lote.estado, 'tipo': lote.tipo,
            'linea_id': lote.linea_id, 'naturaleza': lote.naturaleza, 'archivo': lote.nombre, 'tamano': lote.tamano,
            'sha256': lote.sha256, 'encabezados': lote.encabezados, 'columnas': columnas,
            'columnas_posibles': list(COLUMNAS[grupo]), 'obligatorias': list(OBLIGATORIAS[grupo]),
            'decisiones': [decisiones[f] for f in sorted(decisiones)],
            'muestra': [fila['c'] for fila in lote.filas[:MUESTRA]],
            'filas': [f for f in filas if f['estado'] != 'valida'],
            'validas_muestra': [f for f in filas if f['estado'] == 'valida'][:VALIDAS_MUESTRA],
            'resumen': resumen, 'subido_por': lote.creado_por_nombre or None, 'subido_en': lote.creado_en.isoformat(),
            'aplicado_por': lote.aplicado_por_nombre or None,
            'aplicado_en': lote.aplicado_en.isoformat() if lote.aplicado_en is not None else None}


# ---------------------------------------------------------------- el lote

def lote_de(apertura, lote_id, bloqueado=False):
    """El lote de auxiliares de esa apertura (404 si no existe, es de otra apertura, de otra empresa o es de saldos)."""
    lote_id = servicio._entero(lote_id)
    consulta = ImportacionApertura.objects.select_for_update(of=('self',)) if bloqueado else ImportacionApertura.objects
    lote = consulta.filter(pk=lote_id, apertura=apertura, tipo=AUXILIARES).first() if lote_id is not None else None
    if lote is None:
        raise api.ErrorApi('no_existe', TEXTOS['lote'], 404)
    return lote


def _repetido(existente, apertura_id, linea_id, sha256):
    if (existente.tipo, existente.sha256, existente.apertura_id, existente.linea_id) == (
            AUXILIARES, sha256, apertura_id, linea_id):
        return existente, True
    raise api.ErrorApi('clave_usada', TEXTOS['clave_usada'], 409)


def subir(request, pk, archivo, datos):
    """POST apertura/<id>/importar/ con `tipo=auxiliares` (multipart `archivo`, `clave`, `linea_id`): lee el archivo con los
    topes de los auxiliares y deja el lote en vista previa. Devuelve `(lote, repetido)`. No escribe ningún auxiliar."""
    api.exigir_permiso(request, servicio.PREPARAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    linea_id = servicio._entero(datos.get('linea_id')) if datos.get('linea_id') not in (None, '') else None
    if linea_id is None:
        errores.agregar('linea_id', TEXTOS['linea_id'])
    if archivo is None:
        errores.agregar('archivo', TEXTOS['archivo'])
        contenido = b''
    elif archivo.size > auxiliares.MAX_BYTES:   # antes de leerlo: no se carga en memoria lo que no se va a aceptar
        raise lectura_tabular.error_de_archivo('archivo_grande', TEXTOS_LECTOR['archivo_grande'], 'archivo_grande')
    else:
        contenido = archivo.read()
    sha256 = hashlib.sha256(contenido).hexdigest()
    existente = ImportacionApertura.objects.filter(clave=clave).first()
    if existente is not None:
        return _repetido(existente, servicio._entero(pk), linea_id, sha256)
    guardado = lote = None
    try:
        with transaction.atomic():
            apertura = servicio.obtener(pk, bloqueada=True)
            if apertura.estado not in auxiliares.EDITABLE:
                raise servicio.rechazo_de_estado(apertura, auxiliares.EDITABLE, auxiliares.TEXTOS['estado'])
            linea = (LineaApertura.objects.filter(pk=linea_id, apertura=apertura, retirada=False).select_related('cuenta')
                     .first() if linea_id is not None else None)
            naturaleza = ''
            if linea_id is not None and linea is None:
                errores.agregar('linea_id', TEXTOS['linea_no_existe'])
            elif linea is not None:
                naturaleza = servicio.detalle_de(linea, apertura.estado in EN_PREPARACION)
                if not naturaleza:
                    errores.agregar('linea_id', TEXTOS['sin_detalle'].format(codigo=linea.cuenta.codigo))
                elif naturaleza not in IMPORTABLES:
                    errores.agregar('linea_id', TEXTOS['no_importable'].format(
                        nombre=dict(auxiliares.NATURALEZAS)[naturaleza].lower()))
            errores.comprobar()
            extension, encabezados, filas = lectura_tabular.leer(contenido, TEXTOS_LECTOR, max_bytes=auxiliares.MAX_BYTES,
                                                                 max_filas=auxiliares.MAX_FILAS)
            grupo = grupo_de(naturaleza)
            columnas = detectar(encabezados, grupo)
            por_id, por_nombre = inicio_contable.autor(request)
            lote = ImportacionApertura(company=request.company, apertura=apertura, tipo=AUXILIARES, naturaleza=naturaleza,
                                       linea=linea, nombre=_nombre_original(archivo, extension), tamano=len(contenido),
                                       sha256=sha256, encabezados=encabezados, filas=filas,
                                       mapeo={'columnas': columnas, 'decisiones': []}, clave=clave, creado_por_id=por_id,
                                       creado_por_nombre=por_nombre)
            previa = vista_previa(lote, columnas, {})
            lote.resumen = previa[1]   # lo que se vio al subirlo; la vista previa se recalcula al leerlo
            lote.archivo.save(f'auxiliares.{extension}', ContentFile(contenido), save=False)
            guardado = lote.archivo.name
            lote.save()
            lote.vista_previa_calculada = previa   # la respuesta de la subida no la calcula otra vez (dict_lote)
            servicio.evento(request, apertura, 'importada', detalle={
                'lote_id': lote.pk, 'tipo': AUXILIARES, 'linea_id': linea.pk, 'naturaleza': naturaleza, 'nombre': lote.nombre,
                'sha256': sha256, 'filas': len(filas)})
            audit(request, 'apertura_importada', company=request.company, apertura=apertura.pk, lote=lote.pk,
                  archivo=lote.nombre, sha256=sha256, filas=len(filas), tipo=AUXILIARES, linea=linea.pk)
        return lote, False
    except IntegrityError:
        if guardado:
            lote.archivo.storage.delete(guardado)
        existente = ImportacionApertura.objects.filter(clave=clave).first()
        if existente is None:
            raise
        return _repetido(existente, servicio._entero(pk), linea_id, sha256)
    except Exception:
        if guardado:   # la transacción se deshizo: el archivo no queda huérfano en el disco
            lote.archivo.storage.delete(guardado)
        raise


def _nombre_original(archivo, extension):
    nombre = ''.join(c for c in str(getattr(archivo, 'name', '') or '') if c.isprintable()).strip()
    return nombre[-255:] or f'auxiliares.{extension}'
