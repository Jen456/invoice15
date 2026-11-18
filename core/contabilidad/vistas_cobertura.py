"""Cobertura por período de la apertura (bloque 2, Parte C regla 8; corte 2): lo declarado por mes y ámbito, sus hechos y
la cobertura por ámbito con la diferencia de cada cuenta de control. Las reglas están en cobertura.py.

Paquete P3 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
publica sus vistas (sobre api.ApiContable) en `RUTAS`, que core/contabilidad/urls.py ya suma. Nadie más edita este
archivo, y P3 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET, POST api/apertura/cobertura/`                         `contabilidad_apertura_cobertura`

- GET  `?empresa=&anio=` (`view_apertura`; sin `anio`, el año en curso: 200 también sin inicio configurado) →
  `{"anio", "configuracion", "ambitos", "no_aplican", "periodos", "sin_cobertura", "capacidades"}` (cobertura.consultar).
- POST `{empresa, version, mes, ambito, estado, fuente_tipo, fuente?, causas?}` (`add_apertura`; declarar `conciliada`,
  además `change_confirmacion_apertura`) → 200 `{"mes", "ambito", "declaracion", "periodo"}` (cobertura.declarar); 409
  `version`, `periodo_con_pendientes` y `datos_por_completar`; 400 por campo.

La función del contrato de capacidades es `apertura` (no hay interruptor propio: la ruta nace publicada). La sesión, la
empresa de la pestaña, que el plan deje guardar y el permiso los comprueba api.ApiContable antes de llegar aquí; el
servicio vuelve a exigir el suyo."""
from django.http import JsonResponse
from django.urls import path

from core.contabilidad import api, apertura, cobertura


class CoberturaApi(api.ApiContable):
    permisos = {'GET': apertura.VER, 'POST': apertura.PREPARAR}

    def get(self, request):
        return JsonResponse(cobertura.consultar(request, request.GET))

    def post(self, request):
        return JsonResponse(cobertura.declarar(request, api.cuerpo(request)))


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/cobertura/', CoberturaApi.as_view(), name='contabilidad_apertura_cobertura'),
]
