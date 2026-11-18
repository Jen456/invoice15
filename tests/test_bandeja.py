"""Bandeja de asientos (bloque 3, Parte D, en lo mínimo del recorrido contable; paquete P6): GET asientos/ y
GET asientos/<id>/, por la API. Datos ficticios.

- forma exacta de la lista y de un expediente: los asientos manuales y los de los cobros de la cartera inicial (con sus
  capacidades en falso, `sin_respaldo: null` y `recurso` hacia la cartera); `null` en lo que es del motor;
- filtros (mes, estado, evento, origen, excepción, sin respaldo, páginas), el mes en curso por defecto, `mes=todos`, los
  400 por campo;
- resumen: por estado, por excepción, sin respaldo y lo pendiente de confirmar de todos los meses;
- un expediente con su `hecho`, su tesorería y su `historial` (su asiento y su reverso); el id es de expediente;
- consultas constantes con 2 y con 20 expedientes."""
from datetime import date
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.contabilidad import bandeja
from core.contabilidad.models import Contabilizacion
from core.tenancy.context import company_context
from tests import ayudas_asientos as aa
from tests import ayudas_contables as ac

pytestmark = pytest.mark.django_db

ASIENTOS = aa.ASIENTOS
NINGUNA = dict.fromkeys(bandeja.CAPACIDADES, False)


@pytest.fixture
def f(client, empresa):
    cuentas = ac.plan_minimo(empresa)
    ac.inicio_directo(empresa, aa.CORTE)
    usuario = aa.entrar(client, empresa)
    with company_context(empresa):
        yield SimpleNamespace(empresa=empresa, c=cuentas, client=client, usuario=usuario)


@pytest.fixture
def cartera(client, empresa):
    """La apertura didáctica de C6-A §4 confirmada (con sus dos facturas de cartera inicial) y el propietario."""
    cuentas = ac.plan_minimo(empresa)
    hecho = ac.apertura_con_cartera(empresa, cuentas)
    usuario = aa.entrar(client, empresa)
    with company_context(empresa):
        yield SimpleNamespace(empresa=empresa, c=cuentas, client=client, usuario=usuario, **hecho)


def lista(f, consulta=''):
    r = aa.leer(f.client, ASIENTOS, f.empresa, consulta)
    assert r.status_code == 200, r.content
    return r.json()


class TestLista:

    def test_forma_con_manuales_y_un_cobro_de_cartera(self, cartera):
        f = cartera
        factura = f.facturas[0]
        cobro = ac.aplicacion(f.empresa, factura, '500.00', contrapartida=f.c['bancos'], fecha=date(2026, 1, 10))
        de_cobro = ac.expediente_de(f.empresa, cobro)
        borrador = aa.alta(f.client, f.empresa, f.c, referencia='').json()['asiento']
        confirmado = aa.registrado(f.client, f.empresa, f.c, fecha='2026-01-20')
        datos = lista(f, 'mes=2026-01')
        assert [a['id'] for a in datos['asientos']] == [de_cobro.pk, borrador['id'], confirmado['id']]   # por fecha
        assert datos['asientos'][0] == {
            'id': de_cobro.pk, 'version': 1, 'fecha': '2026-01-10', 'origen': 'aplicacion_auxiliar', 'evento': 'registro',
            'concepto': '', 'motivo': '', 'referencia': None, 'sin_respaldo': None,
            'documento': {'tipo': 'aplicacion_auxiliar', 'id': cobro.pk, 'numero': factura.documento_numero, 'url': None,
                          'recurso': {'tipo': 'auxiliar_apertura', 'id': factura.pk,
                                      'api': f'/contabilidad/api/apertura/cartera/{factura.pk}/'}},
            'tercero': factura.tercero_nombre, 'importe': '500.00', 'estado': 'pendiente', 'lineas': [],
            'totales': {'debe': '0.00', 'haber': '0.00', 'cuadra': False}, 'excepciones': [], 'regla': None,
            'asiento': None, 'reverso': None, 'divergente': False, 'anulacion_pendiente': False, 'capacidades': NINGUNA,
            'avisos': [], 'creado_por': ac.AUTOR[1], 'creado_en': de_cobro.creado_en.isoformat(), 'confirmado_por': None,
            'confirmado_en': None, 'descarte': None}
        assert datos['asientos'][1] == borrador and datos['asientos'][1]['sin_respaldo'] is True
        assert datos['asientos'][2] == confirmado
        assert {k: v for k, v in datos.items() if k != 'asientos'} == {
            'mes': '2026-01',
            'resumen': {'por_estado': {'pendiente': 1, 'borrador': 1, 'con_excepcion': 0, 'confirmado': 1, 'anulado': 0,
                                       'sin_efecto': 0, 'descartado': 0},
                        'por_excepcion': [], 'sin_respaldo': 1, 'pendientes': [{'mes': '2026-01', 'cantidad': 1}],
                        'sin_expediente': None, 'sin_procesar': None,
                        'no_contabilizables': {'pruebas_o_sin_autorizar': None, 'calculado_en': None}},
            'motor': None,
            'capacidades': {'registrar': True, 'confirmar': True, 'reversar': True, 'procesar': False},
            'paginacion': {'pagina': 1, 'por_pagina': 100, 'total': 3, 'paginas': 1}}

    def test_filtros_y_paginas(self, f):
        filas = [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '10.00')]
        borrador = ac.asiento_manual(f.empresa, filas, fecha=date(2026, 1, 5))
        descuadrado = ac.asiento_manual(f.empresa, [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '9.00')],
                                        fecha=date(2026, 1, 6), tipo='ajuste')
        con_referencia = aa.alta(f.client, f.empresa, f.c, fecha='2026-01-07').json()['asiento']
        confirmado = ac.asiento_manual(f.empresa, filas, fecha=date(2026, 1, 8), confirmado=True)
        febrero = ac.asiento_manual(f.empresa, filas, fecha=date(2026, 2, 3))
        de_cartera = Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=4242, evento='registro',
                                                    estado='pendiente', fecha_contable=date(2026, 1, 9),
                                                    creado_por_nombre='x')
        # Dos descartados: uno sin referencia y otro descuadrado (con referencia), que conserva su excepción.
        descartados = []
        for cambios in ({'fecha': '2026-01-10', 'referencia': ''},
                        {'fecha': '2026-01-11', 'lineas': aa.lineas((f.c['caja'], '5.00', None), (f.c['capital'], None, '4.00'))}):
            e = aa.alta(f.client, f.empresa, f.c, **cambios).json()['asiento']
            r = aa.enviar(f.client, f'{aa.MANUALES}{e["id"]}/descartar/', f.empresa, {'version': 1, 'motivo': 'No va'})
            assert r.status_code == 200, r.content
            descartados.append(e['id'])

        def ids(consulta):
            return [a['id'] for a in lista(f, f'mes=2026-01&{consulta}')['asientos']]
        assert ids('') == [borrador.pk, descuadrado.pk, con_referencia['id'], confirmado.pk, de_cartera.pk, *descartados]
        assert ids('estado=borrador') == [borrador.pk, descuadrado.pk, con_referencia['id']]
        assert ids('estado=descartado') == descartados
        assert ids('evento=ajuste') == [descuadrado.pk]
        assert ids('origen_tipo=aplicacion_auxiliar&origen_id=4242') == [de_cartera.pk]
        # REV-P6-2: los filtros cuentan lo mismo que el resumen. La excepción, la de lo que sigue pendiente (no la que
        # conserva un descartado); sin respaldo y con respaldo, los manuales que no se descartaron (las ayudas no ponen
        # referencia; el alta por la API, sí).
        assert ids('codigo=asiento_descuadrado') == [descuadrado.pk]
        assert ids('sin_respaldo=1') == [borrador.pk, descuadrado.pk, confirmado.pk]
        assert ids('sin_respaldo=0') == [con_referencia['id']]
        assert ids('estado=descartado&sin_respaldo=1') == [] and ids('estado=descartado&codigo=asiento_descuadrado') == []
        assert ids('por_pagina=2&pagina=2') == [con_referencia['id'], confirmado.pk]
        assert lista(f, 'mes=2026-01&por_pagina=2')['paginacion'] == {'pagina': 1, 'por_pagina': 2, 'total': 7, 'paginas': 4}
        assert [a['id'] for a in lista(f, 'mes=2026-02')['asientos']] == [febrero.pk]
        assert [a['id'] for a in lista(f, 'mes=todos')['asientos']] == [
            borrador.pk, descuadrado.pk, con_referencia['id'], confirmado.pk, de_cartera.pk, *descartados, febrero.pk]
        resumen = lista(f, 'mes=2026-01&estado=confirmado')['resumen']   # el resumen es del mes, sin los demás filtros
        assert (resumen['por_estado']['borrador'], resumen['por_estado']['confirmado'], resumen['por_estado']['pendiente'],
                resumen['por_estado']['descartado']) == (3, 1, 1, 2)
        assert resumen['por_excepcion'] == [{'codigo': 'asiento_descuadrado', 'evento': 'ajuste', 'cantidad': 1}]
        assert resumen['sin_respaldo'] == 3
        assert lista(f, 'mes=2026-01&sin_respaldo=1')['paginacion']['total'] == resumen['sin_respaldo']
        assert lista(f, 'mes=2026-01&codigo=asiento_descuadrado')['paginacion']['total'] == sum(
            x['cantidad'] for x in resumen['por_excepcion'] if x['codigo'] == 'asiento_descuadrado')
        assert resumen['pendientes'] == [{'mes': '2026-01', 'cantidad': 3}, {'mes': '2026-02', 'cantidad': 1}]
        assert lista(f, 'mes=todos')['mes'] == 'todos'

    def test_sin_mes_el_mes_en_curso_y_lo_pendiente_de_otros_meses(self, f):
        ac.asiento_manual(f.empresa, [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '10.00')])
        datos = lista(f)
        hoy = timezone.localdate()
        assert datos['mes'] == f'{hoy:%Y-%m}' and datos['asientos'] == []
        assert datos['resumen']['pendientes'] == [{'mes': '2026-01', 'cantidad': 1}]

    @pytest.mark.parametrize('consulta, campos', [
        ('mes=2026-13', ['mes']), ('mes=enero', ['mes']), ('mes=1999-12', ['mes']), ('estado=vigente', ['estado']),
        ('origen_id=abc', ['origen_id']), ('sin_respaldo=quizas', ['sin_respaldo']), ('evento=' + 'e' * 31, ['evento']),
        ('pagina=0', ['pagina']), ('mes=x&estado=y&por_pagina=501', ['estado', 'mes', 'por_pagina']),
    ])
    def test_400_por_campo(self, f, consulta, campos):
        r = aa.leer(f.client, ASIENTOS, f.empresa, consulta)
        assert r.status_code == 400 and r.json()['codigo'] == 'validacion' and sorted(r.json()['errores']) == campos

    def test_sin_inicio_contable_responde_vacia(self, client, empresa):
        aa.entrar(client, empresa)
        r = aa.leer(client, ASIENTOS, empresa, 'mes=todos')
        assert r.status_code == 200 and r.json()['asientos'] == []
        assert r.json()['capacidades'] == {'registrar': False, 'confirmar': False, 'reversar': False, 'procesar': False}

    def test_consultas_constantes(self, f):
        filas = [(f.c['caja'], '10.00', 0), (f.c['capital'], 0, '10.00')]

        def consultas():
            with CaptureQueriesContext(connection) as capturadas:
                datos = lista(f, 'mes=todos')
            return len(capturadas), len(datos['asientos'])
        def de_cartera(n):
            Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=n, evento='registro',
                                           creado_por_nombre='x', fecha_contable=date(2026, 1, 9))
        ac.asiento_manual(f.empresa, filas, confirmado=True)
        ac.asiento_manual(f.empresa, filas)
        de_cartera(1)
        pocas, n = consultas()
        assert n == 3
        for i in range(18):
            ac.asiento_manual(f.empresa, filas, confirmado=i % 3 == 0)
        de_cartera(2)
        muchas, n = consultas()
        assert n == 22 and muchas == pocas, (pocas, muchas)


class TestExpediente:

    def test_un_manual_reversado_con_su_historial(self, f):
        # Unos borradores antes, para que el id del expediente no coincida con el del asiento.
        for _ in range(3):
            ac.asiento_manual(f.empresa, [(f.c['caja'], '1.00', 0), (f.c['capital'], 0, '1.00')])
        e = aa.registrado(f.client, f.empresa, f.c)
        reverso = aa.reversar(f.client, f.empresa, e['asiento']['id'], motivo='Importe equivocado').json()['reverso']
        r = aa.leer(f.client, f'{ASIENTOS}{e["id"]}/', f.empresa)
        assert r.status_code == 200, r.content
        datos = r.json()['asiento']
        assert e['id'] != e['asiento']['id'] and datos['id'] == e['id']
        assert (datos['estado'], datos['asiento']['id'], datos['reverso']['id']) == ('anulado', e['asiento']['id'], reverso['id'])
        assert datos['hecho'] == {'concepto': 'Aporte de capital', 'referencia': aa.REFERENCIA}
        assert (datos['huella_origen'], datos['tesoreria_cuenta']) == (None, None)
        assert [(h['id'], h['tipo'], h['estado'], h['reversa_de']) for h in datos['historial']] == [
            (e['asiento']['id'], 'manual', 'reversado', None), (reverso['id'], 'reverso', 'reverso', e['asiento']['id'])]
        assert datos['historial'][1]['motivo'] == 'Importe equivocado'
        assert datos['capacidades'] == NINGUNA
        # El mismo expediente en la lista, sin lo del detalle.
        de_la_lista = next(a for a in lista(f, 'mes=2026-01')['asientos'] if a['id'] == e['id'])
        assert de_la_lista == {k: v for k, v in datos.items() if k not in ('hecho', 'huella_origen', 'tesoreria_cuenta',
                                                                           'historial')}

    def test_un_cobro_de_cartera_contabilizado(self, cartera):
        f = cartera
        aplicacion, asiento = ac.cobro_contabilizado(f.empresa, f.facturas[0], '500.00', f.c['bancos'],
                                                     fecha=date(2026, 1, 10))
        expediente = ac.expediente_de(f.empresa, aplicacion)
        datos = aa.leer(f.client, f'{ASIENTOS}{expediente.pk}/', f.empresa).json()['asiento']
        assert (datos['estado'], datos['asiento']['id'], datos['sin_respaldo'], datos['capacidades']) == (
            'confirmado', asiento.pk, None, NINGUNA)
        assert datos['tesoreria_cuenta'] == {'id': f.c['bancos'].pk, 'codigo': '1.1.02', 'nombre': 'Bancos'}
        assert [(h['id'], h['tipo'], h['estado']) for h in datos['historial']] == [(asiento.pk, 'origen', 'vigente')]
        # Su asiento no se reversa desde el diario: se anula desde la cartera.
        r = aa.reversar(f.client, f.empresa, asiento.pk)
        assert r.status_code == 409 and r.json()['codigo'] == 'no_reversable' and r.json()['expediente'] == expediente.pk

    def test_no_existe(self, f, empresa_b):
        otras = ac.plan_minimo(empresa_b)
        ac.inicio_directo(empresa_b)
        ajeno = ac.asiento_manual(empresa_b, [(otras['caja'], '1.00', 0), (otras['capital'], 0, '1.00')])
        for pk in (ajeno.pk, 999_999):
            r = aa.leer(f.client, f'{ASIENTOS}{pk}/', f.empresa)
            assert r.status_code == 404 and r.json() == {'error': bandeja.TEXTOS['no_existe'], 'codigo': 'no_existe'}
