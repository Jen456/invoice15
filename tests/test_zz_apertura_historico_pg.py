"""Documentos anteriores al corte en PostgreSQL con transacciones reales (paquete P11; bloque 2, Parte F reglas 2 y 3):
`destinar` bloquea el documento importado (paso 0), después la apertura confirmada y el auxiliar, así que

- la misma clave dos veces a la vez: un solo vínculo y un solo juego de eventos (el segundo es `repetido`);
- dos claves para el mismo documento a la vez: un vínculo; el otro envío recibe 409 `ya_destinado`;
- dos documentos para el mismo documento de la cartera a la vez: uno lo completa; el otro ve lo escrito y recibe 409
  `auxiliar_no_coincide` (nunca dos vínculos vigentes ni un campo pisado);
- destinar y crear la compra del mismo comprobante a la vez (guarda encendida): gana uno solo; nunca quedan el vínculo y
  la compra (ni una segunda cuenta por pagar); y, con `destinar` detenido después de mirar el documento, la compra lo
  espera y ve el vínculo (el paso 0);
- dos anulaciones a la vez: una anula, la otra recibe 409 `ya_anulado` (un solo evento);
- lo que destina DEMOSTRACIÓN no se ve ni se cambia desde OTRA-DEMO (seguridad por filas, por SQL sin filtro), y el
  cambio de empresa no deja leer lo de la otra.

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json
import threading
import time
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection, connections

from core.contabilidad import api, historico
from core.contabilidad.models import AuxiliarApertura, EventoApertura, VinculoHistorico
from core.importacion import compras as ic, servicios as sv, sri_autorizacion
from core.importacion.models import DocumentoImportado
from core.pos import emision
from core.pos.models import DebtsPay, Purchase
from core.tenancy.context import company_context, platform_scope
from core.tenancy.models import ROLE_OWNER
from tests import ayuda_compras as ayuda, ayudas_contables as ac, ayudas_guarda as ag, ayudas_historico as ah
from tests import fabricas_recibidos as r, helpers
from tests.test_importacion_xml_pdf import SRISimulado

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta', 'view_documentoimportado',
           'add_documentoimportado', 'change_documentoimportado')
# Quien destina sin revisar en la importación (como el Contador): el documento sigue pendiente y la compra se podría crear.
SIN_REVISAR = ('view_apertura', 'add_apertura', 'view_documentoimportado')


@pytest.fixture(autouse=True)
def entorno(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setattr(sri_autorizacion, 'PAUSA_REINTENTO', 0)
    monkeypatch.setattr(emision, '_cliente', SRISimulado())


def preparar(nombre='DEMOSTRACIÓN', ruc=r.RUC_RECEPTOR):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre, ruc=ruc)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'historico.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    escena = ah.apertura_historica(empresa, usuario=usuarios[0])
    return empresa, usuarios, escena


def resultado(funcion):
    """('ok', repetido) o el `codigo` de la negativa (del servicio o de la importación)."""
    try:
        datos = funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    except sv.ErrorImportacion as e:
        return e.codigo
    return ('ok', datos[1]) if isinstance(datos, tuple) else 'ok'


def destinar(empresa, usuario, documento, datos):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: historico.destinar(ac.peticion(usuario, empresa), documento.pk, dict(datos)))
    return tarea


def anular(empresa, usuario, vinculo_id):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: historico.anular_vinculo(ac.peticion(usuario, empresa), vinculo_id,
                                                              {'motivo': 'Se destinó dos veces.'}))
    return tarea


def como_quedo(empresa, auxiliar=None):
    with company_context(empresa):
        quedo = {'vigentes': VinculoHistorico.objects.filter(estado='vigente').count(),
                 'destinado': EventoApertura.objects.filter(accion='historico_destinado').count(),
                 'completado': EventoApertura.objects.filter(accion='auxiliar_completado').count()}
        if auxiliar is not None:
            quedo['auxiliar'] = AuxiliarApertura.objects.filter(pk=auxiliar.pk).values_list(
                'documento_importado_id', 'clave_acceso').get()
        return quedo


def test_la_misma_clave_a_la_vez_es_un_solo_vinculo():
    empresa, usuarios, escena = preparar()
    factura = ah.importar(empresa, usuarios[0], ah.factura_emitida(empresa))
    envio = {'clave': 'historico-pg-1', 'destino': 'auxiliar_apertura', 'confirmar_coincidencia': True}
    resultados, errores = ac.en_paralelo([destinar(empresa, usuarios[0], factura, envio),
                                          destinar(empresa, usuarios[0], factura, envio)])
    assert errores == [], errores
    assert sorted(resultados) == [('ok', False), ('ok', True)], resultados
    assert como_quedo(empresa, escena['facturas'][0]) == {'vigentes': 1, 'destinado': 1, 'completado': 4,
                                                          'auxiliar': (factura.pk, factura.clave_acceso)}


def test_dos_claves_para_el_mismo_documento():
    empresa, usuarios, escena = preparar()
    factura = ah.importar(empresa, usuarios[0], ah.factura_emitida(empresa))
    resultados, errores = ac.en_paralelo([
        destinar(empresa, usuarios[0], factura, {'clave': 'historico-pg-2', 'destino': 'consulta'}),
        destinar(empresa, usuarios[1], factura, {'clave': 'historico-pg-3', 'destino': 'auxiliar_apertura',
                                                 'confirmar_coincidencia': True})])
    assert errores == [], errores
    assert sorted(map(str, resultados)) == ["('ok', False)", 'ya_destinado'], resultados
    assert como_quedo(empresa)['vigentes'] == 1 and como_quedo(empresa)['destinado'] == 1


def test_dos_documentos_para_el_mismo_documento_de_la_cartera():
    """Dos XML con el mismo número (el segundo, de otro día: otra clave) para FACTURA_1 a la vez: la apertura se bloquea
    antes de leer el auxiliar, así que el segundo ve lo que escribió el primero."""
    empresa, usuarios, escena = preparar()
    f1 = escena['facturas'][0]
    uno = ah.importar(empresa, usuarios[0], ah.factura_emitida(empresa))
    dos = ah.importar(empresa, usuarios[0], ah.factura_emitida(empresa, fecha=ag.antes() - timedelta(days=1)))
    envio = {'destino': 'auxiliar_apertura', 'auxiliar_id': f1.pk, 'confirmar_coincidencia': True}
    resultados, errores = ac.en_paralelo([destinar(empresa, usuarios[0], uno, {**envio, 'clave': 'historico-pg-4'}),
                                          destinar(empresa, usuarios[1], dos, {**envio, 'clave': 'historico-pg-5'})])
    assert errores == [], errores
    assert sorted(map(str, resultados)) == ["('ok', False)", 'auxiliar_no_coincide'], resultados
    quedo = como_quedo(empresa, f1)
    assert (quedo['vigentes'], quedo['destinado'], quedo['completado']) == (1, 1, 4)
    with company_context(empresa):
        ganador = VinculoHistorico.objects.get(estado='vigente').documento_importado_id
        esperado = DocumentoImportado.objects.get(pk=ganador)
    assert quedo['auxiliar'] == (ganador, esperado.clave_acceso)


def test_destinar_y_crear_la_compra_a_la_vez():
    """Con la guarda encendida: el documento es el paso 0 de los dos caminos. Gana uno; el otro espera y lo ve (la compra
    ya creada: 409 `estado`; el vínculo ya confirmado: `vinculado_a_la_apertura`). Nunca los dos."""
    empresa, usuarios, escena = preparar()
    contador = helpers.crear_usuario('historico.pg.contador', empresa, helpers.crear_grupo('Destina sin revisar (ficticio)',
                                                                                          SIN_REVISAR))
    ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre=ah.PROVEEDOR_NOMBRE)
    ag.encender(empresa)
    recibida = ah.importar(empresa, usuarios[0], ah.factura_recibida(secuencial='000000805', total='80.00'))

    def compra():
        with company_context(empresa):
            return resultado(lambda: ic.crear_compra_desde_documento(
                DocumentoImportado.objects.get(pk=recibida.pk), usuarios[1],
                {'cod_sustento': '06', 'parte_relacionada': 'no', historico.CONFIRMACION: True}) and 'ok')

    resultados, errores = ac.en_paralelo([destinar(empresa, contador, recibida, {'clave': 'historico-pg-6',
                                                                                 'destino': 'consulta'}), compra])
    assert errores == [], errores
    assert sorted(map(str, resultados)) in (["('ok', False)", historico.BLOQUEO], ['estado', 'ok']), resultados
    with company_context(empresa):
        vigentes, compras = VinculoHistorico.objects.filter(estado='vigente').count(), Purchase.objects.count()
        assert (vigentes, compras) in ((1, 0), (0, 1))
        assert DebtsPay.objects.count() == compras


def test_la_compra_espera_al_documento_que_se_destina(monkeypatch):
    """El paso 0, de forma determinista: `destinar` tiene el documento bloqueado y tarda (1,5 s después de mirar su
    estado); la compra que llega mientras tanto espera al documento y, cuando sigue, ve el vínculo confirmado. Sin el
    bloqueo del paso 0 la compra se crearía mientras tanto y `destinar` dejaría además el vínculo (lo comprueba la
    mutación de control de registros-p11)."""
    empresa, usuarios, escena = preparar()
    contador = helpers.crear_usuario('historico.pg.contador.2', empresa, helpers.crear_grupo('Destina despacio (ficticio)',
                                                                                            SIN_REVISAR))
    ayuda.crear_proveedor(empresa, tipo='04', ruc=r.RUC_EMISOR, nombre=ah.PROVEEDOR_NOMBRE)
    ag.encender(empresa)
    recibida = ah.importar(empresa, usuarios[0], ah.factura_recibida(secuencial='000000806', total='80.00'))
    tomado, resultados, errores = threading.Event(), {}, []
    original = historico._exigir_destinable

    def despacio(documento):
        original(documento)
        tomado.set()
        time.sleep(1.5)

    monkeypatch.setattr(historico, '_exigir_destinable', despacio)

    def destinar_():
        try:
            resultados['destinar'] = destinar(empresa, contador, recibida, {'clave': 'historico-pg-8', 'destino': 'consulta'})()
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            errores.append(repr(e))
        finally:
            connections.close_all()

    def compra():
        try:
            tomado.wait(20)
            with company_context(empresa):
                resultados['compra'] = resultado(lambda: ic.crear_compra_desde_documento(
                    DocumentoImportado.objects.get(pk=recibida.pk), usuarios[1],
                    {'cod_sustento': '06', 'parte_relacionada': 'no', historico.CONFIRMACION: True}) and 'ok')
        except Exception as e:  # noqa: BLE001
            errores.append(repr(e))
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=destinar_), threading.Thread(target=compra)]
    inicio = time.monotonic()
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(60)
    assert not any(h.is_alive() for h in hilos), 'un hilo quedó bloqueado'
    assert errores == [], errores
    assert resultados == {'destinar': ('ok', False), 'compra': historico.BLOQUEO}, resultados
    assert time.monotonic() - inicio >= 1.5
    with company_context(empresa):
        assert (VinculoHistorico.objects.filter(estado='vigente').count(), Purchase.objects.count(),
                DebtsPay.objects.count()) == (1, 0, 0)


def test_dos_anulaciones_a_la_vez():
    empresa, usuarios, escena = preparar()
    factura = ah.importar(empresa, usuarios[0], ah.factura_emitida(empresa))
    vinculo_id = ah.destinar(empresa, usuarios[0], factura)[0]['vinculo']['id']
    resultados, errores = ac.en_paralelo([anular(empresa, usuarios[0], vinculo_id), anular(empresa, usuarios[1], vinculo_id)])
    assert errores == [], errores
    assert sorted(resultados) == ['ok', 'ya_anulado'], resultados
    with company_context(empresa):
        assert EventoApertura.objects.filter(accion='historico_vinculo_anulado').count() == 1
        assert VinculoHistorico.objects.get(pk=vinculo_id).estado == 'anulado'


def test_cada_empresa_solo_ve_y_destina_lo_suyo():
    demo, usuarios, escena = preparar('DEMOSTRACIÓN')
    otra, otros, escena_otra = preparar('OTRA-DEMO', ruc=ah.RUC_OTRA)
    propia = ah.importar(demo, usuarios[0], ah.factura_emitida(demo))
    ajena = ah.importar(otra, otros[0], ah.factura_emitida(otra))
    vinculo = ah.destinar(demo, usuarios[0], propia, 'auxiliar_apertura', confirmar_coincidencia=True)[0]['vinculo']
    ah.destinar(otra, otros[0], ajena)
    with platform_scope(), connection.cursor() as cursor:
        cursor.execute('SELECT company_id, count(*) FROM contabilidad_vinculohistorico GROUP BY company_id')
        assert dict(cursor.fetchall()) == {demo.pk: 1, otra.pk: 1}
    with company_context(otra), connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM contabilidad_vinculohistorico')   # sin filtro de empresa
        assert cursor.fetchone() == (1,)
        cursor.execute('UPDATE contabilidad_vinculohistorico SET nota = %s WHERE id = %s', ['cambiada', vinculo['id']])
        assert cursor.rowcount == 0
        # Ni el servicio lo encuentra: 404, y el documento de la cartera de DEMOSTRACIÓN no cambia.
        for funcion in (lambda: historico.anular_vinculo(ac.peticion(otros[0], otra), vinculo['id'], {'motivo': 'Ajeno.'}),
                        lambda: historico.destinar(ac.peticion(otros[0], otra), propia.pk,
                                                   {'clave': 'historico-pg-7', 'destino': 'consulta'})):
            assert resultado(funcion) == 'no_existe'
        lista = historico.lista(ac.peticion(otros[0], otra, 'get'), {'estado': 'todos'})
        assert [d['id'] for d in lista['documentos']] == [ajena.pk]
        assert lista['apertura']['id'] == escena_otra['apertura'].pk
        # La guarda de OTRA-DEMO no ve el vínculo de DEMOSTRACIÓN aunque se le pida la empresa ajena.
        assert historico.guarda_incorporacion(demo, propia) is None
    with company_context(demo):
        assert VinculoHistorico.objects.get(pk=vinculo['id']).nota == ''
        assert AuxiliarApertura.objects.get(pk=escena['facturas'][0].pk).documento_importado_id == propia.pk
        assert [d['id'] for d in historico.lista(ac.peticion(usuarios[0], demo, 'get'), {'estado': 'todos'})['documentos']] == [
            propia.pk]
