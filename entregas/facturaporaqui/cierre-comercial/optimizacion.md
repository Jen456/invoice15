# Cierre comercial · optimización guiada por la medición con volumen

Base ficticia `fpa_vol_integrado` (VOLUMEN S.A.: 20.000 facturas, 5.000 clientes, 6.471 CxC, 36 meses). «antes» =
73c2523, «integrado» = f510b6e (los ocho paquetes unidos), «optimizado» = esta rama tras los commits de abajo, medido con
`medir_rutas.medir` solo sobre las peticiones tocadas (`rendimiento/opt.json`, `rutas-opt.json`, `opt-memoria.json`;
envoltorio `optimizacion/medir_solo.py`). La máquina no estaba en reposo: la medición «después» completa la hace el
integrador. Herramientas en `/root/invoice15/cierre-comercial/optimizacion/` (cuerpos, perfiles, EXPLAIN).

## Resultado por petición (mediana; ms · consultas)

| petición | antes (73c2523) | integrado | optimizado | respuesta |
|---|---|---|---|---|
| reporte cxc: todo | 73.107 · 12 | 76.254 · 12 | 3.229 · 19 | 23,5 MB |
| reporte cxc: año / mes | 3.745 · 12 / 688 · 12 | 4.191 · 12 / 864 · 12 | 1.481 · 19 / 514 · 19 | 7,8 / 0,7 MB |
| ventas: listado todo | 166.949 · 160.010 | 23.254 · 12 | 6.785 · 19 | 66,9 MB |
| ventas: listado año / mes | 57.489 · 54.106 / 5.145 · 4.946 | 7.672 · 12 / 767 · 12 | 2.580 · 19 / 282 · 19 | 22,6 / 2,1 MB |
| reporte ventas: todo | 89.108 · 79.466 | 22.986 · 12 | 6.507 · 19 | 67,8 MB |
| reporte ventas: año / mes | 29.118 · 26.834 / 2.666 · 2.466 | 7.854 · 12 / 785 · 12 | 2.814 · 19 / 299 · 19 | 22,9 / 2,1 MB |
| cxc: listado todo | 7.202 · 12 | 8.849 · 12 | 2.853 · 19 | 23,4 MB |
| cxc: listado año / mes | 2.383 · 12 / 213 · 12 | 2.638 · 12 / 266 · 12 | 1.080 · 19 / 122 · 19 | 7,7 / 0,7 MB |
| notas de crédito: listado todo / año | 15.113 · 13.010 / 5.368 · 4.547 | 2.655 · 12 / 574 · 12 | 658 · 23 / 289 · 23 | 5,5 / 1,9 MB |
| revisión tributaria: api / pantalla | 4.029 · 2.517 / 4.448 · 2.570 | 4.198 · 2.516 / 4.510 · 2.532 | 1.004 · 49 / 1.378 · 65 | 1,4 MB |
| GET /tributario/revision/ · api/revision/ | 4.546 · 2.785 / 4.066 · 2.732 | 6.253 · 2.747 / 5.097 · 2.731 | 1.334 · 62 / 1.030 · 46 | 1,6 MB |
| tributario: empresas (api) · GET /tributario/empresas/ | 4.047 · 2.518 / 4.187 · 2.786 | 4.301 · 2.522 / 5.455 · 2.753 | 1.136 · 55 / 1.060 · 68 | — |
| GET /contabilidad/api/inicio/ | — | 5.014 · 2.736 | 904 · 51 | — |
| inventario: api / pantalla a fecha | 9.086 · 21 / 9.522 · 74 | 9.655 · 21 / 10.020 · 37 | 3.084 · 21 / 2.921 · 37 | 0,5 MB |
| exportar: inventario xlsx · GET …/inventario/exportar/ | 9.343 · 21 / 9.445 · 21 | 10.290 · 21 / 10.768 · 21 | 3.361 · 21 / 3.288 · 21 | — |
| kardex: pantalla / api / xlsx de un producto | 1.734 · 78 / 1.005 · 24 / 2.182 · 22 | 1.908 · 41 / 1.055 · 24 / 2.358 · 22 | 1.084 · 41 / 391 · 24 / 1.647 · 22 | — |
| GET /pos/product/export/excel/ | 2.058 · 2.017 | 2.414 · 2.017 | 500 · 6 | — |
| GET /reports/earnings/ | 1.966 · 2.077 | 2.259 · 2.040 | 335 · 29 | — |

Memoria pico (RSS, `medir_memoria.py`, integrado → optimizado): ventas: listado todo +606 → +272 MB; reporte ventas:
todo +608 → +275 MB; exportar: inventario xlsx +390 → +94 MB; kardex xlsx +40 → +32 MB.

Las consultas de los listados suben de 12 a 19 (23 en notas de crédito) y quedan CONSTANTES: son las precargas de empresa,
cliente, usuario, grupos, vendedor y numeración (una por relación, no por fila).

## Causas raíz y arreglos (por impacto)

| causa raíz | arreglo | commit |
|---|---|---|
| Reporte de CxC por alcance: filtros sobre subconsultas correlacionadas → el planificador estimaba 3 filas (reales 6.471) y unía cliente y usuarios con bucles anidados sobre recorridos completos (68 s en una consulta) | `cxc.listado` une solo la factura; empresa, cliente, usuario, vendedor y numeración van con `prefetch_related` | fcb35fd |
| Listados y reportes de ventas, CxC y notas de crédito: `select_related` de 8 relaciones crea 8 instancias por fila (160.000 con 20.000 facturas; señales post_init de django_cleanup por cada una) y cada fila rehace el JSON de la misma empresa, cliente y vendedor | `listados.RELACIONES_FACTURA` con `prefetch_related` (una instancia por objeto distinto), `toJSON(memo)` (`models.json_de`: el JSON de cada relación una vez por respuesta) y `defer('xml_signed')` (toJSON ya lo excluía; en producción es el campo más pesado) | fcb35fd |
| Cuentas vencidas de la revisión tributaria (también inicio contable y vista de empresas): `saldo_actual()` por cuenta (2.248 consultas) | suma de abonos vigentes anotada (`cxc.abonado_vigente()`, la misma de `cxc.listado`) y el mismo redondeo de `saldo_actual` | 719dcaa |
| Respaldos del mes: `documento()` de la CxC de cada cobro leía su nota de débito (437 consultas) | `select_related('ctas_collect__nota_debito')` | 719dcaa |
| Exportación de productos y selector de productos de los reportes: categoría por producto (2.011 consultas) | `select_related('category')` | 719dcaa |
| Kárdex (`kardex.cargar`): una instancia de línea y otra de venta completa por línea vendida (55.000) | `values_list` + `iterator` en líneas de venta; `only` + `iterator` en las de notas de crédito. Cálculo intacto | b47ac65, 596a3c6 |
| Listados por mes recorrían toda la tabla | índices `(company_id, date_joined)` (abajo) | 2827738 |

Equivalencia: cuerpo de cada respuesta guardado ANTES y DESPUÉS con la misma petición (`optimizacion/cuerpos.py`, carpetas
`antes/`, `despues1/`, `despues2/`; las de inventario y kárdex «antes» con el checkout f510b6e) y comparado con
`comparar_cuerpos.py`: los JSON son idénticos byte a byte (incluidos los de 67 MB); en HTML solo cambian el token CSRF, la
clave de idempotencia del formulario y la hora del pie; en los xlsx solo `docProps/core.xml` (fecha de creación).

Pruebas: `tests/test_cc_optimizacion.py` (consultas iguales con 3 y con 30 filas en listado y reporte de ventas y de CxC,
cuentas vencidas, exportación y selector de productos y kárdex; misma respuesta que el `toJSON` de siempre; paginación;
aislamiento entre empresas con la paginación).

## Índices (pos 0040_cc_indices_fechas, solo AddIndex)

EXPLAIN ANALYZE sobre `fpa_vol_integrado` (listado de noviembre 2026, caché caliente), antes → con la migración aplicada:

| índice | tabla (filas) | antes | después |
|---|---|---|---|
| `venta_registro` (company, date_joined) | pos_sale (20.500) | Seq Scan, 5,1 ms | Bitmap Index Scan, 0,5 ms |
| `compra_registro` | pos_purchase (≈5.000) | Seq Scan, 1,05 ms | Bitmap Index Scan, 0,36 ms |
| `cxc_registro` | pos_ctascollect (6.471) | Seq Scan, 0,87 ms | Bitmap Index Scan, 0,21 ms |

No se crearon en pos_creditnote, pos_expenses ni pos_debtspay: su recorrido completo tarda < 0,25 ms con el volumen.

## Contrato nuevo para Codex: paginación opcional de listados

Listado de ventas (`POST /pos/sale/admin/`, `action=search`), reporte de ventas (`POST /reports/sale/`,
`action=search_report`), listado de CxC (`POST /pos/ctas/collect/`, `action=search`) y reporte de CxC
(`POST /reports/ctas/collect/`, `action=search_report`):

- Sin `pagina`: la respuesta de siempre (lista completa). Nada cambia para las pantallas actuales.
- Con `pagina` (desde 1) y `por_pagina` (1 a 500, por defecto 100), mismos filtros: `{"filas": [...], "paginacion":
  {"pagina", "por_pagina", "total", "paginas"}}` (el formato de `core/contabilidad/paginacion.py`). Las filas son las del
  listado completo en el mismo orden; el listado de ventas y el reporte con alcance «todos», que no fijan orden, se
  paginan por `id` (sin orden, las páginas de PostgreSQL podían repetir u omitir filas). Una página tras la última llega
  vacía; un valor no válido → `{"error": "…"}`.
- Búsqueda y orden de la tabla siguen en el navegador: con páginas en servidor, buscar u ordenar sobre todo exige
  pedirlo al servidor (no incluido) o limitar la búsqueda a la página. Lo decide la pantalla.

## Propuestas de configuración de PostgreSQL (para la publicación; no aplicadas: servidor compartido)

- `work_mem` (hoy 4 MB): los ordenamientos del reporte de ventas «todo» (22,7 MB) y de CxC (7,6 MB) se van a disco
  (`Sort Method: external merge Disk`). Propuesta: `ALTER ROLE <rol de la aplicación> SET work_mem = '32MB'` (por rol, no
  global). Ganancia esperada pequeña frente a lo ya corregido.
- Sin evidencia para tocar `random_page_cost`, `shared_buffers` ni estadísticas: la mala estimación del reporte de CxC
  venía de filtrar por subconsultas correlacionadas (no la arreglan las estadísticas) y ya está corregida en el código.

## Lo que sigue lento (pendiente real)

- Ventas y reporte de ventas «todo» (6,5–6,8 s, 67 MB, +272 MB de memoria) y CxC «todo» (≈3 s, 23 MB): el tiempo restante
  es armar y serializar 20.000 filas de ≈3,3 KB (la empresa completa va en cada fila). Baja solo cuando la pantalla use la
  paginación de arriba (Codex) o se aligere el JSON de cada fila (cambia el contrato de las pantallas).
- Inventario a fecha y su exportación (≈3 s): el kárdex completo se recalcula en Python; las líneas de compras siguen con
  instancias (`numero_comprobante` es un método). Es del Complemento Contable (piloto pendiente de validación): no se tocó
  el cálculo.
- Revisión tributaria (≈1–1,4 s): construye una observación por cuenta vencida (2.248, 1,4 MB); ya sin consultas por fila.
- Clientes (1,3 s, 3,2 MB) y compras «todo» (1,2 s, 8,2 MB): sin consultas por fila; no se tocaron (no son decenas de MB).

## Revisión de la optimización

- Corregido: `listados.pagina` paginaba con LIMIT/OFFSET consultas sin ORDER BY (listado de ventas, reporte de ventas
  «todos»): en PostgreSQL las páginas no eran estables. Ahora, si la consulta no fija orden, la página va por `id`; sin
  `pagina` la respuesta no cambia. Prueba: `test_la_pagina_de_un_listado_sin_orden_propio_se_pide_ordenada_por_id`.
- Revisado sin hallazgos: filtro por empresa (las precargas van por `all_companies`, el gestor base, igual que el JOIN de
  antes; las subconsultas se correlacionan con la fila ya filtrada), redondeo de las cuentas vencidas (`saldo_actual`),
  kárdex (mismos campos; el iterador se consume dentro de `cargar`), índices (los usan los listados de ventas, compras y
  CxC por fecha de registro) y nada fiscal tocado.
- Equivalencia comprobada aparte (`cierre-comercial/revision-opt/`, checkout 1681197 contra el actual, `fpa_vol_integrado`):
  reporte de CxC del año con alcance «todos» 3.451 ms · 13 q → 1.761 ms · 20 q; listado de ventas del año
  6.805 ms · 12 q → 2.285 ms · 19 q; notas de crédito del año 533 ms · 12 q → 271 ms · 23 q; revisión tributaria (api,
  noviembre) 3.982 ms · 2.516 q → 1.071 ms · 49 q. Los cuatro cuerpos son idénticos byte a byte.
