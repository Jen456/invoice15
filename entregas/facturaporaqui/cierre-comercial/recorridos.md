# Cierre comercial · recorridos entre módulos

Rama `fase/cierre-comercial`, sobre los ocho paquetes ya unidos. Criterio de la propietaria: «Cada hecho económico debe
registrarse una sola vez y conservar su trazabilidad», en los siete recorridos que pidió comprobar «especialmente».

Prueba: `tests/test_cc_recorridos.py`, una por recorrido, de extremo a extremo por las mismas entradas de la aplicación
(vistas con el cliente de pruebas o los servicios que esas vistas llaman), con datos ficticios y el SRI simulado. Cada
una afirma: (a) el paso siguiente reutiliza los datos del anterior; (b) el hecho queda una sola vez ante la repetición
(doble clic, reintento, doble confirmación o aviso repetido); (c) trazabilidad en los dos sentidos; (d) saldos y
existencias cuadran; (e) nada aparece ni se alcanza desde otra empresa (su propietario, por las mismas vistas).
Las pruebas de tramo que ya existían no se duplicaron (proformas, CxC, CxP, retenciones, kardex, libros, ATS,
importación, suscripciones): aquí se cubre la costura entre módulos.

## Recorridos

| # | Recorrido | Pasos comprobados | Veredicto |
|---|---|---|---|
| 1 | Cotización → Factura → Cobro → Contabilidad | Cotización aceptada → «Emitir factura» desde su precarga (cliente y líneas iguales, número 271, stock una vez) → segundo «Emitir» rechazado sin factura, número, stock ni CxC → CxC = total (75,24) → cobro por «Cuentas por cobrar» con respaldo, enviado dos veces con la misma clave: un abono y un respaldo → saldo 55,24 igual en la CxC y en `saldos_operativos.cxc_a_fecha` → abono → CxC → factura → cotización y cotización → factura; una auditoría de cada hecho; la factura una vez en el libro de ventas → sin asientos | Completo hasta la contabilidad operativa; asiento pendiente (D7) |
| 2 | Compra → Retención → Cuenta por pagar → Pago | Compra a crédito por la pantalla (el mismo comprobante otra vez se rechaza) → CxP = 115 (base «total») → retención: el formulario trae el sustento de la compra; «Emitir» dos veces: una retención (001-002-41), el reenvío dice «Ya estaba autorizada» → saldo 108,50 → pago por la pantalla dos veces con la misma clave: un pago → saldo 58,50 = total − retención − pago, igual en `cxp_a_fecha`; abonos de la CxP = la retención → la compra una vez en el libro con su retención; dos filas (renta e IVA) en el de retenciones efectuadas | Completo y cubierto; asiento pendiente (D7) |
| 3 | Compra de mercadería → Inventario → Kardex → Contabilidad | Compra por la pantalla de 10 u. a 6,00 (repetida: rechazada) → stock 10 una vez → kardex: entrada con cantidad y costo de la línea y enlace a la compra → saldo 10 / 60,00 sin diferencia con el stock → inventario valorizado 60,00 | Completo hasta el inventario valorizado; asiento pendiente (D7) |
| 4 | Venta → Salida de inventario → Costo de ventas | Dos compras (6,00 y 9,00) → factura por la pantalla de 4 u. → stock 16 → reintento de envío al SRI sin otra salida ni línea → kardex: salida al promedio 7,50, costo 30,00, enlazada a la factura → existencia 20 − 4 = 16 = stock, valor 120,00 | Cubierto hasta el costo por salida del kardex; costo de ventas contable pendiente (D7) |
| 5 | Nota de crédito → Ajuste económico → Devolución física | Factura a crédito (producto 3 u. + servicio) → NC por la pantalla de 1 u. de cada uno (precio de la factura, 23,00) → abono `nota_credito` en la CxC; reenvío y nueva aplicación: un abono → stock solo del inventariado (+1), el servicio no entra al kardex → devolución al costo con que salió (6,00) y enlazada a la NC → saldo 23,00 igual en `cxc_a_fecha`; NC → factura y líneas → detalle de la venta; factura y NC una vez en el libro de ventas → otra empresa no emite NC sobre esta factura | Completo y cubierto; doble envío de la pantalla: pendiente (abajo) |
| 6 | Comprobantes recibidos → Libros → Conciliación → ATS y formularios | XML recibido importado (el mismo XML otra vez no crea otro documento) → antes de registrarlo: la conciliación lo señala (`recibido_sin_compra`) y el libro está vacío → compra desde el documento por la API, dos veces: una compra (la segunda «Ya se creó la compra») con comprobante, clave e importe del XML; documento ↔ compra vinculados → una fila en el libro de compras; la conciliación ya no observa nada; el ATS incluye la compra una vez (un `detalleCompras`); el 104 la referencia una vez por casillero → otra empresa: libro, ATS y conciliación vacíos, documento 404 | Completo y cubierto |
| 7 | Suscripción → Pago confirmado → Activación → Solicitud de factura | Empresa sin plan (sin facturar) → pago PayPhone simulado → doble retorno y aviso repetido: una sola confirmación con PayPhone, un período (`periodo_activado` una vez) con plan y límite del pago → la empresa factura → solicitud con los datos de la empresa precargados, enviada dos veces: un evento, una auditoría → período ↔ pago ↔ transacción → otra empresa: 404 | Completo hasta la solicitud; la factura de la plataforma se emite a mano (D8) |

## Defectos

- Ninguno de backend corregido: las costuras entre módulos registran cada hecho una vez y conservan el vínculo, en
  SQLite y en PostgreSQL con seguridad por filas.
- **Doble envío de la pantalla de factura y de nota de crédito** (`test_doble_envio_de_la_pantalla_no_duplica_el_comprobante`,
  `xfail(strict=True)`): el servidor no tiene clave de envío para estas dos emisiones; dos POST iguales crean dos
  comprobantes, cada uno con su número y su envío al SRI (cotización → factura, cobros, pagos, compras, retenciones,
  importación y suscripciones sí están protegidos). No se corrige aquí: toca la emisión y la numeración (protegidas) y el
  formulario (Codex), y exige decidir qué es «el mismo envío» (dos ventas iguales el mismo día pueden ser legítimas).

## Pendiente real

- Asientos por comprobante (factura, cobro, compra, retención, pago, costo de ventas, nota de crédito): `capacidades`
  función `asientos` en `pendiente`, decisión D7 (matriz del contador). Hoy existe y se comprueba: saldo operativo de CxC
  y CxP a la fecha (lo que leen la apertura y la conciliación contable), kardex valorizado con el costo de cada salida y
  devolución, y que ningún hecho del recorrido genera un asiento.
- Costo de ventas: solo como costo de la salida en el kardex (promedio ponderado); su asiento y si el IVA sin crédito
  tributario forma parte del costo esperan D7.
- Clave de envío de factura y nota de crédito (defecto de arriba): decisión de la propietaria y contrato con Codex.
- Factura de la suscripción: la emite SuproHosting a mano cuando se pide (D8); el recorrido termina en la solicitud.

## Pruebas

- `tests/test_cc_recorridos.py`: SQLite 7 en verde + 2 xfail estrictos; PostgreSQL 7 en verde + 2 xfail estrictos.
- Sin cambios de código de la aplicación ni migraciones; `manage.py check` y `makemigrations --check` limpios.
