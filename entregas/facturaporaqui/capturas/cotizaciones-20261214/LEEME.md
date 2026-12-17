# Capturas — Cotizaciones dentro de «Comprobantes emitidos» (14/12/2026)

Capturas reales de la rama `fase/cotizaciones-en-comprobantes`, tomadas con Playwright sobre una vista previa local
(SQLite, empresa ficticia «DEMOSTRACIÓN S.A.» RUC 0990000000001, clientes y productos ficticios, SRI simulado y red externa
bloqueada). Escritorio 1440 px y móvil 390 px, a doble densidad. Ninguna imagen es generada ni retocada.

| Archivo | Qué demuestra |
|---|---|
| `E01-escritorio-menu-y-listado-cotizaciones` | Menú: «Cotizaciones» es la primera opción de «Comprobantes emitidos» (ya no hay grupo «Cotizaciones» ni opción «Proformas»). Listado con «Nueva cotización». |
| `E02-escritorio-nueva-cotizacion` | Pantalla de creación. |
| `E03-escritorio-editar-cotizacion` | Edición de PRO-000003 (borrador). |
| `E04-escritorio-ficha-con-convertir-en-factura` | Ficha de PRO-000002 (Enviada) con la acción «Convertir en factura». |
| `E05-escritorio-borrador-de-factura-con-emitir` | Factura en borrador creada por la conversión: aviso «Facturando la cotización PRO-000002», mismo cliente, mismas dos líneas, total 20,96 y botón «Emitir factura». Nada enviado al SRI. |
| `E06-escritorio-confirmacion-al-emitir` | «Emitir factura» pide confirmación antes de enviar. |
| `E07-escritorio-factura-emitida` | Tras confirmar: «Factura 001-001-008987112 autorizada por el SRI» (SRI simulado). |
| `E08-escritorio-cotizacion-ya-facturada-con-vinculo` | La cotización queda «Facturada», con el número de la factura enlazado y sin «Convertir en factura». |
| `E09-escritorio-aviso-no-se-creo-otra-factura` | Pestaña que quedó abierta antes de emitir: al pulsar «Convertir en factura» sale «No se creó otra factura» y lleva a la cotización. |
| `E10-escritorio-listado-con-factura-vinculada` | Listado: PRO-000002 «Facturada» con su factura enlazada (fila desplegada). |
| `E11` a `E15` | Retenciones, notas de débito, guías, liquidaciones y facturas emitidas: el grupo se llama «Comprobantes emitidos» en menú y cabecera. |
| `M01-movil-listado-cotizaciones`, `M02-movil-menu-comprobantes-emitidos` | Lo mismo en móvil: listado y menú abierto. |
| `M03-movil-nueva-cotizacion`, `M04-movil-editar-cotizacion` | Creación y edición en móvil. |
| `M05-movil-ficha-con-convertir-en-factura` | Ficha de PRO-000005 (Aceptada) con «Convertir en factura». |
| `M06a`, `M06b`, `M06c` | Borrador de factura en móvil, por tramos (PRO-000001): aviso y cliente; líneas conservadas; total 63,62 y «Emitir factura». |
| `M07-movil-factura-emitida` | Factura 001-001-008987113 autorizada (SRI simulado) tras confirmar. |
| `M08-movil-cotizacion-ya-facturada-con-vinculo` | PRO-000005 «Facturada» con el enlace a su factura. |
| `M09-movil-aviso-no-se-creo-otra-factura` | Protección frente a duplicados en móvil. |
| `M10-movil-listado-tras-facturar` | Listado en móvil después de facturar. |

`resultado.json` es la salida del recorrido: 0 errores de consola y 55 comprobaciones aprobadas. Nombra
`M06-movil-borrador-de-factura-con-emitir`, que se sustituyó por los tramos M06a–M06c (la captura entera no era legible). Los dos «fallos» que
registra («mismo total») son un defecto del guion en esa ejecución (leía un texto que no era el total); el guion guardado
aquí ya lee el campo `total`, y el total coincide a la vista en E04/E05 (20,96) y M05/M07–M08 (37,82). No se repitió el
recorrido porque las dos cotizaciones ya quedaron facturadas.

Guiones: `guion-capturas.mjs`, `guion-movil-borrador.mjs` y `semilla-datos-ficticios.py` (las cinco cotizaciones).
