"""Concurrencia real en PostgreSQL de la clave del envío (core/pos/clave_envio.py): dos envíos simultáneos de la misma
pantalla de factura, de nota de crédito o de nota de débito, cada uno con su conexión. Los dos pasan la búsqueda inicial (esta transacción
retiene la secuencia hasta que ambos esperan: el primero la secuencia, el segundo el bloqueo consultivo de la clave); el
segundo encuentra después el documento guardado, se deshace sin reservar número y responde como repetido: un documento,
un envío al SRI y el siguiente número sin hueco. El choque con la restricción única queda de red (test_cc_clave_envio.py).

Usa transacciones reales (transaction=True), que al terminar vacían la base: por eso se llama test_zz_* y crea sus datos."""
import json
import threading
import time

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection, connections, transaction
from django.test import Client as ClienteWeb

from core.comprobantes.models import NotaDebito
from core.configuracion import servicios as cfg
from core.pos.models import CreditNote, Receipt, Sale, SaleDetail
from core.tenancy.context import company_context
from core.tenancy.models import ROLE_CLIENT, ROLE_OWNER
from tests import ayuda_compras as ayuda, helpers
from tests.test_cc_recorridos import acreditar, en, vender_lineas
from tests.test_emision_sri import comprador, empresa, p12, sri  # noqa: F401
from tests.test_notas_debito import formulario as formulario_nota
from tests.test_zz_ventas_cxc_concurrencia_pg import esperando_bloqueo

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Bloqueos reales solo en PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]
CLAVE = 'carrera-0f1e2d3c4b5a69788796a5b4'


@pytest.fixture(autouse=True)
def planes_y_rol(transactional_db):
    """Una prueba transaccional anterior pudo vaciar el plan «ilimitado» de la empresa emisora y los roles de propietario y
    de cliente (los crean migraciones de datos); los permisos los recrea Django tras vaciar la base."""
    helpers.restaurar_planes()
    Group.objects.get_or_create(name=ROLE_CLIENT)
    grupo, _ = Group.objects.get_or_create(name=ROLE_OWNER)
    grupo.permissions.add(*Permission.objects.all())


def navegador(empresa, usuario):  # noqa: F811
    web = ClienteWeb()
    helpers.iniciar_sesion(web, usuario, empresa=empresa)
    return web


@pytest.mark.parametrize('documento', ['factura', 'nota_de_credito', 'nota_de_debito'])
def test_dos_envios_a_la_vez_con_la_misma_clave(empresa, comprador, sri, documento):  # noqa: F811
    dueno = helpers.crear_usuario('dueno.carrera.clave', empresa, ROLE_OWNER)
    producto = ayuda.crear_producto(empresa, 'CARRERA-1', stock=10)
    sri.respuestas_autorizacion = ['AUTORIZADO'] * 4
    tipo, modelo = {'factura': ('01', Sale), 'nota_de_credito': ('04', CreditNote), 'nota_de_debito': ('05', NotaDebito)}[documento]
    if documento == 'factura':
        def enviar(web, clave=CLAVE):
            return vender_lineas(web, comprador, [(producto, 3)], clave_envio=clave)
    else:
        vender_lineas(navegador(empresa, dueno), comprador, [(producto, 3)])
        venta = en(empresa, lambda: Sale.objects.get())
        detalle = en(empresa, lambda: SaleDetail.objects.get(sale=venta).pk)

        def enviar(web, clave=CLAVE):
            return acreditar(web, venta, {detalle: 1}, clave_envio=clave)
    if documento == 'nota_de_debito':   # formulario clásico: el repetido vuelve al listado con su aviso
        en(empresa, lambda: cfg.configurar_otro_documento(empresa, '05', 'otro_sistema', '001-002-000000003', True))

        def enviar(web, clave=CLAVE):  # noqa: F811
            html = web.post(f'/comprobantes/notas-debito/nueva/{venta.pk}/', {**formulario_nota(), 'action': 'emitir',
                                                                              'clave_envio': clave}, follow=True).content.decode()
            repetido = 'ya quedó guardada' in html
            return {'repetido': repetido, 'id': en(empresa, lambda: NotaDebito.objects.get(clave_envio=clave).pk) if repetido else None}
    webs = [navegador(empresa, dueno) for _ in range(2)]
    recepciones = len(sri.recepciones)
    resultados, errores = [None, None], []

    def correr(i):
        try:
            resultados[i] = enviar(webs[i])
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            errores.append(repr(e))
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=correr, args=(i,)) for i in range(2)]
    with company_context(empresa), transaction.atomic():
        receipt = Receipt.objects.select_for_update(of=('self',)).get(voucher_type=tipo, environment_type=2,
                                                                     issuing_point_code='002')
        for h in hilos:
            h.start()
        limite = time.monotonic() + 20
        while esperando_bloqueo() < 2 and time.monotonic() < limite:
            time.sleep(0.05)
        assert esperando_bloqueo() == 2, 'los dos envíos no llegaron a esperar el bloqueo'
    for h in hilos:
        h.join(60)
    assert not errores and not any(h.is_alive() for h in hilos), errores
    guardado = en(empresa, lambda: modelo.objects.get(clave_envio=CLAVE))
    assert sorted(bool(r.get('repetido')) for r in resultados) == [False, True], json.dumps(resultados)
    assert [r['id'] for r in resultados if r.get('repetido')] == [guardado.pk]
    assert en(empresa, lambda: modelo.objects.filter(receipt=receipt).count()) == 1
    assert len(sri.recepciones) == recepciones + 1
    # el número del envío deshecho no se consumió: el siguiente documento es el consecutivo
    enviar(webs[0], 'carrera-siguiente-0001')
    numeros = en(empresa, lambda: sorted(int(n) for n in modelo.objects.filter(receipt=receipt).values_list('voucher_number', flat=True)))
    assert numeros == [int(guardado.voucher_number), int(guardado.voucher_number) + 1]
