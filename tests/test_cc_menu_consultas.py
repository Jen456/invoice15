"""Consultas por petición del menú y del aviso de configuración (core/security/models.py menu_del_rol,
core/configuracion/servicios.py requisitos_de_emision). El menú se arma una vez por petición con dos consultas y
conserva el contenido y el orden de siempre (grupos y módulos por orden y nombre, sin los ocultos para la empresa)."""
import types

import pytest
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.configuracion import servicios as sv
from core.configuracion.numeracion import URL as URL_NUMERACION
from core.security.models import Module, ModuleType, menu_del_rol, urls_ocultas
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_ADMIN, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER
from tests import helpers

pytestmark = pytest.mark.django_db


def menu_anterior(group, ocultas):
    """El cálculo que hacía el menú antes (dos consultas por grupo del menú), para comparar."""
    ids = set(group.groupmodule_set.exclude(module__url__in=ocultas).values_list('module__module_type_id', flat=True))
    tipos = list(ModuleType.objects.filter(id__in=ids).order_by('orden', 'name'))

    def modulos(filtro):
        return list(Module.objects.filter(id__in=group.groupmodule_set.filter(**filtro).values('module_id'))
                    .exclude(url__in=ocultas).order_by('orden', 'name'))
    return ([t.pk for t in tipos], {t.pk: [m.pk for m in modulos({'module__module_type': t})] for t in tipos},
            [m.pk for m in modulos({'module__module_type__isnull': True})])


def tablas_del_menu(consultas):
    return [q for q in consultas if any(t in q['sql'] for t in ('security_groupmodule', 'security_moduletype',
                                                                 '"security_module"'))]


@pytest.mark.parametrize('rol', [ROLE_OWNER, ROLE_ADMIN, ROLE_SELLER, ROLE_READONLY])
def test_mismo_menu_que_antes(empresa, rol):
    group = Group.objects.get(name=rol)
    peticion = types.SimpleNamespace(company=empresa)
    ocultas = urls_ocultas(peticion)
    assert URL_NUMERACION in ocultas   # la empresa no está en el piloto de Numeración: su módulo no se muestra
    menu = menu_del_rol(peticion, group)
    tipos, por_tipo, sueltos = menu_anterior(group, ocultas)
    assert [t.pk for t in menu['tipos']] == tipos and tipos
    assert {k: [m.pk for m in v] for k, v in menu['por_tipo'].items()} == por_tipo
    assert [m.pk for m in menu['sueltos']] == sueltos


def test_el_menu_se_arma_una_vez_por_peticion(client, admin, empresa):
    helpers.iniciar_sesion(client, admin)
    client.get('/pos/product/')
    with CaptureQueriesContext(connection) as ctx:
        html = client.get('/pos/product/').content.decode()
    assert 'href="/pos/sale/admin/"' in html and 'href="/configuracion/numeracion/"' not in html
    # Antes: unas 30 (dos por cada grupo del menú). Ahora: el menú (2), el módulo activo, el permiso de la vista y el aviso
    # de configuración; ninguna crece con el número de grupos.
    assert len(tablas_del_menu(ctx.captured_queries)) <= 6


def test_aviso_de_configuracion_lee_la_secuencia_una_vez(empresa):
    helpers.configurar_facturacion(empresa)
    with company_context(empresa), CaptureQueriesContext(connection) as ctx:   # en PostgreSQL, con su seguridad por filas
        faltan = sv.requisitos_de_emision(empresa, sv.RETENCION, False)   # retención sin numeración configurada
    assert [(f['codigo'], f['paso']) for f in faltan] == [('secuencia', 'otros')]
    assert sum('pos_billingsetup' in q['sql'] for q in ctx.captured_queries) <= 2
