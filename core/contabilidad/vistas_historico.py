"""Documentos importados anteriores al corte (bloque 2, Parte F; corte 2): lista con candidatos, destinar y anular el
vínculo. Las reglas están en historico.py (debajo de la guarda de la importación, que es de P7).

Paquete P11 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Las vistas van
sobre api.ApiContable y se publican en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este archivo, y P11
no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/historico/`                               `contabilidad_historico`
- `POST api/apertura/historico/<int:documento_id>/destino/`   `contabilidad_historico_destino`
- `POST api/apertura/historico/vinculos/<int:vinculo_id>/anular/`   `contabilidad_historico_vinculo_anular`

El GET sin parámetros responde 200 (`estado=pendiente`; sin inicio contable, `documentos: []`).

Licencia: plan Ilimitado o Multiempresa (los documentos importados solo existen en esos planes), en la vista y antes que el
permiso, también en GET: cada vista declara `funcion = 'historico'` y api.ApiContable responde el 403 `plan: ilimitado`
(capacidades.rechazo_de_licencia_adicional). Con el plan vencido se consulta y no se envía (403 `plan`).

Permisos, todos a la vez (especificación, Parte F): ver, `view_apertura` y `view_documentoimportado`; destinar y anular un
vínculo, `add_apertura` y `view_documentoimportado`. api.ApiContable y capacidades leen una tupla como «basta uno»: aquí
`rechazo_de_permiso` pide todos y el 403 `sin_permiso` lleva en `permisos` los que faltan. La función `historico` de
capacidades declara solo `view_apertura` / `add_apertura` (REV-P0-4: con los roles de hoy es lo mismo; un rol con
`view_apertura` sin `view_documentoimportado` vería `ver: true` y recibiría aquí el 403)."""
from django.http import JsonResponse
from django.urls import path

from core.contabilidad import api, historico


class _Historico(api.ApiContable):
    """Base de las tres rutas: la licencia adicional de la función `historico` y los permisos pedidos todos a la vez."""
    funcion = 'historico'

    def rechazo_de_permiso(self, request):
        faltan = historico.faltan_permisos(request, self.permisos[request.method])
        return historico.cap.rechazo_sin_permiso(faltan) if faltan else None


class HistoricoApi(_Historico):
    permisos = {'GET': historico.VER_HISTORICO}

    def get(self, request):
        return JsonResponse(historico.lista(request, request.GET))


class DestinoApi(_Historico):
    permisos = {'POST': historico.DESTINAR}

    def post(self, request, documento_id):
        datos, repetido = historico.destinar(request, documento_id, api.cuerpo(request))
        return JsonResponse(datos, status=200 if repetido else 201)


class AnularVinculoApi(_Historico):
    permisos = {'POST': historico.DESTINAR}

    def post(self, request, vinculo_id):
        return JsonResponse(historico.anular_vinculo(request, vinculo_id, api.cuerpo(request)))


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/historico/', HistoricoApi.as_view(), name='contabilidad_historico'),
    path('api/apertura/historico/<int:documento_id>/destino/', DestinoApi.as_view(), name='contabilidad_historico_destino'),
    path('api/apertura/historico/vinculos/<int:vinculo_id>/anular/', AnularVinculoApi.as_view(),
         name='contabilidad_historico_vinculo_anular'),
]

# Interruptor de construcción (core/contabilidad/construccion.py): con las rutas publicadas, la función `historico` del
# contrato de capacidades pasa a disponible (con su licencia adicional: planes Ilimitado y Multiempresa).
CONSTRUIDO = ('historico',)


def requisitos(request):
    """Datos por completar propios de la función `historico` del contrato de capacidades, además de los que ya declara
    capacidades.py (ninguno): ninguno. Sin inicio contable o sin apertura confirmada la lista responde igual, con
    `faltan`, y destinar responde 409 `datos_por_completar`: la función no se cierra por eso."""
    return []


def avisos(request):
    """Avisos propios de la función `historico` (lo pendiente que no impide usarla), además de los que ya declara
    capacidades.py (`guarda_importacion_apagada`): ninguno (la lista trae `resumen` con los pendientes)."""
    return []
