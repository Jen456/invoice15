# Cierre comercial — paquete «comprobantes» (rama cc/comprobantes)

Bitácora del backend de Comprobantes electrónicos, notas de crédito y débito, retenciones y liquidaciones, y guías de
remisión. La interfaz (formularios, filtros visibles, navegación) la lleva Codex con los contratos de abajo.

## Lectura previa (decisión por criterio)

Clave: (a) ya existe y funciona, no se toca; (b) brecha de backend, se hace ahora; (c) solo interfaz, para Codex;
(d) pendiente real (decisión externa, validación fiscal o contable, o módulo inexistente).

### Comprobantes electrónicos — «Unificar búsquedas, estados, descargas, reenvíos y manejo de errores»
- (a) Estados: un solo catálogo `INVOICE_STATUS` y una sola máquina de emisión para todos los tipos
  (`core/pos/emision.py:29-40`, `_ejecutar` 296). Reintento de envío seguro con la misma clave y sin duplicar
  (`_ejecutar` + `_no_se_reenvia*` 323-423; 43/70 = ya recibido).
- (a) Descargas: XML y RIDE autorizados con el mismo enlace en todos los listados (`ComprobanteElectronico.get_xml_authorized`,
  `core/comprobantes/models.py:185-189`).
- (a) Historial de errores común: `VoucherErrors` por número y secuencia (`core/pos/utilities/sri.py:48`).
- (b) Reenvío por correo: facturas y notas de crédito lo tienen (`core/pos/views/sale/views.py:88`,
  `core/pos/views/credit_note/views.py:48`); retenciones, liquidaciones, notas de débito y guías NO
  (`core/comprobantes/views.py:66-88` solo «generate_invoice» y «delete»).
- (b) Causa del error: los listados de los comprobantes adicionales solo muestran «Devuelta» / «No autorizada»; la causa
  queda en «Errores de comprobantes» y el usuario debe buscarla allí (`core/comprobantes/views.py:56-64`).
- (b) Búsqueda: los listados adicionales traen los 200 últimos sin filtro alguno (`core/comprobantes/views.py:59`);
  ventas y notas de crédito filtran por fechas y punto. Se añaden filtros en el servidor; el formulario visible es de Codex.
- (d) «Corregir y reenviar» de una FACTURA devuelta (reabrir la venta con sus cobros y respaldos, corregir el secuencial):
  no existe edición de una venta devuelta; exige tocar creación de ventas, cobros, asientos y secuenciales (protegido).

### Notas de crédito y débito — «Diferenciar ajustes económicos, devoluciones físicas y movimientos de dinero»
- (a) Movimiento de dinero: la NC autorizada abona la CxC de su factura hasta su saldo y el excedente queda como saldo a
  favor (`CreditNote.cxc_ajuste`, `excedente_cxc`, `core/pos/models.py:1938`; `core/pos/cxc.py:7`). La ND crea su propia
  CxC (`core/pos/cxc.py:7`). Un solo registro por hecho.
- (a) Devolución física: la NC reingresa al stock solo lo inventariado (`core/pos/notas_credito.py:96-100`) y el kárdex la
  valora al costo de salida (`core/contabilidad/kardex.py:10`).
- (d) Ajuste económico SIN devolución física (rebaja o descuento posterior que no reingresa mercadería): hoy toda NC por
  cantidad reingresa lo inventariado. Separarlo exige decidir el tratamiento del costo de ventas en el kárdex (motor
  contable) y, si es por valor y no por cantidad, cambiar el cálculo de la NC (protegido).
- (d) Devolución de dinero del saldo a favor (egreso de caja o banco): no hay pieza que la registre; depende de Cartera /
  Bancos y de su asiento.
- (b) Rendimiento: el listado de notas de crédito (`credit_note/views.py:34-40`) hace varias consultas por fila
  (`CreditNote.toJSON` → `sale.toJSON`, `company`, `abono_cxc`).

### Retenciones y liquidaciones — «Precargar información desde documentos relacionados y evitar digitación repetida»
- (a) Retención desde la compra con su sustento cargado (`compras.datos_sustento_retencion`, `views.py:140-155`) o desde
  la liquidación autorizada con 311 y 100 % IVA sugeridos; vínculo `Retencion.purchase`. Una vigente por compra
  (`retenciones.py:198-204`).
- (a) Liquidación con las líneas de la compra (`liquidaciones.py:53`, `views.py:229`), una vigente por compra.
- (a) Retención recibida desde la factura y por importación de XML (`vistas_recibidas.py`).
- (b) Códigos de retención: en una compra sin liquidación las líneas empiezan vacías (`views.py:150`) aunque el mismo
  proveedor ya tenga retenciones autorizadas: se sugieren los códigos de su última retención autorizada (solo valor
  inicial; el cálculo, la vigencia y la huella no cambian).

### Guías de remisión — «Reutilizar datos de facturas y controlar cantidades pendientes de traslado»
- (a) Líneas, destinatario y dirección desde la factura; pendiente = vendido − guías vigentes; no se excede lo facturado;
  bloqueo de la venta al crear y al reenviar (`guias.py:45-60`, `126-147`; `emision.py:403`).
- (b) Transportista y placa: se escriben en cada guía (`views.py:356`). Se precargan los de la última guía de la empresa
  (solo valor inicial; las validaciones no cambian).

## Hecho

### Comprobantes electrónicos
- Reenvío por correo de retenciones, liquidaciones, notas de débito y guías autorizadas desde su listado (acción
  `send_email`), igual que facturas y notas de crédito. `emision.reenviar_correo`: no toca el SRI ni el comprobante; solo
  pasa a «enviada por correo» si el correo sale; rechaza lo no autorizado y lo anulado en el SRI. El destinatario sale de
  `emision._destinatario`, el mismo que usa el correo automático tras autorizar (antes inline en `_despues_de_autorizar`).
- Causa del error en los listados: los devueltos, no autorizados o con secuencial ya registrado muestran el texto del
  último error del SRI (`emision.ultimos_errores`, una consulta para todo el listado), en los cuatro listados adicionales
  (`<small class="fp-causa-error">`) y en el JSON del listado de notas de crédito (`causa_error`).
- Filtros en el servidor de los listados adicionales (texto, estado, fechas), sin cambiar el tope de 200 filas, y sin
  leer el XML firmado (`defer('xml_signed')`).

### Notas de crédito y débito
- Listado de notas de crédito sin consultas por fila (ver Mediciones) y con `causa_error`.

### Retenciones y liquidaciones
- La retención sobre una compra (sin liquidación autorizada) sugiere los códigos de la última retención autorizada y no
  anulada al mismo proveedor, en su fila vigente hoy; sin IVA en el sustento no sugiere la de IVA
  (`retenciones.codigos_de_la_ultima`). Aviso «Códigos sugeridos de la retención …» en el formulario. Solo valores
  iniciales: el cálculo, la vigencia y la huella no cambian.

### Guías de remisión
- La guía nueva trae el transportista (tipo, identificación, razón social) y la placa de la última guía autorizada y no
  anulada en el SRI de la empresa (`guias.transportista_anterior`); se pueden cambiar y se validan igual.

## Contratos nuevos para Codex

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

## Mediciones

- Listado de notas de crédito (`action=search`, SQLite, datos ficticios, `tests/test_cc_comprobantes.py::TestListadoNotasCredito`):
  antes 20 consultas con 1 nota y 46 con 3 (13 por nota: factura, empresas, cliente, usuario, numeración, vendedor y
  grupos de cada usuario); después 9 consultas con 1 y con 3 (`select_related` + `prefetch_related` de los grupos).
- Listados adicionales: la causa del error no agrega consultas por fila (misma cifra con 1 y 3 guías devueltas,
  `TestFiltros::test_la_causa_no_agrega_consultas_por_fila`); además no se lee el XML firmado de las 200 filas.

## Pendiente real

- Facturas devueltas: «Corregir y reenviar» con reapertura de la venta (cliente, líneas, cobros, respaldos) y corrección
  del secuencial. No existe edición de una venta devuelta; exige tocar creación de ventas, cobros, asientos y
  secuenciales (protegido). Tipo: validación fiscal-contable. El reintento de envío sin duplicar y la causa del error ya
  existen; `emision.ultimos_errores(lista)` sirve también para el listado de Ventas (fuera de esta zona).
- Comprobantes adicionales devueltos (retención, liquidación, nota de débito, guía): «corregir» = eliminarlo y emitir
  otro; editar el devuelto conservando número y clave no está implementado y depende de la norma de secuenciales
  (protegido). Tipo: validación fiscal-contable.
- NC como ajuste económico sin reingreso a inventario (rebaja o descuento posterior): hoy toda NC por cantidad reingresa
  lo inventariado. Separarlo exige decidir el costo de ventas en el kárdex (motor contable) y, si es por valor, cambiar el
  cálculo de la NC. Tipo: validación fiscal-contable.
- Devolución de dinero del saldo a favor que deja una NC (`excedente_cxc`): no hay pieza que registre el egreso de caja
  o banco ni su asiento. Tipo: decisión externa (Cartera/Bancos).
- Formulario visible de filtros en los cuatro listados adicionales: contrato 1. Tipo: interfaz (Codex).

## Pruebas

- Nuevas: `tests/test_cc_comprobantes.py` (reenvío por correo sin tocar el SRI; la devuelta no se reenvía y muestra la
  causa; permiso del contador y aislamiento con otra empresa; transportista precargado y aislado; filtros e inválidos;
  consultas constantes en el listado de guías y en el de notas de crédito) y `tests/test_cc_precarga.py` (códigos
  sugeridos de la última retención al proveedor, con y sin IVA, aislados por empresa; búsqueda del sustento con y sin
  guiones). SQLite y PostgreSQL: 10 pasan.
- Vecinas en SQLite, todas pasan: test_guias, test_notas_debito, test_liquidaciones, test_retenciones,
  test_retencion_sobre_compra, test_retencion_liquidacion_compras, test_emision_sri, test_cxc_notas, test_anulados_sri,
  test_precios_con_iva, test_precios_con_iva_union, test_factura_base, test_puntos_por_usuario, test_regenerar_ride.
- `manage.py check` sin problemas; `makemigrations --check`: sin cambios (este paquete no añade migraciones).

## Revisión

- Corregido: el filtro de texto no encontraba una retención por su documento sustento tal como lo muestra el listado
  (`001-001-000000123`), porque se guarda sin guiones; ahora se busca también la forma sin guiones en los campos de
  sustento (`TestFiltroRetenciones`).
- Corregido: la precarga del transportista podía tomar una guía anulada en el SRI; ahora solo autorizadas y no anuladas,
  como la sugerencia de códigos de retención (`TestTransportista`).
- Comprobado: la medición «antes» del listado de notas de crédito (20 consultas con 1 nota, 46 con 3) se repitió con la
  vista de `fase/cierre-comercial`; el refactor de `_despues_de_autorizar` conserva el mismo destinatario y orden; no hay
  cambios en XML, firma, envío al SRI, secuenciales, totales, motor contable ni pilotos.
