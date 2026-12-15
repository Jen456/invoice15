"""«Cotizaciones» pasa a ser la primera opción de «Comprobantes emitidos», para instalaciones existentes.

Hasta aquí el menú tenía un grupo propio «Cotizaciones» con una sola opción, «Proformas», y el grupo de los comprobantes
se llamaba «Comprobantes Electrónicos». Solo cambian nombres visibles, grupo y orden: la URL (/proformas/), el módulo
(mismo id), sus permisos y lo que cada rol puede hacer quedan igual; no se toca ningún documento. organizar_menu
(core/security/menu.py) renombra el grupo conservando su id, mueve el módulo, reordena las demás opciones y borra el
grupo «Cotizaciones» cuando queda vacío. Las instalaciones nuevas lo reciben de start_installation.

Vuelta: deja el menú como estaba antes de esta migración (grupo «Cotizaciones» con «Proformas» y «Comprobantes
Electrónicos» con su orden anterior). El grupo «Cotizaciones» se crea de nuevo (otro id: nada lo referencia salvo su
módulo). forwards y backwards no usan schema_editor (las pruebas las llaman con None).
"""
from django.db import migrations

URL = '/proformas/'
GRUPO_NUEVO = 'Comprobantes emitidos'
# Estado anterior, escrito aquí porque core/security/menu.py ya describe el nuevo.
GRUPO_ANTERIOR = 'Comprobantes Electrónicos'
GRUPO_COTIZACIONES = ('Cotizaciones', 'fas fa-file-alt', 15)
ORDEN_ANTERIOR = (('/pos/sale/admin/', 1), ('/pos/credit/note/admin/', 2), ('/comprobantes/retenciones/', 3),
                  ('/comprobantes/notas-debito/', 4), ('/comprobantes/guias/', 5), ('/comprobantes/liquidaciones/', 6),
                  ('/pos/voucher/errors/', 7))


def forwards(apps, schema_editor):
    from core.security.menu import organizar_menu
    from core.tenancy.roles import sync_roles
    Module = apps.get_model('security', 'Module')
    if not Module.objects.exists():
        return   # base sin instalar: lo hará start_installation
    organizar_menu(apps.get_model('security', 'ModuleType'), Module, apps.get_model('auth', 'Permission'), apps=apps)
    sync_roles(apps.get_model('auth', 'Group'), Module, apps.get_model('security', 'GroupModule'))


def backwards(apps, schema_editor):
    Module = apps.get_model('security', 'Module')
    ModuleType = apps.get_model('security', 'ModuleType')
    if not Module.objects.exists():
        return
    if not ModuleType.objects.filter(name=GRUPO_ANTERIOR).exists():
        ModuleType.objects.filter(name=GRUPO_NUEVO).update(name=GRUPO_ANTERIOR)
    for url, orden in ORDEN_ANTERIOR:
        Module.objects.filter(url=url).update(orden=orden)
    if not Module.objects.filter(url=URL).exists():
        return
    nombre, icono, orden = GRUPO_COTIZACIONES
    grupo = ModuleType.objects.filter(name=nombre).first()
    if grupo is None:
        ModuleType.objects.filter(icon=icono).update(icon=f'{icono}-x')   # el icono es único
        grupo = ModuleType.objects.create(name=nombre, icon=icono, orden=orden)
    Module.objects.filter(url=URL).update(name='Proformas', orden=1, module_type=grupo)


class Migration(migrations.Migration):

    dependencies = [
        ('proformas', '0005_precios_con_iva'),
        ('security', '0003_orden_menu'),
        ('importacion', '0004_menu_con_guias'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
