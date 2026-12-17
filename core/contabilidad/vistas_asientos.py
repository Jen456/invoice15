"""Asientos manuales, su bandeja y el reverso desde el diario (lo mínimo del bloque 3 para el recorrido). Las reglas
están en asientos_manuales.py (escritura) y bandeja.py (lectura y forma del expediente).

Paquete P6 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). P6 escribe aquí
sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este
archivo, y P6 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/asientos/`                                         `contabilidad_asientos`
- `GET api/asientos/<int:pk>/`                                `contabilidad_asientos_expediente`
- `POST api/asientos/manuales/`                               `contabilidad_asientos_manuales`
- `PATCH api/asientos/manuales/<int:pk>/`                     `contabilidad_asientos_manual`
- `POST api/asientos/manuales/<int:pk>/descartar/`            `contabilidad_asientos_manual_descartar`
- `POST api/asientos/<int:pk>/confirmar/`                     `contabilidad_asientos_confirmar`
- `POST api/diario/<int:pk>/reversar/`                        `contabilidad_diario_reversar`

`api/asientos/` sin parámetros responde 200 (el mes en curso); `api/asientos/manuales/` solo admite POST (405, ya en
ESPERADOS de tests/test_rutas.py). Los id de `asientos/` son de expediente y los de `diario/`, de asiento. Permisos: ver
`view_asiento`; registrar, editar y descartar el borrador `add_asiento`; confirmar `change_asiento`; reversar
`change_reverso_asiento`. La vista del reverso vive aquí para no tocar vistas_diario.py.

Respuestas (forma completa y ejemplos en contable/entrega-recorrido/interfaz-pendiente/P6.md):

- alta: 201 `{"asiento": {expediente}, "repetido": false}`; la misma clave y el mismo contenido, 200 `repetido: true`;
- edición y descarte: 200 `{"asiento": {expediente}}`;
- confirmar: 200 `{"asiento": {expediente confirmado}, "repetido"}`;
- reversar: 201 `{"reverso", "asiento", "expediente", "repetido": false}`; repetido, 200;
- bandeja: 200 `{"mes", "asientos", "resumen", "motor": null, "capacidades", "paginacion"}`; un expediente: 200
  `{"asiento": {expediente, "hecho", "huella_origen", "tesoreria_cuenta", "historial"}}`."""
from django.http import JsonResponse
from django.urls import path

from core.contabilidad import api, asientos_manuales, bandeja

VER, REGISTRAR = asientos_manuales.VER, asientos_manuales.REGISTRAR
CONFIRMAR, REVERSAR = asientos_manuales.CONFIRMAR, asientos_manuales.REVERSAR


class AsientosApi(api.ApiContable):
    permisos = {'GET': VER}

    def get(self, request):
        return JsonResponse(bandeja.listar(request, request.GET))


class ExpedienteApi(api.ApiContable):
    permisos = {'GET': VER}

    def get(self, request, expediente_id):
        return JsonResponse(bandeja.detalle(request, expediente_id))


class ManualesApi(api.ApiContable):
    permisos = {'POST': REGISTRAR}

    def post(self, request):
        expediente, repetido = asientos_manuales.crear(request, api.cuerpo(request))
        return JsonResponse({'asiento': bandeja.uno(request, expediente), 'repetido': repetido},
                            status=200 if repetido else 201)


class ManualApi(api.ApiContable):
    permisos = {'PATCH': REGISTRAR}

    def patch(self, request, expediente_id):
        expediente, _ = asientos_manuales.editar(request, expediente_id, api.cuerpo(request))
        return JsonResponse({'asiento': bandeja.uno(request, expediente)})


class DescartarApi(api.ApiContable):
    permisos = {'POST': REGISTRAR}

    def post(self, request, expediente_id):
        expediente = asientos_manuales.descartar(request, expediente_id, api.cuerpo(request))
        return JsonResponse({'asiento': bandeja.uno(request, expediente)})


class ConfirmarApi(api.ApiContable):
    permisos = {'POST': CONFIRMAR}

    def post(self, request, expediente_id):
        expediente, repetido = asientos_manuales.confirmar(request, expediente_id, api.cuerpo(request))
        return JsonResponse({'asiento': bandeja.uno(request, expediente), 'repetido': repetido})


class ReversarApi(api.ApiContable):
    permisos = {'POST': REVERSAR}

    def post(self, request, asiento_id):
        asiento, reverso, expediente, repetido = asientos_manuales.reversar(request, asiento_id, api.cuerpo(request))
        return JsonResponse(asientos_manuales.respuesta_de_reverso(request, asiento, reverso, expediente, repetido),
                            status=200 if repetido else 201)


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/asientos/', AsientosApi.as_view(), name='contabilidad_asientos'),
    path('api/asientos/manuales/', ManualesApi.as_view(), name='contabilidad_asientos_manuales'),
    path('api/asientos/manuales/<int:expediente_id>/', ManualApi.as_view(), name='contabilidad_asientos_manual'),
    path('api/asientos/manuales/<int:expediente_id>/descartar/', DescartarApi.as_view(),
         name='contabilidad_asientos_manual_descartar'),
    path('api/asientos/<int:expediente_id>/', ExpedienteApi.as_view(), name='contabilidad_asientos_expediente'),
    path('api/asientos/<int:expediente_id>/confirmar/', ConfirmarApi.as_view(), name='contabilidad_asientos_confirmar'),
    path('api/diario/<int:asiento_id>/reversar/', ReversarApi.as_view(), name='contabilidad_diario_reversar'),
]

# Interruptor de construcción (core/contabilidad/construccion.py): con las rutas publicadas, la función `asientos_manuales`
# del contrato de capacidades pasa a disponible. Es la única línea que hay que tocar para encenderlo.
CONSTRUIDO = ('asientos_manuales',)


def requisitos(request):
    """Datos por completar propios de la función `asientos_manuales` del contrato de capacidades, además de los que ya declara
    capacidades.py (`inicio_sin_configurar`): una lista de `capacidades.dato(codigo, texto, url)`. Vacía: ninguno."""
    return []


def avisos(request):
    """Avisos propios de la función `asientos_manuales` (lo pendiente que no impide usarla), además de los que ya declara
    capacidades.py (`motor_pendiente`): una lista de `capacidades.aviso(...)`. Ninguno: lo pendiente de confirmar lo dice
    la bandeja (`resumen.pendientes`) y cada reporte (causa `pendientes_de_confirmar`)."""
    return []
