"""Asistente de configuración de facturación: /configuracion/facturacion/ (Propietario y Administrador),
«Locales y puntos de emisión»: /configuracion/puntos/ (catálogo y autorizaciones para Propietario y Administrador;
selección del punto para cualquier usuario con rol) y «Diseño de factura»: /configuracion/diseno-factura/ (piloto;
Propietario y Administrador)."""
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.generic import TemplateView

from config import settings
from core.comprobantes import ride_muestra, ride_styles
from core.configuracion import catastro_sri as catastro
from core.configuracion import diseno as dz
from core.configuracion import numeracion as nm
from core.configuracion import puntos as pt
from core.configuracion import servicios as sv
from core.configuracion.forms import (AmbienteFirmaForm, AutorizacionForm, ConfirmacionForm, ConfirmarPuntoForm,
                                      EmpresaForm, EstablecimientoForm, NumeracionPuntoForm, PuntoForm, SecuenciaForm)
from core.pos.models import EmissionPoint, Establishment
from core.pos.utilities import printer
from core.security.mixins import PERMISSION_DENIED_MESSAGE, SessionGroupMixin
from core.tenancy.models import audit
from core.tenancy.pestanas import EMPRESA_CAMBIADA, empresa_cambiada, rechazo_empresa_cambiada


def avisar(request, nivel, texto):
    """Mensaje que el asistente muestra en la propia página (etiqueta «configuracion»)."""
    messages.add_message(request, nivel, texto, extra_tags='configuracion')


def quiere_json(request):
    """Petición del frontend (fetch/XHR) que espera JSON en vez de redirección."""
    return (request.headers.get('x-requested-with') == 'XMLHttpRequest'
            or request.headers.get('accept', '').startswith('application/json')
            or request.POST.get('formato') == 'json')


def destino_seguro(request, por_defecto=settings.LOGIN_REDIRECT_URL):
    """`next` del POST solo si es una ruta de este mismo sitio."""
    url = request.POST.get('next') or ''
    if url.startswith('/') and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                                               require_https=request.is_secure()):
        return url
    return por_defecto


class ConfiguracionAccessMixin(SessionGroupMixin):
    """Solo los roles con el módulo «Configuración de facturación» (Propietario y Administrador)."""

    def get_group_module(self, group):
        return group.groupmodule_set.filter(module__url=sv.URL).first()

    def has_access(self, group):
        return self.get_group_module(group) is not None


class InicioView(ConfiguracionAccessMixin, TemplateView):
    """Retoma el asistente en el primer paso pendiente."""

    def get(self, request, *args, **kwargs):
        return HttpResponseRedirect(f'{sv.URL}paso/{sv.estado(request.company)["paso_actual"]}/')


class EstadoView(ConfiguracionAccessMixin, TemplateView):
    """Estado en JSON para el frontend (barra de progreso, avisos)."""

    def get(self, request, *args, **kwargs):
        e = sv.estado(request.company)
        return JsonResponse({
            'completo': e['completo'], 'paso_actual': e['paso_actual'], 'pasos': e['pasos'],
            'ambiente': e['ambiente'], 'punto': e['punto_codigo'], 'documentos': e['documentos'],
            'firma': e['firma'], 'requisitos': e['requisitos'],
        })


class PasoView(ConfiguracionAccessMixin, TemplateView):
    template_name = 'configuracion/asistente.html'

    def dispatch(self, request, *args, **kwargs):
        if kwargs['paso'] not in range(1, 6):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if self.kwargs['paso'] == 3 and nm.numeracion_habilitada(request.company):
            return ir_a_numeracion(request)
        return super().get(request, *args, **kwargs)

    # ------------------------------------------------------------ contexto

    def ambiente_elegido(self):
        valor = self.request.POST.get('ambiente') or self.request.GET.get('ambiente')
        return int(valor) if valor in ('1', '2') else self.request.company.environment_type

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        company = self.request.company
        paso = self.kwargs['paso']
        estado = sv.estado(company)
        context.update({'title': 'Configuración de facturación', 'paso': paso, 'estado': estado,
                        'titulo_paso': dict(sv.PASOS)[paso], 'mensajes': sv.MENSAJES,
                        'numeracion_piloto': nm.numeracion_habilitada(company)})
        if paso == 1:
            context.setdefault('form', EmpresaForm(instance=company))
        elif paso == 2:
            context['establecimientos'] = Establishment.all_companies.filter(company=company).prefetch_related('points')
            context.setdefault('form_establecimiento', EstablecimientoForm(company=company))
            context.setdefault('form_punto', PuntoForm(company=company))
            context['puede_agregar_punto'] = context['form_punto'].fields['establishment'].queryset.exists()
            punto = estado['punto']
            context.setdefault('form_confirmar', ConfirmarPuntoForm(company=company, initial={'point': punto.pk if punto else None}))
        elif paso == 3:
            ambiente = self.ambiente_elegido()
            punto = estado['punto']
            context.update({'ambiente': ambiente, 'ambientes': sv.AMBIENTES, 'punto': punto})
            context.setdefault('documentos', self.documentos(company, punto, ambiente))
        elif paso == 4:
            from core.suscripciones.servicios import tiene_plan
            context.setdefault('form', AmbienteFirmaForm(initial={'environment_type': company.environment_type,
                                                                  'confirm_production': estado['setup'].production_confirmed}))
            context['firma_habilitada'] = tiene_plan(company)
        elif paso == 5:
            context.setdefault('form', ConfirmacionForm())
        return context

    def documentos(self, company, punto, ambiente, datos=None):
        filas = []
        for tipo, nombre in sv.DOCUMENTOS:
            r = sv.secuencia(company, punto, ambiente, tipo)
            inicial = {'mode': 'mantener', 'last_number': r.last_number_full()} if r else {'mode': 'nuevo'}
            form = SecuenciaForm(datos, prefix=tipo, initial=inicial) if datos is not None else SecuenciaForm(prefix=tipo, initial=inicial)
            filas.append({'tipo': tipo, 'nombre': nombre, 'secuencia': r, 'form': form,
                          'utilizada': bool(r and r.is_used), 'proximo': r.next_number_full() if r else ''})
        return filas

    # ------------------------------------------------------------ envío

    def post(self, request, *args, **kwargs):
        paso = self.kwargs['paso']
        if paso == 3 and nm.numeracion_habilitada(request.company):   # piloto: la numeración se configura en «Numeración»
            return ir_a_numeracion(request)
        manejador = getattr(self, f'post_paso_{paso}')
        return manejador(request, request.company)

    def siguiente(self, paso, mensaje):
        avisar(self.request, messages.SUCCESS, mensaje)
        return HttpResponseRedirect(f'{sv.URL}paso/{min(paso + 1, 5)}/')

    def post_paso_1(self, request, company):
        form = EmpresaForm(request.POST, instance=company)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        form.save()
        audit(request, 'company_change', company=company, campos=list(form.changed_data), origen='asistente')
        sv.marcar_paso(company, 1, request)
        return self.siguiente(1, 'Datos de la empresa guardados.')

    def post_paso_2(self, request, company):
        accion = request.POST.get('action')
        if accion == 'agregar_establecimiento':
            form = EstablecimientoForm(request.POST, company=company)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form_establecimiento=form))
            datos = form.cleaned_data
            with transaction.atomic():
                est = Establishment(company=company, code=datos['code'], name=datos['name'], address=datos['address'])
                est.save()
                punto = None
                if datos['point_code']:
                    punto = EmissionPoint(company=company, establishment=est, code=datos['point_code'],
                                          description=datos['point_description'])
                    punto.save()
            audit(request, 'billing_point_change', company=company, establecimiento=est.code, accion='agregar')
            if punto:
                audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar')
                avisar(request, messages.SUCCESS, f'Establecimiento {est.code} y punto de emisión {punto.full_code} agregados.')
            else:
                avisar(request, messages.SUCCESS, f'Establecimiento {est.code} agregado.')
        elif accion == 'agregar_punto':
            form = PuntoForm(request.POST, company=company)
            if not form.fields['establishment'].queryset.exists():
                # Página abierta antes de tener establecimientos: el formulario de punto ya no se muestra
                avisar(request, messages.ERROR, sv.MENSAJES['elige_establecimiento'])
                return HttpResponseRedirect(f'{sv.URL}paso/2/')
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form_punto=form))
            punto = EmissionPoint(company=company, **form.cleaned_data)
            punto.save()
            audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar')
            avisar(request, messages.SUCCESS, f'Punto de emisión {punto.full_code} agregado.')
        elif accion == 'desactivar_punto':
            punto_id = (request.POST.get('point') or '').strip()
            punto = EmissionPoint.all_companies.filter(company=company, pk=punto_id).first() if punto_id.isascii() and punto_id.isdigit() else None
            if punto is None:
                raise Http404
            if punto.is_default or any(r.is_used for r in punto.sequences.all()):
                avisar(request, messages.ERROR, sv.MENSAJES['punto_en_uso'])
            else:
                punto.is_active = False
                punto.save(update_fields=['is_active'])
                audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='desactivar')
        elif accion == 'confirmar':
            form = ConfirmarPuntoForm(request.POST, company=company)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form_confirmar=form))
            sv.confirmar_punto(company, form.cleaned_data['point'], request)
            return self.siguiente(2, f'Emitirás desde {form.cleaned_data["point"].full_code}.')
        else:
            raise Http404
        return HttpResponseRedirect(f'{sv.URL}paso/2/')

    def post_paso_3(self, request, company):
        punto = sv.punto_predeterminado(company)
        if punto is None:
            avisar(request, messages.ERROR, sv.MENSAJES['falta_punto'])
            return HttpResponseRedirect(f'{sv.URL}paso/2/')
        ambiente = self.ambiente_elegido()
        filas = self.documentos(company, punto, ambiente, request.POST)
        invalida, hay_errores = False, False
        for fila in filas:
            form = fila['form']
            if not form.is_valid():
                hay_errores = True
                continue
            try:
                r = sv.configurar_secuencia(company, punto, ambiente, fila['tipo'], form.cleaned_data['mode'],
                                            form.cleaned_data['last_number'], form.cleaned_data['confirm'],
                                            request.user, request)
                invalida = invalida or r.confirmed_at is None
            except sv.ErrorConfiguracion as e:
                form.add_error(None, str(e))
                hay_errores = True
        if hay_errores:
            return self.render_to_response(self.get_context_data(documentos=self.documentos_con_errores(filas, company, punto, ambiente)))
        if ambiente == company.environment_type:
            sv.marcar_paso(company, 3, request, invalida=invalida)
            return self.siguiente(3, 'Numeración guardada.')
        avisar(request, messages.SUCCESS, f'Numeración de {sv.AMBIENTES[ambiente]} guardada.')
        return HttpResponseRedirect(f'{sv.URL}paso/3/?ambiente={ambiente}')

    def documentos_con_errores(self, filas, company, punto, ambiente):
        # Conserva lo escrito y los errores, con el estado actualizado de cada secuencia.
        for fila in filas:
            r = sv.secuencia(company, punto, ambiente, fila['tipo'])
            fila.update(secuencia=r, utilizada=bool(r and r.is_used), proximo=r.next_number_full() if r else '')
        return filas

    def post_paso_4(self, request, company):
        form = AmbienteFirmaForm(request.POST, request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        try:
            cambio = guardar_ambiente_y_firma(company, form.cleaned_data, request)
        except sv.ErrorConfiguracion as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form))
        sv.marcar_paso(company, 4, request, invalida=cambio)
        if cambio and not sv.paso_completo(company, sv.obtener_setup(company), 3):
            avisar(request, messages.WARNING, f'Configura la numeración para el ambiente {sv.AMBIENTES[company.environment_type]}.')
            return HttpResponseRedirect(f'{sv.URL}paso/3/')
        return self.siguiente(4, 'Ambiente y firma guardados.')

    def post_paso_5(self, request, company):
        form = ConfirmacionForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        try:
            sv.confirmar_configuracion(company, request.user, request)
        except sv.ErrorConfiguracion as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form))
        avisar(request, messages.SUCCESS, 'Configuración confirmada. Ya puedes emitir con la numeración revisada.')
        return HttpResponseRedirect(f'{sv.URL}paso/5/')


def ir_a_numeracion(request):
    """Piloto «Numeración»: el paso 3, «Otros comprobantes» y la numeración de «Locales y puntos» llevan a la pantalla
    nueva (fetch/XHR: 400 JSON con la URL)."""
    if quiere_json(request):
        return JsonResponse({'ok': False, 'mensaje': nm.MENSAJES['usa_numeracion'], 'url': nm.URL}, status=400)
    avisar(request, messages.INFO, nm.MENSAJES['usa_numeracion'])
    return HttpResponseRedirect(nm.URL)


def guardar_ambiente_y_firma(company, datos, request):
    """Paso 4. Devuelve True si cambió el ambiente (exige revisar la numeración y confirmar de nuevo)."""
    from cryptography.hazmat.primitives.serialization import pkcs12

    from core.suscripciones.servicios import tiene_plan
    archivo, clave = datos.get('electronic_signature'), datos.get('electronic_signature_key') or ''
    if archivo or clave:
        if archivo and not tiene_plan(company):
            raise sv.ErrorConfiguracion(sv.MENSAJES['firma_sin_plan'])
        if archivo:
            contenido = archivo.read()
            archivo.seek(0)
        elif company.electronic_signature:
            with open(company.electronic_signature.path, 'rb') as f:
                contenido = f.read()
        else:
            raise sv.ErrorConfiguracion('Sube el archivo de tu firma electrónica (.p12).')
        clave_efectiva = clave or company.electronic_signature_key
        if not clave_efectiva:
            raise sv.ErrorConfiguracion(sv.MENSAJES['firma_sin_clave'])
        try:
            pkcs12.load_key_and_certificates(contenido, clave_efectiva.encode())
        except Exception:  # noqa: BLE001 - archivo dañado o clave incorrecta
            raise sv.ErrorConfiguracion(sv.MENSAJES['firma_clave']) from None
        if archivo:
            company.electronic_signature.save(archivo.name, archivo, save=False)
        company.electronic_signature_key = clave_efectiva
    ambiente = datos['environment_type']
    cambio = company.environment_type != ambiente
    company.environment_type = ambiente
    company.save()
    setup = sv.obtener_setup(company)
    setup.production_confirmed = ambiente == sv.PRODUCCION and bool(datos.get('confirm_production'))
    setup.save(update_fields=['production_confirmed', 'updated_at'])
    audit(request, 'company_change', company=company, origen='asistente', ambiente=ambiente,
          firma_actualizada=bool(archivo), clave_actualizada=bool(clave))
    return cambio


class OtrosComprobantesView(ConfiguracionAccessMixin, TemplateView):
    """Numeración de los comprobantes opcionales (retención, …): se configura y confirma en un paso."""
    template_name = 'configuracion/otros.html'

    def get(self, request, *args, **kwargs):
        if nm.numeracion_habilitada(request.company):
            return ir_a_numeracion(request)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        company = self.request.company
        punto, filas = sv.otros_documentos(company)
        enviado = kwargs.get('formularios', {})
        for fila in filas:
            r = fila['secuencia']
            inicial = {'mode': 'mantener', 'last_number': r.last_number_full()} if r else {'mode': 'nuevo'}
            fila['form'] = enviado.get(fila['tipo']) or SecuenciaForm(prefix=fila['tipo'], initial=inicial)
        context.update({'title': 'Otros comprobantes', 'punto': punto, 'documentos': filas,
                        'setup_completo': sv.obtener_setup(company).completed_at is not None,
                        'ambiente': sv.AMBIENTES.get(company.environment_type)})
        return context

    def post(self, request, *args, **kwargs):
        if nm.numeracion_habilitada(request.company):
            return ir_a_numeracion(request)
        tipo = request.POST.get('tipo', '')
        if tipo not in dict(sv.OTROS_DOCUMENTOS):
            raise Http404
        form = SecuenciaForm(request.POST, prefix=tipo)
        if form.is_valid():
            try:
                r = sv.configurar_otro_documento(request.company, tipo, form.cleaned_data['mode'],
                                                 form.cleaned_data['last_number'], form.cleaned_data['confirm'],
                                                 request.user, request)
                avisar(request, messages.SUCCESS, f'Numeración de {sv.NOMBRE_DOCUMENTO[tipo]} confirmada: el próximo será '
                                                  f'{r.next_number_full()}.')
                return HttpResponseRedirect(sv.URL_OTROS)
            except sv.ErrorConfiguracion as e:
                form.add_error(None, str(e))
        return self.render_to_response(self.get_context_data(formularios={tipo: form}))



# ---------------------------------------------------------------- locales y puntos de emisión

class PuntosAccessMixin(SessionGroupMixin):
    """Solo los roles con el módulo «Locales y puntos de emisión» (Propietario y Administrador)."""

    def get_group_module(self, group):
        return group.groupmodule_set.filter(module__url=pt.URL).first()

    def has_access(self, group):
        return self.get_group_module(group) is not None


class PuntosView(PuntosAccessMixin, TemplateView):
    """Catálogo de locales y puntos, numeración por punto y puntos autorizados por usuario."""
    template_name = 'configuracion/puntos.html'

    def get_context_data(self, **kwargs):
        company = self.request.company
        context = super().get_context_data(**kwargs)
        context.update({
            'title': 'Locales y puntos de emisión',
            'estado': pt.estado(self.request),
            'form_establecimiento': kwargs.get('form_establecimiento') or EstablecimientoForm(company=company),
            'form_punto': kwargs.get('form_punto') or PuntoForm(company=company),
            'form_numeracion': kwargs.get('form_numeracion') or NumeracionPuntoForm(company=company),
            'form_autorizacion': kwargs.get('form_autorizacion') or AutorizacionForm(company=company, activos=False),
            'mensajes': {**sv.MENSAJES, **pt.MENSAJES},
            'url_asistente': sv.URL, 'url_estado': pt.URL + 'estado.json', 'url_seleccionar': pt.URL_SELECCIONAR,
            'numeracion_piloto': nm.numeracion_habilitada(company), 'url_numeracion': nm.URL,
        })
        return context

    def respuesta(self, request, mensaje, form=None, nombre_form=None, estado_http=200):
        """Redirección con aviso (formularios normales) o JSON (fetch/XHR)."""
        if quiere_json(request):
            datos = {'ok': estado_http == 200, 'mensaje': mensaje}
            if form is not None and form.errors:
                datos['errores'] = form.errors.get_json_data()
            if estado_http == 200:
                datos['estado'] = pt.estado(request)
            return JsonResponse(datos, status=estado_http)
        if form is not None and form.errors:
            avisar(request, messages.ERROR, mensaje)
            return self.render_to_response(self.get_context_data(**{nombre_form: form}))
        avisar(request, messages.SUCCESS if estado_http == 200 else messages.ERROR, mensaje)
        return HttpResponseRedirect(pt.URL)

    def post(self, request, *args, **kwargs):
        company = request.company
        accion = request.POST.get('action')
        try:
            if accion == 'agregar_establecimiento':
                form = EstablecimientoForm(request.POST, company=company)
                if not form.is_valid():
                    return self.respuesta(request, 'Revisa los datos del establecimiento.', form, 'form_establecimiento', 400)
                datos = form.cleaned_data
                with transaction.atomic():
                    est = Establishment(company=company, code=datos['code'], name=datos['name'], address=datos['address'])
                    est.save()
                    punto = None
                    if datos['point_code']:
                        punto = EmissionPoint(company=company, establishment=est, code=datos['point_code'],
                                              description=datos['point_description'])
                        punto.save()
                audit(request, 'billing_point_change', company=company, establecimiento=est.code, accion='agregar')
                if punto:
                    audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar')
                    return self.respuesta(request, f'Establecimiento {est.code} y punto de emisión {punto.full_code} agregados.')
                return self.respuesta(request, f'Establecimiento {est.code} agregado.')
            if accion == 'agregar_punto':
                form = PuntoForm(request.POST, company=company)
                if not form.is_valid():
                    return self.respuesta(request, 'Revisa los datos del punto de emisión.', form, 'form_punto', 400)
                punto = EmissionPoint(company=company, **form.cleaned_data)
                punto.save()
                audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar')
                return self.respuesta(request, f'Punto de emisión {punto.full_code} agregado.')
            if accion in ('activar_punto', 'desactivar_punto'):
                punto = pt.activar_punto(request, request.POST.get('point'), accion == 'activar_punto')
                clave = 'punto_activado' if accion == 'activar_punto' else 'punto_desactivado'
                return self.respuesta(request, pt.MENSAJES[clave].format(punto=punto.full_code))
            if accion == 'numeracion':
                if nm.numeracion_habilitada(company):   # piloto: la numeración se configura en «Numeración»
                    return ir_a_numeracion(request)
                form = NumeracionPuntoForm(request.POST, company=company)
                if not form.is_valid():
                    return self.respuesta(request, 'Revisa los datos de la numeración.', form, 'form_numeracion', 400)
                d = form.cleaned_data
                r = pt.configurar_numeracion(request, d['point'].pk, d['tipo'], d['ambiente'], d['mode'], d['last_number'], d['confirm'])
                return self.respuesta(request, (f'Numeración de {sv.NOMBRE_DOCUMENTO[d["tipo"]]} de {d["point"].full_code} en '
                                                f'{sv.AMBIENTES[d["ambiente"]]} confirmada: próximo {r.next_number_full()}.'))
            if accion in ('subir_logo', 'quitar_logo', 'nombre_comercial'):
                est = pt.establecimiento_de(company, request.POST.get('establishment'))
                if est is None:   # de otra empresa, inexistente o mal escrito
                    if quiere_json(request):
                        return JsonResponse({'ok': False, 'mensaje': pt.MENSAJES['establecimiento_desconocido']}, status=404)
                    raise Http404
                if accion == 'subir_logo':
                    est = pt.subir_logo(request, est, request.FILES.get('logo'))
                    return self.respuesta(request, pt.MENSAJES['logo_subido'].format(establecimiento=est.code))
                if accion == 'quitar_logo':
                    est = pt.quitar_logo(request, est)
                    return self.respuesta(request, pt.MENSAJES['logo_quitado'].format(establecimiento=est.code))
                est, mensaje = pt.guardar_nombre_comercial(request, est, request.POST.get('tradename', ''))
                return self.respuesta(request, mensaje)
            if accion in ('autorizar', 'quitar_autorizacion'):
                form = AutorizacionForm(request.POST, company=company, activos=accion == 'autorizar')
                if not form.is_valid():
                    return self.respuesta(request, 'Elige un usuario de la empresa y un punto de emisión.', form, 'form_autorizacion', 400)
                if accion == 'autorizar':
                    usuario, punto = pt.autorizar(request, form.cleaned_data['user'].pk, form.cleaned_data['point'].pk)
                    return self.respuesta(request, f'{usuario.names or usuario.username} puede emitir desde {punto.full_code}.')
                usuario, punto = pt.quitar_autorizacion(request, form.cleaned_data['user'].pk, form.cleaned_data['point'].pk)
                return self.respuesta(request, f'{usuario.names or usuario.username} ya no tiene autorizado {punto.full_code}.')
        except (pt.ErrorPunto, sv.ErrorConfiguracion) as e:
            return self.respuesta(request, str(e), estado_http=400)
        raise Http404


class PuntosEstadoView(PuntosAccessMixin, View):
    """Catálogo en JSON para el frontend (Propietario y Administrador)."""

    def get(self, request, *args, **kwargs):
        return JsonResponse(pt.estado(request))


class SeleccionView(LoginRequiredMixin, View):
    """Punto activo y elegibles del usuario en la empresa activa (cualquier usuario con rol)."""

    def get(self, request, *args, **kwargs):
        return JsonResponse(pt.seleccion_json(request))


class SeleccionarView(LoginRequiredMixin, View):
    """POST punto=<id> [next=<ruta>]: fija el punto desde el que emite el usuario en la empresa activa. Solo cambia su
    preferencia: ni el predeterminado de la empresa ni la selección de otros usuarios ni los formularios ya abiertos."""

    def post(self, request, *args, **kwargs):
        try:
            pt.seleccionar(request, request.POST.get('punto'))
        except pt.ErrorPunto as e:
            if quiere_json(request):
                return JsonResponse({'error': str(e)}, status=400)
            messages.error(request, str(e))
            return HttpResponseRedirect(destino_seguro(request))
        if quiere_json(request):
            return JsonResponse({'ok': True, 'seleccion': pt.seleccion_json(request)})
        return HttpResponseRedirect(destino_seguro(request))


# ---------------------------------------------------------------- diseño de factura (piloto)

class DisenoFacturaAccessMixin(SessionGroupMixin):
    """Módulo «Diseño de factura» (Propietario y Administrador: core/tenancy/roles.py), solo para las empresas del piloto.

    La empresa es siempre la de la sesión (request.company). Fuera del piloto la pantalla vuelve al tablero con un aviso y
    la vista previa y el guardado responden 404. Un envío o una vista previa armados para otra empresa (pestaña que cambió
    de empresa) se rechazan antes que cualquier otra cosa y sin guardar nada: el formulario normal vuelve a la pantalla
    con el aviso; la vista previa (iframe o pestaña nueva) responde 409 con el aviso en texto, y fetch/XHR, 409 JSON
    empresa_cambiada."""
    pagina = True

    def get_group_module(self, group):
        return group.groupmodule_set.filter(module__url=dz.URL).first()

    def has_access(self, group):
        return self.get_group_module(group) is not None

    def deny(self, request):
        if request.method == 'GET' and not self.pagina:   # la vista previa no es una página a la que volver
            return JsonResponse({'error': PERMISSION_DENIED_MESSAGE}, status=403)
        return super().deny(request)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if (request.method != 'GET' or not self.pagina) and empresa_cambiada(request):
            if quiere_json(request):
                return rechazo_empresa_cambiada(request)
            if self.pagina:   # «Guardar diseño» desde la pestaña vieja: de vuelta a la pantalla, ya con la empresa activa
                avisar(request, messages.ERROR, EMPRESA_CAMBIADA)
                return HttpResponseRedirect(dz.URL)
            return HttpResponse(EMPRESA_CAMBIADA, status=409, content_type='text/plain; charset=utf-8')
        if not dz.diseno_habilitado(getattr(request, 'company', None)):
            if request.method == 'GET' and self.pagina:
                messages.warning(request, dz.MENSAJE_NO_DISPONIBLE)
                return HttpResponseRedirect('/dashboard/')
            raise Http404
        return super().dispatch(request, *args, **kwargs)


CAMPOS_PRESENTACION_FACTURA = ('fuente', 'encabezado', 'pie_comercial')


class DisenoFacturaView(DisenoFacturaAccessMixin, TemplateView):
    """Elegir una de las cinco plantillas de FacturaPorAquí y los colores del comercio; se aplica a las facturas NUEVAS."""
    template_name = 'configuracion/diseno_factura.html'
    http_method_names = ['get', 'post']

    def get_context_data(self, current=None, form_error=None, **kwargs):
        context = super().get_context_data(**kwargs)
        company = self.request.company
        current = current or dz.actual(company)
        guardado = dz.diseno_guardado(company)
        context.update({
            'title': 'Diseño de factura', 'styles': ride_styles.catalog(), 'current': current, 'form_error': form_error,
            'fuentes': [(key, value[0]) for key, value in ride_styles.FUENTES.items()],
            'max_encabezado': ride_styles.MAX_ENCABEZADO, 'max_pie': ride_styles.MAX_PIE_COMERCIAL,
            'proveedor_fijo': ride_styles.PROVEEDOR_FIJO,
            'preview_url': self.url_muestra(current), 'tiene_diseno': guardado is not None,
            'diseno_anterior': guardado is not None and guardado.version < ride_styles.VERSION_PERSONALIZADA,
        })
        return context

    def url_muestra(self, current):
        from django.urls import reverse
        consulta = urlencode({'empresa': self.request.company.pk, 'style': current['id'], 'primary': current['primary'],
                              'secondary': current['secondary'],
                              **{key: current.get(key, '') for key in CAMPOS_PRESENTACION_FACTURA if current.get(key)}})
        return f'{reverse("diseno_factura_preview")}?{consulta}'

    def post(self, request, *args, **kwargs):
        company = request.company   # nunca un id del formulario (el campo `empresa` solo sirve para el 409)
        personalizacion = {key: request.POST[key] for key in CAMPOS_PRESENTACION_FACTURA if key in request.POST}
        datos, error = dz.validar(request.POST.get('style'), request.POST.get('primary'), request.POST.get('secondary'),
                                  personalizacion=personalizacion or None)
        if error:
            current = ride_styles.normalize(request.POST.get('style'), request.POST.get('primary'), request.POST.get('secondary'))
            current.update(ride_styles.opciones_personalizacion(**personalizacion))
            return self.render_to_response(self.get_context_data(current=current, form_error=error), status=400)
        dz.guardar(request, company, datos)
        avisar(request, messages.SUCCESS, 'Diseño guardado. Se aplicará a las facturas nuevas; las ya emitidas no cambian.')
        return HttpResponseRedirect(dz.URL)


@method_decorator(xframe_options_sameorigin, name='dispatch')
class DisenoFacturaMuestraView(DisenoFacturaAccessMixin, View):
    """PDF de una factura de MUESTRA (comprobante ficticio en memoria) con el estilo y los colores de la consulta.

    No crea filas ni archivos, no toca secuencias ni cupo. Se muestra en un iframe de la propia pantalla (X-Frame-Options
    SAMEORIGIN solo aquí; el resto del sitio sigue en DENY) y no se guarda en ninguna caché."""
    pagina = False
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        estilo = ride_styles.normalize(request.GET.get('style'), request.GET.get('primary'), request.GET.get('secondary'))
        copia = {**estilo, 'version': ride_styles.VERSION_PERSONALIZADA,
                 **ride_styles.opciones_personalizacion(
                     **{key: request.GET.get(key) for key in CAMPOS_PRESENTACION_FACTURA})}
        contexto = ride_muestra.contexto(request.company, estilo['id'], estilo['primary'], estilo['secondary'])
        contexto['ride_style'] = ride_styles.context_from_copy(copia)
        pdf = printer.create_pdf(context=contexto, template_name='sale/format/invoice.html')
        respuesta = HttpResponse(pdf, content_type='application/pdf')
        respuesta['Content-Disposition'] = 'inline; filename="factura-de-muestra.pdf"'
        respuesta['Cache-Control'] = 'private, no-store'
        return respuesta


# ---------------------------------------------------------------- numeración en una pantalla (piloto)

class NumeracionAccessMixin(SessionGroupMixin):
    """Módulo «Numeración» (Propietario y Administrador: core/tenancy/roles.py), solo para las empresas del piloto
    (FPA_NUMERACION_PILOTO). Fuera del piloto la pantalla y la lista del SRI vuelven a «Locales y puntos» con un aviso y
    lo demás (JSON y envíos) responde 404. Un envío armado para otra empresa (campo `empresa` de una pestaña que cambió de
    empresa) se rechaza antes de nada: formulario normal, de vuelta a la pantalla con el aviso; fetch/XHR, 409 JSON."""
    pagina = True

    def get_group_module(self, group):
        return group.groupmodule_set.filter(module__url=nm.URL).first()

    def has_access(self, group):
        return self.get_group_module(group) is not None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.method == 'POST' and empresa_cambiada(request):
            if quiere_json(request):
                return rechazo_empresa_cambiada(request)
            avisar(request, messages.ERROR, EMPRESA_CAMBIADA)
            return HttpResponseRedirect(nm.URL)
        if not nm.numeracion_habilitada(getattr(request, 'company', None)):
            if request.method == 'GET' and self.pagina and not quiere_json(request):
                messages.warning(request, nm.MENSAJES['no_disponible'])
                return HttpResponseRedirect(pt.URL)
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class NumeracionView(NumeracionAccessMixin, TemplateView):
    """Tabla establecimientos/puntos × documentos con el PRÓXIMO número de cada uno; revisión y confirmación en lote."""
    template_name = 'configuracion/numeracion.html'
    http_method_names = ['get', 'post']

    def ambiente(self):
        return nm.ambiente_de(self.request.POST.get('ambiente') or self.request.GET.get('ambiente'), self.request.company)

    def get_context_data(self, revision=None, errores_punto=None, **kwargs):
        context = super().get_context_data(**kwargs)
        company = self.request.company
        ambiente = self.ambiente()
        tabla = nm.estado(company, ambiente)
        valores = revision['valores'] if revision else {}
        errores = revision['errores'] if revision else {}
        originales = revision.get('originales', {}) if revision else {}
        for est in tabla['establecimientos']:
            est['error_punto'] = (errores_punto or {}).get(est['id'])
            for p in est['puntos']:
                for c in p['celdas']:
                    c['valor'] = valores.get(c['campo'], '' if c['proximo'] is None else str(c['proximo'])) \
                        if revision else ('' if c['proximo'] is None else str(c['proximo']))
                    # Tras una revisión se conserva el valor que mostraba la pantalla al revisar (o-…): si alguien emite
                    # entre revisar y confirmar, una celda no tocada no se confunde con un retroceso.
                    c['original_valor'] = originales.get(c['original'], '' if c['proximo'] is None else str(c['proximo']))
                    c['error'] = errores.get(c['campo'])
        context.update({
            'title': 'Numeración', 'tabla': tabla, 'revision': revision, 'empresa_id': company.pk,
            'hay_errores': bool(errores), 'mensajes': nm.MENSAJES,
            'valores_confirmar': sorted((revision or {}).get('valores', {}).items()) if revision and not errores else [],
            'originales_confirmar': sorted(originales.items()) if revision and not errores else [],
            'puede_confirmar': bool(revision and not errores and (revision['acciones'] or revision.get('completa_paso_3'))),
        })
        return context

    # ------------------------------------------------------------ envío

    def json_o_pagina(self, request, datos, estado_http, **contexto):
        if quiere_json(request):
            return JsonResponse(datos, status=estado_http)
        return self.render_to_response(self.get_context_data(**contexto), status=estado_http)

    def post(self, request, *args, **kwargs):
        accion = request.POST.get('action')
        try:
            if accion == 'revisar':
                return self.revisar(request)
            if accion == 'aplicar':
                return self.aplicar(request)
            if accion == 'agregar_punto':
                return self.agregar_punto(request)
            if accion == 'crear_desde_sri':
                return self.crear_desde_sri(request)
        except nm.NoEncontrado:
            if quiere_json(request):
                return JsonResponse({'ok': False, 'mensaje': pt.MENSAJES['punto_desconocido']}, status=404)
            raise Http404
        raise Http404

    def revisar(self, request):
        revision = nm.revisar(request.company, self.ambiente(), request.POST)
        ok = not revision['errores']
        mensaje = revision['resumen'] if ok else nm.MENSAJES['revision_errores'].format(
            cantidad=nm.cantidad(len(revision['errores'])))
        return self.json_o_pagina(request, {'ok': ok, 'mensaje': mensaje, 'revision': nm.revision_json(revision)},
                                  200 if ok else 400, revision=revision)

    def aplicar(self, request):
        ambiente = self.ambiente()
        if request.POST.get('confirmo') not in ('on', 'true', '1'):
            revision = nm.revisar(request.company, ambiente, request.POST)
            if quiere_json(request):
                return JsonResponse({'ok': False, 'mensaje': nm.MENSAJES['confirmar_lote'],
                                     'revision': nm.revision_json(revision)}, status=400)
            avisar(request, messages.ERROR, nm.MENSAJES['confirmar_lote'])
            return self.render_to_response(self.get_context_data(revision=revision), status=400)
        try:
            revision = nm.aplicar(request, ambiente, request.POST)
        except nm.LoteSimultaneo as e:
            if quiere_json(request):
                return JsonResponse({'ok': False, 'codigo': 'envio_simultaneo', 'mensaje': str(e)}, status=409)
            avisar(request, messages.ERROR, str(e))
            return HttpResponseRedirect(f'{nm.URL}?ambiente={ambiente}')
        except nm.ErrorLote as e:
            if quiere_json(request):
                return JsonResponse({'ok': False, 'mensaje': str(e), 'revision': nm.revision_json(e.revision)}, status=400)
            return self.render_to_response(self.get_context_data(revision=e.revision), status=400)
        siguiente = f'{sv.URL}paso/4/' if revision.get('paso_3') else None
        if quiere_json(request):
            return JsonResponse({'ok': True, 'mensaje': revision['mensaje'], 'aplicadas': len(revision['acciones']),
                                 'revision': nm.revision_json(revision), 'paso_3': revision.get('paso_3', False),
                                 'url_siguiente': siguiente, 'estado': nm.estado(request.company, ambiente)})
        avisar(request, messages.SUCCESS, revision['mensaje'])
        if siguiente:
            avisar(request, messages.INFO, nm.MENSAJES['paso_3_listo'])
        return HttpResponseRedirect(f'{nm.URL}?ambiente={ambiente}')

    def agregar_punto(self, request):
        company = request.company
        form = PuntoForm(request.POST, company=company, prefix='p')
        if not form.is_valid():
            errores = [str(e) for lista in form.errors.values() for e in lista]
            mensaje = 'Revisa los datos del punto de emisión: ' + ' '.join(errores)
            est_id = request.POST.get('p-establishment')
            return self.json_o_pagina(request, {'ok': False, 'mensaje': mensaje, 'errores': form.errors.get_json_data()}, 400,
                                      errores_punto={int(est_id): mensaje} if str(est_id or '').isdigit() else None)
        punto = EmissionPoint(company=company, **form.cleaned_data)
        punto.save()
        audit(request, 'billing_point_change', company=company, punto=punto.full_code, accion='agregar', origen='numeracion')
        mensaje = nm.MENSAJES['punto_agregado'].format(punto=punto.full_code)
        if quiere_json(request):
            return JsonResponse({'ok': True, 'mensaje': mensaje, 'punto': {'id': punto.pk, 'codigo_completo': punto.full_code},
                                 'estado': nm.estado(company, self.ambiente())})
        avisar(request, messages.SUCCESS, mensaje)
        return HttpResponseRedirect(f'{nm.URL}?ambiente={self.ambiente()}')

    def crear_desde_sri(self, request):
        try:
            creados, ya = catastro.crear_desde_sri(request, request.POST.getlist('sri'))
        except catastro.ErrorSRI as e:
            estado_http = {'sri_nada_elegido': 400, 'sri_no_listado': 400, 'sri_ruc': 400, 'sri_concurrente': 409}.get(e.codigo, 502)
            if quiere_json(request):
                return JsonResponse({'ok': False, 'codigo': e.codigo, 'mensaje': str(e), 'reintentar': nm.URL_SRI_JSON},
                                    status=estado_http)
            avisar(request, messages.ERROR, str(e))
            return HttpResponseRedirect(nm.URL_SRI)
        partes = []
        if creados:
            partes.append(catastro.MENSAJES['sri_creados'].format(codigos=', '.join(creados)))
        if ya:
            partes.append(catastro.MENSAJES['sri_ya_existian'].format(codigos=', '.join(ya)))
        mensaje = ' '.join(partes)
        if quiere_json(request):
            return JsonResponse({'ok': True, 'mensaje': mensaje, 'creados': creados, 'ya_existian': ya,
                                 'estado': nm.estado(request.company, self.ambiente())})
        avisar(request, messages.SUCCESS, mensaje)
        return HttpResponseRedirect(nm.URL)


class NumeracionEstadoView(NumeracionAccessMixin, View):
    """Tabla en JSON (?ambiente=1|2; por defecto, el de la empresa)."""
    pagina = False

    def get(self, request, *args, **kwargs):
        return JsonResponse(nm.estado(request.company, nm.ambiente_de(request.GET.get('ambiente'), request.company)))


class NumeracionSriView(NumeracionAccessMixin, TemplateView):
    """Establecimientos del RUC de la empresa activa en el catastro del SRI (solo lectura; nunca otro RUC): página con
    casillas para crearlos (/sri/) o JSON (/sri.json)."""
    template_name = 'configuracion/numeracion_sri.html'
    http_method_names = ['get']
    formato = 'html'

    def dispatch(self, request, *args, **kwargs):
        self.pagina = self.formato == 'html'
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        company = request.company
        try:
            filas, error = catastro.lista_para(company), None
        except catastro.ErrorSRI as e:
            filas, error = None, e
        if self.formato == 'json':
            if error is not None:
                return JsonResponse({'ok': False, 'codigo': error.codigo, 'mensaje': str(error), 'reintentar': nm.URL_SRI_JSON},
                                    status=400 if error.codigo == 'sri_ruc' else 502)
            return JsonResponse({'ok': True, 'ruc': company.ruc, 'establecimientos': filas,
                                 'mensaje': None if filas else catastro.MENSAJES['sri_sin_datos'].format(ruc=company.ruc),
                                 'mensajes': catastro.MENSAJES})
        contexto = self.get_context_data(filas=filas, error=error, ruc=company.ruc, empresa_id=company.pk,
                                         title='Establecimientos en el SRI',
                                         sin_datos=catastro.MENSAJES['sri_sin_datos'].format(ruc=company.ruc))
        return self.render_to_response(contexto, status=200 if error is None else 502)
