"""Asientos manuales, su bandeja y el reverso desde el diario (lo mínimo del bloque 3 para el recorrido). Las reglas
están en asientos_manuales.py y bandeja.py.

Paquete P6 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P6 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P6 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/asientos/`                                         `contabilidad_asientos`
- `GET api/asientos/<int:pk>/`                                `contabilidad_asientos_expediente`
- `POST api/asientos/manuales/`                               `contabilidad_asientos_manuales`
- `PATCH api/asientos/manuales/<int:pk>/`                     `contabilidad_asientos_manual`
- `POST api/asientos/manuales/<int:pk>/descartar/`            `contabilidad_asientos_manual_descartar`
- `POST api/asientos/<int:pk>/confirmar/`                     `contabilidad_asientos_confirmar`
- `POST api/diario/<int:pk>/reversar/`                        `contabilidad_diario_reversar`

`api/asientos/` sin parámetros responde 200 (el mes en curso); `api/asientos/manuales/` solo admite POST (405, ya en
ESPERADOS de tests/test_rutas.py). Los id de `asientos/` son de expediente y los de `diario/`, de asiento. Permisos: ver
`view_asiento`; registrar, editar y descartar el borrador `add_asiento`; confirmar `change_asiento`; reversar
`change_reverso_asiento`. La vista del reverso vive aquí para no tocar vistas_diario.py."""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []

# Interruptor de construcción (core/contabilidad/construccion.py). Al publicar sus rutas, P6 deja aquí `CONSTRUIDO =
# ('asientos_manuales',)` y con eso la función `asientos_manuales` del contrato de capacidades pasa a disponible. Es la
# única línea que hay que tocar para encenderlo; mientras siga vacía, nada de esto se anuncia.
CONSTRUIDO = ()


def requisitos(request):
    """Datos por completar propios de la función `asientos_manuales` del contrato de capacidades, además de los que ya declara
    capacidades.py (`inicio_sin_configurar`): una lista de `capacidades.dato(codigo, texto, url)`. Vacía: ninguno."""
    return []


def avisos(request):
    """Avisos propios de la función `asientos_manuales` (lo pendiente que no impide usarla), además de los que ya declara
    capacidades.py (`motor_pendiente`): una lista de `capacidades.aviso(...)`."""
    return []
