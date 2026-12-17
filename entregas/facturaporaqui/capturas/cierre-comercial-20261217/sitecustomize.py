"""Vista previa local (cierre comercial): bloquea toda conexión de red que no sea local (SRI, correo, PayPhone) y sustituye el cliente del SRI
(core.pos.emision._cliente) por un simulador que recibe y autoriza lo que se emite. Solo datos ficticios. Lo carga Python
al arrancar (PYTHONPATH=<vista previa>/sitio); nunca se instala en un despliegue."""
import importlib.abc
import os
import importlib.machinery
import socket
import sys

_conectar = socket.socket.connect


def _solo_local(self, direccion):
    host = direccion[0] if isinstance(direccion, tuple) else direccion
    if isinstance(host, str) and host not in ('127.0.0.1', 'localhost', '::1') and not host.startswith('/'):
        raise OSError(f'vista previa: conexión externa bloqueada ({host})')
    return _conectar(self, direccion)


socket.socket.connect = _solo_local


_DIR = os.environ.get('FPA_SRI_SIMULADO', '')


def _leer(nombre):
    ruta = os.path.join(_DIR, nombre) if _DIR else ''
    return open(ruta, encoding='utf-8').read().strip() if ruta and os.path.exists(ruta) else ''


class _SRISimulado:
    """Recepción y autorización del SRI simuladas: lo emitido queda AUTORIZADO, salvo lo emitido a la identificación de
    <FPA_SRI_SIMULADO>/devolver.txt, que vuelve DEVUELTO con un mensaje ficticio. Una clave desconocida solo tiene
    autorización si <FPA_SRI_SIMULADO>/<clave>.xml existe (comprobantes recibidos ficticios para la importación)."""

    def __init__(self):
        self.recibidos = {}

    def __call__(self, url, timeout):
        from types import SimpleNamespace
        return SimpleNamespace(service=self)

    def validarComprobante(self, xml_b64):
        import base64
        import re
        from types import SimpleNamespace
        xml = base64.b64decode(xml_b64).decode()
        clave = (re.search(r'<claveAcceso>(\d+)</claveAcceso>', xml) or [None, ''])[1]
        devolver = _leer('devolver.txt')
        if devolver and f'<identificacionComprador>{devolver}</identificacionComprador>' in xml:
            mensaje = SimpleNamespace(identificador='35', mensaje='ARCHIVO NO CUMPLE ESTRUCTURA XML',
                                      informacionAdicional='Devolución simulada en la vista previa', tipo='ERROR')
            return SimpleNamespace(estado='DEVUELTA', comprobantes=SimpleNamespace(comprobante=[SimpleNamespace(
                claveAcceso=clave, mensajes=SimpleNamespace(mensaje=[mensaje]))]))
        self.recibidos[clave] = xml
        return SimpleNamespace(estado='RECIBIDA', comprobantes=None)

    def autorizacionComprobante(self, clave):
        from types import SimpleNamespace
        from django.utils import timezone
        xml, ambiente = self.recibidos.get(clave), 'PRUEBAS'
        if xml is None and _leer(f'{clave}.xml'):
            xml, ambiente = _leer(f'{clave}.xml'), 'PRODUCCIÓN'
        if xml is None:
            return SimpleNamespace(claveAccesoConsultada=clave, numeroComprobantes='0', autorizaciones=None)
        return SimpleNamespace(autorizaciones=SimpleNamespace(autorizacion=[SimpleNamespace(
            estado='AUTORIZADO', numeroAutorizacion=clave, fechaAutorizacion=timezone.now(), ambiente=ambiente,
            comprobante=xml, mensajes=None)]))


class _Gancho(importlib.abc.MetaPathFinder):
    def find_spec(self, nombre, ruta, destino=None):
        if nombre != 'core.pos.emision':
            return None
        sys.meta_path.remove(self)
        spec = importlib.machinery.PathFinder.find_spec(nombre, ruta)
        ejecutar = spec.loader.exec_module

        def exec_module(modulo):
            ejecutar(modulo)
            modulo._cliente = _SRISimulado()
            modulo.ESPERAS_AL_EMITIR = (0, 0, 0)
            modulo.ESPERAS_AL_CONSULTAR = (0,)
        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, _Gancho())
