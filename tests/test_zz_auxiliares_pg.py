"""Auxiliares de la apertura en PostgreSQL con transacciones reales (bloque 2, Parte C; paquete P1 del recorrido):

- lo que escriben (auxiliares por lotes, partidas, eventos, el lote del archivo) queda en su empresa: la seguridad por filas
  rechaza un auxiliar de DEMOSTRACIÓN escrito desde OTRA-DEMO, también por `bulk_create`, que no pasa por
  `TenantModel.save`;
- dos altas a la vez con la misma clave: una escribe y la otra es `repetido` (RegistroClave con la apertura bloqueada);
  con la misma versión y claves distintas, una escribe y la otra recibe `version` (el detalle no pasa del saldo por una
  carrera);
- vincular bloquea primero la cuenta por cobrar (paso 0) y espera a un cobro en curso; una confirmación larga, que lee la
  cartera de la aplicación al validar sus auxiliares, no hace esperar a `cxc.registrar_cobro`;
- dos validaciones a la vez de una apertura con un vínculo roto dejan un solo evento `vinculo_roto` (validar no bloquea la
  apertura; al anotar el roto, sí);
- K8: la medida de la importación de 20 000 filas de cartera (subir y aplicar, cada petición por separado) que fija los
  topes de `auxiliares.MAX_BYTES` y `MAX_FILAS` (marcada `tiempos`; `-rP` saca las cifras).

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base. Datos ficticios."""
import json
import threading
import time
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import Client

from core.contabilidad import api, auxiliares, inicio_contable
from core.contabilidad import apertura as servicio
from core.contabilidad.models import Apertura, AuxiliarApertura, EventoApertura, InicioContable
from core.pos.models import CtasCollect
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_CLIENT, ROLE_OWNER
from tests import ayudas_auxiliares as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos y seguridad por filas reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'add_aplicacionauxiliar', 'view_cuenta',
           'add_cuenta')


def preparar(nombre='DEMOSTRACIÓN'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    Group.objects.get_or_create(name=ROLE_CLIENT)   # el de los compradores de las ventas ficticias (helpers.crear_cliente)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'aux.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    return empresa, usuarios, ac.plan_minimo(empresa)


def resultado(funcion):
    try:
        valor = funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'repetido' if isinstance(valor, tuple) and valor[-1] is True else 'ok'


def contar(tabla):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT count(*) FROM {connection.ops.quote_name(tabla)}')   # sin filtro de empresa, a propósito
        return cursor.fetchone()[0]


def alta(usuario, empresa, apertura, linea, documentos, clave, version):
    with company_context(empresa):
        return auxiliares.agregar(ac.peticion(usuario, empresa), apertura.pk, {
            'clave': clave, 'version': version, 'linea_id': linea.pk, 'auxiliares': documentos})


def test_lo_que_escriben_los_auxiliares_queda_en_su_empresa():
    empresa, (usuario, _), cuentas = preparar()
    otra, (ajeno, _), _ = preparar('OTRA-DEMO')
    filas = (('bancos', '5000.00', None), ('clientes', '3000.00', None), ('capital', None, '8000.00'))
    apertura, lineas = aa.borrador(empresa, cuentas, filas, usuario=usuario)
    resultado_, _ = alta(usuario, empresa, apertura, lineas['clientes'], [aa.documento('2000.00'), aa.documento(
        '1000.00', identificacion='0987654321', numero='001-001-000000102')], ac.clave('rls'), 2)
    banco, _ = alta(usuario, empresa, apertura, lineas['bancos'], [{'banco': {'nombre': 'BANCO FICTICIO', 'numero': '1'},
                                                                    'saldo_inicial': '5000.00'}], ac.clave('rls'), 3)
    with company_context(empresa):
        auxiliares.agregar_partidas(ac.peticion(usuario, empresa), banco['ids'][0], {
            'clave': ac.clave('rls'), 'version': 4, 'partidas': [{'tipo': 'deposito_transito', 'importe': '10.00'}]})
    tablas = ('contabilidad_auxiliarapertura', 'contabilidad_partidabancoapertura', 'contabilidad_registroclave')
    with company_context(empresa):
        assert [contar(t) for t in tablas] == [3, 1, 3]
    with company_context(otra):
        assert [contar(t) for t in tablas] == [0, 0, 0]
        assert AuxiliarApertura.objects.filter(pk__in=resultado_['ids']).count() == 0
        # un auxiliar en la apertura de otra empresa no entra, ni por SQL ni por lotes
        with pytest.raises(DatabaseError), transaction.atomic():
            AuxiliarApertura.objects.bulk_create([AuxiliarApertura(
                company_id=empresa.pk, apertura_id=apertura.pk, linea_id=lineas['clientes'].pk,
                cuenta_id=cuentas['clientes'].pk, naturaleza='cliente', saldo_inicial=Decimal('1.00'), tercero_nombre='X')])
        # y su servicio no encuentra la apertura
        assert resultado(lambda: auxiliares.agregar(ac.peticion(ajeno, otra), apertura.pk, {
            'clave': ac.clave('rls'), 'version': 5, 'linea_id': lineas['clientes'].pk,
            'auxiliares': [aa.documento('1.00')]})) == 'no_existe'
    with company_context(empresa):
        assert contar('contabilidad_auxiliarapertura') == 3


def test_dos_altas_a_la_vez_con_la_misma_clave():
    empresa, usuarios, cuentas = preparar()
    apertura, lineas = aa.borrador(empresa, cuentas, usuario=usuarios[0])

    def tarea(usuario):
        return lambda: resultado(lambda: alta(usuario, empresa, apertura, lineas['clientes'], [aa.documento('2000.00')],
                                              'aux-pg-misma-clave', 2))
    resultados, errores = ac.en_paralelo([tarea(u) for u in usuarios])
    assert errores == [] and sorted(resultados) == ['ok', 'repetido']
    with company_context(empresa):
        assert AuxiliarApertura.objects.filter(apertura=apertura).count() == 1
        assert Apertura.objects.get(pk=apertura.pk).version == 3
        assert EventoApertura.objects.filter(apertura=apertura, accion='auxiliares_agregados').count() == 1


def test_dos_altas_a_la_vez_no_pasan_del_saldo():
    empresa, usuarios, cuentas = preparar()
    apertura, lineas = aa.borrador(empresa, cuentas, usuario=usuarios[0])

    def tarea(usuario, n):
        return lambda: resultado(lambda: alta(usuario, empresa, apertura, lineas['clientes'], [aa.documento(
            '2000.00', numero=f'001-001-00000070{n}')], ac.clave('carrera'), 2))
    resultados, errores = ac.en_paralelo([tarea(u, n) for n, u in enumerate(usuarios)])
    assert errores == [] and sorted(resultados) == ['ok', 'version']
    with company_context(empresa):
        assert [a.saldo_inicial for a in AuxiliarApertura.objects.filter(apertura=apertura)] == [Decimal('2000.00')]


def test_dos_validaciones_a_la_vez_dejan_un_solo_evento_del_vinculo_roto(monkeypatch):
    """El evento `vinculo_roto` es de la primera detección, y validar lee la apertura sin bloquearla. La barrera retiene a
    cada validación justo antes de escribir el evento: si las dos llegaran (las dos leyeron los eventos antes de que
    ninguna escribiera), quedarían dos. Con el bloqueo de la apertura al anotar, la segunda espera a que la primera
    termine, ve su evento y no escribe otro (la barrera de la primera vence sola)."""
    empresa, usuarios, cuentas = preparar()
    cuenta, numero = aa.cuenta_por_cobrar(empresa, usuarios[0], '0912345678', '2000.00')
    apertura, lineas = aa.borrador(empresa, cuentas, usuario=usuarios[0])
    uno = alta(usuarios[0], empresa, apertura, lineas['clientes'], [{**aa.documento('2000.00', numero=numero),
                                                                     'cxc_id': cuenta.pk}], ac.clave('roto'), 2)[0]['ids'][0]
    with company_context(empresa):
        CtasCollect.objects.filter(pk=cuenta.pk).delete()
        version = Apertura.objects.get(pk=apertura.pk).version
    barrera, original = threading.Barrier(2, timeout=3), servicio.evento

    def evento(request, apertura_, accion, *args, **kwargs):
        if accion == 'vinculo_roto':
            try:
                barrera.wait()
            except threading.BrokenBarrierError:
                pass
        return original(request, apertura_, accion, *args, **kwargs)
    monkeypatch.setattr(servicio, 'evento', evento)

    def tarea(usuario):
        def validar():
            with company_context(empresa):
                datos = servicio.validar(ac.peticion(usuario, empresa), apertura.pk, {'version': version})
            return [b['auxiliares'] for b in datos['bloqueos'] if b['codigo'] == 'vinculo_roto']
        return validar
    resultados, errores = ac.en_paralelo([tarea(u) for u in usuarios])
    assert errores == [] and resultados == [[[uno]], [[uno]]]
    with company_context(empresa):
        assert [e.detalle for e in EventoApertura.objects.filter(apertura=apertura, accion='vinculo_roto')] == [
            {'auxiliar_id': uno, 'campo': 'cxc_id', 'id': cuenta.pk, 'vinculo_numero': numero}]


@pytest.mark.tiempos
def test_vincular_espera_al_cobro_y_la_confirmacion_no_hace_esperar_al_cobro():
    from core.pos import cxc as servicio_cxc
    empresa, (usuario, otro), cuentas = preparar()
    cuenta, numero = aa.cuenta_por_cobrar(empresa, usuario, '0912345678', '2000.00')
    apertura, lineas = aa.borrador(empresa, cuentas, usuario=usuario)
    uno = alta(usuario, empresa, apertura, lineas['clientes'], [{**aa.documento('2000.00', numero=numero),
                                                                 'distinto_de_operativo': True, 'nota': 'Se vincula luego.'}],
               ac.clave('vinculo'), 2)[0]['ids'][0]
    # 1. Una confirmación larga (el candado del libro y la apertura bloqueados mientras evalúa los auxiliares, que leen la
    #    cartera de la aplicación) no bloquea la cuenta por cobrar: el cobro entra sin esperar.
    evaluando, soltar, tiempos = threading.Event(), threading.Event(), {}

    def confirmacion_larga():
        with company_context(empresa), inicio_contable.libro():
            bloqueada = servicio.obtener(apertura.pk, bloqueada=True)
            servicio.evaluar(bloqueada, InicioContable.objects.first(), al_confirmar=True, request=ac.peticion(usuario, empresa))
            evaluando.set()
            soltar.wait(10)

    def cobro():
        evaluando.wait(10)
        inicio = time.monotonic()
        with company_context(empresa):
            servicio_cxc.registrar_cobro(empresa, otro, cuenta.pk, date(2026, 1, 5), '10.00', 'efectivo')
        tiempos['cobro'] = time.monotonic() - inicio
        soltar.set()
    hilos = [threading.Thread(target=f) for f in (confirmacion_larga, cobro)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(30)
    assert tiempos['cobro'] < 2, tiempos
    # 2. Vincular bloquea primero la cuenta por cobrar: mientras un cobro la tiene bloqueada, espera a que termine.
    cobrando, tiempos = threading.Event(), {}

    def cobro_lento():
        from core.pos.models import CtasCollect
        with company_context(empresa), transaction.atomic():
            CtasCollect.objects.select_for_update().get(pk=cuenta.pk)
            cobrando.set()
            time.sleep(1.5)

    def vincular():
        cobrando.wait(10)
        inicio = time.monotonic()
        with company_context(empresa):
            version = Apertura.objects.get(pk=apertura.pk).version
            auxiliares.vincular(ac.peticion(usuario, empresa), uno, {'version': version, 'cxc_id': cuenta.pk})
        tiempos['vincular'] = time.monotonic() - inicio
    hilos = [threading.Thread(target=f) for f in (cobro_lento, vincular)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(30)
    assert tiempos['vincular'] >= 1.2, tiempos
    with company_context(empresa):
        assert AuxiliarApertura.objects.get(pk=uno).cxc_id == cuenta.pk


@pytest.mark.tiempos
def test_k8_la_importacion_de_20000_filas_de_cartera():
    """K8 (decisiones.md): si 20 000 filas pasan de 20 s por petición, los topes se quedan en 2 MB y 5 000 filas. Se mide la
    subida (leer, guardar el lote y su vista previa) y la aplicación (las mismas reglas que una lista y la inserción por
    lotes), cada una como la haría la pantalla, por la ruta. Las cifras salen con `-rP`."""
    empresa, (usuario, _), cuentas = preparar()
    n = 20000
    filas = (('clientes', f'{n * 10}.00', None), ('capital', None, f'{n * 10}.00'))
    apertura, lineas = aa.borrador(empresa, cuentas, filas, usuario=usuario)
    contenido = aa.csv_de(aa.CARTERA[0], *[(f'09{i:08d}', f'CLIENTE FICTICIO {i}', f'001-001-{i:09d}', '30/11/2025',
                                             '30/01/2026', '10,00') for i in range(1, n + 1)])
    navegador = Client()
    helpers.iniciar_sesion(navegador, usuario, empresa=empresa)
    medidas = {'bytes': len(contenido), 'filas': n}
    inicio = time.monotonic()
    respuesta = navegador.post(aa.con_empresa(f'{aa.API}{apertura.pk}/importar/', empresa), {
        'empresa': empresa.pk, 'clave': ac.clave('k8'), 'tipo': 'auxiliares', 'linea_id': lineas['clientes'].pk,
        'archivo': SimpleUploadedFile('cartera.csv', contenido)})
    medidas['subir_s'] = round(time.monotonic() - inicio, 2)
    assert respuesta.status_code == 200, respuesta.content[:500]
    lote = respuesta.json()['lote']
    assert lote['resumen']['validas'] == n, lote['resumen']
    inicio = time.monotonic()
    respuesta = aa.enviar(navegador, f'{aa.API}{apertura.pk}/auxiliares/', empresa, {
        'version': 2, 'clave': ac.clave('k8'), 'linea_id': lineas['clientes'].pk, 'lote_id': lote['id']})
    medidas['aplicar_s'] = round(time.monotonic() - inicio, 2)
    assert respuesta.status_code == 201, respuesta.content[:500]
    assert respuesta.json()['creados'] == n and respuesta.json()['conciliacion']['estado'] == 'conciliada'
    inicio = time.monotonic()
    respuesta = navegador.get(aa.con_empresa(f'{aa.API}{apertura.pk}/auxiliares/?por_pagina=500', empresa))
    medidas['listar_500_s'] = round(time.monotonic() - inicio, 2)
    assert respuesta.status_code == 200 and respuesta.json()['paginacion']['total'] == n
    inicio = time.monotonic()
    respuesta = aa.enviar(navegador, f'{aa.API}{apertura.pk}/validar/', empresa, {'version': 3})
    medidas['validar_s'] = round(time.monotonic() - inicio, 2)
    assert respuesta.status_code == 200
    print('K8', json.dumps(medidas))
    # Lo que decide K8: cada petición por debajo de 20 s (gunicorn corta a los 60 s).
    assert max(medidas['subir_s'], medidas['aplicar_s']) < 20, medidas
