"""Cambios de una apertura confirmada (bloque 2, Parte E; corte 2): impacto, ajuste y su reverso, sustitución y reverso.
Las reglas están en apertura_cambios.py.

Paquete P12 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P12 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P12 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/<int:pk>/impacto/`                        `contabilidad_apertura_impacto`
- `POST api/apertura/<int:pk>/ajustes/`                       `contabilidad_apertura_ajustes`
- `POST api/apertura/ajustes/<int:pk>/reversar/`              `contabilidad_apertura_ajuste_reversar`
- `POST api/apertura/<int:pk>/sustituir/`                     `contabilidad_apertura_sustituir`
- `POST api/apertura/<int:pk>/reversar/`                      `contabilidad_apertura_reversar`

Permisos: ver `view_apertura`; ajustar, sustituir y reversar `change_confirmacion_apertura`. Cada acción de la apertura
se anuncia si y solo si su ruta existe (tests/test_apertura_preparar.py): `sustituir` ↔ `<id>/sustituir/`, `ajustar` ↔
`<id>/ajustes/`, `reversar` ↔ `<id>/reversar/`."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []

# Interruptor de construcción (core/contabilidad/construccion.py). Al publicar sus rutas, P12 deja aquí `CONSTRUIDO =
# ('sustituir', 'ajustar', 'reversar')` y con eso la apertura anuncia esas tres acciones. Es la única línea que hay que
# tocar para encenderlo; mientras siga vacía, nada de esto se anuncia.
CONSTRUIDO = ()
