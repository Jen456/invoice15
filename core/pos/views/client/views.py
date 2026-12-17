import json

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.urls import reverse_lazy
from django.views.generic import CreateView, UpdateView, DeleteView, TemplateView

from config import settings
from core.pos.forms import ClientForm, Client, ClientUserForm
from core.pos.utilities.sri import SRI
from core.pos import clientes, clientes_compartidos, listados
from core.pos.clientes import usuario_de_cliente
from core.security.mixins import GroupModuleMixin, GroupPermissionMixin


class ClientListView(GroupPermissionMixin, TemplateView):
    template_name = 'client/list.html'
    permission_required = 'view_client'

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'search':
                data = []
                for i in listados.clientes(Client.objects.filter()):
                    data.append(i.toJSON())
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Listado de Clientes'
        context['create_url'] = reverse_lazy('client_create')
        return context


class ClientCreateView(GroupPermissionMixin, CreateView):
    model = Client
    template_name = 'client/create.html'
    form_class = ClientForm
    success_url = reverse_lazy('client_list')
    permission_required = 'add_client'

    def get_form_user(self):
        form = ClientUserForm()
        if self.request.POST or self.request.FILES:
            form = ClientUserForm(self.request.POST, self.request.FILES)
        return form

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'add':
                with transaction.atomic():
                    form1 = self.get_form_user()
                    form2 = self.get_form()
                    if form1.is_valid() and form2.is_valid():
                        user = usuario_de_cliente(form1, form2.cleaned_data['dni'])
                        form_client = form2.save(commit=False)
                        form_client.user = user
                        form_client.save()
                        clientes_compartidos.propagar(form_client)
                    else:
                        if not form1.is_valid():
                            data['error'] = form1.errors
                        elif not form2.is_valid():
                            data['error'] = form2.errors
                            data.update(clientes.aviso_repetido(form2.repetido))   # «usar el existente»
            elif action == 'validate_data':
                data = {'valid': True}
                pattern = request.POST['pattern']
                parameter = request.POST['parameter'].strip()
                queryset = Client.objects.all()
                if pattern == 'dni':
                    existente = clientes.con_identificacion(parameter)
                    data['valid'] = existente is None
                    data.update(clientes.aviso_repetido(existente))
                elif pattern == 'mobile':
                    data['valid'] = not queryset.filter(mobile=parameter).exists()
                elif pattern == 'email':
                    data['valid'] = not queryset.filter(user__email=parameter).exists()
            elif action == 'search_ruc_in_sri':
                data = SRI().search_ruc_in_sri(ruc=request.POST['dni'])
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except IntegrityError as e:   # la misma identificación guardada a la vez en otra pestaña
            data = clientes.error_de_unicidad(request.POST.get('dni'), e)
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = 'Nuevo registro de un Cliente'
        context['list_url'] = self.success_url
        context['ruc_del_directorio'] = len(clientes_compartidos.grupo_de(self.request.company))
        context['action'] = 'add'
        context['frmUser'] = self.get_form_user()
        return context


class ClientUpdateView(GroupPermissionMixin, UpdateView):
    model = Client
    template_name = 'client/create.html'
    form_class = ClientForm
    success_url = reverse_lazy('client_list')
    permission_required = 'change_client'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:   # sin sesión, el mixin lleva al login (antes: error 500)
            self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_user(self):
        form = ClientUserForm(instance=self.request.user)
        if self.request.POST or self.request.FILES:
            form = ClientUserForm(self.request.POST, self.request.FILES, instance=self.object.user)
        return form

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        try:
            if action == 'edit':
                with transaction.atomic():
                    dni_anterior = self.object.dni   # antes de validar: el formulario escribe sobre self.object
                    form1 = self.get_form_user()
                    form2 = self.get_form()
                    if form1.is_valid() and form2.is_valid():
                        user = form1.save(commit=False)
                        user.save()
                        form_client = form2.save(commit=False)
                        form_client.user = user
                        form_client.save()
                        clientes_compartidos.propagar(form_client, dni_anterior=dni_anterior)
                    else:
                        if not form1.is_valid():
                            data['error'] = form1.errors
                        elif not form2.is_valid():
                            data['error'] = form2.errors
                            data.update(clientes.aviso_repetido(form2.repetido))   # «usar el existente»
            elif action == 'validate_data':
                data = {'valid': True}
                pattern = request.POST['pattern']
                parameter = request.POST['parameter'].strip()
                queryset = Client.objects.all().exclude(id=self.object.id)
                if pattern == 'dni':
                    existente = clientes.con_identificacion(parameter, excluir=self.object.id)
                    data['valid'] = existente is None
                    data.update(clientes.aviso_repetido(existente))
                elif pattern == 'mobile':
                    data['valid'] = not queryset.filter(mobile=parameter).exists()
                elif pattern == 'email':
                    data['valid'] = not queryset.filter(user__email=parameter).exists()
            elif action == 'search_ruc_in_sri':
                data = SRI().search_ruc_in_sri(ruc=request.POST['dni'])
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except IntegrityError as e:   # la misma identificación guardada a la vez en otra pestaña
            data = clientes.error_de_unicidad(request.POST.get('dni'), e, excluir=self.object.id)
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = 'Edición de un Cliente'
        context['list_url'] = self.success_url
        context['ruc_del_directorio'] = len(clientes_compartidos.grupo_de(self.request.company))
        context['action'] = 'edit'
        context['frmUser'] = ClientUserForm(instance=self.object.user)
        return context


class ClientDeleteView(GroupPermissionMixin, DeleteView):
    model = Client
    template_name = 'delete.html'
    success_url = reverse_lazy('client_list')
    permission_required = 'delete_client'

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            cliente = self.get_object()
            empresa, dni = cliente.company, cliente.dni
            with transaction.atomic():
                cliente.delete()
                clientes_compartidos.propagar_borrado(empresa, dni)
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Notificación de eliminación'
        context['list_url'] = self.success_url
        return context


class ClientUpdateProfileView(GroupModuleMixin, UpdateView):
    model = Client
    template_name = 'client/profile.html'
    form_class = ClientForm
    success_url = settings.LOGIN_REDIRECT_URL

    def get_object(self, queryset=None):
        client = Client.objects.filter(user=self.request.user).first()
        if client is None:
            raise Http404
        return client

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for name in ['dni', 'identification_type', 'send_email_invoice']:
            form.fields[name].widget.attrs['disabled'] = True
            form.fields[name].required = False
            form.fields[name].disabled = True   # el navegador no los envía: se conserva el valor guardado
        return form

    def get_form_user(self):
        form = ClientUserForm(instance=self.request.user)
        if self.request.POST or self.request.FILES:
            form = ClientUserForm(self.request.POST, self.request.FILES, instance=self.request.user)
        for name in ['names']:
            form.fields[name].widget.attrs['readonly'] = True
            form.fields[name].required = False
        return form

    def post(self, request, *args, **kwargs):
        data = {}
        action = request.POST['action']
        # El cliente de la sesión: sin esto el formulario no editaba su ficha, creaba otra sin identificación.
        self.object = self.get_object()
        try:
            if action == 'edit':
                with transaction.atomic():
                    form1 = self.get_form_user()
                    form2 = self.get_form()
                    if form1.is_valid() and form2.is_valid():
                        user = form1.save(commit=False)
                        user.save()
                        form_client = form2.save(commit=False)
                        form_client.user = user
                        form_client.save()
                    else:
                        if not form1.is_valid():
                            data['error'] = form1.errors
                        elif not form2.is_valid():
                            data['error'] = form2.errors
            elif action == 'validate_data':
                data = {'valid': True}
                pattern = request.POST['pattern']
                parameter = request.POST['parameter'].strip()
                queryset = Client.objects.all().exclude(id=self.object.id)
                if pattern == 'dni':
                    data['valid'] = not queryset.filter(dni=parameter).exists()
                elif pattern == 'mobile':
                    data['valid'] = not queryset.filter(mobile=parameter).exists()
                elif pattern == 'email':
                    data['valid'] = not queryset.filter(user__email=parameter).exists()
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data()
        context['title'] = 'Edición de Perfil'
        context['list_url'] = self.success_url
        context['action'] = 'edit'
        context['frmUser'] = self.get_form_user()
        return context
