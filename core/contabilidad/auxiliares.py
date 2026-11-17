"""Auxiliares de la apertura contable (bloque 2, Parte C; corte 2): el detalle que explica el saldo de una línea
(documentos de cartera, productos del inventario, cuentas bancarias, activos y saldos tributarios). Explican, no
contabilizan.

Paquete P1 del recorrido contable (`/root/invoice15/contable/entrega-recorrido/puntos-de-extension.md`). Este módulo nace
con lo que el resto del código ya llama, sin hacer nada todavía; P1 lo rellena aquí, sin editar apertura.py ni
capacidades.py:

- `evaluar(ev)` y `al_confirmar(paso)`: ganchos de apertura.evaluar y apertura.confirmar (core/contabilidad/ganchos.py);
- `avisos_de_la_apertura(request)`: avisos que la función `apertura` del contrato de capacidades añade a los suyos;
- `crear(...)` y `completar_campos(...)`: las dos firmas que cruzan paquetes (las usan los documentos anteriores al
  corte, P11, y los cambios de la apertura, P12). P1 las implementa con esta firma o deja escrita en su informe la que
  fije.

Todo servicio de auxiliares lee el detalle que vale para una línea con apertura.detalle_de (en una apertura confirmada
vale la copia fijada, no el auxiliar que la cuenta declara hoy). Las inserciones por lotes están permitidas aquí
(lotes.MODULOS_CON_LOTES)."""
from core.contabilidad import lectura_tabular

# Límite de la importación de auxiliares (`POST apertura/<id>/importar/` con `tipo=auxiliares`). P1 lo fija aquí tras la
# medida K8 de decisiones.md (si 20 000 filas pasan de 20 s, se queda en el de la tabla: 2 MB y 5 000 filas) y lo usa al
# leer el archivo. paginas.LIMITES['auxiliares'] lo anuncia a la pantalla (U4, `fp.pagina.limites.auxiliares`): los dos
# nombres no cambian.
MAX_BYTES = lectura_tabular.MAX_BYTES
MAX_FILAS = lectura_tabular.MAX_FILAS


def evaluar(ev):
    """Gancho de apertura.evaluar (ganchos.EVALUAR; `ev` es un ganchos.Evaluando). Aquí van, con `ev.bloqueo(...)` y
    `ev.advertencia(...)`: `auxiliar_duplica_operativo` (bloqueo; ya tiene su lugar en apertura.ORDEN_BLOQUEOS),
    `vinculo_no_concilia` (advertencia) y el evento `vinculo_roto` de la primera detección (la única escritura que validar
    admite; con `ev.request`). `auxiliar_no_concilia`, `vinculo_roto` y `auxiliar_incompleto` ya los decide apertura.evaluar
    con `ev.auxiliares` y `ev.ajustes`."""


def al_confirmar(paso):
    """Gancho de apertura.confirmar, con el asiento inicial hecho y el detalle de cada línea fijado
    (ganchos.DESPUES_DEL_ASIENTO; `paso` es un ganchos.Confirmando). Lo que los auxiliares deban fijar al confirmar, en la
    misma transacción y con el candado del libro tomado. Su rastro, en `paso.detalle`."""


def avisos_de_la_apertura(request):
    """Avisos de la función `apertura` del contrato de capacidades que salen de los auxiliares (ganchos.AVISOS): una
    lista de `capacidades.aviso(...)`. Los cuatro de la especificación ya están en capacidades.py."""
    return []


def crear(request, apertura, auxiliares, *, ajuste=None):
    """Alta de auxiliares vigentes en `apertura`, dentro de la transacción de quien llama y con la apertura ya bloqueada.

    `auxiliares`: lista de dicts con la forma de `POST apertura/<id>/auxiliares/` (`linea_id`, los campos de su
    naturaleza, `saldo_inicial`, `cxc_id?`, `cxp_id?`, `distinto_de_operativo?`, `nota?`, `sucede_a?`). Linaje: con
    `sucede_a` (o, en una apertura que sustituye a otra, por clave natural exacta) el nuevo lleva `antecesor` y hereda la
    `raiz` del anterior. `ajuste`: el AjusteApertura que los crea, si nacen de un ajuste. Devuelve los AuxiliarApertura
    creados, en el orden recibido. No sube la versión de la apertura ni audita: lo hace quien llama, una vez, con todos
    sus cambios; tampoco decide A ≤ I + J (quien llama lo comprueba al final). Errores: api.ErrorApi con `errores` por
    posición (`auxiliares.<n>.<campo>`)."""
    raise NotImplementedError('auxiliares.crear: lo implementa el paquete P1 (Parte C del bloque 2)')


def completar_campos(request, auxiliar, campos, *, origen):
    """Rellena solo los campos de identificación del auxiliar que están vacíos con `campos` (`{campo: valor}`); nunca el
    saldo, ni un importe, tercero o naturaleza ya escritos. Por cada campo que cambia inserta el EventoApertura con
    `{auxiliar_id, campo, anterior, nuevo, origen}` y, al final, sube una vez la versión de la apertura. `origen`: de dónde
    sale el dato (`{'tipo': 'documento_importado', 'id': …}`…). Devuelve `{campo: [anterior, nuevo]}` de lo que cambió
    (vacío: nada). Dentro de la transacción de quien llama, con el auxiliar bloqueado."""
    raise NotImplementedError('auxiliares.completar_campos: lo implementa el paquete P1 (Parte C del bloque 2)')
