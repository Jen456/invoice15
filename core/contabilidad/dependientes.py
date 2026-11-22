"""Lo que depende de una apertura confirmada (bloque 2, Parte E; corte 2): el impacto de ajustarla, sustituirla o
reversarla, y el registro de los bloques que guardan algo colgado de ella.

Paquete P12 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Solo lee: las
escrituras de la Parte E están en apertura_cambios.py, que usa estas lecturas con las filas ya bloqueadas.

**Impacto** (`impacto(apertura)`, el cuerpo de GET apertura/<id>/impacto/): lo que hoy cuelga de la apertura y lo que
decide si se puede ajustar, sustituir o reversar.

- `aplicaciones`: los documentos de la cartera inicial con cobros, pagos o descargos vigentes en su linaje (por la raíz:
  todo enlace a un auxiliar va por la raíz de su linaje), con lo aplicado. Impiden reversar; al sustituir, cada uno necesita
  en la sustituta un sucesor con saldo suficiente.
- `asientos_posteriores` y `primera_fecha`: los asientos ordinarios vigentes posteriores al corte (no se tocan al reversar;
  un corte nuevo igual o posterior a la primera fecha es `rango_solapado`).
- `periodos_cerrados` (desde `contabilidad_desde`) y `ejercicio_del_corte_cerrado`: impiden sustituir y reversar.
- `ajustes_vigentes` (de la apertura y de las que sustituyó: J de la regla «auxiliar ≤ cuenta») y `ultimo_ajuste` (el único
  que se reversa): impiden reversar.
- `movimientos_kardex` (los saldos iniciales vigentes que creó con `reiniciar_kardex`: se anulan al reversar o sustituir),
  `auxiliares_vigentes` y `vinculos_historicos` (se anulan al reversar).
- `divergentes`: los expedientes de cobros y pagos de la cartera inicial cuyo asiento está en otra cuenta que la del
  documento vigente de su linaje (lo deja una sustitución o un ajuste que lo mueve de línea: `cuenta_de_apertura_cambiada`,
  se recontabilizan desde la cartera inicial).
- `dependientes`: lo que dicen los bloques registrados (abajo).
- `sustitucion_en_curso`: la sustituta en preparación, si la hay (impide sustituir otra vez, reversar y ajustar: sus
  copias son los sucesores vivos de los auxiliares de la vigente).
- `puede_ajustar`, `puede_sustituir`, `puede_reversar` y `motivos` (`[{codigo, texto, acciones}]`: por qué no, con las
  acciones que impide). Dicen lo que permiten los datos, no el rol: lo del rol está en `capacidades` de la apertura.

**Registro de dependientes** (especificación, Parte E): `registrar(nombre, *, impacto, al_sustituir=None,
al_reversar=None)`. Se suscriben los bloques que guardan algo colgado de un auxiliar de la apertura (bancos: el saldo inicial
del libro bancos; tributario: los saldos anteriores de fuente apertura), siempre por la raíz del linaje. `impacto(apertura)`
devuelve un dict (o una lista de dicts) `{codigo, texto, cantidad, bloquea}`; `al_sustituir(paso)` (con el `paso` de
confirmar la sustituta, ganchos.Confirmando) y `al_reversar(request, apertura)` corren dentro de la transacción de
confirmar o de reversar, después de los pasos propios y en el orden de registro (bancos y tributario, al final), y
cualquiera puede abortar con su 409 (`api.ErrorApi`, p. ej. `conciliacion_cerrada`). En esta entrega el registro está vacío."""
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

from django.db.models import BigIntegerField, Count, Min, Q, Sum
from django.db.models.functions import Coalesce

from core.contabilidad import inicio_contable
from core.contabilidad import apertura as servicio
from core.contabilidad.modelos_apertura import CON_CONFIRMACION, CONFIRMADA, EN_PREPARACION, VIGENTE
from core.contabilidad.modelos_libro import CERRADO, CONFIRMADO
from core.contabilidad.models import (AjusteApertura, AplicacionAuxiliar, Apertura, Asiento, AuxiliarApertura, Contabilizacion,
                                      Cuenta, EjercicioContable, LineaAsiento, VinculoHistorico)

DOCUMENTO = 'auxiliar_apertura'   # LineaAsiento.documento_tipo de la línea de cartera de un cobro (cartera_inicial)
CUENTA_CAMBIADA = 'cuenta_de_apertura_cambiada'
AJUSTAR, SUSTITUIR, REVERSAR = 'ajustar', 'sustituir', 'reversar'

TEXTOS = {
    'estado': 'Solo la apertura confirmada vigente se ajusta, se sustituye o se reversa.',
    'sin_asiento': 'La apertura empezó sin saldos y no tiene asiento: no se ajusta. Si hace falta, sustitúyela por una con '
                   'saldos.',
    'sustitucion_en_curso': 'Ya hay una apertura sustituta en preparación (la {id}): continúa con ella o descártala.',
    'apertura_existente': servicio.TEXTOS['apertura_existente'],
    'auxiliar_con_aplicaciones': '{n} documento(s) de la cartera inicial tienen cobros, pagos o descargos vigentes: anúlalos '
                                 'antes de reversar la apertura.',
    'apertura_con_ajustes': 'La apertura tiene {n} ajuste(s) vigente(s): revérsalos, del último al primero, antes de reversarla.',
    'periodo_cerrado': 'Hay períodos cerrados desde el inicio de la contabilidad ({periodos}): la apertura no se sustituye ni '
                       'se reversa sobre ellos.',
    'ejercicio_cerrado': 'El ejercicio {anio} del corte está cerrado: la apertura no se sustituye ni se reversa sobre él.',
    'cuenta_cambiada': 'La apertura movió el documento {numero} de la cuenta {anterior} a la {nueva}: el asiento del cobro '
                       'sigue en la anterior. Recontabilízalo desde la cartera inicial.',
}


# ---------------------------------------------------------------- registro de dependientes

@dataclass(frozen=True)
class Dependiente:
    """Un bloque que guarda algo colgado de la apertura (por la raíz del linaje de sus auxiliares)."""
    nombre: str
    impacto: Callable
    al_sustituir: Callable | None = None
    al_reversar: Callable | None = None


REGISTRO = {}   # nombre → Dependiente, en el orden en que se registran (el orden de bloqueos: bancos y tributario, al final)


def registrar(nombre, *, impacto, al_sustituir=None, al_reversar=None):
    """Suscribe un dependiente de la apertura. Un nombre repetido es un error de programación (ValueError)."""
    if nombre in REGISTRO:
        raise ValueError(f'El dependiente {nombre!r} ya está registrado.')
    REGISTRO[nombre] = Dependiente(nombre, impacto, al_sustituir, al_reversar)
    return REGISTRO[nombre]


def quitar(nombre):
    """Lo contrario de `registrar` (para las pruebas y para un bloque que se apaga)."""
    REGISTRO.pop(nombre, None)


def de_los_registrados(apertura):
    """`[{nombre, codigo, texto, cantidad, bloquea}]` de lo que dicen los dependientes registrados."""
    salida = []
    for dependiente in REGISTRO.values():
        dicho = dependiente.impacto(apertura) or []
        for fila in (dicho if isinstance(dicho, (list, tuple)) else [dicho]):
            salida.append({'nombre': dependiente.nombre, 'codigo': fila.get('codigo') or dependiente.nombre,
                           'texto': fila.get('texto') or '', 'cantidad': int(fila.get('cantidad') or 0),
                           'bloquea': bool(fila.get('bloquea'))})
    return salida


def al_sustituir(paso):
    """Dentro de confirmar la sustituta, después de sus pasos: cada dependiente puede abortar con su 409."""
    for dependiente in REGISTRO.values():
        if dependiente.al_sustituir is not None:
            dependiente.al_sustituir(paso)


def al_reversar(request, apertura):
    """Dentro de reversar la apertura, después de sus pasos: cada dependiente puede abortar con su 409."""
    for dependiente in REGISTRO.values():
        if dependiente.al_reversar is not None:
            dependiente.al_reversar(request, apertura)


# ---------------------------------------------------------------- lecturas

def cadena(apertura):
    """Ids de la apertura y de las que sustituyó (la que sustituye, la que esa sustituyó…), de la más nueva a la más
    antigua. Sin sustitución, ninguna consulta; con ella, una por eslabón."""
    ids, siguiente = [apertura.pk], apertura.sustituye_id
    while siguiente is not None and siguiente not in ids:
        ids.append(siguiente)
        siguiente = Apertura.objects.filter(pk=siguiente).values_list('sustituye_id', flat=True).first()
    return ids


def ajustes_vigentes(apertura):
    """Los ajustes vigentes de la apertura y de las que sustituyó (sus asientos siguen en el libro: son J)."""
    return AjusteApertura.objects.filter(apertura_id__in=cadena(apertura), estado=VIGENTE)


def raiz_efectiva(consulta):
    return consulta.annotate(raiz_efectiva=Coalesce('raiz', 'id', output_field=BigIntegerField()))


def vigentes_por_raiz(apertura, raices=None):
    """`{raíz: AuxiliarApertura}` de los auxiliares vigentes de la apertura (el documento vigente de cada linaje). Una
    consulta."""
    consulta = raiz_efectiva(AuxiliarApertura.objects.filter(apertura=apertura, estado=VIGENTE))
    if raices is not None:
        consulta = consulta.filter(raiz_efectiva__in=sorted(raices))
    return {a.raiz_efectiva: a for a in consulta.order_by('id')}


def aplicado_por_raiz(raices):
    """`{raíz: Σ importe de las aplicaciones vigentes del linaje}` (solo las que tienen algo): una consulta agregada."""
    raices = sorted({r for r in raices if r is not None})
    if not raices:
        return {}
    return {fila['raiz']: fila['total'] for fila in AplicacionAuxiliar.objects.filter(estado=VIGENTE, raiz_id__in=raices)
            .values('raiz').annotate(total=Sum('importe')).order_by() if fila['total']}


def aplicaciones(apertura, vigentes=None):
    """`[{auxiliar_id, raiz_id, numero, aplicado}]`: los linajes de los auxiliares vigentes de la apertura con aplicaciones
    vigentes. Dos consultas (una si ya se pasan los vigentes)."""
    vigentes = vigentes_por_raiz(apertura) if vigentes is None else vigentes
    aplicado = aplicado_por_raiz(vigentes)
    return [{'auxiliar_id': vigentes[raiz].pk, 'raiz_id': raiz, 'numero': vigentes[raiz].documento_numero,
             'aplicado': servicio.importe_texto(total)} for raiz, total in sorted(aplicado.items())]


def asientos_posteriores(apertura):
    """`(n, primera fecha)` de los asientos ordinarios vigentes posteriores al corte (sin la apertura ni su reverso, sin
    reversos ni reversados). Una consulta agregada."""
    fila = (Asiento.objects.filter(fecha__gt=apertura.fecha_corte, reversado_por__isnull=True, reversa_de__isnull=True)
            .exclude(inicio_contable.NO_ORDINARIOS).aggregate(n=Count('id'), primera=Min('fecha')))
    return fila['n'], fila['primera']


def periodos_cerrados(corte):
    """Los meses cerrados desde el día siguiente al corte (`AAAA-MM`)."""
    return servicio._periodos_cerrados(corte + timedelta(days=1))


def ejercicio_cerrado(anio):
    return EjercicioContable.objects.filter(anio=anio, estado=CERRADO).exists()


def movimientos_kardex(apertura):
    """Los saldos iniciales vigentes del kardex que creó la apertura (inventario_inicial.movimientos_de)."""
    from core.contabilidad import inventario_inicial
    return inventario_inicial.movimientos_de(apertura).filter(anulado_en__isnull=True).count()


def vinculos_historicos(apertura):
    """Los destinos vigentes de documentos importados que apuntan a la apertura o a uno de sus auxiliares."""
    return VinculoHistorico.objects.filter(Q(apertura=apertura) | Q(auxiliar__apertura=apertura), estado=VIGENTE)


def sustitucion_en_curso(apertura):
    """La apertura en preparación que sustituye a esta, o None."""
    return Apertura.objects.filter(sustituye=apertura, estado__in=EN_PREPARACION).first()


def _cuenta(cuentas, pk):
    cuenta = cuentas.get(pk)
    return {'id': pk, 'codigo': cuenta.codigo, 'nombre': cuenta.nombre} if cuenta is not None else {'id': pk}


def divergencias(apertura, vigentes=None):
    """Los expedientes confirmados de cobros y pagos de la cartera inicial de los linajes de la apertura, con la cuenta de su
    línea de cartera (`cuenta_anterior`) y la del documento vigente del linaje (`cuenta_nueva`): `[{expediente, aplicacion,
    raiz_id, auxiliar_id, asiento: {id, numero}, cuenta_anterior, cuenta_nueva, divergente, difiere}]`. `difiere` es lo
    calculado; `divergente`, lo que el expediente tiene marcado. Se localizan por las líneas de asiento con el documento
    `auxiliar_apertura` = la raíz (índice de LineaAsiento). Cuatro consultas como mucho."""
    vigentes = vigentes_por_raiz(apertura) if vigentes is None else vigentes
    cartera = {raiz: a for raiz, a in vigentes.items() if a.naturaleza in ('cliente', 'proveedor')}
    if not cartera:
        return []
    lineas = list(LineaAsiento.objects.filter(documento_tipo=DOCUMENTO, documento_id__in=sorted(cartera),
                                              asiento__reversado_por__isnull=True, asiento__reversa_de__isnull=True)
                  .values_list('asiento_id', 'cuenta_id', 'documento_id'))
    if not lineas:
        return []
    por_asiento = {asiento: (cuenta, raiz) for asiento, cuenta, raiz in lineas}
    expedientes = list(Contabilizacion.objects.filter(asiento_id__in=sorted(por_asiento), estado=CONFIRMADO)
                       .select_related('asiento').order_by('id'))
    ids = {c for c, _ in por_asiento.values()} | {a.cuenta_id for a in cartera.values()}
    cuentas = {c.pk: c for c in Cuenta.objects.filter(pk__in=sorted(ids))}
    salida = []
    for expediente in expedientes:
        anterior, raiz = por_asiento[expediente.asiento_id]
        nuevo = cartera[raiz]
        salida.append({'expediente': expediente.pk, 'aplicacion': expediente.origen_id, 'raiz_id': raiz,
                       'auxiliar_id': nuevo.pk, 'numero': nuevo.documento_numero,
                       'asiento': {'id': expediente.asiento_id, 'numero': expediente.asiento.numero_completo},
                       'cuenta_anterior': _cuenta(cuentas, anterior), 'cuenta_nueva': _cuenta(cuentas, nuevo.cuenta_id),
                       'divergente': expediente.divergente, 'difiere': anterior != nuevo.cuenta_id})
    return salida


def excepcion_de_cuenta(divergencia):
    """La excepción `cuenta_de_apertura_cambiada` que se deja en el expediente (bloque 3: se recontabiliza a pedido)."""
    anterior, nueva = divergencia['cuenta_anterior'], divergencia['cuenta_nueva']
    return {'codigo': CUENTA_CAMBIADA, 'texto': TEXTOS['cuenta_cambiada'].format(
        numero=divergencia['numero'] or f'n.º {divergencia["raiz_id"]}', anterior=anterior.get('codigo', anterior['id']),
        nueva=nueva.get('codigo', nueva['id'])), 'linea': None, 'nivel': 'informa',
        'detalle': {'cuenta_anterior': anterior['id'], 'cuenta_nueva': nueva['id'], 'raiz_id': divergencia['raiz_id']}}


# ---------------------------------------------------------------- impacto

def _motivo(motivos, codigo, texto, *acciones):
    motivos.append({'codigo': codigo, 'texto': texto, 'acciones': list(acciones)})


def impacto(apertura):
    """El cuerpo de GET apertura/<id>/impacto/ (ver el encabezado del módulo). Unas doce consultas, ninguna por fila."""
    confirmada = apertura.estado == CONFIRMADA
    vigentes = vigentes_por_raiz(apertura) if apertura.estado in CON_CONFIRMACION else {}
    con_aplicaciones = aplicaciones(apertura, vigentes) if vigentes else []
    n_posteriores, primera = asientos_posteriores(apertura)
    cerrados = periodos_cerrados(apertura.fecha_corte)
    del_corte = ejercicio_cerrado(apertura.fecha_corte.year)
    ajustes = list(ajustes_vigentes(apertura).order_by('id')) if apertura.estado in CON_CONFIRMACION else []
    en_curso = sustitucion_en_curso(apertura) if confirmada else None
    otra_en_preparacion = (Apertura.objects.filter(estado__in=EN_PREPARACION).exclude(sustituye=apertura).first()
                           if confirmada and en_curso is None else None)
    registrados = de_los_registrados(apertura)
    divergentes = [d for d in divergencias(apertura, vigentes) if d['difiere']] if vigentes else []

    motivos = []
    if not confirmada:
        _motivo(motivos, 'estado', TEXTOS['estado'], AJUSTAR, SUSTITUIR, REVERSAR)
    else:
        if apertura.asiento_id is None:
            _motivo(motivos, 'sin_asiento', TEXTOS['sin_asiento'], AJUSTAR)
        if en_curso is not None:
            _motivo(motivos, 'sustitucion_en_curso', TEXTOS['sustitucion_en_curso'].format(id=en_curso.pk), AJUSTAR,
                    SUSTITUIR, REVERSAR)
        elif otra_en_preparacion is not None:
            _motivo(motivos, 'apertura_existente', TEXTOS['apertura_existente'], SUSTITUIR)
        if con_aplicaciones:
            _motivo(motivos, 'auxiliar_con_aplicaciones',
                    TEXTOS['auxiliar_con_aplicaciones'].format(n=len(con_aplicaciones)), REVERSAR)
        if ajustes:
            _motivo(motivos, 'apertura_con_ajustes', TEXTOS['apertura_con_ajustes'].format(n=len(ajustes)), REVERSAR)
        if cerrados:
            _motivo(motivos, 'periodo_cerrado', TEXTOS['periodo_cerrado'].format(periodos=', '.join(cerrados)), SUSTITUIR,
                    REVERSAR)
        if del_corte:
            _motivo(motivos, 'ejercicio_cerrado', TEXTOS['ejercicio_cerrado'].format(anio=apertura.fecha_corte.year),
                    SUSTITUIR, REVERSAR)
        for fila in registrados:
            if fila['bloquea']:
                _motivo(motivos, fila['codigo'], fila['texto'], SUSTITUIR, REVERSAR)

    def puede(accion):
        return confirmada and not any(accion in m['acciones'] for m in motivos)

    ultimo = ajustes[-1] if ajustes else None
    return {
        'apertura': {'id': apertura.pk, 'estado': apertura.estado, 'version': apertura.version,
                     'fecha_corte': apertura.fecha_corte.isoformat(), 'sustituye': apertura.sustituye_id},
        'aplicaciones': con_aplicaciones,
        'asientos_posteriores': n_posteriores, 'primera_fecha': primera.isoformat() if primera else None,
        'periodos_cerrados': cerrados, 'ejercicio_del_corte_cerrado': del_corte,
        'ajustes_vigentes': len(ajustes),
        'ultimo_ajuste': {'id': ultimo.pk, 'numero': ultimo.numero, 'apertura_id': ultimo.apertura_id,
                          'fecha': ultimo.fecha.isoformat()} if ultimo else None,
        'movimientos_kardex': movimientos_kardex(apertura) if apertura.estado in CON_CONFIRMACION else 0,
        'auxiliares_vigentes': len(vigentes),
        'vinculos_historicos': vinculos_historicos(apertura).count() if apertura.estado in CON_CONFIRMACION else 0,
        'divergentes': [{'expediente': d['expediente'], 'aplicacion': d['aplicacion'], 'auxiliar_id': d['auxiliar_id'],
                         'raiz_id': d['raiz_id'], 'asiento': d['asiento'], 'cuenta_anterior': d['cuenta_anterior'],
                         'cuenta_nueva': d['cuenta_nueva'], 'marcado': d['divergente']} for d in divergentes],
        'dependientes': registrados,
        'sustitucion_en_curso': {'id': en_curso.pk, 'estado': en_curso.estado, 'version': en_curso.version,
                                 'fecha_corte': en_curso.fecha_corte.isoformat()} if en_curso else None,
        'puede_ajustar': puede(AJUSTAR), 'puede_sustituir': puede(SUSTITUIR), 'puede_reversar': puede(REVERSAR),
        'motivos': motivos,
    }

