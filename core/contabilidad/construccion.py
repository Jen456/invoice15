"""Interruptores de construcción del recorrido contable: qué funciones del contrato de capacidades y qué acciones de la
apertura tienen ya publicada su ruta.

Lo dice el paquete que las entrega, en SU módulo de vistas y con una sola línea, al publicar sus rutas:

    CONSTRUIDO = ('cartera_inicial', 'cobrar')        # core/contabilidad/vistas_cartera_inicial.py

Aquí solo viven la tabla de qué módulo enciende cada código y su lectura; nadie edita este archivo para encender lo suyo
(así dos paquetes que trabajan a la vez no tocan la misma línea). Mientras un código no esté en el `CONSTRUIDO` de su
módulo:

- una función del contrato (capacidades.DelRecorrido) responde `modulo_pendiente`, sin ruta ni permisos;
- una acción de la apertura (apertura.capacidades_de) responde falso aunque el rol, el estado y la licencia la permitan.

Nada se anuncia sin su ruta, y al revés: tests/test_capacidades.py y tests/test_apertura_preparar.py comprueban que un
código está encendido si y solo si su ruta está publicada. La lectura es perezosa (al resolver una petición, no al
importar): los módulos de vistas importan `api`, que importa `capacidades`."""
from importlib import import_module

# Función del contrato de capacidades → módulo de vistas que la enciende.
DE_FUNCIONES = {
    'cartera_inicial': 'core.contabilidad.vistas_cartera_inicial',
    'historico': 'core.contabilidad.vistas_historico',
    'asientos_manuales': 'core.contabilidad.vistas_asientos',
}
# Acción de la apertura (apertura.REGLAS_CAPACIDAD) → módulo de vistas que la enciende.
DE_ACCIONES = {
    'cobrar': 'core.contabilidad.vistas_cartera_inicial',
    'sustituir': 'core.contabilidad.vistas_apertura_cambios',
    'ajustar': 'core.contabilidad.vistas_apertura_cambios',
    'reversar': 'core.contabilidad.vistas_apertura_cambios',
}
INTERRUPTORES = {**DE_FUNCIONES, **DE_ACCIONES}


def construido(codigo):
    """El paquete dueño de `codigo` ya lo encendió en el `CONSTRUIDO` de su módulo de vistas. Un código que no está en
    INTERRUPTORES es un error de programación (KeyError), no algo «sin construir»."""
    return codigo in getattr(import_module(INTERRUPTORES[codigo]), 'CONSTRUIDO', ())


def acciones_sin_construir():
    """Las acciones de la apertura cuya ruta todavía no existe."""
    return frozenset(accion for accion in DE_ACCIONES if not construido(accion))
