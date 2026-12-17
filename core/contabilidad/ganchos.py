"""Ganchos de la apertura contable para los paquetes del recorrido: lo que cada uno añade a validar, a confirmar, a la
lista de líneas y a los avisos de la apertura **desde su propio módulo**, sin editar apertura.py ni capacidades.py.

Las tablas de abajo dicen qué función de qué módulo se llama en cada punto y en qué orden. Las funciones ya existen (nacen
sin hacer nada) y cada paquete rellena la suya; nadie edita este archivo para engancharse. Una función que falte es un
error de programación (AttributeError): no se tolera en silencio, para que un nombre mal escrito no deje un gancho mudo.
Los módulos se importan al usarse (importan `apertura`, que importa este).

- AJUSTES · `ajustes_por_cuenta(apertura)` → `{cuenta_id: Decimal}`. Lo llama apertura.evaluar: es J de la regla «auxiliar
  ≤ cuenta» (A ≤ I + J).
- EVALUAR · `f(ev)` con `ev` un `Evaluando`. Lo llama apertura.evaluar al final, con todo lo suyo ya decidido: añade
  bloqueos y advertencias con `ev.bloqueo(...)` y `ev.advertencia(...)`. Solo lee (salvo lo que su especificación admita
  escribir al validar, con `ev.request`).
- ANTES_DEL_ASIENTO · `f(paso)` con `paso` un `Confirmando`. Lo llama apertura.confirmar con la apertura ya validada y
  antes de `_sincronizar_inicio`: lo que debe ocurrir antes de mover el corte y de contabilizar el asiento inicial (el
  reverso de la apertura sustituida).
- DESPUES_DEL_ASIENTO · `f(paso)`. Lo llama apertura.confirmar con el asiento hecho y el detalle de las líneas fijado: lo
  que acompaña a la confirmación en su misma transacción (los saldos iniciales del kardex…). Su rastro va en
  `paso.detalle`, que se guarda en el evento `confirmada`.
- LINEA · `f(datos, linea, en_preparacion)`. Lo llama apertura.dict_linea: añade claves al dict de salida de la línea
  (nunca quita ni cambia las que hay).
- AVISOS · `f(request)` → `[capacidades.aviso(...)]`. Lo llama el contrato de capacidades al resolver la función
  `apertura`, detrás de sus cuatro avisos.

Todo ocurre dentro de la transacción de quien llama: en confirmar, con el candado del libro tomado y la apertura (y la
que sustituye) bloqueadas. Un gancho que lanza `api.ErrorApi` rechaza la operación entera (nada queda guardado)."""
from dataclasses import dataclass, field
from importlib import import_module

AJUSTES = ('core.contabilidad.apertura_cambios', 'ajustes_por_cuenta')
EVALUAR = (
    ('core.contabilidad.auxiliares', 'evaluar'),
    ('core.contabilidad.inventario_inicial', 'evaluar'),
    ('core.contabilidad.cobertura', 'evaluar_apertura'),
    ('core.contabilidad.apertura_cambios', 'evaluar'),
)
ANTES_DEL_ASIENTO = (
    ('core.contabilidad.apertura_cambios', 'al_confirmar_sustituta'),
)
DESPUES_DEL_ASIENTO = (
    ('core.contabilidad.auxiliares', 'al_confirmar'),
    ('core.contabilidad.inventario_inicial', 'al_confirmar'),
    ('core.contabilidad.apertura_cambios', 'al_confirmar'),
)
LINEA = (
    ('core.contabilidad.cuentas', 'completar_linea_de_apertura'),
)
AVISOS = (
    ('core.contabilidad.auxiliares', 'avisos_de_la_apertura'),
    ('core.contabilidad.cuentas', 'avisos_de_la_apertura'),
)
TODOS = (AJUSTES, *EVALUAR, *ANTES_DEL_ASIENTO, *DESPUES_DEL_ASIENTO, *LINEA, *AVISOS)


def _funcion(gancho):
    modulo, nombre = gancho
    return getattr(import_module(modulo), nombre)


@dataclass
class Evaluando:
    """Lo que apertura.evaluar ya leyó y lo que lleva decidido, para que un gancho añada lo suyo sin volver a consultar.

    `filas`: las líneas no retiradas (dicts de apertura._lineas_a_validar: `id`, `orden`, `cuenta_id`, `debe`, `haber`,
    `detalle` (el que vale: el auxiliar que la cuenta declara ahora), `copia`, `es_resultado_ejercicio`,
    `incompleto_aceptado`, `rubro_origen`, `cuenta__codigo`, `cuenta__tipo`, `cuenta__activa`, `cuenta__clase`).
    `auxiliares`: `{linea_id: (Σ saldo_inicial, filas, {naturalezas})}` de los auxiliares vigentes.
    `ajustes`: `{cuenta_id: Decimal}` (J). `request`: la petición de quien valida, envía o confirma (None si no la hay).
    `bloqueos` y `advertencias` son las listas vivas: lo añadido aquí sale en validar, impide enviar y confirmar (los
    bloqueos) y se ordena con apertura.ORDEN_BLOQUEOS (un código que no esté en ese orden va al final)."""
    apertura: object
    inicio: object
    request: object
    al_confirmar: bool
    corte: object
    hoy: object
    filas: list
    auxiliares: dict
    ajustes: dict
    bloqueos: list
    advertencias: list

    def bloqueo(self, codigo, texto, **extra):
        self.bloqueos.append({'codigo': codigo, 'texto': texto, **extra})

    def advertencia(self, codigo, texto, **extra):
        self.advertencias.append({'codigo': codigo, 'texto': texto, **extra})


@dataclass
class Confirmando:
    """El paso de apertura.confirmar en el que se llama al gancho. `sustituida`: la apertura que esta sustituye, ya
    bloqueada (None si no sustituye a ninguna). `evaluacion`: la de apertura.evaluar con el candado tomado (líneas,
    totales, incompletas). `asiento`: el asiento inicial (None antes de contabilizarlo y en una apertura sin saldos).
    `detalle`: lo que el gancho quiera dejar en el evento `confirmada` (`paso.detalle['kardex'] = [...]`)."""
    request: object
    inicio: object
    apertura: object
    sustituida: object
    evaluacion: object
    asiento: object = None
    detalle: dict = field(default_factory=dict)


def ajustes_por_cuenta(apertura):
    """J de la regla «auxiliar ≤ cuenta»: `{cuenta_id: Decimal}` con lo que los ajustes vigentes suman (positivo) o
    restan (negativo) al importe de la línea de esa cuenta, en el lado de la línea. Sin ajustes, `{}`."""
    return dict(_funcion(AJUSTES)(apertura) or {})


def evaluar(ev):
    for gancho in EVALUAR:
        _funcion(gancho)(ev)


def antes_del_asiento(paso):
    for gancho in ANTES_DEL_ASIENTO:
        _funcion(gancho)(paso)


def despues_del_asiento(paso):
    for gancho in DESPUES_DEL_ASIENTO:
        _funcion(gancho)(paso)


def completar_linea(datos, linea, en_preparacion):
    for gancho in LINEA:
        _funcion(gancho)(datos, linea, en_preparacion)
    return datos


def avisos_de_la_apertura(request):
    """Requisito `avisos` de la función `apertura` del contrato de capacidades: los de cada paquete, en orden."""
    return [aviso for gancho in AVISOS for aviso in (_funcion(gancho)(request) or ())]
