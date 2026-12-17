"""Auxiliares de la apertura contable (bloque 2, Parte C; corte 2): el detalle que explica el saldo de una línea
(documentos de cartera, productos del inventario, cuentas bancarias, activos y saldos tributarios). Explican, no
contabilizan: crear, completar, vincular o anular un auxiliar nunca crea ni cambia un asiento, un ingreso, el IVA, un cobro
ni el stock.

Paquete P1 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Las rutas están en
vistas_auxiliares.py; la importación por archivo (`POST apertura/<id>/importar/` con `tipo=auxiliares`), en
auxiliares_importar.py, que escribe con este módulo.

Reglas (especificación, Parte C, reglas 1 a 4 y 6):

- un auxiliar cuelga de una línea no retirada cuyo detalle (`apertura.detalle_de`: en preparación, el auxiliar que su
  cuenta declara ahora; confirmada, la copia fijada) es su naturaleza; si no, 409 `auxiliar_no_concilia`;
- auxiliar ≤ cuenta: A = Σ saldo inicial de los vigentes de la línea, I = importe de la línea, J = ajustes vigentes de su
  cuenta (`ganchos.ajustes_por_cuenta`, Parte E). Escribir lo que deja A > I + J es 409 `auxiliar_no_concilia` (también
  después de confirmar), y no se escribe nada;
- se escriben en `borrador` y en la apertura `confirmada` (en revisión, nada cambia: es lo que se revisa). `reemplazar`
  (anula el detalle vigente de la línea y escribe el nuevo) solo en borrador; `agregar`, en las dos. Confirmada, nunca
  cambian importe, tercero ni naturaleza: solo se completa un campo de identificación vacío (`completar`), se vincula o
  desvincula de la cuenta por cobrar o por pagar de la aplicación, se anula (sin aplicaciones vigentes, con motivo) o se
  agregan otros. Un cambio de importe es un ajuste (Parte E);
- cartera sin duplicar: un auxiliar propio que coincide por identificación y número con un documento de la aplicación con
  la cuenta abierta es `auxiliar_duplica_operativo` (409 al escribirlo, bloqueo al validar) hasta vincularlo o declararlo
  distinto (`distinto_de_operativo` con su nota). Vincular bloquea primero la fila operativa (paso 0 del orden de
  bloqueos), comprueba que es de la empresa y del mismo tercero y guarda el número y el saldo operativo al corte
  (`saldos_operativos`); si ese saldo no es el saldo inicial, el aviso `vinculo_no_concilia`, que no bloquea. Un vínculo
  cuya fila ya no existe es `vinculo_roto` (lo decide apertura.evaluar); su primera detección al validar deja el evento
  `vinculo_roto` (con la apertura bloqueada: una sola vez aunque validen dos a la vez), y solo `desvincular`, con
  motivo, lo deshace. Desvincular un vínculo que no está roto (la cuenta todavía existe, abierta o ya saldada) dejaría el
  documento duplicado (y confirmada la apertura nadie lo vería): 409 `auxiliar_duplica_operativo` salvo que se declare
  distinto con su nota en el mismo envío (decisión del orquestador, ola 3);
- linaje: en una apertura que sustituye a otra, cada auxiliar nuevo se une al de la vigente por `sucede_a` o, si no viene,
  por su clave natural exacta (naturaleza + identificación + tipo y número de documento; producto + almacén; banco y
  número; concepto + período + casillero): hereda `antecesor` y `raiz`. En un ajuste (Parte E, `crear(..., ajuste=…)`),
  `sucede_a` es un auxiliar de la misma apertura;
- bancos: un auxiliar por cuenta bancaria, con su extracto y sus partidas (`PartidaBancoApertura`); concilia cuando
  extracto + ingresos en tránsito − egresos pendientes = saldo en libros;
- cada cambio bloquea la apertura y después el auxiliar (orden global: fila operativa → apertura → auxiliares por id), exige
  `version` (409 si es otra), la sube y deja su `EventoApertura` (`{auxiliar_id, campo, anterior, nuevo}` en los cambios de
  un auxiliar) y su auditoría en la misma transacción. Las altas y las partidas son idempotentes por `RegistroClave`.

Negativas en el orden de la decisión común 6: permiso → clave → versión → estado → conflicto (409) → validación (400, con
todos los errores por posición: `auxiliares.<n>.documento.numero`; en un lote, `filas.<n>.…`).

Ganchos de la apertura (core/contabilidad/ganchos.py): `evaluar(ev)` añade `auxiliar_duplica_operativo` (bloqueo),
`vinculo_no_concilia` (advertencia) y el evento `vinculo_roto`; `al_confirmar(paso)` deja en el evento `confirmada` con
qué detalle se confirmó, sin consultas. Las dos firmas que cruzan paquetes, `crear` (P12) y `completar_campos` (P11), son
las fijadas por P0.

**Límite de la importación (K8, medido en PostgreSQL el 18/11/2026 con 20 000 filas; tests/test_zz_auxiliares_pg.py):**
`MAX_BYTES` y `MAX_FILAS`, abajo (5 MB y 20 000 filas: subir 2,45 s y aplicar 10,28 s). Los anuncia paginas.LIMITES['auxiliares'] y los aplica auxiliares_importar.subir. Una
lista JSON de `POST apertura/<id>/auxiliares/` admite las mismas filas."""
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.utils import timezone

from core.contabilidad import api
from core.contabilidad import apertura as servicio
from core.contabilidad import capacidades as cap
from core.contabilidad import (cobertura, construccion, ganchos, inicio_contable, lotes, paginacion, registro_clave,
                               saldos_operativos)
from core.contabilidad.modelos_apertura import (ANULADO, BORRADOR, CONCEPTOS_TRIBUTARIOS, CONFIRMADA, DE_TERCERO,
                                                EN_PREPARACION, NATURALEZAS, SENTIDOS, TIPOS_PARTIDA, VIGENTE)
from core.contabilidad.models import (AplicacionAuxiliar, Apertura, AuxiliarApertura, EventoApertura, LineaApertura,
                                      PartidaBancoApertura)
from core.tenancy.models import audit

MB = 1024 * 1024
# K8 (decisiones.md): 5 MB y 20 000 filas si 20 000 filas no pasan de 20 s por petición; si pasan, 2 MB y 5 000. Medido
# en PostgreSQL el 18/11/2026 (tests/test_zz_auxiliares_pg.py::test_k8_la_importacion_de_20000_filas_de_cartera, con la
# máquina compartida, carga 4,8 a 5,2): 20 000 filas de cartera en un CSV de 1,6 MB, subir 2,45 s y aplicar 10,28 s
# (listar 500: 0,24 s; validar: 0,48 s). Por debajo de 20 s: quedan 5 MB y 20 000 filas.
MAX_BYTES = 5 * MB
MAX_FILAS = 20000
MAX_PARTIDAS = 1000   # partidas de conciliación de un banco por envío

VER, PREPARAR, COBRAR = servicio.VER, servicio.PREPARAR, servicio.COBRAR
EDITABLE = (BORRADOR, CONFIRMADA)   # donde se escriben los auxiliares; en revisión no cambia lo que se revisa
MODOS = {'agregar': (BORRADOR, CONFIRMADA), 'reemplazar': (BORRADOR,)}
CARTERA = DE_TERCERO
VALORES_NATURALEZA = tuple(n for n, _ in NATURALEZAS)
VALORES_CONCEPTO = tuple(c for c, _ in CONCEPTOS_TRIBUTARIOS)
VALORES_TIPO_PARTIDA = tuple(t for t, _ in TIPOS_PARTIDA)
VALORES_SENTIDO = tuple(s for s, _ in SENTIDOS)
SENTIDO_DE = {'deposito_transito': 'ingreso', 'cheque_pendiente': 'egreso'}
TIPOS_IDENTIFICACION = ('04', '05', '06', '07', '08')   # RUC, cédula, pasaporte, consumidor final, exterior (SRI)
# Campos de identificación que se completan después (solo si están vacíos): por la ruta `completar`, y además, por el
# servicio (documentos anteriores al corte, P11), el cliente o proveedor de la aplicación y el documento importado.
COMPLETABLES = ('documento_fecha', 'vencimiento', 'clave_acceso', 'documento_total')
COMPLETABLES_SERVICIO = COMPLETABLES + ('cliente_id', 'proveedor_id', 'documento_importado_id')
PENDIENTES_DE_CARTERA = COMPLETABLES
ESTADOS_LISTA = ('vigente', 'anulado', 'todos')
CERO = Decimal('0')
CENTAVO = Decimal('0.01')
COSTO_DECIMALES = Decimal('0.000001')
COSTO_MAX = Decimal('100000000')            # costo_unitario (14, 6)
CANTIDAD_MAX = 2147483647                   # PositiveIntegerField
VIDA_MAX = 2147483647
NOTA_MAX, MOTIVO_MAX, Q_MAX = 300, 300, 100
CLAVE_ACCESO = re.compile(r'[0-9]{49}')
NUMERO_SRI = re.compile(r'([0-9]{1,3})-([0-9]{1,3})-([0-9]{1,9})')
IDENTIFICACION = re.compile(r'[0-9A-Za-z-]{1,20}')
TIPO_DOCUMENTO = re.compile(r'[0-9]{2}')
FORMULARIO = re.compile(r'[0-9]{1,4}')
CASILLERO = re.compile(r'[0-9A-Za-z]{1,6}')
FECHA_ISO = re.compile(r'([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})(?:[T ][0-9:.]+)?')
FECHA_LOCAL = re.compile(r'([0-9]{1,2})[/-]([0-9]{1,2})[/-]([0-9]{4})')
MES_ISO = re.compile(r'([0-9]{4})-([0-9]{1,2})(?:-01)?')
MOTIVO_REEMPLAZO = 'Reemplazado en el borrador de la apertura'
URL_COBRO = {'cxc': '/pos/ctas/collect/', 'cxp': '/pos/debts/pay/'}   # las páginas existentes donde se cobra y se paga
IDS_EN_EVENTO = 1000   # el evento de un alta guarda los ids hasta esta cantidad (con más, el primero y el último)

TEXTOS = {
    'no_existe': 'El auxiliar no existe o es de otra empresa.',
    'partida_no_existe': 'La partida no existe o es de otra empresa.',
    'estado': 'La apertura no admite cambios en su detalle en este estado: se escribe en borrador o, confirmada, con '
              'agregar, completar, vincular o anular.',
    'reemplazar_confirmada': 'Confirmada la apertura, su detalle no se reemplaza: agrega lo que falta o anula lo que no '
                             'vale; un cambio de importe es un ajuste.',
    'modo': 'Elige cómo se escribe el detalle: agregar o reemplazar.',
    'linea_id': 'Elige la línea de la apertura que explica este detalle.',
    'linea_no_existe': 'La línea no es de esta apertura o fue retirada.',
    'auxiliares': 'Envía los auxiliares como una lista.',
    'auxiliares_y_lote': 'Envía los auxiliares o el lote, no los dos.',
    'sin_auxiliares': 'No hay ningún auxiliar que escribir.',
    'demasiados': f'Un envío admite hasta {MAX_FILAS:,} auxiliares: divídelo.'.replace(',', ' '),
    'demasiadas_partidas': f'Un envío admite hasta {MAX_PARTIDAS:,} partidas: divídelo.'.replace(',', ' '),
    'auxiliar': 'Cada auxiliar es un objeto con sus datos y su saldo.',
    'objeto': 'Envía estos datos como un objeto.',
    'texto': 'Escríbelo como texto, de hasta {maximo} caracteres.',
    'largo': 'Admite hasta {maximo} caracteres.',
    'fecha': 'Escribe la fecha como AAAA-MM-DD o DD/MM/AAAA.',
    'mes': 'Escribe el mes como AAAA-MM.',
    'importe_falta': 'Escribe el saldo inicial (mayor que cero).',
    'positivo': 'El importe debe ser mayor que cero.',
    'no_negativo': 'El importe no puede ser negativo.',
    'entero': 'Escribe un número entero mayor que cero.',
    'entero_cero': 'Escribe un número entero (cero o más).',
    'booleano': 'Indica verdadero o falso.',
    'id': 'Escribe el número (id) que corresponde.',
    'naturaleza': 'Ese detalle es de {nombre}: la cuenta de la línea declara {detalle}.',
    'sin_detalle': 'La cuenta {codigo} no declara auxiliar (clientes, proveedores, inventario, bancos, activos o '
                   'tributario): declárala en el plan de cuentas antes de cargar su detalle.',
    'no_concilia': 'El detalle de la cuenta {codigo} sumaría {detallado} y su saldo es {importe}: el detalle no puede pasar '
                   'del saldo de la cuenta.',
    # cartera
    'tercero': 'Escribe la identificación y el nombre del tercero.',
    'identificacion': 'Escribe la identificación del tercero (RUC, cédula o pasaporte).',
    'identificacion_formato': 'La identificación lleva solo letras, cifras o guiones (hasta 20).',
    'nombre_tercero': 'Escribe el nombre o la razón social del tercero.',
    'tipo_identificacion': 'El tipo de identificación es 04 (RUC), 05 (cédula), 06 (pasaporte), 07 (consumidor final) u '
                           '08 (exterior).',
    'tipo_documento': 'El tipo de documento son dos cifras del SRI (01 factura, 04 nota de crédito, 05 nota de débito…).',
    'numero_documento': 'El número del documento admite hasta 40 caracteres (001-001-000000123).',
    'documento_posterior': 'El documento es del {fecha:%d/%m/%Y}, posterior al corte: no es un saldo inicial.',
    'vencimiento_anterior': 'El vencimiento es anterior a la fecha del documento.',
    'clave_acceso': 'La clave de acceso son 49 cifras.',
    'total_menor': 'El saldo pendiente ({saldo}) no puede ser mayor que el total del documento ({total}).',
    'distinto_con_nota': 'Escribe en la nota por qué este documento es distinto del que ya tiene la aplicación.',
    'distinto_solo_cartera': 'Solo un documento de clientes o proveedores se declara distinto del de la aplicación.',
    'cxc_de_cliente': 'Solo un documento de clientes se vincula con una cuenta por cobrar.',
    'cxp_de_proveedor': 'Solo un documento de proveedores se vincula con una cuenta por pagar.',
    'cxc_no_existe': 'La cuenta por cobrar no existe o es de otra empresa.',
    'cxp_no_existe': 'La cuenta por pagar no existe o es de otra empresa.',
    'otro_tercero': 'La cuenta {cuenta} es de otro {tercero} ({identificacion}): vincula cada documento con la cuenta de su '
                    'mismo {tercero}.',
    # inventario
    'inventario': 'Escribe el producto, la cantidad y el costo unitario.',
    'producto_id': 'Elige el producto del catálogo.',
    'producto_no_existe': 'El producto no existe o es de otra empresa.',
    'costo': 'Escribe el costo unitario con hasta seis decimales.',
    'valor_cero': 'El valor del inventario (cantidad × costo) debe ser mayor que cero.',
    'valor_distinto': 'El valor del inventario es cantidad × costo: {calculado}.',
    # banco, activo y tributario
    'banco': 'Escribe el banco y el número de la cuenta.',
    'nombre_banco': 'Escribe el nombre del banco.',
    'activo': 'Escribe la descripción del activo.',
    'descripcion_activo': 'Escribe la descripción del activo.',
    'adquisicion_posterior': 'La fecha de adquisición es posterior al corte.',
    'tributario': 'Escribe el concepto y el período del saldo tributario.',
    'concepto': 'Elige el concepto del saldo tributario.',
    'periodo': 'Escribe el período de origen (AAAA-MM).',
    'periodo_posterior': 'El período de origen es posterior al corte.',
    'formulario': 'El formulario son hasta cuatro cifras (104, 103…).',
    'casillero': 'El casillero son hasta seis letras o cifras.',
    # linaje
    'sucede_a_sin_anterior': 'Solo una apertura que sustituye a otra, o un ajuste, une un auxiliar con el anterior.',
    'sucede_a_otra': 'El auxiliar anterior no es de la apertura que se sustituye.',
    'sucede_a_anulado': 'El auxiliar anterior ya no está vigente.',
    'sucede_a_con_sucesor': 'El auxiliar anterior ya tiene un sucesor vigente.',
    'sucede_a_repetido': 'Ese auxiliar anterior ya tiene sucesor en la posición {posicion}.',
    'sucede_a_distinto': 'El sucesor tiene la misma naturaleza y el mismo tercero que el auxiliar anterior.',
    # repetidos
    'repetido_lista': 'Repetido: ya viene en la posición {posicion}.',
    'repetido_apertura': 'Ya está en la apertura (auxiliar {id}).',
    # operaciones sobre uno
    'motivo': 'Escribe el motivo.',
    'ya_anulado': 'El auxiliar ya está anulado.',
    'con_aplicaciones': 'El documento tiene cobros, pagos o descargos vigentes por {aplicado}: anúlalos antes.',
    'vincular_solo_cartera': 'Solo un documento de clientes o proveedores se vincula con la cuenta de la aplicación.',
    'ya_vinculado': 'El auxiliar ya está vinculado: desvincúlalo antes de vincularlo con otra cuenta.',
    'falta_cuenta': 'Elige la cuenta por cobrar (clientes) o por pagar (proveedores) con la que se vincula.',
    'cuenta_ya_vinculada': 'Esa cuenta ya está vinculada con el auxiliar {id} de la apertura.',
    'sin_vinculo': 'El auxiliar no está vinculado con ninguna cuenta de la aplicación.',
    'desvincular_duplica': 'La cuenta {numero} sigue abierta en la aplicación: sin el vínculo, el documento se cobraría o '
                           'pagaría dos veces (por la aplicación y por la cartera inicial). Déjalo vinculado o, si de verdad '
                           'es otro documento, declara que es distinto, con su nota.',
    'desvincular_saldada': 'La cuenta {numero} ya está saldada en la aplicación: sin el vínculo, el documento volvería a '
                           'tener saldo en la cartera inicial y se cobraría o pagaría otra vez. Déjalo vinculado o, si de '
                           'verdad es otro documento, declara que es distinto, con su nota.',
    'campos':'Envía los campos como un objeto {vencimiento, documento_fecha, clave_acceso, documento_total}.',
    'campo_no_completable': 'Ese campo no se completa: solo la fecha, el vencimiento, la clave de acceso y el total del '
                            'documento.',
    'campo_de_cartera': 'Solo un documento de clientes o proveedores tiene ese dato.',
    'campo_con_valor': 'Ya tiene un valor ({valor}): solo se completa un campo vacío; un cambio es un ajuste.',
    'campo_con_valor_general': 'Solo se completan los campos vacíos: los marcados ya tienen un valor.',
    'nada_que_completar': 'Envía al menos un campo que completar.',
    'clave_acceso_usada': 'Esa clave de acceso ya está en el auxiliar {id} de la apertura.',
    'importado_usado': 'Ese documento importado ya está en el auxiliar {id} de la apertura.',
    'cliente_no_existe': 'El cliente no existe, es de otra empresa o tiene otra identificación.',
    'proveedor_no_existe': 'El proveedor no existe, es de otra empresa o tiene otra identificación.',
    # partidas
    'no_es_banco': 'Solo una cuenta bancaria del detalle lleva partidas de conciliación.',
    'partidas': 'Envía las partidas como una lista.',
    'partida': 'Cada partida es un objeto con su tipo, su fecha y su importe.',
    'tipo_partida': 'Elige el tipo: depósito en tránsito, cheque pendiente de cobro u otra.',
    'sentido': 'Elige si la partida es un ingreso o un egreso pendiente.',
    'sentido_del_tipo': 'Un {tipo} es un {sentido}.',
    'partida_posterior': 'La partida es posterior al corte: el bloque de bancos la concilia con su extracto.',
    'partida_anulada': 'La partida ya está anulada.',
    # avisos y validación
    'vinculo_no_concilia': 'El saldo de la cuenta vinculada al corte ({saldo_operativo}) no es el saldo inicial del '
                           'documento ({saldo_inicial}): revisa cuál de los dos corregir.',
    'vinculo_no_concilia_validar': '{n} documento(s) vinculado(s) con la aplicación no tienen al corte el mismo saldo que '
                                   'su saldo inicial.',
    'duplica_operativo': '{n} documento(s) de la cartera inicial ya están en la aplicación con su cuenta abierta: '
                         'vincúlalos (se siguen cobrando por el flujo de siempre) o declara que son distintos, con su nota.',
}


def _error(codigo, http=400, texto=None, **extra):
    return api.ErrorApi(codigo, texto or TEXTOS.get(codigo) or servicio.TEXTOS[codigo], http, **extra)


def redondear(valor):
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


texto_importe = servicio.importe_texto


def _iso(valor):
    return valor.isoformat() if valor is not None else None


def _json(valor):
    if isinstance(valor, Decimal):
        return f'{valor:.2f}'
    return _iso(valor) if isinstance(valor, (date, datetime)) else valor


# ---------------------------------------------------------------- lectura de un envío

def leer_fecha(valor):
    """Una fecha escrita (`AAAA-MM-DD`, la de una celda de fecha de la hoja con su hora, o `DD/MM/AAAA`) o ya leída → date;
    None si viene vacía. ValueError si no es una fecha."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if not isinstance(valor, str):
        raise ValueError(TEXTOS['fecha'])
    texto = valor.strip()
    if not texto:
        return None
    iso, local = FECHA_ISO.fullmatch(texto), FECHA_LOCAL.fullmatch(texto)
    try:
        if iso:
            return date(int(iso[1]), int(iso[2]), int(iso[3]))
        if local:
            return date(int(local[3]), int(local[2]), int(local[1]))
    except ValueError:
        pass
    raise ValueError(TEXTOS['fecha'])


def leer_mes(valor):
    """`AAAA-MM` (o una fecha: su mes) → el primer día del mes; None si viene vacío. ValueError si no es un mes."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, (date, datetime)):
        return (valor.date() if isinstance(valor, datetime) else valor).replace(day=1)
    if not isinstance(valor, str):
        raise ValueError(TEXTOS['mes'])
    texto = valor.strip()
    mes = MES_ISO.fullmatch(texto)
    if mes:
        try:
            return date(int(mes[1]), int(mes[2]), 1)
        except ValueError:
            raise ValueError(TEXTOS['mes']) from None
    try:
        return leer_fecha(texto).replace(day=1)
    except (ValueError, AttributeError):
        raise ValueError(TEXTOS['mes']) from None


def leer_costo(valor):
    """El costo unitario: los formatos de `apertura.leer_importe`, con hasta seis decimales, cero o más. None si viene
    vacío; ValueError con el texto si no es un costo."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, bool):
        raise ValueError(TEXTOS['costo'])
    if isinstance(valor, int):
        numero = Decimal(valor)
    elif isinstance(valor, float):
        numero = Decimal(repr(valor))
    elif isinstance(valor, str):
        texto = valor.strip().replace('$', '').replace(' ', '').replace('\xa0', '')
        if not texto:
            return None
        if not servicio.IMPORTE_ESCRITO.fullmatch(texto):
            raise ValueError(TEXTOS['costo'])
        if ',' in texto and '.' in texto:
            texto = texto.replace('.', '').replace(',', '.') if texto.rfind(',') > texto.rfind('.') else texto.replace(',', '')
        elif ',' in texto:
            texto = texto.replace(',', '.')
        try:
            numero = Decimal(texto)
        except InvalidOperation:
            raise ValueError(TEXTOS['costo']) from None
    else:
        raise ValueError(TEXTOS['costo'])
    if not numero.is_finite() or numero < 0 or numero >= COSTO_MAX:
        raise ValueError(TEXTOS['costo'])
    redondo = numero.quantize(COSTO_DECIMALES)
    if abs(redondo - numero) > Decimal('0.000000001'):
        raise ValueError(TEXTOS['costo'])
    return redondo


def leer_entero(valor, *, cero=False, maximo=CANTIDAD_MAX):
    """Un entero (número o texto de cifras; de una celda numérica de la hoja, `10` o `10.0`). None si viene vacío;
    ValueError si no es un entero mayor que cero (o, con `cero`, cero o más)."""
    texto = TEXTOS['entero_cero' if cero else 'entero']
    if valor is None or valor == '':
        return None
    if isinstance(valor, bool):
        raise ValueError(texto)
    if isinstance(valor, float):
        if not valor.is_integer():
            raise ValueError(texto)
        valor = int(valor)
    if isinstance(valor, str):
        limpio = valor.strip()
        if limpio.endswith('.0'):
            limpio = limpio[:-2]
        if not limpio:
            return None
        if not (limpio.isascii() and limpio.isdigit() and len(limpio) <= 10):
            raise ValueError(texto)
        valor = int(limpio)
    if not isinstance(valor, int) or valor < (0 if cero else 1) or valor > maximo:
        raise ValueError(texto)
    return valor


def normalizar_numero(numero):
    """Un número de comprobante del SRI escrito sin los ceros (`1-1-123`) se completa (`001-001-000000123`); lo demás queda
    como se escribió (sin espacios sobrantes)."""
    numero = ' '.join(str(numero or '').split())
    partes = NUMERO_SRI.fullmatch(numero)
    if partes:
        return f'{int(partes[1]):03d}-{int(partes[2]):03d}-{int(partes[3]):09d}'
    return numero


def normalizar_identificacion(identificacion, importada=False):
    """La identificación sin espacios. Leída de un archivo, una cédula (10) o un RUC (13) en una celda numérica pierde el
    cero de delante (provincias 01 a 09): 9 y 12 cifras se completan con ese cero."""
    identificacion = ''.join(str(identificacion or '').split())
    if importada and identificacion.isascii() and identificacion.isdigit() and len(identificacion) in (9, 12):
        return '0' + identificacion
    return identificacion


def _tipo_identificacion(identificacion):
    if identificacion.isascii() and identificacion.isdigit():
        return {13: '04', 10: '05'}.get(len(identificacion), '')
    return ''


class Lector:
    """Lee los campos de un objeto enviado con sus errores en `errores`, bajo `prefijo` (`auxiliares.3.documento`)."""

    def __init__(self, datos, prefijo, errores):
        self.datos, self.prefijo, self.errores = datos, prefijo, errores

    def clave(self, campo):
        return f'{self.prefijo}.{campo}' if self.prefijo else campo

    def error(self, campo, texto):
        self.errores.agregar(self.clave(campo), texto)

    def texto(self, campo, maximo, obligatorio=None):
        valor = self.datos.get(campo)
        if isinstance(valor, (int, float)) and not isinstance(valor, bool) and campo != 'identificacion':
            valor = str(valor)
        valor = servicio._texto(valor)
        if valor is None:
            self.error(campo, TEXTOS['texto'].format(maximo=maximo))
            return ''
        if not valor:
            if obligatorio:
                self.error(campo, obligatorio)
            return ''
        if len(valor) > maximo:
            self.error(campo, TEXTOS['largo'].format(maximo=maximo))
            return ''
        if servicio.con_control(valor):
            self.error(campo, servicio.TEXTOS['caracteres_de_control'])
            return ''
        return valor

    def fecha(self, campo):
        try:
            return leer_fecha(self.datos.get(campo))
        except ValueError as e:
            self.error(campo, str(e))
            return None

    def mes(self, campo, obligatorio=None):
        try:
            valor = leer_mes(self.datos.get(campo))
        except ValueError as e:
            self.error(campo, str(e))
            return None
        if valor is None and obligatorio:
            self.error(campo, obligatorio)
        return valor

    def importe(self, campo, *, obligatorio=False, positivo=True, negativo=False):
        try:
            valor = servicio.leer_importe(self.datos.get(campo))
        except ValueError as e:
            self.error(campo, str(e))
            return None
        if valor is None:
            if obligatorio:
                self.error(campo, TEXTOS['importe_falta'])
            return None
        if not negativo and valor < 0:
            self.error(campo, TEXTOS['no_negativo'])
            return None
        if positivo and valor <= 0:
            self.error(campo, TEXTOS['positivo'])
            return None
        return valor

    def entero(self, campo, *, obligatorio=None, cero=False, maximo=CANTIDAD_MAX):
        try:
            valor = leer_entero(self.datos.get(campo), cero=cero, maximo=maximo)
        except ValueError as e:
            self.error(campo, str(e))
            return None
        if valor is None and obligatorio:
            self.error(campo, obligatorio)
        return valor

    def ident(self, campo):
        valor = self.datos.get(campo)
        if valor in (None, ''):
            return None
        identificador = servicio._entero(valor)
        if identificador is None:
            self.error(campo, TEXTOS['id'])
        return identificador

    def booleano(self, campo):
        return servicio._booleano(self.datos, campo, self.errores, TEXTOS['booleano'], clave=self.clave(campo))

    def objeto(self, campo, texto):
        valor = self.datos.get(campo)
        if valor is None:
            return {}
        if not isinstance(valor, dict):
            self.error(campo, texto or TEXTOS['objeto'])
            return None
        return valor


@dataclass
class Pedido:
    """Un auxiliar leído de un envío, listo para comprobarse contra la apertura y escribirse."""
    posicion: int
    prefijo: str
    linea: object
    campos: dict
    sucede_a: int | None = None
    antecesor: object = None
    extra: dict = field(default_factory=dict)


def _leer(enviado, naturaleza, prefijo, errores, corte, importado=False):
    """Los campos del modelo de un auxiliar de `naturaleza` (la de su línea) a partir de lo enviado (la forma de GET
    apertura/<id>/auxiliares/: `tercero`, `documento`, `inventario`, `banco`, `activo`, `tributario`, más `saldo_inicial`,
    `nota`, `distinto_de_operativo`, `cxc_id`, `cxp_id`, `sucede_a`), con sus errores bajo `prefijo`. Devuelve
    `(campos, sucede_a)` o `(None, None)` si no es un objeto."""
    if not isinstance(enviado, dict):
        errores.agregar(prefijo, TEXTOS['auxiliar'])
        return None, None
    leer = Lector(enviado, prefijo, errores)
    campos = {'naturaleza': naturaleza, 'nota': leer.texto('nota', NOTA_MAX)}
    sucede_a = leer.ident('sucede_a')
    distinto = leer.booleano('distinto_de_operativo')
    if naturaleza == 'inventario':
        saldo = None
    else:
        saldo = leer.importe('saldo_inicial', obligatorio=True)
    if naturaleza in CARTERA:
        campos.update(_leer_cartera(leer, naturaleza, saldo, corte, importado))
        campos['distinto_de_operativo'] = distinto
        if distinto and not campos['nota']:
            leer.error('nota', TEXTOS['distinto_con_nota'])
    else:
        if distinto:
            leer.error('distinto_de_operativo', TEXTOS['distinto_solo_cartera'])
        for campo, texto in (('cxc_id', 'cxc_de_cliente'), ('cxp_id', 'cxp_de_proveedor')):
            if enviado.get(campo) not in (None, ''):
                leer.error(campo, TEXTOS[texto])
        lectores = {'inventario': _leer_inventario, 'banco': _leer_banco, 'activo': _leer_activo,
                    'tributario': _leer_tributario}
        campos.update(lectores[naturaleza](leer, corte))
        if naturaleza == 'inventario':
            saldo = campos.pop('_saldo', None)
            pedido = enviado.get('saldo_inicial')
            if saldo is not None and pedido not in (None, ''):
                try:
                    escrito = servicio.leer_importe(pedido)
                except ValueError as e:
                    leer.error('saldo_inicial', str(e))
                else:
                    if escrito != saldo:
                        leer.error('saldo_inicial', TEXTOS['valor_distinto'].format(calculado=texto_importe(saldo)))
    campos['saldo_inicial'] = saldo
    return campos, sucede_a


def _leer_cartera(leer, naturaleza, saldo, corte, importado):
    tercero = leer.objeto('tercero', TEXTOS['tercero'])
    documento = leer.objeto('documento', TEXTOS['objeto'])
    campos = {}
    if tercero is None:
        tercero = {}
    de_tercero = Lector(tercero, leer.clave('tercero'), leer.errores)
    identificacion = de_tercero.texto('identificacion', 20, obligatorio=TEXTOS['identificacion'])
    identificacion = normalizar_identificacion(identificacion, importado)
    if identificacion and not IDENTIFICACION.fullmatch(identificacion):
        de_tercero.error('identificacion', TEXTOS['identificacion_formato'])
    tipo = tercero.get('tipo_identificacion')
    if tipo in (None, ''):
        tipo = _tipo_identificacion(identificacion)
    elif tipo not in TIPOS_IDENTIFICACION:
        de_tercero.error('tipo_identificacion', TEXTOS['tipo_identificacion'])
        tipo = ''
    campos.update(tercero_identificacion=identificacion, tercero_tipo_identificacion=tipo,
                  tercero_nombre=de_tercero.texto('nombre', 300, obligatorio=TEXTOS['nombre_tercero']))
    if documento is None:
        documento = {}
    de_documento = Lector(documento, leer.clave('documento'), leer.errores)
    numero = normalizar_numero(de_documento.texto('numero', 40))
    tipo_documento = documento.get('tipo')
    if tipo_documento in (None, ''):
        tipo_documento = '01' if numero else ''
    elif not (isinstance(tipo_documento, str) and TIPO_DOCUMENTO.fullmatch(tipo_documento)):
        de_documento.error('tipo', TEXTOS['tipo_documento'])
        tipo_documento = ''
    fecha, vencimiento = de_documento.fecha('fecha'), de_documento.fecha('vencimiento')
    if fecha is not None and corte is not None and fecha > corte:
        de_documento.error('fecha', TEXTOS['documento_posterior'].format(fecha=fecha))
    if fecha is not None and vencimiento is not None and vencimiento < fecha:
        de_documento.error('vencimiento', TEXTOS['vencimiento_anterior'])
    clave_acceso = de_documento.texto('clave_acceso', 49)
    clave_acceso = ''.join(clave_acceso.split())
    if clave_acceso and not CLAVE_ACCESO.fullmatch(clave_acceso):
        de_documento.error('clave_acceso', TEXTOS['clave_acceso'])
    total = de_documento.importe('total')
    if total is not None and saldo is not None and saldo > total:
        de_documento.error('total', TEXTOS['total_menor'].format(saldo=texto_importe(saldo), total=texto_importe(total)))
    campos.update(documento_tipo=tipo_documento, documento_numero=numero, documento_fecha=fecha, vencimiento=vencimiento,
                  clave_acceso=clave_acceso, documento_total=total)
    propio, ajeno = ('cxc_id', 'cxp_id') if naturaleza == 'cliente' else ('cxp_id', 'cxc_id')
    campos[propio] = leer.ident(propio)
    campos[ajeno] = None
    if leer.datos.get(ajeno) not in (None, ''):
        leer.error(ajeno, TEXTOS['cxc_de_cliente' if ajeno == 'cxc_id' else 'cxp_de_proveedor'])
    return campos


def _leer_inventario(leer, corte):
    datos = leer.objeto('inventario', TEXTOS['inventario'])
    if datos is None:
        return {'_saldo': None}
    if not datos:
        leer.error('inventario', TEXTOS['inventario'])
        return {'_saldo': None}
    inv = Lector(datos, leer.clave('inventario'), leer.errores)
    producto = inv.ident('producto_id')
    if producto is None and datos.get('producto_id') in (None, ''):
        inv.error('producto_id', TEXTOS['producto_id'])
    almacen = inv.texto('almacen', 60) or 'principal'
    cantidad = inv.entero('cantidad', obligatorio=TEXTOS['entero'])
    try:
        costo = leer_costo(datos.get('costo_unitario'))
    except ValueError as e:
        inv.error('costo_unitario', str(e))
        costo = None
    else:
        if costo is None:
            inv.error('costo_unitario', TEXTOS['costo'])
    saldo = None
    if cantidad is not None and costo is not None:
        saldo = redondear(Decimal(cantidad) * costo)
        if saldo <= 0:
            inv.error('costo_unitario', TEXTOS['valor_cero'])
            saldo = None
        elif saldo >= servicio.IMPORTE_MAX:
            inv.error('cantidad', servicio.TEXTOS['grande'])
            saldo = None
    return {'producto_id': producto, 'almacen': almacen, 'cantidad': cantidad, 'costo_unitario': costo, '_saldo': saldo}


def _leer_banco(leer, corte):
    datos = leer.objeto('banco', TEXTOS['banco'])
    if not datos:
        if datos is not None:
            leer.error('banco', TEXTOS['banco'])
        return {}
    banco = Lector(datos, leer.clave('banco'), leer.errores)
    return {'banco_nombre': banco.texto('nombre', 80, obligatorio=TEXTOS['nombre_banco']),
            'banco_numero': ''.join(banco.texto('numero', 30).split()),
            'saldo_extracto': banco.importe('saldo_extracto', positivo=False, negativo=True),
            'fecha_extracto': banco.fecha('fecha_extracto')}


def _leer_activo(leer, corte):
    datos = leer.objeto('activo', TEXTOS['activo'])
    if not datos:
        if datos is not None:
            leer.error('activo', TEXTOS['activo'])
        return {}
    activo = Lector(datos, leer.clave('activo'), leer.errores)
    adquisicion = activo.fecha('fecha_adquisicion')
    if adquisicion is not None and corte is not None and adquisicion > corte:
        activo.error('fecha_adquisicion', TEXTOS['adquisicion_posterior'])
    return {'descripcion': activo.texto('descripcion', 200, obligatorio=TEXTOS['descripcion_activo']),
            'fecha_adquisicion': adquisicion, 'costo': activo.importe('costo', positivo=False),
            'depreciacion_acumulada': activo.importe('depreciacion_acumulada', positivo=False),
            'vida_util_meses': activo.entero('vida_util_meses', cero=True, maximo=VIDA_MAX)}


def _leer_tributario(leer, corte):
    datos = leer.objeto('tributario', TEXTOS['tributario'])
    if not datos:
        if datos is not None:
            leer.error('tributario', TEXTOS['tributario'])
        return {}
    trib = Lector(datos, leer.clave('tributario'), leer.errores)
    concepto = datos.get('concepto')
    if concepto not in VALORES_CONCEPTO:
        trib.error('concepto', TEXTOS['concepto'])
        concepto = ''
    periodo = trib.mes('periodo', obligatorio=TEXTOS['periodo'])
    if periodo is not None and corte is not None and periodo > corte.replace(day=1):
        trib.error('periodo', TEXTOS['periodo_posterior'])
    formulario = trib.texto('formulario', 4)
    if formulario and not FORMULARIO.fullmatch(formulario):
        trib.error('formulario', TEXTOS['formulario'])
    casillero = trib.texto('casillero', 6)
    if casillero and not CASILLERO.fullmatch(casillero):
        trib.error('casillero', TEXTOS['casillero'])
    return {'concepto': concepto, 'periodo': periodo, 'formulario': formulario, 'casillero': casillero,
            'fuente_texto': trib.texto('fuente', 200)}


# ---------------------------------------------------------------- claves: unicidad y linaje

def clave_natural(c, naturaleza=None):
    """La clave con que un auxiliar de una sustituta se une al de la apertura que sustituye (Parte C, linaje), o None si
    no tiene (un activo, un documento sin número). `c`: dict de campos o un AuxiliarApertura."""
    valor = c.get if isinstance(c, dict) else (lambda campo: getattr(c, campo))
    n = naturaleza or valor('naturaleza')
    if n in CARTERA:
        return (n, valor('tercero_identificacion'), valor('documento_tipo'), valor('documento_numero')) \
            if valor('documento_numero') else None
    if n == 'inventario':
        return (n, valor('producto_id'), valor('almacen'))
    if n == 'banco':
        return (n, valor('banco_nombre'), valor('banco_numero'))
    if n == 'tributario':
        return (n, valor('concepto'), valor('periodo'), valor('casillero'))
    return None


# Las UNIQUE parciales de AuxiliarApertura entre los vigentes de una apertura: (nombre, campo del envío donde se dice,
# función de la clave). La de bancos lleva la línea, como su restricción.
UNICAS = (
    ('documento', 'documento.numero', lambda c, linea: (c['naturaleza'], c['tercero_identificacion'], c['documento_tipo'],
                                                         c['documento_numero'])
     if c['naturaleza'] in CARTERA and c.get('documento_numero') else None),
    ('clave_acceso', 'documento.clave_acceso', lambda c, linea: c.get('clave_acceso') or None),
    ('producto', 'inventario.almacen', lambda c, linea: (c.get('producto_id'), c.get('almacen'))
     if c['naturaleza'] == 'inventario' else None),
    ('banco', 'banco.numero', lambda c, linea: (linea, c.get('banco_nombre'), c.get('banco_numero'))
     if c['naturaleza'] == 'banco' else None),
    ('tributario', 'tributario.periodo', lambda c, linea: (c.get('concepto'), c.get('periodo'), c.get('casillero'))
     if c['naturaleza'] == 'tributario' else None),
    ('cxc', 'cxc_id', lambda c, linea: c.get('cxc_id')),
    ('cxp', 'cxp_id', lambda c, linea: c.get('cxp_id')),
    ('importado', 'documento_importado_id', lambda c, linea: c.get('documento_importado_id')),
)
CAMPOS_DE_CLAVES = ('id', 'linea_id', 'naturaleza', 'tercero_identificacion', 'documento_tipo', 'documento_numero',
                    'clave_acceso', 'producto_id', 'almacen', 'banco_nombre', 'banco_numero', 'concepto', 'periodo',
                    'casillero', 'cxc_id', 'cxp_id', 'documento_importado_id')


def _existentes(apertura, sin=()):
    """`{nombre de la UNIQUE: {clave: id}}` de los auxiliares vigentes de la apertura (menos `sin`, los que se van a
    anular). Una consulta."""
    claves = {nombre: {} for nombre, _, _ in UNICAS}
    sin = set(sin)
    for fila in AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE).values(*CAMPOS_DE_CLAVES):
        if fila['id'] in sin:
            continue
        for nombre, _, clave in UNICAS:
            valor = clave(fila, fila['linea_id'])
            if valor is not None:
                claves[nombre][valor] = fila['id']
    return claves


# ---------------------------------------------------------------- la cartera de la aplicación

def _cxc_abiertas():
    """`{(identificación, número): (cxc_id, número)}` de las cuentas por cobrar con saldo: el número es el de la factura o,
    si la cuenta nació de una nota de débito, el de esa nota. Una consulta."""
    from core.comprobantes.models import NotaDebito
    from core.pos.models import CtasCollect
    nota = NotaDebito.objects.filter(cuenta_por_cobrar=OuterRef('pk')).values('voucher_number_full')[:1]
    abiertas = {}
    for pk, dni, factura, nd in (CtasCollect.objects.filter(saldo__gt=0).annotate(nd=Subquery(nota))
                                 .values_list('id', 'sale__client__dni', 'sale__voucher_number_full', 'nd')):
        numero = normalizar_numero(nd or factura)
        abiertas[(normalizar_identificacion(dni), numero)] = (pk, numero)
    return abiertas


def _numero_de_compra(estab, pto, secuencial, numero):
    return normalizar_numero(f'{estab}-{pto}-{secuencial}' if secuencial else (numero or ''))


def _cxp_abiertas():
    """`{(identificación, número): (cxp_id, número)}` de las cuentas por pagar con saldo. Una consulta."""
    from core.pos.models import DebtsPay
    abiertas = {}
    for pk, ruc, estab, pto, secuencial, numero in DebtsPay.objects.filter(saldo__gt=0).values_list(
            'id', 'purchase__provider__ruc', 'purchase__estab', 'purchase__pto_emi', 'purchase__secuencial',
            'purchase__number'):
        numero = _numero_de_compra(estab, pto, secuencial, numero)
        abiertas[(normalizar_identificacion(ruc), numero)] = (pk, numero)
    return abiertas


def duplicados_operativos(auxiliares):
    """Los auxiliares propios (sin vínculo y no declarados distintos) que coinciden por identificación y número con un
    documento de la aplicación con su cuenta abierta (Parte C, regla 4). `auxiliares`: `[(referencia, naturaleza,
    identificación, número)]`. Devuelve `[(referencia, {"cxc_id" | "cxp_id", "numero"})]`. Una consulta por naturaleza
    presente."""
    clientes = [a for a in auxiliares if a[1] == 'cliente' and a[3]]
    proveedores = [a for a in auxiliares if a[1] == 'proveedor' and a[3]]
    encontrados = []
    for grupo, abiertas, campo in ((clientes, _cxc_abiertas, 'cxc_id'), (proveedores, _cxp_abiertas, 'cxp_id')):
        if not grupo:
            continue
        cuentas = abiertas()
        for referencia, _, identificacion, numero in grupo:
            cuenta = cuentas.get((identificacion, normalizar_numero(numero)))
            if cuenta is not None:
                encontrados.append((referencia, {campo: cuenta[0], 'numero': cuenta[1]}))
    return encontrados


def _cuentas_operativas(ids_cxc, ids_cxp):
    """`{('cxc' | 'cxp', id): {"identificacion", "numero"}}` de las cuentas por cobrar y por pagar pedidas que existen en la
    empresa. Una consulta por tipo."""
    from core.comprobantes.models import NotaDebito
    from core.pos.models import CtasCollect, DebtsPay
    cuentas = {}
    if ids_cxc:
        nota = NotaDebito.objects.filter(cuenta_por_cobrar=OuterRef('pk')).values('voucher_number_full')[:1]
        for pk, dni, factura, nd in (CtasCollect.objects.filter(pk__in=sorted(ids_cxc)).annotate(nd=Subquery(nota))
                                     .values_list('id', 'sale__client__dni', 'sale__voucher_number_full', 'nd')):
            cuentas[('cxc', pk)] = {'identificacion': normalizar_identificacion(dni), 'numero': normalizar_numero(nd or factura)}
    if ids_cxp:
        for pk, ruc, estab, pto, secuencial, numero in DebtsPay.objects.filter(pk__in=sorted(ids_cxp)).values_list(
                'id', 'purchase__provider__ruc', 'purchase__estab', 'purchase__pto_emi', 'purchase__secuencial',
                'purchase__number'):
            cuentas[('cxp', pk)] = {'identificacion': normalizar_identificacion(ruc),
                                    'numero': _numero_de_compra(estab, pto, secuencial, numero)}
    return cuentas


def saldos_al_corte(vinculados, corte):
    """`{('cxc' | 'cxp', id): Decimal}` del saldo operativo al corte de las cuentas vinculadas que existen
    (saldos_operativos). `vinculados`: `[('cxc' | 'cxp', id)]`."""
    cxc = [i for t, i in vinculados if t == 'cxc']
    cxp = [i for t, i in vinculados if t == 'cxp']
    saldos = {}
    if cxc:
        saldos.update({('cxc', k): v for k, v in saldos_operativos.cxc_a_fecha(cxc, corte).items()})
    if cxp:
        saldos.update({('cxp', k): v for k, v in saldos_operativos.cxp_a_fecha(cxp, corte).items()})
    return saldos


def _vinculo_de(aux):
    """`('cxc' | 'cxp', id)` del vínculo operativo de un auxiliar (dict o modelo), o None."""
    valor = aux.get if isinstance(aux, dict) else (lambda campo: getattr(aux, campo))
    if valor('cxc_id') is not None:
        return 'cxc', valor('cxc_id')
    if valor('cxp_id') is not None:
        return 'cxp', valor('cxp_id')
    return None


def _terceros_de_la_aplicacion(pedidos):
    """El cliente o proveedor de la aplicación con la misma identificación (se anota solo si hay uno): `{(naturaleza,
    identificación): id}`. Una consulta por naturaleza presente."""
    from core.pos.models import Client, Provider
    por_naturaleza = defaultdict(set)
    for p in pedidos:
        if p.campos['naturaleza'] in CARTERA and p.campos.get('tercero_identificacion'):
            por_naturaleza[p.campos['naturaleza']].add(p.campos['tercero_identificacion'])
    encontrados = {}
    for naturaleza, modelo, campo in (('cliente', Client, 'dni'), ('proveedor', Provider, 'ruc')):
        if not por_naturaleza.get(naturaleza):
            continue
        vistos = defaultdict(list)
        for pk, identificacion in modelo.objects.filter(**{f'{campo}__in': sorted(por_naturaleza[naturaleza])}).values_list(
                'id', campo):
            vistos[identificacion].append(pk)
        encontrados.update({(naturaleza, i): ids[0] for i, ids in vistos.items() if len(ids) == 1})
    return encontrados


# ---------------------------------------------------------------- crear (alta con linaje)

def _lineas_de(apertura, ids):
    """`{id: LineaApertura}` (con su cuenta) de las líneas no retiradas de la apertura. Una consulta."""
    return {linea.pk: linea for linea in LineaApertura.objects.filter(apertura=apertura, pk__in=sorted(ids), retirada=False)
            .select_related('cuenta')}


def naturaleza_de(apertura, linea):
    """El detalle que vale para la línea (apertura.detalle_de): el auxiliar que su cuenta declara mientras la apertura se
    prepara; la copia fijada cuando está confirmada."""
    return servicio.detalle_de(linea, apertura.estado in EN_PREPARACION)


def preparar(apertura, enviados, errores, *, ajuste=None, anulables=(), importado=False):
    """Lee y comprueba los auxiliares enviados para la apertura: `[(posicion, prefijo, dict)]`, cada dict con su
    `linea_id` y la forma de POST apertura/<id>/auxiliares/. No escribe nada. Deja en `errores` todo lo que no vale, por
    posición; las naturalezas que no son las de su línea van aparte (409 `auxiliar_no_concilia`, lo decide quien llama):
    devuelve `(pedidos, naturaleza_distinta)` con `naturaleza_distinta = [(posicion, linea_id)]`.

    `anulables`: ids de auxiliares vigentes que se anulan en la misma operación (`reemplazar`): no cuentan como repetidos ni
    como sucesores vigentes. `ajuste`: en un ajuste (Parte E) `sucede_a` es un auxiliar de la misma apertura (vigente o
    anulado por ese ajuste). Consultas: las líneas, los productos, las cuentas operativas vinculadas, los terceros de la
    aplicación, los vigentes de la apertura y, con linaje, los de la apertura sustituida: ninguna por auxiliar."""
    corte = apertura.fecha_corte
    pedidas = {servicio._entero(d.get('linea_id')) for _, _, d in enviados if isinstance(d, dict)}
    lineas = _lineas_de(apertura, [i for i in pedidas if i is not None])
    pedidos, distintas = [], []
    for posicion, prefijo, enviado in enviados:
        if not isinstance(enviado, dict):
            errores.agregar(prefijo, TEXTOS['auxiliar'])
            continue
        linea_id = servicio._entero(enviado.get('linea_id'))
        linea = lineas.get(linea_id)
        if linea is None:
            errores.agregar(f'{prefijo}.linea_id', TEXTOS['linea_no_existe'] if linea_id else TEXTOS['linea_id'])
            continue
        naturaleza = naturaleza_de(apertura, linea)
        pedida = enviado.get('naturaleza')
        if not naturaleza or (pedida not in (None, '') and pedida != naturaleza):
            distintas.append((posicion, linea.pk))
            continue
        campos, sucede_a = _leer(enviado, naturaleza, prefijo, errores, corte, importado)
        if campos is not None:
            pedidos.append(Pedido(posicion=posicion, prefijo=prefijo, linea=linea, campos=campos, sucede_a=sucede_a))
    if distintas:
        return pedidos, distintas
    _comprobar_productos(pedidos, errores)
    _comprobar_vinculos(pedidos, errores)
    terceros = _terceros_de_la_aplicacion(pedidos)
    for p in pedidos:
        if p.campos['naturaleza'] in CARTERA:
            tercero = terceros.get((p.campos['naturaleza'], p.campos['tercero_identificacion']))
            p.campos['cliente_id' if p.campos['naturaleza'] == 'cliente' else 'proveedor_id'] = tercero
    _comprobar_repetidos(apertura, pedidos, errores, anulables)
    _resolver_linaje(apertura, pedidos, errores, ajuste, anulables)
    return pedidos, []


def _comprobar_productos(pedidos, errores):
    from core.pos.models import Product
    ids = {p.campos.get('producto_id') for p in pedidos if p.campos['naturaleza'] == 'inventario' and p.campos.get('producto_id')}
    productos = {pk: (codigo, nombre) for pk, codigo, nombre in
                 Product.objects.filter(pk__in=sorted(ids)).values_list('id', 'code', 'name')} if ids else {}
    for p in pedidos:
        if p.campos['naturaleza'] != 'inventario' or not p.campos.get('producto_id'):
            continue
        producto = productos.get(p.campos.get('producto_id'))
        if producto is None:
            errores.agregar(f'{p.prefijo}.inventario.producto_id', TEXTOS['producto_no_existe'])
        else:
            p.campos['producto_codigo'], p.campos['producto_nombre'] = producto[0][:20], producto[1][:150]


def _comprobar_vinculos(pedidos, errores):
    """Cada cuenta por cobrar o por pagar pedida existe en la empresa y es del mismo tercero; se copian su número y su saldo
    operativo al corte."""
    ids_cxc = {p.campos['cxc_id'] for p in pedidos if p.campos.get('cxc_id')}
    ids_cxp = {p.campos['cxp_id'] for p in pedidos if p.campos.get('cxp_id')}
    if not ids_cxc and not ids_cxp:
        return
    cuentas = _cuentas_operativas(ids_cxc, ids_cxp)
    for p in pedidos:
        vinculo = _vinculo_de(p.campos)
        if vinculo is None:
            continue
        cuenta, campo = cuentas.get(vinculo), f'{vinculo[0]}_id'
        if cuenta is None:
            errores.agregar(f'{p.prefijo}.{campo}', TEXTOS[f'{vinculo[0]}_no_existe'])
        elif p.campos.get('tercero_identificacion') and cuenta['identificacion'] != p.campos['tercero_identificacion']:
            errores.agregar(f'{p.prefijo}.{campo}', TEXTOS['otro_tercero'].format(
                cuenta=cuenta['numero'], tercero='cliente' if vinculo[0] == 'cxc' else 'proveedor',
                identificacion=cuenta['identificacion']))
        else:
            p.campos['vinculo_numero'] = cuenta['numero'][:60]
            p.extra['vinculo'] = vinculo


def _comprobar_repetidos(apertura, pedidos, errores, anulables):
    existentes = _existentes(apertura, anulables)
    en_lista = {nombre: {} for nombre, _, _ in UNICAS}
    for p in pedidos:
        for nombre, campo, clave in UNICAS:
            valor = clave(p.campos, p.linea.pk)
            if valor is None or (isinstance(valor, tuple) and None in valor):
                continue
            if valor in en_lista[nombre]:
                errores.agregar(f'{p.prefijo}.{campo}', TEXTOS['repetido_lista'].format(posicion=en_lista[nombre][valor]))
            elif valor in existentes[nombre]:
                errores.agregar(f'{p.prefijo}.{campo}', TEXTOS['repetido_apertura'].format(id=existentes[nombre][valor]))
            else:
                en_lista[nombre][valor] = p.posicion


def _resolver_linaje(apertura, pedidos, errores, ajuste, anulables):
    """Une cada pedido con su antecesor: por `sucede_a` o, en una sustituta, por su clave natural exacta (Parte C)."""
    origen = apertura.pk if ajuste is not None else apertura.sustituye_id
    explicitos = [p for p in pedidos if p.sucede_a is not None]
    if explicitos and origen is None:
        for p in explicitos:
            errores.agregar(f'{p.prefijo}.sucede_a', TEXTOS['sucede_a_sin_anterior'])
        return
    if origen is None:
        return
    anulables = set(anulables)
    candidatos = AuxiliarApertura.objects.filter(apertura_id=origen)
    if ajuste is None:   # en una sustituta: los vigentes de la sustituida (por clave natural, todos; por sucede_a, los pedidos)
        candidatos = candidatos.filter(Q(estado=VIGENTE) | Q(pk__in=[p.sucede_a for p in explicitos]))
    else:
        candidatos = candidatos.filter(pk__in=[p.sucede_a for p in explicitos])
    antecesores = {a.pk: a for a in candidatos}
    con_sucesor = set(AuxiliarApertura.objects.filter(antecesor_id__in=list(antecesores), estado=VIGENTE)
                      .exclude(pk__in=anulables).values_list('antecesor_id', flat=True)) if antecesores else set()
    usados = {}
    for p in explicitos:
        antecesor = antecesores.get(p.sucede_a)
        campo = f'{p.prefijo}.sucede_a'
        if antecesor is None:
            errores.agregar(campo, TEXTOS['sucede_a_otra'])
        elif antecesor.estado != VIGENTE and not (ajuste is not None and antecesor.anulado_por_ajuste_id == ajuste.pk):
            errores.agregar(campo, TEXTOS['sucede_a_anulado'])
        elif antecesor.pk in con_sucesor:
            errores.agregar(campo, TEXTOS['sucede_a_con_sucesor'])
        elif antecesor.pk in usados:
            errores.agregar(campo, TEXTOS['sucede_a_repetido'].format(posicion=usados[antecesor.pk]))
        elif antecesor.naturaleza != p.campos['naturaleza'] or (
                p.campos['naturaleza'] in CARTERA
                and antecesor.tercero_identificacion != p.campos.get('tercero_identificacion')):
            errores.agregar(campo, TEXTOS['sucede_a_distinto'])
        else:
            usados[antecesor.pk] = p.posicion
            p.antecesor = antecesor
    if ajuste is not None:
        return
    por_clave = {}
    for antecesor in antecesores.values():
        clave = clave_natural(antecesor) if antecesor.estado == VIGENTE else None
        if clave is not None and antecesor.pk not in con_sucesor:
            por_clave.setdefault(clave, antecesor)
    for p in pedidos:
        if p.sucede_a is not None:
            continue
        antecesor = por_clave.get(clave_natural(p.campos))
        if antecesor is not None and antecesor.pk not in usados:
            usados[antecesor.pk] = p.posicion
            p.antecesor = antecesor


def insertar(request, apertura, pedidos, *, ajuste=None):
    """Escribe los pedidos ya comprobados por lotes (lotes.MODULOS_CON_LOTES: empresa fijada y referencias validadas antes
    con `objects`). Devuelve los AuxiliarApertura creados, en el orden de los pedidos."""
    por_id, por_nombre = inicio_contable.autor(request)
    ahora = timezone.now()
    filas = []
    for p in pedidos:
        antecesor = p.antecesor
        filas.append(AuxiliarApertura(
            company_id=apertura.company_id, apertura_id=apertura.pk, linea_id=p.linea.pk, cuenta_id=p.linea.cuenta_id,
            ajuste=ajuste, creado_por_id=por_id, creado_por_nombre=por_nombre, creado_en=ahora,
            antecesor_id=antecesor.pk if antecesor is not None else None,
            raiz_id=(antecesor.raiz_id or antecesor.pk) if antecesor is not None else None,
            **p.campos))
    return AuxiliarApertura.objects.bulk_create(filas, batch_size=lotes.TAMANO_LOTE)


def crear(request, apertura, auxiliares, *, ajuste=None):
    """Alta de auxiliares vigentes en `apertura`, dentro de la transacción de quien llama y con la apertura ya bloqueada.

    `auxiliares`: lista de dicts con la forma de `POST apertura/<id>/auxiliares/` (`linea_id`, los campos de su
    naturaleza, `saldo_inicial`, `cxc_id?`, `cxp_id?`, `distinto_de_operativo?`, `nota?`, `sucede_a?`). Linaje: con
    `sucede_a` (o, en una apertura que sustituye a otra, por clave natural exacta) el nuevo lleva `antecesor` y hereda la
    `raiz` del anterior. `ajuste`: el AjusteApertura que los crea, si nacen de un ajuste. Devuelve los AuxiliarApertura
    creados, en el orden recibido. No sube la versión de la apertura ni audita: lo hace quien llama, una vez, con todos
    sus cambios; tampoco decide A ≤ I + J (quien llama lo comprueba al final). Errores: api.ErrorApi con `errores` por
    posición (`auxiliares.<n>.<campo>`).

    Lo que quien llama debe saber (P1): no bloquea las filas operativas de los vínculos (paso 0 del orden global): si los
    necesita estables, las bloquea él antes que la apertura. En un ajuste, el antecesor de un `sucede_a` puede estar
    vigente o anulado por ese mismo ajuste; si sigue vigente, quien llama lo anula antes de llamar si el sucesor repite su
    documento (la UNIQUE de los vigentes). No comprueba lo aplicado al linaje (`auxiliar_con_aplicaciones`): es de quien
    ajusta o confirma la sustituta."""
    errores = api.Errores()
    if not isinstance(auxiliares, list):
        errores.agregar('auxiliares', TEXTOS['auxiliares'])
        errores.comprobar()
    enviados = [(i, f'auxiliares.{i}', a) for i, a in enumerate(auxiliares)]
    pedidos, distintas = preparar(apertura, enviados, errores, ajuste=ajuste)
    if distintas:
        raise _naturaleza_distinta(apertura, distintas)
    errores.comprobar()
    return insertar(request, apertura, pedidos, ajuste=ajuste)


def _naturaleza_distinta(apertura, distintas):
    """409 `auxiliar_no_concilia` de un auxiliar que no es de la naturaleza de su línea (Parte C, regla 1)."""
    lineas = _lineas_de(apertura, {linea_id for _, linea_id in distintas})
    linea = lineas[distintas[0][1]]
    detalle = naturaleza_de(apertura, linea)
    texto = (TEXTOS['naturaleza'].format(nombre='otra naturaleza', detalle=dict(NATURALEZAS)[detalle].lower()) if detalle
             else TEXTOS['sin_detalle'].format(codigo=linea.cuenta.codigo))
    return _error('auxiliar_no_concilia', 409, texto=texto, linea_id=linea.pk, naturaleza=detalle or None,
                  posiciones=[posicion for posicion, _ in distintas])


# ---------------------------------------------------------------- auxiliar ≤ cuenta

def conciliacion(apertura, lineas_ids=None):
    """La conciliación de cada línea con detalle (o con auxiliares vigentes): `[{linea_id, cuenta, naturaleza, importe,
    ajustes, detallado, diferencia, estado}]`, con `diferencia = I + J − A` y el estado de apertura.estado_auxiliares (con
    J). Tres consultas: las líneas, lo detallado por línea y los ajustes (gancho)."""
    consulta = LineaApertura.objects.filter(apertura=apertura, retirada=False, cuenta__isnull=False).select_related('cuenta')
    if lineas_ids is not None:
        consulta = consulta.filter(pk__in=list(lineas_ids))
    lineas = list(consulta.order_by('orden'))
    if not lineas:
        return []
    detallado = servicio.detallado_por_linea(apertura)
    ajustes = ganchos.ajustes_por_cuenta(apertura)
    salida = []
    for linea in lineas:
        naturaleza = naturaleza_de(apertura, linea)
        total, filas = detallado.get(linea.pk, (CERO, 0))
        if not naturaleza and not filas:
            continue
        salida.append(_conciliacion_de(apertura, linea, naturaleza, total, filas, ajustes.get(linea.cuenta_id, CERO)))
    return salida


def _conciliacion_de(apertura, linea, naturaleza, detallado, filas, ajuste):
    importe = cobertura.importe_de(linea.debe, linea.haber)
    con_ajuste = importe + ajuste if importe is not None else None
    if not naturaleza:
        estado = 'no_concilia' if filas else 'sin_declarar'
    elif not filas:
        estado = 'sin_detalle'
    elif con_ajuste is None or detallado < con_ajuste:
        estado = 'incompleto'
    else:
        estado = 'conciliada' if detallado == con_ajuste else 'no_concilia'
    return {'linea_id': linea.pk, 'cuenta': {'id': linea.cuenta_id, 'codigo': linea.cuenta.codigo,
                                             'nombre': linea.cuenta.nombre},
            'naturaleza': naturaleza or None, 'importe': texto_importe(importe), 'ajustes': texto_importe(ajuste),
            'detallado': texto_importe(detallado), 'filas': filas,
            'diferencia': texto_importe(con_ajuste - detallado) if con_ajuste is not None else None, 'estado': estado}


def _exigir_que_concilie(apertura, linea, naturaleza):
    """Después de escribir (antes de confirmar la transacción): A ≤ I + J en la línea; si no, 409 `auxiliar_no_concilia`
    `{linea_id, importe, ajustes, detallado}` y la transacción se deshace. Devuelve la conciliación de la línea."""
    fila = AuxiliarApertura.objects.filter(linea=linea, estado=VIGENTE).aggregate(total=Sum('saldo_inicial'), filas=Count('id'))
    detallado, filas = fila['total'] or CERO, fila['filas']
    ajuste = ganchos.ajustes_por_cuenta(apertura).get(linea.cuenta_id, CERO)
    datos = _conciliacion_de(apertura, linea, naturaleza, detallado, filas, ajuste)
    importe = cobertura.importe_de(linea.debe, linea.haber)
    if importe is not None and detallado > importe + ajuste:
        raise _error('auxiliar_no_concilia', 409, texto=TEXTOS['no_concilia'].format(
            codigo=linea.cuenta.codigo, detallado=texto_importe(detallado), importe=texto_importe(importe + ajuste)),
            linea_id=linea.pk, importe=texto_importe(importe), ajustes=texto_importe(ajuste),
            detallado=texto_importe(detallado))
    return datos


# ---------------------------------------------------------------- lectura

@dataclass
class Contexto:
    """Lo que la respuesta de varios auxiliares necesita, leído con consultas agregadas (no una por auxiliar)."""
    apertura: object
    aplicado: dict
    partidas: dict
    productos: set
    rotos: set
    saldos_corte: dict
    acciones: dict


def acciones_del_rol(request, apertura):
    """Lo que el rol y la licencia dejan hacer con los auxiliares de esta apertura (antes de mirar cada uno)."""
    solo_consulta = cap.licencia(request)['solo_consulta']
    preparar_ = not solo_consulta and apertura.estado in EDITABLE and cap.tiene(request, PREPARAR)
    cobrar = (construccion.construido('cobrar') and not solo_consulta and apertura.estado == CONFIRMADA
              and cap.tiene(request, COBRAR))
    return {'preparar': preparar_, 'cobrar': cobrar}


def contexto(request, apertura, auxiliares):
    from core.importacion.models import DocumentoImportado
    from core.pos.models import CtasCollect, DebtsPay, Product
    raices = {a.raiz_id or a.pk for a in auxiliares}
    aplicado = {fila['raiz']: fila['total'] for fila in AplicacionAuxiliar.objects.filter(
        raiz_id__in=sorted(raices), estado=VIGENTE).values('raiz').annotate(total=Sum('importe')).order_by()} if raices else {}
    bancos = [a.pk for a in auxiliares if a.naturaleza == 'banco']
    partidas = defaultdict(list)
    for partida in PartidaBancoApertura.objects.filter(auxiliar_id__in=bancos).order_by('id') if bancos else ():
        partidas[partida.auxiliar_id].append(partida)
    ids_producto = {a.producto_id for a in auxiliares if a.producto_id is not None}
    productos = set(Product.objects.filter(pk__in=sorted(ids_producto)).values_list('id', flat=True)) if ids_producto else set()
    rotos = set()
    for campo, modelo, tipo in (('cxc_id', CtasCollect, 'cxc'), ('cxp_id', DebtsPay, 'cxp'),
                                ('documento_importado_id', DocumentoImportado, 'importado')):
        ids = {getattr(a, campo) for a in auxiliares if getattr(a, campo) is not None}
        if ids:
            existen = set(modelo.objects.filter(pk__in=sorted(ids)).values_list('id', flat=True))
            rotos.update((tipo, i) for i in ids - existen)
    vinculados = [v for v in (_vinculo_de(a) for a in auxiliares) if v is not None and v not in rotos]
    saldos = saldos_al_corte(vinculados, apertura.fecha_corte) if vinculados else {}
    return Contexto(apertura=apertura, aplicado=aplicado, partidas=partidas, productos=productos, rotos=rotos,
                    saldos_corte=saldos, acciones=acciones_del_rol(request, apertura))


def conciliacion_de_banco(auxiliar, partidas):
    """Parte C, regla 6: extracto + Σ ingresos en tránsito − Σ egresos pendientes = saldo en libros. Sin extracto,
    `sin_extracto`."""
    vigentes = [p for p in partidas if p.estado != 'anulada']
    ingresos = sum((p.importe for p in vigentes if p.sentido == 'ingreso'), CERO)
    egresos = sum((p.importe for p in vigentes if p.sentido == 'egreso'), CERO)
    if auxiliar.saldo_extracto is None:
        return {'estado': 'sin_extracto', 'ingresos_en_transito': texto_importe(ingresos),
                'egresos_pendientes': texto_importe(egresos), 'diferencia': None}
    diferencia = auxiliar.saldo_inicial - (auxiliar.saldo_extracto + ingresos - egresos)
    return {'estado': 'conciliada' if diferencia == 0 else 'no_concilia', 'ingresos_en_transito': texto_importe(ingresos),
            'egresos_pendientes': texto_importe(egresos), 'diferencia': texto_importe(diferencia)}


def dict_partida(partida):
    return {'id': partida.pk, 'auxiliar_id': partida.auxiliar_id, 'tipo': partida.tipo, 'sentido': partida.sentido,
            'fecha': _iso(partida.fecha), 'referencia': partida.referencia, 'descripcion': partida.descripcion,
            'importe': texto_importe(partida.importe), 'estado': partida.estado,
            'registrado_por': partida.creado_por_nombre or None, 'registrado_en': _iso(partida.creado_en),
            'anulado_por': partida.anulado_por_nombre or None, 'anulado_en': _iso(partida.anulado_en),
            'motivo_anulacion': partida.motivo_anulacion}


def pendiente_de(auxiliar):
    """Los campos de identificación que el documento todavía no tiene (los que `completar` puede llenar)."""
    if auxiliar.naturaleza not in CARTERA:
        return []
    return [campo for campo in PENDIENTES_DE_CARTERA if getattr(auxiliar, campo) in (None, '')]


def dict_auxiliar(auxiliar, ctx):
    """El auxiliar con la forma de GET apertura/<id>/auxiliares/ (especificación, Parte C): solo el bloque de su naturaleza
    lleno, los demás `null`."""
    a, n = auxiliar, auxiliar.naturaleza
    raiz = a.raiz_id or a.pk
    aplicado = ctx.aplicado.get(raiz, CERO) or CERO
    saldo = a.saldo_inicial - aplicado
    vinculo = _vinculo_de(a)
    datos_vinculo = None
    if vinculo is not None:
        roto = vinculo in ctx.rotos
        al_corte = ctx.saldos_corte.get(vinculo)
        estado = 'roto' if roto else ('no_concilia' if al_corte is not None and al_corte != a.saldo_inicial else 'vigente')
        datos_vinculo = {'tipo': vinculo[0], 'id': vinculo[1], 'numero': a.vinculo_numero or None, 'estado': estado,
                         'saldo_operativo_al_corte': texto_importe(al_corte) if not roto else None,
                         'saldo_al_vincular': texto_importe(a.vinculo_saldo_corte),
                         'url': None if roto else URL_COBRO[vinculo[0]]}
    importado = None
    if a.documento_importado_id is not None:
        importado = {'id': a.documento_importado_id,
                     'estado': 'roto' if ('importado', a.documento_importado_id) in ctx.rotos else 'vigente'}
    vigente = a.estado == VIGENTE
    editable = ctx.acciones['preparar'] and vigente
    roto = (vinculo is not None and vinculo in ctx.rotos) or (importado is not None and importado['estado'] == 'roto')
    confirmada = ctx.apertura.estado == CONFIRMADA
    lado = a.linea.debe if n == 'cliente' else a.linea.haber if n == 'proveedor' else None
    pendiente = pendiente_de(a)
    capacidades = {
        'cobrar': bool(ctx.acciones['cobrar'] and vigente and n in CARTERA and vinculo is None and not roto and saldo > 0
                       and lado is not None and lado > 0),
        'anular': bool(editable and (aplicado == 0 or not confirmada)),
        'vincular': bool(editable and n in CARTERA and vinculo is None and aplicado == 0),
        'desvincular': bool(editable and vinculo is not None),
        'completar': bool(editable and pendiente),
        'partidas': bool(editable and n == 'banco'),
    }
    datos = {
        'id': a.pk, 'linea_id': a.linea_id, 'naturaleza': n, 'estado': a.estado,
        'tercero': {'tipo_identificacion': a.tercero_tipo_identificacion, 'identificacion': a.tercero_identificacion,
                    'nombre': a.tercero_nombre,
                    **({'cliente_id': a.cliente_id} if n == 'cliente' else {'proveedor_id': a.proveedor_id})}
        if n in CARTERA else None,
        'documento': {'tipo': a.documento_tipo, 'numero': a.documento_numero, 'fecha': _iso(a.documento_fecha),
                      'vencimiento': _iso(a.vencimiento), 'clave_acceso': a.clave_acceso,
                      'total': texto_importe(a.documento_total)} if n in CARTERA else None,
        'inventario': {'producto': {'id': a.producto_id, 'codigo': a.producto_codigo, 'nombre': a.producto_nombre,
                                    'existe': a.producto_id in ctx.productos},
                       'almacen': a.almacen, 'cantidad': a.cantidad,
                       'costo_unitario': f'{a.costo_unitario:.6f}' if a.costo_unitario is not None else None,
                       'movimiento_kardex_id': a.movimiento_kardex_id} if n == 'inventario' else None,
        'banco': {'nombre': a.banco_nombre, 'numero': a.banco_numero, 'saldo_extracto': texto_importe(a.saldo_extracto),
                  'fecha_extracto': _iso(a.fecha_extracto),
                  'partidas': [dict_partida(p) for p in ctx.partidas.get(a.pk, [])],
                  'conciliacion': conciliacion_de_banco(a, ctx.partidas.get(a.pk, []))} if n == 'banco' else None,
        'activo': {'descripcion': a.descripcion, 'fecha_adquisicion': _iso(a.fecha_adquisicion),
                   'costo': texto_importe(a.costo), 'depreciacion_acumulada': texto_importe(a.depreciacion_acumulada),
                   'vida_util_meses': a.vida_util_meses} if n == 'activo' else None,
        'tributario': {'concepto': a.concepto, 'periodo': a.periodo.strftime('%Y-%m') if a.periodo else None,
                       'formulario': a.formulario, 'casillero': a.casillero, 'fuente': a.fuente_texto}
        if n == 'tributario' else None,
        'saldo_inicial': texto_importe(a.saldo_inicial), 'aplicado': texto_importe(aplicado), 'saldo': texto_importe(saldo),
        'vinculo': datos_vinculo, 'documento_importado': importado,
        'linaje': {'raiz_id': raiz, 'antecesor_id': a.antecesor_id, 'ajuste_id': a.ajuste_id},
        'pendiente': pendiente, 'distinto_de_operativo': a.distinto_de_operativo, 'nota': a.nota,
        'creado_por': a.creado_por_nombre or None, 'creado_en': _iso(a.creado_en),
        'anulado_por': a.anulado_por_nombre or None, 'anulado_en': _iso(a.anulado_en),
        'motivo_anulacion': a.motivo_anulacion,
        'capacidades': capacidades,
    }
    return datos


def apertura_corta(apertura):
    return {'id': apertura.pk, 'version': apertura.version, 'estado': apertura.estado}


def lista(request, pk, consulta):
    """GET apertura/<id>/auxiliares/?linea=&naturaleza=&estado=vigente|anulado|todos&q=&pagina=&por_pagina=: los auxiliares
    de la apertura (sin `estado`, los vigentes), por línea y por id, con la conciliación de cada línea con detalle.
    Consultas: las de `contexto` (agregadas) más el conteo, la página y la conciliación; ninguna por auxiliar."""
    errores = api.Errores()
    pagina, por_pagina = paginacion.pedida(consulta, errores)
    linea = None
    if consulta.get('linea') not in (None, ''):
        linea = servicio._entero(consulta.get('linea'))
        if linea is None:
            errores.agregar('linea', TEXTOS['linea_id'])
    naturaleza = consulta.get('naturaleza') or None
    if naturaleza is not None and naturaleza not in VALORES_NATURALEZA:
        errores.agregar('naturaleza', 'Elige una naturaleza: cliente, proveedor, inventario, banco, activo o tributario.')
    estado = consulta.get('estado') or 'vigente'
    if estado not in ESTADOS_LISTA:
        errores.agregar('estado', 'Elige el estado: vigente, anulado o todos.')
    q = ' '.join((consulta.get('q') or '').split())
    if len(q) > Q_MAX or servicio.con_control(q):
        errores.agregar('q', TEXTOS['largo'].format(maximo=Q_MAX))
    errores.comprobar()
    apertura = servicio.obtener(pk)
    filas = AuxiliarApertura.objects.filter(apertura=apertura)
    if linea is not None:
        filas = filas.filter(linea_id=linea)
    if naturaleza is not None:
        filas = filas.filter(naturaleza=naturaleza)
    if estado != 'todos':
        filas = filas.filter(estado=estado)
    if q:
        filas = filas.filter(Q(tercero_identificacion__icontains=q) | Q(tercero_nombre__icontains=q)
                             | Q(documento_numero__icontains=q) | Q(producto_codigo__icontains=q)
                             | Q(producto_nombre__icontains=q) | Q(banco_nombre__icontains=q) | Q(banco_numero__icontains=q)
                             | Q(descripcion__icontains=q) | Q(clave_acceso__icontains=q))
    total = filas.count()
    tramo = paginacion.tramo(pagina, por_pagina)
    auxiliares = list(filas.select_related('linea').order_by('linea__orden', 'id')[tramo]) if total else []
    ctx = contexto(request, apertura, auxiliares)
    return {'apertura': apertura_corta(apertura), 'auxiliares': [dict_auxiliar(a, ctx) for a in auxiliares],
            'conciliacion': conciliacion(apertura, [linea] if linea is not None else None),
            'capacidades': {'agregar': ctx.acciones['preparar'],
                            'reemplazar': ctx.acciones['preparar'] and apertura.estado == BORRADOR,
                            'importar': ctx.acciones['preparar']},
            'paginacion': paginacion.datos(pagina, por_pagina, total)}


def uno(request, apertura, auxiliar):
    """Un auxiliar con su forma de la lista (las consultas de `contexto` para uno)."""
    auxiliar = AuxiliarApertura.objects.select_related('linea').get(pk=auxiliar.pk)
    return dict_auxiliar(auxiliar, contexto(request, apertura, [auxiliar]))


# ---------------------------------------------------------------- escribir: alta, reemplazo y lote

def _exigir_version(apertura, version):
    if version is not None and version != apertura.version:
        raise _error('version', 409, texto=servicio.TEXTOS['version'], apertura=apertura_corta(apertura))


def _exigir_editable(apertura, permitidos=EDITABLE, texto=None):
    if apertura.estado not in permitidos:
        raise servicio.rechazo_de_estado(apertura, permitidos, texto or TEXTOS['estado'])


def _bloquear_operativas(cxc, cxp):
    """Paso 0 del orden global de bloqueos: las cuentas por cobrar y por pagar que se van a vincular, por id, antes que la
    apertura. Sin `select_related` (decisión común 4)."""
    from core.pos.models import CtasCollect, DebtsPay
    if cxc:
        list(CtasCollect.objects.select_for_update(of=('self',)).filter(pk__in=sorted(cxc)).order_by('id')
             .values_list('id', flat=True))
    if cxp:
        list(DebtsPay.objects.select_for_update(of=('self',)).filter(pk__in=sorted(cxp)).order_by('id')
             .values_list('id', flat=True))


def _ids_de(lista_, campo):
    ids = set()
    for item in lista_ if isinstance(lista_, list) else ():
        if isinstance(item, dict):
            valor = servicio._entero(item.get(campo))
            if valor is not None:
                ids.add(valor)
    return ids


def _avisos_de_vinculo(creados, corte):
    """`vinculo_no_concilia` de los creados vinculados cuyo saldo operativo al corte no es su saldo inicial."""
    vinculados = [(a, _vinculo_de(a)) for a in creados if _vinculo_de(a) is not None]
    if not vinculados:
        return []
    saldos = saldos_al_corte([v for _, v in vinculados], corte)
    avisos = []
    for auxiliar, vinculo in vinculados:
        al_corte = saldos.get(vinculo)
        if al_corte is not None and al_corte != auxiliar.saldo_inicial:
            avisos.append({'codigo': 'vinculo_no_concilia', 'texto': TEXTOS['vinculo_no_concilia'].format(
                saldo_operativo=texto_importe(al_corte), saldo_inicial=texto_importe(auxiliar.saldo_inicial)),
                'auxiliar_id': auxiliar.pk, 'vinculo': {'tipo': vinculo[0], 'id': vinculo[1]},
                'saldo_inicial': texto_importe(auxiliar.saldo_inicial), 'saldo_operativo_al_corte': texto_importe(al_corte)})
    return avisos


def _con_saldo_al_vincular(pedidos, corte):
    vinculados = [p.extra['vinculo'] for p in pedidos if 'vinculo' in p.extra]
    if not vinculados:
        return
    saldos = saldos_al_corte(vinculados, corte)
    for p in pedidos:
        if 'vinculo' in p.extra:
            p.campos['vinculo_saldo_corte'] = saldos.get(p.extra['vinculo'])


def _duplican(pedidos, referencia):
    """409 `auxiliar_duplica_operativo` `{documentos: [{posicion, cxc_id | cxp_id, numero}]}` de los propios que coinciden
    con un documento abierto de la aplicación, o None."""
    propios = [(p.posicion, p.campos['naturaleza'], p.campos.get('tercero_identificacion'), p.campos.get('documento_numero'))
               for p in pedidos if p.campos['naturaleza'] in CARTERA and _vinculo_de(p.campos) is None
               and not p.campos.get('distinto_de_operativo')]
    encontrados = duplicados_operativos(propios) if propios else []
    if not encontrados:
        return None
    documentos = [{referencia: posicion, **cuenta} for posicion, cuenta in encontrados]
    return _error('auxiliar_duplica_operativo', 409, texto=TEXTOS['duplica_operativo'].format(n=len(documentos)),
                  documentos=documentos)


def agregar(request, pk, datos):
    """POST apertura/<id>/auxiliares/ `{empresa, version, clave, linea_id, modo: "agregar" | "reemplazar", auxiliares:
    [{…}] | lote_id, columnas?, decisiones?}`. Devuelve `(resultado, repetido)`: `{"apertura": {id, version, estado},
    "linea_id", "modo", "creados", "anulados", "ids", "conciliacion", "avisos"}`. `reemplazar` (solo en borrador) anula
    antes el detalle vigente de la línea; `agregar` vale también con la apertura confirmada. Con `lote_id`, las filas del
    lote de auxiliares de esa línea (auxiliares_importar), con sus errores en `filas.<n>.…`; el lote queda `aplicado`."""
    from core.contabilidad import auxiliares_importar
    api.exigir_permiso(request, PREPARAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    modo = datos.get('modo') or 'agregar'
    if not isinstance(modo, str) or modo not in MODOS:   # una lista o un objeto no se buscan en MODOS (no tienen hash)
        errores.agregar('modo', TEXTOS['modo'])
        modo = 'agregar'
    linea_id = servicio._entero(datos.get('linea_id')) if datos.get('linea_id') not in (None, '') else None
    lote_id = servicio._entero(datos.get('lote_id')) if datos.get('lote_id') not in (None, '') else None
    desde_lote = datos.get('lote_id') not in (None, '')
    enviados = datos.get('auxiliares')
    if desde_lote and enviados is not None:
        errores.agregar('auxiliares', TEXTOS['auxiliares_y_lote'])
    elif desde_lote and lote_id is None:
        errores.agregar('lote_id', auxiliares_importar.TEXTOS['lote'])
    elif not desde_lote:
        if not isinstance(enviados, list):
            errores.agregar('auxiliares', TEXTOS['auxiliares'])
            enviados = []
        elif not enviados:
            errores.agregar('auxiliares', TEXTOS['sin_auxiliares'])
        elif len(enviados) > MAX_FILAS:
            errores.agregar('auxiliares', TEXTOS['demasiados'])
            enviados = []
        if linea_id is None:
            errores.agregar('linea_id', TEXTOS['linea_id'])
    contenido = {'modo': modo, 'linea_id': linea_id, 'auxiliares': enviados if not desde_lote else None,
                 'lote_id': lote_id, 'columnas': datos.get('columnas'), 'decisiones': datos.get('decisiones')}
    with transaction.atomic():
        if not desde_lote:
            _bloquear_operativas(_ids_de(enviados, 'cxc_id'), _ids_de(enviados, 'cxp_id'))
        apertura = servicio.obtener(pk, bloqueada=True)
        hecho = registro_clave.previo(clave, 'apertura_auxiliares', 'apertura', apertura.pk, contenido)
        if hecho is not None:
            return hecho, True
        _exigir_version(apertura, version)
        _exigir_editable(apertura, MODOS[modo], TEXTOS['reemplazar_confirmada'] if modo == 'reemplazar' else None)
        lote = None
        if desde_lote:
            errores.comprobar()   # sin un lote que leer no hay nada más que revisar
            lote = auxiliares_importar.lote_de(apertura, lote_id, bloqueado=True)
            if linea_id is not None and linea_id != lote.linea_id:
                errores.agregar('linea_id', auxiliares_importar.TEXTOS['otra_linea'])
                errores.comprobar()
            linea_id = lote.linea_id
        if linea_id is None:
            errores.comprobar()
        linea = _lineas_de(apertura, [linea_id]).get(linea_id)
        if linea is None:
            errores.agregar('linea_id', TEXTOS['linea_no_existe'])
            errores.comprobar()
        naturaleza = naturaleza_de(apertura, linea)
        if not naturaleza:
            raise _error('auxiliar_no_concilia', 409, texto=TEXTOS['sin_detalle'].format(codigo=linea.cuenta.codigo),
                         linea_id=linea.pk, naturaleza=None)
        anulables = []
        if modo == 'reemplazar':
            anulables = list(AuxiliarApertura.objects.select_for_update(of=('self',)).filter(linea=linea, estado=VIGENTE)
                             .order_by('id').values_list('id', flat=True))
            con_aplicaciones = (AplicacionAuxiliar.objects.filter(auxiliar_id__in=anulables, estado=VIGENTE)
                                .aggregate(total=Sum('importe'))['total']) if anulables else None
            if con_aplicaciones:
                raise _error('auxiliar_con_aplicaciones', 409, texto=TEXTOS['con_aplicaciones'].format(
                    aplicado=texto_importe(con_aplicaciones)), aplicado=texto_importe(con_aplicaciones))
        if lote is not None:
            items, decisiones = auxiliares_importar.items_del_lote(lote, datos, errores)
            referencia = 'fila'
        else:
            items = [(i, f'auxiliares.{i}', {**a, 'linea_id': linea.pk} if isinstance(a, dict) else a)
                     for i, a in enumerate(enviados)]
            decisiones = None
            referencia = 'posicion'
        pedidos, distintas = preparar(apertura, items, errores, anulables=anulables, importado=lote is not None)
        if distintas:
            raise _naturaleza_distinta(apertura, distintas)
        if not errores and not pedidos:
            errores.agregar('auxiliares' if lote is None else 'lote_id', TEXTOS['sin_auxiliares'])
        errores.comprobar()
        duplicado = _duplican(pedidos, referencia)
        if duplicado is not None:
            raise duplicado
        _con_saldo_al_vincular(pedidos, apertura.fecha_corte)
        ahora = timezone.now()
        por_id, por_nombre = inicio_contable.autor(request)
        for desde in range(0, len(anulables), lotes.TAMANO_LOTE):
            AuxiliarApertura.objects.filter(pk__in=anulables[desde:desde + lotes.TAMANO_LOTE]).update(
                estado=ANULADO, anulado_en=ahora, anulado_por_id=por_id, anulado_por_nombre=por_nombre,
                motivo_anulacion=MOTIVO_REEMPLAZO)
        creados = insertar(request, apertura, pedidos)
        datos_linea = _exigir_que_concilie(apertura, linea, naturaleza)
        apertura.version += 1
        apertura.save(update_fields=['version'])
        ids = [a.pk for a in creados]
        rastro = {'version': apertura.version, 'linea_id': linea.pk, 'modo': modo, 'naturaleza': naturaleza,
                  'creados': len(ids), 'anulados': len(anulables), 'lote_id': lote.pk if lote is not None else None,
                  'saldo': texto_importe(sum((a.saldo_inicial for a in creados), CERO))}
        rastro.update({'ids': ids} if len(ids) <= IDS_EN_EVENTO else {'primer_id': min(ids), 'ultimo_id': max(ids)})
        if anulables and len(anulables) <= IDS_EN_EVENTO:
            rastro['ids_anulados'] = anulables
        servicio.evento(request, apertura, 'auxiliares_reemplazados' if modo == 'reemplazar' else 'auxiliares_agregados',
                        detalle=rastro)
        audit(request, 'apertura_auxiliar_agregado', company=request.company, apertura=apertura.pk, linea=linea.pk,
              version=apertura.version, modo=modo, creados=len(ids), anulados=len(anulables),
              lote=lote.pk if lote is not None else None)
        if lote is not None:
            auxiliares_importar.aplicado(request, lote, decisiones, ahora, creados=creados, anulados=len(anulables), modo=modo,
                                         linea=datos_linea)
        resultado = {'apertura': apertura_corta(apertura), 'linea_id': linea.pk, 'modo': modo, 'creados': len(ids),
                     'anulados': len(anulables), 'ids': ids, 'conciliacion': datos_linea,
                     'avisos': _avisos_de_vinculo(creados, apertura.fecha_corte),
                     'lote_id': lote.pk if lote is not None else None}
        registro_clave.guardar(clave, 'apertura_auxiliares', 'apertura', apertura.pk, contenido, resultado, (por_id, por_nombre))
    return resultado, False


# ---------------------------------------------------------------- operaciones sobre un auxiliar

def _cuenta_del_vinculo(vinculo):
    """La cuenta por cobrar o por pagar del vínculo si todavía existe en la empresa, abierta o ya saldada: `{numero,
    saldo}` (el número como lo guarda la aplicación); None si ya no existe (vínculo roto). Dos consultas."""
    from core.pos.models import CtasCollect, DebtsPay
    tipo, pk = vinculo
    saldos = list((CtasCollect if tipo == 'cxc' else DebtsPay).objects.filter(pk=pk).values_list('saldo', flat=True)[:1])
    if not saldos:
        return None
    cuenta = _cuentas_operativas({pk} if tipo == 'cxc' else set(), {pk} if tipo == 'cxp' else set()).get(vinculo) or {}
    return {'numero': cuenta.get('numero') or None, 'saldo': saldos[0] or CERO}


def _bloquear(pk):
    """La apertura (bloqueada) y el auxiliar (bloqueado después), en el orden global. 404 si el auxiliar no es de la
    empresa."""
    apertura_id = (AuxiliarApertura.objects.filter(pk=pk).values_list('apertura_id', flat=True).first()
                   if servicio._entero(pk) is not None else None)
    if apertura_id is None:
        raise _error('no_existe', 404)
    apertura = servicio.obtener(apertura_id, bloqueada=True)
    auxiliar = AuxiliarApertura.objects.select_for_update(of=('self',)).get(pk=pk)
    auxiliar.apertura = apertura
    return apertura, auxiliar


def _aplicado(auxiliar):
    """Σ de las aplicaciones vigentes de todo el linaje del auxiliar (su raíz)."""
    return AplicacionAuxiliar.objects.filter(raiz_id=auxiliar.raiz_id or auxiliar.pk, estado=VIGENTE).aggregate(
        total=Sum('importe'))['total'] or CERO


def _subir_version(apertura):
    apertura.version += 1
    apertura.save(update_fields=['version'])


def anular(request, pk, datos):
    """POST apertura/auxiliares/<aux>/anular/ `{empresa, version, motivo}` → `(auxiliar, apertura)`. En borrador o
    confirmada; sin aplicaciones vigentes en su linaje (confirmada); el motivo queda en el auxiliar, en su evento y en la
    auditoría. Nada se borra."""
    api.exigir_permiso(request, PREPARAR)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    motivo = servicio._motivo(datos, errores)
    with transaction.atomic():
        apertura, auxiliar = _bloquear(pk)
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if auxiliar.estado == ANULADO:
            raise _error('ya_anulado', 409, auxiliar={'id': auxiliar.pk, 'estado': auxiliar.estado})
        aplicado = _aplicado(auxiliar) if apertura.estado == CONFIRMADA else (
            AplicacionAuxiliar.objects.filter(auxiliar=auxiliar, estado=VIGENTE).aggregate(t=Sum('importe'))['t'] or CERO)
        if aplicado:
            raise _error('auxiliar_con_aplicaciones', 409, texto=TEXTOS['con_aplicaciones'].format(
                aplicado=texto_importe(aplicado)), aplicado=texto_importe(aplicado))
        errores.comprobar()
        auxiliar.estado, auxiliar.anulado_en, auxiliar.motivo_anulacion = ANULADO, timezone.now(), motivo
        auxiliar.anulado_por_id, auxiliar.anulado_por_nombre = inicio_contable.autor(request)
        auxiliar.save(update_fields=['estado', 'anulado_en', 'motivo_anulacion', 'anulado_por_id', 'anulado_por_nombre'])
        _subir_version(apertura)
        servicio.evento(request, apertura, 'auxiliar_anulado', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'campo': 'estado', 'anterior': VIGENTE,
            'nuevo': ANULADO, 'motivo': motivo, 'linea_id': auxiliar.linea_id,
            'saldo_inicial': texto_importe(auxiliar.saldo_inicial)})
        audit(request, 'apertura_auxiliar_anulado', company=request.company, apertura=apertura.pk, auxiliar=auxiliar.pk,
              version=apertura.version, motivo=motivo)
    return auxiliar, apertura


def vincular(request, pk, datos):
    """POST apertura/auxiliares/<aux>/vincular/ `{empresa, version, cxc_id | cxp_id}` → `(auxiliar, apertura, avisos)`.
    Enlaza un auxiliar propio sin aplicaciones con la cuenta por cobrar (clientes) o por pagar (proveedores) de la
    aplicación del mismo tercero: se sigue cobrando por el flujo de siempre. Bloquea primero la fila operativa (paso 0),
    después la apertura y el auxiliar. Guarda el número y el saldo operativo al corte; si no es el saldo inicial, el aviso
    `vinculo_no_concilia`."""
    from core.pos.models import CtasCollect, DebtsPay
    api.exigir_permiso(request, PREPARAR)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    cxc, cxp = (servicio._entero(datos.get(c)) if datos.get(c) not in (None, '') else None for c in ('cxc_id', 'cxp_id'))
    for campo, valor in (('cxc_id', cxc), ('cxp_id', cxp)):
        if datos.get(campo) not in (None, '') and valor is None:
            errores.agregar(campo, TEXTOS['id'])
    if (cxc is None) == (cxp is None) and not errores:
        errores.agregar('cxc_id', TEXTOS['falta_cuenta'])
    with transaction.atomic():
        if cxc is not None:
            list(CtasCollect.objects.select_for_update(of=('self',)).filter(pk=cxc).values_list('id', flat=True))
        if cxp is not None:
            list(DebtsPay.objects.select_for_update(of=('self',)).filter(pk=cxp).values_list('id', flat=True))
        apertura, auxiliar = _bloquear(pk)
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if auxiliar.estado != VIGENTE:
            raise _error('ya_anulado', 409, auxiliar={'id': auxiliar.pk, 'estado': auxiliar.estado})
        if auxiliar.naturaleza not in CARTERA:
            raise _error('auxiliar_no_concilia', 409, texto=TEXTOS['vincular_solo_cartera'], auxiliar_id=auxiliar.pk)
        if _vinculo_de(auxiliar) is not None:
            raise _error('ya_vinculado', 409, vinculo={'tipo': _vinculo_de(auxiliar)[0], 'id': _vinculo_de(auxiliar)[1]})
        aplicado = _aplicado(auxiliar)
        if aplicado:
            raise _error('auxiliar_con_aplicaciones', 409, texto=TEXTOS['con_aplicaciones'].format(
                aplicado=texto_importe(aplicado)), aplicado=texto_importe(aplicado))
        tipo = 'cxc' if auxiliar.naturaleza == 'cliente' else 'cxp'
        pedido = cxc if tipo == 'cxc' else cxp
        otro = cxp if tipo == 'cxc' else cxc
        if otro is not None:
            errores.agregar('cxp_id' if tipo == 'cxc' else 'cxc_id',
                            TEXTOS['cxc_de_cliente' if tipo == 'cxp' else 'cxp_de_proveedor'])
        if pedido is None and not errores:
            errores.agregar(f'{tipo}_id', TEXTOS['falta_cuenta'])
        cuenta = None
        if pedido is not None:
            cuenta = _cuentas_operativas({pedido} if tipo == 'cxc' else set(), {pedido} if tipo == 'cxp' else set()).get(
                (tipo, pedido))
            if cuenta is None:
                errores.agregar(f'{tipo}_id', TEXTOS[f'{tipo}_no_existe'])
            elif cuenta['identificacion'] != auxiliar.tercero_identificacion:
                errores.agregar(f'{tipo}_id', TEXTOS['otro_tercero'].format(
                    cuenta=cuenta['numero'], tercero='cliente' if tipo == 'cxc' else 'proveedor',
                    identificacion=cuenta['identificacion']))
            else:
                usado = (AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE, **{f'{tipo}_id': pedido})
                         .exclude(pk=auxiliar.pk).values_list('id', flat=True).first())
                if usado is not None:
                    errores.agregar(f'{tipo}_id', TEXTOS['cuenta_ya_vinculada'].format(id=usado))
        errores.comprobar()
        al_corte = saldos_al_corte([(tipo, pedido)], apertura.fecha_corte).get((tipo, pedido))
        setattr(auxiliar, f'{tipo}_id', pedido)
        auxiliar.vinculo_numero, auxiliar.vinculo_saldo_corte = cuenta['numero'][:60], al_corte
        auxiliar.save(update_fields=[f'{tipo}_id', 'vinculo_numero', 'vinculo_saldo_corte'])
        _subir_version(apertura)
        servicio.evento(request, apertura, 'auxiliar_vinculado', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'campo': f'{tipo}_id', 'anterior': None, 'nuevo': pedido,
            'numero': auxiliar.vinculo_numero, 'saldo_operativo_al_corte': texto_importe(al_corte)})
        audit(request, 'apertura_auxiliar_vinculado', company=request.company, apertura=apertura.pk, auxiliar=auxiliar.pk,
              version=apertura.version, accion='vinculado', tipo=tipo, cuenta=pedido)
        avisos = _avisos_de_vinculo([auxiliar], apertura.fecha_corte)
    return auxiliar, apertura, avisos


def desvincular(request, pk, datos):
    """POST apertura/auxiliares/<aux>/desvincular/ `{empresa, version, motivo, distinto_de_operativo?, nota?}` →
    `(auxiliar, apertura)`. Quita el vínculo con la cuenta por cobrar o por pagar (también uno roto: es la única forma de
    que vuelva a ser propio y se pueda cobrar por la cartera inicial). El evento guarda el vínculo que tenía, su número y su
    saldo al vincular.

    Cartera sin duplicar (Parte C, regla 4, con la decisión del orquestador de la ola 3): si el vínculo no está roto, la
    cuenta por cobrar o por pagar del documento existe en la aplicación, **abierta o ya saldada**: sin el vínculo, el
    documento volvería a ser propio y se cobraría o pagaría otra vez (abierta, por los dos flujos; saldada, otra vez por
    la cartera inicial). Es 409 `auxiliar_duplica_operativo` `{documentos: [{auxiliar_id, cxc_id | cxp_id, numero}]}`, con
    el texto de la cuenta abierta o el de la saldada, y nada cambia (después de confirmar, validar ya no lo detectaría).
    La única salida es declararlo distinto **en el mismo envío** (`distinto_de_operativo: true` con su `nota`; también si
    ya estaba declarado distinto antes de vincularlo): los dos campos se guardan y su cambio va en el evento (`cambios`).
    Solo un vínculo roto (la cuenta ya no existe) se desvincula con el motivo, sin más."""
    api.exigir_permiso(request, PREPARAR)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    motivo = servicio._motivo(datos, errores)
    leer = Lector(datos, '', errores)
    distinto = leer.booleano('distinto_de_operativo')
    nota = leer.texto('nota', NOTA_MAX) if distinto else ''
    if distinto and not nota and 'nota' not in errores:
        leer.error('nota', TEXTOS['distinto_con_nota'])
    with transaction.atomic():
        apertura, auxiliar = _bloquear(pk)
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if auxiliar.estado != VIGENTE:
            raise _error('ya_anulado', 409, auxiliar={'id': auxiliar.pk, 'estado': auxiliar.estado})
        vinculo = _vinculo_de(auxiliar)
        if vinculo is None:
            raise _error('sin_vinculo', 409)
        errores.comprobar()
        cuenta = _cuenta_del_vinculo(vinculo)
        roto = cuenta is None
        if not roto and not distinto:
            numero = cuenta['numero'] or auxiliar.vinculo_numero
            texto = TEXTOS['desvincular_duplica' if cuenta['saldo'] > 0 else 'desvincular_saldada'].format(numero=numero)
            raise _error('auxiliar_duplica_operativo', 409, texto=texto, documentos=[
                {'auxiliar_id': auxiliar.pk, f'{vinculo[0]}_id': vinculo[1], 'numero': numero}])
        anterior = {'numero': auxiliar.vinculo_numero, 'saldo_al_vincular': texto_importe(auxiliar.vinculo_saldo_corte)}
        campos = [f'{vinculo[0]}_id', 'vinculo_numero', 'vinculo_saldo_corte']
        cambios = []
        if distinto:
            if not auxiliar.distinto_de_operativo:
                cambios.append({'campo': 'distinto_de_operativo', 'anterior': False, 'nuevo': True})
            if nota != auxiliar.nota:
                cambios.append({'campo': 'nota', 'anterior': auxiliar.nota, 'nuevo': nota})
            auxiliar.distinto_de_operativo, auxiliar.nota = True, nota
            campos += ['distinto_de_operativo', 'nota']
        setattr(auxiliar, f'{vinculo[0]}_id', None)
        auxiliar.vinculo_numero, auxiliar.vinculo_saldo_corte = '', None
        auxiliar.save(update_fields=campos)
        _subir_version(apertura)
        servicio.evento(request, apertura, 'auxiliar_desvinculado', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'campo': f'{vinculo[0]}_id', 'anterior': vinculo[1],
            'nuevo': None, 'motivo': motivo, 'roto': roto, **anterior, **({'cambios': cambios} if cambios else {})})
        audit(request, 'apertura_auxiliar_vinculado', company=request.company, apertura=apertura.pk, auxiliar=auxiliar.pk,
              version=apertura.version, accion='desvinculado', tipo=vinculo[0], cuenta=vinculo[1], motivo=motivo, roto=roto,
              distinto=distinto)
    return auxiliar, apertura


def _valor_para(campo, valor):
    """El valor de un campo completable leído (texto, fecha, importe o id). ValueError con el texto si no vale."""
    if valor is None or valor == '':
        return None
    if campo in ('documento_fecha', 'vencimiento'):
        return leer_fecha(valor)
    if campo == 'documento_total':
        if isinstance(valor, Decimal):
            numero = valor
        else:
            numero = servicio.leer_importe(valor)
        if numero is not None and numero <= 0:
            raise ValueError(TEXTOS['positivo'])
        return numero
    if campo == 'clave_acceso':
        if not isinstance(valor, str):
            raise ValueError(TEXTOS['clave_acceso'])
        limpio = ''.join(valor.split())
        if not CLAVE_ACCESO.fullmatch(limpio):
            raise ValueError(TEXTOS['clave_acceso'])
        return limpio
    identificador = servicio._entero(valor)
    if identificador is None:
        raise ValueError(TEXTOS['id'])
    return identificador


def completar_campos(request, auxiliar, campos, *, origen):
    """Rellena solo los campos de identificación del auxiliar que están vacíos con `campos` (`{campo: valor}`); nunca el
    saldo, ni un importe, tercero o naturaleza ya escritos. Por cada campo que cambia inserta el EventoApertura con
    `{auxiliar_id, campo, anterior, nuevo, origen}` y, al final, sube una vez la versión de la apertura. `origen`: de dónde
    sale el dato (`{'tipo': 'documento_importado', 'id': …}`…). Devuelve `{campo: [anterior, nuevo]}` de lo que cambió
    (vacío: nada). Dentro de la transacción de quien llama, con el auxiliar bloqueado.

    Campos (COMPLETABLES_SERVICIO): `documento_fecha`, `vencimiento`, `clave_acceso`, `documento_total` y, además de la
    ruta, `cliente_id` / `proveedor_id` (el de la aplicación con la misma identificación) y `documento_importado_id`. Los
    valores pueden venir escritos (texto) o ya leídos (date, Decimal, int). Un campo con el mismo valor que ya tiene no
    cambia nada; con otro, 400 `campo_con_valor` en `campos.<campo>` (P11 lo responde como `auxiliar_no_coincide`). Las
    demás negativas, 400 `validacion` en `campos.<campo>`. La versión que sube es la de `auxiliar.apertura`: quien ya tiene
    la apertura bloqueada la asigna antes (`auxiliar.apertura = apertura`) para no guardar después una versión vieja."""
    from core.pos.models import Client, Provider
    errores, con_valor = api.Errores(), api.Errores()
    if not isinstance(campos, dict):
        errores.agregar('campos', TEXTOS['campos'])
        errores.comprobar()
    apertura = auxiliar.apertura
    cambios = {}
    for campo, valor in campos.items():
        clave = f'campos.{campo}'
        if campo not in COMPLETABLES_SERVICIO:
            errores.agregar(clave, TEXTOS['campo_no_completable'])
            continue
        if auxiliar.naturaleza not in CARTERA or (campo == 'cliente_id' and auxiliar.naturaleza != 'cliente') or (
                campo == 'proveedor_id' and auxiliar.naturaleza != 'proveedor'):
            if campo != 'documento_importado_id':
                errores.agregar(clave, TEXTOS['campo_de_cartera'])
                continue
        try:
            nuevo = _valor_para(campo, valor)
        except ValueError as e:
            errores.agregar(clave, str(e))
            continue
        if nuevo is None:
            continue
        actual = getattr(auxiliar, campo)
        if actual not in (None, ''):
            if actual != nuevo:
                con_valor.agregar(clave, TEXTOS['campo_con_valor'].format(valor=_json(actual)))
            continue
        cambios[campo] = (actual, nuevo)
    fecha = cambios.get('documento_fecha', (None, auxiliar.documento_fecha))[1]
    vencimiento = cambios.get('vencimiento', (None, auxiliar.vencimiento))[1]
    if 'documento_fecha' in cambios and fecha > apertura.fecha_corte:
        errores.agregar('campos.documento_fecha', TEXTOS['documento_posterior'].format(fecha=fecha))
    if ('documento_fecha' in cambios or 'vencimiento' in cambios) and fecha and vencimiento and vencimiento < fecha:
        errores.agregar('campos.vencimiento', TEXTOS['vencimiento_anterior'])
    if 'documento_total' in cambios and cambios['documento_total'][1] < auxiliar.saldo_inicial:
        errores.agregar('campos.documento_total', TEXTOS['total_menor'].format(
            saldo=texto_importe(auxiliar.saldo_inicial), total=texto_importe(cambios['documento_total'][1])))
    for campo, texto in (('clave_acceso', 'clave_acceso_usada'), ('documento_importado_id', 'importado_usado')):
        if campo in cambios:
            usado = (AuxiliarApertura.objects.filter(apertura_id=auxiliar.apertura_id, estado=VIGENTE,
                                                     **{campo: cambios[campo][1]})
                     .exclude(pk=auxiliar.pk).values_list('id', flat=True).first())
            if usado is not None:
                errores.agregar(f'campos.{campo}', TEXTOS[texto].format(id=usado))
    for campo, modelo, ident in (('cliente_id', Client, 'dni'), ('proveedor_id', Provider, 'ruc')):
        if campo in cambios and not modelo.objects.filter(pk=cambios[campo][1], **{
                ident: auxiliar.tercero_identificacion}).exists():
            errores.agregar(f'campos.{campo}', TEXTOS['cliente_no_existe' if campo == 'cliente_id' else 'proveedor_no_existe'])
    errores.comprobar()
    if con_valor:
        raise api.ErrorApi('campo_con_valor', TEXTOS['campo_con_valor_general'], errores=dict(con_valor))
    if not cambios:
        return {}
    for campo, (_, nuevo) in cambios.items():
        setattr(auxiliar, campo, nuevo)
    auxiliar.save(update_fields=list(cambios))
    _subir_version(apertura)
    for campo, (anterior, nuevo) in cambios.items():
        servicio.evento(request, apertura, 'auxiliar_completado', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'campo': campo, 'anterior': _json(anterior),
            'nuevo': _json(nuevo), 'origen': origen})
    return {campo: [_json(anterior), _json(nuevo)] for campo, (anterior, nuevo) in cambios.items()}


def completar(request, pk, datos):
    """POST apertura/auxiliares/<aux>/completar/ `{empresa, version, campos: {vencimiento?, documento_fecha?, clave_acceso?,
    documento_total?}}` → `(auxiliar, apertura, cambios)`. Solo campos vacíos (400 `campo_con_valor` si no); cada uno con
    su evento de valor anterior y nuevo; la auditoría `apertura_auxiliar_completado`."""
    api.exigir_permiso(request, PREPARAR)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    campos = datos.get('campos')
    if not isinstance(campos, dict):
        errores.agregar('campos', TEXTOS['campos'])
        campos = {}
    elif not campos:
        errores.agregar('campos', TEXTOS['nada_que_completar'])
    for campo in campos:
        if campo not in COMPLETABLES:
            errores.agregar(f'campos.{campo}', TEXTOS['campo_no_completable'])
    with transaction.atomic():
        apertura, auxiliar = _bloquear(pk)
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if auxiliar.estado != VIGENTE:
            raise _error('ya_anulado', 409, auxiliar={'id': auxiliar.pk, 'estado': auxiliar.estado})
        errores.comprobar()
        cambios = completar_campos(request, auxiliar, campos, origen={'tipo': 'manual'})
        if cambios:
            audit(request, 'apertura_auxiliar_completado', company=request.company, apertura=apertura.pk,
                  auxiliar=auxiliar.pk, version=apertura.version, campos=sorted(cambios))
    return auxiliar, apertura, cambios


# ---------------------------------------------------------------- partidas de banco

def _leer_partidas(enviadas, corte, errores):
    if not isinstance(enviadas, list) or not enviadas:
        errores.agregar('partidas', TEXTOS['partidas'])
        return []
    if len(enviadas) > MAX_PARTIDAS:
        errores.agregar('partidas', TEXTOS['demasiadas_partidas'])
        return []
    leidas = []
    for i, enviada in enumerate(enviadas):
        prefijo = f'partidas.{i}'
        if not isinstance(enviada, dict):
            errores.agregar(prefijo, TEXTOS['partida'])
            continue
        leer = Lector(enviada, prefijo, errores)
        tipo = enviada.get('tipo')
        if tipo not in VALORES_TIPO_PARTIDA:
            leer.error('tipo', TEXTOS['tipo_partida'])
            tipo = None
        sentido = enviada.get('sentido') or SENTIDO_DE.get(tipo)
        if sentido not in VALORES_SENTIDO:
            leer.error('sentido', TEXTOS['sentido'])
        elif tipo in SENTIDO_DE and sentido != SENTIDO_DE[tipo]:
            leer.error('sentido', TEXTOS['sentido_del_tipo'].format(tipo=dict(TIPOS_PARTIDA)[tipo].lower(),
                                                                     sentido=dict(SENTIDOS)[SENTIDO_DE[tipo]].lower()))
        fecha = leer.fecha('fecha')
        if fecha is not None and fecha > corte:
            leer.error('fecha', TEXTOS['partida_posterior'])
        leidas.append({'tipo': tipo, 'sentido': sentido, 'fecha': fecha, 'referencia': leer.texto('referencia', 100),
                       'descripcion': leer.texto('descripcion', 200), 'importe': leer.importe('importe', obligatorio=True)})
    return leidas


def agregar_partidas(request, pk, datos):
    """POST apertura/auxiliares/<aux>/partidas/ `{empresa, version, clave, partidas: [{tipo, sentido?, fecha, referencia,
    descripcion, importe}]}` → `(resultado, repetido)`: `{"partidas": [...], "auxiliar": {…con su conciliación de
    banco…}, "apertura": {id, version, estado}}`. Las partidas explican la diferencia entre el saldo en libros y el
    extracto al corte; no suman al saldo en libros. Idempotente por `RegistroClave` (acción `apertura_partidas`)."""
    api.exigir_permiso(request, PREPARAR)
    clave = api.clave_de(datos)
    errores = api.Errores()
    version = servicio._version(datos, errores)
    contenido = {'partidas': datos.get('partidas')}
    with transaction.atomic():
        apertura, auxiliar = _bloquear(pk)
        hecho = registro_clave.previo(clave, 'apertura_partidas', 'auxiliar', auxiliar.pk, contenido)
        if hecho is not None:
            return hecho, True
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if auxiliar.estado != VIGENTE:
            raise _error('ya_anulado', 409, auxiliar={'id': auxiliar.pk, 'estado': auxiliar.estado})
        if auxiliar.naturaleza != 'banco':
            raise _error('no_es_banco', 409, auxiliar_id=auxiliar.pk, naturaleza=auxiliar.naturaleza)
        leidas = _leer_partidas(datos.get('partidas'), apertura.fecha_corte, errores)
        errores.comprobar()
        por_id, por_nombre = inicio_contable.autor(request)
        ahora = timezone.now()
        creadas = PartidaBancoApertura.objects.bulk_create(
            [PartidaBancoApertura(company_id=apertura.company_id, auxiliar_id=auxiliar.pk, creado_por_id=por_id,
                                  creado_por_nombre=por_nombre, creado_en=ahora, **p) for p in leidas],
            batch_size=lotes.TAMANO_LOTE)
        _subir_version(apertura)
        servicio.evento(request, apertura, 'partidas_agregadas', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'partidas': [p.pk for p in creadas],
            'importe': texto_importe(sum((p.importe for p in creadas), CERO))})
        audit(request, 'apertura_auxiliar_agregado', company=request.company, apertura=apertura.pk, auxiliar=auxiliar.pk,
              version=apertura.version, accion='partidas', partidas=len(creadas))
        resultado = {'partidas': [dict_partida(p) for p in creadas], 'auxiliar': uno(request, apertura, auxiliar),
                     'apertura': apertura_corta(apertura)}
        registro_clave.guardar(clave, 'apertura_partidas', 'auxiliar', auxiliar.pk, contenido, resultado, (por_id, por_nombre))
    return resultado, False


def anular_partida(request, pk, datos):
    """POST apertura/partidas/<pid>/anular/ `{empresa, version?, motivo}` → `(partida, auxiliar, apertura)`. La partida queda
    `anulada` con autor, fecha y motivo (no se borra). `version`, si viene, debe ser la de la apertura (la especificación
    no la pide aquí); el cambio la sube igual que los demás."""
    api.exigir_permiso(request, PREPARAR)
    errores = api.Errores()
    version = servicio._entero(datos.get('version')) if datos.get('version') not in (None, '') else None
    if datos.get('version') not in (None, '') and version is None:
        errores.agregar('version', servicio.TEXTOS['version_falta'])
    motivo = servicio._motivo(datos, errores)
    with transaction.atomic():
        auxiliar_id = (PartidaBancoApertura.objects.filter(pk=pk).values_list('auxiliar_id', flat=True).first()
                       if servicio._entero(pk) is not None else None)
        if auxiliar_id is None:
            raise _error('no_existe', 404, texto=TEXTOS['partida_no_existe'])
        apertura, auxiliar = _bloquear(auxiliar_id)
        partida = PartidaBancoApertura.objects.select_for_update(of=('self',)).get(pk=pk)
        _exigir_version(apertura, version)
        _exigir_editable(apertura)
        if partida.estado == 'anulada':
            raise _error('ya_anulado', 409, texto=TEXTOS['partida_anulada'], partida=dict_partida(partida))
        errores.comprobar()
        partida.estado, partida.anulado_en, partida.motivo_anulacion = 'anulada', timezone.now(), motivo
        partida.anulado_por_id, partida.anulado_por_nombre = inicio_contable.autor(request)
        partida.save(update_fields=['estado', 'anulado_en', 'motivo_anulacion', 'anulado_por_id', 'anulado_por_nombre'])
        _subir_version(apertura)
        servicio.evento(request, apertura, 'partida_anulada', detalle={
            'version': apertura.version, 'auxiliar_id': auxiliar.pk, 'partida_id': partida.pk, 'campo': 'estado',
            'anterior': 'pendiente', 'nuevo': 'anulada', 'motivo': motivo})
        audit(request, 'apertura_auxiliar_anulado', company=request.company, apertura=apertura.pk, auxiliar=auxiliar.pk,
              version=apertura.version, accion='partida', partida=partida.pk, motivo=motivo)
    return partida, auxiliar, apertura


# ---------------------------------------------------------------- ganchos de la apertura

def _anotar_vinculos_rotos(request, apertura, rotos):
    """El evento `vinculo_roto` de la primera detección de cada vínculo roto (la única escritura que validar admite): el
    bloqueo de la apertura, una consulta de los auxiliares, una de los eventos ya escritos y un evento por vínculo nuevo.

    validar lee la apertura sin bloquearla: sin el bloqueo, dos validaciones a la vez leerían los eventos antes de que
    ninguna escribiera y dejarían dos `vinculo_roto` del mismo vínculo. Se bloquea su fila antes de leer (solo cuando hay
    rotos; en enviar y confirmar ya está bloqueada y el orden global, la apertura antes que los auxiliares, se mantiene)."""
    from core.importacion.models import DocumentoImportado
    from core.pos.models import CtasCollect, DebtsPay
    Apertura.objects.select_for_update(of=('self',)).filter(pk=apertura.pk).values_list('id', flat=True).first()
    auxiliares = list(AuxiliarApertura.objects.filter(pk__in=rotos).values('id', 'cxc_id', 'cxp_id', 'documento_importado_id',
                                                                           'vinculo_numero'))
    anotados = {(d.get('auxiliar_id'), d.get('campo'), d.get('id')) for d in EventoApertura.objects.filter(
        apertura=apertura, accion='vinculo_roto').values_list('detalle', flat=True) if isinstance(d, dict)}
    perdidos = []
    for campo, modelo in (('cxc_id', CtasCollect), ('cxp_id', DebtsPay), ('documento_importado_id', DocumentoImportado)):
        ids = {a[campo] for a in auxiliares if a[campo] is not None}
        if ids:
            existen = set(modelo.objects.filter(pk__in=sorted(ids)).values_list('id', flat=True))
            perdidos += [(a, campo) for a in auxiliares if a[campo] is not None and a[campo] not in existen]
    for auxiliar, campo in perdidos:
        if (auxiliar['id'], campo, auxiliar[campo]) in anotados:
            continue
        servicio.evento(request, apertura, 'vinculo_roto', detalle={
            'auxiliar_id': auxiliar['id'], 'campo': campo, 'id': auxiliar[campo], 'vinculo_numero': auxiliar['vinculo_numero']})


def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando): `auxiliar_duplica_operativo` (bloqueo),
    `vinculo_no_concilia` (advertencia) y el evento `vinculo_roto` de la primera detección (con `ev.request`).
    `auxiliar_no_concilia`, `vinculo_roto` y `auxiliar_incompleto` ya los decide apertura.evaluar con `ev.auxiliares` y
    `ev.ajustes`. Sin auxiliares de cartera no consulta nada; con ellos, una consulta de la cartera de la apertura, una por
    naturaleza de la cartera operativa abierta y las de saldos_operativos de los vinculados."""
    if ev.al_confirmar:
        # Con qué detalle se confirma, para el evento `confirmada` (al_confirmar): de lo que evaluar ya leyó.
        filas = sum(n for _, n, _ in ev.auxiliares.values())
        ev.apertura._auxiliares_al_confirmar = {
            'vigentes': filas, 'lineas': len(ev.auxiliares),
            'detallado': texto_importe(sum((total for total, _, _ in ev.auxiliares.values()), CERO)),
            'naturalezas': sorted({n for _, _, ns in ev.auxiliares.values() for n in ns})} if filas else None
    if not ev.auxiliares:
        return
    naturalezas = {n for _, _, ns in ev.auxiliares.values() for n in ns}
    if naturalezas & set(CARTERA):
        cartera = list(AuxiliarApertura.objects.filter(apertura=ev.apertura, estado=VIGENTE, naturaleza__in=CARTERA).values(
            'id', 'naturaleza', 'tercero_identificacion', 'documento_numero', 'cxc_id', 'cxp_id', 'distinto_de_operativo',
            'saldo_inicial'))
        propios = [(a['id'], a['naturaleza'], a['tercero_identificacion'], a['documento_numero']) for a in cartera
                   if _vinculo_de(a) is None and not a['distinto_de_operativo']]
        encontrados = duplicados_operativos(propios) if propios else []
        if encontrados:
            ev.bloqueo('auxiliar_duplica_operativo', TEXTOS['duplica_operativo'].format(n=len(encontrados)),
                       documentos=[{'auxiliar_id': referencia, **cuenta} for referencia, cuenta in encontrados])
        vinculados = [a for a in cartera if _vinculo_de(a) is not None]
        if vinculados:
            saldos = saldos_al_corte([_vinculo_de(a) for a in vinculados], ev.corte)
            distintos = [{'auxiliar_id': a['id'], 'saldo_inicial': texto_importe(a['saldo_inicial']),
                          'saldo_operativo_al_corte': texto_importe(saldos[_vinculo_de(a)])}
                         for a in vinculados if _vinculo_de(a) in saldos and saldos[_vinculo_de(a)] != a['saldo_inicial']]
            if distintos:
                ev.advertencia('vinculo_no_concilia', TEXTOS['vinculo_no_concilia_validar'].format(n=len(distintos)),
                               auxiliares=distintos)
    rotos = next((b.get('auxiliares') or [] for b in ev.bloqueos if b['codigo'] == 'vinculo_roto'), [])
    if rotos:
        _anotar_vinculos_rotos(ev.request, ev.apertura, rotos)


def al_confirmar(paso):
    """Gancho de apertura.confirmar, con el asiento inicial hecho y el detalle de cada línea fijado
    (ganchos.DESPUES_DEL_ASIENTO; `paso` es un ganchos.Confirmando). Los auxiliares no fijan nada al confirmar (su
    naturaleza ya es la del detalle fijado y su importe no cambia); queda en `paso.detalle['auxiliares']` con qué detalle
    se confirmó (`{vigentes, lineas, detallado, naturalezas}`), de lo que evaluar ya leyó con el candado: ninguna
    consulta. Sin auxiliares, nada."""
    resumen = getattr(paso.apertura, '_auxiliares_al_confirmar', None)
    if resumen:
        paso.detalle['auxiliares'] = resumen


def avisos_de_la_apertura(request):
    """Avisos de la función `apertura` del contrato de capacidades que salen de los auxiliares (ganchos.AVISOS): una
    lista de `capacidades.aviso(...)`. Los de los auxiliares incompletos y los vínculos rotos ya están en capacidades.py;
    los duplicados con la cartera de la aplicación y los vínculos que no concilian los dice validar (bloqueo y
    advertencia): aquí no se repiten para no consultar la cartera operativa en cada página."""
    return []

