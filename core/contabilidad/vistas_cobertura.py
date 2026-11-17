"""Cobertura por período de la apertura (bloque 2, Parte C regla 8; corte 2): lo declarado por mes y ámbito y sus
hechos. Las reglas están en cobertura.py.

Paquete P3 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P3 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P3 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET, POST api/apertura/cobertura/`                         `contabilidad_apertura_cobertura`

El GET sin parámetros responde 200 (el año en curso). Permisos: ver `view_apertura`; declarar `add_apertura`
(declarar `conciliada`, `change_confirmacion_apertura`)."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []
