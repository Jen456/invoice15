# Cierre comercial · índice y estado

Encargo de la propietaria del 17/12/2026 sobre el alcance aprobado (`FacturaPorAqui_Mejoras_Cotizaciones_2026-12-14.pdf`):
completar el backend, optimizar cada módulo, comprobar los recorridos entre módulos y preparar la salida a producción.

- Rama `fase/cierre-comercial`. **Código definitivo: `18b1a51`** (`18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`). Los commits posteriores solo
  añaden documentación en `entregas/` (`git diff --stat 18b1a51 fase/cierre-comercial -- . ':!entregas'` sale vacío).
- Qué corrió sobre qué commit: la suite SQLite completa, sobre `3b84336`, `9a333d5` y `18b1a51`; la suite PostgreSQL
  completa, sobre `3b84336` (4.510 aprobadas y 2 fallidas, las dos por defecto de la prueba, corregidas en `18b1a51`); el
  ensayo de migraciones completo, el respaldo real y la prueba de restauración, con `18b1a51`; el recorrido en navegador,
  sobre `9a333d5`. De `3b84336` a `18b1a51` solo cambian `static/js/functions.js` (aviso «Sin respuesta del servidor» con
  «Reintentar») y tres archivos de `tests/`, sin Python de la aplicación, migraciones ni despliegue: ver «Suites
  definitivas» y «Después de la suite PostgreSQL completa» más abajo.
- **Publicado el 20/12/2026 a las 02:54 UTC** (19/12, 21:54 de Ecuador) con la autorización expresa de SuproHosting:
  producción atiende `18b1a51` y `plataforma` contiene esta rama. Registro en [publicacion.md](publicacion.md).
- Frente a producción (sin `entregas/`): 342 archivos (228 nuevos y 114 modificados), 77.670 líneas añadidas y 548 quitadas, en 354 commits.
- Contratos nuevos para las pantallas (Codex): [../CONTRATOS-CODEX-CIERRE-COMERCIAL.md](../CONTRATOS-CODEX-CIERRE-COMERCIAL.md).

## Tabla de cierre

| Módulo | Corregido | Optimizado | Probado | Publicado | Pendiente real |
|---|---|---|---|---|---|
| Inicio | El gráfico «Ventas» ya no cuenta rechazadas, sin autorizar ni de pruebas, y resta las notas de crédito. Nuevo resumen con indicadores, pendientes y alertas (`POST /dashboard/ action=resumen`, `GET /contabilidad/api/inicio/`) | Panel de 91 a 34 consultas (121 → 60 ms); gráfico de 28 a 7 | `test_cc_inicio.py`, navegador | Sí, 20/12/2026 | Pintar las tarjetas y accesos rápidos (Codex). Umbral de «stock bajo» (decisión) |
| Empresa y configuración | Sin defectos | Aviso «Configura tu facturación» y «Locales y puntos» leen las secuencias una sola vez | `test_cc_menu_consultas.py`, navegador | Sí, 20/12/2026 | Abrir Numeración fuera del piloto (protegido). Simplificar la pantalla inicial (Codex) |
| Usuarios y permisos | Un Administrador ya no puede cambiar la clave del Propietario, bajarle el rol ni quitarlo; la empresa no puede quedarse sin Propietario | Menú del rol: de ~28 consultas por página a 2 | `test_cc_usuarios_propietario.py` | Sí, 20/12/2026 | Permisos por punto de emisión al consultar (decisión pendiente; al emitir ya se valida) |
| Clientes y proveedores | Duplicados por identificación normalizada con «usar el existente»; el perfil del portal ya no crea un cliente vacío; alta de cliente desde la cotización | Listado de clientes: 15.019 → 11 consultas (15,0 → 1,4 s) | `test_cc_ventas_duplicados.py`, `test_cc_ventas_cliente_en_cotizacion.py` | Sí, 20/12/2026 | Botones «Usar el existente» y «Nuevo cliente» en cotización (Codex). Clientes compartidos sigue en piloto |
| Cotizaciones | Dentro de «Comprobantes emitidos»; convertir repetido responde con la factura existente | Buscadores de producto y cliente con consultas fijas (7 y 8) | `test_cotizaciones_en_comprobantes.py`, recorrido 1, navegador | Sí, 20/12/2026 | Prefijo PRO-/COT-, textos «Proforma» en PDF y correo (decisión) |
| Facturación | Una sola factura ante doble clic, envíos simultáneos y reintento por pérdida de conexión (clave del envío; aviso «Sin respuesta del servidor» con «Reintentar», que repite la misma petición); reintento con cupo agotado ya no da 403 | «Facturas emitidas» ver todo: 167 s → 6,8 s (160.010 → 19 consultas); productos 11,9 s → 0,2 s | `test_cc_clave_envio.py`, carrera real en PostgreSQL, recorridos 1 y 4, navegador (doble envío y corte de conexión: 3 envíos, 1 factura) | Sí, 20/12/2026 | Paginación en la pantalla (servidor listo; Codex). Selector «incluye/no incluye IVA» (contradice el contrato vigente) |
| Comprobantes electrónicos | Reenvío por correo en retención, liquidación, nota de débito y guía; causa del error del SRI visible; filtros en servidor | Listados sin leer el XML firmado de cada fila | `test_cc_comprobantes.py`, navegador | Sí, 20/12/2026 | «Corregir y reenviar» un devuelto (toca secuenciales: protegido). Formulario de filtros (Codex) |
| Notas de crédito y débito | Una sola nota ante doble clic, envíos simultáneos y reintento por pérdida de conexión (NC y ND); borrado doble de NC ya no descuenta dos veces; causa del error | Listado NC: 13.010 → 23 consultas (15,1 → 0,7 s) | `test_cc_clave_envio.py`, carrera real en PostgreSQL, recorrido 5, navegador (corte de conexión: 2 envíos, 1 nota de crédito) | Sí, 20/12/2026 | NC como ajuste económico sin reingreso y devolución de dinero (decisión contable) |
| Retenciones y liquidaciones | La retención propone los códigos de la última al mismo proveedor; repetido ya se rechazaba (confirmado) | — | `test_cc_precarga.py`, recorrido 2 | Sí, 20/12/2026 | Ninguno |
| Guías de remisión | Trae transportista y placa de la última guía; doble envío parcial = una sola guía | — | `test_cc_precarga.py`, `test_cc_clave_envio.py`, navegador | Sí, 20/12/2026 | Ninguno |
| Compras | Compra repetida rechazada (confirmado) | Listado en 5 consultas | `test_cc_compras.py`, recorridos 2 y 3 | Sí, 20/12/2026 | Listado único «Documentos de compra» (Codex) |
| Gastos | Doble envío = un solo gasto | Recibos por completar: 49 → 10 consultas con 40 recibos | `test_cc_compras.py`, `test_cc_clave_envio.py` | Sí, 20/12/2026 | Ninguno |
| Importación | Clave ya importada queda como «duplicado» sin volver a consultar al SRI | Lote de 500 claves: 1.005 → 17 consultas | `test_cc_compras.py`, recorrido 6 | Sí, 20/12/2026 | Descarga automática desde el SRI (falta confirmar el mecanismo que admite el SRI) |
| Inventario y almacén | Ajuste de stock rechaza negativos | Inventario a fecha: 9,8 → 2,8 s; exportación XLSX: +390 → +94 MB de memoria | `test_cc_inventario_cartera.py`, recorridos 3 y 4 | Sí, 20/12/2026 | Varios almacenes y traslados: módulo que no existe (decisión de alcance). Kardex valorado sigue en piloto |
| Cuentas por cobrar | Resumen de vencimientos por antigüedad; días vencidos por fila | Listado ver todo: 7,2 → 2,8 s; índice parcial por vencimiento | `test_cc_inventario_cartera.py`, PostgreSQL, recorrido 1 | Sí, 20/12/2026 | Anticipos de clientes (decisión contable). Paginación en pantalla (Codex) |
| Cuentas por pagar | Pago idempotente (doble clic = un pago); vencimientos | Resumen en una consulta indexada | `test_cc_inventario_cartera.py`, recorrido 2 | Sí, 20/12/2026 | Anticipos a proveedores (decisión contable) |
| Caja y bancos | — | — | — | — | Módulo que no existe: cuentas, caja y conciliación esperan muestras de extractos (decisión D6). No bloquea el resto |
| Contabilidad | Apertura: orden de bloqueos, permisos del histórico, capacidades con sustituta en curso | `GET /contabilidad/api/inicio/` 883 ms, 51 consultas | `test_cc_contabilidad.py`, 20 archivos de PostgreSQL | Sí, 20/12/2026 | Asientos automáticos (espera al contador: apagado). Estados financieros (D5), cierre de mes (decisión 8), pantalla «Corregir apertura» (Codex) |
| Tributario | Conciliación documental en la revisión del mes; 104, 103 y ATS marcan «provisional» con sus motivos | Revisión: 4,5 → 1,2 s (2.785 → 62 consultas); 104: 2,4 → 0,8 s | `test_cc_tributario.py`, `test_cc_conciliacion.py`, recorrido 6 | Sí, 20/12/2026 | Formulario 101 (reglas sin validar), estados Preparado/Validado/Presentado (decisión), Supercias (no existe) |
| Reportes | Aviso de resultado provisional; CSV de ventas desde el servidor | Ventas todo: 89 → 7 s; ganancias: 11 s → 0,13 s | `test_cc_reportes.py` | Sí, 20/12/2026 | Botón CSV, aviso y atajos de período en pantalla (Codex) |
| Suscripciones | Solicitud de factura una sola vez por pago; activación manual sin duplicar períodos | — | `test_cc_suscripciones.py`, recorrido 7 | Sí, 20/12/2026 | Emitir la factura de la suscripción desde la plataforma (decisión D8) |
| Documentos y archivos | Sin defectos | Permisos leídos una vez por petición | `test_cc_compras.py` | Sí, 20/12/2026 | Los XML y RIDE por `/media/` comprueban empresa, no permiso del módulo (decisión) |
| Otros: acceso, seguridad y multiempresa | Sin defectos | Menú armado una vez por petición | Suite completa | Sí, 20/12/2026 | Caducidad del enlace de recuperación de clave (decisión) |
| Otros: sitio público | Sin cambios | — | — | — | Formulario de contacto real (decisión: destino y privacidad) |

«Probado» nombra la prueba propia del módulo; además, todo pasa por las dos suites completas de abajo.

## Rendimiento (antes `73c2523` → después `764414a`, misma siembra de volumen)

Empresa ficticia «VOLUMEN S.A.» en PostgreSQL 16 con seguridad por filas, 297 peticiones comunes medidas en las dos
versiones (324 en la nueva; ninguna con error 500). Los commits posteriores a `764414a` no tocan estas rutas.

| Medida | Antes | Después |
|---|---|---|
| Tiempo total de las 297 peticiones | 644,9 s | 96,6 s |
| Mediana | 167 ms | 114 ms |
| Percentil 90 | 4.047 ms | 1.098 ms |
| Petición más lenta | 166.949 ms | 6.964 ms |
| Peticiones de más de 5 s | 18 | 2 |
| Peticiones de más de 1 s | 49 | 30 |
| Peticiones de menos de 100 ms | 75 | 120 |
| Consultas SQL en total | 417.229 | 6.077 |

| Ruta | Antes | Después |
|---|---|---|
| «Facturas emitidas», ver todo | 166,9 s · 160.010 consultas | 6,8 s · 19 consultas |
| Reporte de ventas, todo | 89,1 s · 79.466 consultas | 7,0 s · 19 consultas |
| Reporte de cuentas por cobrar, todo | 73,1 s | 3,4 s |
| «Facturas emitidas», año | 57,5 s | 2,3 s |
| Notas de crédito, ver todo | 15,1 s · 13.010 consultas | 0,7 s · 23 consultas |
| Clientes, listado | 15,0 s · 15.019 consultas | 1,4 s · 11 consultas |
| Productos, listado | 11,9 s · 8.051 consultas | 0,2 s · 7 consultas |
| Reporte de ganancias | 11,0 s | 0,13 s |
| Inventario a una fecha | 9,8 s | 2,8 s |
| Cuentas por cobrar, ver todo | 7,2 s | 2,8 s |
| Revisión tributaria del mes | 4,5 s · 2.785 consultas | 1,2 s · 62 consultas |
| Formulario 104, pantalla | 2,4 s | 0,8 s |
| Exportar productos a Excel | 2,1 s · 2.017 consultas | 0,5 s · 6 consultas |
| Inicio (`/dashboard/`) | 121 ms · 91 consultas | 60 ms · 34 consultas |

Memoria (aumento del proceso al atender la petición): «Facturas emitidas» ver todo +517 → +273 MB; reporte de ventas
todo +520 → +275 MB; exportar inventario a Excel +390 → +94 MB.

Sigue lento con mucho volumen y por qué: «ver todo» de ventas (≈6,8 s) y de cuentas por cobrar (≈3 s) traen todas las
filas a la pantalla; el servidor ya pagina (`pagina`/`por_pagina`, ver contratos) y falta conectarlo en la pantalla.
Inventario a una fecha (≈2,8 s) recorre el kardex completo. Propuesta sin aplicar: `work_mem = '32MB'` para el rol de
la aplicación. Detalle en [optimizacion.md](optimizacion.md).

## Suites definitivas

| Suite | Commit | Resultado | Duración |
|---|---|---|---|
| SQLite completa | `3b84336` | 4.279 aprobadas, 233 omitidas (solo PostgreSQL), 0 fallos | 1 h 01 min |
| SQLite completa | `9a333d5` | 4.280 aprobadas, 233 omitidas, 0 fallos | 1 h 07 min |
| **SQLite completa** | **`18b1a51`** | **4.280 aprobadas, 233 omitidas, 0 fallos** | 52 min |
| PostgreSQL completa | `3b84336` | 4.510 aprobadas, **2 fallidas** (defecto de las dos pruebas, no del producto; ver abajo) | 6 h 41 min |
| PostgreSQL: los archivos tocados después y las carreras de duplicación y de cartera | `18b1a51` | 120 aprobadas, 0 fallos (incluye las dos corregidas) | 15 min |
| SQLite: los archivos tocados después | `18b1a51` | 114 aprobadas, 0 fallos | 2 min |

Las dos pruebas que fallaron en la suite PostgreSQL completa, y por qué no son defectos del producto:

1. `tests/test_zz_cc_inventario_cartera_pg.py::test_b_el_mismo_pago_enviado_dos_veces_a_la_vez`. La prueba fijaba «hoy»
   al cargarse el archivo; la suite, que dura casi siete horas, cruzó la medianoche de Ecuador, y el pago quedó fechado un
   día antes que su cuenta por pagar. El sistema lo rechazó, como debe. Ahora la prueba toma la fecha al ejecutarse. No es
   una duplicación: la carrera de los dos pagos simultáneos pasa.
2. `tests/test_apertura_preparar.py::TestRendimiento::test_5000_lineas_sin_consultas_por_linea`. La prueba vigila que la
   consulta de la apertura haga las mismas consultas con 5.000 líneas que con pocas, y eso se cumple. Lo que falló fue su
   techo fijo de 30: en PostgreSQL cada petición suma las 2 consultas con que la seguridad por filas fija y repone la
   empresa (32). Ahora el techo es 30 más esas 2 en PostgreSQL. Queda anotado, sin aplicar: esa consulta repite dos
   lecturas que se podrían ahorrar (2 o 3 consultas).

Las dos se corrigieron en `18b1a51` (solo `tests/`) y pasan en PostgreSQL. **La suite PostgreSQL completa no se repitió
sobre `18b1a51`:** son 6 h 41 min de disco en la máquina que atiende producción, y después de `3b84336` no cambió Python
de la aplicación, migraciones ni despliegue. Cada una de las 4.513 pruebas tiene un resultado aprobado en PostgreSQL
contra el mismo código Python de la aplicación: 4.510 en la pasada completa y las 3 restantes (las dos corregidas y la
nueva de `tests/test_cc_clave_envio.py`) entre las 120 corridas sobre `18b1a51`. Todas las pruebas de duplicación de
factura, nota de crédito y nota de débito pasaron en la pasada completa y otra vez en esas 120.

Registros en VM101, `/root/invoice15/cierre-comercial/registros/`: `s3-sqlite-final.log`, `s4-sqlite-9a333d5.log`,
`s6-sqlite-18b1a51.log`, `s3-pg-final.log` y `s5-subconjunto.log`.

Las pruebas no salen de la máquina: `tests/conftest.py` cierra la red a nivel de socket (ver el incidente en
[clave-envio.md](clave-envio.md)).

## Recorridos entre módulos

Los siete del encargo, cada uno con su prueba de extremo a extremo (`tests/test_cc_recorridos.py`) y el recorrido en
navegador sobre `9a333d5`, el mismo código de aplicación que `18b1a51` (131 comprobaciones aprobadas, 0 fallidas, 0 errores de consola, 0 peticiones fallidas y 0 respuestas 500): [recorridos.md](recorridos.md) y [navegador.md](navegador.md).

| # | Recorrido | Veredicto |
|---|---|---|
| 1 | Cotización → Factura → Cobro → Contabilidad | Completo hasta el saldo operativo; el asiento espera la matriz del contador (D7) |
| 2 | Compra → Retención → Cuenta por pagar → Pago | Completo |
| 3 | Compra de mercadería → Inventario → Kardex → Contabilidad | Completo hasta el inventario valorizado; asiento pendiente (D7) |
| 4 | Venta → Salida de inventario → Costo de ventas | Completo hasta el costo por salida del kardex; costo de ventas contable pendiente (D7) |
| 5 | Nota de crédito → Ajuste económico → Devolución física | Completo |
| 6 | Comprobantes recibidos → Libros → Conciliación → ATS y formularios | Completo |
| 7 | Suscripción → Pago confirmado → Activación → Solicitud de factura | Completo hasta la solicitud; emitir esa factura es la decisión D8 |

## Duplicación de facturas y notas de crédito

Un mismo envío del formulario crea un solo documento, llegue las veces que llegue. Detalle en
[clave-envio.md](clave-envio.md).

| Causa | Qué lo impide | Prueba |
|---|---|---|
| Doble clic o doble envío | Cada pantalla lleva una clave del envío; el servidor responde al segundo con el documento ya guardado | `tests/test_cc_clave_envio.py`; navegador, pasos de doble envío |
| Dos envíos simultáneos (concurrencia) | Turno por clave dentro de la transacción (PostgreSQL) y restricción única por empresa y clave | `tests/test_zz_clave_envio_concurrencia_pg.py`: carrera real de factura, nota de crédito y nota de débito |
| Reintento por pérdida de conexión | El aviso «Sin respuesta del servidor» ofrece «Reintentar», que repite la misma petición con la misma clave; si ya estaba guardado no se crea otro, ni se reenvía al SRI ni el correo | `tests/test_cc_clave_envio.py` (reintentos y `test_el_envio_sin_respuesta_reintenta_la_misma_peticion`); navegador: 26 comprobaciones, 0 fallos; 3 envíos = 1 factura y 2 envíos = 1 nota de crédito |

Límite que queda: si la persona ignora el aviso, recarga la página y vuelve a llenar el formulario, ese formulario nuevo
lleva otra clave y el sistema no puede saber que es el mismo documento. El aviso lo dice («No recargue ni cierre esta
página») y pide revisar el listado.

## Después de la suite PostgreSQL completa: tramo `3b84336` → `18b1a51`

La suite PostgreSQL completa tarda 6 h 41 min y corrió sobre `3b84336`. Lo que cambió después, y cómo se comprobó:

| Commit | Qué cambia | Archivos |
|---|---|---|
| `9a333d5` | Si el envío de un formulario queda sin respuesta (sin conexión, tiempo agotado, 502, 503 o 504), la pantalla muestra «Sin respuesta del servidor» con «Reintentar», que repite la misma petición con la misma clave del envío | `static/js/functions.js`, `tests/test_cc_clave_envio.py` (una prueba más) |
| `18b1a51` | Corrige las dos pruebas que fallaron en la suite PostgreSQL completa (ver «Suites definitivas») | `tests/test_apertura_preparar.py`, `tests/test_zz_cc_inventario_cartera_pg.py` |

`git diff --stat 3b84336 18b1a51 -- . ':!entregas'`: 4 archivos, 67 líneas añadidas y 4 quitadas. Ninguno es Python de la
aplicación, migración ni archivo de `deploy/`.

Comprobado sobre ese tramo:

- Suite SQLite completa sobre `9a333d5` y otra vez sobre `18b1a51`, las dos sin fallos.
- En PostgreSQL, sobre `18b1a51`: los archivos tocados más las carreras de duplicación y de cartera, 120 pruebas aprobadas.
- Navegador, sobre `9a333d5`: el recorrido principal (131 comprobaciones, 0 fallos) y el de pérdida de conexión (26
  comprobaciones, 0 fallos): con la respuesta cortada, tres envíos de la misma factura dejan **una** factura y dos envíos
  de la misma nota de crédito dejan **una** nota. Capturas S1 a S4 en `../capturas/cierre-comercial-20261217/`.
- Ensayo de migraciones completo con `18b1a51`: humo de 65 comprobaciones sin fallos, con el doble envío de factura,
  factura a crédito, nota de crédito, nota de débito, guía y gasto.
- `manage.py check` limpio y `makemigrations --check` sin cambios sobre `18b1a51`.

## Respaldo, ensayo de migraciones y restauración

Hecho el 18/12/2026 con el commit definitivo, sin publicar ni cambiar nada en producción. Detalle, bloqueos, condiciones y
el procedimiento de publicación y de vuelta atrás en [ensayo-migraciones.md](ensayo-migraciones.md).

| Comprobación | Resultado |
|---|---|
| Respaldo real de producción (base y archivos privados) | Hecho: `respaldos/previo-20261218-103356/` en VM101 |
| Prueba de restauración de ese respaldo | Correcta: 85 tablas con el mismo recuento que la base publicada y 1.390 archivos privados con la misma huella; 144 s |
| Ensayo de las 23 migraciones sobre una copia del respaldo diario | 102 s al primer intento, con la versión publicada atendiendo: 369 peticiones, 0 fallos |
| El código publicado hoy sobre la base ya migrada | 29 comprobaciones, 0 fallos |
| Humo con `18b1a51` tras activar | 65 comprobaciones, 0 fallos, 0 respuestas 500 |
| Corte del servicio | Solo el reinicio: puerto cerrado ≈ 0,9 s |
| Vuelta atrás de solo código | ≈ 13 s; 27 comprobaciones, 0 fallos |
| Vuelta atrás completa de la base | 81 s; esquema idéntico al de partida (0 líneas distintas) |
| Migración con una transacción larga de por medio | Se detiene a los 5 s sin dejar nada a medias y termina al segundo intento |
| Restaurar el volcado previo | 149 s |
| Tablas fiscales (43) antes y después de cada paso | Iguales fila a fila en las cuatro comparaciones |

Condiciones para publicar: usar el `desplegar.sh` de la versión nueva (extraído con `git archive`), ventana de 03:00 a
10:00 UTC (22:00–05:00 de Ecuador) y nunca de 23:00 a 23:40 UTC, temporizadores del SRI y de importación parados, y la
vuelta atrás en el orden ensayado (primero el código; la base, solo sin tráfico).

## Migraciones nuevas frente a producción

- `contabilidad` 0004 a 0018 (plan de cuentas, apertura, asientos, kardex; con datos en 0005, 0006, 0008, 0009, 0013,
  0014, 0015, 0017 y 0018).
- `pos` 0039 (cartera), 0040 (índices por fecha), 0041 (clave del envío).
- `proformas` 0006 (menú «Comprobantes emitidos»).
- `tenancy` 0014, 0015, 0016 (acciones de auditoría).
- `comprobantes` 0024 (clave del envío en nota de débito y guía).

## Sigue protegido (no se abrió)

Numeración fuera de su piloto, clientes compartidos, Complemento Contable (por lista de RUC),
asientos automáticos (matriz del contador sin validar) y «corregir y reenviar» un comprobante devuelto. No cambian los
cálculos de impuestos y totales, la generación y firma del XML, el envío al SRI, los secuenciales ni el RIDE.

«Diseño de factura» no está en esa lista: en producción ya estaba abierto a todas las empresas desde el 02/12/2026
(`FPA_DISENO_FACTURA_PILOTO=*`) y esta publicación no cambió ningún interruptor.

## Bitácoras por paquete

[ventas.md](ventas.md) · [empresa-usuarios.md](empresa-usuarios.md) · [comprobantes.md](comprobantes.md) ·
[compras.md](compras.md) · [inventario-cartera.md](inventario-cartera.md) ·
[tributario-suscripciones.md](tributario-suscripciones.md) · [inicio-reportes.md](inicio-reportes.md) ·
[contabilidad.md](contabilidad.md) · [optimizacion.md](optimizacion.md) · [recorridos.md](recorridos.md) ·
[clave-envio.md](clave-envio.md) · [navegador.md](navegador.md) · [ensayo-migraciones.md](ensayo-migraciones.md) ·
[publicacion.md](publicacion.md)
