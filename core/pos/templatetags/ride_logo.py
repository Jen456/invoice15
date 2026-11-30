"""Logo del emisor en el RIDE, el ticket y los demás PDF de comprobantes: {% load ride_logo %} y
{% logo_emisor comprobante as logo %}{% if logo %}<img src="{{ logo }}">{% endif %}.

La regla está en un solo sitio (core.pos.models.logo_del_comprobante): el logo del punto de emisión de la secuencia del
comprobante si lo tiene; si no, el de la empresa; si ninguno, sin logo.
"""
from django import template

from core.pos.models import logo_url_de

register = template.Library()


@register.simple_tag
def logo_emisor(comprobante):
    """URL del logo del comprobante ('' si no lleva)."""
    return logo_url_de(comprobante)
