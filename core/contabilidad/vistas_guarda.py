"""Guarda de la importación (bloque 2, Parte F regla 4; corte 2): encenderla o apagarla. La regla está en historico.py
(`guarda_incorporacion`, `marcar`, `exigir`).

Paquete P7 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`): sus vistas
(sobre api.ApiContable) se publican en `RUTAS`, que core/contabilidad/urls.py suma. Nadie más edita este archivo, y P7 no
edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `POST api/apertura/guarda-importacion/`                     `contabilidad_apertura_guarda_importacion`

Solo POST: un GET responde 405 `metodo` (ya está en ESPERADOS de tests/test_rutas.py). Permiso:
`change_confirmacion_apertura` (Propietario, Administrador y Contador). No pide plan Ilimitado: no declara `funcion`.

Envío `{empresa, version, activa: bool, motivo}` (JSON o formulario). `version` es la de la configuración del inicio
contable (`configuracion.version`), que la guarda forma: cambiarla la sube. Orden de las negativas (decisión común 6):
400 `validacion` de forma (`version`, `activa`, `motivo`) → 409 `datos_por_completar` (`inicio_sin_configurar`) → 409
`version` con la `configuracion` de ahora. Con la fila del inicio bloqueada (el candado del libro: no se cruza con una
configuración ni con una confirmación). Si ya estaba como se pide, 200 con `cambiada: false` y no escribe nada. Si
cambia: la fila, el `EventoApertura` `guarda_importacion_cambiada` (en la apertura confirmada o, si no hay, en la que se
prepara; sin ninguna, el de la empresa) y la auditoría del mismo nombre, con el motivo. Responde 200
`{"configuracion": {…, "guarda_importacion"}, "cambiada": bool}`."""
from django.db import transaction
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone

from core.contabilidad import api, apertura, candado, inicio_contable
from core.contabilidad.modelos_apertura import CONFIRMADA, EN_PREPARACION
from core.contabilidad.models import Apertura
from core.tenancy.models import audit

TEXTOS = {
    'version': 'Falta la versión de la configuración: vuelve a cargar la página e inténtalo de nuevo.',
    'activa': 'Indica si la guarda queda encendida o apagada: verdadero o falso.',
}


def _leer(datos):
    """(version, activa, motivo) del envío, o 400 `validacion` con todos los errores de campo a la vez."""
    errores = api.Errores()
    version = apertura._entero(datos.get('version'))
    if version is None:
        errores.agregar('version', TEXTOS['version'])
    activa = datos.get('activa')
    if isinstance(activa, str) and activa.strip().lower() in ('true', 'false', '1', '0', 'on'):
        activa = activa.strip().lower() in ('true', '1', 'on')
    if not isinstance(activa, bool):
        errores.agregar('activa', TEXTOS['activa'])
    motivo = apertura._motivo(datos, errores)
    errores.comprobar()
    return version, activa, motivo


def _apertura_del_evento():
    """La apertura confirmada o, si no hay, la que se prepara (None si no hay ninguna): donde queda el evento."""
    return (Apertura.objects.filter(estado=CONFIRMADA).first()
            or Apertura.objects.filter(estado__in=EN_PREPARACION).first())


def cambiar(request, datos):
    """Enciende o apaga la guarda de la empresa activa. Devuelve (inicio, cambiada)."""
    version, activa, motivo = _leer(datos)
    with transaction.atomic():
        inicio = candado.tomar_si_existe()
        if inicio is None:
            raise candado.rechazo_sin_inicio()
        if version != inicio.version:
            raise api.ErrorApi('version', inicio_contable.TEXTOS['version'], 409,
                               configuracion=inicio_contable.dict_configuracion(inicio))
        if inicio.guarda_importacion == activa:
            return inicio, False
        inicio.guarda_importacion = activa
        inicio.version += 1
        inicio.actualizado_por_id, inicio.actualizado_por_nombre = inicio_contable.autor(request)
        inicio.actualizado_en = timezone.now()
        inicio.save(update_fields=['guarda_importacion', 'version', 'actualizado_por_id', 'actualizado_por_nombre',
                                   'actualizado_en'])
        detalle = {'activa': activa, 'motivo': motivo, 'version': inicio.version,
                   'fecha_corte': inicio.fecha_corte.isoformat()}
        evento = apertura.evento(request, _apertura_del_evento(), 'guarda_importacion_cambiada', detalle=detalle)
        audit(request, 'guarda_importacion_cambiada', company=request.company, inicio=inicio.pk,
              apertura=evento.apertura_id, **detalle)
    return inicio, True


class GuardaImportacionApi(api.ApiContable):
    permisos = {'POST': apertura.CONFIRMAR}

    def post(self, request):
        inicio, cambiada = cambiar(request, api.cuerpo(request))
        return JsonResponse({'configuracion': inicio_contable.dict_configuracion(inicio), 'cambiada': cambiada})


# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = [
    path('api/apertura/guarda-importacion/', GuardaImportacionApi.as_view(), name='contabilidad_apertura_guarda_importacion'),
]
