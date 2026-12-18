# Cierre comercial · clave del envío (idempotencia) en la emisión de factura, nota de crédito y gasto

Cierra el pendiente de `recorridos.md`: dos POST idénticos de la misma pantalla (doble clic, reintento tras perder la
respuesta) creaban dos comprobantes, cada uno con su número y su envío al SRI. Se sigue el precedente de cobros y pagos
(`PaymentsDebtsPay.clave`, pos 0039): columna nula + restricción única parcial por empresa + campo oculto en la pantalla.

## Qué se hizo

- `core/pos/clave_envio.py` (nuevo): `leer`, `existente`, `esperar_turno`, `es_choque`, `respuesta` y la excepción
  `Repetido`.
- `Sale`, `CreditNote` y `Expenses`: `clave_envio` (CharField 40, nula, `editable=False`: fuera de los formularios, de
  `toJSON`, de los listados, del XML y del RIDE) y `UniqueConstraint(company, clave_envio)` con condición
  `clave_envio IS NOT NULL` (`venta_clave_envio_unica`, `nota_credito_clave_envio_unica`, `gasto_clave_envio_unica`).
  Migración `pos 0041_cc_clave_envio` (sobre 0040): solo AddField nulo y AddConstraint; lo existente queda en NULL y el
  código publicado (73c2523) inserta sin la columna. Declarada en `test_convivencia_versiones.py` (22) y en
  `test_migracion_vuelta_fase.py` (71 y `sin_diseno`).
- Vistas de alta (`sale`, `credit_note`, `expenses`): `context['clave_envio'] = uuid4().hex` y, con `action=add`:
  1. Sin clave (o vacía): exactamente como antes.
  2. Con clave, lo primero (antes del bloqueo de la cotización/factura y de reservar el número): si la empresa activa ya
     tiene un documento con esa clave, se responde con él sin crear nada (ni número, ni stock, ni CxC, ni XML, ni envío
     al SRI, ni correo). No se vuelve a llamar a `generate_electronic_invoice()`: lo pendiente lo retoma el listado.
  3. Dentro de la transacción, antes de cualquier otro bloqueo, `esperar_turno`: en PostgreSQL un bloqueo consultivo por
     (tabla, empresa, clave) hace que un segundo envío simultáneo espere al primero y lo encuentre. **Desviación del
     diseño, medida:** confiar solo en la restricción única producía un interbloqueo real en PostgreSQL (las dos
     inserciones de la misma clave se esperaban entre sí; `deadlock detected … venta_clave_envio_unica`), que llegaba a
     la pantalla como error. El orden cotización → secuencia no cambia; el consultivo va antes de ambos.
  4. Red de seguridad: si aun así la inserción choca con la restricción (por nombre: `diag.constraint_name` en
     PostgreSQL, columnas del índice en SQLite), la transacción ya se deshizo entera (número reservado incluido: la
     reserva está en la misma transacción) y se responde como repetido. Otros `IntegrityError` siguen saliendo como
     error. En el gasto, `ExpensesForm.save()` calla la excepción: se vuelve a buscar la clave tras deshacerse.
  5. Un intento fallido (validación, stock, firma) se deshace sin consumir la clave: reintentar con ella emite.
- `core/pos/notas_credito.crear(..., clave_envio=None)`: solo guarda la clave en la nota (nada fiscal cambia).
- Plantillas: `<input type="hidden" name="clave_envio" value="{{ clave_envio }}">` al inicio de `form_fields` en
  `sale/admin/create.html`, `credit_note/admin/create.html` y `expenses/create.html` (solo en el alta).

## Contrato para Codex

- Cada formulario de alta lleva el campo oculto `clave_envio` (32 hex, uno nuevo por cada carga de la página). Si se
  rehace el formulario, el campo debe seguir **dentro** del `<form>`: viaja solo con `new FormData(form)` (factura,
  nota de crédito y gasto lo usan; ningún JS lo arma a mano). No lo borre `params.delete(...)` ni se regenere en el
  navegador al reintentar: la misma clave es la que identifica el reintento.
- Tras emitir, las tres pantallas navegan al listado (`location.href = list_url` / `data-url`), así que una clave nunca
  sirve para un segundo documento. Una pantalla que se quede en el formulario para emitir otro debe recargarse o pedir
  una clave nueva (el servidor no la regenera en la respuesta).
- Respuesta de un envío repetido (HTTP 200, sin `error`): `{repetido: true, id, mensaje}` más `print_url` (si la factura
  ya está autorizada o es un ticket) y `en_proceso: true` (si el SRI aún la autoriza). Ejemplo de `mensaje`: «Esta
  factura ya quedó guardada con el número 001-002-000000123. Revisa su estado en el listado.». El `success` actual de
  `sale/admin/js/form.js` ya lo muestra (con `print_url`, en el diálogo de imprimir; sin él, en el aviso que lleva al
  listado). La nota de crédito y el gasto no tienen `success` propio: van al listado sin mostrar `mensaje` (si se quiere
  mostrarlo, es la misma clave `mensaje`). Gasto: «Este gasto ya quedó registrado. Revísalo en el listado.».
- Volver atrás en el navegador y reenviar la misma página devuelve el documento ya emitido (comportamiento buscado).

## Pruebas

- `tests/test_cc_clave_envio.py` (11): doble envío con la misma clave = un documento, un número, una salida de stock, una
  CxC y un envío al SRI (factura a crédito); nota de crédito igual; sin clave, dos envíos crean dos (compatibilidad);
  reintento tras firma fallida con la misma clave emite con el número 271 (no se consumió); carrera simulada que choca
  con la restricción sin consumir el número (factura y NC); misma clave en otra empresa emisora = otro documento;
  factura de cotización con la misma clave (el reintento recibe la factura, no «ya facturada»); gasto (repetido, sin
  clave, otra empresa); pantallas con clave nueva por carga y fuera de `toJSON` y del XML; `es_choque` no toma otros
  `IntegrityError`.
- `tests/test_zz_clave_envio_concurrencia_pg.py` (2, PostgreSQL, transacciones reales): dos hilos con conexión propia y
  la misma clave, retenidos hasta que ambos esperan su bloqueo: un documento, un repetido, un envío al SRI y el siguiente
  número consecutivo (factura y NC). Se llama `test_zz_*` porque vacía la base (restaura planes y roles al empezar).
- `tests/test_cc_recorridos.py::test_doble_envio_de_la_pantalla_no_duplica_el_comprobante`: deja de ser xfail; los dos
  POST llevan la misma clave.

## Pendiente real

- **Nota de débito** (`/comprobantes/notas-debito/nueva/<venta>/`) y **guía de remisión** con cantidad parcial
  (`/comprobantes/guias/nueva/<venta>/`): sondeo con dos POST idénticos = dos documentos con número y envío al SRI (la
  guía por el total sí rechaza la segunda: «solo quedan 0 por trasladar»). No se cerraron aquí: sus modelos están en
  `comprobantes` (otra migración, fuera de la 0041 decidida) y son formularios clásicos con «Revisar → Emitir» que
  re-renderizan la página; el mismo mecanismo encaja, pero es otro encargo.
- Liquidación de compra: sin hueco (una liquidación vigente por compra, bajo bloqueo). Retención y compra: ya rechazan
  el repetido (`recorridos.md`).

## Revisión adversarial

- **Corregido: el reintento tras agotar el cupo recibía «cupo agotado».** Si la factura o la nota de crédito era la que
  agotaba el cupo del plan en producción (o el plan vencía entretanto), su reintento con la misma clave chocaba con el
  middleware del plan (403) y hacía creer que no se emitió; con una pantalla nueva se habría emitido otra. Ahora
  `PlanMiddleware` deja pasar solo el alta con la clave de un documento ya guardado de la empresa activa
  (`clave_envio.reintento_guardado`); la vista responde con él sin crear nada. Otra clave sigue bloqueada.
- Comprobado sin cambios: la guarda va antes y alrededor de la emisión (reserva, totales, XML, firma y envío intactos); el
  repetido no envía, no consulta al SRI, no manda correo ni toca stock o cartera con la factura autorizada, en proceso o
  devuelta (prueba nueva); el `IntegrityError` se atrapa fuera del `atomic` y solo por el nombre de la restricción; la
  búsqueda y el bloqueo consultivo van por empresa (`TenantManager` y la empresa en la llave del bloqueo); `toJSON`,
  listados, XML y RIDE sin el campo; sin clave, todo igual.
- Reutilización de la clave: factura y nota de crédito van al listado tras emitir; borrador, cotización, «Usar como base»
  y la nota desde la factura cargan la página (clave nueva). Si la emisión quedó guardada pero el SRI la devolvió, la
  pantalla se queda con el error: un segundo «Emitir» recibe esa factura (`repetido`) en vez de emitir otra; es lo buscado
  (se corrige y reenvía desde el listado).
- Docstring de `test_zz_clave_envio_concurrencia_pg.py` al día: el segundo envío espera en el bloqueo consultivo y no
  llega a chocar con la restricción (el choque queda de red, probado en `test_cc_clave_envio.py`).
- Navegador (`navegador.md`): doble envío real de la factura y de la nota de crédito desde su pantalla, 130 aprobadas y 0
  fallidas; `preparar.sh --codigo` aplica a la base sembrada las migraciones que falten.
