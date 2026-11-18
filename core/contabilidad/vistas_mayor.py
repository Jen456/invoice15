"""Libro mayor y balance de comprobación (lo mínimo del bloque 3 para el recorrido). Las consultas están en mayor.py.

Paquete P5 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`): sus vistas, sobre
api.ApiContable, publicadas en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este archivo, y P5 no edita
urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/mayor/?cuenta=<id>&desde=&hasta=&tercero_tipo=&tercero_id=&tercero_identificacion=&pagina=&por_pagina=&empresa=`
  `contabilidad_mayor`: saldo anterior, movimientos con saldo corrido (paginados como el diario), totales, saldo final,
  apertura de la cuenta y provisionalidad. `cuenta` es obligatoria: sin ella, inexistente, de otra empresa o de grupo,
  400 `{"errores": {"cuenta": [texto]}}` (sin `cuenta` ya está en ESPERADOS de tests/test_rutas.py). Una cuenta
  desactivada con historia se consulta. El filtro de tercero (`tercero_tipo` cliente | proveedor | otro y, si se quiere,
  `tercero_id` y `tercero_identificacion`) suma solo las líneas de ese tercero: la apertura no lleva tercero, y la
  respuesta lo avisa (`avisos[].codigo` `tercero_sin_apertura`).
- `GET api/balance/?desde=&hasta=&nivel=&solo_con_saldo=1&empresa=`   `contabilidad_balance`: una fila por cuenta (los
  grupos suman a sus descendientes), totales de las cuentas de movimiento, `cuadra` y provisionalidad. Sin parámetros,
  200 (el mes en curso).

Sin fechas, el mes en curso (como el diario); todos los errores de campo a la vez (400 `validacion`). Permiso:
`view_asiento` (Propietario, Administrador, Contador y Consulta). La sesión, la empresa de la pestaña y el permiso los
comprueba api.ApiContable; el complemento y el plan, PlanMiddleware (vencido: se consulta). Ninguna escribe. Son parte de
la función `diario_mayor`, que ya está disponible: no hay interruptor que encender. Las exportaciones y `mayor/terceros/`
no entran en esta entrega (decisión C12 del recorrido)."""
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone

from core.contabilidad import api, capacidades, diario, mayor, paginacion
from core.contabilidad.models import Cuenta
from core.contabilidad.vistas_diario import TEXTOS as TEXTOS_DIARIO
from core.contabilidad.vistas_diario import _fecha, _id

VER = capacidades.funcion_de('diario_mayor').permisos['ver']
NIVEL_MAX = 99
IDENTIFICACION_MAX = 20   # LineaAsiento.tercero_identificacion
SI, NO = ('1', 'true', 'si', 'sí'), ('0', 'false', 'no')
TEXTOS = {
    'rango': TEXTOS_DIARIO['rango'],
    'sin_cuenta': 'Elige la cuenta del mayor.',
    'cuenta': TEXTOS_DIARIO['cuenta'],
    'cuenta_de_grupo': 'Es una cuenta de grupo: elige una cuenta de movimiento.',
    'tercero_tipo': 'Elige cliente, proveedor u otro.',
    'tercero_sin_tipo': 'Para filtrar por tercero elige también su tipo.',
    'tercero_identificacion': f'La identificación admite hasta {IDENTIFICACION_MAX} caracteres.',
    'nivel': f'Escribe un nivel entre 1 y {NIVEL_MAX}.',
    'solo_con_saldo': 'Escribe 1 para ver solo las cuentas con saldo o movimientos, o 0 para verlas todas.',
}


# ---------------------------------------------------------------- lectura de la consulta

def _rango(consulta, errores):
    """`(desde, hasta)` de la consulta; sin fechas, el mes en curso (lo mismo que el diario)."""
    hoy = timezone.localdate()
    desde, hasta = _fecha(consulta, 'desde', errores), _fecha(consulta, 'hasta', errores)
    desde = desde or mayor.primero_del_mes(hoy)
    hasta = hasta or mayor.ultimo_del_mes(hoy)
    if 'desde' not in errores and 'hasta' not in errores and hasta < desde:
        errores.agregar('hasta', TEXTOS['rango'])
    return desde, hasta


def _cuenta(consulta, errores):
    """La cuenta de movimiento pedida en `cuenta` (de la empresa activa; desactivada también), o None con su error."""
    cuenta_id = _id(consulta, 'cuenta', errores)
    if cuenta_id is None:
        if 'cuenta' not in errores:
            errores.agregar('cuenta', TEXTOS['sin_cuenta'])
        return None
    cuenta = Cuenta.objects.filter(pk=cuenta_id).first()
    if cuenta is None:
        errores.agregar('cuenta', TEXTOS['cuenta'])
    elif cuenta.tipo == mayor.GRUPO:
        errores.agregar('cuenta', TEXTOS['cuenta_de_grupo'])
        return None
    return cuenta


def _tercero(consulta, errores):
    tipo = (consulta.get('tercero_tipo') or '').strip()
    tercero_id = _id(consulta, 'tercero_id', errores)
    identificacion = (consulta.get('tercero_identificacion') or '').strip()
    if len(identificacion) > IDENTIFICACION_MAX:
        errores.agregar('tercero_identificacion', TEXTOS['tercero_identificacion'])
    if not tipo:
        if tercero_id is not None or identificacion:
            errores.agregar('tercero_tipo', TEXTOS['tercero_sin_tipo'])
        return None
    if tipo not in diario.TERCEROS:
        errores.agregar('tercero_tipo', TEXTOS['tercero_tipo'])
        return None
    return mayor.Tercero(tipo, tercero_id, identificacion)


def _nivel(consulta, errores):
    texto = (consulta.get('nivel') or '').strip()
    if not texto:
        return None
    if texto.isascii() and texto.isdigit() and len(texto) <= 2 and 1 <= int(texto) <= NIVEL_MAX:
        return int(texto)
    errores.agregar('nivel', TEXTOS['nivel'])
    return None


def _solo_con_saldo(consulta, errores):
    texto = (consulta.get('solo_con_saldo') or '').strip().lower()
    if not texto or texto in NO:
        return False
    if texto in SI:
        return True
    errores.agregar('solo_con_saldo', TEXTOS['solo_con_saldo'])
    return False


# ---------------------------------------------------------------- vistas

class MayorApi(api.ApiContable):
    permisos = {'GET': VER}

    def get(self, request):
        errores = api.Errores()
        cuenta = _cuenta(request.GET, errores)
        desde, hasta = _rango(request.GET, errores)
        tercero = _tercero(request.GET, errores)
        pagina, por_pagina = paginacion.pedida(request.GET, errores)
        errores.comprobar()
        return JsonResponse(mayor.mayor(cuenta, desde, hasta, tercero=tercero, pagina=pagina, por_pagina=por_pagina))


class BalanceApi(api.ApiContable):
    permisos = {'GET': VER}

    def get(self, request):
        errores = api.Errores()
        desde, hasta = _rango(request.GET, errores)
        nivel = _nivel(request.GET, errores)
        solo_con_saldo = _solo_con_saldo(request.GET, errores)
        errores.comprobar()
        return JsonResponse(mayor.balance(desde, hasta, nivel=nivel, solo_con_saldo=solo_con_saldo))


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/mayor/', MayorApi.as_view(), name='contabilidad_mayor'),
    path('api/balance/', BalanceApi.as_view(), name='contabilidad_balance'),
]
