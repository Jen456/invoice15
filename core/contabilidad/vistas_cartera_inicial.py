"""Cobros, pagos y otros descargos sobre los saldos iniciales de la apertura (bloque 2, Parte D; corte 2). Las reglas
están en cartera_inicial.py.

Paquete P4 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P4 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P4 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/cartera/`                                 `contabilidad_cartera`
- `GET api/apertura/cartera/<int:pk>/`                        `contabilidad_cartera_auxiliar`
- `POST api/apertura/cartera/<int:pk>/aplicaciones/`          `contabilidad_cartera_aplicaciones`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/anular/`   `contabilidad_cartera_aplicacion_anular`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/contabilizar/`    `contabilidad_cartera_aplicacion_contabilizar`
- `POST api/apertura/cartera/aplicaciones/<int:pk>/recontabilizar/`  `contabilidad_cartera_aplicacion_recontabilizar`
- `GET api/apertura/cartera/aplicaciones/<int:pk>/descargar/` `contabilidad_cartera_aplicacion_descargar`

El GET de `api/apertura/cartera/` sin parámetros responde 200 (`tipo=cliente`; sin apertura confirmada, `corte: null`).
Permisos: ver `view_apertura`; cobrar, pagar y descargar `add_aplicacionauxiliar`; anular `change_aplicacionauxiliar`.
La acción `cobrar` de la apertura se anuncia si y solo si `POST api/apertura/cartera/<id>/aplicaciones/` existe
(tests/test_apertura_preparar.py), y la función `cartera_inicial`, si y solo si existe `api/apertura/cartera/`."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []

# Interruptor de construcción (core/contabilidad/construccion.py). Al publicar sus rutas, P4 deja aquí `CONSTRUIDO =
# ('cartera_inicial', 'cobrar')` y con eso la función `cartera_inicial` del contrato de capacidades pasa a disponible y
# la apertura anuncia la acción `cobrar`. Es la única línea que hay que tocar para encenderlo; mientras siga vacía, nada
# de esto se anuncia.
CONSTRUIDO = ()


def requisitos(request):
    """Datos por completar propios de la función `cartera_inicial` del contrato de capacidades, además de los que ya declara
    capacidades.py (`apertura_sin_confirmar`): una lista de `capacidades.dato(codigo, texto, url)`. Vacía: ninguno."""
    return []


def avisos(request):
    """Avisos propios de la función `cartera_inicial` (lo pendiente que no impide usarla), además de los que ya declara
    capacidades.py (ninguno): una lista de `capacidades.aviso(...)`."""
    return []
