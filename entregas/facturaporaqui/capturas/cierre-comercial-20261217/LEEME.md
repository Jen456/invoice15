# Recorridos críticos en navegador — cierre comercial (17/12/2026)

Recorrido real con Playwright (Chromium) de la rama `fase/cierre-comercial` sobre una vista previa local
(`127.0.0.1:8796`, carpeta `/root/invoice15/vista-previa-cierre`, fuera del worktree): código de la cabeza de la rama
(`git archive`), SQLite, `DEBUG=False` (estáticos servidos por `runserver --insecure`), empresa ficticia «DEMOSTRACIÓN S.A.»
RUC 0990000000001 con firma .p12 ficticia, SRI simulado, correo a la consola y salida a la red anulada (proxy 127.0.0.1:9
y bloqueo de sockets externos). Complemento Contable y pilotos de numeración, diseño de factura y clientes compartidos
abiertos solo para ese RUC ficticio. Nunca el dominio ni producción.

| Archivo | Qué es |
|---|---|
| `preparar.sh` | Monta la vista previa (migración, `insert_test_data`, semilla) y arranca; `--codigo` renueva el código y aplica las migraciones que falten. |
| `semilla.py` | Datos ficticios: clientes, proveedor, cotización aceptada, producto de mercadería sin stock, Vendedor, XML recibido, pago de suscripción aprobado. |
| `sitecustomize.py` | SRI simulado: autoriza lo emitido; devuelve (`[35] ARCHIVO NO CUMPLE ESTRUCTURA XML`) lo emitido al «CLIENTE DEVUELTO FICTICIO»; autoriza el XML recibido ficticio. |
| `recorrer.sh` | Para cada guion: restaura la base sembrada, renueva el código, arranca, ejecuta el guion y detiene la vista previa. `recorrer.sh [todo\|principal\|sin-conexion]`; sin argumento, los dos. |
| `fpa-cierre-comercial.mjs` | El guion (copia de `/root/capturas/fpa-cierre-comercial.mjs`). |
| `resultado.json` | Salida: por paso y vista, ok, detalle, errores de consola y peticiones fallidas (≥ 400 no esperadas). |
| `fpa-cierre-sin-conexion.mjs` | Guion de pérdida de conexión en la emisión (copia de `/root/capturas/fpa-cierre-sin-conexion.mjs`): corta el envío de la factura y de la nota de crédito antes y después de que el servidor guarde, y pulsa «Reintentar». |
| `sin-conexion.json` | Salida de ese guion: comprobaciones, claves enviadas, respuestas y documentos creados. |
| `S1…S4*.jpg` | 4 capturas del aviso «Sin respuesta del servidor», del reintento y de los listados con un solo documento. |
| `A…M*.jpg` | 22 capturas JPEG (calidad 70) de los estados finales; `M*` y `A-movil` a 390 px, el resto a 1440 px. |

Resultado final (commit 9a333d5, el mismo código de aplicación que el definitivo 18b1a51; con la clave del envío y el aviso de envío sin respuesta): 131 comprobaciones aprobadas, 0 fallidas, 0 errores de consola, 0 peticiones fallidas y 0 respuestas 500
en el registro del servidor. Las pantallas se recorren como un usuario (convertir y emitir la cotización, alta de cliente
y producto en la factura, retención y guía con «Revisar» y «Emitir», subida del XML); los formularios de JavaScript
complejo (compra, factura de mercadería, nota de crédito, cobro y pago) se envían desde la propia página con la misma
petición y la misma clave de envío que arma su formulario, dos veces cuando se prueba el doble envío. El cobro PayPhone
no se ejecuta (solo se comprueba el botón). La factura de mercadería y la nota de crédito se envían dos veces desde su pantalla con su
clave del envío: el segundo envío devuelve el documento ya guardado (una sola factura nueva; kárdex y cartera cuentan una).
En la ejecución anterior (b8982a6) fueron 130: la comprobación de más es la verificación explícita del XML recibido con el SRI simulado, que el guion hace cuando el lote todavía no lo ha verificado al registrar la compra.
`recorrer.sh` aplica a la base sembrada las migraciones que falten (`preparar.sh --codigo`); al terminar se detiene la vista previa.

Pérdida de conexión (commit 9a333d5, `recorrer.sh sin-conexion`): 26 comprobaciones aprobadas, 0 fallidas, 0 errores de
consola y 0 respuestas 500. Factura: tres envíos con la misma clave (corte antes de llegar al servidor, corte después de que
el servidor guardó, «Reintentar») y una sola factura; el reintento responde `repetido` con el número ya guardado. Nota de
crédito: dos envíos con la misma clave (corte después de guardar y «Reintentar») y una sola nota. El aviso no recarga la
página ni cambia la clave. Detalle en `../../cierre-comercial/clave-envio.md` y `../../cierre-comercial/navegador.md`.
