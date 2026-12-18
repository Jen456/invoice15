import json
import uuid

from django.db import transaction
from django.http import HttpResponse
from django.urls import reverse_lazy
from django.views.generic import CreateView, UpdateView, DeleteView, FormView

from core.adjuntos import registro as adjuntos
from core.adjuntos.servicios import al_eliminar_documento
from core.pos import clave_envio
from core.pos.forms import ExpensesForm, Expenses
from core.reports.forms import ReportForm
from core.security.mixins import GroupPermissionMixin

# Con factura, el gasto se registra en Compras como compra de gasto (sustenta el IVA y el ATS).
URL_GASTO = '/pos/purchase/add/?tipo=gasto'


class ExpensesListView(GroupPermissionMixin, FormView):
    template_name = 'expenses/list.html'
    form_class = ReportForm
    permission_required = 'view_expenses'

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'search':
                data = []
                queryset = Expenses.objects.select_related('type_expense')
                start_date = request.POST['start_date']
                end_date = request.POST['end_date']
                if len(start_date) and len(end_date):
                    queryset =  queryset.filter(date_joined__range=[start_date, end_date])
                for i in queryset:
                    data.append(i.toJSON())
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Listado de Gastos'
        context['create_url'] = reverse_lazy('expenses_create')
        context['url_gasto'] = URL_GASTO
        return context


class ExpensesCreateView(GroupPermissionMixin, CreateView):
    model = Expenses
    template_name = 'expenses/create.html'
    form_class = ExpensesForm
    success_url = reverse_lazy('expenses_list')
    permission_required = 'add_expenses'

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'add':
                # Clave del envío (core/pos/clave_envio.py): con un gasto que ya la tiene no se registra otro ni su adjunto.
                clave = clave_envio.leer(request)
                previo = clave_envio.existente(Expenses, clave)
                if previo is None:
                    form = self.get_form()
                    form.instance.clave_envio = clave
                    try:
                        with transaction.atomic():   # el comprobante adjunto (opcional) va en la misma transacción que el gasto
                            clave_envio.esperar_turno(Expenses, clave)
                            data = form.save()
                            if not data.get('error'):
                                adjuntos.adjuntar_al_registrar(request, 'gasto', form.instance)
                    except clave_envio.Repetido as e:
                        previo = e.documento
                    if data.get('error') and clave:   # dos envíos a la vez: form.save() calla el choque y todo se deshizo
                        previo = clave_envio.existente(Expenses, clave)
                if previo is not None:
                    data = {'repetido': True, 'id': previo.pk, 'mensaje': 'Este gasto ya quedó registrado. Revísalo en el listado.'}
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = 'Nuevo registro de un Gasto'
        context['clave_envio'] = uuid.uuid4().hex   # idempotencia del alta (core/pos/clave_envio.py)
        context['list_url'] = self.success_url
        context['url_gasto'] = URL_GASTO
        context['action'] = 'add'
        context.update(adjuntos.contexto())
        return context


class ExpensesUpdateView(GroupPermissionMixin, UpdateView):
    model = Expenses
    template_name = 'expenses/create.html'
    form_class = ExpensesForm
    success_url = reverse_lazy('expenses_list')
    permission_required = 'change_expenses'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:   # sin sesión, el mixin lleva al login (antes: error 500)
            self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'edit':
                data = self.get_form().save()
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = 'Edición de un Gasto'
        context['list_url'] = self.success_url
        context['url_gasto'] = URL_GASTO
        context['action'] = 'edit'
        return context


class ExpensesDeleteView(GroupPermissionMixin, DeleteView):
    model = Expenses
    template_name = 'delete.html'
    success_url = reverse_lazy('expenses_list')
    permission_required = 'delete_expenses'

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            with transaction.atomic():
                gasto = self.get_object()
                # Sus respaldos se conservan quitados y los recibos con los que se completó vuelven a estar pendientes.
                al_eliminar_documento('gasto', gasto.pk, request.user, request, titulo=f'Gasto #{gasto.pk}')
                gasto.delete()
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Notificación de eliminación'
        context['list_url'] = self.success_url
        return context
