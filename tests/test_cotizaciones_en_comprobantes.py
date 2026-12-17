"""«Cotizaciones» dentro de «Comprobantes emitidos» (manual completo, §1).

Menú: /proformas/ es la primera opción de «Comprobantes emitidos» con el nombre «Cotizaciones»; el grupo propio desaparece
y la migración proformas 0006 lo hace en una instalación existente conservando ids, permisos y reparto por rol, con vuelta
atrás. Vínculo: repetir «Convertir en factura» sobre una cotización ya facturada no crea nada y devuelve adónde ir (la
cotización, que enlaza su factura); el listado enlaza la factura. Las pantallas dicen «cotización». Datos ficticios."""
import importlib

import pytest
from django.apps import apps as registro
from django.contrib.auth.models import Group

from core.pos.models import Sale
from core.proformas import servicios
from core.proformas.models import BorradorFactura
from core.security import menu
from core.security.models import GroupModule, Module, ModuleType
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog
from tests.ayudas_proformas import crear_proforma, datos_ejemplo
from tests.test_emision_sri import VENTAS, comprador, dueno, empresa, leer, p12, sri, web  # noqa: F401
from tests.test_proformas_borrador import (LISTA, aceptada, convertir, emitir, fila_json, precarga,  # noqa: F401
                                           productos)

pytestmark = pytest.mark.django_db
MIGRACION = importlib.import_module('core.proformas.migrations.0006_cotizaciones_en_comprobantes')
ROLES = (ROLE_OWNER, ROLE_ADMIN, ROLE_SELLER, ROLE_ACCOUNTANT, ROLE_READONLY, ROLE_CLIENT)
COMPROBANTES = ['Cotizaciones', 'Facturas emitidas', 'Notas de crédito', 'Retenciones emitidas', 'Notas de débito',
                'Guías de remisión', 'Liquidaciones de compra', 'Errores de comprobantes']


def opciones(grupo):
    return list(Module.objects.filter(module_type__name=grupo).order_by('orden').values_list('name', flat=True))


def reparto():
    """Lo que no puede cambiar con el menú: ids de los módulos, sus permisos y qué ve y puede cada rol."""
    return (sorted(Module.objects.values_list('pk', 'url')),
            {m.url: sorted(m.permissions.values_list('codename', flat=True)) for m in Module.objects.all()},
            {rol: (sorted(Group.objects.get(name=rol).groupmodule_set.values_list('module__url', flat=True)),
                   sorted(Group.objects.get(name=rol).permissions.values_list('codename', flat=True))) for rol in ROLES})


def menu_actual():
    return (sorted(Module.objects.values_list('url', 'name', 'orden', 'module_type__name')),
            sorted(ModuleType.objects.values_list('name', 'icon', 'orden')))


class TestMenu:

    def test_cotizaciones_es_la_primera_opcion_de_comprobantes_emitidos(self):
        assert opciones('Comprobantes emitidos') == COMPROBANTES
        assert not ModuleType.objects.filter(name__in=('Cotizaciones', 'Comprobantes Electrónicos', 'Facturación')).exists()
        modulo = Module.objects.get(url='/proformas/')
        assert (modulo.name, modulo.orden, modulo.icon) == ('Cotizaciones', 1, 'fas fa-file-contract')

    def test_el_menu_lateral_lo_muestra_asi(self, web):  # noqa: F811
        html = web.get(LISTA).content.decode()
        grupo, cotizaciones, facturas = (html.index('Comprobantes emitidos'), html.index('href="/proformas/"'),
                                         html.index('href="/pos/sale/admin/"'))
        assert grupo < cotizaciones < facturas
        assert 'Comprobantes Electrónicos' not in html and '>Proformas<' not in html

    def test_0006_vuelta_e_ida_conservan_ids_permisos_y_roles(self):
        nuevo, fijo, grupo = menu_actual(), reparto(), ModuleType.objects.get(name='Comprobantes emitidos').pk
        MIGRACION.backwards(registro, None)
        # Como antes de la entrega: grupo propio con «Proformas» y los comprobantes con su nombre y orden anteriores.
        assert ModuleType.objects.get(pk=grupo).name == 'Comprobantes Electrónicos'
        assert opciones('Comprobantes Electrónicos') == COMPROBANTES[1:]
        assert list(Module.objects.filter(module_type__name='Comprobantes Electrónicos').order_by('orden')
                    .values_list('orden', flat=True)) == [1, 2, 3, 4, 5, 6, 7]
        propio = ModuleType.objects.get(name='Cotizaciones')
        assert (propio.icon, propio.orden, opciones('Cotizaciones')) == ('fas fa-file-alt', 15, ['Proformas'])
        assert reparto() == fijo
        MIGRACION.backwards(registro, None)   # repetir la vuelta no duplica nada
        assert ModuleType.objects.filter(name='Cotizaciones').count() == 1 and reparto() == fijo
        MIGRACION.forwards(registro, None)
        assert menu_actual() == nuevo and reparto() == fijo
        assert ModuleType.objects.get(name='Comprobantes emitidos').pk == grupo   # el grupo se renombra, no se recrea
        MIGRACION.forwards(registro, None)   # idempotente
        assert menu_actual() == nuevo and reparto() == fijo

    def test_el_grupo_cotizaciones_no_se_borra_si_alguien_le_dejo_otro_modulo(self):
        MIGRACION.backwards(registro, None)
        propio = ModuleType.objects.get(name='Cotizaciones')
        ajeno = Module.objects.create(url='/ajeno-ficticio/', name='Ajeno', icon='fas fa-circle', module_type=propio)
        MIGRACION.forwards(registro, None)
        assert ModuleType.objects.filter(pk=propio.pk).exists() and Module.objects.get(pk=ajeno.pk).module_type_id == propio.pk
        assert Module.objects.get(url='/proformas/').module_type.name == 'Comprobantes emitidos'

    def test_instalacion_que_aun_tenia_el_grupo_facturacion(self):
        """Dos nombres antiguos a la vez (no debería darse): el renombre no choca con el nombre único del grupo."""
        MIGRACION.backwards(registro, None)
        ModuleType.objects.create(name='Facturación', icon='fas fa-icono-ficticio', orden=11)
        MIGRACION.forwards(registro, None)
        assert ModuleType.objects.filter(name='Comprobantes emitidos').count() == 1
        assert opciones('Comprobantes emitidos') == COMPROBANTES

    def test_nada_retirado_sigue_en_la_estructura(self):
        assert not set(menu.RETIRADOS) & {nombre for nombre, *_ in menu.ESTRUCTURA}
        assert set(menu.RENOMBRAR.values()) <= {nombre for nombre, *_ in menu.ESTRUCTURA}


class TestVinculoYDuplicados:

    def test_convertir_una_ya_facturada_no_crea_nada_y_lleva_a_la_cotizacion(self, web, empresa, comprador, aceptada,  # noqa: F811
                                                                              sri):  # noqa: F811
        datos = precarga(web, convertir(web, aceptada).json()['url'])
        sri.respuestas_autorizacion = ['AUTORIZADO']
        assert emitir(web, datos, comprador).get('resp') is True
        venta = leer(empresa, lambda: Sale.objects.get())
        for _ in range(2):   # repetir desde otra pestaña, dos veces
            r = convertir(web, aceptada)
            assert r.status_code == 409
            assert r.json() == {'error': servicios.MENSAJES['ya_facturada'].format(numero=aceptada.numero_completo,
                                                                                  factura=venta.voucher_number_full),
                                'codigo': 'ya_facturada', 'url': f'{LISTA}ver/{aceptada.pk}/'}
        assert leer(empresa, lambda: (Sale.objects.count(), BorradorFactura.objects.count())) == (1, 0)
        assert len(sri.recepciones) == 1 and AuditLog.objects.filter(action='proforma_facturada').count() == 1
        # El destino muestra el vínculo; el listado también enlaza la factura.
        html = web.get(r.json()['url']).content.decode()
        assert 'Ya facturada' in html and f'href="{VENTAS}print/a4/{venta.pk}/"' in html
        fila = fila_json(web, aceptada)
        assert fila['venta'] == {**fila['venta'], 'numero': venta.voucher_number_full,
                                 'url_factura': f'{VENTAS}print/a4/{venta.pk}/'}
        assert 'facturar' not in fila['acciones']

    def test_los_demas_rechazos_no_llevan_codigo(self, web, empresa, dueno, comprador, productos):  # noqa: F811
        """Solo «ya facturada» abre la cotización con su factura; un borrador sin enviar sigue siendo un error normal."""
        p = crear_proforma(empresa, dueno, datos_ejemplo(productos, cliente=comprador))
        r = convertir(web, p)
        assert r.status_code == 409 and set(r.json()) == {'error'}

    def test_la_pantalla_trata_aparte_solo_el_caso_ya_facturada(self):
        js = (servicios.__file__.rsplit('/', 1)[0] + '/static/proformas/js/acciones.js')
        texto = open(js, encoding='utf-8').read()
        assert "datos.codigo === 'ya_facturada' && datos.url" in texto and 'No se creó otra factura' in texto
        lista = open(js.replace('acciones.js', 'list.js'), encoding='utf-8').read()
        assert 'fp-factura-vinculada' in lista and 'p.venta.url_factura' in lista


class TestTextos:

    def test_las_pantallas_dicen_cotizacion(self, web, aceptada):  # noqa: F811
        for url, esperados in ((LISTA, ('Comprobantes emitidos', 'Cotizaciones', 'Nueva cotización',
                                        'Una cotización no tiene validez tributaria')),
                               (f'{LISTA}add/', ('Nueva cotización',)),
                               (f'{LISTA}ver/{aceptada.pk}/', (f'Cotización {aceptada.numero_completo}',))):
            html = web.get(url).content.decode()
            for texto in esperados:
                assert texto in html, (url, texto)
            assert 'Nueva proforma' not in html and '>Proformas<' not in html, url

    @pytest.mark.parametrize('url', ['/comprobantes/retenciones/', '/comprobantes/notas-debito/',
                                     '/comprobantes/liquidaciones/', '/comprobantes/guias/'])
    def test_las_listas_de_comprobantes_nombran_el_grupo_nuevo(self, web, url):  # noqa: F811
        html = web.get(url).content.decode()
        assert 'Comprobantes emitidos' in html and 'Comprobantes Electrónicos' not in html and 'Comprobantes electrónicos' not in html

    def test_la_numeracion_y_los_documentos_no_cambian(self, aceptada):   # decisiones pendientes: prefijo PRO- y PDF
        assert aceptada.numero_completo.startswith('PRO-')
