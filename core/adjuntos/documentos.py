"""Documentos de egreso que admiten comprobantes de pago adjuntos: compra, gasto y pago de cuenta por pagar.

Opción A (DECISION-ENTREGA-COMERCIAL-2026-10-31.md): las facturas emitidas y los cobros de cuentas por cobrar se respaldan
en core/cobros (nota o archivo, revisión, historial e idempotencia); aquí no se admiten (`venta` y `cobro` responden 404).
El permiso de ver un adjunto es el de ver su documento; subir exige `add_adjunto` del rol o un permiso de escritura del
documento; quitar exige `delete_adjunto` o el de eliminar el documento (reparto en core/tenancy/roles.py).
"""
from dataclasses import dataclass
from decimal import Decimal

from core.pos.models import Expenses, PaymentsDebtsPay, Purchase


@dataclass(frozen=True)
class Documento:
    tipo: str
    modelo: type
    modulo: str          # URL del módulo: permisos del rol y regla de plan (RUTAS_DE_PAGO)
    ver: str
    escribir: tuple
    borrar: tuple
    nombre: str
    carpeta: str         # carpeta dentro del ZIP del mes


DOCUMENTOS = {d.tipo: d for d in (
    Documento('compra', Purchase, '/pos/purchase/', 'view_purchase', ('add_purchase', 'change_purchase'), ('delete_purchase',),
              'Compra', 'compras'),
    Documento('gasto', Expenses, '/pos/expenses/', 'view_expenses', ('add_expenses', 'change_expenses'), ('delete_expenses',),
              'Gasto', 'gastos'),
    Documento('pago', PaymentsDebtsPay, '/pos/debts/pay/', 'view_debts_pay', ('add_debts_pay',), ('delete_debts_pay',),
              'Pago de cuenta por pagar', 'pagos'),
)}
# Ventas y cobros: respaldados por core/cobros (sus filas entran en la consulta del mes desde ese origen).
TIPOS_EN_COBROS = {'venta': 'Factura emitida', 'cobro': 'Cobro de cuenta por cobrar'}
SIN_COMPROBANTE_ESPERADO = ('', 'efectivo', '01')   # medios que no dejan comprobante bancario


def _consulta(tipo):
    consulta = DOCUMENTOS[tipo].modelo.objects
    if tipo == 'compra':
        return consulta.select_related('provider')
    if tipo == 'gasto':
        return consulta.select_related('type_expense')
    return consulta.select_related('debts_pay__purchase__provider')


def obtener(tipo, documento_id):
    """Documento de la empresa activa (gestor acotado + RLS) o None."""
    return _consulta(tipo).filter(pk=documento_id).first()


def obtener_varios(pares):
    """{(tipo, id): documento} de la empresa activa para pares (tipo, id): una consulta por tipo, no una por documento.
    Los que no existen (o son de otra empresa) no aparecen."""
    ids = {}
    for tipo, documento_id in pares:
        if tipo in DOCUMENTOS and documento_id is not None:
            ids.setdefault(tipo, set()).add(documento_id)
    return {(tipo, obj.pk): obj for tipo, grupo in ids.items() for obj in _consulta(tipo).filter(pk__in=grupo)}


def _decimal(valor):
    return Decimal(valor) if valor is not None else None


def describir(tipo, obj):
    """Datos comunes del documento para las pantallas y el índice del ZIP (texto de terceros: escapar al dibujar)."""
    if tipo == 'compra':
        numero = obj.numero_comprobante
        datos = dict(numero=numero, tercero=obj.provider.name, identificacion=obj.provider.ruc, fecha=obj.fecha_emision or obj.date_joined,
                     importe=_decimal(obj.total if obj.total is not None else obj.subtotal), medio_id=obj.forma_pago,
                     medio=obj.get_forma_pago_display() if obj.forma_pago else 'Sin dato', contado=obj.payment_type == 'efectivo',
                     titulo=f'Compra {numero}')
    elif tipo == 'gasto':
        numero = f'#{obj.pk}'
        detalle = (obj.description or '').strip()
        datos = dict(numero=numero, tercero=detalle if detalle and detalle != 's/n' else obj.type_expense.name, identificacion='',
                     fecha=obj.date_joined, importe=_decimal(obj.valor),
                     medio_id=obj.medio_pago, medio=obj.get_medio_pago_display() if obj.medio_pago else 'Sin dato', contado=True,
                     titulo=f'Gasto {numero} · {obj.type_expense.name}')
    else:
        compra = obj.debts_pay.purchase
        numero = compra.numero_comprobante
        datos = dict(numero=numero, tercero=compra.provider.name, identificacion=compra.provider.ruc, fecha=obj.date_joined,
                     importe=_decimal(obj.valor), medio_id=obj.medio_pago,
                     medio=obj.get_medio_pago_display() if obj.medio_pago else 'Sin dato', contado=True,
                     titulo=f'Pago de {numero}')
    datos.update(tipo=tipo, id=obj.pk, tipo_nombre=DOCUMENTOS[tipo].nombre, origen='adjuntos')
    # Un comprobante bancario se espera cuando el pago no fue en efectivo (o no se sabe el medio: compras antiguas).
    datos['requiere'] = datos['contado'] and datos['medio_id'] not in SIN_COMPROBANTE_ESPERADO
    return datos
