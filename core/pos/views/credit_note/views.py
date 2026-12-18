import json
import uuid

from django.contrib import messages

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseRedirect, HttpResponse
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, FormView

from core.pos.forms import CreditNoteForm, CreditNote, CreditNoteDetail, Company, Sale, Receipt, SaleDetail, VOUCHER_TYPE, INVOICE_STATUS, IDENTIFICATION_TYPE
from core.configuracion import puntos as pt
from core.configuracion.servicios import requisitos_de_emision, secuencia_configurada
from core.pos import clave_envio, emision, listados
from core.pos.notas_credito import AUTORIZADOS, acreditado_por_detalle, crear as crear_nota_credito
from core.pos.utilities.sri import SRI
from core.reports.forms import ReportForm
from core.security.mixins import GroupPermissionMixin


class CreditNoteListView(GroupPermissionMixin, FormView):
    template_name = 'credit_note/admin/list.html'
    form_class = ReportForm
    permission_required = 'view_credit_note'

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'search':
                data = []
                start_date = request.POST['start_date']
                end_date = request.POST['end_date']
                # Todo lo que lee toJSON (la nota, su factura con empresa, cliente, numeración y vendedor, y el abono a la
                # CxC) en la misma consulta: antes eran 13 consultas por nota (bitácora cierre-comercial/comprobantes.md).
                # Empresa, numeración, cliente y vendedor precargados y compartidos (core/pos/listados.py) y su JSON una vez.
                queryset = CreditNote.objects.select_related('abono_cxc', 'sale').defer('xml_signed', 'sale__xml_signed') \
                    .prefetch_related('company', 'receipt__emission_point__establishment', *listados.relaciones_factura('sale__'))
                if len(start_date) and len(end_date):
                    queryset = queryset.filter(date_joined__range=[start_date, end_date])
                if request.POST.get('punto'):   # filtro por punto de emisión (id de EmissionPoint)
                    queryset = queryset.filter(receipt__emission_point_id=request.POST['punto'])
                notas = list(queryset)
                causas = emision.ultimos_errores(notas)   # causa del último error de las devueltas o no autorizadas
                memo = {}
                for i in notas:
                    data.append({**i.toJSON(memo), 'causa_error': causas.get(i.pk, '')})
            elif action == 'search_detail_products':
                data = []
                for i in CreditNoteDetail.objects.filter(credit_note_id=request.POST['id']):
                    data.append(i.toJSON())
            elif action == 'generate_invoice':
                credit_note = CreditNote.objects.get(pk=request.POST['id'])
                data = credit_note.generate_electronic_invoice()
            elif action == 'send_invoice_by_email':
                credit_note = CreditNote.objects.get(pk=request.POST['id'])
                xml_electronic_signature = SRI()
                data = xml_electronic_signature.notify_by_email(instance=credit_note, company=credit_note.company, client=credit_note.sale.client)
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Listado de Notas de Credito'
        context['create_url'] = reverse_lazy('credit_note_admin_create')
        return context


class CreditNoteCreateView(GroupPermissionMixin, CreateView):
    model = CreditNote
    template_name = 'credit_note/admin/create.html'
    form_class = CreditNoteForm
    success_url = reverse_lazy('credit_note_admin_list')
    permission_required = 'add_credit_note'

    def post(self, request, *args, **kwargs):
        action = request.POST['action']
        data = {}
        try:
            if action == 'add':
                # Clave del envío (core/pos/clave_envio.py): lo primero, antes de bloquear la factura o reservar el número.
                clave = clave_envio.leer(request)
                previa = clave_envio.existente(CreditNote, clave)
                if previa is not None:
                    return HttpResponse(json.dumps(clave_envio.respuesta(previa, 'nota de crédito')), content_type='application/json')
                # Reglas en el servidor (core/pos/notas_credito.py): cantidades, precios y tarifa salen de la factura.
                # Una línea que la pantalla envía sin marcar (`state` 0) no se acredita (antes se acreditaba igual).
                lineas = [(i['id'], i['quantity']) for i in json.loads(request.POST['products']) if i.get('state', 1) != 0]
                # Punto de emisión fijado al formulario (`punto`), validado otra vez para este usuario; sin él, su punto activo.
                punto = pt.punto_del_formulario(request.user, request.company, request.POST.get('punto'))
                with transaction.atomic():
                    clave_envio.esperar_turno(CreditNote, clave)   # antes que la factura y la secuencia
                    credit_note = crear_nota_credito(request.company, request.POST['sale'], lineas, request.POST.get('motive'), punto=punto,
                                                     clave_envio=clave)
                    emision.preparar(credit_note)   # si la firma falla, la nota se deshace: nada salió al SRI
                data = credit_note.generate_electronic_invoice()
            elif action == 'search_sale':
                data = []
                term = request.POST['term']
                ventas = (Sale.objects.filter(status__in=AUTORIZADOS, environment_type=request.company.environment_type)
                          .filter(anulado_sri_fecha__isnull=True)
                          .filter(Q(voucher_number_full__icontains=term) | Q(voucher_number__icontains=term) | Q(client__user__names__icontains=term) | Q(client__dni__icontains=term))
                          .exclude(client__identification_type=IDENTIFICATION_TYPE[-2][0]).exclude(client__dni='9999999999999')
                          .order_by('voucher_number')[0:10])
                for i in ventas:
                    acreditado = acreditado_por_detalle(i)
                    item = i.toJSON()
                    item['text'] = i.get_full_name()
                    # Cantidad que aún se puede acreditar en cada línea.
                    item['detail'] = [d.toJSON({'quantity': d.cant - acreditado.get(d.pk, 0), 'state': 0, 'total': 0.00})
                                      for d in i.saledetail_set.all() if d.cant - acreditado.get(d.pk, 0) > 0]
                    data.append(item)
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except clave_envio.Repetido as e:
            data = clave_envio.respuesta(e.documento, 'nota de crédito')
        except IntegrityError as e:
            # Fuera de la transacción de la nota, ya deshecha (número incluido): solo el choque de la clave del envío.
            previa = (clave_envio.existente(CreditNote, clave_envio.leer(request))
                      if action == 'add' and clave_envio.es_choque(e, 'nota_credito_clave_envio_unica') else None)
            data = clave_envio.respuesta(previa, 'nota de crédito') if previa is not None else {'error': str(e)}
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get(self, request, *args, **kwargs):
        # Punto de emisión fijado a este formulario (configuracion/_punto_emision.html); el servidor lo revalida al emitir.
        self.contexto_punto = pt.contexto_formulario(request, VOUCHER_TYPE[1][0])
        punto = self.contexto_punto['punto']
        receipt = secuencia_configurada(request.company, VOUCHER_TYPE[1][0], punto=punto) if punto else None
        self.voucher_number_full = receipt.next_number_full() if receipt else ''
        if not self.voucher_number_full:
            faltan = requisitos_de_emision(request.company, VOUCHER_TYPE[1][0], electronica=False, punto=punto)
            messages.error(request, self.contexto_punto['punto_aviso'] or (faltan[0]['mensaje'] if faltan else 'Configura la numeración de notas de crédito.'))
            return HttpResponseRedirect(self.success_url)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = f'Nuevo registro de una Nota de Credito - {self.voucher_number_full}'
        context['clave_envio'] = uuid.uuid4().hex   # idempotencia de la emisión (core/pos/clave_envio.py)
        context['list_url'] = self.success_url
        context['action'] = 'add'
        context.update(self.contexto_punto)
        return context


class CreditNoteDeleteView(GroupPermissionMixin, DeleteView):
    model = CreditNote
    template_name = 'delete.html'
    success_url = reverse_lazy('credit_note_admin_list')
    permission_required = 'delete_credit_note'

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            with transaction.atomic():
                # Con la nota bloqueada, un borrado doble o una emisión a la vez no restan el stock dos veces ni borran
                # una nota que acaba de enviarse (como SaleDeleteView).
                credit_note = CreditNote.objects.select_for_update(of=('self',)).filter(pk=self.get_object().pk).first()
                if credit_note is None:
                    data['error'] = 'La nota de crédito ya no existe: actualiza la página.'
                elif credit_note.status in emision.BLOQUEAN_BORRADO:
                    data['error'] = ('Esta nota de crédito ya fue enviada al SRI y no se puede eliminar. Para dejarla sin efecto, '
                                     'anúlala en «SRI en línea» (requiere la aceptación del comprador).')
                else:
                    credit_note.delete()
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Notificación de eliminación'
        context['list_url'] = self.success_url
        return context


class CreditNoteClientListView(GroupPermissionMixin, FormView):
    template_name = 'credit_note/client/list.html'
    form_class = ReportForm
    permission_required = 'view_credit_note_client'

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'search':
                data = []
                start_date = request.POST['start_date']
                end_date = request.POST['end_date']
                queryset = CreditNote.objects.filter(sale__client__user_id=request.user.id)
                if len(start_date) and len(end_date):
                    queryset = queryset.filter(date_joined__range=[start_date, end_date])
                for i in queryset:
                    data.append(i.toJSON())
            elif action == 'search_detail_products':
                data = []
                for i in CreditNoteDetail.objects.filter(credit_note_id=request.POST['id']):
                    data.append(i.toJSON())
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Listado de Notas de Credito'
        return context
