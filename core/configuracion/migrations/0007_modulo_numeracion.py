"""Módulo «Numeración» (menú Configuración, después de «Locales y puntos de emisión») para instalaciones existentes.

Las instalaciones nuevas lo reciben de start_installation (organizar_menu). Mismo patrón que configuracion 0003 y 0005: los
permisos de la app se crean aquí mismo, organizar_menu crea el módulo desde MODULOS_NUEVOS y ESTRUCTURA
(core/security/menu.py) y sync_roles lo reparte: Propietario y Administrador lo tienen; Consulta, Contador y Vendedor no
(core/tenancy/roles.py). Aunque el rol lo tenga, el menú lo oculta y sus URL no abren fuera del piloto
(FPA_NUMERACION_PILOTO). No tiene modelo propio: usa view_puntoautorizado, que esos roles ya tienen por «Locales y puntos».
La vuelta quita el módulo y devuelve el orden anterior del menú (reglas 5, numeraciones registradas 6); las filas de
Permission y los permisos de los grupos se dejan (son los de «Locales y puntos»).
"""
from django.db import migrations

URL = '/configuracion/numeracion/'


def forwards(apps, schema_editor):
    from django.contrib.auth.management import create_permissions

    from core.security.menu import organizar_menu
    from core.tenancy.roles import sync_roles
    config = apps.get_app_config('configuracion')
    anterior = getattr(config, 'models_module', None)
    config.models_module = True
    try:
        create_permissions(config, apps=apps, verbosity=0)
    finally:
        config.models_module = anterior
    Module = apps.get_model('security', 'Module')
    if not Module.objects.exists():
        return   # base sin instalar: lo hará start_installation
    organizar_menu(apps.get_model('security', 'ModuleType'), Module, apps.get_model('auth', 'Permission'), apps=apps)
    sync_roles(apps.get_model('auth', 'Group'), Module, apps.get_model('security', 'GroupModule'))


def backwards(apps, schema_editor):
    Module = apps.get_model('security', 'Module')
    Module.objects.filter(url=URL).delete()   # sus GroupModule caen en cascada
    for url, orden in (('/importacion/reglas/', 5), ('/pos/receipt/', 6)):
        Module.objects.filter(url=url).update(orden=orden)


class Migration(migrations.Migration):

    dependencies = [
        ('configuracion', '0006_personalizacion_factura'),
        ('security', '0003_orden_menu'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
