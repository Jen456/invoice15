"""Ayudas de las pruebas de la guarda de la importación (paquete P7 del recorrido contable; bloque 2, Parte F regla 4).
Datos ficticios. Las usan tests/test_guarda_importacion.py y tests/test_zz_guarda_importacion_pg.py.

Las fechas van respecto de hoy (corte hace 60 días; un documento 10 días antes y otro 10 días después): así ninguno pasa
del año del ATS (`confirmar_plazo_ats`) y la prueba no caduca."""
from datetime import timedelta

from django.utils import timezone

from core.contabilidad.models import InicioContable, VinculoHistorico
from core.importacion import servicios as sv
from core.importacion.models import DocumentoImportado
from core.tenancy.context import company_context
from tests import ayudas_contables as ac, fabricas_recibidos as r

GUARDA = '/contabilidad/api/apertura/guarda-importacion/'


def corte():
    return timezone.localdate() - timedelta(days=60)


def antes():
    return corte() - timedelta(days=10)


def despues():
    return corte() + timedelta(days=10)


def dmy(fecha):
    return f'{fecha:%d/%m/%Y}'


def inicio(empresa, *, activa=True, fecha_corte=None):
    """El inicio contable por saldos (por ORM, como `ac.inicio_directo`), con la guarda encendida o apagada."""
    fila = ac.inicio_directo(empresa, corte=fecha_corte or corte())
    if activa:
        encender(empresa)
    return fila


def encender(empresa, activa=True):
    """Enciende (o apaga) la guarda por ORM, sin la ruta: para las pruebas de la importación."""
    with company_context(empresa):
        InicioContable.objects.update(guarda_importacion=activa)


def importar(empresa, usuario, xml, verificado=True):
    """Un XML subido (lote de un archivo), verificado en el SRI por ORM (sin llamar a nadie). Devuelve el documento."""
    with company_context(empresa):
        documento = sv.crear_lote(empresa, usuario, [('doc.xml', r.autorizacion(xml).encode())]).documentos.get()
        if verificado:
            DocumentoImportado.objects.filter(pk=documento.pk).update(estado_verificacion='verificada_sri')
            documento.refresh_from_db()
        return documento


def lote_de_xml(empresa, usuario, *xmls):
    """Un lote con varios XML subidos y verificados. Devuelve (lote, [documentos en el orden de los XML])."""
    with company_context(empresa):
        lote = sv.crear_lote(empresa, usuario, [(f'doc{n}.xml', r.autorizacion(x).encode()) for n, x in enumerate(xmls)])
        DocumentoImportado.objects.filter(entradas__lote=lote).update(estado_verificacion='verificada_sri')
        por_orden = list(lote.entradas.select_related('documento').order_by('orden', 'id'))
        return lote, [DocumentoImportado.objects.get(pk=e.documento_id) for e in por_orden]


def apertura_con_cartera(empresa, cuentas, **campos):
    """La apertura didáctica de C6-A (`ac.apertura_con_cartera`) al corte de estas pruebas, en revisión: el corte no es a
    fin de año, así que declara que el resultado del ejercicio no aplica (y `confirmar` lleva la nota de la revisión)."""
    return ac.apertura_con_cartera(empresa, cuentas, fecha_corte=corte(), confirmada=False, resultado_ejercicio='no_aplica',
                                   **campos)


def confirmar(empresa, apertura):
    return ac.confirmar(empresa, apertura, nota='Corte de prueba a mitad de año: el resultado del ejercicio no aplica.')


def vincular(empresa, documento, destino='consulta', **campos):
    """El `VinculoHistorico` vigente que dejaría `historico.destinar` (P11), por ORM."""
    with company_context(empresa):
        return VinculoHistorico.objects.create(
            documento_importado_id=documento.pk, clave_acceso=documento.clave_acceso, documento_tipo=documento.cod_doc,
            documento_numero=documento.numero, fecha_emision=documento.fecha_emision, destino=destino,
            clave=ac.clave('vinculo'), decidido_por_nombre=ac.AUTOR[1], **campos)


def anular(empresa, vinculo):
    with company_context(empresa):
        VinculoHistorico.objects.filter(pk=vinculo.pk).update(estado='anulado', anulado_en=timezone.now(),
                                                               anulado_por_nombre=ac.AUTOR[1], motivo_anulacion='Prueba')
