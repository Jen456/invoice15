"""Auxiliares de la apertura (bloque 2, Parte C; corte 2): alta por lista o por lote, anular, vincular, desvincular,
completar y partidas de banco. Las reglas están en auxiliares.py.

Paquete P1 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P1 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P1 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET, POST api/apertura/<int:pk>/auxiliares/`               `contabilidad_apertura_auxiliares`
- `POST api/apertura/auxiliares/<int:pk>/anular/`             `contabilidad_apertura_auxiliar_anular`
- `POST api/apertura/auxiliares/<int:pk>/vincular/`           `contabilidad_apertura_auxiliar_vincular`
- `POST api/apertura/auxiliares/<int:pk>/desvincular/`        `contabilidad_apertura_auxiliar_desvincular`
- `POST api/apertura/auxiliares/<int:pk>/completar/`          `contabilidad_apertura_auxiliar_completar`
- `POST api/apertura/auxiliares/<int:pk>/partidas/`           `contabilidad_apertura_auxiliar_partidas`
- `POST api/apertura/partidas/<int:pk>/anular/`               `contabilidad_apertura_partida_anular`

La importación de auxiliares no tiene ruta nueva: es `POST api/apertura/<id>/importar/` con `tipo=auxiliares`
(vistas_apertura.ImportarApi y apertura_importar.py). Permisos: ver `view_apertura`; escribir `add_apertura`."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []
