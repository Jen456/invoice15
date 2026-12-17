"""Fábricas de la cartera inicial (paquete P4 del recorrido contable): cobros, pagos y descargos sobre los saldos iniciales
registrados con el servicio (core/contabilidad/cartera_inicial.py), no por ORM. Datos ficticios.

Las fábricas por ORM de la sección «recorrido» de tests/ayudas_contables.py (`ac.aplicacion`, `ac.cobro_contabilizado`)
siguen sirviendo a quien no quiera pasar por el servicio; estas son para quien prueba lo que el servicio deja (el
recorrido funcional de P13, la página de U4, los ajustes de P12)."""
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile

from core.contabilidad import cartera_inicial
from core.tenancy.context import company_context
from tests import ayudas_contables as ac

FECHA = date(2026, 1, 15)


def pdf(nombre='comprobante.pdf'):
    """Un PDF ficticio que respaldos.validar admite (trae su final)."""
    return SimpleUploadedFile(nombre, ac.PDF_RESPALDO, content_type='application/pdf')


def registrar(empresa, auxiliar, importe='500.00', contrapartida=None, *, usuario=None, fecha=FECHA, archivo=None, **campos):
    """cartera_inicial.registrar con una petición del Propietario de las ayudas (o `usuario`): por defecto, un cobro o un
    pago (el que toque a la naturaleza del documento) por transferencia con referencia, contra `contrapartida` (una
    Cuenta; sin ella, el expediente queda con excepción). `campos`: los del envío (`tipo`, `subtipo`, `medio`,
    `referencia`, `nota`, `clave`…). Devuelve `(cuerpo de la respuesta, repetido)`."""
    usuario = usuario or ac.confirmador(empresa)
    datos = {'clave': ac.clave('cartera'), 'fecha': fecha.isoformat(), 'importe': str(importe), 'medio': 'transferencia',
             'referencia': 'TRX-DEMO', **campos}
    if contrapartida is not None:
        datos['cuenta_contrapartida_id'] = contrapartida.pk
    with company_context(empresa):
        return cartera_inicial.registrar(ac.peticion(usuario, empresa), auxiliar.pk, datos, archivo)


def anular(empresa, aplicacion_id, motivo='Se registró dos veces.', *, usuario=None, **campos):
    """cartera_inicial.anular. Devuelve el cuerpo de la respuesta."""
    usuario = usuario or ac.confirmador(empresa)
    with company_context(empresa):
        return cartera_inicial.anular(ac.peticion(usuario, empresa), aplicacion_id, {'motivo': motivo, **campos})
