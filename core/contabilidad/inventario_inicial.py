"""Inventario inicial de la apertura contable (bloque 2, Parte C regla 5; corte 2): saldo por cantidad × costo, avisos de
conciliación con el kardex y con el stock, y los saldos iniciales del kardex al confirmar con `reiniciar_kardex`.
`Product.stock` no se toca nunca.

Paquete P2 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo nace
con los dos ganchos que apertura.py ya llama (core/contabilidad/ganchos.py), sin hacer nada todavía; P2 los rellena aquí,
sin editar apertura.py. Las inserciones por lotes están permitidas aquí (lotes.MODULOS_CON_LOTES)."""


def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando). Aquí van, con `ev.bloqueo(...)` y
    `ev.advertencia(...)`: `saldo_inicial_posterior` (bloqueo; ya tiene su lugar en apertura.ORDEN_BLOQUEOS) y las
    advertencias `kardex_difiere`, `stock_no_concilia` y `un_solo_almacen`. Solo lee."""


def al_confirmar(paso):
    """Gancho de apertura.confirmar, con el asiento inicial hecho (ganchos.DESPUES_DEL_ASIENTO; `paso` es un
    ganchos.Confirmando). Con `inventario_modo = reiniciar_kardex`, un MovimientoManual `saldo_inicial` por producto con la
    clave reservada `apertura-<apertura>-<producto>`, idempotente por `AuxiliarApertura.movimiento_kardex`; con
    `solo_conciliar`, nada. En la misma transacción, con el candado del libro tomado. Su rastro, en `paso.detalle`."""
