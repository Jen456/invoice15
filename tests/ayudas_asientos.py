"""Ayudas de las pruebas de los asientos manuales, su bandeja y el reverso desde el diario (paquete P6 del recorrido
contable). Datos ficticios: el plan mínimo de tests/ayudas_contables.py, empresas y usuarios que crea cada prueba.

Van aquí y no en tests/ayudas_contables.py (puntos-de-extension.md §9: cada paquete en su archivo de ayudas)."""
import json
from datetime import date

from core.tenancy.context import company_context
from core.tenancy.models import ROLE_OWNER
from tests import ayudas_contables as ac
from tests import helpers

API = '/contabilidad/api/'
ASIENTOS = f'{API}asientos/'
MANUALES = f'{ASIENTOS}manuales/'
DIARIO = f'{API}diario/'
CORTE = date(2025, 12, 31)
ENERO = date(2026, 1, 15)
REFERENCIA = 'Acta de junta 01/2026'


def entrar(client, empresa, rol=ROLE_OWNER, nombre=None):
    """Un usuario nuevo con ese rol en la empresa, con la sesión iniciada en ella."""
    usuario = helpers.crear_usuario(nombre or f'asientos.{empresa.pk}.{str(rol).lower()}', empresa, rol)
    helpers.iniciar_sesion(client, usuario, empresa=empresa)
    return usuario


def enviar(client, url, empresa, datos=None, metodo='post'):
    """Envío JSON con la empresa en la consulta y en el cuerpo (lo que hace window.FpContable)."""
    return getattr(client, metodo)(f'{url}?empresa={empresa.pk}', json.dumps({'empresa': empresa.pk, **(datos or {})}),
                                   content_type='application/json')


def leer(client, url, empresa, consulta=''):
    return client.get(f'{url}?empresa={empresa.pk}{"&" + consulta if consulta else ""}')


def lineas(*filas):
    """`[(cuenta, debe, haber[, {concepto, tercero, concepto_tributario…}])]` → las líneas del envío (importes como texto;
    el lado vacío, `null`)."""
    salida = []
    for cuenta, debe, haber, *extra in filas:
        salida.append({'cuenta_id': cuenta.pk, 'debe': debe, 'haber': haber, **(extra[0] if extra else {})})
    return salida


def borrador(cuentas, **cambios):
    """El cuerpo de un asiento manual de 100 (caja al debe, capital al haber) con su referencia."""
    datos = {'clave': ac.clave('manual'), 'tipo': 'manual', 'fecha': ENERO.isoformat(), 'concepto': 'Aporte de capital',
             'motivo': 'Aporte del socio según acta de enero', 'referencia': REFERENCIA,
             'lineas': lineas((cuentas['caja'], '100.00', None), (cuentas['capital'], None, '100.00'))}
    datos.update(cambios)
    return datos


def alta(client, empresa, cuentas, **cambios):
    return enviar(client, MANUALES, empresa, borrador(cuentas, **cambios))


def confirmar(client, empresa, expediente, clave=None, version=None):
    """POST asientos/<id>/confirmar/ del expediente (`{"id", "version"}` de una respuesta, o el modelo)."""
    pk = expediente['id'] if isinstance(expediente, dict) else expediente.pk
    version = version if version is not None else (expediente['version'] if isinstance(expediente, dict) else expediente.version)
    return enviar(client, f'{ASIENTOS}{pk}/confirmar/', empresa, {'version': version, 'clave': clave or ac.clave('confirmar')})


def reversar(client, empresa, asiento_id, **datos):
    datos.setdefault('clave', ac.clave('reverso'))
    datos.setdefault('motivo', 'Se registró con un importe equivocado')
    return enviar(client, f'{DIARIO}{asiento_id}/reversar/', empresa, datos)


def registrado(client, empresa, cuentas, **cambios):
    """Un asiento manual dado de alta y confirmado por la API. Devuelve el expediente confirmado (JSON)."""
    r = alta(client, empresa, cuentas, **cambios)
    assert r.status_code == 201, r.content
    r = confirmar(client, empresa, r.json()['asiento'])
    assert r.status_code == 200, r.content
    return r.json()['asiento']


def en(empresa, funcion):
    with company_context(empresa):
        return funcion()
