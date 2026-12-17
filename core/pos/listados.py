"""Listados y buscadores de ventas sin consultas por fila.

Los `toJSON` de cliente, producto y factura leen relaciones (usuario y sus grupos, categoría, promoción vigente, empresa,
vendedor): una a una, cada fila costaba entre 3 y 8 consultas. Aquí se precargan en la consulta del listado; la
respuesta que leen las pantallas no cambia. Siempre sobre el gestor de la empresa activa (`objects`).
"""
from django.db.models import OuterRef, Subquery


def clientes(queryset):
    """Clientes con su usuario y los grupos del usuario (Client.toJSON → User.toJSON)."""
    return queryset.select_related('user').prefetch_related('user__groups')


def productos(queryset):
    """Productos con su categoría y el precio de la promoción vigente (Product.toJSON lo pedía tres veces por fila).

    `precio_promocion_precargado` es el mismo dato que Product.get_price_promotion: el primer detalle (por id) de una
    promoción activa de la empresa, o NULL si no hay.
    """
    from core.pos.models import PromotionsDetail
    vigente = PromotionsDetail.objects.filter(product=OuterRef('pk'), promotion__state=True).order_by('pk')
    return queryset.select_related('category').annotate(precio_promocion_precargado=Subquery(vigente.values('price_final')[:1]))


# Relaciones que lee Sale.toJSON. Van con prefetch_related y no con select_related: así cada empresa, cliente, numeración y
# vendedor es UNA instancia compartida por todas sus facturas (select_related crea 8 instancias por fila; con 20.000
# facturas eso costaba más que la consulta). Con `memo` en toJSON (models.json_de) su JSON se arma una vez.
RELACIONES_FACTURA = ('company', 'client__user__groups', 'employee__groups', 'receipt__emission_point__establishment')


def relaciones_factura(prefijo=''):
    """RELACIONES_FACTURA vistas desde otro modelo (p. ej. 'sale__' en la CxC o la nota de crédito)."""
    return [prefijo + relacion for relacion in RELACIONES_FACTURA]


def facturas(queryset):
    """Facturas con empresa, cliente, vendedor y punto de emisión (Sale.toJSON), en consultas constantes."""
    return queryset.defer('xml_signed').prefetch_related(*RELACIONES_FACTURA)   # el XML firmado no viaja (toJSON lo excluye)


def pagina(request, filas):
    """Paginación OPCIONAL de los listados que responden una lista (contrato en cierre-comercial/optimizacion.md).

    Sin `pagina` en la petición devuelve None y la vista responde como siempre (la lista completa). Con
    `pagina` (y `por_pagina`, 1 a 500, por defecto 100) devuelve `(filas_de_la_pagina, paginacion)`, con el mismo orden
    del listado completo (por id si el listado no fija uno) y `paginacion` = {pagina, por_pagina, total, paginas}
    (core/contabilidad/paginacion.py)."""
    from core.contabilidad import paginacion
    datos = request.POST if request.method == 'POST' else request.GET
    if datos.get('pagina') in (None, ''):
        return None

    class _Errores(list):
        def agregar(self, campo, texto):
            self.append(texto)

    errores = _Errores()
    numero, por_pagina = paginacion.pedida(datos, errores)
    if errores:
        raise ValueError(' '.join(errores))
    if not filas.ordered:   # sin ORDER BY, LIMIT/OFFSET no es estable en PostgreSQL: filas repetidas u omitidas entre páginas
        filas = filas.order_by('pk')
    total = filas.count()
    return list(filas[paginacion.tramo(numero, por_pagina)]), paginacion.datos(numero, por_pagina, total)
