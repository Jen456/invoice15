import json

from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.views.generic import FormView

from core.pos import consultas, listados
from core.pos.choices import ENVIRONMENT_TYPE, INVOICE_STATUS
from core.pos.models import Sale
from core.reports import exportar, provisional
from core.reports.forms import ReportForm
from core.security.mixins import GroupModuleMixin


class SaleReportView(GroupModuleMixin, FormView):
    template_name = 'sale_report/report.html'
    form_class = ReportForm

    def post(self, request, *args, **kwargs):
        action = request.POST['action']
        data = {}
        try:
            if action == 'search_report':
                # Etapa 2 (O2): alcance (por defecto, autorizadas en producción por fecha de emisión); 'todos' = como antes.
                data = []
                start_date = request.POST['start_date']
                end_date = request.POST['end_date']
                alcance = request.POST.get('alcance') or 'declarables'
                # relaciones de Sale.toJSON precargadas y compartidas, su JSON una vez por objeto (core/pos/listados.py)
                queryset = listados.facturas(consultas.ventas(alcance, start_date or None, end_date or None))
                memo = {}
                paginado = listados.pagina(request, queryset)   # opcional: {'filas', 'paginacion'}
                for i in (paginado[0] if paginado is not None else queryset):
                    item = i.toJSON(memo)
                    fecha = getattr(i, 'fecha_efectiva', None) or i.emission_date or i.authorization_date or i.date_joined
                    item['fecha_emision_efectiva'] = fecha.strftime('%Y-%m-%d')
                    item['fecha_emision_origen'] = consultas.origen_fecha(i)
                    data.append(item)
                if paginado is not None:
                    data = {'filas': data, 'paginacion': paginado[1]}
            elif action == 'avisos':
                # Cierre comercial: por qué el resultado con estos filtros es provisional (core/reports/provisional.py).
                data = provisional.avisos_de_peticion(request)
            else:
                data['error'] = 'No ha seleccionado ninguna opción'
        except Exception as e:
            data = {'error': str(e)}   # data puede ser ya una lista (antes fallaba con TypeError)
        return HttpResponse(json.dumps(data), content_type='application/json')

    def get(self, request, *args, **kwargs):
        if request.GET.get('exportar') == 'csv':
            return self.exportar_csv(request)
        return super().get(request, *args, **kwargs)

    def exportar_csv(self, request):
        """CSV en flujo con los mismos filtros que search_report (GET start_date, end_date, alcance)."""
        desde, hasta = request.GET.get('start_date') or None, request.GET.get('end_date') or None
        alcance = request.GET.get('alcance') or 'declarables'
        try:
            queryset = consultas.ventas(alcance, desde, hasta)
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)
        except ValidationError:   # fecha mal escrita: antes de abrir la descarga, no un error 500
            return JsonResponse({'error': 'Fecha no válida.'}, status=400)
        campos = ('voucher_number_full', 'fecha_doc', 'emission_date', 'authorization_date', 'client__user__names',
                  'client__dni', 'subtotal_0', 'subtotal_12', 'total_dscto', 'total_iva', 'total', 'status',
                  'environment_type', 'access_code')
        estados, ambientes = dict(INVOICE_STATUS), dict(ENVIRONMENT_TYPE)
        queryset = queryset.annotate(fecha_doc=consultas.fecha_efectiva(Sale)).order_by('fecha_doc', 'id').values_list(*campos)

        def filas():
            for (numero, fecha, emision, autorizacion, cliente, dni, sub0, sub12, dscto, iva, total, estado, ambiente,
                 clave) in queryset.iterator(chunk_size=exportar.LOTE):
                origen = 'sri' if emision else ('autorizacion' if autorizacion else 'registro')
                yield (numero, fecha, origen, cliente, dni, sub0, sub12, dscto, iva, total, estados.get(estado, estado),
                       ambientes.get(ambiente, ambiente), clave or '')

        encabezados = ('Número', 'Fecha de emisión', 'Origen de la fecha', 'Cliente', 'Identificación', 'Subtotal 0%',
                       'Subtotal con IVA', 'Descuento', 'IVA', 'Total', 'Estado SRI', 'Ambiente', 'Clave de acceso')
        return exportar.respuesta_csv(request.company, f'ventas_{alcance}.csv', encabezados, filas)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Reporte de Ventas'
        return context
