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

### Inventario y almacén
- Borrado de una nota de crédito no emitida: `CreditNoteDeleteView` bloquea la nota (`select_for_update`) y vuelve a mirar
  su estado dentro de la transacción; `CreditNote.delete` es atómico, bloquea la nota y no hace nada si otra petición ya la
  borró (antes `except: pass` sin transacción). Resultado: un borrado doble resta el stock una sola vez y un fallo a mitad
  no deja la nota borrada con la devolución a medias.
- «Ajuste de stock»: un nuevo stock negativo se rechaza («El nuevo stock no puede ser negativo.») antes de tocar nada.

### Cuentas por pagar
- Pago idempotente: `cuentas_por_pagar.registrar_pago(..., clave=None)`. Con una clave ya usada en esa cuenta devuelve el
  mismo pago (`pago.repetido = True`) sin crear otro ni volver a adjuntar el comprobante; con la clave de otra cuenta,
  error. Campo `PaymentsDebtsPay.clave` (nulo en los pagos existentes) con única parcial por empresa. El formulario
  «Nuevo pago» lleva `<input type="hidden" name="clave">` generado por petición (mismo patrón que el cobro de CxC). Sin
  clave, todo sigue como antes.
- Vencimientos: ver CxC.

### Cuentas por cobrar y por pagar · vencimientos
- `cxc.resumen_vencimientos(queryset)`: una sola consulta agregada sobre el saldo guardado (por vencer, 1-30, 31-60,
  61-90, más de 90 días). `cxc.vencimientos()` y `cuentas_por_pagar.vencimientos()` lo aplican a la empresa activa.
- Índices parciales `cxc_vence_con_saldo` y `cxp_vence_con_saldo` (company, end_date) WHERE saldo > 0: los usan este
  resumen y la revisión del mes (`core/tributario/revision.py:166,174`, cuentas vencidas).
- Los listados (`action=search`) añaden `dias_vencido` por fila sin consultas extra.

### Caja y bancos
- Sin cambios (no existe el módulo; ver Pendiente real).

## Contratos nuevos para Codex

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

## Mediciones

- «Ajuste de stock», `search_product` con término vacío (botón «Buscar productos»), SQLite de pruebas, datos ficticios:
  antes 25 consultas / 21,8 ms con 5 productos y 205 consultas / 173,8 ms con 50 (5 + 4 por producto: categoría y
  promociones de `toJSON()`); después 5 consultas / 6,0 ms con 5 y 5 consultas / 7,2 ms con 50. Reproducible con
  `TestAjusteDeStock::test_buscar_todo_sin_consultas_por_fila` (mismo número de consultas con 1 y 21 productos).
- Resumen de vencimientos: 1 consulta agregada, sin importar el número de cuentas (`test_cxc_por_antiguedad_en_una_consulta`).

## Pendiente real

- Bodega con varios almacenes, traslados con tránsito, existencias por almacén y motivo obligatorio del ajuste (manual
  v12 §11) → módulo inexistente; sujeto a decisión de alcance. Hoy el stock es uno por producto.
- Anticipos de clientes (y de proveedores) → no existe; requiere decidir su tratamiento contable (cuenta de pasivo o
  activo, aplicación a facturas, efecto en el ATS).
- Caja y bancos (cuentas bancarias, caja, conciliación) → módulo inexistente («Etapa 3»: `cuenta` reservada en
  `cxc.registrar_cobro` y `cuentas_por_pagar.registrar_pago`); sujeto a decisión.
- Kardex valorado y costo promedio: existen en el Complemento Contable (piloto por lista); su validación es contable.
- Listados de CxC y CxP sin paginación en servidor: cargan todo el rango de fechas (con consultas constantes). Paginar
  exige cambiar las tablas (DataTables serverSide) → para Codex si el volumen lo pide.

## Pruebas

- Nuevas: `tests/test_cc_inventario_cartera.py` (SQLite y PostgreSQL) y `tests/test_zz_cc_inventario_cartera_pg.py`
  (concurrencia real en PostgreSQL: dos borrados de la misma nota, el mismo pago enviado dos veces a la vez, índices y
  única de la clave).
- SQLite, sin fallos: nuevas + test_cuentas_por_pagar, test_cxc_abonos, test_cxc_notas, test_adjuntos,
  test_pagina_cartera (159); test_kardex, test_compras_completas, test_compras_antiguas, test_frontend_cobros_puntos,
  test_respaldo_cobros, test_capturas, test_cartera_inicial, test_apertura_auxiliares, test_pagina_auxiliares,
  test_reportes_declarables (324).
- PostgreSQL: las dos nuevas (22 pruebas: 19 + 3) sin fallos.
- Tras la revisión: SQLite sin fallos en test_cc_inventario_cartera, test_cuentas_por_pagar, test_cxc_abonos,
  test_adjuntos, test_pagina_cartera, test_suscripciones y test_kardex (226); PostgreSQL sin fallos en las dos nuevas
  (22); `check` y `makemigrations --check` sin cambios.
- `manage.py check` y `makemigrations --check`: sin cambios pendientes. Migración nueva: `pos/0039_cc_cartera`
  (depende de `pos/0038_identidad_establecimiento`).
- Archivo compartido tocado: `core/pos/models.py` (CreditNote.delete, campo y única de PaymentsDebtsPay, índices de
  CtasCollect y DebtsPay).

## Revisión (lectura adversarial del cambio completo)

- Sin huecos de permiso ni de aislamiento: las acciones nuevas viven en vistas con `permission_required` (`view_ctas_collect`,
  `view_debts_pay`) y consultan con el gestor de la empresa activa; la clave del pago se busca solo en la empresa activa.
  Nada fiscal ni de pilotos cambió. La migración es aditiva y reversible (campo nulo, única parcial e índices parciales).
- Precisión sobre las pruebas del borrado de la nota de crédito: las dos pruebas secuenciales de SQLite (doble clic en la
  vista e instancia vieja) son de regresión, el código anterior también las pasaba porque el segundo borrado ya no encuentra
  la nota ni sus líneas. La carrera real (dos peticiones que leen las líneas antes de que la otra borre) solo la demuestra
  `test_zz_cc_inventario_cartera_pg.py::test_a`, con bloqueo real en PostgreSQL. La de «fallo a mitad» sí distingue.
- Pruebas reforzadas: el aislamiento del resumen de vencimientos de CxP era vacío (la empresa A no tenía cuentas por pagar)
  y no había prueba de permiso para `/pos/debts/pay/` `action=vencimientos`; ahora la empresa A tiene una deuda que ve y la
  empresa B no, y el usuario sin permiso de ver recibe 403 o redirección en los dos listados.
- Fuera de este paquete (ya existía, no se cambió): borrar una nota de crédito no emitida resta su devolución con `F()`
  sin tope, así que el stock puede quedar negativo si las unidades ya se vendieron; el ajuste de stock fija un valor
  absoluto. Decidir si el borrado debe impedirse en ese caso es una regla de negocio pendiente.
