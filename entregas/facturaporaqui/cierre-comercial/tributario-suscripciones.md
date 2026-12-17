# Cierre comercial — paquete tributario-suscripciones

Rama `cc/tributario-suscripciones` (desde `fase/cierre-comercial`). Zona: `core/tributario`, `core/suscripciones`, `landing/`.

## Lectura inicial (decisión por criterio)

a = ya existe y funciona (no se toca); b = brecha de backend acotada (se hace); c = solo interfaz (Codex); d = pendiente real.

### Tributario
- Libros mensuales, ATS (XML validado contra XSD, ZIP), borradores 104/103 por casillero con trazabilidad y «por confirmar»,
  revisión del mes con causas, resumen del contador por empresa — **a** (`core/tributario/{libros,ats,formularios,revision}.py`,
  pruebas `tests/test_libros.py`, `test_ats.py`, `test_revision*.py`, `test_empresa_tributaria.py`).
- Reglas de cálculo de ATS/104/103 — protegidas, no se tocan.
- Conciliación documental (recibidos contra el libro de compras) — **b**: la revisión del mes no cruza los comprobantes
  recibidos importados (`core/importacion/models.py:85` `DocumentoImportado`, clasificación `recibido`, vínculo `compra`) con
  las compras registradas; un recibido sin registrar no aparece en ningún aviso y el 104/ATS salen cortos sin decirlo
  (`core/tributario/revision.py:207`).
- Marcar como provisional lo que depende de datos incompletos — **b** (parcial): los borradores ya traen advertencias
  (`formularios.py:161-168`), pero no un indicador `provisional` con sus motivos en JSON y XLSX.
- Rendimiento — **b**: el libro de ventas consulta las líneas de cada factura y nota de crédito una por una
  (`libros.py:132,144` → `Sale.impuestos_por_tarifa`, `core/pos/models.py:1347`), y los libros de retenciones repiten la
  consulta de detalles por comprobante (`libros.py:233,259`: `.all().order_by()` anula el `prefetch_related`). El 104 y el
  103 se construyen sobre esos libros.
- Formulario 101 — **d**: sale de los estados financieros y del motor contable (`core/contabilidad/capacidades.py:359`
  lo declara en construcción); sin reglas validadas.

### Suscripciones
- Verificación del pago en el servidor (PayPhone `confirm`, importe, referencia, moneda, transacción reutilizada → en
  revisión) y activación idempotente ante doble retorno — **a** (`servicios.py:352-434`, bloqueo `select_for_update`;
  `tests/test_suscripciones.py:268` comprueba una sola confirmación con dos retornos).
- Renovación sin perder días (programado se encadena al último vencimiento; doble pago inmediato se encadena) — **a**
  (`servicios.py:270-278,479-515`; `test_suscripciones.py:413,442`). Con cupo agotado o a multiempresa el período nuevo
  empieza al pagar: decisiones D6 ya tomadas.
- Permisos según el plan (gratuito, vencido, cupo agotado, módulo del plan solo para Propietario/Administrador) — **a**
  (`middleware.py`, `cupo.py`; `test_suscripciones.py:88-147,486-570`).
- Solicitud de factura de la suscripción registrada una sola vez — **b**: `solicitar_factura` (`servicios.py:640`) no
  bloquea el pago ni compara: un doble envío registra dos eventos y manda dos correos, y una «corrección» después de
  emitida la factura pisa los datos con los que se emitió (pérdida de trazabilidad).
- Activación manual desde la plataforma — **b**: un doble clic en «Activar plan manualmente» (`admin.py:90`,
  `servicios.py:518`) crea dos pagos y dos períodos por el mismo comprobante.
- Confirmaciones simultáneas en PostgreSQL — **a** en código (bloqueos); se añade prueba de concurrencia.

### Sitio público (landing)
- Estático, sin envío de datos: el formulario es demostrativo (`preventDefault`, `textContent`), precios iguales a los
  planes (`0002`, `0006`), contratación enlaza a `app.facturaporaqui.com/login/` — **a**.
- Activar la captación de solicitudes (destino, aviso de privacidad, consentimiento, antiabuso) — **d** (`landing/README.md`).

## Hecho

### Tributario
- Conciliación documental en la revisión del mes (`core/tributario/revision.py`, `conciliacion`, `ve_importados`): nueva
  categoría `conciliacion` «Comprobantes importados fuera de los libros». Cruza los importados de producción del mes (sin
  descartados ni rechazados por el SRI) con los libros: recibido sin compra, retención recibida sin registrar, factura
  emitida en otro sistema sin venta (`revisar`); misma compra (por número), venta o retención recibida (por clave de
  acceso, también la registrada a mano) registrada pero sin vincular (`informativo`); compra vinculada con total distinto
  (`revisar`). Lo que sigue pendiente en la bandeja de Importación es `informativo` (no se
  cuenta dos veces en el inicio contable). Solo con el permiso `view_documentoimportado` y el plan que abre /importacion/.
- Borradores 104/103 provisionales (`formularios.py`): `provisional` y `motivos_provisional` (comprobantes sin autorizar,
  compras por completar o sin tarifa y, en el 104, importados fuera de los libros, incluidos los que siguen pendientes en
  la bandeja de Importación); línea «PROVISIONAL: …» en la fila 2 del
  XLSX. Ningún casillero cambia (prueba que compara los casilleros con y sin el indicador).
- ATS: `provisional` cuando quedan compras fuera por datos incompletos (`ats.py`).
- Rendimiento de los libros (`libros.py`): líneas de facturas y notas de crédito y detalles de retenciones precargados
  (mismo `impuestos_por_tarifa`, mismo orden). Ver Mediciones.

### Suscripciones
- `solicitar_factura` (`servicios.py`): una sola vez por pago, con el pago bloqueado. Mismos datos → `sin_cambios` (sin
  evento ni correo); corrección antes de emitir → evento `factura_corregida` con los datos anteriores y aviso «(datos
  corregidos)»; con `invoice_number` → `emitida`, no se cambian los datos con que se emitió. La vista muestra el mensaje
  de cada caso y audita solo lo registrado.
- `activar_manual`: con la empresa bloqueada, la misma empresa + plan + nota en los últimos `MINUTOS_PAGO_PENDIENTE` no
  crea otro pago ni otro período (`ReglaPlan`); otro comprobante sí, encadenado sin perder días.

### Landing
- Sin cambios (ver lectura inicial).

## Contratos nuevos para Codex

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

## Mediciones

Número de consultas, datos ficticios, SQLite (`tests/test_cc_tributario.py`, ver salida con `-s`):

| Qué | Antes | Después |
|---|---|---|
| Libro de ventas, 2 / 6 comprobantes | 11 / 15 | 10 / 10 |
| Libro de retenciones recibidas, 2 / 6 | 5 / 9 | 3 / 3 |
| Borrador del 104, 2 / 6 facturas con retención | 20 / 28 | 17 / 17 |
| Conciliación documental, 6 importados | — | ≤ 3 (fijo); ≤ 4 si hay retenciones importadas sin vincular |

## Pendiente real

- Formulario 101 (preparación): sale de los estados financieros y del motor contable (`capacidades.py:359` lo declara en
  construcción); reglas no validadas. No se construye.
- Estados Preparado / Validado / Presentado con evidencia de presentación por formulario y período (manual v12): hoy solo
  queda la exportación con su huella (`ExportacionLibro`). Falta decidir quién valida y qué evidencia se guarda.
- Formularios y anexos de Supercias: módulo inexistente; depende de definir qué obligaciones aplican por tipo de entidad.
- Landing: captación real de solicitudes (destino, aviso de privacidad, consentimiento y antiabuso; `landing/README.md`).

## Pruebas

Nuevas: `tests/test_cc_suscripciones.py`, `tests/test_cc_conciliacion.py`, `tests/test_cc_tributario.py` y
`tests/test_zzz_cc_suscripciones_pg.py` (concurrencia en PostgreSQL; `zzz` porque usa transacciones reales que vacían la
base, como las demás de concurrencia). Ajustada: `tests/test_inicio_contable.py` (el inicio suma la nueva categoría:
la retención importada aprobada y sin registrar de su fixture).

## Revisión adversarial (corrección directa)

- Corregido (importante): un 07 importado cuya retención se registró a mano en «Retenciones recibidas» con la misma clave
  salía como `retencion_sin_registrar` para revisar y dejaba el 104 provisional, sin forma de resolverlo desde Importación
  (la restricción `company + clave_acceso + venta` impide registrarlo otra vez). Ahora es `retencion_sin_vincular`
  (informativo); si esa retención está anulada vuelve a ser `retencion_sin_registrar`.
- Corregido (menor): el 104 no se marcaba provisional por los importados del mes que siguen pendientes de revisión en
  Importación (informativos en la revisión para no contarlos dos veces en el inicio contable), aunque tampoco están en los
  libros. Ahora cuentan en el motivo `importados_fuera`.
- Prueba: `tests/test_cc_tributario.py` (`TestConciliacionDeRetenciones`, pendiente en el 104).
- Revisado sin hallazgos: libros (mismo `impuestos_por_tarifa`, mismo orden de detalles), ATS/104/103 sin cambios de
  casilleros, `solicitar_factura` y `activar_manual` (bloqueo y comprobación dentro de la transacción), aislamiento y
  permisos de la conciliación en la API, landing estático.
- Queda como está (patrón vigente): el resumen del contador (`/tributario/api/empresas/`) calcula cada empresa sin
  petición, así que cuenta la conciliación aunque el rol de esa empresa no tenga `view_documentoimportado` (igual que los
  respaldos); solo da el número por categoría, la revisión de la empresa lo filtra por permiso.
