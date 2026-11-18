"""Cobertura de la contabilidad de la empresa (Parte B, regla 2, y Parte C, reglas 2, 6 y 8, de
contable/bloque-2-especificacion.md): qué está cubierto por la apertura y qué no, por ámbito y por mes. Se calcula, no se
guarda (salvo lo declarado por mes, que es `CoberturaPeriodo`). Estados: `pendiente | parcial | conciliada`, `no_aplica`
solo por declaración expresa y, por mes, además `sin_cobertura`. No es licencia ni autorización fiscal.

**Por ámbito** (`cobertura` de GET /contabilidad/api/apertura/, de validar, enviar y confirmar, y `ambitos` de
GET /contabilidad/api/apertura/cobertura/):

- `contabilidad`: `pendiente` sin inicio (`inicio_sin_configurar`) o sin apertura confirmada (`apertura_sin_confirmar`; en
  historial, `saldo_anterior_sin_confirmar`): sin saldo anterior no se supone cero. Esas tres causas salen del registro de
  provisionalidad (reportes.provisionalidad, decisión común 17), con su código y su texto: la cobertura no mantiene una
  lista paralela. `parcial` si se confirmó con detalle incompleto aceptado; si no, `conciliada`;
- clientes, proveedores (juntos en `cartera`), inventario, bancos y activos: `no_aplica` si la apertura lo declara
  (`ambitos_no_aplican`, con su nota). Sin declaración y sin ninguna línea con ese detalle, `pendiente` con
  `sin_cuenta_declarada`: `Cuenta.auxiliar` solo existe si alguien lo marca y no marcarla no prueba que no haya cartera.
  Con líneas, cada línea (la cuenta de control) se concilia con su detalle: A = Σ `saldo_inicial` de sus auxiliares
  vigentes, I = el importe de la línea, J = los ajustes vigentes de su cuenta (ganchos.ajustes_por_cuenta, Parte E) y
  `diferencia = I + J − A` (mayor que cero: falta detallar; menor: sobra). Cada línea sale en `cuentas[]` con su estado y
  con lo que la validación de la apertura hace con ella (`efecto`, `codigo`, los de apertura.evaluar, que es quien decide):
  lo que sobra, o un detalle de otra naturaleza, es el bloqueo `auxiliar_no_concilia`; lo que falta, la advertencia
  `auxiliar_incompleto` (al confirmar hay que aceptarla línea por línea; aceptada, `aceptada`; con la apertura ya
  confirmada, lo que falta en una línea que no se aceptó no tiene efecto: ya no se valida); un importe desconocido, el
  bloqueo `importe_pendiente`. El ámbito suma `falta` y `sobra` (null si algún importe es desconocido o no hay líneas).
  Estado del ámbito: `pendiente` mientras su saldo no tenga detalle y alguna línea lo espere (I + J > 0); `parcial` con
  detalle incompleto, que excede la cuenta, de otra naturaleza, con importes pendientes, o (regla 8) con datos que
  faltan: vencimientos de la cartera, vínculos rotos o que no concilian (el saldo de la cuenta en la aplicación al corte,
  saldos_operativos, no es el saldo inicial), el extracto de un banco que falta o que sus partidas no explican (regla 6) y
  el saldo inicial del kardex anulado o reemplazado por otro posterior (por producto); `conciliada` cuando el detalle
  explica el saldo de cada línea y no le falta nada;
- `tributario`: `saldos_anteriores` es la suma de los auxiliares tributarios vigentes o `null` si no hay ninguno (nunca
  `"0.00"`); `conciliada` la decide el bloque 5. Sus líneas son cuentas de control como las demás (`cuentas[]`, `falta`,
  `sobra`) y lo que validar bloquea en ellas suma las causas `detalle_excede` y `detalle_otra_naturaleza`;
- `periodos` (solo en GET apertura/): lo declarado en cada mes del año en curso desde `contabilidad_desde`
  (`sin_cobertura` si no hay fila), en su forma corta. La completa, con hechos y versión, es la de GET apertura/cobertura/.

Se mira la apertura vigente (confirmada) y, si no la hay, la que está en preparación: así quien prepara ve lo que su
borrador cubriría, mientras `contabilidad` sigue `pendiente` hasta confirmar. Consultas: una de líneas (con su cuenta), una
de auxiliares agregada por línea y naturaleza (con los conteos de datos que faltan) y la de los ajustes; solo si hacen
falta, dos de extractos, una del kardex, las de los vínculos rotos (una por tipo de vínculo) y las de los vínculos con
una cuenta de la aplicación (una de los vinculados y las de saldos_operativos, por tandas de mil cuentas). Ninguna por
línea ni por auxiliar.

**En la validación** (gancho `evaluar_apertura`): los bloqueos `auxiliar_no_concilia` y `auxiliar_incompleto` de
apertura.evaluar llevan, además, `cuentas` con la diferencia de cada línea que nombran (también en el 409 de enviar y de
confirmar, que no trae `cobertura`). No hay bloqueos ni advertencias propios de la cobertura.

**Por mes** (GET y POST /contabilidad/api/apertura/cobertura/): cada mes y ámbito (`contabilidad`, `documentos`, `cartera`,
`inventario`, `bancos`) guarda lo **declarado** (`CoberturaPeriodo`), en las dos modalidades: en `saldos`, los meses
posteriores al corte; en `historial`, además los del rango (los dos casos: los meses desde `contabilidad_desde`). Junto a
la declaración, sus **hechos** calculados (`hechos`, un registro que cada bloque amplía con `registrar_hecho`, como el de
provisionalidad): `asientos`, `aplicaciones_sin_contabilizar`, `documentos_reconstruccion` y `excepciones_pendientes`, una
consulta agregada por hecho para todo el rango; `asientos_importados`, `lotes_sin_terminar` y `con_error` valen `null`
(desconocido) hasta que un bloque los registre. Declarar `conciliada` se contrasta con ellos (`contradicciones`): 409
`periodo_con_pendientes` con el detalle."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import ExtractMonth, ExtractYear
from django.utils import timezone

from core.contabilidad import api, ganchos, inicio_contable, reportes
from core.contabilidad import capacidades as cap
from core.contabilidad.modelos_apertura import AMBITOS, DE_TERCERO, EN_PREPARACION, VIGENTE
from core.contabilidad.models import AuxiliarApertura, CoberturaPeriodo, InicioContable, LineaApertura
from core.tenancy.models import audit

PENDIENTE, PARCIAL, CONCILIADA, NO_APLICA, SIN_COBERTURA = 'pendiente', 'parcial', 'conciliada', 'no_aplica', 'sin_cobertura'
CERO = Decimal('0')
# Ámbito de la apertura que puede declararse «no aplica» → el `detalle` (Cuenta.auxiliar) de sus líneas.
DETALLE_DE = {'clientes': 'cliente', 'proveedores': 'proveedor', 'inventario': 'inventario', 'bancos': 'banco',
              'activos': 'activo', 'tributario': 'tributario'}
AMBITO_DE = {detalle: ambito for ambito, detalle in DETALLE_DE.items()}
AMBITOS_DECLARABLES = tuple(DETALLE_DE)
NOMBRE = {'clientes': 'clientes', 'proveedores': 'proveedores', 'inventario': 'inventario', 'bancos': 'bancos',
          'activos': 'activos fijos', 'tributario': 'saldos tributarios'}
AMBITOS_POR_MES = tuple(ambito for ambito, _ in AMBITOS)
NOMBRE_POR_MES = {'contabilidad': 'la contabilidad', 'documentos': 'los documentos', 'cartera': 'la cartera',
                  'inventario': 'el inventario', 'bancos': 'los bancos'}

# Estado de cada línea (cuenta de control) frente a su detalle, y lo que la validación de la apertura hace con él.
SIN_DETALLE, INCOMPLETO, NO_CONCILIA, IMPORTE_PENDIENTE = 'sin_detalle', 'incompleto', 'no_concilia', 'importe_pendiente'
BLOQUEO, ADVERTENCIA, ACEPTADA = 'bloqueo', 'advertencia', 'aceptada'
# Datos que faltan en el detalle (Parte C, reglas 4, 6 y 8): qué ámbitos los miran, en este orden.
DATOS_DE = {
    'clientes': ('vencimiento_faltante', 'vinculo_roto', 'vinculo_no_concilia'),
    'proveedores': ('vencimiento_faltante', 'vinculo_roto', 'vinculo_no_concilia'),
    'inventario': ('vinculo_roto', 'kardex_reemplazado'),
    'bancos': ('vinculo_roto', 'extracto_faltante', 'extracto_no_concilia'),
    'activos': ('vinculo_roto',),
}
# Vinculado a una cuenta por cobrar o por pagar de la aplicación (lo que mira `vinculo_no_concilia`), o además a un documento
# importado (lo que mira `vinculo_roto`).
VINCULADO_A_CUENTA = Q(cxc_id__isnull=False) | Q(cxp_id__isnull=False)
VINCULADO = VINCULADO_A_CUENTA | Q(documento_importado_id__isnull=False)
CON_EXTRACTO = Q(naturaleza='banco', saldo_extracto__isnull=False, fecha_extracto__isnull=False)

# Causas de la cobertura de contabilidad que son las del registro de provisionalidad (mismo código y mismo texto).
DEL_REGISTRO = ('inicio_sin_configurar', 'apertura_sin_confirmar', 'saldo_anterior_sin_confirmar')
TEXTOS = {
    **{codigo: reportes.CAUSAS[codigo].texto for codigo in DEL_REGISTRO},
    'detalle_incompleto_aceptado': 'La apertura se confirmó aceptando el detalle incompleto de {n} cuenta(s).',
    'sin_cuenta_declarada': 'Ninguna cuenta de la apertura está declarada como de {nombre}.',
    'sin_detalle': 'El saldo de {nombre} en la apertura todavía no tiene su detalle.',
    'detalle_incompleto': 'El detalle de {nombre} no explica todo el saldo de {n} cuenta(s).',
    'detalle_excede': 'El detalle de {nombre} suma más que el saldo de {n} cuenta(s).',
    'detalle_otra_naturaleza': 'El detalle de {n} cuenta(s) de {nombre} trae auxiliares de otra naturaleza.',
    'importe_pendiente': 'El saldo de {n} cuenta(s) de {nombre} está pendiente.',
    'vencimiento_faltante': 'Faltan los vencimientos de {n} documento(s) de {nombre}.',
    'vinculo_roto': '{n} auxiliar(es) de {nombre} están vinculados a un documento que ya no existe.',
    'vinculo_no_concilia': 'El saldo de {n} documento(s) de {nombre} no coincide con el de su cuenta en la aplicación al '
                           'corte.',
    'extracto_faltante': 'Falta el saldo o la fecha del extracto de {n} cuenta(s) bancaria(s).',
    'extracto_no_concilia': 'Las partidas de {n} cuenta(s) bancaria(s) no explican la diferencia entre el extracto y el saldo '
                            'en libros.',
    'kardex_reemplazado': 'El saldo inicial del kardex de {n} producto(s) se anuló o lo reemplazó otro posterior.',
    'tributario_sin_saldos': 'No hay saldos tributarios anteriores registrados: sus arrastres quedan sin dato.',
    'tributario_por_revisar': 'Los saldos tributarios anteriores están registrados; su uso en el 104 se revisa en la '
                              'preparación tributaria.',
}


def _causa(codigo, cantidad=None, **datos):
    texto = TEXTOS[codigo].format(**datos)
    causa = {'codigo': codigo, 'texto': texto}
    if cantidad is not None:
        causa['cantidad'] = cantidad
    return causa


def _ambito(estado, causas, **extra):
    return {'estado': estado, 'causas': [c['texto'] for c in causas], 'causas_detalle': causas, **extra}


def _importe(valor):
    return f'{valor:.2f}' if valor is not None else None


def importe_de(debe, haber):
    """El saldo de una línea (su único lado mayor que cero), o None si es desconocido."""
    if debe is None or haber is None:
        return None
    return debe if debe > 0 else haber


def con_detalle(lineas, en_preparacion):
    """De las líneas (`LineaApertura` filtradas), las que llevan detalle, con él anotado en `detalle_vigente`. En una
    apertura en preparación es el auxiliar que su cuenta declara ahora: `detalle` es la copia tomada al mapear y la cuenta
    puede cambiar de auxiliar después, también en revisión. Confirmada, la copia, que confirmar fijó con el candado. Sin
    consultas: un filtro y una anotación sobre la misma consulta (con la cuenta unida en preparación)."""
    if en_preparacion:
        return lineas.filter(cuenta__isnull=False).exclude(cuenta__auxiliar='').annotate(detalle_vigente=F('cuenta__auxiliar'))
    return lineas.exclude(detalle='').annotate(detalle_vigente=F('detalle'))


# ---------------------------------------------------------------- cada cuenta de control frente a su detalle

@dataclass
class Linea:
    """Una línea de la apertura con detalle (una cuenta de control) y lo que su detalle explica. `importe` es I (None si es
    desconocido), `ajustes` J, `detallado` A (todos sus auxiliares vigentes, también los de otra naturaleza: así lo cuenta
    apertura.evaluar), `otra_naturaleza` cuántos auxiliares no son de la naturaleza de la línea y `datos`, por causa de la
    regla 8, cuántos auxiliares tienen algo que falta. `en_preparacion`: la apertura todavía se valida y se confirma."""
    id: int
    orden: int
    cuenta: dict
    detalle: str
    importe: Decimal | None
    aceptada: bool
    ajustes: Decimal = CERO
    detallado: Decimal = CERO
    filas: int = 0
    otra_naturaleza: int = 0
    datos: dict = field(default_factory=dict)
    en_preparacion: bool = True

    @property
    def objetivo(self):
        """I + J: lo que el detalle debe explicar."""
        return None if self.importe is None else self.importe + self.ajustes

    @property
    def diferencia(self):
        """I + J − A: positiva, lo que falta detallar; negativa, lo que sobra."""
        return None if self.importe is None else self.objetivo - self.detallado

    @property
    def excede(self):
        """Tiene detalle y suma más que I + J (con el importe conocido)."""
        return self.importe is not None and self.filas > 0 and self.detallado > self.objetivo

    @property
    def estado(self):
        """Con la misma regla que apertura.evaluar: `no_concilia` solo con auxiliares (de otra naturaleza o que suman más
        que I + J); `incompleto` o `sin_detalle` si A < I + J; si no, `conciliada`."""
        if self.importe is None:
            return IMPORTE_PENDIENTE
        if self.otra_naturaleza or self.excede:
            return NO_CONCILIA
        if self.detallado < self.objetivo:
            return INCOMPLETO if self.detallado else SIN_DETALLE
        return CONCILIADA

    @property
    def efecto(self):
        """`(efecto, codigo)`: lo que validar, enviar y confirmar hacen con la línea (apertura.evaluar decide; esto lo
        dice en la cobertura con el importe de la diferencia). Con la apertura confirmada, lo que falta en una línea que no
        se aceptó al confirmar (un auxiliar anulado después, que la regla 3 admite) no es una advertencia: esa apertura ya
        no se valida ni se confirma, y quedan a la vista su estado y su diferencia. Lo que sobra es `bloqueo` siempre
        (regla 2)."""
        estado = self.estado
        if estado == IMPORTE_PENDIENTE:
            return BLOQUEO, 'importe_pendiente'
        if estado == NO_CONCILIA:
            return BLOQUEO, 'auxiliar_no_concilia'
        if estado in (SIN_DETALLE, INCOMPLETO):
            if self.aceptada:
                return ACEPTADA, 'detalle_incompleto_aceptado'
            return (ADVERTENCIA, 'auxiliar_incompleto') if self.en_preparacion else (None, None)
        return None, None

    def salida(self, ambito):
        """La línea en `cuentas[]` de su ámbito."""
        efecto, codigo = self.efecto
        causas = [{'codigo': c, 'cantidad': self.datos[c]} for c in DATOS_DE.get(ambito, ()) if self.datos.get(c)]
        if self.otra_naturaleza:
            causas.insert(0, {'codigo': 'detalle_otra_naturaleza', 'cantidad': self.otra_naturaleza})
        return {'linea_id': self.id, 'cuenta': self.cuenta, 'ambito': ambito, 'naturaleza': self.detalle,
                'importe': _importe(self.importe), 'ajustes': _importe(self.ajustes), 'detallado': _importe(self.detallado),
                'diferencia': _importe(self.diferencia), 'filas': self.filas, 'estado': self.estado, 'efecto': efecto,
                'codigo': codigo, 'causas': causas}


def _rotos(apertura_id):
    """`{auxiliar_id: linea_id}` de los auxiliares vigentes de la apertura enlazados a una cuenta por cobrar o por pagar, o
    a un documento importado, que ya no existe. Una consulta por tipo de vínculo."""
    from core.importacion.models import DocumentoImportado
    from core.pos.models import CtasCollect, DebtsPay
    vigentes = AuxiliarApertura.objects.filter(apertura_id=apertura_id, estado=VIGENTE)
    rotos = {}
    for campo, modelo in (('cxc_id', CtasCollect), ('cxp_id', DebtsPay), ('documento_importado_id', DocumentoImportado)):
        rotos.update(vigentes.filter(**{f'{campo}__isnull': False}).exclude(**{f'{campo}__in': modelo.objects.values('pk')})
                     .values_list('id', 'linea_id'))
    return rotos


def vinculos_rotos(apertura_id):
    """Ids de los auxiliares vigentes de la apertura enlazados a una cuenta por cobrar o por pagar, o a un documento
    importado, que ya no existe (Parte C, regla 4: el borrado de la operación no toca la contabilidad y el vínculo queda
    roto, visible). Una consulta por tipo de vínculo, y ninguna si la apertura no tiene auxiliares vinculados."""
    return sorted(_rotos(apertura_id))


def _extractos_que_no_concilian(apertura):
    """`{linea_id: n}`: cuentas bancarias con extracto cuyo saldo en libros no es `saldo_extracto + Σ ingresos en tránsito −
    Σ egresos pendientes` (Parte C, regla 6; las partidas anuladas no cuentan). Dos consultas, sin ninguna por banco."""
    from core.contabilidad.models import PartidaBancoApertura
    bancos = list(AuxiliarApertura.objects.filter(CON_EXTRACTO, apertura=apertura, estado=VIGENTE)
                  .values_list('id', 'linea_id', 'saldo_inicial', 'saldo_extracto'))
    neto = defaultdict(lambda: CERO)
    for auxiliar, sentido, total in (PartidaBancoApertura.objects.filter(auxiliar__apertura=apertura, auxiliar__estado=VIGENTE)
                                     .exclude(estado='anulada').values('auxiliar', 'sentido').annotate(total=Sum('importe'))
                                     .order_by().values_list('auxiliar', 'sentido', 'total')):
        neto[auxiliar] += total if sentido == 'ingreso' else -total
    por_linea = defaultdict(int)
    for auxiliar, linea, libros, extracto in bancos:
        if extracto + neto[auxiliar] != libros:
            por_linea[linea] += 1
    return por_linea


def _vinculos_que_no_concilian(apertura):
    """`{linea_id: n}`: auxiliares vigentes vinculados a una cuenta por cobrar o por pagar de la aplicación cuyo saldo al
    corte en la operación (saldos_operativos.cxc_a_fecha / cxp_a_fecha, con la fecha de corte de la apertura) no es su saldo
    inicial (Parte C, regla 4: `vinculo_no_concilia`). Se mide con lo que la operación tiene registrado ahora, no con la
    copia `vinculo_saldo_corte` que se anotó al vincular: un abono anterior al corte registrado después cuenta, y corregir
    la operación deja de contar.
    Una cuenta que ya no existe no sale en saldos_operativos: es un vínculo roto, que se cuenta aparte. Una consulta de los
    vinculados y las de saldos_operativos (por tandas de mil cuentas, ninguna por auxiliar)."""
    from core.contabilidad import saldos_operativos
    vinculados = list(AuxiliarApertura.objects.filter(VINCULADO_A_CUENTA, apertura=apertura, estado=VIGENTE)
                      .values_list('linea_id', 'cxc_id', 'cxp_id', 'saldo_inicial'))
    corte = apertura.fecha_corte
    cxc = [c for _, c, _, _ in vinculados if c is not None]
    cxp = [c for _, _, c, _ in vinculados if c is not None]
    saldos = {('cxc', k): v for k, v in (saldos_operativos.cxc_a_fecha(cxc, corte) if cxc else {}).items()}
    saldos.update({('cxp', k): v for k, v in (saldos_operativos.cxp_a_fecha(cxp, corte) if cxp else {}).items()})
    por_linea = defaultdict(int)
    for linea, cxc_id, cxp_id, saldo_inicial in vinculados:
        operativo = saldos.get(('cxc', cxc_id) if cxc_id is not None else ('cxp', cxp_id))
        if operativo is not None and operativo != saldo_inicial:
            por_linea[linea] += 1
    return por_linea


def _kardex_reemplazado(apertura):
    """`{linea_id: n}`: productos del inventario inicial cuyo saldo inicial del kardex (`movimiento_kardex`) está anulado o
    tiene otro saldo inicial vigente posterior (el kardex usa el último: kardex.calcular). Cuenta productos, no auxiliares:
    un producto en dos almacenes comparte su único saldo inicial (inventario_inicial). Una consulta."""
    from core.contabilidad.models import MovimientoManual
    posterior = MovimientoManual.objects.filter(
        producto_id=OuterRef('movimiento_kardex__producto_id'), tipo='saldo_inicial', anulado_en__isnull=True).filter(
        Q(fecha__gt=OuterRef('movimiento_kardex__fecha'))
        | Q(fecha=OuterRef('movimiento_kardex__fecha'), pk__gt=OuterRef('movimiento_kardex_id')))
    return dict(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE, movimiento_kardex__isnull=False)
                .filter(Q(movimiento_kardex__anulado_en__isnull=False) | Exists(posterior))
                .values('linea').annotate(n=Count('movimiento_kardex__producto_id', distinct=True)).order_by()
                .values_list('linea', 'n'))


def _lineas_con_detalle(apertura):
    """Por detalle, las líneas (no retiradas, por orden) de la apertura con su conciliación (`Linea`). Las consultas del
    docstring del módulo."""
    if apertura is None:
        return {}
    en_preparacion = apertura.estado in EN_PREPARACION
    filas = list(con_detalle(LineaApertura.objects.filter(apertura=apertura, retirada=False), en_preparacion).order_by('orden')
                 .values('id', 'orden', 'cuenta_id', 'cuenta__codigo', 'cuenta__nombre', 'detalle_vigente', 'debe', 'haber',
                         'incompleto_aceptado'))
    if not filas:
        return {}
    ajustes = ganchos.ajustes_por_cuenta(apertura)
    lineas = {f['id']: Linea(id=f['id'], orden=f['orden'], detalle=f['detalle_vigente'],
                             cuenta={'id': f['cuenta_id'], 'codigo': f['cuenta__codigo'], 'nombre': f['cuenta__nombre']},
                             importe=importe_de(f['debe'], f['haber']), aceptada=f['incompleto_aceptado'],
                             en_preparacion=en_preparacion, ajustes=ajustes.get(f['cuenta_id'], CERO)) for f in filas}
    hace_falta = defaultdict(int)
    for fila in (AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE).values('linea', 'naturaleza').annotate(
            total=Sum('saldo_inicial'), filas=Count('id'),
            vencimiento_faltante=Count('id', filter=Q(naturaleza__in=DE_TERCERO, vencimiento__isnull=True)),
            extracto_faltante=Count('id', filter=Q(naturaleza='banco') & (Q(saldo_extracto__isnull=True)
                                                                         | Q(fecha_extracto__isnull=True))),
            con_extracto=Count('id', filter=CON_EXTRACTO), con_kardex=Count('id', filter=Q(movimiento_kardex__isnull=False)),
            vinculados=Count('id', filter=VINCULADO), a_cuenta=Count('id', filter=VINCULADO_A_CUENTA)).order_by()):
        for clave in ('con_extracto', 'con_kardex', 'vinculados', 'a_cuenta'):
            hace_falta[clave] += fila[clave]
        linea = lineas.get(fila['linea'])
        if linea is None:   # una línea sin detalle (su cuenta no declara auxiliar): no es de ningún ámbito
            continue
        linea.detallado += fila['total']
        linea.filas += fila['filas']
        if fila['naturaleza'] != linea.detalle:
            linea.otra_naturaleza += fila['filas']
        for codigo in ('vencimiento_faltante', 'extracto_faltante'):
            if fila[codigo]:
                linea.datos[codigo] = linea.datos.get(codigo, 0) + fila[codigo]
    condicionales = (('extracto_no_concilia', 'con_extracto', lambda: _extractos_que_no_concilian(apertura)),
                     ('kardex_reemplazado', 'con_kardex', lambda: _kardex_reemplazado(apertura)),
                     ('vinculo_roto', 'vinculados', lambda: _contar(_rotos(apertura.pk).values())),
                     ('vinculo_no_concilia', 'a_cuenta', lambda: _vinculos_que_no_concilian(apertura)))
    for codigo, condicion, consulta in condicionales:
        if hace_falta[condicion]:
            for linea_id, n in consulta().items():
                if linea_id in lineas and n:
                    lineas[linea_id].datos[codigo] = n
    por_detalle = defaultdict(list)
    for linea in lineas.values():   # en el orden de las líneas
        por_detalle[linea.detalle].append(linea)
    return por_detalle


def _contar(valores):
    cuenta = defaultdict(int)
    for valor in valores:
        cuenta[valor] += 1
    return cuenta


def _faltas(lineas):
    """`(falta, sobra)` de unas líneas: Σ de lo que falta detallar y Σ de lo que sobra, o `(None, None)` si no hay líneas o
    el importe de alguna es desconocido (una suma parcial no se presenta como la del ámbito)."""
    if not lineas or any(linea.importe is None for linea in lineas):
        return None, None
    falta = sum((linea.diferencia for linea in lineas if linea.diferencia > 0), CERO)
    sobra = sum((-linea.diferencia for linea in lineas if linea.diferencia < 0), CERO)
    return _importe(falta), _importe(sobra)


def _sin_lineas(estado, causas):
    return _ambito(estado, causas, cuenta=None, detallado=None, filas=0, ajustes=None, falta=None, sobra=None, cuentas=[])


def _no_concilian(nombre, lineas):
    """Las causas de las líneas que validar bloquea con `auxiliar_no_concilia`: el detalle que suma más que I + J y el de
    otra naturaleza."""
    causas = []
    excede = sum(1 for linea in lineas if linea.excede)
    otra = sum(1 for linea in lineas if linea.otra_naturaleza)
    if excede:
        causas.append(_causa('detalle_excede', excede, n=excede, nombre=nombre))
    if otra:
        causas.append(_causa('detalle_otra_naturaleza', otra, n=otra, nombre=nombre))
    return causas


def _de_detalle(ambito, lineas):
    """Estado de un ámbito con detalle a partir de sus líneas (`Linea`). `pendiente` (`sin_detalle`) si no tiene ningún
    detalle y alguna línea lo espera (I + J > 0, o el importe desconocido): una línea con I + J = 0 concilia sin auxiliares,
    como en apertura.evaluar."""
    nombre = NOMBRE[ambito]
    if not lineas:
        return _sin_lineas(PENDIENTE, [_causa('sin_cuenta_declarada', nombre=nombre)])
    conocidas = [linea for linea in lineas if linea.importe is not None]
    pendientes = len(lineas) - len(conocidas)
    incompletas = sum(1 for linea in conocidas if linea.detallado < linea.objetivo)
    detallado = sum((linea.detallado for linea in lineas), CERO)
    por_detallar = [linea for linea in lineas if linea.importe is None or linea.objetivo > 0]
    causas = []
    if pendientes:
        causas.append(_causa('importe_pendiente', pendientes, n=pendientes, nombre=nombre))
    if not detallado and por_detallar:
        causas.append(_causa('sin_detalle', len(por_detallar), nombre=nombre))
        estado = PENDIENTE
    else:
        if incompletas:
            causas.append(_causa('detalle_incompleto', incompletas, n=incompletas, nombre=nombre))
        causas.extend(_no_concilian(nombre, lineas))
        for codigo in DATOS_DE[ambito]:
            n = sum(linea.datos.get(codigo, 0) for linea in lineas)
            if n:
                causas.append(_causa(codigo, n, n=n, nombre=nombre))
        estado = PARCIAL if causas else CONCILIADA
    falta, sobra = _faltas(lineas)
    # `cuenta` es desconocida si el saldo de alguna línea lo es: una suma parcial no se presenta como el saldo.
    cuenta = None if pendientes else _importe(sum((linea.importe for linea in conocidas), CERO))
    return _ambito(estado, causas, cuenta=cuenta, detallado=_importe(detallado), filas=sum(linea.filas for linea in lineas),
                   ajustes=_importe(sum((linea.ajustes for linea in lineas), CERO)), falta=falta, sobra=sobra,
                   cuentas=[linea.salida(ambito) for linea in lineas])


def _contabilidad(inicio, vigente, aceptadas):
    """La cobertura de lo anterior al corte: el rango que termina en la fecha de corte, con las causas del registro de
    provisionalidad que hablan del inicio y de la apertura (las demás, como `motor_pendiente`, son de lo posterior al corte
    y van en los períodos y en cada reporte)."""
    hasta = inicio.fecha_corte if inicio is not None else None
    _, _, causas = reportes.provisionalidad('cobertura', None, hasta, solo=DEL_REGISTRO, inicio=inicio, apertura=vigente)
    if causas or vigente is None:
        return _ambito(PENDIENTE, causas)
    if aceptadas:
        return _ambito(PARCIAL, [_causa('detalle_incompleto_aceptado', aceptadas, n=aceptadas)])
    return _ambito(CONCILIADA, [])


def ambitos_de(inicio, vigente, en_preparacion, base=None):
    """La cobertura por ámbito (sin los períodos). `base`: la apertura cuyos ámbitos se miran (validar la pasa: es la que
    se valida); por defecto, la vigente o, si no la hay, la que está en preparación."""
    base = base or vigente or en_preparacion
    no_aplican = {d['ambito'] for d in (base.ambitos_no_aplican if base is not None else []) if isinstance(d, dict)}
    por_detalle = _lineas_con_detalle(base)
    aceptadas = (LineaApertura.objects.filter(apertura=vigente, retirada=False, incompleto_aceptado=True).count()
                 if vigente is not None else 0)

    def lineas_de(nombre):
        return [] if nombre in no_aplican else por_detalle.get(DETALLE_DE[nombre], [])

    def ambito(nombre):
        if nombre in no_aplican:
            return _sin_lineas(NO_APLICA, [])
        return _de_detalle(nombre, lineas_de(nombre))

    clientes, proveedores = ambito('clientes'), ambito('proveedores')
    cartera_causas = clientes['causas_detalle'] + proveedores['causas_detalle']
    estados = {clientes['estado'], proveedores['estado']} - {NO_APLICA}
    cartera_estado = (NO_APLICA if not estados else PENDIENTE if PENDIENTE in estados
                      else PARCIAL if PARCIAL in estados else CONCILIADA)

    def cartera_de(datos):
        return {'estado': datos['estado'], 'cuenta': datos['cuenta'], 'detallado': datos['detallado'],
                'documentos': datos['filas']}

    de_cartera = sorted(lineas_de('clientes') + lineas_de('proveedores'), key=lambda linea: linea.orden)
    falta, sobra = _faltas(de_cartera)
    return {
        'contabilidad': _contabilidad(inicio, vigente, aceptadas),
        'cartera': {**_ambito(cartera_estado, cartera_causas), 'clientes': cartera_de(clientes),
                    'proveedores': cartera_de(proveedores), 'falta': falta, 'sobra': sobra,
                    'cuentas': [linea.salida(AMBITO_DE[linea.detalle]) for linea in de_cartera]},
        'inventario': ambito('inventario'),
        'bancos': ambito('bancos'),
        'activos': ambito('activos'),
        'tributario': _tributario(base, no_aplican, lineas_de('tributario')),
    }


def _tributario(base, no_aplican, lineas):
    """El ámbito tributario: `saldos_anteriores` (Σ de los auxiliares tributarios vigentes, o null sin ninguno) con su
    estado (`pendiente` sin saldos; `parcial` por revisar: `conciliada` la decide el bloque 5) y, como en los demás
    ámbitos con detalle, sus líneas en `cuentas[]` con `falta` y `sobra` (apertura.evaluar les aplica la misma regla
    A ≤ I + J). Lo que validar bloquea (`detalle_excede`, `detalle_otra_naturaleza`) se añade a las causas."""
    if 'tributario' in no_aplican:
        return _ambito(NO_APLICA, [], saldos_anteriores=None, falta=None, sobra=None, cuentas=[])
    tributario = AuxiliarApertura.objects.filter(apertura=base, naturaleza='tributario', estado=VIGENTE).aggregate(
        total=Sum('saldo_inicial'))['total'] if base is not None else None
    if tributario is None:
        estado, causas = PENDIENTE, [_causa('tributario_sin_saldos')]
    else:
        estado, causas = PARCIAL, [_causa('tributario_por_revisar')]
    causas.extend(_no_concilian(NOMBRE['tributario'], lineas))
    falta, sobra = _faltas(lineas)
    return _ambito(estado, causas, saldos_anteriores=_importe(tributario), falta=falta, sobra=sobra,
                   cuentas=[linea.salida('tributario') for linea in lineas])


def de_la_empresa(inicio, vigente, en_preparacion, hoy, base=None):
    """`cobertura` de GET /contabilidad/api/apertura/ (forma de la especificación, Parte B): los ámbitos (`ambitos_de`) y,
    al final, los períodos del año en curso en su forma corta."""
    return {**ambitos_de(inicio, vigente, en_preparacion, base), 'periodos': _periodos(inicio, hoy)}


def _periodos(inicio, hoy):
    """Los meses del año en curso desde `contabilidad_desde`, con lo declarado de cada ámbito o `sin_cobertura`."""
    if inicio is None or inicio.contabilidad_desde > hoy:
        return []
    desde = inicio.contabilidad_desde.month if inicio.contabilidad_desde.year == hoy.year else 1
    declarados = {(c.mes, c.ambito): c for c in CoberturaPeriodo.objects.filter(anio=hoy.year, mes__gte=desde)}
    periodos = []
    for mes in range(desde, hoy.month + 1):
        ambitos = {}
        for ambito in AMBITOS_POR_MES:
            fila = declarados.get((mes, ambito))
            ambitos[ambito] = {'estado': fila.estado if fila is not None else SIN_COBERTURA,
                               'fuente_tipo': fila.fuente_tipo if fila is not None else None,
                               'declarado_por': fila.declarado_por_nombre or None if fila is not None else None,
                               'declarado_en': fila.declarado_en.isoformat() if fila is not None else None}
        periodos.append({'mes': f'{hoy.year}-{mes:02d}', 'ambitos': ambitos})
    return periodos


# Bloqueos de apertura.evaluar a los que el gancho añade la diferencia de cada línea que nombran.
CON_DIFERENCIA = ('auxiliar_no_concilia', 'auxiliar_incompleto')


def _diferencia_en_la_validacion(fila, ev):
    """La diferencia de una línea con lo que apertura.evaluar ya leyó (`ev.filas`, `ev.auxiliares`, `ev.ajustes`)."""
    detallado = ev.auxiliares.get(fila['id'], (CERO, 0, frozenset()))[0]
    importe = importe_de(fila['debe'], fila['haber'])
    ajustes = (ev.ajustes or {}).get(fila['cuenta_id'], CERO)
    return {'linea_id': fila['id'], 'cuenta': {'id': fila['cuenta_id'], 'codigo': fila['cuenta__codigo']},
            'importe': _importe(importe), 'ajustes': _importe(ajustes), 'detallado': _importe(detallado),
            'diferencia': _importe(None if importe is None else importe + ajustes - detallado)}


def evaluar_apertura(ev):
    """Gancho de apertura.evaluar (core/contabilidad/ganchos.py, EVALUAR; `ev` es un ganchos.Evaluando). P3 no añade
    bloqueos ni advertencias: los de la regla «auxiliar ≤ cuenta» ya los decide apertura.evaluar (lo que sobra o es de otra
    naturaleza, el bloqueo `auxiliar_no_concilia`; lo que falta, la advertencia `auxiliar_incompleto`, que al confirmar es
    bloqueo para las líneas sin aceptar; el importe desconocido, `importe_pendiente`) y repetirlos los contaría dos veces.
    Lo que añade es la diferencia: a cada bloqueo `auxiliar_no_concilia` o `auxiliar_incompleto` con `lineas`, la clave
    `cuentas` = `[{"linea_id", "cuenta": {"id", "codigo"}, "importe", "ajustes", "detallado", "diferencia"}]` (I, J, A e
    I + J − A de cada línea que nombra), que sale también arriba del 409 de enviar y de confirmar cuando es el primero. Solo
    añade esa clave (no cambia las que hay, ni las advertencias, que tienen su forma fija) y no consulta nada. La cobertura
    entera de cada cuenta de control va en `cobertura.<ámbito>.cuentas[]` de validar."""
    por_id = {fila['id']: fila for fila in ev.filas}
    for bloqueo in ev.bloqueos:
        if bloqueo['codigo'] in CON_DIFERENCIA and bloqueo.get('lineas') and 'cuentas' not in bloqueo:
            bloqueo['cuentas'] = [_diferencia_en_la_validacion(por_id[i], ev) for i in bloqueo['lineas'] if i in por_id]


# ---------------------------------------------------------------- por mes: hechos, declaración y contraste

FUENTES_TIPO = ('aplicacion', 'asientos_importados', 'asientos_manuales', 'documentos_importados', 'otra')
DE_ASIENTOS = ('asientos_importados', 'asientos_manuales')
ESTADOS_DECLARABLES = (PENDIENTE, PARCIAL, CONCILIADA)
FUENTE_MAX, CAUSA_MAX, CAUSAS_MAX = 200, 200, 20
ANIO_MIN, ANIO_MAX = 2000, 2100
# Los hechos de la especificación, en su orden; los que ningún bloque registró todavía valen None (desconocido).
HECHOS_ORDEN = ('asientos', 'aplicaciones_sin_contabilizar', 'documentos_reconstruccion', 'asientos_importados',
                'lotes_sin_terminar', 'con_error', 'excepciones_pendientes')
# hecho → ámbitos en los que, si es mayor que cero, contradice declarar el mes `conciliada`.
CONTRADICEN = {
    'aplicaciones_sin_contabilizar': ('contabilidad', 'cartera'),
    'excepciones_pendientes': ('contabilidad',),
    'lotes_sin_terminar': ('documentos',),
    'con_error': ('documentos',),
}
TEXTOS_PERIODO = {
    'anio': f'Indica el año con cuatro cifras ({ANIO_MIN} a {ANIO_MAX}).',
    'mes': 'Indica el mes como AAAA-MM.',
    'mes_anterior_al_corte': 'El mes {mes} termina el día del corte ({corte:%d/%m/%Y}) o antes: lo que llega hasta el corte '
                             'lo cubre la apertura.',
    'mes_futuro': 'El mes {mes} todavía no empieza.',
    'ambito': 'Elige un ámbito: contabilidad, documentos, cartera, inventario o bancos.',
    'estado': 'Elige el estado: pendiente, parcial o conciliada.',
    'fuente_tipo': 'Elige el tipo de fuente: la aplicación, asientos importados, asientos manuales, documentos importados u '
                   'otra.',
    'fuente': 'Escribe la fuente como texto.',
    'fuente_larga': f'La fuente admite hasta {FUENTE_MAX} caracteres.',
    'causas': 'Envía las causas como una lista de textos.',
    'causa': 'Cada causa es un texto que no puede quedar vacío.',
    'causa_larga': f'Cada causa admite hasta {CAUSA_MAX} caracteres.',
    'demasiadas_causas': f'Escribe hasta {CAUSAS_MAX} causas.',
    'caracteres_de_control': 'Quita los caracteres de control o no válidos de este texto (suelen llegar al copiarlo de otro '
                             'programa).',
    'version_falta': 'Falta la versión de la cobertura de este mes que estás cambiando (0 si todavía no se declaró): '
                     'vuelve a cargarla e inténtalo de nuevo.',
    'version': 'Otra persona cambió la cobertura de este mes mientras la editabas: revisa cómo quedó y vuelve a intentarlo.',
    'periodo_con_pendientes': 'Lo registrado en {mes} contradice declarar {nombre} conciliada: {textos}',
    # lo que contradice una declaración `conciliada`
    'aplicaciones_sin_contabilizar': 'Hay {n} cobro(s), pago(s) o descargo(s) sobre saldos iniciales del mes sin contabilizar.',
    'excepciones_pendientes': 'Hay {n} expediente(s) del mes con una excepción sin resolver.',
    'lotes_sin_terminar': 'Hay {n} lote(s) de importación del mes sin terminar.',
    'con_error': 'Hay {n} fila(s) importadas del mes con error.',
    'asientos': 'La fuente declarada son asientos y el mes no tiene ninguno en el libro.',
}
HECHOS = {}


def registrar_hecho(codigo):
    """Decorador: registra la función como el hecho `codigo`. La función recibe `(desde, hasta)` (fechas) y devuelve
    `{(anio, mes): cantidad}` con una consulta agregada. Los bloques siguientes registran los suyos."""
    def decorar(funcion):
        if codigo in HECHOS:
            raise ValueError(f'El hecho {codigo} ya está registrado.')
        HECHOS[codigo] = funcion
        return funcion
    return decorar


def _por_mes(consulta, campo):
    return {(f['a'], f['m']): f['n'] for f in consulta.annotate(a=ExtractYear(campo), m=ExtractMonth(campo))
            .values('a', 'm').annotate(n=Count('id')).order_by()}


@registrar_hecho('asientos')
def _asientos(desde, hasta):
    """Asientos vigentes del libro en el mes: ni la apertura ni los reversos ni lo reversado."""
    from core.contabilidad.models import Asiento
    return {(f['anio'], f['mes']): f['n'] for f in Asiento.objects.filter(
        fecha__gte=desde, fecha__lte=hasta, reversado_por__isnull=True).exclude(tipo__in=('apertura', 'reverso'))
        .values('anio', 'mes').annotate(n=Count('id')).order_by()}


@registrar_hecho('aplicaciones_sin_contabilizar')
def _aplicaciones_sin_contabilizar(desde, hasta):
    """Cobros, pagos y descargos vigentes del mes cuyo expediente no está confirmado (la causa del mismo nombre del registro
    de provisionalidad, por mes)."""
    from core.contabilidad.modelos_libro import CONFIRMADO
    from core.contabilidad.models import AplicacionAuxiliar, Contabilizacion
    contabilizada = Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar', origen_id=OuterRef('pk'),
                                                   evento='registro', estado=CONFIRMADO)
    return _por_mes(AplicacionAuxiliar.objects.filter(estado=VIGENTE, fecha__gte=desde, fecha__lte=hasta)
                    .filter(~Exists(contabilizada)), 'fecha')


@registrar_hecho('documentos_reconstruccion')
def _documentos_reconstruccion(desde, hasta):
    """Documentos importados del mes (por su emisión) destinados a la reconstrucción (Parte F)."""
    from core.contabilidad.models import VinculoHistorico
    return _por_mes(VinculoHistorico.objects.filter(estado=VIGENTE, destino='reconstruccion', fecha_emision__gte=desde,
                                                    fecha_emision__lte=hasta), 'fecha_emision')


@registrar_hecho('excepciones_pendientes')
def _excepciones_pendientes(desde, hasta):
    """Expedientes de contabilización del mes con una excepción sin resolver (`con_excepcion`)."""
    from core.contabilidad.models import Contabilizacion
    return _por_mes(Contabilizacion.objects.filter(estado='con_excepcion', fecha_contable__gte=desde,
                                                   fecha_contable__lte=hasta), 'fecha_contable')


def _ultimo_dia(anio, mes):
    return (date(anio, mes, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def hechos(desde, hasta):
    """`{(anio, mes): {codigo: cantidad | None}}` de los meses de [desde, hasta]: una consulta agregada por hecho
    registrado; los de la especificación que nadie registró todavía, None (desconocido, nunca cero)."""
    por_hecho = {codigo: funcion(desde, hasta) for codigo, funcion in HECHOS.items()}
    orden = list(HECHOS_ORDEN) + [codigo for codigo in HECHOS if codigo not in HECHOS_ORDEN]
    salida, anio, mes = {}, desde.year, desde.month
    while (anio, mes) <= (hasta.year, hasta.month):
        salida[(anio, mes)] = {codigo: por_hecho[codigo].get((anio, mes), 0) if codigo in por_hecho else None
                               for codigo in orden}
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return salida


def contradicciones(ambito, fuente_tipo, hechos_del_mes, anio, mes, inicio):
    """Lo que contradice declarar `conciliada` el ámbito en ese mes (Parte C, regla 8): `[{"codigo", "texto",
    "cantidad"?}]`. Un hecho del ámbito mayor que cero (CONTRADICEN), ningún asiento si la fuente declarada son asientos
    y, en la contabilidad, las causas `motor_pendiente` del registro de provisionalidad (mientras la operación posterior
    al corte no se contabilice, ningún mes de la contabilidad está completo; el bloque 3 la retira)."""
    salida = []
    for codigo, ambitos in CONTRADICEN.items():
        cantidad = hechos_del_mes.get(codigo)
        if ambito in ambitos and cantidad:
            salida.append({'codigo': codigo, 'texto': TEXTOS_PERIODO[codigo].format(n=cantidad), 'cantidad': cantidad})
    if fuente_tipo in DE_ASIENTOS and hechos_del_mes.get('asientos') == 0:
        salida.append({'codigo': 'asientos', 'texto': TEXTOS_PERIODO['asientos'], 'cantidad': 0})
    if ambito == 'contabilidad':
        _, _, causas = reportes.provisionalidad('cobertura', date(anio, mes, 1), _ultimo_dia(anio, mes),
                                                solo=('motor_pendiente',), inicio=inicio)
        salida.extend(causas)
    return salida


def _meses(inicio, anio, hoy):
    """Los meses declarables del año: desde el de `contabilidad_desde` (en `saldos`, el primero posterior al corte; en
    `historial`, el primero del rango) hasta el mes en curso. Vacío sin inicio."""
    if inicio is None or anio < inicio.contabilidad_desde.year or anio > hoy.year:
        return []
    desde = inicio.contabilidad_desde.month if anio == inicio.contabilidad_desde.year else 1
    hasta = hoy.month if anio == hoy.year else 12
    return list(range(desde, hasta + 1))


def _instante(valor):
    return valor.isoformat() if valor is not None else None


def dict_declaracion(fila, ambito, hechos_del_mes, anio, mes, inicio):
    """Un ámbito de un mes: lo declarado (o `sin_cobertura`), sus hechos y lo que hoy contradiría (o contradice) declararlo
    conciliado (`contradicen`, códigos)."""
    fuente_tipo = fila.fuente_tipo if fila is not None else None
    contra = contradicciones(ambito, fuente_tipo, hechos_del_mes, anio, mes, inicio)
    if fila is None:
        return {'estado': SIN_COBERTURA, 'fuente_tipo': None, 'fuente': None, 'causas': [], 'hechos': hechos_del_mes,
                'contradicen': [c['codigo'] for c in contra], 'declarado_por': None, 'declarado_en': None, 'version': None}
    return {'estado': fila.estado, 'fuente_tipo': fila.fuente_tipo, 'fuente': fila.fuente, 'causas': list(fila.causas or []),
            'hechos': hechos_del_mes, 'contradicen': [c['codigo'] for c in contra],
            'declarado_por': fila.declarado_por_nombre or None, 'declarado_en': _instante(fila.declarado_en),
            'version': fila.version}


def periodos_del_anio(inicio, anio, hoy):
    """Los meses declarables del año con sus cinco ámbitos (`dict_declaracion`). Una consulta de lo declarado y una por
    hecho registrado, para todo el año."""
    meses = _meses(inicio, anio, hoy)
    if not meses:
        return []
    declarados = {(c.mes, c.ambito): c for c in CoberturaPeriodo.objects.filter(anio=anio, mes__gte=meses[0],
                                                                                mes__lte=meses[-1])}
    del_rango = hechos(date(anio, meses[0], 1), _ultimo_dia(anio, meses[-1]))
    return [{'mes': f'{anio}-{mes:02d}',
             'ambitos': {ambito: dict_declaracion(declarados.get((mes, ambito)), ambito, del_rango[(anio, mes)], anio, mes,
                                                  inicio) for ambito in AMBITOS_POR_MES}}
            for mes in meses]


def _no_aplican(base):
    """La declaración de los ámbitos que no aplican, con quién y cuándo (los fija confirmar; en preparación, null)."""
    if base is None:
        return []
    return [{'ambito': d.get('ambito'), 'nota': d.get('nota', ''), 'declarado_por': d.get('declarado_por'),
             'declarado_en': d.get('declarado_en')} for d in base.ambitos_no_aplican or [] if isinstance(d, dict)]


def _anio(valor, hoy, errores):
    if valor in (None, ''):
        return hoy.year
    texto = str(valor).strip()
    if not (texto.isascii() and texto.isdigit() and len(texto) == 4 and ANIO_MIN <= int(texto) <= ANIO_MAX):
        errores.agregar('anio', TEXTOS_PERIODO['anio'])
        return None
    return int(texto)


def capacidades_de(request, inicio):
    """`{"declarar", "conciliar"}`: permiso, licencia (con el plan vencido, solo consulta) e inicio configurado.
    `conciliar`: declarar `conciliada` y cambiar un mes y ámbito ya declarado `conciliada` (sin él, ese mes es de solo
    lectura)."""
    from core.contabilidad import apertura as servicio
    declarar = (inicio is not None and not cap.licencia(request)['solo_consulta'] and cap.tiene(request, servicio.PREPARAR))
    return {'declarar': declarar, 'conciliar': declarar and cap.tiene(request, servicio.CONFIRMAR)}


def consultar(request, parametros):
    """GET /contabilidad/api/apertura/cobertura/?anio= (sin `anio`, el año en curso): `{"anio", "configuracion",
    "ambitos" (como `cobertura` de GET apertura/, sin los períodos), "no_aplican", "periodos", "sin_cobertura",
    "capacidades"}`. `sin_cobertura`: los meses del año en los que no se declaró ningún ámbito."""
    from core.contabilidad import apertura as servicio   # diferido: apertura importa este módulo
    hoy = inicio_contable.hoy()
    errores = api.Errores()
    anio = _anio(parametros.get('anio'), hoy, errores)
    errores.comprobar()
    inicio = InicioContable.objects.first()
    en_preparacion, vigente = servicio.actuales()
    periodos = periodos_del_anio(inicio, anio, hoy)
    return {'anio': anio, 'configuracion': inicio_contable.dict_configuracion(inicio),
            'ambitos': ambitos_de(inicio, vigente, en_preparacion), 'no_aplican': _no_aplican(vigente or en_preparacion),
            'periodos': periodos,
            'sin_cobertura': [p['mes'] for p in periodos
                              if all(a['estado'] == SIN_COBERTURA for a in p['ambitos'].values())],
            'capacidades': capacidades_de(request, inicio)}


def _texto(valor):
    if valor is None:
        return ''
    if not isinstance(valor, str):
        return None
    return ' '.join(valor.split())


def _leer_mes(valor, errores):
    texto = valor.strip() if isinstance(valor, str) else ''
    partes = texto.split('-')
    if (len(texto) == 7 and len(partes) == 2 and all(p.isascii() and p.isdigit() for p in partes)
            and ANIO_MIN <= int(partes[0]) <= ANIO_MAX and 1 <= int(partes[1]) <= 12):
        return int(partes[0]), int(partes[1])
    errores.agregar('mes', TEXTOS_PERIODO['mes'])
    return None


def _leer_texto(datos, campo, maximo, errores, texto_largo):
    from core.contabilidad import apertura as servicio
    valor = _texto(datos.get(campo))
    if valor is None:
        errores.agregar(campo, TEXTOS_PERIODO[campo])
        return ''
    if len(valor) > maximo:
        errores.agregar(campo, texto_largo)
    elif servicio.con_control(valor):
        errores.agregar(campo, TEXTOS_PERIODO['caracteres_de_control'])
    return valor


def _leer_causas(valor, errores):
    from core.contabilidad import apertura as servicio
    if valor is None:
        return []
    if not isinstance(valor, list):
        errores.agregar('causas', TEXTOS_PERIODO['causas'])
        return []
    if len(valor) > CAUSAS_MAX:
        errores.agregar('causas', TEXTOS_PERIODO['demasiadas_causas'])
        return []
    causas = []
    for i, causa in enumerate(valor):
        texto = _texto(causa)
        if not texto:
            errores.agregar(f'causas.{i}', TEXTOS_PERIODO['causa'])
        elif len(texto) > CAUSA_MAX:
            errores.agregar(f'causas.{i}', TEXTOS_PERIODO['causa_larga'])
        elif servicio.con_control(texto):
            errores.agregar(f'causas.{i}', TEXTOS_PERIODO['caracteres_de_control'])
        else:
            causas.append(texto)
    return causas


def _leer_version(datos, errores):
    """La versión de la declaración que se cambia: 0 (o null) si el mes todavía no tiene declaración de ese ámbito."""
    if 'version' not in datos:
        errores.agregar('version', TEXTOS_PERIODO['version_falta'])
        return None
    valor = datos.get('version')
    if valor is None:
        return 0
    if isinstance(valor, str) and valor.strip().isascii() and valor.strip().isdigit() and len(valor.strip()) <= 9:
        return int(valor.strip())
    if isinstance(valor, int) and not isinstance(valor, bool) and 0 <= valor < 10 ** 9:
        return valor
    errores.agregar('version', TEXTOS_PERIODO['version_falta'])
    return None


def declarar(request, datos):
    """POST /contabilidad/api/apertura/cobertura/ `{empresa, version, mes: "AAAA-MM", ambito, estado, fuente_tipo, fuente?,
    causas?}`: declara la cobertura de un mes y un ámbito (`add_apertura`; `conciliada` exige además
    `change_confirmacion_apertura`, y también cambiar a otro estado un mes y ámbito ya declarado `conciliada`). Devuelve
    `{"mes", "ambito", "declaracion", "periodo"}` (el mes entero, como en GET).

    Negativas, en el orden de la decisión común 6: permiso (403) → inicio sin configurar (409 `datos_por_completar`) → mes,
    ámbito o estado que no se pueden leer o un mes que no se declara (400: el que termina el día del corte o antes, el que
    todavía no empieza) → versión (409 `version`, con el mes como está) → permiso para deshacer una conciliación (403, con
    la versión leída: quien la pide ve el mes conciliado) → conflicto: `conciliada` con hechos que la contradicen (409
    `periodo_con_pendientes` `{hechos, contradicen, causas_detalle}`) → el resto de la validación (400). Con el candado del
    libro (los hechos que se contrastan no cambian mientras se declara) y la fila del mes bloqueada. Cada declaración sube
    la versión, guarda autor y hora y deja la auditoría `cobertura_declarada` con lo anterior. Sin clave: la versión hace de
    guarda (un reintento tras un éxito perdido recibe 409 `version` con lo declarado)."""
    from core.contabilidad import apertura as servicio
    api.exigir_permiso(request, servicio.PREPARAR)
    errores = api.Errores()
    mes_leido = _leer_mes(datos.get('mes'), errores)
    ambito, estado, fuente_tipo = datos.get('ambito'), datos.get('estado'), datos.get('fuente_tipo')
    if ambito not in AMBITOS_POR_MES:
        errores.agregar('ambito', TEXTOS_PERIODO['ambito'])
    if estado not in ESTADOS_DECLARABLES:
        errores.agregar('estado', TEXTOS_PERIODO['estado'])
    if estado == CONCILIADA:
        api.exigir_permiso(request, servicio.CONFIRMAR)
    hoy = inicio_contable.hoy()
    with inicio_contable.libro() as inicio:   # sin inicio: 409 datos_por_completar
        if mes_leido is not None:
            anio, mes = mes_leido
            texto_mes = f'{anio}-{mes:02d}'
            if _ultimo_dia(anio, mes) <= inicio.fecha_corte:
                errores.agregar('mes', TEXTOS_PERIODO['mes_anterior_al_corte'].format(mes=texto_mes, corte=inicio.fecha_corte))
            elif date(anio, mes, 1) > hoy:
                errores.agregar('mes', TEXTOS_PERIODO['mes_futuro'].format(mes=texto_mes))
        if errores:   # sin un mes, un ámbito y un estado válidos no hay nada con qué comparar la versión ni los hechos
            errores.comprobar()
        if fuente_tipo not in FUENTES_TIPO:
            errores.agregar('fuente_tipo', TEXTOS_PERIODO['fuente_tipo'])
        fuente = _leer_texto(datos, 'fuente', FUENTE_MAX, errores, TEXTOS_PERIODO['fuente_larga'])
        causas = _leer_causas(datos.get('causas'), errores)
        version = _leer_version(datos, errores)
        fila = CoberturaPeriodo.objects.select_for_update().filter(ambito=ambito, anio=anio, mes=mes).first()
        del_mes = hechos(date(anio, mes, 1), _ultimo_dia(anio, mes))[(anio, mes)]
        if version is not None and version != (fila.version if fila is not None else 0):
            raise api.ErrorApi('version', TEXTOS_PERIODO['version'], 409, periodo=_dict_mes(anio, mes, del_mes, inicio))
        if fila is not None and fila.estado == CONCILIADA and estado != CONCILIADA:
            api.exigir_permiso(request, servicio.CONFIRMAR)   # deshacer una conciliación pide lo mismo que declararla
        if estado == CONCILIADA:
            contra = contradicciones(ambito, fuente_tipo if fuente_tipo in FUENTES_TIPO else None, del_mes, anio, mes, inicio)
            if contra:
                raise api.ErrorApi('periodo_con_pendientes', TEXTOS_PERIODO['periodo_con_pendientes'].format(
                    mes=texto_mes, nombre=NOMBRE_POR_MES[ambito], textos=' '.join(c['texto'] for c in contra)), 409,
                    mes=texto_mes, ambito=ambito, hechos=del_mes, contradicen=[c['codigo'] for c in contra],
                    causas_detalle=contra)
        errores.comprobar()
        por_id, por_nombre = inicio_contable.autor(request)
        anterior = ({'estado': fila.estado, 'fuente_tipo': fila.fuente_tipo, 'version': fila.version}
                    if fila is not None else None)
        cambios = {'estado': estado, 'fuente_tipo': fuente_tipo, 'fuente': fuente, 'causas': causas,
                   'declarado_por_id': por_id, 'declarado_por_nombre': por_nombre, 'declarado_en': timezone.now()}
        if fila is None:
            try:
                with transaction.atomic():
                    fila = CoberturaPeriodo.objects.create(ambito=ambito, anio=anio, mes=mes, version=1, **cambios)
            except IntegrityError:   # otra declaración del mismo mes y ámbito entró a la vez (sin candado, solo en teoría)
                raise api.ErrorApi('version', TEXTOS_PERIODO['version'], 409,
                                   periodo=_dict_mes(anio, mes, del_mes, inicio)) from None
        else:
            for campo, valor in cambios.items():
                setattr(fila, campo, valor)
            fila.version += 1
            fila.save(update_fields=[*cambios, 'version'])
        audit(request, 'cobertura_declarada', company=request.company, mes=texto_mes, ambito=ambito, estado=estado,
              fuente_tipo=fuente_tipo, version=fila.version, anterior=anterior)
        periodo = _dict_mes(anio, mes, del_mes, inicio)
    return {'mes': texto_mes, 'ambito': ambito, 'declaracion': periodo['ambitos'][ambito], 'periodo': periodo}


def _dict_mes(anio, mes, del_mes, inicio):
    """Un mes con sus cinco ámbitos, como un elemento de `periodos` de GET: una consulta de lo declarado."""
    declarados = {c.ambito: c for c in CoberturaPeriodo.objects.filter(anio=anio, mes=mes)}
    return {'mes': f'{anio}-{mes:02d}',
            'ambitos': {ambito: dict_declaracion(declarados.get(ambito), ambito, del_mes, anio, mes, inicio)
                        for ambito in AMBITOS_POR_MES}}
