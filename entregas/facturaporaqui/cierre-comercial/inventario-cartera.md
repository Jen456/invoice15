# Cierre comercial · paquete inventario-cartera (rama cc/inventario-cartera)

Bitácora breve. Decisiones: (a) ya existe y funciona, no se toca; (b) brecha de backend que se cierra ahora;
(c) solo interfaz, para Codex; (d) pendiente real (decisión externa, validación fiscal o contable, módulo inexistente).

## Lectura inicial (criterio → decisión → evidencia)

### Inventario y almacén
- Existencias que no bajan de cero al vender, sin pisar otra venta → (a) `core/pos/lineas_venta.py:166` (F() con `stock__gte`).
- Entradas por compra una sola vez y notas del proveedor sin stock → (a) `core/pos/compras.py:732-740`.
- Borrado de venta y de compra devuelven/restan stock con la fila bloqueada → (a) `core/pos/views/sale/views.py:422`,
  `core/pos/compras.py:1100`.
- Devoluciones (nota de crédito) ligadas a la línea original y con stock solo de lo inventariado → (a)
  `core/pos/notas_credito.py:96-105` (`sale_detail`).
- **Borrado de una nota de crédito no emitida** → (b) `core/pos/models.py:2121-2128` y
  `core/pos/views/credit_note/views.py:135-143`: sin bloqueo ni transacción y con `except: pass`. Dos borrados a la vez
  (doble clic) restan el stock dos veces; un fallo a mitad deja la nota borrada con parte del stock sin revertir.
- Ajustes con fila bloqueada y constancia para el kardex → (a) `core/contabilidad/servicios.py:251` (AjusteInventario).
  Nuevo stock negativo en «Ajuste de stock» → (b) validación en `core/pos/views/product/views.py:298`.
- Anulación en el SRI con ajuste de stock opcional, con bloqueo e idempotente → (a) `core/pos/anulados.py:365-410`.
- Kardex y costo promedio ponderado → (a) existe en `core/contabilidad/kardex.py` (Complemento Contable, piloto por
  lista): no se toca el método de costo.
- Bodega con varios almacenes, traslados, tránsito, motivo obligatorio del ajuste (manual v12 §11) → (d) módulo
  inexistente (no hay modelo de almacén); sujeto a decisión de alcance.

### Cuentas por cobrar
- Saldo = deuda − abonos vigentes, guardado y recalculado; cobros con bloqueo y tope de saldo → (a) `core/pos/cxc.py:121-178`.
- Doble envío del cobro → (a) clave de idempotencia `core/cobros/servicios.py:217` + `ctas_collect/create.html:35`.
- Retenciones recibidas y notas de crédito/débito como abonos trazables → (a) `core/pos/cxc.py:244-391`.
- Respaldos del cobro → (a) `core/cobros/`.
- Anticipos de clientes → (d) no existe módulo ni cuenta contable definida; depende de decisión contable.
- **Vencimientos**: el listado solo trae `end_date`; no hay días vencidos ni resumen por antigüedad → (b) resumen
  agregado en la base (sin recorrer documentos en Python) + índice.

### Cuentas por pagar
- Obligación nace con la compra a crédito; saldo = deuda − pagos − abonos → (a) `core/pos/compras.py:741`,
  `core/pos/models.py:1664`.
- Pagos parciales con bloqueo y tope de saldo → (a) `core/pos/cuentas_por_pagar.py:58-92`.
- Retenciones emitidas y NC del proveedor como abonos calculados → (a) `core/pos/models.py:1645`.
- **Doble envío del pago** → (b) `registrar_pago` no tiene clave de idempotencia (la CxC sí): un doble clic o un
  reintento registra dos pagos del mismo hecho.
- **Vencimientos** → (b) igual que en CxC.

### Caja y bancos
- No existe módulo de cuentas bancarias, caja ni conciliación: `cuenta` está reservada para la «Etapa 3"
  (`core/pos/cxc.py:150`, `core/pos/cuentas_por_pagar.py:61`, `core/pos/views/debts_pay/views.py:104`) → (d) módulo
  completo sujeto a decisión. Lo que hay (medio de pago y referencia en cobros y pagos) → (a).

### Rendimiento visto de paso
- «Ajuste de stock», botón Buscar productos: con el término vacío trae TODOS los productos inventariados con
  `toJSON()` completo (categoría y promociones por fila) → (b) respuesta liviana con lo que usa la pantalla.

## Hecho

(se completa al cerrar cada punto)

## Contratos nuevos para Codex

(se completa al cerrar cada punto)

## Mediciones

## Pendiente real

## Pruebas
