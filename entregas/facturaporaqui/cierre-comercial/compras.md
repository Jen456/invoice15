# Cierre comercial · paquete compras (Compras, Gastos, Importación, Documentos y archivos)

Bitácora del paquete (rama `cc/compras`). Breve: lo que se decidió, lo que se hizo y cómo se comprobó.

## Lectura del código (decisión por criterio)

a = ya existe y funciona (no se toca) · b = brecha de backend, se hace ahora · c = solo interfaz (Codex) · d = pendiente real

### Compras — «Automatizar captura de proveedores, impuestos, inventario y obligaciones pendientes»
- Proveedores: (a) la importación propone el proveedor por RUC y lo crea desde el documento
  (`core/importacion/servicios.py:833` `_crear_proveedor`, `:846` `crear_proveedor_de_documento`; en lote, `:1061` plan con
  `proveedores_nuevos`).
- Impuestos: (a) cálculo por línea y resumen por tarifa en el servidor (`core/pos/compras.py:208` `calcular_linea`, `:281`
  `resumen_por_tarifa`). Protegido (fiscal): no se toca.
- Inventario: (a) `crear_compra` suma stock de las líneas inventariadas con F() y bloquea NC/ND con producto
  (`core/pos/compras.py:731-740`).
- Obligaciones pendientes: (a) cuenta por pagar a crédito y recálculo con retenciones (`core/pos/cuentas_por_pagar.py:141`,
  receptores idempotentes en `core/pos/senales_compras.py`). Datos para precargar la retención: (a)
  `core/pos/compras.py:1133` `datos_sustento_retencion` (la emisión es del paquete comprobantes).
- Listado de compras: (a) 5 consultas con 60 compras, `toJSON` sin consultas por fila (`core/pos/models.py:503`).
- Un solo listado «Documentos de compra» con filtros (manual v12 §2/§10): (c)+(d) reorganización de menú y pantallas;
  el backend de cada bandeja ya existe. No se construye aquí.

### Gastos — «Captura rápida mediante fotografía, comprobante o nota y completar posteriormente»
- (a) Capturas: archivo y/o nota, idempotente por clave, completar como gasto o compra, vincular, descartar, auditado
  (`core/adjuntos/capturas.py:325` `registrar`, `:425` `completar_gasto`, `:451` `completar_compra`, `:467` `vincular`).
- (b) Rendimiento: la API de recibos por completar hace ~4 consultas por recibo (permisos del rol recalculados por fila y
  adjuntos sin precarga; `core/adjuntos/capturas.py:224`, `core/adjuntos/servicios.py:55`). Medido: 171 consultas con 40.

### Importación — «Optimizar carga masiva XML, RIDE y claves de acceso, verificaciones y duplicados»
- Duplicados: (a) un documento por empresa+ambiente+clave con bloqueo y reintento ante carrera
  (`core/importacion/servicios.py:421` `registrar_xml`, `:449` `registrar_clave`); archivo único por empresa+huella
  (`core/importacion/models.py:82`). Verificación en el SRI con reserva y reintentos (`servicios.py:558-657`).
- Carga por partes: (a) límites por lote/petición y procesamiento por tramos con presupuesto de tiempo
  (`core/importacion/limites.py`, `servicios.py:165` `procesar_lote`). El temporizador no se toca.
- (b) Rendimiento: el lote de claves guarda cada entrada con un INSERT propio (`servicios.py:304-333`): 1.005 consultas
  con 500 claves. Las claves ya importadas en la empresa quedan en cola y gastan una vuelta cada una.
- Descarga automática desde el SRI (manual v12 §6/§7): (d) depende de confirmar el mecanismo de acceso admitido por el SRI.

### Documentos y archivos — «Centralizar respaldos, evitar cargas repetidas y garantizar privacidad»
- Privacidad: (a) adjuntos, capturas e importados viven bajo `privado/` (la descarga general no lo entrega:
  `core/security/views/files.py:22`) y salen solo por vistas con empresa activa y permiso
  (`core/adjuntos/views.py:133` `ArchivoAdjunto`, `:298` `ArchivoCaptura`, `core/importacion/views.py:487`
  `DescargarArchivo`); probado entre empresas en `tests/test_adjuntos.py:298`, `tests/test_capturas.py:389`,
  `tests/test_importacion_flujo.py:302`.
- Cargas repetidas: (a) huella SHA-256 por empresa: un adjunto repetido en el mismo documento se rechaza y se avisa dónde más
  está (`core/adjuntos/servicios.py:191`, `:207`); la captura avisa del mismo archivo (`capturas.py:199`); el importado se
  guarda una vez (`servicios.py:80`).
- Centralizar: (a) «Comprobantes de pago» del mes con ZIP (`core/adjuntos/views.py:148`, `:169`).

## Hecho
(se completa al cerrar cada punto)

## Contratos nuevos para Codex
Ninguno por ahora.

## Mediciones
Arnés temporal (no se sube) con datos ficticios en SQLite, `CaptureQueriesContext`:

| Camino | Antes | Después |
|---|---|---|
| Lote de 500 claves | 1.005 consultas, 497 ms | |
| Lote de 50 XML | 1.567 consultas, 980 ms | |
| Repetir los 50 XML (duplicados) | 817 consultas, 575 ms | |
| Plan de incorporación de 50 | 407 consultas, 483 ms | |
| API de recibos por completar (40) | 171 consultas, 160 ms | |
| Listado de compras (60) | 5 consultas, 29 ms | sin cambio |
| Listado de cuentas por pagar (60) | 5 consultas, 35 ms | sin cambio |

## Pendiente real
- Descarga automática desde el SRI: depende del mecanismo de acceso que admita el SRI (decisión externa, manual v12 §6/§7).
- Reorganizar el menú en «Documentos de compra» con un listado común: interfaz (Codex) sobre las APIs existentes.

## Pruebas
(se completa al cerrar)
