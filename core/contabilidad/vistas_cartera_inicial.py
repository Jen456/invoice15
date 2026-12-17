"""Cobros, pagos y otros descargos sobre los saldos iniciales de la apertura (bloque 2, Parte D; corte 2). Las reglas
están en cartera_inicial.py.

Paquete P4 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Las vistas van
sobre api.ApiContable y se publican en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este archivo, y P4
no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/cartera/`                                 `contabilidad_cartera`
- `GET api/apertura/cartera/<int:pk>/`                        `contabilidad_cartera_auxiliar`
- `POST api/apertura/cartera/<int:pk>/aplicaciones/`          `contabilidad_cartera_aplicaciones`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/anular/`   `contabilidad_cartera_aplicacion_anular`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/contabilizar/`    `contabilidad_cartera_aplicacion_contabilizar`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/recontabilizar/`  `contabilidad_cartera_aplicacion_recontabilizar`
- `GET api/apertura/cartera/aplicaciones/<int:pk>/descargar/` `contabilidad_cartera_aplicacion_descargar`

El GET de `api/apertura/cartera/` sin parámetros responde 200 (`tipo=cliente`; sin apertura confirmada, `corte: null`).
Permisos: ver `view_apertura`; cobrar, pagar y descargar `add_aplicacionauxiliar`; anular, contabilizar y recontabilizar
`change_aplicacionauxiliar`. La acción `cobrar` de la apertura se anuncia si y solo si `POST
api/apertura/cartera/<id>/aplicaciones/` existe (tests/test_apertura_preparar.py), y la función `cartera_inicial`, si y
solo si existe `api/apertura/cartera/`: las dos se encienden con `CONSTRUIDO`."""
from django.http import FileResponse, JsonResponse
from django.urls import path

from core.adjuntos.views import CABECERAS_ARCHIVO
from core.contabilidad import api
from core.contabilidad import cartera_inicial as servicio

TEXTOS = {'archivo': 'El archivo del respaldo no está disponible.'}


class CarteraApi(api.ApiContable):
    permisos = {'GET': servicio.VER}

    def get(self, request):
        return JsonResponse(servicio.cartera(request, request.GET))


class DocumentoApi(api.ApiContable):
    permisos = {'GET': servicio.VER}

    def get(self, request, auxiliar_id):
        return JsonResponse(servicio.documento(request, auxiliar_id))


class AplicacionesApi(api.ApiContable):
    permisos = {'POST': servicio.COBRAR}

    def post(self, request, auxiliar_id):
        datos, repetido = servicio.registrar(request, auxiliar_id, api.cuerpo(request), request.FILES.get('archivo'))
        return JsonResponse(datos, status=200 if repetido else 201)


class AnularApi(api.ApiContable):
    permisos = {'POST': servicio.ANULAR}

    def post(self, request, aplicacion_id):
        return JsonResponse(servicio.anular(request, aplicacion_id, api.cuerpo(request)))


class ContabilizarApi(api.ApiContable):
    permisos = {'POST': servicio.ANULAR}

    def post(self, request, aplicacion_id):
        return JsonResponse(servicio.contabilizar(request, aplicacion_id, api.cuerpo(request)))


class RecontabilizarApi(api.ApiContable):
    permisos = {'POST': servicio.ANULAR}

    def post(self, request, aplicacion_id):
        return JsonResponse(servicio.recontabilizar(request, aplicacion_id, api.cuerpo(request)))


class DescargarApi(api.ApiContable):
    """El archivo privado del respaldo como adjunto, con las cabeceras de aislamiento de los comprobantes
    (core/adjuntos/views.py). Otra empresa o sin archivo: 404 JSON. El de un cobro anulado se sigue descargando."""
    permisos = {'GET': servicio.VER}

    def get(self, request, aplicacion_id):
        aplicacion = servicio.obtener_archivo(aplicacion_id)
        try:
            contenido = aplicacion.archivo.open('rb')
        except (FileNotFoundError, OSError, ValueError):
            raise api.ErrorApi('no_existe', TEXTOS['archivo'], 404) from None
        respuesta = FileResponse(contenido, content_type=aplicacion.archivo_tipo or 'application/octet-stream',
                                 as_attachment=True, filename=aplicacion.archivo_nombre or 'respaldo')
        for clave, valor in CABECERAS_ARCHIVO.items():
            respuesta[clave] = valor
        return respuesta


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/cartera/', CarteraApi.as_view(), name='contabilidad_cartera'),
    path('api/apertura/cartera/<int:auxiliar_id>/', DocumentoApi.as_view(), name='contabilidad_cartera_auxiliar'),
    path('api/apertura/cartera/<int:auxiliar_id>/aplicaciones/', AplicacionesApi.as_view(),
         name='contabilidad_cartera_aplicaciones'),
    path('api/apertura/cartera/aplicaciones/<int:aplicacion_id>/anular/', AnularApi.as_view(),
         name='contabilidad_cartera_aplicacion_anular'),
    path('api/apertura/cartera/aplicaciones/<int:aplicacion_id>/contabilizar/', ContabilizarApi.as_view(),
         name='contabilidad_cartera_aplicacion_contabilizar'),
    path('api/apertura/cartera/aplicaciones/<int:aplicacion_id>/recontabilizar/', RecontabilizarApi.as_view(),
         name='contabilidad_cartera_aplicacion_recontabilizar'),
    path('api/apertura/cartera/aplicaciones/<int:aplicacion_id>/descargar/', DescargarApi.as_view(),
         name='contabilidad_cartera_aplicacion_descargar'),
]

# Interruptor de construcción (core/contabilidad/construccion.py): con las rutas publicadas, la función `cartera_inicial`
# del contrato de capacidades pasa a disponible y la apertura anuncia la acción `cobrar`.
CONSTRUIDO = ('cartera_inicial', 'cobrar')


def requisitos(request):
    """Datos por completar propios de la función `cartera_inicial` del contrato de capacidades, además de los que ya declara
    capacidades.py (`apertura_sin_confirmar`): ninguno."""
    return []


def avisos(request):
    """Avisos propios de la función `cartera_inicial` (lo pendiente que no impide usarla): los cobros, pagos y descargos
    sin contabilizar o con el reverso pendiente, y los que no tienen respaldo (cartera_inicial.avisos)."""
    return servicio.avisos(request)
