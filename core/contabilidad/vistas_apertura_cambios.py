"""Cambios de una apertura confirmada (bloque 2, Parte E; corte 2): impacto, ajuste y su reverso, sustitución y reverso.
Las reglas están en apertura_cambios.py (y lo que solo lee, en dependientes.py).

Paquete P12 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Las vistas van
sobre api.ApiContable y se publican en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este archivo, y P12
no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/<int:pk>/impacto/`                        `contabilidad_apertura_impacto`
- `POST api/apertura/<int:pk>/ajustes/`                       `contabilidad_apertura_ajustes`
- `POST api/apertura/ajustes/<int:pk>/reversar/`              `contabilidad_apertura_ajuste_reversar`
- `POST api/apertura/<int:pk>/sustituir/`                     `contabilidad_apertura_sustituir`
- `POST api/apertura/<int:pk>/reversar/`                      `contabilidad_apertura_reversar`

Permisos: ver `view_apertura`; ajustar, sustituir y reversar `change_confirmacion_apertura` (copiar los respaldos al
sustituir pide además `add_apertura`). Cada acción de la apertura se anuncia si y solo si su ruta existe
(tests/test_apertura_preparar.py): `sustituir` ↔ `<id>/sustituir/`, `ajustar` ↔ `<id>/ajustes/`, `reversar` ↔
`<id>/reversar/`. Respuestas: un ajuste o una sustitución nuevos, 201; el mismo envío repetido (la misma clave), 200 con
`repetido: true`; los reversos, 200. Sin página propia: la interfaz pendiente está en la lista única
(entregas/facturaporaqui/INTERFAZ-PENDIENTE-CONTABLE.md)."""
from django.http import JsonResponse
from django.urls import path

from core.contabilidad import api
from core.contabilidad import apertura as aperturas
from core.contabilidad import apertura_cambios as servicio


class ImpactoApi(api.ApiContable):
    permisos = {'GET': servicio.VER}

    def get(self, request, apertura_id):
        return JsonResponse(servicio.impacto(request, apertura_id))


class AjustesApi(api.ApiContable):
    permisos = {'POST': servicio.CONFIRMAR}

    def post(self, request, apertura_id):
        datos, repetido = servicio.ajustar(request, apertura_id, api.cuerpo(request))
        return JsonResponse(datos, status=200 if repetido else 201)


class ReversarAjusteApi(api.ApiContable):
    permisos = {'POST': servicio.CONFIRMAR}

    def post(self, request, ajuste_id):
        datos, _ = servicio.reversar_ajuste(request, ajuste_id, api.cuerpo(request))
        return JsonResponse(datos)


class SustituirApi(api.ApiContable):
    permisos = {'POST': servicio.CONFIRMAR}

    def post(self, request, apertura_id):
        nueva, vigente, copiado, repetido = servicio.sustituir(request, apertura_id, api.cuerpo(request))
        return JsonResponse({'apertura': aperturas.dict_apertura(nueva), 'vigente': aperturas.dict_vigente(vigente),
                             'copiado': copiado, 'repetido': repetido}, status=200 if repetido else 201)


class ReversarApi(api.ApiContable):
    permisos = {'POST': servicio.CONFIRMAR}

    def post(self, request, apertura_id):
        apertura, reverso, rastro, repetido = servicio.reversar(request, apertura_id, api.cuerpo(request))
        return JsonResponse({'apertura': servicio.dict_reversada(apertura, reverso, rastro), 'repetido': repetido})


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/<int:apertura_id>/impacto/', ImpactoApi.as_view(), name='contabilidad_apertura_impacto'),
    path('api/apertura/<int:apertura_id>/ajustes/', AjustesApi.as_view(), name='contabilidad_apertura_ajustes'),
    path('api/apertura/ajustes/<int:ajuste_id>/reversar/', ReversarAjusteApi.as_view(),
         name='contabilidad_apertura_ajuste_reversar'),
    path('api/apertura/<int:apertura_id>/sustituir/', SustituirApi.as_view(), name='contabilidad_apertura_sustituir'),
    path('api/apertura/<int:apertura_id>/reversar/', ReversarApi.as_view(), name='contabilidad_apertura_reversar'),
]

# Interruptor de construcción (core/contabilidad/construccion.py): con las rutas publicadas, la apertura confirmada anuncia
# las acciones `sustituir`, `ajustar` y `reversar` (a quien tenga `change_confirmacion_apertura` y la licencia lo deje).
CONSTRUIDO = ('sustituir', 'ajustar', 'reversar')
