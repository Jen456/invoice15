"""Documentos importados anteriores al corte (bloque 2, Parte F; corte 2): lista con candidatos, destinar y anular el
vínculo. Las reglas están en historico.py.

Paquete P11 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo
nace vacío: P11 escribe aquí sus vistas (sobre api.ApiContable) y las publica en `RUTAS`, que core/contabilidad/urls.py
ya suma. Nadie más edita este archivo, y P11 no edita urls.py.

Rutas que publica (bajo /contabilidad/, con su nombre de ruta):

- `GET api/apertura/historico/`                               `contabilidad_historico`
- `POST api/apertura/historico/<int:pk>/destino/`             `contabilidad_historico_destino`
- `POST api/apertura/historico/vinculos/<int:pk>/anular/`     `contabilidad_historico_vinculo_anular`

El GET sin parámetros responde 200 (`estado=pendiente`). Permisos: ver `view_apertura`; destinar `add_apertura`.
Licencia: plan Ilimitado o Multiempresa, en la vista y antes que el permiso. Cada vista de este módulo declara
`funcion = 'historico'` y api.ApiContable responde el 403 `plan: ilimitado` (capacidades.rechazo_de_licencia_adicional):

    class HistoricoApi(api.ApiContable):
        permisos = {'GET': 'view_apertura'}
        funcion = 'historico'"""

# Rutas del módulo: una lista de `django.urls.path(...)` con el camino completo desde /contabilidad/ (`api/...`) y un nombre
# que empiece por `contabilidad_`. tests/test_andamiaje_recorrido.py comprueba que cada módulo publica solo bajo sus
# prefijos y que ningún nombre se repite.
RUTAS = []

# Interruptor de construcción (core/contabilidad/construccion.py). Al publicar sus rutas, P11 deja aquí `CONSTRUIDO =
# ('historico',)` y con eso la función `historico` del contrato de capacidades pasa a disponible. Es la única línea que
# hay que tocar para encenderlo; mientras siga vacía, nada de esto se anuncia.
CONSTRUIDO = ()


def requisitos(request):
    """Datos por completar propios de la función `historico` del contrato de capacidades, además de los que ya declara
    capacidades.py (ninguno): una lista de `capacidades.dato(codigo, texto, url)`. Vacía: ninguno."""
    return []


def avisos(request):
    """Avisos propios de la función `historico` (lo pendiente que no impide usarla), además de los que ya declara
    capacidades.py (`guarda_importacion_apagada`): una lista de `capacidades.aviso(...)`."""
    return []
