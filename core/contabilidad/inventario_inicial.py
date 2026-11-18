"""Inventario inicial de la apertura contable (bloque 2, Parte C regla 5; corte 2): saldo por cantidad × costo, avisos de
conciliación con el kardex y con el stock, y los saldos iniciales del kardex al confirmar con `reiniciar_kardex`.
`Product.stock` no se toca nunca.

Paquete P2 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Los dos ganchos
que apertura.py ya llama (core/contabilidad/ganchos.py) se rellenan aquí, sin editar apertura.py. Las inserciones por
lotes están permitidas aquí (lotes.MODULOS_CON_LOTES).

Cómo se carga y cómo se cruza («inventario sin duplicación»):

- El detalle de la línea de inventario son auxiliares `inventario` (producto, almacén, cantidad, costo unitario) con
  `saldo_inicial = redondear(cantidad × costo_unitario)` (`saldo_inicial`, la regla que usa quien los crea). El mismo
  producto y almacén dos veces lo rechaza la base (UNIQUE `auxiliar_apertura_producto_unico`). La aplicación lleva un
  solo stock por producto: los almacenes se suman (Σ cantidad, Σ saldo) y son una etiqueta del detalle.
- `solo_conciliar` (por defecto): la apertura no escribe en el kardex. Validar, enviar y confirmar comparan, por producto,
  con un `kardex.cargar` por lote de productos: `kardex_difiere` (cantidad y valor iniciales frente al kardex a la fecha
  de corte) y `stock_no_concilia` (el stock de hoy frente a lo inicial más los movimientos del kardex desde
  `contabilidad_desde` que no son saldo inicial: una venta posterior al corte no da aviso; un stock que suma otra vez una
  compra registrada con fecha anterior al corte, sí). El kardex y el stock fechan una compra por su registro
  (`date_joined`, por defecto el día en que se registra), no por su emisión: una compra emitida hasta el corte y
  registrada después, que es lo normal, entra en los movimientos posteriores y sube el esperado igual que el stock, así
  que esas dos no la ven. La ve `compra_anterior_al_corte` (en los dos modos): si esa mercadería ya está en el inventario
  inicial, está contada dos veces. Son advertencias: la diferencia la resuelve quien sabe, con el ajuste de stock que ya
  existe o corrigiendo la compra o el detalle.
- `reiniciar_kardex` (decisión expresa): al confirmar, **un** `MovimientoManual` `saldo_inicial` por producto (cantidad =
  Σ almacenes; costo = Σ saldo / cantidad, seis decimales) con fecha `contabilidad_desde` y la clave reservada
  `apertura-<apertura>-<producto>`. El kardex cuenta desde el último saldo inicial (kardex.calcular): por eso un saldo
  inicial manual vigente con fecha ≥ `contabilidad_desde` bloquea (`saldo_inicial_posterior`): el de la apertura no
  tendría efecto (con su propio texto si ese saldo lo registró otra apertura, que no se anula desde el kardex). Repetir
  no añade: la clave es única por empresa y `AuxiliarApertura.movimiento_kardex` queda con el movimiento creado. Un saldo
  inicial manual del kardex se registra con el candado del libro (servicios.registrar), así que no entra entre la
  validación de confirmar y estos movimientos.
- El prefijo `apertura-` es de este flujo: servicios.registrar rechaza una clave nueva que empiece así (400 `clave`). De
  una apertura es solo la forma exacta `apertura-<apertura>-<producto>` con el producto del movimiento
  (servicios.apertura_de; `movimientos_de` con la misma regla): servicios.anular responde 409 `movimiento_de_apertura` y
  los anula `anular_del_kardex` (reversar o sustituir la apertura, Parte E). Una clave antigua que solo empieza por
  `apertura-` (la API las aceptaba antes: `apertura-conteo-marzo`) es un saldo manual, que se anula desde el kardex.

Funciones para otros paquetes: `saldo_inicial` (P1, al crear un auxiliar de inventario), `conciliacion` (la misma
comparación después de confirmar: cobertura y reconciliación), `movimientos_de`, `anular_del_kardex` (P12: reversar y
sustituir) y `saldos_sin_efecto` (P3: un saldo inicial de la apertura anulado o reemplazado deja la cobertura `parcial`)."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import CharField, F, OuterRef, Subquery, Value
from django.db.models.functions import Cast, Concat
from django.utils import timezone

from core.contabilidad import api, kardex, lotes
from core.contabilidad.modelos_apertura import VIGENTE
from core.contabilidad.models import MOTIVO_MAX, NOTA_MAX, AuxiliarApertura, MovimientoManual
from core.contabilidad.servicios import PREFIJO_APERTURA, apertura_de
from core.tenancy.models import audit

INVENTARIO = 'inventario'
SOLO_CONCILIAR, REINICIAR_KARDEX = 'solo_conciliar', 'reiniciar_kardex'
PREFIJO = PREFIJO_APERTURA   # `apertura-`: reservado en el kardex (servicios.registrar y servicios.anular)
CERO = Decimal('0')
CENTAVO = Decimal('0.01')

TEXTOS = {
    'saldo_inicial_posterior': '{n} producto(s) del inventario inicial tienen en el kardex un saldo inicial registrado a mano '
                               'desde el {desde:%d/%m/%Y}: el kardex cuenta desde el último, así que el de la apertura no '
                               'tendría efecto. Anúlalo en el kardex o elige «solo conciliar».',
    'saldo_inicial_posterior_de_otra_apertura': '{n} producto(s) del inventario inicial tienen en el kardex un saldo inicial '
                                                'de otra apertura contable desde el {desde:%d/%m/%Y}: el kardex cuenta '
                                                'desde el último, así que el de esta no tendría efecto. Ese saldo no se '
                                                'anula desde el kardex, sino reversando o sustituyendo la apertura que lo '
                                                'registró; o elige «solo conciliar».',
    'producto_no_inventariado_bloqueo': '{n} producto(s) del inventario inicial ya no existen en la empresa o no son '
                                        'inventariados: con «reiniciar el kardex» no se puede registrar su saldo inicial. '
                                        'Corrige el detalle o elige «solo conciliar».',
    'producto_no_inventariado': '{n} producto(s) del inventario inicial ya no existen en la empresa o no son inventariados: '
                                'no se comparan con el kardex ni con el stock.',
    'kardex_difiere_solo_conciliar': '{n} producto(s) del inventario inicial no coinciden con el kardex al {corte:%d/%m/%Y}. '
                                     'Con «solo conciliar» la apertura no cambia el kardex: revisa cada uno, o elige '
                                     '«reiniciar el kardex» para que el kardex parta del inventario inicial.',
    'kardex_difiere_reiniciar_kardex': '{n} producto(s) del inventario inicial no coinciden con el kardex al '
                                       '{corte:%d/%m/%Y}: al confirmar, el saldo inicial de la apertura reemplaza en el '
                                       'kardex a lo anterior desde el {desde:%d/%m/%Y}.',
    'kardex_difiere_producto': '{codigo}: la apertura trae {cantidad} unidad(es) por {valor} y el kardex al corte '
                               '{kardex_cantidad} unidad(es) por {kardex_valor}.',
    'stock_no_concilia': 'El stock de hoy de {n} producto(s) no es el inventario inicial más los movimientos del kardex desde '
                         'el {desde:%d/%m/%Y}: revisa cada diferencia y, si es real, regístrala con un ajuste de stock. '
                         'La apertura no cambia el stock.',
    'stock_no_concilia_producto': '{codigo}: el stock difiere en {unidades} unidad(es) de lo esperado (inicial {inicial}, '
                                  'movimientos desde el corte {posteriores}, esperado {esperado}, stock {stock}): si la '
                                  'diferencia es real, regístrala con un ajuste de stock por {unidades} unidad(es).',
    'compra_anterior_al_corte': '{n} producto(s) del inventario inicial tienen compras emitidas hasta el {corte:%d/%m/%Y} y '
                                'registradas desde el {desde:%d/%m/%Y}: el kardex y el stock las cuentan después del corte. '
                                'Si esa mercadería ya está en el inventario inicial, está contada dos veces: corrige la '
                                'compra o el inventario inicial antes de confirmar.',
    'compra_anterior_al_corte_reiniciar_kardex': ' Con «reiniciar el kardex», el kardex las sumará al saldo inicial de la '
                                                 'apertura.',
    'compra_anterior_al_corte_producto': '{codigo}: {compras} después del corte: si esa mercadería ya está en el inventario '
                                         'inicial, está contada dos veces.',
    'compra_anterior_al_corte_compra': 'la compra {numero} emitida el {emision} y registrada el {registro} suma {cantidad} '
                                       'unidad(es)',
    'compra_anterior_al_corte_producto_reiniciar_kardex': ' El kardex {la} sumará al saldo inicial.',
    'un_solo_almacen': 'La aplicación lleva un solo stock por producto: {n} producto(s) del inventario inicial vienen en '
                       'varios almacenes, que se suman en el kardex y en la comparación con el stock (el almacén queda '
                       'como etiqueta del detalle).',
    'kardex_clave_ocupada': 'La clave reservada del saldo inicial del kardex de un producto ya está usada por otro '
                            'movimiento: no se confirmó nada. Revisa el kardex del producto.',
    'documento': 'Apertura contable al {corte:%d/%m/%Y}',
    'nota': 'Saldo inicial de la apertura contable {apertura} (almacenes: {almacenes}).',
}


def _texto_importe(valor):
    return f'{valor:.2f}' if valor is not None else None


def _formato(valor):
    """Un importe para un texto: con dos decimales, o «sin costo conocido»."""
    return _texto_importe(valor) if valor is not None else 'sin costo conocido'


def saldo_inicial(cantidad, costo_unitario):
    """`redondear(cantidad × costo_unitario)` a centavos (cxc.redondear, mitad hacia arriba): el saldo de un auxiliar de
    inventario. La regla de la Parte C (regla 5) para quien crea el detalle (P1, la importación de auxiliares)."""
    from core.pos.cxc import redondear
    return redondear(Decimal(cantidad) * Decimal(str(costo_unitario)))


def prefijo_de(apertura):
    """`apertura-<id>-`: el comienzo de la clave de los saldos iniciales del kardex que crea esa apertura."""
    return f'{PREFIJO}{apertura.pk}-'


def clave_de(apertura, producto_id):
    return f'{prefijo_de(apertura)}{producto_id}'


def _clave_exacta(prefijo, producto):
    """La clave `apertura-<apertura>-<producto>` como expresión: `producto` es la columna del producto (F u OuterRef)."""
    return Concat(Value(prefijo), Cast(producto, output_field=CharField()))


def movimientos_de(apertura):
    """Los MovimientoManual que creó la apertura (vigentes y anulados) en la empresa activa: los de su clave reservada
    exacta, `apertura-<apertura>-<producto>` con el producto del movimiento (la regla de servicios.apertura_de). Una
    clave antigua que solo empieza igual (`apertura-<id>-conteo`) no es de ella."""
    prefijo = prefijo_de(apertura)
    return MovimientoManual.objects.filter(clave__startswith=prefijo, clave=_clave_exacta(prefijo, F('producto_id')))


def _desde(apertura):
    """`contabilidad_desde` de esa apertura: el día siguiente a su corte (en las dos modalidades). En validar no se lee del
    inicio contable: una sustituta con otro corte todavía no lo movió (trampa T2 de corte2.md)."""
    return apertura.fecha_corte + timedelta(days=1)


# ---------------------------------------------------------------- el detalle, por producto

@dataclass
class Producto:
    """Un producto del inventario inicial: sus almacenes sumados (la aplicación tiene un stock por producto)."""
    id: int
    codigo: str
    nombre: str
    cantidad: int = 0
    valor: Decimal = CERO
    almacenes: list = field(default_factory=list)
    auxiliares: list = field(default_factory=list)
    existe: bool = False   # producto inventariado de la empresa activa
    stock: int | None = None

    def dict(self):
        return {'id': self.id, 'codigo': self.codigo, 'nombre': self.nombre}

    @property
    def costo(self):
        """Costo unitario del saldo inicial del kardex: Σ saldo / Σ cantidad, seis decimales."""
        return (self.valor / self.cantidad).quantize(kardex.SEIS, rounding=ROUND_HALF_UP)


def _vigentes(apertura):
    return AuxiliarApertura.objects.filter(apertura=apertura, naturaleza=INVENTARIO, estado=VIGENTE)


def existencias(apertura):
    """`{producto_id: Producto}` del detalle vigente de la apertura, con lo que la empresa activa tiene de cada producto
    (si existe y es inventariado; su stock de hoy). Dos consultas: los auxiliares y los productos (por subconsulta: sin
    lista de ids, valga para 5 000 productos)."""
    from core.pos.models import Product
    productos = {}
    for fila in _vigentes(apertura).order_by('producto_id', 'almacen', 'id').values(
            'id', 'producto_id', 'producto_codigo', 'producto_nombre', 'almacen', 'cantidad', 'saldo_inicial'):
        p = productos.get(fila['producto_id'])
        if p is None:
            p = productos[fila['producto_id']] = Producto(fila['producto_id'], fila['producto_codigo'], fila['producto_nombre'])
        p.cantidad += fila['cantidad']
        p.valor += fila['saldo_inicial']
        p.almacenes.append({'almacen': fila['almacen'], 'cantidad': fila['cantidad'],
                            'valor': _texto_importe(fila['saldo_inicial'])})
        p.auxiliares.append(fila['id'])
    if productos:
        for pk, codigo, nombre, stock in Product.objects.filter(
                pk__in=Subquery(_vigentes(apertura).values('producto_id')), inventoried=True).values_list(
                'pk', 'code', 'name', 'stock'):
            p = productos[pk]
            p.codigo, p.nombre, p.existe, p.stock = codigo, nombre, True, stock
    return productos


def _orden(producto):
    return (producto.codigo, producto.id)


def _sentido(tipo):
    return kardex.TIPOS[tipo][2]


def _compras_anteriores_al_corte(lote, corte, desde, hasta):
    """`{producto_id: [{id, numero, fecha_emision, fecha_registro, cantidad}]}`: las compras de esos productos emitidas
    hasta el corte y registradas desde `contabilidad_desde` (date_joined, la fecha con la que el kardex y el stock las
    cuentan), con las mismas líneas que cuenta kardex.cargar (inventariadas, cantidad > 0). Por registro y por id. Una
    consulta."""
    from core.pos.models import PurchaseDetail
    compras = defaultdict(dict)
    for linea in (PurchaseDetail.objects.filter(
            product_id__in=lote, product__inventoried=True, cant__gt=0, purchase__date_joined__gte=desde,
            purchase__date_joined__lte=hasta, purchase__fecha_emision__lte=corte)
            .select_related('purchase').order_by('purchase__date_joined', 'purchase_id', 'id')):
        compra = linea.purchase
        fila = compras[linea.product_id].get(compra.pk)
        if fila is None:
            fila = compras[linea.product_id][compra.pk] = {
                'id': compra.pk, 'numero': compra.numero_comprobante or f'#{compra.pk}',
                'fecha_emision': compra.fecha_emision.isoformat(), 'fecha_registro': compra.date_joined.isoformat(),
                'cantidad': 0}
        fila['cantidad'] += linea.cant
    return {pk: list(filas.values()) for pk, filas in compras.items()}


def conciliacion(apertura, productos=None, hoy=None):
    """Lo que el inventario inicial dice frente al kardex y al stock, por producto existente: `{producto_id: {"kardex":
    {"cantidad", "valor", "conocido"}, "inicial", "movimientos_posteriores", "esperado", "stock", "diferencia",
    "compras_anteriores_al_corte"}}`. El kardex, a la fecha de corte; los movimientos posteriores, con signo, desde
    `contabilidad_desde` y sin los saldos iniciales; `diferencia` = stock − esperado; `compras_anteriores_al_corte`
    (`[{id, numero, fecha_emision, fecha_registro, cantidad}]`, fechas AAAA-MM-DD): las compras emitidas hasta el corte y
    registradas después, que el kardex y el stock cuentan después del corte (ya están en los movimientos posteriores: si su
    mercadería está en el inventario inicial, está contada dos veces). Un `kardex.cargar` y una lectura de compras por lote
    de productos (lotes.TAMANO_LOTE). Sirve antes de confirmar (los avisos de validar) y después (la cobertura y la
    reconciliación del inventario)."""
    productos = existencias(apertura) if productos is None else productos
    hoy = hoy or timezone.localdate()
    corte, desde = apertura.fecha_corte, _desde(apertura)
    hasta = max(hoy, corte)
    ids = sorted(pk for pk, p in productos.items() if p.existe)
    resultado = {}
    for inicio in range(0, len(ids), lotes.TAMANO_LOTE):
        lote = ids[inicio:inicio + lotes.TAMANO_LOTE]
        movimientos = kardex.cargar(lote, hasta)
        compras = _compras_anteriores_al_corte(lote, corte, desde, hasta)
        for pk in lote:
            p, movs = productos[pk], movimientos.get(pk, [])
            _, al_corte, _ = kardex.calcular([m for m in movs if m['fecha'] <= corte])
            posteriores = sum(_sentido(m['tipo']) * m['cantidad'] for m in movs
                              if m['fecha'] >= desde and m['tipo'] != 'saldo_inicial')
            esperado = p.cantidad + posteriores
            resultado[pk] = {'kardex': {'cantidad': al_corte['cantidad'], 'valor': al_corte['valor'],
                                        'conocido': al_corte['conocido']},
                             'inicial': p.cantidad, 'movimientos_posteriores': posteriores, 'esperado': esperado,
                             'stock': p.stock, 'diferencia': p.stock - esperado,
                             'compras_anteriores_al_corte': compras.get(pk, [])}
    return resultado


def _saldos_iniciales_posteriores(apertura):
    """`(manuales, de_otra_apertura)`, cada uno `{producto_id: [movimiento_id]}`: saldos iniciales vigentes del kardex con
    fecha ≥ `contabilidad_desde` de los productos del detalle, sin contar los que creó esta apertura ni la que sustituye
    (esos los crea y los anula el flujo de la apertura). Los de otra apertura (servicios.apertura_de: la clave exacta que
    escribe una apertura) van aparte, porque no se anulan desde el kardex; una clave antigua que solo empieza por
    «apertura-» es un saldo manual. Una consulta."""
    propias = {apertura.pk, apertura.sustituye_id} - {None}
    consulta = MovimientoManual.objects.filter(
        tipo='saldo_inicial', anulado_en__isnull=True, fecha__gte=_desde(apertura),
        producto_id__in=Subquery(_vigentes(apertura).values('producto_id')))
    manuales, de_otra = defaultdict(list), defaultdict(list)
    for pk, producto_id, clave in consulta.order_by('producto_id', 'id').values_list('pk', 'producto_id', 'clave'):
        origen = apertura_de(clave, producto_id)
        if origen is None:
            manuales[producto_id].append(pk)
        elif origen not in propias:
            de_otra[producto_id].append(pk)
    return manuales, de_otra


def _dia(texto):
    """'AAAA-MM-DD' → 'dd/mm/aaaa' (para los textos)."""
    return f'{date.fromisoformat(texto):%d/%m/%Y}'


# ---------------------------------------------------------------- ganchos

def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando). Solo lee; sin auxiliares de inventario
    no consulta nada.

    - Bloqueos (con `reiniciar_kardex`): `saldo_inicial_posterior` `{productos, movimientos, de_otra_apertura}` (ya
      tiene su lugar en apertura.ORDEN_BLOQUEOS; `de_otra_apertura`: los movimientos de `movimientos` que registró otra
      apertura, con su propio texto, porque no se anulan desde el kardex) y `producto_no_inventariado` `{productos}` (el
      saldo inicial no se podría registrar).
    - Advertencias: `producto_no_inventariado` (en `solo_conciliar`), `kardex_difiere`, `stock_no_concilia`,
      `compra_anterior_al_corte` y `un_solo_almacen`, cada una con `productos: [{producto: {id, codigo, nombre}, …,
      texto}]` (sus cifras por producto, por código)."""
    if not any(INVENTARIO in naturalezas for _, _, naturalezas in ev.auxiliares.values()):
        return
    apertura = ev.apertura
    reiniciar = apertura.inventario_modo == REINICIAR_KARDEX
    productos = existencias(apertura)
    if not productos:
        return
    desde = _desde(apertura)
    faltan = sorted((p for p in productos.values() if not p.existe), key=_orden)
    if faltan:
        ids = sorted(p.id for p in faltan)   # los bloqueos llevan ids, por id; las advertencias, el producto, por código
        if reiniciar:
            ev.bloqueo('producto_no_inventariado', TEXTOS['producto_no_inventariado_bloqueo'].format(n=len(ids)), productos=ids)
        else:
            ev.advertencia('producto_no_inventariado', TEXTOS['producto_no_inventariado'].format(n=len(ids)),
                           productos=[p.dict() for p in faltan])
    if reiniciar:
        manuales, de_otra = _saldos_iniciales_posteriores(apertura)
        if manuales or de_otra:
            textos = [TEXTOS[clave].format(n=len(grupo), desde=desde) for clave, grupo in (
                ('saldo_inicial_posterior', manuales), ('saldo_inicial_posterior_de_otra_apertura', de_otra)) if grupo]
            ev.bloqueo('saldo_inicial_posterior', ' '.join(textos), productos=sorted(set(manuales) | set(de_otra)),
                       movimientos=sorted(m for grupo in (manuales, de_otra) for ms in grupo.values() for m in ms),
                       de_otra_apertura=sorted(m for ms in de_otra.values() for m in ms))

    existentes = sorted((p for p in productos.values() if p.existe), key=_orden)
    cruce = conciliacion(apertura, productos, ev.hoy)
    difieren, sin_conciliar, contadas_dos_veces = [], [], []
    for p in existentes:
        c = cruce[p.id]
        k = c['kardex']
        if k['cantidad'] != p.cantidad or k['valor'] != p.valor:
            difieren.append({'producto': p.dict(), 'apertura': {'cantidad': p.cantidad, 'valor': _texto_importe(p.valor)},
                             'kardex': {'cantidad': k['cantidad'], 'valor': _texto_importe(k['valor']),
                                        'conocido': k['conocido']},
                             'texto': TEXTOS['kardex_difiere_producto'].format(
                                 codigo=p.codigo, cantidad=p.cantidad, valor=_formato(p.valor),
                                 kardex_cantidad=k['cantidad'], kardex_valor=_formato(k['valor']))})
        if c['diferencia']:
            sin_conciliar.append({'producto': p.dict(), **{k_: c[k_] for k_ in (
                'inicial', 'movimientos_posteriores', 'esperado', 'stock', 'diferencia')},
                'texto': TEXTOS['stock_no_concilia_producto'].format(
                    codigo=p.codigo, unidades=abs(c['diferencia']), inicial=c['inicial'],
                    posteriores=c['movimientos_posteriores'], esperado=c['esperado'], stock=c['stock'])})
        if c['compras_anteriores_al_corte']:
            compras = c['compras_anteriores_al_corte']
            texto = TEXTOS['compra_anterior_al_corte_producto'].format(codigo=p.codigo, compras='; '.join(
                TEXTOS['compra_anterior_al_corte_compra'].format(
                    numero=x['numero'], emision=_dia(x['fecha_emision']), registro=_dia(x['fecha_registro']),
                    cantidad=x['cantidad']) for x in compras))
            if reiniciar:
                texto += TEXTOS['compra_anterior_al_corte_producto_reiniciar_kardex'].format(
                    la='la' if len(compras) == 1 else 'las')
            contadas_dos_veces.append({'producto': p.dict(), 'compras': compras,
                                       'cantidad': sum(x['cantidad'] for x in compras), 'texto': texto})
    if difieren:
        ev.advertencia('kardex_difiere', TEXTOS[f'kardex_difiere_{apertura.inventario_modo}'].format(
            n=len(difieren), corte=apertura.fecha_corte, desde=desde), productos=difieren)
    if sin_conciliar:
        ev.advertencia('stock_no_concilia', TEXTOS['stock_no_concilia'].format(n=len(sin_conciliar), desde=desde),
                       productos=sin_conciliar)
    if contadas_dos_veces:
        texto = TEXTOS['compra_anterior_al_corte'].format(n=len(contadas_dos_veces), corte=apertura.fecha_corte, desde=desde)
        if reiniciar:
            texto += TEXTOS['compra_anterior_al_corte_reiniciar_kardex']
        ev.advertencia('compra_anterior_al_corte', texto, productos=contadas_dos_veces)
    varios = [p for p in sorted(productos.values(), key=_orden) if len(p.almacenes) > 1]
    if varios:
        ev.advertencia('un_solo_almacen', TEXTOS['un_solo_almacen'].format(n=len(varios)), productos=[
            {'producto': p.dict(), 'almacenes': [{'almacen': a['almacen'], 'cantidad': a['cantidad']} for a in p.almacenes],
             'cantidad': p.cantidad} for p in varios])


def al_confirmar(paso):
    """Gancho de apertura.confirmar, con el asiento inicial hecho (ganchos.DESPUES_DEL_ASIENTO; `paso` es un
    ganchos.Confirmando). En la transacción de confirmar, con el candado del libro tomado y la apertura bloqueada.

    Con `reiniciar_kardex`: un MovimientoManual `saldo_inicial` por producto (Σ almacenes; costo = Σ saldo / cantidad) con
    fecha `contabilidad_desde` y la clave reservada `apertura-<apertura>-<producto>`, por lotes, con los productos
    validados antes con `objects` (los de la empresa activa); sin exigir `add_movimientomanual` (es parte de confirmar) y
    una sola auditoría de resumen (`kardex_movimiento` con `origen: apertura`). Cada auxiliar de inventario queda con su
    movimiento en `movimiento_kardex`. Repetirlo no añade nada (la clave es única por empresa). Con `solo_conciliar`, nada
    en el kardex. Su rastro, en `paso.detalle['kardex']` (solo si la apertura trae inventario). `Product.stock` no cambia."""
    apertura = paso.apertura
    productos = existencias(apertura)
    if not productos:
        return
    if apertura.inventario_modo != REINICIAR_KARDEX:
        paso.detalle['kardex'] = {'modo': apertura.inventario_modo, 'productos': len(productos), 'movimientos': 0}
        return
    faltan = sorted(pk for pk, p in productos.items() if not p.existe)
    if faltan:   # evaluar ya lo bloquea con el candado tomado; aquí, para que nunca entre un producto de otra empresa
        raise api.ErrorApi('producto_no_inventariado', TEXTOS['producto_no_inventariado_bloqueo'].format(n=len(faltan)), 409,
                           productos=faltan)
    desde = paso.inicio.contabilidad_desde
    prefijo = prefijo_de(apertura)
    # Las claves ya ocupadas con el prefijo de esta apertura, sean o no de ella (movimientos_de exige el producto): una
    # ocupada por otro producto o por otro tipo de movimiento es kardex_clave_ocupada, no un 500 por la clave única.
    existentes = {m.clave: m for m in MovimientoManual.objects.filter(clave__startswith=prefijo)}
    usuario = getattr(paso.request, 'user', None)
    usuario = usuario if getattr(usuario, 'is_authenticated', False) else None
    nuevos = []
    for pk in sorted(productos):
        p = productos[pk]
        anterior = existentes.get(clave_de(apertura, pk))
        if anterior is not None:   # ya creado: repetir no añade (y una clave ajena con ese nombre no se toma por buena)
            if anterior.producto_id != pk or anterior.tipo != 'saldo_inicial' or anterior.anulado_en is not None:
                raise api.ErrorApi('kardex_clave_ocupada', TEXTOS['kardex_clave_ocupada'], 409, productos=[pk])
            continue
        nuevos.append(MovimientoManual(
            company_id=apertura.company_id, clave=f'{prefijo}{pk}', producto_id=pk, tipo='saldo_inicial', fecha=desde,
            cantidad=p.cantidad, costo_unitario=p.costo, documento=TEXTOS['documento'].format(corte=apertura.fecha_corte),
            nota=TEXTOS['nota'].format(apertura=apertura.pk, almacenes=', '.join(a['almacen'] for a in p.almacenes))[:NOTA_MAX],
            creado_por=usuario))
    MovimientoManual.objects.bulk_create(nuevos, batch_size=lotes.TAMANO_LOTE)
    # Cada auxiliar con el movimiento de su producto, por su clave exacta: una sentencia (idempotente: el mismo valor).
    _vigentes(apertura).update(movimiento_kardex=Subquery(MovimientoManual.objects.filter(
        clave=_clave_exacta(prefijo, OuterRef('producto_id'))).values('pk')[:1]))
    unidades = sum(p.cantidad for p in productos.values())
    valor = sum((p.valor for p in productos.values()), CERO)
    if nuevos:
        audit(paso.request, 'kardex_movimiento', company=getattr(paso.request, 'company', None), origen='apertura',
              apertura=apertura.pk, tipo='saldo_inicial', fecha=desde.isoformat(), movimientos=len(nuevos),
              productos=len(productos), cantidad=unidades)
    paso.detalle['kardex'] = {'modo': REINICIAR_KARDEX, 'fecha': desde.isoformat(), 'productos': len(productos),
                              'movimientos': len(nuevos), 'unidades': unidades, 'valor': _texto_importe(valor),
                              'clave': prefijo}


# ---------------------------------------------------------------- después de confirmar

def anular_del_kardex(request, apertura, motivo):
    """El camino interno de servicios.anular para los saldos iniciales que creó la apertura (Parte E: reversar la
    apertura, o sustituirla, que anula los de la sustituida antes de que la nueva cree los suyos). Bloquea las filas (por
    id), las anula con quién, cuándo y por qué y deja una auditoría de resumen (`kardex_movimiento_anulado` con `origen:
    apertura`). Dentro de la transacción de quien llama (con el candado del libro y la apertura bloqueada). Devuelve los
    ids anulados (vacío si no había ninguno vigente: repetirlo no cambia nada)."""
    motivo = ' '.join(str(motivo or '').split())[:MOTIVO_MAX]
    usuario = getattr(request, 'user', None)
    usuario = usuario if getattr(usuario, 'is_authenticated', False) else None
    with transaction.atomic():
        vigentes = movimientos_de(apertura).filter(anulado_en__isnull=True)
        ids = list(vigentes.select_for_update(of=('self',)).order_by('id').values_list('pk', flat=True))
        if ids:
            vigentes.update(anulado_en=timezone.now(), anulado_por=usuario, motivo_anulacion=motivo)
            audit(request, 'kardex_movimiento_anulado', company=getattr(request, 'company', None), origen='apertura',
                  apertura=apertura.pk, movimientos=len(ids), motivo=motivo)
    return ids


def saldos_sin_efecto(apertura):
    """Después de confirmar con `reiniciar_kardex`: los productos cuyo saldo inicial de la apertura ya no dice lo que dice
    el detalle vigente. `{"anulados": [producto_id], "reemplazados": [producto_id], "desfasados": [producto_id]}`:
    anulado (su movimiento se anuló); reemplazado (otro saldo inicial vigente posterior, que el kardex usa en su lugar:
    fecha mayor, o la misma y registrado después); desfasado (el detalle vigente cambió después de confirmar: un producto o
    un almacén agregado, o uno anulado, y su saldo del kardex falta o tiene otra cantidad u otro costo; agregar o anular un
    auxiliar no crea ni cambia movimientos del kardex: regla 1 de la Parte C). Para la cobertura del inventario
    (`parcial`) y los avisos de los auxiliares. Con `solo_conciliar`, o sin confirmar, las tres vacías. Cuatro consultas."""
    from core.contabilidad.modelos_apertura import CONFIRMADA
    vacio = {'anulados': [], 'reemplazados': [], 'desfasados': []}
    if apertura.inventario_modo != REINICIAR_KARDEX or apertura.estado != CONFIRMADA:
        return vacio
    propios = {fila['producto_id']: fila for fila in movimientos_de(apertura).values(
        'pk', 'producto_id', 'fecha', 'cantidad', 'costo_unitario', 'anulado_en')}
    anulados = sorted(pk for pk, fila in propios.items() if fila['anulado_en'] is not None)
    vigentes = {pk: fila for pk, fila in propios.items() if fila['anulado_en'] is None}
    reemplazados = set()
    if vigentes:
        for pk, producto_id, fecha in (MovimientoManual.objects.filter(
                tipo='saldo_inicial', anulado_en__isnull=True,
                producto_id__in=Subquery(movimientos_de(apertura).filter(anulado_en__isnull=True).values('producto_id')))
                .exclude(pk__in=Subquery(movimientos_de(apertura).values('pk'))).values_list('pk', 'producto_id', 'fecha')):
            propio = vigentes[producto_id]
            if (fecha, pk) > (propio['fecha'], propio['pk']):
                reemplazados.add(producto_id)
    detalle = existencias(apertura)
    desfasados = sorted(
        {pk for pk, p in detalle.items() if pk not in vigentes and pk not in anulados
         or pk in vigentes and (vigentes[pk]['cantidad'], vigentes[pk]['costo_unitario']) != (p.cantidad, p.costo)}
        | {pk for pk in vigentes if pk not in detalle})
    return {'anulados': anulados, 'reemplazados': sorted(reemplazados), 'desfasados': desfasados}
