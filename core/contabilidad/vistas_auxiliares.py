"""Auxiliares de la apertura (bloque 2, Parte C; corte 2): alta por lista o por lote, anular, vincular, desvincular,
completar y partidas de banco. Las reglas están en auxiliares.py; la importación del archivo, en auxiliares_importar.py.

Paquete P1 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Las vistas heredan
de api.ApiContable y se publican en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este archivo, y P1 no
edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta; todas JSON):

- `GET  api/apertura/<int:apertura_id>/auxiliares/`         `contabilidad_apertura_auxiliares`   `view_apertura`
  `?linea=&naturaleza=&estado=vigente|anulado|todos&q=&pagina=&por_pagina=`: los auxiliares con su conciliación por línea
- `POST api/apertura/<int:apertura_id>/auxiliares/`         (la misma)                            `add_apertura`
  `{empresa, version, clave, linea_id, modo, auxiliares: [...] | lote_id, columnas?, decisiones?}`: 201; repetido, 200
- `POST api/apertura/auxiliares/<int:auxiliar_id>/anular/`       `contabilidad_apertura_auxiliar_anular`        `{version, motivo}`
- `POST api/apertura/auxiliares/<int:auxiliar_id>/vincular/`     `contabilidad_apertura_auxiliar_vincular`      `{version, cxc_id | cxp_id}`
- `POST api/apertura/auxiliares/<int:auxiliar_id>/desvincular/`  `contabilidad_apertura_auxiliar_desvincular`   `{version, motivo}`
- `POST api/apertura/auxiliares/<int:auxiliar_id>/completar/`    `contabilidad_apertura_auxiliar_completar`     `{version, campos}`
- `POST api/apertura/auxiliares/<int:auxiliar_id>/partidas/`     `contabilidad_apertura_auxiliar_partidas`      `{version, clave, partidas}`: 201
- `POST api/apertura/partidas/<int:partida_id>/anular/`          `contabilidad_apertura_partida_anular`         `{version?, motivo}`

La importación de auxiliares no tiene ruta nueva: es `POST api/apertura/<id>/importar/` con `tipo=auxiliares` y `linea_id`
(vistas_apertura.ImportarApi, apertura_importar.subir → auxiliares_importar.subir). Permisos: ver `view_apertura`; escribir
`add_apertura`. Sin interruptor de construcción: ninguna función del contrato de capacidades depende de estas rutas."""
from django.http import JsonResponse
from django.urls import path

from core.contabilidad import api, auxiliares


class AuxiliaresApi(api.ApiContable):
    permisos = {'GET': auxiliares.VER, 'POST': auxiliares.PREPARAR}

    def get(self, request, apertura_id):
        return JsonResponse(auxiliares.lista(request, apertura_id, request.GET))

    def post(self, request, apertura_id):
        resultado, repetido = auxiliares.agregar(request, apertura_id, api.cuerpo(request))
        return JsonResponse({**resultado, 'repetido': repetido}, status=200 if repetido else 201)


class AnularApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, auxiliar_id):
        auxiliar, apertura = auxiliares.anular(request, auxiliar_id, api.cuerpo(request))
        return JsonResponse({'auxiliar': auxiliares.uno(request, apertura, auxiliar),
                             'apertura': auxiliares.apertura_corta(apertura),
                             'conciliacion': next(iter(auxiliares.conciliacion(apertura, [auxiliar.linea_id])), None)})


class VincularApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, auxiliar_id):
        auxiliar, apertura, avisos = auxiliares.vincular(request, auxiliar_id, api.cuerpo(request))
        return JsonResponse({'auxiliar': auxiliares.uno(request, apertura, auxiliar),
                             'apertura': auxiliares.apertura_corta(apertura), 'avisos': avisos})


class DesvincularApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, auxiliar_id):
        auxiliar, apertura = auxiliares.desvincular(request, auxiliar_id, api.cuerpo(request))
        return JsonResponse({'auxiliar': auxiliares.uno(request, apertura, auxiliar),
                             'apertura': auxiliares.apertura_corta(apertura)})


class CompletarApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, auxiliar_id):
        auxiliar, apertura, cambios = auxiliares.completar(request, auxiliar_id, api.cuerpo(request))
        return JsonResponse({'auxiliar': auxiliares.uno(request, apertura, auxiliar),
                             'apertura': auxiliares.apertura_corta(apertura), 'cambios': cambios})


class PartidasApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, auxiliar_id):
        resultado, repetido = auxiliares.agregar_partidas(request, auxiliar_id, api.cuerpo(request))
        return JsonResponse({**resultado, 'repetido': repetido}, status=200 if repetido else 201)


class AnularPartidaApi(api.ApiContable):
    permisos = {'POST': auxiliares.PREPARAR}

    def post(self, request, partida_id):
        partida, auxiliar, apertura = auxiliares.anular_partida(request, partida_id, api.cuerpo(request))
        return JsonResponse({'partida': auxiliares.dict_partida(partida), 'auxiliar': auxiliares.uno(request, apertura, auxiliar),
                             'apertura': auxiliares.apertura_corta(apertura)})


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/<int:apertura_id>/auxiliares/', AuxiliaresApi.as_view(), name='contabilidad_apertura_auxiliares'),
    path('api/apertura/auxiliares/<int:auxiliar_id>/anular/', AnularApi.as_view(),
         name='contabilidad_apertura_auxiliar_anular'),
    path('api/apertura/auxiliares/<int:auxiliar_id>/vincular/', VincularApi.as_view(),
         name='contabilidad_apertura_auxiliar_vincular'),
    path('api/apertura/auxiliares/<int:auxiliar_id>/desvincular/', DesvincularApi.as_view(),
         name='contabilidad_apertura_auxiliar_desvincular'),
    path('api/apertura/auxiliares/<int:auxiliar_id>/completar/', CompletarApi.as_view(),
         name='contabilidad_apertura_auxiliar_completar'),
    path('api/apertura/auxiliares/<int:auxiliar_id>/partidas/', PartidasApi.as_view(),
         name='contabilidad_apertura_auxiliar_partidas'),
    path('api/apertura/partidas/<int:partida_id>/anular/', AnularPartidaApi.as_view(),
         name='contabilidad_apertura_partida_anular'),
]
