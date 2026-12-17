"""Reglas para gestionar usuarios desde una empresa.

Los usuarios son globales (una persona puede pertenecer a varias empresas).
Desde una empresa solo se gestiona su membresía; la identidad (nombre, correo,
usuario, contraseña) solo si el usuario pertenece únicamente a esa empresa y no
es de la plataforma: si no, el administrador de una empresa podría tomar el
control de la cuenta en otra empresa. Dentro de la empresa, a un Propietario
solo lo gestiona otro Propietario (o la plataforma), y la empresa no se queda
sin Propietario activo.
"""
from django.contrib.auth.models import Group

from core.security.session import get_group
from core.tenancy.models import ROLE_CLIENT, ROLE_OWNER, Membership


def company_members(company):
    return Membership.objects.filter(company=company).exclude(group__name=ROLE_CLIENT).select_related('user', 'group')


def can_manage_identity(user, company):
    if user.pk is None:
        return True
    return not user.is_superuser and not Membership.objects.filter(user=user).exclude(company=company).exists()


MENSAJE_PROPIETARIO = 'Solo un Propietario puede cambiar la clave, el rol o el estado de otro Propietario.'
MENSAJE_SIN_PROPIETARIO = ('La empresa debe conservar al menos un Propietario activo: asigna ese rol a otra persona antes '
                           'de cambiar o quitar a este.')


def gestiona_propietarios(request):
    """El usuario actual puede gestionar a los Propietarios de la empresa activa: si él mismo es Propietario o de la
    plataforma. Un Administrador con permiso de usuarios no: podría cambiarle la clave y tomar su cuenta, bajarle el rol,
    desactivarlo o quitarlo de la empresa."""
    if request.user.is_superuser:
        return True
    group = get_group(request)
    return group is not None and group.name == ROLE_OWNER


def manageable_members(request):
    """Miembros de la empresa activa que el usuario actual puede editar, desactivar o quitar."""
    members = company_members(request.company)
    if not gestiona_propietarios(request):
        members = members.exclude(group__name=ROLE_OWNER)
    return members


def es_propietario_protegido(request, user):
    """`user` es Propietario de la empresa activa y el usuario actual no gestiona Propietarios."""
    return not gestiona_propietarios(request) and Membership.objects.filter(
        company=request.company, user=user, group__name=ROLE_OWNER).exists()


def deja_sin_propietario(company, user, group, is_active, bloquear=False):
    """Dejar la membresía de `user` con (`group`, `is_active`) —group None: quitarla— deja la empresa sin ningún
    Propietario activo. Con `bloquear` (dentro de la transacción que guarda) bloquea antes las membresías de Propietario
    de la empresa: dos Propietarios que se bajan o se quitan a la vez no dejan la empresa sin ninguno."""
    if group is not None and group.name == ROLE_OWNER and is_active:
        return False
    propietarios = Membership.objects.filter(company=company, group__name=ROLE_OWNER, is_active=True)
    if bloquear:
        list(propietarios.select_for_update(of=('self',)).order_by('pk').values_list('pk', flat=True))
    return propietarios.filter(user=user).exists() and not propietarios.exclude(user=user).exists()


def assignable_roles(request):
    """Roles que el usuario actual puede asignar: nunca Cliente (se crean en
    Clientes) y Propietario solo si él mismo es propietario o de la plataforma."""
    roles = Group.objects.exclude(name=ROLE_CLIENT).order_by('name')
    group = get_group(request)
    if not request.user.is_superuser and (group is None or group.name != ROLE_OWNER):
        roles = roles.exclude(name=ROLE_OWNER)
    return roles
