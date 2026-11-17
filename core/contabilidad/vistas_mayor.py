"""Libro mayor y balance de comprobación (lo mínimo del bloque 3 para el recorrido). Las consultas están en mayor.py.

Paquete P5 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P5 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P5 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/mayor/`                                            `contabilidad_mayor`
- `GET api/balance/`                                          `contabilidad_balance`

`api/mayor/` sin `cuenta` responde 400 (ya está en ESPERADOS de tests/test_rutas.py); `api/balance/` sin parámetros,
200 (el mes en curso). Permiso: `view_asiento`. Son parte de la función `diario_mayor`, que ya está disponible: no hay
interruptor que encender."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []
