"""Validación por contenido de los archivos de respaldo de la contabilidad (decisión común 12): el de la apertura en este
bloque y, después, las evidencias de presentación del bloque 5, que lo reutilizan.

`validar(nombre, contenido, admitidos)` → `(nombre saneado, tipo, sha256)` o `ArchivoInvalido` con el texto para el
usuario. El tipo se decide por lo que el archivo trae, nunca por su nombre ni por el tipo que declara el navegador:

- PDF, JPG y PNG por su firma (`core.adjuntos.archivos.tipo_real`), con las imágenes abiertas por Pillow (las de los
  comprobantes de pago: `archivos.validar`, que además limita su resolución). Cualquier error de Pillow con una imagen
  dañada es también «La imagen no se puede leer» (`archivos.validar` traduce solo algunos). El PDF no se abre, pero debe
  traer su final (`%%EOF` en el último KB): el que se cortó al descargarlo o al subirlo no respalda nada. Lo mismo el
  JPG, que Pillow no comprueba: debe traer su marca de fin (`_jpg_entero`). La resolución se mira antes de dárselas a
  `archivos.validar` (`_demasiados_pixeles`): la imagen que Pillow se niega a abrir por sus megapíxeles es «demasiado
  grande», no «no se puede leer»;
- WEBP se reconoce para rechazarlo con su propio texto: `archivos.validar` lo admite para los comprobantes, pero un
  respaldo contable se guarda en un formato que cualquier programa de contabilidad abre;
- XLSX por la firma ZIP y abriéndolo en solo lectura, con las mismas defensas que la importación del plan de cuentas
  (lectura_tabular.falla_de_xlsx): un ZIP que no es un libro, o que trae una bomba de descompresión, no pasa;
- CSV por decodificación: texto UTF-8 (con o sin BOM) o Windows-1252 sin caracteres de control, que no sea un PDF ni
  una página web o un XML.

El rechazo dice la causa cuando se conoce (TEXTOS), no «no es ninguno de ellos o está dañado»: un XLSX que es un libro
pero ocupa demasiado al abrirlo o declara entidades XML, un XLS de antes de 2007 (o un libro con contraseña), un texto en
UTF-16, que es lo que una hoja de cálculo guarda como «Texto Unicode», y un PDF o un JPG sin su final. Cada uno solo si su
formato está entre los admitidos: a quien solo admite PDF e imágenes no se le aconseja «guárdalo como XLSX».

Tope de 8 MB por archivo: nginx admite 10 MB por petición y cada archivo viaja en la suya."""
import hashlib
import io
import os
import re

from PIL import Image

from core.adjuntos import archivos
from core.contabilidad import lectura_tabular

MB = 1024 * 1024
MAX_BYTES = 8 * MB
PDF, JPG, PNG, XLSX, CSV = 'pdf', 'jpg', 'png', 'xlsx', 'csv'
TIPOS = {PDF: 'application/pdf', JPG: 'image/jpeg', PNG: 'image/png',
         XLSX: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', CSV: 'text/csv'}
NOMBRES = {PDF: 'PDF', JPG: 'JPG', PNG: 'PNG', XLSX: 'XLSX', CSV: 'CSV'}
_POR_TIPO_REAL = {'application/pdf': PDF, 'image/jpeg': JPG, 'image/png': PNG}
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
NOMBRE_MAX = 150
# El mismo texto que da core.adjuntos.archivos a una imagen que Pillow no puede leer.
IMAGEN_ILEGIBLE = 'La imagen no se puede leer: vuelve a tomarla o expórtala como JPG, PNG o PDF.'
# Por qué no vale un archivo cuyo formato sí se reconoce.
TEXTOS = {
    'xlsx_grande': 'El XLSX ocupa demasiado al abrirlo: súbelo como PDF o reparte la hoja en varios libros.',
    'xlsx_declaraciones': 'El XLSX trae declaraciones que una hoja de cálculo no escribe (DOCTYPE): ábrelo y guárdalo de '
                          'nuevo como XLSX, o súbelo como PDF.',
    'xls': 'Es un archivo de Office anterior a 2007 (XLS, DOC) o un libro protegido con contraseña: guárdalo como XLSX sin '
           'contraseña o como PDF.',
    'utf16': 'El archivo de texto está en UTF-16 («Texto Unicode»): en la hoja de cálculo, guárdalo como «CSV UTF-8» o '
             'como XLSX, o súbelo como PDF.',
    'pdf_incompleto': 'El PDF está incompleto o dañado (no trae su final): vuelve a descargarlo o a generarlo y súbelo de '
                      'nuevo.',
    'imagen_incompleta': 'La imagen está incompleta o dañada (no trae su final): vuelve a descargarla o a tomarla y súbela '
                         'de nuevo.',
    # El mismo texto que da core.adjuntos.archivos a la imagen que pasa de su tope (archivos.MAX_PIXELES).
    'imagen_grande': 'La imagen es demasiado grande: reduce su resolución antes de subirla.',
}
# Un PDF termina con la marca %%EOF. Los lectores la buscan en el último KB del archivo (es lo que tolera detrás de ella
# el más estricto); el relleno de espacios o de NUL que algunos programas dejan al final no cuenta.
PDF_FINAL, PDF_COLA, PDF_RELLENO = b'%%EOF', 1024, b'\x00\t\n\x0c\r '
# Un JPEG es una fila de segmentos, cada uno detrás de su marca (un byte FF y otro que dice cuál es), y termina con la marca
# de fin (EOI). Tras cada comienzo de barrido (SOS) van los datos comprimidos, donde FF 00 es un byte FF escrito y FF D0 a
# FF D7 son reinicios: ninguno de los dos es la marca siguiente. Una marca puede llevar delante más de un FF.
_JPG_MARCA, _JPG_RELLENO = re.compile(rb'\xff[^\x00\xd0-\xd7]'), re.compile(rb'\xff+')
_JPG_FIN = 0xD9
_JPG_SIN_CUERPO = frozenset((0x00, 0x01, 0xD8, *range(0xD0, 0xD8)))   # las demás marcas declaran lo que mide su segmento
# Los casos del lector (lectura_tabular.falla_de_xlsx) que tienen aquí su texto; los demás son «no es un libro».
_FALLAS_XLSX = {'descomprimido': 'xlsx_grande', 'xlsx_declaraciones': 'xlsx_declaraciones'}


class ArchivoInvalido(ValueError):
    """El archivo no se acepta; el mensaje es para el usuario."""


def formatos(admitidos):
    """«PDF, JPG, PNG, XLSX o CSV»: los admitidos, como se le dicen al usuario."""
    nombres = [NOMBRES[a] for a in admitidos]
    return nombres[0] if len(nombres) == 1 else f'{", ".join(nombres[:-1])} o {nombres[-1]}'


def nombre_saneado(nombre, extension):
    """El nombre original sin ruta, sin caracteres de control ni espacios sobrantes, con la extensión del tipo real."""
    base = os.path.basename(str(nombre or '').replace('\\', '/'))
    raiz, _ = os.path.splitext(_CONTROL.sub('', base).strip())
    raiz = ' '.join(raiz.split())[:NOMBRE_MAX - len(extension) - 1] or 'respaldo'
    return f'{raiz}.{extension}'


def _es_csv(contenido):
    cuerpo = contenido[3:] if contenido.startswith(b'\xef\xbb\xbf') else contenido
    for codificacion in ('utf-8', 'cp1252'):
        try:
            texto = cuerpo.decode(codificacion)
        except UnicodeDecodeError:
            continue
        inicio = texto.lstrip()[:5]
        return not _CONTROL.search(texto) and inicio[:5] != '%PDF-' and inicio[:1] != '<'
    return False


def _pdf_completo(contenido):
    """True si el PDF trae su final (PDF_FINAL en su último KB). No lo abre ni dice que se pueda leer: descarta el que se
    cortó al descargarlo o al subirlo y el que solo tiene de PDF la firma, que antes se aceptaban como respaldo."""
    return PDF_FINAL in contenido.rstrip(PDF_RELLENO)[-PDF_COLA:]


def _jpg_entero(contenido):
    """True si el JPEG trae su marca de fin donde la encuentra quien lo lee: se recorren sus segmentos por lo que declaran
    medir y, en los datos comprimidos, se busca la marca siguiente. No se decodifica (hacerlo con Pillow ocupa la imagen
    entera en memoria): descarta la foto que se cortó al descargarla o al subirla, que Pillow da por buena con cualquier
    parte de ella (`verify` no comprueba nada en un JPEG) y antes se aceptaba como respaldo. Lo que venga detrás del final
    no cuenta (la foto en movimiento de un celular), ni los bytes sueltos entre dos segmentos, que los lectores saltan."""
    i = 2   # detrás de la marca de inicio
    while True:
        marca = _JPG_MARCA.search(contenido, i)
        if marca is None:
            return False   # se acabó el archivo sin la marca de fin
        i = _JPG_RELLENO.match(contenido, marca.start()).end()
        if i >= len(contenido):
            return False
        tipo, i = contenido[i], i + 1
        if tipo == _JPG_FIN:
            return True
        if tipo not in _JPG_SIN_CUERPO:
            largo = int.from_bytes(contenido[i:i + 2], 'big')   # cuenta sus propios dos bytes
            if largo < 2:
                return False
            i += largo


def _demasiados_pixeles(contenido):
    """True si la imagen pasa de los megapíxeles que se admiten (archivos.MAX_PIXELES), tenga los que tenga. Con más del
    doble de su propio tope (unos 179 megapíxeles), Pillow se niega a abrirla (DecompressionBombError) y `archivos.validar`
    lo traduce como «La imagen no se puede leer»: el texto de «demasiado grande» solo salía entre 50 y 179. Solo se lee
    la cabecera. La que no se puede abrir por otra causa no es de aquí: lo dice `archivos.validar`."""
    try:
        with Image.open(io.BytesIO(contenido)) as imagen:
            return imagen.size[0] * imagen.size[1] > archivos.MAX_PIXELES
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):   # el aviso, donde los avisos son errores
        return True
    except Exception:   # noqa: BLE001 - ilegible
        return False


def _tipo(contenido):
    """`(tipo, falla)` por el contenido. `tipo`: una de las claves de TIPOS, 'webp' o None si no se reconoce. `falla`: None
    si el archivo vale; si es de ese tipo pero no se puede aceptar, la clave de TEXTOS que dice por qué."""
    real = archivos.tipo_real(contenido)
    if real == 'image/webp':
        return 'webp', None
    if real == 'application/pdf':
        return PDF, None if _pdf_completo(contenido) else 'pdf_incompleto'
    if real is not None:
        return _POR_TIPO_REAL[real], None
    if contenido.startswith(lectura_tabular.FIRMA_ZIP):
        falla = lectura_tabular.falla_de_xlsx(contenido)
        if falla is None or falla in _FALLAS_XLSX:   # es un libro: vale, o se sabe por qué no
            return XLSX, _FALLAS_XLSX.get(falla)
        return None, None                            # un ZIP que no es un libro, o un libro dañado
    if contenido.startswith(lectura_tabular.FIRMA_OLE):
        return XLSX, 'xls'
    if lectura_tabular.es_utf16(contenido):
        return CSV, 'utf16'
    return (CSV if _es_csv(contenido) else None), None


def validar(nombre, contenido, admitidos=(PDF, JPG, PNG, XLSX, CSV)):
    """`(nombre saneado con la extensión real, tipo de contenido, sha256)` o ArchivoInvalido."""
    if not contenido:
        raise ArchivoInvalido('El archivo está vacío.')
    if len(contenido) > MAX_BYTES:
        raise ArchivoInvalido(f'El archivo pesa más de {MAX_BYTES // MB} MB: comprime el PDF, reduce la imagen o divide la hoja.')
    tipo, falla = _tipo(contenido)
    if tipo == 'webp':
        raise ArchivoInvalido(f'Las imágenes WEBP no se admiten como respaldo contable: guárdala como JPG o PNG. Formatos '
                              f'admitidos: {formatos(admitidos)}.')
    if tipo not in admitidos:
        raise ArchivoInvalido(f'Solo se admiten respaldos en {formatos(admitidos)}: este archivo no es ninguno de ellos o '
                              'está dañado.')
    if falla is not None:
        raise ArchivoInvalido(TEXTOS[falla])
    if tipo in (JPG, PNG) and _demasiados_pixeles(contenido):
        raise ArchivoInvalido(TEXTOS['imagen_grande'])
    if tipo in (PDF, JPG, PNG):
        try:
            archivos.validar(nombre, contenido)   # abre la imagen y la verifica
        except archivos.ArchivoInvalido as e:
            raise ArchivoInvalido(str(e)) from None
        except Exception:   # noqa: BLE001 - lo que Pillow lanza con una imagen dañada y archivos.validar no traduce
            # Un PNG con la suma (CRC) de un bloque dañada da SyntaxError; otros daños, IndexError, EOFError o struct.error.
            # Sin esto la ruta respondía 500 en HTML: el archivo se rechaza igual, con su texto y por su campo.
            raise ArchivoInvalido(IMAGEN_ILEGIBLE) from None
    if tipo == JPG and not _jpg_entero(contenido):   # después de abrirla: la que ni se abre es «no se puede leer»
        raise ArchivoInvalido(TEXTOS['imagen_incompleta'])
    return nombre_saneado(nombre, tipo), TIPOS[tipo], hashlib.sha256(contenido).hexdigest()
