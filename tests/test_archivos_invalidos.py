"""Archivos inválidos en las tres subidas del recorrido contable: importar el plan de cuentas, importar los saldos de la
apertura y los respaldos de la apertura (core/contabilidad/lectura_tabular.py, respaldos.py, importar_cuentas.py y
apertura_importar.py).

La orden pide que un archivo inválido muestre un error comprensible y conserve el formulario. En el servidor eso es, para
cada clase de archivo y cada ruta:

- 400 en JSON con el texto que dice la causa: en `error` con su `codigo`, como antes, y SIEMPRE en `errores.archivo`, que
  es donde la pantalla pinta el error de cada campo (los respaldos ya respondían así; las dos importaciones no);
- nada guardado: ni lote o respaldo, ni archivo en la carpeta privada de la empresa, ni evento, ni auditoría;
- la misma `clave` sirve después con un archivo bueno: la pantalla reintenta sin cambiarla.

Y los textos que no decían la causa: el XLSX que crece al abrirse y el XLS antiguo como respaldo, el texto en UTF-16, el
CSV separado por tabuladores o por barras (antes se aceptaba como una tabla de una columna), la celda que no cabe y el JSON
subido como tabla. Además, los topes de peso y de filas del lector se piden por llamada (los usará la importación de los
auxiliares). Las defensas del lector las prueba enteras tests/test_cuentas_importacion.py.

Y lo que encontró la revisión de este paquete (P9-R1 a P9-R7), cada caso con su prueba: el importe de 27 cifras o más, que
respondía 500 en vez de un error de su fila; el JPG cortado a medias, que se aceptaba como respaldo; la imagen de cientos
de megapíxeles, que respondía «no se puede leer» en vez de «demasiado grande»; y las tablas que el lector rechazaba de más
(VALIDAS: un tabulador dentro de un encabezado, un encabezado que es un JSON) o de menos (las barras con una coma en el
encabezado); el binario de valores de 16 bits, que se tomaba por un texto en UTF-16; y la tabla que no empieza en la
primera fila de la hoja que se ve (un título encima, la línea `sep=`, la primera hoja oculta), que respondía 200 con un lote
que no servía. Datos ficticios."""
import functools
import io
import os
import random
import struct
import zipfile
from decimal import Decimal
from types import SimpleNamespace

import openpyxl
import pytest
from django.conf import settings as configuracion
from PIL import Image

from core.adjuntos import archivos as adjuntos
from core.contabilidad import api, apertura as servicio, apertura_importar, importar_cuentas, lectura_tabular, respaldos
from core.contabilidad.models import Cuenta, ImportacionApertura, ImportacionCuentas, LineaApertura, RespaldoApertura
from core.tenancy.models import AuditLog
from tests import ayudas_contables as ayudas
from tests import helpers
from tests.test_apertura_importar import (PDF, imagen, png_por_trozos, png_sin_imagen, saldos_con_entidad,
                                          subir as subir_saldos, subir_respaldo)
from tests.test_apertura_preparar import (creada, en, enviar, errores, eventos, leer, linea, mapear,
                                          API as API_APERTURA)
from tests.test_cuentas_importacion import csv_de, partes_de, retocar, subir as subir_plan, xlsx_con, xlsx_de

pytestmark = pytest.mark.django_db

MB = lectura_tabular.MB
ENCABEZADOS = ('Código', 'Nombre', 'Debe', 'Haber')
TABLA = (ENCABEZADOS, ('1.1.01', 'Caja', '100.00', ''), ('3.1.01', 'Capital social', '', '100.00'))
EN_TEXTO = 'Código;Nombre;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n3.1.01;Capital social;;100,00\r\n'
SIN_TILDES = 'Codigo;Nombre;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n'
XLS = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 64   # la firma de un XLS (o DOC) de antes de 2007


# ---------------------------------------------------------------- archivos de prueba

@functools.lru_cache(maxsize=None)
def libro_que_crece():
    """Un XLSX válido, de los que salen de una hoja de cálculo, que pesa menos de 2 MB y ocupa más de 20 MB al abrirlo: una
    hoja de 60 000 filas con textos repetidos (se comprimen muy bien)."""
    libro = openpyxl.Workbook(write_only=True)
    hoja = libro.create_sheet()
    for n in range(60000):
        hoja.append([f'1.1.{n:05d}', 'Cuenta de respaldo con un nombre largo ' * 3, n, n * 2, 'observación ' * 6])
    salida = io.BytesIO()
    libro.save(salida)
    datos = salida.getvalue()
    with zipfile.ZipFile(io.BytesIO(datos)) as comprimido:
        assert sum(parte.file_size for parte in comprimido.infolist()) > lectura_tabular.MAX_DESCOMPRIMIDO
    assert len(datos) < lectura_tabular.MAX_BYTES
    return datos


@functools.lru_cache(maxsize=None)
def tabla_con_demasiado_texto(filas_de_mas=1):
    """Un XLSX de pocos kilobytes cuya tabla trae más texto del que cabe en un archivo de 2 MB (40 columnas de 300
    caracteres); con `filas_de_mas=0`, justo el que cabe."""
    columnas, celda = lectura_tabular.MAX_COLUMNAS, 'N' * lectura_tabular.CELDA_MAX
    caben = lectura_tabular.MAX_CARACTERES // (columnas * len(celda))
    return xlsx_de(['Código', 'Nombre', *(f'Columna {n}' for n in range(3, columnas + 1))],
                   *([[celda] * columnas] * (caben + filas_de_mas)))


@functools.lru_cache(maxsize=None)
def foto(lado=300, **opciones):
    """Un JPG como el de una cámara: ruido, que no se comprime (decenas de KB). `opciones`: las de Pillow al guardarlo."""
    lienzo = Image.frombytes('RGB', (lado, lado), random.Random(7).randbytes(lado * lado * 3))
    salida = io.BytesIO()
    lienzo.save(salida, 'JPEG', **{'quality': 85, **opciones})
    return salida.getvalue()


def cortado(datos, por_ciento):
    """El archivo que se quedó a medias al descargarlo o al subirlo: su primer `por_ciento` %."""
    return datos[:len(datos) * por_ciento // 100]


def fotos_enteras():
    """JPG enteros de las formas que escriben las cámaras y los programas; Pillow decodifica cada uno hasta el final."""
    con_reinicios = foto(restart_marker_blocks=4)
    datos = con_reinicios.index(b'\xff\xda')      # donde empiezan los datos comprimidos
    tabla = foto().index(b'\xff\xdb')             # la primera tabla, detrás de la cabecera
    return {
        'normal': foto(),
        'progresivo': foto(progressive=True),                      # varios barridos, cada uno con sus datos
        'con_reinicios': con_reinicios,                            # marcas FF D0 a FF D7 dentro de los datos
        # una marca puede llevar delante más de un FF, también las de reinicio
        'con_relleno': con_reinicios[:2] + b'\xff' * 3 + con_reinicios[2:datos] + con_reinicios[datos:].replace(
            b'\xff\xd0', b'\xff\xff\xff\xd0'),
        # otro JPEG dentro de un segmento, como la miniatura que guarda la cámara: su final no es el de la foto
        'con_miniatura': foto()[:2] + b'\xff\xe1' + (len(imagen('JPEG')) + 2).to_bytes(2, 'big') + imagen('JPEG') + foto()[2:],
        'con_bytes_sueltos': foto()[:tabla] + b'\x00\x00\x00' + foto()[tabla:],    # entre dos segmentos: se saltan
        'con_tablas_que_terminan_en_ff': foto(900, quality=1),     # el segmento acaba en FF y la marca siguiente empieza por FF
        'con_algo_detras': foto() + b'MotionPhoto_Data' + b'\x00\xff\xda\x12' * 5000,   # la foto en movimiento de un celular
    }


def png_que_declara(ancho, alto):
    """Un PNG de pocos bytes cuya cabecera declara `ancho` × `alto` píxeles (lo demás es el PNG de 4×4 de siempre)."""
    return png_por_trozos(lambda trozos: [(tipo, struct.pack('>II', ancho, alto) + datos[8:] if tipo == b'IHDR' else datos)
                                          for tipo, datos in trozos])


def jpg_que_declara(ancho, alto):
    """Lo mismo con un JPG: las medidas van en su segmento de marco (SOF0), detrás de la precisión."""
    datos = bytearray(foto(64))
    marco = datos.index(b'\xff\xc0')
    datos[marco + 5:marco + 9] = struct.pack('>HH', alto, ancho)
    return bytes(datos)


def libro_de(preparar):
    """Un XLSX que `preparar` escribe en un libro nuevo de openpyxl."""
    libro = openpyxl.Workbook()
    preparar(libro)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def xlsx_con_titulo():
    """Los saldos de siempre debajo de un título que ocupa las cuatro columnas combinadas, como los exporta un sistema."""
    def preparar(libro):
        libro.active.append(('Balance de comprobación al 31/12/2025',))
        libro.active.merge_cells('A1:D1')
        for fila in TABLA:
            libro.active.append(fila)
    return libro_de(preparar)


def xlsx_con_la_primera_hoja_oculta(todas=False):
    """Un libro con una hoja oculta de trabajo delante de la de los saldos, que es la que se ve al abrirlo. `todas`:
    también la segunda oculta (una hoja de cálculo no lo guarda así: se retoca el libro)."""
    def preparar(libro):
        libro.active.title = 'Interno'
        for fila in (('Interno', 'No tocar'), ('x', 'y')):
            libro.active.append(fila)
        libro.active.sheet_state = 'hidden'
        saldos = libro.create_sheet('Saldos')
        for fila in TABLA:
            saldos.append(fila)
        libro.active = saldos
    datos = libro_de(preparar)
    if todas:
        partes = partes_de(datos)
        retocar(partes, 'xl/workbook.xml', 'sheetId="2" state="visible"', 'sheetId="2" state="hidden"')
        datos = xlsx_con(partes)
    return datos


NO_ES_UN_LIBRO = {'saldos.csv': EN_TEXTO.encode()}                                       # un ZIP cualquiera
DE_WORD = {'[Content_Types].xml': b'<Types/>', 'word/document.xml': b'<w:document/>'}   # un DOCX también es un ZIP


# clase de archivo → (contenido, caso del lector, `codigo` de la respuesta, datos de su texto). Los casos son los de
# lectura_tabular.TEXTOS; el texto de cada uno lo da la importación (el plan habla de cuentas; la apertura, de saldos).
TABLAS = {
    'vacio': lambda: (b'', 'vacio', 'formato', {}),
    'solo_saltos_de_linea': lambda: (b'\r\n\r\n', 'vacio', 'formato', {}),
    'solo_encabezados': lambda: (csv_de(ENCABEZADOS), 'sin_filas', 'formato', {}),
    # otro tipo de archivo
    'pdf': lambda: (PDF, 'formato', 'formato', {}),
    'imagen_png': lambda: (imagen('PNG'), 'formato', 'formato', {}),
    'pagina_html': lambda: (b'<html><body><table><tr><td>1</td></tr></table></body></html>', 'formato', 'formato', {}),
    'json': lambda: (b'{"cuentas": [{"codigo": "1.1.01", "nombre": "Caja"}]}', 'formato', 'formato', {}),
    'json_por_lineas': lambda: (b'{"codigo": "1.1.01", "debe": 100}\n{"codigo": "3.1.01", "haber": 100}\n', 'formato',
                                'formato', {}),
    'xls_antiguo': lambda: (XLS, 'xls', 'formato', {}),
    'zip_que_no_es_un_libro': lambda: (xlsx_con(NO_ES_UN_LIBRO), 'formato', 'formato', {}),
    'documento_de_word': lambda: (xlsx_con(DE_WORD), 'formato', 'formato', {}),
    # dañado
    'xlsx_cortado': lambda: (xlsx_de(*TABLA)[:len(xlsx_de(*TABLA)) // 2], 'formato', 'formato', {}),
    'xlsx_con_entidades_xml': lambda: (saldos_con_entidad(), 'xlsx_declaraciones', 'formato', {}),
    'csv_con_comillas_sin_cerrar': lambda: (b'Codigo;Nombre;Debe;Haber\r\n1.1.01;"Caja;100,00;\r\n3.1.01;Capital;;100,00\r\n',
                                            'comillas', 'formato', {'fila': 2}),
    # una celda que el lector de CSV no llega a leer: un texto enorme, o unas comillas sin cerrar con mucho archivo detrás
    'csv_con_una_celda_enorme': lambda: (b'Codigo;Nombre;Debe;Haber\r\n1.1.01;' + b'x' * 200_000 + b';100,00;\r\n',
                                         'celda_larga', 'formato', {'fila': 2}),
    'csv_con_comillas_sin_cerrar_y_mucho_detras': lambda: (
        b'Codigo;Nombre;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n1.1.02;"Bancos;50,00;\r\n'
        + b''.join(b'9.%05d;Cuenta de relleno;1,00;\r\n' % n for n in range(6000)), 'celda_larga', 'formato', {'fila': 3}),
    # otra codificación
    'csv_en_windows_1252': lambda: (EN_TEXTO.encode('cp1252'), 'codificacion', 'formato', {}),
    'csv_en_utf16_con_bom': lambda: (EN_TEXTO.encode('utf-16'), 'codificacion', 'formato', {}),
    'csv_en_utf16_sin_bom': lambda: (EN_TEXTO.encode('utf-16-le'), 'codificacion', 'formato', {}),
    'csv_en_utf16_sin_bom_ni_tildes': lambda: (SIN_TILDES.encode('utf-16-be'), 'codificacion', 'formato', {}),
    'texto_unicode_de_la_hoja_de_calculo': lambda: (EN_TEXTO.replace(';', '\t').encode('utf-16'), 'codificacion',
                                                    'formato', {}),
    'csv_con_un_nul': lambda: (b'Codigo;Nombre;Debe;Haber\r\n1.1.01;Ca\x00ja;100,00;\r\n', 'formato', 'formato', {}),
    # otro separador
    'csv_con_tabuladores': lambda: (EN_TEXTO.replace(';', '\t').encode(), 'separador', 'formato',
                                    {'separador': 'tabuladores'}),
    'csv_con_tabuladores_y_comas_en_el_encabezado': lambda: (
        'Código\tNombre, detalle\tDebe\tHaber\r\n1.1.01\tCaja, bancos\t100,00\t\r\n'.encode(), 'separador', 'formato',
        {'separador': 'tabuladores'}),
    'csv_con_barras': lambda: (EN_TEXTO.replace(';', '|').encode(), 'separador', 'formato',
                               {'separador': 'barras verticales (|)'}),
    'csv_con_barras_y_comas_en_el_encabezado': lambda: (
        'Código|Nombre, detalle|Debe|Haber\r\n1.1.01|Caja|100.00|\r\n'.encode(), 'separador', 'formato',
        {'separador': 'barras verticales (|)'}),
    # la tabla no empieza en la primera fila: encima trae un título, que es como exportan el balance de comprobación casi
    # todos los sistemas, o la línea con que la hoja de cálculo dice el separador (antes, 200 con un lote de una columna)
    'titulo_sobre_la_tabla': lambda: (('Balance de comprobación;;;\r\n' + EN_TEXTO).encode(), 'titulo', 'formato',
                                      {'titulo': 'Balance de comprobación'}),
    'titulo_de_varias_filas_sobre_la_tabla': lambda: (
        ('EMPRESA DEMOSTRACIÓN S.A.;;;\r\nBalance de comprobación;;;\r\nAl 31/12/2025;;;\r\n;;;\r\n' + EN_TEXTO).encode(),
        'titulo', 'formato', {'titulo': 'EMPRESA DEMOSTRACIÓN S.A.'}),
    'xlsx_con_el_titulo_en_celdas_combinadas': lambda: (xlsx_con_titulo(), 'titulo', 'formato',
                                                        {'titulo': 'Balance de comprobación al 31/12/2025'}),
    'linea_sep_de_la_hoja_de_calculo': lambda: (b'sep=;\r\n' + SIN_TILDES.encode(), 'titulo', 'formato', {'titulo': 'sep='}),
    # demasiado grande
    'pesa_mas_de_2_mb': lambda: (csv_de(*TABLA) + b'\r\n' * MB, 'archivo_grande', 'archivo_grande', {}),
    'xlsx_que_crece_al_abrirse': lambda: (libro_que_crece(), 'descomprimido', 'archivo_grande', {}),
    'tabla_con_demasiado_texto': lambda: (tabla_con_demasiado_texto(), 'demasiado_texto', 'archivo_grande', {}),
    'mas_de_5000_filas': lambda: (csv_de(ENCABEZADOS, *((f'9.{n:05d}', f'Cuenta {n}', '1.00', '') for n in range(5001))),
                                  'demasiadas_filas', 'demasiadas_filas', {}),
    'mas_de_40_columnas': lambda: (csv_de([f'c{n}' for n in range(41)], ['1'] * 41), 'demasiadas_columnas', 'formato', {}),
}


# Tablas que sí son un CSV o un XLSX y se parecen a las de arriba: clase → (contenido, encabezados que se leen). Las
# detecciones del lector no las alcanzan: se aceptan, como antes de que existieran.
VALIDAS = {
    # un tabulador dentro de una celda del encabezado de una tabla bien separada por `;` es parte de su texto
    'tabulador_dentro_de_un_encabezado': lambda: ('Código;Nombre\tcompleto;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n'.encode(),
                                                  ['Código', 'Nombre completo', 'Debe', 'Haber']),
    # la primera celda es un JSON bien formado, pero el archivo es un CSV: detrás viene el separador, no el fin de la línea
    'primer_encabezado_que_es_un_json': lambda: ('[1];Nombre;Debe;Haber\r\n1.1.01;Caja;100,00;\r\n'.encode(),
                                                 ['[1]', 'Nombre', 'Debe', 'Haber']),
    # la primera hoja del libro está oculta: se lee la primera que el usuario ve (se leía la oculta)
    'xlsx_con_la_primera_hoja_oculta': lambda: (xlsx_con_la_primera_hoja_oculta(), list(ENCABEZADOS)),
}


# ---------------------------------------------------------------- ayudas

def archivos_de(empresa):
    """Los archivos que hay en la carpeta privada de la empresa, con su ruta dentro de ella."""
    raiz = os.path.join(configuracion.MEDIA_ROOT, 'privado', 'empresas', str(empresa.uuid))
    return sorted(os.path.relpath(os.path.join(carpeta, nombre), raiz)
                  for carpeta, _, nombres in os.walk(raiz) for nombre in nombres)


def auditadas(empresa):
    return AuditLog.objects.filter(company=empresa).count()


def negativa(lector, *args, **kwargs):
    with pytest.raises(api.ErrorApi) as error:
        lector(*args, **kwargs)
    return error.value


@pytest.fixture
def web(client, empresa, admin):
    ayudas.plan_minimo(empresa)
    helpers.iniciar_sesion(client, admin, empresa=empresa)
    return client


@pytest.fixture(params=['plan', 'saldos'])
def importacion(request, web, empresa):
    """Cada una de las dos importaciones, con lo que las distingue: su ruta, sus textos, un archivo bueno y el rastro que
    deja en la empresa (lotes, archivos guardados, eventos de la apertura y su versión, auditoría)."""
    if request.param == 'plan':
        return SimpleNamespace(
            textos=importar_cuentas.TEXTOS, bueno=csv_de(('Código', 'Nombre'), ('7', 'Cuentas de orden')),
            subir=lambda contenido, clave: subir_plan(web, empresa, contenido, clave=clave),
            rastro=lambda: (en(empresa, ImportacionCuentas.objects.count), archivos_de(empresa), auditadas(empresa)))
    abierta = creada(web, empresa)
    return SimpleNamespace(
        textos={**lectura_tabular.TEXTOS, **apertura_importar.TEXTOS_LECTOR}, bueno=csv_de(*TABLA),
        subir=lambda contenido, clave: subir_saldos(web, empresa, abierta['id'], contenido, clave=clave),
        rastro=lambda: (en(empresa, ImportacionApertura.objects.count), archivos_de(empresa), auditadas(empresa),
                        eventos(empresa, abierta['id']),
                        leer(web, f'{API_APERTURA}{abierta["id"]}/', empresa)['apertura']['version']))


# ---------------------------------------------------------------- importar el plan y los saldos

class TestTablaInvalida:

    @pytest.mark.parametrize('clase', list(TABLAS))
    def test_dice_la_causa_en_el_campo_del_archivo_y_no_guarda_nada(self, importacion, clase):
        contenido, caso, codigo, datos = TABLAS[clase]()
        texto = importacion.textos[caso].format(**datos) if datos else importacion.textos[caso]
        antes = importacion.rastro()
        respuesta = importacion.subir(contenido, 'archivo-invalido-0001')
        assert respuesta.status_code == 400, respuesta.content[:300]
        assert respuesta['Content-Type'] == 'application/json'
        # el texto de siempre con su código y, además, en el campo del archivo: una sola regla para la pantalla
        assert respuesta.json() == {'error': texto, 'codigo': codigo, 'errores': {'archivo': [texto]}}
        assert importacion.rastro() == antes   # ni lote, ni archivo en el disco, ni evento, ni auditoría
        # la misma clave vale para reintentar con un archivo bueno
        buena = importacion.subir(importacion.bueno, 'archivo-invalido-0001')
        assert buena.status_code == 200, buena.content[:300]
        assert buena.json()['repetido'] is False and buena.json()['lote']['estado'] == 'vista_previa'
        lotes, archivos = importacion.rastro()[:2]
        assert (lotes, len(archivos)) == (antes[0] + 1, len(antes[1]) + 1)

    @pytest.mark.parametrize('clase', list(VALIDAS))
    def test_la_tabla_que_se_les_parece_se_acepta(self, importacion, clase):
        contenido, encabezados = VALIDAS[clase]()
        respuesta = importacion.subir(contenido, 'tabla-que-vale-0001')
        assert respuesta.status_code == 200, respuesta.content[:300]
        lote = respuesta.json()['lote']
        assert (lote['estado'], lote['encabezados']) == ('vista_previa', encabezados)

    def test_los_textos_dicen_la_causa(self):
        """Lo que cada texto nuevo le dice al usuario, con los del lector común (las dos importaciones no los cambian)."""
        for textos in (lectura_tabular.TEXTOS, importar_cuentas.TEXTOS,
                       {**lectura_tabular.TEXTOS, **apertura_importar.TEXTOS_LECTOR}):
            assert 'tabuladores' in textos['separador'].format(separador='tabuladores') and 'XLSX' in textos['separador']
            assert 'fila 7' in textos['celda_larga'].format(fila=7) and 'comillas' in textos['celda_larga']
            assert 'UTF-8' in textos['codificacion']
            assert '«Balance 2025»' in textos['titulo'].format(titulo='Balance 2025') and 'encabezados' in textos['titulo']
        assert set(lectura_tabular.CASOS) <= set(importar_cuentas.TEXTOS)


class TestSeparadorYJson:
    """Solo se rechaza lo que no es una tabla separada por `;` o `,`: lo demás se sigue leyendo como antes."""

    def test_tabuladores_y_barras(self):
        for contenido, separador in (('Código\tNombre\r\n1\tActivo\r\n', 'tabuladores'),
                                     ('\r\n\r\nCódigo\tNombre\r\n1\tActivo\r\n', 'tabuladores'),   # tras filas en blanco
                                     ('Código|Nombre\r\n1|Activo\r\n', 'barras verticales (|)'),
                                     # con una coma o un punto y coma en el encabezado, que lo parten en dos celdas
                                     ('Código|Nombre, detalle|Debe|Haber\r\n1|Caja|1.00|\r\n', 'barras verticales (|)'),
                                     ('Código|Nombre; detalle|Debe\r\n1|Caja|1.00\r\n', 'barras verticales (|)'),
                                     ('Código\tNombre; detalle\tDebe\r\n1\tCaja\t1.00\r\n', 'tabuladores')):
            error = negativa(lectura_tabular.leer, contenido.encode())
            assert (error.codigo, str(error)) == ('formato', lectura_tabular.TEXTOS['separador'].format(separador=separador))
            assert error.errores == {'archivo': [str(error)]}
        # un tabulador al borde de una celda es un espacio de más; una barra en una tabla de varias columnas, un texto;
        # y una tabla de una sola columna sin tabuladores ni barras se lee (le faltarán columnas al elegirlas)
        assert lectura_tabular.leer('Código\t;Nombre\r\n1;Activo\r\n'.encode())[1] == ['Código', 'Nombre']
        assert lectura_tabular.leer('Código;Debe|Haber\r\n1;2\r\n'.encode())[1] == ['Código', 'Debe|Haber']
        # el tabulador o la barra solo son el separador si parten el encabezado en más columnas que el `;` o la `,`
        assert lectura_tabular.leer('Código;Nombre\tcompleto;Debe;Haber\r\n1;Caja;1,00;\r\n'.encode())[1] == [
            'Código', 'Nombre completo', 'Debe', 'Haber']
        assert lectura_tabular.leer('Código,Nombre\tcompleto\tde la cuenta,Debe,Haber\r\n1,Caja,1.00,\r\n'.encode())[1] == [
            'Código', 'Nombre completo de la cuenta', 'Debe', 'Haber']
        assert lectura_tabular.leer('Código Nombre\r\n1 Activo\r\n'.encode())[1] == ['Código Nombre']
        # en los datos no se mira: un nombre con un tabulador dentro se lee con un espacio
        assert lectura_tabular.leer('Código;Nombre\r\n1;Caja\tchica\r\n'.encode())[2][0]['c'] == ['1', 'Caja chica']

    def test_un_json_no_es_una_tabla(self):
        for contenido in (b'{"codigo": "1"}', b'[{"codigo": "1"}, {"codigo": "2"}]', b'\xef\xbb\xbf  [1, 2, 3]\n',
                          b'[' * 100_000, b'[1, 2, 3]  \t \r\n', b'{"codigo": "1"}\n{"codigo": "2"}\n',
                          b'{\n  "cuentas": [\n    {"codigo": "1.1.01"}\n  ]\n}\n', b'[1]\r\n1\r\n'):
            error = negativa(lectura_tabular.leer, contenido)
            assert (error.codigo, str(error)) == ('formato', lectura_tabular.TEXTOS['formato']), contenido[:20]
        # lo que empieza por un corchete o una llave y no es JSON sigue siendo un CSV
        assert lectura_tabular.leer('[Código];[Nombre]\r\n1;Activo\r\n'.encode())[1] == ['[Código]', '[Nombre]']
        assert lectura_tabular.leer('{Código};Nombre\r\n1;Activo\r\n'.encode())[1] == ['{Código}', 'Nombre']
        # y lo que empieza por un JSON que no ocupa su línea, también: es la primera celda de la fila de encabezados
        for contenido, encabezados in (('[1];Nombre\r\n1;Activo\r\n', ['[1]', 'Nombre']),
                                       ('{};Nombre\r\n1;Activo\r\n', ['{}', 'Nombre']),
                                       ('["Código"];Nombre\r\n1;Activo\r\n', ['["Código"]', 'Nombre']),
                                       ('[2025],Nombre\r\n1,Activo\r\n', ['[2025]', 'Nombre']),
                                       ('[1] \t;Nombre\r\n1;Activo\r\n', ['[1]', 'Nombre'])):
            assert lectura_tabular.leer(contenido.encode())[1] == encabezados, contenido

    def test_utf16_solo_si_lo_parece(self):
        assert lectura_tabular.es_utf16(EN_TEXTO.encode('utf-16')) and lectura_tabular.es_utf16(EN_TEXTO.encode('utf-16-be'))
        assert lectura_tabular.es_utf16(SIN_TILDES.encode('utf-16-le'))
        for contenido in (b'', EN_TEXTO.encode(), EN_TEXTO.encode('cp1252'), b'\x00' * 64, imagen('PNG'), PDF,
                          b'\xff\xfe' + imagen('PNG'), b'Codigo;Nombre\r\n1;Ca\x00ja\r\n'):
            assert not lectura_tabular.es_utf16(contenido), contenido[:20]
        # un binario con ceros sigue siendo «no se pudo leer», no «otra codificación»
        error = negativa(lectura_tabular.leer, b'\x01\x02\x00\x00\xff\xfe\x00\x03' * 8)
        assert str(error) == lectura_tabular.TEXTOS['formato']
        # también el de valores de 16 bits, que trae un NUL cada dos bytes como el texto: sus valores pequeños serían
        # caracteres de control, que un texto no lleva. Como respaldo, tampoco es «un texto en UTF-16»
        valores = b''.join(struct.pack('<H', n % 200 + 1) for n in range(3000))
        sonido = (b'RIFF' + struct.pack('<I', 4036) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, 8000, 16000, 2, 16)
                  + b'data' + struct.pack('<I', 4000) + b''.join(struct.pack('<h', n * 7 % 90) for n in range(2000)))
        for contenido in (valores, sonido):
            assert not lectura_tabular.es_utf16(contenido), contenido[:20]
            assert str(negativa(lectura_tabular.leer, contenido)) == lectura_tabular.TEXTOS['formato']
            with pytest.raises(respaldos.ArchivoInvalido) as error:
                respaldos.validar('balance.csv', contenido)
            assert 'ninguno de ellos' in str(error.value)
        # y sigue siéndolo el texto con rayas, comillas tipográficas o el euro: su byte bajo cae entre los de control
        # (U+2013 es 13 20), pero el carácter no lo es
        tipografico = EN_TEXTO + '1.1.02;Caja – “chica” ’25 — €;50,00;\r\n'
        for codificacion in ('utf-16', 'utf-16-le', 'utf-16-be'):
            assert lectura_tabular.es_utf16(tipografico.encode(codificacion)), codificacion
            assert str(negativa(lectura_tabular.leer, tipografico.encode(codificacion))) == lectura_tabular.TEXTOS['codificacion']


class TestDondeEmpiezaLaTabla:
    """La fila de encabezados es la primera con contenido de la primera hoja que se ve. Si encima hay un título, o la hoja
    que se ve no es la primera, la subida terminaba bien con una tabla de una sola columna (o con la de la hoja oculta) y
    la pantalla pedía elegir columnas que no existen."""

    def test_un_titulo_encima_de_la_tabla(self):
        largo = 'Balance de comprobación de la empresa de demostración al 31 de diciembre de 2025'
        for contenido, titulo in ((('Balance 2025;;;\r\n' + EN_TEXTO).encode(), 'Balance 2025'),
                                  (('Balance 2025\r\n\r\n' + EN_TEXTO).encode(), 'Balance 2025'),           # sin celdas vacías
                                  (('Balance 2025,,,\r\n' + EN_TEXTO.replace(',', '.').replace(';', ',')).encode(), 'Balance 2025'),
                                  (('Empresa\r\nBalance\r\nAl 31/12/2025\r\n' + EN_TEXTO).encode(), 'Empresa'),
                                  ((largo + '\r\n' + EN_TEXTO).encode(), largo[:60]),
                                  (b'sep=;\r\n' + EN_TEXTO.encode(), 'sep='), (xlsx_con_titulo(), 'Balance de comprobación al 31/12/2025'),
                                  (xlsx_de(('Saldos {iniciales}',), *TABLA), 'Saldos {iniciales}')):
            error = negativa(lectura_tabular.leer, contenido)
            assert (error.codigo, str(error)) == ('formato', lectura_tabular.TEXTOS['titulo'].format(titulo=titulo))
            assert error.errores == {'archivo': [str(error)]}
        # una tabla de una sola columna se lee, y en la de varias una fila con celdas de más se marca: como antes
        assert lectura_tabular.leer(b'Codigo\r\n1\r\n2\r\n')[1:] == (['Codigo'], [{'n': 2, 'c': ['1']}, {'n': 3, 'c': ['2']}])
        assert lectura_tabular.leer(b'Codigo;Nombre\r\n1;Caja;sobra\r\n')[2] == [{'n': 2, 'c': ['1', 'Caja'], 's': True}]
        # el título va al principio: una celda de más lejos de él, en una tabla de una columna, es una celda que sobra
        lejos = b'Codigo\r\n' + b'1\r\n' * lectura_tabular.FILAS_DE_TITULO + b'2;sobra\r\n'
        assert lectura_tabular.leer(lejos)[2][-1] == {'n': lectura_tabular.FILAS_DE_TITULO + 2, 'c': ['2'], 's': True}
        assert negativa(lectura_tabular.leer, lejos.replace(b'1\r\n', b'', 1)).caso == 'titulo'

    def test_la_primera_hoja_que_se_ve(self):
        assert lectura_tabular.leer(xlsx_con_la_primera_hoja_oculta())[1:] == lectura_tabular.leer(xlsx_de(*TABLA))[1:]
        # con todas ocultas se lee la primera, como antes; y una oculta detrás de la que se ve no cambia nada
        assert lectura_tabular.leer(xlsx_con_la_primera_hoja_oculta(todas=True))[1] == ['Interno', 'No tocar']
        partes = partes_de(xlsx_de(*TABLA, otra_hoja=(('Interno', 'No tocar'), ('x', 'y'))))
        retocar(partes, 'xl/workbook.xml', 'sheetId="2" state="visible"', 'sheetId="2" state="veryHidden"')
        assert lectura_tabular.leer(xlsx_con(partes))[1] == list(ENCABEZADOS)
        # como respaldo, el libro vale con la hoja oculta: no se leen sus celdas
        assert respaldos.validar('balance.xlsx', xlsx_con_la_primera_hoja_oculta())[1] == respaldos.TIPOS[respaldos.XLSX]


# ---------------------------------------------------------------- topes por llamada

class TestTopesPorLlamada:
    """`leer(datos, textos, max_bytes=…, max_filas=…)`: cada importación pide su peso y sus filas; sin pedirlos valen los de
    siempre (2 MB y 5 000 filas), que son los del plan de cuentas y los saldos."""

    def test_filas(self):
        datos = csv_de(*TABLA)   # dos filas de datos
        assert len(lectura_tabular.leer(datos, max_filas=2)[2]) == 2
        error = negativa(lectura_tabular.leer, datos, max_filas=1)
        assert (error.codigo, str(error)) == ('demasiadas_filas',
                                              'El archivo tiene más de 1 filas: divídelo e impórtalo por partes.')
        assert error.errores == {'archivo': [str(error)]}
        # por encima del tope de siempre
        muchas = csv_de(ENCABEZADOS, *((f'9.{n:05d}', f'Auxiliar {n}', '1.00', '') for n in range(5001)))
        assert negativa(lectura_tabular.leer, muchas).codigo == 'demasiadas_filas'
        assert len(lectura_tabular.leer(muchas, max_filas=20_000)[2]) == 5001
        error = negativa(lectura_tabular.leer, muchas, max_filas=5_000)
        assert str(error) == lectura_tabular.TEXTOS['demasiadas_filas'] and '5 000' in str(error)

    def test_peso(self):
        datos = csv_de(*TABLA) + b'\r\n' * MB   # algo más de 2 MB
        assert negativa(lectura_tabular.leer, datos).codigo == 'archivo_grande'
        assert len(lectura_tabular.leer(datos, max_bytes=5 * MB)[2]) == 2
        error = negativa(lectura_tabular.leer, datos, max_bytes=MB + MB // 2)
        assert (error.codigo, str(error)) == ('archivo_grande',
                                              'El archivo pesa más de 1,5 MB: deja solo la hoja de la tabla o divídelo.')
        assert error.errores == {'archivo': [str(error)]}

    def test_el_texto_que_se_guarda_sigue_al_peso(self):
        """El tope del texto de la tabla es lo que cabe en el archivo más grande que se acepta: con otro peso, otro tope."""
        pasada, justa = tabla_con_demasiado_texto(), tabla_con_demasiado_texto(0)
        assert negativa(lectura_tabular.leer, pasada).codigo == 'archivo_grande'
        assert len(lectura_tabular.leer(pasada, max_bytes=5 * MB)[2]) == len(lectura_tabular.leer(justa)[2]) + 1
        error = negativa(lectura_tabular.leer, justa, max_bytes=MB)
        assert (error.codigo, str(error)) == ('archivo_grande', lectura_tabular.TEXTOS['demasiado_texto'])

    def test_quien_pide_otros_topes_da_sus_textos(self):
        textos = {'archivo_grande': 'El archivo de auxiliares pesa más de 5 MB.',
                  'demasiadas_filas': 'El archivo trae más de 20 000 auxiliares.', 'no_es_un_caso': 'x'}
        datos = csv_de(*TABLA)
        assert str(negativa(lectura_tabular.leer, datos, textos, max_filas=1)) == textos['demasiadas_filas']
        assert str(negativa(lectura_tabular.leer, datos, textos, max_bytes=10)) == textos['archivo_grande']
        # y los de siempre no cambian por pedir topes en otra lectura
        assert '2 MB' in lectura_tabular.TEXTOS['archivo_grande'] and '5 000' in lectura_tabular.TEXTOS['demasiadas_filas']
        assert lectura_tabular.leer(datos) == lectura_tabular.leer(datos, max_bytes=5 * MB, max_filas=20_000)


# ---------------------------------------------------------------- respaldos de la apertura

# Las clases de archivo cuyo texto no decía la causa (respondían «no es ninguno de ellos o está dañado»):
# clase → (contenido, clave de respaldos.TEXTOS). Las demás las prueba tests/test_apertura_importar.py::TestRespaldos.
RESPALDOS = {
    'xlsx_que_crece_al_abrirse': lambda: (libro_que_crece(), 'xlsx_grande'),
    'xlsx_con_entidades_xml': lambda: (saldos_con_entidad(), 'xlsx_declaraciones'),
    'xls_antiguo': lambda: (XLS, 'xls'),
    'texto_en_utf16_con_bom': lambda: (EN_TEXTO.encode('utf-16'), 'utf16'),
    'texto_en_utf16_sin_bom': lambda: (EN_TEXTO.encode('utf-16-le'), 'utf16'),
    # un PDF sin su final (antes se aceptaba como respaldo): cortado a medias, o solo la firma y basura
    'pdf_cortado': lambda: (PDF[:PDF.index(b'trailer')], 'pdf_incompleto'),
    'pdf_solo_la_firma': lambda: (b'%PDF-1.7\n' + bytes(range(256)), 'pdf_incompleto'),
    'pdf_con_el_final_muy_lejos': lambda: (PDF + b'<html>' + b'x' * 2000, 'pdf_incompleto'),
    # un JPG sin su final (también se aceptaba: Pillow no comprueba nada en un JPEG), con casi toda la foto o casi nada
    'jpg_cortado_al_90': lambda: (cortado(foto(600), 90), 'imagen_incompleta'),
    'jpg_cortado_a_la_mitad': lambda: (cortado(foto(600), 50), 'imagen_incompleta'),
    'jpg_cortado_al_5': lambda: (cortado(foto(600), 5), 'imagen_incompleta'),
    # tantos megapíxeles que Pillow se niega a abrirla (respondía «La imagen no se puede leer»)
    'png_de_400_megapixeles': lambda: (png_que_declara(20000, 20000), 'imagen_grande'),
    'jpg_de_4295_megapixeles': lambda: (jpg_que_declara(65535, 65535), 'imagen_grande'),
}


@pytest.fixture
def apertura(web, empresa):
    return creada(web, empresa)


class TestRespaldoInvalido:

    @pytest.mark.parametrize('clase', list(RESPALDOS))
    def test_dice_la_causa_en_el_campo_del_archivo_y_no_guarda_nada(self, web, empresa, apertura, clase):
        contenido, caso = RESPALDOS[clase]()
        antes = (archivos_de(empresa), auditadas(empresa), eventos(empresa, apertura['id']))
        respuesta = subir_respaldo(web, empresa, apertura['id'], contenido, 'balance.xlsx', clave='respaldo-invalido-01')
        assert respuesta.status_code == 400, respuesta.content[:300]
        assert respuesta['Content-Type'] == 'application/json'
        assert respuesta.json() == {'error': api.TEXTOS['validacion'], 'codigo': 'validacion',
                                    'errores': {'archivo': [respaldos.TEXTOS[caso]]}}
        assert 'ninguno de ellos' not in respaldos.TEXTOS[caso]   # dice la causa, no «no es ninguno o está dañado»
        assert en(empresa, RespaldoApertura.objects.count) == 0
        assert (archivos_de(empresa), auditadas(empresa), eventos(empresa, apertura['id'])) == antes
        # la misma clave vale para reintentar con un archivo bueno
        bueno = subir_respaldo(web, empresa, apertura['id'], PDF, 'balance.pdf', clave='respaldo-invalido-01')
        assert bueno.status_code == 201, bueno.content[:300]
        assert en(empresa, RespaldoApertura.objects.count) == 1 and len(archivos_de(empresa)) == len(antes[0]) + 1

    def test_la_causa_solo_si_su_formato_se_admite(self):
        """A quien solo admite PDF e imágenes (el respaldo de un cobro) no se le aconseja «guárdalo como XLSX»."""
        for contenido, caso in ((XLS, 'xls'), (saldos_con_entidad(), 'xlsx_declaraciones'),
                                (EN_TEXTO.encode('utf-16'), 'utf16')):
            with pytest.raises(respaldos.ArchivoInvalido) as error:
                respaldos.validar('respaldo.bin', contenido)
            assert str(error.value) == respaldos.TEXTOS[caso]
            with pytest.raises(respaldos.ArchivoInvalido) as error:
                respaldos.validar('respaldo.bin', contenido, admitidos=(respaldos.PDF, respaldos.JPG, respaldos.PNG))
            assert str(error.value).startswith('Solo se admiten respaldos en PDF, JPG o PNG')

    def test_un_pdf_completo_sigue_valiendo(self):
        """Solo se mira que el PDF traiga su final en el último KB: el relleno que algunos programas dejan detrás (saltos
        de línea, espacios, NUL) no cuenta, ni unos pocos bytes de más."""
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('balance.pdf', PDF[:PDF.index(b'%%EOF')])
        assert str(error.value) == respaldos.TEXTOS['pdf_incompleto']
        for contenido in (PDF, PDF.rstrip(b'\n'), PDF + b'\r\n' * 3, PDF + b'\x00' * 4096, PDF + b'x' * 900,
                          b'%PDF-1.7\n' + b'0' * (2 * MB) + b'\n%%EOF'):
            assert respaldos.validar('balance.pdf', contenido)[:2] == ('balance.pdf', 'application/pdf')
        # si el PDF no está entre los admitidos, se dice eso y no que está incompleto
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('balance.pdf', PDF[:20], admitidos=(respaldos.XLSX, respaldos.CSV))
        assert str(error.value).startswith('Solo se admiten respaldos en XLSX o CSV')

    def test_un_jpg_entero_sigue_valiendo(self):
        """Solo se mira que el JPG llegue a su marca de fin, sin decodificarlo: vale en todas las formas en que lo escriben
        las cámaras y los programas, y en ninguna vale cortado. El que ni se abre sigue siendo «no se puede leer»."""
        for nombre, datos in fotos_enteras().items():
            with Image.open(io.BytesIO(datos)) as entera:
                entera.load()   # es un JPG de verdad: se decodifica hasta el final
            assert respaldos.validar('foto.jpeg', datos)[:2] == ('foto.jpg', 'image/jpeg'), nombre
            if nombre == 'con_algo_detras':
                continue
            for por_ciento in (99, 90, 50, 5):
                with pytest.raises(respaldos.ArchivoInvalido) as error:
                    respaldos.validar('foto.jpg', cortado(datos, por_ciento))
                assert str(error.value) == respaldos.TEXTOS['imagen_incompleta'], (nombre, por_ciento)
        # cortada byte a byte, la de 4×4 no vale nunca (con menos de la cabecera, ni se abre), ni la de reinicios, a saltos
        for datos, salto in ((imagen('JPEG'), 1), (foto(restart_marker_blocks=4), 257)):
            assert respaldos.validar('foto.jpg', datos)[1] == 'image/jpeg'
            for corte in range(3, len(datos), salto):
                with pytest.raises(respaldos.ArchivoInvalido) as error:
                    respaldos.validar('foto.jpg', datos[:corte])
                assert str(error.value) in (respaldos.TEXTOS['imagen_incompleta'], respaldos.IMAGEN_ILEGIBLE), corte
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('foto.jpg', b'\xff\xd8\xff' + bytes(range(64)))   # solo la firma
        assert str(error.value) == respaldos.IMAGEN_ILEGIBLE
        # si el JPG no está entre los admitidos, se dice eso y no que está incompleto
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('foto.jpg', cortado(foto(), 50), admitidos=(respaldos.PDF, respaldos.PNG))
        assert str(error.value).startswith('Solo se admiten respaldos en PDF o PNG')

    def test_una_imagen_de_mas_de_50_megapixeles_es_demasiado_grande(self):
        """Con más de 50 megapíxeles la imagen es «demasiado grande», tenga los que tenga: desde unos 179, Pillow se niega
        a abrirla (DecompressionBombError) y eso se decía «no se puede leer». El texto es el de los comprobantes de pago."""
        for ancho, alto in ((7200, 7100), (13000, 13000), (13400, 13400), (20000, 20000), (65535, 65535)):
            for contenido in (png_que_declara(ancho, alto), jpg_que_declara(ancho, alto)):
                with pytest.raises(respaldos.ArchivoInvalido) as error:
                    respaldos.validar('foto.png', contenido)
                assert str(error.value) == respaldos.TEXTOS['imagen_grande'], (ancho, alto, contenido[:4])
        with pytest.raises(adjuntos.ArchivoInvalido) as error:
            adjuntos.validar('foto.png', png_que_declara(7200, 7100))
        assert str(error.value) == respaldos.TEXTOS['imagen_grande']
        # hasta 50 megapíxeles vale, y la que no se abre sigue siendo «no se puede leer»
        assert adjuntos.MAX_PIXELES == 50_000_000
        assert respaldos.validar('foto.png', png_que_declara(7000, 7000))[1] == 'image/png'
        assert respaldos.validar('foto.jpg', foto())[1] == 'image/jpeg'
        for contenido in (png_sin_imagen(), b'\x89PNG\r\n\x1a\n' + b'\x00' * 20, b'\xff\xd8\xff' + bytes(range(64))):
            with pytest.raises(respaldos.ArchivoInvalido) as error:
                respaldos.validar('foto.png', contenido)
            assert str(error.value) == respaldos.IMAGEN_ILEGIBLE
        # si las imágenes no están entre los admitidos, se dice eso
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('foto.png', png_que_declara(20000, 20000), admitidos=(respaldos.PDF,))
        assert str(error.value).startswith('Solo se admiten respaldos en PDF')

    def test_el_lector_dice_por_que_un_xlsx_no_vale(self):
        assert lectura_tabular.falla_de_xlsx(xlsx_de(*TABLA)) is None and lectura_tabular.es_xlsx(xlsx_de(*TABLA))
        for contenido, falla in ((libro_que_crece(), 'descomprimido'), (saldos_con_entidad(), 'xlsx_declaraciones'),
                                 (xlsx_de(*TABLA)[:900], 'formato'), (xlsx_con(NO_ES_UN_LIBRO), 'formato'),
                                 (PDF, 'formato')):
            assert lectura_tabular.falla_de_xlsx(contenido) == falla
            assert not lectura_tabular.es_xlsx(contenido)
        # un ZIP que no es un libro sigue siendo «no es ninguno de ellos»: no hay otra causa que decir
        with pytest.raises(respaldos.ArchivoInvalido) as error:
            respaldos.validar('saldos.zip', xlsx_con(NO_ES_UN_LIBRO))
        assert 'ninguno de ellos' in str(error.value)


# ---------------------------------------------------------------- importes que no caben (P9-R1)

GRANDE = servicio.TEXTOS['grande']


class TestImporteEnorme:
    """Un importe de 27 cifras enteras o más es «demasiado grande», igual que el de 13: al redondearlo a centavos no cabe
    en la precisión de Decimal (28 cifras) y `quantize` lanza InvalidOperation, que no es ValueError. La subida de los
    saldos, el mapeo y el PATCH de la apertura respondían 500 en HTML; es un error de esa fila o de ese campo."""

    @pytest.mark.parametrize('tabla', [
        'Codigo;Nombre;Debe;Haber\r\n1.1.01;Caja;' + '1' * 27 + ';\r\n',
        'Codigo;Nombre;Debe;Haber\r\n1.1.01;Caja;;' + '1' * 49 + '\r\n',
        'Codigo;Nombre;Saldo\r\n1.1.01;Caja;-' + '9' * 30 + '\r\n',
    ], ids=['debe_de_27_cifras', 'haber_de_49_cifras', 'saldo_negativo_de_30_cifras'])
    def test_al_importar_los_saldos_es_un_error_de_la_fila(self, web, empresa, apertura, tabla):
        respuesta = subir_saldos(web, empresa, apertura['id'], tabla.encode())
        assert respuesta.status_code == 200, respuesta.content[:300]
        (fila,) = respuesta.json()['lote']['filas']
        assert (fila['estado'], fila['errores'], fila['debe'], fila['haber']) == ('error', [GRANDE], None, None)
        assert en(empresa, ImportacionApertura.objects.count) == 1   # el lote queda, con su fila marcada

    @pytest.mark.parametrize('importe', ['1' * 27, '9' * 400, 1e30, 10 ** 30],
                             ids=['texto_de_27_cifras', 'texto_de_400_cifras', 'numero_1e30', 'entero_de_31_cifras'])
    def test_al_mapear_es_un_error_de_la_linea(self, web, empresa, apertura, importe):
        caja = en(empresa, lambda: Cuenta.objects.get(codigo='1.1.01'))
        assert errores(mapear(web, empresa, apertura, [linea(caja, importe)])) == {'lineas.0.debe': [GRANDE]}
        assert en(empresa, LineaApertura.objects.count) == 0

    @pytest.mark.parametrize('importe', ['9' * 27, '-' + '9' * 27, 10 ** 30], ids=['utilidad', 'perdida', 'entero'])
    def test_en_el_resultado_acumulado_es_un_error_del_campo(self, web, empresa, apertura, importe):
        respuesta = enviar(web, f'{API_APERTURA}{apertura["id"]}/', empresa,
                           {'version': apertura['version'], 'resultado_acumulado': importe}, 'patch')
        assert errores(respuesta) == {'resultado_acumulado': [servicio.TEXTOS['resultado_acumulado']]}
        assert leer(web, f'{API_APERTURA}{apertura["id"]}/', empresa)['apertura']['version'] == apertura['version']

    def test_el_tope_es_el_de_siempre(self):
        """El tope se mira antes de redondear y también después: 999 999 999 999,9999999 redondea al tope."""
        assert servicio.leer_importe('999999999999.99') == Decimal('999999999999.99')
        assert servicio.leer_importe('-999999999999,99') == Decimal('-999999999999.99')
        for escrito in ('1000000000000', '999999999999.9999999', '1' * 26, '1' * 27, '-' + '1' * 27, '1' * 301, 1e30,
                        10 ** 30, -10 ** 30):
            with pytest.raises(ValueError) as error:
                servicio.leer_importe(escrito)
            assert str(error.value) == GRANDE, escrito
