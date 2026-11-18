"""Libro mayor y balance de comprobación: las consultas (M1 y M2 de contable/entrega-recorrido/mapas/bloque3-minimo.md;
Parte E de contable/bloque-3-especificacion.md, sin exportaciones ni `mayor/terceros/`, que no entran en esta entrega).
Solo leen el libro. Las rutas, la lectura de la consulta y sus errores están en vistas_mayor.py.

Convenciones del contrato contable: importes como texto con dos decimales; saldos con signo (positivo = deudor, negativo =
acreedor); todo es de la empresa activa (TenantManager y, en PostgreSQL, la seguridad por filas).

- Mayor (`mayor`): el saldo anterior a `desde` sale de SaldoCuentaMes (los meses enteros anteriores) más, si `desde` no
  es día 1, las líneas de la cuenta desde el día 1 de ese mes. Los movimientos son las líneas de la cuenta en
  [desde, hasta] por (fecha, id), el orden del índice `linea_asiento_mayor`, con su saldo corrido: el de antes de la
  página (saldo anterior + las líneas del rango anteriores a su primera fila, una suma) y, dentro de la página, acumulado
  aquí con Decimal. `apertura` es bruta: lo que los asientos de apertura y sus reversos pusieron en la cuenta hasta
  `hasta` (con una apertura sustituida, las dos y el reverso); el saldo inicial es su debe menos su haber. `en_rango`:
  la línea de la apertura está entre los movimientos (el corte cae en el rango y no hay filtro de tercero). Con filtro de
  tercero todo sale de las líneas de ese tercero: el asiento de apertura no lleva tercero (el detalle vive en los
  auxiliares), así que su saldo inicial no está (`apertura` en cero, `en_rango` falso) y la respuesta lo avisa.
- Balance (`balance`): una consulta de cuentas, una de SaldoCuentaMes agrupada por cuenta (meses anteriores → saldo
  anterior; meses enteros del rango → debe, haber y apertura) y, solo si el rango empieza o termina a mitad de mes, una de
  las líneas de esos meses de borde (por la fecha del asiento: índice `asiento_por_fecha`). `debe` y `haber` de cada fila
  excluyen la apertura (los asientos de apertura y sus reversos, las mismas líneas que SaldoCuentaMes acumula en sus
  columnas de apertura), que va en `apertura_debe` y `apertura_haber`. Los grupos suman a sus descendientes y los
  totales, solo a las cuentas de movimiento (todas, se muestren o no con `nivel` y `solo_con_saldo`). Sin cierre de
  ejercicio (bloque 6), las cuentas de resultados arrastran su saldo de un año al siguiente en el saldo anterior.

Todas las consultas de un reporte ven la misma foto del libro (`instantanea`): en PostgreSQL, si nadie abrió ya una
transacción, una de solo lectura REPEATABLE READ. Así un asiento que se confirma mientras se arma el reporte no entra a
medias (en el conteo y no en la página, o en los bordes del balance y no en sus meses enteros). Toda suma que hace la base
pasa por `centavos`: SQLite suma los importes como coma flotante.

La provisionalidad es la de todos los reportes (`reportes.provisionalidad('mayor' | 'balance', desde, hasta)`): todo
rango que pase de la fecha de corte sale provisional por `motor_pendiente`, y un borrador sin confirmar en el rango, por
`pendientes_de_confirmar`."""
import calendar
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import timedelta
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import Count, DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce

from core.contabilidad import paginacion, reportes
from core.contabilidad.diario import APERTURA, REVERSO, importe
from core.contabilidad.models import Cuenta, InicioContable, LineaAsiento, SaldoCuentaMes

CERO, CENTAVO = Decimal('0'), Decimal('0.01')
SUMA = DecimalField(max_digits=18, decimal_places=2)
GRUPO = 'grupo'
# Las líneas que SaldoCuentaMes acumula además en sus columnas de apertura: las de los asientos de apertura y las de sus
# reversos (el mismo filtro que diario._acumulados_por_tipo).
DE_APERTURA = Q(asiento__tipo=APERTURA) | Q(asiento__tipo=REVERSO, asiento__reversa_de__tipo=APERTURA)
AVISOS = {
    'tercero_sin_apertura': 'El asiento de apertura no lleva tercero: este mayor no incluye el saldo inicial de cada cliente '
                            'o proveedor, que está en la cartera inicial.',
}


# ---------------------------------------------------------------- lo común

@contextmanager
def instantanea():
    """Una sola foto del libro para todas las consultas de un reporte. En PostgreSQL, fuera de una transacción, abre una de
    solo lectura REPEATABLE READ (la primera orden de la transacción: la foto se toma en la primera consulta); dentro de
    una que ya existe (una prueba, quien llama) o en SQLite, que no deja escribir a nadie mientras se lee, no cambia nada."""
    if connection.vendor != 'postgresql' or connection.in_atomic_block:
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        yield


def centavos(valor):
    """Una suma de la base como Decimal con dos decimales (sin filas, cero; nunca «-0.00»)."""
    return (CERO if valor is None else Decimal(valor)).quantize(CENTAVO) + CERO


def _suma(expresion, filtro=None):
    return Coalesce(Sum(expresion, filter=filtro, output_field=SUMA), Value(CERO), output_field=SUMA)


def _saldo(filtro=None):
    return _suma(F('debe') - F('haber'), filtro)


def _antes_del_mes(fecha):
    """Los meses (anio, mes) de SaldoCuentaMes anteriores al de `fecha`."""
    return Q(anio__lt=fecha.year) | Q(anio=fecha.year, mes__lt=fecha.month)


def _desde_el_mes(fecha):
    return Q(anio__gt=fecha.year) | Q(anio=fecha.year, mes__gte=fecha.month)


def _hasta_el_mes(fecha):
    return Q(anio__lt=fecha.year) | Q(anio=fecha.year, mes__lte=fecha.month)


def primero_del_mes(fecha):
    return fecha.replace(day=1)


def ultimo_del_mes(fecha):
    return fecha.replace(day=calendar.monthrange(fecha.year, fecha.month)[1])


def _deudor(saldo):
    return saldo if saldo > 0 else CERO


def _acreedor(saldo):
    return -saldo if saldo < 0 else CERO


def _corte(inicio):
    return inicio.fecha_corte.isoformat() if inicio is not None else None


# ---------------------------------------------------------------- mayor

@dataclass(frozen=True)
class Tercero:
    """Filtro de tercero del mayor: el tipo siempre; el id del cliente o proveedor y la identificación, si se piden. Los
    cobros y pagos de la cartera inicial llevan la identificación del auxiliar, no un id de cliente."""
    tipo: str
    id: int | None = None
    identificacion: str = ''

    def filtrar(self, lineas):
        lineas = lineas.filter(tercero_tipo=self.tipo)
        if self.id is not None:
            lineas = lineas.filter(tercero_id=self.id)
        if self.identificacion:
            lineas = lineas.filter(tercero_identificacion=self.identificacion)
        return lineas

    def como_dict(self):
        return {'tipo': self.tipo, 'id': self.id, 'identificacion': self.identificacion or None}


def saldo_anterior(cuenta_id, desde, tercero=None):
    """Σ(debe − haber) de la cuenta antes de `desde`: los meses enteros de SaldoCuentaMes y, si `desde` no es día 1, las
    líneas desde el día 1 de su mes (índice `linea_asiento_mayor`). Con tercero, una sola suma de sus líneas (SaldoCuentaMes
    no distingue terceros)."""
    lineas = LineaAsiento.objects.filter(cuenta_id=cuenta_id)
    if tercero is not None:
        return centavos(tercero.filtrar(lineas).filter(fecha__lt=desde).aggregate(s=_saldo())['s'])
    total = centavos(SaldoCuentaMes.objects.filter(_antes_del_mes(desde), cuenta_id=cuenta_id).aggregate(s=_saldo())['s'])
    if desde.day != 1:
        total += centavos(lineas.filter(fecha__gte=primero_del_mes(desde), fecha__lt=desde).aggregate(s=_saldo())['s'])
    return total


def _estado(asiento):
    """El de vistas_diario: `reverso`, `reversado` o `vigente`."""
    if asiento.tipo == REVERSO:
        return 'reverso'
    return 'reversado' if asiento.reversado_por_id is not None else 'vigente'


def _origen(asiento):
    if not asiento.origen_tipo:
        return None
    return {'tipo': asiento.origen_tipo, 'id': asiento.origen_id, 'evento': asiento.evento,
            'numero': asiento.origen_numero or None, 'url': None}


def _movimiento(linea, saldo):
    asiento = linea.asiento
    return {
        'fecha': linea.fecha.isoformat(),
        'asiento': {'id': asiento.pk, 'numero': asiento.numero_completo, 'tipo': asiento.tipo, 'estado': _estado(asiento)},
        'linea': linea.orden,
        'concepto': linea.concepto or asiento.concepto,
        'origen': _origen(asiento),
        'tercero': {'tipo': linea.tercero_tipo, 'id': linea.tercero_id, 'identificacion': linea.tercero_identificacion,
                    'nombre': linea.tercero_nombre, 'url': None} if linea.tercero_tipo else None,
        'documento': {'tipo': linea.documento_tipo, 'id': linea.documento_id, 'numero': linea.documento_numero, 'url': None}
        if linea.documento_tipo else None,
        'debe': importe(linea.debe), 'haber': importe(linea.haber), 'saldo': importe(saldo),
    }


def _pagina(rango, pagina, por_pagina):
    """Las líneas de la página, con su asiento, por (fecha, id)."""
    return list(rango.select_related('asiento').order_by('fecha', 'id')[paginacion.tramo(pagina, por_pagina)])


def _antes_de_la_pagina(rango, primera):
    """Σ(debe − haber) de las líneas del rango anteriores a la primera de la página."""
    anteriores = rango.filter(Q(fecha__lt=primera.fecha) | Q(fecha=primera.fecha, id__lt=primera.pk))
    return centavos(anteriores.aggregate(s=_saldo())['s'])


def mayor(cuenta, desde, hasta, *, tercero=None, pagina=1, por_pagina=paginacion.POR_PAGINA):
    """El mayor de `cuenta` (una Cuenta de movimiento de la empresa activa; desactivada también) en [desde, hasta], con la
    forma de la Parte E. Número de consultas constante: inicio, saldo anterior (1 o 2), apertura, totales, página, lo de
    antes de la página (desde la segunda) y las de la provisionalidad."""
    with instantanea():
        inicio = InicioContable.objects.first()
        anterior = saldo_anterior(cuenta.pk, desde, tercero)
        lineas = LineaAsiento.objects.filter(cuenta_id=cuenta.pk)
        if tercero is not None:
            lineas = tercero.filtrar(lineas)
        apertura = lineas.filter(DE_APERTURA, fecha__lte=hasta).aggregate(debe=_suma('debe'), haber=_suma('haber'))
        rango = lineas.filter(fecha__gte=desde, fecha__lte=hasta)
        totales = rango.aggregate(debe=_suma('debe'), haber=_suma('haber'), n=Count('id'))
        filas = _pagina(rango, pagina, por_pagina)
        saldo = anterior + (_antes_de_la_pagina(rango, filas[0]) if filas and pagina > 1 else CERO)
        movimientos = []
        for linea in filas:
            saldo += linea.debe - linea.haber
            movimientos.append(_movimiento(linea, saldo))
        provisional, causas, causas_detalle = reportes.provisionalidad('mayor', desde, hasta, inicio=inicio)
    debe, haber = centavos(totales['debe']), centavos(totales['haber'])
    return {
        'cuenta': {'id': cuenta.pk, 'codigo': cuenta.codigo, 'nombre': cuenta.nombre, 'clase': cuenta.clase,
                   'auxiliar': cuenta.auxiliar, 'activa': cuenta.activa},
        'desde': desde.isoformat(), 'hasta': hasta.isoformat(),
        'tercero': tercero.como_dict() if tercero is not None else None,
        'fecha_corte': _corte(inicio),
        'saldo_anterior': importe(anterior),
        'apertura': {'debe': importe(centavos(apertura['debe'])), 'haber': importe(centavos(apertura['haber'])),
                     'en_rango': tercero is None and inicio is not None and desde <= inicio.fecha_corte <= hasta},
        'movimientos': movimientos,
        'totales': {'debe': importe(debe), 'haber': importe(haber)},
        'saldo_final': importe(anterior + debe - haber),
        'avisos': [{'codigo': 'tercero_sin_apertura', 'texto': AVISOS['tercero_sin_apertura']}] if tercero is not None else [],
        'provisional': provisional, 'causas': causas, 'causas_detalle': causas_detalle,
        'paginacion': paginacion.datos(pagina, por_pagina, totales['n']),
    }


# ---------------------------------------------------------------- balance de comprobación

@dataclass
class Importes:
    """Lo de una cuenta en el balance. `debe` y `haber` sin la apertura, que va en sus columnas."""
    anterior: Decimal = CERO
    apertura_debe: Decimal = CERO
    apertura_haber: Decimal = CERO
    debe: Decimal = CERO
    haber: Decimal = CERO

    def sumar(self, otro):
        for campo in fields(self):
            setattr(self, campo.name, getattr(self, campo.name) + getattr(otro, campo.name))

    @property
    def saldo(self):
        return self.anterior + self.apertura_debe - self.apertura_haber + self.debe - self.haber

    def vacio(self):
        return not any(getattr(self, campo.name) for campo in fields(self))


def _acumular(por_cuenta, fila):
    """Suma a la cuenta una fila agregada de la base: `s_anterior`, `s_debe` y `s_haber` (con la apertura dentro) y
    `s_apertura_debe`, `s_apertura_haber` (las que falten, cero). Los nombres no son los de los campos: una anotación
    con el nombre de un campo taparía al campo en las sumas siguientes."""
    de_la_cuenta = por_cuenta[fila['cuenta_id']]
    apertura_debe, apertura_haber = centavos(fila.get('s_apertura_debe')), centavos(fila.get('s_apertura_haber'))
    de_la_cuenta.sumar(Importes(anterior=centavos(fila.get('s_anterior')), apertura_debe=apertura_debe,
                                apertura_haber=apertura_haber, debe=centavos(fila.get('s_debe')) - apertura_debe,
                                haber=centavos(fila.get('s_haber')) - apertura_haber))


def _meses_enteros(desde, hasta):
    """`(primero, ultimo)`: el primer y el último día de los meses que el rango cubre enteros, o None si no cubre ninguno."""
    primero = desde if desde.day == 1 else ultimo_del_mes(desde) + timedelta(days=1)
    ultimo = hasta if hasta == ultimo_del_mes(hasta) else primero_del_mes(hasta) - timedelta(days=1)
    return (primero, ultimo) if primero <= ultimo else None


def _de_los_acumulados(por_cuenta, desde, hasta):
    """SaldoCuentaMes agrupado por cuenta: los meses anteriores al de `desde`, al saldo anterior; los enteros del rango, a
    sus columnas. Una consulta."""
    antes = _antes_del_mes(desde)
    sumas, filtro = {'s_anterior': _saldo(antes)}, antes
    enteros = _meses_enteros(desde, hasta)
    if enteros is not None:
        del_rango = _desde_el_mes(enteros[0]) & _hasta_el_mes(enteros[1])
        sumas.update(s_debe=_suma('debe', del_rango), s_haber=_suma('haber', del_rango),
                     s_apertura_debe=_suma('apertura_debe', del_rango), s_apertura_haber=_suma('apertura_haber', del_rango))
        filtro = antes | del_rango
    for fila in SaldoCuentaMes.objects.filter(filtro).values('cuenta_id').annotate(**sumas).order_by():
        _acumular(por_cuenta, fila)


def _de_los_bordes(por_cuenta, desde, hasta):
    """Las líneas de los meses que el rango corta a la mitad, agrupadas por cuenta: lo anterior a `desde`, al saldo
    anterior; lo del rango, a sus columnas (la apertura, aparte). Ninguna consulta si el rango va de un día 1 a un fin de
    mes."""
    bordes = Q()
    if desde.day != 1:
        bordes |= Q(asiento__fecha__gte=primero_del_mes(desde), asiento__fecha__lte=min(ultimo_del_mes(desde), hasta))
    if hasta != ultimo_del_mes(hasta):
        bordes |= Q(asiento__fecha__gte=max(primero_del_mes(hasta), desde), asiento__fecha__lte=hasta)
    if not bordes:
        return
    del_rango = Q(fecha__gte=desde)
    for fila in (LineaAsiento.objects.filter(bordes).values('cuenta_id')
                 .annotate(s_anterior=_saldo(Q(fecha__lt=desde)), s_debe=_suma('debe', del_rango),
                           s_haber=_suma('haber', del_rango), s_apertura_debe=_suma('debe', del_rango & DE_APERTURA),
                           s_apertura_haber=_suma('haber', del_rango & DE_APERTURA))
                 .order_by()):
        _acumular(por_cuenta, fila)


def importes_del_rango(desde, hasta):
    """`{cuenta_id: Importes}` de las cuentas con algo antes o dentro de [desde, hasta]."""
    por_cuenta = defaultdict(Importes)
    _de_los_acumulados(por_cuenta, desde, hasta)
    _de_los_bordes(por_cuenta, desde, hasta)
    return por_cuenta


def arbol(cuentas):
    """`[(cuenta, nivel, padre_id)]` en orden de árbol: las raíces por código y, debajo de cada una, sus hijas por código
    (`cuentas` ya viene por código). Una cuenta que un ciclo dejara fuera (cuentas.py no lo permite) sale como raíz."""
    ids = {c['id'] for c in cuentas}
    hijas = defaultdict(list)
    for cuenta in cuentas:
        hijas[cuenta['padre_id'] if cuenta['padre_id'] in ids else None].append(cuenta)
    orden, vistas = [], set()
    for raiz in hijas[None] + cuentas:
        pila = [(raiz, 1, None)]
        while pila:
            cuenta, nivel, padre = pila.pop()
            if cuenta['id'] in vistas:
                continue
            vistas.add(cuenta['id'])
            orden.append((cuenta, nivel, padre))
            pila.extend((hija, nivel + 1, cuenta['id']) for hija in reversed(hijas[cuenta['id']]))
    return orden


def _fila(cuenta, nivel, importes):
    saldo = importes.saldo
    return {
        'cuenta': {'id': cuenta['id'], 'codigo': cuenta['codigo'], 'nombre': cuenta['nombre'], 'tipo': cuenta['tipo'],
                   'nivel': nivel, 'clase': cuenta['clase'], 'padre_id': cuenta['padre_id'], 'activa': cuenta['activa']},
        'saldo_anterior': importe(importes.anterior),
        'apertura_debe': importe(importes.apertura_debe), 'apertura_haber': importe(importes.apertura_haber),
        'debe': importe(importes.debe), 'haber': importe(importes.haber),
        'saldo_deudor': importe(_deudor(saldo)), 'saldo_acreedor': importe(_acreedor(saldo)),
    }


def _totales(de_movimiento):
    suma = defaultdict(lambda: CERO)
    for importes in de_movimiento:
        saldo = importes.saldo
        for campo, valor in (('saldo_anterior_deudor', _deudor(importes.anterior)),
                             ('saldo_anterior_acreedor', _acreedor(importes.anterior)),
                             ('apertura_debe', importes.apertura_debe), ('apertura_haber', importes.apertura_haber),
                             ('debe', importes.debe), ('haber', importes.haber),
                             ('saldo_deudor', _deudor(saldo)), ('saldo_acreedor', _acreedor(saldo))):
            suma[campo] += valor
    cuadra = (suma['apertura_debe'] + suma['debe'] == suma['apertura_haber'] + suma['haber']
              and suma['saldo_anterior_deudor'] == suma['saldo_anterior_acreedor']
              and suma['saldo_deudor'] == suma['saldo_acreedor'])
    campos = ('saldo_anterior_deudor', 'saldo_anterior_acreedor', 'apertura_debe', 'apertura_haber', 'debe', 'haber',
              'saldo_deudor', 'saldo_acreedor')
    return {campo: importe(suma[campo]) for campo in campos}, cuadra


def balance(desde, hasta, *, nivel=None, solo_con_saldo=False):
    """El balance de comprobación de [desde, hasta] de la empresa activa, con la forma de la Parte E. `nivel`: solo las
    filas hasta esa profundidad (1 = las raíces). `solo_con_saldo`: sin las cuentas que no tienen nada (ni saldo anterior,
    ni apertura, ni movimientos en el rango) y sin los grupos que solo tienen cuentas así. Consultas: inicio, cuentas,
    acumulados, bordes (solo con un mes cortado) y las de la provisionalidad."""
    with instantanea():
        inicio = InicioContable.objects.first()
        cuentas = list(Cuenta.objects.order_by('codigo_norm', 'id').values('id', 'codigo', 'nombre', 'tipo', 'clase',
                                                                            'padre_id', 'activa'))
        propios = importes_del_rango(desde, hasta)
        provisional, causas, causas_detalle = reportes.provisionalidad('balance', desde, hasta, inicio=inicio)
    orden = arbol(cuentas)
    acumulado = {cuenta['id']: Importes() for cuenta, _, _ in orden}
    con_algo = {}
    for cuenta, _, padre in reversed(orden):   # cada cuenta después de todas sus descendientes
        propio = propios.get(cuenta['id'])
        if propio is not None:
            acumulado[cuenta['id']].sumar(propio)
        con_algo[cuenta['id']] = con_algo.get(cuenta['id'], False) or not acumulado[cuenta['id']].vacio()
        if padre is not None:
            acumulado[padre].sumar(acumulado[cuenta['id']])
            con_algo[padre] = con_algo.get(padre, False) or con_algo[cuenta['id']]
    filas = [_fila(cuenta, profundidad, acumulado[cuenta['id']]) for cuenta, profundidad, _ in orden
             if (nivel is None or profundidad <= nivel) and (not solo_con_saldo or con_algo[cuenta['id']])]
    totales, cuadra = _totales(propios.get(cuenta['id'], Importes()) for cuenta, _, _ in orden if cuenta['tipo'] != GRUPO)
    return {
        'desde': desde.isoformat(), 'hasta': hasta.isoformat(), 'nivel': nivel,
        'niveles': max((profundidad for _, profundidad, _ in orden), default=0), 'solo_con_saldo': solo_con_saldo,
        'fecha_corte': _corte(inicio),
        'filas': filas, 'totales': totales, 'cuadra': cuadra,
        'provisional': provisional, 'causas': causas, 'causas_detalle': causas_detalle,
    }
