"""Las pruebas no salen de la máquina (tests/conftest.py): ni al SRI ni a ningún otro servicio real.

El 17/12/2026 una prueba deshizo sus simulaciones con monkeypatch.undo() y, con ellas, el SRI simulado del fixture «sri»:
la emisión siguiente usó el cliente real. Desde entonces el cierre está en socket y no depende de ningún fixture."""
import socket
from types import SimpleNamespace

import pytest

from core.pos import emision
from tests.test_emision_sri import sri  # noqa: F401

FUERA = ('192.0.2.1', 443)   # TEST-NET-1 (RFC 5737): no existe en Internet


@pytest.mark.parametrize('metodo', ['connect', 'connect_ex'])
def test_una_conexion_fuera_de_la_maquina_falla(sin_red_externa, metodo):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        with pytest.raises(pytest.fail.Exception, match='intentó salir a la red'):
            getattr(s, metodo)(FUERA)
    assert sin_red_externa == [FUERA]
    sin_red_externa.clear()


def test_no_se_resuelven_nombres_de_fuera(sin_red_externa):
    with pytest.raises(pytest.fail.Exception, match='intentó salir a la red'):
        socket.getaddrinfo('cel.sri.gob.ec', 443)
    with pytest.raises(pytest.fail.Exception):
        socket.create_connection(('pay.payphonetodoesposible.com', 443), timeout=1)
    assert sin_red_externa == ['cel.sri.gob.ec', 'pay.payphonetodoesposible.com']
    sin_red_externa.clear()


def test_lo_local_sigue_funcionando(sin_red_externa):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as servidor:
        servidor.bind(('127.0.0.1', 0))
        servidor.listen(1)
        puerto = servidor.getsockname()[1]
        with socket.create_connection(('localhost', puerto), timeout=5), socket.create_connection(('127.0.0.1', puerto), timeout=5):
            pass
    assert socket.getaddrinfo(FUERA[0], 443) and sin_red_externa == []


def test_el_envio_al_sri_sin_simular_no_sale_y_falla_a_la_vista(sin_red_externa, sri, monkeypatch):  # noqa: F811
    """Lo que pasó el 17/12: sin el SRI simulado, la recepción y la autorización usan el cliente real. No llegan a
    conectarse y el fallo no se queda en el «sin respuesta» con que la emisión trata los cortes de red."""
    monkeypatch.undo()
    comprobante = SimpleNamespace(environment_type=2, xml_signed='<factura/>', access_code='0' * 49)
    with pytest.raises(pytest.fail.Exception, match='intentó salir a la red'):
        emision._recepcion(comprobante)
    with pytest.raises(pytest.fail.Exception, match='intentó salir a la red'):
        emision._autorizacion(comprobante)
    assert sri.recepciones == [] and set(sin_red_externa) == {'cel.sri.gob.ec'}
    sin_red_externa.clear()
