"""Vuelta completa de las 19 migraciones de la fase contable (más las de adjuntos, que dependen de ellas, y las de tributario) sobre una instalación con menú (start_installation), con los
destinos y el orden de MIGRACIONES-FASE-CONTABLE.md, y otra ida: el menú, los módulos y los roles quedan como antes.

Por subproceso con SQLite en archivo, como test_migracion_proformas: `migrate pos 0019` deshace varias migraciones en un
mismo plan, y ahí los modelos históricos de Permission quedan desfasados respecto de Module y Group (la vuelta de pos 0031
fallaba con ValueError «Must be "Permission" instance»). Llamar a forwards/backwards de una en una no lo reproduce.

Después, otra vuelta y dos idas parciales: la vuelta deja las filas de Permission y ContentType, y organizar_menu solo
debe crear el módulo de una app que esté migrada (antes, `migrate proformas` creaba «Retenciones recibidas» sin sus tablas
y `migrate comprobantes` creaba «Proformas»). La primera ida completa aplica las 19 en un solo plan, como desplegar.sh;
la última, lo que dejan pendiente las idas parciales.

Aparte, la vuelta documentada del diseño de factura (DISENO-FACTURA.md) y otra pasada por configuracion 0003: con sus
filas de Permission aún en la base, 0003 no debe volver a crear «Diseño de factura» sin la tabla de configuracion 0004.

Y la vuelta del plan de cuentas (bloque 1 del cierre contable) hasta lo publicado (f2f4e92): el módulo del
kardex conserva sus permisos, nadie conserva los del plan de cuentas y otra ida lo deja como estaba. Con el bloque 2
(libro diario y apertura), primero la vuelta hasta el final del bloque 1: el módulo del kardex se queda con lo suyo y lo
del plan de cuentas, nadie conserva los permisos del libro ni de la apertura, y las ocho migraciones del bloque quedan
pendientes (las siete del corte 1 y su 0016, que crea al final las claves hacia tablas anteriores).

Con el recorrido contable (contabilidad 0017 y 0018 y tenancy 0016), antes que todo eso su propia vuelta: 0018 es la única
que crea los seis módulos del recorrido y su vuelta los borra y quita de los roles los tres permisos de escritura del
asiento; el módulo del kardex y lo que los roles reciben de él quedan como estaban. Es el paso previo a una vuelta de solo
código a una versión sin esas páginas."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VUELTA = (('contabilidad', 'zero'), ('tributario', 'zero'), ('adjuntos', 'zero'), ('proformas', 'zero'), ('comprobantes', '0013_modulo_guias'), ('pos', '0019_orden_de_las_lineas'),
          ('importacion', '0004_menu_con_guias'), ('tenancy', '0006_accion_empresa_agregada'))
NUEVOS = {'/proformas/', '/comprobantes/retenciones-recibidas/', '/adjuntos/', '/adjuntos/capturas/', '/importacion/claves/',
          '/tributario/libros/',
          '/tributario/revision/', '/tributario/empresas/', '/tributario/ats/', '/tributario/formularios/',
          '/contabilidad/kardex/', '/contabilidad/inventario/'}
# Módulos del recorrido contable: los crea solo contabilidad 0018 (y start_installation) y caen con su vuelta.
RECORRIDO = {'/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/', '/contabilidad/diario/',
             '/contabilidad/mayor/', '/contabilidad/balance/'}
DEL_ASIENTO = {'add_asiento', 'change_asiento', 'change_reverso_asiento'}
NUEVOS |= RECORRIDO
VERIFICAR = """
import json
from django.contrib.auth.models import Group
from core.security.models import Module
modulos = sorted([m.url, m.name, m.orden, m.module_type.name if m.module_type_id else None,
                  sorted(m.permissions.values_list('codename', flat=True))] for m in Module.objects.select_related('module_type'))
roles = {g.name: [sorted(g.groupmodule_set.values_list('module__url', flat=True)),
                  sorted(g.permissions.values_list('codename', flat=True))] for g in Group.objects.order_by('name')}
print('RESULTADO=' + json.dumps({'modulos': modulos, 'roles': roles}))
"""


def manage(env, *args, stdin=None):
    resultado = subprocess.run([sys.executable, 'manage.py', *args], cwd=RAIZ, env=env, input=stdin,
                               capture_output=True, text=True, timeout=900)
    assert resultado.returncode == 0, f'manage.py {" ".join(args)}:\n{resultado.stderr[-8000:]}'
    return resultado.stdout


def estado(env):
    return json.loads(manage(env, 'shell', stdin=VERIFICAR).split('RESULTADO=')[1])


def pendientes(env):
    return [linea.split()[-1] for linea in manage(env, 'showmigrations', '--plan').splitlines() if linea.startswith('[ ]')]


def instalar(tmp_path, base):
    """Entorno del subproceso (SQLite en archivo bajo `base`) con todo migrado y start_installation."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('FPA_', 'DATABASE_URL', 'SECRET_KEY', 'DEBUG'))}
    env.update({'FPA_ENV_FILE': os.devnull, 'DJANGO_SETTINGS_MODULE': 'config.settings', 'SECRET_KEY': 'vuelta-fase',
                'DEBUG': 'True', 'DATABASE_URL': f'sqlite:///{Path(base) / "fase.db"}',
                'FPA_ARCHIVOS': str(tmp_path / 'media')})
    manage(env, 'migrate', '-v', '0')
    manage(env, 'start_installation', '--admin-correo', 'admin@example.com',
           '--archivo-credenciales', str(tmp_path / 'admin.txt'))
    return env


def memoria():
    return '/dev/shm' if os.path.isdir('/dev/shm') and os.access('/dev/shm', os.W_OK) else None


def test_vuelta_documentada_y_otra_ida_sobre_una_instalacion_con_menu(tmp_path):
    with tempfile.TemporaryDirectory(prefix='fpa-vuelta-fase-', dir=memoria()) as base:
        env = instalar(tmp_path, base)
        instalado = estado(env)
        assert NUEVOS <= {m[0] for m in instalado['modulos']}

        def vuelta():
            for app, destino in VUELTA:
                manage(env, 'migrate', app, destino, '--noinput', '-v', '0')
            # 19 de la fase + tenancy 0008/0009 (acciones de locales/puntos y de cobros, sobre tenancy 0007) + pos 0032/0033/0034
            # (medio de cobro, etiquetas de condición de pago y nacimiento opcional, sobre pos 0031: una app tiene una sola hoja)
            # + importacion 0007-0009 (lotes de claves, fuera de rango del SRI y último intento de la verificación, sobre 0006:
            # la vuelta a importacion 0004 las deshace). Las tablas de locales y
            # puntos (configuracion 0001-0003) y de respaldos (cobros 0001-0003) cuelgan de pos 0019 y no se deshacen con la
            # fase. Las 6 de adjuntos (sobre pos 0031; 0004-0006 = recibos por completar) y tenancy 0010 (acciones de los
            # recibos) sí. Las 3 de tributario (libros, revisión, ATS y borradores) cuelgan de pos 0019 e importacion 0004:
            # la vuelta empieza por `tributario zero`. Las 3 de contabilidad (kardex) cuelgan de pos 0019: antes,
            # `contabilidad zero`; tenancy 0011 (acciones del kardex) cae con la vuelta a tenancy 0006. Diseño de factura:
            # pos 0035 (copia en la factura, sobre pos 0034) y tenancy 0012 (acción de auditoría, sobre 0011) caen con sus
            # apps; configuracion 0004-0005 (tabla y módulo) cuelgan de pos 0019, como 0001-0003, y no se deshacen. «Convertir en
            # factura» (primera entrega): proformas 0004 (borrador de factura) cae con `proformas zero` y tenancy 0013 (sus dos
            # acciones de auditoría, sobre 0012) con la vuelta a tenancy 0006. Precios con IVA: pos 0036-0037 (sobre pos 0035)
            # caen con la vuelta a pos 0019 y proformas 0005 con `proformas zero`. Identidad por establecimiento: pos 0038 (sobre pos 0037) cae
            # con la vuelta a pos 0019. Cotizaciones en «Comprobantes emitidos»: proformas 0006 (solo menú) cae con `proformas zero`.
            # 50 con eso (lo publicado en 73c2523 más las cotizaciones).
            # Plan de cuentas: contabilidad 0004-0006 (tabla, seguridad por filas y permisos) caen con `contabilidad zero`
            # y tenancy 0014 (acciones de auditoría, sobre 0013_acciones_borrador_factura), con la vuelta a tenancy 0006.
            # 54 con eso.
            # Importación del plan: contabilidad 0007-0008 (lotes y su seguridad por filas) caen también con
            # `contabilidad zero`, y contabilidad 0009 (la base anula a los autores de cuentas y lotes). 57 con eso.
            # Bloque 2 (libro diario y apertura): contabilidad 0010-0016 (columnas de Cuenta, tablas del libro y de la
            # apertura, seguridad por filas, disparadores, permisos y las claves hacia tablas anteriores, que 0016 crea al
            # final) caen con `contabilidad zero`, y tenancy 0015 (acciones de auditoría, sobre 0014), con la vuelta a
            # tenancy 0006. 65 con eso.
            # Recorrido contable: contabilidad 0017 (search_path de las funciones del libro) y 0018 (módulos del menú y
            # permisos del asiento) caen con `contabilidad zero`, y tenancy 0016 (acciones de los asientos, sobre 0015), con
            # la vuelta a tenancy 0006. 68 con eso.
            # Cierre comercial: pos 0039 (clave del pago a proveedores e índices de vencimientos con saldo, sobre pos 0038)
            # cae con la vuelta a pos 0019. 69 con eso.
            # Rendimiento del cierre comercial: pos 0040 (índices de fecha de registro, sobre pos 0039) cae también. 70 con eso.
            # Clave del envío del cierre comercial: pos 0041 (sobre pos 0040) cae también. 71 con eso.
            # Clave del envío de la nota de débito y la guía: comprobantes 0024 (sobre 0023) cae con la vuelta a comprobantes
            # 0013. 72 en total.
            assert len(pendientes(env)) == 72
            sin_fase = estado(env)
            assert not NUEVOS & {m[0] for m in sin_fase['modulos']}
            assert not any(c.startswith('change_anulado_sri_') for _, codigos in sin_fase['roles'].values() for c in codigos)
            assert not any(c.startswith('change_anulado_sri_') for m in sin_fase['modulos'] for c in m[4])

        def ida_completa():   # migrate sin destino, como desplegar.sh (justo tras la vuelta: las 19 en un solo plan)
            manage(env, 'migrate', '--noinput', '-v', '0')
            assert pendientes(env) == []
            assert estado(env) == instalado

        vuelta()
        ida_completa()
        vuelta()
        manage(env, 'migrate', 'proformas', '--noinput', '-v', '0')   # ida parcial: solo Proformas
        urls = {m[0] for m in estado(env)['modulos']}
        assert '/proformas/' in urls and '/comprobantes/retenciones-recibidas/' not in urls
        manage(env, 'migrate', 'proformas', 'zero', '--noinput', '-v', '0')
        manage(env, 'migrate', 'comprobantes', '--noinput', '-v', '0')   # ida parcial: pos y comprobantes, sin Proformas
        urls = {m[0] for m in estado(env)['modulos']}
        assert '/comprobantes/retenciones-recibidas/' in urls and '/proformas/' not in urls
        assert not {u for u in urls if u.startswith(('/tributario/', '/contabilidad/'))}   # ni tributario ni kardex sin migrar
        ida_completa()


def test_vuelta_del_diseno_y_otra_pasada_por_configuracion_0003(tmp_path):
    diseno = '/configuracion/diseno-factura/'
    with tempfile.TemporaryDirectory(prefix='fpa-vuelta-diseno-', dir=memoria()) as base:
        env = instalar(tmp_path, base)
        instalado = estado(env)
        assert diseno in {m[0] for m in instalado['modulos']}
        for app, destino in (('configuracion', '0003_modulo_puntos'), ('pos', '0034_cliente_nacimiento_opcional'),
                             ('tenancy', '0011_acciones_kardex')):   # la vuelta de DISENO-FACTURA.md
            manage(env, 'migrate', app, destino, '--noinput', '-v', '0')
        # tenancy 0013 (acciones del borrador de factura) va sobre 0012: la vuelta a tenancy 0011 la deshace también, y con
        # ella 0014 (acciones del plan de cuentas), 0015 (las del libro y la apertura) y 0016 (las de los asientos manuales),
        # que van encima. Los precios con IVA (pos 0036-0037) van sobre pos 0035: la vuelta a pos 0034 los deshace
        # (proformas 0005 no depende de pos). La identidad por establecimiento (pos 0038) va sobre pos 0037: también se
        # deshace, y con ella la cartera del cierre comercial (pos 0039, sobre pos 0038) y sus índices de fecha (pos 0040). El módulo «Numeración» (configuracion 0007) va sobre configuracion 0006: cae con la vuelta a
        # configuracion 0003.
        # Las migraciones del plan de cuentas, de su importación y del bloque 2 (contabilidad 0004-0016) no dependen de
        # nada del diseño (cuelgan de pos 0034, no de 0035): sus tablas no se tocan en esta vuelta.
        sin_diseno = ['configuracion.0004_diseno_factura', 'configuracion.0005_modulo_diseno_factura',
                      'configuracion.0006_personalizacion_factura', 'configuracion.0007_modulo_numeracion',
                      'pos.0035_sale_ride_diseno', 'pos.0036_precios_con_iva',
                      'pos.0037_precio_con_iva_del_catalogo', 'pos.0038_identidad_establecimiento',
                      'pos.0039_cc_cartera', 'pos.0040_cc_indices_fechas', 'pos.0041_cc_clave_envio',
                      'tenancy.0012_accion_diseno_factura', 'tenancy.0013_acciones_borrador_factura',
                      'tenancy.0014_acciones_plan_cuentas', 'tenancy.0015_acciones_apertura',
                      'tenancy.0016_acciones_asientos']
        assert sorted(pendientes(env)) == sin_diseno
        assert diseno not in {m[0] for m in estado(env)['modulos']}
        # Otra pasada por 0003 (quita y vuelve a crear «Locales y puntos»): sin la tabla de 0004, ningún módulo del diseño
        # ni rol con él, aunque sus filas de Permission sigan en la base.
        manage(env, 'migrate', 'configuracion', '0002_rls_puntos', '--noinput', '-v', '0')
        manage(env, 'migrate', 'configuracion', '0003_modulo_puntos', '--noinput', '-v', '0')
        assert sorted(pendientes(env)) == sin_diseno
        tras = estado(env)
        assert '/configuracion/puntos/' in {m[0] for m in tras['modulos']}
        assert diseno not in {m[0] for m in tras['modulos']}
        assert not any(diseno in urls for urls, _ in tras['roles'].values())
        manage(env, 'migrate', '--noinput', '-v', '0')
        assert pendientes(env) == []
        assert estado(env) == instalado


BLOQUE_2 = ['contabilidad.0010_clases_de_cuenta', 'contabilidad.0011_libro_diario', 'contabilidad.0012_apertura',
            'contabilidad.0013_rls_libro_apertura', 'contabilidad.0014_libro_inmutable', 'contabilidad.0015_permisos_apertura',
            'contabilidad.0016_claves_hacia_tablas_anteriores', 'tenancy.0015_acciones_apertura']
DEL_RECORRIDO = ['contabilidad.0017_funciones_libro_search_path', 'contabilidad.0018_modulos_del_recorrido',
                 'tenancy.0016_acciones_asientos']


def test_vuelta_del_plan_de_cuentas_a_lo_publicado(tmp_path):
    kardex = '/contabilidad/kardex/'
    del_plan = {'view_cuenta', 'add_cuenta', 'change_cuenta'}
    del_bloque_2 = {'view_asiento', 'view_apertura', 'add_apertura', 'change_confirmacion_apertura', 'add_aplicacionauxiliar',
                    'change_aplicacionauxiliar'}
    with tempfile.TemporaryDirectory(prefix='fpa-vuelta-cuentas-', dir=memoria()) as base:
        env = instalar(tmp_path, base)
        instalado = estado(env)

        def permisos_del_kardex(visto):
            return next(m[4] for m in visto['modulos'] if m[0] == kardex)
        assert del_plan < set(permisos_del_kardex(instalado)) and del_bloque_2 < set(permisos_del_kardex(instalado))
        assert RECORRIDO <= {m[0] for m in instalado['modulos']} and not DEL_ASIENTO & set(permisos_del_kardex(instalado))

        def sin_el_recorrido(visto):
            """Los módulos y, por rol, sus módulos y permisos, sin lo que solo trae contabilidad 0018."""
            return ([m for m in visto['modulos'] if m[0] not in RECORRIDO],
                    {rol: [[u for u in urls if u not in RECORRIDO], [c for c in codigos if c not in DEL_ASIENTO]]
                     for rol, (urls, codigos) in visto['roles'].items()})
        # Antes que nada, el recorrido contable: la vuelta de 0018 borra sus seis módulos y quita de los roles los tres
        # permisos del asiento; todo lo demás (el módulo del kardex, los demás módulos, lo que cada rol tenía) queda igual.
        for app, destino in (('contabilidad', '0016_claves_hacia_tablas_anteriores'), ('tenancy', '0015_acciones_apertura')):
            manage(env, 'migrate', app, destino, '--noinput', '-v', '0')
        assert sorted(pendientes(env)) == DEL_RECORRIDO
        sin_recorrido = estado(env)
        assert not RECORRIDO & {m[0] for m in sin_recorrido['modulos']}
        assert not any(DEL_ASIENTO & set(codigos) or RECORRIDO & set(urls) for urls, codigos in sin_recorrido['roles'].values())
        assert (sin_recorrido['modulos'], sin_recorrido['roles']) == sin_el_recorrido(instalado)
        # Una ida parcial hasta 0017 (lo que deja un `migrate` detenido antes de la última) no crea ningún módulo nuevo.
        manage(env, 'migrate', 'contabilidad', '0017_funciones_libro_search_path', '--noinput', '-v', '0')
        assert estado(env) == sin_recorrido
        manage(env, 'migrate', 'contabilidad', '0016_claves_hacia_tablas_anteriores', '--noinput', '-v', '0')
        # Después el bloque 2, hasta el final del bloque 1.
        for app, destino in (('contabilidad', '0009_anular_autores_en_la_base'), ('tenancy', '0014_acciones_plan_cuentas')):
            manage(env, 'migrate', app, destino, '--noinput', '-v', '0')
        assert sorted(pendientes(env)) == sorted(BLOQUE_2 + DEL_RECORRIDO)
        sin_bloque_2 = estado(env)
        assert set(permisos_del_kardex(sin_bloque_2)) == {'add_movimientomanual', 'change_movimientomanual', 'view_kardex'} | del_plan
        assert not any(del_bloque_2 & set(codigos) for _, codigos in sin_bloque_2['roles'].values())
        instalado_sin_recorrido = sin_el_recorrido(instalado)[0]
        assert [m for m in sin_bloque_2['modulos'] if m[0] != kardex] == [m for m in instalado_sin_recorrido if m[0] != kardex]
        # Después lo del bloque 1, hasta lo publicado (f2f4e92: primera entrega y precios con IVA, publicados antes que los
        # bloques, dejan su tenancy 0013_acciones_borrador_factura, que se queda).
        for app, destino in (('contabilidad', '0003_modulo_kardex'), ('tenancy', '0013_acciones_borrador_factura')):
            manage(env, 'migrate', app, destino, '--noinput', '-v', '0')
        assert sorted(pendientes(env)) == sorted([
            'contabilidad.0004_plan_de_cuentas', 'contabilidad.0005_seguridad_por_filas_cuentas',
            'contabilidad.0006_permisos_plan_cuentas', 'contabilidad.0007_importacion_cuentas',
            'contabilidad.0008_seguridad_por_filas_importacion', 'contabilidad.0009_anular_autores_en_la_base',
            'tenancy.0014_acciones_plan_cuentas', *BLOQUE_2, *DEL_RECORRIDO])
        sin_plan = estado(env)
        # El plan de cuentas no tiene módulo propio: sus permisos viajan con el del kardex, que queda con los suyos.
        assert permisos_del_kardex(sin_plan) == ['add_movimientomanual', 'change_movimientomanual', 'view_kardex']
        assert not any((del_plan | del_bloque_2) & set(codigos) for _, codigos in sin_plan['roles'].values())
        assert [m for m in sin_plan['modulos'] if m[0] != kardex] == [m for m in instalado_sin_recorrido if m[0] != kardex]
        assert {rol: urls for rol, (urls, _) in sin_plan['roles'].items()} == {
            rol: urls for rol, (urls, _) in sin_el_recorrido(instalado)[1].items()}
        manage(env, 'migrate', '--noinput', '-v', '0')
        assert pendientes(env) == []
        assert estado(env) == instalado
