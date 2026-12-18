"""Comprobantes adicionales emitidos desde Compras (retención 07, liquidación de compra 03): emisión y listado."""
import re
import uuid

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.generic import TemplateView

from core.comprobantes import guias as sg
from core.comprobantes import liquidaciones as sl
from core.comprobantes import notas_debito as snd
from core.comprobantes import retenciones as sv
from core.configuracion import puntos as pt
from core.comprobantes.forms import (DocumentoSustentoForm, GuiaForm, LineasGuiaFormSet, LineasLiquidacionFormSet,
                                     LineasRetencionFormSet, LiquidacionForm, MotivosNotaDebitoFormSet, NotaDebitoForm)
from core.comprobantes.models import CodigoRetencion, GuiaRemision, LiquidacionCompra, NotaDebito, Retencion
from core.pos import clave_envio, compras, emision
from core.pos.choices import INVOICE_STATUS, RETENTION_AGENT
from core.security.mixins import GroupPermissionMixin
from core.security.session import get_group

URL_LISTA = 'comprobantes_retenciones'
URL_LIQUIDACIONES = 'comprobantes_liquidaciones'
URL_NOTAS_DEBITO = 'comprobantes_notas_debito'
URL_GUIAS = 'comprobantes_guias'
FECHA = re.compile(r'\d{4}-\d{2}-\d{2}')
# Estado del filtro: uno de INVOICE_STATUS o los grupos «con_error» (devuelto, no autorizado, secuencial ya registrado) y
# «anulado_sri» (marcados como anulados en el SRI).
ESTADOS_FILTRO = {**dict(INVOICE_STATUS), 'con_error': 'Con error del SRI', 'anulado_sri': 'Anulado en el SRI'}
MENSAJE_SIN_RETENCION = ('La compra #{numero} es una {tipo} del proveedor ({codigo}): sobre ella no se emite comprobante de '
                         'retención. No se emitió nada.')


def fecha_get(valor):
    """Fecha AAAA-MM-DD de un parámetro GET; None si falta o no es una fecha válida (el filtro se ignora)."""
    valor = (valor or '').strip()
    try:
        return parse_date(valor) if FECHA.fullmatch(valor) else None
    except ValueError:
        return None


def tiene_permiso(request, codigo):
    grupo = get_group(request)
    return grupo is not None and grupo.permissions.filter(codename=codigo).exists()


def avisar_resultado(request, comprobante, resultado, nombre='Retención'):
    if resultado.get('resp'):
        nivel = messages.INFO if resultado.get('en_proceso') else messages.SUCCESS
        messages.add_message(request, nivel, resultado.get('mensaje') or f'{nombre} {comprobante.voucher_number_full} autorizada.')
    else:
        messages.error(request, resultado.get('error') or f'No se pudo emitir la {nombre.lower()}.')


class ClaveEnvioMixin:
    """Clave del envío (core/pos/clave_envio.py) de un formulario «Revisar → Emitir» que crea un documento por envío (nota
    de débito, guía de remisión). La página la conserva al repintarse (revisión o error) y una carga nueva trae otra; con
    action=emitir, un envío con la clave de un documento ya guardado vuelve al listado con el aviso, sin crear nada."""
    modelo_clave = None   # modelo con clave_envio y su restricción única (empresa, clave_envio)
    restriccion_clave = ''
    nombre_clave = ''     # «nota de débito», «guía de remisión»
    url_lista = ''

    def clave(self):
        """Clave del envío de emisión o None (sin clave, o en «Revisar»: sin idempotencia, como antes)."""
        return clave_envio.leer(self.request) if self.request.POST.get('action') == 'emitir' else None

    def contexto_clave(self):
        return {'clave_envio': clave_envio.leer(self.request) or uuid.uuid4().hex}

    def repetido(self, documento):
        """Lo que sigue a una emisión normal (aviso y listado), sin volver a generar ni enviar nada."""
        messages.info(self.request, clave_envio.mensaje(documento, self.nombre_clave))
        return HttpResponseRedirect(reverse(self.url_lista))

    def previo_del_choque(self, error, clave):
        """Documento con la clave si `error` es el choque con su restricción única (la transacción ya se deshizo)."""
        return clave_envio.existente(self.modelo_clave, clave) if clave_envio.es_choque(error, self.restriccion_clave) else None


class ComprobanteListView(GroupPermissionMixin, TemplateView):
    """Listado con reenvío al SRI y borrado de los no enviados. Las subclases fijan modelo, permisos y textos."""
    model = None
    relacionados = ('purchase',)
    campos_sustento = ('num_doc_sustento',)   # documento relacionado que también busca el filtro de texto
    nombre = ''            # «Retención», «Liquidación», «Nota de débito»: todos femeninos
    contexto = ''          # nombre de la lista en la plantilla
    titulo = ''
    url_lista = ''

    def permiso(self, accion):
        return f'{accion}_{self.model._meta.model_name}'

    def filtros(self):
        """Filtros del listado por GET (contrato en entregas/facturaporaqui/cierre-comercial/comprobantes.md): texto
        (número, identificación, razón social o documento sustento), estado y rango de fechas de registro."""
        g = self.request.GET
        desde, hasta = (fecha_get(g.get(k)) for k in ('desde', 'hasta'))
        estado = (g.get('estado') or '').strip()
        return {'q': ' '.join((g.get('q') or '').split())[:60], 'estado': estado if estado in ESTADOS_FILTRO else '',
                'desde': desde, 'hasta': hasta}

    def comprobantes(self, filtros):
        """Los 200 últimos que cumplen los filtros, sin el XML firmado (no se muestra) y con la causa del último error de
        los devueltos o no autorizados (emision.ultimos_errores, una consulta para todo el listado)."""
        qs = self.model.objects.select_related(*self.relacionados).defer('xml_signed')
        if filtros['q']:
            texto = Q()
            for campo in ('voucher_number_full', 'identificacion', 'razon_social') + self.campos_sustento:
                texto |= Q(**{f'{campo}__icontains': filtros['q']})
            sin_guiones = filtros['q'].replace('-', '')
            if sin_guiones and sin_guiones != filtros['q']:
                # La retención guarda el sustento sin guiones (15 dígitos) y el listado lo muestra con ellos.
                for campo in self.campos_sustento:
                    texto |= Q(**{f'{campo}__icontains': sin_guiones})
            qs = qs.filter(texto)
        if filtros['estado'] == 'con_error':
            qs = qs.filter(status__in=emision.CON_ERROR)
        elif filtros['estado'] == 'anulado_sri':
            qs = qs.filter(anulado_sri_fecha__isnull=False)
        elif filtros['estado']:
            qs = qs.filter(status=filtros['estado'])
        if filtros['desde']:
            qs = qs.filter(date_joined__gte=filtros['desde'])
        if filtros['hasta']:
            qs = qs.filter(date_joined__lte=filtros['hasta'])
        lista = list(qs.order_by('-id')[:200])
        causas = emision.ultimos_errores(lista)
        for c in lista:
            c.causa_error = causas.get(c.pk, '')
        return lista

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filtros = self.filtros()
        context.update({'title': self.titulo, 'filtros': filtros, 'estados_filtro': ESTADOS_FILTRO,
                        self.contexto: self.comprobantes(filtros),
                        'puede_emitir': tiene_permiso(self.request, self.permiso('add')),
                        'puede_eliminar': tiene_permiso(self.request, self.permiso('delete'))})
        # Etapa 2 (O2): enlace «Marcar como anulada en el SRI» (core/comprobantes/vistas_anulados.py).
        context['puede_anular'] = tiene_permiso(self.request, f'change_anulado_sri_{self.model._meta.model_name}')
        return context

    def post(self, request, *args, **kwargs):
        comprobante = get_object_or_404(self.model, pk=request.POST.get('id'))
        accion = request.POST.get('action')
        try:
            if accion == 'generate_invoice' and tiene_permiso(request, self.permiso('add')):
                avisar_resultado(request, comprobante, comprobante.generate_electronic_invoice(), self.nombre)
            elif accion == 'send_email' and tiene_permiso(request, self.permiso('add')):
                # Reenvío explícito por correo de un comprobante autorizado: no toca el SRI (emision.reenviar_correo).
                resultado = emision.reenviar_correo(comprobante)
                if resultado.get('resp'):
                    messages.success(request, resultado.get('mensaje') or
                                     f'{self.nombre} {comprobante.voucher_number_full} reenviada por correo.')
                else:
                    messages.error(request, resultado.get('error') or 'No se pudo reenviar el correo.')
            elif accion == 'delete' and tiene_permiso(request, self.permiso('delete')):
                with transaction.atomic():
                    # El estado se decide sobre la fila bloqueada: un envío al SRI en curso (emision._ejecutar la bloquea) termina
                    # antes y, si la dejó enviada, no se borra. Antes se decidía con el estado leído sin bloqueo.
                    actual = self.model.objects.select_for_update(of=('self',)).get(pk=comprobante.pk)
                    if actual.status in emision.BLOQUEAN_BORRADO:
                        messages.error(request, f'Esta {self.nombre.lower()} ya fue enviada al SRI y no se puede eliminar. Para dejarla '
                                                'sin efecto, anúlala en «SRI en línea».')
                    else:
                        numero = actual.voucher_number_full
                        actual.delete()
                        messages.success(request, f'{self.nombre} {numero} eliminada.')
            else:
                messages.error(request, 'Tu perfil no puede realizar esta acción.')
        except Exception as e:
            messages.error(request, str(e))
        return HttpResponseRedirect(reverse(self.url_lista))


class RetencionListView(ComprobanteListView):
    template_name = 'comprobantes/retencion/list.html'
    permission_required = 'view_retencion'
    model, nombre, contexto, titulo, url_lista = Retencion, 'Retención', 'retenciones', 'Comprobantes de retención', URL_LISTA


class LiquidacionListView(ComprobanteListView):
    template_name = 'comprobantes/liquidacion/list.html'
    permission_required = 'view_liquidacioncompra'
    campos_sustento = ()
    model, nombre, contexto, titulo, url_lista = (LiquidacionCompra, 'Liquidación', 'liquidaciones', 'Liquidaciones de compra',
                                                  URL_LIQUIDACIONES)


class NotaDebitoListView(ComprobanteListView):
    template_name = 'comprobantes/notadebito/list.html'
    permission_required = 'view_notadebito'
    relacionados = ('sale',)
    campos_sustento = ('num_doc_modificado',)
    model, nombre, contexto, titulo, url_lista = NotaDebito, 'Nota de débito', 'notas', 'Notas de débito', URL_NOTAS_DEBITO


class GuiaListView(ComprobanteListView):
    template_name = 'comprobantes/guia/list.html'
    permission_required = 'view_guiaremision'
    relacionados = ('sale',)
    model, nombre, contexto, titulo, url_lista = GuiaRemision, 'Guía de remisión', 'guias', 'Guías de remisión', URL_GUIAS


class RetencionCrearView(GroupPermissionMixin, TemplateView):
    """Retención sobre una compra: revisar (cálculo sin guardar) y luego emitir lo mismo que se revisó (huella)."""
    template_name = 'comprobantes/retencion/create.html'
    permission_required = 'add_retencion'
    avisos_sustento = ()   # advertencias de compras.datos_sustento_retencion (las fija iniciales())

    def get_compra(self):
        from core.pos.models import Purchase
        return get_object_or_404(Purchase.objects.select_related('provider'), pk=self.kwargs['compra'])

    def rechazo(self, compra):
        """Redirección a Compras con el motivo si sobre esta compra no se emite retención (notas de crédito del
        proveedor, compras.admite_retencion); None si se admite."""
        if compras.admite_retencion(compra):
            return None
        messages.error(self.request, MENSAJE_SIN_RETENCION.format(
            numero=compra.pk, tipo=compra.get_tipo_comprobante_display().lower(), codigo=compra.tipo_comprobante))
        return HttpResponseRedirect(reverse('purchase_list'))

    def get(self, request, *args, **kwargs):
        return self.rechazo(self.get_compra()) or super().get(request, *args, **kwargs)

    def iniciales(self, compra):
        """(datos del sustento, líneas sugeridas, liquidación). Con una liquidación autorizada de esta compra, la retención
        se hace sobre ella (03): 100 % del IVA (código 3) y renta 311, según la Res. NAC-DGERCGC20-00000061 y la tabla vigente."""
        liq = sl.liquidacion_vigente(compra)
        if liq is None or liq.status not in emision.AUTORIZADOS:
            ini, self.avisos_sustento = compras.datos_sustento_retencion(compra)
            # Códigos de la última retención autorizada a este proveedor, como sugerencia que se revisa antes de emitir.
            sugeridas, anterior = sv.codigos_de_la_ultima(compra, ini)
            if anterior is not None:
                self.avisos_sustento = (*self.avisos_sustento, {
                    'codigo': 'codigos_sugeridos', 'texto': f'Códigos sugeridos de la retención {anterior.voucher_number_full}, la '
                                                            'última autorizada a este proveedor: revísalos antes de calcular.'})
            return ini, sugeridas, None
        grupos = liq.impuestos_por_tarifa()
        gravadas = [(t, b) for t, b, _ in grupos if t > 0]
        inicial = {'cod_doc_sustento': '03', 'num_doc_sustento': liq.voucher_number_full, 'aut_doc_sustento': liq.access_code,
                   'fecha_doc_sustento': liq.emission_date, 'base_0': sum((b for t, b, _ in grupos if t == 0), 0),
                   'base_iva': sum((b for _, b in gravadas), 0), 'valor_iva': liq.total_iva,
                   'tarifa_iva': f'{max((t for t, _ in gravadas), default=15):.2f}'}
        hoy = timezone.localdate()
        sugeridos = [CodigoRetencion.vigente(i, c, hoy) for i, c in (('1', '311'), ('2', '3'))]
        return inicial, [{'codigo': c.pk} for c in sugeridos if c and (c.impuesto == '1' or liq.total_iva > 0)], liq

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        compra = self.get_compra()
        inicial, sugeridas, liquidacion = self.iniciales(compra)
        context.update({
            'title': 'Emitir comprobante de retención', 'compra': compra,
            'vigente': sv.retencion_vigente(compra), 'liquidacion': liquidacion,
            'form': kwargs.get('form') or DocumentoSustentoForm(initial=inicial),
            'lineas': kwargs.get('lineas') or LineasRetencionFormSet(prefix='lineas', initial=sugeridas,
                                                                     form_kwargs={'fecha': timezone.localdate()}),
            'resumen': kwargs.get('resumen'), 'aviso': kwargs.get('aviso'),
            'avisos_sustento': list(self.avisos_sustento),
            'es_agente': self.request.company.retention_agent == RETENTION_AGENT[0][0],
        })
        # Punto de emisión fijado al formulario (configuracion/_punto_emision.html); el servidor lo revalida al emitir.
        context.update(pt.contexto_formulario(self.request, sv.TIPO_RETENCION, self.request.POST.get('punto')))
        return context

    def revision(self, form, lineas, doc, detalle, total, aviso=None):
        """Paso «Revisar»: el cálculo, su huella para «Emitir» y cada línea apuntando a la fila del catálogo usada."""
        datos = lineas.data.copy()
        for f, d in zip([f for f in lineas.forms if f.cleaned_data.get('codigo')], detalle):
            datos[f.add_prefix('codigo')] = str(d['codigo_obj'].pk)
        lineas = LineasRetencionFormSet(datos, prefix='lineas', form_kwargs={'fecha': timezone.localdate()})
        return self.render_to_response(self.get_context_data(form=form, lineas=lineas, aviso=aviso, resumen={
            'doc': doc, 'detalle': detalle, 'total': total, 'huella': sv.huella(doc, detalle),
            'total_sin_impuestos': doc['base_0'] + doc['base_iva'],
            'importe_total': doc['base_0'] + doc['base_iva'] + doc['valor_iva']}))

    def post(self, request, *args, **kwargs):
        compra = self.get_compra()
        rechazo = self.rechazo(compra)
        if rechazo is not None:
            return rechazo
        form = DocumentoSustentoForm(request.POST)
        lineas = LineasRetencionFormSet(request.POST, prefix='lineas', form_kwargs={'fecha': timezone.localdate()})
        if not (form.is_valid() and lineas.is_valid()):
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        datos = form.cleaned_data
        filas = [(f.cleaned_data['codigo'].pk, f.cleaned_data.get('base'), f.cleaned_data.get('porcentaje'))
                 for f in lineas.forms if f.cleaned_data.get('codigo')]
        try:
            if request.POST.get('action') != 'emitir':
                return self.revision(form, lineas, *sv.calcular(datos, filas, timezone.localdate()))
            punto = pt.punto_del_formulario(request.user, request.company, request.POST.get('punto'))   # el del formulario
            with transaction.atomic():
                # Sin la huella de «Revisar» (o con otra) no se emite: se vuelve a revisar con el cálculo de ahora.
                ret = sv.crear(request.company, request.user, compra, datos, filas, huella_revisada=request.POST.get('huella', ''),
                               punto=punto)
                emision.preparar(ret)   # si la firma o el plan fallan, se deshace: nada salió al SRI
        except sv.RevisionDesactualizada as e:
            return self.revision(form, lineas, e.doc, e.detalle, e.total, aviso=str(e))
        except Exception as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        avisar_resultado(request, ret, ret.generate_electronic_invoice())
        return HttpResponseRedirect(reverse(URL_LISTA))


class LiquidacionCrearView(GroupPermissionMixin, TemplateView):
    """Liquidación de compra sobre una compra: revisar (cálculo sin guardar) y luego emitir."""
    template_name = 'comprobantes/liquidacion/create.html'
    permission_required = 'add_liquidacioncompra'

    def get_compra(self):
        from core.pos.models import Purchase
        return get_object_or_404(Purchase.objects.select_related('provider'), pk=self.kwargs['compra'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        compra = self.get_compra()
        lineas_compra = sl.lineas_de_compra(compra)
        lineas = kwargs.get('lineas') or LineasLiquidacionFormSet(prefix='lineas', initial=[
            {'detalle': linea['detalle'], 'tarifa': f"{linea['tarifa']:.2f}"} for linea in lineas_compra])
        por_detalle = {linea['detalle']: linea for linea in lineas_compra}
        filas = []
        for f in lineas.forms:
            detalle = f['detalle'].value()
            filas.append((f, por_detalle.get(int(detalle)) if str(detalle or '').isascii() and str(detalle or '').isdigit() else None))
        context.update({
            'title': 'Emitir liquidación de compra', 'compra': compra, 'vigente': sl.liquidacion_vigente(compra),
            'form': kwargs.get('form') or LiquidacionForm(initial={'tipo_identificacion': sl.tipo_sugerido(compra.provider.ruc),
                                                                   'direccion': compra.provider.address or ''}),
            'lineas': lineas, 'filas': filas, 'resumen': kwargs.get('resumen'),
        })
        context.update(pt.contexto_formulario(self.request, sl.TIPO_LIQUIDACION, self.request.POST.get('punto')))
        return context

    def post(self, request, *args, **kwargs):
        compra = self.get_compra()
        form = LiquidacionForm(request.POST)
        lineas = LineasLiquidacionFormSet(request.POST, prefix='lineas')
        if not (form.is_valid() and lineas.is_valid()):
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        elegidas = {f.cleaned_data['detalle']: (f.cleaned_data['tarifa'], f.cleaned_data.get('descripcion') or '')
                    for f in lineas.forms if f.cleaned_data.get('detalle')}
        try:
            if request.POST.get('action') != 'emitir':
                doc, detalle, totales = sl.calcular(compra, form.cleaned_data, elegidas)
                return self.render_to_response(self.get_context_data(form=form, lineas=lineas, resumen={
                    'doc': doc, 'detalle': detalle, **totales}))
            punto = pt.punto_del_formulario(request.user, request.company, request.POST.get('punto'))   # el del formulario
            with transaction.atomic():
                liq = sl.crear(request.company, request.user, compra, form.cleaned_data, elegidas, punto=punto)
                emision.preparar(liq)   # si la firma o el plan fallan, se deshace: nada salió al SRI
        except Exception as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        avisar_resultado(request, liq, liq.generate_electronic_invoice(), 'Liquidación')
        return HttpResponseRedirect(reverse(URL_LIQUIDACIONES))


class NotaDebitoCrearView(ClaveEnvioMixin, GroupPermissionMixin, TemplateView):
    """Nota de débito sobre una factura autorizada: revisar (cálculo sin guardar) y luego emitir."""
    template_name = 'comprobantes/notadebito/create.html'
    permission_required = 'add_notadebito'
    modelo_clave, restriccion_clave = NotaDebito, 'nota_debito_clave_envio_unica'   # clave del envío
    nombre_clave, url_lista = 'nota de débito', URL_NOTAS_DEBITO

    def get_venta(self):
        from core.pos.models import Sale
        return get_object_or_404(Sale.objects.select_related('client__user', 'receipt'), pk=self.kwargs['venta'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        venta = self.get_venta()
        try:
            snd.validar_factura(venta, self.request.company)
            impedimento = None
        except snd.ErrorNotaDebito as e:
            impedimento = str(e)
        tarifas = snd.tarifas_permitidas(venta)
        context.update({
            'title': 'Emitir nota de débito', 'venta': venta, 'impedimento': impedimento,
            'anteriores': NotaDebito.objects.filter(sale=venta).order_by('-id'),
            'form': kwargs.get('form') or NotaDebitoForm(tarifas=tarifas, initial={'tarifa_iva': f'{tarifas[0]:.2f}',
                                                                                  'forma_pago': venta.payment_method or '20'}),
            'motivos': kwargs.get('motivos') or MotivosNotaDebitoFormSet(prefix='motivos'),
            'resumen': kwargs.get('resumen'), **self.contexto_clave(),
        })
        context.update(pt.contexto_formulario(self.request, snd.TIPO_NOTA_DEBITO, self.request.POST.get('punto')))
        return context

    def post(self, request, *args, **kwargs):
        venta = self.get_venta()
        clave = self.clave()
        previa = clave_envio.existente(NotaDebito, clave)   # lo primero: el reintento de lo ya guardado no valida ni crea
        if previa is not None:
            return self.repetido(previa)
        form = NotaDebitoForm(request.POST, tarifas=snd.tarifas_permitidas(venta))
        motivos = MotivosNotaDebitoFormSet(request.POST, prefix='motivos')
        if not (form.is_valid() and motivos.is_valid()):
            return self.render_to_response(self.get_context_data(form=form, motivos=motivos))
        filas = [(f.cleaned_data.get('razon'), f.cleaned_data.get('valor')) for f in motivos.forms if f.cleaned_data]
        try:
            if request.POST.get('action') != 'emitir':
                snd.validar_factura(venta, request.company)
                doc, limpios, totales = snd.calcular(venta, form.cleaned_data, filas)
                return self.render_to_response(self.get_context_data(form=form, motivos=motivos, resumen={
                    'doc': doc, 'motivos': limpios, **totales}))
            punto = pt.punto_del_formulario(request.user, request.company, request.POST.get('punto'))   # el del formulario
            with transaction.atomic():
                clave_envio.esperar_turno(NotaDebito, clave)   # antes que la factura y la secuencia
                nota = snd.crear(request.company, request.user, venta, form.cleaned_data, filas, punto=punto, clave_envio=clave)
                emision.preparar(nota)   # si la firma o el plan fallan, se deshace: nada salió al SRI
        except clave_envio.Repetido as e:
            return self.repetido(e.documento)
        except IntegrityError as e:   # fuera de la transacción, ya deshecha (número incluido)
            previa = self.previo_del_choque(e, clave)
            if previa is not None:
                return self.repetido(previa)
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, motivos=motivos))
        except Exception as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, motivos=motivos))
        avisar_resultado(request, nota, nota.generate_electronic_invoice(), 'Nota de débito')
        return HttpResponseRedirect(reverse(URL_NOTAS_DEBITO))


class GuiaCrearView(ClaveEnvioMixin, GroupPermissionMixin, TemplateView):
    """Guía de remisión de lo vendido en una factura autorizada: revisar (sin guardar) y luego emitir."""
    template_name = 'comprobantes/guia/create.html'
    permission_required = 'add_guiaremision'
    modelo_clave, restriccion_clave = GuiaRemision, 'guia_clave_envio_unica'   # clave del envío
    nombre_clave, url_lista = 'guía de remisión', URL_GUIAS

    def get_venta(self):
        from core.pos.models import Sale
        return get_object_or_404(Sale.objects.select_related('client__user', 'receipt'), pk=self.kwargs['venta'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        venta = self.get_venta()
        try:
            sg.validar_factura(venta, self.request.company)
            impedimento = None
        except sg.ErrorGuia as e:
            impedimento = str(e)
        lineas_factura = sg.lineas_de_factura(venta)
        lineas = kwargs.get('lineas') or LineasGuiaFormSet(prefix='lineas', initial=[
            {'detalle': l['detalle'], 'cantidad': l['pendiente'].normalize()} for l in lineas_factura])
        por_detalle = {l['detalle']: l for l in lineas_factura}
        filas = []
        for f in lineas.forms:
            detalle = f['detalle'].value()
            filas.append((f, por_detalle.get(int(detalle)) if str(detalle or '').isascii() and str(detalle or '').isdigit() else None))
        # Punto de emisión fijado al formulario; la dirección de partida sugerida es la de su establecimiento.
        contexto_punto = pt.contexto_formulario(self.request, sg.TIPO_GUIA, self.request.POST.get('punto'))
        punto = contexto_punto['punto']
        partida = (punto.establishment.address if punto else '') or self.request.company.establishment_address or ''
        context.update(contexto_punto)
        hoy = timezone.localdate()
        context.update({
            'title': 'Emitir guía de remisión', 'venta': venta, 'impedimento': impedimento,
            'anteriores': GuiaRemision.objects.filter(sale=venta).order_by('-id'),
            # Transportista y placa de la última guía autorizada de la empresa: valores iniciales que se pueden cambiar.
            'form': kwargs.get('form') or GuiaForm(initial={'fecha_inicio': hoy, 'fecha_fin': hoy, 'dir_partida': partida,
                                                            'direccion': venta.client.address or '', 'motivo': 'Venta',
                                                            **sg.transportista_anterior()}),
            'lineas': lineas, 'filas': filas, 'resumen': kwargs.get('resumen'), **self.contexto_clave(),
        })
        return context

    def post(self, request, *args, **kwargs):
        venta = self.get_venta()
        clave = self.clave()
        previa = clave_envio.existente(GuiaRemision, clave)   # lo primero: el reintento de lo ya guardado no valida ni crea
        if previa is not None:
            return self.repetido(previa)
        form = GuiaForm(request.POST)
        lineas = LineasGuiaFormSet(request.POST, prefix='lineas')
        if not (form.is_valid() and lineas.is_valid()):
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        cantidades = {f.cleaned_data['detalle']: f.cleaned_data.get('cantidad') for f in lineas.forms if f.cleaned_data.get('detalle')}
        try:
            if request.POST.get('action') != 'emitir':
                sg.validar_factura(venta, request.company)
                doc, detalle = sg.calcular(venta, form.cleaned_data, cantidades)
                return self.render_to_response(self.get_context_data(form=form, lineas=lineas, resumen={'doc': doc, 'detalle': detalle}))
            punto = pt.punto_del_formulario(request.user, request.company, request.POST.get('punto'))   # el del formulario
            with transaction.atomic():
                clave_envio.esperar_turno(GuiaRemision, clave)   # antes que la factura y la secuencia
                guia = sg.crear(request.company, request.user, venta, form.cleaned_data, cantidades, punto=punto, clave_envio=clave)
                emision.preparar(guia)   # si la firma o el plan fallan, se deshace: nada salió al SRI
        except clave_envio.Repetido as e:
            return self.repetido(e.documento)
        except IntegrityError as e:   # fuera de la transacción, ya deshecha (número incluido)
            previa = self.previo_del_choque(e, clave)
            if previa is not None:
                return self.repetido(previa)
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        except Exception as e:
            form.add_error(None, str(e))
            return self.render_to_response(self.get_context_data(form=form, lineas=lineas))
        avisar_resultado(request, guia, guia.generate_electronic_invoice(), 'Guía de remisión')
        return HttpResponseRedirect(reverse(URL_GUIAS))
