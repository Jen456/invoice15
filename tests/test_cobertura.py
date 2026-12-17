"""Cobertura (paquete P3 del recorrido contable; bloque 2, Parte C, reglas 2, 6 y 8): core/contabilidad/cobertura.py y
GET/POST /contabilidad/api/apertura/cobertura/ (vistas_cobertura.py).

- cada cuenta de control (clientes, proveedores, bancos, inventario) frente a su detalle: lo que falta y lo que sobra con
  su diferencia (I + J − A) y lo que la validación hace con ello (bloqueo `auxiliar_no_concilia`, advertencia
  `auxiliar_incompleto`, `aceptada` después de confirmar, bloqueo `importe_pendiente`), en GET apertura/, en validar, en
  el 409 de enviar y de confirmar y en GET apertura/cobertura/; J de los ajustes; detalle de otra naturaleza; después de
  confirmar, el detalle agregado se ve sin tocar el libro ni la apertura;
- las causas `parcial` de la regla 8: vencimientos que faltan, vínculo roto o que no concilia, extracto que falta o que
  sus partidas no explican (regla 6), saldo inicial del kardex anulado o reemplazado;
- por mes: hechos (asientos, aplicaciones sin contabilizar, documentos de reconstrucción y excepciones; los demás null),
  declarar en `saldos` y en `historial` con autor, fecha, versión y auditoría, `periodo_con_pendientes` (una aplicación sin
  contabilizar, `motor_pendiente`, una fuente de asientos sin asientos), la validación de cada campo y su orden, permisos
  (los seis roles y `conciliada` sin `change_confirmacion_apertura`), plan vencido, la pestaña de otra empresa, dos
  empresas y sin consultas por auxiliar.

La seguridad por filas y dos declaraciones a la vez van en tests/test_zz_cobertura_pg.py. Datos ficticios."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import apertura as servicio
from core.contabilidad import cobertura
from core.contabilidad.models import (Apertura, Asiento, AuxiliarApertura, CoberturaPeriodo, EventoApertura, LineaApertura,
                                      LineaAsiento, MovimientoManual, PartidaBancoApertura, VinculoHistorico)
from core.pos.models import CtasCollect, DebtsPay, PaymentsCtaCollect, PaymentsDebtsPay
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog,
                                 Membership)
from tests import ayudas_contables as ac
from tests import helpers
from tests.test_apertura_preparar import con_empresa, creada, en, entrar_como, enviar, leer, vencer
from tests.test_apertura_preparar import cuentas, web   # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db

API = '/contabilidad/api/'
COBERTURA = f'{API}apertura/cobertura/'
VENCE = date(2026, 1, 31)
TP = cobertura.TEXTOS_PERIODO


# ---------------------------------------------------------------- ayudas

def borrador(empresa, cuentas, filas, **creacion):
    """Una apertura en borrador mapeada con `filas` = `[(clave de la cuenta, debe, haber)]`, con los servicios."""
    usuario = ac.confirmador(empresa)
    datos = {'clave': ac.clave('apertura'), **ac.DATOS_DE_APERTURA, 'fecha_corte': '2025-12-31', **creacion}
    with company_context(empresa):
        _, apertura, _ = servicio.crear(ac.peticion(usuario, empresa), datos)
        lineas = [{'cuenta_id': cuentas[c].pk, 'debe': d, 'haber': h} for c, d, h in filas]
        apertura, _, _ = servicio.mapear(ac.peticion(usuario, empresa), apertura.pk,
                                         {'version': apertura.version, 'lineas': lineas})
    return apertura


def en_revision(empresa, cuentas, filas, **campos):
    return ac.apertura_en_revision(empresa, [(cuentas[c], d, h) for c, d, h in filas], **campos)


def linea(empresa, apertura, cuentas, clave):
    return ac.linea_de(empresa, apertura, cuentas[clave])


def version_de(empresa, apertura):
    return en(empresa, lambda: Apertura.objects.get(pk=apertura.pk).version)


def validar(client, empresa, apertura):
    respuesta = enviar(client, f'{API}apertura/{apertura.pk}/validar/', empresa, {'version': version_de(empresa, apertura)})
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def ambitos(client, empresa):
    return leer(client, COBERTURA, empresa)['ambitos']


CON_CUENTAS = ('cartera', 'inventario', 'bancos', 'activos', 'tributario')


def de_la_cuenta(datos, linea_id):
    """La entrada de `cuentas[]` de esa línea en cualquier ámbito de una cobertura."""
    for ambito in CON_CUENTAS:
        for entrada in datos[ambito]['cuentas']:
            if entrada['linea_id'] == linea_id:
                return entrada
    raise AssertionError(f'la línea {linea_id} no está en ninguna cuenta de control')


def codigos(lista):
    return [entrada['codigo'] for entrada in lista]


def declarar(client, empresa, **datos):
    cuerpo = {'version': 0, 'mes': '2026-02', 'ambito': 'cartera', 'estado': 'parcial', 'fuente_tipo': 'aplicacion',
              'fuente': 'Cobros de la aplicación', 'causas': [], **datos}
    return enviar(client, COBERTURA, empresa, cuerpo)


def entrar_sin_confirmar(client, empresa):
    """Sesión de un usuario ficticio que prepara la apertura (ver y añadir) pero no la confirma."""
    grupo = helpers.crear_grupo('PREPARA SIN CONFIRMAR (ficticio)', ['view_apertura', 'add_apertura'])
    usuario = helpers.crear_usuario(f'cobertura.{empresa.pk}.prepara', empresa, grupo)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def rechazo(respuesta, estado, codigo):
    assert respuesta.status_code == estado, respuesta.content
    assert respuesta.json()['codigo'] == codigo, respuesta.json()
    return respuesta.json()


def siguiente_mes(dia):
    return (dia.replace(day=28) + timedelta(days=4)).replace(day=1)


def de_la_entrada(empresa, cuentas, **extra):
    """La forma de una entrada de `cuentas[]` (para comparar entera)."""
    return {'linea_id': None, 'cuenta': None, 'ambito': None, 'naturaleza': None, 'importe': None, 'ajustes': '0.00',
            'detallado': '0.00', 'diferencia': None, 'filas': 0, 'estado': None, 'efecto': None, 'codigo': None, 'causas': [],
            **extra}


def cuenta_de(cuentas, clave):
    c = cuentas[clave]
    return {'id': c.pk, 'codigo': c.codigo, 'nombre': c.nombre}


def cobro(empresa, cxc, valor, fecha):
    """Un abono de la aplicación a una cuenta por cobrar, con su fecha."""
    with company_context(empresa):
        return PaymentsCtaCollect.objects.create(ctas_collect=cxc, valor=Decimal(valor), date_joined=fecha, tipo='cobro',
                                                 medio_pago='efectivo')


def saldo_inicial_del_kardex(empresa, producto, fecha, cantidad=10):
    with company_context(empresa):
        return MovimientoManual.objects.create(clave=ac.clave('kardex'), producto=producto, tipo='saldo_inicial', fecha=fecha,
                                               cantidad=cantidad, costo_unitario=Decimal('200'),
                                               documento='Apertura (ficticia)')


DIDACTICA = [('bancos', '5000.00', None), ('clientes', '3000.00', None), ('inventario', '2000.00', None),
             ('proveedores', None, '2500.00'), ('capital', None, '7500.00')]


# ---------------------------------------------------------------- cada cuenta de control frente a su detalle

class TestCuentasDeControl:

    def test_lo_que_falta_y_lo_que_sobra_con_su_diferencia_y_su_efecto(self, web, empresa, cuentas):
        """Clientes 3 000 con 2 000 detallados (falta 1 000: advertencia), proveedores 2 500 sin detalle (falta todo:
        advertencia), bancos 5 000 con 5 500 (sobra 500: bloqueo) e inventario 2 000 con 10 × 200 (concilia)."""
        apertura = borrador(empresa, cuentas, DIDACTICA)
        bancos, clientes, inventario, proveedores = (linea(empresa, apertura, cuentas, c).pk
                                                     for c in ('bancos', 'clientes', 'inventario', 'proveedores'))
        ac.auxiliar_de_cartera(empresa, linea(empresa, apertura, cuentas, 'clientes'), '2000.00', vencimiento=VENCE)
        ac.auxiliar_de_banco(empresa, linea(empresa, apertura, cuentas, 'bancos'), '5500.00', saldo_extracto=Decimal('5500.00'),
                             fecha_extracto=date(2025, 12, 31))
        producto = helpers.crear_producto(empresa, 'COB01')
        ac.auxiliar_de_inventario(empresa, linea(empresa, apertura, cuentas, 'inventario'), producto, 10, '200')

        datos = validar(web, empresa, apertura)
        cartera = datos['cobertura']['cartera']
        assert cartera['cuentas'] == [
            de_la_entrada(empresa, cuentas, linea_id=clientes, cuenta=cuenta_de(cuentas, 'clientes'), ambito='clientes',
                          naturaleza='cliente', importe='3000.00', detallado='2000.00', diferencia='1000.00', filas=1,
                          estado='incompleto', efecto='advertencia', codigo='auxiliar_incompleto'),
            de_la_entrada(empresa, cuentas, linea_id=proveedores, cuenta=cuenta_de(cuentas, 'proveedores'),
                          ambito='proveedores', naturaleza='proveedor', importe='2500.00', diferencia='2500.00',
                          estado='sin_detalle', efecto='advertencia', codigo='auxiliar_incompleto')]
        assert (cartera['falta'], cartera['sobra']) == ('3500.00', '0.00')
        banco = datos['cobertura']['bancos']
        assert banco['cuentas'] == [de_la_entrada(
            empresa, cuentas, linea_id=bancos, cuenta=cuenta_de(cuentas, 'bancos'), ambito='bancos', naturaleza='banco',
            importe='5000.00', detallado='5500.00', diferencia='-500.00', filas=1, estado='no_concilia', efecto='bloqueo',
            codigo='auxiliar_no_concilia')]
        assert (banco['estado'], banco['falta'], banco['sobra'], banco['ajustes']) == ('parcial', '0.00', '500.00', '0.00')
        assert codigos(banco['causas_detalle']) == ['detalle_excede']
        stock = datos['cobertura']['inventario']
        assert (stock['estado'], stock['falta'], stock['sobra']) == ('conciliada', '0.00', '0.00')
        assert (stock['cuentas'][0]['diferencia'], stock['cuentas'][0]['efecto']) == ('0.00', None)
        # lo que la cobertura dice que bloquea o advierte es lo que validar bloquea y advierte
        todas = [e for ambito in CON_CUENTAS for e in datos['cobertura'][ambito]['cuentas']]
        no_concilia = next(b for b in datos['bloqueos'] if b['codigo'] == 'auxiliar_no_concilia')
        assert codigos(datos['bloqueos']) == ['auxiliar_no_concilia'] and no_concilia['lineas'] == [bancos]
        assert {e['linea_id'] for e in todas if e['efecto'] == 'bloqueo'} == {bancos}
        assert {e['linea_id'] for e in todas if e['efecto'] == 'advertencia'} == {
            a['linea_id'] for a in datos['advertencias'] if a['codigo'] == 'auxiliar_incompleto'} == {clientes, proveedores}
        # lo mismo en GET apertura/ y en GET apertura/cobertura/ (los ámbitos, sin los períodos)
        empresa_ = leer(web, f'{API}apertura/', empresa)['cobertura']
        assert empresa_['cartera'] == cartera and empresa_['bancos'] == banco
        assert ambitos(web, empresa) == {k: v for k, v in empresa_.items() if k != 'periodos'}

    def test_enviar_y_confirmar_rechazan_con_la_diferencia_a_la_vista(self, web, empresa, cuentas):
        """Lo que sobra (400 sobre 300) bloquea con su diferencia en el bloqueo y arriba del 409 de enviar (con la cobertura
        entera) y del de confirmar; lo que falta sin aceptar, al confirmar, también."""
        apertura = borrador(empresa, cuentas, [('clientes', '300.00', None), ('bancos', '200.00', None),
                                               ('capital', None, '500.00')])
        clientes, bancos = linea(empresa, apertura, cuentas, 'clientes'), linea(empresa, apertura, cuentas, 'bancos')
        aux = ac.auxiliar_de_cartera(empresa, clientes, '400.00', vencimiento=VENCE)
        diferencia = {'linea_id': clientes.pk, 'cuenta': {'id': cuentas['clientes'].pk, 'codigo': '1.1.03'},
                      'importe': '300.00', 'ajustes': '0.00', 'detallado': '400.00', 'diferencia': '-100.00'}
        datos = validar(web, empresa, apertura)
        assert next(b for b in datos['bloqueos'] if b['codigo'] == 'auxiliar_no_concilia')['cuentas'] == [diferencia]
        respuesta = enviar(web, f'{API}apertura/{apertura.pk}/enviar/', empresa, {'version': version_de(empresa, apertura)})
        cuerpo = rechazo(respuesta, 409, 'auxiliar_no_concilia')
        assert cuerpo['cuentas'] == [diferencia] and cuerpo['lineas'] == [clientes.pk]
        assert de_la_cuenta(cuerpo['cobertura'], clientes.pk)['diferencia'] == '-100.00'
        assert cuerpo['cobertura']['cartera']['sobra'] == '100.00'
        # en revisión el detalle crece (escrito por ORM: el servicio de auxiliares lo rechaza antes); confirmar lo dice
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(saldo_inicial=Decimal('250.00')))
        respuesta = enviar(web, f'{API}apertura/{apertura.pk}/enviar/', empresa, {'version': version_de(empresa, apertura)})
        assert respuesta.status_code == 200, respuesta.content
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(saldo_inicial=Decimal('350.00')))

        def confirmar(aceptadas):
            return enviar(web, f'{API}apertura/{apertura.pk}/confirmar/', empresa, {
                'version': version_de(empresa, apertura), 'clave': ac.clave('confirmar'), 'revisado': True, 'nota': '',
                'incompletos_aceptados': aceptadas})
        cuerpo = rechazo(confirmar([]), 409, 'auxiliar_no_concilia')
        assert cuerpo['cuentas'] == [{**diferencia, 'detallado': '350.00', 'diferencia': '-50.00'}]
        assert next(b for b in cuerpo['bloqueos'] if b['codigo'] == 'auxiliar_incompleto')['cuentas'] == [{
            'linea_id': bancos.pk, 'cuenta': {'id': cuentas['bancos'].pk, 'codigo': '1.1.02'}, 'importe': '200.00',
            'ajustes': '0.00', 'detallado': '0.00', 'diferencia': '200.00'}]
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(saldo_inicial=Decimal('300.00')))
        cuerpo = rechazo(confirmar([]), 409, 'auxiliar_incompleto')
        assert (cuerpo['lineas'], [c['diferencia'] for c in cuerpo['cuentas']]) == ([bancos.pk], ['200.00'])
        assert en(empresa, Asiento.objects.count) == 0

    def test_el_gancho_no_repite_bloqueos_ni_toca_las_advertencias(self, web, empresa, cuentas, monkeypatch):
        """Con el gancho y sin él (una función que no hace nada), validar da los mismos códigos de bloqueos y de
        advertencias, y las mismas advertencias enteras: el gancho solo añade `cuentas` a los dos bloqueos."""
        apertura = borrador(empresa, cuentas, DIDACTICA)
        ac.auxiliar_de_cartera(empresa, linea(empresa, apertura, cuentas, 'clientes'), '2000.00', vencimiento=VENCE)
        ac.auxiliar_de_banco(empresa, linea(empresa, apertura, cuentas, 'bancos'), '5500.00')
        con = validar(web, empresa, apertura)
        monkeypatch.setattr(cobertura, 'evaluar_apertura', lambda ev: None)
        sin = validar(web, empresa, apertura)
        assert con['advertencias'] == sin['advertencias'] and codigos(con['bloqueos']) == codigos(sin['bloqueos'])
        assert [{k: v for k, v in b.items() if k != 'cuentas'} for b in con['bloqueos']] == sin['bloqueos']
        assert 'cuentas' in con['bloqueos'][0] and 'cuentas' not in sin['bloqueos'][0]

    def test_importe_pendiente(self, web, empresa, cuentas):
        apertura = borrador(empresa, cuentas, [('bancos', None, None), ('caja', '100.00', None), ('capital', None, '100.00')])
        bancos = linea(empresa, apertura, cuentas, 'bancos').pk
        banco = ambitos(web, empresa)['bancos']
        assert banco['cuentas'] == [de_la_entrada(
            empresa, cuentas, linea_id=bancos, cuenta=cuenta_de(cuentas, 'bancos'), ambito='bancos', naturaleza='banco',
            estado='importe_pendiente', efecto='bloqueo', codigo='importe_pendiente')]
        assert (banco['cuenta'], banco['falta'], banco['sobra']) == (None, None, None)   # una suma parcial no es el saldo
        assert 'importe_pendiente' in codigos(validar(web, empresa, apertura)['bloqueos'])

    def test_detalle_de_otra_naturaleza(self, web, empresa, cuentas):
        apertura = borrador(empresa, cuentas, [('clientes', '300.00', None), ('capital', None, '300.00')])
        clientes = linea(empresa, apertura, cuentas, 'clientes')
        with company_context(empresa):
            AuxiliarApertura.objects.create(apertura=apertura, linea=clientes, cuenta=cuentas['clientes'], naturaleza='banco',
                                            saldo_inicial=Decimal('300.00'), banco_nombre='BANCO FICTICIO', creado_por_nombre='x')
        datos = validar(web, empresa, apertura)
        entrada = de_la_cuenta(datos['cobertura'], clientes.pk)
        assert (entrada['diferencia'], entrada['estado'], entrada['efecto']) == ('0.00', 'no_concilia', 'bloqueo')
        assert entrada['causas'] == [{'codigo': 'detalle_otra_naturaleza', 'cantidad': 1}]
        causa = next(c for c in datos['cobertura']['cartera']['causas_detalle'] if c['codigo'] == 'detalle_otra_naturaleza')
        assert causa == {'codigo': 'detalle_otra_naturaleza', 'cantidad': 1,
                         'texto': 'El detalle de 1 cuenta(s) de clientes trae auxiliares de otra naturaleza.'}
        assert codigos(datos['bloqueos']) == ['auxiliar_no_concilia']

    def test_los_ajustes_entran_en_la_diferencia(self, web, empresa, cuentas, monkeypatch):
        """A ≤ I + J (Parte E): un detalle de 3 500 sobre una línea de 3 000 sobra 500 sin ajustes y concilia con J = 500,
        como en apertura.evaluar."""
        from core.contabilidad import apertura_cambios
        apertura = borrador(empresa, cuentas, [('clientes', '3000.00', None), ('capital', None, '3000.00')])
        clientes = linea(empresa, apertura, cuentas, 'clientes')
        ac.auxiliar_de_cartera(empresa, clientes, '3500.00', vencimiento=VENCE)
        antes = de_la_cuenta(ambitos(web, empresa), clientes.pk)
        assert (antes['ajustes'], antes['diferencia'], antes['estado']) == ('0.00', '-500.00', 'no_concilia')
        monkeypatch.setattr(apertura_cambios, 'ajustes_por_cuenta', lambda apertura: {cuentas['clientes'].pk: Decimal('500.00')})
        datos = validar(web, empresa, apertura)
        despues = de_la_cuenta(datos['cobertura'], clientes.pk)
        assert (despues['ajustes'], despues['diferencia'], despues['estado'], despues['efecto']) == (
            '500.00', '0.00', 'conciliada', None)
        assert datos['cobertura']['cartera']['clientes']['estado'] == 'conciliada' and datos['bloqueos'] == []
        assert datos['cobertura']['cartera']['falta'] == datos['cobertura']['cartera']['sobra'] == '0.00'

    def test_un_ajuste_que_deja_la_cuenta_en_cero_no_pide_detalle(self, web, empresa, cuentas, monkeypatch):
        """I + J = 0 sin detalle: la línea concilia y validar no advierte nada; el ámbito tampoco queda `pendiente` por un
        detalle que no hace falta. `sin_detalle` cuenta solo las líneas que esperan detalle (I + J > 0)."""
        from core.contabilidad import apertura_cambios
        from core.contabilidad.models import Cuenta
        with company_context(empresa):
            relacionados = Cuenta.objects.create(codigo='1.1.06', nombre='Clientes relacionados', tipo='movimiento',
                                                 clase='activo', auxiliar='cliente', padre=cuentas['activo'])
        apertura = borrador(empresa, {**cuentas, 'relacionados': relacionados}, [
            ('clientes', '3000.00', None), ('relacionados', '500.00', None), ('capital', None, '3500.00')])
        clientes = linea(empresa, apertura, cuentas, 'clientes')
        monkeypatch.setattr(apertura_cambios, 'ajustes_por_cuenta', lambda apertura: {
            cuentas['clientes'].pk: Decimal('-3000.00'), relacionados.pk: Decimal('-500.00')})
        datos = validar(web, empresa, apertura)
        entrada = de_la_cuenta(datos['cobertura'], clientes.pk)
        assert (entrada['ajustes'], entrada['diferencia'], entrada['estado'], entrada['efecto']) == (
            '-3000.00', '0.00', 'conciliada', None)
        assert 'auxiliar_incompleto' not in codigos(datos['advertencias'])
        cartera = datos['cobertura']['cartera']
        assert cartera['clientes'] == {'estado': 'conciliada', 'cuenta': '3500.00', 'detallado': '0.00', 'documentos': 0}
        assert 'sin_detalle' not in codigos(cartera['causas_detalle'])
        # sin el ajuste de la otra cuenta, solo ella espera su detalle
        monkeypatch.setattr(apertura_cambios, 'ajustes_por_cuenta', lambda apertura: {
            cuentas['clientes'].pk: Decimal('-3000.00')})
        cartera = ambitos(web, empresa)['cartera']
        assert cartera['clientes']['estado'] == 'pendiente'
        assert cartera['causas_detalle'][0] == {'codigo': 'sin_detalle', 'cantidad': 1,
                                                'texto': 'El saldo de clientes en la apertura todavía no tiene su detalle.'}

    def test_las_lineas_tributarias_son_cuentas_de_control(self, web, empresa, cuentas):
        """Crédito tributario 300 con 500 de detalle: validar bloquea `auxiliar_no_concilia` y la cobertura tributaria lo
        dice (su `cuentas[]`, `falta`, `sobra` y la causa `detalle_excede`), sin perder `saldos_anteriores`; con 100, la
        advertencia `auxiliar_incompleto` de validar es la de su `cuentas[]`."""
        apertura = borrador(empresa, cuentas, [('credito_iva', '300.00', None), ('capital', None, '300.00')])
        credito = linea(empresa, apertura, cuentas, 'credito_iva')
        with company_context(empresa):
            aux = AuxiliarApertura.objects.create(
                apertura=apertura, linea=credito, cuenta=cuentas['credito_iva'], naturaleza='tributario',
                saldo_inicial=Decimal('500.00'), concepto='credito_iva_adquisiciones', periodo=date(2025, 12, 1),
                creado_por_nombre='x')
        datos = validar(web, empresa, apertura)
        assert codigos(datos['bloqueos']) == ['auxiliar_no_concilia'] and datos['bloqueos'][0]['lineas'] == [credito.pk]
        tributario = datos['cobertura']['tributario']
        assert tributario['cuentas'] == [de_la_entrada(
            empresa, cuentas, linea_id=credito.pk, cuenta=cuenta_de(cuentas, 'credito_iva'), ambito='tributario',
            naturaleza='tributario', importe='300.00', detallado='500.00', diferencia='-200.00', filas=1,
            estado='no_concilia', efecto='bloqueo', codigo='auxiliar_no_concilia')]
        assert (tributario['estado'], tributario['saldos_anteriores'], tributario['falta'], tributario['sobra']) == (
            'parcial', '500.00', '0.00', '200.00')
        assert codigos(tributario['causas_detalle']) == ['tributario_por_revisar', 'detalle_excede']
        assert tributario['causas_detalle'][1]['texto'] == 'El detalle de saldos tributarios suma más que el saldo de 1 cuenta(s).'
        todas = [e for ambito in CON_CUENTAS for e in datos['cobertura'][ambito]['cuentas']]
        assert {e['linea_id'] for e in todas if e['efecto'] == 'bloqueo'} == {credito.pk}
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(saldo_inicial=Decimal('100.00')))
        datos = validar(web, empresa, apertura)
        tributario = datos['cobertura']['tributario']
        assert (tributario['cuentas'][0]['diferencia'], tributario['cuentas'][0]['efecto']) == ('200.00', 'advertencia')
        assert (codigos(tributario['causas_detalle']), tributario['falta'], tributario['sobra']) == (
            ['tributario_por_revisar'], '200.00', '0.00')
        todas = [e for ambito in CON_CUENTAS for e in datos['cobertura'][ambito]['cuentas']]
        assert {e['linea_id'] for e in todas if e['efecto'] == 'advertencia'} == {
            a['linea_id'] for a in datos['advertencias'] if a['codigo'] == 'auxiliar_incompleto'} == {credito.pk}

    def test_despues_de_confirmar_lo_incompleto_no_es_una_advertencia(self, web, empresa, cuentas):
        """Confirmada la apertura (Clientes 3 000 = 2 000 + 1 000), anular la factura de 1 000 (la regla 3 lo admite) deja
        la cuenta incompleta: se ven su estado y su diferencia, pero no es una advertencia que haya que aceptar (esa
        apertura ya no se valida ni se confirma). Lo aceptado sigue `aceptada` y lo que sobra, `bloqueo` (regla 2)."""
        hecha = ac.apertura_con_cartera(empresa, cuentas)
        lineas = hecha['lineas']
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=hecha['facturas'][1].pk).update(
            estado='anulado', anulado_en=timezone.now(), motivo_anulacion='Factura repetida (prueba).'))
        datos = ambitos(web, empresa)

        def efecto(entrada):
            return {k: entrada[k] for k in ('estado', 'diferencia', 'efecto', 'codigo')}
        assert efecto(de_la_cuenta(datos, lineas['clientes'].pk)) == {
            'estado': 'incompleto', 'diferencia': '1000.00', 'efecto': None, 'codigo': None}
        assert efecto(de_la_cuenta(datos, lineas['bancos'].pk)) == {
            'estado': 'sin_detalle', 'diferencia': '5000.00', 'efecto': 'aceptada', 'codigo': 'detalle_incompleto_aceptado'}
        assert datos['cartera']['clientes']['estado'] == 'parcial'
        ac.auxiliar_de_cartera(empresa, lineas['clientes'], '1500.00', vencimiento=VENCE)
        assert efecto(de_la_cuenta(ambitos(web, empresa), lineas['clientes'].pk)) == {
            'estado': 'no_concilia', 'diferencia': '-500.00', 'efecto': 'bloqueo', 'codigo': 'auxiliar_no_concilia'}

    def test_despues_de_confirmar_sin_tocar_el_libro(self, web, empresa, cuentas):
        """La apertura didáctica confirmada aceptando bancos y proveedores incompletos: la diferencia se sigue viendo
        (`aceptada`), y el detalle que se agrega después (escrito como lo hará el servicio de auxiliares) la cierra sin
        cambiar el asiento inicial, la apertura ni su historia."""
        producto = helpers.crear_producto(empresa, 'COB02')
        hecha = ac.apertura_con_cartera(empresa, cuentas, producto=producto)
        apertura, lineas = hecha['apertura'], hecha['lineas']
        datos = ambitos(web, empresa)
        bancos = de_la_cuenta(datos, lineas['bancos'].pk)
        assert (bancos['diferencia'], bancos['efecto'], bancos['codigo']) == (
            '5000.00', 'aceptada', 'detalle_incompleto_aceptado')
        assert de_la_cuenta(datos, lineas['proveedores'].pk)['efecto'] == 'aceptada'
        clientes = de_la_cuenta(datos, lineas['clientes'].pk)
        assert (clientes['diferencia'], clientes['estado']) == ('0.00', 'conciliada')
        assert clientes['causas'] == [{'codigo': 'vencimiento_faltante', 'cantidad': 2}]   # las facturas no traen vencimiento
        assert datos['contabilidad']['estado'] == 'parcial'
        with company_context(empresa):
            libro = list(LineaAsiento.objects.order_by('id').values_list('asiento_id', 'cuenta_id', 'debe', 'haber'))
            historia = list(EventoApertura.objects.order_by('id').values_list('id', flat=True))
        version = version_de(empresa, apertura)
        ac.auxiliar_de_banco(empresa, lineas['bancos'], '5000.00', saldo_extracto=Decimal('5000.00'),
                             fecha_extracto=date(2025, 12, 31))
        datos = ambitos(web, empresa)
        bancos = de_la_cuenta(datos, lineas['bancos'].pk)
        assert (bancos['diferencia'], bancos['estado'], bancos['efecto']) == ('0.00', 'conciliada', None)
        assert datos['bancos']['estado'] == 'conciliada'
        with company_context(empresa):
            assert list(LineaAsiento.objects.order_by('id').values_list('asiento_id', 'cuenta_id', 'debe', 'haber')) == libro
            assert list(EventoApertura.objects.order_by('id').values_list('id', flat=True)) == historia
            assert LineaApertura.objects.filter(apertura=apertura, incompleto_aceptado=True).count() == 2   # no se reescribe
        assert version_de(empresa, apertura) == version


# ---------------------------------------------------------------- causas «parcial» de la regla 8

class TestDatosQueFaltan:

    def test_vencimientos_de_la_cartera(self, web, empresa, cuentas):
        apertura = borrador(empresa, cuentas, [('clientes', '300.00', None), ('capital', None, '300.00')])
        aux = ac.auxiliar_de_cartera(empresa, linea(empresa, apertura, cuentas, 'clientes'), '300.00')
        cartera = ambitos(web, empresa)['cartera']
        assert (cartera['clientes']['estado'], codigos(cartera['causas_detalle'])) == ('parcial', [
            'vencimiento_faltante', 'sin_cuenta_declarada'])
        assert cartera['causas_detalle'][0] == {'codigo': 'vencimiento_faltante', 'cantidad': 1,
                                                'texto': 'Faltan los vencimientos de 1 documento(s) de clientes.'}
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(vencimiento=VENCE))
        assert ambitos(web, empresa)['cartera']['clientes']['estado'] == 'conciliada'

    def test_vinculo_roto_y_vinculo_que_no_concilia(self, web, empresa, cuentas, admin):
        """Tres facturas de 23: una vinculada a su cuenta por cobrar, que al corte debía 23 (concilia), otra a una cuenta que
        ya no existe (roto) y otra a una cuenta con un abono de 3 anterior al corte, que al corte debía 20 (no concilia,
        aunque la copia que se anotó al vincular diga 23)."""
        cliente = helpers.crear_cliente('cliente.cobertura', empresa, '0912345670', '0990000005')
        producto = helpers.crear_producto(empresa, 'COB03')
        cxc = []
        for _ in range(2):
            venta = helpers.crear_venta(empresa, cliente, admin, producto)
            cxc.append(en(empresa, lambda venta=venta: CtasCollect.objects.create(sale=venta, debt=Decimal('23.00'),
                                                                                 saldo=Decimal('23.00'))))
        cobro(empresa, cxc[1], '3.00', date(2025, 12, 15))
        apertura = borrador(empresa, cuentas, [('clientes', '69.00', None), ('capital', None, '69.00')])
        clientes = linea(empresa, apertura, cuentas, 'clientes')
        ac.auxiliar_de_cartera(empresa, clientes, '23.00', vencimiento=VENCE, cxc_id=cxc[0].pk,
                               vinculo_saldo_corte=Decimal('23.00'))
        ac.auxiliar_de_cartera(empresa, clientes, '23.00', vencimiento=VENCE, cxc_id=987_654_321)
        ac.auxiliar_de_cartera(empresa, clientes, '23.00', vencimiento=VENCE, cxc_id=cxc[1].pk,
                               vinculo_saldo_corte=Decimal('23.00'))
        datos = validar(web, empresa, apertura)
        entrada = de_la_cuenta(datos['cobertura'], clientes.pk)
        assert (entrada['diferencia'], entrada['estado']) == ('0.00', 'conciliada')
        assert entrada['causas'] == [{'codigo': 'vinculo_roto', 'cantidad': 1}, {'codigo': 'vinculo_no_concilia', 'cantidad': 1}]
        assert datos['cobertura']['cartera']['clientes']['estado'] == 'parcial'
        assert codigos(datos['cobertura']['cartera']['causas_detalle'])[:2] == ['vinculo_roto', 'vinculo_no_concilia']
        assert 'vinculo_roto' in codigos(datos['bloqueos'])   # el bloqueo es de apertura.evaluar; la cobertura lo explica

    def test_vinculo_que_no_concilia_se_mide_con_la_operacion_al_corte(self, web, empresa, cuentas, admin):
        """Regla 4: el saldo inicial se compara con el saldo de la cuenta en la aplicación al corte (saldos_operativos), no
        con la copia que se anotó al vincular. Un cobro y un pago anteriores al corte, registrados después de vincular, hacen
        que la cuenta por cobrar y la por pagar no concilien; corregidos en la operación (eran de enero), concilian otra
        vez, aunque la copia que se anotó al vincular sea otra."""
        from tests import ayuda_compras
        cliente = helpers.crear_cliente('cliente.cobertura.vivo', empresa, '0912345671', '0990000006')
        venta = helpers.crear_venta(empresa, cliente, admin, helpers.crear_producto(empresa, 'COB07'))
        cxc = en(empresa, lambda: CtasCollect.objects.create(sale=venta, debt=Decimal('23.00'), saldo=Decimal('23.00')))
        compra = ayuda_compras.compra_antigua(empresa, ayuda_compras.crear_proveedor(empresa), '50.00', credito=True,
                                              fecha=date(2025, 11, 30))
        cxp = en(empresa, lambda: DebtsPay.objects.get(purchase=compra))
        apertura = borrador(empresa, cuentas, [('clientes', '23.00', None), ('caja', '27.00', None),
                                               ('proveedores', None, '50.00')])
        ac.auxiliar_de_cartera(empresa, linea(empresa, apertura, cuentas, 'clientes'), '23.00', vencimiento=VENCE,
                               cxc_id=cxc.pk, vinculo_saldo_corte=Decimal('23.00'))
        ac.auxiliar_de_cartera(empresa, linea(empresa, apertura, cuentas, 'proveedores'), '50.00', vencimiento=VENCE,
                               cxp_id=cxp.pk, vinculo_saldo_corte=Decimal('50.00'))

        def cartera():
            datos = ambitos(web, empresa)['cartera']
            return ({lado: datos[lado]['estado'] for lado in ('clientes', 'proveedores')},
                    [(c['ambito'], c['causas']) for c in datos['cuentas']])
        conciliada = ({'clientes': 'conciliada', 'proveedores': 'conciliada'}, [('clientes', []), ('proveedores', [])])
        assert cartera() == conciliada
        abono = cobro(empresa, cxc, '3.00', date(2025, 12, 15))
        en(empresa, lambda: PaymentsDebtsPay.objects.create(debts_pay=cxp, valor=Decimal('10.00'), date_joined=date(2025, 12, 20)))
        cobro(empresa, cxc, '5.00', date(2026, 1, 5))   # posterior al corte: no cuenta
        no_concilia = [{'codigo': 'vinculo_no_concilia', 'cantidad': 1}]
        assert cartera() == ({'clientes': 'parcial', 'proveedores': 'parcial'},
                             [('clientes', no_concilia), ('proveedores', no_concilia)])
        en(empresa, lambda: PaymentsCtaCollect.objects.filter(pk=abono.pk).update(date_joined=date(2026, 1, 10)))
        en(empresa, lambda: PaymentsDebtsPay.objects.filter(debts_pay=cxp).update(date_joined=date(2026, 1, 12)))
        en(empresa, lambda: AuxiliarApertura.objects.filter(cxc_id=cxc.pk).update(vinculo_saldo_corte=Decimal('20.00')))
        assert cartera() == conciliada

    def test_extracto_del_banco(self, web, empresa, cuentas):
        """Regla 6: concilia cuando extracto + ingresos en tránsito − egresos pendientes = saldo en libros."""
        apertura = borrador(empresa, cuentas, [('bancos', '5000.00', None), ('capital', None, '5000.00')])
        aux = ac.auxiliar_de_banco(empresa, linea(empresa, apertura, cuentas, 'bancos'), '5000.00')

        def bancos():
            datos = ambitos(web, empresa)['bancos']
            return datos['estado'], codigos(datos['causas_detalle'])
        assert bancos() == ('parcial', ['extracto_faltante'])
        en(empresa, lambda: AuxiliarApertura.objects.filter(pk=aux.pk).update(saldo_extracto=Decimal('4800.00'),
                                                                             fecha_extracto=date(2025, 12, 31)))
        assert bancos() == ('parcial', ['extracto_no_concilia'])

        def partida(tipo, sentido, importe):
            with company_context(empresa):
                return PartidaBancoApertura.objects.create(auxiliar=aux, tipo=tipo, sentido=sentido, fecha=date(2025, 12, 30),
                                                           importe=Decimal(importe), creado_por_nombre='x')
        partida('deposito_transito', 'ingreso', '300.00')
        cheque = partida('cheque_pendiente', 'egreso', '100.00')
        assert bancos() == ('conciliada', [])
        en(empresa, lambda: PartidaBancoApertura.objects.filter(pk=cheque.pk).update(estado='anulada'))
        assert bancos() == ('parcial', ['extracto_no_concilia'])

    def test_saldo_inicial_del_kardex_anulado_o_reemplazado(self, web, empresa, cuentas):
        producto = helpers.crear_producto(empresa, 'COB04')

        def saldo_inicial(fecha):
            with company_context(empresa):
                return MovimientoManual.objects.create(clave=ac.clave('kardex'), producto=producto, tipo='saldo_inicial',
                                                       fecha=fecha, cantidad=10, costo_unitario=Decimal('200'),
                                                       documento='Apertura (ficticia)')
        apertura = borrador(empresa, cuentas, [('inventario', '2000.00', None), ('capital', None, '2000.00')])
        del_kardex = saldo_inicial(date(2026, 1, 1))
        ac.auxiliar_de_inventario(empresa, linea(empresa, apertura, cuentas, 'inventario'), producto, 10, '200',
                                  movimiento_kardex=del_kardex)

        def inventario():
            datos = ambitos(web, empresa)['inventario']
            return datos['estado'], datos['causas_detalle']
        assert inventario() == ('conciliada', [])
        posterior = saldo_inicial(date(2026, 3, 1))
        assert inventario() == ('parcial', [{'codigo': 'kardex_reemplazado', 'cantidad': 1, 'texto': cobertura.TEXTOS[
            'kardex_reemplazado'].format(n=1, nombre='inventario')}])
        en(empresa, lambda: MovimientoManual.objects.filter(pk=posterior.pk).update(anulado_en=timezone.now(),
                                                                                   motivo_anulacion='Prueba'))
        assert inventario() == ('conciliada', [])
        mismo_dia = saldo_inicial(date(2026, 1, 1))   # el mismo día y registrado después: también lo reemplaza
        assert inventario()[0] == 'parcial'
        en(empresa, lambda: MovimientoManual.objects.filter(pk=mismo_dia.pk).update(anulado_en=timezone.now(),
                                                                                   motivo_anulacion='Prueba'))
        en(empresa, lambda: MovimientoManual.objects.filter(pk=del_kardex.pk).update(anulado_en=timezone.now(),
                                                                                    motivo_anulacion='Prueba'))
        assert codigos(inventario()[1]) == ['kardex_reemplazado']   # anulado

    def test_kardex_reemplazado_cuenta_productos_y_no_almacenes(self, web, empresa, cuentas):
        """Un producto en dos almacenes (6 + 4) comparte su único saldo inicial del kardex (así lo deja el inventario
        inicial al confirmar): si otro posterior lo reemplaza, es un producto, no dos."""
        producto = helpers.crear_producto(empresa, 'COB06')
        apertura = borrador(empresa, cuentas, [('inventario', '2000.00', None), ('capital', None, '2000.00')])
        inventario = linea(empresa, apertura, cuentas, 'inventario')
        del_kardex = saldo_inicial_del_kardex(empresa, producto, date(2026, 1, 1))
        for almacen, cantidad in (('principal', 6), ('bodega norte', 4)):
            ac.auxiliar_de_inventario(empresa, inventario, producto, cantidad, '200', almacen=almacen,
                                      movimiento_kardex=del_kardex)
        assert ambitos(web, empresa)['inventario']['estado'] == 'conciliada'
        saldo_inicial_del_kardex(empresa, producto, date(2026, 3, 1))
        datos = ambitos(web, empresa)['inventario']
        assert datos['causas_detalle'] == [{'codigo': 'kardex_reemplazado', 'cantidad': 1, 'texto': cobertura.TEXTOS[
            'kardex_reemplazado'].format(n=1, nombre='inventario')}]
        assert datos['cuentas'][0]['causas'] == [{'codigo': 'kardex_reemplazado', 'cantidad': 1}]

    def test_sin_consultas_por_auxiliar(self, web, empresa, cuentas):
        """La cobertura no crece con los auxiliares: las mismas consultas con 3 que con 150 (con vínculos, extractos y
        saldos del kardex, que piden sus consultas condicionales)."""
        producto = helpers.crear_producto(empresa, 'COB05')

        def preparar(n):
            apertura = borrador(empresa, cuentas, [('clientes', f'{n * 10}.00', None), ('bancos', f'{n * 10}.00', None),
                                                   ('inventario', '200.00', None), ('capital', None, f'{n * 20 + 200}.00')])
            clientes, bancos = linea(empresa, apertura, cuentas, 'clientes'), linea(empresa, apertura, cuentas, 'bancos')
            for i in range(n):
                ac.auxiliar_de_cartera(empresa, clientes, '10.00', cxc_id=900_000 + i if i % 2 else None)
                ac.auxiliar_de_banco(empresa, bancos, '10.00', saldo_extracto=Decimal('10.00'), fecha_extracto=date(2025, 12, 31))
            with company_context(empresa):
                movimiento = MovimientoManual.objects.create(clave=ac.clave('kardex'), producto=producto, tipo='saldo_inicial',
                                                             fecha=date(2026, 1, 1), cantidad=1, costo_unitario=Decimal('200'),
                                                             documento='Apertura (ficticia)')
            ac.auxiliar_de_inventario(empresa, linea(empresa, apertura, cuentas, 'inventario'), producto, 1, '200',
                                      movimiento_kardex=movimiento)
            return apertura

        def contar():
            with CaptureQueriesContext(connection) as capturadas:
                datos = ambitos(web, empresa)
            return len(capturadas), datos
        pocas = preparar(3)
        n_pocas, _ = contar()
        with company_context(empresa):
            servicio.descartar(ac.peticion(ac.confirmador(empresa), empresa), pocas.pk,
                               {'version': Apertura.objects.get(pk=pocas.pk).version, 'motivo': 'Solo medía.'})
        preparar(150)
        n_muchas, datos = contar()
        assert datos['cartera']['clientes']['documentos'] == 150 and datos['bancos']['filas'] == 150
        assert n_muchas <= n_pocas, (n_pocas, n_muchas)


# ---------------------------------------------------------------- por mes

def confirmada_con_cartera(empresa, cuentas):
    return ac.apertura_con_cartera(empresa, cuentas)


class TestConsultaPorMes:

    def test_sin_inicio_responde_200(self, web, empresa):
        datos = leer(web, COBERTURA, empresa)
        assert list(datos) == ['anio', 'configuracion', 'ambitos', 'no_aplican', 'periodos', 'sin_cobertura', 'capacidades']
        assert (datos['anio'], datos['configuracion'], datos['periodos'], datos['sin_cobertura'], datos['no_aplican']) == (
            timezone.localdate().year, None, [], [], [])
        assert datos['ambitos']['contabilidad']['causas_detalle'][0]['codigo'] == 'inicio_sin_configurar'
        assert datos['capacidades'] == {'declarar': False, 'conciliar': False}
        rechazo(declarar(web, empresa), 409, 'datos_por_completar')
        assert en(empresa, CoberturaPeriodo.objects.count) == 0

    def test_forma_de_cada_mes_y_sus_hechos(self, web, empresa, cuentas):
        """Corte 31/12/2025: los meses de 2026 hasta el actual. Enero con un asiento manual, febrero con un cobro sin
        contabilizar, marzo con un documento destinado a reconstrucción y abril con un expediente con excepción."""
        hecha = confirmada_con_cartera(empresa, cuentas)
        factura = hecha['facturas'][0]
        ac.asiento_manual(empresa, [(cuentas['caja'], '100.00', '0'), (cuentas['capital'], '0', '100.00')],
                          fecha=date(2026, 1, 15), confirmado=True)
        ac.aplicacion(empresa, factura, '100.00', fecha=date(2026, 2, 10), contrapartida=cuentas['caja'])
        ac.aplicacion(empresa, factura, '50.00', fecha=date(2026, 4, 2), contrapartida=cuentas['caja'],
                      expediente='con_excepcion')
        with company_context(empresa):
            VinculoHistorico.objects.create(documento_importado_id=1, destino='reconstruccion', fecha_emision=date(2026, 3, 5),
                                            clave=ac.clave('historico'), decidido_por_nombre='x')
        hoy = timezone.localdate()
        datos = leer(web, COBERTURA, empresa)
        assert [p['mes'] for p in datos['periodos']] == [f'2026-{m:02d}' for m in range(1, hoy.month + 1)]
        assert datos['sin_cobertura'] == [p['mes'] for p in datos['periodos']]
        assert datos['configuracion']['fecha_corte'] == '2025-12-31'
        assert datos['capacidades'] == {'declarar': True, 'conciliar': True}
        enero = datos['periodos'][0]['ambitos']
        assert list(enero) == ['contabilidad', 'documentos', 'cartera', 'inventario', 'bancos']
        nulos = {'asientos_importados': None, 'lotes_sin_terminar': None, 'con_error': None}
        assert enero['cartera'] == {
            'estado': 'sin_cobertura', 'fuente_tipo': None, 'fuente': None, 'causas': [],
            'hechos': {'asientos': 1, 'aplicaciones_sin_contabilizar': 0, 'documentos_reconstruccion': 0,
                       **nulos, 'excepciones_pendientes': 0},
            'contradicen': [], 'declarado_por': None, 'declarado_en': None, 'version': None}
        assert list(enero['cartera']['hechos']) == list(cobertura.HECHOS_ORDEN)
        assert enero['contabilidad']['contradicen'] == ['motor_pendiente']   # en este bloque, todo mes posterior al corte
        hechos = [p['ambitos']['documentos']['hechos'] for p in datos['periodos'][:4]]
        assert [(h['asientos'], h['aplicaciones_sin_contabilizar'], h['documentos_reconstruccion'], h['excepciones_pendientes'])
                for h in hechos] == [(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 1, 0, 1)]
        febrero = datos['periodos'][1]['ambitos']
        assert febrero['cartera']['contradicen'] == ['aplicaciones_sin_contabilizar']
        assert febrero['inventario']['contradicen'] == []
        assert datos['periodos'][3]['ambitos']['contabilidad']['contradicen'] == [
            'aplicaciones_sin_contabilizar', 'excepciones_pendientes', 'motor_pendiente']
        # el año del corte no tiene meses posteriores al corte; un año que no se puede leer, 400
        assert leer(web, f'{COBERTURA}?anio=2025', empresa)['periodos'] == []
        for anio in ('25', 'dos mil', '1999', '2101'):
            assert rechazo(web.get(con_empresa(f'{COBERTURA}?anio={anio}', empresa)), 400, 'validacion')['errores'] == {
                'anio': [TP['anio']]}

    def test_no_aplican_con_quien_y_cuando(self, web, empresa, cuentas):
        en_revision(empresa, cuentas, [('caja', '100.00', None), ('capital', None, '100.00')],
                    ambitos_no_aplican=[{'ambito': 'inventario', 'nota': 'Presta servicios.'}])
        assert leer(web, COBERTURA, empresa)['no_aplican'] == [
            {'ambito': 'inventario', 'nota': 'Presta servicios.', 'declarado_por': None, 'declarado_en': None}]
        with company_context(empresa):
            apertura = Apertura.objects.get()
        ac.confirmar(empresa, apertura)
        declarado = leer(web, COBERTURA, empresa)['no_aplican'][0]
        assert (declarado['declarado_por'], bool(declarado['declarado_en'])) == (ac.confirmador(empresa).username, True)


class TestDeclarar:

    def test_declarar_y_volver_a_declarar(self, web, empresa, cuentas):
        confirmada_con_cartera(empresa, cuentas)
        respuesta = declarar(web, empresa, causas=['Falta registrar  el cobro de una factura'])
        assert respuesta.status_code == 200, respuesta.content
        datos = respuesta.json()
        assert list(datos) == ['mes', 'ambito', 'declaracion', 'periodo'] and (datos['mes'], datos['ambito']) == ('2026-02',
                                                                                                                 'cartera')
        declaracion = datos['declaracion']
        assert {k: declaracion[k] for k in ('estado', 'fuente_tipo', 'fuente', 'causas', 'declarado_por', 'version')} == {
            'estado': 'parcial', 'fuente_tipo': 'aplicacion', 'fuente': 'Cobros de la aplicación',
            'causas': ['Falta registrar el cobro de una factura'], 'declarado_por': 'propietario.a', 'version': 1}
        assert declaracion['declarado_en'] and datos['periodo']['ambitos']['cartera'] == declaracion
        assert datos['periodo']['ambitos']['bancos']['estado'] == 'sin_cobertura'
        consulta = leer(web, COBERTURA, empresa)
        assert consulta['periodos'][1]['ambitos']['cartera'] == declaracion
        assert '2026-02' not in consulta['sin_cobertura'] and '2026-01' in consulta['sin_cobertura']
        # en GET apertura/, la forma corta de siempre
        corto = leer(web, f'{API}apertura/', empresa)['cobertura']['periodos'][1]['ambitos']['cartera']
        assert corto == {'estado': 'parcial', 'fuente_tipo': 'aplicacion', 'declarado_por': 'propietario.a',
                         'declarado_en': declaracion['declarado_en']}
        # otra vez, con la versión leída: sube la versión y la auditoría guarda lo anterior
        respuesta = declarar(web, empresa, version=1, estado='conciliada', fuente_tipo='otra', fuente='Conciliación manual')
        assert respuesta.status_code == 200, respuesta.content
        assert (respuesta.json()['declaracion']['estado'], respuesta.json()['declaracion']['version']) == ('conciliada', 2)
        registros = list(AuditLog.objects.filter(company=empresa, action='cobertura_declarada').order_by('id')
                         .values_list('detail', flat=True))
        assert registros == [
            {'mes': '2026-02', 'ambito': 'cartera', 'estado': 'parcial', 'fuente_tipo': 'aplicacion', 'version': 1,
             'anterior': None},
            {'mes': '2026-02', 'ambito': 'cartera', 'estado': 'conciliada', 'fuente_tipo': 'otra', 'version': 2,
             'anterior': {'estado': 'parcial', 'fuente_tipo': 'aplicacion', 'version': 1}}]
        # con la versión vieja: 409 con el mes como quedó, y nada cambia
        cuerpo = rechazo(declarar(web, empresa, version=1, estado='pendiente'), 409, 'version')
        assert cuerpo['periodo']['ambitos']['cartera']['version'] == 2
        cuerpo = rechazo(declarar(web, empresa, version=0, estado='pendiente'), 409, 'version')
        with company_context(empresa):
            assert list(CoberturaPeriodo.objects.values_list('estado', 'version')) == [('conciliada', 2)]

    def test_conciliada_que_los_hechos_contradicen(self, web, empresa, cuentas):
        hecha = confirmada_con_cartera(empresa, cuentas)
        ac.aplicacion(empresa, hecha['facturas'][0], '100.00', fecha=date(2026, 2, 10), contrapartida=cuentas['caja'])
        cuerpo = rechazo(declarar(web, empresa, estado='conciliada'), 409, 'periodo_con_pendientes')
        assert (cuerpo['mes'], cuerpo['ambito'], cuerpo['contradicen']) == (
            '2026-02', 'cartera', ['aplicaciones_sin_contabilizar'])
        assert cuerpo['hechos']['aplicaciones_sin_contabilizar'] == 1
        assert cuerpo['causas_detalle'] == [{'codigo': 'aplicaciones_sin_contabilizar', 'cantidad': 1, 'texto': TP[
            'aplicaciones_sin_contabilizar'].format(n=1)}]
        assert cuerpo['error'].startswith('Lo registrado en 2026-02 contradice declarar la cartera conciliada:')
        assert en(empresa, CoberturaPeriodo.objects.count) == 0
        assert not AuditLog.objects.filter(company=empresa, action='cobertura_declarada').exists()
        # el inventario de ese mes no tiene nada que lo contradiga; la cartera de marzo tampoco
        assert declarar(web, empresa, estado='conciliada', ambito='inventario').status_code == 200
        assert declarar(web, empresa, estado='conciliada', mes='2026-03').status_code == 200
        # parcial sí se declara aunque haya pendientes
        assert declarar(web, empresa, estado='parcial').status_code == 200

    def test_la_contabilidad_no_se_concilia_mientras_el_motor_este_pendiente(self, web, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        cuerpo = rechazo(declarar(web, empresa, ambito='contabilidad', estado='conciliada', fuente_tipo='asientos_manuales'),
                         409, 'periodo_con_pendientes')
        assert cuerpo['contradicen'] == ['asientos', 'motor_pendiente']
        assert cuerpo['causas_detalle'][1]['texto'] == 'Los documentos de la operación todavía no se contabilizan.'
        assert declarar(web, empresa, ambito='contabilidad', estado='parcial').status_code == 200

    def test_fuente_de_asientos_sin_asientos(self, web, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        cuerpo = rechazo(declarar(web, empresa, ambito='bancos', estado='conciliada', mes='2026-01',
                                  fuente_tipo='asientos_manuales'), 409, 'periodo_con_pendientes')
        assert cuerpo['contradicen'] == ['asientos'] and cuerpo['hechos']['asientos'] == 0
        ac.asiento_manual(empresa, [(cuentas['caja'], '100.00', '0'), (cuentas['capital'], '0', '100.00')],
                          fecha=date(2026, 1, 15), confirmado=True)
        assert declarar(web, empresa, ambito='bancos', estado='conciliada', mes='2026-01',
                        fuente_tipo='asientos_manuales').status_code == 200

    def test_validacion(self, web, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)

        def errores(**datos):
            return rechazo(declarar(web, empresa, **datos), 400, 'validacion')['errores']
        # lo que hace falta para comparar (mes, ámbito y estado) se responde primero y solo
        assert errores(mes='2026/02', ambito='tributario', estado='no_aplica', fuente_tipo='x') == {
            'mes': [TP['mes']], 'ambito': [TP['ambito']], 'estado': [TP['estado']]}
        for mes in ('2026-13', '26-02', '', None, 202602):
            assert errores(mes=mes) == {'mes': [TP['mes']]}, mes
        # el mes que termina el mismo día del corte tampoco se declara, y el texto no dice que termine antes
        assert errores(mes='2025-12') == {'mes': [
            'El mes 2025-12 termina el día del corte (31/12/2025) o antes: lo que llega hasta el corte lo cubre la apertura.']}
        assert errores(mes='2025-11') == {'mes': [TP['mes_anterior_al_corte'].format(mes='2025-11', corte=date(2025, 12, 31))]}
        futuro = siguiente_mes(timezone.localdate())
        texto = f'{futuro.year}-{futuro.month:02d}'
        assert errores(mes=texto) == {'mes': [TP['mes_futuro'].format(mes=texto)]}
        # después, el resto a la vez
        assert errores(fuente_tipo='banco', fuente='x' * 201, causas='una', version='uno') == {
            'fuente_tipo': [TP['fuente_tipo']], 'fuente': [TP['fuente_larga']], 'causas': [TP['causas']],
            'version': [TP['version_falta']]}
        assert errores(causas=['bien', '', 'x' * 201, 'a\x00b', 7], fuente=5) == {
            'fuente': [TP['fuente']], 'causas.1': [TP['causa']], 'causas.2': [TP['causa_larga']],
            'causas.3': [TP['caracteres_de_control']], 'causas.4': [TP['causa']]}
        assert errores(causas=['c'] * 21) == {'causas': [TP['demasiadas_causas']]}
        cuerpo = {'mes': '2026-02', 'ambito': 'cartera', 'estado': 'parcial', 'fuente_tipo': 'aplicacion'}
        assert rechazo(enviar(web, COBERTURA, empresa, cuerpo), 400, 'validacion')['errores'] == {
            'version': [TP['version_falta']]}
        assert en(empresa, CoberturaPeriodo.objects.count) == 0
        # `version: null` es «todavía sin declarar», como 0
        assert enviar(web, COBERTURA, empresa, {**cuerpo, 'version': None}).status_code == 200

    def test_historial_declara_los_meses_del_rango(self, web, empresa, cuentas):
        creada(web, empresa, modalidad='historial', fecha_corte=None, historial_desde='2025-07-01',
               historial_hasta='2025-09-30')
        meses = [p['mes'] for p in leer(web, f'{COBERTURA}?anio=2025', empresa)['periodos']]
        assert meses == [f'2025-{m:02d}' for m in range(7, 13)]
        assert declarar(web, empresa, mes='2025-08', ambito='documentos', fuente_tipo='documentos_importados').status_code == 200
        assert rechazo(declarar(web, empresa, mes='2025-06'), 400, 'validacion')['errores'] == {
            'mes': [TP['mes_anterior_al_corte'].format(mes='2025-06', corte=date(2025, 6, 30))]}
        # sin el saldo anterior al rango confirmado, la contabilidad sigue pendiente y el mes se declara igual
        datos = leer(web, f'{COBERTURA}?anio=2025', empresa)
        assert datos['ambitos']['contabilidad']['causas_detalle'][0]['codigo'] == 'saldo_anterior_sin_confirmar'
        assert datos['periodos'][1]['ambitos']['documentos']['estado'] == 'parcial'


class TestAcceso:

    @pytest.mark.parametrize('rol, ver, declarar_, conciliar', [
        (ROLE_OWNER, True, True, True), (ROLE_ADMIN, True, True, True), (ROLE_ACCOUNTANT, True, True, True),
        (ROLE_READONLY, True, False, False), (ROLE_SELLER, False, False, False), (ROLE_CLIENT, False, False, False)])
    def test_matriz_de_los_seis_roles(self, client, empresa, cuentas, rol, ver, declarar_, conciliar):
        ac.apertura_confirmada(empresa, cuentas)
        entrar_como(client, empresa, rol)
        respuesta = client.get(con_empresa(COBERTURA, empresa))
        if ver:
            assert respuesta.status_code == 200 and respuesta.json()['capacidades'] == {'declarar': declarar_,
                                                                                         'conciliar': conciliar}
        else:
            assert respuesta.status_code == 403 and respuesta.json()['codigo'] == 'sin_permiso', respuesta.content
        respuesta = declarar(client, empresa, ambito='inventario')
        if declarar_:
            assert respuesta.status_code == 200, respuesta.content
        else:
            assert respuesta.status_code == 403, respuesta.content
        assert en(empresa, CoberturaPeriodo.objects.count) == (1 if declarar_ else 0)

    def test_conciliada_pide_ademas_confirmar(self, client, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        entrar_sin_confirmar(client, empresa)
        assert leer(client, COBERTURA, empresa)['capacidades'] == {'declarar': True, 'conciliar': False}
        cuerpo = rechazo(declarar(client, empresa, ambito='inventario', estado='conciliada'), 403, 'sin_permiso')
        assert cuerpo['permisos'] == ['change_confirmacion_apertura']
        assert declarar(client, empresa, ambito='inventario', estado='parcial').status_code == 200

    def test_cambiar_una_conciliada_pide_ademas_confirmar(self, web, empresa, cuentas):
        """Un mes que otra persona declaró `conciliada` solo lo cambia quien puede declararlo así: sin
        `change_confirmacion_apertura`, 403 y la conciliación sigue como estaba (`capacidades.conciliar` lo anuncia)."""
        from django.test import Client
        ac.apertura_confirmada(empresa, cuentas)
        respuesta = declarar(web, empresa, mes='2026-02', ambito='inventario', estado='conciliada')
        assert respuesta.status_code == 200 and respuesta.json()['declaracion']['version'] == 1, respuesta.content
        prepara = Client()
        entrar_sin_confirmar(prepara, empresa)
        for estado in ('pendiente', 'parcial'):
            cuerpo = rechazo(declarar(prepara, empresa, version=1, mes='2026-02', ambito='inventario', estado=estado), 403,
                             'sin_permiso')
            assert cuerpo['permisos'] == ['change_confirmacion_apertura']
        with company_context(empresa):
            assert list(CoberturaPeriodo.objects.values_list('estado', 'version', 'declarado_por_nombre')) == [
                ('conciliada', 1, 'propietario.a')]
        assert AuditLog.objects.filter(company=empresa, action='cobertura_declarada').count() == 1
        # con la versión vieja, primero el 409 de la versión (muestra cómo quedó el mes); el resto del año, sin cambios
        assert rechazo(declarar(prepara, empresa, version=0, mes='2026-02', ambito='inventario', estado='pendiente'), 409,
                       'version')['periodo']['ambitos']['inventario']['estado'] == 'conciliada'
        assert declarar(prepara, empresa, mes='2026-02', ambito='bancos', estado='parcial').status_code == 200
        # quien confirma sí la cambia
        respuesta = declarar(web, empresa, version=1, mes='2026-02', ambito='inventario', estado='parcial')
        assert respuesta.status_code == 200 and respuesta.json()['declaracion']['version'] == 2, respuesta.content
        assert declarar(prepara, empresa, version=2, mes='2026-02', ambito='inventario', estado='pendiente').status_code == 200

    def test_plan_vencido_solo_consulta(self, web, empresa, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        vencer(empresa)
        assert leer(web, COBERTURA, empresa)['capacidades'] == {'declarar': False, 'conciliar': False}
        assert declarar(web, empresa).status_code == 403
        assert en(empresa, CoberturaPeriodo.objects.count) == 0

    def test_pestana_de_otra_empresa_y_dos_empresas(self, client, empresa, empresa_b, admin, cuentas):
        ac.apertura_confirmada(empresa, cuentas)
        ac.apertura_confirmada(empresa_b, ac.plan_minimo(empresa_b))
        Membership.objects.create(user=admin, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        assert declarar(client, empresa, estado='parcial').status_code == 200
        # la pestaña de A, con la sesión ya en B, no lee ni escribe en B
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        rechazo(client.get(con_empresa(COBERTURA, empresa)), 409, 'empresa_cambiada')
        rechazo(declarar(client, empresa, ambito='bancos'), 409, 'empresa_cambiada')
        datos = leer(client, COBERTURA, empresa_b)
        assert datos['periodos'][1]['ambitos']['cartera']['estado'] == 'sin_cobertura'   # lo de A no se ve en B
        assert declarar(client, empresa_b, estado='pendiente').json()['declaracion']['version'] == 1   # ni le cuenta la versión
        with company_context(empresa):
            assert list(CoberturaPeriodo.objects.values_list('estado', 'version')) == [('parcial', 1)]
        with company_context(empresa_b):
            assert list(CoberturaPeriodo.objects.values_list('estado', 'version')) == [('pendiente', 1)]
