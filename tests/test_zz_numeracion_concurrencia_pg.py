"""«Numeración» y «Traer establecimientos del SRI» con dos envíos a la vez en PostgreSQL: el mismo lote (secuencias nuevas)
y la misma creación de establecimientos enviados dos veces en paralelo (doble clic, dos pestañas). Se ordenan por el bloqueo
de la fila de configuración de la empresa: uno guarda y el otro ve lo guardado (sin cambios / ya existían); ninguno da 500
por la restricción única ni duplica auditoría. SRI simulado.

Transacciones reales (transaction=True) y una conexión por hilo. Se ejecuta al final (test_zz_*) y crea todos sus datos,
porque las pruebas transaccionales vacían la base al terminar.
"""
import threading
from types import SimpleNamespace

import pytest
from django.db import connection, connections

from core.configuracion import catastro_sri as catastro
from core.configuracion import numeracion as nm
from core.pos.models import BillingSetup, Company, EmissionPoint, Establishment, Receipt
from core.tenancy.context import company_context
from core.tenancy.models import AuditLog
from core.user.models import User

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]


def preparar():
    from django.utils import timezone
    empresa = Company.objects.create(ruc='0990000904001', business_name='LOTE DOBLE S.A.', tradename='LOTE DOBLE',
                                     main_address='x', establishment_address='Av. 1', establishment_code='001',
                                     issuing_point_code='001', special_taxpayer='000', mobile='0990000000', phone='042000000',
                                     email='e@example.com', website='https://example.com', electronic_signature_key='',
                                     email_host_user='', email_host_password='', environment_type=1)
    usuario = User.objects.create(username='dueno.lote', names='Dueño', email='dueno.lote@example.com')
    with company_context(empresa):
        est = Establishment.objects.create(code='001', address='Av. 1')
        punto = EmissionPoint.objects.create(establishment=est, code='001', is_default=True)
        BillingSetup.objects.create(completed_steps=[1, 2, 3, 4, 5], current_step=5, completed_at=timezone.now())
    return empresa, usuario, punto


def en_paralelo(funcion, veces=2):
    barrera, errores, resultados, cerrojo = threading.Barrier(veces), [], [], threading.Lock()

    def correr():
        try:
            barrera.wait()
            r = funcion()
            with cerrojo:
                resultados.append(r)
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            errores.append(repr(e))
        finally:
            connections.close_all()
    hilos = [threading.Thread(target=correr) for _ in range(veces)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)
    return resultados, errores


def test_el_mismo_lote_dos_veces_a_la_vez():
    empresa, usuario, punto = preparar()
    datos = {f'c-{punto.pk}-07': '10', f'c-{punto.pk}-03': '1', f'c-{punto.pk}-06': '41'}

    def enviar():
        peticion = SimpleNamespace(user=usuario, company=empresa, META={'REMOTE_ADDR': '127.0.0.1'})
        with company_context(empresa):
            try:
                return len(nm.aplicar(peticion, 1, datos)['acciones'])
            except nm.LoteSimultaneo:
                return 'simultaneo'
    resultados, errores = en_paralelo(enviar)
    assert not errores, errores
    assert sorted(resultados, key=str) == [0, 3], resultados   # uno guarda las 3; el otro ya ve lo guardado
    with company_context(empresa):
        assert {r.voucher_type: (r.sequence, r.origin) for r in Receipt.objects.all()} == {
            '07': (9, 'otro_sistema'), '03': (0, 'nuevo'), '06': (40, 'otro_sistema')}
    assert AuditLog.objects.filter(company=empresa, action='billing_sequence_change').count() == 3


def test_crear_desde_el_sri_dos_veces_a_la_vez(monkeypatch):
    empresa, usuario, _ = preparar()

    class Respuesta:
        status_code, content = 200, b'x'

        def json(self):
            return [{'numeroEstablecimiento': '002', 'nombreFantasiaComercial': 'NORTE', 'direccionCompleta': 'Av. Norte 2',
                     'estado': 'ABIERTO', 'matriz': 'NO'}]
    monkeypatch.setattr(catastro, '_pedir', lambda ruc: Respuesta())

    def crear():
        peticion = SimpleNamespace(user=usuario, company=empresa, META={'REMOTE_ADDR': '127.0.0.1'})
        with company_context(empresa):
            try:
                return catastro.crear_desde_sri(peticion, ['002'])
            except catastro.ErrorSRI as e:
                return e.codigo
    resultados, errores = en_paralelo(crear)
    assert not errores, errores
    assert sorted(resultados, key=str) == [(['002'], []), ([], ['002'])], resultados
    with company_context(empresa):
        assert Establishment.objects.filter(code='002').count() == 1
        assert EmissionPoint.objects.filter(establishment__code='002').count() == 1
        assert Establishment.objects.get(code='002').tradename == ''
