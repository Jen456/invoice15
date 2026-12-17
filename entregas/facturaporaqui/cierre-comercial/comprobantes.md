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

(se completa a medida que se cierra cada punto)

## Contratos nuevos para Codex

(se completa)

## Mediciones

(se completa)

## Pendiente real

- Facturas: «Corregir y reenviar» con reapertura de la venta devuelta (ver arriba). Tipo: fuera de alcance / protegido.
- NC: ajuste económico sin reingreso a inventario. Tipo: validación fiscal-contable.
- NC: devolución de dinero del saldo a favor. Tipo: decisión externa (Cartera/Bancos).

## Pruebas

(se completa)
