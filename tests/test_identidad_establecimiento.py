"""Identidad propia por establecimiento (pos 0038): logo y nombre comercial del establecimiento del punto de la secuencia →
los de la empresa. Regla única, pantalla «Locales y puntos de emisión» (subir, cambiar y quitar el logo; guardar y quitar el
nombre comercial; permisos, empresa activa, validación, borrado diferido al confirmar, auditoría y JSON de estado) y los PDF
que la usan (factura, nota de crédito, ticket, retención, liquidación, nota de débito, guía y la muestra de «Diseño de
factura»). La razón social, el RUC y el XML no cambian. Empresas, logos y SRI ficticios."""
import io
import os
from types import SimpleNamespace as NS

import pypdfium2 as pdfium
import pytest
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from PIL import Image

from core.comprobantes import ride_muestra
from core.configuracion import puntos as pt
from core.pos.models import (Company, CreditNote, EmissionPoint, Establishment, Receipt, logo_del_comprobante, logo_url_de,
                             logo_url_del_comprobante, nombre_comercial_de, nombre_comercial_del_comprobante)
from core.security.mixins import PERMISSION_DENIED_MESSAGE
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ADMIN, ROLE_SELLER, AuditLog
from tests import helpers
from tests.test_emision_sri import (comprador, dueno, empresa, leer, p12, producto, refrescar, sri, vender,  # noqa: F401
                                    venta_de, web)
from tests.test_puntos_por_usuario import centro, entrar, norte, seleccionar  # noqa: F401
from tests.test_ride_diseno import TEMPLATES, contexto_demo

pytestmark = pytest.mark.django_db
URL = '/configuracion/puntos/'
ESTADO = URL + 'estado.json'
JSON = {'HTTP_ACCEPT': 'application/json'}
# Tamaños en píxeles distintos para reconocer cada logo dentro del PDF (pypdfium2 PdfImage.get_px_size()).
PX_PUNTO = (161, 47)   # el del establecimiento
PX_EMPRESA = (93, 31)


def imagen(ancho, alto, formato='PNG', color=(202, 70, 44)):
    contenido = io.BytesIO()
    Image.new('RGB', (ancho, alto), color).save(contenido, formato)
    return contenido.getvalue()


def png(ancho=PX_PUNTO[0], alto=PX_PUNTO[1]):
    return imagen(ancho, alto)


def est_de(punto):
    """Establecimiento de un punto (centro 001-002 → 001; norte 002-001 → 002)."""
    return leer(punto.company, lambda: Establishment.objects.get(pk=punto.establishment_id))


def _id(est):
    return getattr(est, 'pk', est)


def subir(cliente, est, contenido=None, nombre='logo.png', tipo='image/png', json=True):
    datos = {'action': 'subir_logo', 'establishment': _id(est)}
    if contenido is not None:
        datos['logo'] = SimpleUploadedFile(nombre, contenido, content_type=tipo)
    return cliente.post(URL, datos, **(JSON if json else {}))


def quitar(cliente, est, json=True):
    return cliente.post(URL, {'action': 'quitar_logo', 'establishment': _id(est)}, **(JSON if json else {}))


def nombrar(cliente, est, nombre, json=True):
    return cliente.post(URL, {'action': 'nombre_comercial', 'establishment': _id(est), 'tradename': nombre},
                        **(JSON if json else {}))


def logo_guardado(est):
    return leer(est.company, lambda: Establishment.objects.get(pk=est.pk).logo.name or None)


def en_disco(nombre):
    return os.path.isfile(os.path.join(settings.MEDIA_ROOT, nombre))


def archivos_de_logo(empresa):  # noqa: F811
    carpeta = os.path.join(settings.MEDIA_ROOT, 'empresas', str(empresa.uuid), 'logo')
    return sorted(os.path.relpath(os.path.join(raiz, n), settings.MEDIA_ROOT)
                  for raiz, _, nombres in os.walk(carpeta) for n in nombres)


def logo_de_empresa(empresa):  # noqa: F811
    """La empresa con un logo PNG real (PX_EMPRESA) en su carpeta, como lo deja /pos/company/update/."""
    empresa.image.save('empresa.png', ContentFile(imagen(*PX_EMPRESA, color=(22, 59, 80))), save=False)
    Company.objects.filter(pk=empresa.pk).update(image=empresa.image.name)
    return empresa.image.name


def tamanos_de_imagenes(contenido):
    """Tamaños en píxeles de las imágenes dibujadas en todas las hojas del PDF."""
    with pdfium.PdfDocument(contenido) as pdf:
        return {obj.get_px_size() for pagina in pdf for obj in pagina.get_objects() if isinstance(obj, pdfium.PdfImage)}


def pdf_guardado(comprobante):
    with company_context(comprobante.company):
        with comprobante.pdf_authorized.open('rb') as archivo:
            return archivo.read()


# ---------------------------------------------------------------- regla única

class TestRegla:

    def test_establecimiento_luego_empresa_luego_ninguno(self, empresa, centro, norte):  # noqa: F811
        # Como en la aplicación, el punto llega con su establecimiento (consultado dentro del contexto de su empresa).
        centro = leer(empresa, lambda: EmissionPoint.objects.select_related('establishment').get(pk=centro.pk))
        assert logo_del_comprobante(empresa, centro) is None and logo_url_del_comprobante(empresa, centro) == ''
        assert nombre_comercial_del_comprobante(empresa, centro) == 'EMISORA'   # el de la empresa
        nombre_empresa = logo_de_empresa(empresa)
        empresa.refresh_from_db()
        assert logo_del_comprobante(empresa, centro).name == nombre_empresa   # establecimiento sin logo: el de la empresa
        assert logo_del_comprobante(empresa, None).name == nombre_empresa     # secuencia antigua sin punto
        assert nombre_comercial_del_comprobante(empresa, None) == 'EMISORA'
        leer(empresa, lambda: Establishment.objects.filter(code='001').update(logo='empresas/x/logo/local.png',
                                                                              tradename='Suprohosting'))
        centro = leer(empresa, lambda: EmissionPoint.objects.select_related('establishment').get(pk=centro.pk))
        assert logo_del_comprobante(empresa, centro).name == 'empresas/x/logo/local.png'
        assert logo_url_del_comprobante(empresa, centro) == f'{settings.MEDIA_URL}empresas/x/logo/local.png'
        assert nombre_comercial_del_comprobante(empresa, centro) == 'Suprohosting'
        assert logo_del_comprobante(empresa, norte).name == nombre_empresa    # el otro establecimiento conserva el de la empresa
        assert nombre_comercial_del_comprobante(empresa, norte) == 'EMISORA'
        assert centro.establishment.get_logo() == f'{settings.MEDIA_URL}empresas/x/logo/local.png'
        assert est_de(norte).get_logo() is None

    def test_establecimiento_que_no_se_puede_leer_no_rompe_el_pdf(self, empresa, centro):  # noqa: F811
        """Si el establecimiento no está cargado y la consulta no lo encuentra (en PostgreSQL, la RLS lo oculta fuera del
        contexto de su empresa), la regla cae a la identidad de la empresa en vez de lanzar DoesNotExist."""
        punto = leer(empresa, lambda: EmissionPoint.objects.get(pk=centro.pk))   # sin el establecimiento en caché
        punto.establishment_id = 999999999   # equivalente a una fila que la consulta no devuelve
        assert logo_del_comprobante(empresa, punto) is None
        assert nombre_comercial_del_comprobante(empresa, punto) == 'EMISORA'

    def test_punto_de_otra_empresa_no_consulta_su_establecimiento(self, empresa, centro):  # noqa: F811
        otra = helpers.crear_empresa('OTRA')
        helpers.configurar_facturacion(otra)
        ajeno = leer(otra, lambda: EmissionPoint.objects.get())   # sin el establecimiento en caché
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:
            assert nombre_comercial_del_comprobante(empresa, ajeno) == 'EMISORA'
        assert len(consultas) == 0

    def test_todos_los_puntos_del_establecimiento_comparten_su_identidad(self, empresa, centro):  # noqa: F811
        leer(empresa, lambda: Establishment.objects.filter(code='001').update(tradename='FacturaPorAquí'))
        otro = leer(empresa, lambda: EmissionPoint.objects.create(establishment_id=centro.establishment_id, code='003'))
        otro = leer(empresa, lambda: EmissionPoint.objects.select_related('establishment').get(pk=otro.pk))
        assert nombre_comercial_del_comprobante(empresa, otro) == 'FacturaPorAquí'

    def test_un_nombre_en_blanco_no_cuenta(self, empresa, centro):  # noqa: F811
        leer(empresa, lambda: Establishment.objects.filter(code='001').update(tradename='   '))
        centro = leer(empresa, lambda: EmissionPoint.objects.select_related('establishment').get(pk=centro.pk))
        assert nombre_comercial_del_comprobante(empresa, centro) == 'EMISORA'
        Company.objects.filter(pk=empresa.pk).update(tradename='')
        empresa.refresh_from_db()
        assert nombre_comercial_del_comprobante(empresa, centro) == ''

    def test_la_identidad_de_otra_empresa_no_se_usa(self, empresa, centro):  # noqa: F811
        otra = helpers.crear_empresa('OTRA')
        helpers.configurar_facturacion(otra)
        ajeno = leer(otra, lambda: EmissionPoint.objects.get())
        leer(otra, lambda: Establishment.objects.update(logo='empresas/otra/logo/ajeno.png', tradename='AJENA'))
        ajeno = leer(otra, lambda: EmissionPoint.objects.select_related('establishment').get(pk=ajeno.pk))
        assert logo_del_comprobante(empresa, ajeno) is None
        assert nombre_comercial_del_comprobante(empresa, ajeno) == 'EMISORA'
        nombre_empresa = logo_de_empresa(empresa)
        empresa.refresh_from_db()
        assert logo_del_comprobante(empresa, ajeno).name == nombre_empresa
        # Un punto propio colgado (por error) de un establecimiento ajeno tampoco aporta.
        mezcla = NS(company_id=empresa.pk, establishment=ajeno.establishment)
        assert logo_del_comprobante(empresa, mezcla).name == nombre_empresa
        assert nombre_comercial_del_comprobante(empresa, mezcla) == 'EMISORA'

    def test_comprobante_por_su_secuencia(self, empresa, centro):  # noqa: F811
        nombre_empresa = logo_de_empresa(empresa)
        empresa.refresh_from_db()
        receipt = leer(empresa, lambda: Receipt.objects.select_related('emission_point__establishment').get(
            voucher_type='01', emission_point=centro))
        assert logo_url_de(NS(company=empresa, receipt=receipt)) == f'{settings.MEDIA_URL}{nombre_empresa}'
        leer(empresa, lambda: Establishment.objects.filter(code='001').update(logo='empresas/x/logo/p.png', tradename='Local'))
        receipt = leer(empresa, lambda: Receipt.objects.select_related('emission_point__establishment').get(pk=receipt.pk))
        assert logo_url_de(NS(company=empresa, receipt=receipt)) == f'{settings.MEDIA_URL}empresas/x/logo/p.png'
        assert nombre_comercial_de(NS(company=empresa, receipt=receipt)) == 'Local'
        receipt.emission_point = None   # secuencia anterior al asistente
        assert logo_url_de(NS(company=empresa, receipt=receipt)) == f'{settings.MEDIA_URL}{nombre_empresa}'
        assert nombre_comercial_de(NS(company=empresa, receipt=receipt)) == 'EMISORA'
        assert logo_url_de(NS(company=empresa)) == f'{settings.MEDIA_URL}{nombre_empresa}'   # sin secuencia todavía
        assert logo_url_de(NS(company=None, receipt=None)) == '' and nombre_comercial_de(NS(company=None)) == ''


# ---------------------------------------------------------------- pantalla: logo

class TestPantalla:

    def test_subir_cambiar_y_quitar_con_borrado_al_confirmar(self, web, empresa, dueno, centro,  # noqa: F811
                                                            django_capture_on_commit_callbacks):
        local = est_de(centro)
        with django_capture_on_commit_callbacks(execute=True) as tareas:
            r = subir(web, local, png())
        assert r.status_code == 200 and r.json()['ok'] is True and tareas == []   # no había logo que borrar
        assert r.json()['mensaje'] == pt.MENSAJES['logo_subido'].format(establecimiento='001')
        primero = logo_guardado(local)
        assert primero.startswith(f'empresas/{empresa.uuid}/logo/') and primero.endswith('.png') and en_disco(primero)
        with open(os.path.join(settings.MEDIA_ROOT, primero), 'rb') as f:
            assert f.read() == png()
        local_json = r.json()['estado']['locales'][0]
        assert local_json['logo'] == f'{settings.MEDIA_URL}{primero}' == local_json['logo_efectivo']
        assert local_json['usa_logo_empresa'] is False and 'logo' not in local_json['puntos'][0]

        with django_capture_on_commit_callbacks(execute=False) as tareas:   # cambiar: el anterior sigue hasta confirmar
            r = subir(web, local, imagen(80, 40, 'JPEG'), nombre='nuevo.jpeg', tipo='image/jpeg')
        segundo = logo_guardado(local)
        assert r.status_code == 200 and segundo != primero and segundo.endswith('.jpg')
        assert en_disco(primero) and en_disco(segundo) and len(tareas) == 1
        tareas[0]()
        assert not en_disco(primero) and en_disco(segundo)
        assert archivos_de_logo(empresa) == [segundo]

        with django_capture_on_commit_callbacks(execute=False) as tareas:
            r = quitar(web, local)
        assert r.status_code == 200 and r.json()['mensaje'] == pt.MENSAJES['logo_quitado'].format(establecimiento='001')
        assert logo_guardado(local) is None and en_disco(segundo) and len(tareas) == 1
        tareas[0]()
        assert archivos_de_logo(empresa) == []
        r = quitar(web, local)   # ya no tiene logo propio
        assert r.status_code == 400 and r.json()['mensaje'] == pt.MENSAJES['logo_sin_logo'].format(establecimiento='001')
        acciones = [(a.detail['accion'], a.detail['establecimiento'], a.user_id) for a in
                    AuditLog.objects.filter(action='billing_point_change', company=empresa).order_by('pk')]
        assert acciones == [('logo_subido', '001', dueno.pk), ('logo_subido', '001', dueno.pk),
                            ('logo_quitado', '001', dueno.pk)]
        assert [a.detail.get('reemplaza') for a in AuditLog.objects.filter(detail__accion='logo_subido').order_by('pk')] == [
            False, True]

    def test_formulario_normal_redirige_con_aviso(self, web, centro):  # noqa: F811
        local = est_de(centro)
        r = subir(web, local, png(), json=False)
        assert r.status_code == 302 and r['Location'] == URL
        html = web.get(URL).content.decode()
        assert pt.MENSAJES['logo_subido'].format(establecimiento='001') in html
        logo = logo_guardado(local)
        assert f'src="{settings.MEDIA_URL}{logo}"' in html and 'Quitar logo' in html and 'Cambiar logo' in html
        r = subir(web, local, b'no es una imagen', json=False)
        assert r.status_code == 302 and pt.MENSAJES['logo_tipo'] in web.get(URL).content.decode()
        assert logo_guardado(local) == logo

    def test_si_la_transaccion_falla_se_borra_el_nuevo_y_queda_el_anterior(self, web, empresa, centro, monkeypatch):  # noqa: F811
        local = est_de(centro)
        subir(web, local, png())
        anterior = logo_guardado(local)

        def falla(*args, **kwargs):
            raise RuntimeError('auditoría caída (simulada)')
        monkeypatch.setattr(pt, 'audit', falla)
        with pytest.raises(RuntimeError):
            subir(web, local, png(60, 20))
        assert logo_guardado(local) == anterior and archivos_de_logo(empresa) == [anterior]

    def test_pdf_ya_emitidos_no_cambian(self, web, empresa, comprador, producto, sri, centro):  # noqa: F811
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        venta = venta_de(empresa, 271)
        antes = pdf_guardado(venta)
        assert subir(web, est_de(centro), png()).status_code == 200
        assert nombrar(web, est_de(centro), 'Otra Marca').status_code == 200
        refrescar(venta)
        assert pdf_guardado(venta) == antes and PX_PUNTO not in tamanos_de_imagenes(antes)

    def test_estado_y_pantalla_sin_identidad_propia(self, web, empresa, centro, norte):  # noqa: F811
        estado = web.get(ESTADO).json()
        assert estado['logo_empresa'] is None and estado['nombre_comercial_empresa'] == 'EMISORA'
        assert estado['nombre_comercial_max'] == 50
        local = estado['locales'][0]
        assert (local['logo'], local['logo_efectivo'], local['usa_logo_empresa']) == (None, None, False)
        assert (local['nombre_comercial'], local['nombre_comercial_efectivo'], local['usa_nombre_comercial_empresa']) == (
            None, 'EMISORA', True)
        assert 'la empresa aún no tiene logo' in web.get(URL).content.decode()
        nombre_empresa = logo_de_empresa(empresa)
        estado = web.get(ESTADO).json()
        url_empresa = f'{settings.MEDIA_URL}{nombre_empresa}'
        assert estado['logo_empresa'] == url_empresa
        for local in estado['locales']:
            assert (local['logo'], local['logo_efectivo'], local['usa_logo_empresa']) == (None, url_empresa, True)
        html = web.get(URL).content.decode()
        assert 'Usa el logo de la empresa' in html and f'src="{url_empresa}"' in html and 'Quitar logo' not in html
        assert 'Subir logo' in html and 'name="logo" accept="image/png,image/jpeg"' in html
        assert 'name="tradename"' in html and 'Guardar nombre comercial' in html

    def test_la_miniatura_se_entrega_solo_a_la_empresa_activa(self, web, empresa, centro):  # noqa: F811
        local = est_de(centro)
        subir(web, local, png())
        url = f'{settings.MEDIA_URL}{logo_guardado(local)}'
        r = web.get(url)
        assert r.status_code == 200 and b''.join(r.streaming_content) == png()
        otra = helpers.crear_empresa('OTRA')
        ajeno = entrar(helpers.crear_usuario('dueno.otra', otra), otra)
        assert ajeno.get(url).status_code == 404


# ---------------------------------------------------------------- pantalla: nombre comercial

class TestNombreComercial:

    def test_guardar_cambiar_y_quitar(self, web, empresa, dueno, centro, norte):  # noqa: F811
        local = est_de(centro)
        r = nombrar(web, local, '  Suprohosting  ')
        assert r.status_code == 200 and r.json()['mensaje'] == pt.MENSAJES['nombre_comercial_guardado'].format(
            establecimiento='001', nombre='Suprohosting')
        assert leer(empresa, lambda: Establishment.objects.get(pk=local.pk).tradename) == 'Suprohosting'
        locales = {l['codigo']: l for l in r.json()['estado']['locales']}
        assert (locales['001']['nombre_comercial'], locales['001']['nombre_comercial_efectivo']) == ('Suprohosting',) * 2
        assert locales['001']['usa_nombre_comercial_empresa'] is False
        assert (locales['002']['nombre_comercial'], locales['002']['nombre_comercial_efectivo']) == (None, 'EMISORA')
        assert nombrar(web, local, 'Suprohosting').status_code == 200   # igual: no audita otra vez
        assert nombrar(web, est_de(norte), 'FacturaPorAquí').status_code == 200
        r = nombrar(web, local, '')
        assert r.status_code == 200 and r.json()['mensaje'] == pt.MENSAJES['nombre_comercial_quitado'].format(
            establecimiento='001')
        assert leer(empresa, lambda: Establishment.objects.get(pk=local.pk).tradename) == ''
        cambios = [(a.detail['establecimiento'], a.detail['antes'], a.detail['despues'], a.user_id) for a in
                   AuditLog.objects.filter(action='billing_point_change', detail__accion='nombre_comercial').order_by('pk')]
        assert cambios == [('001', '', 'Suprohosting', dueno.pk), ('002', '', 'FacturaPorAquí', dueno.pk),
                           ('001', 'Suprohosting', '', dueno.pk)]
        assert Company.objects.get(pk=empresa.pk).tradename == 'EMISORA'   # la empresa no cambia

    @pytest.mark.parametrize('nombre, clave', [('x' * 51, 'nombre_comercial_largo'), ('Dos\nlíneas', 'nombre_comercial_linea'),
                                               ('Tab\tulador', 'nombre_comercial_linea'), ('Invisible\u200b', 'nombre_comercial_linea')])
    def test_rechazos(self, web, empresa, centro, nombre, clave):  # noqa: F811
        r = nombrar(web, est_de(centro), nombre)
        assert r.status_code == 400 and r.json()['mensaje'] == pt.MENSAJES[clave].format(maximo=50)
        assert leer(empresa, lambda: Establishment.objects.get(code='001').tradename) == ''

    def test_cincuenta_exactos_y_espacios_internos(self, web, empresa, centro):  # noqa: F811
        assert nombrar(web, est_de(centro), 'y' * 50).status_code == 200
        assert nombrar(web, est_de(centro), 'Mi   Marca').status_code == 200
        assert leer(empresa, lambda: Establishment.objects.get(code='001').tradename) == 'Mi Marca'

    def test_formulario_normal(self, web, centro):  # noqa: F811
        r = nombrar(web, est_de(centro), 'Suprohosting', json=False)
        assert r.status_code == 302 and r['Location'] == URL
        html = web.get(URL).content.decode()
        assert 'Nombre comercial del establecimiento 001 guardado: Suprohosting.' in html and 'value="Suprohosting"' in html


# ---------------------------------------------------------------- permisos y empresa activa

class TestPermisos:

    def test_vendedor_no_cambia_la_identidad(self, empresa, centro):  # noqa: F811
        c = entrar(helpers.crear_usuario('caja.uno', empresa, ROLE_SELLER), empresa)
        local = est_de(centro)
        r = subir(c, local, png())
        assert r.status_code == 403 and r.json() == {'error': PERMISSION_DENIED_MESSAGE}
        assert quitar(c, local).status_code == 403 and nombrar(c, local, 'X').status_code == 403
        assert c.get(URL).status_code == 302 and c.get(ESTADO).status_code == 302
        assert logo_guardado(local) is None and archivos_de_logo(empresa) == []
        assert leer(empresa, lambda: Establishment.objects.get(pk=local.pk).tradename) == ''

    def test_administrador_puede(self, empresa, centro):  # noqa: F811
        c = entrar(helpers.crear_usuario('admin.uno', empresa, ROLE_ADMIN), empresa)
        local = est_de(centro)
        assert subir(c, local, png()).status_code == 200 and logo_guardado(local)
        assert quitar(c, local).status_code == 200 and logo_guardado(local) is None
        assert nombrar(c, local, 'Admin').status_code == 200

    @pytest.mark.parametrize('est_id', ['ajeno', '999999', 'abc', '', '²'])
    def test_establecimiento_de_otra_empresa_o_inexistente_es_404(self, web, empresa, centro, est_id):  # noqa: F811
        otra = helpers.crear_empresa('OTRA')
        helpers.configurar_facturacion(otra)
        ajeno = leer(otra, lambda: Establishment.objects.get())
        valor = ajeno.pk if est_id == 'ajeno' else est_id
        r = subir(web, valor, png())
        assert r.status_code == 404 and r.json() == {'ok': False, 'mensaje': pt.MENSAJES['establecimiento_desconocido']}
        assert subir(web, valor, png(), json=False).status_code == 404
        assert quitar(web, valor).status_code == 404 and quitar(web, valor, json=False).status_code == 404
        assert nombrar(web, valor, 'Intruso').status_code == 404 and nombrar(web, valor, 'X', json=False).status_code == 404
        assert logo_guardado(ajeno) is None and archivos_de_logo(otra) == [] and archivos_de_logo(empresa) == []
        assert leer(otra, lambda: Establishment.objects.get().tradename) == ''
        assert not AuditLog.objects.filter(detail__accion__in=['logo_subido', 'logo_quitado', 'nombre_comercial']).exists()

    def test_establecimiento_inactivo_tambien_admite_identidad(self, web, empresa, norte):  # noqa: F811
        leer(empresa, lambda: Establishment.objects.filter(code='002').update(is_active=False))
        local = est_de(norte)
        assert subir(web, local, png()).status_code == 200 and logo_guardado(local)
        assert nombrar(web, local, 'Cerrado').status_code == 200


# ---------------------------------------------------------------- validación del archivo

def _gif():
    contenido = io.BytesIO()
    Image.new('P', (20, 20)).save(contenido, 'GIF')
    return contenido.getvalue()


def _webp():
    contenido = io.BytesIO()
    try:
        Image.new('RGB', (20, 20)).save(contenido, 'WEBP')
    except (KeyError, OSError):   # Pillow sin WebP: basta la cabecera RIFF/WEBP para probar el rechazo
        return b'RIFF\x24\x00\x00\x00WEBPVP8 ' + b'\x00' * 32
    return contenido.getvalue()


INVALIDOS = [
    ('vacio', 'logo.png', lambda: b'', 'logo_vacio'),
    ('texto con .png', 'logo.png', lambda: b'esto no es una imagen', 'logo_tipo'),
    ('png con .txt', 'logo.txt', png, 'logo_tipo'),
    ('svg', 'logo.svg', lambda: b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', 'logo_tipo'),
    ('gif', 'logo.gif', _gif, 'logo_tipo'),
    ('gif con .png', 'logo.png', _gif, 'logo_tipo'),
    ('webp', 'logo.webp', _webp, 'logo_tipo'),
    ('webp con .png', 'logo.png', _webp, 'logo_tipo'),
    ('png truncado', 'logo.png', lambda: imagen(300, 300)[:120], 'logo_ilegible'),
    ('cabecera png y basura', 'logo.png', lambda: b'\x89PNG\r\n\x1a\n' + b'\x00' * 200, 'logo_ilegible'),
    ('más de 4000 px', 'logo.png', lambda: imagen(4001, 2), 'logo_pixeles'),
    ('más de 2 MB', 'logo.png', lambda: png() + b'\x00' * (2 * 1024 * 1024), 'logo_grande'),
]


class TestValidacion:

    @pytest.mark.parametrize('caso, nombre, contenido, clave', INVALIDOS, ids=[c[0] for c in INVALIDOS])
    def test_rechazos(self, web, empresa, centro, caso, nombre, contenido, clave):  # noqa: F811
        r = subir(web, est_de(centro), contenido(), nombre=nombre)
        assert r.status_code == 400 and r.json()['ok'] is False and r.json()['mensaje'] == pt.MENSAJES[clave], caso
        assert logo_guardado(est_de(centro)) is None and archivos_de_logo(empresa) == []
        assert not AuditLog.objects.filter(detail__accion='logo_subido').exists()

    def test_sin_archivo(self, web, centro):  # noqa: F811
        r = subir(web, est_de(centro))
        assert r.status_code == 400 and r.json()['mensaje'] == pt.MENSAJES['logo_falta']

    def test_jpg_con_nombre_png_se_guarda_con_su_extension_real(self, web, centro):  # noqa: F811
        assert subir(web, est_de(centro), imagen(50, 20, 'JPEG'), nombre='logo.png').status_code == 200
        assert logo_guardado(est_de(centro)).endswith('.jpg')

    def test_limites_exactos_se_aceptan(self, web, centro):  # noqa: F811
        assert subir(web, est_de(centro), imagen(4000, 1)).status_code == 200
        contenido = png()
        relleno = 2 * 1024 * 1024 - len(contenido)   # bytes después del IEND: PNG válido de exactamente 2 MB
        assert subir(web, est_de(centro), contenido + b'\x00' * relleno).status_code == 200


# ---------------------------------------------------------------- PDF de los comprobantes

def texto_pdf(contenido):
    from core.comprobantes.fidelidad import texto_del_pdf
    return texto_del_pdf(contenido)


class TestPDF:

    def test_factura_y_nota_de_credito_con_la_identidad_del_establecimiento(  # noqa: F811
            self, web, empresa, comprador, producto, sri, centro, norte):
        logo_de_empresa(empresa)
        assert subir(web, est_de(centro), png()).status_code == 200
        assert nombrar(web, est_de(centro), 'Suprohosting').status_code == 200
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)                       # 001-002 (establecimiento 001, con identidad propia)
        con_logo = venta_de(empresa, 271)
        pdf = pdf_guardado(con_logo)
        tamanos = tamanos_de_imagenes(pdf)
        assert PX_PUNTO in tamanos and PX_EMPRESA not in tamanos
        assert 'Suprohosting' in texto_pdf(pdf) and 'EMISORA S.A.' in texto_pdf(pdf)   # razón social intacta
        # El XML autorizado conserva el nombre comercial de la empresa (decisión conservadora, ver HANDOFF).
        assert '<nombreComercial>EMISORA</nombreComercial>' in con_logo.xml_signed and 'Suprohosting' not in con_logo.xml_signed
        with company_context(empresa):
            html = render_to_string(TEMPLATES['factura'], {'sale': con_logo})
        assert f'src="{settings.MEDIA_URL}{logo_guardado(est_de(centro))}"' in html and '<p>Suprohosting</p>' in html

        assert seleccionar(web, norte).status_code == 200    # 002-001 (sin identidad propia): la de la empresa
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        sin_logo = leer(empresa, lambda: con_logo.__class__.objects.get(voucher_number_full='002-001-000000001'))
        pdf = pdf_guardado(sin_logo)
        tamanos = tamanos_de_imagenes(pdf)
        assert PX_EMPRESA in tamanos and PX_PUNTO not in tamanos
        assert 'Suprohosting' not in texto_pdf(pdf) and 'EMISORA' in texto_pdf(pdf)

        assert seleccionar(web, centro).status_code == 200
        sri.respuestas_autorizacion = ['AUTORIZADO']
        detalle = leer(empresa, lambda: con_logo.saledetail_set.first())
        r = web.post('/pos/credit/note/admin/add/', {
            'action': 'add', 'sale': con_logo.pk, 'motive': 'Devolución ficticia', 'create_electronic_invoice': 'on',
            'products': f'[{{"id": {detalle.pk}, "quantity": 1, "price": "0", "dscto": 0}}]'}).json()
        assert r['resp'] is True, r
        nota = leer(empresa, lambda: CreditNote.objects.select_related('receipt').get(sale=con_logo))
        assert nota.receipt.emission_point_id == centro.pk
        pdf = pdf_guardado(nota)
        tamanos = tamanos_de_imagenes(pdf)
        assert PX_PUNTO in tamanos and PX_EMPRESA not in tamanos and 'Suprohosting' in texto_pdf(pdf)
        assert '<nombreComercial>EMISORA</nombreComercial>' in nota.xml_signed

        assert quitar(web, est_de(centro)).status_code == 200   # sin logo propio, el RIDE vuelve al de la empresa
        with company_context(empresa):
            nota = CreditNote.objects.get(pk=nota.pk)
            tamanos = tamanos_de_imagenes(nota.ride_pdf())
            assert PX_EMPRESA in tamanos and PX_PUNTO not in tamanos
            Receipt.objects.filter(pk=con_logo.receipt_id).update(emission_point=None)   # secuencia antigua sin punto
            regenerado = con_logo.__class__.objects.get(pk=con_logo.pk).ride_pdf()
            assert PX_EMPRESA in tamanos_de_imagenes(regenerado) and 'Suprohosting' not in texto_pdf(regenerado)

    def test_sin_ningun_logo_no_hay_imagen_de_logo(self, web, empresa, comprador, producto, sri, centro):  # noqa: F811
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        venta = venta_de(empresa, 271)
        with company_context(empresa):
            html = render_to_string(TEMPLATES['factura'], {'sale': venta})
        assert 'class="logo"' not in html and f'{settings.MEDIA_URL}empresas/' not in html

    def test_ticket_con_la_identidad_del_establecimiento(self, web, empresa, centro):  # noqa: F811
        logo_de_empresa(empresa)
        subir(web, est_de(centro), png())
        nombrar(web, est_de(centro), 'FacturaPorAquí')
        receipt = leer(empresa, lambda: Receipt.objects.select_related('emission_point__establishment').get(
            voucher_type='08', emission_point=centro))
        empresa.refresh_from_db()
        sale = NS(company=empresa, receipt=receipt)
        html = render_to_string('sale/format/ticket.html', {'sale': sale, 'alto_pagina': '200mm'})
        assert f'src="{settings.MEDIA_URL}{logo_guardado(est_de(centro))}" alt="" class="fp-ticket-logo"' in html
        assert '<h1>FacturaPorAquí</h1>' in html and 'fp-ticket-legal-name">EMISORA S.A.' in html

    @pytest.mark.parametrize('tipo', list(TEMPLATES))
    def test_todas_las_plantillas_usan_la_regla(self, tipo):
        contexto = contexto_demo(tipo)
        empresa_demo = contexto['empresa']
        empresa_demo.image = 'empresas/demo/logo/2026/11/empresa.png'
        html = render_to_string(TEMPLATES[tipo], contexto)
        assert f'src="{settings.MEDIA_URL}empresas/demo/logo/2026/11/empresa.png"' in html, tipo
        assert '<p>COMERCIAL DEMO</p>' in html, tipo
        contexto['c'].receipt.emission_point = NS(establishment=NS(logo='empresas/demo/logo/2026/11/local.png',
                                                                   tradename='MARCA DEL LOCAL'))   # receipt compartido
        html = render_to_string(TEMPLATES[tipo], contexto)
        assert f'src="{settings.MEDIA_URL}empresas/demo/logo/2026/11/local.png"' in html, tipo
        assert 'empresa.png' not in html and '<p>MARCA DEL LOCAL</p>' in html and 'COMERCIAL DEMO' not in html, tipo
        assert 'EMISOR FICTICIO DEMOSTRACIÓN S.A.' in html and '0999999999001' in html, tipo   # razón social y RUC
        empresa_demo.image = None
        contexto['c'].receipt.emission_point = None
        html = render_to_string(TEMPLATES[tipo], contexto)
        assert 'class="logo"' not in html and '<p>COMERCIAL DEMO</p>' in html, tipo

    def test_muestra_de_diseno_usa_el_establecimiento_del_punto_predeterminado(self, web, empresa, centro):  # noqa: F811
        subir(web, est_de(centro), png())
        nombrar(web, est_de(centro), 'Suprohosting')
        with company_context(empresa):
            contexto = ride_muestra.contexto(empresa)
        html = render_to_string(TEMPLATES['factura'], contexto)
        assert f'src="{settings.MEDIA_URL}{logo_guardado(est_de(centro))}"' in html and '<p>Suprohosting</p>' in html


# ---------------------------------------------------------------- textos

def test_textos_de_diseno_y_asistente(web, settings):  # noqa: F811
    settings.FPA_DISENO_FACTURA_PILOTO = ['*']
    html = web.get('/configuracion/diseno-factura/').content.decode()
    assert 'Cada establecimiento puede tener su propio logo y nombre comercial' in html
    assert 'href="/configuracion/puntos/"' in html and 'El logo, la razón social' not in html
    html = web.get('/configuracion/facturacion/paso/2/').content.decode()
    assert 'puede llevar su propio logo y nombre comercial' in html
