"""Formularios de las pantallas de importación que tienen formulario de servidor."""
from django import forms


class RetencionRecibidaDesdeDocumentoForm(forms.Form):
    """«Registrar retención recibida» desde un 07 importado (espec-etapa2-compras §6.J): solo las confirmaciones explícitas
    de registrar un documento que no está verificado en el SRI (cuando la regla de importación lo exige) y, con la guarda
    de la importación encendida (contabilidad), uno emitido hasta el corte de la apertura (la pantalla la pinta con el
    texto de la guarda, que lleva la fecha del corte)."""
    confirmar_sin_verificar = forms.BooleanField(label='Registrar aunque el documento no esté verificado en el SRI', required=False)
    confirmar_anterior_al_corte = forms.BooleanField(label='Confirmo que la apertura contable no incluye esta retención',
                                                     required=False)
