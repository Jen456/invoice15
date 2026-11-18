"""Guarda de la importación en PostgreSQL (paquete P7; bloque 2, Parte F regla 4): lo que solo se ve con la base de verdad.

- Un fallo real de la base dentro de la guarda (una consulta que PostgreSQL rechaza) no aborta la transacción que crea la
  compra: la guarda corre en su punto de guardado, deja pasar y lo registra. La prueba de control quita el punto de guardado
  y muestra que, sin él, la misma falla deja la compra sin crear (transacción abortada).
- El orden de los bloqueos con `destinar` (P11, simulado: bloquea el documento y crea el vínculo): una compra o un 07 que se
  incorporan a la vez esperan al documento y ven el vínculo ya confirmado; ninguno llega a crearse. En el 07 el bloqueo lo
  toma la guarda (`exigir(..., bloquear=True)`): sin él, la retención se registraría con el vínculo recién creado.
- Seguridad por filas: un vínculo de DEMOSTRACIÓN no bloquea el documento de OTRA-DEMO con el mismo id.

Las dos primeras clases usan la transacción de la prueba; la de concurrencia, transacciones reales (transaction=True, vacían
la base al terminar: por eso el archivo es test_zzz_* y crea todos sus datos)."""
import threading
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from django.db import InternalError, connection, connections, transaction

from core.contabilidad import historico
from core.contabilidad.models import VinculoHistorico
from core.importacion import compras as ic, recibidos, servicios as sv, sri_autorizacion
from core.importacion.models import DocumentoImportado
from core.pos import emision
from core.pos.models import Purchase
from core.tenancy.context import company_context
from tests import ayuda_compras as ayuda, ayudas_contables as ac, ayudas_guarda as ag, fabricas_recibidos as r, helpers
from tests.test_importacion_recibidos import ErrorDeVentas, ServicioDeVentas
from tests.test_importacion_xml_pdf import SRISimulado

pytestmark = pytest.mark.skipif(connection.vendor != 'postgresql', reason='Solo PostgreSQL: transacciones abortadas, '
                                                                        'bloqueos y seguridad por filas reales')


@pytest.fixture(autouse=True)
def entorno(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
    monkeypatch.setattr(emision, '_cliente', SRISimulado())


def preparar(nombre, ruc=r.RUC_RECEPTOR):
    empresa = helpers.crear_empresa(nombre, plan=None, ruc=ruc)
    usuario = helpers.crear_usuario(f'dueno.{nombre.lower().replace(" ", ".")}')
    ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre='PROVEEDOR FICTICIO S.A.')
    ag.inicio(empresa)
    return empresa, usuario


def crear(empresa, documento, usuario, **datos):
    with company_context(empresa):
        return ic.crear_compra_desde_documento(DocumentoImportado.objects.get(pk=documento.pk), usuario,
                                               {'cod_sustento': '06', 'parte_relacionada': 'no', **datos})


def consulta_que_falla(*args, **kwargs):
    """Una consulta que PostgreSQL rechaza de verdad (la tabla no existe): aborta la transacción en curso."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1 FROM tabla_que_no_existe_en_la_guarda')


@pytest.mark.django_db
class TestFalloReal:

    def test_la_falla_queda_en_su_punto_de_guardado_y_la_compra_se_crea(self, monkeypatch, caplog):
        empresa, usuario = preparar('DEMOSTRACION FALLO')
        documento = ag.importar(empresa, usuario, r.factura(fecha=ag.antes(), secuencial='000000801'))
        monkeypatch.setattr(historico, '_leer', consulta_que_falla)
        compra = crear(empresa, documento, usuario)   # sin confirmar: la guarda falló y deja pasar
        with company_context(empresa):
            assert Purchase.objects.filter(pk=compra.pk).exists()
            assert DocumentoImportado.objects.get(pk=documento.pk).compra_id == compra.pk
        assert any('Guarda de la importación' in m for m in caplog.messages)

    def test_control_sin_el_punto_de_guardado_la_misma_falla_aborta_la_compra(self, monkeypatch):
        empresa, usuario = preparar('DEMOSTRACION CONTROL')
        documento = ag.importar(empresa, usuario, r.factura(fecha=ag.antes(), secuencial='000000801'))
        monkeypatch.setattr(historico, '_leer', consulta_que_falla)
        monkeypatch.setattr(historico, 'transaction', SimpleNamespace(atomic=nullcontext))
        with pytest.raises(InternalError, match='current transaction is aborted'):
            crear(empresa, documento, usuario)
        with company_context(empresa):
            assert not Purchase.objects.exists()


@pytest.mark.django_db
class TestSeguridadPorFilas:

    def test_el_vinculo_de_otra_empresa_no_cuenta(self):
        demo, usuario_demo = preparar('DEMOSTRACION RLS')
        otra, usuario_otra = preparar('OTRA-DEMO RLS', ruc='0990000077001')
        documento = ag.importar(otra, usuario_otra, r.factura(fecha=ag.antes(), secuencial='000000901',
                                                               receptor_id='0990000077001'))
        with company_context(demo):
            VinculoHistorico.objects.create(documento_importado_id=documento.pk, destino='consulta',
                                            clave=ac.clave('ajeno'), decidido_por_nombre=ac.AUTOR[1])
        with company_context(otra):
            assert VinculoHistorico.all_companies.count() == 0   # la seguridad por filas no deja ver el de DEMOSTRACIÓN
            assert historico.guarda_incorporacion(otra, documento) == 'anterior_al_corte'
            # Ni pidiendo la empresa ajena: la guarda filtra por la empresa y la base por la activa.
            assert historico.guarda_incorporacion(demo, documento) is None
        assert crear(otra, documento, usuario_otra, confirmar_anterior_al_corte=True).pk


@pytest.mark.django_db(transaction=True)
class TestConcurrenciaConDestinar:
    """`destinar` (P11) bloquea el documento, crea el vínculo y confirma; la incorporación que llega a la vez espera."""

    def carrera(self, empresa, documento, incorporar):
        tomado, errores, resultado = threading.Event(), [], {}

        def destinar():
            try:
                with company_context(empresa), transaction.atomic():
                    list(DocumentoImportado.objects.select_for_update(of=('self',)).filter(pk=documento.pk)
                         .values_list('pk', flat=True))
                    VinculoHistorico.objects.create(
                        documento_importado_id=documento.pk, clave_acceso=documento.clave_acceso,
                        documento_tipo=documento.cod_doc, documento_numero=documento.numero,
                        fecha_emision=documento.fecha_emision, destino='consulta', clave=ac.clave('carrera'),
                        decidido_por_nombre=ac.AUTOR[1])
                    tomado.set()
                    time.sleep(1.5)   # la incorporación ya está esperando al documento
            except Exception as e:  # noqa: BLE001 - se informa en la aserción
                errores.append(repr(e))
            finally:
                connections.close_all()

        def otra():
            try:
                tomado.wait(10)
                try:
                    resultado['valor'] = incorporar()
                except sv.ErrorImportacion as e:
                    resultado['error'] = e.codigo
            except Exception as e:  # noqa: BLE001
                errores.append(repr(e))
            finally:
                connections.close_all()

        hilos = [threading.Thread(target=destinar), threading.Thread(target=otra)]
        inicio = time.monotonic()
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(30)
        assert not any(h.is_alive() for h in hilos), 'un hilo quedó bloqueado'
        assert errores == []
        return resultado, time.monotonic() - inicio

    def test_la_compra_espera_y_ve_el_vinculo(self):
        empresa, usuario = preparar('DEMOSTRACION CARRERA')
        documento = ag.importar(empresa, usuario, r.factura(fecha=ag.antes(), secuencial='000000801'))
        resultado, segundos = self.carrera(empresa, documento,
                                           lambda: crear(empresa, documento, usuario, confirmar_anterior_al_corte=True))
        assert resultado == {'error': 'vinculado_a_la_apertura'} and segundos >= 1.5
        with company_context(empresa):
            assert not Purchase.objects.exists() and DocumentoImportado.objects.get(pk=documento.pk).compra_id is None

    def test_el_07_espera_al_documento_y_ve_el_vinculo(self, monkeypatch):
        servicio = ServicioDeVentas()
        monkeypatch.setattr(recibidos, '_servicio_registro', lambda: (servicio, ErrorDeVentas))
        empresa, usuario = preparar('DEMOSTRACION CARRERA 07')
        documento = ag.importar(empresa, usuario, r.retencion_v2(fecha=ag.antes(), sustentos=[r.sustento(fecha=ag.antes())]))

        def registrar():
            with company_context(empresa):
                return recibidos.registrar_en_retenciones_recibidas(
                    empresa, usuario, DocumentoImportado.objects.get(pk=documento.pk), confirmar_anterior_al_corte=True)

        resultado, segundos = self.carrera(empresa, documento, registrar)
        assert resultado == {'error': 'vinculado_a_la_apertura'} and servicio.llamadas == [] and segundos >= 1.5
        with company_context(empresa):
            assert DocumentoImportado.objects.get(pk=documento.pk).estado_revision == 'pendiente'
