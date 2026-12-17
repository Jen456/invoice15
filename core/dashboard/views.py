import json
from datetime import datetime

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse, JsonResponse
from django.views.generic import TemplateView

from core.dashboard import resumen
from core.pos.models import Product, Sale, Client, Provider, Category
from core.security.models import Dashboard
from core.security.session import get_group


class DashboardView(LoginRequiredMixin, TemplateView):
    def get_template_names(self):
        dashboard = Dashboard.objects.first()
        if dashboard and dashboard.layout == 1:
            return 'vtc_dashboard.html'
        return 'hzt_dashboard.html'

    def get(self, request, *args, **kwargs):
        request.user.set_group_session()
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        data = {}
        if request.user.is_client():
            return HttpResponse(json.dumps({'error': 'Sin permiso'}), content_type='application/json', status=403)
        action = request.POST['action']
        try:
            if action == 'get_graph_stock_products':
                data = []
                for i in Product.objects.filter(stock__gt=0).order_by('-stock')[0:10]:
                    data.append([i.name, i.stock])
            elif action == 'get_graph_purchase_vs_sale':
                # Ventas autorizadas en producción − sus NC por mes de emisión; 3 consultas agregadas (core/dashboard/resumen.py).
                anio = request.POST.get('anio') or str(datetime.now().year)
                if not anio.isdigit() or not 2000 <= int(anio) <= 2100:
                    return JsonResponse({'error': 'Año no válido'}, status=400)
                data = resumen.serie_compras_ventas(int(anio))
            elif action == 'resumen':
                # Indicadores, pendientes y alertas: cada bloque según el permiso del rol en la empresa activa.
                group = get_group(request)
                if group is None:
                    return JsonResponse({'error': 'Sin permiso'}, status=403)
                permisos = set(group.permissions.filter(codename__in=resumen.PERMISOS).values_list('codename', flat=True))
                data = resumen.resumen(permisos, request.company)
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data = {'error': str(e)}   # `data` puede ser ya una lista (gráficos): data['error'] daba TypeError (500)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Panel de administración'
        if not self.request.user.is_client():
            context['clients'] = Client.objects.all().count()
            context['providers'] = Provider.objects.all().count()
            context['categories'] = Category.objects.filter().count()
            context['products'] = Product.objects.all().count()
            context['sales'] = Sale.objects.select_related('client__user').order_by('-id')[0:10]   # sin consulta por fila
        return context
