"""Directorio de clientes compartido entre los RUC de un plan Multiempresa (piloto FPA_CLIENTES_COMPARTIDOS).

Cada RUC conserva su propia ficha: Client sigue siendo por empresa (RLS), y las ventas, las proformas y la cartera siguen
siendo de cada RUC. Lo que se comparte es el directorio:

- crear o editar un cliente en un RUC del grupo crea o actualiza la ficha con la misma identificación en los demás
  (si cambió la identificación, se busca también por la anterior);
- borrarlo lo borra en los demás RUC donde no tiene facturas ni proformas; donde las tiene, se queda;
- el consumidor final no se comparte (cada empresa tiene el suyo, core/pos/clientes.consumidor_final).

El grupo es la empresa titular del plan y sus adicionales (suscripciones.EmpresaAdicional). La lista del piloto lleva el
RUC del titular («*» = todos los grupos). Las copias tienen un usuario propio inactivo y sin clave, como los clientes que
llegan del facturero (core/pos/facturero.py): solo la ficha original puede entrar al portal del comprador.
"""
import uuid

from django.db import IntegrityError, transaction

from django.conf import settings
from core.pos.clientes import CONSUMIDOR_FINAL

CAMPOS = ('identification_type', 'mobile', 'birthdate', 'address', 'send_email_invoice', 'extra_emails')
CAMPOS_USUARIO = ('names', 'email')


def _lista():
    return {str(x).strip() for x in getattr(settings, 'FPA_CLIENTES_COMPARTIDOS', None) or [] if str(x).strip()}


def titular_de(company):
    """La empresa que paga el plan Multiempresa de `company` (ella misma si no es adicional de nadie)."""
    from core.suscripciones.models import EmpresaAdicional
    vinculo = EmpresaAdicional.objects.select_related('titular').filter(company=company).first()
    return vinculo.titular if vinculo is not None else company


def habilitado(titular):
    """El grupo de `titular` comparte clientes: la lista es «*» o trae su RUC (un RUC repetido en otra empresa no habilita)."""
    if titular is None:
        return False
    lista = _lista()
    if '*' in lista:
        return True
    if not titular.ruc or titular.ruc not in lista:
        return False
    from core.pos.models import Company
    return not Company.objects.filter(ruc=titular.ruc).exclude(pk=titular.pk).exists()


def grupo_de(company):
    """Todas las empresas del grupo de `company` (incluida ella), por id; [] si su grupo no comparte clientes o no tiene
    otros RUC."""
    from core.pos.models import Company
    if company is None:
        return []
    titular = titular_de(company)
    if not habilitado(titular):
        return []
    ids = {titular.pk, *titular.empresas_adicionales.values_list('company_id', flat=True)}
    if len(ids) < 2:
        return []
    return list(Company.objects.filter(pk__in=ids).order_by('pk'))


def otras_empresas(company):
    return [e for e in grupo_de(company) if e.pk != company.pk]


def ficha(cliente):
    """Datos que se copian a los demás RUC."""
    datos = {campo: getattr(cliente, campo) for campo in CAMPOS}
    datos.update({campo: getattr(cliente.user, campo) for campo in CAMPOS_USUARIO})
    datos['dni'] = cliente.dni
    return datos


def _nuevo_usuario(datos):
    from core.user.models import User
    dni = datos['dni']
    username = dni if not User.objects.filter(username=dni).exists() else f'{dni}-{uuid.uuid4().hex[:8]}'
    usuario = User(username=username, names=datos['names'], email=datos['email'] or None, is_active=False)
    usuario.set_unusable_password()
    usuario.save()
    return usuario


def diferencias(cliente, datos):
    """Campos de `cliente` que no coinciden con `datos` ({campo: (actual, nuevo)})."""
    cambios = {}
    for campo in CAMPOS:
        if getattr(cliente, campo) != datos[campo]:
            cambios[campo] = (getattr(cliente, campo), datos[campo])
    for campo in CAMPOS_USUARIO:
        actual, nuevo = getattr(cliente.user, campo), datos[campo]
        if (actual or '') != (nuevo or ''):
            cambios[campo] = (actual, nuevo)
    if cliente.dni != datos['dni']:
        cambios['dni'] = (cliente.dni, datos['dni'])
    return cambios


def aplicar(datos, dni_anterior=None):
    """Crea o actualiza, en la empresa activa, la ficha con la identificación de `datos`. Devuelve 'creado', 'actualizado'
    o 'igual'. Debe llamarse dentro de company_context de la empresa destino."""
    from core.pos.models import Client
    dni = datos['dni']
    destino = Client.objects.select_related('user').filter(dni=dni).first()
    if destino is None and dni_anterior and dni_anterior != dni:
        destino = Client.objects.select_related('user').filter(dni=dni_anterior).first()
    if destino is None:
        try:
            with transaction.atomic():
                usuario = _nuevo_usuario(datos)
                Client.objects.create(user=usuario, dni=dni, **{campo: datos[campo] for campo in CAMPOS})
            return 'creado'
        except IntegrityError:   # la creó otra petición a la vez: se actualiza la que quedó
            destino = Client.objects.select_related('user').get(dni=dni)
    cambios = diferencias(destino, datos)
    if not cambios:
        return 'igual'
    for campo in CAMPOS:
        setattr(destino, campo, datos[campo])
    destino.dni = dni
    destino.save()
    usuario = destino.user
    usuario.names, usuario.email = datos['names'], datos['email'] or None
    usuario.save(update_fields=['names', 'email'])
    return 'actualizado'


def propagar(cliente, dni_anterior=None):
    """Copia `cliente` (ya guardado, en la empresa activa) a los demás RUC de su grupo. Devuelve {empresa_id: resultado}.
    Va en la misma transacción que el guardado: si una copia falla, no se guarda nada."""
    from core.tenancy.context import company_context
    if cliente.dni == CONSUMIDOR_FINAL or dni_anterior == CONSUMIDOR_FINAL:
        return {}
    datos = ficha(cliente)
    resultado = {}
    for empresa in otras_empresas(cliente.company):
        with company_context(empresa):
            resultado[empresa.pk] = aplicar(datos, dni_anterior)
    return resultado


def en_uso(cliente):
    """El cliente tiene facturas (cualquier venta) o proformas en su empresa: no se borra."""
    from core.pos.models import Sale
    from core.proformas.models import Proforma
    return Sale.objects.filter(client=cliente).exists() or Proforma.objects.filter(cliente=cliente).exists()


def propagar_borrado(company, dni):
    """Tras borrar el cliente `dni` en `company`: lo borra en los demás RUC del grupo donde no está en uso.
    Devuelve {empresa_id: 'borrado' | 'en_uso' | 'no_existe'}."""
    from core.pos.models import Client
    from core.tenancy.context import company_context
    if dni == CONSUMIDOR_FINAL:
        return {}
    resultado = {}
    for empresa in otras_empresas(company):
        with company_context(empresa):
            cliente = Client.objects.select_related('user').filter(dni=dni).first()
            if cliente is None:
                resultado[empresa.pk] = 'no_existe'
            elif en_uso(cliente):
                resultado[empresa.pk] = 'en_uso'
            else:
                cliente.delete()
                resultado[empresa.pk] = 'borrado'
    return resultado


def unificar(company, aplicar_cambios=False):
    """Unifica el directorio del grupo de `company`: por cada identificación (sin el consumidor final) gana la ficha más
    reciente (la de id mayor) y se copia a todos los RUC del grupo. Sin `aplicar_cambios` solo informa.

    Devuelve una lista de filas {dni, nombre, empresa_id, ruc, accion ('crear'|'actualizar'|'igual'), cambios}."""
    from core.pos.models import Client
    from core.tenancy.context import company_context, platform_scope
    grupo = grupo_de(company)
    if not grupo:
        return []
    with platform_scope():
        ganadoras = {}
        for cliente in (Client.all_companies.select_related('user', 'company')
                        .filter(company__in=grupo).exclude(dni=CONSUMIDOR_FINAL).order_by('pk')):
            ganadoras[cliente.dni] = cliente   # en orden de id: queda la última creada
        fichas = {dni: ficha(c) for dni, c in ganadoras.items()}
        origen = {dni: c.company_id for dni, c in ganadoras.items()}
    filas = []
    with transaction.atomic():
        for empresa in grupo:
            with company_context(empresa):
                actuales = {c.dni: c for c in Client.objects.select_related('user').exclude(dni=CONSUMIDOR_FINAL)}
                for dni in sorted(fichas, key=lambda d: (fichas[d]['names'] or '', d)):
                    datos = fichas[dni]
                    actual = actuales.get(dni)
                    cambios = {} if actual is None else diferencias(actual, datos)
                    accion = 'crear' if actual is None else ('actualizar' if cambios else 'igual')
                    filas.append({'dni': dni, 'nombre': datos['names'], 'empresa_id': empresa.pk, 'ruc': empresa.ruc,
                                  'origen_id': origen[dni], 'accion': accion, 'cambios': cambios})
                    if aplicar_cambios and accion != 'igual':
                        aplicar(datos)
    return filas


def copiar_directorio(empresa):
    """Empresa recién sumada a un grupo que comparte clientes: recibe el directorio del grupo."""
    if grupo_de(empresa):
        unificar(empresa, aplicar_cambios=True)
