"""«Numeración → Traer establecimientos del SRI» (core/configuracion/catastro_sri.py, piloto FPA_NUMERACION_PILOTO): consulta
de solo lectura al catastro público del SRI SIMULADA (nunca se llama al SRI real en las pruebas): respuesta buena, 204,
tiempo agotado, error de conexión, error HTTP, JSON ilegible, caché, solo el RUC de la empresa activa; lista con existentes y
cerrados; creación de los elegidos con su dirección y punto 001 (sin copiar el nombre comercial), auditoría y permisos."""
import pytest
import requests

from core.configuracion import catastro_sri as catastro
from core.configuracion import numeracion as nm
from core.pos.models import EmissionPoint, Establishment
from core.tenancy.models import ROLE_SELLER, AuditLog
from tests import helpers
from tests.test_emision_sri import dueno, empresa, leer, p12, web  # noqa: F401
from tests.test_puntos_por_usuario import centro, entrar, norte  # noqa: F401

pytestmark = pytest.mark.django_db
URL = '/configuracion/numeracion/'
SRI = URL + 'sri/'
SRI_JSON = URL + 'sri.json'
JSON = {'HTTP_ACCEPT': 'application/json'}

RESPUESTA = [
    {'numeroEstablecimiento': '001', 'nombreFantasiaComercial': 'SUPROHOSTING', 'tipoEstablecimiento': 'MAT',
     'direccionCompleta': 'GUAYAS / GUAYAQUIL / TARQUI / AV. FICTICIA 100', 'estado': 'ABIERTO', 'matriz': 'SI'},
    {'numeroEstablecimiento': '4', 'nombreFantasiaComercial': 'FACTURAPORAQUI', 'tipoEstablecimiento': 'LOC',
     'direccionCompleta': 'GUAYAS / GUAYAQUIL / XIMENA / CALLE FICTICIA 4', 'estado': 'ABIERTO', 'matriz': 'NO'},
    {'numeroEstablecimiento': '003', 'nombreFantasiaComercial': None, 'tipoEstablecimiento': 'LOC',
     'direccionCompleta': 'PICHINCHA / QUITO / CALLE CERRADA 3', 'estado': 'CERRADO', 'matriz': 'NO'},
    {'numeroEstablecimiento': '002', 'nombreFantasiaComercial': 'Ya existe', 'tipoEstablecimiento': 'LOC',
     'direccionCompleta': 'Otra dirección', 'estado': 'ABIERTO', 'matriz': 'NO'},
    {'numeroEstablecimiento': 'ABC', 'estado': 'ABIERTO'},   # código inválido: se descarta
]


class Respuesta:
    def __init__(self, status_code=200, datos=None, contenido=None):
        self.status_code = status_code
        self._datos = datos
        self.content = contenido if contenido is not None else (b'[]' if datos is None else b'x')

    def json(self):
        if self._datos is None:
            raise ValueError('no es JSON')
        return self._datos


@pytest.fixture
def piloto(settings, empresa):  # noqa: F811
    settings.FPA_NUMERACION_PILOTO = [empresa.ruc]
    return empresa


@pytest.fixture
def sri_simulado(monkeypatch):
    """Sustituye la única llamada de red. `sri.respuesta` puede ser una Respuesta o una excepción."""
    estado = type('SRI', (), {})()
    estado.respuesta, estado.llamadas = Respuesta(200, RESPUESTA), []

    def pedir(ruc):
        estado.llamadas.append(ruc)
        if isinstance(estado.respuesta, Exception):
            raise estado.respuesta
        return estado.respuesta
    monkeypatch.setattr(catastro, '_pedir', pedir)
    return estado


class TestConsulta:

    def test_respuesta_buena_normalizada_y_en_cache(self, sri_simulado):
        lista = catastro.consultar('0990000000001')
        assert [e['codigo'] for e in lista] == ['001', '002', '003', '004']
        cuatro = lista[3]
        assert cuatro == {'codigo': '004', 'nombre_comercial': 'FACTURAPORAQUI', 'tipo': 'LOC',
                          'direccion': 'GUAYAS / GUAYAQUIL / XIMENA / CALLE FICTICIA 4', 'estado': 'ABIERTO', 'abierto': True,
                          'matriz': False}
        assert lista[0]['matriz'] is True and lista[2]['abierto'] is False and lista[2]['nombre_comercial'] is None
        assert catastro.consultar('0990000000001') == lista and sri_simulado.llamadas == ['0990000000001']   # caché

    def test_204_sin_datos(self, sri_simulado):
        sri_simulado.respuesta = Respuesta(204, contenido=b'')
        assert catastro.consultar('0990000000001') == []

    @pytest.mark.parametrize('respuesta, codigo', [
        (requests.Timeout('lento'), 'sri_tiempo'), (requests.ConnectionError('caído'), 'sri_conexion'),
        (Respuesta(500, contenido=b'error'), 'sri_respuesta'), (Respuesta(200, contenido=b'<html>'), 'sri_formato'),
        (Respuesta(200, {'no': 'lista'}), 'sri_formato')])
    def test_errores_con_mensaje_claro_y_sin_cache(self, sri_simulado, respuesta, codigo):
        sri_simulado.respuesta = respuesta
        with pytest.raises(catastro.ErrorSRI) as error:
            catastro.consultar('0990000000001')
        assert error.value.codigo == codigo
        assert str(error.value) == catastro.MENSAJES[codigo].format(codigo=500)
        sri_simulado.respuesta = Respuesta(200, RESPUESTA)   # reintento: no quedó un error en caché
        assert len(catastro.consultar('0990000000001')) == 4

    @pytest.mark.parametrize('ruc', ['', '123', '09900000000011', '099000000000a'])
    def test_ruc_invalido_no_consulta(self, sri_simulado, ruc):
        with pytest.raises(catastro.ErrorSRI) as error:
            catastro.consultar(ruc)
        assert error.value.codigo == 'sri_ruc' and sri_simulado.llamadas == []

    def test_la_llamada_lleva_agente_de_navegador_y_tiempo_corto(self, monkeypatch):
        vista = {}

        def get(url, params=None, headers=None, timeout=None):
            vista.update(url=url, params=params, headers=headers, timeout=timeout)
            return Respuesta(204, contenido=b'')
        monkeypatch.setattr(catastro.requests, 'get', get)
        catastro._pedir('0990000000001')
        assert vista['url'] == catastro.URL_CATASTRO and vista['params'] == {'numeroRuc': '0990000000001'}
        assert vista['headers']['User-Agent'].startswith('Mozilla/5.0') and 0 < vista['timeout'] <= 10


class TestPantalla:

    def test_lista_con_existentes_y_cerrados(self, web, piloto, sri_simulado, centro, norte):  # noqa: F811
        r = web.get(SRI_JSON + '?ruc=0999999999001')   # otro RUC en la consulta: se ignora
        assert r.status_code == 200 and sri_simulado.llamadas == [piloto.ruc]
        filas = {e['codigo']: e for e in r.json()['establecimientos']}
        assert (filas['001']['existe'], filas['001']['marcado'], filas['001']['aviso']) == (True, False, catastro.MENSAJES['sri_existe'])
        assert (filas['002']['existe'], filas['002']['marcado']) == (True, False)
        assert (filas['003']['existe'], filas['003']['marcado'], filas['003']['aviso']) == (False, False, catastro.MENSAJES['sri_cerrado'])
        assert (filas['004']['existe'], filas['004']['marcado'], filas['004']['aviso']) == (False, True, None)
        html = web.get(SRI).content.decode()
        assert 'name="sri" value="004" id="fp-sri-004" checked' in html
        assert 'name="sri" value="003" id="fp-sri-003" aria-describedby' in html and catastro.MENSAJES['sri_cerrado'] in html
        assert 'value="001" id="fp-sri-001" disabled' in html and 'Crear los establecimientos marcados' in html

    def test_errores_y_sin_datos_en_pantalla(self, web, piloto, sri_simulado):  # noqa: F811
        sri_simulado.respuesta = requests.Timeout('lento')
        r = web.get(SRI_JSON)
        assert r.status_code == 502 and r.json() == {'ok': False, 'codigo': 'sri_tiempo', 'mensaje': catastro.MENSAJES['sri_tiempo'],
                                                     'reintentar': SRI_JSON}
        r = web.get(SRI)
        assert r.status_code == 502 and catastro.MENSAJES['sri_tiempo'] in r.content.decode() and 'Reintentar' in r.content.decode()
        sri_simulado.respuesta = Respuesta(204, contenido=b'')
        r = web.get(SRI_JSON)
        assert r.status_code == 200 and r.json()['establecimientos'] == [] and r.json()['mensaje'] == catastro.MENSAJES[
            'sri_sin_datos'].format(ruc=piloto.ruc)
        assert catastro.MENSAJES['sri_sin_datos'].format(ruc=piloto.ruc) in web.get(SRI).content.decode()

    def test_crear_los_elegidos(self, web, piloto, dueno, sri_simulado, centro, norte):  # noqa: F811
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': ['004', '003', '002']}, **JSON)
        assert r.status_code == 200, r.content
        assert r.json()['creados'] == ['003', '004'] and r.json()['ya_existian'] == ['002']
        assert r.json()['mensaje'] == (catastro.MENSAJES['sri_creados'].format(codigos='003, 004') + ' '
                                       + catastro.MENSAJES['sri_ya_existian'].format(codigos='002'))
        cuatro = leer(piloto, lambda: Establishment.objects.get(code='004'))
        # El nombre comercial del SRI no se copia (decisión del 01/12/2026): el RIDE sigue con el de la empresa hasta que
        # el usuario ponga uno en «Locales y puntos».
        assert (cuatro.address, cuatro.tradename, cuatro.name, cuatro.is_active) == (
            'GUAYAS / GUAYAQUIL / XIMENA / CALLE FICTICIA 4', '', '', True)
        tres = leer(piloto, lambda: Establishment.objects.get(code='003'))
        assert tres.tradename == '' and tres.address == 'PICHINCHA / QUITO / CALLE CERRADA 3'
        assert leer(piloto, lambda: sorted(EmissionPoint.objects.filter(establishment__code__in=['003', '004'])
                                           .values_list('establishment__code', 'code', 'is_default'))) == [
            ('003', '001', False), ('004', '001', False)]
        assert leer(piloto, lambda: Establishment.objects.get(code='002').tradename) == ''   # el existente no se toca
        detalles = list(AuditLog.objects.filter(action='billing_point_change', detail__origen='sri').order_by('pk')
                        .values_list('detail', 'user_id'))
        assert [(d.get('establecimiento'), d.get('punto'), d['accion'], u) for d, u in detalles] == [
            ('003', None, 'agregar', dueno.pk), (None, '003-001', 'agregar', dueno.pk),
            ('004', None, 'agregar', dueno.pk), (None, '004-001', 'agregar', dueno.pk)]
        tabla = r.json()['estado']['establecimientos']
        assert [e['codigo'] for e in tabla] == ['001', '002', '003', '004']
        assert tabla[3]['etiqueta'] == 'GUAYAS / GUAYAQUIL / XIMENA / CALLE FICTICIA 4' and tabla[3]['nombre_comercial'] is None
        assert sri_simulado.llamadas == [piloto.ruc]

    def test_rechazos_al_crear(self, web, piloto, sri_simulado, centro):  # noqa: F811
        r = web.post(URL, {'action': 'crear_desde_sri'}, **JSON)
        assert r.status_code == 400 and r.json()['mensaje'] == catastro.MENSAJES['sri_nada_elegido']
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': ['004', '009']}, **JSON)
        assert r.status_code == 400 and r.json()['mensaje'] == catastro.MENSAJES['sri_no_listado'].format(codigo='009')
        assert not leer(piloto, lambda: Establishment.objects.filter(code='004').exists())   # todo o nada
        sri_simulado.respuesta = requests.ConnectionError('caído')
        from django.core.cache import cache
        cache.clear()
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': ['004']}, **JSON)
        assert r.status_code == 502 and r.json()['codigo'] == 'sri_conexion'
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': ['004']})
        assert r.status_code == 302 and r['Location'] == SRI
        assert not leer(piloto, lambda: Establishment.objects.filter(code='004').exists())

    def test_la_lista_muestra_el_nombre_del_sri_solo_como_referencia(self, web, piloto, sri_simulado, centro):  # noqa: F811
        html = web.get(SRI).content.decode()
        assert 'Nombre comercial en el SRI: FACTURAPORAQUI' in html and 'no se copia' in html

    def test_envio_simultaneo_no_da_500(self, web, piloto, sri_simulado, centro, monkeypatch):  # noqa: F811
        from django.db import IntegrityError

        def choca(*args, **kwargs):   # otra transacción creó el mismo establecimiento (restricción única)
            raise IntegrityError('establecimiento_unico_por_empresa')
        monkeypatch.setattr(catastro, 'audit', choca)
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': '004'}, **JSON)
        assert r.status_code == 409 and r.json()['codigo'] == 'sri_concurrente'
        assert r.json()['mensaje'] == catastro.MENSAJES['sri_concurrente']
        assert not leer(piloto, lambda: Establishment.objects.filter(code='004').exists())

    def test_formulario_normal(self, web, piloto, sri_simulado, centro):  # noqa: F811
        r = web.post(URL, {'action': 'crear_desde_sri', 'sri': '004'})
        assert r.status_code == 302 and r['Location'] == URL
        assert catastro.MENSAJES['sri_creados'].format(codigos='004') in web.get(URL).content.decode()

    def test_fuera_del_piloto_y_permisos(self, settings, web, empresa, sri_simulado, centro):  # noqa: F811
        assert web.get(SRI_JSON).status_code == 404 and web.get(SRI).status_code == 302
        assert web.post(URL, {'action': 'crear_desde_sri', 'sri': '004'}, **JSON).status_code == 404
        settings.FPA_NUMERACION_PILOTO = [empresa.ruc]
        vendedor = entrar(helpers.crear_usuario('caja.sri', empresa, ROLE_SELLER), empresa)
        assert vendedor.get(SRI_JSON).status_code == 302
        assert vendedor.post(URL, {'action': 'crear_desde_sri', 'sri': '004'}, **JSON).status_code == 403
        assert sri_simulado.llamadas == [] and not leer(empresa, lambda: Establishment.objects.filter(code='004').exists())

    def test_cada_empresa_consulta_solo_su_ruc(self, settings, web, piloto, sri_simulado):  # noqa: F811
        otra = helpers.crear_empresa('OTRA')
        settings.FPA_NUMERACION_PILOTO = ['*']
        otro = entrar(helpers.crear_usuario('dueno.otra', otra), otra)
        web.get(SRI_JSON), otro.get(SRI_JSON + f'?ruc={piloto.ruc}')
        assert sri_simulado.llamadas == [piloto.ruc, otra.ruc]
        assert nm.URL_SRI_JSON == SRI_JSON
