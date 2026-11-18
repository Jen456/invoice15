"""Respaldo exigido (respuesta 3 de la propietaria, 17/11/2026: «trata de respaldar todo»; paquete P14 del recorrido):
core/contabilidad/respaldo_exigido.py y su uso en apertura.confirmar (C6-A §6.6, confirmar, y §6.10).

- confirmar una apertura con saldos sin respaldo vigente ni excepción: 400 `validacion` con `errores.excepcion_respaldo`,
  y nada cambia (ni la versión: el mismo envío, completado, confirma);
- no respaldan un respaldo anulado, el archivo de saldos importado y aplicado (es el dato) ni un lote de auxiliares;
- con un respaldo vigente confirma, y el evento y la auditoría dicen cuántos había;
- la excepción expresa (casilla y motivo de 20 a 500 caracteres, sin caracteres de control) confirma y queda con quien
  confirma y la hora en la apertura (las respuestas que la traen y la historia), en el evento `confirmada` y en la
  auditoría; la misma clave repite la respuesta con su excepción;
- la forma del motivo y de la casilla se revisa con los demás 400, antes que la versión; sin la casilla el motivo no
  cuenta; la excepción que no hace falta (con respaldo vigente o sin saldos) también es 400; los bloqueos (409) van antes
  que el respaldo;
- la reconstrucción histórica sigue la misma regla; una apertura sin saldos no tiene qué respaldar; validar lo avisa;
- las ayudas compartidas confirman con un PDF ficticio que respaldos.validar acepta;
- la marca «sin respaldo» del cobro de cartera inicial y del asiento manual: funciones, expresiones de lista (coinciden
  con las funciones) y la lectura de la referencia.

La carrera entre confirmar y anular el último respaldo va en tests/test_zz_respaldo_exigido_pg.py. Datos ficticios."""
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.contabilidad import api, respaldo_exigido
from core.contabilidad import apertura as servicio
from core.contabilidad.models import (AplicacionAuxiliar, Apertura, Asiento, Contabilizacion, EventoApertura,
                                      ImportacionApertura, RespaldoApertura)
from core.tenancy.context import company_context
from core.tenancy.models import AuditLog
from tests import ayudas_contables as ayudas
from tests.test_apertura_preparar import API, acciones, balance, creada, en, enviar, errores, leer, mapeada, rechazo
from tests.test_apertura_preparar import cuentas, web   # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db

T = respaldo_exigido.TEXTOS
MOTIVO = 'El contador entrega el balance firmado la próxima semana.'
SIN_SALDOS = {'fuente': 'inicio_actividades', 'fuente_detalle': 'La empresa empieza en enero de 2026', 'sin_saldos': True}


# ---------------------------------------------------------------- ayudas

def accion(client, empresa, apertura, que, **datos):
    return enviar(client, f'{API}{apertura["id"]}/{que}/', empresa, datos)


def enviada(client, empresa, filas, cambios=None, **creacion):
    """Creada, mapeada con `filas` (ninguna con `sin_saldos`), con su encabezado cambiado (`cambios`) y enviada a revisión
    por las rutas, sin ningún respaldo."""
    apertura = creada(client, empresa, **creacion)
    if filas:
        mapeada(client, empresa, apertura, filas)
    if cambios:
        version = leer(client, f'{API}{apertura["id"]}/', empresa)['apertura']['version']
        respuesta = enviar(client, f'{API}{apertura["id"]}/', empresa, {'version': version, **cambios}, 'patch')
        assert respuesta.status_code == 200, respuesta.content
    version = leer(client, f'{API}{apertura["id"]}/', empresa)['apertura']['version']
    respuesta = accion(client, empresa, apertura, 'enviar', version=version)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()['apertura']


def confirmar(client, empresa, apertura, *, clave=None, **extra):
    """POST confirmar tal cual, sin subir nada antes: `extra` lleva la casilla y el motivo cuando la prueba los manda."""
    datos = {'version': apertura['version'], 'clave': clave or ayudas.clave('confirmar'), 'revisado': True, 'nota': '',
             'incompletos_aceptados': [], **extra}
    return accion(client, empresa, apertura, 'confirmar', **datos)


def subir(client, empresa, apertura):
    """Un respaldo por su ruta (multipart): el PDF ficticio de las ayudas."""
    respuesta = client.post(f'{API}{apertura["id"]}/respaldos/?empresa={empresa.pk}',
                            {'empresa': empresa.pk, 'clave': ayudas.clave('respaldo'), 'descripcion': 'Balance firmado',
                             'archivo': SimpleUploadedFile('balance-firmado.pdf', ayudas.PDF_RESPALDO)})
    assert respuesta.status_code == 201, respuesta.content
    return respuesta.json()['respaldo']


def estado(empresa, apertura):
    """Lo que un rechazo no cambia: estado y versión de la apertura, asientos, eventos `confirmada` y auditorías."""
    def leer_():
        fila = Apertura.objects.get(pk=apertura['id'])
        return (fila.estado, fila.version, Asiento.objects.count(),
                EventoApertura.objects.filter(apertura_id=apertura['id'], accion='confirmada').count())
    return (*en(empresa, leer_), AuditLog.objects.filter(company=empresa, action='apertura_confirmada').count())


def evento_confirmada(empresa, apertura_id):
    return en(empresa, lambda: EventoApertura.objects.get(apertura_id=apertura_id, accion='confirmada'))


def cuadrada(cuentas):
    """Filas de `ayudas.apertura_en_revision`: caja 10 al debe y capital 10 al haber."""
    return [(cuentas['caja'], '10.00', None), (cuentas['capital'], None, '10.00')]


def lote(empresa, apertura, tipo):
    with company_context(empresa):
        return ImportacionApertura.objects.create(
            apertura_id=apertura['id'], tipo=tipo, estado='aplicado', archivo=f'privado/empresas/prueba/apertura/{tipo}.csv',
            nombre=f'{tipo}.csv', tamano=10, sha256='3' * 64, clave=ayudas.clave('importacion'),
            creado_por_nombre=ayudas.AUTOR[1])


# ---------------------------------------------------------------- confirmar exige respaldo

class TestConfirmarExigeRespaldo:

    def test_sin_respaldo_ni_excepcion_es_400_en_el_campo_y_nada_cambia(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        clave = ayudas.clave('confirmar')
        assert errores(confirmar(web, empresa, apertura, clave=clave)) == {'excepcion_respaldo': [T['exigido']]}
        assert estado(empresa, apertura) == ('en_revision', apertura['version'], 0, 0, 0)
        # el formulario se conserva: el mismo envío (misma versión y misma clave), con el respaldo ya subido, confirma
        subir(web, empresa, apertura)
        respuesta = confirmar(web, empresa, apertura, clave=clave)
        assert respuesta.status_code == 200, respuesta.content
        assert (respuesta.json()['apertura']['estado'], respuesta.json()['repetido']) == ('confirmada', False)

    def test_un_respaldo_anulado_no_respalda(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        respaldo = subir(web, empresa, apertura)
        anulado = enviar(web, f'{API}respaldos/{respaldo["id"]}/anular/', empresa, {'motivo': 'Era del año anterior.'})
        assert anulado.status_code == 200, anulado.content
        assert errores(confirmar(web, empresa, apertura)) == {'excepcion_respaldo': [T['exigido']]}

    @pytest.mark.parametrize('tipo', ['saldos', 'auxiliares'])
    def test_un_archivo_importado_no_respalda(self, web, empresa, cuentas, tipo):
        """El archivo de saldos importado y aplicado es el dato, no su justificación; el lote de auxiliares los detalla."""
        apertura = enviada(web, empresa, balance(cuentas))
        lote(empresa, apertura, tipo)
        assert errores(confirmar(web, empresa, apertura)) == {'excepcion_respaldo': [T['exigido']]}
        assert estado(empresa, apertura) == ('en_revision', apertura['version'], 0, 0, 0)

    def test_con_un_respaldo_vigente_confirma(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        subir(web, empresa, apertura)
        lote(empresa, apertura, 'saldos')
        datos = confirmar(web, empresa, apertura).json()
        assert datos['apertura']['estado'] == 'confirmada' and datos['apertura']['excepcion_respaldo'] is None
        detalle = evento_confirmada(empresa, apertura['id']).detalle
        assert (detalle['respaldos'], detalle['lotes_de_saldos'], detalle['excepcion_respaldo']) == (1, 1, None)
        assert 'sin_respaldo' not in detalle['advertencias']
        auditado = acciones(empresa, 'apertura_confirmada')[0]
        assert (auditado['respaldos'], auditado['excepcion_respaldo']) == (1, None)
        assert leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']['excepcion_respaldo'] is None

    def test_la_excepcion_expresa_confirma_y_queda_con_responsable_y_hora(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        clave = ayudas.clave('confirmar')
        escrito = f'  {MOTIVO[:30]}\n  {MOTIVO[30:]}  '   # los espacios y el salto de línea se colapsan
        respuesta = confirmar(web, empresa, apertura, clave=clave, excepcion_respaldo=True, excepcion_motivo=escrito)
        assert respuesta.status_code == 200, respuesta.content
        confirmada = respuesta.json()['apertura']
        esperada = {'motivo': ' '.join(escrito.split()), 'por': 'propietario.a', 'en': confirmada['confirmado_en']}
        assert confirmada['excepcion_respaldo'] == esperada and confirmada['confirmado_por'] == 'propietario.a'
        assert list(confirmada)[-1] == 'excepcion_respaldo'
        # visible en la apertura: GET apertura/<id>/ (también en su historia) y GET apertura/
        detalle = leer(web, f'{API}{apertura["id"]}/', empresa)
        assert detalle['apertura']['excepcion_respaldo'] == esperada and list(detalle['apertura'])[-1] == 'excepcion_respaldo'
        assert leer(web, API, empresa)['apertura']['excepcion_respaldo'] == esperada
        historia = [e for e in detalle['historial'] if e['accion'] == 'confirmada']
        assert (historia[0]['detalle']['excepcion_respaldo'], historia[0]['usuario']) == (esperada, 'propietario.a')
        # en el evento `confirmada`, con `sin_respaldo` en sus advertencias, y en la auditoría
        evento = evento_confirmada(empresa, apertura['id'])
        assert (evento.detalle['excepcion_respaldo'], evento.detalle['respaldos'], evento.usuario_nombre) == (
            esperada, 0, 'propietario.a')
        assert 'sin_respaldo' in evento.detalle['advertencias']
        auditado = AuditLog.objects.get(company=empresa, action='apertura_confirmada')
        assert (auditado.detail['excepcion_respaldo'], auditado.detail['respaldos'], auditado.user.username) == (
            esperada['motivo'], 0, 'propietario.a')
        # la misma clave repite la respuesta, con su excepción, sin volver a exigir nada
        repetida = confirmar(web, empresa, apertura, clave=clave)
        assert repetida.status_code == 200 and repetida.json()['repetido'] is True
        assert repetida.json()['apertura'] == confirmada
        # otra clave: 409 `apertura_confirmada` con la apertura, que también la trae
        assert rechazo(confirmar(web, empresa, apertura), 409, 'apertura_confirmada')['apertura'] == confirmada

    @pytest.mark.parametrize('motivo, texto', [
        (None, T['motivo']),
        ('', T['motivo']),
        ('   ', T['motivo']),
        ('x' * 19, T['motivo']),
        ('Sin   respaldo  aún.', T['motivo']),            # 20 escritos, 17 con los espacios colapsados
        ('x' * 501, T['motivo_largo']),
        (12345678901234567890123, T['motivo']),
        ('El balance firmado\x00 llega después', servicio.TEXTOS['caracteres_de_control']),
        ('El balance firmado\x1b llega después', servicio.TEXTOS['caracteres_de_control']),
    ])
    def test_el_motivo_de_la_excepcion(self, web, empresa, cuentas, motivo, texto):
        apertura = enviada(web, empresa, balance(cuentas))
        datos = {'excepcion_respaldo': True} if motivo is None else {'excepcion_respaldo': True, 'excepcion_motivo': motivo}
        assert errores(confirmar(web, empresa, apertura, **datos)) == {'excepcion_motivo': [texto]}
        # con los demás 400, antes que la versión
        vieja = {**apertura, 'version': apertura['version'] - 1}
        assert errores(confirmar(web, empresa, vieja, **datos)) == {'excepcion_motivo': [texto]}
        assert estado(empresa, apertura) == ('en_revision', apertura['version'], 0, 0, 0)

    @pytest.mark.parametrize('motivo, casilla', [
        ('x' * 20, True), ('y' * 500, True),
        ('Sin   respaldo   por   ahora', True),   # 28 escritos, 22 con los espacios colapsados
        (MOTIVO, 'true'), (MOTIVO, 'on'), (MOTIVO, '1'),   # la casilla de un formulario
    ])
    def test_motivos_que_valen(self, web, empresa, cuentas, motivo, casilla):
        apertura = enviada(web, empresa, balance(cuentas))
        respuesta = confirmar(web, empresa, apertura, excepcion_respaldo=casilla, excepcion_motivo=motivo)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['apertura']['excepcion_respaldo']['motivo'] == ' '.join(motivo.split())

    @pytest.mark.parametrize('casilla', ['quizá', 1, 0, [], {}])
    def test_la_casilla_es_verdadero_o_falso(self, web, empresa, cuentas, casilla):
        apertura = enviada(web, empresa, balance(cuentas))
        assert errores(confirmar(web, empresa, apertura, excepcion_respaldo=casilla, excepcion_motivo=MOTIVO)) == {
            'excepcion_respaldo': [T['casilla']]}

    @pytest.mark.parametrize('casilla', [False, None, 'false', '0', ''])
    def test_sin_la_casilla_el_motivo_no_cuenta(self, web, empresa, cuentas, casilla):
        """Casilla desmarcada o vacía: no hay excepción aunque venga un motivo (que no se revisa). Sin respaldo, 400."""
        apertura = enviada(web, empresa, balance(cuentas))
        assert errores(confirmar(web, empresa, apertura, excepcion_respaldo=casilla, excepcion_motivo='\x00')) == {
            'excepcion_respaldo': [T['exigido']]}

    def test_la_excepcion_que_no_hace_falta_tambien_es_400(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, balance(cuentas))
        subir(web, empresa, apertura)
        assert errores(confirmar(web, empresa, apertura, excepcion_respaldo=True, excepcion_motivo=MOTIVO)) == {
            'excepcion_respaldo': [T['con_respaldo']]}
        assert estado(empresa, apertura) == ('en_revision', apertura['version'], 0, 0, 0)

    def test_sin_saldos_no_hay_que_respaldar(self, web, empresa, cuentas):
        apertura = enviada(web, empresa, None, **SIN_SALDOS)
        assert errores(confirmar(web, empresa, apertura, excepcion_respaldo=True, excepcion_motivo=MOTIVO)) == {
            'excepcion_respaldo': [T['sin_saldos']]}
        respuesta = confirmar(web, empresa, apertura)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['apertura']['excepcion_respaldo'] is None
        detalle = evento_confirmada(empresa, apertura['id']).detalle
        assert (detalle['respaldos'], detalle['excepcion_respaldo']) == (0, None)
        assert 'sin_respaldo' not in detalle['advertencias']

    def test_los_bloqueos_van_antes_que_el_respaldo(self, web, empresa, cuentas, monkeypatch):
        from core.contabilidad import apertura_cambios
        apertura = enviada(web, empresa, balance(cuentas))
        monkeypatch.setattr(apertura_cambios, 'evaluar', lambda ev: ev.bloqueo('auxiliar_duplica_operativo', 'Duplica.'))
        cuerpo = rechazo(confirmar(web, empresa, apertura), 409, 'auxiliar_duplica_operativo')
        assert 'sin_respaldo' in [a['codigo'] for a in cuerpo['advertencias']]   # el 409 ya lo avisa

    def test_la_reconstruccion_historica_sigue_la_misma_regla(self, web, empresa, cuentas):
        historial = {'modalidad': 'historial', 'fecha_corte': None, 'historial_desde': '2025-07-01',
                     'historial_hasta': '2025-09-30'}
        apertura = enviada(web, empresa, balance(cuentas), cambios={'resultado_ejercicio': 'no_aplica'}, **historial)
        nota = {'nota': 'Sin ingresos ni gastos en el año antes del rango.'}
        assert errores(confirmar(web, empresa, apertura, **nota)) == {'excepcion_respaldo': [T['exigido']]}
        respuesta = confirmar(web, empresa, apertura, excepcion_respaldo=True, excepcion_motivo=MOTIVO, **nota)
        assert respuesta.status_code == 200, respuesta.content
        assert respuesta.json()['apertura']['asiento']['fecha'] == '2025-06-30'
        assert respuesta.json()['apertura']['excepcion_respaldo']['motivo'] == MOTIVO

    def test_validar_avisa_lo_que_confirmar_exige(self, web, empresa, cuentas):
        apertura = creada(web, empresa)
        mapeada(web, empresa, apertura, balance(cuentas))
        version = leer(web, f'{API}{apertura["id"]}/', empresa)['apertura']['version']
        cuerpo = accion(web, empresa, apertura, 'validar', version=version).json()
        assert cuerpo['valida'] is True
        assert cuerpo['advertencias'][-1] == {'codigo': 'sin_respaldo', 'texto': servicio.TEXTOS_VALIDACION['sin_respaldo']}
        assert 'el archivo de saldos importado no cuenta' in servicio.TEXTOS_VALIDACION['sin_respaldo']
        assert cuerpo['apertura']['excepcion_respaldo'] is None   # en preparación, siempre null


class TestAyudas:
    """Las ayudas compartidas (tests/ayudas_contables.py) confirman con un respaldo ficticio, salvo que se pida otra cosa."""

    def test_confirmar_sube_un_pdf_que_respaldos_acepta(self, empresa, cuentas):
        en_revision = ayudas.apertura_en_revision(empresa, cuadrada(cuentas))
        apertura, _ = ayudas.confirmar(empresa, en_revision)
        respaldos = en(empresa, lambda: list(RespaldoApertura.objects.filter(apertura=apertura).values_list(
            'nombre', 'tipo_mime', 'anulado_en')))
        assert respaldos == [('balance-firmado.pdf', 'application/pdf', None)]
        assert ayudas.PDF_RESPALDO.rstrip().endswith(b'%%EOF')
        assert evento_confirmada(empresa, apertura.pk).detalle['respaldos'] == 1

    def test_sin_respaldo_y_con_excepcion(self, empresa, cuentas):
        en_revision = ayudas.apertura_en_revision(empresa, cuadrada(cuentas))
        with pytest.raises(api.ErrorApi) as error:
            ayudas.confirmar(empresa, en_revision, respaldo=False)
        assert json.loads(error.value.respuesta().content)['errores'] == {'excepcion_respaldo': [T['exigido']]}
        apertura, _ = ayudas.confirmar(empresa, en_revision, excepcion=MOTIVO)
        assert en(empresa, RespaldoApertura.objects.count) == 0
        assert en(empresa, lambda: respaldo_exigido.excepcion_de(Apertura.objects.get(pk=apertura.pk)))['motivo'] == MOTIVO


# ---------------------------------------------------------------- marca «sin respaldo» de cobros y asientos manuales

@pytest.fixture
def cartera(empresa, cuentas):
    return ayudas.apertura_con_cartera(empresa, cuentas)


class TestMarcaDeCobros:

    def test_sin_archivo_ni_referencia(self, empresa, cartera):
        factura = cartera['facturas'][0]
        casos = {
            'nada': ayudas.aplicacion(empresa, factura, '10.00'),
            'nota': ayudas.aplicacion(empresa, factura, '10.00', nota='Lo cobró el vendedor en efectivo'),
            'espacios': ayudas.aplicacion(empresa, factura, '10.00', referencia='   '),
            'referencia': ayudas.aplicacion(empresa, factura, '10.00', referencia='TRF-0001'),
            'archivo': ayudas.aplicacion(empresa, factura, '10.00', archivo='privado/empresas/prueba/apertura/cobro.pdf',
                                         archivo_nombre='cobro.pdf', archivo_tipo='application/pdf', archivo_bytes=10,
                                         archivo_sha256='4' * 64),
        }
        marcas = {caso: respaldo_exigido.aplicacion_sin_respaldo(a) for caso, a in casos.items()}
        assert marcas == {'nada': True, 'nota': True, 'espacios': True, 'referencia': False, 'archivo': False}
        # La expresión de lista dice lo mismo que la función para lo que se guarda con leer_referencia (que nunca deja una
        # referencia de solo espacios: la deja vacía).
        with company_context(empresa):
            listadas = set(AplicacionAuxiliar.objects.filter(respaldo_exigido.SIN_RESPALDO_APLICACION)
                           .values_list('pk', flat=True))
        assert listadas == {casos['nada'].pk, casos['nota'].pk}


class TestMarcaDeAsientosManuales:

    def test_la_referencia_respalda_el_asiento_manual(self, empresa, cartera, cuentas):
        filas = [(cuentas['caja'], '25.00', 0), (cuentas['capital'], 0, '25.00')]
        sin, vacia, con = (ayudas.asiento_manual(empresa, filas) for _ in range(3))
        confirmado = ayudas.asiento_manual(empresa, filas, confirmado=True)   # sin referencia, también confirmado
        with company_context(empresa):   # la referencia del borrador (P6 la guarda en `hecho` al escribirlo)
            Contabilizacion.objects.filter(pk=vacia.pk).update(hecho={'concepto': 'Asiento manual de prueba', 'referencia': ''})
            Contabilizacion.objects.filter(pk=con.pk).update(hecho={'concepto': 'Asiento manual de prueba',
                                                                    'referencia': 'Acta 12/2026'})
            vacia.refresh_from_db()
            con.refresh_from_db()
        del_cobro = ayudas.expediente_de(empresa, ayudas.aplicacion(empresa, cartera['facturas'][0], '10.00'))
        marcas = [respaldo_exigido.expediente_sin_respaldo(e) for e in (sin, vacia, con, confirmado, del_cobro)]
        assert marcas == [True, True, False, True, None]
        with company_context(empresa):
            listadas = set(Contabilizacion.objects.filter(respaldo_exigido.SIN_RESPALDO_MANUAL).values_list('pk', flat=True))
        assert listadas == {sin.pk, vacia.pk, confirmado.pk}


class TestLeerReferencia:

    @pytest.mark.parametrize('escrita, leida, error', [
        (None, '', None),
        ('', '', None),
        ('  TRF   0001  ', 'TRF 0001', None),
        ('R' * 100, 'R' * 100, None),
        ('R' * 101, '', T['referencia']),
        (123, '', T['referencia']),
        ('TRF\x000001', '', servicio.TEXTOS['caracteres_de_control']),
    ])
    def test_la_referencia(self, escrita, leida, error):
        errores_ = api.Errores()
        datos = {} if escrita is None else {'referencia': escrita}
        assert respaldo_exigido.leer_referencia(datos, errores_) == leida
        assert dict(errores_) == ({} if error is None else {'referencia': [error]})

    def test_en_otro_campo(self):
        errores_ = api.Errores()
        assert respaldo_exigido.leer_referencia({'numero': 'X' * 101}, errores_, campo='numero') == ''
        assert dict(errores_) == {'numero': [T['referencia']]}
