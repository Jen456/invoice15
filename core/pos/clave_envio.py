"""Clave del envío (idempotencia) de las pantallas de emisión: factura, nota de crédito, gasto, nota de débito y guía.

La pantalla genera una clave al abrirse (campo oculto `clave_envio`); un doble clic o un reintento tras perder la respuesta
envía la misma. Con ella, la vista busca primero el documento de la empresa activa que ya la tiene y, si existe, responde
sin crear nada (ni número, ni stock, ni cuenta por cobrar, ni XML, ni envío al SRI). Dos envíos a la vez: en PostgreSQL
el segundo espera al primero en un bloqueo consultivo por (tabla, empresa, clave), tomado al empezar la transacción y antes
de cualquier otro bloqueo, y luego lo encuentra (sin él, las dos inserciones de la misma clave se esperaban entre sí y
PostgreSQL abortaba una por interbloqueo). Si aun así choca con la restricción única (empresa, clave_envio), su
transacción se deshace entera (número reservado incluido) y se responde igual. Sin clave (clientes anteriores) todo sigue
como antes. Mismo criterio que PaymentsDebtsPay.clave."""
from django.db import IntegrityError, connection

LARGO = 40
BLOQUEO_CLAVE = 0x434C5645   # 'CLVE': clase del bloqueo consultivo de PostgreSQL de un envío con clave
# Altas con clave que el middleware del plan bloquea como emisión (core/suscripciones/reglas.py, RUTAS_DE_EMISION):
# (prefijo de la ruta, modelo, acción del POST que crea el documento). Las de comprobantes llevan el id de la factura.
ALTAS_CON_CLAVE = (
    ('/pos/sale/admin/add/', 'pos.Sale', 'add'),
    ('/pos/credit/note/admin/add/', 'pos.CreditNote', 'add'),
    ('/comprobantes/notas-debito/nueva/', 'comprobantes.NotaDebito', 'emitir'),
    ('/comprobantes/guias/nueva/', 'comprobantes.GuiaRemision', 'emitir'),
)


class Repetido(Exception):
    """Otro envío con la misma clave ya guardó `documento`: la transacción en curso se deshace sin haber hecho nada."""

    def __init__(self, documento):
        super().__init__('Envío repetido')
        self.documento = documento


def leer(request):
    """Clave enviada por la pantalla o None (sin clave = sin idempotencia, como antes)."""
    return (request.POST.get('clave_envio') or '').strip()[:LARGO] or None


def existente(modelo, clave):
    """Documento de la empresa activa (manager con empresa) que ya tiene esa clave, o None."""
    return modelo.objects.filter(clave_envio=clave).first() if clave else None


def reintento_guardado(request):
    """True si es el alta (factura, nota de crédito: action=add; nota de débito, guía: action=emitir) con la clave de un
    documento que la empresa activa ya guardó. El middleware del plan la deja pasar: si ese mismo documento agotó el cupo (o
    el plan venció entretanto), la vista responde con él sin crear nada, en vez de un «cupo agotado» que haría creer que no
    se emitió."""
    if request.method != 'POST':
        return False
    for prefijo, modelo, accion in ALTAS_CON_CLAVE:
        if request.path.startswith(prefijo) and request.POST.get('action') == accion:
            from django.apps import apps
            return existente(apps.get_model(modelo), leer(request)) is not None
    return False


def esperar_turno(modelo, clave):
    """Dentro de transaction.atomic(), lo primero: en PostgreSQL espera a otro envío en curso con la misma clave (el
    bloqueo se suelta al terminar su transacción) y lanza Repetido si ese envío dejó el documento guardado. En SQLite (un
    escritor a la vez) solo vuelve a buscar. Sin clave no hace nada."""
    if not clave:
        return
    if connection.vendor == 'postgresql':
        from core.tenancy.context import current_company_id
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s, hashtext(%s))',
                           [BLOQUEO_CLAVE, f'{modelo._meta.db_table}:{current_company_id()}:{clave}'])
    previo = existente(modelo, clave)
    if previo is not None:
        raise Repetido(previo)


def es_choque(error, restriccion):
    """True si el IntegrityError viene de la restricción única `restriccion` y no de otra."""
    if not isinstance(error, IntegrityError):
        return False
    diag = getattr(error.__cause__, 'diag', None)
    if diag is not None:   # PostgreSQL nombra la restricción
        return diag.constraint_name == restriccion
    texto = str(error)     # SQLite nombra las columnas del índice único
    return restriccion in texto or texto.endswith('.clave_envio')


def mensaje(documento, nombre):
    """Aviso de un envío repetido: el documento ya guardado y dónde ver su estado."""
    return f'Esta {nombre} ya quedó guardada con el número {documento.voucher_number_full}. Revisa su estado en el listado.'


def respuesta(documento, nombre, print_url=None):
    """Respuesta de un envío repetido con las claves que la pantalla ya entiende (print_url, en_proceso, mensaje)."""
    from core.pos import emision
    data = {'repetido': True, 'id': documento.pk, 'mensaje': mensaje(documento, nombre)}
    if print_url:
        data['print_url'] = print_url
    elif documento.status in emision.AUTORIZADOS and documento.get_pdf_authorized():
        data['print_url'] = documento.get_pdf_authorized()
    if documento.status == emision.EN_PROCESO:
        data['en_proceso'] = True
    return data
