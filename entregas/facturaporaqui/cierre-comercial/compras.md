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
- Gastos (recibos por completar): los permisos del rol se leen una vez por petición (`core/adjuntos/servicios.py`
  `_codigos`, cacheado en la petición) y las capacidades del rol se calculan una vez y se cruzan por fila
  (`core/adjuntos/capturas.py` `_capacidades_del_rol`/`capacidades`, que devuelve siempre una copia); el listado precarga
  los adjuntos de cada recibo. Mismo JSON que antes. Beneficia también a «Comprobantes de pago» del mes y a la API de
  adjuntos por documento, que preguntan los mismos permisos. Los recibos completados o vinculados (filtros `completada`,
  `vinculada`, `todas`) leen sus documentos de una vez por tipo (`core/adjuntos/documentos.py` `obtener_varios`,
  `capturas.documentos_de`); un documento que ya no existe o no es de la empresa sigue saliendo con `existe: false`.
- Importación (lote de claves): `crear_lote_de_claves` inserta entradas y eventos por lotes dentro de una transacción
  (regla de `core/contabilidad/lotes.py`: empresa fijada en cada fila, referencias leídas con `objects`) y marca como
  `duplicado` al crear el lote, sin consultar al SRI, la clave que la empresa ya tenía importada con su XML: documento,
  aviso `ya_importada`, comparación con el reporte y evento `duplicado`, igual que al procesarla (solo cambia el texto del
  evento: «no se consulta otra vez» en lugar de «se adjunta el RIDE»; si todas las claves ya estaban, el lote termina al crearse). Una clave que espera su
  XML (`pendiente_xml`) sigue en cola para reintentar. Lo importado por otra empresa no cuenta.
- Importación (lotes e historial): la página y la API de lotes resumen todos los lotes con dos consultas
  (`core/importacion/views.py` `lotes_dicts`, `servicios.reintentables_por_lote`) en lugar de dos por lote; el detalle de un
  lote sigue igual. El plan de incorporación lee la empresa del documento junto con las entradas.
- Compras y Documentos y archivos: sin cambios (ver lectura).

## Contratos nuevos para Codex
Ninguno por ahora.

## Mediciones
Arnés temporal (no se sube) con datos ficticios en SQLite, `CaptureQueriesContext`:

| Camino | Antes | Después |
|---|---|---|
| Lote de 500 claves | 1.005 consultas, 497 ms | 17 consultas, 88-112 ms |
| API de recibos por completar (40) | 171 consultas, 160 ms | 9 consultas, 26-56 ms |
| Recibos vinculados a compras (40, `estado=todas`) | 49 consultas, 90 ms (ya sin el coste de permisos) | 10 consultas, 38 ms |
| API de lotes (25 por página, 26 lotes) | 38 consultas | 14 consultas |
| Página de lotes (26 lotes; tope 100) | 77 consultas | 51 consultas (el resto es la plantilla base) |
| Plan de incorporación de 50 | 407 consultas, 483 ms | 357 consultas, 437 ms |
| Lote de 50 XML | 1.567 consultas, 980 ms | sin cambio (ver nota) |
| Repetir los 50 XML (duplicados) | 817 consultas, 575 ms | sin cambio (ver nota) |
| Listado de compras (60) | 5 consultas, 29 ms | sin cambio (fijado en la revisión con una prueba) |
| Listado de cuentas por pagar (60) | 5 consultas, 35 ms | sin cambio |

Los tiempos varían con la carga de la VM (aloja producción); las consultas son exactas. Nota: el lote de XML cuesta ~31
consultas por archivo (guardar una vez por huella, entrada, documento con sus impuestos, eventos y la comprobación de
referencias de empresa de `TenantModel.save`); ya está acotado (50 archivos y 9 MB por petición) y bajarlo exigiría tocar
`core/tenancy` o el registro del documento: no se toca. Las pruebas fijan que las consultas no crecen con las filas
(`tests/test_cc_compras.py`).

## Pendiente real
- Descarga automática desde el SRI: depende del mecanismo de acceso que admita el SRI (decisión externa, manual v12 §6/§7).
- Reorganizar el menú en «Documentos de compra» con un listado común: interfaz (Codex) sobre las APIs existentes.

Observación fuera de la zona (para el integrador / paquete comprobantes): los XML y RIDE de retenciones y liquidaciones
(`core/comprobantes/models.py:163`, `CompanyPath`) salen por la descarga general de `/media/`, que comprueba la empresa
pero no el permiso del módulo (`core/security/views/files.py:41`). El nombre aleatorio impide adivinar la ruta; no se cambia
aquí porque la regla general la comparten ventas y comprobantes.

## Pruebas
- Nuevas: `tests/test_cc_compras.py` (consultas que no crecen con las filas en recibos, recibos vinculados, lote de claves y
  listado de lotes; capacidades por fila sin alterar las del rol; el Vendedor solo ve lo suyo; aislamiento entre empresas
  en recibos, documentos vinculados, claves ya importadas y lotes; permiso de la API de claves; resumen del listado igual al
  del detalle). SQLite y PostgreSQL.
- Vecinas en SQLite: test_capturas, test_adjuntos, test_importacion_masiva, test_importacion_flujo, test_guarda_importacion,
  test_b0_contratos, test_recorridos_cierre, test_pestanas_envios_json, test_rutas, test_frontend_importacion,
  test_respaldo_exigido, test_importacion_recibidos, test_importacion_verificacion_sri, test_importacion_compras,
  test_compras_revision. `manage.py check` y `makemigrations --check` sin cambios (no hay migraciones).
- PostgreSQL: test_cc_compras, test_zzz_importacion_masiva_concurrencia_pg, test_zz_capturas_concurrencia_pg.

## Revisión
- Revisado el cambio completo (adjuntos e importación): sin huecos de permisos ni de aislamiento, sin doble registro (la
  clave ya importada no crea documento ni consulta al SRI; la verificación posterior del lote solo mira sus propios
  documentos, como antes), sin cambios fiscales ni migraciones. `bulk_create` es seguro aquí: el lote se crea con
  `TenantModel.save` (rechaza otra empresa), las filas llevan la misma empresa y el documento se lee con `objects`.
- El listado de compras «medido en 5 consultas» no tenía prueba que lo fijara: se añade
  `tests/test_cc_compras.py::TestListadoDeCompras` (las consultas no crecen de 2 a 22 compras y no aparece la de otra empresa).
