"""Vocabulario cerrado de `concepto_tributario` de las líneas de asiento (bloque 3, decisión propia 13 de
contable/bloque-3-especificacion.md).

Toda entrada que lo acepte (los asientos manuales de este corte; después, las líneas de regla y las líneas a mano del
motor) rechaza cualquier otro valor; el bloque 5 lo importa de aquí para su conciliación. Vacío = sin concepto
tributario.

No es `modelos_apertura.CONCEPTOS_TRIBUTARIOS`: ese es el de los auxiliares tributarios de la apertura (crédito de IVA,
retenciones por compensar…), con otros códigos. Quien importe los dos les da nombres distintos."""

CONCEPTOS_TRIBUTARIOS = (
    ('iva_ventas', 'IVA en ventas'),
    ('iva_compras_credito', 'IVA en compras con derecho a crédito tributario'),
    ('iva_compras_sin_credito', 'IVA en compras sin derecho a crédito tributario'),
    ('ret_renta_por_pagar', 'Retenciones de renta por pagar'),
    ('ret_iva_por_pagar', 'Retenciones de IVA por pagar'),
    ('ret_renta_recibida', 'Retenciones de renta recibidas'),
    ('ret_iva_recibida', 'Retenciones de IVA recibidas'),
)
CODIGOS = frozenset(codigo for codigo, _ in CONCEPTOS_TRIBUTARIOS)


def valido(codigo):
    """El código está en el vocabulario, o viene vacío (sin concepto tributario)."""
    return codigo == '' or codigo in CODIGOS
