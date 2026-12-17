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
(se completa a medida que se cierra cada punto)

## Contratos nuevos para Codex

## Mediciones
Consultas por petición, datos ficticios (script de medición temporal, no se sube), n = filas creadas:

| Petición | antes n=6 | antes n=12 | después n=6 | después n=12 |
|---|---|---|---|---|
| Panel GET | 62 | 70 | | |
| Panel gráfico compras/ventas | 28 | 28 | | |
| Reporte ventas | 31 | 55 | | |
| Reporte ganancias (lista) | 31 | 55 | | |
| Reporte CxC / compras / gastos / CxP / resultados | 9 / 5 / 7 / 5 / 10 | igual | | |

## Pendiente real

## Pruebas
