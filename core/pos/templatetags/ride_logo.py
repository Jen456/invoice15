"""Identidad del emisor en el RIDE, el ticket y los demás PDF de comprobantes: {% load ride_logo %},
{% logo_emisor comprobante as logo %}{% if logo %}<img src="{{ logo }}">{% endif %} y
{% nombre_comercial_emisor comprobante as nombre_comercial %}.

La regla está en un solo sitio (core.pos.models: logo_del_comprobante y nombre_comercial_del_comprobante): la identidad del
establecimiento del punto de emisión de la secuencia del comprobante si la tiene; si no, la de la empresa. La razón social
y el RUC son siempre los de la empresa.
"""
from django import template

from core.pos.models import logo_url_de, nombre_comercial_de

register = template.Library()


@register.simple_tag
def logo_emisor(comprobante):
    """URL del logo del comprobante ('' si no lleva)."""
    return logo_url_de(comprobante)


@register.simple_tag
def nombre_comercial_emisor(comprobante):
    """Nombre comercial que muestra el comprobante ('' si ni el establecimiento ni la empresa tienen)."""
    return nombre_comercial_de(comprobante)
