"""Cierre comercial, paquete comprobantes: la retención sobre una compra sugiere los códigos de la última retención autorizada
al mismo proveedor (solo valores iniciales: el cálculo y la huella no cambian). Datos ficticios y SRI simulado."""
from decimal import Decimal

import pytest

from core.comprobantes import retenciones as sv
from core.pos.models import Purchase
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import helpers
from tests.test_retenciones import (LISTA, codigos, compra, emitir, empresa, formulario, leer, numeracion, p12,  # noqa: F401
                                    sri, web)

pytestmark = pytest.mark.django_db


@pytest.fixture
def otra_compra(empresa, compra):  # noqa: F811
    with company_context(empresa):
        return Purchase.objects.create(number='124', provider=compra.provider, subtotal=Decimal('50.00'))


class TestCodigosSugeridos:

    def test_sin_retencion_anterior_no_sugiere(self, web, compra, otra_compra, codigos):  # noqa: F811
        assert web.get(f'{LISTA}nueva/{otra_compra.pk}/').context['lineas'].initial == []

    def test_sugiere_los_de_la_ultima_autorizada_del_proveedor(self, web, empresa, compra, otra_compra, codigos,  # noqa: F811
                                                               numeracion, sri):
        sri.respuestas_autorizacion = ['AUTORIZADO']
        emitir(web, f'{LISTA}nueva/{compra.pk}/', formulario([(codigos['bienes'], '', ''), (codigos['iva30'], '', '')]))
        respuesta = web.get(f'{LISTA}nueva/{otra_compra.pk}/')
        sugeridas = [l['codigo'] for l in respuesta.context['lineas'].initial]
        con_iva = Decimal(str(respuesta.context['form'].initial.get('valor_iva') or 0)) > 0
        assert sugeridas == [codigos['bienes'].pk] + ([codigos['iva30'].pk] if con_iva else [])
        assert 'Códigos sugeridos de la retención 001-002-000000041' in respuesta.content.decode()
        with company_context(empresa):
            assert sv.codigos_de_la_ultima(otra_compra, {'valor_iva': '7.50'})[0] == [{'codigo': codigos['bienes'].pk},
                                                                                       {'codigo': codigos['iva30'].pk}]
            assert sv.codigos_de_la_ultima(otra_compra, {'valor_iva': '0'})[0] == [{'codigo': codigos['bienes'].pk}]
        # Otra empresa no ve las retenciones de esta (gestor de la empresa activa).
        otra = helpers.crear_empresa('AJENA PRECARGA', plan='ilimitado')
        helpers.crear_usuario('dueno.ajena.precarga', otra, ROLE_OWNER)
        with company_context(otra):
            assert sv.codigos_de_la_ultima(otra_compra, {'valor_iva': '7.50'}) == ([], None)


class TestFiltroRetenciones:

    def test_busca_el_sustento_como_lo_muestra_el_listado(self, web, compra, codigos, numeracion, sri):  # noqa: F811
        """La retención guarda el sustento sin guiones y el listado lo muestra con ellos: las dos formas la encuentran."""
        sri.respuestas_autorizacion = ['AUTORIZADO']
        emitir(web, f'{LISTA}nueva/{compra.pk}/', formulario([(codigos['bienes'], '', '')]))

        def numeros(q):
            return [r.num_doc_sustento_formato for r in web.get(LISTA, {'q': q}).context['retenciones']]

        assert numeros('001-001-000000123') == numeros('001001000000123') == ['001-001-000000123']
        assert numeros('001-001-000000999') == [] and numeros('---') == []   # solo guiones no se vuelve «todo»
