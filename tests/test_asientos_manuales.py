"""Asientos manuales y reverso desde el diario (bloque 3, Parte D, en lo mínimo del recorrido contable; paquete P6), por la
API y con los servicios. Datos ficticios.

- alta del borrador: forma exacta, `repetido` con la misma clave y el mismo contenido, 409 `clave_usada` con otro, sin
  inicio contable 409 `datos_por_completar`, cada error de campo y todos a la vez, vocabulario tributario, la marca «sin
  respaldo» (P14) y el aviso `cuenta_con_detalle` (H7);
- descuadrado: se guarda con su excepción, no se confirma, y la edición que lo cuadra la quita;
- edición y descarte: versión, estado, nada cambia sin cambios;
- confirmar: el asiento manual en el libro (sin origen, con motivo y autor), sus acumulados, doble confirmación con la misma
  clave y con otra, período cerrado, anterior al corte, cuenta desactivada entre guardar y confirmar (el borrador sigue
  igual), lo que no es manual (también el cobro de cartera ya confirmado en su flujo);
- reverso desde el diario: una vez, `repetido`, `ya_reversado`, `no_reversable` (apertura, reverso, cobro de cartera,
  ajuste de la apertura), los acumulados vuelven, la fecha y el período del reverso;
- la auditoría de cada acción, dentro de su transacción (si falla, la acción no deja nada);
- el movimiento posterior del recorrido sobre la apertura didáctica (C6-A §4);
- matriz de roles por ruta, plan vencido, pestaña vieja, dos empresas, la función `asientos_manuales` encendida.

Corre en SQLite y en PostgreSQL; la concurrencia real va en tests/test_zz_asientos_concurrencia_pg.py."""
import json
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core.contabilidad import asientos_manuales, bandeja, construccion, diario
from core.contabilidad.models import (Asiento, Contabilizacion, Cuenta, EjercicioContable, LineaAsiento, PeriodoContable,
                                      SaldoCuentaMes)
from core.tenancy.context import company_context
from core.tenancy.models import (ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_CLIENT, ROLE_OWNER, ROLE_READONLY, ROLE_SELLER, AuditLog,
                                 Membership)
from tests import ayudas_asientos as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = pytest.mark.django_db

T, TD = asientos_manuales.TEXTOS, diario.TEXTOS
ASIENTOS, MANUALES, DIARIO = aa.ASIENTOS, aa.MANUALES, aa.DIARIO


@pytest.fixture
def f(client, empresa):
    """Plan mínimo e inicio contable por saldos (corte 31/12/2025) en la empresa A, el propietario con la sesión iniciada
    y la empresa activa."""
    cuentas = ac.plan_minimo(empresa)
    inicio = ac.inicio_directo(empresa, aa.CORTE)
    usuario = aa.entrar(client, empresa)
    with company_context(empresa):
        yield SimpleNamespace(empresa=empresa, c=cuentas, inicio=inicio, client=client, usuario=usuario)


def alta(f, **cambios):
    return aa.alta(f.client, f.empresa, f.c, **cambios)


def nuevo(f, **cambios):
    r = alta(f, **cambios)
    assert r.status_code == 201, r.content
    return r.json()['asiento']


def acciones(accion):
    return list(AuditLog.objects.filter(action=accion).order_by('id').values_list('detail', flat=True))


def nada_escrito():
    return (Contabilizacion.objects.count(), Asiento.objects.count(),
            AuditLog.objects.filter(action__startswith='asiento_').count())


def saldo(cuenta, anio=2026, mes=1):
    fila = SaldoCuentaMes.objects.filter(cuenta=cuenta, anio=anio, mes=mes).values('debe', 'haber').first()
    return {k: f'{v:.2f}' for k, v in fila.items()} if fila else None


# ---------------------------------------------------------------- alta del borrador

class TestAlta:

    def test_forma_exacta(self, f):
        r = alta(f, clave='manual-forma-0001')
        assert r.status_code == 201, r.content
        e = Contabilizacion.objects.get()
        assert r.json() == {'asiento': {
            'id': e.pk, 'version': 1, 'fecha': '2026-01-15', 'origen': 'manual', 'evento': 'manual',
            'concepto': 'Aporte de capital', 'motivo': 'Aporte del socio según acta de enero', 'referencia': aa.REFERENCIA,
            'sin_respaldo': False, 'documento': None, 'tercero': '', 'importe': '100.00', 'estado': 'borrador',
            'lineas': [
                {'linea': 1, 'cuenta': {'id': f.c['caja'].pk, 'codigo': '1.1.01', 'nombre': 'Caja'}, 'concepto': '',
                 'debe': '100.00', 'haber': '0.00', 'tercero': None, 'selector': '', 'dimension': '', 'clave': '',
                 'concepto_tributario': ''},
                {'linea': 2, 'cuenta': {'id': f.c['capital'].pk, 'codigo': '3.1.01', 'nombre': 'Capital social'},
                 'concepto': '', 'debe': '0.00', 'haber': '100.00', 'tercero': None, 'selector': '', 'dimension': '',
                 'clave': '', 'concepto_tributario': ''}],
            'totales': {'debe': '100.00', 'haber': '100.00', 'cuadra': True}, 'excepciones': [], 'regla': None,
            'asiento': None, 'reverso': None, 'divergente': False, 'anulacion_pendiente': False,
            'capacidades': {'resolver': False, 'confirmar': True, 'reprocesar': False, 'sin_efecto': False,
                            'editar_lineas': True, 'recontabilizar': False, 'descartar': True, 'reversar': False},
            'avisos': [], 'creado_por': f.usuario.username, 'creado_en': e.creado_en.isoformat(), 'confirmado_por': None,
            'confirmado_en': None, 'descarte': None},
            'repetido': False}
        # Lo guardado: el expediente de un manual, sin origen ni asiento; el libro no cambia.
        assert (e.origen_tipo, e.origen_id, e.evento, e.estado, e.clave, e.asiento_id) == (
            'manual', None, 'manual', 'borrador', 'manual-forma-0001', None)
        assert e.hecho == {'concepto': 'Aporte de capital', 'referencia': aa.REFERENCIA} and e.importe == Decimal('100.00')
        assert Asiento.objects.count() == 0
        assert acciones('asiento_manual_guardado') == [{
            'accion': 'alta', 'expediente': e.pk, 'version': 1, 'tipo': 'manual', 'estado': 'borrador', 'fecha': '2026-01-15',
            'importe': '100.00', 'excepciones': [], 'sin_respaldo': False}]

    def test_misma_clave_y_mismo_contenido_es_repetido(self, f):
        datos = aa.borrador(f.c)
        primero = aa.enviar(f.client, MANUALES, f.empresa, datos)
        segundo = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert (primero.status_code, segundo.status_code) == (201, 200)
        assert segundo.json() == {**primero.json(), 'repetido': True}
        assert Contabilizacion.objects.count() == 1 and len(acciones('asiento_manual_guardado')) == 1

    def test_misma_clave_con_otro_contenido(self, f):
        """REV-P6-5 (a): la clave es la del mismo formulario, que ya se guardó; el texto lleva a abrir ese borrador (viene
        en `asiento`), no a recargar y escribirlo otra vez, que dejaría dos borradores del mismo asiento."""
        datos = aa.borrador(f.c)
        aa.enviar(f.client, MANUALES, f.empresa, datos)
        r = aa.enviar(f.client, MANUALES, f.empresa, {**datos, 'concepto': 'Otro concepto'})
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada'
        assert r.json()['error'] == T['formulario_guardado'] == (
            'Este formulario ya se guardó como borrador: ábrelo para revisarlo o corregirlo.')
        assert r.json()['asiento']['concepto'] == 'Aporte de capital'
        # Mal escrito con la misma clave: tampoco es «el mismo envío».
        r = aa.enviar(f.client, MANUALES, f.empresa, {**datos, 'tipo': 'otro'})
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada' and r.json()['error'] == T['formulario_guardado']
        # El mismo cuerpo después de desactivar una de sus cuentas (la respuesta se perdió y se reenvía).
        Cuenta.objects.filter(pk=f.c['capital'].pk).update(activa=False)
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 409 and r.json()['error'] == T['formulario_guardado']
        assert r.json()['asiento']['id'] == Contabilizacion.objects.get().pk

    def test_la_clave_se_compara_con_el_borrador_como_esta_ahora(self, f):
        datos = aa.borrador(f.c)
        e = aa.enviar(f.client, MANUALES, f.empresa, datos).json()['asiento']
        aa.enviar(f.client, f'{MANUALES}{e["id"]}/', f.empresa, {'version': 1, 'concepto': 'Aporte corregido'}, 'patch')
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada'
        assert r.json()['asiento']['concepto'] == 'Aporte corregido' and Contabilizacion.objects.count() == 1

    def test_la_clave_de_otro_expediente_no_vale(self, f):
        aplicacion = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=7, evento='registro',
                                                    clave='usada-por-cartera', creado_por_nombre='x')
        r = alta(f, clave='usada-por-cartera')
        assert r.status_code == 409 and r.json() == {'error': T['clave_usada'], 'codigo': 'clave_usada'}
        assert list(Contabilizacion.objects.values_list('pk', flat=True)) == [aplicacion.pk]

    def test_sin_inicio_contable_antes_que_la_clave(self, client, empresa):
        cuentas = ac.plan_minimo(empresa)
        aa.entrar(client, empresa)
        r = aa.enviar(client, MANUALES, empresa, {**aa.borrador(cuentas), 'clave': None})
        assert r.status_code == 409 and r.json()['codigo'] == 'datos_por_completar'
        assert r.json()['faltan'] == [{'codigo': 'inicio_sin_configurar', 'texto': r.json()['faltan'][0]['texto'],
                                       'url': '/contabilidad/apertura/'}]
        assert aa.en(empresa, Contabilizacion.objects.count) == 0

    def test_sin_clave(self, f):
        r = alta(f, clave='')
        assert r.status_code == 400 and r.json()['codigo'] == 'clave' and Contabilizacion.objects.count() == 0

    @pytest.mark.parametrize('cambio, campos', [
        ({'tipo': 'origen'}, {'tipo': [T['tipo']]}),
        ({'tipo': None}, {'tipo': [T['tipo']]}),
        ({'fecha': '15/01/2026'}, {'fecha': [T['fecha']]}),
        ({'fecha': '1999-12-31'}, {'fecha': [T['fecha']]}),
        ({'fecha': '2025-12-31'}, {'fecha': [TD['anterior_al_corte'].format(desde=date(2026, 1, 1))]}),
        ({'concepto': ''}, {'concepto': [T['concepto']]}),
        ({'concepto': 'x' * 301}, {'concepto': [T['concepto']]}),
        ({'concepto': 'Aporte\x07'}, {'concepto': [T['caracteres_de_control']]}),
        ({'motivo': '   '}, {'motivo': [T['motivo']]}),
        ({'motivo': 12}, {'motivo': [T['motivo']]}),
        ({'referencia': 'R' * 101}, {'referencia': ['La referencia es un texto de hasta 100 caracteres.']}),
        ({'lineas': 'caja 100'}, {'lineas': [T['lineas']]}),
        ({'lineas': []}, {'lineas': [TD['lineas_insuficientes']]}),
    ])
    def test_errores_de_campo(self, f, cambio, campos):
        antes = nada_escrito()
        r = alta(f, **cambio)
        assert r.status_code == 400 and r.json()['codigo'] == 'validacion', r.content
        assert r.json()['errores'] == campos
        assert nada_escrito() == antes

    def test_fecha_futura(self, f):
        manana = timezone.localdate() + timedelta(days=1)
        r = alta(f, fecha=manana.isoformat())
        assert r.status_code == 400 and r.json()['errores'] == {'fecha': [TD['fecha_futura']]}

    @pytest.mark.parametrize('cual, linea, campo, texto', [
        ('dos_lados', {'debe': '100.00', 'haber': '100.00'}, 'lineas.0.debe', diario.LINEA['importe_un_lado']),
        ('ningun_lado', {'debe': None, 'haber': None}, 'lineas.0.debe', diario.LINEA['importe_un_lado']),
        ('negativo', {'debe': '-100.00'}, 'lineas.0.debe', diario.LINEA['importe_negativo']),
        ('tres_decimales', {'debe': '100.001'}, 'lineas.0.debe', diario.LINEA['importe_formato']),
        ('coma_flotante', {'debe': 100.5}, 'lineas.0.debe', diario.LINEA['importe_formato']),
        ('cuenta_inexistente', {'cuenta_id': 999_999}, 'lineas.0.cuenta_id', diario.LINEA['cuenta_no_existe']),
        ('concepto_largo', {'concepto': 'c' * 201}, 'lineas.0.concepto', diario.LINEA['concepto']),
        ('tercero_mal_formado', {'tercero': {'tipo': 'socio', 'identificacion': '0912345678', 'nombre': 'X'}},
         'lineas.0.tercero', diario.LINEA['tercero']),
        ('tercero_con_id', {'tercero': {'tipo': 'otro', 'id': 5, 'identificacion': '0912345678', 'nombre': 'SOCIO FICTICIO'}},
         'lineas.0.tercero', T['tercero_id']),
        ('documento', {'documento': {'tipo': 'venta', 'numero': '001-001-000000001'}}, 'lineas.0.documento', T['documento']),
        ('componente', {'componente': 'subtotal'}, 'lineas.0.componente', T['componente']),
        # El vocabulario del bloque 3 (conceptos.py), no el de los auxiliares tributarios de la apertura.
        ('tributario_de_la_apertura', {'concepto_tributario': 'iva_por_pagar'}, 'lineas.0.concepto_tributario',
         T['concepto_tributario']),
    ])
    def test_errores_por_linea(self, f, cual, linea, campo, texto):
        datos = aa.borrador(f.c)
        datos['lineas'][0].update(linea)
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 400 and r.json()['errores'] == {campo: [texto]}, (cual, r.content)
        assert Contabilizacion.objects.count() == 0

    def test_cuentas_de_grupo_desactivadas_y_de_otra_empresa(self, f, empresa_b):
        otras = ac.plan_minimo(empresa_b)
        Cuenta.objects.filter(pk=f.c['ventas'].pk).update(activa=False)
        datos = aa.borrador(f.c, lineas=aa.lineas((f.c['activo'], '10.00', None), (f.c['ventas'], None, '5.00'),
                                                  (otras['capital'], None, '5.00')))
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 400 and r.json()['errores'] == {
            'lineas.0.cuenta_id': [diario.LINEA['cuenta_de_grupo']], 'lineas.1.cuenta_id': [diario.LINEA['cuenta_inactiva']],
            'lineas.2.cuenta_id': [diario.LINEA['cuenta_no_existe']]}

    def test_todos_los_errores_a_la_vez(self, f):
        datos = aa.borrador(f.c, tipo='x', fecha='2026-02-30', concepto='', motivo='', referencia='R' * 101)
        datos['lineas'][0].update(debe='1.234', documento={'tipo': 'venta', 'numero': '1'})
        datos['lineas'][1].update(concepto_tributario='otro')
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 400 and sorted(r.json()['errores']) == [
            'concepto', 'fecha', 'lineas.0.debe', 'lineas.0.documento', 'lineas.1.concepto_tributario', 'motivo',
            'referencia', 'tipo']
        assert Contabilizacion.objects.count() == 0

    def test_tercero_concepto_tributario_y_tipo_ajuste(self, f):
        tercero = {'tipo': 'otro', 'identificacion': '0912345678', 'nombre': 'SOCIO FICTICIO'}
        e = nuevo(f, tipo='ajuste', lineas=aa.lineas(
            (f.c['credito_iva'], '12.00', None, {'concepto_tributario': 'iva_compras_credito', 'concepto': 'IVA de enero'}),
            (f.c['capital'], None, '12.00', {'tercero': tercero})))
        assert e['evento'] == 'ajuste'
        assert [(l['concepto_tributario'], l['concepto'], l['tercero']) for l in e['lineas']] == [
            ('iva_compras_credito', 'IVA de enero', None), ('', '', {**tercero, 'id': None})]

    def test_cuenta_id_como_texto_de_cifras(self, f):
        e = nuevo(f, lineas=[{'cuenta_id': str(f.c['caja'].pk), 'debe': '5.00'}, {'cuenta_id': f.c['capital'].pk, 'haber': '5'}])
        assert [l['cuenta']['id'] for l in e['lineas']] == [f.c['caja'].pk, f.c['capital'].pk]
        assert e['totales'] == {'debe': '5.00', 'haber': '5.00', 'cuadra': True}

    def test_sin_referencia_queda_sin_respaldo(self, f):
        """Respuesta 3 de la propietaria (P14): sin referencia se guarda igual y queda marcado."""
        for cambio in ({'referencia': None}, {'referencia': '   '}):
            e = nuevo(f, **cambio)
            assert (e['referencia'], e['sin_respaldo']) == ('', True)
            assert Contabilizacion.objects.get(pk=e['id']).hecho['referencia'] == ''
        datos = aa.borrador(f.c)
        del datos['referencia']
        r = aa.enviar(f.client, MANUALES, f.empresa, datos)
        assert r.status_code == 201 and r.json()['asiento']['sin_respaldo'] is True
        assert [d['sin_respaldo'] for d in acciones('asiento_manual_guardado')] == [True, True, True]

    def test_aviso_de_una_cuenta_con_detalle(self, f):
        """H7: un manual sobre Clientes mueve el libro y no los auxiliares: se avisa, no se impide. El aviso nombra el
        detalle por su etiqueta, no por su código interno (REV-P6-3)."""
        e = nuevo(f, lineas=aa.lineas((f.c['bancos'], '50.00', None), (f.c['clientes'], None, '30.00'),
                                      (f.c['clientes'], None, '20.00')))
        assert e['avisos'] == [
            {'codigo': 'cuenta_con_detalle', 'cuenta_id': f.c['bancos'].pk,
             'texto': 'La cuenta 1.1.02 Bancos lleva detalle (Bancos): este asiento cambia su saldo en el libro, pero no el '
                      'de su detalle.'},
            {'codigo': 'cuenta_con_detalle', 'cuenta_id': f.c['clientes'].pk,
             'texto': 'La cuenta 1.1.03 Clientes lleva detalle (Clientes): este asiento cambia su saldo en el libro, pero no '
                      'el de su detalle. El cobro o el pago de un saldo inicial se registra en Cartera inicial.'}]
        r = aa.confirmar(f.client, f.empresa, e)
        assert r.status_code == 200 and [a['cuenta_id'] for a in r.json()['asiento']['avisos']] == [
            f.c['bancos'].pk, f.c['clientes'].pk]

    def test_el_aviso_segun_el_detalle(self, f):
        """REV-P6-3: la frase de Cartera inicial solo en Clientes y Proveedores; en Inventario, que el kardex no cambia."""
        e = nuevo(f, lineas=aa.lineas((f.c['equipos'], '10.00', None), (f.c['inventario'], '20.00', None),
                                      (f.c['credito_iva'], '3.00', None), (f.c['proveedores'], None, '33.00')))
        assert [(a['cuenta_id'], a['texto']) for a in e['avisos']] == [
            (f.c['equipos'].pk, 'La cuenta 1.2.01 Equipos de computación lleva detalle (Activos): este asiento cambia su '
                                'saldo en el libro, pero no el de su detalle.'),
            (f.c['inventario'].pk, 'La cuenta 1.1.04 Inventario de mercaderías lleva detalle (Inventario): este asiento '
                                   'cambia su saldo en el libro, pero no el kardex: las cantidades y el costo de los '
                                   'productos no cambian.'),
            (f.c['credito_iva'].pk, 'La cuenta 1.1.05 Crédito tributario de IVA lleva detalle (Tributario): este asiento '
                                    'cambia su saldo en el libro, pero no el de su detalle.'),
            (f.c['proveedores'].pk, 'La cuenta 2.1.01 Proveedores lleva detalle (Proveedores): este asiento cambia su saldo '
                                    'en el libro, pero no el de su detalle. El cobro o el pago de un saldo inicial se '
                                    'registra en Cartera inicial.')]


# ---------------------------------------------------------------- descuadrado

class TestDescuadrado:

    def test_se_guarda_no_se_confirma_y_al_cuadrarlo_se_confirma(self, f):
        e = nuevo(f, lineas=aa.lineas((f.c['caja'], '100.00', None), (f.c['capital'], None, '90.00')))
        assert e['totales'] == {'debe': '100.00', 'haber': '90.00', 'cuadra': False}
        assert e['excepciones'] == [{'codigo': 'asiento_descuadrado', 'linea': None, 'nivel': 'bloquea',
                                     'texto': TD['asiento_descuadrado'].format(debe='100.00', haber='90.00'),
                                     'detalle': {'debe': '100.00', 'haber': '90.00', 'diferencia': '10.00'}}]
        assert e['capacidades']['confirmar'] is False and e['importe'] == '100.00'
        assert Contabilizacion.objects.get(pk=e['id']).codigo_excepcion == 'asiento_descuadrado'
        r = aa.confirmar(f.client, f.empresa, e)
        assert r.status_code == 409 and r.json()['codigo'] == 'con_excepciones'
        assert [x['codigo'] for x in r.json()['excepciones']] == ['asiento_descuadrado']
        assert Asiento.objects.count() == 0 and Contabilizacion.objects.get(pk=e['id']).estado == 'borrador'
        # Nada se añade ni se redondea para cuadrar: lo cuadra quien lo escribió.
        r = aa.enviar(f.client, f'{MANUALES}{e["id"]}/', f.empresa,
                      {'version': 1, 'lineas': aa.lineas((f.c['caja'], '90.00', None), (f.c['capital'], None, '90.00'))},
                      'patch')
        assert r.status_code == 200, r.content
        e = r.json()['asiento']
        assert (e['version'], e['excepciones'], e['totales']['cuadra'], e['capacidades']['confirmar']) == (2, [], True, True)
        assert Contabilizacion.objects.get(pk=e['id']).codigo_excepcion == ''
        assert aa.confirmar(f.client, f.empresa, e).status_code == 200


# ---------------------------------------------------------------- edición y descarte

class TestEditar:

    def url(self, e):
        return f'{MANUALES}{e["id"]}/'

    def test_solo_cambia_lo_que_se_envia(self, f):
        e = nuevo(f)
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 1, 'concepto': 'Aporte del socio'}, 'patch')
        assert r.status_code == 200, r.content
        editado = r.json()['asiento']
        assert (editado['version'], editado['concepto']) == (2, 'Aporte del socio')
        assert {k: v for k, v in editado.items() if k not in ('version', 'concepto')} == {
            k: v for k, v in e.items() if k not in ('version', 'concepto')}
        assert [d['accion'] for d in acciones('asiento_manual_guardado')] == ['alta', 'edicion']

    def test_las_lineas_se_sustituyen_y_la_referencia_se_quita(self, f):
        e = nuevo(f)
        nuevas = aa.lineas((f.c['bancos'], '40.00', None), (f.c['caja'], '60.00', None), (f.c['capital'], None, '100.00'))
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 1, 'lineas': nuevas, 'referencia': ''}, 'patch')
        editado = r.json()['asiento']
        assert [l['cuenta']['codigo'] for l in editado['lineas']] == ['1.1.02', '1.1.01', '3.1.01']
        assert (editado['referencia'], editado['sin_respaldo'], editado['importe']) == ('', True, '100.00')

    def test_sin_cambios_no_sube_la_version(self, f):
        e = nuevo(f)
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 1, 'concepto': 'Aporte de capital'}, 'patch')
        assert r.status_code == 200 and r.json()['asiento']['version'] == 1
        assert len(acciones('asiento_manual_guardado')) == 1

    def test_version_y_errores(self, f):
        e = nuevo(f)
        r = aa.enviar(f.client, self.url(e), f.empresa, {'concepto': 'x'}, 'patch')
        assert r.status_code == 400 and r.json()['errores'] == {'version': [T['version_falta']]}
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 7, 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'version' and r.json()['asiento']['version'] == 1
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 1, 'fecha': '2025-12-01', 'motivo': ''}, 'patch')
        assert r.status_code == 400 and sorted(r.json()['errores']) == ['fecha', 'motivo']
        guardado = Contabilizacion.objects.get(pk=e['id'])
        assert (guardado.version, guardado.fecha_contable, guardado.motivo) == (1, aa.ENERO, 'Aporte del socio según acta de enero')

    def test_lo_ya_confirmado_o_descartado_no_se_edita(self, f):
        confirmado = aa.registrado(f.client, f.empresa, f.c)
        r = aa.enviar(f.client, self.url(confirmado), f.empresa, {'version': confirmado['version'], 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'ya_confirmado'
        assert r.json()['asiento']['asiento']['id'] == confirmado['asiento']['id']
        e = nuevo(f)
        descartado = aa.enviar(f.client, f'{self.url(e)}descartar/', f.empresa, {'version': 1, 'motivo': 'Duplicado'}).json()
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': descartado['asiento']['version'], 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'estado'
        assert (r.json()['estado'], r.json()['permitidos']) == ('descartado', ['borrador'])
        # REV-P6-5 (b): con la versión que se tenía abierta, lo mismo; no «otra persona cambió este asiento».
        r = aa.enviar(f.client, self.url(e), f.empresa, {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'estado' and r.json()['error'] == T['estado']
        r = aa.enviar(f.client, self.url(confirmado), f.empresa, {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'ya_confirmado'

    def test_lo_que_no_es_manual_no_se_edita_desde_aqui(self, f):
        de_cartera = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=123, evento='registro',
                                                    estado='borrador', creado_por_nombre='x')
        r = aa.enviar(f.client, f'{MANUALES}{de_cartera.pk}/', f.empresa, {'version': 1, 'concepto': 'x'}, 'patch')
        assert r.status_code == 409 and r.json()['codigo'] == 'no_es_manual'
        assert r.json()['recurso'] == {'tipo': 'auxiliar_apertura', 'id': None, 'api': '/contabilidad/api/apertura/cartera/'}
        r = aa.enviar(f.client, f'{MANUALES}{de_cartera.pk}/descartar/', f.empresa, {'version': 1, 'motivo': 'x'})
        assert r.status_code == 409 and r.json()['codigo'] == 'no_es_manual'
        assert Contabilizacion.objects.get(pk=de_cartera.pk).estado == 'borrador'


class TestDescartar:

    def test_descartar(self, f):
        e = nuevo(f)
        url = f'{MANUALES}{e["id"]}/descartar/'
        r = aa.enviar(f.client, url, f.empresa, {'version': 1})
        assert r.status_code == 400 and r.json()['errores'] == {'motivo': [T['motivo_descarte']]}
        r = aa.enviar(f.client, url, f.empresa, {'version': 1, 'motivo': 'Se registró dos veces'})
        assert r.status_code == 200, r.content
        descartado = r.json()['asiento']
        assert (descartado['estado'], descartado['version']) == ('descartado', 2)
        assert descartado['descarte']['motivo'] == 'Se registró dos veces' and descartado['descarte']['por'] == f.usuario.username
        assert all(v is False for v in descartado['capacidades'].values())
        assert acciones('asiento_manual_guardado')[-1]['accion'] == 'descarte'
        # Otra vez, o confirmarlo después: 409; nada llega al libro.
        assert aa.enviar(f.client, url, f.empresa, {'version': 2, 'motivo': 'otra vez'}).json()['codigo'] == 'estado'
        assert aa.confirmar(f.client, f.empresa, descartado).json()['codigo'] == 'estado'
        # REV-P6-5 (b): el doble clic (el mismo envío, con la versión 1) dice que ya no está en borrador, no que otra
        # persona lo cambió; confirmar con la versión que se tenía abierta, igual.
        repetido = aa.enviar(f.client, url, f.empresa, {'version': 1, 'motivo': 'Se registró dos veces'})
        assert repetido.status_code == 409 and repetido.json()['codigo'] == 'estado' and repetido.json()['error'] == T['estado']
        assert (repetido.json()['estado'], repetido.json()['asiento']['version']) == ('descartado', 2)
        assert aa.confirmar(f.client, f.empresa, descartado, version=1).json()['codigo'] == 'estado'
        assert Asiento.objects.count() == 0 and len(acciones('asiento_manual_guardado')) == 2

    def test_un_borrador_cuenta_como_pendiente_de_confirmar_hasta_que_se_descarta(self, f):
        def causas():
            r = aa.leer(f.client, DIARIO, f.empresa, 'desde=2026-01-01&hasta=2026-01-31').json()
            return {c['codigo']: c.get('cantidad') for c in r['causas_detalle']}
        e = nuevo(f)
        assert causas()['pendientes_de_confirmar'] == 1
        aa.enviar(f.client, f'{MANUALES}{e["id"]}/descartar/', f.empresa, {'version': 1, 'motivo': 'No va'})
        assert 'pendientes_de_confirmar' not in causas()


# ---------------------------------------------------------------- confirmar

class TestConfirmar:

    def test_el_asiento_manual_entra_al_libro(self, f):
        tercero = {'tipo': 'otro', 'identificacion': '0912345678', 'nombre': 'SOCIO FICTICIO'}
        e = nuevo(f, lineas=aa.lineas((f.c['caja'], '100.00', None, {'concepto': 'Depósito del socio'}),
                                      (f.c['capital'], None, '100.00', {'tercero': tercero})))
        r = aa.confirmar(f.client, f.empresa, e, clave='confirmar-0001')
        assert r.status_code == 200, r.content
        confirmado = r.json()
        asiento = Asiento.objects.get()
        assert confirmado['repetido'] is False
        assert {k: confirmado['asiento'][k] for k in ('id', 'version', 'estado', 'asiento', 'confirmado_por')} == {
            'id': e['id'], 'version': 2, 'estado': 'confirmado',
            'asiento': {'id': asiento.pk, 'numero': '2026-000001', 'fecha': '2026-01-15'}, 'confirmado_por': f.usuario.username}
        assert confirmado['asiento']['capacidades'] == {**dict.fromkeys(bandeja.CAPACIDADES, False), 'reversar': True}
        # El asiento: manual, sin origen, con su motivo, quien confirma y la clave del envío; sus líneas, tal cual.
        assert (asiento.tipo, asiento.origen_tipo, asiento.origen_id, asiento.concepto, asiento.motivo, asiento.creado_por_nombre,
                asiento.clave, asiento.total_debe) == ('manual', '', None, 'Aporte de capital',
                                                       'Aporte del socio según acta de enero', f.usuario.username,
                                                       'confirmar-0001', Decimal('100.00'))
        assert list(LineaAsiento.objects.filter(asiento=asiento).order_by('orden').values_list(
            'cuenta_id', 'debe', 'haber', 'concepto', 'tercero_tipo', 'tercero_identificacion', 'documento_tipo')) == [
            (f.c['caja'].pk, Decimal('100.00'), Decimal('0.00'), 'Depósito del socio', '', '', ''),
            (f.c['capital'].pk, Decimal('0.00'), Decimal('100.00'), '', 'otro', '0912345678', '')]
        assert saldo(f.c['caja']) == {'debe': '100.00', 'haber': '0.00'} and saldo(f.c['capital']) == {'debe': '0.00',
                                                                                                       'haber': '100.00'}
        assert all(c['ok'] for c in diario.verificar(2026)['comprobaciones'])
        expediente = Contabilizacion.objects.get(pk=e['id'])
        assert (expediente.estado, expediente.asiento_id, expediente.clave_confirmacion, expediente.confirmado_por_id) == (
            'confirmado', asiento.pk, 'confirmar-0001', f.usuario.pk)
        assert acciones('asiento_confirmado') == [{'expediente': e['id'], 'version': 2,
                                                   'asiento': {'id': asiento.pk, 'numero': '2026-000001'}, 'tipo': 'manual',
                                                   'fecha': '2026-01-15', 'importe': '100.00', 'sin_respaldo': False}]
        diario_ = aa.leer(f.client, f'{DIARIO}{asiento.pk}/', f.empresa).json()['asiento']
        assert (diario_['tipo'], diario_['origen'], diario_['estado']) == ('manual', None, 'vigente')

    def test_doble_confirmacion(self, f):
        e = nuevo(f)
        primera = aa.confirmar(f.client, f.empresa, e, clave='confirmar-doble-1')
        otra_vez = aa.confirmar(f.client, f.empresa, e, clave='confirmar-doble-1')
        assert (primera.status_code, otra_vez.status_code) == (200, 200)
        assert otra_vez.json() == {**primera.json(), 'repetido': True}
        otra_clave = aa.confirmar(f.client, f.empresa, e, clave='confirmar-doble-2', version=2)
        assert otra_clave.status_code == 409 and otra_clave.json()['codigo'] == 'ya_confirmado'
        assert otra_clave.json()['asiento']['asiento'] == primera.json()['asiento']['asiento']
        assert Asiento.objects.count() == 1 and EjercicioContable.objects.get(anio=2026).ultimo_numero == 1
        assert len(acciones('asiento_confirmado')) == 1

    def test_la_clave_de_otra_confirmacion(self, f):
        uno, dos = nuevo(f), nuevo(f)
        assert aa.confirmar(f.client, f.empresa, uno, clave='confirmar-compartida').status_code == 200
        r = aa.confirmar(f.client, f.empresa, dos, clave='confirmar-compartida')
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada'
        assert Contabilizacion.objects.get(pk=dos['id']).estado == 'borrador' and Asiento.objects.count() == 1

    def test_version_y_clave(self, f):
        e = nuevo(f)
        url = f'{ASIENTOS}{e["id"]}/confirmar/'
        assert aa.enviar(f.client, url, f.empresa, {'version': 1}).json()['codigo'] == 'clave'
        r = aa.enviar(f.client, url, f.empresa, {'clave': ac.clave('c')})
        assert r.status_code == 400 and r.json()['errores'] == {'version': [T['version_falta']]}
        r = aa.confirmar(f.client, f.empresa, e, version=5)
        assert r.status_code == 409 and r.json()['codigo'] == 'version' and Asiento.objects.count() == 0

    def test_periodo_cerrado_el_borrador_sigue_igual(self, f):
        e = nuevo(f)
        PeriodoContable.objects.create(anio=2026, mes=1, estado='cerrado', cerrado_en=timezone.now(), cerrado_por_nombre='x')
        r = aa.confirmar(f.client, f.empresa, e)
        assert r.status_code == 409 and r.json()['codigo'] == 'periodo_cerrado' and r.json()['periodo'] == '2026-01'
        guardado = Contabilizacion.objects.get(pk=e['id'])
        assert (guardado.estado, guardado.version, guardado.asiento_id) == ('borrador', 1, None)
        assert Asiento.objects.count() == 0 and not acciones('asiento_confirmado')

    def test_anterior_al_corte(self, f):
        """Un borrador que quedó antes del inicio de la contabilidad (el corte se movió después de guardarlo)."""
        borrador = ac.asiento_manual(f.empresa, [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '10.00')],
                                     fecha=date(2025, 12, 20))
        r = aa.confirmar(f.client, f.empresa, borrador)
        assert r.status_code == 409 and r.json()['codigo'] == 'anterior_al_corte'
        assert Contabilizacion.objects.get(pk=borrador.pk).estado == 'borrador' and Asiento.objects.count() == 0

    def test_cuenta_desactivada_entre_guardar_y_confirmar(self, f):
        e = nuevo(f)
        Cuenta.objects.filter(pk=f.c['capital'].pk).update(activa=False)
        r = aa.confirmar(f.client, f.empresa, e)
        assert r.status_code == 400 and r.json()['codigo'] == 'cuenta_inactiva'
        assert r.json()['errores'] == {'lineas.1.cuenta_id': [diario.LINEA['cuenta_inactiva']]}
        assert Contabilizacion.objects.get(pk=e['id']).estado == 'borrador' and Asiento.objects.count() == 0

    def test_lo_que_no_es_manual_no_se_confirma_aqui(self, f):
        de_cartera = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=55, evento='registro',
                                                    estado='borrador', creado_por_nombre='x')
        r = aa.confirmar(f.client, f.empresa, de_cartera)
        assert r.status_code == 409 and r.json()['codigo'] == 'no_es_manual' and 'recurso' in r.json()
        assert Asiento.objects.count() == 0
        # REV-P6-1: ya confirmado en su flujo, las tres rutas del expediente responden lo mismo (se anula desde la
        # cartera) y el diario también; no `ya_confirmado` («revérsalo desde el diario»), que el diario rechaza.
        cobro = ac.contabilizar(f.empresa, [(f.c['bancos'], 7, 0), (f.c['clientes'], 0, 7)], tipo='origen', motivo='',
                                origen=('aplicacion_auxiliar', 77, 'registro'))
        confirmado = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=77, evento='registro',
                                                    estado='confirmado', asiento=cobro, creado_por_nombre='x')
        for r in (aa.confirmar(f.client, f.empresa, confirmado, clave='confirmar-cartera-1'),
                  aa.enviar(f.client, f'{MANUALES}{confirmado.pk}/', f.empresa, {'version': 1, 'concepto': 'x'}, 'patch'),
                  aa.enviar(f.client, f'{MANUALES}{confirmado.pk}/descartar/', f.empresa, {'version': 1, 'motivo': 'x'})):
            assert r.status_code == 409 and r.json() == {
                'error': T['no_es_manual_cartera'], 'codigo': 'no_es_manual',
                'recurso': {'tipo': 'auxiliar_apertura', 'id': None, 'api': '/contabilidad/api/apertura/cartera/'}}
        r = aa.reversar(f.client, f.empresa, cobro.pk)
        assert r.status_code == 409 and r.json()['codigo'] == 'no_reversable' and r.json()['error'] == T['no_reversable_cartera']
        guardado = Contabilizacion.objects.get(pk=confirmado.pk)
        assert (guardado.estado, guardado.version, guardado.clave_confirmacion) == ('confirmado', 1, None)
        assert Asiento.objects.count() == 1

    def test_sin_respaldo_en_la_confirmacion(self, f):
        e = nuevo(f, referencia='')
        r = aa.confirmar(f.client, f.empresa, e)
        assert r.json()['asiento']['sin_respaldo'] is True and acciones('asiento_confirmado')[0]['sin_respaldo'] is True

    def test_el_borrador_deja_de_estar_pendiente(self, f):
        e = nuevo(f)
        consulta = 'desde=2026-01-01&hasta=2026-01-31'
        codigos = [c['codigo'] for c in aa.leer(f.client, DIARIO, f.empresa, consulta).json()['causas_detalle']]
        assert 'pendientes_de_confirmar' in codigos
        aa.confirmar(f.client, f.empresa, e)
        codigos = [c['codigo'] for c in aa.leer(f.client, DIARIO, f.empresa, consulta).json()['causas_detalle']]
        assert 'pendientes_de_confirmar' not in codigos

    def test_expediente_que_no_existe(self, f):
        r = aa.confirmar(f.client, f.empresa, {'id': 999_999, 'version': 1})
        assert r.status_code == 404 and r.json() == {'error': bandeja.TEXTOS['no_existe'], 'codigo': 'no_existe'}


# ---------------------------------------------------------------- reverso desde el diario

class TestReversar:

    def test_reversar_un_asiento_manual(self, f):
        e = aa.registrado(f.client, f.empresa, f.c)
        asiento_id = e['asiento']['id']
        r = aa.reversar(f.client, f.empresa, asiento_id, clave='reverso-0001', motivo='Importe equivocado')
        assert r.status_code == 201, r.content
        reverso = Asiento.objects.get(reversa_de_id=asiento_id)
        datos = r.json()
        assert {k: datos[k] for k in ('reverso', 'asiento', 'repetido')} == {
            'reverso': {'id': reverso.pk, 'numero': '2026-000002', 'fecha': '2026-01-15', 'tipo': 'reverso',
                        'reversa_de': {'id': asiento_id, 'numero': '2026-000001'}},
            'asiento': {'id': asiento_id, 'numero': '2026-000001', 'estado': 'reversado',
                        'reversado_por': {'id': reverso.pk, 'numero': '2026-000002'}},
            'repetido': False}
        assert (datos['expediente']['id'], datos['expediente']['estado'], datos['expediente']['version']) == (e['id'], 'anulado', 3)
        assert datos['expediente']['reverso'] == {'id': reverso.pk, 'numero': '2026-000002', 'fecha': '2026-01-15'}
        assert (reverso.motivo, reverso.clave, reverso.creado_por_nombre) == ('Importe equivocado', 'reverso-0001',
                                                                             f.usuario.username)
        # Nada se editó ni se borró: dos asientos, y los acumulados se compensan.
        assert Asiento.objects.count() == 2
        assert saldo(f.c['caja']) == {'debe': '100.00', 'haber': '100.00'}
        assert all(c['ok'] for c in diario.verificar(2026)['comprobaciones'])
        assert acciones('asiento_reversado') == [{
            'asiento': {'id': asiento_id, 'numero': '2026-000001'}, 'tipo': 'manual',
            'reverso': {'id': reverso.pk, 'numero': '2026-000002', 'fecha': '2026-01-15'}, 'expediente': e['id'],
            'motivo': 'Importe equivocado'}]

    def test_una_vez(self, f):
        e = aa.registrado(f.client, f.empresa, f.c)
        asiento_id = e['asiento']['id']
        primero = aa.reversar(f.client, f.empresa, asiento_id, clave='reverso-una-1')
        repetido = aa.reversar(f.client, f.empresa, asiento_id, clave='reverso-una-1')
        assert (primero.status_code, repetido.status_code) == (201, 200)
        assert repetido.json()['repetido'] is True and repetido.json()['reverso'] == primero.json()['reverso']
        otra = aa.reversar(f.client, f.empresa, asiento_id, clave='reverso-una-2')
        assert otra.status_code == 409 and otra.json()['codigo'] == 'ya_reversado'
        assert otra.json()['reverso']['id'] == primero.json()['reverso']['id']
        assert Asiento.objects.count() == 2 and len(acciones('asiento_reversado')) == 1
        # El reverso no se reversa.
        r = aa.reversar(f.client, f.empresa, primero.json()['reverso']['id'])
        assert r.status_code == 409 and r.json()['codigo'] == 'no_reversable' and r.json()['error'] == T['no_reversable_reverso']

    def test_la_clave_de_otro_asiento(self, f):
        uno = aa.registrado(f.client, f.empresa, f.c)
        dos = aa.registrado(f.client, f.empresa, f.c)
        assert aa.reversar(f.client, f.empresa, uno['asiento']['id'], clave='reverso-compartido').status_code == 201
        r = aa.reversar(f.client, f.empresa, dos['asiento']['id'], clave='reverso-compartido')
        assert r.status_code == 409 and r.json()['codigo'] == 'clave_usada'
        assert Asiento.objects.get(pk=dos['asiento']['id']).reversado_por_id is None

    def test_no_reversables(self, f):
        apertura = ac.contabilizar(f.empresa, [(f.c['caja'], 10, 0), (f.c['capital'], 0, 10)], tipo='apertura',
                                   fecha=aa.CORTE, motivo='', origen=('apertura', 1, 'confirmacion'))
        ajuste = ac.contabilizar(f.empresa, [(f.c['caja'], 5, 0), (f.c['capital'], 0, 5)], tipo='ajuste',
                                 origen=('apertura', 1, 'ajuste-1'))
        cobro = ac.contabilizar(f.empresa, [(f.c['bancos'], 7, 0), (f.c['clientes'], 0, 7)], tipo='origen', motivo='',
                                origen=('aplicacion_auxiliar', 77, 'registro'))
        expediente = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=77, evento='registro',
                                                    estado='confirmado', asiento=cobro, creado_por_nombre='x')
        venta = ac.contabilizar(f.empresa, [(f.c['clientes'], 3, 0), (f.c['ventas'], 0, 3)], tipo='origen', motivo='',
                                origen=('venta', 9, 'emision'))
        for asiento, texto, del_expediente in ((apertura, T['no_reversable_apertura'], None),
                                               (ajuste, T['no_reversable_apertura_ajuste'], None),
                                               (cobro, T['no_reversable_cartera'], expediente.pk),
                                               (venta, T['no_reversable_origen'], None)):
            # Antes que los errores de campo (sin motivo): es un conflicto.
            r = aa.reversar(f.client, f.empresa, asiento.pk, motivo='')
            assert r.status_code == 409 and r.json()['codigo'] == 'no_reversable', (asiento.tipo, r.content)
            assert r.json()['error'] == texto and r.json()['asiento'] == {'id': asiento.pk, 'numero': asiento.numero_completo}
            if asiento.tipo != 'apertura':
                assert r.json()['expediente'] == del_expediente
        assert Asiento.objects.filter(tipo='reverso').count() == 0 and not acciones('asiento_reversado')

    def test_historico_y_manual_sin_expediente(self, f):
        historico = ac.contabilizar(f.empresa, [(f.c['caja'], 8, 0), (f.c['capital'], 0, 8)], tipo='historico', motivo='')
        manual = ac.contabilizar(f.empresa, [(f.c['caja'], 9, 0), (f.c['capital'], 0, 9)], tipo='manual')
        for asiento in (historico, manual):
            r = aa.reversar(f.client, f.empresa, asiento.pk)
            assert r.status_code == 201 and r.json()['expediente'] is None, r.content
        assert acciones('asiento_reversado')[0]['expediente'] is None

    def test_motivo_y_fecha(self, f):
        e = aa.registrado(f.client, f.empresa, f.c)
        asiento_id = e['asiento']['id']
        r = aa.reversar(f.client, f.empresa, asiento_id, motivo='  ', fecha='20/01/2026')
        assert r.status_code == 400 and r.json()['errores'] == {'motivo': [T['motivo_reverso']], 'fecha': [T['fecha']]}
        r = aa.reversar(f.client, f.empresa, asiento_id, fecha='2026-01-10')
        assert r.status_code == 400 and r.json()['codigo'] == 'fecha_del_reverso'
        manana = timezone.localdate() + timedelta(days=1)
        r = aa.reversar(f.client, f.empresa, asiento_id, fecha=manana.isoformat())
        assert r.status_code == 400 and r.json()['codigo'] == 'fecha_futura'
        assert Asiento.objects.count() == 1 and Contabilizacion.objects.get(pk=e['id']).estado == 'confirmado'

    def test_periodo_cerrado_y_otra_fecha(self, f):
        e = aa.registrado(f.client, f.empresa, f.c)
        PeriodoContable.objects.create(anio=2026, mes=1, estado='cerrado', cerrado_en=timezone.now(), cerrado_por_nombre='x')
        r = aa.reversar(f.client, f.empresa, e['asiento']['id'])
        assert r.status_code == 409 and r.json()['codigo'] == 'periodo_cerrado'
        assert Contabilizacion.objects.get(pk=e['id']).estado == 'confirmado'
        r = aa.reversar(f.client, f.empresa, e['asiento']['id'], fecha='2026-02-10')
        assert r.status_code == 201 and r.json()['reverso']['fecha'] == '2026-02-10'
        assert saldo(f.c['caja'], mes=2) == {'debe': '0.00', 'haber': '100.00'}

    def test_asiento_que_no_existe(self, f):
        r = aa.reversar(f.client, f.empresa, 999_999)
        assert r.status_code == 404 and r.json() == {'error': T['no_existe_asiento'], 'codigo': 'no_existe'}


# ---------------------------------------------------------------- la auditoría, dentro de la transacción de su acción

class TestAuditoriaEnLaTransaccion:
    """bloque3-minimo.md §5 (REV-P6-4): si la auditoría de una acción no se puede escribir, la acción no deja nada. Con la
    auditoría fuera de su transacción, lo hecho quedaría guardado sin su rastro."""

    @pytest.fixture
    def sin_auditoria(self, monkeypatch):
        def falla(*args, **kwargs):
            raise RuntimeError('la auditoría no se pudo escribir')
        return lambda: monkeypatch.setattr(asientos_manuales, 'audit', falla)

    def test_alta(self, f, sin_auditoria):
        sin_auditoria()
        with pytest.raises(RuntimeError):
            alta(f)
        assert nada_escrito() == (0, 0, 0)

    def test_edicion_y_descarte(self, f, sin_auditoria):
        e = nuevo(f)
        sin_auditoria()
        with pytest.raises(RuntimeError):
            aa.enviar(f.client, f'{MANUALES}{e["id"]}/', f.empresa, {'version': 1, 'concepto': 'Aporte corregido'}, 'patch')
        with pytest.raises(RuntimeError):
            aa.enviar(f.client, f'{MANUALES}{e["id"]}/descartar/', f.empresa, {'version': 1, 'motivo': 'No va'})
        guardado = Contabilizacion.objects.get(pk=e['id'])
        assert (guardado.estado, guardado.version, guardado.hecho) == (
            'borrador', 1, {'concepto': 'Aporte de capital', 'referencia': aa.REFERENCIA})

    def test_confirmar(self, f, sin_auditoria):
        e = nuevo(f)
        sin_auditoria()
        with pytest.raises(RuntimeError):
            aa.confirmar(f.client, f.empresa, e)
        guardado = Contabilizacion.objects.get(pk=e['id'])
        assert (guardado.estado, guardado.version, guardado.asiento_id, guardado.clave_confirmacion) == (
            'borrador', 1, None, None)
        assert (Asiento.objects.count(), saldo(f.c['caja'])) == (0, None)

    def test_reversar(self, f, sin_auditoria):
        e = aa.registrado(f.client, f.empresa, f.c)
        sin_auditoria()
        with pytest.raises(RuntimeError):
            aa.reversar(f.client, f.empresa, e['asiento']['id'])
        assert list(Asiento.objects.values_list('pk', 'reversado_por_id')) == [(e['asiento']['id'], None)]
        guardado = Contabilizacion.objects.get(pk=e['id'])
        assert (guardado.estado, guardado.version) == ('confirmado', 2)
        assert saldo(f.c['caja']) == {'debe': '100.00', 'haber': '0.00'}


# ---------------------------------------------------------------- el movimiento posterior del recorrido

class TestMovimientoPosterior:

    def test_asiento_manual_de_100_sobre_la_apertura_didactica(self, client, empresa):
        """C6-A §4 confirmada con sus servicios (con respaldo), y la operación posterior: un manual de 100 (Bancos contra
        Capital) que actualiza los acumulados del libro sin tocar la apertura."""
        cuentas = ac.plan_minimo(empresa)
        hecho = ac.apertura_con_cartera(empresa, cuentas)
        aa.entrar(client, empresa)
        e = aa.registrado(client, empresa, cuentas, lineas=aa.lineas((cuentas['bancos'], '100.00', None),
                                                                     (cuentas['capital'], None, '100.00')))
        with company_context(empresa):
            assert saldo(cuentas['bancos'], 2025, 12) == {'debe': '5000.00', 'haber': '0.00'}
            assert saldo(cuentas['bancos']) == {'debe': '100.00', 'haber': '0.00'}
            assert saldo(cuentas['capital']) == {'debe': '0.00', 'haber': '100.00'}
            assert all(c['ok'] for anio in (2025, 2026) for c in diario.verificar(anio)['comprobaciones'])
            assert Asiento.objects.filter(tipo='apertura').get().pk == hecho['apertura'].asiento_id
        lista = aa.leer(client, aa.DIARIO, empresa, 'desde=2026-01-01&hasta=2026-01-31').json()
        assert [(a['tipo'], a['totales']['debe']) for a in lista['asientos']] == [('manual', '100.00')]
        assert e['avisos'][0]['codigo'] == 'cuenta_con_detalle'   # Bancos declara su detalle (H7)


# ---------------------------------------------------------------- roles, licencia, empresas

def _escenario(f):
    """Un borrador para editar, otro para descartar, otro para confirmar y un manual confirmado para reversar."""
    filas = [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '10.00')]
    return SimpleNamespace(editar=ac.asiento_manual(f.empresa, filas), descartar=ac.asiento_manual(f.empresa, filas),
                           confirmar=ac.asiento_manual(f.empresa, filas),
                           reversar=ac.asiento_manual(f.empresa, filas, confirmado=True))


class TestRolesYNegativas:

    @pytest.mark.parametrize('rol, ver, escribir', [
        (ROLE_OWNER, True, True), (ROLE_ADMIN, True, True), (ROLE_ACCOUNTANT, True, True), (ROLE_READONLY, True, False),
        (ROLE_SELLER, False, False), (ROLE_CLIENT, False, False),
    ])
    def test_matriz_de_roles(self, client, f, rol, ver, escribir):
        e = _escenario(f)
        client.logout()
        aa.entrar(client, f.empresa, rol, nombre=f'matriz.{str(rol).lower()}')
        empresa = f.empresa
        lecturas = (ASIENTOS, f'{ASIENTOS}{e.editar.pk}/')
        envios = (
            ('add_asiento', MANUALES, aa.borrador(f.c), 'post', 201),
            ('add_asiento', f'{MANUALES}{e.editar.pk}/', {'version': 1, 'concepto': 'Editado'}, 'patch', 200),
            ('add_asiento', f'{MANUALES}{e.descartar.pk}/descartar/', {'version': 1, 'motivo': 'No va'}, 'post', 200),
            ('change_asiento', f'{ASIENTOS}{e.confirmar.pk}/confirmar/', {'version': 1, 'clave': ac.clave('c')}, 'post', 200),
            ('change_reverso_asiento', f'{DIARIO}{e.reversar.asiento_id}/reversar/',
             {'clave': ac.clave('r'), 'motivo': 'Prueba de roles'}, 'post', 201),
        )
        for url in lecturas:
            r = aa.leer(client, url, empresa)
            assert r.status_code == (200 if ver else 403), (rol, url, r.content)
            if not ver:
                assert r.json()['codigo'] == 'sin_permiso' and r.json()['permisos'] == ['view_asiento']
        for permiso, url, datos, metodo, esperado in envios:
            r = aa.enviar(client, url, empresa, datos, metodo)
            assert r.status_code == (esperado if escribir else 403), (rol, url, r.content)
            if not escribir:
                assert r.json()['codigo'] == 'sin_permiso' and r.json()['permisos'] == [permiso]
        if not escribir:
            assert (Contabilizacion.objects.filter(origen_tipo='manual').count(), Asiento.objects.count()) == (4, 1)
            assert Contabilizacion.objects.get(pk=e.editar.pk).version == 1

    def test_la_funcion_asientos_manuales_esta_encendida(self, client, f):
        assert construccion.construido('asientos_manuales')
        funcion = aa.leer(client, '/contabilidad/api/capacidades/', f.empresa).json()['funciones']['asientos_manuales']
        assert (funcion['estado'], funcion['acciones']) == (
            'disponible', {'ver': True, 'registrar': True, 'confirmar': True, 'reversar': True})
        client.logout()
        aa.entrar(client, f.empresa, ROLE_READONLY, nombre='consulta.capacidades')
        funcion = aa.leer(client, '/contabilidad/api/capacidades/', f.empresa).json()['funciones']['asientos_manuales']
        assert funcion['acciones'] == {'ver': True, 'registrar': False, 'confirmar': False, 'reversar': False}
        lista = aa.leer(client, ASIENTOS, f.empresa).json()
        assert lista['capacidades'] == {'registrar': False, 'confirmar': False, 'reversar': False, 'procesar': False}

    def test_plan_vencido_se_consulta_y_no_se_escribe(self, f):
        from core.suscripciones.models import SubscriptionPeriod
        e = _escenario(f)
        SubscriptionPeriod.objects.filter(company=f.empresa).update(ends_at=timezone.now() - timedelta(days=1))
        assert aa.leer(f.client, ASIENTOS, f.empresa).status_code == 200
        detalle = aa.leer(f.client, f'{ASIENTOS}{e.editar.pk}/', f.empresa)
        assert detalle.status_code == 200 and detalle.json()['asiento']['capacidades']['confirmar'] is False
        for url, datos in ((MANUALES, aa.borrador(f.c)),
                           (f'{ASIENTOS}{e.confirmar.pk}/confirmar/', {'version': 1, 'clave': ac.clave('c')}),
                           (f'{DIARIO}{e.reversar.asiento_id}/reversar/', {'clave': ac.clave('r'), 'motivo': 'x'})):
            r = aa.enviar(f.client, url, f.empresa, datos)
            assert r.status_code == 403 and r.json()['codigo'] == 'plan', url
        assert (Contabilizacion.objects.count(), Asiento.objects.count()) == (4, 1)

    def test_pestana_vieja_sin_empresa_y_metodo(self, f, empresa_b):
        from django.contrib.auth.models import Group
        e = _escenario(f)
        usuario = helpers.crear_usuario('asientos.dos.empresas', f.empresa, ROLE_OWNER)
        Membership.objects.create(user=usuario, company=empresa_b, group=Group.objects.get(name=ROLE_OWNER))
        helpers.iniciar_sesion(f.client, usuario, empresa=f.empresa)
        f.client.post('/empresas/cambiar/', {'company': empresa_b.pk})
        assert aa.leer(f.client, ASIENTOS, f.empresa).json()['codigo'] == 'empresa_cambiada'
        r = aa.enviar(f.client, f'{ASIENTOS}{e.confirmar.pk}/confirmar/', f.empresa, {'version': 1, 'clave': ac.clave('c')})
        assert r.status_code == 409 and r.json()['codigo'] == 'empresa_cambiada'
        f.client.post('/empresas/cambiar/', {'company': f.empresa.pk})
        r = f.client.post(MANUALES, json.dumps(aa.borrador(f.c)), content_type='application/json')
        assert r.status_code == 409 and r.json()['codigo'] == 'sin_empresa'
        assert aa.leer(f.client, MANUALES, f.empresa).status_code == 405
        r = aa.enviar(f.client, ASIENTOS, f.empresa, {})
        assert r.status_code == 405 and r['Allow'] == 'GET'
        assert (Contabilizacion.objects.filter(estado='borrador').count(), Asiento.objects.count()) == (3, 1)

    def test_dos_empresas(self, f, empresa_b):
        otras = ac.plan_minimo(empresa_b)
        ac.inicio_directo(empresa_b)
        ajeno = ac.asiento_manual(empresa_b, [(otras['caja'], '1.00', 0), (otras['capital'], 0, '1.00')])
        ajeno_confirmado = ac.asiento_manual(empresa_b, [(otras['caja'], '2.00', 0), (otras['capital'], 0, '2.00')],
                                             confirmado=True)
        assert aa.leer(f.client, f'{ASIENTOS}{ajeno.pk}/', f.empresa).status_code == 404
        assert aa.enviar(f.client, f'{MANUALES}{ajeno.pk}/', f.empresa, {'version': 1, 'concepto': 'x'}, 'patch').status_code == 404
        assert aa.enviar(f.client, f'{MANUALES}{ajeno.pk}/descartar/', f.empresa, {'version': 1, 'motivo': 'x'}).status_code == 404
        assert aa.confirmar(f.client, f.empresa, ajeno).status_code == 404
        assert aa.reversar(f.client, f.empresa, ajeno_confirmado.asiento_id).status_code == 404
        assert aa.leer(f.client, ASIENTOS, f.empresa, 'mes=todos').json()['asientos'] == []
        with company_context(empresa_b):
            assert Contabilizacion.objects.get(pk=ajeno.pk).estado == 'borrador'
            assert Asiento.objects.get(pk=ajeno_confirmado.asiento_id).reversado_por_id is None
