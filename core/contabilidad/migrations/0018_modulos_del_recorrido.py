"""Módulos del recorrido contable en el grupo «Contabilidad» del menú, para instalaciones existentes (las nuevas los crea
start_installation): «Inicio contable», «Plan de cuentas», «Apertura contable», «Libro diario», «Libro mayor» y «Balance de
comprobación» (core/security/menu.py, MODULOS_DEL_RECORRIDO), detrás del kardex y del inventario, que conservan su orden.
Con ellos se reparten por primera vez los tres permisos de escritura del asiento (`add_asiento`, `change_asiento`,
`change_reverso_asiento`), que cuelgan solo del módulo «Libro diario»: Propietario, Administrador y Contador
(ACCOUNTANT_WRITE); Consulta ve los seis módulos sin escribir; Vendedor y Cliente, nada. Los demás codenames de esos
módulos ya estaban repartidos por el módulo del kardex (contabilidad 0006 y 0015), cuya tupla no cambia.

Es la última migración de contabilidad a propósito y la única que pide a organizar_menu los módulos del recorrido
(`recorrido=True`): las anteriores que lo llaman (contabilidad 0003, 0006 y 0015) no los crean, así que un `migrate` que se
detenga antes de ella no deja entradas nuevas en el menú. En el plan de `migrate` desde lo publicado (f2f4e92) van
detrás las de tenancy (0014 a 0016: `AlterField` de `choices`, sin SQL). No cambia el esquema ni reescribe datos de las
empresas: solo filas del menú (`security_module`, sus permisos, `security_groupmodule`) y de los roles
(`auth_group_permissions`). Quien no tiene el Complemento Contable no ve los módulos nuevos (urls_ocultas), pero solo con
el código de esta entrega: la versión publicada (f2f4e92, como antes e0f2902) no los oculta, así que con 0018 aplicada y
ese código atendiendo (entre migrate y el reinicio, o tras una vuelta de solo código) todas las empresas los ven en el
menú. Por eso una vuelta de solo código la deshace antes (abajo); deploy/scripts/desplegar.sh lo hace por su cuenta siempre
que queda atendiendo una versión que no la trae: al volver por la salud fallida y también cuando el despliegue sale sin
activarse (un fallo después de migrate o una señal), la haya aplicado ese despliegue o no, y con --revertir; y --revertir
a una versión que la trae desde una que no la vuelve a aplicar.

La vuelta borra esos seis módulos por URL (sus filas de rol y de permisos caen en cascada) y quita de los roles los tres
permisos que solo colgaban de ellos, por ids en la tabla intermedia (como 0006 y 0015); el módulo del kardex queda con los
suyos y los Permission se dejan. Es también el paso previo a una vuelta de solo código a una versión sin estas páginas:
`migrate contabilidad 0017_funciones_libro_search_path`."""
from django.db import migrations

URLS = ('/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/', '/contabilidad/diario/',
        '/contabilidad/mayor/', '/contabilidad/balance/')
# (modelo, codename) de los permisos que solo cuelgan de los módulos nuevos.
PERMISOS = (('asiento', 'add_asiento'), ('asiento', 'change_asiento'), ('asiento', 'change_reverso_asiento'))
CODIGOS = tuple(codigo for _, codigo in PERMISOS)


def forwards(apps, schema_editor):
    from django.contrib.auth.management import create_permissions

    from core.security.menu import organizar_menu
    from core.tenancy.roles import sync_roles
    config = apps.get_app_config('contabilidad')
    anterior = getattr(config, 'models_module', None)
    config.models_module = True
    try:
        create_permissions(config, apps=apps, verbosity=0)
    finally:
        config.models_module = anterior
    Module = apps.get_model('security', 'Module')
    if not Module.objects.exists():
        return   # base nueva: lo hará start_installation
    organizar_menu(apps.get_model('security', 'ModuleType'), Module, apps.get_model('auth', 'Permission'), apps=apps,
                   recorrido=True)
    sync_roles(apps.get_model('auth', 'Group'), Module, apps.get_model('security', 'GroupModule'))


def backwards(apps, schema_editor):
    apps.get_model('security', 'Module').objects.filter(url__in=URLS).delete()   # sus GroupModule caen en cascada
    Permission = apps.get_model('auth', 'Permission')
    ids = [p.pk for p in Permission.objects.filter(content_type__app_label='contabilidad', codename__in=CODIGOS)
           .select_related('content_type') if (p.content_type.model, p.codename) in PERMISOS]
    # Lo que haría sync_roles sin esos módulos.
    apps.get_model('auth', 'Group').permissions.through.objects.filter(permission_id__in=ids).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('contabilidad', '0017_funciones_libro_search_path'),
        ('security', '0003_orden_menu'),
        ('importacion', '0004_menu_con_guias'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
