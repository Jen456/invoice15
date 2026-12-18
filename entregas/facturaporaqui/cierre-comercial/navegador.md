# Cierre comercial — recorridos críticos en navegador

Vista previa local de la rama integrada (127.0.0.1:8796, SQLite, datos ficticios, SRI simulado, `DEBUG=False`), guion
Playwright y capturas en `entregas/facturaporaqui/capturas/cierre-comercial-20261217/` (LEEME, `resultado.json`).
Resultado final (sobre 9a333d5, el mismo código de aplicación que el commit definitivo 18b1a51, que solo corrige dos
pruebas): **131 comprobaciones aprobadas, 0 fallidas, 0 errores
de consola, 0 peticiones fallidas, 0 respuestas 500**; la vista previa queda detenida al terminar. En la ejecución anterior (b8982a6) fueron 130: la comprobación de más es la verificación explícita del XML recibido con el SRI simulado, que el guion hace cuando el lote todavía no lo ha verificado al registrar la compra.

| Paso | Escritorio 1440 | Móvil 390 | Resultado |
|---|---|---|---|
| a. Inicio | sí | sí | Panel con 7 indicadores, sin errores ni desborde. |
| b. Cotización → factura → cobro | sí | ficha | Convertir abre el borrador con el total 75,24; «Emitir» a crédito autoriza (simulado); la cotización queda «Facturada» con su enlace; convertir otra vez no crea otra; cobro de 20,00 enviado dos veces con la misma clave = 1 abono, saldo 55,24. |
| c. Cliente y producto desde la factura | sí | — | Identificación repetida: «Ya existe un cliente con esta identificación. Puedes buscarlo aquí.»; cliente nuevo creado y elegido; producto creado desde el diálogo sin perder las líneas. |
| d. Compra → retención → CxP → pagos | sí | listados | Compra repetida rechazada; retención precargada con el sustento de la compra (312 + IVA 30 %), emitida dos veces = una; saldo 108,50; pago 50,00 enviado dos veces = uno (58,50); pago final = 2 pagos, saldo 0. |
| e. Mercadería → kárdex; venta → baja | sí | kárdex | Entrada de 10 a 6,00; venta de 4 enviada dos veces desde su pantalla con su clave del envío = una sola factura nueva (el segundo envío recibe `repetido` con su número) → existencias 6; kárdex e inventario valorizado abren. |
| f. Nota de crédito | sí | listado | Enviada dos veces desde su pantalla con su clave = una (el segundo, `repetido`); 2 unidades + el servicio: stock 6 + 2 = 8 (el servicio no vuelve); cartera 61,00 − 38,00 = 23,00; devolver más de lo vendido se rechaza. |
| g. Guía de remisión | sí | listado | Desde la factura con sus líneas pendientes; «Revisar» y «Emitir» (simulado); aparece autorizada en el listado. |
| h. XML recibido → libros → revisión → ATS/104/103 | sí | libros | Subida por la pantalla; documento en «Recibidos»; compra creada desde el documento (doble clic = 400); el libro de compras y el ATS del mes la contienen; revisión, formularios y sus exportaciones responden. |
| i. Contabilidad | sí | inicio | Inicio, cuentas, apertura, diario, mayor, balance, kárdex e inventario abren sin error. |
| j. Suscripción | sí | sí | Plan y pagos; botón de pago presente (no se pulsa); solicitud de factura precargada con razón social y RUC, enviada dos veces sin error y registrada («Ya la solicitaste»). |
| k. Comprobantes emitidos | sí | listado | Listados y filtros; RIDE (PDF) y XML autorizado descargan; reenvío por correo (a la consola); la factura devuelta trae su causa (ver defecto 1). |
| l. Menú completo | Propietario 60 opciones, Vendedor 12 | 15 pantallas clave | Todas 200 sin errores; las 48 opciones ajenas al Vendedor responden 403 o redirigen, ninguna 500. Sin desborde horizontal en móvil. |

## Pérdida de conexión en la emisión (factura y nota de crédito)

Guion aparte, `fpa-cierre-sin-conexion.mjs` (misma vista previa y misma siembra; salida en `sin-conexion.json` y
capturas `S1` a `S4`): corta la red en el POST de alta de las pantallas reales y comprueba el aviso «Sin respuesta del
servidor» y su «Reintentar». **26 comprobaciones aprobadas, 0 fallidas, 0 errores de consola, 0 respuestas 500.**

| Caso | Qué se corta | Resultado |
|---|---|---|
| Factura, envío 1 | La petición no llega al servidor (sin conexión) | Aviso con «Reintentar»; 0 facturas; la página y la clave se conservan. |
| Factura, envío 2 («Reintentar») | El servidor guarda y la respuesta se pierde (504) | Aviso otra vez; 1 factura guardada. |
| Factura, envío 3 («Reintentar») | Nada | `repetido: true` con el mismo id y número; sigue habiendo 1 factura; misma clave en los tres envíos. |
| Nota de crédito, envío 1 | El servidor guarda y la conexión se reinicia | Aviso; 1 nota guardada. |
| Nota de crédito, envío 2 (se cierra el aviso y se pulsa el botón de la pantalla) | Nada | `repetido: true`; va al listado; sigue habiendo 1 nota; misma clave. |

Detalle y límite que queda en [clave-envio.md](clave-envio.md) («Pérdida de conexión»).

## Defectos corregidos

1. (importante, backend) La factura devuelta por el SRI solo mostraba «Devuelta por el SRI» en «Facturas emitidas»: la
   causa no llegaba al listado (sí al de notas de crédito y a los adicionales). `core/pos/views/sale/views.py`: cada
   fila trae `causa_error` (una sola consulta de errores para todas las filas, paginado o no). Prueba:
   `tests/test_cc_comprobantes.py::TestListadoFacturas` (1 factura = 16 consultas; 3 facturas con una devuelta = 17).

## Contrato nuevo para Codex

- `POST /pos/sale/admin/` `action=search` (con o sin `pagina`): cada fila trae `causa_error` (texto del último error
  del SRI de las devueltas, no autorizadas o con secuencial ya registrado; vacío en las demás), igual que el listado de
  notas de crédito.

## Para Codex (visual o de uso, no corregido)

- «Facturas emitidas»: pintar `causa_error` bajo el estado «Devuelta por el SRI» (hoy la tabla no lo muestra).
- El Vendedor que abre una opción ajena vuelve a «Edición del perfil» con «No se pudo completar»: valorar llevarlo al
  inicio o explicar a qué rol pedir el permiso.

## No recorrido y por qué

- Cobro PayPhone real y activación tras el pago: fuera del navegador por regla (sin cobros); cubiertos por pruebas.
- Envío real al SRI y correo real: simulados por regla.
- Asientos contables (D7) y factura de la suscripción (D8): pendientes reales ya registrados en `recorridos.md`. La clave
  del envío de factura y nota de crédito ya se recorre (pasos e y f; `clave-envio.md`).
