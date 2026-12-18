"""Convivencia de versiones: mientras se publica, la versión de producción sigue atendiendo sobre la base ya migrada, y
vuelve a hacerlo si se revierte el código sin restaurar la base (primera-entrega/plan-de-despliegue.md, revisión del PR #1,
R1; decisión común 18b de contable/bloque-2-especificacion.md).

Producción está en f2f4e92 (17/11/2026: el PR #1 y los precios con IVA, CONTRATO-PRECIOS-CON-IVA.md, sobre e0f2902). Las
pruebas de la versión anterior a esa publicación (e0f2902: importacion 0007, proformas 0003, pos 0035) se quedan como
estaban; las de los bloques del cierre contable (bloque 1, corte 1 del bloque 2 y recorrido) miran lo que falta publicar.

- Sus INSERT no nombran las columnas nuevas: cada columna NOT NULL que estas entregas agregan a una tabla que ya existía lleva
  su valor por defecto en la propia base (db_default), no solo en Django; toda columna que una migración de los bloques 2 a 6
  añade a una tabla que ya existía es nula o lleva `db_default` (también por SQL en `contabilidad_cuenta`). Lo que la
  versión anterior verifica en el SRI después de importacion 0009 lo completa la tarea programada con las mismas reglas de
  la migración.
- Lo que no está publicado es exactamente la lista de esta entrega (una migración nueva obliga a revisar sus columnas).
- Ninguna tabla nueva del libro ni de la apertura tiene una clave foránea fuera de contabilidad salvo la empresa
  (introspección de la base real), y ninguna migración posterior a contabilidad 0009 cambia las claves de quién del plan.
- Ninguna migración de los bloques crea una clave foránea hacia una tabla anterior a ellos (lo publicado y el bloque 1)
  fuera de la migración corta del final que solo hace eso (hallazgo C2E-1; recorrido de las operaciones, sin base).
- Borrar por SQL directo, sin los modelos nuevos de por medio, una venta, una compra, una cuenta por cobrar o por pagar,
  un producto o un usuario a los que se refieren filas contables no falla (ni al comprobar las restricciones diferidas), y
  las filas contables siguen como estaban.

Datos ficticios, sin SRI; corre en SQLite y en PostgreSQL (con la RLS forzada)."""
import io
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection, migrations, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.operations import AddField
from django.db.models import NOT_PROVIDED
from django.utils import timezone

from core.contabilidad.models import (AuxiliarApertura, Contabilizacion, Cuenta, EventoApertura, LineaAsiento,
                                      VinculoHistorico)
from core.importacion import servicios as sv
from core.importacion.models import DocumentoImportado
from core.pos.models import CtasCollect, DebtsPay, Product, Purchase, PurchaseDetail, Sale, SaleDetail
from core.proformas.models import Proforma
from core.tenancy.context import company_context, platform_scope
from core.user.models import User
from tests import ayuda_compras, ayudas_contables as ac, ayudas_ventas, helpers
from tests.ayudas_proformas import crear_proforma, datos_ejemplo, productos_por_tarifa
from tests.test_importacion_verificacion_sri import archivos_temporales, dueno, empresa  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

# Producción (73c2523, desde el 02/12/2026: identidad por establecimiento y Numeración sobre f2f4e92): la última migración
# de cada app del proyecto.
PUBLICADAS = {'adjuntos': '0006_modulo_capturas', 'cobros': '0003_permisos_cobros',
              'comprobantes': '0023_modulo_retenciones_recibidas', 'configuracion': '0007_modulo_numeracion',
              'contabilidad': '0003_modulo_kardex', 'importacion': '0009_verificacion_sri_ultimo_intento',
              'pos': '0038_identidad_establecimiento', 'proformas': '0005_precios_con_iva', 'security': '0003_orden_menu',
              'suscripciones': '0006_plan_multiempresa', 'tenancy': '0013_acciones_borrador_factura',
              'tributario': '0003_modulo_libros', 'user': '0002_celular_y_confirmacion_de_correo'}
# Publicadas en f2f4e92 sobre e0f2902 (el PR #1 y los precios con IVA, sobre el PR #1): ya no son de esta entrega, pero sus
# columnas siguen vigiladas frente a la versión anterior.
DE_PRIMERA_ENTREGA = [('importacion', '0008_estado_fuera_rango_sri'), ('importacion', '0009_verificacion_sri_ultimo_intento'),
                      ('proformas', '0004_borrador_factura'), ('tenancy', '0013_acciones_borrador_factura'),
                      ('pos', '0036_precios_con_iva'), ('pos', '0037_precio_con_iva_del_catalogo'),
                      ('proformas', '0005_precios_con_iva')]
DEL_BLOQUE_1 = [('contabilidad', '0004_plan_de_cuentas'), ('contabilidad', '0005_seguridad_por_filas_cuentas'),
                ('contabilidad', '0006_permisos_plan_cuentas'), ('contabilidad', '0007_importacion_cuentas'),
                ('contabilidad', '0008_seguridad_por_filas_importacion'), ('contabilidad', '0009_anular_autores_en_la_base'),
                ('tenancy', '0014_acciones_plan_cuentas')]
DEL_CORTE_1 = [('contabilidad', '0010_clases_de_cuenta'), ('contabilidad', '0011_libro_diario'), ('contabilidad', '0012_apertura'),
               ('contabilidad', '0013_rls_libro_apertura'), ('contabilidad', '0014_libro_inmutable'),
               ('contabilidad', '0015_permisos_apertura'), ('contabilidad', '0016_claves_hacia_tablas_anteriores'),
               ('tenancy', '0015_acciones_apertura')]
DEL_RECORRIDO = [('contabilidad', '0017_funciones_libro_search_path'), ('contabilidad', '0018_modulos_del_recorrido'),
                 ('tenancy', '0016_acciones_asientos')]
# Cierre comercial: «Cotizaciones» dentro de «Comprobantes emitidos» (solo datos del menú; no agrega columnas).
DE_COTIZACIONES = [('proformas', '0006_cotizaciones_en_comprobantes')]
# Cierre comercial: cartera (clave del pago a proveedores, anulable, e índices de vencimientos con saldo).
DE_CARTERA = [('pos', '0039_cc_cartera')]
# Cierre comercial: rendimiento (índices empresa + fecha de registro de ventas, compras y CxC; solo índices).
DE_RENDIMIENTO = [('pos', '0040_cc_indices_fechas')]
# Cierre comercial: clave del envío de factura, nota de crédito y gasto (columna nula y restricción única parcial).
# y luego de la nota de débito y la guía de remisión (comprobantes 0024, lo mismo).
DE_CLAVE_ENVIO = [('pos', '0041_cc_clave_envio'), ('comprobantes', '0024_cc_clave_envio')]
DE_ESTA_ENTREGA = (DEL_BLOQUE_1 + DEL_CORTE_1 + DEL_RECORRIDO + DE_COTIZACIONES + DE_CARTERA
                   + DE_RENDIMIENTO + DE_CLAVE_ENVIO)   # 23: todas las que faltan publicar
# Las de tablas que ya existían en e0f2902. clase y auxiliar de contabilidad_cuenta van en una tabla que nace en el bloque 1
# (sin publicar): las vigila, con el bloque 1 como base, la prueba de los bloques 2 a 6 de más abajo.
NO_NULAS_AGREGADAS = {('importacion_documentoimportado', 'ultima_consulta_mensaje'),
                      ('importacion_documentoimportado', 'ultima_consulta_resultado'),
                      ('proformas_proforma', 'medio_pago_sugerido'), ('proformas_proforma', 'ocultar_vendedor'),
                      ('pos_saledetail', 'descripcion'), ('pos_creditnotedetail', 'descripcion')}


def modelo_de_produccion(app, migracion, modelo):
    """El modelo tal como lo ve la versión publicada (estado del grafo en su última migración)."""
    return MigrationLoader(connection).project_state([(app, migracion)]).apps.get_model(app, modelo)


def default_en_la_base(tabla, columna):
    with connection.cursor() as cursor:
        if connection.vendor == 'postgresql':
            cursor.execute('SELECT column_default FROM information_schema.columns WHERE table_name = %s AND column_name = %s',
                           [tabla, columna])
            return cursor.fetchone()[0]
        cursor.execute(f'PRAGMA table_info({connection.ops.quote_name(tabla)})')
        return next(fila[4] for fila in cursor.fetchall() if fila[1] == columna)


def test_de_esta_entrega_son_todas_las_que_no_estan_publicadas():
    """Cada migración del proyecto que no está en producción figura en la lista (una nueva obliga a revisar sus columnas), y
    las publicadas en f2f4e92 sobre e0f2902 están todas en lo publicado."""
    loader = MigrationLoader(connection)
    publicadas = {nodo for app, nombre in PUBLICADAS.items() for nodo in loader.graph.forwards_plan((app, nombre))}
    del_proyecto = {clave for clave, migracion in loader.disk_migrations.items() if type(migracion).__module__.startswith('core.')}
    assert sorted(del_proyecto - publicadas) == sorted(DE_ESTA_ENTREGA)
    assert set(DE_PRIMERA_ENTREGA) <= publicadas


def test_cada_columna_no_nula_que_agrega_la_entrega_tiene_su_default_en_la_base():
    loader = MigrationLoader(connection)
    desde_e0f2902 = DE_PRIMERA_ENTREGA + DE_ESTA_ENTREGA
    # Una AddField sobre una tabla que nace en estas mismas entregas (las FK que Django separa del CreateModel) no la lee
    # la versión publicada.
    nuevas = {(app, op.name.lower()) for app, nombre in desde_e0f2902
              for op in loader.disk_migrations[(app, nombre)].operations if isinstance(op, migrations.CreateModel)}
    agregadas = set()
    for clave in desde_e0f2902:
        for op in loader.disk_migrations[clave].operations:
            if isinstance(op, AddField) and not op.field.null and (clave[0], op.model_name.lower()) not in nuevas:
                assert op.field.db_default is not NOT_PROVIDED, f'{clave}: {op.model_name}.{op.name} sin db_default'
                agregadas.add((f'{clave[0]}_{op.model_name}', op.name))
    assert agregadas == NO_NULAS_AGREGADAS
    for tabla, columna in sorted(agregadas):
        assert default_en_la_base(tabla, columna) is not None, (tabla, columna)


def test_modelos_y_migraciones_coinciden():
    call_command('makemigrations', check=True, dry_run=True, verbosity=0)   # SystemExit(1) si falta una migración


def test_la_version_anterior_importa_y_cotiza_sobre_la_base_migrada(empresa, dueno):  # noqa: F811
    Documento = modelo_de_produccion('importacion', '0007_lotes_de_claves', 'DocumentoImportado')
    Cotizacion = modelo_de_produccion('proformas', '0003_modulo_proformas', 'Proforma')
    base = crear_proforma(empresa, dueno, datos_ejemplo(productos_por_tarifa(empresa)))
    campos = {c.attname: getattr(base, c.attname) for c in Cotizacion._meta.concrete_fields if c.attname != 'id'}
    campos.update(numero=base.numero + 1, numero_completo='PRO-999999')
    with company_context(empresa), transaction.atomic():
        documento = Documento.objects.create(
            company_id=empresa.pk, importado_por_id=dueno.pk, ambiente=1, clave_acceso='2' * 49, origen='xml', cod_doc='01',
            estab='001', pto_emi='001', secuencial='000000002', numero='001-001-000000002',
            emisor_razon_social='EMISOR FICTICIO')
        Documento.objects.filter(pk=documento.pk).update(estado_verificacion='verificada_sri', verificado_en=timezone.now())
        cotizacion = Cotizacion.objects.create(**campos)
    with company_context(empresa):   # esta versión lee lo que escribió la anterior, con los valores por defecto de la base
        actual = DocumentoImportado.objects.get(pk=documento.pk)
        nueva = Proforma.objects.get(pk=cotizacion.pk)
    assert (actual.ultima_consulta_resultado, actual.ultima_consulta_mensaje, actual.ultima_consulta_por_id) == ('', '', None)
    assert (nueva.medio_pago_sugerido, nueva.ocultar_vendedor) == ('', False)


def test_lo_que_verifica_la_version_anterior_se_completa_con_las_reglas_de_0009(empresa, dueno):  # noqa: F811
    Documento = modelo_de_produccion('importacion', '0007_lotes_de_claves', 'DocumentoImportado')
    ahora = timezone.now()
    escritos = {   # secuencial: (estado que escribe la versión anterior, mensaje de su evento)
        '000000401': ('no_autorizada_sri', 'El SRI responde que la clave NO está autorizada.'),
        '000000402': ('no_encontrada_sri', 'La clave no es válida.'),
        '000000403': ('verificada_sri', 'Coincide con el comprobante autorizado en el SRI.'),
        '000000404': ('declarada_en_archivo', ''),
    }
    with company_context(empresa):
        for secuencial, (estado, mensaje) in escritos.items():   # importados y verificados por la versión anterior
            documento = Documento.objects.create(
                company_id=empresa.pk, importado_por_id=dueno.pk, ambiente=1, clave_acceso=secuencial.rjust(49, '3'),
                origen='xml', cod_doc='01', estab='001', pto_emi='001', secuencial=secuencial,
                numero=f'001-001-{secuencial}', emisor_razon_social='EMISOR FICTICIO', estado_verificacion=estado,
                verificado_en=ahora if mensaje else None)
            if mensaje:
                sv.evento('verificacion', mensaje, documento=DocumentoImportado.objects.get(pk=documento.pk), usuario=dueno,
                          mensajes=['[80] ERROR'] if estado == 'no_autorizada_sri' else [])
        propio = Documento.objects.create(   # y uno que verificó esta versión: ya tiene su resultado
            company_id=empresa.pk, importado_por_id=dueno.pk, ambiente=1, clave_acceso='4' * 49, origen='xml', cod_doc='01',
            estab='001', pto_emi='001', secuencial='000000405', numero='001-001-000000405',
            emisor_razon_social='EMISOR FICTICIO')
        DocumentoImportado.objects.filter(pk=propio.pk).update(
            estado_verificacion='no_autorizada_sri', verificado_en=ahora, respuesta_sri_en=ahora,
            ultima_consulta_resultado='no_autorizado', ultima_consulta_mensaje='Rechazo confirmado: NO AUTORIZADO')
    salida = io.StringIO()
    call_command('procesar_importaciones', stdout=salida)
    assert 'completados de la versión anterior: 3' in salida.getvalue()
    with company_context(empresa):
        quedan = {d.secuencial: (d.estado_verificacion, d.ultima_consulta_resultado, d.ultima_consulta_por_id,
                                 d.respuesta_sri_en is not None) for d in DocumentoImportado.objects.all()}
        rechazo = DocumentoImportado.objects.get(secuencial='000000401')
    assert quedan == {
        '000000401': ('no_autorizada_sri', 'rechazo_anterior', dueno.pk, True),
        '000000402': ('sri_no_disponible', 'clave_invalida', dueno.pk, False),
        '000000403': ('verificada_sri', 'autorizado', dueno.pk, True),
        '000000404': ('declarada_en_archivo', '', None, False),
        '000000405': ('no_autorizada_sri', 'no_autorizado', None, True),
    }
    assert rechazo.get_estado_verificacion_display() == 'El SRI no la autorizó (consulta anterior: vuelve a verificar)'
    assert '[80] ERROR' in rechazo.ultima_consulta_mensaje
    with platform_scope():   # una segunda vez no cambia nada
        assert sv.completar_consultas_de_la_version_anterior() == 0
    salida = io.StringIO()
    call_command('procesar_importaciones', stdout=salida)
    assert 'versión anterior' not in salida.getvalue()


def test_la_version_anterior_vende_sobre_la_base_con_precios_con_iva(empresa, dueno):  # noqa: F811
    """La versión publicada y la del PR #1 (pos 0035) crean productos y líneas de venta sin las columnas de los precios con
    IVA; esta versión los lee como «anteriores»: la línea con su cálculo de siempre y el producto con el precio con IVA de su
    pvp."""
    from decimal import Decimal

    from core.pos.models import Product, SaleDetail
    from tests import helpers
    Producto = modelo_de_produccion('pos', '0035_sale_ride_diseno', 'Product')
    Linea = modelo_de_produccion('pos', '0035_sale_ride_diseno', 'SaleDetail')
    cliente = helpers.crear_cliente('comprador.anterior', empresa, '0991234567001', '0990000077')
    base = helpers.crear_producto(empresa, 'BASE-ANT')
    venta = helpers.crear_venta(empresa, cliente, dueno, base, cantidad=1)
    with company_context(empresa), transaction.atomic():
        producto = Producto.objects.create(company_id=empresa.pk, name='DE LA VERSIÓN ANTERIOR', code='ANT-1',
                                           category_id=base.category_id, price=Decimal('1.00'), pvp=Decimal('20.00'),
                                           tarifa_iva='4', with_tax=True, stock=5)
        linea = Linea.objects.create(company_id=empresa.pk, sale_id=venta.pk, product_id=producto.pk, cant=1,
                                     price=Decimal('20.00'), codigo_porcentaje='4')
    with company_context(empresa):
        nuevo, detalle = Product.objects.get(pk=producto.pk), SaleDetail.objects.get(pk=linea.pk)
        assert nuevo.precio_con_iva is None and nuevo.precio_con_iva_catalogo() == Decimal('23.00')
        assert (detalle.precio_con_iva, detalle.precio_unitario, detalle.descripcion) == (None, None, '')
        assert not detalle.con_iva_incluido and detalle.descripcion_linea == 'DE LA VERSIÓN ANTERIOR'


# Primera migración de los bloques 2 a 6 en cada app que tocan (lo anterior es de antes de la fase de cierre o del bloque 1,
# que acaba en contabilidad 0009_anular_autores_en_la_base).
DESDE = {'contabilidad': 10, 'tributario': 4}


def migraciones_de_los_bloques():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    return sorted(((app, nombre), migracion) for (app, nombre), migracion in loader.disk_migrations.items()
                  if app in DESDE and nombre[:4].isdigit() and int(nombre[:4]) >= DESDE[app])


def test_columnas_nuevas_en_tablas_existentes_son_nulas_o_con_db_default():
    bloques = migraciones_de_los_bloques()
    assert ('contabilidad', '0010_clases_de_cuenta') in {clave for clave, _ in bloques}
    creadas = {(app, op.name.lower()) for (app, _), m in bloques for op in m.operations if isinstance(op, migrations.CreateModel)}
    revisadas, malas = [], []
    for (app, nombre), migracion in bloques:
        for op in migracion.operations:
            if isinstance(op, (migrations.AddField, migrations.AlterField)) and (app, op.model_name.lower()) not in creadas:
                revisadas.append((app, op.model_name.lower(), op.name))
                if not (op.field.null or op.field.has_db_default()):
                    malas.append(f'{app}.{nombre}: {op.model_name}.{op.name}')
    assert not malas, malas
    assert {('contabilidad', 'cuenta', 'clase'), ('contabilidad', 'cuenta', 'auxiliar')} <= set(revisadas)


# Las cuatro claves hacia el usuario a las que contabilidad 0009 (bloque 1) pone ON DELETE SET NULL en PostgreSQL.
CLAVES_DE_0009 = {('cuenta', 'creada_por'), ('cuenta', 'actualizada_por'), ('importacioncuentas', 'creado_por'),
                  ('importacioncuentas', 'confirmado_por')}


def test_ninguna_migracion_de_los_bloques_cambia_las_claves_de_quien_del_plan():
    """Django 5.2 no conoce la acción que pone 0009: un AlterField (o quitar o renombrar uno de esos campos) en una migración
    posterior recrearía la restricción sin ella, y borrar a un usuario que creó cuentas en otra empresa volvería a fallar
    con la seguridad por filas (tests/test_cuentas.py::TestBorrarAlAutor lo comprueba en PostgreSQL con todo migrado). La
    migración que tenga que cambiarlas debe volver a ponerla, como hace 0009, y entonces se quita de esta prueba."""
    tocadas = []
    for (app, nombre), migracion in migraciones_de_los_bloques():
        for op in migracion.operations:
            if app == 'contabilidad' and isinstance(op, (migrations.AlterField, migrations.RemoveField, migrations.RenameField)):
                campo = op.old_name if isinstance(op, migrations.RenameField) else op.name
                if (op.model_name.lower(), campo.lower()) in CLAVES_DE_0009:
                    tocadas.append(f'{app}.{nombre}: {type(op).__name__} {op.model_name}.{campo}')
    assert not tocadas, tocadas


def _apunta_a(app, campo):
    """(app, modelo en minúsculas) al que apunta un campo de relación tal como lo escribe la migración."""
    destino = campo.remote_field.model
    etiqueta = destino if isinstance(destino, str) else destino._meta.label
    app_destino, modelo = etiqueta.split('.') if '.' in etiqueta else (app, etiqueta)
    return app_destino, modelo.lower()


SQL_DE_CLAVE = re.compile(r'\bFOREIGN\s+KEY\b|\bREFERENCES\b', re.IGNORECASE)


def test_claves_hacia_tablas_anteriores_solo_en_la_migracion_corta_del_final():
    """Hallazgo C2E-1 (ensayo del corte 1 con e0f2902 atendiendo): en PostgreSQL, cada clave foránea hacia una tabla que
    ya existía toma `ShareRowExclusiveLock` sobre ella (choca con toda escritura) desde que se crea hasta que la migración
    confirma, y Django crea las de un `CreateModel` al final, entre los índices de la migración: 0011 y 0012 retenían
    así `pos_company` 6 y 12 s y `contabilidad_movimientomanual` 8 s. Ahora la migración que crea la tabla las aplaza
    (`AplazarClaves`, core/contabilidad/migrations/_claves_aplazadas.py) y las crea otra que solo hace eso
    (`CrearClavesAplazadas`), detrás. «Anterior» es toda tabla que no crea un `CreateModel` de los bloques 2 a 6 (la
    empresa, el usuario, la operación, el kardex, el plan de cuentas del bloque 1...), como en la prueba de las columnas.

    Falla si una migración de los bloques: crea en un `CreateModel` una clave (o una ManyToMany) hacia una tabla anterior
    sin aplazarla; la añade o la cambia con `AddField` o `AlterField` (en PostgreSQL va en línea y bloquea en el acto);
    tiene SQL con FOREIGN KEY o REFERENCES (RunSQL o RunPython) fuera de la migración corta; aplaza lo que no es una clave
    hacia una tabla anterior de un `CreateModel` suyo; o si lo aplazado y lo creado al final no coinciden, la migración
    corta no va sola o va antes que lo que aplaza. tests/test_zz_claves_anteriores_pg.py mide los bloqueos de verdad."""
    bloques = migraciones_de_los_bloques()
    creadas = {(app, op.name.lower()) for (app, _), m in bloques for op in m.operations
               if isinstance(op, migrations.CreateModel)}
    malas, aplazadas, al_final = [], {}, {}
    for (app, nombre), migracion in bloques:
        operaciones = migracion.operations
        aqui = {clave for op in operaciones if type(op).__name__ == 'AplazarClaves' for clave in op.claves}
        hacia_anteriores = set()
        for op in operaciones:
            tipo = type(op).__name__
            if tipo == 'CrearClavesAplazadas':
                if len(operaciones) != 1:
                    malas.append(f'{app}.{nombre}: CrearClavesAplazadas no va sola en su migración')
                al_final.update({(app, *clave): nombre for clave in op.claves})
            elif tipo == 'AplazarClaves':
                aplazadas.update({(app, *clave): nombre for clave in op.claves})
            elif isinstance(op, (migrations.CreateModel, migrations.AddField, migrations.AlterField)):
                crea = isinstance(op, migrations.CreateModel)
                modelo = (op.name if crea else op.model_name).lower()
                for campo_nombre, campo in (op.fields if crea else [(op.name, op.field)]):
                    if not campo.is_relation or not getattr(campo, 'db_constraint', True):
                        continue
                    destino = _apunta_a(app, campo)
                    if destino in creadas:
                        continue
                    hacia_anteriores.add((modelo, campo_nombre))
                    if not (crea and not campo.many_to_many and (modelo, campo_nombre) in aqui):
                        malas.append(f'{app}.{nombre}: {tipo} {modelo}.{campo_nombre} → {".".join(destino)} sin aplazar')
        malas += [f'{app}.{nombre}: AplazarClaves nombra {m}.{c}, que no es una clave hacia una tabla anterior de un '
                  'CreateModel de esta migración' for m, c in sorted(aqui - hacia_anteriores)]
        if not any(type(op).__name__ == 'CrearClavesAplazadas' for op in operaciones):
            if SQL_DE_CLAVE.search(Path(sys.modules[type(migracion).__module__].__file__).read_text()):
                malas.append(f'{app}.{nombre}: SQL con FOREIGN KEY o REFERENCES fuera de la migración corta')
    malas += [f'{".".join(clave)}: aplazada en {aplazadas.get(clave)}, creada al final en {al_final.get(clave)}'
              for clave in sorted(set(aplazadas) ^ set(al_final))]
    malas += [f'{".".join(clave)}: se crea en {nombre}, que no va detrás de {aplazadas[clave]}'
              for clave, nombre in sorted(al_final.items()) if clave in aplazadas and nombre <= aplazadas[clave]]
    assert not malas, malas
    # Las del corte 1 del bloque 2: la empresa en las 19 tablas, el plan de cuentas en seis y el kardex en una.
    del_corte = {clave for clave, nombre in al_final.items() if nombre == '0016_claves_hacia_tablas_anteriores'}
    assert len(del_corte) == 26 and {('contabilidad', 'asiento', 'company'), ('contabilidad', 'lineaasiento', 'cuenta'),
                                     ('contabilidad', 'auxiliarapertura', 'movimiento_kardex')} <= del_corte


def test_insert_que_no_conoce_las_columnas_nuevas_de_cuenta(empresa):
    with company_context(empresa), connection.cursor() as cursor:
        cursor.execute(f'INSERT INTO {Cuenta._meta.db_table} (company_id, codigo, codigo_norm, nombre, tipo, activa, version, '
                       "creada_en, actualizada_en) VALUES (%s, 'V1', 'v1', 'De la versión anterior', 'movimiento', %s, 1, "
                       '%s, %s)', [empresa.pk, True, date(2026, 1, 1), date(2026, 1, 1)])
        assert Cuenta.objects.filter(codigo='V1').values_list('clase', 'auxiliar').get() == ('', '')


def test_ninguna_clave_foranea_fuera_de_contabilidad_salvo_la_empresa():
    fuera = []
    with connection.cursor() as cursor:
        for modelo in ac.MODELOS_DEL_BLOQUE:
            tabla = modelo._meta.db_table
            for nombre, restriccion in connection.introspection.get_constraints(cursor, tabla).items():
                if restriccion['foreign_key']:
                    destino = restriccion['foreign_key'][0]
                    if not (destino.startswith('contabilidad_') or destino == 'pos_company'):
                        fuera.append(f'{tabla}.{restriccion["columns"]} → {destino}')
    assert not fuera, fuera


def borrar(modelo, **filtro):
    """DELETE por SQL directo, sin el colector de Django ni los modelos nuevos."""
    columna, valor = next(iter(filtro.items()))
    with connection.cursor() as cursor:
        cursor.execute(f'DELETE FROM {modelo._meta.db_table} WHERE {columna} = %s', [valor])
        return cursor.rowcount


def test_borrar_por_sql_lo_operativo_referido_no_falla(empresa, admin):
    filas = ac.filas_de_cada_tabla(empresa)
    cuentas, apertura = filas['cuentas'], filas['apertura']
    cliente = helpers.crear_cliente('cliente.convivencia', empresa, dni='0912345670', movil='0990000123')
    producto_venta, producto = helpers.crear_producto(empresa, codigo='CONV-V'), helpers.crear_producto(empresa, codigo='CONV-P')
    venta = ayudas_ventas.factura_autorizada(empresa, cliente, admin, producto_venta, credito=True)
    cxc = ayudas_ventas.cxc_de(venta)
    proveedor = ayuda_compras.crear_proveedor(empresa)
    compra = ayuda_compras.compra_antigua(empresa, proveedor, '40.00', credito=True, producto=producto_venta)
    autor = User.objects.create(username='autor.convivencia', names='Autor', email='autor.conv@example.com')
    escrito_por = dict(creado_por_id=autor.pk, creado_por_nombre=autor.username)
    with company_context(empresa):
        cxp = DebtsPay.objects.get(purchase=compra)
        referidas = [
            AuxiliarApertura.objects.create(
                apertura=apertura, linea=filas['linea_apertura'], cuenta=cuentas['clientes'], naturaleza='cliente',
                saldo_inicial=Decimal('23.00'), tercero_identificacion=cliente.dni, tercero_nombre='CLIENTE FICTICIO',
                cliente_id=cliente.pk, cxc_id=cxc.pk, documento_tipo='01', documento_numero=venta.voucher_number_full,
                **escrito_por),
            AuxiliarApertura.objects.create(
                apertura=apertura, linea=filas['auxiliar_proveedor'].linea, cuenta=cuentas['proveedores'],
                naturaleza='proveedor', saldo_inicial=Decimal('40.00'), tercero_identificacion=proveedor.ruc,
                tercero_nombre='PROVEEDOR FICTICIO', proveedor_id=proveedor.pk, cxp_id=cxp.pk, documento_tipo='01',
                documento_numero=compra.number, **escrito_por),
            AuxiliarApertura.objects.create(
                apertura=apertura, linea=filas['linea_apertura'], cuenta=cuentas['clientes'], naturaleza='inventario',
                saldo_inicial=Decimal('5.00'), producto_id=producto.pk, producto_codigo=producto.code,
                producto_nombre=producto.name, cantidad=1, costo_unitario=Decimal('5.000000'), **escrito_por),
            Contabilizacion.objects.create(origen_tipo='compra', origen_id=compra.pk, evento='registro', **escrito_por),
            VinculoHistorico.objects.create(documento_importado_id=venta.pk, destino='consulta', clave=ac.clave(),
                                            decidido_por_id=autor.pk, decidido_por_nombre=autor.username),
            EventoApertura.objects.create(apertura=apertura, accion='prueba', usuario_id=autor.pk, usuario_nombre=autor.username),
        ]
    tercero = dict(tercero_tipo='cliente', tercero_id=cliente.pk, tercero_identificacion=cliente.dni,
                   tercero_nombre='CLIENTE FICTICIO', documento_tipo='venta', documento_id=venta.pk,
                   documento_numero=venta.voucher_number_full)
    referidas.append(ac.asiento_directo(empresa, [(cuentas['clientes'], '23.00', 0, tercero), (cuentas['ventas'], 0, '23.00')],
                                        tipo='origen', origen=('venta', venta.pk, 'emision'), autor=ac.autor(autor)))

    def como_estan():
        filas_ahora = [type(r).objects.filter(pk=r.pk).values().get() for r in referidas]
        return filas_ahora, list(LineaAsiento.objects.filter(asiento=referidas[-1]).order_by('orden').values())
    with company_context(empresa):
        antes = como_estan()
        assert antes[1][0]['tercero_id'] == cliente.pk and antes[1][0]['documento_id'] == venta.pk
        # Lo operativo, en el orden de sus propias dependencias (las de la operación sí existen y se respetan).
        assert borrar(CtasCollect, id=cxc.pk) == 1
        assert borrar(DebtsPay, id=cxp.pk) == 1
        borrar(SaleDetail, sale_id=venta.pk)
        assert borrar(Sale, id=venta.pk) == 1
        borrar(PurchaseDetail, purchase_id=compra.pk)
        assert borrar(Purchase, id=compra.pk) == 1
        assert borrar(Product, id=producto.pk) == 1
    assert borrar(User, id=autor.pk) == 1
    connection.check_constraints()   # las claves foráneas diferidas tampoco ven nada roto
    with company_context(empresa):
        assert como_estan() == antes
        assert not Sale.objects.filter(pk=venta.pk).exists() and not Product.objects.filter(pk=producto.pk).exists()
