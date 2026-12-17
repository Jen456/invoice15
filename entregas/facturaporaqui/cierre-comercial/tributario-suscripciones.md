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

(se completa a medida que se cierra cada punto)

## Contratos nuevos para Codex

## Mediciones

## Pendiente real

- Formulario 101 (preparación): depende de estados financieros y del motor contable; reglas no validadas.
- Landing: captación real de solicitudes (decisión de destino, privacidad y consentimiento).

## Pruebas
