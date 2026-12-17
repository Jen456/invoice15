"""Cierre comercial · conciliación documental en la revisión del mes: los comprobantes electrónicos importados (producción,
del mes) que no están en los libros —recibidos sin compra ni retención registrada, facturas emitidas en otro sistema sin
venta— y las compras vinculadas cuyo total no coincide con el del comprobante. Solo lectura, por empresa."""
from datetime import timedelta
from decimal import Decimal
from itertools import count

import pytest

from core.importacion.models import DocumentoImportado
from core.pos import compras
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_SELLER
from core.tributario import revision as rv
from tests import ayuda_compras, helpers
from tests.ayudas_ventas import documento_07, peticion
from tests.test_revision import DIA, MES, codigos, leer

pytestmark = pytest.mark.django_db
_sec = count(500)


def importado(empresa, usuario, proveedor_ruc='0990000001001', **cambios):
    sec = cambios.pop('secuencial', f'{next(_sec):09d}')
    datos = dict(importado_por=usuario, origen='xml', clave_acceso=f'{DIA:%d%m%Y}01{proveedor_ruc}2001002{sec}123456781'[:49],
                 cod_doc='01', version='1.1.0', ambiente=2, estab='001', pto_emi='002', secuencial=sec, numero=f'001-002-{sec}',
                 fecha_emision=DIA, emisor_ruc=proveedor_ruc, emisor_razon_social='PROVEEDOR FICTICIO S.A.',
                 receptor_identificacion=empresa.ruc, importe_total=Decimal('115.00'), clasificacion='recibido',
                 estado_revision='aprobado', estado_verificacion='verificada_sri')
    datos.update(cambios)
    with company_context(empresa):
        return DocumentoImportado.objects.create(**datos)


def compra_registrada(empresa, usuario, proveedor):
    with company_context(empresa):
        return compras.crear_compra(empresa, usuario, ayuda_compras.datos_compra(proveedor, fecha_emision=DIA.isoformat(),
                                                                                 date_joined=DIA.isoformat()),
                                    [ayuda_compras.linea_gasto('Mantenimiento', price='100.00',
                                                               type_expense=ayuda_compras.crear_tipo_gasto(empresa, f'CC{next(_sec)}'))])


class TestConciliacion:

    def test_recibido_sin_compra_y_lo_que_no_cuenta(self, empresa, admin):
        sin_compra = importado(empresa, admin)
        importado(empresa, admin, estado_revision='descartado')                          # descartado con su motivo
        importado(empresa, admin, ambiente=1)                                             # pruebas del SRI
        importado(empresa, admin, fecha_emision=MES - timedelta(days=3))              # otro mes
        importado(empresa, admin, estado_verificacion='no_autorizada_sri')                # rechazado por el SRI
        importado(empresa, admin, clasificacion='ajeno')
        resultado = leer(empresa, lambda: rv.revisar(MES, empresa))
        [obs] = [o for o in resultado['observaciones'] if o['categoria'] == 'conciliacion']
        assert obs['codigo'] == 'recibido_sin_compra' and obs['nivel'] == 'revisar' and obs['importe'] == '115.00'
        assert obs['documento'] == {'tipo': 'importado', 'id': sin_compra.pk, 'numero': sin_compra.numero,
                                    'url': f'/importacion/documentos/{sin_compra.pk}/'}
        assert 'no cuenta en el libro de compras, el ATS ni el 104' in obs['causa']
        assert resultado['por_categoria']['conciliacion'] == {'nombre': 'Comprobantes importados fuera de los libros',
                                                              'revisar': 1, 'informativo': 0}

    def test_compra_registrada_sin_vincular_e_importe_distinto(self, empresa, admin):
        proveedor = ayuda_compras.crear_proveedor(empresa)
        compra = compra_registrada(empresa, admin, proveedor)
        importado(empresa, admin, proveedor_ruc=proveedor.ruc, secuencial=compra.secuencial, estab=compra.estab,
                  pto_emi=compra.pto_emi)                                                 # misma compra, sin vínculo
        otra = compra_registrada(empresa, admin, proveedor)
        importado(empresa, admin, proveedor_ruc=proveedor.ruc, compra=otra, estado_revision='vinculado',
                  importe_total=Decimal(str(otra.total)) + Decimal('5.00'))               # vinculada, total distinto
        tercera = compra_registrada(empresa, admin, proveedor)
        importado(empresa, admin, proveedor_ruc=proveedor.ruc, compra=tercera, estado_revision='vinculado',
                  importe_total=Decimal(str(tercera.total)))                              # cuadra: nada que avisar
        resultado = leer(empresa, lambda: rv.revisar(MES, empresa))
        assert codigos(resultado, 'conciliacion') == ['importe_distinto', 'recibido_sin_vincular']
        niveles = {o['codigo']: o['nivel'] for o in resultado['observaciones'] if o['categoria'] == 'conciliacion'}
        assert niveles == {'importe_distinto': 'revisar', 'recibido_sin_vincular': 'informativo'}

    def test_retencion_y_factura_emitida_fuera_de_los_libros(self, empresa, admin):
        documento_07(empresa, admin, fecha=DIA)
        importado(empresa, admin, proveedor_ruc=empresa.ruc, clasificacion='emitido')
        resultado = leer(empresa, lambda: rv.revisar(MES, empresa))
        assert codigos(resultado, 'conciliacion') == ['emitido_sin_venta', 'retencion_sin_registrar']

    def test_pendiente_de_revision_es_informativo(self, empresa, admin):
        importado(empresa, admin, estado_revision='pendiente')     # ya cuenta en la bandeja de Importación: no se suma dos veces
        resultado = leer(empresa, lambda: rv.revisar(MES, empresa))
        [obs] = [o for o in resultado['observaciones'] if o['categoria'] == 'conciliacion']
        assert obs['nivel'] == 'informativo' and obs['causa'].endswith('Sigue pendiente de revisión en Importación.')
        assert resultado['por_categoria']['conciliacion']['revisar'] == 0

    def test_solo_quien_ve_los_importados_y_con_su_plan(self, empresa, admin):
        importado(empresa, admin)
        sin_permiso = helpers.crear_usuario('rev.sin.importados', empresa, helpers.crear_grupo('Solo revisión CC', ['view_revision']))
        assert codigos(leer(empresa, lambda: rv.revisar(MES, empresa, peticion(sin_permiso, empresa))), 'conciliacion') == []
        assert codigos(leer(empresa, lambda: rv.revisar(MES, empresa, peticion(admin, empresa))), 'conciliacion') == [
            'recibido_sin_compra']
        plan_1000 = helpers.crear_empresa('PLAN 1000 CONC', plan='plan-1000')
        importado(plan_1000, admin)
        assert codigos(leer(plan_1000, lambda: rv.revisar(MES, plan_1000)), 'conciliacion') == []

    def test_cada_empresa_ve_lo_suyo(self, empresa, empresa_b, admin):
        importado(empresa_b, admin)
        assert codigos(leer(empresa, lambda: rv.revisar(MES, empresa)), 'conciliacion') == []
        assert codigos(leer(empresa_b, lambda: rv.revisar(MES, empresa_b)), 'conciliacion') == ['recibido_sin_compra']

    def test_api_y_permiso(self, client, empresa, admin):
        importado(empresa, admin)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        datos = client.get(f'/tributario/api/revision/?mes={MES:%Y-%m}').json()
        assert datos['por_categoria']['conciliacion']['revisar'] == 1
        vendedor = helpers.crear_usuario('vendedor.conc', empresa, ROLE_SELLER)
        helpers.iniciar_sesion(client, vendedor, empresa=empresa)
        assert client.get(f'/tributario/api/revision/?mes={MES:%Y-%m}').status_code == 302

    def test_consultas_fijas(self, empresa, admin, django_assert_max_num_queries):
        proveedor = ayuda_compras.crear_proveedor(empresa)
        for _ in range(3):
            importado(empresa, admin)
            importado(empresa, admin, proveedor_ruc=proveedor.ruc, compra=compra_registrada(empresa, admin, proveedor),
                      estado_revision='vinculado', importe_total=Decimal('1.00'))
        with company_context(empresa), django_assert_max_num_queries(3):
            assert len(rv.conciliacion(MES)) == 6
