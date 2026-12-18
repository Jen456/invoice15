# Contratos nuevos para Codex · cierre comercial

Rama `fase/cierre-comercial`, commit `18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`. Sin publicar: producción sigue en `73c2523`.

Este documento reúne, sin cambiarlas, las secciones «Contratos nuevos para Codex» de las bitácoras de `entregas/facturaporaqui/cierre-comercial/`. Solo recoge lo que una pantalla necesita para conectarse al backend nuevo: rutas, parámetros, campos de respuesta, campos ocultos y mensajes. Todo lo demás (diseño, textos, navegación, móvil) queda a criterio de Codex. Si una pantalla no usa un contrato, el backend se comporta como antes.

## Índice

1. [Clientes, proveedores, cotizaciones y facturación](#1) · bitácora `cierre-comercial/ventas.md`
2. [Clave del envío: un solo documento aunque el formulario se envíe dos veces](#2) · bitácora `cierre-comercial/clave-envio.md`
3. [Comprobantes electrónicos, notas, retenciones, liquidaciones y guías](#3) · bitácora `cierre-comercial/comprobantes.md`
4. [Compras, gastos e importación](#4) · bitácora `cierre-comercial/compras.md`
5. [Inventario, cuentas por cobrar y cuentas por pagar](#5) · bitácora `cierre-comercial/inventario-cartera.md`
6. [Tributario y suscripciones](#6) · bitácora `cierre-comercial/tributario-suscripciones.md`
7. [Inicio y reportes](#7) · bitácora `cierre-comercial/inicio-reportes.md`
8. [Empresa, configuración, usuarios y permisos](#8) · bitácora `cierre-comercial/empresa-usuarios.md`
9. [Contabilidad](#9) · bitácora `cierre-comercial/contabilidad.md`
10. [Paginación opcional de los listados grandes](#10) · bitácora `cierre-comercial/optimizacion.md`
11. [Observaciones del recorrido en navegador](#11) · bitácora `cierre-comercial/navegador.md`

<a id="1"></a>
## 1. Clientes, proveedores, cotizaciones y facturación

Fuente: `cierre-comercial/ventas.md`.

Todos son POST con el `action` indicado sobre rutas que ya existen, con CSRF; la respuesta es JSON. Nada cambia para las
pantallas que no lean las claves nuevas.

1. **Cliente repetido en la factura** — `/pos/sale/admin/add/` (permiso de la pantalla; alta: además `add_client`).
   - `action=validate_client`, `pattern=dni`, `parameter=<identificación>` → `{"valid": true}` o
     `{"valid": false, "message": "...", "codigo": "cliente_repetido", "existente": {<cliente como search_client>}}`.
   - `action=create_client` (campos del diálogo actual) → el cliente como `search_client`, o
     `{"error": {"dni": ["..."]}, "codigo": "cliente_repetido", "existente": {...}}`; otros errores `{"error": {campo: [..]}}`;
     sin `add_client`, `{"error": "Tu perfil no puede crear clientes."}` (HTTP 200, como el resto de esta pantalla).
   - Pantalla: con `codigo == "cliente_repetido"`, botón «Usar el existente» que selecciona `existente` como cliente.
2. **Nuevo cliente desde la cotización** — `/proformas/add/` y `/proformas/update/<pk>/` (permiso de la pantalla:
   `add_proforma` / `change_proforma`; alta: además `add_client`). Hoy no hay botón: lo añade Codex con el diálogo de la
   factura (`core/pos/templates/sale/admin/_cliente_rapido.html` + `core/pos/static/sale/admin/js/cliente_rapido.js`).
   - Enviar también `empresa` (la empresa en que se abrió el editor, como el resto de acciones de la pantalla).
   - `action=validate_client` → igual que en la factura.
   - `action=create_client` → 200 cliente como `search_client`; 400 `{"error": "Revisa los datos del cliente.",
     "campos": {campo: [..]}}`; 409 `{"error": "...", "campos": {...}, "codigo": "cliente_repetido", "existente": {...}}`;
     409 `{"error": "...", "codigo": "sin_empresa"}` (falta `empresa`); 409 `{"error": "...", "codigo": "empresa_cambiada"}`
     (otra pestaña cambió de empresa; en `validate_client` además `valid: false` y `message`); 403 `{"error": "Tu perfil
     no puede crear clientes."}` sin `add_client`.
3. **Cliente repetido en la pantalla de clientes** — `/pos/client/add/`, `/pos/client/update/<pk>/`.
   - `action=validate_data`, `pattern=dni` → además `{"codigo": "cliente_repetido", "existente": {"id", "text", "url"}}`.
   - `action=add` / `edit` con identificación repetida → `{"error": {"dni": ["..."]}, "codigo": ..., "existente": ...}`.
     Si además fallan los datos del usuario (nombre, correo), la pantalla responde primero esos errores, sin `codigo`
     (comportamiento de siempre): el aviso llega por `validate_data` al salir del campo.
   - Pantalla: enlace «Abrir el existente» a `existente.url`.
4. **Proveedor repetido** — `/pos/provider/add/`, `/pos/provider/update/<pk>/` (`validate_data`, `pattern=ruc`, y `add` /
   `edit`) y el alta desde la compra (`create_provider`): además `{"codigo": "proveedor_repetido", "existente":
   {<proveedor como su buscador>}}` cuando el error está en la identificación (en la carrera de dos pestañas, `error` es
   un texto y no un diccionario). En la compra, «Usar el existente» lo selecciona como proveedor.

<a id="2"></a>
## 2. Clave del envío: un solo documento aunque el formulario se envíe dos veces

Fuente: `cierre-comercial/clave-envio.md`.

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

<a id="3"></a>
## 3. Comprobantes electrónicos, notas, retenciones, liquidaciones y guías

Fuente: `cierre-comercial/comprobantes.md`.

1. Listados de retenciones, liquidaciones, notas de débito y guías — `GET /comprobantes/{retenciones|liquidaciones|notas-debito|guias}/`
   - Parámetros opcionales: `q` (texto en número, identificación, razón social y documento sustento: `num_doc_sustento` en
     retenciones y guías, `num_doc_modificado` en notas de débito; el sustento se encuentra con o sin guiones), `estado` (un código de `INVOICE_STATUS`, o `con_error`
     = devuelto/no autorizado/secuencial ya registrado, o `anulado_sri`), `desde` y `hasta` (AAAA-MM-DD, sobre la fecha
     de registro). Lo inválido se ignora sin error. Siguen los 200 más recientes que cumplen los filtros.
   - Contexto nuevo: `filtros` (`q`, `estado`, `desde`, `hasta` ya validados, fechas como `date`) y `estados_filtro`
     (diccionario código → etiqueta para el selector). Cada fila trae `causa_error` (texto; vacío si no hay error).
   - Permiso: el de ver de cada listado (sin cambios). Falta solo el formulario de filtros (Codex).
2. Reenviar por correo — `POST` al mismo listado con `action=send_email`, `id=<pk>` y CSRF.
   - Permiso: el de emitir del tipo (`add_retencion`, `add_liquidacioncompra`, `add_notadebito`, `add_guiaremision`);
     sin él: mensaje «Tu perfil no puede realizar esta acción.». Un id de otra empresa: 404.
   - Respuesta: redirección al listado con mensaje de éxito («… reenviada por correo.»; si el destinatario no recibe
     correos, el aviso de entregar el RIDE impreso) o de error (no autorizado, anulado en el SRI, falla de envío).
   - Enganche mínimo ya puesto: botón «Reenviar por correo» en las filas autorizadas y no anuladas; el estilo es de Codex.
3. Listado de notas de crédito — `POST /pos/credit/note/admin/` `action=search`: cada fila trae además `causa_error`.

<a id="4"></a>
## 4. Compras, gastos e importación

Fuente: `cierre-comercial/compras.md`.

Ninguno por ahora.

<a id="5"></a>
## 5. Inventario, cuentas por cobrar y cuentas por pagar

Fuente: `cierre-comercial/inventario-cartera.md`.

- `POST /pos/ctas/collect/` `action=vencimientos` (permiso `view_ctas_collect`) y `POST /pos/debts/pay/`
  `action=vencimientos` (permiso `view_debts_pay`). Sin parámetros. Respuesta 200:
  `{"fecha_corte": "AAAA-MM-DD", "tramos": [{"id": "por_vencer"|"1_30"|"31_60"|"61_90"|"mas_90", "nombre": "…",
  "cuentas": 3, "saldo": "123.45"}], "total": {"cuentas": 5, "saldo": "200.00"}}`. Solo cuentas con saldo > 0 de la
  empresa activa; «por vencer» incluye las que vencen hoy; un saldo a favor (CxP negativo) no cuenta. Errores: sin
  permiso 403 (JSON `error`) o redirección; otros, `{"error": "…"}`.
- `action=search` de esos dos listados: cada fila trae además `dias_vencido` (entero, 0 si no vence aún o no tiene saldo).
- `POST /pos/debts/pay/add/` `action=add`: acepta `clave` (8-40 letras, números, «-» o «_»). La plantilla ya la envía
  (`clave_envio` en el contexto). Respuesta igual que antes (`{}`); con clave repetida también `{}` sin duplicar.
  Clave inválida o de otra cuenta: `{"error": "…"}`.
- `POST /pos/product/stock/adjustment/` `action=search_product`: cada fila trae solo `id, name, code, stock, full_name,
  value` (lo que usa `stock_adjustment.js`).

<a id="6"></a>
## 6. Tributario y suscripciones

Fuente: `cierre-comercial/tributario-suscripciones.md`.

- `GET /tributario/api/revision/?mes=AAAA-MM` (permiso `view_revision`, sin cambios): `por_categoria.conciliacion`
  `{nombre, revisar, informativo}` y observaciones con `categoria: "conciliacion"`, `codigo` ∈ `recibido_sin_compra |
  recibido_sin_vincular | emitido_sin_venta | emitido_sin_vincular | retencion_sin_registrar | retencion_sin_vincular |
  importe_distinto` (los `*_sin_vincular` son siempre `informativo`),
  `documento: {tipo: "importado", id, numero, url: "/importacion/documentos/<id>/"}`, `fecha`, `importe`. La pantalla ya
  itera las categorías (ancla `#fp-rev-conciliacion`). Igual en `/tributario/api/empresas/` (`por_categoria`).
- `GET /tributario/api/formularios/?formulario=104|103&mes=` añade `provisional` (bool) y `motivos_provisional`
  `[{codigo: sin_autorizar|compras_incompletas|compras_sin_tarifa|importados_fuera, texto}]`. Sugerido: un aviso
  destacado sobre la hoja cuando `provisional`.
- `GET /tributario/api/ats/?mes=` añade `provisional` (bool; el motivo ya está en `advertencias`, `compras_excluidas`).
- `POST /suscripcion/pago/<uuid>/` (sin cambios de forma): mensaje `info` «Ya registramos tu solicitud…» si no cambió nada
  y `error` «…ya fue emitida…» si `pago.invoice_number`. Sugerido en `suscripciones/pago.html`: con `pago.invoice_number`
  no mostrar el formulario ni «envíalos de nuevo».

<a id="7"></a>
## 7. Inicio y reportes

Fuente: `cierre-comercial/inicio-reportes.md`.

Todas las acciones POST llevan CSRF, como las existentes. Importes como texto con 2 decimales.

1. `POST /dashboard/` `action=resumen` — permiso: rol de la empresa activa (403 `{"error": "Sin permiso"}` para
   clientes o sin rol). Respuesta:
   ```
   {"fecha": "AAAA-MM-DD", "provisional": bool,
    "indicadores": {
      "ventas_mes": {"desde", "hasta", "total": "0.00", "facturas": n, "notas_credito": "0.00",
                     "provisional": bool, "motivos": [{"codigo", "texto", "cantidad"}]},      // view_sale
      "por_cobrar": {"saldo", "cantidad", "vencido", "vencidas", "url"},                     // view_ctas_collect
      "por_pagar":  {"saldo", "cantidad", "vencido", "vencidas", "url"}},                    // view_debts_pay
    "pendientes": [
      {"codigo": "comprobantes_sin_autorizar", "texto", "cantidad", "url",                  // view_sale
       "por_estado": [{"id", "name", "cantidad"}],
       "detalle": [{"id", "numero", "cliente", "fecha", "total", "estado": {"id", "name"}}]},   // máx. 5
      {"codigo": "documentos_por_revisar", "texto", "cantidad", "url"}],                     // view_documentoimportado
    "alertas": [
      {"codigo": "productos_sin_existencias", "nivel": "aviso", "texto", "cantidad", "url"},  // view_product
      {"codigo": "firma_por_vencer", "nivel": "aviso", "texto", "vence", "dias"},           // add_sale o change_company
      {"codigo": "firma_no_utilizable", "nivel": "error", "texto", "vence": null, "dias": null}]}
   ```
   `firma_no_utilizable` lleva `vence` y `dias` (negativos) cuando la firma venció mientras su fecha seguía en caché.
   `por_cobrar` y `por_pagar` suman todas las cuentas abiertas, como la pantalla a la que enlazan (incluidas las de
   ventas de pruebas o sin autorizar); no son el reporte de CxC con alcance «declarables».
   Un bloque sin permiso no aparece; pendientes y alertas sin casos se omiten. Error interno: `{"error": "..."}`.
2. `POST /dashboard/` `action=get_graph_purchase_vs_sale` — nuevo parámetro opcional `anio` (AAAA, 2000–2100; por
   defecto el actual). Misma respuesta `[{"name": "Ventas", "data": [12]}, {"name": "Compras", "data": [12]}]`;
   400 `{"error": "Año no válido"}`. Cambio de criterio de «Ventas» (ver Hecho): conviene rotularlo «Ventas autorizadas».
3. `POST /reports/sale/`, `/reports/ctas/collect/`, `/reports/results/` `action=avisos` con los mismos filtros que
   `search_report` (`start_date`, `end_date`, `alcance`); `POST /reports/purchase/` `action=avisos` con `start_date`,
   `end_date`, `fecha` (registro|emision). Permiso: el del reporte. Respuesta
   `{"provisional": bool, "motivos": [{"codigo", "texto", "cantidad"}]}`; códigos `alcance`, `pendientes_sri`,
   `fecha_incompleta`, `compras_incompletas`. Alcance inválido: `{"error": "Elige qué comprobantes mostrar."}`.
   `pendientes_sri` y `fecha_incompleta` cuentan las facturas por su fecha efectiva de emisión (la del reporte).
4. `GET /reports/sale/?exportar=csv&start_date=AAAA-MM-DD&end_date=AAAA-MM-DD&alcance=declarables` — descarga
   `ventas_<alcance>.csv` (columnas: Número, Fecha de emisión, Origen de la fecha, Cliente, Identificación, Subtotal 0%,
   Subtotal con IVA, Descuento, IVA, Total, Estado SRI, Ambiente, Clave de acceso). Sin permiso del reporte: redirección
   como la página; alcance o fecha no válidos: 400 JSON. Un enlace basta (no hace falta JS).
5. `POST /reports/earnings/` `search_report`: cada fila es ahora `{"id", "name", "code", "full_name",
   "category": {"id", "name"}, "price", "pvp", "benefit"}` (el JS actual solo usa esos campos).

<a id="8"></a>
## 8. Empresa, configuración, usuarios y permisos

Fuente: `cierre-comercial/empresa-usuarios.md`.

- `POST /user/` `action=search` (sin cambios en lo existente): cada fila trae además `gestionable` (bool). Con `false`
  (un Propietario visto por quien no es Propietario) ocultar Editar, Eliminar, Restablecer y Cambiar contraseña: el
  servidor las rechaza igual.
- Errores nuevos (texto exacto en `core/tenancy/users.py`):
  - `POST /user/` `action=reset_password|update_password` sobre un Propietario sin serlo: HTTP 403
    `{"error": "Solo un Propietario puede cambiar la clave, el rol o el estado de otro Propietario."}`.
  - `/user/update/<id>/` (GET y POST) y `GET /user/delete/<id>/` sobre un Propietario sin serlo: 404. El
    `POST /user/delete/<id>/` responde, como siempre, HTTP 200 con `{"error": ...}` en JSON y la membresía queda.
  - `POST /user/update/<id>/` `action=edit` o `POST /user/delete/<id>/` que dejaría la empresa sin Propietario activo:
    `{"error": ...}` con `MENSAJE_SIN_PROPIETARIO` («La empresa debe conservar al menos un Propietario activo…»);
    en la edición llega dentro de los errores del formulario (`__all__`).
- Permiso: el de siempre (`view_user`, `change_user`, `delete_user` del rol en la empresa activa).

<a id="9"></a>
## 9. Contabilidad

Fuente: `cierre-comercial/contabilidad.md`.

No hay rutas nuevas. Cambian dos respuestas existentes y se documenta una pantalla pendiente:

- `GET /contabilidad/api/capacidades/` → `funciones.historico`: con `view_apertura` sin `view_documentoimportado`,
  `estado: "sin_permiso"`, `acciones: {ver: false, destinar: false}`; la página `/contabilidad/apertura/historico/` no
  abre. Con los roles de hoy (Propietario, Administrador, Contador, Consulta) no cambia nada visible.
- `GET /contabilidad/api/apertura/` y `GET /contabilidad/api/apertura/<id>/` → `capacidades.sustituir|ajustar|reversar`
  en `false` mientras exista una sustituta en preparación. Siguen diciendo solo rol, estado, licencia y sustituta en
  curso: lo que impiden los datos (aplicaciones de la cartera, ajustes, periodos o ejercicio cerrados, sin asiento) está
  en `impacto.puede_*` y `impacto.motivos[]`, así que cada botón mira las dos (entrada 20).
- Pantalla pendiente «Corregir la apertura confirmada» (Parte E): rutas, permisos, envíos y errores en la entrada 20 de
  `entregas/facturaporaqui/INTERFAZ-PENDIENTE-CONTABLE.md`.

<a id="10"></a>
## 10. Paginación opcional de los listados grandes

Fuente: `cierre-comercial/optimizacion.md`.

Listado de ventas (`POST /pos/sale/admin/`, `action=search`), reporte de ventas (`POST /reports/sale/`,
`action=search_report`), listado de CxC (`POST /pos/ctas/collect/`, `action=search`) y reporte de CxC
(`POST /reports/ctas/collect/`, `action=search_report`):

- Sin `pagina`: la respuesta de siempre (lista completa). Nada cambia para las pantallas actuales.
- Con `pagina` (desde 1) y `por_pagina` (1 a 500, por defecto 100), mismos filtros: `{"filas": [...], "paginacion":
  {"pagina", "por_pagina", "total", "paginas"}}` (el formato de `core/contabilidad/paginacion.py`). Las filas son las del
  listado completo en el mismo orden; el listado de ventas y el reporte con alcance «todos», que no fijan orden, se
  paginan por `id` (sin orden, las páginas de PostgreSQL podían repetir u omitir filas). Una página tras la última llega
  vacía; un valor no válido → `{"error": "…"}`.
- Búsqueda y orden de la tabla siguen en el navegador: con páginas en servidor, buscar u ordenar sobre todo exige
  pedirlo al servidor (no incluido) o limitar la búsqueda a la página. Lo decide la pantalla.

<a id="11"></a>
## 11. Observaciones del recorrido en navegador

Fuente: `cierre-comercial/navegador.md`.

- `POST /pos/sale/admin/` `action=search` (con o sin `pagina`): cada fila trae `causa_error` (texto del último error
  del SRI de las devueltas, no autorizadas o con secuencial ya registrado; vacío en las demás), igual que el listado de
  notas de crédito.


- «Facturas emitidas»: pintar `causa_error` bajo el estado «Devuelta por el SRI» (hoy la tabla no lo muestra).
- El Vendedor que abre una opción ajena vuelve a «Edición del perfil» con «No se pudo completar»: valorar llevarlo al
  inicio o explicar a qué rol pedir el permiso.
