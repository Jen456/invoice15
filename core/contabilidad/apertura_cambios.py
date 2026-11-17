"""Cambios de una apertura confirmada (bloque 2, Parte E; corte 2): impacto, ajuste y su reverso, sustitución y reverso.
La sustitución está acotada a «mismo inicio o solo otro corte» (sin columna nueva): cambiar de modalidad es reversar y
crear una apertura nueva.

Paquete P12 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo nace
con los ganchos que apertura.py ya llama (core/contabilidad/ganchos.py), sin hacer nada todavía; P12 los rellena aquí.
Las inserciones por lotes están permitidas aquí (lotes.MODULOS_CON_LOTES: la sustituta copia líneas y auxiliares)."""


def ajustes_por_cuenta(apertura):
    """J de la regla «auxiliar ≤ cuenta» (A ≤ I + J): `{cuenta_id: Decimal}` con lo que los ajustes vigentes de la
    apertura suman (positivo) o restan (negativo) al importe de la línea de esa cuenta, en el lado de la línea. Una
    consulta agregada sobre las líneas de los asientos de ajuste vigentes. Sin ajustes, `{}` (ganchos.AJUSTES; lo lee
    apertura.evaluar)."""
    return {}


def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando). Lo que solo sabe la Parte E de una
    apertura que sustituye a otra (`ev.apertura.sustituye_id`): por ejemplo, los períodos cerrados contados desde su
    propio corte y no desde el de la vigente. Puede añadir bloqueos y advertencias; solo lee."""


def al_confirmar_sustituta(paso):
    """Gancho de apertura.confirmar antes de mover el corte y de contabilizar el asiento inicial
    (ganchos.ANTES_DEL_ASIENTO; `paso` es un ganchos.Confirmando con `paso.sustituida` ya bloqueada, o None). Paso 5 de la
    especificación: auxiliares de la sustituida, sucesores con saldo ≥ lo aplicado (409 `auxiliar_con_aplicaciones`),
    reverso del asiento de la sustituida y su paso a `sustituida`. Sin sustituida, nada."""


def al_confirmar(paso):
    """Gancho de apertura.confirmar con el asiento inicial de la nueva ya hecho (ganchos.DESPUES_DEL_ASIENTO): lo que la
    sustitución deja para después del asiento (expedientes divergentes, dependientes). Sin sustituida, nada."""
