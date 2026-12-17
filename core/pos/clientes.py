"""Compradores por empresa.

El usuario de un comprador usaba su identificación como nombre de usuario, único en toda la plataforma:
si otra empresa ya lo había registrado (o el «CONSUMIDOR FINAL» 9999999999999 de las empresas de
demostración), la empresa no podía crearlo. Cada empresa tiene ahora su propio consumidor final y, si la
identificación ya está tomada por otra empresa, se crea un usuario aparte (no se comparten datos).
"""
import re
import uuid

from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email

from config import settings
from core.login.identificacion import cedula_valida, ruc_valido

CONSUMIDOR_FINAL = '9999999999999'
# Pasaporte e identificación del exterior: hasta 20 caracteres como en el XML del SRI (identificacionComprador),
# p. ej. el RUC panameño 155652251-2-2017 DV7.
EXTRANJERA = re.compile(r'[A-Z0-9][A-Z0-9 -]{1,18}[A-Z0-9]')
REPETIDO = 'Ya existe un cliente con esta identificación en tu empresa.'
CODIGO_REPETIDO = 'cliente_repetido'
SIN_PERMISO = 'Tu perfil no puede crear clientes.'


def validar_identificacion(tipo, numero):
    """(número normalizado, [(campo, error)]) según el tipo (tabla 6 de la ficha técnica del SRI)."""
    if tipo in ('06', '08'):
        numero = ' '.join((numero or '').split()).upper()
    else:
        numero = re.sub(r'\s', '', numero or '').upper()
    errores = []
    if tipo == '05' and not cedula_valida(numero):
        errores.append(('dni', 'La cédula no es válida: revisa los 10 dígitos.'))
    elif tipo == '04' and not ruc_valido(numero):
        errores.append(('dni', 'El RUC no es válido: revisa los 13 dígitos.'))
    elif tipo == '07' and numero != CONSUMIDOR_FINAL:
        errores.append(('dni', 'Para consumidor final la identificación es 9999999999999.'))
    elif tipo in ('06', '08') and not EXTRANJERA.fullmatch(numero):
        errores.append(('dni', 'El pasaporte o la identificación del exterior admite de 3 a 20 letras, números, guiones y espacios.'))
    if tipo and tipo != '07' and numero == CONSUMIDOR_FINAL:
        errores.append(('identification_type', 'El 9999999999999 solo se usa con «Venta a consumidor final».'))
    return numero, errores


def formas_de_identificacion(numero):
    """Las dos formas en que validar_identificacion guarda un número: sin espacios, o con uno solo entre palabras."""
    texto = (numero or '').upper()
    return {re.sub(r'\s', '', texto), ' '.join(texto.split())} - {''}


def con_identificacion(numero, excluir=None):
    """Cliente de la empresa activa con esa identificación, se escriba con o sin espacios y en cualquier caja, o None.

    Por igualdad sobre (empresa, identificación), que es el índice único: no recorre la lista de clientes.
    """
    from core.pos.models import Client
    formas = formas_de_identificacion(numero)
    return Client.objects.select_related('user').filter(dni__in=formas).exclude(pk=excluir).first() if formas else None


def aviso_repetido(cliente, fila=False):
    """Claves que se añaden a la respuesta cuando la identificación ya es de `cliente`: la pantalla ofrece usarlo.

    `fila=True` (factura y cotización, donde el usuario ya busca clientes): el mismo objeto que da `search_client`.
    Si no (pantalla de clientes): solo lo necesario para abrirlo.
    """
    if cliente is None:
        return {}
    existente = cliente.toJSON() if fila else {'id': cliente.pk, 'text': cliente.get_full_name(),
                                               'url': f'/pos/client/update/{cliente.pk}/'}
    return {'codigo': CODIGO_REPETIDO, 'existente': existente}


def error_de_unicidad(numero, error, excluir=None):
    """Respuesta de un guardado que chocó con la base (otra pestaña guardó a la vez): el cliente que ya existe, si lo hay."""
    existente = con_identificacion(numero, excluir)
    if existente is None:
        return {'error': str(error)}
    return {'error': {'dni': [REPETIDO]}, **aviso_repetido(existente)}


def validacion_remota(patron, valor, repetido=REPETIDO):
    """Validador remoto del diálogo de alta rápida (factura y cotización): {'valid'} y, si la identificación ya es de
    un cliente de la empresa, el mensaje y el cliente para usarlo."""
    from core.pos.models import Client
    valor = (valor or '').strip()
    if patron == 'dni':
        existente = con_identificacion(valor)
        if existente is not None:   # el validador del diálogo muestra el mensaje del servidor
            return {'valid': False, 'message': repetido, **aviso_repetido(existente, fila=True)}
    elif patron == 'mobile':
        return {'valid': not Client.objects.filter(mobile=valor).exists()}
    elif patron == 'email':
        return {'valid': not Client.objects.filter(user__email=valor).exists()}
    return {'valid': True}


def alta_rapida(request, repetido=REPETIDO):
    """Alta de un cliente sin salir de una operación (factura, cotización). El perfil activo necesita `add_client`.

    Devuelve lo que responde la pantalla: el cliente como lo da `search_client`, o {'error': {campo: [mensajes]}}, con
    `codigo` y `existente` cuando la identificación ya es de un cliente de la empresa.
    """
    from django.db import IntegrityError, transaction
    from core.pos import clientes_compartidos
    from core.pos.forms import ClientForm, ClientUserForm
    from core.pos.models import Client
    from core.security.session import get_group
    grupo = get_group(request)
    if grupo is None or not grupo.permissions.filter(codename='add_client').exists():
        raise PermissionDenied(SIN_PERMISO)
    form1 = ClientUserForm(request.POST, request.FILES)
    form2 = ClientForm(request.POST)
    if not (form1.is_valid() and form2.is_valid()):
        data = {'error': {**form1.errors, **form2.errors}}   # los de los dos formularios a la vez
        if form2.repetido is not None:   # ya es cliente de la empresa: la pantalla ofrece usarlo
            data['error']['dni'] = [repetido]
            data.update(aviso_repetido(form2.repetido, fila=True))
        return data
    try:
        with transaction.atomic():
            cliente = form2.save(commit=False)
            cliente.user = usuario_de_cliente(form1, form2.cleaned_data['dni'])
            cliente.save()
            clientes_compartidos.propagar(cliente)
    except IntegrityError:   # misma identificación guardada en otra pestaña: mensaje junto al campo
        return {'error': {'dni': [repetido]}, **aviso_repetido(con_identificacion(form2.cleaned_data['dni']), fila=True)}
    return Client.objects.get(pk=cliente.id).toJSON()


def separar_correos(*textos):
    """Direcciones en orden y sin repetir (sin distinguir mayúsculas), separadas por comas, punto y coma o espacios."""
    vistos, correos = set(), []
    for texto in textos:
        for correo in re.split(r'[,;\s]+', (texto or '').strip()):
            if correo and correo.casefold() not in vistos:
                vistos.add(correo.casefold())
                correos.append(correo)
    return correos


def correo_valido(correo):
    try:
        validate_email(correo)
        return True
    except ValidationError:
        return False


def unir_correos(correos, largo):
    """Las direcciones que caben enteras en `largo` caracteres, separadas por «, »."""
    texto = ''
    for correo in correos:
        candidato = f'{texto}, {correo}' if texto else correo
        if len(candidato) > largo:
            break
        texto = candidato
    return texto


def consumidor_final(company):
    """Cliente «CONSUMIDOR FINAL» de la empresa activa; se crea la primera vez que hace falta."""
    from core.pos.models import Client
    from core.user.models import User
    cliente = Client.objects.filter(dni=CONSUMIDOR_FINAL).select_related('user').first()
    if cliente is not None:
        return cliente
    usuario = User(username=f'consumidor-final-{company.uuid.hex}', names='CONSUMIDOR FINAL', email=None, is_active=False)
    usuario.set_unusable_password()
    usuario.save()
    return Client.objects.create(user=usuario, dni=CONSUMIDOR_FINAL, identification_type='07', mobile='0000000000',
                                 address='S/N', send_email_invoice=False)


def usuario_de_cliente(form_usuario, dni):
    """Usuario nuevo para un comprador: con su identificación como nombre si está libre; si no, uno distinto."""
    from core.user.models import User
    usuario = form_usuario.save(commit=False)
    usuario.username = dni if not User.objects.filter(username=dni).exists() else f'{dni}-{uuid.uuid4().hex[:8]}'
    usuario.set_password(dni)
    usuario.save()
    usuario.groups.add(Group.objects.get(pk=settings.GROUPS['client']))
    return usuario
