"""Acceso a los módulos de facturación y ventas según el plan de la empresa activa.

- Sin plan pagado (gratuito): los módulos de pago no se abren.
- Plan vencido: se consultan los comprobantes, pero no se crea ni se emite nada.
- Cupo agotado (en producción): todo sigue abierto salvo emitir.
La comprobación definitiva al emitir está en cupo.emitir_con_cupo; esto evita
llegar a formularios que no se podrán guardar.
"""
from django.contrib import messages
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone

from core.pos import clave_envio
from core.security.session import get_group
from core.suscripciones.reglas import (MENSAJE_COMPLEMENTO, MENSAJE_SOLO_ILIMITADO, URL_SUSCRIPCION, complemento_habilitado,
                                      es_emision, requiere_complemento, requiere_ilimitado, requiere_plan)
from core.suscripciones.servicios import estado_de_peticion

ESCRITURA = ('/add/', '/update/', '/delete/')
ACCIONES_DE_CONSULTA = ('send_invoice_by_email',)


def puede_gestionar_plan(request):
    if request.user.is_superuser:
        return True
    group = get_group(request)
    return group is not None and group.groupmodule_set.filter(module__url=URL_SUSCRIPCION).exists()


def mensaje_de_bloqueo(estado):
    if estado.gratuito:
        return ('La facturación y las ventas se activan con un plan anual. '
                'Mientras tanto puedes usar el inventario con el plan gratuito.')
    if estado.vencido:
        return (f'Tu {estado.ultimo.plan.name} venció el {timezone.localtime(estado.ultimo.ends_at):%d/%m/%Y}. '
                'Puedes consultar tus comprobantes; renueva el plan para volver a emitir.')
    p = estado.periodo
    return (f'Usaste los {p.document_limit} documentos de tu {p.plan.name}. '
            'Renueva o pasa al plan ilimitado para seguir emitiendo.')


def _solo_consulta(request):
    if request.method == 'GET':
        return not any(parte in request.path for parte in ESCRITURA)
    accion = request.POST.get('action', '')
    return accion.startswith('search') or accion in ACCIONES_DE_CONSULTA


def causa_licencia(request):
    """Lo que el contrato de capacidades añade a un 403 de licencia, sin quitar nada de lo que ya llevaba: la causa y, en
    las rutas del Complemento Contable, el estado de su licencia (el mismo objeto de GET /contabilidad/api/capacidades/).
    En las demás rutas de pago ese objeto no se envía: describe el complemento y diría «complemento pendiente» en un
    rechazo de ventas o de importación, que es del plan."""
    datos = {'causa': 'licencia'}
    if requiere_complemento(request.path):
        from core.contabilidad.capacidades import licencia   # aquí dentro: capacidades importa este módulo
        datos['licencia'] = licencia(request)
    return datos


class PlanMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Primero el Complemento Contable: sin habilitar, no hay plan que lo abra (D9 pendiente); habilitado para revisión,
        # sigue la regla del plan pagado de abajo (rutas en RUTAS_DE_PAGO: plan base y solo consulta si venció).
        if getattr(request, 'company', None) is not None and request.user.is_authenticated \
                and requiere_complemento(request.path) and not complemento_habilitado(request.company):
            return self.bloquear(request, MENSAJE_COMPLEMENTO, plan='complemento_contable')
        if getattr(request, 'company', None) is not None and request.user.is_authenticated \
                and requiere_plan(request.path):
            estado = estado_de_peticion(request)
            if (estado.gratuito
                    or estado.vencido and (es_emision(request) or not _solo_consulta(request))
                    or estado.codigo == 'cupo_agotado' and es_emision(request)) \
                    and not clave_envio.reintento_guardado(request):   # el reintento de lo ya guardado no crea nada
                return self.bloquear(request, mensaje_de_bloqueo(estado))
        if getattr(request, 'company', None) is not None and request.user.is_authenticated \
                and requiere_ilimitado(request.path):
            estado = estado_de_peticion(request)
            if not estado.ilimitado:
                return self.bloquear(request, MENSAJE_SOLO_ILIMITADO + ' Mejora tu plan para usarla.', plan='ilimitado')
            if estado.vencido and (request.method != 'GET' or not _solo_consulta(request)):
                return self.bloquear(request, mensaje_de_bloqueo(estado))
        return self.get_response(request)

    def bloquear(self, request, mensaje, plan='requerido'):
        if plan == 'complemento_contable':
            # No se contrata todavía (D9): las páginas vuelven al inicio con el aviso; API, descargas y envíos, 403 en JSON.
            if request.method == 'GET' and not any(p in request.path for p in ('/api/', '/exportar/', '/descargar/')):
                messages.warning(request, mensaje, extra_tags='complemento')
                return HttpResponseRedirect('/dashboard/')
            from core.tenancy.pestanas import empresa_cambiada, rechazo_empresa_cambiada
            if empresa_cambiada(request):   # pestaña abierta con otra empresa: primero eso, para que recargue
                return rechazo_empresa_cambiada(request)
            return JsonResponse({'error': mensaje, 'plan': plan, 'codigo': 'complemento_pendiente', **causa_licencia(request)},
                                status=403)
        from core.tenancy.pestanas import empresa_cambiada, rechazo_empresa_cambiada
        if request.method != 'GET' and empresa_cambiada(request):   # pestaña abierta con otra empresa: primero eso
            return rechazo_empresa_cambiada(request)
        if request.method == 'GET' and '/api/' not in request.path:   # las API responden siempre JSON
            if puede_gestionar_plan(request):
                messages.warning(request, mensaje, extra_tags='plan')
                return HttpResponseRedirect(URL_SUSCRIPCION)
            messages.warning(request, mensaje + ' Pide al propietario de la empresa que active el plan.')
            return HttpResponseRedirect('/dashboard/')
        return JsonResponse({'error': mensaje, 'plan': plan, 'codigo': 'plan', **causa_licencia(request)}, status=403)
