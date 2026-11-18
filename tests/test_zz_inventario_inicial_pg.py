"""Inventario inicial de la apertura en PostgreSQL con transacciones reales (paquete P2): el saldo inicial del kardex que
crea confirmar con `reiniciar_kardex` no se puede saltar con un saldo inicial manual que entre a la vez, y lo que el
inventario inicial lee y escribe queda en su empresa (seguridad por filas).

- Un saldo inicial manual se registra con el candado del libro (servicios.registrar): con una confirmación en curso, que
  ya comprobó `saldo_inicial_posterior`, espera a que termine y queda **después** del de la apertura (no entre la
  comprobación y los movimientos). Una entrada manual no espera.
- Confirmar en una empresa no ve ni escribe nada de la otra: un producto ajeno en el detalle bloquea, los saldos iniciales
  de la apertura nacen con su empresa y la otra no los ve ni sin filtro.

Va al final (test_zz_*) y crea todos sus datos: las pruebas transaccionales vacían la base."""
import json
import threading
import time
from datetime import date

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, inicio_contable, inventario_inicial
from core.contabilidad import servicios as sv
from core.contabilidad.models import Apertura, MovimientoManual
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import ayuda_compras, helpers
from tests import ayudas_contables as ac
from tests import ayudas_inventario as ai

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CODIGOS = ('view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'view_cuenta', 'view_kardex',
           'add_movimientomanual', 'change_movimientomanual')


def preparar(nombre='INVENTARIO PG', modo='reiniciar_kardex', costo='200'):
    helpers.restaurar_planes()   # una prueba transaccional anterior vació la base (planes de las migraciones incluidos)
    empresa = helpers.crear_empresa(nombre)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.filter(codename__in=CODIGOS))
    usuarios = [helpers.crear_usuario(f'inventario.pg.{empresa.pk}.{n}', empresa, grupo) for n in range(2)]
    cuentas = ac.plan_minimo(empresa)
    producto = ayuda_compras.crear_producto(empresa, f'PG{empresa.pk}', stock=10)
    apertura, _ = ai.apertura_con_inventario(empresa, cuentas, [(producto, 10, costo)], modo=modo, usuario=usuarios[0],
                                             linea_inventario='2000.00')
    ac.subir_respaldo(empresa, apertura, usuario=usuarios[0])
    with company_context(empresa):
        apertura = Apertura.objects.get(pk=apertura.pk)
    return empresa, usuarios, cuentas, producto, apertura


def resultado(funcion):
    try:
        funcion()
    except api.ErrorApi as e:
        return e.codigo or json.loads(e.respuesta().content)['codigo']
    return 'ok'


def confirmar(empresa, usuario, apertura, clave):
    def tarea():
        with company_context(empresa):
            return resultado(lambda: ac.confirmar(empresa, apertura, usuario=usuario, clave_confirmacion=clave))
    return tarea


def registrar(empresa, usuario, producto, *, tipo='saldo_inicial', fecha=date(2026, 3, 1)):
    datos = {'clave': ac.clave('manual'), 'producto': producto.pk, 'tipo': tipo, 'fecha': fecha.isoformat(), 'cantidad': '7',
             'costo_unitario': '150', 'documento': 'Conteo físico'}
    with company_context(empresa):
        movimiento, _ = sv.registrar(ac.peticion(usuario, empresa), datos)
    return movimiento


def sql(consulta, params=()):
    with connection.cursor() as cursor:
        cursor.execute(consulta, params)
        return cursor.fetchall()


@pytest.mark.tiempos
def test_un_saldo_inicial_manual_espera_a_la_confirmacion_y_queda_despues(monkeypatch):
    """Confirmar ya comprobó (con el candado) que no hay saldos iniciales posteriores; un saldo inicial manual que llega en
    ese momento espera al candado y entra después: el kardex queda con los dos en orden y el registro lo dice. Sin el
    candado en servicios.registrar, entraría antes de los movimientos de la apertura (y la apertura confirmaría un saldo
    inicial sin efecto sin que nada lo bloqueara)."""
    empresa, usuarios, _, producto, apertura = preparar()
    validada, intentando = threading.Event(), threading.Event()
    original = inventario_inicial.al_confirmar

    def despacio(paso):
        validada.set()   # confirmar ya validó con el candado tomado (y no había saldos iniciales posteriores)…
        assert intentando.wait(30)
        time.sleep(1.0)  # …y, si el registro no esperara al candado, terminaría aquí
        original(paso)
    monkeypatch.setattr(inventario_inicial, 'al_confirmar', despacio)
    esperas, manual = [], []

    def registrar_despues():
        assert validada.wait(30)
        intentando.set()
        desde = time.monotonic()
        manual.append(registrar(empresa, usuarios[1], producto))
        esperas.append(time.monotonic() - desde)
        return 'ok'
    resultados, errores = ac.en_paralelo([confirmar(empresa, usuarios[0], apertura, 'confirmar-inventario-pg-1'),
                                          registrar_despues])
    assert errores == [] and sorted(resultados) == ['ok', 'ok']
    de_la_apertura, = ai.movimientos(empresa, apertura)
    assert manual[0].pk > de_la_apertura.pk   # registrado después de los movimientos de la apertura
    assert esperas[0] > 0.5, esperas          # esperó a que la confirmación soltara el candado
    with company_context(empresa):
        assert inventario_inicial.saldos_sin_efecto(Apertura.objects.get(pk=apertura.pk)) == {
            'anulados': [], 'reemplazados': [producto.pk], 'desfasados': []}   # y la cobertura lo sabrá


@pytest.mark.tiempos
def test_una_entrada_manual_no_espera_al_candado():
    empresa, usuarios, _, producto, _ = preparar(modo='solo_conciliar')
    tomado, soltar = threading.Event(), threading.Event()

    def con_el_candado():
        with company_context(empresa), inicio_contable.libro():
            tomado.set()
            assert soltar.wait(30)
        return 'soltado'
    esperas = []

    def entrada():
        assert tomado.wait(30)
        desde = time.monotonic()
        registrar(empresa, usuarios[1], producto, tipo='entrada')
        esperas.append(time.monotonic() - desde)
        soltar.set()
        return 'ok'
    resultados, errores = ac.en_paralelo([con_el_candado, entrada])
    assert errores == [] and sorted(resultados) == ['ok', 'soltado']
    assert esperas[0] < 5, esperas   # no esperó al candado (que solo se suelta después de registrarla)


def test_confirmar_y_un_saldo_manual_a_la_vez_nunca_deja_el_de_la_apertura_sin_aviso():
    """Sin orquestar el orden: o el manual entra antes y confirmar lo bloquea (`saldo_inicial_posterior`, sin movimientos de
    la apertura), o entra después de la confirmación (y queda registrado después)."""
    empresa, usuarios, _, producto, apertura = preparar()
    manual = []

    def manual_a_la_vez():
        manual.append(registrar(empresa, usuarios[1], producto))
        return 'manual'
    resultados, errores = ac.en_paralelo([confirmar(empresa, usuarios[0], apertura, 'confirmar-inventario-pg-2'),
                                          manual_a_la_vez])
    assert errores == [], errores
    propios = ai.movimientos(empresa, apertura)
    if 'saldo_inicial_posterior' in resultados:
        assert propios == [] and en_revision(empresa, apertura)
    else:
        assert sorted(resultados) == ['manual', 'ok'] and len(propios) == 1 and manual[0].pk > propios[0].pk


def en_revision(empresa, apertura):
    with company_context(empresa):
        return Apertura.objects.get(pk=apertura.pk).estado == 'en_revision'


def test_lo_que_lee_y_escribe_el_inventario_inicial_queda_en_su_empresa():
    # 10 × 199,50 = 1 995 de una línea de 2 000: lo que falta (5) lo explicaría un producto que es de la otra empresa
    empresa, usuarios, cuentas, producto, apertura = preparar('DEMOSTRACION INVENTARIO', costo='199.5')
    otra, otros, _, ajeno, de_otra = preparar('OTRA-DEMO INVENTARIO')
    ai.saldo_manual(otra, ajeno, 4, '9', date(2025, 6, 30))    # el kardex de la otra empresa
    # Un producto de la otra empresa en el detalle: no se ve (seguridad por filas), así que bloquea y no se compara
    linea = ac.linea_de(empresa, apertura, cuentas['inventario'])
    ac.auxiliar_de_inventario(empresa, linea, ajeno, 1, '5')
    bloqueos, advertencias = ai.evaluar(empresa, apertura)
    assert bloqueos['producto_no_inventariado']['productos'] == [ajeno.pk]
    assert all(p['producto']['id'] != ajeno.pk for p in advertencias.get('kardex_difiere', {}).get('productos', []))
    with company_context(empresa):
        assert sql('SELECT count(*) FROM pos_product WHERE id = %s', [ajeno.pk]) == [(0,)]
        assert sql('SELECT count(*) FROM contabilidad_movimientomanual') == [(0,)]   # sin filtro: solo lo suyo
    assert confirmar(empresa, usuarios[0], apertura, 'confirmar-inventario-pg-3')() == 'producto_no_inventariado'
    # Sin el ajeno (la línea queda incompleta y se acepta), confirma: el saldo inicial nace en su empresa y la otra no
    # lo ve ni sin filtro
    with company_context(empresa):
        from core.contabilidad.models import AuxiliarApertura
        AuxiliarApertura.objects.filter(apertura=apertura, producto_id=ajeno.pk).update(
            estado='anulado', anulado_en=apertura.creado_en, anulado_por_nombre='prueba', motivo_anulacion='Era de otra empresa')
    assert confirmar(empresa, usuarios[0], apertura, 'confirmar-inventario-pg-4')() == 'ok'
    propio, = ai.movimientos(empresa, apertura)
    assert (propio.company_id, propio.producto_id) == (empresa.pk, producto.pk)
    with company_context(otra):
        assert sql('SELECT count(*) FROM contabilidad_movimientomanual WHERE id = %s', [propio.pk]) == [(0,)]
        assert list(inventario_inicial.movimientos_de(apertura)) == []
        assert MovimientoManual.objects.count() == 1   # solo su saldo manual
    # y la otra confirma lo suyo sin ver nada de la primera
    assert confirmar(otra, otros[0], de_otra, 'confirmar-inventario-pg-5')() == 'ok'
    with company_context(otra):
        assert [(m.company_id, m.producto_id) for m in inventario_inicial.movimientos_de(de_otra)] == [(otra.pk, ajeno.pk)]
