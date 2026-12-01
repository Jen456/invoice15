"""/configuracion/numeracion/: numeración de todos los establecimientos, puntos y documentos en una pantalla (piloto,
core/configuracion/numeracion.py) y establecimientos traídos del catastro del SRI (core/configuracion/catastro_sri.py)."""
from django.urls import path

from core.configuracion import views

urlpatterns = [
    path('', views.NumeracionView.as_view(), name='configuracion_numeracion'),
    path('estado.json', views.NumeracionEstadoView.as_view(), name='configuracion_numeracion_estado'),
    path('sri/', views.NumeracionSriView.as_view(), name='configuracion_numeracion_sri'),
    path('sri.json', views.NumeracionSriView.as_view(formato='json'), name='configuracion_numeracion_sri_json'),
]
