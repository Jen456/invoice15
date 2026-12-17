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


def facturas(queryset):
    """Facturas con empresa, cliente, vendedor y punto de emisión (Sale.toJSON)."""
    return queryset.select_related('company', 'client__user', 'employee', 'receipt__emission_point__establishment') \
        .prefetch_related('client__user__groups', 'employee__groups')
