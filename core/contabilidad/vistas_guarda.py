"""Guarda de la importación (bloque 2, Parte F regla 4; corte 2): encenderla o apagarla. La regla está en historico.py
(`guarda_incorporacion`).

Paquete P7 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P7 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P7 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `POST api/apertura/guarda-importacion/`                     `contabilidad_apertura_guarda_importacion`

Solo POST: un GET responde 405 `metodo` (ya está en ESPERADOS de tests/test_rutas.py). Permiso:
`change_confirmacion_apertura`. No pide plan Ilimitado: no declara `funcion`."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []
