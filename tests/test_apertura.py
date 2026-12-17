"""Apertura contable: validar, enviar a revisión, devolver y confirmar (bloque 2 del cierre contable, Parte B, segunda
mitad; aceptaciones 1, 2, 7, 8 y 10 de C6-A §8): core/contabilidad/apertura.py (`evaluar`, `validar`, `enviar`, `devolver`,
`confirmar`) y sus rutas en vistas_apertura.py.

- aceptación 1: corte 31/12 y operaciones desde 01/01, exactamente un asiento de 10 000/10 000; la misma clave → `repetido`
  (también con la versión vieja: la clave va antes que la versión); otra clave → 409 `apertura_confirmada`;
- aceptación 2: importe pendiente, diferencia de 50 y cuenta de grupo bloquean, en validar, en enviar y al confirmar (la
  revalidación con el candado), sin asiento, sin cuenta nueva y sin línea añadida;
- aceptación 7: corte a mitad de año (nominales, nominales y línea de resultado, solo patrimonio, sin declarar, «no aplica»
  con y sin nota) y corte 31/12 con nominales (`ejercicio_sin_cerrar`); el 101 del año del corte, provisional;
- aceptación 8: dos empresas (404 cruzado), pestaña vieja, matriz de los seis roles en las cuatro rutas, `version` en cada
  envío, plan vencido y complemento cerrado;
- aceptación 10: confirmar no llama al SRI, no envía correo y no crea ningún documento; con el complemento cerrado la
  factura se sigue emitiendo;
- cada bloqueo de la regla 5 que este corte puede dar, en su orden, y cada advertencia; validar no escribe; enviar y
  devolver con su historia; sin saldos (sin asiento); historial; corte futuro; solapamiento; período cerrado; el inicio
  contable sincronizado; incompletos aceptados línea por línea; ámbitos congelados; una confirmada no se edita; el diario
  posterior al corte sigue provisional (`motor_pendiente`); confirmar no toca stock, cartera ni kardex; 5 000 líneas sin
  consultas por línea;
- el detalle de cada línea es el auxiliar que su cuenta declara mientras la apertura se prepara (también si la cuenta
  cambia en revisión, en los dos sentidos, o contradice un ámbito declarado «no aplica») y confirmar lo fija; lo declarado
  del resultado no contradice unas líneas sin resultado; un total que no cabe en un asiento bloquea antes de confirmar.

La seguridad por filas y las confirmaciones simultáneas van en tests/test_zz_apertura_concurrencia_pg.py. Datos ficticios."""
import json
from datetime import date
from decimal import Decimal

import pytest
from django.core import mail
from django.core.files.base import ContentFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import apertura as servicio
from core.contabilidad import construccion
from core.contabilidad import reportes
from core.contabilidad.models import (Apertura, Asiento, AuxiliarApertura, Cuenta, EventoApertura, InicioContable,
                                      LineaApertura, LineaAsiento, MovimientoManual, PeriodoContable, RespaldoApertura,
                                      SaldoCuentaMes, norma_codigo)
from core.pos.models import Client, CtasCollect, DebtsPay, Product, Purchase, Sale
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog)
from tests import ayudas_contables as ayudas
from tests import helpers
from tests import test_emision_sri as emision_sri
from tests.test_apertura_preparar import (API, CAPACIDADES, acciones, balance, creada, en, entrar_como, eventos, leer, linea,
                                          mapeada, plan_grande, rechazo, vencer)
from tests.test_apertura_preparar import cuentas, web   # noqa: F401 - fixtures
from tests.test_apertura_preparar import enviar as envio
from tests.test_emision_sri import p12, sri   # noqa: F401 - fixtures de la aceptación 10
from tests.test_firma_sri import CLAVE as CLAVE_FIRMA

pytestmark = pytest.mark.django_db

CORTE = date(2025, 12, 31)
MITAD = date(2026, 6, 30)   # corte a mitad de año (ya pasado: hoy es posterior)
TV = servicio.TEXTOS_VALIDACION


# ---------------------------------------------------------------- ayudas

def accion(client, empresa, apertura, que, **datos):
    return envio(client, f'{API}{apertura["id"]}/{que}/', empresa, datos)


def validar(client, empresa, apertura):
    respuesta = accion(client, empresa, apertura, 'validar', version=apertura['version'])
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def preparada(client, empresa, filas, *, cambios=None, **creacion):
    """Creada y mapeada (y, con `cambios`, con su encabezado cambiado) por las rutas: la apertura como la devuelve
    GET apertura/<id>/."""
    apertura = creada(client, empresa, **creacion)
    if filas:
        mapeada(client, empresa, apertura, filas)
    if cambios:
        version = leer(client, f'{API}{apertura["id"]}/', empresa)['apertura']['version']
        respuesta = envio(client, f'{API}{apertura["id"]}/', empresa, {'version': version, **cambios}, 'patch')
        assert respuesta.status_code == 200, respuesta.content
    return leer(client, f'{API}{apertura["id"]}/', empresa)['apertura']


def enviada(client, empresa, filas, **kw):
    apertura = preparada(client, empresa, filas, **kw)
    respuesta = accion(client, empresa, apertura, 'enviar', version=apertura['version'])
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()['apertura']


def respaldar(empresa, apertura_id):
    """Respuesta 3 de la propietaria (P14): confirmar una apertura con saldos exige un respaldo vigente o la excepción
    expresa. Si la apertura está en revisión (la única que se confirma), lleva saldos y no tiene ningún respaldo vigente,
    sube el PDF ficticio de las ayudas (no cambia su versión). La regla misma se prueba en tests/test_respaldo_exigido.py."""
    with company_context(empresa):
        fila = Apertura.objects.get(pk=apertura_id)
        falta = (fila.estado == 'en_revision' and not fila.sin_saldos
                 and not RespaldoApertura.objects.filter(apertura=fila, anulado_en__isnull=True).exists())
    if falta:
        ayudas.subir_respaldo(empresa, fila)


def confirmar(client, empresa, apertura, *, clave=None, aceptadas=(), respaldo=True, **extra):
    """POST confirmar. Con `respaldo` (por defecto), antes deja un respaldo vigente si falta (`respaldar`)."""
    if respaldo:
        respaldar(empresa, apertura['id'])
    datos = {'version': apertura['version'], 'clave': clave or ayudas.clave('confirmar'), 'revisado': True, 'nota': '',
             'incompletos_aceptados': list(aceptadas), **extra}
    return accion(client, empresa, apertura, 'confirmar', **datos)


def confirmada(client, empresa, apertura, **kw):
    respuesta = confirmar(client, empresa, apertura, **kw)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def codigos(lista):
    return [entrada['codigo'] for entrada in lista]


def asientos(empresa):
    return en(empresa, lambda: list(Asiento.objects.order_by('id').values_list('tipo', 'fecha', 'total_debe')))


def ids_de_lineas(empresa, apertura, *cuentas_):
    with company_context(empresa):
        return [LineaApertura.objects.get(apertura_id=apertura['id'], cuenta=c).pk for c in cuentas_]


def mitad_de_anio(cuentas, *extra):
    """Corte 30/06 con 1 000 de resultado en cuentas nominales: ventas 3 000 al haber y gastos 2 000 al debe."""
    return [linea(cuentas['caja'], '6000.00'), linea(cuentas['capital'], None, '5000.00'),
            linea(cuentas['ventas'], None, '3000.00'), linea(cuentas['gastos_generales'], '2000.00'), *extra]


def cambiar_auxiliar(client, empresa, cuenta, auxiliar):
    """PATCH /contabilidad/api/cuentas/<id>/ con el auxiliar (cuentas.modificar lo permite mientras la cuenta no tenga
    auxiliares vigentes ni líneas de asiento con tercero: también con la apertura en revisión)."""
    version = en(empresa, lambda: Cuenta.objects.get(pk=cuenta.pk).version)
    respuesta = envio(client, f'/contabilidad/api/cuentas/{cuenta.pk}/', empresa, {'version': version, 'auxiliar': auxiliar},
                      'patch')
    assert respuesta.status_code == 200, respuesta.content
    assert en(empresa, lambda: Cuenta.objects.get(pk=cuenta.pk).auxiliar) == auxiliar


def conteos_de_la_operacion(empresa):
    """Lo que confirmar nunca toca: documentos, cartera, kardex y stock."""
    with company_context(empresa):
        return {'ventas': Sale.objects.count(), 'compras': Purchase.objects.count(), 'cxc': CtasCollect.objects.count(),
                'cxp': DebtsPay.objects.count(), 'kardex': MovimientoManual.objects.count(),
                'stock': sorted(Product.objects.values_list('pk', 'stock')), 'clientes': Client.objects.count(),
                'cuentas': Cuenta.objects.count()}


# ---------------------------------------------------------------- aceptación 1

class TestAceptacion1:

    def test_un_solo_asiento_de_10000(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        assert apertura['estado'] == 'en_revision'
        datos = confirmada(web, empresa, apertura, clave='confirmar-apertura-1', nota='Revisada contra el balance firmado.')
        assert list(datos) == ['apertura', 'cobertura', 'repetido'] and datos['repetido'] is False
        asiento = en(empresa, Asiento.objects.get)
        assert datos['apertura'] == {
            'id': apertura['id'], 'version': apertura['version'] + 1, 'estado': 'confirmada', 'debe': '10000.00',
            'haber': '10000.00', 'diferencia': '0.00', 'revisado_por': 'propietario.a', 'confirmado_por': 'propietario.a',
            'confirmado_en': datos['apertura']['confirmado_en'],
            'asiento': {'id': asiento.pk, 'numero': '2025-000001', 'fecha': '2025-12-31', 'debe': '10000.00', 'haber': '10000.00'},
            'excepcion_respaldo': None}   # confirmada con respaldo (P14): sin excepción
        # regla 7: tipo apertura, en el corte, con su origen, una línea por línea de la apertura, sin tercero ni documento
        assert (asiento.tipo, asiento.fecha, asiento.origen_tipo, asiento.origen_id, asiento.evento, asiento.sellado) == (
            'apertura', CORTE, 'apertura', apertura['id'], 'confirmacion', True)
        assert en(empresa, lambda: list(LineaAsiento.objects.filter(asiento=asiento).order_by('orden').values_list(
            'cuenta_id', 'debe', 'haber', 'concepto', 'tercero_tipo', 'documento_tipo'))) == [
            (cuentas['caja'].pk, Decimal('10000.00'), Decimal('0.00'), 'Caja', '', ''),
            (cuentas['capital'].pk, Decimal('0.00'), Decimal('10000.00'), 'Capital social', '', '')]
        # los acumulados llevan la apertura en su columna propia, en el mes del corte
        assert en(empresa, lambda: list(SaldoCuentaMes.objects.order_by('cuenta_id').values_list(
            'cuenta_id', 'anio', 'mes', 'debe', 'apertura_debe', 'haber', 'apertura_haber'))) == [
            (cuentas['caja'].pk, 2025, 12, Decimal('10000.00'), Decimal('10000.00'), Decimal('0.00'), Decimal('0.00')),
            (cuentas['capital'].pk, 2025, 12, Decimal('0.00'), Decimal('0.00'), Decimal('10000.00'), Decimal('10000.00'))]
        # operaciones desde el día siguiente al corte; la cobertura de contabilidad queda conciliada
        inicio = en(empresa, InicioContable.objects.get)
        assert (inicio.fecha_corte, inicio.contabilidad_desde, inicio.operaciones_desde) == (CORTE, date(2026, 1, 1),
                                                                                            date(2026, 1, 1))
        assert datos['cobertura']['contabilidad'] == {'estado': 'conciliada', 'causas': [], 'causas_detalle': []}
        guardada = en(empresa, lambda: Apertura.objects.get(pk=apertura['id']))
        assert (guardada.nota_revision, guardada.clave_confirmacion, guardada.revisado_en is not None) == (
            'Revisada contra el balance firmado.', 'confirmar-apertura-1', True)

        # Doble clic: la misma clave (y la versión que ya no es la vigente) → el mismo cuerpo con `repetido`.
        otra_vez = confirmar(web, empresa, apertura, clave='confirmar-apertura-1')
        assert otra_vez.status_code == 200 and otra_vez.json() == {**datos, 'repetido': True}
        # Otra clave: ya está confirmada.
        rechazo(confirmar(web, empresa, apertura, clave='confirmar-apertura-2'), 409, 'apertura_confirmada')
        rechazo(confirmar(web, empresa, {**apertura, 'version': apertura['version'] + 1}, clave='confirmar-apertura-3'), 409,
                'apertura_confirmada')
        assert asientos(empresa) == [('apertura', CORTE, Decimal('10000.00'))]
        # historia y auditoría, una sola vez
        # (el respaldo ficticio que `confirmar` subió antes de confirmar: P14)
        assert eventos(empresa, apertura['id'])[-3:] == [('enviada_revision', 'borrador', 'en_revision'),
                                                         ('respaldo_subido', '', ''),
                                                         ('confirmada', 'en_revision', 'confirmada')]
        auditadas = acciones(empresa, 'apertura_confirmada')
        assert len(auditadas) == 1 and auditadas[0]['asiento'] == {'id': asiento.pk, 'numero': '2025-000001',
                                                                   'debe': '10000.00', 'haber': '10000.00'}

    def test_la_vista_de_la_empresa_despues_de_confirmar(self, web, empresa, cuentas):
        confirmada(web, empresa, enviada(web, empresa, balance(cuentas)))
        datos = leer(web, API, empresa)
        assert datos['apertura']['estado'] == 'confirmada' and datos['vigente']['asiento']['numero'] == '2025-000001'
        assert datos['apertura']['revisado_por'] == datos['apertura']['confirmado_por'] == 'propietario.a'
        etapa = web.get('/contabilidad/api/inicio/').json()['etapas']['apertura']
        assert etapa == {'estado': 'confirmada', 'fecha': '2025-12-31', 'causa': None}

    def test_con_la_ayuda_de_los_servicios(self, empresa, cuentas):
        """La ayuda 10 000/10 000 de las pruebas confirma con los servicios (crear → mapear → enviar → confirmar)."""
        inicio, apertura = ayudas.apertura_confirmada(empresa, cuentas)
        assert (apertura.estado, apertura.total_debe, inicio.fecha_corte) == ('confirmada', Decimal('10000.00'), CORTE)
        assert asientos(empresa) == [('apertura', CORTE, Decimal('10000.00'))]


# ---------------------------------------------------------------- aceptación 2

class TestAceptacion2:

    def nada_se_escribio(self, empresa, antes):
        assert asientos(empresa) == [] and conteos_de_la_operacion(empresa) == antes['operacion']
        assert en(empresa, LineaApertura.objects.count) == antes['lineas']

    def test_importe_pendiente(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, [linea(cuentas['caja'], '10000.00'), linea(cuentas['capital'], None, None)])
        antes = {'operacion': conteos_de_la_operacion(empresa), 'lineas': en(empresa, LineaApertura.objects.count)}
        datos = validar(web, empresa, apertura)
        assert datos['valida'] is False and codigos(datos['bloqueos']) == ['importe_pendiente']
        assert datos['bloqueos'][0]['lineas'] == ids_de_lineas(empresa, apertura, cuentas['capital'])
        assert datos['apertura']['debe'] is None   # una suma parcial no es el total
        cuerpo = rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'importe_pendiente')
        assert cuerpo['lineas'] == datos['bloqueos'][0]['lineas'] and codigos(cuerpo['bloqueos']) == ['importe_pendiente']
        assert set(cuerpo) >= {'apertura', 'valida', 'bloqueos', 'advertencias', 'ambitos_no_aplican', 'cobertura', 'reportes'}
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).estado) == 'borrador'
        self.nada_se_escribio(empresa, antes)

    def test_diferencia_de_50(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, [linea(cuentas['caja'], '10000.00'), linea(cuentas['capital'], None, '9950.00')])
        antes = {'operacion': conteos_de_la_operacion(empresa), 'lineas': en(empresa, LineaApertura.objects.count)}
        datos = validar(web, empresa, apertura)
        assert datos['bloqueos'] == [{'codigo': 'apertura_desbalanceada', 'texto': TV['apertura_desbalanceada'].format(
            debe='10000.00', haber='9950.00', diferencia='50.00'), 'debe': '10000.00', 'haber': '9950.00', 'diferencia': '50.00'}]
        cuerpo = rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'apertura_desbalanceada')
        assert cuerpo['diferencia'] == '50.00'
        self.nada_se_escribio(empresa, antes)

    def test_al_confirmar_se_revalida_con_el_candado(self, web, empresa, cuentas):
        """Lo que cambió después de enviar (aquí, escrito directamente en la base) se vuelve a comprobar al confirmar."""
        apertura = enviada(web, empresa, balance(cuentas))
        antes = {'operacion': conteos_de_la_operacion(empresa), 'lineas': en(empresa, LineaApertura.objects.count)}
        capital = ids_de_lineas(empresa, apertura, cuentas['capital'])[0]
        en(empresa, lambda: LineaApertura.objects.filter(pk=capital).update(haber=Decimal('9950.00')))
        cuerpo = rechazo(confirmar(web, empresa, apertura), 409, 'apertura_desbalanceada')
        assert cuerpo['diferencia'] == '50.00' and codigos(cuerpo['bloqueos']) == ['apertura_desbalanceada']
        assert 'advertencias' in cuerpo
        en(empresa, lambda: LineaApertura.objects.filter(pk=capital).update(haber=None, debe=None))
        rechazo(confirmar(web, empresa, apertura), 409, 'importe_pendiente')
        en(empresa, lambda: LineaApertura.objects.filter(pk=capital).update(haber=Decimal('10000.00'), debe=Decimal('0')))
        en(empresa, lambda: Cuenta.objects.filter(pk=cuentas['caja'].pk).update(tipo='grupo'))
        cuerpo = rechazo(confirmar(web, empresa, apertura), 409, 'cuenta_de_grupo')
        assert cuerpo['lineas'] == ids_de_lineas(empresa, apertura, cuentas['caja'])
        self.nada_se_escribio(empresa, antes)
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).estado) == 'en_revision'
        assert acciones(empresa, 'apertura_confirmada') == []


# ---------------------------------------------------------------- bloqueos de la regla 5 y advertencias

class TestBloqueos:

    def test_todos_a_la_vez_en_su_orden(self, web, empresa, cuentas):
        sin_clase = en(empresa, lambda: Cuenta.objects.create(codigo='1.1.90', nombre='Sin clase', tipo='movimiento'))
        inactiva = en(empresa, lambda: Cuenta.objects.create(codigo='1.1.91', nombre='Inactiva', tipo='movimiento',
                                                             clase='activo'))
        apertura = preparada(web, empresa, [linea(None, '5.00'), linea(sin_clase, '7.00'), linea(inactiva, None, None),
                                            linea(cuentas['capital'], None, '12.00')])
        en(empresa, lambda: Cuenta.objects.filter(pk=inactiva.pk).update(activa=False))
        datos = validar(web, empresa, apertura)
        assert codigos(datos['bloqueos']) == ['cuenta_sin_mapear', 'cuenta_inactiva', 'importe_pendiente', 'cuenta_sin_clase']
        assert [len(b['lineas']) for b in datos['bloqueos']] == [1, 1, 1, 1]
        assert datos['bloqueos'][0]['texto'] == TV['cuenta_sin_mapear'].format(n=1)

    def test_sin_lineas(self, web, empresa):
        apertura = preparada(web, empresa, [])
        assert codigos(validar(web, empresa, apertura)['bloqueos']) == ['sin_lineas']

    def test_detalle_que_no_concilia_y_vinculo_roto(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, [linea(cuentas['clientes'], '300.00'), linea(cuentas['capital'], None, '300.00')])
        clientes = ids_de_lineas(empresa, apertura, cuentas['clientes'])[0]
        with company_context(empresa):
            AuxiliarApertura.objects.create(
                apertura_id=apertura['id'], linea_id=clientes, cuenta=cuentas['clientes'], naturaleza='cliente',
                saldo_inicial=Decimal('400.00'), tercero_identificacion='0912345678', tercero_nombre='CLIENTE FICTICIO',
                documento_tipo='01', documento_numero='001-001-000000001', cxc_id=987_654_321, creado_por_nombre='x')
        datos = validar(web, empresa, apertura)
        assert codigos(datos['bloqueos']) == ['auxiliar_no_concilia', 'vinculo_roto']
        assert datos['bloqueos'][0]['lineas'] == [clientes] and len(datos['bloqueos'][1]['auxiliares']) == 1

    def test_detalle_de_otra_naturaleza_no_concilia(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, [linea(cuentas['clientes'], '300.00'), linea(cuentas['capital'], None, '300.00')])
        clientes = ids_de_lineas(empresa, apertura, cuentas['clientes'])[0]
        with company_context(empresa):
            AuxiliarApertura.objects.create(apertura_id=apertura['id'], linea_id=clientes, cuenta=cuentas['clientes'],
                                            naturaleza='banco', saldo_inicial=Decimal('100.00'), banco_nombre='BANCO',
                                            creado_por_nombre='x')
        assert codigos(validar(web, empresa, apertura)['bloqueos']) == ['auxiliar_no_concilia']

    def test_sin_saldos_con_lineas_se_contradice(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas), fuente='inicio_actividades', sin_saldos=True,
                             fuente_detalle='Empieza sus actividades el 01/01/2026.')
        assert codigos(validar(web, empresa, apertura)['bloqueos']) == ['sin_saldos_con_lineas']

    def test_corte_de_hoy_no_se_confirma(self, web, empresa, cuentas):
        """El corte de hoy se prepara, pero no se envía ni se confirma hasta que el día termine."""
        hoy = servicio.inicio_contable.hoy()
        apertura = preparada(web, empresa, balance(cuentas), fecha_corte=hoy.isoformat(),
                             cambios={'resultado_ejercicio': 'no_aplica'})
        assert validar(web, empresa, apertura)['bloqueos'] == [{
            'codigo': 'fecha_corte_futura', 'texto': TV['fecha_corte_futura'].format(fecha=hoy), 'fecha_corte': hoy.isoformat()}]
        rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'fecha_corte_futura')

    def test_solapamiento_y_periodo_cerrado_al_confirmar(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        # Después de enviar aparece un asiento ordinario anterior al corte (escrito sin el servicio) y un mes cerrado.
        ayudas.asiento_directo(empresa, [(cuentas['caja'], '5.00', '0'), (cuentas['ventas'], '0', '5.00')],
                               fecha=date(2025, 12, 20))
        en(empresa, lambda: PeriodoContable.objects.create(anio=2026, mes=2, estado='cerrado', cerrado_en=timezone.now(),
                                                           cerrado_por_nombre='x'))
        cuerpo = rechazo(confirmar(web, empresa, apertura), 409, 'rango_solapado')
        assert (cuerpo['asientos'], cuerpo['aplicaciones'], cuerpo['primera_fecha']) == (1, 0, '2025-12-20')
        assert codigos(cuerpo['bloqueos']) == ['rango_solapado', 'periodo_cerrado']
        assert cuerpo['bloqueos'][1]['periodos'] == ['2026-02']
        assert en(empresa, lambda: Asiento.objects.filter(tipo='apertura').count()) == 0

    def test_validar_no_escribe(self, web, empresa, cuentas):
        """Parte B: validar «no cambia la apertura, sus líneas ni sus auxiliares» (ni deja historia ni auditoría). Se
        compara la foto entera de las tres tablas, no solo los conteos y la versión: un validar que marcara las líneas
        con detalle como aceptadas, o que tocara un campo de la apertura sin subir la versión, también se ve."""
        apertura = preparada(web, empresa, [linea(cuentas['clientes'], '300.00'), linea(cuentas['capital'], None, '300.00')],
                             cambios={'ambitos_no_aplican': [{'ambito': 'activos', 'nota': 'No tiene activos fijos.'}]})
        with company_context(empresa):
            clientes = LineaApertura.objects.get(apertura_id=apertura['id'], cuenta=cuentas['clientes'])
            AuxiliarApertura.objects.create(apertura_id=apertura['id'], linea=clientes, cuenta=cuentas['clientes'],
                                            naturaleza='cliente', saldo_inicial=Decimal('100.00'), tercero_nombre='CLIENTE',
                                            creado_por_nombre='x')   # incompleto: validar lo advierte y no lo acepta

        def foto():
            with company_context(empresa):
                return {'apertura': list(Apertura.objects.filter(pk=apertura['id']).values()),
                        'lineas': list(LineaApertura.objects.filter(apertura_id=apertura['id']).order_by('id').values()),
                        'auxiliares': list(AuxiliarApertura.objects.filter(apertura_id=apertura['id']).order_by('id').values()),
                        'historia': list(EventoApertura.objects.order_by('id').values_list('id', flat=True)),
                        'auditoria': list(AuditLog.objects.filter(company=empresa).order_by('id').values_list('id', flat=True))}
        antes = foto()
        assert len(antes['lineas']) == 2 and len(antes['auxiliares']) == 1
        assert 'auxiliar_incompleto' in codigos(validar(web, empresa, apertura)['advertencias'])
        validar(web, empresa, apertura)
        assert foto() == antes
        assert leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']['version'] == apertura['version']

    def test_total_que_no_cabe_en_un_asiento(self, web, empresa, cuentas):
        """B2-AP-4: cada línea admite hasta 999 999 999 999,99, pero el asiento (16, 2) no pasa de 99 999 999 999 999,99 por
        lado (diario.TOTAL_MAX): validar y enviar lo dicen con `importe_total_excedido`, y confirmar lo revalida, en vez de
        fallar en diario.contabilizar con un 400 que no es un bloqueo."""
        from core.contabilidad import diario
        with company_context(empresa):
            Cuenta.objects.bulk_create(
                [Cuenta(company=empresa, codigo=f'{lado}.9.{i:03d}', codigo_norm=norma_codigo(f'{lado}.9.{i:03d}'),
                        nombre=f'Cuenta {lado}.{i}', tipo='movimiento', clase=clase, padre=cuentas[grupo])
                 for lado, clase, grupo in (('1', 'activo', 'activo'), ('2', 'pasivo', 'pasivo')) for i in range(101)])
            activos = list(Cuenta.objects.filter(codigo__startswith='1.9.').order_by('codigo'))
            pasivos = list(Cuenta.objects.filter(codigo__startswith='2.9.').order_by('codigo'))
        mayor = str(servicio.IMPORTE_MAX - servicio.CENTAVO)   # el mayor importe de una línea

        def filas(ultimo):
            return ([linea(c, mayor) for c in activos[:100]] + [linea(activos[100], ultimo)]
                    + [linea(c, None, mayor) for c in pasivos[:100]] + [linea(pasivos[100], None, ultimo)])
        # 100 × 999 999 999 999,99 + 0,99 = 99 999 999 999 999,99 por lado: cabe
        apertura = preparada(web, empresa, filas('0.99'))
        assert validar(web, empresa, apertura)['valida'] is True
        # un centavo más por lado ya no
        mapeada(web, empresa, apertura, filas('1.00'))
        apertura = leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']
        maximo = '99999999999999.99'
        assert str(diario.TOTAL_MAX - servicio.CENTAVO) == maximo
        textos = {'debe': '100000000000000.00', 'haber': '100000000000000.00', 'maximo': maximo}
        assert validar(web, empresa, apertura)['bloqueos'] == [{
            'codigo': 'importe_total_excedido', 'texto': TV['importe_total_excedido'].format(**textos), **textos}]
        cuerpo = rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'importe_total_excedido')
        assert (cuerpo['debe'], cuerpo['maximo']) == ('100000000000000.00', maximo)
        # Enviada con el total que cabe y crecida después (escrito en la base): confirmar lo revalida con el candado.
        mapeada(web, empresa, apertura, filas('0.99'))
        apertura = leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']
        enviada_ = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        with company_context(empresa):
            LineaApertura.objects.filter(apertura_id=apertura['id'], cuenta=activos[100]).update(debe=Decimal('1.00'))
            LineaApertura.objects.filter(apertura_id=apertura['id'], cuenta=pasivos[100]).update(haber=Decimal('1.00'))
        cuerpo = rechazo(confirmar(web, empresa, enviada_), 409, 'importe_total_excedido')
        assert codigos(cuerpo['bloqueos']) == ['importe_total_excedido']
        assert asientos(empresa) == []
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).estado) == 'en_revision'

    def test_la_forma_de_validar(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas))
        datos = validar(web, empresa, apertura)
        assert list(datos) == ['apertura', 'valida', 'bloqueos', 'advertencias', 'ambitos_no_aplican', 'cobertura', 'reportes']
        assert datos['valida'] is True and datos['bloqueos'] == [] and datos['apertura']['id'] == apertura['id']
        assert datos['cobertura']['contabilidad']['causas_detalle'][0]['codigo'] == 'apertura_sin_confirmar'
        assert [r['reporte'] for r in datos['reportes']] == ['estado_situacion', 'f104_f103_ats', 'resultado_anual_101']
        for reporte in datos['reportes']:
            assert list(reporte) == ['reporte', 'necesita', 'desde', 'hasta', 'provisional', 'causas', 'causas_detalle']
            assert reporte['provisional'] is True and 'apertura_sin_confirmar' in codigos(reporte['causas_detalle'])
        f104 = datos['reportes'][1]
        assert (f104['desde'], f104['hasta']) == ('2026-01-01', '2026-01-31')
        assert codigos(f104['causas_detalle']) == ['apertura_sin_confirmar', 'motor_pendiente']
        # el 101 del año del corte 31/12 no pasa del corte: solo le falta la apertura
        assert codigos(datos['reportes'][2]['causas_detalle']) == ['apertura_sin_confirmar']


class TestAdvertencias:

    def test_detalle_tributario_y_ambitos_sin_cuenta(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, [linea(cuentas['clientes'], '300.00'), linea(cuentas['capital'], None, '300.00')],
                             cambios={'ambitos_no_aplican': [{'ambito': 'activos', 'nota': 'No tiene activos fijos.'}]})
        datos = validar(web, empresa, apertura)
        assert datos['valida'] is True   # el detalle incompleto no impide enviar: se acepta al confirmar
        clientes = ids_de_lineas(empresa, apertura, cuentas['clientes'])[0]
        assert datos['advertencias'][0] == {'codigo': 'auxiliar_incompleto', 'texto': TV['detalle_incompleto'].format(
            codigo='1.1.03', detallado='0.00', importe='300.00'), 'linea_id': clientes}
        sin_cuenta = [a['ambito'] for a in datos['advertencias'] if a['codigo'] == 'sin_cuenta_declarada']
        assert sin_cuenta == ['proveedores', 'inventario', 'bancos', 'tributario']   # activos: declarado que no aplica
        assert 'tributario_sin_saldos' in codigos(datos['advertencias'])
        assert datos['ambitos_no_aplican'] == [{'ambito': 'activos', 'nota': 'No tiene activos fijos.'}]

    def test_cartera_operativa_anterior_al_corte(self, web, empresa, cuentas, admin):
        cliente = helpers.crear_cliente('cliente.apertura', empresa, '0912345678', '0990000003')
        producto = helpers.crear_producto(empresa, 'AP01')
        venta = helpers.crear_venta(empresa, cliente, admin, producto)
        with company_context(empresa):
            Sale.objects.filter(pk=venta.pk).update(emission_date=date(2025, 11, 30))
            CtasCollect.objects.create(sale=venta, debt=Decimal('23.00'), saldo=Decimal('23.00'), date_joined=date(2025, 11, 30))
        apertura = preparada(web, empresa, balance(cuentas))
        aviso = next(a for a in validar(web, empresa, apertura)['advertencias']
                     if a['codigo'] == 'cartera_operativa_anterior_al_corte')
        assert aviso['documentos'] == {'cuentas_por_cobrar': 1, 'cuentas_por_pagar': 0}
        # una cuenta de un documento posterior al corte no cuenta
        en(empresa, lambda: Sale.objects.filter(pk=venta.pk).update(emission_date=date(2026, 1, 2)))
        assert 'cartera_operativa_anterior_al_corte' not in codigos(validar(web, empresa, apertura)['advertencias'])


# ---------------------------------------------------------------- el detalle de cada línea es el de su cuenta

class TestDetalleDeLaCuenta:
    """B2-AP-1: `detalle` es la copia de `cuenta.auxiliar` tomada al mapear, y el auxiliar de la cuenta puede cambiar después
    (cuentas.modificar lo permite sin auxiliares vigentes ni líneas con tercero), también con la apertura en revisión.
    Mientras se prepara, validar, enviar, confirmar, la cobertura, la lista de líneas, el PATCH de los ámbitos y el aviso
    del registro miran la cuenta; confirmar fija la copia con el candado tomado. Antes se confirmaba con la copia vieja:
    sin aceptar una línea cuya cuenta declara detalle, o pidiendo aceptar una que ya no lo declara.

    Después de confirmar (P8, decisión C5) el auxiliar sigue pudiendo cambiar con las mismas condiciones (409
    `cuenta_con_detalle` con auxiliares vigentes o líneas con tercero), pero no en silencio: un evento
    `auxiliar_de_cuenta_cambiado` en la apertura confirmada (quién, cuándo, antes, después, el detalle fijado y el motivo
    opcional) en la misma transacción que el cambio, el aviso `apertura_conserva_detalle` en el PATCH, `detalle_difiere` y
    `auxiliar_de_la_cuenta` en su lista de líneas y el aviso `detalle_distinto_de_la_cuenta` en capacidades. Nada escrito
    cambia: ni la apertura (tampoco su versión), ni sus líneas o auxiliares, ni el asiento inicial, ni los posteriores, ni
    los acumulados. Adoptar el auxiliar nuevo en la apertura es una sustitución (Parte E, P12). Con detalle, el auxiliar
    sí cambia hacia la naturaleza de todo ese detalle (REV-P8-1): la línea confirmada sigue admitiendo el de su copia aunque
    la cuenta lo haya dejado, y la cuenta tiene que poder volver a él."""

    def test_la_cuenta_declara_auxiliar_en_revision(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        cambiar_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        datos = validar(web, empresa, apertura)
        assert {'codigo': 'auxiliar_incompleto', 'texto': TV['detalle_incompleto'].format(
            codigo='1.1.01', detallado='0.00', importe='10000.00'), 'linea_id': caja} in datos['advertencias']
        sin_cuenta = [a['ambito'] for a in datos['advertencias'] if a['codigo'] == 'sin_cuenta_declarada']
        assert 'clientes' not in sin_cuenta
        clientes = {'estado': 'pendiente', 'cuenta': '10000.00', 'detallado': '0.00', 'documentos': 0}
        assert datos['cobertura']['cartera']['clientes'] == clientes
        # para confirmar hay que aceptarla (contrato §6.5, regla 8)
        assert rechazo(confirmar(web, empresa, apertura), 409, 'auxiliar_incompleto')['lineas'] == [caja]
        datos = confirmada(web, empresa, apertura, aceptadas=[caja])
        guardada = en(empresa, lambda: LineaApertura.objects.get(pk=caja))
        assert (guardada.detalle, guardada.incompleto_aceptado) == ('cliente', True)
        assert datos['cobertura']['contabilidad']['estado'] == 'parcial'
        assert datos['cobertura']['cartera']['clientes'] == clientes
        confirmacion = en(empresa, lambda: EventoApertura.objects.get(apertura_id=apertura['id'], accion='confirmada').detalle)
        assert confirmacion['detalle_fijado'] == [{'linea_id': caja, 'anterior': '', 'nuevo': 'cliente'}]
        assert confirmacion['incompletos_aceptados'] == [caja]

    def test_la_cuenta_deja_de_declarar_auxiliar_en_revision(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, [linea(cuentas['clientes'], '10000.00'), linea(cuentas['capital'], None, '10000.00')])
        clientes = ids_de_lineas(empresa, apertura, cuentas['clientes'])[0]
        cambiar_auxiliar(web, empresa, cuentas['clientes'], '')
        assert 'auxiliar_incompleto' not in codigos(validar(web, empresa, apertura)['advertencias'])
        cuerpo = rechazo(confirmar(web, empresa, apertura, aceptadas=[clientes]), 409, 'auxiliar_incompleto')
        assert (cuerpo['lineas'], cuerpo['sobran']) == ([], [clientes])
        datos = confirmada(web, empresa, apertura)
        guardada = en(empresa, lambda: LineaApertura.objects.get(pk=clientes))
        assert (guardada.detalle, guardada.incompleto_aceptado) == ('', False)
        assert datos['cobertura']['contabilidad']['estado'] == 'conciliada'
        assert datos['cobertura']['cartera']['clientes'] == {'estado': 'pendiente', 'cuenta': None, 'detallado': None,
                                                              'documentos': 0}
        assert en(empresa, lambda: EventoApertura.objects.get(apertura_id=apertura['id'], accion='confirmada').detalle)[
            'detalle_fijado'] == [{'linea_id': clientes, 'anterior': 'cliente', 'nuevo': ''}]

    def test_el_ambito_que_no_aplica_y_la_cuenta_que_lo_contradice(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas), cambios={'ambitos_no_aplican': [
            {'ambito': 'clientes', 'nota': 'No vende a crédito.'}]})
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        cambiar_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        bloqueo = {'codigo': 'cuenta_no_aplica', 'texto': TV['cuenta_no_aplica'].format(n=1, ambitos='clientes'),
                   'lineas': [caja], 'ambitos': ['clientes']}
        assert validar(web, empresa, apertura)['bloqueos'] == [bloqueo]
        cuerpo = rechazo(confirmar(web, empresa, apertura, aceptadas=[caja]), 409, 'cuenta_no_aplica')
        assert (cuerpo['lineas'], cuerpo['ambitos'], codigos(cuerpo['bloqueos'])) == ([caja], ['clientes'], ['cuenta_no_aplica'])
        assert asientos(empresa) == []
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).ambitos_no_aplican) == [
            {'ambito': 'clientes', 'nota': 'No vende a crédito.'}]   # nada congelado
        # sin el auxiliar, la declaración vale y se confirma
        cambiar_auxiliar(web, empresa, cuentas['caja'], '')
        datos = confirmada(web, empresa, apertura)
        assert datos['cobertura']['cartera']['clientes']['estado'] == 'no_aplica'

    def test_en_borrador_sin_volver_a_mapear(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas))
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        cambiar_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        # el PATCH de los ámbitos mira la cuenta, como mapear
        no_aplica = {'version': apertura['version'], 'ambitos_no_aplican': [{'ambito': 'clientes', 'nota': 'No aplica.'}]}
        assert rechazo(envio(web, f'{API}{apertura["id"]}/', empresa, no_aplica, 'patch'), 400, 'validacion')['errores'] == {
            'ambitos_no_aplican.0.ambito': [servicio.TEXTOS['ambito_con_cuentas']]}
        # la lista de líneas, la cobertura de la empresa y el aviso del registro, también
        lista = {l['id']: l for l in leer(web, f'{API}{apertura["id"]}/lineas/', empresa)['lineas']}
        assert (lista[caja]['detalle'], lista[caja]['auxiliares']['estado']) == ('cliente', 'sin_detalle')
        assert leer(web, API, empresa)['cobertura']['cartera']['clientes'] == {
            'estado': 'pendiente', 'cuenta': '10000.00', 'detallado': '0.00', 'documentos': 0}
        avisos = {a['codigo']: a for a in web.get(CAPACIDADES).json()['funciones']['apertura']['avisos']}
        assert avisos['auxiliares_incompletos']['cantidad'] == 1
        # declarado antes de que la cuenta cambie: enviar lo bloquea
        cambiar_auxiliar(web, empresa, cuentas['caja'], '')
        assert envio(web, f'{API}{apertura["id"]}/', empresa, no_aplica, 'patch').status_code == 200
        cambiar_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        cuerpo = rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version'] + 1), 409, 'cuenta_no_aplica')
        assert cuerpo['lineas'] == [caja]
        assert en(empresa, lambda: LineaApertura.objects.get(pk=caja).detalle) == ''   # validar y enviar no escriben

    def test_confirmada_vale_lo_que_se_fijo(self, web, empresa, cuentas):
        """Después de confirmar, la Parte A deja cambiar el auxiliar (sin auxiliares vigentes): la apertura confirmada no
        cambia, y su lista de líneas y su cobertura siguen con el detalle fijado al confirmar."""
        apertura = enviada(web, empresa, balance(cuentas))
        confirmada(web, empresa, apertura)
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        cambiar_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        lista = {l['id']: l for l in leer(web, f'{API}{apertura["id"]}/lineas/', empresa)['lineas']}
        assert (lista[caja]['detalle'], lista[caja]['auxiliares']['estado']) == ('', 'sin_declarar')
        assert leer(web, API, empresa)['cobertura']['cartera']['clientes']['cuenta'] is None
        assert 'auxiliares_incompletos' not in {a['codigo'] for a in web.get(CAPACIDADES).json()['funciones']['apertura']['avisos']}

    # ------------------------------------------------ P8: el auxiliar de una cuenta después de confirmar (decisión C5)

    @staticmethod
    def patch_auxiliar(client, empresa, cuenta, auxiliar, version=None, **extra):
        """PATCH /contabilidad/api/cuentas/<id>/ con el auxiliar (y lo que venga en `extra`, como `motivo`), con la versión
        que la cuenta tiene ahora en su empresa si no se pasa otra. Devuelve la respuesta, sin comprobarla."""
        if version is None:
            version = en(cuenta.company, lambda: Cuenta.objects.get(pk=cuenta.pk).version)
        return envio(client, f'/contabilidad/api/cuentas/{cuenta.pk}/', empresa,
                     {'version': version, 'auxiliar': auxiliar, **extra}, 'patch')

    @staticmethod
    def rastros(empresa, apertura_id=None):
        """El `detalle` de los eventos `auxiliar_de_cuenta_cambiado` de la empresa (de esa apertura, si se pasa), en orden."""
        def leer_rastros():
            filas = EventoApertura.objects.filter(accion='auxiliar_de_cuenta_cambiado').order_by('id')
            if apertura_id is not None:
                filas = filas.filter(apertura_id=apertura_id)
            return list(filas.values_list('detalle', flat=True))
        return en(empresa, leer_rastros)

    @staticmethod
    def avisos(client):
        return {a['codigo']: a for a in client.get(CAPACIDADES).json()['funciones']['apertura']['avisos']}

    @staticmethod
    def foto_del_libro(empresa):
        """Todo lo escrito que un cambio del auxiliar no debe tocar, fila por fila y campo por campo."""
        from core.contabilidad.models import AplicacionAuxiliar, Contabilizacion
        modelos = (Apertura, LineaApertura, AuxiliarApertura, AplicacionAuxiliar, Contabilizacion, Asiento, LineaAsiento,
                   SaldoCuentaMes)
        return en(empresa, lambda: {m.__name__: list(m.objects.order_by('id').values()) for m in modelos})

    def test_cambio_tras_confirmar_deja_rastro_y_aviso(self, web, empresa, cuentas, admin):
        """Quién, cuándo, antes, después y motivo, en la historia de la apertura confirmada; el PATCH lo avisa; la apertura
        no cambia (tampoco su versión) y la auditoría de siempre se conserva, con el motivo."""
        from datetime import datetime

        from core.contabilidad import cuentas as plan
        apertura = enviada(web, empresa, balance(cuentas))
        confirmada(web, empresa, apertura)
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        antes = leer(web, f'{API}{apertura["id"]}/', empresa)
        respuesta = self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente', motivo='  La caja chica   pasa a clientes. ')
        assert respuesta.status_code == 200, respuesta.content
        cuerpo = respuesta.json()
        assert (cuerpo['cuenta']['auxiliar'], cuerpo['cuenta']['version']) == ('cliente', 2)
        assert cuerpo['avisos'] == [{
            'codigo': 'apertura_conserva_detalle',
            'texto': plan.TEXTOS['apertura_conserva_detalle'].format(fijado='sin auxiliar', nuevo='clientes'),
            'apertura_id': apertura['id'], 'linea_id': caja, 'detalle_fijado': ''}]
        despues = leer(web, f'{API}{apertura["id"]}/', empresa)
        assert (despues['apertura'], despues['archivos'], despues['ajustes']) == (
            antes['apertura'], antes['archivos'], antes['ajustes'])   # la apertura no cambió: ni su versión
        assert despues['historial'][:-1] == antes['historial']
        rastro = despues['historial'][-1]
        assert datetime.fromisoformat(rastro['fecha']) >= datetime.fromisoformat(antes['historial'][-1]['fecha'])   # cuándo
        assert {k: v for k, v in rastro.items() if k != 'fecha'} == {
            'accion': 'auxiliar_de_cuenta_cambiado', 'de_estado': '', 'a_estado': '', 'usuario': admin.username,
            'detalle': {'cuenta_id': cuentas['caja'].pk, 'codigo': '1.1.01', 'linea_id': caja, 'anterior': '',
                        'nuevo': 'cliente', 'detalle_fijado': '', 'difiere': True, 'version_cuenta': 2,
                        'motivo': 'La caja chica pasa a clientes.'}}
        registro = AuditLog.objects.filter(company=empresa, action='cuenta_modificada').latest('id')
        assert (registro.user, registro.detail) == (admin, {
            'cuenta': cuentas['caja'].pk, 'codigo': '1.1.01', 'version': 2, 'cambios': {'auxiliar': ['', 'cliente']},
            'motivo': 'La caja chica pasa a clientes.'})

    def test_cambio_tras_confirmar_no_reescribe_nada(self, web, empresa, cuentas):
        """La apertura didáctica con su cartera, confirmada, y un cobro posterior ya en el libro: quitar el auxiliar de
        Bancos (sin auxiliares ni líneas con tercero: se puede) no cambia ni una fila de la apertura, de sus auxiliares,
        de los cobros y sus expedientes, del asiento inicial, del asiento posterior ni de los acumulados."""
        datos = ayudas.apertura_con_cartera(empresa, cuentas)
        ayudas.cobro_contabilizado(empresa, datos['facturas'][0], '500.00', cuentas['bancos'])
        foto = self.foto_del_libro(empresa)
        assert [len(foto[m]) for m in ('Asiento', 'LineaAsiento', 'AuxiliarApertura', 'AplicacionAuxiliar')] == [2, 8, 2, 1]
        respuesta = self.patch_auxiliar(web, empresa, cuentas['bancos'], '', motivo='Bancos se lleva sin detalle.')
        assert respuesta.status_code == 200, respuesta.content
        assert [a['detalle_fijado'] for a in respuesta.json()['avisos']] == ['banco']
        assert self.foto_del_libro(empresa) == foto
        for anio in (2025, 2026):   # el asiento inicial (corte 31/12/2025) y el cobro (10/01/2026)
            integridad = leer(web, f'/contabilidad/api/integridad/?anio={anio}', empresa)
            assert integridad['asientos'] == 1 and all(c['ok'] for c in integridad['comprobaciones']), integridad

    def test_la_lista_de_lineas_y_los_avisos_dicen_que_difiere(self, web, empresa, cuentas):
        from core.contabilidad import cuentas as plan
        apertura = enviada(web, empresa, balance(cuentas))
        confirmada(web, empresa, apertura)
        caja, capital = ids_de_lineas(empresa, apertura, cuentas['caja'], cuentas['capital'])
        ruta = f'{API}{apertura["id"]}/lineas/'
        antes = {l['id']: l for l in leer(web, ruta, empresa)['lineas']}
        assert [(antes[i]['auxiliar_de_la_cuenta'], antes[i]['detalle_difiere']) for i in (caja, capital)] == [
            ('', False), ('', False)]
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)
        assert self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente').status_code == 200
        despues = {l['id']: l for l in leer(web, ruta, empresa)['lineas']}
        assert (despues[caja]['detalle'], despues[caja]['auxiliar_de_la_cuenta'], despues[caja]['detalle_difiere']) == (
            '', 'cliente', True)

        def sin_lo_nuevo(lineas):
            return {i: {k: v for k, v in l.items() if k not in ('auxiliar_de_la_cuenta', 'detalle_difiere')}
                    for i, l in lineas.items()}
        assert sin_lo_nuevo(despues) == sin_lo_nuevo(antes)   # la línea sigue con su detalle fijado y su estado
        assert despues[capital] == antes[capital]
        assert self.avisos(web)['detalle_distinto_de_la_cuenta'] == {
            'codigo': 'detalle_distinto_de_la_cuenta', 'texto': plan.TEXTOS['detalle_distinto_de_la_cuenta'].format(n=1),
            'cantidad': 1, 'url': '/contabilidad/apertura/', 'decision': None,
            'recurso': {'tipo': 'apertura', 'id': apertura['id'], 'api': f'/contabilidad/api/apertura/{apertura["id"]}/lineas/'}}
        # volver al auxiliar fijado también deja su rastro (sin divergencia, sin aviso) y la lista vuelve a ser la de antes
        vuelta = self.patch_auxiliar(web, empresa, cuentas['caja'], '')
        assert vuelta.status_code == 200 and 'avisos' not in vuelta.json()
        rastros = self.rastros(empresa, apertura['id'])
        assert [(d['anterior'], d['nuevo'], d['difiere'], d['version_cuenta']) for d in rastros] == [
            ('', 'cliente', True, 2), ('cliente', '', False, 3)]
        assert {l['id']: l for l in leer(web, ruta, empresa)['lineas']} == antes
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)

    def test_el_aviso_cuenta_las_cuentas_distintas(self, web, empresa, cuentas):
        """REV-P8-2: el aviso de capacidades dice cuántas líneas de la apertura confirmada difieren de su cuenta (el texto
        con esa cantidad) y baja cuando una vuelve a coincidir."""
        from core.contabilidad import cuentas as plan
        apertura = enviada(web, empresa, balance(cuentas))
        confirmada(web, empresa, apertura)
        assert self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente').status_code == 200
        assert self.patch_auxiliar(web, empresa, cuentas['capital'], 'tributario').status_code == 200
        aviso = self.avisos(web)['detalle_distinto_de_la_cuenta']
        assert (aviso['cantidad'], aviso['texto']) == (2, plan.TEXTOS['detalle_distinto_de_la_cuenta'].format(n=2))
        assert self.patch_auxiliar(web, empresa, cuentas['capital'], '').status_code == 200
        aviso = self.avisos(web)['detalle_distinto_de_la_cuenta']
        assert (aviso['cantidad'], aviso['texto']) == (1, plan.TEXTOS['detalle_distinto_de_la_cuenta'].format(n=1))

    def test_sin_apertura_confirmada_que_la_tenga_no_hay_rastro(self, web, empresa, cuentas):
        """En borrador y en revisión el cambio sigue como siempre (vale el auxiliar de la cuenta: sin evento, sin aviso y
        la línea con su forma de preparación); confirmada, tampoco deja rastro una cuenta que no está en la apertura."""
        apertura = preparada(web, empresa, balance(cuentas))
        respuesta = self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente', motivo='Todavía en borrador.')
        assert respuesta.status_code == 200 and respuesta.json() == {'cuenta': respuesta.json()['cuenta']}   # sin avisos
        # la copia del mapeo ('') ya difiere de la cuenta, pero en borrador vale la cuenta: tampoco hay aviso (REV-P8-2)
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)
        lineas = leer(web, f'{API}{apertura["id"]}/lineas/', empresa)['lineas']
        assert all('detalle_difiere' not in l and 'auxiliar_de_la_cuenta' not in l for l in lineas)
        en_revision = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        assert 'avisos' not in self.patch_auxiliar(web, empresa, cuentas['caja'], '').json()
        assert self.rastros(empresa) == []
        confirmada(web, empresa, en_revision)
        respuesta = self.patch_auxiliar(web, empresa, cuentas['ventas'], 'tributario')   # ventas no está en la apertura
        assert respuesta.status_code == 200 and respuesta.json() == {'cuenta': respuesta.json()['cuenta']}   # sin avisos
        assert self.rastros(empresa) == []
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)
        # la que sí está en la apertura confirmada, sí lo deja: el rastro falta solo donde no corresponde
        assert self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente').status_code == 200
        assert [d['codigo'] for d in self.rastros(empresa)] == ['1.1.01']

    def test_la_linea_retirada_no_cuenta(self, web, empresa, cuentas):
        """Una línea retirada del borrador queda fuera de la apertura que se confirma: cambiar el auxiliar de su cuenta no
        deja rastro en ella ni la marca como distinta."""
        apertura = preparada(web, empresa, balance(cuentas))
        caja = ids_de_lineas(empresa, apertura, cuentas['caja'])[0]
        mapeada(web, empresa, apertura, [linea(cuentas['bancos'], '10000.00'), linea(cuentas['capital'], None, '10000.00')])
        bancos = ids_de_lineas(empresa, apertura, cuentas['bancos'])[0]
        apertura = leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']
        apertura = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        confirmada(web, empresa, apertura, aceptadas=[bancos])
        respuesta = self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        assert respuesta.status_code == 200 and respuesta.json() == {'cuenta': respuesta.json()['cuenta']}   # sin avisos
        assert self.rastros(empresa) == []
        retirada = {l['id']: l for l in leer(web, f'{API}{apertura["id"]}/lineas/', empresa)['lineas']}[caja]
        assert (retirada['retirada'], retirada['auxiliar_de_la_cuenta'], retirada['detalle_difiere']) == (True, 'cliente', False)
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)

    def test_con_auxiliares_o_con_tercero_sigue_siendo_409(self, web, empresa, cuentas):
        from core.contabilidad import cuentas as plan
        datos = ayudas.apertura_con_cartera(empresa, cuentas)
        ayudas.cobro_contabilizado(empresa, datos['facturas'][0], '500.00', cuentas['bancos'])
        cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['clientes'], '', motivo='No se debe poder.'), 409,
                         'cuenta_con_detalle')
        assert (cuerpo['auxiliares'], cuerpo['lineas_con_tercero']) == (2, 1)
        assert cuerpo['error'] == plan.TEXTOS['cuenta_con_detalle']   # el único que vale es el que ya tiene: sin salida
        assert self.rastros(empresa) == []
        assert en(empresa, lambda: Cuenta.objects.get(pk=cuentas['clientes'].pk).auxiliar) == 'cliente'
        assert not AuditLog.objects.filter(company=empresa, action='cuenta_modificada').exists()
        # Bancos, sin auxiliares ni líneas con tercero, sí cambia, con su rastro (las condiciones son las de siempre)
        assert self.patch_auxiliar(web, empresa, cuentas['bancos'], '').status_code == 200
        assert [(d['codigo'], d['detalle_fijado']) for d in self.rastros(empresa)] == [('1.1.02', 'banco')]

    def test_vuelve_al_auxiliar_de_su_detalle(self, web, empresa, cuentas):
        """REV-P8-1. Tras confirmar, a Clientes (sus dos facturas anuladas) se le quita el auxiliar; su línea confirmada
        sigue admitiendo detalle de clientes, el de su copia (agregar de P1 lo lee con apertura.detalle_de y el cobro de P4
        no mira la cuenta). Con ese detalle, la cuenta vuelve a declarar clientes (vuelve a coincidir con la copia y no
        deja nada sin su naturaleza); cualquier otro auxiliar, o uno cuando el detalle mezcla naturalezas, sigue en 409."""
        from core.contabilidad import cuentas as plan
        datos = ayudas.apertura_con_cartera(empresa, cuentas)
        apertura, linea_clientes = datos['apertura'], datos['lineas']['clientes']
        with company_context(empresa):
            AuxiliarApertura.objects.filter(pk__in=[f.pk for f in datos['facturas']]).update(
                estado='anulado', anulado_en=timezone.now(), motivo_anulacion='Facturas ficticias anuladas.')
        quitar = self.patch_auxiliar(web, empresa, cuentas['clientes'], '', motivo='Clientes sin detalle.')
        assert quitar.status_code == 200 and [a['detalle_fijado'] for a in quitar.json()['avisos']] == ['cliente']
        # la línea confirmada recibe detalle de clientes (su copia) y un cobro posterior deja la línea con tercero
        nueva = ayudas.auxiliar_de_cartera(empresa, linea_clientes, '100.00', naturaleza='cliente')
        ayudas.cobro_contabilizado(empresa, nueva, '40.00', cuentas['bancos'])
        otro = rechazo(self.patch_auxiliar(web, empresa, cuentas['clientes'], 'proveedor'), 409, 'cuenta_con_detalle')
        assert (otro['auxiliares'], otro['lineas_con_tercero'], otro['error']) == (
            1, 1, plan.TEXTOS['cuenta_con_detalle_salida'].format(nombre='clientes'))   # el texto nombra la salida
        # con un auxiliar de otra naturaleza en la línea, ninguno deja todo su detalle coherente: sin salida
        mezcla = ayudas.auxiliar_de_cartera(empresa, linea_clientes, '50.00', naturaleza='proveedor')
        cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['clientes'], 'cliente'), 409, 'cuenta_con_detalle')
        assert (cuerpo['auxiliares'], cuerpo['lineas_con_tercero'], cuerpo['error']) == (2, 1, plan.TEXTOS['cuenta_con_detalle'])
        with company_context(empresa):
            AuxiliarApertura.objects.filter(pk=mezcla.pk).update(estado='anulado', anulado_en=timezone.now(),
                                                                motivo_anulacion='Naturaleza equivocada.')
        foto = self.foto_del_libro(empresa)
        vuelta = self.patch_auxiliar(web, empresa, cuentas['clientes'], 'cliente', motivo='Vuelve a clientes.')
        assert vuelta.status_code == 200, vuelta.content
        assert vuelta.json() == {'cuenta': vuelta.json()['cuenta']} and vuelta.json()['cuenta']['auxiliar'] == 'cliente'
        assert self.foto_del_libro(empresa) == foto   # vuelve la cuenta; nada escrito cambia
        assert [(d['anterior'], d['nuevo'], d['difiere'], d['motivo']) for d in self.rastros(empresa, apertura.pk)] == [
            ('cliente', '', True, 'Clientes sin detalle.'), ('', 'cliente', False, 'Vuelve a clientes.')]
        lineas = {l['id']: l for l in leer(web, f'{API}{apertura.pk}/lineas/', empresa)['lineas']}
        assert (lineas[linea_clientes.pk]['detalle'], lineas[linea_clientes.pk]['auxiliar_de_la_cuenta'],
                lineas[linea_clientes.pk]['detalle_difiere']) == ('cliente', 'cliente', False)
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(web)
        # de vuelta en clientes, con su detalle, ya no se quita
        cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['clientes'], ''), 409, 'cuenta_con_detalle')
        assert (cuerpo['auxiliares'], cuerpo['lineas_con_tercero'], cuerpo['error']) == (1, 1, plan.TEXTOS['cuenta_con_detalle'])

    def test_la_salida_es_la_naturaleza_de_todo_su_detalle(self, web, empresa, cuentas):
        """REV-P8-1: también cuentan las líneas del libro con tercero. Caja (sin auxiliar y fuera de la apertura) con una
        línea con tercero cliente puede declararse de clientes; con otra con tercero proveedor, ningún auxiliar la deja
        coherente con todo su detalle."""
        from core.contabilidad import cuentas as plan
        ayudas.apertura_con_cartera(empresa, cuentas)

        def con_tercero(tipo, n):
            tercero = {'tipo': tipo, 'identificacion': f'09{n:08d}', 'nombre': f'{tipo.upper()} FICTICIO {n}'}
            ayudas.contabilizar(empresa, [(cuentas['caja'], 5, 0, {'tercero': tercero}), (cuentas['ventas'], 0, 5)])
        con_tercero('cliente', 1)
        cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['caja'], 'proveedor'), 409, 'cuenta_con_detalle')
        assert (cuerpo['auxiliares'], cuerpo['lineas_con_tercero'], cuerpo['error']) == (
            0, 1, plan.TEXTOS['cuenta_con_detalle_salida'].format(nombre='clientes'))
        respuesta = self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente')
        assert respuesta.status_code == 200 and respuesta.json() == {'cuenta': respuesta.json()['cuenta']}   # sin avisos
        assert self.rastros(empresa) == []   # Caja no está en la apertura
        con_tercero('proveedor', 2)
        for auxiliar in ('', 'proveedor'):
            cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['caja'], auxiliar), 409, 'cuenta_con_detalle')
            assert (cuerpo['auxiliares'], cuerpo['lineas_con_tercero'], cuerpo['error']) == (
                0, 2, plan.TEXTOS['cuenta_con_detalle']), auxiliar
        assert en(empresa, lambda: Cuenta.objects.get(pk=cuentas['caja'].pk).auxiliar) == 'cliente'

    def test_el_motivo_es_opcional_y_se_valida(self, web, empresa, cuentas):
        from core.contabilidad import cuentas as plan
        apertura = enviada(web, empresa, balance(cuentas))
        confirmada(web, empresa, apertura)
        for motivo, texto in ((123, 'motivo'), (['lista'], 'motivo'), ('x' * 301, 'motivo_largo'),
                              ('Con un\x00nulo', 'motivo_caracteres'), ('Con \x1b escape', 'motivo_caracteres')):
            cuerpo = rechazo(self.patch_auxiliar(web, empresa, cuentas['caja'], 'cliente', motivo=motivo), 400, 'validacion')
            assert cuerpo['errores'] == {'motivo': [plan.TEXTOS[texto]]}, motivo
        assert en(empresa, lambda: Cuenta.objects.get(pk=cuentas['caja'].pk).version) == 1 and self.rastros(empresa) == []
        # 300 caracteres caben; sin motivo, con null o solo espacios, también se guarda (con el motivo vacío)
        for auxiliar, extra in (('cliente', {'motivo': 'y' * 300}), ('', {'motivo': None}), ('banco', {}),
                                ('', {'motivo': '   '})):
            assert self.patch_auxiliar(web, empresa, cuentas['caja'], auxiliar, **extra).status_code == 200
        assert [d['motivo'] for d in self.rastros(empresa, apertura['id'])] == ['y' * 300, '', '', '']
        assert [r.detail.get('motivo') for r in AuditLog.objects.filter(
            company=empresa, action='cuenta_modificada').order_by('id')] == ['y' * 300, None, None, None]

    def test_quien_lo_cambia_y_quien_no_puede(self, client, empresa, cuentas):
        _, apertura = ayudas.apertura_confirmada(empresa, cuentas)
        contador = entrar_como(client, empresa, ROLE_ACCOUNTANT)
        assert self.patch_auxiliar(client, empresa, cuentas['caja'], 'cliente').status_code == 200
        assert en(empresa, lambda: list(EventoApertura.objects.filter(accion='auxiliar_de_cuenta_cambiado').values_list(
            'apertura_id', 'usuario_id', 'usuario_nombre'))) == [(apertura.pk, contador.pk, contador.username)]
        client.logout()
        entrar_como(client, empresa, ROLE_READONLY)
        respuesta = self.patch_auxiliar(client, empresa, cuentas['caja'], '')
        assert (respuesta.status_code, respuesta.json()['codigo']) == (403, 'sin_permiso')
        assert len(self.rastros(empresa)) == 1
        assert en(empresa, lambda: Cuenta.objects.get(pk=cuentas['caja'].pk).auxiliar) == 'cliente'

    def test_el_rastro_y_el_cambio_van_juntos(self, empresa, cuentas, admin, monkeypatch):
        """Un fallo después del evento (aquí, en la auditoría) deshace el cambio y el evento: existe el rastro si y solo si
        existe el cambio. Con transacciones reales, en tests/test_zz_trazabilidad_auxiliar_pg.py."""
        from core.contabilidad import cuentas as plan
        ayudas.apertura_confirmada(empresa, cuentas)
        vistos = []

        def falla(*args, **kwargs):
            vistos.append(EventoApertura.objects.filter(accion='auxiliar_de_cuenta_cambiado').count())
            raise RuntimeError('Fallo provocado después del evento.')
        monkeypatch.setattr(plan, 'audit', falla)
        with company_context(empresa), pytest.raises(RuntimeError):
            plan.modificar(ayudas.peticion(admin, empresa, 'patch'), cuentas['caja'].pk, {'version': 1, 'auxiliar': 'cliente'})
        assert vistos == [1]   # el evento ya estaba escrito cuando falló lo que viene después…
        assert self.rastros(empresa) == []   # …y no quedó, como tampoco el cambio
        assert en(empresa, lambda: Cuenta.objects.filter(pk=cuentas['caja'].pk).values_list('auxiliar', 'version').get()) == (
            '', 1)

    def test_dos_empresas_y_la_pestana_vieja(self, client, empresa, empresa_b, admin, cuentas):
        from django.contrib.auth.models import Group

        from core.tenancy.models import Membership
        cuentas_b = ayudas.plan_minimo(empresa_b)
        Membership.objects.create(user=admin, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        _, de_a = ayudas.apertura_confirmada(empresa, cuentas)
        _, de_b = ayudas.apertura_confirmada(empresa_b, cuentas_b)
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        # la pestaña de A sigue abierta: 409, no cambia nada en A ni en B
        rechazo(self.patch_auxiliar(client, empresa, cuentas['caja'], 'cliente'), 409, 'empresa_cambiada')
        # desde B, la cuenta de A no existe
        rechazo(self.patch_auxiliar(client, empresa_b, cuentas['caja'], 'cliente'), 404, 'cuenta')
        assert self.rastros(empresa) == [] == self.rastros(empresa_b)
        assert en(empresa, lambda: Cuenta.objects.get(pk=cuentas['caja'].pk).auxiliar) == ''
        # el cambio de B deja su rastro en la apertura de B; A no lo ve ni recibe su aviso
        respuesta = self.patch_auxiliar(client, empresa_b, cuentas_b['caja'], 'cliente')
        assert respuesta.status_code == 200 and [a['apertura_id'] for a in respuesta.json()['avisos']] == [de_b.pk]
        assert [d['cuenta_id'] for d in self.rastros(empresa_b, de_b.pk)] == [cuentas_b['caja'].pk]
        assert self.rastros(empresa) == []
        assert self.avisos(client)['detalle_distinto_de_la_cuenta']['recurso']['id'] == de_b.pk
        client.post('/empresas/cambiar/', {'company': empresa.pk})
        assert 'detalle_distinto_de_la_cuenta' not in self.avisos(client)
        assert {l['detalle_difiere'] for l in leer(client, f'{API}{de_a.pk}/lineas/', empresa)['lineas']} == {False}


# ---------------------------------------------------------------- aceptación 7: el resultado del ejercicio

class TestAceptacion7:

    def test_mitad_de_anio_con_nominales(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, mitad_de_anio(cuentas), fecha_corte=MITAD.isoformat())
        datos = confirmada(web, empresa, apertura)
        assert datos['apertura']['asiento']['fecha'] == '2026-06-30' and datos['apertura']['debe'] == '8000.00'
        guardada = en(empresa, lambda: Apertura.objects.get(pk=apertura['id']))
        assert guardada.resultado_ejercicio == 'en_cuentas_nominales'   # lo que dicen las líneas
        with company_context(empresa):
            assert 'resultados_acumulados_sin_detalle' not in codigos(
                reportes.provisionalidad('estado_resultados', date(2026, 1, 1), MITAD)[2])

    def test_nominales_y_linea_de_resultado_es_duplicado(self, web, empresa, cuentas):
        filas = mitad_de_anio(cuentas, linea(cuentas['resultados'], None, '1000.00', es_resultado_ejercicio=True))
        filas[0] = linea(cuentas['caja'], '7000.00')
        apertura = preparada(web, empresa, filas, fecha_corte=MITAD.isoformat())
        datos = validar(web, empresa, apertura)
        assert codigos(datos['bloqueos']) == ['resultado_duplicado']
        assert {k: datos['bloqueos'][0][k] for k in ('en_cuentas_nominales', 'en_patrimonio')} == {
            'en_cuentas_nominales': '1000.00', 'en_patrimonio': '1000.00'}
        cuerpo = rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'resultado_duplicado')
        assert (cuerpo['en_cuentas_nominales'], cuerpo['en_patrimonio']) == ('1000.00', '1000.00')

    def test_resultado_acumulado_declarado_distinto(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, mitad_de_anio(cuentas), fecha_corte=MITAD.isoformat(),
                             cambios={'resultado_acumulado': '900.00'})
        assert codigos(validar(web, empresa, apertura)['bloqueos']) == ['resultado_duplicado']
        envio(web, f'{API}{apertura["id"]}/', empresa, {'version': apertura['version'], 'resultado_acumulado': '1000.00'},
              'patch')
        assert validar(web, empresa, {**apertura, 'version': apertura['version'] + 1})['valida'] is True

    def test_solo_en_patrimonio(self, web, empresa, cuentas):
        filas = [linea(cuentas['caja'], '6000.00'), linea(cuentas['capital'], None, '5000.00'),
                 linea(cuentas['resultados'], None, '1000.00', es_resultado_ejercicio=True)]
        apertura = enviada(web, empresa, filas, fecha_corte=MITAD.isoformat())
        confirmada(web, empresa, apertura)
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).resultado_ejercicio) == 'en_patrimonio'
        with company_context(empresa):
            assert 'resultados_acumulados_sin_detalle' in codigos(
                reportes.provisionalidad('estado_resultados', date(2026, 1, 1), MITAD)[2])
            assert 'resultados_acumulados_sin_detalle' in codigos(
                reportes.provisionalidad('resultado_anual_101', date(2026, 1, 1), date(2026, 12, 31))[2])

    def test_sin_declarar_y_no_aplica_con_su_nota(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas), fecha_corte=MITAD.isoformat())
        datos = validar(web, empresa, apertura)
        assert codigos(datos['bloqueos']) == ['resultado_sin_declarar']
        assert 'sin_resultados_acumulados' in codigos(datos['advertencias'])
        # el 101 del año del corte a mitad de año queda provisional (pasa del corte)
        assert codigos(datos['reportes'][2]['causas_detalle']) == ['apertura_sin_confirmar', 'motor_pendiente']
        rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'resultado_sin_declarar')
        envio(web, f'{API}{apertura["id"]}/', empresa, {'version': apertura['version'], 'resultado_ejercicio': 'no_aplica'},
              'patch')
        respuesta = accion(web, empresa, apertura, 'enviar', version=apertura['version'] + 1)
        assert respuesta.status_code == 200, respuesta.content
        enviada_ = respuesta.json()['apertura']
        # «no aplica» exige la nota de la revisión al confirmar
        rechazo(confirmar(web, empresa, enviada_), 409, 'resultado_sin_declarar')
        datos = confirmada(web, empresa, enviada_, nota='La empresa no tuvo actividad antes del corte.')
        assert datos['apertura']['estado'] == 'confirmada'

    @pytest.mark.parametrize('corte, cambios', [
        (MITAD, {'resultado_ejercicio': 'en_cuentas_nominales', 'resultado_acumulado': '5000.00'}),
        (MITAD, {'resultado_ejercicio': 'en_patrimonio'}),   # tampoco sirve para no escribir la nota de «no aplica»
        (MITAD, {'resultado_ejercicio': 'no_aplica', 'resultado_acumulado': '5000.00'}),
        (CORTE, {'resultado_ejercicio': 'en_patrimonio', 'resultado_acumulado': '7000.00'}),
        (CORTE, {'resultado_ejercicio': 'en_cuentas_nominales'}),
        (CORTE, {'resultado_acumulado': '7000.00'}),
    ], ids=['mitad-nominales-5000', 'mitad-patrimonio', 'mitad-no-aplica-5000', '31-12-patrimonio-7000', '31-12-nominales',
            '31-12-solo-cifra'])
    def test_sin_resultado_en_las_lineas_lo_declarado_las_contradice(self, web, empresa, cuentas, corte, cambios):
        """B2-AP-2 (contrato §6.5, regla 6): con N = 0 y P = 0, declarar el resultado en cuentas de resultados o en
        patrimonio, o una cifra distinta de cero, contradice las líneas: `resultado_duplicado` con las dos cifras, a mitad
        de año y a fin de año. Antes se confirmaba guardando la declaración en vez de lo que dicen las líneas."""
        filas = [linea(cuentas['caja'], '6000.00'), linea(cuentas['capital'], None, '6000.00')]
        apertura = preparada(web, empresa, filas, fecha_corte=corte.isoformat(), cambios=cambios)
        datos = validar(web, empresa, apertura)
        cifras = {'en_cuentas_nominales': '0.00', 'en_patrimonio': '0.00'}
        assert datos['bloqueos'] == [{'codigo': 'resultado_duplicado', 'texto': TV['resultado_duplicado'].format(**cifras),
                                      **cifras, 'declarado': cambios.get('resultado_ejercicio', ''),
                                      'resultado_acumulado': cambios.get('resultado_acumulado')}]
        assert ('sin_resultados_acumulados' in codigos(datos['advertencias'])) is (corte == MITAD)
        rechazo(accion(web, empresa, apertura, 'enviar', version=apertura['version']), 409, 'resultado_duplicado')
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).estado) == 'borrador'

    @pytest.mark.parametrize('corte, cambios, nota', [
        (CORTE, {}, ''),
        (CORTE, {'resultado_acumulado': '0.00'}, ''),
        (CORTE, {'resultado_ejercicio': 'no_aplica'}, ''),
        (MITAD, {'resultado_ejercicio': 'no_aplica', 'resultado_acumulado': '0.00'}, 'Sin actividad antes del corte.'),
    ], ids=['31-12-vacio', '31-12-cero', '31-12-no-aplica', 'mitad-no-aplica-cero'])
    def test_sin_resultado_en_las_lineas_lo_que_vale(self, web, empresa, cuentas, corte, cambios, nota):
        """Con N = P = 0 valen el vacío (a fin de año) y «no aplica» (a mitad de año, con la nota de la revisión), y la
        cifra cero, que es la de las líneas."""
        filas = [linea(cuentas['caja'], '6000.00'), linea(cuentas['capital'], None, '6000.00')]
        apertura = enviada(web, empresa, filas, fecha_corte=corte.isoformat(), cambios=cambios)
        confirmada(web, empresa, apertura, nota=nota)
        guardada = en(empresa, lambda: Apertura.objects.get(pk=apertura['id']))
        assert (guardada.estado, guardada.resultado_ejercicio) == ('confirmada', cambios.get('resultado_ejercicio', ''))

    def test_31_de_diciembre_con_nominales(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, mitad_de_anio(cuentas))
        datos = validar(web, empresa, apertura)
        assert datos['valida'] is True
        assert {'codigo': 'ejercicio_sin_cerrar', 'texto': TV['ejercicio_sin_cerrar'].format(anio=2025)} in datos['advertencias']
        confirmada(web, empresa, accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura'])
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).resultado_ejercicio) == 'en_cuentas_nominales'


# ---------------------------------------------------------------- enviar, devolver y estados

class TestEstados:

    def test_enviar_y_devolver(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas))
        en_revision = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        assert (en_revision['estado'], en_revision['version'], en_revision['enviado_por']) == (
            'en_revision', apertura['version'] + 1, 'propietario.a')
        # en revisión ya no se edita, pero se valida y se descarta
        rechazo(envio(web, f'{API}{apertura["id"]}/', empresa, {'version': en_revision['version'], 'fuente': 'otra'}, 'patch'),
                409, 'estado')
        assert validar(web, empresa, en_revision)['valida'] is True
        rechazo(accion(web, empresa, en_revision, 'enviar', version=en_revision['version']), 409, 'estado')
        rechazo(accion(web, empresa, en_revision, 'devolver', version=en_revision['version']), 400, 'validacion')
        devuelta = accion(web, empresa, en_revision, 'devolver', version=en_revision['version'],
                          motivo='Falta el balance firmado.').json()['apertura']
        assert (devuelta['estado'], devuelta['version'], devuelta['enviado_por']) == ('borrador', en_revision['version'] + 1,
                                                                                     None)
        rechazo(accion(web, empresa, devuelta, 'devolver', version=devuelta['version'], motivo='x'), 409, 'estado')
        rechazo(confirmar(web, empresa, devuelta), 409, 'estado')
        assert eventos(empresa, apertura['id'])[-2:] == [('enviada_revision', 'borrador', 'en_revision'),
                                                         ('devuelta', 'en_revision', 'borrador')]
        assert acciones(empresa, 'apertura_devuelta')[0]['motivo'] == 'Falta el balance firmado.'
        assert len(acciones(empresa, 'apertura_enviada_revision')) == 1

    def test_version_en_cada_envio(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas))
        vieja = {**apertura, 'version': apertura['version'] - 1}
        for que, extra in (('validar', {}), ('enviar', {})):
            rechazo(accion(web, empresa, vieja, que, version=vieja['version'], **extra), 409, 'version')
        en_revision = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        rechazo(accion(web, empresa, apertura, 'devolver', version=apertura['version'], motivo='x'), 409, 'version')
        rechazo(confirmar(web, empresa, apertura), 409, 'version')
        # sin versión: error de campo
        assert rechazo(accion(web, empresa, en_revision, 'devolver', motivo='x'), 400, 'validacion')['errores'] == {
            'version': [servicio.TEXTOS['version_falta']]}

    def test_confirmar_pide_revisado_y_la_clave(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        respuesta = confirmar(web, empresa, apertura, revisado=False)
        assert rechazo(respuesta, 400, 'validacion')['errores'] == {'revisado': [TV['revisado']]}
        assert rechazo(confirmar(web, empresa, apertura, nota='x' * 501, incompletos_aceptados='1'), 400, 'validacion')[
            'errores'] == {'nota': [TV['nota_larga']], 'incompletos_aceptados': [TV['incompletos']]}
        assert rechazo(accion(web, empresa, apertura, 'confirmar', version=apertura['version'], revisado=True), 400, 'clave')
        assert asientos(empresa) == []

    def test_una_confirmada_no_se_edita(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        datos = confirmada(web, empresa, apertura)
        version = datos['apertura']['version']
        actual = {**apertura, 'version': version}
        rechazo(envio(web, f'{API}{apertura["id"]}/', empresa, {'version': version, 'fuente': 'estado_situacion'}, 'patch'),
                409, 'estado')
        rechazo(envio(web, f'{API}{apertura["id"]}/mapear/', empresa, {'version': version, 'lineas': balance(cuentas)}), 409,
                'estado')
        rechazo(accion(web, empresa, actual, 'descartar', version=version, motivo='x'), 409, 'estado')
        for que in ('validar', 'enviar'):
            rechazo(accion(web, empresa, actual, que, version=version), 409, 'estado')
        rechazo(accion(web, empresa, actual, 'devolver', version=version, motivo='x'), 409, 'estado')
        rechazo(confirmar(web, empresa, actual), 409, 'apertura_confirmada')
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).version) == version
        assert asientos(empresa) == [('apertura', CORTE, Decimal('10000.00'))]

    def test_capacidades_por_estado(self, web, empresa, cuentas):
        apertura = preparada(web, empresa, balance(cuentas))
        en_revision = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        capacidades_ = leer(web, f'{API}{apertura["id"]}/', empresa)['capacidades']
        assert {a for a, v in capacidades_.items() if v} == {'validar', 'devolver', 'confirmar', 'descartar'}
        confirmada(web, empresa, en_revision)
        # Confirmada: solo las acciones del corte 2 que su paquete ya publicó (construccion.DE_ACCIONES), p. ej. cobrar (P4).
        anunciadas = {a for a, v in leer(web, f'{API}{apertura["id"]}/', empresa)['capacidades'].items() if v}
        assert anunciadas == set(construccion.DE_ACCIONES) - servicio.sin_construir()

    def test_etapa_en_revision(self, web, empresa, cuentas):
        enviada(web, empresa, balance(cuentas))
        assert web.get('/contabilidad/api/inicio/').json()['etapas']['apertura'] == {
            'estado': 'en_revision', 'fecha': '2025-12-31', 'causa': None}


# ---------------------------------------------------------------- confirmar: incompletos, sin saldos, historial, inicio

class TestConfirmar:

    def test_incompletos_aceptados_linea_por_linea(self, web, empresa, cuentas):
        filas = [linea(cuentas['clientes'], '3000.00'), linea(cuentas['bancos'], '5000.00'),
                 linea(cuentas['capital'], None, '8000.00')]
        apertura = enviada(web, empresa, filas)
        clientes, bancos = ids_de_lineas(empresa, apertura, cuentas['clientes'], cuentas['bancos'])
        cuerpo = rechazo(confirmar(web, empresa, apertura), 409, 'auxiliar_incompleto')
        assert cuerpo['lineas'] == sorted([clientes, bancos]) and 'sobran' not in cuerpo
        assert rechazo(confirmar(web, empresa, apertura, aceptadas=[clientes]), 409, 'auxiliar_incompleto')['lineas'] == [bancos]
        capital = ids_de_lineas(empresa, apertura, cuentas['capital'])[0]
        cuerpo = rechazo(confirmar(web, empresa, apertura, aceptadas=[clientes, bancos, capital]), 409, 'auxiliar_incompleto')
        assert (cuerpo['lineas'], cuerpo['sobran']) == ([], [capital])
        datos = confirmada(web, empresa, apertura, aceptadas=[bancos, clientes])
        assert en(empresa, lambda: sorted(LineaApertura.objects.filter(incompleto_aceptado=True).values_list('id', flat=True))) == \
            sorted([clientes, bancos])
        assert datos['cobertura']['contabilidad']['estado'] == 'parcial'
        assert datos['cobertura']['contabilidad']['causas_detalle'][0]['codigo'] == 'detalle_incompleto_aceptado'
        assert en(empresa, Asiento.objects.count) == 1

    def test_sin_saldos_se_confirma_sin_asiento(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, [], fuente='inicio_actividades', sin_saldos=True,
                           fuente_detalle='Empieza sus actividades el 01/01/2026.')
        datos = confirmada(web, empresa, apertura)
        assert datos['apertura'] == {**datos['apertura'], 'estado': 'confirmada', 'asiento': None, 'debe': '0.00',
                                     'haber': '0.00', 'diferencia': '0.00'}
        assert asientos(empresa) == [] and datos['cobertura']['contabilidad']['estado'] == 'conciliada'
        assert acciones(empresa, 'apertura_confirmada')[0]['asiento'] is None
        # el diario posterior al corte sigue provisional: la operación todavía no se contabiliza
        diario = leer(web, '/contabilidad/api/diario/?desde=2026-01-01&hasta=2026-01-31', empresa)
        assert diario['provisional'] is True and codigos(diario['causas_detalle']) == ['motor_pendiente']

    def test_historial(self, web, empresa, cuentas):
        # El corte (30/06) es a mitad de año y las líneas no traen el resultado: se declara que no aplica, con la nota de la
        # revisión al confirmar («en patrimonio» contradiría las líneas: `resultado_duplicado`).
        apertura = preparada(web, empresa, balance(cuentas), modalidad='historial', fecha_corte=None,
                             historial_desde='2025-07-01', historial_hasta='2025-09-30',
                             cambios={'resultado_ejercicio': 'no_aplica'})
        datos = leer(web, API, empresa)
        assert datos['configuracion']['fecha_corte'] == '2025-06-30'
        assert codigos(datos['cobertura']['contabilidad']['causas_detalle']) == ['saldo_anterior_sin_confirmar']
        diario = leer(web, '/contabilidad/api/diario/?desde=2025-07-01&hasta=2025-07-31', empresa)
        assert diario['provisional'] is True and codigos(diario['causas_detalle']) == ['saldo_anterior_sin_confirmar',
                                                                                        'motor_pendiente']
        enviada_ = accion(web, empresa, apertura, 'enviar', version=apertura['version']).json()['apertura']
        datos = confirmada(web, empresa, enviada_, nota='Sin ingresos ni gastos en el año antes del rango.')
        assert datos['apertura']['asiento']['fecha'] == '2025-06-30'
        assert datos['cobertura']['contabilidad']['estado'] == 'conciliada'
        inicio = en(empresa, InicioContable.objects.get)
        assert (inicio.contabilidad_desde, inicio.operaciones_desde) == (date(2025, 7, 1), date(2025, 10, 1))
        diario = leer(web, '/contabilidad/api/diario/?desde=2025-07-01&hasta=2025-07-31', empresa)
        assert codigos(diario['causas_detalle']) == ['motor_pendiente']

    def test_el_inicio_contable_sigue_al_corte_de_la_apertura(self, web, empresa, cuentas):
        """Paso 8: la configuración dice el corte de la apertura confirmada (aquí distinto a propósito, escrito en la base)."""
        apertura = enviada(web, empresa, balance(cuentas))
        en(empresa, lambda: Apertura.objects.filter(pk=apertura['id']).update(fecha_corte=date(2024, 12, 31)))
        datos = confirmada(web, empresa, apertura)
        inicio = en(empresa, InicioContable.objects.get)
        assert (inicio.fecha_corte, inicio.contabilidad_desde, inicio.version) == (date(2024, 12, 31), date(2025, 1, 1), 2)
        assert datos['apertura']['asiento']['fecha'] == '2024-12-31'
        assert ('inicio_configurado', '', '') in eventos(empresa, None)

    def test_ambitos_que_no_aplican_quedan_congelados(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas), cambios={'ambitos_no_aplican': [
            {'ambito': 'inventario', 'nota': 'Presta servicios: no tiene inventario.'}]})
        confirmada(web, empresa, apertura)
        declarado = en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).ambitos_no_aplican)
        assert declarado == [{'ambito': 'inventario', 'nota': 'Presta servicios: no tiene inventario.',
                              'declarado_por': 'propietario.a', 'declarado_en': declarado[0]['declarado_en']}]
        assert leer(web, API, empresa)['cobertura']['inventario']['estado'] == 'no_aplica'

    def test_no_toca_la_operacion(self, web, empresa, cuentas, admin):
        cliente = helpers.crear_cliente('cliente.operacion', empresa, '0912345679', '0990000004')
        producto = helpers.crear_producto(empresa, 'OP01')
        venta = helpers.crear_venta(empresa, cliente, admin, producto)
        en(empresa, lambda: CtasCollect.objects.create(sale=venta, debt=Decimal('23.00'), saldo=Decimal('23.00')))
        antes = conteos_de_la_operacion(empresa)
        apertura = enviada(web, empresa, [linea(cuentas['inventario'], '2000.00'), linea(cuentas['clientes'], '3000.00'),
                                          linea(cuentas['capital'], None, '5000.00')])
        confirmada(web, empresa, apertura, aceptadas=ids_de_lineas(empresa, apertura, cuentas['inventario'], cuentas['clientes']))
        assert conteos_de_la_operacion(empresa) == antes
        assert en(empresa, lambda: CtasCollect.objects.get().saldo) == Decimal('23.00')

    def test_el_diario_posterior_al_corte_sigue_provisional(self, web, empresa, cuentas):
        confirmada(web, empresa, enviada(web, empresa, balance(cuentas)))
        despues = leer(web, '/contabilidad/api/diario/?desde=2026-01-01&hasta=2026-01-31', empresa)
        assert despues['provisional'] is True and codigos(despues['causas_detalle']) == ['motor_pendiente']
        hasta_el_corte = leer(web, '/contabilidad/api/diario/?desde=2025-12-01&hasta=2025-12-31', empresa)
        assert hasta_el_corte['provisional'] is False and hasta_el_corte['causas_detalle'] == []
        assert [a['tipo'] for a in hasta_el_corte['asientos']] == ['apertura']
        integridad = leer(web, '/contabilidad/api/integridad/?anio=2025', empresa)
        assert all(c['ok'] for c in integridad['comprobaciones']), integridad


# ---------------------------------------------------------------- aceptación 8: empresas, pestaña, roles y licencia

RUTAS_NUEVAS = (('validar', servicio.PREPARAR), ('enviar', servicio.PREPARAR), ('devolver', servicio.CONFIRMAR),
                ('confirmar', servicio.CONFIRMAR))


class TestAceptacion8:

    @pytest.mark.parametrize('rol, preparar, confirmar_', [
        (ROLE_OWNER, True, True), (ROLE_ADMIN, True, True), (ROLE_ACCOUNTANT, True, True), (ROLE_READONLY, False, False),
        (ROLE_SELLER, False, False), (ROLE_CLIENT, False, False)])
    def test_matriz_de_los_seis_roles(self, client, empresa, cuentas, rol, preparar, confirmar_):
        apertura = ayudas.apertura_directa(empresa)
        entrar_como(client, empresa, rol)
        for que, permiso in RUTAS_NUEVAS:
            respuesta = envio(client, f'{API}{apertura.pk}/{que}/', empresa, {'version': 99})
            permitido = preparar if permiso == servicio.PREPARAR else confirmar_
            sin_permiso = respuesta.status_code == 403 and respuesta.json().get('codigo') == 'sin_permiso'
            assert sin_permiso is not permitido, (rol, que, respuesta.status_code, respuesta.content[:200])

    def test_dos_empresas(self, client, empresa, empresa_b, admin, cuentas):
        from django.contrib.auth.models import Group

        from core.tenancy.models import Membership
        ayudas.plan_minimo(empresa_b)
        Membership.objects.create(user=admin, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        helpers.iniciar_sesion(client, admin, empresa=empresa)
        de_a = enviada(client, empresa, balance(cuentas))
        client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        for que, _ in RUTAS_NUEVAS:
            # la pestaña de A sigue abierta: 409, no escribe en B
            rechazo(accion(client, empresa, de_a, que, version=de_a['version'], motivo='x'), 409, 'empresa_cambiada')
            # desde B, la apertura de A no existe
            rechazo(accion(client, empresa_b, de_a, que, version=de_a['version'], motivo='x', clave=ayudas.clave('b'),
                           revisado=True), 404, 'no_existe')
        assert en(empresa, lambda: Apertura.objects.get(pk=de_a['id']).estado) == 'en_revision'
        assert asientos(empresa) == [] and asientos(empresa_b) == []

    def test_plan_vencido(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        vencer(empresa)
        for que, _ in RUTAS_NUEVAS:
            respuesta = confirmar(web, empresa, apertura) if que == 'confirmar' else \
                accion(web, empresa, apertura, que, version=apertura['version'], motivo='x')
            assert respuesta.status_code == 403 and respuesta.json()['codigo'] == 'plan', que
        assert en(empresa, lambda: Apertura.objects.get(pk=apertura['id']).estado) == 'en_revision'

    def test_complemento_cerrado(self, web, empresa, cuentas, settings):
        apertura = enviada(web, empresa, balance(cuentas))
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        for que, _ in RUTAS_NUEVAS:
            cuerpo = accion(web, empresa, apertura, que, version=apertura['version']).json()
            assert (cuerpo['codigo'], cuerpo['causa']) == ('complemento_pendiente', 'licencia'), que
        # pestaña vieja: 409 antes que la licencia (también con la empresa solo en el cuerpo JSON: manda el código real del
        # bloque 1, core/tenancy/pestanas.py)
        rechazo(web.post(f'{API}{apertura["id"]}/confirmar/?empresa={empresa.pk + 999}', json.dumps({'version': 1}),
                         content_type='application/json'), 409, 'empresa_cambiada')
        rechazo(web.post(f'{API}{apertura["id"]}/confirmar/', json.dumps({'empresa': empresa.pk + 999}),
                         content_type='application/json'), 409, 'empresa_cambiada')
        assert asientos(empresa) == []


# ---------------------------------------------------------------- aceptación 10: sin SRI, sin correo, sin documentos

class TestAceptacion10:

    @pytest.fixture
    def empresa(self, settings, p12):
        """La empresa emisora de tests/test_emision_sri.py (firma de prueba, ambiente de producción simulado)."""
        settings.FPA_RUC_PROVEEDOR = emision_sri.RUC_PROVEEDOR
        empresa = helpers.crear_empresa('EMISORA', environment_type=2)
        helpers.configurar_facturacion(empresa, estab='001', punto='002', ultimo_factura=270, ultimo_nota=4, ambiente=2)
        empresa.electronic_signature.save('firma.p12', ContentFile(p12), save=False)
        empresa.electronic_signature_key = CLAVE_FIRMA
        empresa.save()
        return empresa

    def test_confirmar_no_emite_y_la_factura_sigue(self, web, empresa, cuentas, sri, settings):
        comprador = helpers.crear_cliente('comprador.apertura', empresa, '0991234567001', '0990000002')
        en(empresa, lambda: Client.objects.filter(pk=comprador.pk).update(identification_type='04'))
        producto = helpers.crear_producto(empresa, 'P100', pvp='10.00')
        antes = conteos_de_la_operacion(empresa)
        mail.outbox = []
        confirmada(web, empresa, enviada(web, empresa, balance(cuentas)))
        assert (sri.recepciones, sri.consultas, sri.urls, mail.outbox) == ([], [], [], [])
        assert conteos_de_la_operacion(empresa) == antes
        # La emisión básica sigue funcionando aunque el complemento no esté contratado.
        settings.FPA_COMPLEMENTO_CONTABLE_REVISION = []
        sri.respuestas_autorizacion = ['AUTORIZADO']
        respuesta = emision_sri.vender(web, comprador, producto)
        assert respuesta['resp'] is True and respuesta['estado'] == 'authorized'
        assert len(sri.recepciones) == 1 and asientos(empresa) == [('apertura', CORTE, Decimal('10000.00'))]


# ---------------------------------------------------------------- rendimiento

def consultas(funcion):
    with CaptureQueriesContext(connection) as capturadas:
        resultado = funcion()
    return len(capturadas), resultado


class TestRendimiento:

    def test_5000_lineas_validan_y_confirman_sin_consultas_por_linea(self, web, empresa, cuentas):
        ids = plan_grande(empresa, 5000)

        def lineas(n):
            filas = [{'cuenta_id': pk, 'rubro': f'R{i}', 'debe': '2.00', 'haber': None} for i, pk in enumerate(ids[:n - 1])]
            return filas + [{'cuenta_id': ids[n - 1], 'rubro': 'Contrapartida', 'debe': None, 'haber': f'{2 * (n - 1)}.00'}]

        def preparar(n):
            apertura = creada(web, empresa)
            mapeada(web, empresa, apertura, lineas(n))
            return leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']

        pocas = preparar(10)
        n_validar_pocas, _ = consultas(lambda: validar(web, empresa, pocas))
        n_enviar_pocas, r = consultas(lambda: accion(web, empresa, pocas, 'enviar', version=pocas['version']))
        assert r.status_code == 200, r.content
        accion(web, empresa, r.json()['apertura'], 'descartar', version=r.json()['apertura']['version'], motivo='Solo medía.')

        todas = preparar(5000)
        n_validar, datos = consultas(lambda: validar(web, empresa, todas))
        assert datos['valida'] is True, datos['bloqueos']
        n_enviar, r = consultas(lambda: accion(web, empresa, todas, 'enviar', version=todas['version']))
        assert r.status_code == 200, r.content
        respaldar(empresa, todas['id'])   # el respaldo (P14) se sube antes: se cuentan solo las consultas de confirmar
        n_confirmar, r = consultas(lambda: confirmar(web, empresa, r.json()['apertura'], respaldo=False))
        assert r.status_code == 200, r.content
        assert r.json()['apertura']['debe'] == '9998.00' and en(empresa, LineaAsiento.objects.count) == 5000
        # Validar y enviar no crecen con las líneas: las consultas son agregadas.
        assert n_validar <= n_validar_pocas + 2 and n_enviar <= n_enviar_pocas + 2, (n_validar_pocas, n_validar, n_enviar)
        # Confirmar inserta las 5 000 líneas del asiento y sus acumulados por lotes: en PostgreSQL, uno cada 1 000 filas;
        # SQLite los parte además por su límite de variables por sentencia. Nunca una consulta por línea.
        lotes = 12 if connection.vendor == 'postgresql' else 5000 * 40 // 999 + 12
        assert n_confirmar <= 70 + lotes, n_confirmar
