# Cierre comercial — paquete inicio-reportes (backend)

Rama `cc/inicio-reportes` (desde `fase/cierre-comercial`). Zona: `core/dashboard`, `core/reports`.

## Lectura inicial (decisión por criterio)

a = ya existe y funciona · b = brecha de backend, se hace · c = solo interfaz (Codex) · d = pendiente real

### Inicio — «Indicadores útiles, accesos rápidos, pendientes y alertas relevantes»
| Punto | Dec. | Evidencia |
|---|---|---|
| Datos del panel acotados a la empresa activa | a | `TenantManager` (core/tenancy/models_base.py:27); tests/test_panel_empresa_activa.py |
| Gráfico «Ventas» suma toda venta (rechazadas, sin autorizar, pruebas): un intento rechazado y su reemisión cuentan dos veces | b | core/dashboard/views.py:41 (manual v12 §7: «solo la autorizada debe sumar») |
| Gráfico: 24 consultas (una por mes y serie) y sin filtro de año | b | core/dashboard/views.py:40-48 |
| Indicadores (ventas autorizadas del mes, saldos por cobrar/pagar, vencidos) no existen: solo conteos de catálogo | b | core/dashboard/views.py:60-63 |
| Pendientes: comprobantes sin autorizar o rechazados, documentos importados por revisar, productos sin existencias | b | `Sale.status` (core/pos/choices.py:95); `DocumentoImportado.estado_revision` (core/importacion/models.py) |
| Firma electrónica por vencer | b (si alcanza) | solo se comprueba al firmar (core/pos/utilities/firma.py:52) |
| Suscripción por vencer | a | aviso de cabecera (core/suscripciones/context_processors.py:5) |
| Últimos comprobantes: 2 consultas por fila (cliente y usuario) | b | templates/vtc_dashboard.html:151 |
| Número completo y estado SRI en últimos comprobantes; accesos rápidos; conteos en segundo plano; selector de año | c | plantilla vtc_dashboard.html |
| Alerta de «stock bajo» con umbral | d | no existe campo de mínimo por producto: hay que decidir el umbral (se ofrece «sin existencias») |

### Reportes — «Filtros rápidos, exportaciones, información resumida y detallada, identificación de resultados provisionales»
| Punto | Dec. | Evidencia |
|---|---|---|
| Filtros: rango de fechas + alcance (declarables, no autorizados, pruebas, todos) | a | core/reports/forms.py; core/pos/consultas.py ALCANCES |
| Atajos de periodo (este mes, mes anterior, año) | c | solo interfaz: el servidor ya recibe start_date/end_date |
| Resumen (Resultados, totales de compras) y detalle (listados) | a | results_report/views.py; purchase_report acción `totales` |
| Marca de resultado provisional | b | ningún reporte la devuelve |
| Exportación: solo DataTables en el navegador sobre el JSON completo | b | static/*/js/report.js (`excelHtml5`); se añade CSV en flujo desde el servidor |
| Reporte de ventas: 4 consultas por fila (grupos del cliente y del empleado) | b | Sale.toJSON → User.toJSON (`groups`) |
| Reporte de ganancias: 4 consultas por producto (categoría y promoción ×3) | b | Product.toJSON; el JS usa 5 campos |

## Hecho

### Inicio (core/dashboard/resumen.py, core/dashboard/views.py)
- Gráfico compras/ventas: «Ventas» = facturas autorizadas en producción − sus notas de crédito, por mes de la fecha
  efectiva de emisión (mismo criterio que Resultados «declarables»). Antes sumaba rechazadas, sin autorizar y de pruebas:
  un intento rechazado y su reemisión contaban dos veces. «Compras» sin cambio de criterio. Parámetro `anio`.
  3 consultas agregadas en lugar de 24.
- Acción `resumen` (nueva): indicadores (ventas del mes, por cobrar, por pagar, vencidos), pendientes (facturas sin
  autorizar o rechazadas con las 5 más recientes; documentos importados por revisar) y alertas (productos inventariados
  sin existencias; firma electrónica vencida, ilegible o por vencer en 30 días). Cada bloque solo si el rol tiene el
  permiso de la pantalla a la que enlaza. Consultas agregadas y constantes (13), acotadas a la empresa activa.
- Firma: se lee el .p12 con la misma `cargar_p12` que firma (solo lectura) y la fecha se guarda en caché 12 h por
  empresa y nombre de archivo.
- Últimos comprobantes: `select_related('client__user')` (antes 2 consultas por fila).

### Reportes (core/reports/provisional.py, core/reports/exportar.py, core/reports/views/*)
- Acción `avisos` en Ventas, Cuentas por cobrar, Resultados y Compras: marca de resultado provisional con sus motivos.
- Exportación CSV de Ventas desde el servidor, en flujo (`iterator(chunk_size=500)`), con el contexto de la empresa
  reabierto dentro del generador (el middleware ya lo cerró cuando se consume la respuesta), celdas protegidas contra
  fórmulas (`texto_seguro`) y el mismo formato que los libros tributarios (;, UTF-8 con BOM).
- Reporte de ventas: grupos del cliente y del empleado precargados (antes 4 consultas por fila).
- Reporte de ganancias: filas solo con lo que muestra la tabla (antes `Product.toJSON` consultaba categoría y 3 veces la
  promoción por producto).

## Contratos nuevos para Codex
Todas las acciones POST llevan CSRF, como las existentes. Importes como texto con 2 decimales.

1. `POST /dashboard/` `action=resumen` — permiso: rol de la empresa activa (403 `{"error": "Sin permiso"}` para
   clientes o sin rol). Respuesta:
   ```
   {"fecha": "AAAA-MM-DD", "provisional": bool,
    "indicadores": {
      "ventas_mes": {"desde", "hasta", "total": "0.00", "facturas": n, "notas_credito": "0.00",
                     "provisional": bool, "motivos": [{"codigo", "texto", "cantidad"}]},      // view_sale
      "por_cobrar": {"saldo", "cantidad", "vencido", "vencidas", "url"},                     // view_ctas_collect
      "por_pagar":  {"saldo", "cantidad", "vencido", "vencidas", "url"}},                    // view_debts_pay
    "pendientes": [
      {"codigo": "comprobantes_sin_autorizar", "texto", "cantidad", "url",                  // view_sale
       "por_estado": [{"id", "name", "cantidad"}],
       "detalle": [{"id", "numero", "cliente", "fecha", "total", "estado": {"id", "name"}}]},   // máx. 5
      {"codigo": "documentos_por_revisar", "texto", "cantidad", "url"}],                     // view_documentoimportado
    "alertas": [
      {"codigo": "productos_sin_existencias", "nivel": "aviso", "texto", "cantidad", "url"},  // view_product
      {"codigo": "firma_por_vencer", "nivel": "aviso", "texto", "vence", "dias"},           // add_sale o change_company
      {"codigo": "firma_no_utilizable", "nivel": "error", "texto", "vence": null, "dias": null}]}
   ```
   `firma_no_utilizable` lleva `vence` y `dias` (negativos) cuando la firma venció mientras su fecha seguía en caché.
   `por_cobrar` y `por_pagar` suman todas las cuentas abiertas, como la pantalla a la que enlazan (incluidas las de
   ventas de pruebas o sin autorizar); no son el reporte de CxC con alcance «declarables».
   Un bloque sin permiso no aparece; pendientes y alertas sin casos se omiten. Error interno: `{"error": "..."}`.
2. `POST /dashboard/` `action=get_graph_purchase_vs_sale` — nuevo parámetro opcional `anio` (AAAA, 2000–2100; por
   defecto el actual). Misma respuesta `[{"name": "Ventas", "data": [12]}, {"name": "Compras", "data": [12]}]`;
   400 `{"error": "Año no válido"}`. Cambio de criterio de «Ventas» (ver Hecho): conviene rotularlo «Ventas autorizadas».
3. `POST /reports/sale/`, `/reports/ctas/collect/`, `/reports/results/` `action=avisos` con los mismos filtros que
   `search_report` (`start_date`, `end_date`, `alcance`); `POST /reports/purchase/` `action=avisos` con `start_date`,
   `end_date`, `fecha` (registro|emision). Permiso: el del reporte. Respuesta
   `{"provisional": bool, "motivos": [{"codigo", "texto", "cantidad"}]}`; códigos `alcance`, `pendientes_sri`,
   `fecha_incompleta`, `compras_incompletas`. Alcance inválido: `{"error": "Elige qué comprobantes mostrar."}`.
   `pendientes_sri` y `fecha_incompleta` cuentan las facturas por su fecha efectiva de emisión (la del reporte).
4. `GET /reports/sale/?exportar=csv&start_date=AAAA-MM-DD&end_date=AAAA-MM-DD&alcance=declarables` — descarga
   `ventas_<alcance>.csv` (columnas: Número, Fecha de emisión, Origen de la fecha, Cliente, Identificación, Subtotal 0%,
   Subtotal con IVA, Descuento, IVA, Total, Estado SRI, Ambiente, Clave de acceso). Sin permiso del reporte: redirección
   como la página; alcance o fecha no válidos: 400 JSON. Un enlace basta (no hace falta JS).
5. `POST /reports/earnings/` `search_report`: cada fila es ahora `{"id", "name", "code", "full_name",
   "category": {"id", "name"}, "price", "pvp", "benefit"}` (el JS actual solo usa esos campos).

## Mediciones
Consultas por petición, datos ficticios (script de medición temporal, no se sube), n = filas creadas:

| Petición | antes n=6 | antes n=12 | después n=6 | después n=12 |
|---|---|---|---|---|
| Panel GET | 62 | 70 | 50 | 50 |
| Panel gráfico compras/ventas | 28 | 28 | 7 | 7 |
| Panel resumen (nuevo) | — | — | 13 | 13 |
| Reporte ventas | 31 | 55 | 9 | 9 |
| Reporte ganancias (lista) | 31 | 55 | 7 | 7 |
| Reporte CxC / compras / gastos / CxP / resultados | 9 / 5 / 7 / 5 / 10 | igual | igual | igual |

Las 50 del panel GET son en su mayoría de procesadores de contexto y menú (fuera de esta zona).

## Pendiente real
- Umbral de «stock bajo» (decisión externa): no hay mínimo por producto; el panel avisa de productos sin existencias.
- Estado de la descarga automática del SRI en el panel (manual v12 §7): falta confirmar el mecanismo de acceso.
- Pantalla (Codex): tarjetas del resumen, número completo y estado SRI en últimos comprobantes, accesos rápidos (Nueva
  factura, Nueva proforma, Registrar compra), conteos de catálogo en segundo plano, selector de año, aviso de
  provisional en los reportes, botón «Exportar CSV» y atajos de periodo.
- Exportación CSV en servidor de CxC, compras, gastos y CxP: no hecha (siguen con la exportación del navegador);
  `core/reports/exportar.respuesta_csv` sirve tal cual para añadirlas.

## Pruebas
- Nuevas: tests/test_cc_inicio.py (11), tests/test_cc_reportes.py (11): camino feliz, permisos por bloque y por
  reporte, aislamiento entre empresas, protección contra fórmulas y consultas constantes.
- SQLite: nuevas + vecinas (test_resultados_signo_compras, test_panel_empresa_activa, test_seguridad,
  test_sin_empresa_activa, test_suscripciones, test_reportes_declarables, test_escape_listados, test_estaticos_compras,
  test_cuentas_por_pagar, test_compras_antiguas, test_gastos_medio_pago): todas pasan.
- PostgreSQL: tests/test_cc_inicio.py y tests/test_cc_reportes.py, 22 pasan. `manage.py check` y
  `makemigrations --check` sin cambios (no hay migraciones en este paquete).

## Revisión
Sin huecos de permisos ni de aislamiento, sin cambios fiscales ni de pilotos, sin migraciones. Corregido:
- Firma vencida mientras su fecha seguía en caché (hasta 12 h): salía «por vencer» con días negativos; ahora
  `firma_no_utilizable`.
- `pendientes_sri` contaba por fecha de registro y el reporte ubica por fecha efectiva de emisión: una factura
  registrada un mes y emitida el siguiente marcaba como provisional el periodo equivocado.
- CSV de ventas con una fecha mal escrita: error 500; ahora 400 JSON.
- Pruebas añadidas (25 en total, pasan en SQLite y PostgreSQL): un mes con ventas de días distintos se agrupa en una sola cifra y resta sus notas de
  crédito (la resta no estaba probada), firma vencida con fecha en caché, pendiente por fecha de emisión y fecha no
  válida en el CSV.
- Precisión: el gráfico antes hacía 24 consultas en total (una por mes y serie), no 24 por mes y serie.
