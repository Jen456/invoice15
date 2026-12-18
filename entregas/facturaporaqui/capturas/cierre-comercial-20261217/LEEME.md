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
| `recorrer.sh` | Restaura la base sembrada, renueva el código, arranca, ejecuta el guion y detiene la vista previa. |
| `fpa-cierre-comercial.mjs` | El guion (copia de `/root/capturas/fpa-cierre-comercial.mjs`). |
| `resultado.json` | Salida: por paso y vista, ok, detalle, errores de consola y peticiones fallidas (≥ 400 no esperadas). |
| `A…M*.jpg` | 22 capturas JPEG (calidad 70) de los estados finales; `M*` y `A-movil` a 390 px, el resto a 1440 px. |

Resultado final (commit b8982a6, con la clave del envío): 130 comprobaciones aprobadas, 0 fallidas, 0 errores de consola, 0 peticiones fallidas y 0 respuestas 500
en el registro del servidor. Las pantallas se recorren como un usuario (convertir y emitir la cotización, alta de cliente
y producto en la factura, retención y guía con «Revisar» y «Emitir», subida del XML); los formularios de JavaScript
complejo (compra, factura de mercadería, nota de crédito, cobro y pago) se envían desde la propia página con la misma
petición y la misma clave de envío que arma su formulario, dos veces cuando se prueba el doble envío. El cobro PayPhone
no se ejecuta (solo se comprueba el botón). La factura de mercadería y la nota de crédito se envían dos veces desde su pantalla con su
clave del envío: el segundo envío devuelve el documento ya guardado (una sola factura nueva; kárdex y cartera cuentan una).
`recorrer.sh` aplica a la base sembrada las migraciones que falten (`preparar.sh --codigo`); al terminar se detiene la vista previa.
