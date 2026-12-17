"""Concurrencia real de los asientos manuales en PostgreSQL (core/contabilidad/asientos_manuales.py, paquete P6), con
transacciones reales (transaction=True) y una conexión por hilo; va al final (test_zz_*) y crea todos sus datos, porque las
pruebas transaccionales vacían la base. Datos ficticios: dos empresas creadas aquí.

- dos confirmaciones a la vez del mismo borrador: con la misma clave, un asiento y la otra `repetido`; con claves
  distintas, un asiento y la otra 409 `ya_confirmado`;
- confirmar y descartar a la vez: gana una y el expediente queda coherente con el libro (confirmado con su asiento, o
  descartado sin ninguno); la otra responde cómo quedó (`ya_confirmado` o `estado`);
- dos altas a la vez con la misma clave: un expediente (la restricción única decide) y la otra `repetido`;
- dos reversos a la vez desde el diario: un reverso;
- seis confirmaciones a la vez en dos empresas: cada una numera 1…3 sin huecos (el candado es por empresa);
- seguridad por filas: el expediente de una empresa no se ve ni se confirma desde la otra, tampoco por SQL."""
import json

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection

from core.contabilidad import api, asientos_manuales, diario
from core.contabilidad.models import Asiento, Contabilizacion, EjercicioContable
from core.tenancy.context import company_context
from core.tenancy.models import Membership
from core.user.models import User
from tests import ayudas_asientos as aa
from tests import ayudas_contables as ac
from tests import helpers

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]


def _contador(empresa):
    """Un usuario con los cuatro permisos del asiento en un grupo propio (la base transaccional no trae los roles)."""
    grupo, _ = Group.objects.get_or_create(name='Contador P6 concurrencia')
    grupo.permissions.add(*Permission.objects.filter(content_type__app_label='contabilidad', codename__in=(
        'view_asiento', 'add_asiento', 'change_asiento', 'change_reverso_asiento')))
    usuario = User.objects.create(username=f'asientos.conc.{empresa.pk}', names='Contador', email=f'p6.{empresa.pk}@example.com')
    Membership.objects.create(user=usuario, company=empresa, group=grupo)
    return usuario


@pytest.fixture
def libro():
    a, b = helpers.crear_empresa('ASIENTOS A', plan=None), helpers.crear_empresa('ASIENTOS B', plan=None)
    cuentas_a, cuentas_b = ac.plan_minimo(a), ac.plan_minimo(b)
    ac.inicio_directo(a)
    ac.inicio_directo(b)
    return a, cuentas_a, _contador(a), b, cuentas_b, _contador(b)


def filas(c, importe='25.00'):
    return [(c['caja'], importe, 0), (c['capital'], 0, importe)]


def codigo(error):
    """El código de un rechazo de la API (también de un `api.Rechazo` ya armado)."""
    return error.codigo or json.loads(error.respuesta().content)['codigo']


def llamar(empresa, usuario, servicio, *argumentos):
    """Un servicio de asientos_manuales en su empresa, como lo llama la vista; un rechazo vuelve como su código."""
    try:
        with company_context(empresa):
            return servicio(ac.peticion(usuario, empresa), *argumentos)
    except api.ErrorApi as error:
        return codigo(error)


def libro_en_verde(empresa):
    with company_context(empresa):
        assert all(c['ok'] for c in diario.verificar(2026)['comprobaciones'])


@pytest.mark.parametrize('misma_clave', [True, False], ids=['misma_clave', 'claves_distintas'])
def test_dos_confirmaciones_a_la_vez(libro, misma_clave):
    a, ca, usuario, *_ = libro
    borrador = ac.asiento_manual(a, filas(ca))
    claves = ['confirmar-paralelo-1', 'confirmar-paralelo-1' if misma_clave else 'confirmar-paralelo-2']

    def confirmar(clave):
        resultado = llamar(a, usuario, asientos_manuales.confirmar, borrador.pk, {'version': 1, 'clave': clave})
        return resultado if isinstance(resultado, str) else ('repetido' if resultado[1] else 'confirmado')
    resultados, errores = ac.en_paralelo([lambda clave=clave: confirmar(clave) for clave in claves])
    assert not errores, errores
    assert sorted(resultados) == (['confirmado', 'repetido'] if misma_clave else ['confirmado', 'ya_confirmado'])
    with company_context(a):
        expediente = Contabilizacion.objects.get(pk=borrador.pk)
        assert (expediente.estado, expediente.version, Asiento.objects.count()) == ('confirmado', 2, 1)
        assert expediente.asiento_id == Asiento.objects.get().pk
    libro_en_verde(a)


def test_confirmar_y_descartar_a_la_vez(libro):
    a, ca, usuario, *_ = libro
    borrador = ac.asiento_manual(a, filas(ca))
    tareas = [lambda: llamar(a, usuario, asientos_manuales.confirmar, borrador.pk, {'version': 1, 'clave': 'confirmar-o-no'}),
              lambda: llamar(a, usuario, asientos_manuales.descartar, borrador.pk, {'version': 1, 'motivo': 'Duplicado'})]
    resultados, errores = ac.en_paralelo(tareas)
    assert not errores, errores
    rechazos = [r for r in resultados if isinstance(r, str)]
    assert len(rechazos) == 1, resultados
    with company_context(a):
        expediente = Contabilizacion.objects.get(pk=borrador.pk)
        asientos = Asiento.objects.count()
    assert (expediente.estado, asientos) in (('confirmado', 1), ('descartado', 0)), (expediente.estado, asientos)
    # La que pierde dice cómo quedó (el estado va antes que la versión, REV-P6-5): no «otra persona lo cambió».
    assert rechazos[0] == ('ya_confirmado' if expediente.estado == 'confirmado' else 'estado'), resultados
    libro_en_verde(a)


def test_dos_altas_con_la_misma_clave(libro):
    a, ca, usuario, *_ = libro
    datos = aa.borrador(ca, clave='alta-paralela-0001')

    def crear():
        resultado = llamar(a, usuario, asientos_manuales.crear, datos)
        return resultado if isinstance(resultado, str) else ('repetido' if resultado[1] else 'creado', resultado[0].pk)
    resultados, errores = ac.en_paralelo([crear, crear])
    assert not errores, errores
    assert sorted(estado for estado, _ in resultados) == ['creado', 'repetido']
    with company_context(a):
        assert list(Contabilizacion.objects.values_list('pk', flat=True)) == [resultados[0][1]] == [resultados[1][1]]


@pytest.mark.parametrize('misma_clave', [True, False], ids=['misma_clave', 'claves_distintas'])
def test_dos_reversos_a_la_vez(libro, misma_clave):
    a, ca, usuario, *_ = libro
    confirmado = ac.asiento_manual(a, filas(ca), confirmado=True)
    claves = ['reverso-paralelo-1', 'reverso-paralelo-1' if misma_clave else 'reverso-paralelo-2']

    def reversar(clave):
        resultado = llamar(a, usuario, asientos_manuales.reversar, confirmado.asiento_id,
                           {'clave': clave, 'motivo': 'Importe equivocado'})
        return resultado if isinstance(resultado, str) else ('repetido' if resultado[3] else 'reversado')
    resultados, errores = ac.en_paralelo([lambda clave=clave: reversar(clave) for clave in claves])
    assert not errores, errores
    assert sorted(resultados) == (['repetido', 'reversado'] if misma_clave else ['reversado', 'ya_reversado'])
    with company_context(a):
        assert Asiento.objects.filter(reversa_de_id=confirmado.asiento_id).count() == 1
        assert Contabilizacion.objects.get(pk=confirmado.pk).estado == 'anulado'
    libro_en_verde(a)


def test_seis_confirmaciones_en_dos_empresas(libro):
    a, ca, usuario_a, b, cb, usuario_b = libro
    borradores = [(e, u, ac.asiento_manual(e, filas(c, f'{n + 1}.00')).pk)
                  for n in range(3) for e, c, u in ((a, ca, usuario_a), (b, cb, usuario_b))]
    # La clave, de 8 a 40 caracteres sea cual sea el id (las secuencias no vuelven a empezar entre pruebas).
    tareas = [lambda e=e, u=u, pk=pk: (e.pk, llamar(e, u, asientos_manuales.confirmar, pk, {
        'version': 1, 'clave': f'seis-confirmar-{pk:06d}'})[0].asiento.numero) for e, u, pk in borradores]
    resultados, errores = ac.en_paralelo(tareas)
    assert not errores, errores
    for empresa in (a, b):
        assert sorted(numero for pk, numero in resultados if pk == empresa.pk) == [1, 2, 3]
        with company_context(empresa):
            assert EjercicioContable.objects.get(anio=2026).ultimo_numero == 3
            assert Contabilizacion.objects.filter(estado='confirmado').count() == 3
        libro_en_verde(empresa)


def test_cada_empresa_solo_ve_y_confirma_lo_suyo(libro):
    a, ca, usuario_a, b, cb, usuario_b = libro
    de_b = ac.asiento_manual(b, filas(cb))
    assert llamar(a, usuario_a, asientos_manuales.confirmar, de_b.pk, {'version': 1, 'clave': 'ajena-0001'}) == 'no_existe'
    assert llamar(a, usuario_a, asientos_manuales.descartar, de_b.pk, {'version': 1, 'motivo': 'x'}) == 'no_existe'
    with company_context(a), connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM contabilidad_contabilizacion WHERE id = %s', [de_b.pk])
        assert cursor.fetchone() == (0,)
        cursor.execute('UPDATE contabilidad_contabilizacion SET estado = %s WHERE id = %s', ['descartado', de_b.pk])
        assert cursor.rowcount == 0
    with company_context(b):
        assert Contabilizacion.objects.get(pk=de_b.pk).estado == 'borrador' and Asiento.objects.count() == 0
