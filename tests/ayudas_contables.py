"""Ayudas de las pruebas del libro diario y de la apertura contable (bloque 2 del cierre contable). Datos ficticios.

Secciones separadas para que cada parte amplíe la suya sin pisar a las demás:

- comunes: claves, petición simulada, autor, plan mínimo de cuentas con clases y auxiliares, `en_paralelo` (PostgreSQL)
  y `sin_disparadores` (PostgreSQL);
- «libro» (Parte A: candado, diario, acumulados, lectura);
- «apertura» (Parte B: inicio, apertura, líneas, confirmación; y el corte 2);
- «recorrido» (corte 2 y lo mínimo del bloque 3): fábricas compartidas por los paquetes del recorrido contable, para que
  ninguno espere al servicio de otro ni duplique las suyas: auxiliares de cartera, de inventario y de banco, aplicaciones
  sobre saldos iniciales con su expediente, la apertura didáctica confirmada con su cartera y el asiento manual (borrador
  o confirmado). Escriben por ORM lo que todavía no tiene servicio y usan el servicio donde ya existe (confirmar la
  apertura, contabilizar);
- «esquema»: una fila válida de cada una de las 19 tablas, para las pruebas del esquema (RLS, restricciones, convivencia).

`asiento_directo` y las filas del esquema escriben sin pasar por los servicios: sirven para probar lo que la base y las
guardas de modelo garantizan por sí solas. No son `diario.contabilizar` (no toman el candado, no validan fechas ni
mantienen `SaldoCuentaMes`); las pruebas de los servicios usan los servicios."""
import hashlib
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from itertools import count

from django.db import connection, connections, transaction
from django.test import RequestFactory
from django.utils import timezone

from core.contabilidad.models import (AjusteApertura, AplicacionAuxiliar, Apertura, Asiento, AuxiliarApertura, CoberturaPeriodo,
                                      Contabilizacion, Cuenta, EjercicioContable, EventoApertura, ImportacionApertura,
                                      InicioContable, LineaApertura, LineaAsiento, PartidaBancoApertura, PeriodoContable,
                                      RegistroClave, RespaldoApertura, SaldoCuentaMes, VinculoHistorico)
from core.tenancy.context import company_context
from core.tenancy.models import Membership

_claves = count(1)

# ---------------------------------------------------------------- comunes

# Quien escribe en las pruebas que no necesitan un usuario real: (id, nombre), la forma de los autores (decisión común 16).
AUTOR = (None, 'prueba.esquema')


def clave(prefijo='prueba'):
    """Clave de envío única con el formato del kardex (8 a 40 letras, cifras, guion o guion bajo)."""
    return f'{prefijo}-{next(_claves):08d}'


def autor(usuario):
    """`(id, nombre)` de un usuario, como lo guardan los autores del libro y de la apertura."""
    return usuario.pk, usuario.username


def peticion(usuario, empresa, metodo='post'):
    """Petición con el usuario, la empresa activa y su membresía (lo que deja el middleware), para los servicios que reciben
    `request` (permiso del rol, auditoría con IP)."""
    request = getattr(RequestFactory(), metodo)('/', REMOTE_ADDR='127.0.0.1')
    request.user = usuario
    request.company = empresa
    request.membership = Membership.objects.select_related('group').filter(user=usuario, company=empresa).first()
    return request


# (clave, código, nombre, tipo, clase, auxiliar, clave del padre): un plan mínimo con las siete clases y los seis auxiliares.
PLAN_MINIMO = (
    ('activo', '1', 'ACTIVO', 'grupo', 'activo', '', None),
    ('caja', '1.1.01', 'Caja', 'movimiento', 'activo', '', 'activo'),
    ('bancos', '1.1.02', 'Bancos', 'movimiento', 'activo', 'banco', 'activo'),
    ('clientes', '1.1.03', 'Clientes', 'movimiento', 'activo', 'cliente', 'activo'),
    ('inventario', '1.1.04', 'Inventario de mercaderías', 'movimiento', 'activo', 'inventario', 'activo'),
    ('credito_iva', '1.1.05', 'Crédito tributario de IVA', 'movimiento', 'activo', 'tributario', 'activo'),
    ('equipos', '1.2.01', 'Equipos de computación', 'movimiento', 'activo', 'activo', 'activo'),
    ('pasivo', '2', 'PASIVO', 'grupo', 'pasivo', '', None),
    ('proveedores', '2.1.01', 'Proveedores', 'movimiento', 'pasivo', 'proveedor', 'pasivo'),
    ('patrimonio', '3', 'PATRIMONIO', 'grupo', 'patrimonio', '', None),
    ('capital', '3.1.01', 'Capital social', 'movimiento', 'patrimonio', '', 'patrimonio'),
    ('resultados', '3.1.02', 'Resultados acumulados', 'movimiento', 'patrimonio', '', 'patrimonio'),
    ('ingresos', '4', 'INGRESOS', 'grupo', 'ingreso', '', None),
    ('ventas', '4.1.01', 'Ventas', 'movimiento', 'ingreso', '', 'ingresos'),
    ('costos', '5', 'COSTOS', 'grupo', 'costo', '', None),
    ('costo_ventas', '5.1.01', 'Costo de ventas', 'movimiento', 'costo', '', 'costos'),
    ('gastos', '6', 'GASTOS', 'grupo', 'gasto', '', None),
    ('gastos_generales', '6.1.01', 'Gastos generales', 'movimiento', 'gasto', '', 'gastos'),
)


def plan_minimo(empresa):
    """Crea el plan mínimo ficticio en la empresa y devuelve `{clave: Cuenta}`."""
    cuentas = {}
    with company_context(empresa):
        for nombre, codigo, titulo, tipo, clase, auxiliar, padre in PLAN_MINIMO:
            cuentas[nombre] = Cuenta.objects.create(codigo=codigo, nombre=titulo, tipo=tipo, clase=clase, auxiliar=auxiliar,
                                                    padre=cuentas.get(padre))
    return cuentas


def en_paralelo(tareas):
    """Solo PostgreSQL y pruebas `transaction=True`: ejecuta cada tarea en su hilo y su conexión, a la vez (barrera), como
    tests/test_zz_kardex_concurrencia_pg.py. Cada tarea abre su propio `company_context`. Devuelve (resultados, errores)."""
    barrera, resultados, errores, cerrojo = threading.Barrier(len(tareas)), [], [], threading.Lock()

    def correr(tarea):
        try:
            barrera.wait()
            resultado = tarea()
            with cerrojo:
                resultados.append(resultado)
        except Exception as e:  # noqa: BLE001 - se informa en la aserción
            with cerrojo:
                errores.append(e)
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=correr, args=(t,)) for t in tareas]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)
    return resultados, errores


@contextmanager
def sin_disparadores(*tablas):
    """Solo PostgreSQL: desactiva los disparadores de usuario de esas tablas dentro de un punto de guardado que siempre se
    deshace, para comprobar una restricción que el disparador taparía (rechaza antes el mismo cambio). En SQLite no hay
    disparadores: no hace nada más que el punto de guardado."""
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            # PostgreSQL no altera una tabla con eventos de disparador pendientes en la transacción (los diferidos de lo
            # que la prueba ya insertó): se comprueban ahora, como al confirmar, y la tabla queda libre.
            connection.check_constraints()
            with connection.cursor() as cursor:
                for tabla in tablas:
                    cursor.execute(f'ALTER TABLE {connection.ops.quote_name(tabla)} DISABLE TRIGGER USER')
        try:
            yield
        finally:
            transaction.set_rollback(True)


# ---------------------------------------------------------------- libro (Parte A)

def huella_de_prueba(*partes):
    """SHA-256 de un texto cualquiera: la huella real (contenido canónico `v1`) es de diario.py."""
    return hashlib.sha256('|'.join(str(p) for p in partes).encode()).hexdigest()


def ejercicio(empresa, anio):
    with company_context(empresa):
        return EjercicioContable.objects.get_or_create(anio=anio)[0]


def asiento_directo(empresa, lineas, *, fecha=date(2026, 1, 15), tipo='manual', concepto='Asiento de prueba',
                    motivo='Prueba del esquema', origen=None, reversa_de=None, autor=AUTOR, clave=None, sellar=True):
    """Asiento insertado sin el servicio, con el orden que exigen las guardas y los disparadores: el asiento sin sellar,
    sus líneas y el sello. `lineas` = `[(cuenta, debe, haber)]` o `[(cuenta, debe, haber, {campos de la línea})]` (tercero,
    documento…); `origen` = `(tipo, id, evento)`. Toma el número siguiente de su ejercicio. Con `sellar=False` queda
    abierto: en PostgreSQL, solo dentro de una transacción de la prueba que se deshaga (al confirmar, un asiento sin
    sellar se rechaza)."""
    origen_tipo, origen_id, evento = origen or ('', None, '')
    # En una transacción propia, como diario.py: en PostgreSQL un asiento que se confirma sin sellar se rechaza (en una prueba
    # transaccional, cada sentencia suelta se confirmaría al momento).
    with company_context(empresa), transaction.atomic():
        ej = EjercicioContable.objects.get_or_create(anio=fecha.year)[0]
        ej.ultimo_numero += 1
        ej.save(update_fields=['ultimo_numero'])
        lineas = [(*linea, {})[:4] for linea in lineas]
        debe = sum((Decimal(str(d)) for _, d, _, _ in lineas), Decimal('0'))
        haber = sum((Decimal(str(h)) for _, _, h, _ in lineas), Decimal('0'))
        asiento = Asiento.objects.create(
            ejercicio=ej, anio=fecha.year, mes=fecha.month, numero=ej.ultimo_numero, fecha=fecha, tipo=tipo, concepto=concepto,
            origen_tipo=origen_tipo, origen_id=origen_id, evento=evento, reversa_de=reversa_de, total_debe=debe,
            total_haber=haber, lineas_n=len(lineas), huella=huella_de_prueba(empresa.pk, fecha, ej.ultimo_numero),
            motivo=motivo, clave=clave, creado_por_id=autor[0], creado_por_nombre=autor[1])
        for orden, (cuenta, d, h, extra) in enumerate(lineas, 1):
            LineaAsiento.objects.create(asiento=asiento, orden=orden, cuenta=cuenta, debe=Decimal(str(d)), haber=Decimal(str(h)),
                                        fecha=fecha, anio=fecha.year, mes=fecha.month, **extra)
        if sellar:
            asiento.sellado = True
            asiento.save(update_fields=['sellado'])
        return asiento


def reverso_directo(empresa, original, *, fecha=None, motivo='Reverso de prueba', autor=AUTOR):
    """Reverso sin el servicio: el asiento espejo y, después, el par `reversado_por`/`reversado_en` del original."""
    with company_context(empresa), transaction.atomic():
        lineas = [(linea.cuenta, linea.haber, linea.debe) for linea in original.lineas.select_related('cuenta')]
        reverso = asiento_directo(empresa, lineas, fecha=fecha or original.fecha, tipo='reverso', concepto=f'Reverso de {original}',
                                  motivo=motivo, origen=(original.origen_tipo, original.origen_id, original.evento)
                                  if original.origen_id is not None else None, reversa_de=original, autor=autor)
        original.reversado_por, original.reversado_en = reverso, timezone.now()
        original.save(update_fields=['reversado_por', 'reversado_en'])
    return reverso


def filas_del_libro(empresa, cuentas):
    """Una fila válida de cada tabla del libro (8). El asiento es `origen` con su origen, cuadrado y sellado."""
    with company_context(empresa):
        inicio = InicioContable.objects.create(modalidad='saldos', fecha_corte=date(2025, 12, 31),
                                               contabilidad_desde=date(2026, 1, 1), operaciones_desde=date(2026, 1, 1),
                                               creado_por_nombre=AUTOR[1], actualizado_por_nombre=AUTOR[1])
        periodo = PeriodoContable.objects.create(anio=2026, mes=1)
    asiento = asiento_directo(empresa, [(cuentas['caja'], '100.00', '0'), (cuentas['ventas'], '0', '100.00')],
                              tipo='origen', origen=('venta', 123, 'emision'), clave=clave('asiento'))
    with company_context(empresa):
        return {
            'inicio': inicio,
            'ejercicio': EjercicioContable.objects.get(anio=2026),
            'periodo': periodo,
            'asiento': asiento,
            'linea_asiento': asiento.lineas.order_by('orden').first(),
            'saldo': SaldoCuentaMes.objects.create(cuenta=cuentas['caja'], anio=2026, mes=1, debe=Decimal('100.00')),
            'expediente': Contabilizacion.objects.create(origen_tipo='aplicacion_auxiliar', origen_id=1, evento='registro',
                                                         fecha_contable=date(2026, 1, 15), creado_por_nombre=AUTOR[1]),
            'registro_clave': RegistroClave.objects.create(clave=clave('registro'), accion='apertura_auxiliares',
                                                           recurso_tipo='apertura', huella='0' * 64,
                                                           creado_por_nombre=AUTOR[1]),
        }


def inicio_directo(empresa, corte=date(2025, 12, 31), modalidad='saldos', **campos):
    """La fila del candado sin el servicio de la Parte B (`inicio_contable.configurar`): por saldos, contabilidad y
    operaciones desde el día siguiente al corte; por historial, `historial_desde` = corte + 1 y `historial_hasta` el que se
    pase (por defecto el 30/06 siguiente)."""
    from datetime import timedelta
    desde = corte + timedelta(days=1)
    datos = dict(modalidad=modalidad, fecha_corte=corte, contabilidad_desde=desde, operaciones_desde=desde,
                 creado_por_nombre=AUTOR[1], actualizado_por_nombre=AUTOR[1])
    if modalidad == 'historial':
        hasta = campos.pop('historial_hasta', date(desde.year, 6, 30))
        datos.update(historial_desde=desde, historial_hasta=hasta, operaciones_desde=hasta + timedelta(days=1))
    datos.update(campos)
    with company_context(empresa):
        return InicioContable.objects.create(**datos)


def lineas_de(*filas):
    """`[(cuenta, debe, haber[, {tercero, documento, concepto…}])]` → las líneas que recibe diario.contabilizar."""
    return [{'cuenta_id': cuenta.pk, 'debe': Decimal(str(debe)), 'haber': Decimal(str(haber)), **(extra[0] if extra else {})}
            for cuenta, debe, haber, *extra in filas]


def contabilizar(empresa, filas, *, tipo='manual', fecha=date(2026, 1, 15), concepto='Asiento de prueba',
                 motivo='Prueba del diario', autor=AUTOR, **otros):
    """diario.contabilizar con el candado, en la empresa (las pruebas del diario usan el servicio, no `asiento_directo`)."""
    from core.contabilidad import candado, diario
    with company_context(empresa), candado.libro():
        return diario.contabilizar(tipo=tipo, fecha=fecha, concepto=concepto, lineas=lineas_de(*filas), autor=autor,
                                   motivo=motivo, **otros)


def reversar(empresa, asiento, *, motivo='Reverso de prueba', autor=AUTOR, **otros):
    """diario.reversar con el candado, en la empresa. Devuelve `(reverso, repetido)`."""
    from core.contabilidad import candado, diario
    with company_context(empresa), candado.libro():
        return diario.reversar(asiento.pk, motivo=motivo, autor=autor, **otros)


# ---------------------------------------------------------------- apertura (Parte B y corte 2)

def apertura_directa(empresa, **campos):
    """Apertura en borrador sin el servicio (corte 31/12/2025, balance de comprobación)."""
    datos = dict(fecha_corte=date(2025, 12, 31), fuente='balance_comprobacion', clave=clave('apertura'),
                 creado_por_nombre=AUTOR[1])
    datos.update(campos)
    with company_context(empresa):
        return Apertura.objects.create(**datos)


def filas_de_apertura(empresa, cuentas, asiento):
    """Una fila válida de cada tabla de la apertura (11), sobre una apertura en borrador con tres líneas (clientes,
    bancos y proveedores) y un auxiliar en cada una. `asiento` hace de asiento del ajuste."""
    apertura = apertura_directa(empresa)
    with company_context(empresa):
        linea = LineaApertura.objects.create(apertura=apertura, orden=1, cuenta=cuentas['clientes'], debe=Decimal('100.00'),
                                             detalle='cliente', rubro_origen='Clientes')
        linea_banco = LineaApertura.objects.create(apertura=apertura, orden=2, cuenta=cuentas['bancos'], debe=Decimal('50.00'),
                                                   detalle='banco', rubro_origen='Bancos')
        linea_proveedor = LineaApertura.objects.create(apertura=apertura, orden=3, cuenta=cuentas['proveedores'],
                                                       haber=Decimal('30.00'), detalle='proveedor', rubro_origen='Proveedores')
        cliente = AuxiliarApertura.objects.create(
            apertura=apertura, linea=linea, cuenta=cuentas['clientes'], naturaleza='cliente', saldo_inicial=Decimal('100.00'),
            tercero_tipo_identificacion='05', tercero_identificacion='0912345678', tercero_nombre='CLIENTE FICTICIO',
            documento_tipo='01', documento_numero='001-001-000000001', creado_por_nombre=AUTOR[1])
        banco = AuxiliarApertura.objects.create(
            apertura=apertura, linea=linea_banco, cuenta=cuentas['bancos'], naturaleza='banco', saldo_inicial=Decimal('50.00'),
            banco_nombre='BANCO FICTICIO', banco_numero='0001', creado_por_nombre=AUTOR[1])
        proveedor = AuxiliarApertura.objects.create(
            apertura=apertura, linea=linea_proveedor, cuenta=cuentas['proveedores'], naturaleza='proveedor',
            saldo_inicial=Decimal('30.00'), tercero_tipo_identificacion='04', tercero_identificacion='0990000001001',
            tercero_nombre='PROVEEDOR FICTICIO', documento_tipo='01', documento_numero='001-001-000000077',
            creado_por_nombre=AUTOR[1])
        return {
            'apertura': apertura,
            'linea_apertura': linea,
            'importacion_apertura': ImportacionApertura.objects.create(
                apertura=apertura, tipo='saldos', archivo='privado/empresas/prueba/apertura/saldos.csv', nombre='saldos.csv',
                tamano=10, sha256='0' * 64, clave=clave('importacion'), creado_por_nombre=AUTOR[1]),
            'respaldo_apertura': RespaldoApertura.objects.create(
                apertura=apertura, archivo='privado/empresas/prueba/apertura/respaldo.pdf', nombre='respaldo.pdf',
                tipo_mime='application/pdf', tamano=10, sha256='1' * 64, clave=clave('respaldo'), subido_por_nombre=AUTOR[1]),
            'ajuste_apertura': AjusteApertura.objects.create(apertura=apertura, numero=1, fecha=date(2026, 1, 20),
                                                             motivo='Ajuste de prueba', asiento=asiento, clave=clave('ajuste'),
                                                             creado_por_nombre=AUTOR[1]),
            'auxiliar': cliente,
            'auxiliar_banco': banco,
            'auxiliar_proveedor': proveedor,
            'partida_banco': PartidaBancoApertura.objects.create(auxiliar=banco, tipo='deposito_transito', sentido='ingreso',
                                                                 importe=Decimal('10.00'), creado_por_nombre=AUTOR[1]),
            'aplicacion': AplicacionAuxiliar.objects.create(auxiliar=cliente, raiz=cliente, tipo='cobro', fecha=date(2026, 1, 10),
                                                            importe=Decimal('10.00'), medio='transferencia',
                                                            clave=clave('aplicacion'), registrado_por_nombre=AUTOR[1]),
            'vinculo_historico': VinculoHistorico.objects.create(documento_importado_id=900_001, destino='consulta',
                                                                 clave=clave('historico'), decidido_por_nombre=AUTOR[1]),
            'cobertura': CoberturaPeriodo.objects.create(ambito='contabilidad', anio=2026, mes=1, estado='pendiente',
                                                         fuente_tipo='aplicacion', declarado_por_nombre=AUTOR[1]),
            'evento': EventoApertura.objects.create(apertura=apertura, accion='creada', a_estado='borrador',
                                                    usuario_nombre=AUTOR[1]),
        }


def confirmador(empresa):
    """El usuario Propietario con que las ayudas confirman (uno por empresa; se crea la primera vez)."""
    from core.tenancy.models import ROLE_OWNER
    from core.user.models import User
    from tests import helpers
    nombre = f'confirma.apertura.{empresa.pk}'
    return User.objects.filter(username=nombre).first() or helpers.crear_usuario(nombre, empresa, ROLE_OWNER)


DATOS_DE_APERTURA = {'modalidad': 'saldos', 'fuente': 'balance_comprobacion', 'fuente_detalle': 'Balance de comprobación de prueba'}


def apertura_en_revision(empresa, filas, *, usuario=None, fecha_corte=date(2025, 12, 31), **campos):
    """Apertura creada, mapeada con `filas` = `[(cuenta, debe | None, haber | None[, {es_resultado_ejercicio…}])]` y
    enviada a revisión, con los servicios (apertura.crear, mapear y enviar). `campos`: los del encabezado (PATCH antes de
    enviar: `resultado_ejercicio`, `ambitos_no_aplican`…) y, si viene, `sin_saldos`/`fuente`/`fuente_detalle` de la
    creación. Devuelve la apertura."""
    from core.contabilidad import apertura as servicio
    usuario = usuario or confirmador(empresa)
    creacion = {k: campos.pop(k) for k in ('sin_saldos', 'fuente', 'fuente_detalle', 'modalidad', 'historial_desde',
                                           'historial_hasta') if k in campos}
    datos = {'clave': clave('apertura'), **DATOS_DE_APERTURA, 'fecha_corte': fecha_corte.isoformat(), **creacion}
    with company_context(empresa):
        _, apertura, _ = servicio.crear(peticion(usuario, empresa), datos)
        if filas:
            lineas = [{'cuenta_id': cuenta.pk, 'debe': debe, 'haber': haber, **(extra[0] if extra else {})}
                      for cuenta, debe, haber, *extra in filas]
            apertura, _, _ = servicio.mapear(peticion(usuario, empresa), apertura.pk,
                                             {'version': apertura.version, 'lineas': lineas})
        if campos:
            apertura, _ = servicio.editar(peticion(usuario, empresa), apertura.pk, {'version': apertura.version, **campos})
        return servicio.enviar(peticion(usuario, empresa), apertura.pk, {'version': apertura.version})


def lineas_incompletas(empresa, apertura):
    """Ids de las líneas de una apertura en preparación cuya cuenta declara auxiliar y cuyo detalle no explica todo su
    saldo (sin auxiliares vigentes, o con menos que el importe): las que confirmar pide aceptar una por una. En
    preparación vale el auxiliar actual de la cuenta, no la copia de la línea."""
    from django.db.models import Sum
    with company_context(empresa):
        detallado = dict(AuxiliarApertura.objects.filter(apertura=apertura, estado='vigente').order_by().values('linea')
                         .annotate(total=Sum('saldo_inicial')).values_list('linea', 'total'))
        return [pk for pk, debe, haber in LineaApertura.objects.filter(apertura=apertura, retirada=False, cuenta__isnull=False)
                .exclude(cuenta__auxiliar='').order_by('orden').values_list('id', 'debe', 'haber')
                if detallado.get(pk, Decimal('0')) < (debe or Decimal('0')) + (haber or Decimal('0'))]


# El respaldo ficticio con que las ayudas confirman (respuesta 3 de la propietaria: confirmar una apertura con saldos exige
# un respaldo vigente o una excepción expresa). Un PDF que respaldos.validar admite: trae su final (%%EOF).
PDF_RESPALDO = b'%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n'


def subir_respaldo(empresa, apertura, *, usuario=None, nombre='balance-firmado.pdf', contenido=PDF_RESPALDO,
                   descripcion='Balance firmado (ficticio)'):
    """Un respaldo de la apertura en preparación, con el servicio (apertura.subir_respaldo: validado por su contenido y
    guardado en el almacén de las pruebas). Devuelve el RespaldoApertura."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    from core.contabilidad import apertura as servicio
    usuario = usuario or confirmador(empresa)
    with company_context(empresa):
        respaldo, _ = servicio.subir_respaldo(peticion(usuario, empresa), apertura.pk,
                                              SimpleUploadedFile(nombre, contenido, content_type='application/pdf'),
                                              {'clave': clave('respaldo'), 'descripcion': descripcion})
        return respaldo


def confirmar(empresa, apertura, *, usuario=None, aceptadas=None, nota='', clave_confirmacion=None, respaldo=True,
              excepcion=None):
    """apertura.confirmar con el servicio. Sin `aceptadas`, acepta como incompletas las líneas cuya cuenta declara auxiliar
    y cuyo detalle no explica todo su saldo (`lineas_incompletas`: sin auxiliares, todas las que declaran auxiliar).

    Respaldo (respuesta 3 de la propietaria): si la apertura lleva saldos y no tiene ningún respaldo vigente, sube antes uno
    ficticio (`PDF_RESPALDO`, con `subir_respaldo`), salvo con `respaldo=False` (para probar la regla: sin excepción,
    400 `excepcion_respaldo`). `excepcion`: el motivo de la excepción expresa; se envía con la casilla marcada y no se sube
    ningún respaldo. Devuelve `(apertura, repetido)`."""
    from core.contabilidad import apertura as servicio
    usuario = usuario or confirmador(empresa)
    with company_context(empresa):
        if aceptadas is None:
            aceptadas = lineas_incompletas(empresa, apertura)
        apertura = Apertura.objects.get(pk=apertura.pk)
        pendiente = not apertura.sin_saldos and not RespaldoApertura.objects.filter(
            apertura=apertura, anulado_en__isnull=True).exists()
    if respaldo and excepcion is None and pendiente:
        subir_respaldo(empresa, apertura, usuario=usuario)
    datos = {'version': apertura.version, 'clave': clave_confirmacion or clave('confirmar'), 'revisado': True, 'nota': nota,
             'incompletos_aceptados': aceptadas}
    if excepcion is not None:
        datos.update(excepcion_respaldo=True, excepcion_motivo=excepcion)
    with company_context(empresa):
        return servicio.confirmar(peticion(usuario, empresa), apertura.pk, datos)


def apertura_confirmada(empresa, cuentas, *, usuario=None, fecha_corte=date(2025, 12, 31), importe='10000.00', filas=None,
                        respaldo=True, excepcion=None, **campos):
    """La apertura didáctica de C6-A confirmada con los servicios (crear → mapear → enviar → confirmar): caja al debe y
    capital social al haber por `importe` (10 000/10 000), o las `filas` que se pasen. Con un respaldo ficticio (o, con
    `excepcion`, la excepción expresa con ese motivo): lo de `confirmar`. Devuelve `(inicio, apertura)`."""
    filas = filas or [(cuentas['caja'], importe, None), (cuentas['capital'], None, importe)]
    apertura = apertura_en_revision(empresa, filas, usuario=usuario, fecha_corte=fecha_corte, **campos)
    apertura, _ = confirmar(empresa, apertura, usuario=usuario, respaldo=respaldo, excepcion=excepcion)
    with company_context(empresa):
        return InicioContable.objects.get(), apertura


# ---------------------------------------------------------------- recorrido (corte 2 y lo mínimo del bloque 3)
#
# Fábricas compartidas por los paquetes del recorrido contable. Escriben por ORM lo que todavía no tiene servicio (los
# auxiliares de la Parte C, las aplicaciones de la Parte D, el expediente de un asiento manual) con la forma que fija el
# modelo, para que cada paquete pruebe lo suyo sin esperar al de al lado. Cuando el servicio exista, las pruebas de ese
# servicio lo usan a él; estas fábricas siguen sirviendo a los demás.

_documentos = count(1)


def linea_de(empresa, apertura, cuenta):
    """La línea no retirada de la apertura que va a esa cuenta."""
    with company_context(empresa):
        return LineaApertura.objects.get(apertura=apertura, cuenta=cuenta, retirada=False)


def auxiliar_de_cartera(empresa, linea, saldo, *, naturaleza=None, identificacion=None, nombre=None, numero=None, **campos):
    """Un documento de cartera (auxiliar vigente, propio: sin vínculo con una cuenta por cobrar o por pagar de la
    aplicación) en una línea de clientes o de proveedores, por ORM. La naturaleza sale del auxiliar que declara la cuenta
    de la línea (`cliente` o `proveedor`). `campos`: cualquier otro campo de AuxiliarApertura (`documento_fecha`,
    `vencimiento`, `cxc_id`, `estado`…). Raíz de su linaje (`raiz` nula)."""
    n = next(_documentos)
    with company_context(empresa):
        naturaleza = naturaleza or linea.cuenta.auxiliar
        assert naturaleza in ('cliente', 'proveedor'), f'La cuenta {linea.cuenta.codigo} no declara cartera: {naturaleza!r}'
        datos = dict(
            apertura_id=linea.apertura_id, linea=linea, cuenta=linea.cuenta, naturaleza=naturaleza,
            saldo_inicial=Decimal(str(saldo)), tercero_tipo_identificacion='04' if naturaleza == 'proveedor' else '05',
            tercero_identificacion=identificacion or (f'09900{n:05d}001' if naturaleza == 'proveedor' else f'09{n:08d}'),
            tercero_nombre=nombre or f'{naturaleza.upper()} FICTICIO {n}', documento_tipo='01',
            documento_numero=numero or f'001-001-{n:09d}', creado_por_nombre=AUTOR[1])
        datos.update(campos)
        return AuxiliarApertura.objects.create(**datos)


def auxiliar_de_inventario(empresa, linea, producto, cantidad, costo, **campos):
    """Un producto del inventario inicial (auxiliar vigente) en una línea de inventario, por ORM: saldo = cantidad × costo
    redondeado a centavos. `producto`: un pos.Product de la empresa (se copian su id, su código y su nombre)."""
    from decimal import ROUND_HALF_UP
    costo = Decimal(str(costo))
    with company_context(empresa):
        datos = dict(
            apertura_id=linea.apertura_id, linea=linea, cuenta=linea.cuenta, naturaleza='inventario',
            saldo_inicial=(Decimal(cantidad) * costo).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
            producto_id=producto.pk, producto_codigo=producto.code, producto_nombre=producto.name, cantidad=cantidad,
            costo_unitario=costo, creado_por_nombre=AUTOR[1])
        datos.update(campos)
        return AuxiliarApertura.objects.create(**datos)


def auxiliar_de_banco(empresa, linea, saldo, *, banco='BANCO FICTICIO', numero=None, **campos):
    """Una cuenta bancaria (auxiliar vigente) en una línea de bancos, por ORM. `campos`: `saldo_extracto`,
    `fecha_extracto`…"""
    with company_context(empresa):
        datos = dict(apertura_id=linea.apertura_id, linea=linea, cuenta=linea.cuenta, naturaleza='banco',
                     saldo_inicial=Decimal(str(saldo)), banco_nombre=banco, banco_numero=numero or f'{next(_documentos):010d}',
                     creado_por_nombre=AUTOR[1])
        datos.update(campos)
        return AuxiliarApertura.objects.create(**datos)


def aplicacion(empresa, auxiliar, importe, *, tipo=None, fecha=date(2026, 1, 10), medio='transferencia', contrapartida=None,
               expediente='pendiente', **campos):
    """Un cobro (auxiliar de cliente), un pago (de proveedor) u otro descargo sobre un saldo inicial, por ORM, con la raíz
    del linaje del auxiliar. `expediente`: el estado de su expediente de contabilización (`Contabilizacion`, origen
    `aplicacion_auxiliar`, evento `registro`) o None para no crearlo. No contabiliza: el asiento es del servicio
    (cartera_inicial); para un cobro ya contabilizado, `cobro_contabilizado`. Devuelve la AplicacionAuxiliar (su
    expediente: `expediente_de(empresa, aplicacion)`)."""
    with company_context(empresa):
        tipo = tipo or ('pago' if auxiliar.naturaleza == 'proveedor' else 'cobro')
        datos = dict(auxiliar=auxiliar, raiz_id=auxiliar.raiz_id or auxiliar.pk, tipo=tipo, fecha=fecha,
                     importe=Decimal(str(importe)), medio='' if tipo == 'otro_descargo' else medio,
                     cuenta_contrapartida=contrapartida, clave=clave('aplicacion'), registrado_por_nombre=AUTOR[1])
        if tipo == 'otro_descargo':
            datos.update(subtipo='ajuste', nota='Descargo de prueba')
        datos.update(campos)
        creada = AplicacionAuxiliar.objects.create(**datos)
        if expediente is not None:
            Contabilizacion.objects.create(
                origen_tipo='aplicacion_auxiliar', origen_id=creada.pk, evento='registro', estado=expediente,
                fecha_contable=creada.fecha, origen_fecha=creada.fecha, origen_numero=auxiliar.documento_numero,
                tercero_nombre=auxiliar.tercero_nombre[:200], importe=creada.importe, tesoreria_cuenta=contrapartida,
                creado_por_nombre=AUTOR[1])
        return creada


def expediente_de(empresa, aplicacion_):
    """El expediente de contabilización de una aplicación sobre un saldo inicial, o None."""
    with company_context(empresa):
        return Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar', origen_id=aplicacion_.pk,
                                              evento='registro').first()


def cobro_contabilizado(empresa, auxiliar, importe, contrapartida, *, fecha=date(2026, 1, 10), **campos):
    """Un cobro (o pago) sobre un saldo inicial con su asiento ya en el libro, como lo deja la Parte D: la aplicación, su
    asiento estructural de dos líneas (cobro: debe contrapartida / haber la cuenta de la línea; pago: al revés; la línea de
    cartera lleva el tercero y el documento) contabilizado con diario.contabilizar y el expediente `confirmado` con ese
    asiento. Devuelve `(aplicacion, asiento)`."""
    creada = aplicacion(empresa, auxiliar, importe, fecha=fecha, contrapartida=contrapartida, expediente='pendiente', **campos)
    cartera = {'tercero': {'tipo': 'proveedor' if auxiliar.naturaleza == 'proveedor' else 'cliente',
                           'identificacion': auxiliar.tercero_identificacion, 'nombre': auxiliar.tercero_nombre},
               'documento': {'tipo': 'auxiliar_apertura', 'id': auxiliar.raiz_id or auxiliar.pk,
                             'numero': auxiliar.documento_numero}}
    with company_context(empresa):
        cuenta = auxiliar.cuenta
    if creada.tipo == 'pago':
        filas = [(cuenta, creada.importe, 0, cartera), (contrapartida, 0, creada.importe)]
    else:
        filas = [(contrapartida, creada.importe, 0), (cuenta, 0, creada.importe, cartera)]
    asiento = contabilizar(empresa, filas, tipo='origen', fecha=fecha, concepto='Cobro de saldo inicial' if creada.tipo != 'pago'
                           else 'Pago de saldo inicial', motivo='', origen=('aplicacion_auxiliar', creada.pk, 'registro'))
    with company_context(empresa):
        Contabilizacion.objects.filter(origen_tipo='aplicacion_auxiliar', origen_id=creada.pk, evento='registro').update(
            estado='confirmado', asiento=asiento, confirmado_por_nombre=AUTOR[1], confirmado_en=timezone.now())
    return creada, asiento


# La apertura didáctica de C6-A §4 (corte 31/12/2025): (clave de la cuenta en PLAN_MINIMO, debe, haber). Cuadra en 10 000.
APERTURA_DIDACTICA = (('bancos', '5000.00', None), ('clientes', '3000.00', None), ('inventario', '2000.00', None),
                      ('proveedores', None, '2500.00'), ('capital', None, '6500.00'), ('resultados', None, '1000.00'))
# Su cartera inicial de clientes: dos facturas que explican los 3 000 de la cuenta.
CARTERA_DIDACTICA = ('2000.00', '1000.00')


def apertura_con_cartera(empresa, cuentas, *, usuario=None, fecha_corte=date(2025, 12, 31), confirmada=True, producto=None,
                         **campos):
    """La apertura didáctica de C6-A §4 con su cartera inicial: Bancos 5 000, Clientes 3 000 e Inventario 2 000 al debe;
    Proveedores 2 500, Capital 6 500 y Resultados acumulados 1 000 al haber; dos facturas de clientes (2 000 y 1 000) como
    auxiliares propios de la línea de Clientes y, si se pasa `producto`, 10 unidades a 200 en la de Inventario. Las líneas
    cuyo detalle queda incompleto (bancos, proveedores y, sin producto, inventario) se aceptan al confirmar.

    `confirmada=False` la deja en revisión, con sus auxiliares. Devuelve `{"inicio", "apertura", "lineas": {clave: línea},
    "facturas": [auxiliar de 2 000, auxiliar de 1 000], "producto": auxiliar | None}`."""
    filas = [(cuentas[nombre], debe, haber) for nombre, debe, haber in APERTURA_DIDACTICA]
    apertura = apertura_en_revision(empresa, filas, usuario=usuario, fecha_corte=fecha_corte, **campos)
    lineas = {nombre: linea_de(empresa, apertura, cuentas[nombre]) for nombre, _, _ in APERTURA_DIDACTICA}
    facturas = [auxiliar_de_cartera(empresa, lineas['clientes'], saldo) for saldo in CARTERA_DIDACTICA]
    del_producto = auxiliar_de_inventario(empresa, lineas['inventario'], producto, 10, '200') if producto is not None else None
    if confirmada:
        apertura, _ = confirmar(empresa, apertura, usuario=usuario)
    with company_context(empresa):
        return {'inicio': InicioContable.objects.get(), 'apertura': apertura, 'lineas': lineas, 'facturas': facturas,
                'producto': del_producto}


def asiento_manual(empresa, filas, *, fecha=date(2026, 1, 15), concepto='Asiento manual de prueba',
                   motivo='Prueba del recorrido', tipo='manual', confirmado=False, autor=AUTOR):
    """El expediente de un asiento manual (`Contabilizacion` con `origen_tipo='manual'`, sin `origen_id`, y `evento` = el
    tipo del asiento: `manual` o `ajuste`), por ORM, con la forma que fija el modelo. `filas` = `[(cuenta, debe, haber)]`.

    En `borrador` (por defecto) no está en el libro: cuenta para la causa `pendientes_de_confirmar`. Un borrador
    descuadrado se guarda con su excepción `asiento_descuadrado`. Con `confirmado=True` se contabiliza con
    diario.contabilizar (sin origen: es un manual) y el expediente queda `confirmado` con su asiento. Devuelve el
    expediente (su asiento, en `.asiento`)."""
    propuesta = [{'linea': n, 'cuenta_id': cuenta.pk, 'concepto': '', 'debe': str(Decimal(str(debe))),
                  'haber': str(Decimal(str(haber))), 'tercero': None, 'documento': None, 'componente': '', 'selector': '',
                  'dimension': '', 'clave': '', 'concepto_tributario': ''}
                 for n, (cuenta, debe, haber) in enumerate(filas, 1)]
    debe = sum((Decimal(str(d)) for _, d, _ in filas), Decimal('0'))
    haber = sum((Decimal(str(h)) for _, _, h in filas), Decimal('0'))
    excepciones = [] if debe == haber else [{
        'codigo': 'asiento_descuadrado', 'texto': 'El debe y el haber no cuadran.', 'linea': None, 'nivel': 'bloquea',
        'detalle': {'debe': str(debe), 'haber': str(haber), 'diferencia': str(debe - haber)}}]
    with company_context(empresa):
        expediente = Contabilizacion.objects.create(
            origen_tipo='manual', origen_id=None, evento=tipo, estado='borrador', fecha_contable=fecha, importe=debe,
            hecho={'concepto': concepto}, propuesta=propuesta, excepciones=excepciones,
            codigo_excepcion=excepciones[0]['codigo'] if excepciones else '', motivo=motivo, clave=clave('manual'),
            creado_por_id=autor[0], creado_por_nombre=autor[1])
    if confirmado:
        asiento = contabilizar(empresa, filas, tipo=tipo, fecha=fecha, concepto=concepto, motivo=motivo, autor=autor)
        with company_context(empresa):
            expediente.estado, expediente.asiento = 'confirmado', asiento
            expediente.confirmado_por_id, expediente.confirmado_por_nombre = autor
            expediente.confirmado_en, expediente.clave_confirmacion = timezone.now(), clave('confirmar')
            expediente.version += 1
            expediente.save(update_fields=['estado', 'asiento', 'confirmado_por_id', 'confirmado_por_nombre', 'confirmado_en',
                                           'clave_confirmacion', 'version'])
    return expediente


# ---------------------------------------------------------------- esquema (las 19 tablas)

def filas_de_cada_tabla(empresa, cuentas=None):
    """Plan mínimo (si no se pasa) y una fila válida de cada una de las 19 tablas del bloque, más las que necesitan
    (líneas y auxiliares de más). Devuelve `{nombre: instancia}` con `cuentas` incluidas."""
    cuentas = cuentas or plan_minimo(empresa)
    filas = filas_del_libro(empresa, cuentas)
    filas.update(filas_de_apertura(empresa, cuentas, filas['asiento']))
    filas['cuentas'] = cuentas
    return filas


# Las 19 tablas nuevas del bloque, por modelo (las que recorre la seguridad por filas de contabilidad 0013).
MODELOS_DEL_BLOQUE = (InicioContable, EjercicioContable, PeriodoContable, Asiento, LineaAsiento, SaldoCuentaMes,
                      Contabilizacion, RegistroClave, Apertura, LineaApertura, ImportacionApertura, RespaldoApertura,
                      AjusteApertura, AuxiliarApertura, PartidaBancoApertura, AplicacionAuxiliar, VinculoHistorico,
                      CoberturaPeriodo, EventoApertura)
