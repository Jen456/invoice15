"""Fábricas de prueba de la Parte E (paquete P12 del recorrido contable): ajustar, sustituir y reversar la apertura
confirmada por las rutas y con los servicios. Empiezan en las compartidas (tests/ayudas_contables.py, sección «recorrido»:
la apertura didáctica con su cartera) y en las de P1 y P4 (envíos de auxiliares y cobros con el servicio). Datos
ficticios (DEMOSTRACIÓN, OTRA-DEMO)."""
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from core.contabilidad import apertura as servicio
from core.contabilidad.models import (Apertura, AuxiliarApertura, Cuenta, EjercicioContable, LineaApertura, LineaAsiento,
                                      PeriodoContable)
from core.tenancy.context import company_context
from tests import ayudas_auxiliares as aa
from tests import ayudas_cartera
from tests import ayudas_contables as ac
from tests import helpers

API = '/contabilidad/api/apertura/'
CARTERA = f'{API}cartera/'
CORTE = date(2025, 12, 31)
MOTIVO = 'La factura de 2 000 se emitió por 1 800: corrección del saldo inicial.'

en, enviar, leer, rechazo, errores = aa.en, aa.enviar, aa.leer, aa.rechazo, aa.errores


def entrar(client, empresa, rol=None, nombre=None):
    from core.tenancy.models import ROLE_OWNER
    rol = rol or ROLE_OWNER
    usuario = helpers.crear_usuario(nombre or f'ajustes.{empresa.pk}.{rol.lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def version(empresa, apertura):
    return aa.version(empresa, apertura)


def releer(empresa, apertura):
    return en(empresa, lambda: Apertura.objects.get(pk=apertura.pk if hasattr(apertura, 'pk') else apertura))


# ---------------------------------------------------------------- escenas

def escena(empresa, cuentas, **campos):
    """La apertura didáctica confirmada con sus dos facturas de clientes (2 000 y 1 000): `ac.apertura_con_cartera`."""
    return ac.apertura_con_cartera(empresa, cuentas, **campos)


def cobrar(empresa, factura, cuentas, importe='500.00', fecha=date(2026, 1, 15), **campos):
    """Un cobro contra Bancos con el servicio de P4 (contabilizado). Devuelve el id de la aplicación."""
    cuerpo, _ = ayudas_cartera.registrar(empresa, factura, importe, cuentas['bancos'], fecha=fecha, **campos)
    return cuerpo['aplicacion']['id']


def periodo_cerrado(empresa, anio, mes):
    return en(empresa, lambda: PeriodoContable.objects.create(anio=anio, mes=mes, estado='cerrado', cerrado_en=timezone.now(),
                                                             cerrado_por_nombre=ac.AUTOR[1]))


def ejercicio_cerrado(empresa, anio):
    en(empresa, lambda: EjercicioContable.objects.filter(anio=anio).update(estado='cerrado', cerrado_en=timezone.now()))


def saldo_contable(empresa, cuenta):
    """Σ debe − Σ haber de todas las líneas del libro en la cuenta (el saldo de su mayor)."""
    fila = en(empresa, lambda: LineaAsiento.objects.filter(cuenta=cuenta).aggregate(d=Sum('debe'), h=Sum('haber')))
    return (fila['d'] or Decimal('0')) - (fila['h'] or Decimal('0'))


def relacionados(empresa, cuentas):
    """La cuenta 1.1.06 «Clientes relacionados» (de movimiento, con auxiliar de clientes)."""
    return en(empresa, lambda: Cuenta.objects.create(codigo='1.1.06', nombre='Clientes relacionados', tipo='movimiento',
                                                     clase='activo', auxiliar='cliente', padre=cuentas['activo']))


def forma(auxiliar, saldo=None):
    """Un documento de cartera con la forma del envío de los auxiliares (P1), con su mismo tercero y número."""
    return {'tercero': {'tipo_identificacion': auxiliar.tercero_tipo_identificacion,
                        'identificacion': auxiliar.tercero_identificacion, 'nombre': auxiliar.tercero_nombre},
            'documento': {'tipo': auxiliar.documento_tipo, 'numero': auxiliar.documento_numero},
            'saldo_inicial': saldo or f'{auxiliar.saldo_inicial:.2f}'}


def vigentes(empresa, apertura):
    return aa.vigentes(empresa, apertura)


def de_la_raiz(empresa, apertura, raiz):
    """El auxiliar vigente del linaje `raiz` en la apertura."""
    return en(empresa, lambda: AuxiliarApertura.objects.filter(apertura_id=apertura.pk, estado='vigente').filter(
        raiz_id=raiz).first() or AuxiliarApertura.objects.filter(apertura_id=apertura.pk, estado='vigente', pk=raiz).first())


# ---------------------------------------------------------------- ajuste

def cuerpo_de_ajuste(empresa, apertura, cuentas, factura, *, saldo='1800.00', diferencia='200.00', fecha='2026-02-10',
                     **extra):
    """El ajuste de C6-A, aceptación 9: la factura de 2 000 pasa a `saldo` (su sucesor, con `sucede_a`) y el asiento de
    ajuste lleva la diferencia de Clientes contra Resultados acumulados (la contrapartida la elige quien ajusta)."""
    datos = {'version': version(empresa, apertura), 'clave': ac.clave('ajuste'), 'motivo': MOTIVO, 'fecha': fecha,
             'lineas': [{'cuenta_id': cuentas['resultados'].pk, 'debe': diferencia, 'haber': None},
                        {'cuenta_id': cuentas['clientes'].pk, 'debe': None, 'haber': diferencia}],
             'auxiliares': {'agregar': [{'sucede_a': factura.pk, 'saldo_inicial': saldo}]}}
    datos.update(extra)
    return datos


def ajustar(client, empresa, apertura, datos):
    return enviar(client, f'{API}{apertura.pk}/ajustes/', empresa, datos)


def ajustada(client, empresa, apertura, datos):
    respuesta = ajustar(client, empresa, apertura, datos)
    assert respuesta.status_code == 201, respuesta.content
    return respuesta.json()


def reversar_ajuste(client, empresa, ajuste_id, **datos):
    return enviar(client, f'{API}ajustes/{ajuste_id}/reversar/', empresa,
                  {'clave': ac.clave('reverso-ajuste'), 'motivo': 'El ajuste se registró por error.', **datos})


# ---------------------------------------------------------------- sustitución y reverso

def sustituir(client, empresa, apertura, **datos):
    return enviar(client, f'{API}{apertura.pk}/sustituir/', empresa,
                  {'clave': ac.clave('sustituir'), 'motivo': 'Rehacer la apertura con el balance corregido.', **datos})


def sustituida(client, empresa, apertura, **datos):
    """Sustituir por la ruta (201). Devuelve la sustituta (borrador)."""
    respuesta = sustituir(client, empresa, apertura, **datos)
    assert respuesta.status_code == 201, respuesta.content
    return releer(empresa, respuesta.json()['apertura']['id'])


def mapear(empresa, apertura, filas):
    """Las líneas del borrador con mapear (captura directa del conjunto completo): `[(cuenta, debe, haber)]`."""
    usuario = ac.confirmador(empresa)
    with company_context(empresa):
        apertura = Apertura.objects.get(pk=apertura.pk)
        servicio.mapear(ac.peticion(usuario, empresa), apertura.pk, {'version': apertura.version, 'lineas': [
            {'cuenta_id': cuenta.pk, 'debe': debe, 'haber': haber} for cuenta, debe, haber in filas]})


def reemplazar(client, empresa, apertura, cuenta, auxiliares):
    """El detalle de la línea de `cuenta` del borrador, reemplazado con la ruta de P1 (`modo: reemplazar`)."""
    linea = ac.linea_de(empresa, apertura, cuenta)
    return aa.agregados(client, empresa, apertura, linea, auxiliares, modo='reemplazar')


def agregar(client, empresa, apertura, cuenta, auxiliares):
    linea = ac.linea_de(empresa, apertura, cuenta)
    return aa.agregados(client, empresa, apertura, linea, auxiliares)


def confirmar_sustituta(empresa, apertura, **kw):
    """La sustituta enviada a revisión y confirmada con los servicios (ac.confirmar: con un respaldo propio ficticio y las
    líneas incompletas aceptadas). Devuelve la apertura confirmada."""
    aa.enviar_a_revision(empresa, apertura)
    confirmada, _ = ac.confirmar(empresa, apertura, **kw)
    return confirmada


def reversar(client, empresa, apertura, **datos):
    if 'version' not in datos:
        datos['version'] = version(empresa, apertura)
    return enviar(client, f'{API}{apertura.pk}/reversar/', empresa, {
        'clave': ac.clave('reversar'), 'motivo': 'La empresa empezará con la reconstrucción histórica.', **datos})


def impacto(client, empresa, apertura):
    return leer(client, f'{API}{apertura.pk}/impacto/', empresa)


def lineas_de(empresa, apertura):
    return en(empresa, lambda: list(LineaApertura.objects.filter(apertura_id=apertura.pk).order_by('orden')))
