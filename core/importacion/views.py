"""Importación de comprobantes: API JSON (contrato en HANDOFF) y páginas de los módulos del menú.

La empresa es siempre la activa de la sesión (request.company, validada por membresía); ningún parámetro del navegador
la cambia. Los objetos se buscan con el gestor de empresa: un id de otra empresa responde 404.
"""
import json
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView, View

from core.contabilidad import historico
from core.importacion import compras as desde_xml, limites, recibidos, reporte_sri, servicios as sv
from core.importacion.forms import RetencionRecibidaDesdeDocumentoForm
from core.importacion.models import ArchivoImportado, DocumentoImportado, EntradaLote, LoteImportacion, ReglaImportacion
from core.importacion.xml_sri import _serializable
from core.security.mixins import GroupPermissionMixin
from core.security.session import get_group
from core.tenancy.pestanas import EMPRESA_CAMBIADA, empresa_cambiada

VER, IMPORTAR, REVISAR = 'view_documentoimportado', 'add_documentoimportado', 'change_documentoimportado'
CREAR_COMPRA = (REVISAR, 'add_purchase')
REGISTRAR_RETENCION = (REVISAR, 'add_retencionrecibida')      # permiso de Ventas (O2): «Retenciones recibidas»
TIPOS_IMPORTADOS = ('01', '04', '05', '07')
BANDEJAS = {
    'pendientes': Q(estado_revision='pendiente', estado_procesamiento='procesado') & ~Q(clasificacion='ajeno'),
    'recibidos': Q(clasificacion='recibido'),
    'emitidos': Q(clasificacion='emitido'),
    'ajenos': Q(clasificacion='ajeno'),
    'sin_xml': Q(estado_procesamiento='pendiente_xml'),
    'todos': Q(),
}
CAMPOS_REGLA = ('verificar_con_sri', 'exigir_verificacion', 'naturaleza_compra', 'tratamiento_iva', 'cuenta_gasto', 'cuenta_inventario',
                'cuenta_activo_fijo', 'cuenta_iva_compras', 'cuenta_proveedores', 'cuenta_retencion_renta', 'cuenta_retencion_iva',
                'cuenta_ventas', 'cuenta_iva_ventas', 'cuenta_clientes')


def tiene_permiso(request, codigo):
    grupo = get_group(request)
    return grupo is not None and grupo.permissions.filter(codename=codigo).exists()


def datos_peticion(request):
    if request.content_type == 'application/json':
        try:
            return json.loads(request.body or b'{}')
        except ValueError:
            return {}
    return request.POST.dict()


def error(mensaje, estado=400, **extra):
    return JsonResponse({'error': mensaje, **extra}, status=estado)


# ------------------------------------------------------------------ serialización

def archivo_dict(archivo):
    if archivo is None:
        return None
    return {'id': archivo.pk, 'tipo': archivo.tipo, 'origen': archivo.origen, 'tamano': archivo.tamano, 'sha256': archivo.sha256,
            'nombre': archivo.nombre_original, 'descarga': reverse('importacion_descargar', args=[archivo.pk])}


def _si(valor):
    return str(valor if valor is not None else '').strip().lower() in ('1', 'true', 'on', 'si', 'sí')


EXPLICACION_VERIFICACION = {
    'verificada_sri': 'El SRI respondió AUTORIZADO para esta clave y lo autorizado coincide con el XML importado.',
    'no_autorizada_sri': 'El SRI respondió NO AUTORIZADO para esta clave: no se puede incorporar.',
    'no_encontrada_sri': 'El SRI respondió que no tiene un comprobante con esta clave. Se trata como no autorizado (no se puede '
                         'incorporar), pero no es un rechazo: si el emisor lo envió hace poco, vuelve a verificar más tarde.',
    'discrepancia_sri': 'El SRI autoriza esta clave, pero el XML importado no coincide con lo autorizado: no se puede incorporar.',
    'declarada_en_archivo': 'Solo lo declara el archivo: el SRI todavía no lo confirmó. Si tus reglas exigen la verificación, '
                            'incorporarlo sin ella requiere confirmarlo expresamente.',
    'sin_autorizacion': 'El archivo no trae la autorización y el SRI todavía no la confirmó.',
    'sri_no_disponible': 'No se pudo consultar al SRI: no es un rechazo. Revisa el motivo de la última consulta y vuelve a '
                         'intentarlo.',
    'en_proceso_sri': 'El SRI todavía no autoriza ni rechaza el comprobante: vuelve a verificar más tarde.',
}
EXPLICACION_RECHAZO_ANTERIOR = ('Se consultó con la versión anterior, que no guardaba el estado exacto del SRI: puede ser un '
                                'rechazo o una consulta que el SRI no admitió (p. ej. por la fecha). Sigue sin poder '
                                'incorporarse: vuelve a verificar para saberlo.')
NIVEL_CONSULTA = {'autorizado': messages.SUCCESS}   # lo demás es un aviso: la consulta se hizo; el panel dice si impide incorporar


def _hora(valor):
    return timezone.localtime(valor).strftime('%d/%m/%Y %H:%M:%S') if valor else ''


def verificacion_dict(d):
    """La verificación en sus tres dimensiones separadas (lo que declara el XML, lo que respondió el SRI y la revisión
    interna del comercio) y el último intento de consulta (fecha, usuario, resultado y mensaje)."""
    ultima = None
    if d.verificado_en:
        usuario = d.ultima_consulta_por if d.ultima_consulta_por_id else None
        ultima = {'en': d.verificado_en, 'en_texto': _hora(d.verificado_en),
                  'usuario': (usuario.names or usuario.username) if usuario else None,
                  'resultado': {'id': d.ultima_consulta_resultado, 'nombre': d.get_ultima_consulta_resultado_display()},
                  'mensaje': d.ultima_consulta_mensaje,
                  'fallida': d.ultima_consulta_resultado in DocumentoImportado.CONSULTA_FALLIDA,
                  'conserva_respuesta_anterior': (d.ultima_consulta_resultado not in sv.RESULTADOS_CONCLUYENTES and
                                                  d.estado_verificacion in DocumentoImportado.VERIFICACION_CONCLUYENTE)}
    limite = timezone.now() - timedelta(seconds=limites.SRI_CONSULTA_EN_CURSO_SEGUNDOS)
    return {
        'sri': {'id': d.estado_verificacion, 'nombre': d.get_estado_verificacion_display(),
                'explicacion': (EXPLICACION_RECHAZO_ANTERIOR if d.ultima_consulta_resultado == 'rechazo_anterior'
                                else EXPLICACION_VERIFICACION.get(d.estado_verificacion, '')), 'respuesta_en': d.respuesta_sri_en,
                'respuesta_en_texto': _hora(d.respuesta_sri_en),
                'concluyente': d.estado_verificacion in DocumentoImportado.VERIFICACION_CONCLUYENTE,
                'bloquea': d.estado_verificacion in DocumentoImportado.VERIFICACION_BLOQUEA},
        'xml': {**sv.autorizacion_del_xml(d), 'fecha_texto': _hora(d.fecha_autorizacion)},
        'revision_interna': {'id': d.estado_revision, 'nombre': d.get_estado_revision_display()},
        'ultima_consulta': ultima,
        'fuera_de_rango': d.ultima_consulta_resultado == 'fuera_de_rango',
        'en_curso': bool(d.consulta_en_curso and d.consulta_en_curso > limite),
    }


def documento_dict(d, detalle=False):
    item = {
        'id': d.pk, 'clave_acceso': d.clave_acceso, 'cod_doc': d.cod_doc, 'tipo_documento': d.get_cod_doc_display(), 'version': d.version,
        'ambiente': d.ambiente, 'numero': d.numero, 'fecha_emision': d.fecha_emision, 'numero_autorizacion': d.numero_autorizacion,
        'fecha_autorizacion': d.fecha_autorizacion, 'origen': {'id': d.origen, 'nombre': d.get_origen_display()},
        'emisor': {'ruc': d.emisor_ruc, 'razon_social': d.emisor_razon_social, 'nombre_comercial': d.emisor_nombre_comercial},
        'receptor': {'tipo_identificacion': d.receptor_tipo_identificacion, 'identificacion': d.receptor_identificacion,
                     'razon_social': d.receptor_razon_social},
        'moneda': d.moneda,
        'importes': {'total_sin_impuestos': d.total_sin_impuestos, 'total_descuento': d.total_descuento, 'propina': d.propina,
                     'total_iva': d.total_iva, 'total_ice': d.total_ice, 'total_irbpnr': d.total_irbpnr, 'importe_total': d.importe_total},
        'estados': {
            'procesamiento': {'id': d.estado_procesamiento, 'nombre': d.get_estado_procesamiento_display()},
            'verificacion': {'id': d.estado_verificacion, 'nombre': d.get_estado_verificacion_display(), 'en': d.verificado_en,
                             'resultado': d.ultima_consulta_resultado,
                             'concluyente': d.estado_verificacion in DocumentoImportado.VERIFICACION_CONCLUYENTE},
            'clasificacion': {'id': d.clasificacion, 'nombre': d.get_clasificacion_display()},
            'revision': {'id': d.estado_revision, 'nombre': d.get_estado_revision_display()},
            'contable': {'id': d.estado_contable, 'nombre': d.get_estado_contable_display()},
        },
        'proveedor': {'id': d.proveedor_id, 'nombre': d.proveedor.name} if d.proveedor_id else None,
        'cliente': {'id': d.cliente_id, 'nombre': d.cliente.user.names} if d.cliente_id else None,
        'compra_id': d.compra_id, 'venta_id': d.venta_id, 'advertencias': d.advertencias, 'creado': d.creado,
        'verificacion_sri': verificacion_dict(d),
        # Marca de la guarda de la importación (contabilidad, Parte F): «Incluido en la apertura» o «Respalda la apertura»,
        # con la forma de la propuesta de la compra; None con la guarda apagada (historico.marca).
        'apertura': historico.marca(d),
    }
    if detalle:
        comprobante = desde_xml.comprobante_completo(d) if d.estado_procesamiento == 'procesado' else {}
        acciones = acciones_posibles(d)
        item.update({
            'impuestos': [{'codigo': i.codigo, 'codigo_porcentaje': i.codigo_porcentaje, 'impuesto': i.impuesto, 'categoria': i.categoria,
                           'tarifa': i.tarifa, 'base_imponible': i.base_imponible, 'valor': i.valor,
                           'descuento_adicional': i.descuento_adicional, 'valor_devolucion_iva': i.valor_devolucion_iva}
                          for i in d.impuestos.all()],
            'bases_por_tarifa': comprobante.get('bases_por_tarifa', []), 'pagos': comprobante.get('pagos', []),
            'lineas': comprobante.get('lineas', 0), 'info_adicional': comprobante.get('info_adicional', {}),
            'archivos': {'xml': archivo_dict(d.archivo_xml), 'pdf': archivo_dict(d.archivo_pdf)},
            'candidatos': sv.candidatos_conciliacion(d) if d.estado_procesamiento == 'procesado' else [],
            'retenciones': [{'id': r.pk, 'numero': r.voucher_number_full, 'estado': r.get_status_display(),
                             'total_retenido': r.total_retenido} for r in sv.retenciones_relacionadas(d)],
            'propuesta_contable': d.propuesta_contable, 'nota_revision': d.nota_revision,
            'eventos': [{'tipo': e.tipo, 'mensaje': e.mensaje, 'creado': e.creado,
                         'usuario': e.usuario.username if e.usuario_id else None} for e in d.eventos.select_related('usuario')],
            'acciones': acciones,
            'detalles': comprobante.get('detalles') or [], 'doc_modificado': comprobante.get('doc_modificado'),
            'motivos': comprobante.get('motivos') or [], 'retencion': comprobante.get('retencion'),
            'aviso_contable': sv.AVISO_RETENCION if d.cod_doc == '07' else '',
            'motivo_sin_reabrir': sv.motivo_sin_reabrir(d) if d.estado_revision != 'pendiente' else '',
            'urls': {'compra': reverse('importacion_compra', args=[d.pk]) if 'crear_compra' in acciones else None,
                     'retencion_recibida': (reverse('importacion_retencion_recibida', args=[d.pk])
                                            if d.cod_doc == '07' and d.clasificacion == 'recibido'
                                            and d.estado_procesamiento == 'procesado' else None),
                     'retenciones_recibidas': recibidos.URL_RETENCIONES_RECIBIDAS if d.cod_doc == '07' else None},
        })
    return _serializable(item)


def acciones_posibles(d):
    """Acciones que hoy admite el servidor (espec-etapa2-compras §3.8): recibidos 01/04/05 pendientes → aprobar, vincular
    o crear la compra; 07 recibido → aprobar y registrar la retención recibida (sin compra); emitidos 04/05/07 → solo
    aprobar. Un documento cuya compra salió de él, o un 07 ya registrado, no se reabre aquí."""
    if d.estado_procesamiento != 'procesado':
        return ['verificar', 'descartar']
    acciones = ['verificar']
    if d.cod_doc == '07' and d.clasificacion == 'recibido':
        if d.estado_revision == 'pendiente':
            acciones += ['aprobar', 'registrar_retencion', 'descartar']
        elif d.estado_revision == 'aprobado':
            acciones += ['registrar_retencion', 'reabrir']
        elif d.estado_revision == 'descartado':
            acciones.append('reabrir')
        return acciones
    if d.estado_revision == 'pendiente':
        if d.clasificacion == 'recibido':
            acciones += ['aprobar', 'vincular_compra']
            if d.cod_doc in desde_xml.CODIGOS_DE_COMPRA and not d.compra_id:
                acciones.append('crear_compra')
        elif d.clasificacion == 'emitido':
            acciones += ['aprobar', 'vincular_venta'] if d.cod_doc == '01' else ['aprobar']
        if d.clasificacion in ('revision_manual', 'pendiente'):
            acciones.append('clasificar')
        if d.clasificacion == 'recibido' and not d.proveedor_id:
            acciones.append('crear_proveedor')
        acciones.append('descartar')
    elif not sv.motivo_sin_reabrir(d):
        acciones.append('reabrir')
    return acciones


def entrada_dict(e):
    return _serializable({'id': e.pk, 'nombre': e.nombre, 'tamano': e.tamano, 'tipo': e.tipo, 'orden': e.orden, 'clave': e.clave,
                          'estado': {'id': e.estado, 'nombre': e.get_estado_display()}, 'errores': e.errores, 'advertencias': e.advertencias,
                          'candidatas': e.candidatas, 'sugerencias': e.sugerencias, 'documento_id': e.documento_id,
                          'procesado_en': e.procesado_en, 'sha256': e.archivo.sha256 if e.archivo_id else None})


def lote_dict(lote, entradas=False, conteo=None, reintentables=None):
    """`conteo` (entradas por estado) y `reintentables` los pasa lotes_dicts ya leídos para toda la página."""
    if conteo is None:
        conteo = dict(lote.entradas.values_list('estado').annotate(n=Count('id')))
    if reintentables is None:
        reintentables = sv.reintentables(lote) if conteo.get('pendiente_xml') else 0
    item = {'id': lote.pk, 'estado': {'id': lote.estado, 'nombre': lote.get_estado_display()}, 'total_archivos': lote.total_archivos,
            'origen': {'id': lote.origen, 'nombre': lote.get_origen_display()}, 'reporte': archivo_dict(lote.reporte),
            'pendientes': conteo.get('en_cola', 0) + conteo.get('procesando', 0), 'por_estado': conteo,
            'sin_xml': conteo.get('pendiente_xml', 0), 'reintentables': reintentables,
            'creado': lote.creado, 'terminado': lote.terminado, 'usuario': lote.usuario.username,
            'progreso': round(100 * (lote.total_archivos - conteo.get('en_cola', 0) - conteo.get('procesando', 0)) / max(lote.total_archivos, 1)),
            'urls': {'detalle': reverse('importacion_lote', args=[lote.pk]), 'incorporar': reverse('importacion_incorporar', args=[lote.pk]),
                     'api_incorporar': reverse('importacion_api_incorporar', args=[lote.pk])}}
    if entradas:
        item['entradas'] = [entrada_dict(e) for e in lote.entradas.select_related('archivo')]
    return _serializable(item)


def lotes_dicts(lotes):
    """lote_dict de una página de lotes con dos consultas para todos (conteo por estado y reintentables), no dos por lote."""
    lotes = list(lotes)
    ids = [l.pk for l in lotes]
    conteos = {}
    for lote_id, estado, n in (EntradaLote.objects.filter(lote_id__in=ids).values_list('lote_id', 'estado')
                               .annotate(n=Count('id')).order_by()):
        conteos.setdefault(lote_id, {})[estado] = n
    reintentables = sv.reintentables_por_lote([i for i in ids if conteos.get(i, {}).get('pendiente_xml')])
    return [lote_dict(l, conteo=conteos.get(l.pk, {}), reintentables=reintentables.get(l.pk, 0)) for l in lotes]


# ------------------------------------------------------------------ API JSON

class ApiMixin(GroupPermissionMixin):
    """La API responde siempre JSON: sin permiso, 403 (también en GET, donde las pantallas redirigen)."""

    def deny(self, request):
        if request.method != 'GET' and empresa_cambiada(request):   # en la empresa de la pantalla sí puede tener el permiso
            return JsonResponse({'error': EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}, status=409)
        return JsonResponse({'error': 'Tu perfil no cuenta con el permiso necesario.'}, status=403)


class LotesApi(ApiMixin, View):
    permission_required = VER

    def get(self, request):
        pagina = Paginator(LoteImportacion.objects.select_related('usuario', 'reporte').order_by('-id'), 25).get_page(request.GET.get('pagina'))
        return JsonResponse({'lotes': lotes_dicts(pagina), 'pagina': pagina.number, 'paginas': pagina.paginator.num_pages})

    def post(self, request):
        if empresa_cambiada(request):   # pantalla abierta con otra empresa: el lote no se crea en la activa
            return JsonResponse({'error': EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}, status=409)
        if not tiene_permiso(request, IMPORTAR):
            return error('Tu perfil no puede importar documentos.', 403)
        archivos = request.FILES.getlist('archivos')
        if sum(a.size for a in archivos) > limites.MAX_BYTES_POR_PETICION:
            return error(f'Sube como máximo {limites.MAX_BYTES_POR_PETICION // limites.MB} MB por vez.', 413)
        try:
            lote = sv.crear_lote(request.company, request.user, [(a.name, a.read()) for a in archivos])
        except sv.ErrorImportacion as e:
            return error(str(e))
        return JsonResponse({'lote': lote_dict(lote, entradas=True)}, status=201)


class LoteApi(ApiMixin, View):
    permission_required = VER

    def get(self, request, pk):
        return JsonResponse({'lote': lote_dict(get_object_or_404(LoteImportacion, pk=pk), entradas=True)})


class ArchivosLoteApi(ApiMixin, View):
    """Agrega archivos a un lote existente (subida por partes: nginx limita cada petición a 10 MB)."""
    permission_required = IMPORTAR

    def post(self, request, pk):
        if empresa_cambiada(request):
            return JsonResponse({'error': EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}, status=409)
        lote = get_object_or_404(LoteImportacion, pk=pk)
        try:
            lote = sv.agregar_archivos(lote, request.user, [(a.name, a.read()) for a in request.FILES.getlist('archivos')])
        except sv.ErrorImportacion as e:
            return error(str(e))
        return JsonResponse({'lote': lote_dict(lote, entradas=True)}, status=201)


class ProcesarLoteApi(ApiMixin, View):
    """Avanza el lote por partes. Con `reintentar`, vuelve a poner en cola las claves sin XML cuyo motivo es reintentable."""
    permission_required = IMPORTAR

    def post(self, request, pk):
        lote = get_object_or_404(LoteImportacion, pk=pk)
        reencoladas = sv.reencolar_pendientes(lote) if _si(datos_peticion(request).get('reintentar')) else 0
        lote = sv.procesar_lote(lote, request.user)
        return JsonResponse({'lote': lote_dict(lote, entradas=True), 'reencoladas': reencoladas})


class ClavesLoteApi(ApiMixin, View):
    """Lote a partir de claves de acceso pegadas (una por línea). El cuerpo trae `texto` (JSON o formulario)."""
    permission_required = IMPORTAR

    def post(self, request):
        if empresa_cambiada(request):
            return JsonResponse({'error': EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}, status=409)
        try:
            lista = reporte_sri.filas_de_texto(str(datos_peticion(request).get('texto') or ''))
            lote = sv.crear_lote_de_claves(request.company, request.user, lista, 'claves')
        except (reporte_sri.ListaInvalida, sv.ErrorImportacion) as e:
            return error(str(e))
        return JsonResponse({'lote': lote_dict(lote, entradas=True), 'lista': lista.resumen()}, status=201)


class ReporteLoteApi(ApiMixin, View):
    """Lote a partir del reporte exportado del portal del SRI (multipart, campo `reporte`: TXT, CSV o XLSX)."""
    permission_required = IMPORTAR

    def post(self, request):
        if empresa_cambiada(request):
            return JsonResponse({'error': EMPRESA_CAMBIADA, 'codigo': 'empresa_cambiada'}, status=409)
        archivo = request.FILES.get('reporte')
        if archivo is None:
            return error('Sube el reporte del portal del SRI (TXT, CSV o XLSX).')
        if archivo.size > limites.MAX_REPORTE_BYTES:
            return error(f'El reporte supera {limites.MAX_REPORTE_BYTES // limites.MB} MB.', 413)
        datos = archivo.read()
        try:
            lista = reporte_sri.filas_de_reporte(archivo.name, datos)
            guardado, _ = sv.guardar_archivo(request.company, request.user, archivo.name, datos, 'reporte')
            lote = sv.crear_lote_de_claves(request.company, request.user, lista, 'reporte', reporte=guardado)
        except (reporte_sri.ListaInvalida, sv.ErrorImportacion) as e:
            return error(str(e))
        return JsonResponse({'lote': lote_dict(lote, entradas=True), 'lista': lista.resumen()}, status=201)


def _seleccion_incorporar(request):
    """(documentos, opciones, proveedores) desde JSON ({documentos, opciones, proveedores}) o desde el formulario de la página
    (documentos[], confirmaciones y type_expense/date_joined sueltos, y proveedor-<ruc>-<campo>)."""
    if request.content_type == 'application/json':
        datos = datos_peticion(request)
        if not isinstance(datos, dict):
            return [], {}, {}
        return (datos.get('documentos') or [], datos.get('opciones') if isinstance(datos.get('opciones'), dict) else {},
                datos.get('proveedores') if isinstance(datos.get('proveedores'), dict) else {})
    opciones = {c: request.POST.get(c, '') for c in sv.CONFIRMACIONES}
    opciones.update({c: request.POST.get(c, '') for c in ('type_expense', 'date_joined')})
    proveedores = {}
    for clave, valor in request.POST.items():
        if clave.startswith('proveedor-'):
            partes = clave.split('-', 2)
            if len(partes) == 3:
                proveedores.setdefault(partes[1], {})[partes[2]] = valor
    return request.POST.getlist('documentos'), opciones, proveedores


class IncorporarLoteApi(ApiMixin, View):
    """GET: plan de incorporación (qué se puede incorporar y qué falta). POST: incorpora los documentos elegidos, por partes."""
    permission_required = REVISAR

    def get(self, request, pk):
        lote = get_object_or_404(LoteImportacion, pk=pk)
        return JsonResponse(_serializable({'lote': lote_dict(lote), 'plan': sv.plan_incorporacion(lote, request), 'opciones': opciones_compra()}))

    def post(self, request, pk):
        lote = get_object_or_404(LoteImportacion, pk=pk)
        documentos, opciones, proveedores = _seleccion_incorporar(request)
        try:
            resultado = sv.incorporar_lote(lote, request.user, request, documentos, opciones, proveedores)
        except sv.ErrorImportacion as e:
            return error(str(e))
        return JsonResponse(_serializable({**resultado, 'plan': sv.plan_incorporacion(lote, request)}))


class ClaveEntradaApi(ApiMixin, View):
    permission_required = IMPORTAR

    def post(self, request, pk):
        entrada = get_object_or_404(EntradaLote, pk=pk)
        if entrada.estado not in ('pendiente_clave', 'pendiente_xml'):
            return error('Este archivo no espera una clave.')
        try:
            entrada = sv.usar_clave_manual(entrada, request.user, datos_peticion(request).get('clave', ''))
        except sv.ErrorImportacion as e:
            return error(str(e))
        return JsonResponse({'entrada': entrada_dict(entrada)})


class DocumentosApi(ApiMixin, View):
    permission_required = VER

    def get(self, request):
        bandeja = request.GET.get('bandeja', 'pendientes')
        if bandeja not in BANDEJAS:
            return error('Bandeja no válida.')
        consulta = (DocumentoImportado.objects.select_related('proveedor', 'cliente__user', 'archivo_xml', 'ultima_consulta_por')
                    .filter(BANDEJAS[bandeja]))
        cod_doc = (request.GET.get('cod_doc') or '').strip()
        if cod_doc:
            if cod_doc not in TIPOS_IMPORTADOS:
                return error('Tipo de comprobante no válido.')
            consulta = consulta.filter(cod_doc=cod_doc)
        texto = (request.GET.get('q') or '').strip()
        if texto:
            consulta = consulta.filter(Q(numero__icontains=texto) | Q(emisor_razon_social__icontains=texto) | Q(emisor_ruc=texto) |
                                       Q(receptor_identificacion=texto) | Q(clave_acceso=texto))
        pagina = Paginator(consulta.order_by('-id'), 50).get_page(request.GET.get('pagina'))
        documentos = list(pagina)
        with historico.lectura_de_lote(request.company, documentos):   # la marca de la guarda: tres consultas por página
            filas = [documento_dict(d) for d in documentos]
        return JsonResponse({'bandeja': bandeja, 'documentos': filas, 'total': pagina.paginator.count,
                             'pagina': pagina.number, 'paginas': pagina.paginator.num_pages})


class DocumentoApi(ApiMixin, View):
    permission_required = VER

    def get(self, request, pk):
        return JsonResponse({'documento': documento_dict(get_object_or_404(DocumentoImportado, pk=pk), detalle=True)})


class VerificarDocumentoApi(ApiMixin, View):
    """Consulta (o vuelve a consultar) el documento en el SRI. El resultado y el intento van en documento.verificacion_sri;
    con otra consulta en curso para el mismo documento responde 409 `consulta_en_curso` sin consultar otra vez."""
    permission_required = REVISAR

    def post(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        try:
            documento = sv.verificar_en_sri(documento, request.user)
        except sv.ErrorImportacion as e:
            return error(str(e), 409 if e.codigo == 'consulta_en_curso' else 400, codigo=e.codigo)
        return JsonResponse({'documento': documento_dict(documento, detalle=True)})


class RevisarDocumentoApi(ApiMixin, View):
    permission_required = REVISAR

    def post(self, request, pk):
        datos = datos_peticion(request)
        try:
            documento = sv.revisar(get_object_or_404(DocumentoImportado, pk=pk), request.user, datos.get('accion'), datos)
        except sv.ErrorImportacion as e:
            return error(str(e))
        return JsonResponse({'documento': documento_dict(documento, detalle=True)})


class ReglasApi(ApiMixin, View):
    permission_required = 'view_reglaimportacion'

    def get(self, request):
        regla = sv.reglas_de(request.company)
        return JsonResponse({'reglas': {c: getattr(regla, c) for c in CAMPOS_REGLA}, 'puede_editar': tiene_permiso(request, 'change_reglaimportacion'),
                             'opciones': {'naturaleza_compra': ReglaImportacion.NATURALEZAS, 'tratamiento_iva': ReglaImportacion.TRATAMIENTOS_IVA}})

    def post(self, request):
        if not tiene_permiso(request, 'change_reglaimportacion'):
            return error('Tu perfil no puede cambiar las reglas.', 403)
        try:
            regla = guardar_reglas(request, datos_peticion(request))
        except ValueError as e:
            return error(str(e))
        return JsonResponse({'reglas': {c: getattr(regla, c) for c in CAMPOS_REGLA}})


def guardar_reglas(request, datos, formulario=False):
    """En un formulario HTML una casilla sin marcar no viaja (= False); en la API solo cambia lo que se envía."""
    regla = sv.reglas_de(request.company)
    for campo in CAMPOS_REGLA:
        if campo in ('verificar_con_sri', 'exigir_verificacion'):
            if formulario or campo in datos:
                setattr(regla, campo, str(datos.get(campo, '')).lower() in ('1', 'true', 'on', 'si', 'sí'))
        elif campo in datos:
            valor = str(datos[campo]).strip()[:30]
            opciones = {'naturaleza_compra': ReglaImportacion.NATURALEZAS, 'tratamiento_iva': ReglaImportacion.TRATAMIENTOS_IVA}.get(campo)
            if opciones and valor not in dict(opciones):
                raise ValueError(f'Valor no válido para {campo}.')
            setattr(regla, campo, valor)
    regla.actualizado_por = request.user
    regla.save()
    return regla


class DescargarArchivo(GroupPermissionMixin, View):
    """Único acceso a los XML y PDF importados (carpeta privada): empresa activa y permiso del módulo."""
    permission_required = VER

    def get(self, request, pk):
        archivo = get_object_or_404(ArchivoImportado, pk=pk)
        tipo = {'xml': 'application/xml', 'pdf': 'application/pdf'}.get(archivo.tipo, 'application/octet-stream')
        extension = archivo.tipo if archivo.tipo in ('xml', 'pdf') else (archivo.nombre_original.rsplit('.', 1)[-1][:5].lower()
                                                                           if '.' in archivo.nombre_original else 'txt')
        respuesta = FileResponse(archivo.archivo.open('rb'), content_type=tipo, as_attachment=True,
                                 filename=f'{archivo.sha256[:16]}.{extension}')
        respuesta['Cache-Control'] = 'private, no-store'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        respuesta['Content-Security-Policy'] = "sandbox; default-src 'none'"
        return respuesta


# ------------------------------------------------------------------ páginas de los módulos (diseño: Codex)

class Pagina(GroupPermissionMixin, TemplateView):
    titulo = ''
    bandeja = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({'title': self.titulo, 'limites': limites, 'puede_importar': tiene_permiso(self.request, IMPORTAR),
                        'puede_revisar': tiene_permiso(self.request, REVISAR), 'bandeja': self.bandeja})
        if self.bandeja:
            context['documentos'] = (DocumentoImportado.objects.select_related('proveedor').filter(BANDEJAS[self.bandeja])
                                     .order_by('-id')[:200])
        return context


class NuevaImportacion(Pagina):
    template_name = 'importacion/nueva.html'
    permission_required = IMPORTAR
    titulo = 'Nueva importación XML / RIDE'

    def post(self, request):
        if empresa_cambiada(request):
            messages.error(request, EMPRESA_CAMBIADA)
            return HttpResponseRedirect(reverse('importacion_nueva'))
        archivos = request.FILES.getlist('archivos')
        try:
            lote = sv.crear_lote(request.company, request.user, [(a.name, a.read()) for a in archivos])
        except sv.ErrorImportacion as e:
            messages.error(request, str(e))
            return HttpResponseRedirect(reverse('importacion_nueva'))
        return HttpResponseRedirect(reverse('importacion_lote', args=[lote.pk]))


class ImportarClaves(Pagina):
    """Importación masiva de comprobantes recibidos: claves pegadas o reporte del portal del SRI (diseño: Codex)."""
    template_name = 'importacion/claves.html'
    permission_required = IMPORTAR
    titulo = 'Importar por claves o reporte del SRI'

    def post(self, request):
        if empresa_cambiada(request):
            messages.error(request, EMPRESA_CAMBIADA)
            return HttpResponseRedirect(reverse('importacion_claves'))
        try:
            archivo = request.FILES.get('reporte')
            if archivo is not None:
                if archivo.size > limites.MAX_REPORTE_BYTES:
                    raise sv.ErrorImportacion(f'El reporte supera {limites.MAX_REPORTE_BYTES // limites.MB} MB.')
                datos = archivo.read()
                lista = reporte_sri.filas_de_reporte(archivo.name, datos)
                guardado, _ = sv.guardar_archivo(request.company, request.user, archivo.name, datos, 'reporte')
                lote = sv.crear_lote_de_claves(request.company, request.user, lista, 'reporte', reporte=guardado)
            else:
                lista = reporte_sri.filas_de_texto(request.POST.get('texto', ''))
                lote = sv.crear_lote_de_claves(request.company, request.user, lista, 'claves')
        except (reporte_sri.ListaInvalida, sv.ErrorImportacion) as e:
            messages.error(request, str(e))
            return HttpResponseRedirect(reverse('importacion_claves'))
        resumen = lista.resumen()
        messages.success(request, f'Lote #{lote.pk}: {resumen["con_clave"]} claves en cola, {resumen["rechazadas"]} rechazadas.')
        return HttpResponseRedirect(reverse('importacion_lote', args=[lote.pk]))


class IncorporarLote(Pagina):
    """Vista previa y confirmación en lote de los documentos de un lote (compras, retenciones recibidas y ventas vinculadas)."""
    template_name = 'importacion/incorporar.html'
    permission_required = REVISAR
    titulo = 'Incorporar documentos del lote'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lote = get_object_or_404(LoteImportacion, pk=self.kwargs['pk'])
        context.update({'lote': lote, 'resumen': lote_dict(lote), 'plan': sv.plan_incorporacion(lote, self.request),
                        'opciones': opciones_compra(), 'hoy': timezone.localdate().isoformat()})
        return context

    def post(self, request, pk):
        lote = get_object_or_404(LoteImportacion, pk=pk)
        documentos, opciones, proveedores = _seleccion_incorporar(request)
        try:
            resultado = sv.incorporar_lote(lote, request.user, request, documentos, opciones, proveedores)
        except sv.ErrorImportacion as e:
            messages.error(request, str(e))
            return HttpResponseRedirect(reverse('importacion_incorporar', args=[pk]))
        bien = [r for r in resultado['resultados'] if r['resultado'] != 'error']
        mal = [r for r in resultado['resultados'] if r['resultado'] == 'error']
        if bien:
            messages.success(request, f'{len(bien)} documentos incorporados' + (f' ({len(resultado["restantes"])} pendientes: vuelve a '
                                                                                  'confirmar para continuar).' if resultado['restantes'] else '.'))
        for r in mal[:10]:
            messages.error(request, f'{r["numero"]}: {r["mensaje"]}')
        return HttpResponseRedirect(reverse('importacion_incorporar', args=[pk]))


class Lotes(Pagina):
    template_name = 'importacion/lotes.html'
    permission_required = VER
    titulo = 'Lotes e historial de importación'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['lotes'] = lotes_dicts(LoteImportacion.objects.select_related('usuario', 'reporte').order_by('-id')[:100])
        return context


class Lote(Pagina):
    template_name = 'importacion/lote.html'
    permission_required = VER
    titulo = 'Lote de importación'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lote = get_object_or_404(LoteImportacion, pk=self.kwargs['pk'])
        context.update({'lote': lote, 'resumen': lote_dict(lote, entradas=True)})
        return context

    def post(self, request, pk):
        lote = get_object_or_404(LoteImportacion, pk=pk)
        if not tiene_permiso(request, IMPORTAR):
            messages.error(request, 'Tu perfil no puede importar documentos.')
        elif request.POST.get('action') == 'clave':
            entrada = get_object_or_404(EntradaLote, pk=request.POST.get('entrada'), lote=lote)
            try:
                sv.usar_clave_manual(entrada, request.user, request.POST.get('clave', ''))
            except sv.ErrorImportacion as e:
                messages.error(request, str(e))
        else:
            if request.POST.get('action') == 'reintentar':
                messages.info(request, f'{sv.reencolar_pendientes(lote)} claves vuelven a consultarse en el SRI.')
            sv.procesar_lote(lote, request.user)
        return HttpResponseRedirect(reverse('importacion_lote', args=[pk]))


class Pendientes(Pagina):
    template_name = 'importacion/bandeja.html'
    permission_required = VER
    titulo = 'Documentos pendientes de revisión'
    bandeja = 'pendientes'


class Recibidos(Pagina):
    template_name = 'importacion/bandeja.html'
    permission_required = VER
    titulo = 'Documentos recibidos'
    bandeja = 'recibidos'


class Documento(Pagina):
    template_name = 'importacion/documento.html'
    permission_required = VER
    titulo = 'Documento importado'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        documento = get_object_or_404(DocumentoImportado, pk=self.kwargs['pk'])
        context.update({'documento': documento, 'detalle': documento_dict(documento, detalle=True)})
        return context

    def post(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        if not tiene_permiso(request, REVISAR):
            messages.error(request, 'Tu perfil no puede revisar documentos.')
            return HttpResponseRedirect(reverse('importacion_documento', args=[pk]))
        datos = request.POST.dict()
        try:
            if datos.get('accion') == 'verificar':
                documento = sv.verificar_en_sri(documento, request.user)
                messages.add_message(request, NIVEL_CONSULTA.get(documento.ultima_consulta_resultado, messages.WARNING),
                                     mensaje_consulta(documento))
            else:
                sv.revisar(documento, request.user, datos.get('accion'), datos)
                messages.success(request, 'Listo.')
        except sv.ErrorImportacion as e:
            (messages.info if e.codigo == 'consulta_en_curso' else messages.error)(request, str(e))
        return HttpResponseRedirect(reverse('importacion_documento', args=[pk]))


def mensaje_consulta(documento):
    """Aviso tras «Verificar en el SRI»: el resultado de ESTE intento y, si falló, que se conserva la respuesta anterior."""
    hora = timezone.localtime(documento.verificado_en).strftime('%d/%m/%Y %H:%M:%S')
    texto = f'Resultado de la consulta al SRI ({hora}): {documento.get_ultima_consulta_resultado_display()}.'
    if (documento.ultima_consulta_resultado not in sv.RESULTADOS_CONCLUYENTES
            and documento.estado_verificacion in DocumentoImportado.VERIFICACION_CONCLUYENTE):
        texto += f' Se conserva la respuesta anterior del SRI: {documento.get_estado_verificacion_display()}.'
    return texto


class Reglas(Pagina):
    template_name = 'importacion/reglas.html'
    permission_required = 'view_reglaimportacion'
    titulo = 'Reglas de importación y contabilización'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({'regla': sv.reglas_de(self.request.company), 'puede_editar': tiene_permiso(self.request, 'change_reglaimportacion'),
                        'naturalezas': ReglaImportacion.NATURALEZAS, 'tratamientos': ReglaImportacion.TRATAMIENTOS_IVA})
        return context

    def post(self, request):
        if not tiene_permiso(request, 'change_reglaimportacion'):
            messages.error(request, 'Tu perfil no puede cambiar las reglas.')
        else:
            try:
                guardar_reglas(request, request.POST.dict(), formulario=True)
                messages.success(request, 'Reglas guardadas.')
            except ValueError as e:
                messages.error(request, str(e))
        return HttpResponseRedirect(reverse('importacion_reglas'))


# ------------------------------------------------------------------ crear la compra desde el XML (§3.6, §6.G)

def opciones_compra():
    from core.pos.catalogos_sri import FORMAS_PAGO, SUSTENTOS
    from core.pos.models import TypeExpense
    return {'sustentos': [list(s) for s in SUSTENTOS], 'formas_pago': [list(f) for f in FORMAS_PAGO],
            'tipos_gasto': [{'id': t.pk, 'nombre': t.name, 'cod_sustento': t.cod_sustento} for t in TypeExpense.objects.order_by('name')]}


def compra_creada_dict(compra):
    return {'id': compra.pk, 'numero': compra.numero_comprobante, 'url': reverse('purchase_list')}


class CompraDesdeDocumentoApi(ApiMixin, View):
    """GET: propuesta para crear la compra (sin guardar). POST (JSON): crea la compra con las elecciones del usuario."""
    permission_required = CREAR_COMPRA

    def get(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        propuesta = desde_xml.propuesta_compra(documento)
        return JsonResponse({'documento': documento_dict(documento, detalle=True), 'puede_crear': not propuesta['bloqueos'],
                             'propuesta': propuesta, 'opciones': opciones_compra()})

    def post(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        datos = datos_peticion(request)
        if not isinstance(datos, dict):
            return error('Los datos no tienen un formato válido.')
        try:
            compra = desde_xml.crear_compra_desde_documento(documento, request.user, datos)
        except sv.ErrorImportacion as e:
            return error(str(e), codigo=e.codigo) if e.codigo else error(str(e))
        return JsonResponse({'compra': compra_creada_dict(compra), 'documento': documento_dict(compra.documento, detalle=True)},
                            status=201)


class CompraDesdeDocumento(Pagina):
    """Página de servidor (§6.G): cabecera, una elección por línea del XML (formset «lineas») y el botón «crear»."""
    template_name = 'importacion/compra.html'
    permission_required = CREAR_COMPRA
    titulo = 'Crear compra desde el XML'

    def formularios(self, documento, propuesta, datos=None):
        from core.pos.forms import CompraDesdeDocumentoForm, LineasCompraFormSet
        from core.pos.models import Product, TypeExpense
        tipos_gasto = list(TypeExpense.objects.order_by('name'))
        productos = list(Product.objects.order_by('name')) if not propuesta['agrupar_obligatorio'] else []
        iniciales = {'date_joined': timezone.localdate(), 'payment_type': propuesta['payment_type_sugerido'],
                     'end_credit': propuesta['end_credit_sugerido'] or '', 'forma_pago': propuesta['forma_pago_del_xml'] or '',
                     'parte_relacionada': ('' if propuesta['parte_relacionada'] is None
                                           else 'si' if propuesta['parte_relacionada'] else 'no'),
                     'agrupar_por_tarifa': propuesta['agrupar_obligatorio']}
        form = CompraDesdeDocumentoForm(datos, initial=iniciales, tipos_gasto=tipos_gasto)
        lineas_iniciales = [] if propuesta['agrupar_obligatorio'] else [
            {'indice': l['indice'], 'modo': l['modo_sugerido'],
             'product': str(l['producto_sugerido']['id']) if l['producto_sugerido'] and l['origen_sugerencia'] == 'equivalencia' else ''}
            for l in propuesta['lineas']]
        lineas = LineasCompraFormSet(datos, prefix='lineas', initial=lineas_iniciales,
                                     form_kwargs={'productos': productos, 'tipos_gasto': tipos_gasto})
        return form, lineas

    def contexto(self, documento, propuesta, form, lineas):
        filas = list(zip(propuesta['lineas'], lineas.forms)) if not propuesta['agrupar_obligatorio'] else []
        return self.get_context_data(documento=documento_dict(documento, detalle=True), propuesta=propuesta, form=form,
                                     lineas=lineas, filas=filas, puede_crear=not propuesta['bloqueos'],
                                     url_documento=reverse('importacion_documento', args=[documento.pk]),
                                     anterior_al_corte_marcada=historico.confirmado(self.request.POST.get(historico.CONFIRMACION)))

    def get(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        propuesta = desde_xml.propuesta_compra(documento)
        return self.render_to_response(self.contexto(documento, propuesta, *self.formularios(documento, propuesta)))

    def post(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        propuesta = desde_xml.propuesta_compra(documento)
        form, lineas = self.formularios(documento, propuesta, request.POST)
        if request.POST.get('action') == 'crear' and form.is_valid() and (propuesta['agrupar_obligatorio'] or lineas.is_valid()):
            datos = form.datos()
            if not propuesta['agrupar_obligatorio']:
                datos['lineas'] = [f.eleccion() for f in lineas.forms]
            if documento.proveedor_id or desde_xml.proveedor_del_documento(documento):
                datos.pop('proveedor_nuevo')
            datos[historico.CONFIRMACION] = request.POST.get(historico.CONFIRMACION, '')   # casilla de la guarda (si la pinta)
            try:
                compra = desde_xml.crear_compra_desde_documento(documento, request.user, datos)
            except sv.ErrorImportacion as e:
                form.add_error(None, str(e))
            else:
                messages.success(request, f'Compra #{compra.pk} creada desde el XML')
                return HttpResponseRedirect(reverse('purchase_list'))
        elif request.POST.get('action') != 'crear':
            form.add_error(None, 'Acción no válida.')
        return self.render_to_response(self.contexto(documento, propuesta, form, lineas))


# ------------------------------------------------------------------ registrar la retención recibida desde un 07 (§6.J)

def leida_dict(leida):
    return _serializable({
        'numero': leida.numero, 'fecha_emision': leida.fecha_emision, 'periodo_fiscal': leida.periodo_fiscal,
        'agente_ruc': leida.agente_ruc, 'agente_razon_social': leida.agente_razon_social, 'version': leida.version,
        'ambiente': leida.ambiente, 'total_retenido': f'{leida.total_retenido:.2f}', 'verificado_sri': leida.verificado_sri,
        'sustentos': [{'numero_con_guiones': s.numero_con_guiones, 'cod_doc_sustento': s.cod_doc_sustento,
                       'fecha_emision_doc_sustento': s.fecha_emision_doc_sustento, 'num_aut_doc_sustento': s.num_aut_doc_sustento,
                       'cod_sustento': s.cod_sustento,
                       'retenciones': [{'impuesto': r.impuesto, 'codigo_retencion': r.codigo_retencion,
                                        'base_imponible': f'{r.base_imponible:.2f}', 'porcentaje': f'{r.porcentaje:.2f}',
                                        'valor_retenido': f'{r.valor_retenido:.2f}'} for r in s.retenciones]}
                      for s in leida.sustentos]})


class RetencionRecibidaDesdeDocumento(Pagina):
    """Página de servidor (§6.J): resumen del 07 leído y «registrar» con el servicio de Ventas (todo o nada)."""
    template_name = 'importacion/retencion_recibida.html'
    permission_required = REGISTRAR_RETENCION
    titulo = 'Registrar retención recibida'

    def contexto(self, documento, form):
        leida, error_lectura = None, ''
        try:
            leida = leida_dict(recibidos.retencion_recibida_de(documento))
        except sv.ErrorImportacion as e:
            error_lectura = str(e)
        guarda = {'bloqueos': recibidos.bloqueos_retencion(documento), 'confirmaciones': []}
        historico.marcar(guarda, documento, historico.REGISTRAR_RETENCION)   # guarda de la importación: bloqueo o casilla
        bloqueos = guarda['bloqueos']
        return self.get_context_data(
            documento=documento_dict(documento, detalle=True), leida=leida, error_lectura=error_lectura, bloqueos=bloqueos,
            exige_confirmar_sin_verificar=recibidos.exige_confirmar_sin_verificar(documento), form=form,
            apertura=guarda['apertura'], exige_confirmar_anterior_al_corte=historico.CONFIRMACION in guarda['confirmaciones'],
            puede_registrar=leida is not None and not bloqueos,
            url_documento=reverse('importacion_documento', args=[documento.pk]),
            url_retenciones_recibidas=recibidos.URL_RETENCIONES_RECIBIDAS)

    def get(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        return self.render_to_response(self.contexto(documento, RetencionRecibidaDesdeDocumentoForm()))

    def post(self, request, pk):
        documento = get_object_or_404(DocumentoImportado, pk=pk)
        form = RetencionRecibidaDesdeDocumentoForm(request.POST)
        if request.POST.get('action') != 'registrar' or not form.is_valid():
            messages.error(request, 'Acción no válida.')
            return self.render_to_response(self.contexto(documento, form))
        try:
            registradas = recibidos.registrar_en_retenciones_recibidas(
                request.company, request.user, documento, confirmar_sin_verificar=form.cleaned_data['confirmar_sin_verificar'],
                confirmar_anterior_al_corte=form.cleaned_data['confirmar_anterior_al_corte'])
        except sv.ErrorImportacion as e:
            messages.error(request, str(e))
            documento.refresh_from_db()
            return self.render_to_response(self.contexto(documento, form))
        cantidad = len(registradas or [])
        messages.success(request, f'Retención recibida registrada ({cantidad} documentos sustento)')
        return HttpResponseRedirect(reverse('importacion_documento', args=[documento.pk]))
