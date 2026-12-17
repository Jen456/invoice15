"""Contratos comunes de la fase contable (commit B0 del integrador), antes de Proformas, Compras y Ventas: señal
comprobante_autorizado (un receptor que falla no cambia el estado, ni al emitir ni en la tarea periódica, y se vuelve a
llamar al reenviar), menú generalizado por app, consultas de retenciones, dataclasses del 07 recibido, roles, borrado
de una venta a crédito y mensajes de Django escapados dentro de JavaScript."""
import dataclasses
import importlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.contrib.messages.storage.cookie import CookieStorage
from django.core import mail
from django.core.management import call_command
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import ProtectedError
from django.dispatch import Signal
from django.utils import timezone
from django.utils.html import escape

from core.comprobantes import retenciones as sv
from core.comprobantes.models import CodigoRetencion, Retencion
from core.configuracion import servicios as cfg
from core.importacion import recibidos
from core.pos import choices
from core.pos.models import (Client, CreditNote, CtasCollect, PaymentsCtaCollect, Product, Provider, Purchase, Sale,
                             SaleDetail, VoucherErrors)
from core.pos.senales_comprobantes import anulado_en_sri, comprobante_autorizado
from core.security import menu
from core.security.models import Dashboard, GroupModule, Module, ModuleType
from core.suscripciones.models import QuotaReservation
from core.tenancy import roles
from core.tenancy.context import company_context, current_company_id
from core.tenancy.models import ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER
from core.user.models import User
from tests.test_emision_sri import (VENTAS, accion, comprador, dueno, empresa, leer, p12, producto, refrescar,  # noqa: F401
                                    sri, vender, venta_de, web)

pytestmark = pytest.mark.django_db
ROLES = (ROLE_OWNER, ROLE_ADMIN, ROLE_ACCOUNTANT, ROLE_SELLER, ROLE_READONLY, ROLE_CLIENT)


@pytest.fixture
def receptores():
    """Conecta receptores de prueba a comprobante_autorizado y los desconecta al terminar."""
    conectados = []

    def conectar(funcion, sender):
        uid = f'prueba_b0_{len(conectados)}'
        comprobante_autorizado.connect(funcion, sender=sender, weak=False, dispatch_uid=uid)
        conectados.append((sender, uid))

    yield conectar
    for sender, uid in conectados:
        comprobante_autorizado.disconnect(sender=sender, dispatch_uid=uid)


def errores_de(empresa, comprobante):
    return leer(empresa, lambda: list(VoucherErrors.objects.filter(reference=comprobante.voucher_number_full)
                                      .order_by('id').values_list('stage', 'errors')))


# ---------------------------------------------------------------- señal comprobante_autorizado

class TestSenalAutorizado:

    def test_las_senales_son_las_del_contrato(self):
        assert isinstance(comprobante_autorizado, Signal) and isinstance(anulado_en_sri, Signal)
        recibido = []
        anulado_en_sri.connect(lambda sender, **kw: recibido.append((sender, sorted(kw))), weak=False, dispatch_uid='prueba_b0_anulado')
        try:
            anulado_en_sri.send(sender=Sale, instance=None, usuario=None, fecha=date(2026, 10, 28))
        finally:
            anulado_en_sri.disconnect(dispatch_uid='prueba_b0_anulado')
        assert recibido == [(Sale, ['fecha', 'instance', 'signal', 'usuario'])]

    def test_receptor_que_falla_no_cambia_el_estado_y_se_llama_otra_vez_al_reenviar(self, web, empresa, comprador, producto,
                                                                                    sri, receptores):
        llamadas = []

        def falla(sender, comprobante, **kwargs):
            llamadas.append((sender, comprobante.pk, comprobante.status))
            raise RuntimeError('ajuste de prueba')

        receptores(falla, Sale)
        receptores(lambda sender, comprobante, **kw: llamadas.append('nota'), CreditNote)   # otro sender: no se llama
        sri.respuestas_autorizacion = ['AUTORIZADO']
        r = vender(web, comprador, producto)
        venta = venta_de(empresa, 271)
        assert r['resp'] is True and r['estado'] == 'authorized' and r['print_url']
        assert venta.status == 'authorized' and venta.pdf_authorized
        assert llamadas == [(Sale, venta.pk, 'authorized')]
        pendiente = ('xml_authorized', {'stage': 'xml_authorized',
                                        'error': 'Autorizada, pero un ajuste posterior quedó pendiente (RuntimeError).'})
        assert errores_de(empresa, venta) == [pendiente]
        # Reenviar una factura ya autorizada vuelve a emitir la señal: los receptores tienen que ser idempotentes.
        recepciones = len(sri.recepciones)
        r = accion(web, 'generate_invoice', venta)
        refrescar(venta)
        assert r['resp'] is True and 'Ya estaba autorizada' in r['mensaje'] and venta.status == 'authorized'
        assert llamadas == [(Sale, venta.pk, 'authorized')] * 2 and len(sri.recepciones) == recepciones
        assert errores_de(empresa, venta) == [pendiente] * 2

    def test_por_la_tarea_periodica_con_receptor_que_falla(self, web, empresa, comprador, producto, sri, receptores, capsys):
        # El camino habitual de O1 y O2: el SRI tarda, la venta queda «En proceso» y la autoriza consultar_sri.
        leer(empresa, lambda: Client.objects.filter(pk=comprador.pk).update(send_email_invoice=True))
        User.objects.filter(pk=comprador.user_id).update(email='comprador@example.com')
        llamadas = []

        def falla(sender, comprobante, **kwargs):
            # consultar_sri recorre todas las empresas: el receptor corre en la del comprobante (con su RLS en PostgreSQL).
            llamadas.append((comprobante.status, current_company_id(), Sale.objects.filter(pk=comprobante.pk).exists()))
            raise ValueError('ajuste de prueba')

        receptores(falla, Sale)
        r = vender(web, comprador, producto)
        venta = venta_de(empresa, 271)
        assert r['resp'] is True and venta.status == 'in_process' and llamadas == []
        assert QuotaReservation.objects.get(voucher_id=venta.pk).status == 'reservada'
        sri.respuestas_autorizacion = ['AUTORIZADO']
        call_command('consultar_sri')
        assert 'consultados 1, autorizados 1, en proceso 0, con error 0' in capsys.readouterr().out
        venta = venta_de(empresa, 271)
        assert llamadas == [('authorized', empresa.pk, True)]
        assert venta.status == 'authorized_and_sent_by_email' and venta.pdf_authorized and len(mail.outbox) == 1
        assert errores_de(empresa, venta) == [('xml_authorized', {
            'stage': 'xml_authorized', 'error': 'Autorizada, pero un ajuste posterior quedó pendiente (ValueError).'})]
        assert QuotaReservation.objects.get(voucher_id=venta.pk).status == 'consumida'      # el cupo se cuenta igual
        # Ya enviada por correo, la pasada siguiente no la consulta: el ajuste pendiente lo retoma la orden de cada rama.
        call_command('consultar_sri')
        assert 'consultados 0' in capsys.readouterr().out and len(llamadas) == 1

    def test_despues_del_ride_y_de_la_factura_y_antes_del_correo(self, web, empresa, comprador, producto, sri, receptores):
        leer(empresa, lambda: Client.objects.filter(pk=comprador.pk).update(send_email_invoice=True))
        User.objects.filter(pk=comprador.user_id).update(email='comprador@example.com')
        vistos = []

        def anota(sender, comprobante, **kwargs):
            factura = Sale.all_companies.get(pk=comprobante.sale_id).status if sender is CreditNote else None
            vistos.append((sender.__name__, comprobante.status, bool(comprobante.pdf_authorized), len(mail.outbox), factura))

        receptores(anota, Sale)
        receptores(anota, CreditNote)
        sri.respuestas_autorizacion = ['AUTORIZADO']
        vender(web, comprador, producto)
        factura = venta_de(empresa, 271)
        assert factura.status == 'authorized_and_sent_by_email'
        sri.respuestas_autorizacion = ['AUTORIZADO']
        assert accion(web, 'create_credit_note', factura)['resp'] is True
        # RIDE ya generado, factura ya «Anulado» por la nota total y correo aún sin enviar
        assert vistos == [('Sale', 'authorized', True, 0, None), ('CreditNote', 'authorized', True, 1, 'canceled')]
        assert len(mail.outbox) == 2 and errores_de(empresa, factura) == []


# ---------------------------------------------------------------- menú generalizado

def estado_menu():
    """Grupos del menú, módulos (con sus permisos) y módulos y permisos de cada rol, para comparar."""
    tipos = sorted(ModuleType.objects.values_list('name', 'icon', 'orden'))
    modulos = {m.url: (m.name, m.icon, m.description, m.orden, m.module_type.name if m.module_type_id else None,
                       sorted(m.permissions.values_list('content_type__app_label', 'codename')))
               for m in Module.objects.select_related('module_type')}
    grupos = {g.name: (sorted(g.groupmodule_set.values_list('module__url', flat=True)),
                       sorted(g.permissions.values_list('codename', flat=True)))
              for g in Group.objects.filter(name__in=ROLES)}
    return tipos, modulos, grupos


def organizar_y_sincronizar():
    menu.organizar_menu(ModuleType, Module, Permission)
    roles.sync_roles(Group, Module, GroupModule)


class TestMenu:

    def test_cada_modulo_nuevo_declara_su_app_sin_entradas_nuevas(self):
        assert [m[:2] for m in menu.MODULOS_NUEVOS] == [
            ('importacion', '/importacion/recibidos/'), ('importacion', '/importacion/nueva/'), ('importacion', '/importacion/lotes/'),
            ('importacion', '/importacion/claves/'),   # importación masiva por claves o reporte del SRI (importacion 0007)
            ('importacion', '/importacion/pendientes/'), ('importacion', '/importacion/reglas/'),
            ('proformas', '/proformas/'),   # Proformas (Etapa 1) declara su módulo
            ('comprobantes', '/comprobantes/retenciones-recibidas/'),   # Etapa 2 (O2)
            ('configuracion', '/configuracion/puntos/'),   # Locales y puntos de emisión por usuario
            ('adjuntos', '/adjuntos/'),
            ('adjuntos', '/adjuntos/capturas/'),
            ('tributario', '/tributario/libros/'), ('tributario', '/tributario/revision/'),
            ('tributario', '/tributario/empresas/'), ('tributario', '/tributario/ats/'),
            ('tributario', '/tributario/formularios/'), ('contabilidad', '/contabilidad/kardex/'),
           ('contabilidad', '/contabilidad/inventario/'),
           ('configuracion', '/configuracion/diseno-factura/'),   # diseño de factura (piloto, configuracion 0005)
           ('configuracion', '/configuracion/numeracion/')]   # numeración en una pantalla (piloto, configuracion 0007)
        # Los módulos del recorrido contable no van aquí: van en MODULOS_DEL_RECORRIDO, que organizar_menu solo crea con
        # `recorrido=True` (start_installation y contabilidad 0018). Lista exacta en tests/test_andamiaje_recorrido.py.
        assert [m[:2] for m in menu.MODULOS_DEL_RECORRIDO] == [
            ('contabilidad', '/contabilidad/inicio/'), ('contabilidad', '/contabilidad/cuentas/'),
            ('contabilidad', '/contabilidad/apertura/'), ('contabilidad', '/contabilidad/diario/'),
            ('contabilidad', '/contabilidad/mayor/'), ('contabilidad', '/contabilidad/balance/')]
        declarados = {url for _, _, _, modulos in menu.ESTRUCTURA for url, _, _ in modulos}
        assert {m[1] for m in menu.MODULOS_NUEVOS + menu.MODULOS_DEL_RECORRIDO} <= declarados   # sin nombre, KeyError

    def test_importacion_queda_igual_y_se_recrea_igual(self):
        antes = estado_menu()
        assert set(antes[1]['/importacion/nueva/'][5]) == {('importacion', 'view_documentoimportado'),
                                                           ('importacion', 'add_documentoimportado')}
        organizar_y_sincronizar()
        assert estado_menu() == antes
        Module.objects.filter(url__startswith='/importacion/').delete()   # como una base anterior a la importación
        organizar_y_sincronizar()
        assert estado_menu() == antes

    def test_no_crea_modulos_de_apps_sin_permisos(self, monkeypatch):
        antes = estado_menu()
        monkeypatch.setattr(menu, 'MODULOS_NUEVOS', menu.MODULOS_NUEVOS + (
            ('app_sin_migrar', '/app-sin-migrar/', 'fas fa-file-contract', 'App aún sin migrar', ('view_proforma', 'add_proforma')),
            ('pos', '/pos/inexistente/', 'fas fa-ban', 'Permisos que no existen', ('view_inexistente',)),
        ))
        organizar_y_sincronizar()
        assert not Module.objects.filter(url__in=['/app-sin-migrar/', '/pos/inexistente/']).exists()
        assert estado_menu() == antes

    def test_migraciones_de_importacion_siguen_funcionando(self):
        antes = estado_menu()
        estados = MigrationExecutor(connection).loader
        for nombre in ('0003_menu_y_modulos', '0004_menu_con_guias'):
            migracion = importlib.import_module(f'core.importacion.migrations.{nombre}')
            migracion.forwards(estados.project_state(('importacion', nombre)).apps, None)   # modelos históricos
        assert estado_menu() == antes


# ---------------------------------------------------------------- roles

class TestRoles:

    def test_entradas_de_proformas_y_retenciones_recibidas(self):
        assert '/proformas/' in roles.SELLER_URLS and '/proformas/' in roles.ACCOUNTANT_URLS
        assert '/comprobantes/retenciones-recibidas/' in roles.ACCOUNTANT_URLS
        assert '/comprobantes/retenciones-recibidas/' not in roles.SELLER_URLS
        assert {'add_proforma', 'change_proforma'} <= roles.SELLER_WRITE and 'delete_proforma' not in roles.SELLER_WRITE

    def test_sin_esos_modulos_sync_roles_no_cambia_nada(self):
        antes = estado_menu()
        roles.sync_roles(Group, Module, GroupModule)
        assert estado_menu() == antes
        # Proformas (Etapa 1) y Retenciones recibidas (Etapa 2: comprobantes 0023 y start_installation) ya existen.
        assert set(Module.objects.filter(url__in=['/proformas/', '/comprobantes/retenciones-recibidas/'])
                   .values_list('url', flat=True)) == {'/proformas/', '/comprobantes/retenciones-recibidas/'}

    def test_con_el_modulo_vendedor_escribe_y_contador_solo_lee(self):
        # Módulo simulado (la app de Proformas aún no existe): el reparto por rol ya queda listo.
        tipo = ContentType.objects.create(app_label='proformas_prueba', model='proforma')
        permisos = [Permission.objects.create(content_type=tipo, codename=f'{a}_proforma', name=f'Can {a} proforma')
                    for a in ('view', 'add', 'change', 'delete')]
        Module.objects.create(url='/proformas/', name='Proformas', icon='fas fa-file-contract').permissions.set(permisos)
        roles.sync_roles(Group, Module, GroupModule)

        def codigos(rol):
            return set(Group.objects.get(name=rol).permissions.filter(content_type=tipo).values_list('codename', flat=True))

        assert codigos(ROLE_SELLER) == {'view_proforma', 'add_proforma', 'change_proforma'}
        assert codigos(ROLE_ACCOUNTANT) == codigos(ROLE_READONLY) == {'view_proforma'}
        assert codigos(ROLE_OWNER) == {'view_proforma', 'add_proforma', 'change_proforma', 'delete_proforma'}
        assert codigos(ROLE_CLIENT) == set()


# ---------------------------------------------------------------- retenciones

DATOS_RETENCION = {'num_doc_sustento': '001-001-000000123', 'aut_doc_sustento': '1' * 49, 'base_0': '0',
                   'base_iva': '100.00', 'tarifa_iva': '15.00', 'cod_sustento': '01', 'forma_pago': '20'}


class TestRetenciones:
    HOY = date(2026, 10, 28)

    def test_retenciones_autorizadas_solo_las_autorizadas(self, empresa, dueno):
        with company_context(empresa):
            cfg.configurar_otro_documento(empresa, '07', 'otro_sistema', '001-002-000000040', True)
            proveedor = Provider.objects.create(name='PROVEEDOR B0 S.A.', ruc='0990000001001', mobile='0990000000',
                                                email='compras@proveedor.example', address='Av. Quito 100')
            compra = Purchase.objects.create(number='123', provider=proveedor, subtotal=Decimal('100.00'))
            otra = Purchase.objects.create(number='124', provider=proveedor, subtotal=Decimal('100.00'))
            codigo = sv.codigo_retencion_vigente('1', '312', self.HOY)
            datos = dict(DATOS_RETENCION, fecha_doc_sustento=timezone.localdate() - timedelta(days=1))

            def retencion(sobre, estado):
                with transaction.atomic():
                    ret = sv.crear(empresa, dueno, sobre, datos, [(codigo.pk, None, None)],
                                   huella_revisada=sv.SIN_REVISION)
                Retencion.objects.filter(pk=ret.pk).update(status=estado)
                return ret

            retencion(compra, 'returned')
            autorizada = retencion(compra, 'authorized')
            retencion(otra, 'authorized')
            assert list(sv.retenciones_autorizadas(compra)) == [autorizada]
            Retencion.objects.filter(pk=autorizada.pk).update(status='authorized_and_sent_by_email')
            assert list(sv.retenciones_autorizadas(compra)) == [autorizada]
            for estado in ('in_process', 'without_authorizing', 'canceled', 'not_authorized'):
                Retencion.objects.filter(pk=autorizada.pk).update(status=estado)
                assert not sv.retenciones_autorizadas(compra).exists(), estado

    def test_codigo_retencion_vigente(self):
        fila = sv.codigo_retencion_vigente('1', '312', self.HOY)
        assert (fila.impuesto, fila.codigo, fila.activo) == ('1', '312', True)
        assert sv.codigo_retencion_vigente('2', '312', self.HOY) is None            # la pareja, no solo el código
        assert sv.codigo_retencion_vigente('1', '99999', self.HOY, incluir_inactivos=True) is None
        CodigoRetencion.objects.filter(pk=fila.pk).update(activo=False)
        assert sv.codigo_retencion_vigente('1', '312', self.HOY) is None
        assert sv.codigo_retencion_vigente('1', '312', self.HOY, incluir_inactivos=True).pk == fila.pk

    def test_vigencias_del_310(self):
        corte_antes, corte_despues = date(2026, 7, 31), date(2026, 8, 1)
        antes = sv.codigo_retencion_vigente('1', '310', corte_antes)
        despues = sv.codigo_retencion_vigente('1', '310', corte_despues)
        assert (antes.vigente_hasta, antes.porcentaje_editable) == (corte_antes, False)
        assert (despues.vigente_desde, despues.porcentaje_editable) == (corte_despues, True)
        for fecha, fila in ((corte_antes, antes), (corte_despues, despues)):
            assert [c.pk for c in sv.codigos_retencion_vigentes(fecha) if c.codigo == '310'] == [fila.pk]
        CodigoRetencion.objects.filter(pk=antes.pk).update(activo=False)
        assert sv.codigo_retencion_vigente('1', '310', corte_antes) is None
        assert sv.codigo_retencion_vigente('1', '310', corte_antes, incluir_inactivos=True).pk == antes.pk
        assert sv.codigo_retencion_vigente('1', '310', corte_despues, incluir_inactivos=True).pk == despues.pk
        assert antes.pk not in [c.pk for c in sv.codigos_retencion_vigentes(corte_despues, incluir_inactivos=True)]

    def test_codigos_retencion_vigentes(self):
        catalogo = [c for c in CodigoRetencion.objects.all()
                    if (c.vigente_desde is None or c.vigente_desde <= self.HOY)
                    and (c.vigente_hasta is None or c.vigente_hasta >= self.HOY)]
        CodigoRetencion.objects.filter(pk=catalogo[0].pk).update(activo=False)
        activos = list(sv.codigos_retencion_vigentes(self.HOY))
        todos = list(sv.codigos_retencion_vigentes(self.HOY, incluir_inactivos=True))
        assert [c.pk for c in todos] == [c.pk for c in catalogo]                      # orden del catálogo
        assert [c.pk for c in activos] == [c.pk for c in catalogo[1:] if c.activo]
        assert len({(c.impuesto, c.codigo) for c in todos}) == len(todos)               # una fila por pareja


# ---------------------------------------------------------------- 07 recibido: dataclasses y firmas

class TestRecibidos:

    def test_dataclasses_del_contrato(self):
        linea = recibidos.RetencionLineaLeida('1', '312', Decimal('100.00'), Decimal('2.00'), Decimal('2.00'))
        sustento = recibidos.SustentoLeido('01', '001002000000271', date(2026, 10, 1), '1' * 49, '01', (linea,))
        leida = recibidos.RetencionLeida(
            documento_id=1, clave_acceso='1' * 49, ambiente=2, numero='001-001-000000010', fecha_emision=date(2026, 10, 2),
            periodo_fiscal='10/2026', agente_ruc='0990000001001', agente_razon_social='CLIENTE S.A.', version='2.0.0',
            total_retenido=Decimal('2.00'), verificado_sri=True, estado_verificacion='verificada_sri', sustentos=(sustento,))
        assert sustento.numero_con_guiones == '001-002-000000271'
        assert recibidos.SustentoLeido('01', '123', None, '', '', ()).numero_con_guiones == '123'
        assert [f.name for f in dataclasses.fields(recibidos.RetencionLeida)] == [
            'documento_id', 'clave_acceso', 'ambiente', 'numero', 'fecha_emision', 'periodo_fiscal', 'agente_ruc',
            'agente_razon_social', 'version', 'total_retenido', 'verificado_sri', 'estado_verificacion', 'sustentos']
        assert leida.ambiente == 2 and leida.verificado_sri is True
        with pytest.raises(dataclasses.FrozenInstanceError):
            leida.ambiente = 1

    @pytest.mark.parametrize('funcion, parametros', [
        ('retencion_recibida_de', ['documento']), ('marcar_incorporado', ['documento', 'usuario', 'descripcion']),
        ('desmarcar_incorporado', ['documento', 'usuario', 'motivo']),
    ])
    def test_firmas_que_implementa_compras(self, funcion, parametros):
        """Compras (O1) implementa los cuerpos (tests/test_importacion_recibidos.py); las firmas de B0 no cambian."""
        import inspect
        assert list(inspect.signature(getattr(recibidos, funcion)).parameters) == parametros


# ---------------------------------------------------------------- medios de pago

def test_medios_de_pago_y_su_forma_de_pago_del_sri():
    medios = dict(choices.MEDIOS_DE_PAGO)
    assert list(medios) == ['efectivo', 'transferencia', 'deposito', 'cheque', 'tarjeta_debito', 'tarjeta_credito',
                            'compensacion', 'otro']
    assert all(len(m) <= 15 for m in medios)                                  # CharField(max_length=15) de O1 y O2
    assert set(choices.FORMA_PAGO_SRI_DE_MEDIO) == set(medios) - {'otro'}
    assert set(choices.FORMA_PAGO_SRI_DE_MEDIO.values()) <= set(dict(choices.PAYMENT_METHOD))


# ---------------------------------------------------------------- borrar una venta a crédito

class TestBorrarVenta:

    @pytest.fixture
    def venta(self, web, empresa, comprador, producto, sri):
        sri.respuestas_recepcion = [('DEVUELTA', [('35', 'ARCHIVO NO CUMPLE ESTRUCTURA XML')])]   # devuelta: se puede borrar
        # Plazo relativo a hoy: la venta se fecha hoy y el plazo no puede ser anterior (con '2026-11-30' fijo la venta
        # se rechazaba desde el 01/12/2026 con «La fecha de plazo del crédito no puede ser anterior…»).
        plazo = (timezone.localdate() + timedelta(days=30)).isoformat()
        vender(web, comprador, producto, cantidad=3, payment_type='credito', end_credit=plazo)
        venta = venta_de(empresa, 271)
        assert venta.status == 'returned' and self.stock(empresa, producto) == 97
        assert leer(empresa, lambda: CtasCollect.objects.filter(sale=venta).count()) == 1
        return venta

    def stock(self, empresa, producto):
        return leer(empresa, lambda: Product.objects.get(pk=producto.pk).stock)

    def test_a_credito_sin_abonos_se_elimina_y_devuelve_el_stock(self, web, empresa, producto, venta):
        assert web.post(f'{VENTAS}delete/{venta.pk}/').json() == {}
        assert self.stock(empresa, producto) == 100
        with company_context(empresa):
            assert not Sale.objects.filter(pk=venta.pk).exists() and not CtasCollect.objects.exists()
            assert not SaleDetail.objects.exists()

    def test_con_abonos_se_rechaza_sin_tocar_nada(self, web, empresa, producto, venta):
        with company_context(empresa):
            cuenta = CtasCollect.objects.get(sale=venta)
            PaymentsCtaCollect.objects.create(ctas_collect=cuenta, valor=Decimal('5.00'), description='Abono de prueba')
        r = web.post(f'{VENTAS}delete/{venta.pk}/').json()
        assert 'cobros registrados en «Cuentas por cobrar»' in r['error']
        assert self.stock(empresa, producto) == 97
        with company_context(empresa):
            assert Sale.objects.filter(pk=venta.pk).exists() and SaleDetail.objects.filter(sale=venta).count() == 1
            assert CtasCollect.objects.filter(sale=venta).count() == 1 and PaymentsCtaCollect.objects.count() == 1

    def test_borrar_la_venta_es_todo_o_nada(self, empresa, producto, venta):
        with company_context(empresa):
            with pytest.raises(ProtectedError):
                Sale.objects.get(pk=venta.pk).delete()                       # la cuenta por cobrar la protege
            assert SaleDetail.objects.filter(sale=venta).count() == 1
        assert self.stock(empresa, producto) == 97          # antes quedaban el stock devuelto y los detalles borrados


# ---------------------------------------------------------------- mensajes de Django: nivel, escape y presentación única

class TestMensajesEnPantalla:
    TEXTO = 'Línea con \'comillas\' y "dobles" </script><script>alert(1)</script> & \\ barra\nsegunda línea'

    # hzt_dashboard.html reemplaza section_content (con su propio include): /pos/product/ prueba el de hzt_body.html
    @pytest.mark.parametrize('layout, plantilla, ruta', [(1, 'vtc_body.html', '/dashboard/'), (2, 'hzt_body.html', '/dashboard/'),
                                                         (1, 'vtc_body.html', '/pos/product/'),
                                                         (2, 'hzt_body.html', '/pos/product/')])
    def test_mensaje_escapado_en_html_sin_ejecutar_javascript(self, web, layout, plantilla, ruta):
        Dashboard.objects.update(layout=layout)
        web.cookies['messages'] = CookieStorage(None)._encode([Message(constants.ERROR, self.TEXTO)])
        respuesta = web.get(ruta)
        html = respuesta.content.decode()
        nombres = [t.name for t in respuesta.templates]
        assert respuesta.status_code == 200 and plantilla in nombres
        assert ruta == '/dashboard/' or not {'hzt_dashboard.html', 'vtc_dashboard.html'} & set(nombres)
        assert html.count(str(escape(self.TEXTO))) == 1
        assert 'alert(1)</script>' not in html
        assert 'alert-danger' in html and 'No se pudo completar' in html

    @pytest.mark.parametrize('nivel, clase, titulo', [
        (constants.SUCCESS, 'alert-success', 'Operación completada'),
        (constants.WARNING, 'alert-warning', 'Revisa este aviso'),
        (constants.INFO, 'alert-info', 'Información'),
    ])
    def test_nivel_del_mensaje_no_se_presenta_como_error(self, web, nivel, clase, titulo):
        texto = 'Resultado ficticio de la operación'
        web.cookies['messages'] = CookieStorage(None)._encode([Message(nivel, texto)])
        html = web.get('/dashboard/').content.decode()
        assert html.count(texto) == 1
        assert clase in html and titulo in html
        assert 'No se pudo completar' not in html
