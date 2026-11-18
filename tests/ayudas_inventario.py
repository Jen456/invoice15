"""Fábricas del inventario inicial de la apertura (paquete P2 del recorrido contable). Datos ficticios. Empiezan en
tests/ayudas_contables.py (`ac`): la apertura con los servicios y los auxiliares de inventario por ORM (los crea el
servicio de P1 cuando exista; aquí, con la forma del modelo)."""
from datetime import date
from decimal import Decimal

from core.contabilidad import inventario_inicial
from core.contabilidad.models import Apertura, InicioContable, MovimientoManual
from core.tenancy.context import company_context
from tests import ayudas_contables as ac

CORTE = date(2025, 12, 31)
DESDE = date(2026, 1, 1)


def total_de(existencias):
    """Σ redondear(cantidad × costo) de `[(producto, cantidad, costo[, almacén])]`."""
    return sum((inventario_inicial.saldo_inicial(cantidad, costo) for _, cantidad, costo, *_ in existencias), Decimal('0'))


def apertura_con_inventario(empresa, cuentas, existencias, *, modo='solo_conciliar', usuario=None, linea_inventario=None,
                            filas=None):
    """Apertura en revisión (crear → mapear → editar `inventario_modo` → enviar, con los servicios) cuya línea de
    Inventario lleva `existencias` = `[(producto, cantidad, costo[, almacén])]` como auxiliares vigentes; la línea de
    inventario va por Σ saldos (o `linea_inventario`) y Capital por lo mismo, para que cuadre. Devuelve `(apertura,
    auxiliares)` (la apertura releída)."""
    total = Decimal(linea_inventario) if linea_inventario is not None else total_de(existencias)
    filas = filas or [(cuentas['inventario'], f'{total:.2f}', None), (cuentas['capital'], None, f'{total:.2f}')]
    campos = {'inventario_modo': modo} if modo != 'solo_conciliar' else {}   # el modo por defecto no se edita
    apertura = ac.apertura_en_revision(empresa, filas, usuario=usuario, **campos)
    linea = ac.linea_de(empresa, apertura, cuentas['inventario'])
    auxiliares = [ac.auxiliar_de_inventario(empresa, linea, producto, cantidad, costo,
                                            almacen=resto[0] if resto else 'principal')
                  for producto, cantidad, costo, *resto in existencias]
    with company_context(empresa):
        return Apertura.objects.get(pk=apertura.pk), auxiliares


def saldo_manual(empresa, producto, cantidad, costo, fecha, *, clave=None, tipo='saldo_inicial', documento='Conteo físico'):
    """Un movimiento manual del kardex por ORM (no cambia el stock), como lo deja servicios.registrar."""
    with company_context(empresa):
        return MovimientoManual.objects.create(
            clave=clave or ac.clave('manual'), producto=producto, tipo=tipo, fecha=fecha, cantidad=cantidad,
            costo_unitario=Decimal(str(costo)) if costo is not None else None, documento=documento)


def evaluar(empresa, apertura, **kw):
    """apertura.evaluar con el inicio de la empresa: `(bloqueos, advertencias)` como `{codigo: entrada}`."""
    from core.contabilidad import apertura as servicio
    with company_context(empresa):
        ev = servicio.evaluar(Apertura.objects.get(pk=apertura.pk), InicioContable.objects.first(), **kw)
    return {b['codigo']: b for b in ev.bloqueos}, {a['codigo']: a for a in ev.advertencias}


def movimientos(empresa, apertura=None):
    """Los movimientos manuales del kardex de la empresa (de la apertura, si se pasa), por id."""
    with company_context(empresa):
        consulta = inventario_inicial.movimientos_de(apertura) if apertura is not None else MovimientoManual.objects.all()
        return list(consulta.order_by('id'))
