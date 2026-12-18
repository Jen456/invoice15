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
- **Nota de débito y guía de remisión** (formulario normal, sin JSON): el campo oculto `clave_envio` va **dentro** del
  `<form>` y viaja en los dos pasos («Revisar» y «Emitir»); el servidor lo devuelve igual al repintar (revisión o error),
  así que la página no debe regenerarlo ni vaciarlo. Una carga nueva (GET) trae otro. El repetido no es un error: llega
  como redirección al listado con el aviso en `messages` (nivel `info`), igual que una emisión normal.
- **Envío sin respuesta (pérdida de conexión):** `submit_with_formdata` (`static/js/functions.js`, lo usan factura, nota
  de crédito, gasto, cobros, pagos y los demás formularios con confirmación) distingue el envío que se quedó sin
  respuesta de la aplicación (`textStatus === 'timeout'`, `status === 0` o 502/503/504) del error que sí respondió el
  servidor. En ese caso abre el aviso «Sin respuesta del servidor» y, si el `FormData` lleva una clave de 32 hex
  (`clave_envio`, o `clave` en cobros y pagos), el botón «Reintentar» vuelve a enviar **el mismo `FormData`** (misma
  clave, mismas líneas) sin recargar la página; el servidor responde con lo ya guardado (`repetido`) o lo guarda si no
  había llegado. Sin clave, el aviso solo pide revisar el listado antes de repetir. Se puede cambiar el aspecto y la
  redacción del aviso; hay que conservar: (1) que el reintento reutilice el mismo `FormData` y no arme otro ni pida
  otra clave, (2) que no se recargue ni se navegue antes de tener respuesta, (3) que el aviso diga que no se recargue la
  página y (4) que no se ofrezca «Reintentar» a un formulario sin clave. Lo protege
  `tests/test_cc_clave_envio.py::test_el_envio_sin_respuesta_reintenta_la_misma_peticion`.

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

- Ninguno en la emisión por pantalla. La nota de débito y la guía de remisión, abiertas aquí, quedaron cerradas (sección
  «Nota de débito y guía de remisión»). Liquidación de compra: sin hueco (una liquidación vigente por compra, bajo bloqueo
  de la compra; `test_liquidaciones.py::test_una_liquidacion_por_compra` envía dos veces «Emitir» y queda una).
  Retención: igual (`test_retenciones.py`, «ya tiene la retención»). Compra: ya rechaza el repetido (`recorridos.md`).

## Nota de débito y guía de remisión

Dos POST idénticos de «Emitir» creaban dos notas de débito (y dos guías por cantidad parcial), cada una con su número y su
envío al SRI. Mismo mecanismo, sin otro nuevo:

- `NotaDebito.clave_envio` y `GuiaRemision.clave_envio` (CharField 40, nula, `editable=False`) con
  `UniqueConstraint(company, clave_envio)` parcial (`nota_debito_clave_envio_unica`, `guia_clave_envio_unica`).
  Migración `comprobantes 0024_cc_clave_envio` (sobre 0023): solo AddField nulo y AddConstraint; el código publicado
  inserta sin la columna. Declarada en `test_convivencia_versiones.py` (23) y en `test_migracion_vuelta_fase.py` (72;
  cae con la vuelta a comprobantes 0013, no depende de `pos`, así que `sin_diseno` no cambia).
- `snd.crear(..., clave_envio=None)` y `sg.crear(..., clave_envio=None)`: solo la guardan.
- Vistas (`core/comprobantes/views.py`, `ClaveEnvioMixin`): el contexto lleva la clave que vino en el POST (sobrevive a
  «Revisar» y al repintado tras un error) o una nueva (`uuid4().hex`) en cada carga. Con `action=emitir` y clave: si la
  empresa activa ya tiene el documento, no se valida ni se crea nada ni se vuelve a llamar a
  `generate_electronic_invoice()`: aviso (`messages.info`) «Esta nota de débito ya quedó guardada con el número
  001-002-000000012. Revisa su estado en el listado.» (o «Esta guía de remisión…») y redirección al listado, como tras una
  emisión normal. Dentro de la transacción, `esperar_turno` va antes del bloqueo de la factura y de la secuencia;
  `Repetido` y el `IntegrityError` de su restricción (`es_choque`) se atienden fuera del `atomic` y antes del error
  genérico; cualquier otro `IntegrityError` repinta el formulario como antes. Sin clave, todo igual.
- Plan: `ALTAS_CON_CLAVE` es ahora una tabla (prefijo de ruta, modelo, acción): factura y nota de crédito con `add`;
  `/comprobantes/notas-debito/nueva/` y `/comprobantes/guias/nueva/` (llevan el id de la factura) con `emitir`.
  `reintento_guardado` deja pasar solo el reintento con la clave de un documento ya guardado de la empresa activa.
- Plantillas: una línea `<input type="hidden" name="clave_envio" value="{{ clave_envio }}">` tras el `{% csrf_token %}`
  de `comprobantes/notadebito/create.html` y `comprobantes/guia/create.html`.

Contrato para Codex: el campo oculto `clave_envio` va **dentro** del `<form>` de las dos pantallas y viaja en los dos
pasos («Revisar» y «Emitir»); el servidor lo devuelve igual al repintar (revisión o error), así que la página no debe
regenerarlo ni vaciarlo. Una carga nueva (GET) trae otro. El repetido no es un error: llega como redirección al listado
con el aviso en `messages` (nivel `info`), igual que una emisión normal.

Pruebas (`tests/test_cc_clave_envio.py`, cada una para nota de débito y guía parcial salvo la de otra empresa): doble
envío = un documento, un número, un envío al SRI, aviso en el listado; sin clave (o vacía) siguen saliendo dos; la clave
sobrevive a «Revisar», una carga nueva trae otra y no sale en el XML ni en el listado; firma fallida tras reservar el
número: el reintento con la misma clave emite con ese número; carrera simulada contra la restricción (sin consumir
número); la misma clave en otra empresa es otro envío; reintento del documento que agotó el cupo = aviso del repetido
(otra clave sigue en 403 del plan). Carrera real en PostgreSQL: la nota de débito es un caso más de
`test_zz_clave_envio_concurrencia_pg.py` (la guía usa el mismo bloqueo y la misma vista base).

Resultados (commit 25edca8): `test_cc_clave_envio.py` 28 en SQLite; ese archivo y la carrera, 31 en PostgreSQL; nota de
débito, guía, recorridos, comprobantes y lo que las toca, 191 en SQLite, y `test_suscripciones.py` (cupo, vencido,
gratuito, bloqueo) 15; convivencia de versiones y vuelta de la fase, 15. Navegador: 130 aprobadas, 0 fallidas, 0 errores
de consola, 0 respuestas 500 (sin cambios en `resultado.json`); la vista previa quedó detenida.

## Pérdida de conexión (envío sin respuesta)

Encargo del 17/12/2026: cerrar la duplicación de facturas y notas de crédito también ante reintentos por pérdida de
conexión. El servidor ya lo resolvía (la misma clave nunca crea otro documento); faltaba que la pantalla llevara al
usuario a reintentar con la misma clave en vez de recargar y volver a digitar (una carga nueva trae otra clave).

- Antes: un envío sin respuesta mostraba dos segundos un aviso «Error» con el texto « error» y nada más. No se sabía
  si la factura había quedado guardada; lo natural era recargar y emitir otra vez.
- Ahora (`static/js/functions.js`, `envio_sin_respuesta` y `aviso_envio_sin_respuesta`, enganchados en
  `submit_with_formdata`): aviso «Sin respuesta del servidor» que no se cierra solo, con «Reintentar» (mismo `FormData`,
  misma clave) y «Cerrar». Si el usuario lo cierra, el formulario sigue en pantalla con su clave: volver a pulsar
  «Emitir» también es un reintento con la misma clave. No cambia ninguna pantalla ni ningún otro mensaje de error.
- Cambio mínimo y sin rediseño: un archivo JavaScript compartido; no hay código Python, migraciones ni plantillas.
- Comprobado en navegador con las pantallas reales (`fpa-cierre-sin-conexion.mjs`, 26 comprobaciones, 0 fallos, 0
  errores de consola, 0 respuestas 500; `sin-conexion.json` y capturas S1 a S4 en
  `capturas/cierre-comercial-20261217/`), cortando la red en la petición de alta:
  - Factura (desde una cotización, a crédito): primer envío cortado antes de llegar al servidor (0 facturas, aviso, la
    página y la clave se conservan); «Reintentar» con el servidor guardando y la respuesta perdida (504 de un servidor
    intermedio): 1 factura; «Reintentar» ya con conexión: `repetido: true` con el mismo id y número. Tres envíos, una
    clave, **una factura**.
  - Nota de crédito: la respuesta se corta después de que el servidor guardó (conexión reiniciada): 1 nota; se cierra
    el aviso y se pulsa otra vez el botón de la pantalla: `repetido: true`, va al listado. Dos envíos, una clave,
    **una nota de crédito**; la factura queda sin cantidades por acreditar.
- Límite que queda, dicho tal cual: si el usuario ignora el aviso, recarga la página y vuelve a llenar el formulario, ese
  es un envío nuevo con otra clave y el servidor lo trata como otro documento. Guardar la clave entre recargas se
  descartó: haría pasar por «repetida» una venta distinta al mismo cliente. El aviso pide expresamente no recargar.

Las tres causas del encargo y dónde queda probada cada una:

| Causa | Qué lo impide | Prueba |
|---|---|---|
| Doble clic | Clave del envío: el segundo POST recibe el documento del primero | `test_cc_clave_envio.py` (factura, nota de crédito, gasto, nota de débito, guía); navegador, pasos e y f |
| Concurrencia (dos envíos a la vez) | Bloqueo consultivo por (tabla, empresa, clave) y restricción única parcial | `test_zz_clave_envio_concurrencia_pg.py` (PostgreSQL, transacciones reales: factura, nota de crédito, nota de débito); choque simulado en `test_cc_clave_envio.py` |
| Reintento por pérdida de conexión | La pantalla reintenta con la misma clave; un intento fallido no la consume | `test_cc_clave_envio.py` (reintento tras fallo, reintento con cupo agotado, repetido sin SRI ni correo, prueba del JavaScript); navegador `fpa-cierre-sin-conexion.mjs` |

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

## Incidente en pruebas del 17/12/2026: dos envíos al SRI real y cierre de red

- Qué pasó: la primera versión de `test_choque_de_nota_de_debito_y_guia_con_la_restriccion` llamaba a
  `monkeypatch.undo()` para quitar su simulación del choque. Esa llamada deshace todo lo que `monkeypatch` hizo en la
  prueba, también el SRI simulado del fixture `sri` (`emision._cliente`) y las esperas a cero. La emisión siguiente de cada
  caso (una nota de débito y una guía de remisión) usó el cliente real hacia la recepción del SRI de producción
  (ambiente 2), a las 21:15:47 del 17/12 (hora de Ecuador), en la primera corrida de la prueba.
- Qué salió: dos comprobantes de la empresa ficticia de las pruebas («EMISORA S.A.», RUC inventado `09000000NN001`,
  comprador y productos ficticios), firmados con el certificado de pruebas que genera la propia suite (no lo emite ninguna
  entidad acreditada). Ningún dato, firma ni clave de una empresa real.
- Qué respondió el SRI: la corrida fallida dejó un registro de error de comprobante dos segundos después del alta, que la
  emisión solo escribe cuando el SRI devuelve o no autoriza el comprobante; la misma prueba, ya corregida y con el SRI
  simulado, no lo escribe. Es decir: los dos envíos llegaron y el SRI los devolvió en la recepción. El texto exacto de la
  devolución no se conservó (base en memoria). Un comprobante devuelto no queda registrado en el SRI ni tiene efecto
  tributario.
- Corrección inmediata: la prueba ya no llama a `undo()` (se subió así; ninguna corrida posterior repitió el envío).
- Cierre para que no vuelva a pasar: `tests/conftest.py` cierra en `socket` toda conexión y toda resolución de nombres
  que no sea local, sin depender de `monkeypatch` ni de ningún fixture. El intento falla la prueba a la vista
  (`pytest.fail`, que los `except Exception` de la emisión no tapan) y además se revisa al terminar cada prueba, por si
  ocurrió en otro hilo. `tests/test_sin_red_externa.py` lo comprueba, incluido el caso del incidente (`undo()` y envío).
- Regla para las pruebas: no usar `monkeypatch.undo()` en pruebas que emiten; para quitar una sola simulación, un
  `with monkeypatch.context() as m:` propio.
