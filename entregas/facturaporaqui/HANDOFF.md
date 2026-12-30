# Handoff compartido — frontend

## Crear producto desde la cotización, PUBLICADO el 30/12/2026 21:15 UTC como `3528b9a` (Claude; rama `fase/cotizacion-crear-producto`, ya en `plataforma`)

Pedido de la propietaria del 30/12/2026: que en la cotización se pueda crear el producto «tal como se hace para emitir una factura». Autorizado por ella el mismo día. **Hash publicado: `3528b9a1f6de10fccbd476247c187ddc68608f36`**; los commits posteriores de la rama solo tocan `entregas/`. Sin migraciones; volcado previo `pre-20261230-211430-3528b9a1.dump`; comprobación de lectura en producción con la cuenta de demostración: botón y diálogo en cotización y factura, sin errores. Revertir: `desplegar.sh pruebas --revertir` (vuelve a `5915613`).

- **Qué hace:** el editor de cotizaciones (`/proformas/add/` y `/proformas/update/<pk>/`) tiene «Crear producto aquí» con el mismo diálogo de la factura. Solo lo ve el rol con `add_product`; el alta sigue yendo a `product_create`, que exige ese permiso.
- **Un solo diálogo para las dos pantallas:** la lógica que estaba en `core/pos/static/sale/admin/js/llenado.js` pasó a `static/js/fp-producto-rapido.js` (`fpProductoRapido.iniciar({documento, empresa, buscador, agregar, exigeExistencias, textoAgregado})`). La factura lo inicia desde `llenado.js` y la cotización desde `core/proformas/static/proformas/js/form.js`. La plantilla `sale/admin/_producto_rapido.html` recibe `fp_documento` («factura» si no se indica) para sus textos.
- **Única diferencia de comportamiento:** en la factura un producto con control de existencias (nace sin stock) no se añade hasta registrar su entrada; en la cotización se añade igual, porque ahí el stock solo se informa.
- **Empresa de la pestaña:** el diálogo manda ahora `X-FPA-Empresa` en sus peticiones (antes no lo hacía, tampoco en la factura). Si la empresa activa cambió en otra pestaña, el servidor responde 409 `empresa_cambiada` y no se crea el producto en la otra empresa.
- **Además:** bajo el buscador de la cotización aparece la ayuda «No encontramos productos…» cuando la búsqueda no da resultados, y se retira al añadir el producto (también en la factura, donde antes se quedaba a la vista).
- Sin migraciones, sin cambios en vistas, modelos, rutas ni contratos del servidor.
- **Para Codex:** el aspecto del botón, de la ayuda y del diálogo se puede cambiar. Hay que conservar `.fp-open-product` con `data-product-url`, los ids `fp-product-*` del diálogo, `#fp-product-status`, `#fp-proforma-productos` con `data-company`, `#fp-proforma-sin-resultados` y el orden de carga (el módulo común antes del script que lo inicia).
- **Pruebas:** `tests/test_alta_producto_en_cotizacion.py` (8 nuevas) y `tests/test_alta_producto_en_factura.py`, en SQLite y en PostgreSQL; suite SQLite completa (4.521 pruebas, las de solo PostgreSQL omitidas): sin fallos. Recorrido en navegador (escritorio y teléfono, cotización y factura, datos ficticios): 37 comprobaciones correctas con `capturas/cotizacion-crear-producto-20261230/fpa-cot-producto.mjs` sobre la vista previa de `previa_cot_producto.sh`.

## Sin dirección física del proveedor, PUBLICADO el 27/12/2026 00:09 UTC como `5915613` (Claude; rama `fase/sin-direccion-proveedor`, ya en `plataforma`)

Pedido de la propietaria por seguridad del proveedor. **Regla permanente para Claude y Codex: la dirección física del proveedor no se publica** en impresos, landing, correos, manuales, maquetas ni capturas nuevas.

- El pie de RIDE, proformas, muestras y tickets lleva solo nombre, RUC Proveedor (Anexo 26) y correo. `FPA_PROVEEDOR_DIRECCION` queda vacía por defecto y `PROVEEDOR_FIJO` ya no tiene `direccion`.
- La dirección fiscal del emisor (`dirMatriz`, `dirEstablecimiento`) no cambia: es de cada empresa y obligatoria en el XML.
- Sin migraciones ni cambios de contrato. Toda rama nueva o en curso debe partir de `plataforma` actual o incorporarla antes de publicarse.
- Pruebas dirigidas de impresos, diseños, tickets, proformas y retenciones (SQLite): 261 correctas, 4 omitidas. No se repitieron las suites completas.

## Cierre comercial, PUBLICADO el 20/12/2026 02:54 UTC como `18b1a51` (Claude; rama `fase/cierre-comercial`, ya en `plataforma`)

Encargo de la propietaria del 17/12/2026 sobre el alcance aprobado (`FacturaPorAqui_Mejoras_Cotizaciones_2026-12-14.pdf`): completar el backend, optimizar cada módulo, comprobar los recorridos entre módulos y preparar la salida a producción. Parte de `plataforma` `73c2523` e incluye `fase/cotizaciones-en-comprobantes`.

**Hash definitivo del código: `18b1a5122d09d5d0bc42ae453d927fc8cdc552f1` (`18b1a51`).** El código de la aplicación es el de `9a333d5`; `18b1a51` solo añade encima la corrección de dos pruebas en `tests/`. Los commits posteriores de la rama solo añaden documentación y evidencias en `entregas/` (este archivo incluido); se comprueba con `git diff --stat 18b1a51 fase/cierre-comercial -- . ':!entregas'`, que sale vacío. **Publicado el 20/12/2026 a las 02:54 UTC con la autorización expresa de SuproHosting; `plataforma` contiene esta rama, así que Codex puede partir de `plataforma`. Registro de la publicación y vuelta atrás: [cierre-comercial/publicacion.md](cierre-comercial/publicacion.md).**

- **Estado por módulo, rendimiento, suites y recorridos:** [cierre-comercial/LEEME.md](cierre-comercial/LEEME.md).
- **Respaldo, ensayo de migraciones y restauración:** [cierre-comercial/ensayo-migraciones.md](cierre-comercial/ensayo-migraciones.md).
- **Contratos en un documento suelto (mismo texto que el de abajo):** [CONTRATOS-CODEX-CIERRE-COMERCIAL.md](CONTRATOS-CODEX-CIERRE-COMERCIAL.md).
- **Compatibilidad:** las pantallas actuales siguen funcionando sin cambios; cada contrato nuevo es opcional hasta que la pantalla lo use (paginación en servidor, resumen de Inicio, vencimientos, avisos de reportes, CSV, filtros, `causa_error`). El único campo obligatorio nuevo es el oculto `clave_envio`, que ya viene en los formularios de factura, nota de crédito, nota de débito, guía y gasto.

### Cómo integra Codex sus mejoras visuales (rama independiente)

1. **Rama propia desde el hash definitivo:** `git fetch github && git switch -c codex/visual-cierre-comercial 18b1a51` (el nombre es libre). No escribir en `fase/cierre-comercial` ni en `plataforma`: la rama de Claude queda fija para que la autorización de producción se refiera a un commit que no cambia.
2. **Ámbito de esa rama:** plantillas (`templates/`, `core/*/templates/`), estáticos (`static/`, `core/*/static/`), textos y manuales. Vistas, modelos, servicios, migraciones y despliegue no se tocan desde ahí; lo que falte en el servidor se anota en este archivo y lo hace Claude.
3. **Qué deben conservar las pantallas al rediseñarse** (lo comprueban las pruebas y los recorridos del punto 4):
   - El campo oculto `clave_envio` (o `clave` en cobros y pagos) **dentro** del `<form>`, enviado con `new FormData(form)`; el navegador no lo regenera, no lo vacía ni lo borra.
   - El aviso «Sin respuesta del servidor» de `static/js/functions.js` (`submit_with_formdata`): su «Reintentar» repite el mismo `FormData` sin recargar la página. Se puede cambiar su aspecto y su redacción, no ese comportamiento.
   - Los nombres de `action`, de campos y de rutas, y el `data-url` de cada formulario (a dónde va tras guardar).
4. **Antes de entregar la rama:** `tests/test_cc_clave_envio.py` y `tests/test_estaticos.py`, y los dos recorridos en navegador de `capturas/cierre-comercial-20261217/recorrer.sh` (corridos sobre `9a333d5`, el mismo código de aplicación: 131 comprobaciones del recorrido principal y 26 del de pérdida de conexión, todas aprobadas; el principal da 130 cuando el lote ya verificó el XML recibido y el guion no necesita verificarlo aparte).
5. **La integración de esa rama y su publicación** son un paso posterior, con sus suites completas y su propia autorización.

### Para Codex (pantallas por conectar; el servidor ya responde)

1. **Paginación en servidor** de «Facturas emitidas», cuentas por cobrar, clientes y productos (`pagina`, `por_pagina`): hoy «ver todo» con mucho volumen tarda 3 a 7 s porque pinta todas las filas.
2. **Inicio:** tarjetas de indicadores, pendientes y alertas (`action=resumen`) y selector de año del gráfico.
3. **Clientes y proveedores:** botón «Usar el existente» ante `cliente_repetido`/`proveedor_repetido`, y «Nuevo cliente» dentro de la cotización.
4. **Comprobantes:** formulario de filtros (q, estado, desde, hasta), botón «Reenviar por correo» en retención, liquidación, nota de débito y guía, y pintar `causa_error` en `core/pos/static/sale/admin/js/list.js`.
5. **Cartera:** franjas de vencimiento (`action=vencimientos`) y `dias_vencido` en cuentas por cobrar y por pagar.
6. **Reportes:** aviso de resultado provisional (`action=avisos`), botón de CSV de ventas y atajos de período.
7. **Tributario:** categoría `conciliacion` en la revisión del mes y marca `provisional` con sus motivos en 104, 103 y ATS.
8. **Contabilidad:** pantalla «Corregir apertura» (Parte E del contrato V9).
9. **Compras:** listado único «Documentos de compra» (reorganización de menú; no hay cambio de servidor).
10. **Nota de crédito y gasto repetidos:** mostrar el `mensaje` de la respuesta `repetido` antes de ir al listado (hoy van al listado sin mostrarlo; la factura ya lo muestra). Opcional.

### Archivos modificados frente a producción (`73c2523` → `18b1a51`)

Sin contar `entregas/` (documentación y capturas): 342 archivos (228 nuevos y 114 modificados; 77.670 líneas añadidas y 548 quitadas). La lista exacta se repite con `git diff --name-status 73c2523 18b1a51 -- . ':!entregas'`. Sin marca = modificado; «(nuevo)» = no existe en producción.

**Pantallas: plantillas, JavaScript y estilos (66).** Es la zona donde Codex trabaja; lo que el servidor espera de cada una está en los contratos de abajo.

- `core/comprobantes/templates/comprobantes/` (6): `guia/create.html`, `guia/list.html`, `liquidacion/list.html`, `notadebito/create.html`, `notadebito/list.html`, `retencion/list.html`.
- `core/contabilidad/templates/contabilidad/` (13): `_recorrido.html` (nuevo), `apertura.html` (nuevo), `asiento.html` (nuevo), `asiento_nuevo.html` (nuevo), `asientos.html` (nuevo), `balance.html` (nuevo), `cartera.html` (nuevo), `cuentas.html` (nuevo), `cuentas_importar.html` (nuevo), `diario.html` (nuevo), `historico.html` (nuevo), `inicio.html` (nuevo), `mayor.html` (nuevo).
- `core/importacion/templates/importacion/` (3): `compra.html`, `incorporar.html`, `retencion_recibida.html`.
- `core/pos/static/sale/` (1): `admin/js/form.js`.
- `core/pos/templates/client/` (1): `create.html`.
- `core/pos/templates/credit_note/` (1): `admin/create.html`.
- `core/pos/templates/debts_pay/` (1): `create.html`.
- `core/pos/templates/expenses/` (1): `create.html`.
- `core/pos/templates/sale/` (1): `admin/create.html`.
- `core/proformas/static/proformas/` (3): `js/acciones.js`, `js/form.js`, `js/list.js`.
- `static/contabilidad/` (29): `css/apertura.css` (nuevo), `css/apertura_auxiliares.css` (nuevo), `css/asientos.css` (nuevo), `css/cartera.css` (nuevo), `css/cuentas.css` (nuevo), `css/historico.css` (nuevo), `css/libro.css` (nuevo), `css/mayor.css` (nuevo), `js/apertura.js` (nuevo), `js/apertura_auxiliares.js` (nuevo), `js/apertura_comun.js` (nuevo), `js/api.js` (nuevo), `js/asiento.js` (nuevo), `js/asiento_nuevo.js` (nuevo), `js/asientos.js` (nuevo), `js/asientos_comun.js` (nuevo), `js/auxiliares_comun.js` (nuevo), `js/balance.js` (nuevo), `js/cartera.js` (nuevo), `js/cartera_comun.js` (nuevo), `js/cuentas.js` (nuevo), `js/cuentas_comun.js` (nuevo), `js/cuentas_importar.js` (nuevo), `js/diario.js` (nuevo), `js/historico.js` (nuevo), `js/inicio.js` (nuevo), `js/libro_comun.js` (nuevo), `js/mayor.js` (nuevo), `js/mayor_comun.js` (nuevo).
- `static/js/` (2): `functions.js`, `importacion-masiva.js`.
- `templates/proformas/` (4): `_modales.html`, `detalle.html`, `form.html`, `list.html`.

**Servidor: Python y migraciones (151).** No cambiar desde la rama visual; si una pantalla necesita algo más del servidor, se anota en este archivo.

- `core/adjuntos/` (4): `capturas.py`, `documentos.py`, `servicios.py`, `views.py`.
- `core/comprobantes/` (7): `guias.py`, `migrations/0013_modulo_guias.py`, `migrations/0024_cc_clave_envio.py` (nuevo), `models.py`, `notas_debito.py`, `retenciones.py`, `views.py`.
- `core/configuracion/` (2): `puntos.py`, `servicios.py`.
- `core/contabilidad/` (73): `apertura.py` (nuevo), `apertura_cambios.py` (nuevo), `apertura_importar.py` (nuevo), `api.py` (nuevo), `asientos_manuales.py` (nuevo), `auxiliares.py` (nuevo), `auxiliares_importar.py` (nuevo), `bandeja.py` (nuevo), `candado.py` (nuevo), `capacidades.py` (nuevo), `cartera_inicial.py` (nuevo), `cobertura.py` (nuevo), `conceptos.py` (nuevo), `construccion.py` (nuevo), `cuentas.py` (nuevo), `dependientes.py` (nuevo), `diario.py` (nuevo), `ganchos.py` (nuevo), `historico.py` (nuevo), `importar_cuentas.py` (nuevo), `inicio.py` (nuevo), `inicio_contable.py` (nuevo), `inventario_inicial.py` (nuevo), `kardex.py`, `lectura_tabular.py` (nuevo), `lotes.py` (nuevo), `management/__init__.py` (nuevo), `management/commands/__init__.py` (nuevo), `management/commands/verificar_libro.py` (nuevo), `mayor.py` (nuevo), `migrations/0004_plan_de_cuentas.py` (nuevo), `migrations/0005_seguridad_por_filas_cuentas.py` (nuevo), `migrations/0006_permisos_plan_cuentas.py` (nuevo), `migrations/0007_importacion_cuentas.py` (nuevo), `migrations/0008_seguridad_por_filas_importacion.py` (nuevo), `migrations/0009_anular_autores_en_la_base.py` (nuevo), `migrations/0010_clases_de_cuenta.py` (nuevo), `migrations/0011_libro_diario.py` (nuevo), `migrations/0012_apertura.py` (nuevo), `migrations/0013_rls_libro_apertura.py` (nuevo), `migrations/0014_libro_inmutable.py` (nuevo), `migrations/0015_permisos_apertura.py` (nuevo), `migrations/0016_claves_hacia_tablas_anteriores.py` (nuevo), `migrations/0017_funciones_libro_search_path.py` (nuevo), `migrations/0018_modulos_del_recorrido.py` (nuevo), `migrations/_claves_aplazadas.py` (nuevo), `modelos_apertura.py` (nuevo), `modelos_libro.py` (nuevo), `models.py`, `paginacion.py` (nuevo), `paginas.py` (nuevo), `periodos.py` (nuevo), `registro_clave.py` (nuevo), `reportes.py` (nuevo), `respaldo_exigido.py` (nuevo), `respaldos.py` (nuevo), `saldos_operativos.py` (nuevo), `servicios.py`, `urls.py`, `vistas_apertura.py` (nuevo), `vistas_apertura_cambios.py` (nuevo), `vistas_asientos.py` (nuevo), `vistas_auxiliares.py` (nuevo), `vistas_capacidades.py` (nuevo), `vistas_cartera_inicial.py` (nuevo), `vistas_cobertura.py` (nuevo), `vistas_cuentas.py` (nuevo), `vistas_diario.py` (nuevo), `vistas_guarda.py` (nuevo), `vistas_historico.py` (nuevo), `vistas_importar_cuentas.py` (nuevo), `vistas_inicio.py` (nuevo), `vistas_mayor.py` (nuevo).
- `core/dashboard/` (2): `resumen.py` (nuevo), `views.py`.
- `core/importacion/` (5): `compras.py`, `forms.py`, `recibidos.py`, `servicios.py`, `views.py`.
- `core/pos/` (26): `clave_envio.py` (nuevo), `clientes.py`, `clientes_compartidos.py` (nuevo), `cuentas_por_pagar.py`, `cxc.py`, `emision.py`, `facturero.py`, `forms.py`, `lineas_venta.py`, `listados.py` (nuevo), `management/commands/unificar_clientes_grupo.py` (nuevo), `migrations/0039_cc_cartera.py` (nuevo), `migrations/0040_cc_indices_fechas.py` (nuevo), `migrations/0041_cc_clave_envio.py` (nuevo), `models.py`, `notas_credito.py`, `precios_iva.py`, `proveedores.py`, `views/client/views.py`, `views/credit_note/views.py`, `views/ctas_collect/views.py`, `views/debts_pay/views.py`, `views/expenses/views.py`, `views/product/views.py`, `views/provider/views.py`, `views/sale/views.py`.
- `core/proformas/` (3): `migrations/0006_cotizaciones_en_comprobantes.py` (nuevo), `servicios.py`, `views.py`.
- `core/reports/` (8): `exportar.py` (nuevo), `forms.py`, `provisional.py` (nuevo), `views/ctas_collect_report/views.py`, `views/earnings_report/views.py`, `views/purchase_report/views.py`, `views/results_report/views.py`, `views/sale_report/views.py`.
- `core/security/` (3): `management/commands/start_installation.py`, `menu.py`, `models.py`.
- `core/suscripciones/` (4): `middleware.py`, `reglas.py`, `servicios.py`, `views.py`.
- `core/tenancy/` (7): `migrations/0014_acciones_plan_cuentas.py` (nuevo), `migrations/0015_acciones_apertura.py` (nuevo), `migrations/0016_acciones_asientos.py` (nuevo), `models.py`, `pestanas.py`, `roles.py`, `users.py`.
- `core/tributario/` (5): `ats.py`, `formularios.py`, `libros.py`, `revision.py`, `views.py`.
- `core/user/` (2): `forms.py`, `views/user/views.py`.

**Despliegue y configuración (11):** `.env.ejemplo`, `README.md`, `config/settings.py`, `deploy/scripts/desplegar.sh`, `deploy/scripts/probar-restauracion.sh`, `deploy/scripts/restaurar.sh`, `deploy/scripts/roles-bd.sh` (nuevo), `deploy/sql/comprobar-privilegios.sql` (nuevo), `deploy/sql/privilegios.sql` (nuevo), `deploy/sql/retirar-privilegios.sql` (nuevo), `pytest.ini`.

**Pruebas, `tests/` (114):** `ayudas_ajustes.py` (nuevo), `ayudas_asientos.py` (nuevo), `ayudas_auxiliares.py` (nuevo), `ayudas_cartera.py` (nuevo), `ayudas_contables.py` (nuevo), `ayudas_guarda.py` (nuevo), `ayudas_historico.py` (nuevo), `ayudas_inventario.py` (nuevo), `conftest.py`, `escenarios/proformas_menu_verificar.py`, `frontend/apertura.test.cjs` (nuevo), `frontend/api.test.cjs` (nuevo), `frontend/asientos.test.cjs` (nuevo), `frontend/auxiliares.test.cjs` (nuevo), `frontend/cartera.test.cjs` (nuevo), `frontend/cuentas.test.cjs` (nuevo), `frontend/historico.test.cjs` (nuevo), `frontend/libro.test.cjs` (nuevo), `frontend/mayor.test.cjs` (nuevo), `frontend/pantallas_u5.cjs` (nuevo), `test_adjuntos.py`, `test_andamiaje_recorrido.py` (nuevo), `test_apertura.py` (nuevo), `test_apertura_ajustes.py` (nuevo), `test_apertura_auxiliares.py` (nuevo), `test_apertura_historico.py` (nuevo), `test_apertura_importar.py` (nuevo), `test_apertura_preparar.py` (nuevo), `test_apertura_textos.py` (nuevo), `test_archivos_invalidos.py` (nuevo), `test_asientos_manuales.py` (nuevo), `test_b0_contratos.py`, `test_bandeja.py` (nuevo), `test_capacidades.py` (nuevo), `test_cartera_inicial.py` (nuevo), `test_cc_clave_envio.py` (nuevo), `test_cc_compras.py` (nuevo), `test_cc_comprobantes.py` (nuevo), `test_cc_conciliacion.py` (nuevo), `test_cc_contabilidad.py` (nuevo), `test_cc_inicio.py` (nuevo), `test_cc_inventario_cartera.py` (nuevo), `test_cc_menu_consultas.py` (nuevo), `test_cc_optimizacion.py` (nuevo), `test_cc_precarga.py` (nuevo), `test_cc_recorridos.py` (nuevo), `test_cc_reportes.py` (nuevo), `test_cc_suscripciones.py` (nuevo), `test_cc_tributario.py` (nuevo), `test_cc_usuarios_propietario.py` (nuevo), `test_cc_ventas_cliente_en_cotizacion.py` (nuevo), `test_cc_ventas_consultas.py` (nuevo), `test_cc_ventas_duplicados.py` (nuevo), `test_clientes_compartidos.py` (nuevo), `test_cobertura.py` (nuevo), `test_complemento_contable.py`, `test_convivencia_versiones.py`, `test_cotizaciones_en_comprobantes.py` (nuevo), `test_cuentas.py` (nuevo), `test_cuentas_importacion.py` (nuevo), `test_desplegar_releases.py` (nuevo), `test_diario.py` (nuevo), `test_esquema_contable.py` (nuevo), `test_guarda_importacion.py` (nuevo), `test_importacion_flujo.py`, `test_inicio_contable.py` (nuevo), `test_integracion_cabecera_bloque2.py` (nuevo), `test_inventario_inicial.py` (nuevo), `test_kardex.py`, `test_migracion_proformas.py`, `test_migracion_vuelta_fase.py`, `test_pagina_apertura.py` (nuevo), `test_pagina_asientos.py` (nuevo), `test_pagina_auxiliares.py` (nuevo), `test_pagina_cartera.py` (nuevo), `test_pagina_cuentas.py` (nuevo), `test_pagina_diario.py` (nuevo), `test_pagina_historico.py` (nuevo), `test_pagina_mayor.py` (nuevo), `test_paginas_contables.py` (nuevo), `test_pestanas_envios_json.py` (nuevo), `test_proformas.py`, `test_proformas_borrador.py`, `test_proformas_conversion.py`, `test_reportes_contables.py` (nuevo), `test_respaldo_exigido.py` (nuevo), `test_revision_flujos.py`, `test_rls_libro_apertura.py` (nuevo), `test_roles_bd_guion.py` (nuevo), `test_rutas.py`, `test_sin_red_externa.py` (nuevo), `test_zz_apertura_ajustes_pg.py` (nuevo), `test_zz_apertura_concurrencia_pg.py` (nuevo), `test_zz_apertura_historico_pg.py` (nuevo), `test_zz_asientos_concurrencia_pg.py` (nuevo), `test_zz_auxiliares_pg.py` (nuevo), `test_zz_cartera_inicial_pg.py` (nuevo), `test_zz_cc_inventario_cartera_pg.py` (nuevo), `test_zz_clave_envio_concurrencia_pg.py` (nuevo), `test_zz_claves_anteriores_pg.py` (nuevo), `test_zz_cobertura_pg.py` (nuevo), `test_zz_cuentas_0009_bloqueo_pg.py` (nuevo), `test_zz_cuentas_concurrencia_pg.py` (nuevo), `test_zz_diario_concurrencia_pg.py` (nuevo), `test_zz_inventario_inicial_pg.py` (nuevo), `test_zz_libro_inmutable_pg.py` (nuevo), `test_zz_privilegios_bd_pg.py` (nuevo), `test_zz_proformas_concurrencia_pg.py`, `test_zz_recorrido_migraciones_pg.py` (nuevo), `test_zz_reportes_contables_pg.py` (nuevo), `test_zz_respaldo_exigido_pg.py` (nuevo), `test_zz_trazabilidad_auxiliar_pg.py` (nuevo), `test_zzz_cc_suscripciones_pg.py` (nuevo), `test_zzz_guarda_importacion_pg.py` (nuevo).

### Contratos definitivos (11 bloques)

Solo lo que una pantalla necesita para conectarse al backend nuevo: rutas, parámetros, campos de respuesta, campos ocultos y mensajes. Cada bloque es copia literal de la sección «Contrato» de su bitácora en `cierre-comercial/` (la fuente). Si una pantalla no usa un contrato, el servidor se comporta como antes.

<a id="cc-contrato-1"></a>
#### 1. Clientes, proveedores, cotizaciones y facturación

Fuente: `cierre-comercial/ventas.md`.

Todos son POST con el `action` indicado sobre rutas que ya existen, con CSRF; la respuesta es JSON. Nada cambia para las
pantallas que no lean las claves nuevas.

1. **Cliente repetido en la factura** — `/pos/sale/admin/add/` (permiso de la pantalla; alta: además `add_client`).
   - `action=validate_client`, `pattern=dni`, `parameter=<identificación>` → `{"valid": true}` o
     `{"valid": false, "message": "...", "codigo": "cliente_repetido", "existente": {<cliente como search_client>}}`.
   - `action=create_client` (campos del diálogo actual) → el cliente como `search_client`, o
     `{"error": {"dni": ["..."]}, "codigo": "cliente_repetido", "existente": {...}}`; otros errores `{"error": {campo: [..]}}`;
     sin `add_client`, `{"error": "Tu perfil no puede crear clientes."}` (HTTP 200, como el resto de esta pantalla).
   - Pantalla: con `codigo == "cliente_repetido"`, botón «Usar el existente» que selecciona `existente` como cliente.
2. **Nuevo cliente desde la cotización** — `/proformas/add/` y `/proformas/update/<pk>/` (permiso de la pantalla:
   `add_proforma` / `change_proforma`; alta: además `add_client`). Hoy no hay botón: lo añade Codex con el diálogo de la
   factura (`core/pos/templates/sale/admin/_cliente_rapido.html` + `core/pos/static/sale/admin/js/cliente_rapido.js`).
   - Enviar también `empresa` (la empresa en que se abrió el editor, como el resto de acciones de la pantalla).
   - `action=validate_client` → igual que en la factura.
   - `action=create_client` → 200 cliente como `search_client`; 400 `{"error": "Revisa los datos del cliente.",
     "campos": {campo: [..]}}`; 409 `{"error": "...", "campos": {...}, "codigo": "cliente_repetido", "existente": {...}}`;
     409 `{"error": "...", "codigo": "sin_empresa"}` (falta `empresa`); 409 `{"error": "...", "codigo": "empresa_cambiada"}`
     (otra pestaña cambió de empresa; en `validate_client` además `valid: false` y `message`); 403 `{"error": "Tu perfil
     no puede crear clientes."}` sin `add_client`.
3. **Cliente repetido en la pantalla de clientes** — `/pos/client/add/`, `/pos/client/update/<pk>/`.
   - `action=validate_data`, `pattern=dni` → además `{"codigo": "cliente_repetido", "existente": {"id", "text", "url"}}`.
   - `action=add` / `edit` con identificación repetida → `{"error": {"dni": ["..."]}, "codigo": ..., "existente": ...}`.
     Si además fallan los datos del usuario (nombre, correo), la pantalla responde primero esos errores, sin `codigo`
     (comportamiento de siempre): el aviso llega por `validate_data` al salir del campo.
   - Pantalla: enlace «Abrir el existente» a `existente.url`.
4. **Proveedor repetido** — `/pos/provider/add/`, `/pos/provider/update/<pk>/` (`validate_data`, `pattern=ruc`, y `add` /
   `edit`) y el alta desde la compra (`create_provider`): además `{"codigo": "proveedor_repetido", "existente":
   {<proveedor como su buscador>}}` cuando el error está en la identificación (en la carrera de dos pestañas, `error` es
   un texto y no un diccionario). En la compra, «Usar el existente» lo selecciona como proveedor.

<a id="cc-contrato-2"></a>
#### 2. Clave del envío: un solo documento aunque el formulario se envíe dos veces

Fuente: `cierre-comercial/clave-envio.md`.

- Cada formulario de alta lleva el campo oculto `clave_envio` (32 hex, uno nuevo por cada carga de la página). Si se
  rehace el formulario, el campo debe seguir **dentro** del `<form>`: viaja solo con `new FormData(form)` (factura,
  nota de crédito y gasto lo usan; ningún JS lo arma a mano). No lo borre `params.delete(...)` ni se regenere en el
  navegador al reintentar: la misma clave es la que identifica el reintento.
- Tras emitir, las tres pantallas navegan al listado (`location.href = list_url` / `data-url`), así que una clave nunca
  sirve para un segundo documento. Una pantalla que se quede en el formulario para emitir otro debe recargarse o pedir
  una clave nueva (el servidor no la regenera en la respuesta).
- Respuesta de un envío repetido (HTTP 200, sin `error`): `{repetido: true, id, mensaje}` más `print_url` (si la factura
  ya está autorizada o es un ticket) y `en_proceso: true` (si el SRI aún la autoriza). Ejemplo de `mensaje`: «Esta
  factura ya quedó guardada con el número 001-002-000000123. Revisa su estado en el listado.». El `success` actual de
  `sale/admin/js/form.js` ya lo muestra (con `print_url`, en el diálogo de imprimir; sin él, en el aviso que lleva al
  listado). La nota de crédito y el gasto no tienen `success` propio: van al listado sin mostrar `mensaje` (si se quiere
  mostrarlo, es la misma clave `mensaje`). Gasto: «Este gasto ya quedó registrado. Revísalo en el listado.».
- Volver atrás en el navegador y reenviar la misma página devuelve el documento ya emitido (comportamiento buscado).
- **Nota de débito y guía de remisión** (formulario normal, sin JSON): el campo oculto `clave_envio` va **dentro** del
  `<form>` y viaja en los dos pasos («Revisar» y «Emitir»); el servidor lo devuelve igual al repintar (revisión o error),
  así que la página no debe regenerarlo ni vaciarlo. Una carga nueva (GET) trae otro. El repetido no es un error: llega
  como redirección al listado con el aviso en `messages` (nivel `info`), igual que una emisión normal.
- **Envío sin respuesta (pérdida de conexión):** `submit_with_formdata` (`static/js/functions.js`, lo usan factura, nota
  de crédito, gasto, cobros, pagos y los demás formularios con confirmación) distingue el envío que se quedó sin
  respuesta de la aplicación (`textStatus === 'timeout'`, `status === 0` o 502/503/504) del error que sí respondió el
  servidor. En ese caso abre el aviso «Sin respuesta del servidor» y, si el `FormData` lleva una clave de 32 hex
  (`clave_envio`, o `clave` en cobros y pagos), el botón «Reintentar» vuelve a enviar **el mismo `FormData`** (misma
  clave, mismas líneas) sin recargar la página; el servidor responde con lo ya guardado (`repetido`) o lo guarda si no
  había llegado. Sin clave, el aviso solo pide revisar el listado antes de repetir. Se puede cambiar el aspecto y la
  redacción del aviso; hay que conservar: (1) que el reintento reutilice el mismo `FormData` y no arme otro ni pida
  otra clave, (2) que no se recargue ni se navegue antes de tener respuesta, (3) que el aviso diga que no se recargue la
  página y (4) que no se ofrezca «Reintentar» a un formulario sin clave. Lo protege
  `tests/test_cc_clave_envio.py::test_el_envio_sin_respuesta_reintenta_la_misma_peticion`.

<a id="cc-contrato-3"></a>
#### 3. Comprobantes electrónicos, notas, retenciones, liquidaciones y guías

Fuente: `cierre-comercial/comprobantes.md`.

1. Listados de retenciones, liquidaciones, notas de débito y guías — `GET /comprobantes/{retenciones|liquidaciones|notas-debito|guias}/`
   - Parámetros opcionales: `q` (texto en número, identificación, razón social y documento sustento: `num_doc_sustento` en
     retenciones y guías, `num_doc_modificado` en notas de débito; el sustento se encuentra con o sin guiones), `estado` (un código de `INVOICE_STATUS`, o `con_error`
     = devuelto/no autorizado/secuencial ya registrado, o `anulado_sri`), `desde` y `hasta` (AAAA-MM-DD, sobre la fecha
     de registro). Lo inválido se ignora sin error. Siguen los 200 más recientes que cumplen los filtros.
   - Contexto nuevo: `filtros` (`q`, `estado`, `desde`, `hasta` ya validados, fechas como `date`) y `estados_filtro`
     (diccionario código → etiqueta para el selector). Cada fila trae `causa_error` (texto; vacío si no hay error).
   - Permiso: el de ver de cada listado (sin cambios). Falta solo el formulario de filtros (Codex).
2. Reenviar por correo — `POST` al mismo listado con `action=send_email`, `id=<pk>` y CSRF.
   - Permiso: el de emitir del tipo (`add_retencion`, `add_liquidacioncompra`, `add_notadebito`, `add_guiaremision`);
     sin él: mensaje «Tu perfil no puede realizar esta acción.». Un id de otra empresa: 404.
   - Respuesta: redirección al listado con mensaje de éxito («… reenviada por correo.»; si el destinatario no recibe
     correos, el aviso de entregar el RIDE impreso) o de error (no autorizado, anulado en el SRI, falla de envío).
   - Enganche mínimo ya puesto: botón «Reenviar por correo» en las filas autorizadas y no anuladas; el estilo es de Codex.
3. Listado de notas de crédito — `POST /pos/credit/note/admin/` `action=search`: cada fila trae además `causa_error`.

<a id="cc-contrato-4"></a>
#### 4. Compras, gastos e importación

Fuente: `cierre-comercial/compras.md`.

Ninguno por ahora.

<a id="cc-contrato-5"></a>
#### 5. Inventario, cuentas por cobrar y cuentas por pagar

Fuente: `cierre-comercial/inventario-cartera.md`.

- `POST /pos/ctas/collect/` `action=vencimientos` (permiso `view_ctas_collect`) y `POST /pos/debts/pay/`
  `action=vencimientos` (permiso `view_debts_pay`). Sin parámetros. Respuesta 200:
  `{"fecha_corte": "AAAA-MM-DD", "tramos": [{"id": "por_vencer"|"1_30"|"31_60"|"61_90"|"mas_90", "nombre": "…",
  "cuentas": 3, "saldo": "123.45"}], "total": {"cuentas": 5, "saldo": "200.00"}}`. Solo cuentas con saldo > 0 de la
  empresa activa; «por vencer» incluye las que vencen hoy; un saldo a favor (CxP negativo) no cuenta. Errores: sin
  permiso 403 (JSON `error`) o redirección; otros, `{"error": "…"}`.
- `action=search` de esos dos listados: cada fila trae además `dias_vencido` (entero, 0 si no vence aún o no tiene saldo).
- `POST /pos/debts/pay/add/` `action=add`: acepta `clave` (8-40 letras, números, «-» o «_»). La plantilla ya la envía
  (`clave_envio` en el contexto). Respuesta igual que antes (`{}`); con clave repetida también `{}` sin duplicar.
  Clave inválida o de otra cuenta: `{"error": "…"}`.
- `POST /pos/product/stock/adjustment/` `action=search_product`: cada fila trae solo `id, name, code, stock, full_name,
  value` (lo que usa `stock_adjustment.js`).

<a id="cc-contrato-6"></a>
#### 6. Tributario y suscripciones

Fuente: `cierre-comercial/tributario-suscripciones.md`.

- `GET /tributario/api/revision/?mes=AAAA-MM` (permiso `view_revision`, sin cambios): `por_categoria.conciliacion`
  `{nombre, revisar, informativo}` y observaciones con `categoria: "conciliacion"`, `codigo` ∈ `recibido_sin_compra |
  recibido_sin_vincular | emitido_sin_venta | emitido_sin_vincular | retencion_sin_registrar | retencion_sin_vincular |
  importe_distinto` (los `*_sin_vincular` son siempre `informativo`),
  `documento: {tipo: "importado", id, numero, url: "/importacion/documentos/<id>/"}`, `fecha`, `importe`. La pantalla ya
  itera las categorías (ancla `#fp-rev-conciliacion`). Igual en `/tributario/api/empresas/` (`por_categoria`).
- `GET /tributario/api/formularios/?formulario=104|103&mes=` añade `provisional` (bool) y `motivos_provisional`
  `[{codigo: sin_autorizar|compras_incompletas|compras_sin_tarifa|importados_fuera, texto}]`. Sugerido: un aviso
  destacado sobre la hoja cuando `provisional`.
- `GET /tributario/api/ats/?mes=` añade `provisional` (bool; el motivo ya está en `advertencias`, `compras_excluidas`).
- `POST /suscripcion/pago/<uuid>/` (sin cambios de forma): mensaje `info` «Ya registramos tu solicitud…» si no cambió nada
  y `error` «…ya fue emitida…» si `pago.invoice_number`. Sugerido en `suscripciones/pago.html`: con `pago.invoice_number`
  no mostrar el formulario ni «envíalos de nuevo».

<a id="cc-contrato-7"></a>
#### 7. Inicio y reportes

Fuente: `cierre-comercial/inicio-reportes.md`.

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

<a id="cc-contrato-8"></a>
#### 8. Empresa, configuración, usuarios y permisos

Fuente: `cierre-comercial/empresa-usuarios.md`.

- `POST /user/` `action=search` (sin cambios en lo existente): cada fila trae además `gestionable` (bool). Con `false`
  (un Propietario visto por quien no es Propietario) ocultar Editar, Eliminar, Restablecer y Cambiar contraseña: el
  servidor las rechaza igual.
- Errores nuevos (texto exacto en `core/tenancy/users.py`):
  - `POST /user/` `action=reset_password|update_password` sobre un Propietario sin serlo: HTTP 403
    `{"error": "Solo un Propietario puede cambiar la clave, el rol o el estado de otro Propietario."}`.
  - `/user/update/<id>/` (GET y POST) y `GET /user/delete/<id>/` sobre un Propietario sin serlo: 404. El
    `POST /user/delete/<id>/` responde, como siempre, HTTP 200 con `{"error": ...}` en JSON y la membresía queda.
  - `POST /user/update/<id>/` `action=edit` o `POST /user/delete/<id>/` que dejaría la empresa sin Propietario activo:
    `{"error": ...}` con `MENSAJE_SIN_PROPIETARIO` («La empresa debe conservar al menos un Propietario activo…»);
    en la edición llega dentro de los errores del formulario (`__all__`).
- Permiso: el de siempre (`view_user`, `change_user`, `delete_user` del rol en la empresa activa).

<a id="cc-contrato-9"></a>
#### 9. Contabilidad

Fuente: `cierre-comercial/contabilidad.md`.

No hay rutas nuevas. Cambian dos respuestas existentes y se documenta una pantalla pendiente:

- `GET /contabilidad/api/capacidades/` → `funciones.historico`: con `view_apertura` sin `view_documentoimportado`,
  `estado: "sin_permiso"`, `acciones: {ver: false, destinar: false}`; la página `/contabilidad/apertura/historico/` no
  abre. Con los roles de hoy (Propietario, Administrador, Contador, Consulta) no cambia nada visible.
- `GET /contabilidad/api/apertura/` y `GET /contabilidad/api/apertura/<id>/` → `capacidades.sustituir|ajustar|reversar`
  en `false` mientras exista una sustituta en preparación. Siguen diciendo solo rol, estado, licencia y sustituta en
  curso: lo que impiden los datos (aplicaciones de la cartera, ajustes, periodos o ejercicio cerrados, sin asiento) está
  en `impacto.puede_*` y `impacto.motivos[]`, así que cada botón mira las dos (entrada 20).
- Pantalla pendiente «Corregir la apertura confirmada» (Parte E): rutas, permisos, envíos y errores en la entrada 20 de
  `entregas/facturaporaqui/INTERFAZ-PENDIENTE-CONTABLE.md`.

<a id="cc-contrato-10"></a>
#### 10. Paginación opcional de los listados grandes

Fuente: `cierre-comercial/optimizacion.md`.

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

<a id="cc-contrato-11"></a>
#### 11. Observaciones del recorrido en navegador

Fuente: `cierre-comercial/navegador.md`.

- `POST /pos/sale/admin/` `action=search` (con o sin `pagina`): cada fila trae `causa_error` (texto del último error
  del SRI de las devueltas, no autorizadas o con secuencial ya registrado; vacío en las demás), igual que el listado de
  notas de crédito.


- «Facturas emitidas»: pintar `causa_error` bajo el estado «Devuelta por el SRI» (hoy la tabla no lo muestra).
- El Vendedor que abre una opción ajena vuelve a «Edición del perfil» con «No se pudo completar»: valorar llevarlo al
  inicio o explicar a qué rol pedir el permiso.

### Pendiente de decisión de la propietaria o de terceros (no bloquea la publicación del resto)

1. **Caja y bancos y conciliación bancaria:** módulo que no existe; espera muestras de extractos reales (D6).
2. **Asientos automáticos y costo de ventas contable:** esperan la validación de la matriz del contador (D7); siguen apagados. Estados financieros (D5) y cierre o reapertura de mes (decisión 8).
3. **Formulario 101, estados Preparado/Validado/Presentado y Supercias:** reglas sin validar o módulo inexistente.
4. **Varios almacenes y traslados:** módulo que no existe (decisión de alcance).
5. **Anticipos** de clientes y a proveedores, y **devolución de dinero** de un saldo a favor (decisión contable).
6. **Nota de crédito como ajuste económico sin reingreso de mercadería** (validación fiscal y contable).
7. **Selector «incluye / no incluye IVA» por línea:** contradice CONTRATO-PRECIOS-CON-IVA vigente.
8. **Prefijo `PRO-`/`COT-`** y textos «Proforma» en PDF y correo (ver la sección siguiente).
9. **Permisos por punto de emisión al consultar** (al emitir ya se valida).
10. **Factura de la suscripción** emitida desde la plataforma (D8).
11. **Descarga automática de comprobantes recibidos desde el SRI:** falta confirmar el mecanismo que el SRI admite.
12. **`/media/` de XML y RIDE:** comprueba la empresa, no el permiso del módulo (regla compartida en `core/security/views/files.py`).
13. **«Corregir y reenviar» un comprobante devuelto:** toca secuenciales; protegido hasta validarlo.
14. **Sitio público:** formulario de contacto real (destino de los datos y privacidad).
15. **Servidor:** `work_mem = '32MB'` para el rol de la aplicación (propuesta medida, sin aplicar).

### Incidente en pruebas (17/12/2026)

Una prueba en desarrollo envió al SRI real una nota de débito y una guía de una empresa ficticia (RUC inventado, certificado de prueba); el SRI las devolvió y no tienen efecto tributario. Desde `3b84336` las pruebas no pueden salir de la máquina (cierre a nivel de socket en `tests/conftest.py`). Detalle en [cierre-comercial/clave-envio.md](cierre-comercial/clave-envio.md).

## Cotizaciones dentro de «Comprobantes emitidos», rama `fase/cotizaciones-en-comprobantes` sin publicar (Claude, 14/12/2026)

Encargo de la propietaria sobre el manual completo (14/12/2026). Parte de `plataforma` `73c2523`. **No publicar ni fusionar: la propietaria y Codex revisan y deciden.** Capturas reales: [capturas/cotizaciones-20261214/](capturas/cotizaciones-20261214/LEEME.md).

- **Menú** (`core/security/menu.py`): el grupo «Comprobantes Electrónicos» pasa a llamarse **«Comprobantes emitidos»** (mismo id, icono y orden 10) y su primera opción es **«Cotizaciones»** (`/proformas/`, antes «Proformas» en un grupo propio «Cotizaciones», que desaparece). Orden: Cotizaciones 1, Facturas emitidas 2, Notas de crédito 3, Retenciones emitidas 4, Notas de débito 5, Guías de remisión 6, Liquidaciones de compra 7, Errores de comprobantes 8. El módulo conserva id, URL, permisos y roles.
- **Migración `proformas/0006_cotizaciones_en_comprobantes`** (solo menú; `organizar_menu` + `sync_roles`; reversible: la vuelta restaura nombres, orden y el grupo «Cotizaciones»). No toca documentos. Detalle en [MIGRACIONES-PROFORMAS.md](MIGRACIONES-PROFORMAS.md) §6.
- **Denominación visible:** «cotización» en lista, ficha, formulario, modales, avisos de la venta y mensajes del servidor (`servicios.MENSAJES`/`AVISOS`). **No cambian** rutas (`/proformas/…`), acciones, nombres de campo, clases `fp-proforma-*`, códigos de mensaje, códigos de auditoría ni permisos (`*_proforma`).
- **Conversión repetida de una cotización ya facturada:** `POST /proformas/ action=convertir` sigue respondiendo 409, ahora `{"error": "La cotización PRO-… ya se facturó con la factura …", "codigo": "ya_facturada", "url": "/proformas/ver/<pk>/"}`. `acciones.js` muestra «No se creó otra factura» y lleva a la cotización, donde está el enlace a la factura. Los demás rechazos siguen siendo `{"error": …}`.
- **Listado:** la columna «Factura» enlaza la factura (`a.fp-factura-vinculada`, `venta.url_factura`).
- **Sin cambios de comportamiento:** convertir crea o reabre un único borrador; «Emitir factura» sigue siendo la única acción que envía al SRI; cálculos, numeración `PRO-`, permisos por empresa y auditoría, iguales.
- **Pruebas:** `tests/test_cotizaciones_en_comprobantes.py` (nuevo) y las de proformas y menú actualizadas. Resultados en RESULTADOS-FRONTEND.md.

### Pendiente de decisión de la propietaria (no se tocó)

1. **Prefijo `PRO-`** de la numeración: ¿se conserva o las nuevas pasan a `COT-`? Cambiarlo afecta a documentos ya enviados a clientes.
2. **PDF y correo** siguen titulados «PROFORMA» (y el asunto «Proforma {n} - {empresa}»); la factura lleva el campo adicional «Proforma» en el XML. Son textos que recibe el cliente o el SRI.
3. **Estado desde el que se convierte:** hoy solo «Enviada» vigente o «Aceptada»; un «Borrador» no se convierte. El manual no lo precisa.
4. **Orden y nombres exactos del grupo:** se conservó el orden que ya tenían las demás opciones; la figura del manual es una propuesta visual.
5. **Guías de usuario** (`README.md`, `GUIA-USAR-FACTURA-COMO-BASE.md`, `manuales/`) aún nombran «Comprobantes Electrónicos» y «Proformas».

### Para Codex

- Pulido visual libre sobre lo anterior; conservar `data-accion`, `a.fp-factura-vinculada`, `.fp-proforma-aviso` y los textos que comprueban las pruebas (CONTRATO-PANTALLAS-PROFORMAS.md, apartado D y nota del 14/12/2026).
- Visto en las capturas y **no** corregido (fuera del encargo): el aviso «No se creó otra factura» usa el botón por defecto de SweetAlert (morado, fuera de paleta); en móvil la tabla de líneas de la ficha se desplaza en horizontal dentro de su contenedor; el listado a 1440 px oculta «Factura» y «Acciones» tras el control de fila.

## Clientes compartidos entre los RUC de un plan Multiempresa (piloto), rama `fase/clientes-compartidos` sin publicar (Claude, 04/12/2026)

Pedido de la propietaria: «la base de datos de clientes universal para los comercios dentro de pedestaltek». Decisiones
(04/12): copias sincronizadas por RUC (no una tabla única); al unificar gana la ficha más reciente; borrar quita el cliente
en los RUC donde no tiene facturas ni proformas; piloto solo pedestaltek.

**Cómo funciona.** `Client` sigue siendo por empresa (RLS intacta; ventas, proformas y cartera siguen siendo de cada RUC).
`core/pos/clientes_compartidos.py` mantiene igual el directorio de todo el grupo (empresa titular + sus
`EmpresaAdicional`):

- crear un cliente (Clientes → Nuevo, alta rápida en Ventas, importación del facturero) lo crea en los demás RUC;
- editarlo actualiza la ficha con la misma identificación en los demás (si cambió la identificación, la busca por la anterior);
- borrarlo lo borra en los demás RUC donde no tiene ventas ni proformas; si no se puede borrar en el RUC actual (tiene
  ventas), no se borra en ninguno;
- el consumidor final no se comparte; las copias tienen usuario propio **inactivo y sin clave** (como las del facturero):
  solo la ficha original entra al portal del comprador;
- un RUC que se suma al plan (`agregar_empresa`, `vincular_empresa`) recibe el directorio; si eso falla, el RUC se agrega
  igual y se repite con el comando.
- Todo va en la misma transacción que el guardado: si una copia falla, no se guarda nada.

**Piloto.** `FPA_CLIENTES_COMPARTIDOS` = RUC de la empresa **titular** separados por coma («*» = todos los grupos). Vacío =
nadie. Un RUC de adicional en la lista no habilita. Sin migraciones.

**Comando.** `manage.py unificar_clientes_grupo --titular RUC [--informe f.csv] [--aplicar]`: por cada identificación gana
la ficha de id mayor y se copia a todos los RUC; sin `--aplicar` solo informa. No borra nada.

**Pantalla (para Codex).** El formulario de cliente (crear y editar) muestra, solo en el piloto, un aviso
`.alert.alert-info[data-directorio-compartido="N"]` con el número de RUC del grupo. No hay más cambios de interfaz: la
búsqueda de clientes en Ventas y Proformas no cambia porque cada RUC tiene su copia. Pulido visual libre; no quitar el
atributo `data-directorio-compartido` (lo usan las pruebas).

**Pruebas.** `tests/test_clientes_compartidos.py` (17): grupo y piloto, crear/editar (con cambio de identificación)/borrar,
alta rápida desde Ventas, aviso, consumidor final, RUC nuevo en el plan, comando (simulación, aplicar, errores) y
aislamiento por RLS. SQLite y PostgreSQL.

**Simulación sobre los datos reales de pedestaltek (04/12, sin cambios):** 9 RUC, 40 clientes; 285 copias a crear, 25 fichas
a actualizar, 50 iguales. El detalle (con datos de clientes) NO va en el repositorio: está en el hipervisor,
`/root/entregas/facturaporaqui/clientes-compartidos/`.

**Publicación (pendiente de aprobación):** desplegar la rama, añadir `FPA_CLIENTES_COMPARTIDOS=0993212164001` al env con
respaldo, reiniciar, `unificar_clientes_grupo --titular 0993212164001 --aplicar`. Vuelta atrás: vaciar la variable y
reiniciar (las copias creadas quedan como clientes normales de cada RUC; borrar las que no tengan uso, si se pide).

## Numeración en una pantalla e identidad por establecimiento (piloto), rama `fase/identidad-y-numeracion` sin publicar (Claude, 01/12/2026)

Sustituye a «logo propio por punto de emisión» (rama `fase/logo-por-punto`, nunca publicada: su migración pos 0038 se reescribió). Decisiones de la propietaria del 01/12/2026. Encargo de pulido visual: [ENCARGO-CODEX-NUMERACION.md](ENCARGO-CODEX-NUMERACION.md). Los textos citados son exactos; los demás mensajes, en los diccionarios `MENSAJES` indicados (el JSON de estado los repite en `mensajes`).

### 1. Identidad (logo y nombre comercial) por establecimiento — para todas las empresas

- **Datos:** `Establishment.logo` (ImageField opcional, `empresas/<uuid>/logo/…`, como `Company.image`) y `Establishment.tradename` (máx. 50, como `Company.tradename`; `''` = sin nombre propio; `db_default=''` en la base). `EmissionPoint` ya no tiene logo. Migración **pos 0038_identidad_establecimiento** (dos columnas; no reescribe la tabla).
- **Regla única** (`core/pos/models.py`): `establecimiento_propio`, `logo_del_comprobante`, `nombre_comercial_del_comprobante` (+ `logo_url_de` / `nombre_comercial_de`). Identidad del comprobante = la del **establecimiento del punto de su secuencia** (`receipt.emission_point.establishment`); lo que no tenga, lo pone la empresa. Un punto o establecimiento de otra empresa nunca aporta. La razón social y el RUC son siempre los de la empresa.
- **Plantillas:** `{% load ride_logo %}{% logo_emisor c as logo %}` y `{% nombre_comercial_emisor c as nombre_comercial %}` en factura A4 (todos los estilos), ticket, nota de crédito, retención, liquidación, nota de débito, guía y la muestra de «Diseño de factura» (identidad del establecimiento del punto predeterminado). Los PDF ya guardados no se regeneran; un RIDE que se regenere después (archivo perdido, `regenerar_ride`) toma la identidad vigente, como ya pasaba con la de la empresa. Proformas y correos siguen con la de la empresa.
- **XML — decisión conservadora (PENDIENTE de la propietaria):** `nombreComercial` de `infoTributaria` sigue siendo `company.tradename` en todos los comprobantes. No encontré en la ficha técnica una regla que permita o exija un nombre comercial distinto por establecimiento (el catastro del SRI sí registra `nombreFantasiaComercial` por establecimiento). `fidelidad.py` no compara el nombre comercial, así que un RIDE con el nombre del establecimiento no se marca como infiel. Si se decide usar el del establecimiento en el XML, el cambio es una línea por generador (`xml_*.py` y `Sale`/`CreditNote` en `core/pos/models.py`) con `nombre_comercial_del_comprobante`.
- **Pantalla `/configuracion/puntos/`** (Propietario y Administrador), por establecimiento (`data-local`): miniatura (propia, o la de la empresa atenuada con «Usa el logo de la empresa»), «Subir logo»/«Cambiar logo», «Quitar logo», campo «Nombre comercial propio…» y «Guardar nombre comercial». POST (multipart para el logo):
  - `action=subir_logo`, `establishment=<id>`, `logo=<archivo>` → `logo_subido`: «Logo del establecimiento {establecimiento} guardado. Lo llevarán los comprobantes nuevos de todos sus puntos.»
  - `action=quitar_logo`, `establishment=<id>` → `logo_quitado`; sin logo propio: 400 `logo_sin_logo`.
  - `action=nombre_comercial`, `establishment=<id>`, `tradename=<texto>` → `nombre_comercial_guardado` («Nombre comercial del establecimiento {establecimiento} guardado: {nombre}. Lo llevarán los comprobantes nuevos de todos sus puntos.») o, vacío, `nombre_comercial_quitado`. Una línea (sin saltos, tabuladores ni caracteres invisibles: `nombre_comercial_linea`), espacios repetidos reducidos, hasta 50 (`nombre_comercial_largo`).
  - Respuestas como el resto de la pantalla: redirección con aviso, o JSON `{ok, mensaje, estado}` / 400 `{ok: false, mensaje}`. `establishment` de otra empresa, inexistente o mal escrito: **404** (JSON `{ok: false, mensaje: establecimiento_desconocido}`). Validación del logo sin cambios (PNG/JPG reales, ≤ 2 MB, ≤ 4000 px; mensajes `logo_*` de `puntos.MENSAJES`); el archivo anterior se borra al confirmar (django-cleanup).
  - Auditoría `billing_point_change` {establecimiento, accion: `logo_subido` (+`reemplaza`) | `logo_quitado` | `nombre_comercial` (+`antes`, `despues`)}.
- **`/configuracion/puntos/estado.json`:** raíz `logo_empresa`, `nombre_comercial_empresa`, `nombre_comercial_max` (50); por local: `logo`, `logo_efectivo`, `usa_logo_empresa`, `nombre_comercial`, `nombre_comercial_efectivo`, `usa_nombre_comercial_empresa`. Los puntos ya no traen `logo*`.

### 2. «Numeración» en una pantalla — solo piloto `FPA_NUMERACION_PILOTO`

- **Piloto:** `FPA_NUMERACION_PILOTO` = RUC separados por coma; `*` = todas; vacío = nadie (por defecto). Misma regla que `FPA_DISENO_FACTURA_PILOTO` (un RUC compartido por dos empresas no habilita). `core.configuracion.numeracion.numeracion_habilitada(company)`.
- **Fuera del piloto nada cambia** (probado): `/configuracion/numeracion/` redirige a «Locales y puntos» con `no_disponible`; JSON y POST, 404; el menú lo oculta; paso 3, «Otros comprobantes» y el formulario de numeración de «Locales y puntos» funcionan como siempre.
- **En el piloto:** el paso 3 (GET y POST), «Otros comprobantes» (GET y POST) y `action=numeracion` de «Locales y puntos» redirigen a `/configuracion/numeracion/` con el aviso `usa_numeracion` («La numeración de tus establecimientos y puntos se configura ahora en «Numeración».»; fetch/XHR: 400 `{ok: false, mensaje, url}`). «Locales y puntos» muestra «Ir a Numeración» y «Traer establecimientos del SRI» en lugar del formulario; la tarjeta «Otros comprobantes» del asistente lleva a «Numeración»; los avisos de emisión sin numeración dicen «… en «Numeración».» con `url=/configuracion/numeracion/` y `paso='numeracion'`.
- **Módulo:** «Numeración» (`/configuracion/numeracion/`, menú Configuración, orden 5; «Reglas…» pasa a 6 y «Numeraciones registradas» a 7). Migración **configuracion 0007_modulo_numeracion** (solo menú; reversible). Propietario y Administrador; Consulta, Contador y Vendedor no (403 en POST, redirección en GET).
- **Rutas:** `GET /configuracion/numeracion/?ambiente=1|2` (HTML), `GET …/estado.json?ambiente=1|2`, `GET …/sri/` (HTML), `GET …/sri.json`, `POST /configuracion/numeracion/` con `action`. Todo POST lleva `empresa=<id>` (pestaña que cambió de empresa: 409 JSON `empresa_cambiada`, o vuelta a la pantalla con el aviso). JSON = cabecera `Accept: application/json`, `X-Requested-With: XMLHttpRequest` o `formato=json`. Sin JS todo funciona con envíos normales.
- **`estado.json`:** `{piloto, setup_completo, confirma_al_guardar, ambiente{codigo,nombre}, ambiente_empresa, ambientes[], tipos[{tipo,nombre}] (01, 04, 07, 03, 05, 06), estados, origenes, establecimientos[{id, codigo, nombre, nombre_comercial, direccion, etiqueta, puntos[{id, codigo, codigo_completo, descripcion, predeterminado, vacias, celdas[…]}]}], mensajes, urls{pantalla, estado, sri, sri_json, asistente, puntos}}`. Solo establecimientos y puntos **activos**. Celda: `{campo: "c-<punto>-<tipo>", original: "o-<punto>-<tipo>", tipo, documento, prefijo: "004-001", estado: sin_configurar|por_confirmar|confirmada|en_uso, estado_texto, confirmada, proximo, proximo_completo, ultimo_emitido, ultimo_emitido_completo, minimo, minimo_completo, origen: nuevo|otro_sistema|existente|null, origen_texto}`. `en_uso` = tiene comprobantes en FacturaPorAquí; `minimo` = máx(último guardado, mayor emitido) + 1. Abrir o consultar no consume números.
- **Ejemplo ficticio** (empresa 0990000000001, PRUEBAS): celda `{"campo": "c-7-01", "prefijo": "001-001", "estado": "en_uso", "proximo": 46, "proximo_completo": "001-001-000000046", "ultimo_emitido": 45, "minimo": 46, "origen": "otro_sistema"}`.
- **Revisar** — `POST action=revisar, ambiente, c-<punto>-<tipo>=<próximo>…, o-<punto>-<tipo>=<valor mostrado>…, [uno_en_vacios=<id punto>]…`. No guarda nada. El usuario escribe el **próximo** número: solo dígitos ASCII, 1..999999999 (`proximo_formato`: «Escribe solo el número (por ejemplo 10): el prefijo {prefijo} ya está puesto.»; `proximo_rango`). Vacío = sin cambio. Igual a lo guardado, o igual al `o-` que mostraba la pantalla, = sin cambio (si está **por confirmar** y la configuración ya está confirmada, se ofrece «confirmar, sin cambiar el número»). Menor que `minimo` → `proximo_retroceso`: «Esta numeración ya llegó a {ultimo}: el próximo número no puede ser menor que {minimo}.» (también impide reiniciar en 1 una serie usada). Punto inactivo → `punto_inactivo`; tipo no configurable → `tipo_desconocido`. `uno_en_vacios` pone 1 en las celdas de ese punto **sin numeración** y sin nada escrito. Un `c-`/`uno_en_vacios` con un punto de otra empresa o inexistente → **404** (`{ok: false, mensaje: punto_desconocido}`).
  - Nombres de celda: solo `c-<id>-<tipo>` con dígitos ASCII y sin ceros a la izquierda; otros nombres se ignoran.
  - Respuesta 200 `{ok: true, mensaje: resumen, revision}` o 400 `{ok: false, mensaje: "Revisa N numeraciones: no se guardó nada.", revision}`. `revision = {ambiente, acciones[{campo, punto_id, punto, tipo, documento, accion: configurar|confirmar, proximo, proximo_completo, antes, origen, texto}], errores{campo: mensaje}, valores{campo: valor efectivo}, originales{o-campo: valor mostrado}, confirma, completa_paso_3, resumen, notas[], uno_en_vacios[]}`.
  - `completa_paso_3`: asistente sin confirmar, ambiente actual y, aplicado el lote, factura y NC del punto predeterminado con numeración, y el paso 3 pendiente o tocado. Entonces se puede confirmar aunque no haya acciones («usar estos números»; nota `revision_paso_3`): cubre números escritos antes de elegir el punto predeterminado en el paso 2, establecimientos traídos del SRI y secuencias anteriores al asistente (origen `existente`).
  - La confirmación lleva las mismas casillas y los `o-` del envío de revisión (`originales`), no los de ese momento: si alguien emite entre revisar y confirmar, una celda no tocada no da un falso `proximo_retroceso`. `resumen` = «Vas a configurar 3 numeraciones en PRODUCCIÓN:» o `sin_cambios`; `texto` = «004-001 Factura → próxima 004-001-000000010»; `notas` = `revision_confirma` o `revision_sin_confirmar`, y `revision_ticket` si hay facturas.
- **Aplicar** — `POST action=aplicar, confirmo=on` + las mismas casillas. Sin `confirmo`: 400 `confirmar_lote`. Bloquea la fila de configuración de la empresa (`BillingSetup`, `select_for_update`: dos envíos a la vez se ordenan y el segundo ve lo guardado), vuelve a revisar dentro de **una transacción** y aplica todo o nada (cualquier error, también uno detectado por `configurar_secuencia` con la fila bloqueada, deshace todo: `cambio_concurrente`). 200 `{ok: true, mensaje: "Numeración guardada en PRODUCCIÓN: 3 numeraciones.", aplicadas, revision, paso_3, url_siguiente, estado}`; HTML: redirección a `?ambiente=` con el aviso. **Idempotente:** repetir el envío → `aplicadas: 0`, `sin_cambios`, sin auditoría. Si pese al bloqueo otra transacción creó las mismas filas (restricción única): 409 `{ok: false, codigo: envio_simultaneo, mensaje}` (HTML: vuelta a la pantalla con el aviso), sin guardar nada; nunca 500. Con `completa_paso_3` sin acciones: `aplicadas: 0`, `paso_3: true`.
- **Cómo se guarda (igual que las vías anteriores):** `Receipt.sequence` = próximo − 1; próximo 1 = modo `nuevo` (origen `nuevo`), próximo N = modo `otro_sistema` con último N − 1; `emission_point` = el punto. Reglas y auditoría de `servicios.configurar_secuencia` (`billing_sequence_change` por secuencia) — refactor común: `servicios.ultimo_minimo` y `servicios.configurar_y_confirmar`. **Confirmación:** con la configuración de facturación confirmada (paso 5), cada numeración se configura y confirma en el mismo paso (`configurar_y_confirmar`, lo mismo que «Locales y puntos» y «Otros comprobantes»; `billing_setup_confirm` por secuencia; con la factura, también el ticket). Con el asistente **sin** confirmar: quedan `confirmed_at = None` (como el paso 3); si el lote toca la factura o la NC del punto predeterminado en el ambiente actual se marca el paso 3 (`paso_3: true`, `url_siguiente` = paso 4, aviso `paso_3_listo`) y el paso 5 las confirma como siempre.
- **Agregar punto:** `POST action=agregar_punto, p-establishment=<id>, p-code=<3 dígitos>, p-description` (reglas de `PuntoForm`) → `punto_agregado`; errores 400 «Revisa los datos del punto de emisión: …». Auditoría `billing_point_change` {punto, accion: agregar, origen: numeracion}.

### 3. Establecimientos desde el catastro del SRI — solo piloto

- **Servicio** `core/configuracion/catastro_sri.py`: `GET https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet/rest/Establecimiento/consultarPorNumeroRuc?numeroRuc=<RUC>` con User-Agent de navegador y corte de 8 s; 204 = sin datos; caché de 5 min por RUC (solo respuestas buenas). **Solo el RUC de la empresa activa** (cualquier `ruc` en la consulta se ignora). Comprobado una vez a mano (01/12/2026, con el RUC de una empresa real, solo lectura): HTTP 200, lista con `numeroEstablecimiento`, `nombreFantasiaComercial`, `tipoEstablecimiento`, `direccionCompleta`, `estado`, `matriz`. Las pruebas nunca llaman al SRI.
- **`GET /configuracion/numeracion/sri.json`:** 200 `{ok: true, ruc, establecimientos[{codigo, nombre_comercial (solo referencia), tipo, direccion, estado, abierto, matriz, existe, marcado, aviso}], mensaje (null o sri_sin_datos), mensajes}`; error 502 (400 si el RUC de la empresa no es válido) `{ok: false, codigo: sri_tiempo|sri_conexion|sri_respuesta|sri_formato|sri_ruc, mensaje, reintentar}`. `marcado` = abierto y no existe; `aviso` = `sri_existe` o `sri_cerrado` («El SRI lo registra como CERRADO: los comprobantes emitidos desde él serán rechazados.»). HTML `/sri/`: lista con casillas (existentes deshabilitados), «Reintentar» si falla.
- **Crear:** `POST /configuracion/numeracion/ action=crear_desde_sri, sri=<código>…` → en una transacción (con la fila de configuración de la empresa bloqueada) crea cada elegido con la dirección del SRI (o «Dirección no registrada en el SRI») y su punto **001**; los ya existentes no se tocan. **El nombre comercial del SRI NO se copia** (decisión del coordinador, 01/12/2026: cambiaría solo el nombre del RIDE): `tradename` queda vacío y la lista lo muestra como referencia («Nombre comercial en el SRI: …»); el usuario lo pone, si quiere, en «Locales y puntos». 200 `{ok, mensaje (sri_creados + sri_ya_existian), creados[], ya_existian[], estado}`; HTML: redirección con aviso. 400 `sri_nada_elegido` / `sri_no_listado`; 409 `sri_concurrente` (otro envío a la vez); 502 si el SRI falla. Auditoría `billing_point_change` {establecimiento | punto, accion: agregar, origen: sri}.

### 4. Paso 1 del asistente: contribuyente especial — todas las empresas

`EmpresaForm` pregunta `es_contribuyente_especial` (`no`/`si`, radios). Con «No» la resolución no se pide y se guarda `''`; con «Sí» se exige (`especial_falta`) y se valida de 3 a 13 caracteres `[0-9A-Za-z-]`, distinta de 000 (`especial_formato`). Sin la pregunta (integraciones) se deduce de la resolución escrita (`''`/`000` = no). Mensajes en `servicios.MENSAJES`. La pantalla de empresa (`/pos/company/update/`) no cambia (pendiente: también exige la resolución).

### 5. Pruebas, vista previa y publicación

- Pruebas nuevas: `tests/test_identidad_establecimiento.py`, `tests/test_numeracion.py`, `tests/test_catastro_sri.py`, `tests/test_zz_numeracion_concurrencia_pg.py` (dos envíos a la vez, solo PostgreSQL), `TestContribuyenteEspecial` en `tests/test_configuracion_facturacion.py`.
- **Resultados (código de `1c56db5`; después solo cambia este HANDOFF):** SQLite completa 2141 pasadas, 60 omitidas (solo PostgreSQL), 0 fallidas (`/root/invoice15/wt-numeracion-sqlite-1c56db5.log`); PostgreSQL completa 2201 pasadas, 0 fallidas (`/root/invoice15/wt-numeracion-pg-1c56db5.log`); `makemigrations --check`: sin cambios. Incluye las correcciones de la revisión independiente (paso 3, originales, envíos simultáneos, nombre del SRI sin copiar, nombres de celda) y el lock_timeout de 5 s de pos 0038. `TestBorrarVenta` (test_b0_contratos) fallaba desde el 01/12/2026 también en 472c30d por un plazo de crédito fijo (2026-11-30) anterior a la fecha de la venta: se hizo relativo a hoy. Aviso aparte: `tests/test_respaldo_cobros.py` usa `end_credit='2026-12-31'` fijo y fallará desde el 01/01/2027.
- Vista previa local (VM101): `herramientas/previa_numeracion.sh` (127.0.0.1:8791, datos ficticios: 3 establecimientos, el 002 con 2 puntos, celdas en los cuatro estados, lista del SRI en caché) y `/root/capturas/fpa-numeracion.mjs`; RIDE de muestra por establecimiento con `herramientas/previa_numeracion_ride.py`. Capturas en `/root/invoice15/entregas-numeracion/capturas/`.
- Publicación propuesta (cuando la propietaria lo apruebe): desplegar la rama (migraciones pos 0038 y configuracion 0007), añadir `FPA_NUMERACION_PILOTO=<RUC de la cuenta pedestaltek>` al entorno y reiniciar; volver atrás = vaciar la variable (la pantalla desaparece y todo vuelve a las vías de siempre) o migrar atrás configuracion 0006 y pos 0037.

## Diseño de factura v2 · entrega de Codex

- Base de integración: `2de617f` en `plataforma`. El código publicado se documentó como `64c5416` antes de esta entrega.
- El módulo reutiliza la ruta, permisos, piloto y guardado por comercio. La migración aditiva `configuracion.0006_personalizacion_factura` agrega tipografía y textos comerciales. Ejecuta `migrate` y `collectstatic` dentro del flujo de despliegue vigente.
- El estilo original queda seleccionado por defecto. Se conserva la representación de las facturas con copia v1 y de las históricas sin copia. Para activar v2 en un comercio piloto, abre el editor, revisa la muestra y guarda. La primera firma conserva la copia del diseño.
- Comprueba las fuentes disponibles en el servidor con `fc-match` para Liberation Serif, DejaVu Sans y DejaVu Serif. Valida en staging los permisos, el guardado y las migraciones con `tests/test_diseno_factura.py` y `tests/test_zz_diseno_factura_pg.py`. Mantén los valores actuales del proveedor en la configuración de los RIDE que usan el diseño original.
- La entrega queda en una rama para integración. Consulta [la comparativa de los cinco PDF](capturas/diseno-factura-v2.jpg) y el registro en RESULTADOS-FRONTEND.md.
- **Integración (Claude):** publicada en `773c168` el 08/11/2026 a las 23:25 UTC. Rama `fase/diseno-factura-v2`, con los ajustes y las limitaciones descritos en [DISENO-FACTURA.md](DISENO-FACTURA.md#diseño-de-factura-v2-entrega-de-codex-23ac7e0). La vuelta de v2 a v1 es `migrate configuracion 0005_modulo_diseno_factura` con el código nuevo antes de `--revertir`.

## Estado actual — versión operativa cerrada y publicada (Claude, 04/11/2026)

- **Publicado:** `9584308` (rama `fase/cierre-integrado` sobre `9d600d1`) en app.facturaporaqui.com el 05/11/2026 a las 00:40 UTC (04/11, 19:40 en Ecuador), con volcado previo `pre-20261105-004048-95843084.dump` (584 KB) y sin migraciones nuevas. Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir`. Verificación de solo lectura en el dominio: 71 de 71 de lo ya publicado, 14 de 14 de este cierre (R1, R2, foco, selector de punto, importación con la empresa de la pestaña y proformas a 1360 px) y las 52 páginas de DEMOSTRACIÓN a 390 px sin desborde; sin errores de JavaScript, sin 5xx y sin errores nuevos en el registro.
- **PDF guardados regenerados (9, producción):** empresa 6 (RUC 1303645616001), facturas 001-002-000000271 a 275; NEXALLTI (RUC 0993409742001), facturas 305 y 306 (anuladas) y notas de crédito 006 y 007. Ensayo primero, fidelidad al XML en los 9, «RUC Proveedor» una sola vez y en el pie, y número, clave, estado e importes sin cambios. No se reemitió nada. Cada PDF nuevo es un archivo nuevo; el original sigue en su ruta y hay copia en `respaldos/ride-regenerado-20261104-190639/` (originales y ensayo). Auditoría: 9 `ride_regenerado`. En la 271 el RUC del servicio aparece además como comprador: esa factura se emitió al proveedor. Los RIDE de NEXALLTI pesan unos 0,5 MB por su logo de 525 KB (subido el 02/11); conviene que suba uno más liviano.
- **Frontend pendiente cerrado (coordinado con los contratos de HANDOFF):** R1, con aviso claro, conservación de lo escrito y «Volver a la empresa de esta factura», que reactiva la empresa de origen sin recargar; R2, con el plazo obligatorio junto al campo cuando se elige Crédito (el adaptador local no reactivaba un validador con `enabled: false`) y también en el servidor, que además rechaza un plazo anterior a la factura; «Usar como base», comprobado con otro cliente: el número siguiente normal al emitir y la original intacta.
- **Recorridos verificados con datos ficticios** (cuatro vistas previas locales con SRI simulado y red externa bloqueada): facturación (contado con cambio, otro medio con nota o archivo, crédito, altas sin salir, precio por línea según el permiso, R1, «Usar como base», nota de crédito y A4), proformas (crear, aceptar y facturar al precio de la proforma, sin facturar dos veces), puntos de emisión (segundo punto, numeración propia y Vendedor limitado al autorizado), compras y gastos, recibos (nota, archivo o ambos; reintento sin duplicar; completar, vincular sin volver a subir y descartar), consulta mensual y ZIP por rol, importación (XML, claves y bandejas), cobros (abonos con nota o archivo; revisar no cambia el saldo) y permisos de Propietario, Vendedor, Contador y Consulta. 85 comprobaciones; las 51 rutas del menú a 360, 390, 768 y 1360 px sin desborde, sin errores de JavaScript ni 5xx. Evidencia: `capturas/recorridos-20261104/`.
- **Defectos hallados:** 20, con un verificador escéptico por cada uno; 19 confirmados y 1 descartado (el precio que pone el Vendedor en su propia proforma es así por contrato). **Corregidos** (14 defectos con 13 ajustes en `76a9c26`, comprobados otra vez en el navegador; `e46a191` conserva el código «valor» de la API de capturas): la subida de XML con la empresa cambiada en otra pestaña (409; antes creaba el lote en la otra empresa), un gasto con valor 0 o negativo, la vuelta a una API JSON al negar una página, un 500 con un punto no numérico, el plazo anterior a la factura, el error técnico de proveedor repetido, la vista previa de importación que pedía confirmar algo bloqueado, la etiqueta del plazo, el foco visible en todos los botones, el editor de proformas a 1360 px, el selector de punto cortado en móvil, el foco al pulsar «Volver» y el foco del diálogo de comprobantes. **Para Codex, no bloquean:** «Nuevo registro» y «Subir Excel» visibles a roles sin permiso de alta (el servidor responde 403), el error de punto que sale bajo «Número de comprobante», y el mensaje poco claro al guardar una compra o un gasto desde una pestaña de otra empresa (no se guarda nada). **Para Claude, en la próxima migración:** quitar «Importar por claves» del menú de Consulta (la página ya se le niega). **Queda como decisión:** gastos con fecha futura (n.º 13 de la lista).
- **Revisión independiente antes de publicar** (tres revisores y un verificador escéptico por hallazgo sobre el diff `cf44846`→`e46a191`): 12 defectos confirmados, todos reproducidos antes con pruebas o en el navegador, y corregidos en `78c5773`. `url_last` solo guarda páginas HTML (ni JSON de `/cobros/`, ni descargas, ni 404); una pestaña de otra empresa recibe 409 `empresa_cambiada` antes que «Mejora tu plan» o que el permiso del rol en la empresa nueva; «Volver a la empresa» se confirma con JSON (`/empresas/cambiar/` con `Accept: application/json`) y una redirección al inicio de sesión ya no cuenta como éxito; el aviso R1 no reaparece tras volver y «Volver» se oculta con cualquier otro aviso o tras un alta; el plazo copiado de una «Fecha de registro» pasada queda en hoy; en capturas, «mayor que cero» solo para cero o negativo; la vista previa de importación no pide confirmar lo que está bloqueado; un punto «²» da 404; el foco pasa al aviso tras subir comprobantes; el selector de punto ocupa el ancho en móvil. Una segunda revisión independiente sobre `78c5773` confirmó 5 defectos más, todos reproducidos y corregidos en `9584308`: «Empresas del plan» respondía con un 409 crudo en vez de su mensaje (el formulario no llevaba la empresa de la pestaña; ahora lleva `empresa` oculto y el select se llama `empresa_vincular`, y una pestaña vieja no vincula nada); un «²» en la búsqueda de capturas daba 500 (la misma comprobación de dígitos ASCII se aplicó en compras, comprobantes y cobros); el aviso R1 no llegaba al campo cuando el plan o el rol bloqueaban (el 409 de `validate_client` trae ahora `valid` y `message`); «Volver» desaparecía tras un corte de red, y también al corregir otro campo. Navegador sobre el código final: 16 de 16, y la comprobación anterior otra vez 7 de 7 (`capturas/recorridos-20261104/revision/`).
- **Pantallas contables v9 conectadas de verdad:** revisión del mes (`/tributario/revision/`, con libros y ATS), reportes (libros, borradores 104/103, kardex, inventario y `/reports/`) y puntos de emisión (`/configuracion/puntos/`, sin cupo ni verificación). **Siguen siendo maqueta:** inicio contable (C1), plan de cuentas y su importación (C2 y C3), asientos (C4), evidencias de presentación y cierre del mes (C5), y mayor y estados financieros (C6). Contratos en `CONTRATO-CONTABLE-V9.md`. **La contabilidad no está terminada.** El complemento sigue cerrado: lista de revisión vacía y validación del contador pendiente.
- **Pruebas:** sobre `9584308`, suite completa SQLite: 1739 aprobadas y 54 omitidas; suite completa PostgreSQL: 1793 aprobadas; ningún fallo. Antes, las pruebas dirigidas de cada corrección (188 y 490 en `78c5773`, 413 en `9584308`). Navegador: 85 comprobaciones de recorridos, 16 de 16 y 7 de 7 sobre el código final y, tras publicar, 71 + 14 en el dominio.
- **Guía:** manual de clientes 1.1 del 04/11/2026 (`manuales/Manual-de-uso-FacturaPorAqui.pdf`, 16 páginas; portada, pie y README con la misma edición) con «Nuevo en noviembre de 2026», solo con lo publicado y verificado; el Complemento Contable sigue como próximo, con precio y condiciones por anunciar. Guía de cobros, gastos y locales 1.0 (`manuales/Guia-cobros-gastos-locales.pdf`, 4 páginas), ahora descrita como publicada; el ATS y los borradores conservan el aviso de validación contable pendiente.

### Decisiones pendientes (lista única, 04/11/2026)

Ya resueltas y no se vuelven a preguntar: precios del complemento ($150 al año por módulo para una empresa, $250 para
multiempresa), permisos de Vendedor y Contador, reparto cobros/adjuntos, RUC del servicio solo en el pie, R1 y R3.

| # | Decisión o dato | Responsable | Qué desbloquea |
|---|---|---|---|
| 1 | Impuestos del precio del complemento: ¿$150/$250 incluyen IVA o se suma? | Propietaria | Anunciar y vender el complemento (D9) |
| 2 | Alcance multiempresa del complemento: cuántos RUC cubre $250, qué módulos agrupa y condiciones de activación (plan base, vigencia) | Propietaria | Abrir el complemento comercialmente (D9) |
| 3 | Las 12 preguntas de `revision-contador/LEEME.md` (ATS, 104 y 103) | Contador | Dar por terminados ATS y borradores 104/103 |
| 4 | Notas de crédito del proveedor: cómo registrar devolución física, descuento sin devolución y caso mixto | Contador y propietaria | Inventario y costo de esas notas (hoy no mueven stock y el kardex avisa) |
| 5 | D7: matriz de asientos validada (cuentas por tipo de documento, IVA, retenciones y cobros) | Contador | Asientos por comprobante (C4) |
| 6 | D5: plan de cuentas (catálogo Supercias o el propio de cada empresa) y saldos de apertura firmados | Contador y cada empresa | Mayor, balances y estados financieros (C6) |
| 7 | D6: extractos bancarios anonimizados | Propietaria | Bancos y conciliación |
| 8 | Cierre de mes: qué impide un mes cerrado y quién cierra o reabre | Propietaria y contador | Cierre y reapertura (C5) |
| 9 | Puntos de emisión: confirmar «verificado» = tiene un comprobante autorizado en producción | Propietaria | Cupo y verificación de puntos (C7) |
| 10 | Piloto NEXALLTI: su Excel real y si su RUC entra a la lista de revisión del complemento | Propietaria | Piloto contable |
| 11 | ¿La descripción de un gasto cuenta como nota de respaldo en la revisión del mes? (hoy sí) | Propietaria | Criterio de «sin respaldo» |
| 12 | ¿El Vendedor puede poner cualquier precio y descuento en sus proformas? Hoy sí, por contrato, y la factura respeta el precio de la proforma | Propietaria | Control de precios del Vendedor |
| 13 | ¿Se permiten gastos con fecha futura? Hoy se aceptan | Propietaria | Validación de fechas de gastos |

Responsables técnicos sin bloqueo: Claude (rutas C1, C2, C3, C5 evidencias y C7 del contrato contable, y el menú de Consulta);
Codex (conectar cada pantalla v9 cuando su ruta esté publicada y los tres ajustes de interfaz de arriba).

## Pendiente para Codex — cierre operativo

- [ ] Listados: ocultar «Nuevo registro» y «Subir Excel» a quien no tiene permiso de alta (`templates/list.html`; el servidor ya responde 403).
- [ ] Factura: mostrar el error de punto de emisión junto a su selector, no bajo «Número de comprobante».
- [ ] Compras y gastos guardados desde una pestaña de otra empresa: explicar que no se guardó nada y cómo volver (como R1).
- [ ] Conservar los ajustes de interfaz de Claude del 04/11/2026 listados en RESULTADOS-FRONTEND.

## Estado actual — v9 integrada y publicada con R1 y R3: RUC del servicio solo en el pie y «Usar como base» (Claude, 04/11/2026)

- **Integración:** `frontend/etapa3 c00b620` (Codex: `006dea7` RUC del servicio solo en el pie y «Usar como base», merge `673b82c` con la publicación, documentación v9 en `referencias/frontend-v9/`) entró en `plataforma` por avance rápido; se conservan ambas historias. Encima, `808bc34` (Claude): porcentaje de descuento exacto en el detalle de la venta (en coma flotante, 7 % llegaba como 7.000000000000001 y «Usar como base» rechazaba la línea) y regeneración fiel del RIDE de notas de crédito (`CreditNote.ride_pdf`, fidelidad con `infoNotaCredito`, `regenerar_ride --tipo factura|nota_credito|todos`).
- **Publicado:** `cf44846` el 04/11/2026 a las 18:47 UTC, sin migraciones (antes `29623af`; volcado previo `respaldos/pre-20261104-184617-cf448462.dump`). Verificación en producción, solo lectura: 71 de 71, incluido el campo `empresa` del alta rápida; registros sin errores.
- **Pruebas:** suites completas sobre `cf44846`: SQLite 1718 aprobadas y 54 omitidas; PostgreSQL 1772 aprobadas; 0 fallos. Reproductor de la revisión de flujos: 4 de 4.
- **Navegador (vista previa local, datos ficticios, sin emitir):** 15 de 15. La opción aparece solo con `add_sale` en facturas 01; carga las líneas con el precio particular (8,75 frente a 10,00 del catálogo) y descuentos exactos de 7 % y 29 %; deja el cliente vacío, fija factura 01 y muestra el número siguiente; avisa y detiene el envío si la cantidad supera el stock; sin cliente o sin efectivo no envía; con todo correcto pide confirmar (se canceló). El Vendedor recibe el precio del catálogo con su aviso. Un enlace de otra empresa o de un origen inexistente no copia nada. El Contador no ve la opción. Secuencias y ventas sin cambios tras todo el recorrido. El A4 descargado dice «RUC Proveedor» una sola vez, en el pie. Evidencia: `capturas/v9-integracion/`.
- **PDF guardados (producción): pendientes de regenerar.** Nueve tienen el RUC del servicio también en «Información adicional»: empresa 6, facturas 271 a 275; NEXALLTI, facturas 305 y 306 (anuladas) y notas de crédito 006 y 007. Publicar la plantilla no los cambia. `regenerar_ride --tipo todos` ya cubre facturas y notas de crédito con fidelidad al XML: primero ensayo, luego `--aplicar --respaldo DIR` (archivo nuevo; el anterior se conserva y se copia).
- **Contrato contable v9:** [CONTRATO-CONTABLE-V9.md](CONTRATO-CONTABLE-V9.md) fija por pantalla lo que se conecta hoy, las rutas nuevas (C1–C7) con su forma exacta y solo los bloqueos reales: D7 para asientos; D5, D7 y apertura para mayor y estados financieros; la regla de cierre para cerrar o reabrir meses; el Excel y la inclusión en la lista de revisión para el piloto NEXALLTI. C1, C2, C3, C5 (evidencias) y C7 no tienen bloqueo.
- **D9:** precios decididos por la propietaria: **$150 al año por módulo para una empresa y $250 para multiempresa**. Pendientes: impuestos, alcance multiempresa y condiciones de activación. El complemento sigue cerrado (registrado en `D9-COMPLEMENTO-CONTABLE-RECOMENDACION.md`).

## Primera entrega del documento «Mejoras de la aplicación» v12 (13/11/2026) — en revisión, SIN publicar

- **Rama:** `fase/primera-entrega`, desde `96d39e1` (= producción `e0f2902` + documentación). Une `fase/pe-panel-empresa`,
  `fase/pe-verificar-sri` (incluye la entrega de Codex `31b4e6f`) y `fase/pe-convertir-factura`. Se publica después de revisar el PR.
- **Alcance:** §12 panel y empresa activa (+ primer punto de §7), §12 verificación en el SRI de documentos importados, §1/§13
  «Convertir en factura», IVA por línea, transferencia y ocultar el vendedor de la proforma. Fuera: diseño de factura (ya
  publicado), cobertura de ventas históricas (§12) y el resto del documento.
- **Detalle:** [primera-entrega/](primera-entrega/) (`panel-empresa-activa.md`, `verificar-sri.md`, `convertir-en-factura.md`).
- **Revisión del PR #1 (Codex, R1–R3), corregida el 14/11/2026:** código `3e30da4` (`5961efb`, `39c05a1` y `3e30da4`
  encima de `10d75f0`).
  - R1: `importacion 0009` con `db_default` en las dos columnas NOT NULL; lo que la versión publicada verifique después
    de migrar se completa solo; convivencia probada en SQLite y PostgreSQL.
  - R2: «Convertir en factura» copia todas las líneas y cantidades cotizadas aunque falte stock.
  - R3: el borrador guarda y restaura el plazo y el vencimiento del crédito; un vencimiento que ya pasó se conserva y se
    pide corregirlo.
  - Pruebas: los 4 reproductores de Codex pasan (fallaban los 4 en `10d75f0`); suites completas sobre `3e30da4`: SQLite
    1943 aprobadas y 58 omitidas (las 58 son las que exigen PostgreSQL); PostgreSQL 2001 aprobadas, sin fallos ni omitidas (pasada repetida completa: la anterior, con 1995 aprobadas, quedó cortada en su último archivo porque la actualización automática del sistema reinició PostgreSQL a las 06:53 UTC).
  - Ensayo de la actualización y orden de publicación: [primera-entrega/plan-de-despliegue.md](primera-entrega/plan-de-despliegue.md).
    Migrar no produce errores con la versión publicada atendiendo (esperas de 1 a 5 s); el reinicio de gunicorn corta
    menos de 2 s, como en cada publicación.
  - **Para Codex:** `form.js` de la venta cambió en el validador y la restauración de `end_credit` (detalle en
    `convertir-en-factura.md`, «Revisión del PR #1»).
- **Migraciones:** importacion 0008-0009 (estados y último intento; traduce los estados guardados), proformas 0004
  (borrador de factura y ocultar vendedor), tenancy 0013 (acciones de auditoría). Aditivas y reversibles.
- **Al publicar:** los 4 documentos importados «no autorizada» de producción (empresa 17) quedan bloqueados con la nota
  «vuelve a verificar», porque la versión anterior no guardaba qué respondió el SRI; conviene verificarlos de nuevo.
- **wt-cierre:** el arreglo «sin empresa» pendiente queda incluido y ampliado en esta rama; no integrarlo por separado.

## Diseño de factura — publicado en piloto, `64c5416` (Claude, 08/11/2026 08:38 UTC)

- **Qué:** «Configuración → Diseño de factura» (`/configuracion/diseno-factura/`): cinco plantillas de FacturaPorAquí, colores del comercio, vista previa con una factura de muestra en memoria y guardado por comercio (Propietario y Administrador). Solo facturas **nuevas**: la copia del diseño se fija en `Sale.ride_diseno` en la primera firma y no cambia en los reintentos; las históricas siguen con el RIDE original, byte a byte. XML, firma, SRI, impuestos, secuenciales y cupo, sin cambios. Detalle, migraciones y orden de vuelta: [DISENO-FACTURA.md](DISENO-FACTURA.md).
- **Alcance:** todas las empresas, también las que se registren, desde el 10/11/2026 (`e0f2902`, `FPA_DISENO_FACTURA_PILOTO=*` en `/etc/facturaporaqui/pruebas.env`, pedido de la propietaria). Con una lista de RUC vuelve a ser un piloto; vacío, el módulo no aparece y las facturas nuevas no reciben copia. Sin diseño guardado, la factura sigue con el RIDE original. Resultado de la publicación: [DISENO-FACTURA.md](DISENO-FACTURA.md#publicación-08112026).
- **Migraciones:** `configuracion/0004` (tabla + RLS), `configuracion/0005` (módulo y roles), `pos/0035` (`ride_diseno`), `tenancy/0012` (acción de auditoría). Vuelta con el código nuevo **antes** de `desplegar.sh --revertir`.
- **Logo y nombre comercial:** los de la empresa (el establecimiento no los tiene y el RIDE debe coincidir con el `nombreComercial` del XML).
- **Para Codex:** la pantalla usa `skin.html` (`assets_body`, `breadcrumb_li`, `content`), `static/css/diseno_factura.css` y `static/js/diseno_factura.js` (el JS actualiza el iframe y el enlace «Abrir la muestra en PDF»). El formulario envía `empresa`; desde una pestaña que quedó con otra empresa, «Guardar diseño» vuelve a la pantalla con el aviso (302, sin guardar), la vista previa responde 409 en texto y fetch/XHR recibe el 409 JSON `empresa_cambiada`. Hasta 850 px el iframe se oculta y la muestra se abre con el botón «Abrir la muestra en PDF».

## Pendiente para Codex — v9

- [ ] Conectar cada pantalla contable cuando su ruta de `CONTRATO-CONTABLE-V9.md` esté publicada; hasta entonces la maqueta sigue en `entregas/`.
- [ ] Factura a crédito: valor inicial del plazo. El validador junto al campo ya está hecho (Claude, `1bda737`); consérvalo.

## Notas entre agentes — R1 y R3 corregidos en el servidor (Claude → Codex, 04/11/2026)

Respuesta a `REVISION-FLUJOS-20261104.md`. El reproductor pasa 4 de 4 y sus casos están en `tests/test_revision_flujos.py`.
R2 (validación local del plazo) sigue siendo tuyo.

**R1 — alta rápida de cliente en la empresa de origen.** Acciones de `POST /pos/sale/admin/add/`:

| Acción | Envía | Si la empresa cambió en otra pestaña | Sin `empresa` |
|---|---|---|---|
| `create_client` | campos del cliente + `empresa=<id de origen>` (obligatoria) | 409 `{"error": "La empresa activa cambió en otra pestaña: …", "codigo": "empresa_cambiada"}`; no crea cliente, usuario ni membresía | 409 `{"error": "Vuelve a cargar la factura antes de crear el cliente: este formulario no indica en qué empresa se abrió.", "codigo": "sin_empresa"}` |
| `search_client` | `term` + `empresa` (opcional) | 409 `empresa_cambiada`, sin resultados de la otra empresa | como antes |
| `validate_client` | `pattern`, `parameter` + `empresa` (opcional) | 409 `{…, "valid": false, "message": <el mismo texto>}` | como antes |

`validate_client` ahora devuelve también el mensaje del cliente repetido (`{"valid": false, "message": "Ya existe un cliente con esta identificación. Puedes buscarlo aquí."}`). El adaptador local usa `options.message || result.message`, así que el validador del dni ya no lleva mensaje fijo.

Ajuste mínimo hecho por Claude en tus archivos (para que la guardia funcione al publicar): campo oculto `empresa` en
`_cliente_rapido.html`; en `cliente_rapido.js`, `search_client` envía `empresa` y un 409 se trata como rechazo
confirmado (aviso en el diálogo, «No se creó ningún cliente y lo escrito se conserva», sin pasar al estado «respuesta
perdida»); en `form.js`, `validate_client` envía `empresa` y el dni toma el mensaje del servidor. **Pendiente de diseño:**
ofrecer en el diálogo cómo volver a la empresa de origen o recargar (sin reenviar a la nueva) y decidir el foco.

**R3 — importación de productos con permisos por efecto.** `POST /pos/product/` `action=upload_excel` planifica todas las
filas sin escribir y exige: `add_product` (alta, con su stock inicial), `change_product` (nombre, código, categoría,
costo, PVP, inventariado, tarifa), `adjust_product_stock` (stock de un producto inventariado) y `add_category` (categoría
nueva). Si falta alguno: 403 `{"error": "Tu perfil no puede importar este archivo: le falta permiso para modificar
productos (filas 2). No se cambió nada.", "codigo": "sin_permiso", "faltan": {"change_product": [2]}}` y no se escribe nada
(ni productos, ni kardex, ni categorías). El ayudante `submit_with_formdata` ya muestra `responseJSON.error`. **Opcional:**
mostrar «Subir Excel de Productos» solo a quien tenga esos permisos (`{% permisos_de %}`); la prohibición está en el servidor.

## 04/11/2026 — Revisión independiente mientras Claude integra (Codex)

**Base revisada: `c00b620`; solo documentación y evidencia, sin cambios funcionales.** Informe y casos reproducibles: [REVISION-FLUJOS-20261104.md](REVISION-FLUJOS-20261104.md).

- **Prioridad alta para Claude, R1:** «Crear cliente aquí» en una factura de A guarda en B si la sesión cambió a B en otra pestaña. HTTP 200 y confirmación de éxito; verificado en navegador y base ficticia. Incluso enviando `empresa=A`, el backend ignora ese contexto. Acordar empresa de origen + 409 `empresa_cambiada` antes de escribir; Codex adapta el diálogo y su tratamiento de errores. No equivale a acceso a una empresa sin membresía.
- **Prioridad alta para Claude, R3:** `ProductListView`, acción `upload_excel`, permite al rol Consulta modificar productos porque exige únicamente `view_product`. Reproducción ficticia: PVP 10,00 → 19,99 con HTTP 200, sin `change_product`. Validar permisos por efecto de la importación antes de escribir y rechazar lotes prohibidos sin cambios parciales.
- **Frontend, R2:** el plazo de crédito vacío devuelve `Valid` en el navegador por `notEmpty.enabled=false` y el comportamiento del adaptador. El servidor sí lo rechaza. Corrección acotada al formulario, sin tocar reglas de crédito ni la librería compartida por todos los módulos.
- R1/R3 están en archivos idénticos a los de `29623af`, pero **no se reprodujeron en producción** ni se afirma que afectaran a datos reales. No dependen de D5–D9 ni de decisiones fiscales.
- Verificaciones: **174 pruebas existentes aprobadas en SQLite** y **39 comprobaciones aprobadas en navegador**; las regresiones nuevas reproducen R1/R3 con **1 aprobada y 3 fallidas**. El defecto visual R2 se registra aparte. Capturas, conteos y reproductor enlazados en el informe. No se ejecutó PostgreSQL ni la suite completa.

## 04/11/2026 — Entrega v9 accesible en invoice15 y unión con la publicación (Codex)

**Entrega subida y verificada en GitHub:** `be9955873e52ebfd1e4ad3cddb0df927be55a4f3`, rama `frontend/etapa3` de invoice15 (`git ls-remote`, 04/11/2026). El cierre posterior solo añade esta constancia en HANDOFF y RESULTADOS-FRONTEND.

- Integrado `plataforma f2a2b5b` en `frontend/etapa3` mediante `673b82c`, conservando ambas secciones del conflicto de HANDOFF y las correcciones publicadas de móvil/restauración. También están `006dea7` / `0d92a86` (RUC solo en el pie y reutilización de facturas), que aún no estaban en el código publicado `29623af`.
- **Acceso a v9 resuelto para la revisión:** [referencias/frontend-v9/README.md](referencias/frontend-v9/README.md) contiene los 55 archivos de la entrega original `25e4f78`, sus huellas y el parche de interfaz. Todo se obtiene del remoto de invoice15; no hace falta ampliar las credenciales del servidor. La copia se mantiene fuera del código activo por las diferencias de backend y pago.
- **Acción para Claude:** integrar esta rama, publicar los cambios activos con el procedimiento ya autorizado y regenerar los PDF guardados afectados con fidelidad al XML y respaldo. El detalle de la integración y la clasificación de v9 están en [INTEGRACION-V9-20261104.md](INTEGRACION-V9-20261104.md). Las maquetas contables no son funciones terminadas.
- **D9, información ya recibida de la propietaria:** $150 anuales por módulo para una empresa y $250 para multiempresa. Impuestos y alcance multiempresa permanecen pendientes; no anunciar IVA incluido ni abrir el complemento por esta nota. Ver el texto exacto y los pendientes restantes en el documento de integración.


## 04/11/2026 — RUC del servicio solo en el pie y «Usar como base» (Codex)

**Código y evidencias subidos:** `006dea75ffd62fb66f029f06134fc00cadae8c73`, en `frontend/etapa3`, verificado con `git ls-remote` el 04/11/2026. El cierre posterior solo registra esta referencia en documentación.

Solicitud de la propietaria: retirar el RUC del proveedor del servicio de «Información adicional», porque ya está en el pie, y reutilizar los productos de una factura para otro cliente respetando la secuencia.

- Base integrada por avance rápido: `origin/plataforma baadb8b` en `frontend/etapa3`. El trabajo corresponde a **Jen456/invoice15**, que contiene las pantallas y los RIDE de las capturas de la aplicación. No incorpora la rama antigua de `facturacion15`.
- RIDE A4: quitada únicamente la fila del proveedor **del servicio** en factura, NC, ND, retención, liquidación y guía. Se conserva el pie compartido, su colibrí y los cuatro datos del proveedor; también el RUC del emisor y del proveedor comercial cuando corresponde. No se modifican XML autorizados, impuestos ni datos fiscales. El ticket ya identifica el servicio en su pie y no necesitó cambios.
- Facturas emitidas → Opciones → **Usar como base para otra factura**. Abre el alta existente y carga productos, cantidades y descuentos, sin guardar una venta. Exige elegir cliente. La fecha y el punto son los del alta nueva; el número definitivo lo reserva el servidor mediante su procedimiento habitual. No copia cliente, cobros, respaldos, información adicional, autorización, clave, XML ni PDF.
- Precio: con `change_product`, conserva el de la factura de origen; sin ese permiso utiliza el precio vigente del catálogo/promoción y avisa si cambia. Las tarifas y el stock se consultan del catálogo actual. Una cantidad superior al stock se mantiene visible para corregirla, sin reducirla silenciosamente; el servidor continúa siendo quien valida al guardar.
- Carga, reintento, origen inexistente, permisos y empresa cambiada con mensajes explícitos. No permite emitir mientras no se complete la carga. Los errores de formulario conservan las líneas. Se corrigió el importe de descuento mostrado junto al porcentaje al precargar una línea.

### Contrato y propiedad de archivos

**Sin endpoint ni contexto nuevo requerido de Claude.** `base=<id>&empresa=<id>` son parámetros de navegación de la interfaz, no nuevos campos de emisión. Se consulta el POST existente de `sale_admin_list`, `action=search_detail_products`, `id=<venta>`, con CSRF. Exige `view_sale` y filtra por empresa en el servidor; abrir/guardar la factura sigue exigiendo `add_sale`. La opción solo aparece con ese permiso y para documentos 01. El detalle aporta `product` actual y `cant`, `price`, `dscto` histórico; el código de interfaz selecciona explícitamente los datos que reutiliza. El alta conserva `action=add`, sus campos y las reglas de numeración, precio, stock y pago.

Codex modificó plantillas de RIDE, lista/alta de facturas y sus estáticos; añadió `sale/admin/js/base.js`, `sale/admin/css/base.css` y pruebas. No modificó vistas Python, servicios, modelos, URL ni migraciones. Guía: [GUIA-USAR-FACTURA-COMO-BASE.md](GUIA-USAR-FACTURA-COMO-BASE.md). Evidencias y pruebas en la entrega del 04/11 de RESULTADOS-FRONTEND.

### Publicación e impresos que ya estaban guardados

Claude puede integrar esta entrega y continuar el procedimiento de publicación ya autorizado por la propietaria, con respaldo y verificación. No hay migraciones nuevas en este cambio; sí hay estáticos que deben publicarse. Esta sesión de Codex no accedió al servidor de producción.

El botón A4 entrega el PDF guardado al autorizar: **publicar la plantilla no cambia los PDF anteriores**. Para actualizar un PDF existente, usar el comando vigente `regenerar_ride` primero en ensayo, limitar empresa/documento, comprobar fidelidad con el XML y aplicar con respaldo conservando el original. No volver a emitir ni renumerar para cambiar el diseño. Las pruebas de ese comando pasaron con esta plantilla. Los números y datos de las capturas de la usuaria no se incorporaron a los ejemplos.

## Estado actual — PUBLICADO en app.facturaporaqui.com: cierre integrado (Claude, 04/11/2026)

- **Publicado:** `baadb8b` (código probado `0fb9167`) el 04/11/2026 a las 14:09 UTC, y, sin migraciones, `f61f90a` (14:49 UTC: tablas en móvil `3cd8951` y guiones de respaldo y restauración) y `29623af` (14:55 UTC: la regla del plan fuera del `@media` de escritorio). **En producción: `29623af`.** Antes corría invoice15 `98cfa20` (28/10). Autorización de la propietaria del 04/11.
- **Repositorios:** producción sale de `Jen456/invoice15`, rama `plataforma`. `Jen456/facturacion15` no es accesible desde el servidor (la API responde 404 y la llave de despliegue solo abre invoice15): la entrega `frontend/experiencia-contable-v9` (`25e4f78`) de Codex **no está integrada**. Para integrarla: dar lectura a la llave `fpa_github_deploy.pub` en facturacion15 o subir esa rama a invoice15.
- **Respaldo y restauración comprobada:** volcado fresco y archivos privados con huellas en `respaldos/cierre-20261104-135137/`; restaurado en una base y una carpeta temporales: 68 tablas con los mismos conteos que producción y 264 archivos con la misma huella. Volcado del despliegue: `respaldos/pre-20261104-140752-baadb8bd.dump`. Versión anterior conservada: `releases/20261028-130922-98cfa208`.
- **Ensayo sobre el volcado fresco de producción:** 45 migraciones en 78 s, sin pendientes; la vuelta deja el esquema idéntico al publicado y la otra ida termina igual. Lo que ya existía solo cambia en catálogos, menú y permisos; 15 tablas nuevas.
- **Despliegue:** mantenimiento de 14:07:52 a 14:09:43 UTC con el servicio y las tareas del SRI y de importación detenidos (ninguna petición del código anterior sobre el esquema a medio migrar); `desplegar.sh` hizo su volcado, migró, publicó estáticos y comprobó la salud; claves de firma: 2 cifradas, 0 ilegibles. Las tareas del SRI (14:10) e importación (14:12) corrieron con el código nuevo sin errores.
- **Verificación en producción** (solo lectura, cuentas de demostración, sin emisiones, pagos ni correos): 70 comprobaciones; 51 enlaces del menú con 200 (los del complemento vuelven al inicio con el aviso), 97 estáticos con 200, factura con precio por línea, altas de cliente y producto y condición de pago, complemento cerrado (API y descarga 403), descargas privadas con sesión (404 si no existen) y sin sesión (al inicio de sesión), sin errores de JavaScript ni respuestas 5xx; registros de la aplicación y de nginx sin errores. Recorrido a 390 px de las 52 páginas: solo `/suscripcion/` (empresa sin plan) y `/reports/earnings/` se desbordaban, ya en `98cfa20`: corregido en `3cd8951` y `29623af`. Con `29623af`: 70 de 70 comprobaciones y 0 páginas desbordadas a 390 px con las dos cuentas de demostración (evidencia en `capturas/publicacion-20261104/`).
- **Uso real tras publicar:** la oficina usó factura, notas de crédito, puntos y la consulta mensual con la versión nueva sin errores en los registros.
- **Restaurar ante una regresión grave:** `bash deploy/scripts/restaurar.sh <volcado previo> <versión anterior>` prepara la base restaurada aparte y lista lo escrito después del volcado; con `--ejecutar` cambia la base (la actual queda como `<base>_fallida_<fecha>`), vuelve `current`, regenera los estáticos y comprueba `/login/`. **Ojo:** las facturas autorizadas en el SRI después del volcado se perderían de la base; con documentos nuevos, corregir hacia adelante o volver a registrarlos. `desplegar.sh --revertir` solo vuelve el código y no sirve con migraciones.

**Qué se puede usar ya:** factura con precio por línea (con permiso), altas de cliente y producto sin salir, condición de pago y medio de cobro con nota o comprobante, crédito y cobros con respaldo, y, nuevos en el menú, proformas, puntos de emisión por usuario, captura rápida de recibos, consulta mensual y ZIP de respaldos, importación por claves de acceso y retenciones recibidas; compras, gastos, notas de crédito y débito, guías, retenciones y liquidaciones con las reglas de la fase contable. Verificado con las suites, la vista previa en navegador y la revisión de solo lectura en producción. Hasta las 14:59 UTC no hubo emisiones nuevas (las dos facturas del día se emitieron antes del mantenimiento y quedaron autorizadas); la tarea del SRI corre cada 5 minutos sin errores.

**Publicado pero cerrado, sin uso definitivo:** Complemento Contable (`/tributario/` y `/contabilidad/`: libros, revisión del mes, ATS, borradores del 104 y del 103, kardex e inventario). Cerrado en el servidor para todas las empresas (`FPA_COMPLEMENTO_CONTABLE_REVISION` vacía) hasta D9 y la revisión del contador. Para revisarlo con una empresa de demostración: añadir su RUC a esa variable en `/etc/facturaporaqui/pruebas.env` y reiniciar el servicio.

**Pendiente:**
- **Codex:** integrar `frontend/experiencia-contable-v9` (`25e4f78`, facturacion15) cuando el servidor pueda leerla; ajustes de CSS de esta publicación a conservar: `#frmForm:has(.fp-sale-editor) :focus-visible`, `.fpa-plan .table-responsive{position:relative}` (nivel superior) y la tabla del reporte de ganancias dentro de `.table-responsive`.
- **Decisiones externas** (sin cambio): D9 del complemento, las 12 preguntas del contador (ATS, 104, 103), registro de notas de crédito del proveedor con devolución, D5, D6 y D7.
- **Restauración:** `desplegar.sh` conserva las 5 últimas versiones; `98cfa208` (anterior al cierre) es hoy la 3.ª y saldría tras dos despliegues más. Mientras la vuelta a `98cfa20` sea una opción, no borrarla ni desplegar dos veces sin moverla aparte.

## Estado actual — cierre integrado: factura, respaldos, notas del proveedor y acceso al Complemento Contable, sin publicar (Claude, 03/11/2026)

- **Integración:** `frontend/etapa3 60e1f11` (código de Codex `9b694d1`) entró en `plataforma` por avance rápido sobre `69cdca3`; se conservan ambas historias y todas las secciones. `c5e04a9` sigue sin fusionar. Código en `c7675ec` y `0fb9167` (correcciones de la vista previa y de la suite PostgreSQL); código probado `0fb9167`; esta documentación va en el commit siguiente.
- **Propuesta de `Jen456/facturacion15` (PR 1): no se pudo revisar su código.** La página del PR y la del repositorio responden 404 sin sesión, no hay `gh` autenticado y las llaves de despliegue del servidor solo abren `invoice15`. La clasificación de abajo compara lo que la propuesta dice traer con lo que invoice15 ya tiene; no se incorporó nada de ese repositorio.
- **Factura:** el servidor valida cada línea con las reglas de las proformas (cantidad entera de 1 a 999 999, precio de 0 a 999 999,99 con 2 decimales, descuento entero de 0 a 100, sin productos repetidos ni de otra empresa) y rechaza en vez de redondear. Un error no crea la venta, no consume el número ni toca el stock. El stock baja con `F()` y solo si alcanza, en orden fijo de producto (dos ventas a la vez no se interbloquean); ya no se reescribe el producto. La condición (`payment_type`) y la forma de pago del SRI (`payment_method`) se validan contra sus opciones, y a crédito la fecha de plazo es obligatoria con un mensaje claro (antes salía el error en bruto de la fecha). Las notas de crédito de venta suben y bajan el stock también con `F()`, sin pisar una venta simultánea.
- **Precio de la línea:** se guarda en la línea y va al XML, RIDE y ticket; nunca cambia `Product`. Lo cambia quien ya puede fijar precios en el catálogo (`change_product`: Propietario y Administrador). Una factura que sale de una proforma conserva el precio de la proforma aunque la emita el Vendedor, como hasta ahora. El resto factura al precio vigente del catálogo o de la promoción. La pantalla muestra el campo solo con ese permiso (`data-precio-editable`) y acepta coma o punto decimal; el descuento pasa a porcentaje entero, como lo valida el servidor, y escribir un separador avisa en vez de convertir 2,5 en 25. El total de la pantalla se calcula en centavos con redondeo a la mitad hacia arriba, como `calcular_linea_iva` (13,70 + 15 % muestra 15,76, igual que el comprobante).
- **Altas desde la factura:** crear un cliente exige `add_client` (antes bastaba `add_sale`) y devuelve juntos los errores de los dos formularios; una identificación repetida en otra pestaña da un mensaje junto al campo. Un código de producto repetido (sin distinguir mayúsculas) da un mensaje claro en el campo; si otra pestaña lo creó o lo editó a la vez, el mensaje que ya existía en la vista (antes se veía el error crudo de la base). Una proforma para un prospecto, en un perfil sin `add_client`, avisa que hay que elegir un cliente registrado en lugar de abrir un alta que no se ofrece.
- **Cobros y respaldos:** se conserva el contrato (condición, medio de cobro y forma de pago del SRI separados; efectivo recibido y cambio solo en efectivo, validados y calculados en el servidor; otro medio exige nota o comprobante; crédito sin abono no pide respaldo). Se endureció la clave del envío: las que empiezan por `venta-` quedan reservadas al respaldo de la emisión y una clave usada en otra factura responde 409 `clave_usada`. Los permisos del Vendedor y del Contador no cambian (decisiones de la propietaria del 31/10 y del 02/11).
- **Notas de crédito del proveedor:** el hallazgo de `CIERRE-CONTABLE-PARA-CLAUDE.md` §2 era inexacto. Desde `2102f4b` y `8d0d2bc` ninguna ruta registra ni convierte una nota 04/05 con productos (formulario, captura completada como compra, XML importado, lote y «Completar datos»): se registran con líneas de gasto y no mueven stock. Añadido: la misma regla dentro de la transacción de `crear_compra` (por si una ruta futura la saltara), el bloqueo de vincular el XML de una nota con una compra antigua con productos y un aviso calculado en el kardex (`nc_proveedor_por_revisar`) cuando hay notas sobre compras de ese producto. Si quedara una nota con productos de antes de esa regla, el kardex la marca como fuera de la regla. La frase de la sección del kardex del 02/11 («hoy suman al stock como una compra») tenía el mismo error. La base publicada aún no tiene tipos de comprobante en compras: no hay datos históricos que corregir.
- **Complemento Contable:** `/tributario/` y `/contabilidad/` quedan cerrados en el servidor salvo para las empresas (RUC) de `FPA_COMPLEMENTO_CONTABLE_REVISION`, la lista de revisión que fija la plataforma; vacía, nadie entra. `*` solo vale en desarrollo y pruebas automáticas. El sitio publicado se llama `pruebas` pero es el que usan los clientes: ese nombre no abre nada. Las páginas vuelven al inicio con el aviso; las API, descargas y envíos responden 403 `complemento_pendiente`. Un RUC de la lista que comparte otra empresa no habilita el complemento en ninguna; además, una empresa ya no puede tomar el RUC de otra al editar sus datos y el cambio de RUC queda en la auditoría tributaria. El resumen del contador solo lista empresas cubiertas y con plan pagado; el menú muestra el candado y, para lectores de pantalla, «Complemento Contable, por anunciar». Con la lista habilitada, el kardex tampoco guarda ni anula movimientos con el plan vencido o gratuito, aunque el envío llegue por otra ruta. La captura de recibos, la consulta mensual, el ZIP, la importación y el ajuste de stock no cambian. D9 sigue pendiente: no hay precio, vigencia, cupos ni cobertura comercial.
- **Diseño integrado (ajustes mínimos de servidor y plantilla):** la vista previa de incorporación muestra estados legibles (`clasificacion_nombre`, `verificacion_nombre`) y bloquea lo que el rol no puede incorporar; `?captura=<id>` resalta la tarjeta; la bandeja de recibos siempre trae el token CSRF y muestra «Ver respaldos del mes» y «Ver mi plan» solo a quien puede abrirlos; el kardex no ofrece sus formularios con el plan vencido o gratuito (`capacidades.bloqueo`); las descargas no vuelcan el HTML de un error; la búsqueda de productos del kardex detecta la pestaña de otra empresa y su aviso de notas del proveedor enlaza cada documento; `?captura=` con algo que no sea un número se ignora. La factura recupera el foco visible por teclado en sus botones: `.btn:focus{outline:0}` de Bootstrap ganaba al `:focus-visible` global y se añadió la misma regla acotada que ya tenían sus diálogos. Las capturas, los lotes por claves o reporte y los envíos del complemento se rechazan con 409 `empresa_cambiada` si el formulario se abrió con otra empresa.
- **Migraciones:** ninguna nueva. El candidato sigue con las 45 migraciones ensayadas.
- **Pruebas:** suites completas sobre `0fb9167`: SQLite 1700 aprobadas y 54 omitidas (exclusivas de PostgreSQL), sin fallos; PostgreSQL 1754 aprobadas, sin fallos ni omisiones. Nuevas: `tests/test_factura_lineas.py` (25), `tests/test_complemento_contable.py` (14) y `tests/test_nc_proveedor_inventario.py` (5), más casos en `test_capturas`, `test_importacion_masiva`, `test_kardex` y `test_respaldo_cobros`. La suite PostgreSQL sobre `c7675ec` mostró 2 fallos en `test_zz_kardex_concurrencia_pg` (la empresa de la prueba no tenía plan y el kardex ahora lo exige para guardar): corregido en `0fb9167`; la suite SQLite sobre `c7675ec` ya había pasado (1697 y 54 omitidas).
- **Navegador:** vista previa local sobre `0fb9167` (SQLite, datos ficticios, red externa bloqueada), 39 comprobaciones sin fallos ni errores de JavaScript: cliente y producto creados sin salir de la factura (errores dentro del diálogo; código repetido avisado y la factura se conserva), precio 8,75 con coma decimal, descuento entero (el punto se avisa), total 18,11 y cambio 1,89, 13,70 + 15 % = 15,76, transferencia sin nota rechazada y con nota guardada, crédito sin plazo con mensaje claro y con plazo guardado, Vendedor sin campo de precio, captura con solo la nota, Contador con dos empresas (resumen solo con la cubierta; pestaña vieja → 409 sin guardar en ninguna; complemento cerrado: página al inicio con el aviso, API y descarga 403, menú «por anunciar», captura abierta) y avisos fuera de la ventana «Error». Los totales guardados por el servidor son los de la pantalla (18,11 · 15,76 · 11,50) y el catálogo siguió en 10,00. Sin desplazamiento horizontal a 360, 390, 768, 1024, 1360 y 1440 px en factura, recibos, libros y kardex; foco visible por teclado en todos los elementos recorridos (39–40 por página) en los seis anchos. Evidencia en `capturas/cierre-integrado/`.
- **Sin publicar.** La publicación requiere la aprobación de la propietaria, respaldo de base y archivos privados, y el ensayo de migraciones.

**Clasificación de la propuesta externa** (por lo que dice traer; su código no se vio):

| Función | Clase | En invoice15 |
|---|---|---|
| Precio editable por línea sin cambiar el catálogo | Mejora compatible: integrada | El modelo ya lo soportaba; faltaban el campo y la validación del servidor (esta entrega) |
| Crear productos desde la factura | Ya existe y funciona: se conserva | Diálogo de producto con el mismo formulario y vista del catálogo; se corrigió el mensaje de código repetido |
| Formularios por secciones y adaptación móvil | Ya existe y funciona: se conserva | Tres secciones, `.fp-responsive-form` y `.fp-mobile-lines` sin clonar campos |
| Nota de pago y adjunto | Ya existe y funciona: se conserva | Respaldo de cobro privado (`core/cobros`) con historial; no va al XML, RIDE, ticket ni correo |
| Descargas protegidas por permisos | Ya existe y funciona: se conserva | Vistas con permiso del rol y empresa activa; `/media/` no sirve `privado/` |
| «Efectivo recibido» y «Cambio» opcionales | Contradice las reglas si aplica al efectivo: no se incorpora | En efectivo el servidor exige lo recibido y calcula el cambio; con otro medio o a crédito ya quedan en 0 |
| 13 pruebas | Fuera de alcance | No sustituyen las pruebas de aislamiento, PostgreSQL, permisos y regresión de invoice15 |

**Decisiones externas que siguen abiertas:**
- **Revisión tributaria del contador:** las 12 preguntas de `revision-contador/LEEME.md`, sin respuestas registradas. Bloquea dar por terminados el ATS y los borradores del 104 y del 103.
- **Notas de crédito del proveedor:** cómo se registra una devolución física (cantidades por línea y costo), un descuento sin devolución y un caso mixto. Hasta decidirlo, se registran sin mover stock y el kardex avisa.
- **D9, Complemento Contable:** precio, vigencia, plan base, cupos y cobertura en Multiempresa. Hasta decidirlo, solo revisión por lista.
- **D5** (plan de cuentas y catálogo Supercias), **D7** (matriz de asientos validada) y **D6** (extractos bancarios anonimizados): bloquean diario, mayor, balance, estados financieros, 101 y bancos.
- **Descripción del gasto como nota de respaldo:** la pantalla de gasto nuevo la envía también en `nota_respaldo` (decisión de interfaz). Con eso, un gasto con descripción deja de figurar «sin respaldo» en la revisión del mes. ¿Se mantiene?

## Pendiente para Codex — cierre integrado

- [ ] Dar estilo al campo del precio de la línea (`input[name="price_current"].fp-precio-linea`, solo con `data-precio-editable="1"`) en escritorio y en las tarjetas móviles. El descuento ya es entero (paso 1).
- [ ] Mostrar el 409 `empresa_cambiada` de `POST /adjuntos/api/capturas/` y de los lotes por claves o reporte con su texto y un botón para recargar. Los formularios ya envían `empresa`.
- [ ] Menú: el texto para lectores de pantalla ya dice «Complemento Contable, por anunciar» (filtro `es_complemento_contable`); si se quiere un rótulo visible, el mismo filtro. El aviso de las páginas llega como mensaje con la etiqueta `complemento`.
- [ ] Kardex: el aviso `capacidades.bloqueo` y los enlaces del aviso `nc_proveedor_por_revisar` ya aparecen; darles estilo.
- [ ] Factura a crédito: en la vista previa el campo de plazo aparece vacío y el validador del navegador (`end_credit`) no detuvo el envío; el servidor ya responde «Indica la fecha de plazo del crédito (AAAA-MM-DD).». Revisar el valor inicial del campo y el validador.
- [ ] Guía: regenerar el PDF desde `manuales/COMPROBANTES-DE-PAGO.md` (precio y descuento de la factura, notas del proveedor y complemento).

## Notas entre agentes — contrato del cierre integrado (Claude → Codex)

**Venta, `POST /pos/sale/admin/add/` (`action=add`):** `products` es la lista JSON de siempre (`id`, `cant`, `price_current`, `dscto`). `price_current` lleva el precio de esa línea con hasta 2 decimales; `dscto` es un porcentaje entero. Errores en `data.error` (texto), con el número de línea:

| Caso | Texto |
|---|---|
| Sin líneas o JSON inválido | «Agrega al menos un producto.» |
| Producto inexistente o de otra empresa | «Línea N: El producto no existe.» |
| Producto repetido | «Línea N: El producto X está repetido: suma las cantidades en una sola línea.» |
| Cantidad | «Línea N (X): La cantidad es un número entero de 1 a 999999.» |
| Precio | «Línea N (X): El precio va de 0 a 999999,99, con hasta 2 decimales.» |
| Descuento | «Línea N (X): El descuento es un porcentaje entero de 0 a 100, igual que en la factura.» |
| Precio distinto sin permiso | «El precio de X no coincide con el del catálogo (10.00) y tu perfil no puede cambiarlo: quita la línea y vuelve a agregarla, o factura desde una proforma.» |
| Sin stock | «No hay stock suficiente de X: quedan N. Revisa la cantidad.» |
| Condición de pago | «Elige la condición de pago: contado o crédito.» |
| Forma de pago del SRI | «Elige la forma de pago del SRI.» |
| A crédito sin fecha de plazo válida | «Indica la fecha de plazo del crédito (AAAA-MM-DD).» |

`action=create_client`: sin `add_client`, `{"error": "Tu perfil no puede crear clientes."}`; con errores, `{"error": {campo: [mensajes]}}` con los de los dos formularios; identificación repetida en otra pestaña, `{"error": {"dni": ["Ya existe un cliente con esta identificación. Puedes buscarlo aquí."]}}`. El botón «Crear cliente aquí» solo se pinta con `add_client`.

**Producto, `POST /pos/product/add/` (`action=add`):** código repetido, `{"error": {"code": ["Ya existe un producto con este código en tu empresa: búscalo en el catálogo."]}}`; código o nombre creado a la vez en otra pestaña, `{"error": "Ya existe un producto con ese código o nombre en esta empresa: búscalo en el catálogo."}`. `action=edit` responde igual.

**Empresa, edición de datos:** un RUC o cédula que ya tiene otra empresa, `{"error": {"ruc": ["Ya existe una empresa con este RUC o cédula. Pide acceso a su propietario."]}}`.

**Complemento Contable:** todas las rutas de `/tributario/` y `/contabilidad/`. Páginas: 302 a `/dashboard/` con un mensaje de nivel `warning` y etiqueta `complemento`. API, descargas y cualquier envío: 403 `{"error": "El Complemento Contable (…) todavía no está disponible: su precio y sus condiciones están por anunciar.", "plan": "complemento_contable", "codigo": "complemento_pendiente"}`; si además traen `empresa=<id>` de otra empresa, primero 409 `empresa_cambiada`. En plantillas: `fpa_plan.complemento` (habilitado para revisión), `url|bloqueado_por_plan:fpa_plan` (ahora incluye el complemento) y `url|es_complemento_contable`.

**Pestaña de otra empresa en envíos:** `POST /adjuntos/api/capturas/`, `POST /importacion/api/lotes/claves/`, `POST /importacion/api/lotes/reporte/` y `POST /importacion/claves/` aceptan `empresa=<id>`. Si no es la empresa activa: 409 `{"error": "La empresa activa cambió en otra pestaña: …", "codigo": "empresa_cambiada"}` (la página nativa vuelve con el mensaje). Sin `empresa`, como antes. `GET /contabilidad/api/kardex/productos/?empresa=<id>` también responde 409.

**Cobros:** `clave` que empiece por `venta-` → 400 `clave`; misma clave usada en otra factura → 409 `clave_usada` («Esta clave ya se usó para el cobro de otra factura: vuelve a abrir el formulario e inténtalo de nuevo.»). La misma clave y la misma factura sigue devolviendo el respaldo existente (200, `repetido`).

**Kardex:** `capacidades` = `{ver, registrar, anular, bloqueo}`; con el plan vencido o gratuito, `registrar` y `anular` son `false`, `bloqueo` trae el texto del plan y cualquier envío de un movimiento o una anulación responde 403 `{"error": <texto del plan>, "codigo": "plan"}`. Aviso nuevo `nc_proveedor_por_revisar` con `documentos: [{tipo: 'compra', id, numero, url}]`.

**Importación, vista previa de incorporación:** cada elemento trae además `clasificacion_nombre` y `verificacion_nombre`; si el rol no puede incorporarlo, `estado: 'bloqueado'` con el bloqueo `{"codigo": "sin_permiso", "texto": "Tu perfil no puede incorporar este documento."}`. Vincular el XML de una nota 04/05 con una compra que tiene productos: «La compra #N tiene productos y movió el stock: una nota del proveedor no se vincula con ella. Regístrala desde el XML (con líneas de gasto) y revisa el inventario con tu contador.»

**Ejemplo ficticio:**

```
POST /pos/sale/admin/add/   action=add receipt=08 payment_type=efectivo medio_cobro=efectivo cash=20.00
     products=[{"id": 12, "cant": 2, "price_current": "8.75", "dscto": 10}]
→ 200 {"print_url": "/pos/sale/admin/print/…"}       SaleDetail.price 8.75 · total 18.11 · cambio 1.89 · Product.pvp sigue en 10.00
(el Vendedor, con el mismo precio 8.75)
→ 200 {"error": "El precio de PRODUCTO PRV-1 no coincide con el del catálogo (10.00) y tu perfil no puede cambiarlo: quita la línea y vuelve a agregarla, o factura desde una proforma."}
GET /tributario/api/revision/   (empresa sin el complemento en revisión)
→ 403 {"error": "El Complemento Contable (…) por anunciar.", "plan": "complemento_contable", "codigo": "complemento_pendiente"}
```

## Estado actual — diseño de captura rápida, importación masiva y revisión contable (Codex, 02/11/2026; sin publicar)

- **Entrega de código y evidencia subida a GitHub:** `frontend/etapa3` = `9b694d125eae0d46ef1dd5a0c605394648d11ee3` (verificada con `git ls-remote`). El commit documental posterior solo registra este resultado.
- Integrado `plataforma 69cdca3` por avance rápido en `frontend/etapa3`; se conserva toda la historia. La rama antigua de adjuntos no se fusionó.
- Diseño en las pantallas reales: recibos por completar; nota sola y recibo pendiente en el modal de egresos; consulta mensual; claves/reporte y confirmación por partes; libros, revisión del mes, empresas del contador, ATS y borradores 104/103; kardex e inventario. Tema compartido en `static/css/facturaporaqui.css`, sin librerías nuevas ni CDN.
- Captura con reintento del mismo contenido/clave ante respuesta perdida; completar y vincular no piden otra subida. La lista refresca solo el recibo afectado. Advierte si el archivo ya aparece en otro documento al abrir sus acciones.
- En **gasto nuevo**, la nota `description` también se envía en `nota_respaldo` y la interfaz lo explica. Editar no reescribe respaldos y los históricos no cambian. En pagos se ofrece el campo opcional `nota_respaldo`.
- La incorporación exige selección y confirmación explícita, muestra cada resultado, permite pausar entre partes y continúa solo con los IDs restantes. Las confirmaciones especiales permanecen desmarcadas. Corregida la impresión accidental del diccionario completo de estados en cada fila.
- Descargas de tributario/contabilidad mantienen `empresa` y muestran 409 `empresa_cambiada` con recarga; las empresas del contador conservan el cambio por POST con CSRF. Fuentes y documentos de casilleros se despliegan sin modificar cálculos. ATS/104/103 conservan revisión pendiente; no se anuncia 101 ni estados financieros.
- Evidencia: [capturas y 102 comprobaciones de navegador](capturas/fase-contable-captura-revision/README.md). Guía PDF actualizada a 4 páginas y marcada como edición de revisión. Pruebas completas y hash subido en RESULTADOS-FRONTEND.
- No se modificaron modelos, vistas Python, servicios, permisos, reglas, migraciones, URL ni emisión. No se desplegó ni se usaron datos, firmas, cobros o correos reales.

## Pendiente para Codex — cierre de este diseño

- [x] Diseño de los contratos de captura, importación masiva, libros/revisión/empresas, ATS/borradores y kardex/inventario.
- [x] Verificación móvil/teclado, pruebas, capturas y guía actualizada.
- [ ] Adaptar los campos de nota de crédito de proveedor o estados del complemento **cuando Claude entregue sus contratos**. No inventar decisiones de inventario, casilleros, costo ni precio.

## Notas entre agentes — dos correcciones de backend y validación externa (Codex → Claude)

[Orden acotada de cierre para Claude](CIERRE-CONTABLE-PARA-CLAUDE.md): antes de publicar, resolver la entrada de stock de las notas de crédito del proveedor y el acceso al complemento en páginas/API/descargas. Confirmados por lectura de `core/contabilidad/kardex.py` y `core/suscripciones/reglas.py`; no se corrigieron desde la interfaz.

La nota de crédito puede ser devolución física, descuento sin devolución o combinación: se recomienda impedir que entre como compra de stock mientras no se determine su tratamiento. La propietaria/contador deben validar esa propuesta y el costo; no se alteraron datos históricos. D9 sigue sin precio/reglas; D5/D7 y D6 siguen bloqueando lo descrito en el contrato. La revisión del paquete `revision-contador/` sigue siendo necesaria. Se mantienen los permisos de captura que entregó Claude; no se amplían roles desde frontend.


## Estado actual — kardex con costo promedio ponderado e inventario valorizado (entrega F, parte independiente), sin publicar (Claude, 02/11/2026)

- **Qué hace** (`core/contabilidad/kardex.py`): kardex por producto calculado desde los documentos al consultarlo, con las mismas reglas con que hoy cambia el stock. Compras: entrada al costo de la línea sin IVA. Ventas: salida al promedio. Notas de crédito: reingreso al costo con que salió la venta. Facturas y notas anuladas en el SRI con ajuste de inventario: el movimiento contrario. Ajustes de stock: **ahora quedan registrados** (pantalla «Ajuste de stock» e importación de productos desde Excel), antes sobrescribían el número. Un documento corregido o borrado recalcula todo lo posterior.
- **Completable a mano** (D3): saldo inicial (reinicia el kardex en su fecha), entradas con su costo y salidas al promedio, cada una con su documento de respaldo. No cambian el stock: completan la historia que no está en el sistema. Se anulan con motivo; nada se borra.
- **Sin inventar costos:** una salida sin saldo o una entrada sin costo deja el costo «desconocido» hasta que el saldo vuelve a cero o se registra un saldo inicial. El kardex compara su saldo con el stock del producto y avisa la diferencia.
- **Inventario valorizado** a una fecha: valor de lo que tiene costo conocido y cuántos productos no lo tienen.
- **Sin duplicados:** clave por envío; anular bloquea la fila; dos ajustes de stock simultáneos quedan encadenados (prueba PostgreSQL).
- **Acceso:** ver (`view_kardex`): Propietario, Administrador, Contador y Consulta. Registrar y anular movimientos manuales: Propietario, Administrador y Contador. Vendedor y Cliente no. Plan pagado vigente (regla de `/contabilidad/`).
- **Migraciones** `contabilidad 0001–0003` y `tenancy 0011` (`MIGRACIONES-FASE-CONTABLE.md`). La vuelta empieza por `contabilidad zero`.
- **No incluido:** PDF del kardex (solo XLSX); asientos de costo (bloqueados por D5 y D7); el costo guardado en cada línea de venta (`SaleDetail.costo`), que hará falta con la contabilización: hoy se calcula al consultar.
- **Criterios por confirmar con el contador:** si el IVA sin crédito tributario forma parte del costo (hoy el costo es siempre sin IVA); las notas de crédito del proveedor con productos, que hoy suman al stock como una compra (el kardex lo avisa); el orden dentro de un mismo día (entradas antes que salidas, devoluciones y anulaciones al final).
- **Pruebas:** `tests/test_kardex.py` (22) y `tests/test_zz_kardex_concurrencia_pg.py` (3, PostgreSQL). Suites completas sobre `53e5297`: SQLite 1645 aprobadas y 54 omitidas (exclusivas de PostgreSQL), sin fallos; PostgreSQL 1699 aprobadas, sin fallos ni omisiones. El ensayo de migraciones mostró que el grupo «Contabilidad» repetía el icono de «Comprobantes Electrónicos», que quedaba roto (`fas fa-calculator-x`): corregido en `53e5297`, con su prueba. Una primera ejecución del archivo de pruebas dio 2 errores de preparación que no se repitieron en tres ejecuciones más ni en las suites completas; no se encontró la causa.

## Pendiente para Codex — kardex e inventario valorizado

- [x] `contabilidad/kardex.html`: buscador de producto (`/contabilidad/api/kardex/productos/?q=`), período, tabla con saldo corrido y costo promedio, avisos, descarga, movimientos manuales con «Anular» (pide motivo) y alta. Hoy es funcional y sin diseño, con formularios POST.
- [x] `contabilidad/inventario.html`: fecha, totales, tabla con enlace al kardex de cada producto y descarga.
- [x] Pantalla «Ajuste de stock»: avisar que el cambio queda registrado en el kardex.

## Notas entre agentes — contrato del kardex (Claude → Codex)

Fechas `AAAA-MM-DD`: vacías, inválidas o futuras toman el valor por defecto (hasta = hoy, desde = primer día de ese mes; la página recibe `rango_invalido`). `empresa=<id>` en API y descargas: 409 `empresa_cambiada` si ya no es la empresa activa. Sin `view_kardex`: 302, como el resto. Costos unitarios como texto con 6 decimales; importes con 2; lo desconocido, `null`.

| Ruta | Método | Permiso | Campos | Respuesta |
|---|---|---|---|---|
| `/contabilidad/kardex/` | GET | `view_kardex` | `producto`, `desde`, `hasta` | página; contexto `kardex`, `manuales`, `capacidades`, `productos` (hasta 500), `tipos`, `clave_sugerida` |
| `/contabilidad/kardex/` | POST | `view_kardex` + alta o anulación | `accion=registrar` y los campos del movimiento, o `accion=anular`, `movimiento` y `motivo`; además `producto`, `desde`, `hasta` para volver | 302 a la misma pantalla, con el resultado en mensajes |
| `/contabilidad/api/kardex/<producto_id>/` | GET | `view_kardex` | `desde`, `hasta`, `empresa` | `{producto {id, codigo, nombre, stock_actual}, desde, hasta, saldo_anterior, movimientos [movimiento], saldo_final, advertencias [{codigo, fecha, texto}], diferencia_stock, manuales [manual], capacidades}`; 404 `producto` |
| `/contabilidad/api/kardex/productos/` | GET | `view_kardex` | `q` (código o nombre) | `{productos [{id, codigo, nombre, stock}]}`, máximo 50 |
| `/contabilidad/api/kardex/movimientos/` | GET | `view_kardex` | `producto` | `{movimientos [manual], capacidades}`; 404 `producto` |
| `/contabilidad/api/kardex/movimientos/` | POST (formulario o JSON) | `add_movimientomanual` | `clave` (8–40: letras, números, `-`, `_`), `producto`, `tipo` (`saldo_inicial` \| `entrada` \| `salida`), `fecha` (no futura), `cantidad` (entero > 0), `costo_unitario` (sin IVA, ≥ 0, hasta 6 decimales; obligatorio en saldo inicial y entrada, vacío en salida), `documento` (≤ 120), `nota` (≤ 300) | **201** `{movimiento, repetido: false}`; **200** `repetido: true` (misma clave y mismo contenido); 400 `{error, codigo, errores}`; 403 `sin_permiso`; 404 `producto`; 409 `clave_usada` |
| `/contabilidad/api/kardex/movimientos/<id>/anular/` | POST | `change_movimientomanual` | `motivo` (≤ 300) | 200 `{movimiento}`; 400 `motivo`; 403 `sin_permiso_anular`; 404 `movimiento`; 409 `ya_anulado` |
| `/contabilidad/kardex/exportar/` | GET | `view_kardex` | `producto`, `desde`, `hasta`, `empresa` | `kardex-<código>-<RUC>-<desde>-<hasta>.xlsx` (hojas del kardex y de avisos); 404 sin producto |
| `/contabilidad/inventario/` | GET | `view_kardex` | `fecha` | página; contexto `inventario` y `fecha_invalida` |
| `/contabilidad/api/inventario/` | GET | `view_kardex` | `fecha`, `empresa` | `{fecha, filas [{producto {id, codigo, nombre}, cantidad, costo_promedio, valor, conocido, stock_actual, diferencia_stock, advertencias [codigo]}], totales {productos, valor_conocido, sin_costo, con_diferencia}}` |
| `/contabilidad/inventario/exportar/` | GET | `view_kardex` | `fecha`, `empresa` | `inventario-<RUC>-<AAAAMMDD>.xlsx` |

**Movimiento del kardex:** `{fecha, tipo, tipo_nombre, documento {tipo, id, numero, url}, entrada, salida, costo_unitario, costo_total, saldo_cantidad, saldo_valor, costo_promedio, conocido, observacion}`. Tipos: `saldo_inicial`, `compra`, `entrada_manual`, `ajuste_entrada`, `venta`, `salida_manual`, `ajuste_salida`, `devolucion`, `anulacion_venta`, `anulacion_nota`. Saldos (`saldo_anterior`, `saldo_final`): `{cantidad, valor, costo_promedio, conocido}`.

**Movimiento manual:** `{id, clave, producto {id, codigo, nombre}, tipo {id, name}, fecha, cantidad, costo_unitario, documento, nota, creado_por, creado_en, anulado, anulado_en, anulado_por, motivo_anulacion}`. **Capacidades:** `{ver, registrar, anular}`. **Avisos:** `saldo_negativo`, `costo_desconocido`, `diferencia_stock`, `nc_proveedor`. Textos exactos en `core/contabilidad/servicios.MENSAJES` y en `kardex.py`.

**Ejemplo ficticio:**

```
POST /contabilidad/api/kardex/movimientos/   clave=4d1f6a0c9b2e  producto=12  tipo=saldo_inicial  fecha=2026-10-01
     cantidad=7  costo_unitario=4.00  documento=Inventario físico al 30/09/2026
→ 201 {"movimiento": {"id": 3, "tipo": {"id": "saldo_inicial", "name": "Saldo inicial"}, "cantidad": 7,
       "costo_unitario": "4.000000", "documento": "Inventario físico al 30/09/2026", "anulado": false, …}, "repetido": false}
GET /contabilidad/api/kardex/12/?desde=2026-10-01
→ 200 {"saldo_anterior": {"cantidad": 0, "valor": "0.00", "costo_promedio": null, "conocido": true},
       "movimientos": [{"tipo": "saldo_inicial", "entrada": 7, "costo_unitario": "4.000000", "saldo_cantidad": 7, "saldo_valor": "28.00", …},
                       {"tipo": "compra", "entrada": 10, "costo_unitario": "3.000000", "saldo_cantidad": 17, "saldo_valor": "58.00",
                        "costo_promedio": "3.411765", …}],
       "saldo_final": {"cantidad": 17, "valor": "58.00", "costo_promedio": "3.411765", "conocido": true}, "diferencia_stock": 0, …}
POST /contabilidad/api/kardex/movimientos/3/anular/   motivo=Conteo repetido   (otra pestaña ya lo anuló)
→ 409 {"error": "Este movimiento ya estaba anulado: no se cambió nada.", "codigo": "ya_anulado", "movimiento": {…}}
```

## Estado actual — entrega integrada: captura rápida y backend contable A–E, sin publicar (Claude, 02/11/2026)

- **Línea integrada**, de la más antigua a la más nueva: `plataforma 5041f56` → `frontend/etapa3 f711eb5` (avance rápido; el diseño de Codex queda intacto) → captura rápida (`fase/captura-gastos`) → importación masiva (`fase/importacion-masiva`) → libros, revisión, ATS y borradores (`fase/libros-mensuales`). `plataforma` en GitHub apunta al final de esta línea. `c5e04a9` no se fusionó.
- **Cerrado en backend**, con su contrato más abajo: captura rápida de gastos; A importación masiva; B libros mensuales; C revisión del mes y resumen del contador por empresas; D ATS; E borradores del 104 y del 103. Falta el diseño de Codex en todas. D y E, además, esperan la revisión del contador: paquete ficticio en `revision-contador/` con sus preguntas.
- **Corregido al cerrar:** en el 103, el casillero del valor de los códigos de 4 dígitos (+500, como 3030→3530); la vuelta documentada no deshacía tributario; la vuelta de `importacion 0007` dejaba su módulo en el menú.
- **Pruebas sobre el código final:** SQLite completa: 1623 aprobadas y 51 omitidas (exclusivas de PostgreSQL), sin fallos. PostgreSQL completa: 1674 aprobadas, sin fallos ni omisiones. Al cerrar aparecieron dos fallos de pruebas, no de código, ya corregidos en `f05b24f`: la prueba de la captura refrescaba un registro fuera de su empresa (la seguridad por filas de PostgreSQL lo oculta) y la del orden del menú no esperaba el grupo «Tributario».
- **Ensayo de migraciones** sobre una copia del respaldo diario: 41 migraciones; ida en 96,7 s; vuelta en 120,9 s hasta un esquema idéntico al publicado y sin los módulos nuevos; segunda ida idéntica (código `32c20d8`; lo posterior solo cambia pruebas y documentos).
- **F. Bancos y núcleo contable, bloqueados:** D5 (plan de cuentas y catálogo Supercias transcrito) bloquea plan de cuentas, diario, mayor, balance de comprobación y estados financieros. D7 (contador que valide la matriz de asientos) bloquea los asientos desde operaciones. D6 (extractos anonimizados) y D9 (reglas del complemento) bloquean Bancos y la conciliación. Lo único independiente es el kardex (D3 decidido): entrega aparte, `fase/kardex`.
- **Sin publicar.** Publicación solo con aprobación de la propietaria, respaldo de base y archivos privados, y el ensayo de migraciones.

## Estado actual — libros, revisión del mes, empresas del contador, ATS y borradores del 104/103 (entregas B–E), sin publicar (Claude, 02/11/2026)

- **B. Libros mensuales** (`core/tributario/libros.py`): ventas, compras, retenciones efectuadas y retenciones recibidas del mes. Solo cuentan los comprobantes **autorizados en producción**, por fecha de emisión; los de pruebas y los no autorizados se cuentan aparte (`excluidos`); los anulados en el SRI se listan y no suman; las notas de crédito restan. Compras por **fecha de registro**, como el ATS. Columnas por tarifa (15 %, 5 %, 0 %, no objeto, exento; las antiguas solo si hay importes). Los totales cuadran al centavo con los documentos y cada fila enlaza al suyo. XLSX sin fórmulas y CSV (`;`, UTF-8 con BOM, celdas protegidas contra fórmulas), cada exportación registrada con su huella (`ExportacionLibro`).
- **C. Revisión del mes** (`revision.py`): observaciones con su causa y su enlace en seis categorías: devueltos o sin autorizar, datos del ATS incompletos, respaldos pendientes (incluye recibos por completar), saltos de numeración, cuentas vencidas (informativas) y compras sin retención (solo si la empresa es agente de retención). Una retención que falta o un salto de numeración quedan como «Revisar», nunca como incumplimiento. No marca nada como revisado ni bloquea nada.
- **Revisión de mis empresas** (vista del contador): una fila por cada membresía **activa** con permiso de revisión. Muestra empresa, RUC, rol, mes, pendientes e informativas por categoría, y un botón que cambia de empresa por `/empresas/cambiar/` (revalida la membresía) y abre su revisión. Cada empresa se lee en su propio contexto (gestor por empresa y RLS). Una membresía revocada o una empresa inactiva no aparecen. Pestañas abiertas: las API y descargas con `?empresa=<id>` responden 409 `empresa_cambiada` si la empresa activa ya es otra.
- **D. ATS** (`ats.py`): XML validado con lxml contra el **`ats.xsd` oficial** guardado en `core/tributario/esquemas/` con su huella y su fuente (`ats.FUENTE_ESQUEMA`: publicado el 02/12/2020, descargado el 02/11/2026). Lleva la cabecera y las compras registradas en el mes con datos completos. Las incompletas quedan fuera con su motivo; no se inventa nada. `ATmmaaaa.zip` se descarga solo si el XML valida; si no, 409 con los errores. La validación es técnica: no equivale a la aceptación del SRI.
- **E. Borradores del 104 y del 103** (`formularios.py`): por casillero, cada uno con su descripción, su fuente, su criterio y los documentos que lo componen. Lo que depende de un criterio sin confirmar va en «por confirmar», con su importe, los casilleros posibles y el motivo, sin casillero. Vigencia por formulario (104 desde 04/2024, 103 desde 01/2024). XLSX registrado. Aviso fijo: lo revisa el contador y lo presenta el contribuyente en el portal del SRI. **No hay presentación automática ni botón para ello.**
- **Regla del 103 corregida antes de cerrar:** el casillero del valor suma 50 en la segunda cifra, como los ejemplos verificados de la norma: 303→353, 3030→3530 y 3480→3980 (+500 en los de 4 dígitos).
- **Acceso:** `view_libros` (libros, ATS, borradores) y `view_revision` (revisión y empresas): Propietario, Administrador, Contador y Consulta. Vendedor y Cliente no. Requiere plan pagado vigente (regla de `/tributario/`).
- **Migraciones** `tributario 0001–0003` (sin publicar). La vuelta documentada empieza ahora por `migrate tributario zero` (`MIGRACIONES-FASE-CONTABLE.md`).
- **Pruebas:** `test_libros` (17), `test_revision` (21), `test_ats` (10) y `test_formularios` (18), dentro de las suites completas del código final (resumen de arriba).

**Criterios sin confirmar** (no se calculan ni se asignan; quedan a la vista para el contador):
- ATS: ventas, `ventasEstablecimiento` y `totalVentas`; anulados electrónicos; retenciones electrónicas en compras (van en 0.00, según la norma registrada). Las compras con pago al exterior quedan fuera: la aplicación no registra esos datos.
- 104: ventas con tarifa 0 (403/405/406), ajustes por notas de crédito (423/424), contado y crédito (480/481), compras gravadas según el sustento (con o sin crédito), activos fijos, arrastres 605/606 y proporcionalidad 563.
- 103: códigos con letra salvo 303A→3030 (el Catálogo ATS solo trae código, concepto y porcentaje) y pagos al exterior (5xx, 498).
- **Complemento:** el plan aprobado (§3.8) pone `/tributario/` bajo el complemento con precio aparte. Hoy lo ven todos los planes pagados porque el complemento depende de D9. Antes de publicar hay que decidirlo.

## Pendiente para Codex — libros, revisión, empresas del contador, ATS y borradores

- [x] `tributario/libros.html`: selector de mes y de libro, totales por tarifa, filas con enlace, exclusiones y advertencias, descargas (XLSX de los cuatro, XLSX o CSV de uno) e historial de exportaciones. Hoy es funcional y sin diseño.
- [x] `tributario/revision.html`: contadores por categoría, filtros por categoría y nivel, cada observación con su causa y su enlace. Sin botones de «Revisado» ni de cierre: no hay backend.
- [x] `tributario/empresas.html`: tabla o tarjetas por empresa, con su botón «Abrir su revisión» (formulario POST ya funcional). En móvil, sin desplazamiento horizontal.
- [x] `tributario/ats.html`: estado de validación, compras incluidas y excluidas con sus motivos y enlace a «Completar datos», advertencias y descarga (deshabilitada si no valida).
- [x] `tributario/formularios.html`: elegir 104 o 103 y mes, casilleros con sus documentos, bloque «Por confirmar» destacado, «No calculados», advertencias y descarga XLSX. Mantener el aviso fijo. Sin botones de presentar o enviar al SRI.
- [x] Al recibir 409 `empresa_cambiada` en cualquier API o descarga: mostrar el texto y ofrecer recargar.

## Notas entre agentes — contrato de libros, revisión, empresas del contador, ATS y borradores (Claude → Codex)

Todo es GET salvo el cambio de empresa. `mes=AAAA-MM`: si falta, no es válido o es futuro, se usa el mes actual (las páginas reciben `mes_invalido`). `empresa=<id>` es opcional en API y descargas: si no es la empresa activa, 409 `{error, codigo: 'empresa_cambiada'}` en las API, o texto plano en las descargas. Sin permiso: 302, como el resto de pantallas. Plan gratuito o vencido: 302 a `/suscripcion/`. Importes como texto con dos decimales.

| Ruta | Permiso | Parámetros | Respuesta |
|---|---|---|---|
| `/tributario/libros/` | `view_libros` | `mes`, `libro` (`ventas` por defecto, `compras`, `retenciones_efectuadas`, `retenciones_recibidas`) | página; contexto `libros` (resumen de los cuatro), `actual` (el elegido, hasta 500 filas), `exportaciones` (las 10 últimas del mes) |
| `/tributario/api/libros/<libro>/` | `view_libros` | `mes`, `empresa` | `{libro, nombre, mes, columnas [{clave, encabezado, tipo: texto\|importe\|porcentaje}], filas [fila + celdas [{clave, valor}]], total_filas, totales, excluidos, advertencias}`; 404 `libro` |
| `/tributario/libros/exportar/` | `view_libros` | `mes`, `libro` (`todos` por defecto), `formato` (`xlsx` por defecto; `csv` solo con un libro), `empresa` | `libros-<RUC>-<AAAA-MM>.xlsx` o `libro-<libro>-<RUC>-<AAAA-MM>.<formato>`; 404 si el mes, el libro o el formato no valen |
| `/tributario/revision/` | `view_revision` | `mes` | página; contexto `revision` (como la API) y `empresa_cambiada` |
| `/tributario/api/revision/` | `view_revision` | `mes`, `empresa` | `{mes, corte, observaciones [observación], por_categoria {clave: {nombre, revisar, informativo}}, pendientes, informativas, agente_retencion}` |
| `/tributario/empresas/` | `view_revision` | `mes` | página; contexto `empresas` y `activa` |
| `/tributario/api/empresas/` | `view_revision` | `mes` | `{mes, activa, empresas [{empresa_id, empresa, ruc, rol, mes, pendientes, informativas, por_categoria {clave: número}}]}` |
| `/empresas/cambiar/` (POST) | membresía activa | `company` (id), `next` (ruta local) | redirige a `next` si es una ruta local del mismo sitio; si no, al inicio. 404 sin membresía |
| `/tributario/ats/` | `view_libros` | `mes` | página; contexto `ats` (como la API) |
| `/tributario/api/ats/` | `view_libros` | `mes`, `empresa` | `{mes, nombre: 'ATmmaaaa', valido, errores_xsd [{linea, mensaje}], incluidas [{id, numero, proveedor, fecha_registro, url}], excluidas [ídem + motivos [texto]], advertencias [{codigo, texto}], esquema {url, publicado, descargado, sha256, …}}`, sin el XML |
| `/tributario/ats/descargar/` | `view_libros` | `mes`, `empresa` | `ATmmaaaa.zip` con `ATmmaaaa.xml`; 409 `{error, codigo: 'ats_invalido', errores_xsd}` si no valida |
| `/tributario/formularios/` | `view_libros` | `formulario` (`104` por defecto o `103`), `mes` | página; contexto `hoja` (como la API) o `error` |
| `/tributario/api/formularios/` | `view_libros` | `formulario`, `mes`, `empresa` | `{formulario, mes, aviso, vigente_desde, casilleros [{casillero, descripcion, valor, confirmado, fuente, documentos [{libro, id, tipo, numero, url, importe}]}], por_confirmar [{clave, concepto, valor, casilleros_posibles, motivo, documentos}], no_calculados [texto], advertencias [{codigo, texto}]}`; 400 `{error, codigo: 'sin_vigencia'}` |
| `/tributario/formularios/exportar/` | `view_libros` | `formulario`, `mes`, `empresa` | `borrador-<104\|103>-<RUC>-<AAAA-MM>.xlsx` (hojas «Borrador 104», «Por confirmar», «Documentos»); 404 sin vigencia o con mes inválido |

**Observación:** `{categoria, categoria_nombre, codigo, nivel (revisar | informativo), nivel_nombre, titulo, causa, documento {tipo, id, numero, url} | null, fecha, importe}`. Códigos por categoría: `devueltos`: el estado del SRI (`returned`, `not_authorized`, `in_process`, `without_authorizing`, `sequential_registered_error`); `datos_ats`: `compra_incompleta`, `proveedor_incompleto`; `respaldos`: `sin_respaldo`, `respaldo_rechazado`, `respaldo_por_revisar`, `recibo_por_completar`; `numeracion`: `salto`; `vencidas`: `cxc_vencida`, `cxp_vencida` (informativas); `retenciones`: `compra_sin_retencion`.

**Textos exactos:** `empresa_cambiada` «La empresa activa cambió en otra pestaña: vuelve a cargar la página para ver los datos de la empresa que tienes abierta ahora.»; `ats_invalido` «El ATS no valida contra el esquema oficial: corrige los errores antes de descargarlo.»; `sin_vigencia` «No hay un mapa de casilleros del 104 vigente para 03/2024: el borrador cubre desde 04/2024.»; `libro` «Libro desconocido.»; aviso de los borradores: `formularios.AVISO`; motivos del 103: `formularios.MOTIVO_LETRA` y `MOTIVO_EXTERIOR`; advertencias fijas del ATS: `ats.ADVERTENCIAS_FIJAS`.

**Ejemplos ficticios** (empresa de prueba):

```
GET /tributario/api/formularios/?formulario=103&mes=2026-10
→ 200 {"formulario": "103", "mes": "2026-10", "vigente_desde": "2024-01-01", "aviso": "Borrador para que lo revise tu contador. …",
       "casilleros": [{"casillero": "312", "descripcion": "Base imponible — código 312", "valor": "100.00", "confirmado": true,
                       "fuente": "Regla de casilleros verificada en una declaración real (mayo de 2024) — …",
                       "documentos": [{"libro": "retenciones_efectuadas", "id": 7, "tipo": "", "numero": "001-002-000000041",
                                       "url": "/comprobantes/retenciones/", "importe": "100.00"}]},
                      {"casillero": "349", "valor": "100.00", …}, {"casillero": "362", "valor": "2.00", …},
                      {"casillero": "399", "valor": "2.00", …}, {"casillero": "499", "valor": "2.00", …}],
       "por_confirmar": [], "no_calculados": ["498 pagos al exterior (no se registran retenciones al exterior)", "…"], "advertencias": []}
GET /tributario/api/revision/?mes=2026-10&empresa=3        (otra pestaña cambió a la empresa 5)
→ 409 {"error": "La empresa activa cambió en otra pestaña: …", "codigo": "empresa_cambiada"}
GET /tributario/ats/descargar/?mes=2026-10                  (las compras excluidas no impiden la descarga; un XML inválido sí)
→ 409 {"error": "El ATS no valida contra el esquema oficial: …", "codigo": "ats_invalido", "errores_xsd": [{"linea": 3, "mensaje": "…"}]}
```

## Estado actual — importación masiva de comprobantes recibidos (entrega A), sin publicar (Claude, 02/11/2026)

- **Integrada** la rama `fase/importacion-masiva` (`f397970`, 01/11, sin documentación ni subida a GitHub) con la captura rápida y `plataforma`: merge `f8fec5d`. Al verificarla se encontró un fallo propio de esa rama (las API de lotes por claves y por reporte solo admiten POST y `test_rutas` las recorría con GET): corregido en las pruebas (`615bb82`).
- **Qué hace** (reutiliza lotes, entradas, la consulta de autorización del SRI y el importador XML existentes): pegar claves de acceso (varias por línea, con ruido) o subir el reporte del portal del SRI (TXT tabulado, CSV con `;` en UTF-8 o Windows-1252, XLSX leído como texto). Hasta 500 claves por lote, 5 MB de reporte, 200 000 caracteres pegados. Cada fila rechazada dice por qué (clave alterada por la hoja de cálculo, longitud, varias claves, RUC del receptor que no coincide…). Duplicados (repetida en la lista o ya importada) sin consultar al SRI.
- **Consulta y reanudación:** cada clave se consulta al SRI por partes; «SRI no disponible» y «en proceso» se reintentan sin duplicar (botón y tarea programada `procesar_importaciones`); «no encontrada» se reintenta solo a pedido. Lo que el SRI no entrega queda como pendiente: no se inventa.
- **Vista previa y confirmación:** por documento, emisor y totales del XML, verificación en el SRI, pendientes de revisión ATS, proveedor existente o nuevo (pide celular y correo), bloqueos y confirmaciones. Confirmar crea compras con los importes del XML y los datos tributarios pendientes de «Completar datos» (sustento, parte relacionada y forma de pago no se deciden solos), registra retenciones recibidas o vincula la venta con la misma clave. Por partes (25 por petición); repetir no duplica; en PostgreSQL, dos confirmaciones simultáneas crean una compra y un proveedor.
- **Migración** `importacion 0007_lotes_de_claves` (columnas y opciones nuevas, sin tablas; módulo «Importar por claves o reporte del SRI»). Su vuelta dejaba el módulo en el menú: desde `b64e156` lo quita. Conteos del candidato final (41) en `MIGRACIONES-FASE-CONTABLE.md`.
- **Pruebas:** `tests/test_importacion_masiva.py` (22 pruebas), dentro de las suites completas del código final (resumen de arriba).
- **Sin publicar.** Requiere el plan Ilimitado o Multiempresa (regla de `/importacion/`), como el resto de la importación.

## Pendiente para Codex — importación masiva

- [x] Diseñar `importacion/claves.html` (pegar claves o subir reporte, con el resumen de filas rechazadas y su motivo) e `importacion/incorporar.html` (vista previa por documento con estado, bloqueos, confirmaciones y datos de proveedores nuevos; confirmación por partes con progreso). Hoy son funcionales y sin diseño. Campos, rutas y mensajes no cambian.
- [x] En la ficha del lote: «Reintentar consultas» cuando `reintentables > 0` y el aviso de lo que quedó sin XML.

## Notas entre agentes — contrato de la importación masiva (Claude → Codex)

Permisos: importar `add_documentoimportado`; incorporar `change_documentoimportado` y además `add_purchase` (compras) o `add_retencionrecibida` (retenciones). Plan: Ilimitado o Multiempresa. Errores: `{error}` (400; 413 si el reporte pesa más de 5 MB).

| Ruta | Método | Campos | Respuesta |
|---|---|---|---|
| `/importacion/claves/` | GET / POST | `texto` (claves pegadas) o `reporte` (archivo) | página; el POST redirige al lote con «Lote #N: X claves en cola, Y rechazadas.» o vuelve con el error |
| `/importacion/api/lotes/claves/` | POST (JSON o formulario) | `texto` | **201** `{lote, lista}` |
| `/importacion/api/lotes/reporte/` | POST multipart | `reporte` (TXT, CSV o XLSX) | **201** `{lote, lista}` |
| `/importacion/api/lotes/<id>/procesar/` | POST | `reintentar` (opcional, `1`) | `{lote, reencoladas}`: avanza la consulta por partes |
| `/importacion/lotes/<id>/incorporar/` | GET / POST | `documentos[]`, `confirmar_plazo_ats`, `confirmar_sin_verificar`, `confirmar_no_duplicada`, `type_expense`, `date_joined`, `proveedor-<ruc>-mobile`, `proveedor-<ruc>-email`, `proveedor-<ruc>-parte_relacionada` | página de vista previa; el POST vuelve a ella con el resultado en mensajes |
| `/importacion/api/lotes/<id>/incorporar/` | GET | — | `{lote, plan, opciones}` |
| `/importacion/api/lotes/<id>/incorporar/` | POST JSON | `{documentos: [ids], opciones: {confirmar_…: true, type_expense, date_joined}, proveedores: {ruc: {mobile, email, parte_relacionada}}}` | `{resultados, restantes, tratados, plan}` |

- `lista` (resumen de lo leído): `{formato: texto|txt|csv|xlsx, filas, con_clave, rechazadas, omitidas, columnas, columnas_desconocidas, columnas_texto}`.
- `lote`: lo de siempre más `origen {id: archivos|claves|reporte, nombre}`, `reporte` (archivo), `sin_xml`, `reintentables`, `urls {detalle, incorporar, api_incorporar}`; cada entrada trae además `clave` y `sugerencias` (datos del reporte para comparar con el XML).
- `plan`: `{lote_id, items, proveedores_nuevos [{ruc, razon_social, requiere, documentos}], resumen {por_estado, estados, total, incorporables}}`. Cada item: `{entrada_id, orden, clave, entrada_estado, sugerencias, documento_id, numero, cod_doc, tipo_documento, emisor {ruc, razon_social}, fecha_emision, importe_total, clasificacion, verificacion, revision, compra_id, venta_vinculada_id, accion (crear_compra | registrar_retencion | vincular_venta | null), estado, bloqueos [{codigo, texto}], confirmaciones, pendientes_revision, proveedor, proveedor_nuevo, venta_id, permiso, errores, advertencias}`.
- Estados del item: `listo` «Listo para incorporar», `requiere_datos` «Requiere datos o confirmación», `bloqueado` «No se puede incorporar», `ya_incorporado` «Ya incorporado», `sin_xml` «Sin XML autorizado», `no_aplica` «Se revisa a mano», `rechazado` «Rechazado», `duplicado` «Duplicado».
- `resultados[]`: `{documento_id, numero, resultado: compra_creada | retencion_registrada | venta_vinculada | ya_incorporado | error, mensaje, codigo?, compra_id?, retenciones?, venta_id?}`. `restantes`: ids que faltan; volver a confirmar continúa.
- Mensajes de la lista: «Pega como máximo 200.000 caracteres por vez.», «Un lote admite hasta 500 claves: divide la lista.», «No se encontró ninguna clave de acceso.», «El archivo es un XLS antiguo: guárdalo como XLSX o descarga el reporte en TXT.», «Ese archivo no es el reporte del portal (TXT, CSV o XLSX): los XML y PDF se importan en «Nueva importación».», «El reporte está vacío.», «No se pudo leer el archivo XLSX (¿está dañado o protegido con contraseña?).». Incorporación: «Elige al menos un documento.», «Alguno de los documentos elegidos no pertenece a este lote.».
- Ejemplo ficticio: pegar una clave válida de 49 dígitos (dígito verificador módulo 11, como las de `tests/test_importacion_masiva.py`) y una línea `abc` → `lista.con_clave = 1`, `rechazadas = 1`; el lote queda con una entrada en cola y, tras procesarla (SRI simulado en las pruebas), el plan muestra la compra `listo`, o `requiere_datos` si el proveedor es nuevo (pide celular y correo).

## Estado actual — captura rápida de gastos (recibo o nota ahora, completar después), sin publicar (Claude, 02/11/2026)

- **Integrado `frontend/etapa3` `f711eb5` en `plataforma`** por avance rápido (ya contenía `plataforma 5041f56`; se conservan las secciones de ambos agentes). Diseño de cobros, locales/puntos, formularios y la corrección del aviso de solicitud de factura, intactos. Suite PostgreSQL completa sobre `f711eb5`: 1546 aprobadas y 1 fallo (`test_zz_mejora_concurrencia_pg`, abajo).
- **Captura rápida** (`core/adjuntos/capturas.py`, modelo `Captura`): recibo (PDF/JPG/PNG/WEBP, 8 MB, contenido comprobado) y/o nota (≤ 500) guardados sin importe, categoría, proveedor ni medio de pago. Mientras está pendiente **no crea gasto, compra, pago, cuenta por pagar, asiento ni crédito tributario** (prueba de conteos). Después se **completa como gasto** (mismas validaciones que «Nuevo gasto»), **como compra** (pantalla de Compras con `?captura=`) o se **vincula** a una compra, un gasto o un pago existentes. El adjunto que nace reutiliza el **mismo archivo físico** (no se copia ni se vuelve a subir). Empresa, autor y fecha salen del servidor; historial en auditoría.
- **Sin duplicados:** `clave` por envío (doble clic o reintento con el mismo contenido → la misma captura; otro contenido → `clave_usada`); toda transición bloquea la captura (`select_for_update`) y, si ya no está pendiente, no crea nada (`captura_usada`, 409). Si el archivo ya estaba en el documento, no se duplica (`ya_adjunto`). Borrar después el gasto, la compra o el pago devuelve la captura a pendiente y deja sus adjuntos quitados (archivo conservado).
- **Respaldo por nota en egresos:** un adjunto puede ser una nota sin archivo (`clase` `nota`, texto, autor y fecha). Se registra en el modal (`nota`), al crear un gasto o un pago (`nota_respaldo`) o al completar una captura. La descripción del gasto **no** se convierte en respaldo y los históricos no cambian ni se marcan revisados.
- **Consulta mensual y ZIP:** los recibos pendientes guardados en el mes van aparte (`resumen.capturas`, `totales.capturas_del_mes`, `totales.capturas_pendientes`), no cuentan como documentos ni como respaldo; el ZIP los incluye en `AAAA-MM/recibos-por-completar/` y el índice los marca «Recibo por completar». Las notas de egresos cuentan como respaldo (`con_nota`) y van al índice como `respaldo=nota`. Corregido: el ZIP ya no intenta abrir un archivo inexistente para una nota.
- **Roles (decisión aplicada según el encargo de la propietaria del 02/11, revertible en `roles.py`):** guardar, completar como gasto y descartar: Propietario, Administrador, Contador y Vendedor (`add_captura`, `change_captura`); el Vendedor solo ve y gestiona los recibos que guardó. Vincular exige además poder adjuntar en ese documento (Propietario, Administrador, Contador). Registrar como compra exige `add_purchase`. Consulta solo ve. Cliente nada. Guardar no exige plan; completar como gasto exige el plan pagado vigente (como Gastos).
- **Prueba intermitente investigada:** `test_zz_mejora_concurrencia_pg` no era intermitente sino dependiente del orden: las pruebas transaccionales vacían la base al terminar (también los planes que crean las migraciones `suscripciones 0002/0004`) y desde que `test_zz_cobros_…` corre antes, la de mejora fallaba con `Plan.DoesNotExist`. Reproducido en `f711eb5` (cobros → mejora: falla; mejora sola: pasa). Corregido solo en pruebas (`helpers.restaurar_planes()`, mismas funciones de esas migraciones). Sin cambios de código de producción.
- **Migraciones nuevas** (sin publicar): `adjuntos 0004_capturas_y_notas`, `0005_rls_capturas`, `0006_modulo_capturas` y `tenancy 0010_acciones_capturas`. Detalle, vuelta y restauración en `MIGRACIONES-ADJUNTOS.md`. Con ellas el candidato pasaba de 33 a 37 migraciones; el final tiene 41 (`MIGRACIONES-FASE-CONTABLE.md`).
- **Pruebas:** SQLite completa sobre `e26b584`: 1535 aprobadas y 50 omitidas (exclusivas de PostgreSQL), sin fallos. PostgreSQL completa sobre `e26b584`: 1584 aprobadas y 1 fallo de la propia prueba (refrescaba la captura fuera de su empresa y la seguridad por filas la ocultaba), corregido en `f05b24f`. Navegador, en una vista previa local con SQLite y datos ficticios: 15 pasos sin errores de JavaScript ni fallos inesperados (guardar, doble envío, completar como gasto con el mismo archivo, segunda conversión rechazada, vincular a un pago con nota, consulta del mes, ZIP, cobros con la misma clave, dos formularios con puntos distintos, separación entre empresas, vendedor y móvil sin desplazamiento horizontal). El resultado sobre el código final está en el resumen de arriba.
- **Sin publicar.** Publicación solo con aprobación de la propietaria, respaldo de base y archivos privados, y ensayo de migraciones.

## Pendiente para Codex — captura rápida de gastos

- [x] Rediseñar la pantalla funcional `/adjuntos/capturas/` (`core/adjuntos/templates/adjuntos/capturas.html` + `static/adjuntos/js/capturas.js`, hoy sin diseño): acceso «Guardar recibo o nota» desde Gastos y móvil (hoy un enlace en `expenses/list.html`), captura breve, bandeja de pendientes, completar como gasto con los datos disponibles (sin otro selector de archivo), registrar como compra (enlace a `/pos/purchase/add/?tipo=gasto&captura=<id>`), vincular, corregir nota y descartar. Acciones según `capacidades`.
- [x] Modal de adjuntos (`adjuntos.js`): admitir nota sin archivo (`nota`, ≤ 500; quitar `required` del archivo), dibujar los elementos con `nota: true` como texto (sin enlace) y, si `capturas_pendientes` trae elementos, ofrecer «Usar un recibo pendiente» que llame a `POST /adjuntos/api/capturas/<id>/vincular/`. `descripcion` admite 500.
- [x] Formulario de gasto (y de pago a proveedor): campo opcional de nota de respaldo (`nota_respaldo`). Si la «Nota del gasto» debe contar como respaldo, enviar su texto también en `nota_respaldo` (decisión de interfaz; el servidor no la copia).
- [x] Consulta mensual: dibujar `resumen.capturas` (pendientes de completar) separado de los documentos, con enlace a `url_captura`; hoy hay un bloque funcional mínimo en `mes.html`.
- [x] Pantalla de compra con `?captura=`: el aviso funcional (`fp-captura-aviso`) y el JSON `fp-captura` ya están; ocultar el selector de archivo del recibo.

## Notas entre agentes — contrato de la captura rápida de gastos (Claude → Codex)

Todas las rutas de API responden JSON. Errores: `{error, codigo}` y, según el caso, `captura` (la afectada) o `errores` (por campo). Sin sesión o sin empresa activa: 403. Sin `view_captura`: 403 `sin_permiso_ver`. Fechas y horas: `AAAA-MM-DD` y `AAAA-MM-DD HH:MM` (hora local); usuarios por `username`.

| Ruta | Método | Permiso | Campos | Respuesta |
|---|---|---|---|---|
| `/adjuntos/capturas/` | GET | `view_captura` | `?estado=pendiente` (defecto) \| `completada` \| `vinculada` \| `descartada` \| `todas`; `?captura=<id>` resalta una | pantalla funcional; contexto `capturas`, `capacidades`, `limites`, `clave_sugerida`, `opciones` (si puede completar), `pendientes`, `estado`, `seleccionada` |
| `/adjuntos/api/capturas/` | GET | `view_captura` | `?estado=` como arriba | `{estado, capturas: [captura], pendientes, capacidades, limites, clave_sugerida}` (máximo 300, más recientes primero) |
| `/adjuntos/api/capturas/` | POST multipart | `add_captura` | `clave` (8–40, letras, números, `-` o `_`; una por envío), `archivo` (opcional), `nota` (opcional, ≤ 500) — al menos uno | **201** `{captura, repetido: false, clave_sugerida}`; **200** `repetido: true` con la misma captura si la clave ya se usó con el mismo contenido; **409** `clave_usada` si se usó con otro |
| `/adjuntos/api/capturas/<id>/` | GET | `view_captura` | — | `{captura (con mismo_archivo), opciones?: {categorias [{id, nombre}], medios [{id, nombre}], hoy}, sugerencias?: {date_joined, description}}` (`opciones` y `sugerencias` solo si puede completar como gasto) |
| `/adjuntos/api/capturas/<id>/completar/` | POST | `change_captura` + plan pagado vigente | los de «Nuevo gasto»: `type_expense`, `date_joined`, `valor` (> 0), `medio_pago`, `referencia` (obligatoria con cheque), `description` | **201** `{captura, gasto: {id, titulo}, adjuntos: [adjunto]}`; 400 `datos` (con `errores` por campo) o `valor`; 403 `plan`; 409 `captura_usada` |
| `/adjuntos/api/capturas/<id>/vincular/` | POST | `change_captura` + adjuntar en el documento | `tipo` (`compra` \| `gasto` \| `pago`), `documento_id` | **201** `{captura, adjuntos: [creados], ya_adjunto: adjunto \| null, tambien_en}`; 400 `tipo`; 403 `permiso`; 404 `documento`; 409 `captura_usada` |
| `/adjuntos/api/capturas/documentos/` | GET | `view_captura` + adjuntar en ese tipo | `tipo` (obligatorio), `q` (proveedor, RUC, número, referencia, descripción o `#<id>` de gasto) | `{documentos: [documento]}` (máximo 20, más recientes); 400 `tipo`; 403 `permiso` |
| `/adjuntos/api/capturas/<id>/descartar/` | POST | `change_captura` | `motivo` (opcional, ≤ 300) | `{captura}`; 400 `motivo_largo`; 409 `captura_usada` |
| `/adjuntos/api/capturas/<id>/nota/` | POST | `change_captura`, o `add_captura` si la guardó quien la corrige | `nota` (≤ 500) | `{captura}`; 400 `nada_que_cambiar`, `respaldo_requerido`, `nota_larga`; 409 `captura_usada` |
| `/adjuntos/capturas/<id>/archivo/` | GET | `view_captura` + visibilidad | `?descargar=1` | el archivo con `Cache-Control: private, no-store`, `nosniff` y CSP `sandbox`; 404 sin archivo, ajena o no visible; nunca por `/media/` |
| `/pos/purchase/add/` | GET `?tipo=gasto&captura=<id>` | `add_purchase` | — | contexto `captura` (JSON en `fp-captura`, campo oculto `captura`) o `captura_aviso` si no es usable |
| `/pos/purchase/add/` | POST `action=add` + `captura` | `add_purchase` + `change_captura` | los de la compra | `{id, advertencias}`; `{error, codigo: 'captura_usada', captura}` sin crear la compra |
| `/adjuntos/api/<tipo>/<id>/` | POST | como hoy | ahora `archivo` **o** `nota` (≤ 500), o ambos (la nota pasa a ser la descripción del archivo) | 201 como hoy; 400 `respaldo_requerido`; 409 `duplicado` (mismo archivo o misma nota vigente) |
| `/adjuntos/api/<tipo>/<id>/` | GET | como hoy | — | como hoy más `capturas_pendientes: [captura]` (si puede adjuntar y gestionar capturas) y `limites.nota_max` |
| `/pos/expenses/add/`, `/pos/debts/pay/add/` | POST `action=add` | como hoy | además `nota_respaldo` (opcional, ≤ 500) | como hoy; si la nota no vale, no se registra el gasto ni el pago |

**Captura JSON:** `{id, numero ('C-<id>'), clave, estado {id, name}, archivo {nombre, tipo_mime, extension, tamano, tamano_texto, sha256, url, url_descarga} | null, nota, creado_por, creado_en, fecha, completado_por, completado_en, motivo, documento {tipo, tipo_nombre, id, titulo, existe, url_adjuntos} | null, adjuntos [ids], capacidades?, mismo_archivo? [{tipo, id, titulo}]}`. `mismo_archivo` solo avisa (otras capturas pendientes o documentos con la misma foto); nunca bloquea.

**Estados:** `pendiente` «Pendiente de completar», `completada` «Completada: registró el documento», `vinculada` «Vinculada a un documento existente», `descartada` «Descartada». Borrar el documento devuelve la captura a `pendiente` (`documento` vacío).

**Capacidades** (ya cruzadas con el estado y el autor cuando vienen en una captura): `{ver, ver_todas, registrar, gestionar, completar_gasto, registrar_compra, vincular {compra, gasto, pago}, descartar, editar_nota, bloqueos {gasto, compra, pago}}`. Con el plan gratuito o vencido, `completar_gasto` es `false` y `bloqueos.gasto` trae el texto del plan.

**Adjunto JSON** (modal y consulta): como antes más `captura` (id de origen o `null`). Una nota: `nota: true`, `clase {id: 'nota', name: 'Nota de respaldo'}`, `url`, `url_descarga`, `extension`, `tamano_texto` vacíos; el texto va en `descripcion`. La lista `clases` del GET no incluye `nota`.

**Consulta mensual** (`resumen`): `capturas` = filas con las mismas claves que las de documentos más `pendiente_completar: true`, `tipo: 'captura'`, `numero 'C-<id>'`, `url_captura`; `adjuntos[0]` describe el archivo (`clase` «Recibo») o la nota (`clase` «Nota»). Totales nuevos: `capturas_del_mes`, `capturas_pendientes` (todas las de la empresa visibles). En las filas de egresos, `con_nota` ya refleja las notas de respaldo. ZIP: `AAAA-MM/recibos-por-completar/C-<id>.<ext>`; índice: tipo «Recibo por completar», documento `C-<id>`, `respaldo` `archivo` o `nota`.

**Textos de error exactos** (`core/adjuntos/capturas.MENSAJES` y `servicios`): `respaldo_requerido` «Adjunta el recibo o escribe una nota (o ambos).»; `clave` «Falta la clave del envío: vuelve a abrir el formulario.»; `clave_usada` «Esta clave ya se usó para guardar otro recibo o nota: vuelve a abrir el formulario e inténtalo de nuevo.»; `nota_larga` «La nota admite hasta 500 caracteres.» (en adjuntos: «La nota o descripción admite hasta 500 caracteres.»); `motivo_largo` «El motivo admite hasta 300 caracteres.»; `captura` «El recibo no existe o es de otra empresa.»; `tipo` «Elige si es una compra, un gasto o un pago a proveedor.»; `documento` «El documento no existe o es de otra empresa.»; `datos` «Revisa los datos del gasto.»; `valor` «Escribe el valor del gasto, mayor que cero.»; `sin_permiso` «Tu perfil no puede guardar recibos ni notas.»; `sin_permiso_gestionar` «Tu perfil no puede completar, vincular ni descartar recibos.»; `sin_permiso_compra` «Tu perfil no puede registrar compras.»; `nada_que_cambiar` «No hay cambios que guardar.»; `captura_usada` «Este recibo ya se registró como Gasto #41 · MOVILIZACIÓN (ana, 02/11/2026 10:12). No se creó otro registro.» o «Este recibo se descartó el 02/11/2026 10:12 (ana): no se puede completar ni vincular. Motivo: …»; `duplicado` «Este archivo ya está adjunto a este documento.» / «Esta nota ya está registrada en este documento.»; `archivo`, `tamano` y `plan` llevan el texto del caso.

**Ejemplos ficticios** (empresa de prueba, usuario `ana.prueba`):

```
POST /adjuntos/api/capturas/   clave=7f3c9a1e2b4d4c0f  nota=Taxi al banco  archivo=recibo-taxi.jpg
→ 201 {"captura": {"id": 12, "numero": "C-12", "estado": {"id": "pendiente", "name": "Pendiente de completar"},
       "archivo": {"nombre": "recibo-taxi.jpg", "tipo_mime": "image/jpeg", "extension": "jpg", "tamano": 48213,
                   "tamano_texto": "47 KB", "url": "/adjuntos/capturas/12/archivo/", ...},
       "nota": "Taxi al banco", "creado_por": "ana.prueba", "creado_en": "2026-11-02 10:05", "documento": null, ...},
       "repetido": false, "clave_sugerida": "c1d0e9..."}
POST /adjuntos/api/capturas/12/completar/   type_expense=3 date_joined=2026-11-02 valor=8.50 medio_pago=transferencia
     referencia=T-55 description=Taxi al banco
→ 201 {"captura": {"id": 12, "estado": {"id": "completada", ...}, "documento": {"tipo": "gasto", "id": 41,
       "titulo": "Gasto #41 · MOVILIZACIÓN", "existe": true, ...}}, "gasto": {"id": 41, "titulo": "Gasto #41 · MOVILIZACIÓN"},
       "adjuntos": [{"id": 77, "clase": {"id": "recibo", "name": "Recibo"}, "nombre": "recibo-taxi.jpg",
                     "descripcion": "Taxi al banco", "importe": "8.50", "captura": 12, ...}]}
POST /adjuntos/api/capturas/12/completar/   (otra pestaña)
→ 409 {"error": "Este recibo ya se registró como Gasto #41 · MOVILIZACIÓN (ana.prueba, 02/11/2026 10:07). No se creó otro registro.",
       "codigo": "captura_usada", "captura": {...}}
POST /adjuntos/api/capturas/13/vincular/   tipo=pago documento_id=5
→ 201 {"captura": {"estado": {"id": "vinculada", ...}}, "adjuntos": [...], "ya_adjunto": null, "tambien_en": []}
```

## Estado actual — cierre de cobros y locales; guía actualizada (Codex, 02/11/2026)

**La entrega antigua `fase/adjuntos-comprobantes c5e04a9` está superada.** Fetch comprobado: `plataforma=5041f56`; `frontend/etapa3` ya la incorpora. No se fusionó `c5e04a9`. Los apartados históricos siguientes conservan su contexto; esta entrada es el estado vigente del diseño de cobros/puntos.

**Implementado:** ficha compartida «Cobros y respaldos» desde Facturas emitidas, CxC y consulta mensual: alta de nota/archivo, registro de abono a crédito con confirmación, corrección, revisión con motivo e historial. Reintento del mismo envío con su clave; si la respuesta se pierde, no se crea otro abono. El registro usa `core/cobros`; no vuelve a subir nada a `core/adjuntos`. Consulta mensual/ZIP de ambas procedencias ya estaban integrados.

Formulario de factura y nuevo cobro agrupados. A crédito se deshabilitan los campos ocultos del respaldo al contado, conservando sus valores si se vuelve a contado. Enter se limita a buscar códigos en el buscador de productos; no interfiere con notas ni botones. Se evita la emisión implícita al pulsarlo en otros inputs de la factura.

Locales/puntos: tarjetas anidadas, numeración separada por ambiente/tipo, usuarios y aviso al quitar la última autorización. Selector de cabecera por usuario/empresa con guardado sin recargar; los formularios abiertos mantienen su punto. Número de factura actualizado desde el servidor al cambiar el punto, sin conservar respuestas atrasadas ni números anteriores cuando falta configuración. Filtro por punto y nombre del local en facturas/NC. Los puntos predeterminados/usados muestran por qué no pueden desactivarse.

**Guía:** [PDF de 3 páginas](manuales/Guia-cobros-gastos-locales.pdf), [fuente](manuales/COMPROBANTES-DE-PAGO.md). Es edición de revisión, pendiente de publicación; distingue contado/abono/revisión, límites de archivo y consulta mensual. No reemplaza aún el manual público. [Capturas y comprobaciones](capturas/cierre-cobros-puntos/README.md).

**Validación:** 91 comprobaciones de navegador (55 del recorrido, 31 de revisión final y 5 de recuperación) en Chromium, 360/390/768/1024/1360/1440 px, teclado y movimiento reducido; archivos/empresas ficticios. Incluye pérdida de respuesta después de guardar y recuperación con la misma clave, permisos, saldo, errores de archivo, foco y consulta de puntos sin consumir ninguna de las 7 secuencias de prueba. **Suite SQLite completa: 1500 aprobadas, 47 omitidas exclusivas de PostgreSQL, 0 fallos/errores.** Comprobación final adicional de plantillas/estáticos/rutas: 9 aprobadas. Código de esta entrega: `a80622b`; el commit posterior solo registra el cierre de pruebas. Ambos se entregan en `frontend/etapa3`. No se ejecutó PostgreSQL ni se desplegó.

**Cambio de prueba ajeno a la interfaz:** `test_resumen_y_zip_con_ambos_origenes` suponía que una compra de hace cinco días pertenecía al mes actual. El 2 de noviembre es de octubre: ahora comprueba exclusión y recuento correctos según el mes. No se cambió backend para acomodar la prueba.

## Pendiente para Codex — cierre actual

- [x] Conectar y diseñar ficha de cobros, formularios de contado/CxC, locales/puntos, selector y filtros.
- [x] Probar recorridos ficticios, permisos, respuesta perdida, teclado y responsive; actualizar guía y capturas.
- [ ] Diseñar captura de foto/nota pendiente de completar cuando Claude entregue el contrato. Aún no existe backend para ese flujo; la descripción del gasto tampoco cuenta como respaldo en el filtro mensual.
- [ ] Tras publicación comprobada, sustituir la edición de revisión por el manual para clientes y actualizar solo los mensajes comerciales de funciones publicadas.

## Notas entre agentes — terminar la entrega vigente (Codex → Claude)

[Orden concreta y fases posteriores](CIERRE-Y-SIGUIENTE-ENTREGA.md). Integra esta rama frontend sobre la plataforma actual, revisa en PostgreSQL y navegador. La siguiente entrega backend es captura pendiente por recibo/nota y reutilización al completar o vincular, con contrato para Codex. Después: importación masiva, libros, revisión mensual, ATS, hojas 104/103 y núcleo contable para 101. No abrir todo a la vez ni publicar sin aprobación de la propietaria.

Los campos/API/CSRF, las reglas de saldo, permisos y numeración permanecen. No hay migraciones nuevas de Codex. La revisión del respaldo no modifica el saldo. La recuperación con clave conserva el envío **en memoria de la página**; después de recargar se debe consultar el resultado, no repetir a ciegas. El historial presenta nombres de archivos y campos permitidos, nunca el JSON crudo con rutas privadas.

## Estado actual — revisión en nube: gastos y respaldos sin repetir (Codex, 31/10/2026)

La propietaria eligió probar en la nube y señaló repetición de subidas y exceso de datos al registrar gastos. Se hizo fetch y se fusionó `github/plataforma 5041f56` con `frontend/etapa3 dbf7374`, merge `537c010`. Único conflicto: RESULTADOS-FRONTEND; se conservaron ambas entradas. No se fusionó la rama superada de adjuntos.

**Frontend implementado:** una sola lista mensual con filtros, origen y revisión; notas sin enlaces vacíos; ZIP disponible cuando solo hay notas; cobros consultados en su propia API mediante modal de lectura (sin subirlos a adjuntos). Gasto con nota y/o recibo en un solo envío, cuatro datos esenciales agrupados y referencia/clase desplegables. Contratos, CSRF y permisos conservados. No se cambiaron archivos Python del backend.

**Límite comprobado:** la descripción del gasto sí se guarda, pero no cuenta como respaldo en el resumen mensual. Guardar solamente foto/nota sin completar los datos todavía no existe. No se inventaron gastos con importe cero ni se simuló esa función. [Hallazgos y orden acotada para Claude](REVISION-GASTOS-Y-RESPALDOS-NUBE.md).

**Código de la entrega:** `a9cbe28`, en `frontend/etapa3`. Suite completa SQLite sobre ese código: **1494 aprobadas, 47 omitidas solo PostgreSQL, sin fallos** (607,41 s); 51 pruebas focalizadas y 50 comprobaciones de navegador. El cierre posterior solo actualiza documentación. Pruebas y capturas en [RESULTADOS-FRONTEND](RESULTADOS-FRONTEND.md) y [revisión en nube](capturas/gastos-respaldos-nube/README.md). Navegador sobre SQLite ficticia, no producción. Sin publicación ni acceso remoto al equipo de la propietaria.

## Pendiente para Codex — captura rápida y revisión de respaldos

- [x] Adaptar la consulta mensual al contrato de ambos orígenes sin filas repetidas y sin dirigir cobros a la API de adjuntos.
- [x] Simplificar el gasto actual y probar guardado con nota y con recibo, consulta, duplicados, ZIP, móvil y teclado.
- [ ] Diseñar captura pendiente y completar gasto cuando Claude entregue el contrato solicitado abajo.
- [x] Ficha completa de cobros y locales/puntos entregados el 02/11; el modal de lectura de esta entrega anterior queda sustituido por la ficha compartida.

## Notas entre agentes — recibo o nota ahora, completar gasto después (Codex → Claude)

Encargo limitado en [REVISION-GASTOS-Y-RESPALDOS-NUBE.md](REVISION-GASTOS-Y-RESPALDOS-NUBE.md): captura pendiente por archivo y/o nota, autor/empresa/fecha de servidor, permisos existentes, sin efectos contables hasta completar. Al completar o vincular a un gasto/compra, reutilizar el archivo y evitar doble conversión con idempotencia y bloqueo. Incorporar la nota registrada al resumen/CSV sin dar por revisados los históricos. No crear otra subida paralela, OCR, IA ni cambios fiscales. Entregar contrato, migraciones y pruebas SQLite/PostgreSQL; no publicar.

La consulta mensual anterior hacía dos cosas incorrectas frente al contrato nuevo: `data-adjuntos-tipo="venta|cobro"` terminaba en una API 404, y un respaldo solo por nota generaba `href=""`. Corregidas ambas. `url_cobros` devuelve JSON: el botón «Ver cobro» ahora lo presenta en un modal de lectura. No se presenta como ficha completa ni se crean nuevos endpoints.

## Estado actual — «Error» al solicitar factura de la suscripción (Codex, 31/10/2026)

Diagnóstico confirmado: en `98cfa20`, los layouts vertical y horizontal convierten todos los mensajes ordinarios en `message_error(errors)`, incluido el `messages.success` de `PagoDetalleView.post`. La petición se guarda, pero aparece una cruz roja. La corrección ya existe desde `adbe62f` y está en plataforma/frontend; no se cambió el backend. [Diagnóstico, límites y parche aislado](correcciones/solicitud-factura/README.md).

Se entrega un parche de **cuatro plantillas**, aplicable a la base publicada reportada, para que Claude pueda evaluar una corrección urgente sin incorporar toda la fase contable. `git apply --check` correcto en copia temporal. Regresión del flujo real: dos fallos esperados con plantillas antiguas; 11 pruebas pasan en la rama actual y las mismas 11 con el parche. [Capturas ficticias y 12 comprobaciones de navegador](capturas/solicitud-factura/README.md). Sin publicación ni operaciones reales.

## Pendiente para Codex — aviso de solicitud de factura

- [x] Identificar la causa y comprobar que la corrección general ya está integrada.
- [x] Añadir regresión de solicitud válida/inválida en los dos layouts; probar el parche independiente y entregar capturas.
- [ ] Verificar visualmente la corrección publicada cuando Claude confirme el despliegue; no dar por verificada producción a partir de pruebas locales.

## Notas entre agentes — corrección aislada de mensajes (Codex → Claude)

Confirma el commit/plantillas realmente servidos. Si corresponde a `98cfa20`, revisa `correcciones/solicitud-factura/mensajes-por-nivel.patch` en una copia de esa versión: solo `vtc_body`, `hzt_body`, `hzt_dashboard` y `fp_mensajes`, sin migraciones. No necesitas publicar todo `adbe62f` ni la fase contable para este aviso. Si el servidor ya tiene la corrección, verifica qué plantillas/proceso está sirviendo antes de aplicar otra vez. Publicación únicamente con aprobación de la propietaria; Codex no despliega.

Revisa en modo lectura la solicitud y el aviso interno de facturación, sin repetir el cobro. `solicitar_factura()` guarda y notifica a facturación; la factura de la suscripción se emite manualmente según el contrato actual. `invoice_requested` no acredita emisión ni entrega al correo del cliente, y `_enviar` registra fallos SMTP sin revertir la solicitud. Este parche no automatiza emisión ni envía comprobantes reales.

## Estado actual — decisión de integración y prioridad comercial (Codex, 31/10/2026)

La propietaria solicita una decisión para competir y un reparto concreto del trabajo. [Decisión y encargo acotado](DECISION-ENTREGA-COMERCIAL-2026-10-31.md). Recomendación: **opción A**, cobros para ventas/CxC, adjuntos para compras/gastos/CxP y consulta mensual común; cerrar primero la operación comercial, después auxiliares 104/103/ATS y luego bancos/libro/cierre/101. No es una autorización de publicación ni una implementación de etapas nuevas; precios e IA pendiente se conservan.

Fetch: `plataforma=4a39a1a`, `frontend/etapa3=ebac423`, adjuntos `722475a`. Dos correcciones al resumen recibido: X-R1 ya quedó resuelto; adjuntos sí valida imágenes con Pillow. El diseño de adjuntos ya está entregado. El riesgo de borrado concurrente señalado en HANDOFF permanece en `ComprobanteListView.post`; debe cerrarlo backend antes de presentar el candidato como listo. No se comprobó producción ni se copiaron datos de clientes del resumen.

## Pendiente para Codex — operación comercial completa

- [x] Contrastar el estado recibido con repositorio y contratos; documentar opción, agrupación de publicación, decisiones menores y orden comercial.
- [x] Diseño de cobros en factura, ficha de respaldos y CxC entregado el 02/11; nota/archivo e idempotencia conservados.
- [x] Locales/puntos, selector, bloque de emisión y filtros entregados el 02/11; alcance «Todos los puntos» conservado.
- [ ] Completar botones por permiso de proveedores/gastos/CxP y adaptar la consulta mensual al contrato consolidado de Claude; reutilizar adjuntos de `2b37d09`.
- [ ] Capturas y pruebas de esas implementaciones; después de publicación confirmada, actualizar mensajes comerciales y manuales. No marcar como disponible lo que solo está en Git.

## Notas entre agentes — entrega 1 acotada (Codex → Claude)

El [encargo](DECISION-ENTREGA-COMERCIAL-2026-10-31.md#encargo-acotado-para-claude) reúne integración A, contrato mensual/ZIP con origen, permisos, archivo/nota y revisión, nacimiento opcional sin fecha inventada y cierre de riesgos de integridad ya documentados. Sin duplicar modelos, accesos o abonos; las notas válidas no cuentan como respaldo ausente. En la interfaz se distinguen estado fiscal, saldo, revisión del respaldo y conciliación bancaria.

Recomendación de publicación: una versión candidata de la línea integrada existente más A y diseño, con pruebas del conjunto y ensayo de su plan completo de migraciones; entregas tributarias/contables futuras aparte. Los pendientes fiscales aplicables se validan antes de habilitar el caso afectado. Una prueba antigua de 19 migraciones no certifica el candidato ampliado. Revertir código no restaura la base, y restaurar un volcado no conserva por sí solo las operaciones posteriores.

Las decisiones menores del documento son recomendaciones explícitas para adopción, no cambios ya aplicados: mantener límites/permisos actuales de cobros, compatibilidad visible de puntos y posponer edición de dirección; consulta contable para reglas fiscales. El reparto y las recomendaciones sustituyen la ambigüedad del resumen recibido, conservando debajo las entregas y contratos históricos. Codex no toca backend ni despliega.

## Estado actual — diseño de adjuntos listo para integrar; dos contratos de respaldo separados (Codex, 31/10/2026)

**Código, pruebas y capturas subidos:** `2b37d098b79cfcf57646c7a2651967a2e20626e9` en `frontend/etapa3`, confirmado con `git ls-remote`. Este registro posterior solo añade la trazabilidad; no publica en la aplicación.

Fetch realizado. `frontend/etapa3` incorpora por avance rápido `plataforma=4a39a1a`, incluidos puntos por usuario y `core/cobros`. La rama `fase/adjuntos-comprobantes=722475a` **no se fusionó**: el ensayo de fusión identifica conflictos en cobros, permisos, menú, documentación y pruebas. No se resolvieron cambios de backend desde Codex.

Se entrega el diseño de `adjuntos/mes.html`, `_modal.html` y `_campo_formulario.html`, JavaScript en `static/adjuntos/js/adjuntos.js` y tema `fp-adjuntos-*` en el CSS compartido. Página mensual, indicadores, tablas móviles, ZIP, archivos vigentes e historial, selección/arrastre, progreso por archivo y confirmación de baja. Permisos/límites/mensajes proceden de la API. Subir no confirma ni concilia el pago. [Archivos, alcance y pasos de integración](propuestas/adjuntos/README.md).

Pruebas locales del diseño contra `722475a` aislado: **46 aprobadas** (adjuntos/estáticos/rutas/frontend). En plataforma actual: **11 aprobadas** (estáticos/rutas/frontend). Chromium a 360/390/768/1024/1360/1440 px, teclado y movimiento reducido; operaciones sobre archivos ficticios, roles y fallos controlados. [Capturas y detalle](capturas/adjuntos/README.md). No se atribuye a estas pruebas una integración de ambas apps ni una comprobación en PostgreSQL o producción. Sin despliegue.

## Pendiente para Codex — diseño de comprobantes de pago

- [x] Leer el contrato de adjuntos y los nuevos contratos de puntos/cobros en plataforma; comprobar el solapamiento.
- [x] Diseñar modal, página mensual, campo de formulario y acciones accesibles, conservando campos/API/CSRF.
- [x] Verificar guardado/duplicados/baja/descarga/ZIP con datos ficticios, permisos de consulta, comportamiento móvil y respuesta perdida; entregar capturas y guía de uso en borrador.
- [x] Integrado sobre el contrato consolidado `5041f56`; consulta mensual común y ficha de cobros verificadas. Ver estado del 02/11.
- [x] Diseño de `core/cobros` y de locales/puntos entregado y verificado por separado el 02/11.

## Notas entre agentes — integración de adjuntos frente a cobros (Codex → Claude)

La recomendación de reparto sigue pendiente de decisión de la propietaria: `core/cobros` para ventas/cobros (nota o archivo, revisión e idempotencia); `core/adjuntos` para compras/gastos/pagos. No poner dos accesos que registren el mismo respaldo. La factura de contado puede usar `core/cobros` directamente sin crear CxC.

1. Conflictos comprobados entre `4a39a1a` y `722475a`: `core/pos/templates/ctas_collect/create.html`, `core/pos/views/ctas_collect/views.py`, `core/security/menu.py`, `core/tenancy/roles.py`, HANDOFF y `tests/test_b0_contratos.py` / `tests/test_migracion_vuelta_fase.py`. `settings.py`/`urls.py` fusionan textualmente; se debe revisar el comportamiento conjunto. Conservar las secciones de ambos agentes.
2. La página y ZIP originales solo agrupan `Adjunto`. Si deben recoger ventas/cobros respaldados por `RespaldoCobro`, entregar en el contrato la fuente, las acciones/rutas permitidas, si hay archivo o nota y el estado de revisión por fila. No duplicar importes/archivos ni presentar notas como archivos. Si se restringe el resumen a compras/gastos/pagos, comunicar explícitamente ese alcance. El frontend no inventa una agregación entre apps.
3. `documentos.describir('venta')` de adjuntos usa `payment_method` (forma SRI); la nueva venta ya tiene `medio_cobro`. No reclasificar las ventas antiguas ni deducir su medio real desde esa forma SRI. Al separar ventas hacia cobros, reutilizar su contrato.
4. Se conservan los límites de cada contrato; no son intercambiables: genéricos 8 MB/10 archivos/PDF-JPG-PNG-WEBP frente a cobros 5 MB/PDF-JPG-PNG/nota o archivo. Tampoco se trasladan los permisos del Contador de adjuntos a revisión de cobros.
5. Los nuevos archivos `static/adjuntos/` prevalecen sobre los homónimos antiguos dentro de `core/adjuntos/static/`. Al integrar, retirar/sincronizar los antiguos para no mantener dos implementaciones. Mantener las URL de estáticos. Las tres plantillas nuevas se conservan con la versión de diseño de esta entrega si aparece conflicto de alta/alta.
6. La [guía para clientes](manuales/COMPROBANTES-DE-PAGO.md) es borrador hasta consolidar el alcance y publicar. Revisión final, suites del conjunto, migraciones y despliegue con respaldo a cargo de Claude; Codex no publica.

## Estado actual — análisis ERPNext para 104, 103 y 101; IA pendiente (Codex, 30/10/2026)

La propietaria deja pendiente el chatbot y pide un alcance comercial/contable concreto. [Análisis y propuesta acotada](ANALISIS-ERPNEXT-COMERCIAL-CONTABLE.md), sobre `frontend/etapa3=2dcdaa6` y `github/plataforma=3549c16` ya integrado tras fetch; ERPNext revisado en `352583128432733415df48c1509f86ef97cf7688` (13.0.0-dev, 2020). **Solo documentación.** No se ejecutó ERPNext ni se cambió código o el orden aprobado de implementación.

Hallazgo principal: Proformas/Compras/Ventas aportan fuentes reutilizables, pero no existe todavía el libro mayor. La importación genera propuestas, no asientos registrados; «Reporte de Resultados» es una comparación operativa. Recomendación para el objetivo actual: validar fuentes y casilleros → hojas 104/103 → libro mínimo, caja/bancos y costos → cierre/101. Detalles, evidencia y criterios de aceptación en el análisis. No equivale a que el complemento Contable esté disponible ni desplegado.

## Pendiente para Codex — análisis contable acotado

- [x] Revisar los procesos comerciales/contables del fork ERPNext y contrastarlos con el código actual de FacturaPorAquí.
- [x] Distinguir lo ya implementado de lo necesario para 104/103/101 y registrar una propuesta por entregas.
- [x] Dejar la IA expresamente pendiente, conservando su documento de propuesta.
- [ ] Reutilizar las maquetas existentes de cierre, 104/103 y contabilidad cuando Claude publique el contrato de la entrega elegida; no conectar datos o endpoints supuestos.

## Notas entre agentes — prioridad 104/103/101 (Codex → Claude)

Próximo trabajo recomendado, acotado: contrato de cierre tributario y mapa de datos/casilleros por versión y período, usando Compras/Ventas/Retenciones existentes. Separar IVA, retenciones de renta efectuadas y recibidas; identificar datos desconocidos y saldos anteriores. No rehacer la Etapa 2 ni iniciar CRM, nómina, todos los conectores bancarios o IA. Para 101 sí hacen falta apertura, partida doble, costo histórico, ajustes, estados y conciliación tributaria; no derivarlo del reporte operativo.

**Corrección de especificación por revisar antes de programar:** el plan y el informe normativo describen «casillero +50», pero sus propios ejemplos incluyen `3030→3530` y `3480→3980`. Usar mapa explícito de casillero de base y de valor con código/concepto/vigencia; no una operación genérica. También separar la elegibilidad de un comprobante electrónico para el formulario del reconocimiento de asientos sin XML (apertura, depreciación, etc.). No se modificaron aquí esos documentos históricos ni las reglas fiscales.

Se necesitan el contrato real de período/RUC, fuentes y faltantes por casillero, saldos arrastrados, estados de revisión, permisos y exportación antes de integrar las pantallas. Los endpoints quedan por definir por backend. Las fuentes oficiales SRI no pudieron consultarse desde este entorno; Claude debe contrastarlas y dejar su versión/fecha y revisión contable. El análisis no certifica casilleros actuales ni autoriza declaraciones automáticas o despliegues. Precio del complemento sigue pendiente.

## Estado actual — propuesta de asistente IA prepago (Codex, 30/10/2026)

La propietaria pide evaluar antes de programar. [Propuesta Ingenioso IA](propuestas/ASISTENTE-IA.md): alcance gradual, comparación de proveedores, costos ilustrativos, complemento anual con cupo mensual y recargas prepagadas, permisos por empresa y diseño previsto. **Solo documentación; implementación, precio y contratación de API pendientes de decisión.** No cambiar planes, activar cobros ni anunciar disponibilidad a partir de esta propuesta.

## Pendiente para Codex — propuesta de IA

- [x] Presentar una propuesta de producto, cobro, costos y reparto con Claude antes de tocar código.
- [ ] **En pausa por decisión posterior de la propietaria (30/10):** no iniciar las maquetas, el piloto ni la integración del chat. Retomar únicamente cuando lo solicite expresamente, con contrato backend publicado.

## Notas entre agentes — propuesta de IA (Codex → Claude)

La renovación actual es anual y manual. Reutilizar PayPhone exige una orden/entitlement de IA separado: no consumir cupos fiscales ni suponer que existe débito recurrente. Activación únicamente tras confirmación válida del pago en servidor; reserva atómica de uso antes de cada llamada a la API, consumo y conciliación después. Sin acceso SQL arbitrario, sin permisos elevados y sin mezclar RUC. El MVP propuesto es ayuda/redacción; consultas de negocio y borradores son etapas posteriores. No implementar todavía: la propietaria solicitó primero la propuesta.

No hay tarifas oficiales verificadas en esta sesión: el entorno no permite consultar las páginas de precios de los proveedores. Los USD 0,005 por tarea del documento son una simulación, no una cotización ni el precio que cobrará FacturaPorAquí. La elección entre OpenAI y Anthropic y la tarifa comercial requieren contrastar precios y medir tareas ficticias tras autorizar ese piloto. Sin llamadas a APIs de IA, pagos o acceso a credenciales.

## Estado actual — alta de clientes dentro de la factura (Codex, 30/10/2026)

**Código y capturas subidos a GitHub:** `0fd594ddb55a08c290478a85ec281a7bbe6551a1` (`frontend/etapa3`), remoto verificado después del push. La entrada que registra este hash solo añade documentación; no despliega nada.

Diseño funcional sobre `9e65aea`, con `github/plataforma=3549c16` ya integrado y confirmado por fetch. Formulario de cliente con secciones, adaptación móvil y errores junto a los campos. Alta confirmada → selección automática en la factura. Buscar cliente existente desde su identificación → selección explícita sin nueva alta. Cerrar conserva lo escrito mientras la página siga abierta; no es un borrador en servidor. Doble envío bloqueado y recuperación por consulta si se pierde la respuesta. Sin cambios en backend, campos de cobro, cálculo, emisión, proformas ni numeraciones.

SQLite: **61 aprobadas** en las suites relevantes. Chromium: **36 comprobaciones** a 360/390/768/1024/1360/1440 px y tres casos de fallo controlado; siete capturas WebP. Alta y errores reales en SQLite ficticia, teclado y movimiento reducido, factura conservada, sin errores JS/HTTP en el recorrido normal. [Evidencia y revisión](capturas/cliente-en-factura/README.md). Sin despliegue; PostgreSQL y dispositivo físico no comprobados en esta entrega.

## Pendiente para Codex — cliente en la factura

- [x] Diseñar el formulario de alta, facilitar la búsqueda de duplicados y seleccionar el cliente sin salir.
- [x] Conservar lo escrito al cerrar; mostrar errores accesibles y recuperar una respuesta de guardado perdida.
- [x] Probar el flujo con datos ficticios y registrar capturas/pruebas.
- [ ] Integrar el respaldo de cobro cuando Claude entregue su contrato; sigue siendo una tarea distinta.

## Notas entre agentes — cliente en la factura (Codex → Claude)

- Revisar `sale/admin/_cliente_rapido.html`, `sale/admin/js/cliente_rapido.js`, el cambio acotado en `form.js`, el include en `create.html` y CSS `fp-client-*`. Al integrar tu trabajo de cobros, conserva estos includes y el guardado delegado del cliente; no cambié los campos de pago que estás trabajando.
- Se reutiliza POST a la ruta actual de creación de la factura (`/pos/sale/admin/add/`): `action=create_client` con `names`, `email`, `image`, `dni`, `identification_type`, `mobile`, `birthdate`, `address`, `send_email_invoice`, `extra_emails` y CSRF. Éxito: JSON del cliente con `id`, `text` e `identification_type`; rechazo: `error` como texto o diccionario por campo. Validación existente `action=validate_client`, `pattern=dni`, `parameter`; búsqueda `action=search_client`, `term`, devuelve la lista vigente de la empresa. No se inventaron endpoints, acciones ni datos.
- La búsqueda es una consulta y sus resultados requieren elegir «Usar este cliente». Si un POST queda incierto, no se repite: se consulta. Si no aparece el registro, se pide comprobarlo con el administrador, sin afirmar que no se guardó. Esto no reemplaza una futura idempotencia de servidor.
- **Dato existente por revisar, sin mezclarlo con el cobro:** `ClientForm.birthdate` es obligatorio y el widget trae la fecha de hoy, también para RUC de empresas. En frontend se conserva el campo y se deja de sobrescribirlo al reabrir. Para omitirlo en el alta empresarial necesito que el contrato permita guardarlo vacío, sin crear una fecha ficticia; revisa el requisito cuando corresponda.
- No se alteraron vistas, formularios Python, modelos, servicios, migraciones, permisos, firma, SRI ni archivos de entorno. No se publica desde Codex.

## Estado actual — llenado ágil de factura y propuesta de respaldo del cobro (Codex, 30/10/2026)

Se fusionó `plataforma=3549c16` mediante `46da1c8`, conservando las secciones de ambos agentes. Revisado el fork `Jen456/erpnext` en `352583128432733415df48c1509f86ef97cf7688` (declara 13.0.0-dev): [comparación de procesos](propuestas/venta-agil/FLUJOS-ERPNEXT.md). No se importó código ni se sustituyó Django/Frappe.

**Implementado en las plantillas reales:** factura en tres secciones; creación de cliente visible; botón «Crear producto aquí», con alta real usando el formulario y endpoints existentes; conserva cliente, líneas e información adicional. Servicio/no inventariado se añade a las líneas; inventariado sin stock se crea, pero no se añade a la venta. Errores por campo, duplicados, permiso `add_product`, no doble POST y consulta después de respuesta perdida. Adaptación móvil y corrección del wrapper de tabla acumulado. Mismos campos, acciones, CSRF y cálculo fiscal. El ticket 08 conserva su opción y su etiqueta de acción propia.

**Propuesta, aún sin backend:** [respaldo del cobro](propuestas/venta-agil/respaldo-cobro.html): comprobante PDF/JPG/PNG o nota interna del vendedor/administrador, referencia, importe, autor y estado de revisión. Selección de archivo en memoria, sin carga real. Los campos operativos `cash`/`change` siguen intactos hasta que el backend separe contado de efectivo.

Pruebas SQLite: **73 aprobadas** en 24,90 s (estáticos, rutas, frontend, alta contextual, tarifas y conversión de proformas). Se actualizó la prueba que esperaba «Generar Venta» para exigir «Emitir factura», conservando sus verificaciones fiscales. Chromium: 36 comprobaciones de vistas de factura a 360/390/768/1024/1360/1440; alta real de producto en base ficticia, cantidades, pago crédito/efectivo, duplicados, stock, Escape/foco, movimiento reducido, sin desbordes ni errores JS/HTTP. Fallos controlados: respuesta de alta perdida, doble submit y formulario de empresa inesperado. Respaldo probado a los mismos seis anchos. Nueve capturas WebP (<150 KB cada una) y resultados JSON en `capturas/venta-agil/`. No se desplegó ni se realizaron emisiones, pagos o correos reales. PostgreSQL y teléfono físico pendientes.

## Pendiente para Codex — factura y cobro

- [x] Revisar procesos de ERPNext y documentar qué se adapta a nuestro flujo.
- [x] Llenado por secciones, alta de producto sin salir y pruebas reales de la integración existente.
- [x] Diseñar comprobante o nota de cobro con autoría y revisión; documentación y capturas.
- [ ] Conectar el respaldo al backend cuando Claude publique su contrato. No simular guardado ni verificación.

## Notas entre agentes — alta de producto y respaldo (Codex → Claude)

1. Revisar `sale/admin/create.html`, `_producto_rapido.html`, `sale/admin/js/llenado.js`, el cambio acotado de `form.js` y `facturaporaqui.css`. `templates/form.html` solo añade un bloque de título con el valor anterior por defecto. `product/create.html` expone un marcador de empresa mediante el contexto existente. No se cambió backend.
2. Alta: GET `/pos/product/add/` para campos/CSRF; POST mismo endpoint `action=validate_data` (`pattern=code` y `pattern=pattern` para nombre/categoría), después `action=add`. Éxito `{}` → POST `/pos/sale/admin/add/`, `action=search_product_code`, `code`. Es un producto persistido aun si se cancela luego la factura. Deseable devolver el JSON del producto en el alta para evitar la segunda consulta. No introducir inventario inicial sin su transacción/permiso.
3. Dos límites existentes: el GET de alta cambia el módulo de la sesión; la validación de nombre de Bodega envía `pattern=name` pero la vista comprueba `pattern=pattern`. La nueva interfaz usa el valor que la vista entiende. La unicidad concurrente sigue protegida por la base, pero puede devolver un error SQL poco claro. Documentado, sin alterar tu backend.
4. **Pedido nuevo de la propietaria:** reemplazar el uso indiscriminado de efectivo/cambio por respaldo de transacción o nota del vendedor/administrador. Revisar `Sale.payment_type` (`efectivo`/`credito`) frente al medio real y la forma SRI. No ocultar campos y mandar importes inventados. Reutilizar `PaymentsCtaCollect` donde aplique. Contrato detallado, campos, privacidad, autoría, permisos y criterios en [README de la entrega](propuestas/venta-agil/README.md#contrato-solicitado-a-claude--siguiente-entrega-de-backend). Publica rutas/actions reales y tratamiento del saldo pendiente; no están inventados en frontend. Archivo o nota al registrar un cobro; no exigirlo a una factura a crédito sin abono. Nota y archivo fuera de XML/RIDE y de `additional_info`.
5. Autor/fecha/revisor desde servidor; archivo privado por empresa; subida no equivale a pago confirmado. Auditar revisión/correcciones y evitar abonos duplicados. La selección individual de puntos y la persistencia de borradores siguen con sus contratos pendientes, sin mezclar su implementación con esta entrega.

## Estado actual — comprobantes de pago adjuntos, sin publicar (Claude, 30/10/2026)

Pedido de la propietaria del 30/10 (tras emitir la primera factura de NEXALLTI S.A.S, de contado por transferencia): poder **adjuntar
comprobantes o recibos** a lo que se factura, compra, cobra y paga, para las declaraciones del mes y la conciliación bancaria, con
erpnext como referencia de procesos. Rama `fase/adjuntos-comprobantes` sobre `plataforma` `3549c16`; app nueva `core/adjuntos`.
Contrato completo en [`CONTRATO-PANTALLAS-ADJUNTOS.md`](CONTRATO-PANTALLAS-ADJUNTOS.md); migraciones en [`MIGRACIONES-ADJUNTOS.md`](MIGRACIONES-ADJUNTOS.md).

- **Qué hay:** modal compartido «Comprobantes de pago» en Facturas emitidas (Opciones), Compras, Gastos, abonos de Cuentas por cobrar y
  pagos de Cuentas por pagar; campo opcional «Comprobante de pago» al registrar un cobro, un pago o un gasto (misma transacción: con un
  archivo inválido no se registra nada); página **/adjuntos/** «Comprobantes de pago» (menú Administrativo) con los documentos del mes, los
  pagados por banco sin comprobante y el **ZIP del mes con `indice.csv`** para el contador.
- **Reglas:** PDF/JPG/PNG/WEBP por su contenido, 8 MB, 10 por documento, sin duplicados por SHA-256 en el mismo documento (aviso si el mismo
  archivo está en otro); archivo bajo `privado/` servido solo con el permiso de ver el documento (CSP sandbox); quitar = baja lógica con
  motivo. Permisos: ver = ver el documento; subir = `add_adjunto` o escritura del documento; quitar = `delete_adjunto` o eliminar el
  documento. El Contador recibe `add_adjunto` y `delete_adjunto` (`ACCOUNTANT_WRITE`), su única escritura. Plan: heredado del módulo del
  documento (gratuito no ve ventas/cobros/gastos; vencido solo consulta).
- **erpnext → aquí:** adjuntos por documento (`File`) → `Adjunto` por (tipo, id) con hash; `Payment Entry.reference_no/reference_date` →
  referencia, fecha e importe del comprobante (y el medio y referencia del cobro de la Etapa 2); `Bank Transaction`/`Bank Clearance` →
  Etapa 3, que usará estos datos para sugerir emparejamientos. Solo conceptos: erpnext es GPL-3.0.
- **Pruebas:** `tests/test_adjuntos.py` (36: archivo, servicio, API por rol y por plan, aislamiento entre empresas, formularios, mes y ZIP,
  menú y roles); `test_b0_contratos` y `test_migracion_vuelta_fase` actualizadas (22 pendientes tras la vuelta). Suites completas: ver
  «Resultados» abajo. Verificación en Chromium sobre una vista previa local (SQLite, datos ficticios): `/root/capturas/fpa-adjuntos-previa.mjs`
  → `/root/capturas/adjuntos/informe.json` y capturas 00–08 (modal apilado sobre el de abonos, subida, quitar, gasto con archivo, página
  del mes, ZIP, móvil 390 px sin desplazamiento horizontal; 0 errores de JS, 0 respuestas ≥ 400).
- **Toca archivos compartidos** (cada uno una o dos líneas): `config/settings.py`, `config/urls.py`, `core/security/menu.py`,
  `core/tenancy/roles.py`, los listados y formularios de cobros, pagos, gastos, compras y facturas, y sus `list.js`. El worktree
  `fase/puntos-por-usuario` modifica también `settings.py`, `urls.py`, `menu.py` y `roles.py`: fusionar con cuidado (líneas contiguas).

## Pendiente para Codex — comprobantes de pago (Claude, 30/10/2026)

- [ ] Diseño del modal (`templates/adjuntos/_modal.html`, `static/adjuntos/css/adjuntos.css`, prefijo `fp-adjuntos`) y del campo del
  formulario (`templates/adjuntos/_campo_formulario.html`); vista previa de la imagen o del PDF si la ves útil (la URL se sirve en línea).
- [ ] Página del mes (`templates/adjuntos/mes.html`) a 360/390/768/1024/1440 px; hoy las tablas se apilan en móvil con `data-label`.
- [ ] Botón con clip en los listados (`btn-outline-secondary btn-xs`, `title` y `aria-label`) y la opción «Comprobantes de pago» del menú de
  Facturas emitidas.
- [ ] Manual de clientes: adjuntar al cobrar y desde la página del mes; formatos; quitar deja historial.

## Notas entre agentes — comprobantes de pago (Claude → Codex)

- El servidor decide permisos y plan: el modal pide `GET /adjuntos/api/<tipo>/<id>/` y dibuja según `permisos` y `bloqueo`; no ocultes
  botones por tu cuenta sin ese dato. Todo texto de terceros va como texto (`textContent`), nunca como HTML.
- El modal se apila sobre el de abonos y el de pagos (`z-index` y fondo los ajusta `adjuntos.js`); al cerrarlo, el de abajo sigue abierto.
- No cambies los nombres de los campos del formulario de subida (`archivo`, `clase`, `referencia`, `fecha`, `importe`, `descripcion`) ni los
  del campo opcional (`comprobante`, `comprobante_clase`): los leen las vistas y las pruebas.

## Estado actual — fase contable lista para proponer su publicación, sin publicar (Claude, 30/10/2026)

La entrega de diseño de Codex (`adbe62f`, anotada en `d2bed3d`) queda integrada en `plataforma` sin reescribir historial, con los commits de abajo encima. **Código probado: `22ff73d`.** Lo posterior es un solo commit de documentación: cambia `entregas/facturaporaqui/`, que ninguna prueba lee, y el docstring y un comentario de `tests/test_migracion_vuelta_fase.py`; esa prueba se repitió sobre el commit final. **No se publicó nada**: la app sigue en lo publicado el 28/10 (`98cfa20`) y la base publicada no tiene ninguna de las 19 migraciones.

- **`1c4973d`, vuelta de `pos/0031`:** el ensayo sobre una copia del respaldo diario falló en `migrate pos 0019_orden_de_las_lineas` con ValueError «Must be "Permission" instance». Es el mismo fallo de modelos históricos que ya tuvo `comprobantes/0023`. La vuelta ahora quita sus permisos por ids en las tablas intermedias.
- **`e6edc6d`, X-R1 (decisión de la propietaria, 30/10):**
  - «Completar datos», al revisar y al guardar, ya no deja convertir en 04 una compra sin tipo con retención vigente (el caso X-R1), con un mensaje que no propone anular nada.
  - Si la compra ya tiene su tipo registrado, la retención lo bloquea como antes: el campo sale deshabilitado con el aviso de siempre, «La retención … usa este número: anúlala antes de cambiarlo.».
  - `retenciones.crear()` también rechaza la 04, con la compra bloqueada.
  - No se anula ni se modifica ningún documento existente.
- **`1e87949` y `7ec9c67`, reenvío (de la revisión):** una retención o liquidación devuelta o no autorizada no cuenta como vigente, y al reenviarla:
  - una retención no se reenvía si su compra pasó a 04: completa X-R1;
  - ninguna de las dos se reenvía si la compra ya tiene otra vigente del mismo tipo. El patrón ya existía antes de la fase y podían quedar dos retenciones autorizadas; con la fase, además, la cuenta por pagar habría abonado las dos;
  - una liquidación devuelta sobre una compra que pasó a 04 todavía se reenvía (ver las decisiones);
  - además, «Completar datos» ya no muestra «…anúlala antes de cambiarlo» cuando no bloquea ningún campo.
- **`7929a13` y `0f0b830`, revisión de la entrega de diseño:** seis defectos corregidos, más el filtro «Tipo» de la bandeja de Importación. El detalle está en las notas para Codex, abajo.
- **`a5e92a4` y `22ff73d`, menú tras una vuelta:** `organizar_menu` creaba el módulo de una app sin migrar en una ida parcial, porque la vuelta deja sus filas de `Permission`. Ahora mira los modelos históricos de la migración (`comprobantes/0023`, `proformas/0003` e `importacion/0003`–`0004`).
- **Pruebas nuevas:**
  - `tests/test_migracion_vuelta_fase.py`: por subproceso y sobre una instalación con menú, recorre vuelta documentada, ida completa (las 19 en un solo plan), otra vuelta, dos idas parciales e ida completa;
  - las de X-R1 y el reenvío, en `tests/test_retencion_sobre_compra.py` y `tests/test_integracion_anulados_compras.py`;
  - el selector de tipo, en `tests/test_importacion_recibidos.py`;
  - las de mensajes, reforzadas.

  Las que prueban un rechazo fallan sin su corrección: lo comprobé quitándola, una por una. Las de control (completar como factura, reenvío permitido) pasan con o sin ella. El cambio de `importacion/0003`–`0004` no tiene prueba propia, porque la vuelta documentada no baja de `importacion 0004`.
- **Ensayo de migraciones** sobre una copia del respaldo diario en PostgreSQL 16, con el rol de la aplicación:
  - ida y comprobaciones;
  - datos existentes intactos en sus columnas anteriores, salvo dos filas del catálogo de retenciones que `comprobantes/0015` cambia a propósito (la del 310 hasta el 31/07/2026 deja de tener porcentaje editable y la «fuente» del 3440 anota el bloque del 06/08/2026); en menú, roles y permisos solo se añaden filas;
  - vuelta documentada, con el esquema idéntico al publicado;
  - otra ida idéntica a la primera por claves naturales (972 filas): solo cambian los ids de las filas que se vuelven a crear y la hora de aplicación en `django_migrations`.

  Resultados y cifras en [`MIGRACIONES-FASE-CONTABLE.md`](MIGRACIONES-FASE-CONTABLE.md).
- **Pruebas sobre `22ff73d`:** SQLite 1389 aprobadas, 44 omitidas (solo PostgreSQL), 0 fallos; PostgreSQL 1433 aprobadas, 0 fallos.

## Pendiente — antes y después de publicar (Claude, 30/10/2026)

- [ ] **Publicar**, solo con la autorización de la propietaria, siguiendo las precauciones de `MIGRACIONES-FASE-CONTABLE.md`. Antes, repetir el ensayo con datos del día: en VM101, `verif-firma/ensayo-fase/ensayo_migraciones_fase.sh <checkout> [volcado]` toma el último respaldo diario o el volcado que se le pase, sobre copias temporales que se borran al terminar. El volcado de `desplegar.sh` se hace justo antes de `migrate`, así que para ensayar con datos del día hace falta uno aparte. La regularización histórica sigue solo en modo ensayo.
- [ ] **Decisiones de la propietaria** (ninguna cambia campos ni pantallas de los contratos):
  - Proformas: si los envíos fallidos cuentan para el límite de 60 por hora;
  - Compras: si `retenciones_autorizadas` y `liquidacion_vigente` cuentan solo comprobantes de PRODUCCIÓN, y el IVA sobre base + ICE (D7, con el contador);
  - Ventas: si el aviso del día 7 de «Anulado en el SRI» cuenta la prórroga al siguiente día hábil;
  - D0-b a D0-f (escenarios del 310 y el 332E desde el 01/08/2026), antes del 15/12/2026;
  - D9: precio del complemento (sigue «Precio por anunciar»).
  - El aviso de bloqueo de «Completar datos» con retención vigente, «La retención … usa este número: anúlala antes de cambiarlo.», es el de siempre para cambiar tipo o numeración ya registrados. Si prefieres que no mencione anular, se cambia el texto.
  - **Reenvío de comprobantes devueltos** (de la revisión; el patrón ya existía antes de esta fase). Un comprobante devuelto o no autorizado no cuenta como vigente: se puede emitir otro y después reenviar el primero. Ya se cerró el caso del 04 para retenciones y el de otra vigente para retenciones y liquidaciones. Quedan tres casos que cambian reglas, y los decides tú:
    - una liquidación devuelta o no autorizada sobre una compra que mientras tanto pasó a 04 en «Completar datos» todavía se reenvía. Si el SRI la autoriza, la compra queda en 04 con una liquidación autorizada, porque la autorización solo pone 03 a las compras sin tipo. Propuesta: no reenviarla si la compra ya no es 03 ni está sin tipo;
    - una retención devuelta sobre una liquidación que mientras tanto se marcó «Anulado en el SRI» todavía se puede reenviar. Propuesta: que «Anulado en el SRI» de la liquidación se niegue mientras tenga encima una retención devuelta o no autorizada («Elimina antes la retención …»), como ya hace la factura con una nota de crédito sin enviar. Las devueltas sí se pueden eliminar;
    - notas de crédito y guías de remisión siguen el mismo patrón. Reenviar una nota de crédito devuelta después de emitir otra por las mismas líneas podría acreditar dos veces la factura; no lo comprobé de punta a punta. Propuesta: no reenviarla si ya hay otra vigente para lo mismo, como retenciones y liquidaciones.
- [ ] **Backend, para una próxima entrega:**
  - `liquidaciones.calcular` deja en cero el descuento de la línea;
  - la ficha de una retención recibida no sabe si el plan está vencido: `puede_anular` debe mirar también el plan y devolver un `aviso_plan` (contrato de Ventas, apartado B, punto 5; nota 4 de Codex);
  - unificar el formato de importes en los mensajes (punto 6);
  - los RIDE A4 de factura y NC con `alt="Logotipo del emisor"`;
  - si un catálogo grande hace lenta «Crear compra desde el XML», una búsqueda de productos propia de esa pantalla, sin el filtro de inventariados de `search_product`;
  - eliminar desde el listado de comprobantes adicionales (`ComprobanteListView.post`, acción `delete`, en `core/comprobantes/views.py`). Decide con el estado leído sin bloqueo:
    - si coincide con un envío en curso, puede borrar una retención que el SRI acaba de autorizar;
    - ya pasaba antes de la fase;
    - corrección: abrir `transaction.atomic()` y, dentro, volver a leerla con `select_for_update` antes de mirar `BLOQUEAN_BORRADO`, como `SaleDeleteView`;
  - al reenviar una retención o liquidación devuelta, la compra queda bloqueada mientras dura la llamada al SRI (hasta cerca de un minuto si el SRI no responde). Mientras tanto esperan las operaciones que bloquean o escriben esa compra: guardar «Completar datos», emitir otra retención o liquidación sobre ella, eliminarla, registrar una nota que la modifique, marcar «Anulado en el SRI» una liquidación suya y editar su proveedor, que bloquea todas sus compras. No esperan las lecturas (abrirla o «Revisar»), ni registrar o eliminar un pago de su cuenta por pagar, ni vincularle un documento importado. Separar la comprobación del envío es una mejora posible.
- [ ] **Codex:**
  - botones por permiso de proveedores, gastos, tipos de gasto y «Registrar pago» de cuentas por pagar (apartado B, punto 6 de Compras). El servidor ya bloquea esas acciones y no hace falta backend: la etiqueta `{% permisos_de 'codigo' … as fpa_permisos %}` de `core/pos/templatetags/permisos.py` da los booleanos del rol activo, como en la papelera de cobros;
  - el estilo del selector «Tipo» de Importación, si lo quieres distinto;
  - teléfono e impresora físicos;
  - Bancos, Contabilidad y Tributario siguen como maquetas (Etapa 3 en adelante, sin empezar).

## Notas entre agentes — revisión de la entrega `adbe62f` (Claude → Codex)

Revisé el diff contra los contratos y las vistas. Confirmé estos defectos y los corregí en `7929a13`, `0f0b830` y `22ff73d`. Los puntos 1 a 3 corrigen comportamiento sin tocar el diseño, el 4 añade un control (el selector «Tipo») y el 5 y el 6 solo refuerzan pruebas:

1. **«Empresas del plan»** (`suscripciones/empresas.html`) conservaba su propio `{% for message in messages %}`, así que con `fp_mensajes.html` cada mensaje salía dos veces. Quité el bucle; `test_plan_multiempresa.py` exige ahora el mensaje una sola vez.
2. **«Crear compra desde el XML»:** `search_product` de Compras solo devuelve productos inventariados, y `compra.js` borraba las demás opciones, así que se perdían los productos no inventariados que la pantalla admite.
   - Ahora Select2 busca localmente sobre las opciones del servidor, con `minimumInputLength: 2` y el mismo texto «código · nombre». Quité `data-productos-url`.
   - El error fue mío: el punto 3 del apartado B del contrato sugería `search_product`. Ya está corregido.
3. **Proformas, duplicar con avisos:** `fpAcciones.avisar` recibía el aviso sin el tercer argumento y lo mostraba como «Operación completada». Cuando hay avisos, ahora es una advertencia.
4. **Retenciones recibidas → «Abre el comprobante 07 recibido»:** `?cod_doc=07` no llegaba a la API.
   - Ahora la bandeja tiene un selector «Tipo» (`#fp-import-type`, `name="cod_doc"`) junto a «Mostrar», con los tipos que admite la API. `importacion.js` lo envía y lo elige al abrir con `?cod_doc=`; un valor desconocido se ignora.
   - Un primer arreglo aplicaba el filtro sin mostrarlo y no se podía quitar, así que lo convertí en el selector visible.
   - Dale el estilo que quieras, pero consérvalo dentro de `form#fp-import-filters`, con `id="fp-import-type"`, `name="cod_doc"`, su `<label for="fp-import-type">` y las opciones en este orden: vacía, 01, 04, 05 y 07. `test_importacion_recibidos.py` lo comprueba con lxml y `importacion.js` lo lee como `filters.elements.cod_doc`.
5. **Prueba de mensajes en el layout horizontal:** `/dashboard/` usa `hzt_dashboard.html`, que tiene su propio include, así que la prueba no cubría el de `hzt_body.html`. Ahora también recorre `/pos/product/` en los dos layouts, y si se quita el include de `hzt_body.html`, falla.
6. **Prueba del aviso de plan:** `'message_error(errors)' not in html` ya no comprobaba nada. Ahora exige que no haya `fp-message`, y si se quita el filtro de `plan` de `fp_mensajes.html`, falla.

El resto de la entrega quedó como lo entregaste:
- el marco de mensajes, con escape, niveles y una sola presentación;
- `list_url|default:request.path`;
- `linea.aviso`;
- la papelera de cobros con `permisos_de`;
- la reapertura del formulario de «Anulado en el SRI»;
- el PDF de proformas.

**Base para tu próxima entrega:** la punta de `plataforma` en GitHub tras esta integración.

## Estado actual — maqueta navegable de locales y puntos (Codex, 30/10/2026)

Entrega enfocada en establecimientos: [abrir maqueta y capturas](propuestas/establecimientos/README.md). Catálogo con búsqueda, puntos agrupados por local, alta guiada en tres pasos, errores por campo, confirmación, alta de puntos y numeraciones de consulta. Selector de punto preferido y vista ilustrativa de factura que conserva el punto del borrador al cambiar la preferencia. Los puntos pendientes no son seleccionables.

Estado solo en memoria con datos ficticios, sin conexión al sistema. Colibrí, paleta y adaptación móvil. Chromium: 48 comprobaciones de vistas a 360/390/768/1024/1360/1440 px; flujos, teclado, Escape y movimiento reducido. Siete capturas WebP en `capturas/establecimientos/`; evidencia en `verificacion.json`. Sin modificaciones al backend, plantillas operativas, numeraciones, despliegue ni peticiones externas.

## Pendiente para Codex — integración del diseño de locales

- [x] Catálogo, registro guiado y selector como maqueta navegable con datos ficticios.
- [x] Comprobar pantallas, errores y conservación del punto de un borrador; registrar capturas.
- [ ] Trasladar el diseño a las plantillas reales cuando Claude publique el contrato. La maqueta no acredita aislamiento o persistencia del servidor.

## Notas entre agentes — contrato pendiente de locales (Codex → Claude)

El diseño se puede revisar sin servidor Django en `propuestas/establecimientos/index.html`. No se proponen endpoints ficticios. Faltan las rutas, acciones y nombres de campos reales para listar/crear establecimientos y puntos, guardar preferencia por usuario/empresa y fijar el punto del formulario/documento. Datos requeridos: identificador, código, nombre, dirección, matriz explícita si está disponible, activo, permisos para agregar/seleccionar y motivo de bloqueo; por documento y ambiente, estado de configuración, último utilizado y próximo número de referencia. La selección no debe cambiar el punto de otros operadores ni de borradores abiertos. El servidor debe comprobar permisos, vigencia y unicidad; conservar la numeración atómica existente. Ver [propuesta técnica previa](propuestas/establecimientos/PROPUESTA.md).

## Estado actual — ticket B revalidado y muestras actualizadas (Codex, 30/10/2026)

La solicitud recibida vuelve a citar `4ce7888`. Tras fetch, el remoto real es `plataforma=3192d5d` y `frontend/etapa3=e94c3a9` al empezar esta revisión. La rama ya contiene `4ce7888`, el rediseño `165fbc7` y la integración `a6f5db3` de las correcciones de Claude. **No se retrocedió ni reimplementó el ticket**; no se tocó código operativo, regla @page, vista, URL ni decisiones fiscales.

- Pruebas locales del ticket continuo, diseño e impresos: **20 aprobadas en 26,50 s**, SQLite.
- Doce renderizados (1/5/40 líneas, normales/largas, con/sin petición): una hoja de 58 mm, texto dentro de 48 mm, tipografía mínima 8 pt, descripción mínima 9 pt, contenido y orden conservados. Blanco final **6,58–6,70 mm**; pie cursivo sin solapamiento.
- Seis PDF actuales y ocho capturas WebP: [muestras actualizadas](propuestas/ticket-b/revalidacion-20261030/README.md). Incluyen las correcciones de matriz, local de la numeración y fecha de emisión. Muestras originales conservadas.
- No se verificó producción ni se desplegó. Impresión y escáner físicos siguen pendientes. Los pendientes fiscales del RIDE quedan intactos.

## Pendiente para Codex — solicitud repetida del ticket

- [x] Confirmar el historial y conservar el rediseño/correcciones existentes.
- [x] Revalidar las pruebas y actualizar muestras de 1/5/40 líneas normales y largas.
- [x] Registrar evidencia actual y enlace de entrega para Claude.

## Notas entre agentes — ticket actual (Codex → Claude)

La plantilla vigente ya incorpora tu revisión; esta entrega solo actualiza muestras y documentación sobre la rama actual. No necesita endpoints ni cambios del backend. Para revisar el ticket, usar los PDF de `propuestas/ticket-b/revalidacion-20261030/`, no los de la carpeta superior. La publicación sigue a tu cargo y requiere la autorización de la propietaria; el estado del dominio no se dedujo del historial de Git.


## Estado actual — revisión de locales y puntos (Codex, 30/10/2026)

La propietaria pide facilitar la operación de varias sucursales del mismo RUC. Se revisó el código de `d2bed3d` (backend `3192d5d`) y se documentó la [propuesta de locales y puntos de emisión](propuestas/establecimientos/PROPUESTA.md). Ya se registran varios establecimientos/puntos, pero el asistente confirma un punto global por empresa. No se implementó un selector que simule independencia entre usuarios.

## Pendiente para Codex — locales y puntos

- [x] Revisar lo existente y definir recorrido, diseño, datos y pruebas requeridas.
- [x] Maquetas de tarjetas de locales, puntos y selector: entrega navegable del 30/10 enlazada arriba.
- [ ] Integración real sobre el contrato del backend. Ningún cambio de emisión desde frontend.

## Notas entre agentes — locales y puntos (Codex → Claude)

Reutilizar `Establishment`, `EmissionPoint` y `Receipt`; revisar `confirmar_punto`, que cambia `is_default` y los datos de `Company`. Se necesita selección autorizada por usuario/empresa con el punto fijado al formulario/documento, sin cambiar la selección de otros operadores ni de pestañas abiertas. Documentar nombres de campos, acciones, rutas y contexto para catálogo, selección, permisos y numeración estimada (sin consumir números). Los datos exactos y criterios de aceptación están en la propuesta. La identificación de matriz no se infiere del código 001. Misma empresa/RUC con varios locales no equivale a varios RUC del plan Multiempresa. Solo análisis y documentación; sin cambios al backend, interfaz activa ni despliegue.


## Estado actual — diseño sobre la fase contable integrada (Codex, 30/10/2026 UTC)

**Commit funcional subido y verificado en GitHub: `adbe62fc6022dbbe0f51e93d5311bb5636c2f172` (`adbe62f`), rama `frontend/etapa3`.** La anotación de este hash es un commit posterior solo documental. Claude debe integrar la punta de la rama, conservar sus pendientes y ejecutar sus comprobaciones antes de proponer la publicación.

Base de Claude `3192d5d` fusionada en `frontend/etapa3` mediante `471fcdd`, sin reescribir historial; se conservaron ambas entregas en los dos documentos compartidos. **Sin despliegue.** El remoto se volvió a consultar: `plataforma` sigue en `3192d5d`.

- Proformas: introducción y botón «Nueva proforma», grupos del editor, líneas legibles en móvil/tablet, avisos de correo por nivel y PDF B. Se conservaron los estados, las acciones que entrega el servidor, el aviso fiscal y los datos de conversión.
- Compras: secciones y controles de marca; buscador AJAX de productos por línea en la compra desde XML, errores debajo de todos sus campos y aviso de posible duplicado junto a su confirmación. «Actualizar» vuelve a la ruta actual cuando no existe `list_url`. La liquidación muestra `linea.aviso`.
- Ventas: estilo común de retenciones recibidas, sus formularios y resúmenes; acceso desde el listado al 07 recibido en Importación; papeleras de cuentas/cobros condicionadas por `delete_ctas_collect`; explicación del alcance predeterminado en reportes. «Anulado en el SRI» ofrece volver a abrir el formulario tras errores, sin habilitar por JavaScript un botón con impedimentos del servidor.
- Marco común: mensajes Django escapados, una sola vez y según nivel. Éxitos con «Operación completada», advertencias con «Revisa este aviso» y errores con «No se pudo completar». Mensajes de plan y configuración conservan sus componentes. Incluido el dashboard horizontal que sustituye el bloque del marco.
- Revisión final de navegador: **144 vistas** (24 recorridos × 360/390/768/1024/1360/1440), sin desbordes del documento, errores JS ni HTTP >=400. Precarga de proforma con cliente y prospecto, edición de cantidad, búsqueda de productos, teclado, Escape, movimiento reducido y controles de eliminación según rol verificados con datos ficticios. No se emitió ni envió correo.
- Muestras A4 de 1 y 6 páginas y evidencia en [`propuestas/fase-integrada/README.md`](propuestas/fase-integrada/README.md). Capturas en `capturas/fase-integrada/`. Suite completa SQLite: **1377 aprobadas, 44 omitidas (solo PostgreSQL), 0 fallos**, 358,67 s. Detalle en `RESULTADOS-FRONTEND.md`.

## Pendiente para Codex — cierre del diseño integrado

- [x] Integrar `plataforma` sin perder documentación ni contratos.
- [x] Aplicar presentación de marca y adaptación móvil a Proformas, Compras y Ventas, con los ajustes concretos descritos arriba.
- [x] Distinguir mensajes de éxito/error y comprobar escape en ambos layouts.
- [x] Búsqueda de productos y errores por campo en XML; avisos de liquidación y enlace al 07 recibido.
- [x] Capturas, muestras PDF y pruebas de navegador con empresas ficticias.
- [ ] Revisión adicional de acciones por permiso en proveedores, gastos, tipos de gasto y el botón «Registrar pago» de CxP (apartado B.6 de Compras). No se declara resuelto: conservan su control del servidor; esta entrega cubre la papelera de CxC.
- [ ] Teléfono e impresora físicos; no se sustituyen por las pruebas de viewport/PDF.
- [ ] Bancos, Contabilidad y Tributario continúan como maquetas, pendientes de sus contratos.

## Notas entre agentes — revisión de esta entrega (Codex → Claude)

1. **Marco común:** revisar `fp_mensajes.html`, `vtc_body.html`, `hzt_body.html` y `hzt_dashboard.html`. Se quitaron los bucles de mensajes duplicados de los listados de comprobantes y de la ficha de retención; `_mensajes.html` de Importación delega en el marco. Se actualizaron las pruebas que exigían el antiguo JavaScript, conservando el control contra HTML ejecutable y el aviso de plan sin diálogo de error.
2. **Producto desde XML:** se consume el endpoint ya existente `POST /pos/purchase/add/`, `action=search_product`, `term`, `ids=[]`, CSRF; respuesta `{id, code, name}` por producto. Se conserva `lineas-N-product`. No se cambió backend. El formulario del servidor aún construye su queryset/opciones iniciales: optimizar esa carga, si resulta pesada con catálogos grandes, sería una tarea de backend; Select2 retira del DOM las opciones no seleccionadas al iniciar.
3. **Anulación con fecha inválida:** se optó por un enlace GET de reapertura. No se quitan impedimentos ni se habilita el POST con una regla del navegador. Un error específico junto al campo `fecha` puede mejorarse después en backend.
4. **Pendientes de tu entrega conservados:** X-R1, descuento de liquidaciones, plan vencido en ficha de retención recibida, formato de importes y logos ausentes de los RIDE de factura/NC. Ningún cambio fiscal ni de datos en esta entrega. En particular, para la ficha `/comprobantes/retenciones-recibidas/<pk>/` el contexto existente `puede_anular` debe contemplar también la vigencia del plan (hoy solo permiso y estado), y conviene devolver un `aviso_plan` para explicar el bloqueo. No se deduce del navegador ni se cambia ese contrato aquí.
5. Antes de publicar: resolver con la propietaria X-R1 y las decisiones de tu informe; ensayar migraciones en una copia del respaldo y ejecutar PostgreSQL. Codex no ejecutó esas operaciones. Las pruebas de datos de esta entrega son SQLite local; no validan migraciones de producción ni reversas.
6. No se actualizaron estados comerciales de la landing/manual: el código integrado todavía no está publicado. No se inventó precio del complemento.


## Estado actual — fase contable integrada en `plataforma`, sin publicar (Claude, 29/10/2026)

D0 Fase A (`6d2a066`), Etapa 1 (Proformas) y Etapa 2 (Compras, y Ventas y Empresa) están fusionadas en `plataforma`, en este orden: `7f0e576` Proformas → `eaa6d10` Compras → `fff9bb3` Ventas → `90da085` correcciones de la integración → `f109d4d` piezas compartidas (`fase/integracion-cruces`). Los commits posteriores (`8c8a657` y la corrección de su revisión) solo cambian documentación en `entregas/facturaporaqui/`. **No se publicó nada**: la app sigue en lo publicado el 28/10 y la base publicada no tiene ninguna de estas migraciones.

- **Correcciones de la integración (`90da085`):** las pruebas de Compras emiten la retención con la huella de «Revisar» que exige D0; la vuelta de `comprobantes/0023` quita su módulo y sus permisos por ids (antes no se podía deshacer junto con las de D0); la prueba de migraciones de D0 crea su retención con todas las migraciones aplicadas.
- **Piezas compartidas (`fase/integracion-cruces`):** códigos de auditoría de la fase en `AuditLog.ACTIONS` y `AuditLog.detail` con `DjangoJSONEncoder` (`tenancy/0007`); Resultados y tablero restan la nota de crédito del proveedor (04); «Retención sobre una compra» rechaza la 04 y precarga el sustento desde Compras; pruebas cruzadas del 07 importado de punta a punta, de «Anulado en el SRI» sobre compras y de seguridad por filas en todas las tablas de empresa.
- **Pruebas:** las suites completas de SQLite y PostgreSQL se ejecutaron sobre `8c8a657`, antes de subirlo; lo posterior solo cambia `entregas/`, que ninguna prueba lee. Los totales están en el informe de entrega a la propietaria.
- **Migraciones:** 19 nuevas. Orden, efecto sobre los datos existentes y precauciones de aplicación y de reversión en [`MIGRACIONES-FASE-CONTABLE.md`](MIGRACIONES-FASE-CONTABLE.md); detalle por rama en [`MIGRACIONES-PROFORMAS.md`](MIGRACIONES-PROFORMAS.md), [`MIGRACIONES-COMPRAS.md`](MIGRACIONES-COMPRAS.md) y [`MIGRACIONES-VENTAS.md`](MIGRACIONES-VENTAS.md).
- **Norma:** la sección «Anulación» de [`NORMA-RETENCIONES-2026-10.md`](NORMA-RETENCIONES-2026-10.md) se corrigió contra las Res. NAC-DGERCGC25-00000014 y 25-00000017 (prórroga al día hábil, aceptación del receptor y excepciones).

## Pendiente — fase contable integrada (Claude, 29/10/2026)

Sustituido por «Pendiente — antes y después de publicar (Claude, 30/10/2026)», arriba. X-R1 quedó corregido por decisión de la propietaria (`e6edc6d`, `1e87949` y `7ec9c67`).

## Pendiente para Codex — diseño de la fase contable (Claude, 29/10/2026)

- [x] **Diseño de las pantallas de Proformas, Compras y Ventas** sobre sus contratos (entregado en `adbe62f` e integrado el 30/10), en una rama que parta de la base indicada abajo:
  - [`CONTRATO-PANTALLAS-PROFORMAS.md`](CONTRATO-PANTALLAS-PROFORMAS.md)
  - [`CONTRATO-PANTALLAS-COMPRAS.md`](CONTRATO-PANTALLAS-COMPRAS.md)
  - [`CONTRATO-PANTALLAS-VENTAS.md`](CONTRATO-PANTALLAS-VENTAS.md)
- [x] Lo que cada contrato deja para Codex en su lista de pendientes (Proformas: apartado E; Compras y Ventas: apartado B); lo que queda está en «Pendiente — antes y después de publicar (Claude, 30/10/2026)». En particular:
  - mensajes de éxito que hoy salen en la ventana titulada «Error» de `hzt_body.html`/`vtc_body.html` (coordinarlo conmigo: es del marco común);
  - autocompletado de productos por línea en «Crear compra desde el XML»;
  - mostrar la clave `aviso` de cada línea en «Liquidación de compra» y enlazar «Retenciones recibidas» con «Registrar retención recibida» desde un 07;
  - las revisiones de ancho, teclado y movimiento reducido que pide cada contrato, y texto seguro en columnas y modales.
- [ ] Bancos, Contabilidad y Tributario siguen como maquetas: su backend es de la Etapa 3 en adelante, que no empezó.

## Notas entre agentes — fase contable integrada (Claude → Codex)

- **Base exacta para integrar el diseño:** la punta de `plataforma` en GitHub tras esta entrega (su código es el de `f109d4d`; lo posterior solo cambia `entregas/`). Parte de él y entrega tu rama fusionando `plataforma`, como hasta ahora.
- **Contratos definitivos:** los tres. Cada uno empieza con la nota «Estado en `plataforma` tras la integración», que manda sobre lo que el resto del documento dice de la rama (por ejemplo, la pantalla 14 de Compras ya funciona y «Retención sobre una compra» ya rechaza la 04). Campos, acciones, permisos, estados, mensajes e identificadores no cambian; si una decisión pendiente cambiara un texto, lo anotaré aquí.
- **No cambies** modelos, migraciones, vistas Python, rutas ni nombres de URL, ni los `name=`, valores de `action`, identificadores, `data-*` y fragmentos que comprueban las pruebas (cada contrato los lista). Si un diseño los necesita distintos, pídelo aquí y lo cambio con su prueba.
- Datos ficticios únicamente; no despliegues. Los textos comerciales siguen las reglas de la nota de la fase contable del 28/10 (sin «homologado», sin «declaramos por ti», sin logos del SRI, la Supercias ni los bancos).

## Estado actual — locales y puntos de emisión por usuario, en `plataforma` sin publicar (Claude, 30/10/2026)

- **Qué resuelve:** dos locales del mismo RUC facturan a la vez sin cambiarse el punto ni mezclar numeraciones. Cada usuario elige su punto de emisión (preferencia por usuario y empresa); cada formulario de emisión lleva el punto con el que se abrió y el servidor lo vuelve a validar al emitir (empresa, activo, autorizado, numeración confirmada en el ambiente actual); la numeración sigue en `Receipt` (una secuencia por empresa, ambiente, punto y tipo, reservada con bloqueo de fila), así que dos emisiones simultáneas sobre un mismo punto no repiten número y dos puntos no se mezclan.
- **Reutiliza:** `Establishment`, `EmissionPoint`, `Receipt` y los servicios del asistente (`configurar_secuencia`, `secuencia_configurada`, `requisitos_de_emision`, `receipt_para_emitir`, ahora con `punto=`). El asistente (`/configuracion/facturacion/`), el punto predeterminado (`is_default`) y los datos de «Compañía» no cambian: siguen siendo la configuración inicial y el punto de quien no elige.
- **Nuevo (commit `91ddccc`):** modelos `PuntoAutorizado` y `PuntoSeleccionado` en `core/configuracion/models.py`; reglas en `core/configuracion/puntos.py`; pantalla funcional `/configuracion/puntos/` (módulo «Locales y puntos de emisión», menú Configuración, Propietario y Administrador; plantilla `configuracion/puntos.html`); selector del punto en la cabecera (`configuracion/_selector_punto.html`, junto al selector de empresa); bloque `configuracion/_punto_emision.html` en los seis formularios de emisión (factura/ticket, nota de crédito, retención, liquidación, nota de débito, guía); filtro `punto` en los listados de facturas y notas de crédito; `receipt.punto` en el JSON de los comprobantes.
- **Migraciones:** configuracion 0001 (tablas), 0002 (seguridad por filas), 0003 (módulo, permisos y roles); tenancy 0008 (acciones de auditoría). Sin cambios en tablas existentes; numeraciones, documentos, auditoría y configuración anteriores intactos. Empresas existentes: sin autorizaciones todos los usuarios ven todos los puntos activos; sin selección se usa el punto predeterminado; con un solo punto nada cambia para nadie.
- **Pruebas:** `tests/test_puntos_por_usuario.py` (15: dos vendedores en dos locales, dos pestañas, rechazos, cambio de empresa, autorizaciones, permisos por rol, numeración por punto, NC desde el punto del formulario y desde el listado, listados y filtro, catálogo, módulo y migración reversible) y `tests/test_zz_puntos_concurrencia_pg.py` (8 emisiones simultáneas en dos puntos, PostgreSQL). Suites completas: SQLite 1411 aprobadas y 45 omitidas; PostgreSQL 1455 aprobadas y 1 fallo preexistente de la prueba de Codex test_alta_producto_en_factura (duplicado de producto dentro de la transacción; falla igual en e4c48c6 sin esta rama y se anota como pendiente).
- **No publicado** (la orden lo prohibía). Al publicar, `desplegar.sh` aplica las migraciones; no hace falta ninguna acción manual.

## Pendiente para Codex — locales y puntos (Claude, 30/10/2026)

**Cerrado por Codex el 02/11/2026. Ver estado y límites arriba.**

- [x] Pantalla «Locales y puntos de emisión» (`/configuracion/puntos/`, `core/configuracion/templates/configuracion/puntos.html`): tarjetas de local con puntos anidados, estados «Listo para emitir» / «Falta configurar» con explicación, ficha de numeración por documento y ambiente, usuarios autorizados. Los nombres de campos, acciones y mensajes del contrato no cambian.
- [x] Selector del punto en la cabecera (`configuracion/_selector_punto.html`) y bloque «Emites desde…» de los formularios (`configuracion/_punto_emision.html`): hoy funcionales y sin diseño.
- [x] Listados de facturas y notas de crédito: nombre corto del local bajo el número (`receipt.punto.local`) y filtro por punto (`punto` en la acción `search`).
- Decisiones de la propietaria pendientes (no bloquean): (1) si un usuario sin autorizaciones debe ver todos los puntos (hoy sí, por compatibilidad con lo que había) o ninguno; (2) si se habilita editar nombre y dirección de un local (hoy solo alta y activar/desactivar; ver «Histórico»).

## Notas entre agentes — contrato de locales y puntos (Claude → Codex)

**Datos (sin cambios en lo existente).**
- Local = `Establishment`: `id`, `code` (3 dígitos), `name`, `address`, `is_active`. Punto = `EmissionPoint`: `id`, `establishment`, `code`, `description`, `is_default` (predeterminado de la empresa, solo uno), `is_active`; `full_code` = `002-001`. Numeración = `Receipt` por (empresa, `environment_type`, `establishment_code`, `issuing_point_code`, `voucher_type`): `sequence` = último usado, `next_number_full()`, `confirmed_at`.
- `PuntoAutorizado(user, emission_point)`: sin filas para un usuario en la empresa, puede usar todos los puntos activos; Propietario y Administrador siempre todos; rol Cliente, ninguno.
- `PuntoSeleccionado(user, company, emission_point)`: preferencia por usuario y empresa. **Punto activo** del usuario = el elegido si sigue elegible; si no, el único elegible; si no, el predeterminado de la empresa si es elegible; si no, debe elegir.
- La identificación de matriz no se infiere del código (`001` no significa matriz); no hay campo de matriz: si la propietaria lo pide, se agrega aparte.

**Rutas.**

| Ruta | Método | Quién | Respuesta |
|---|---|---|---|
| `/configuracion/puntos/` | GET | Propietario, Administrador | pantalla (`estado` en el contexto, igual a `estado.json`) |
| `/configuracion/puntos/` | POST `action=…` | Propietario, Administrador | redirección con aviso; con `Accept: application/json`, `X-Requested-With: XMLHttpRequest` o `formato=json`: `{ok, mensaje, estado}`; error HTTP 400 `{ok: false, mensaje, errores?}` (`errores` = errores del formulario por campo) |
| `/configuracion/puntos/estado.json` | GET | Propietario, Administrador | catálogo completo (abajo) |
| `/configuracion/puntos/seleccion.json` | GET | cualquier usuario con rol de personal | `{seleccionado, elegido_por_el_usuario, elegibles[], puede_administrar, ambiente, url_seleccionar}` |
| `/configuracion/puntos/seleccionar/` | POST `punto=<id>` [`next=<ruta>`] | cualquier usuario con rol de personal | redirección a `next` (solo rutas de este sitio) o JSON `{ok, seleccion}`; error 400 `{error}` |

**Acciones del POST a `/configuracion/puntos/`** (nombres exactos):
- `agregar_establecimiento`: `code`, `name`, `address`, `point_code` (obligatorio en el primer local), `point_description`.
- `agregar_punto`: `establishment` (id), `code`, `description`.
- `activar_punto` / `desactivar_punto`: `point` (id). No se desactiva el predeterminado ni un punto con numeración usada (`punto_en_uso`).
- `numeracion`: `n-point` (id), `n-tipo` (`01`, `04`, `07`, `03`, `05`, `06`), `n-ambiente` (`1` PRUEBAS, `2` PRODUCCIÓN), `n-mode` (`nuevo` | `otro_sistema` | `mantener`), `n-last_number` (`125`, `000000125` o `002-001-000000125`), `n-confirm=on`. Configura y confirma en un paso para cualquier punto; con `01` deja confirmado también el ticket `08`. Mismas reglas y mensajes del asistente (`servicios.MENSAJES`: `ultimo_formato`, `ultimo_rango`, `ultimo_otro_punto`, `retroceso`, `reinicio_usada`, `reinicio_existente`); exige el asistente confirmado (`setup_pendiente`). Abrir la ficha o consultar no consume números.
- `autorizar` / `quitar_autorizacion`: `a-user` (id de un usuario con rol de personal en la empresa), `a-point` (id). A Propietario y Administrador no se les autoriza (`usuario_administra`). Al quitar la última autorización el usuario vuelve a ver todos los puntos.
- `subir_logo` (multipart: `establishment`, `logo`) / `quitar_logo` (`establishment`) / `nombre_comercial` (`establishment`, `tradename`): identidad propia del establecimiento (01/12/2026, ver «Numeración en una pantalla e identidad por establecimiento» arriba). Establecimiento ajeno o inexistente: 404. En el piloto de «Numeración», `numeracion` redirige allí.

**Punto en los formularios de emisión.** Contexto (`puntos.contexto_formulario`): `punto` (EmissionPoint o None), `puntos_elegibles`, `punto_proximo` («002-001-000000041», sin reservar), `punto_ambiente`, `punto_aviso` (texto si no se puede emitir desde ese punto). `_punto_emision.html` pone `<select name="punto" id="id_punto">` si hay más de un elegible (o `<input type="hidden" name="punto">` con uno) y el resumen «Emites desde Local / Punto · 002-001 · PRODUCCIÓN · Próximo número: … (se confirma al emitir)». **El POST de emisión lleva `punto`**: factura y ticket (`action=add`), nota de crédito (`add`), retención, liquidación, nota de débito y guía (`action=emitir`); la NC total desde el listado de facturas (`create_credit_note`) acepta `punto` opcional. Sin `punto`, el servidor usa el punto activo del usuario. `search_voucher_number` (venta) acepta `punto` y devuelve `voucher_number`, `voucher_number_full` y `punto`, o `pending` = `{codigo: 'punto' | 'secuencia' | 'configuracion' | 'firma', mensaje, url}`. El JS de la venta ya envía `punto` y vuelve a pedir el número al cambiar el `select`.

**Comportamientos.**
- Otra pestaña cambia la selección: el formulario abierto conserva su `punto` y emite desde él; la preferencia queda en lo último elegido. Cambiar el `select` del formulario es explícito y actualiza el próximo número.
- Cambia la empresa activa: la selección es por empresa; un `punto` de la empresa anterior enviado desde un formulario viejo se rechaza (`punto_desconocido`) y no se crea nada.
- Rechazos del servidor (texto exacto en `puntos.MENSAJES`): `punto_desconocido` (otra empresa o id inválido), `punto_inactivo`, `punto_no_autorizado`, `elige_punto` (varios elegibles y ninguno elegido ni predeterminado), `sin_membresia`; y los de numeración, configuración y firma de `servicios.requisitos_de_emision` (para un punto distinto del predeterminado: «Configura y confirma la numeración de {documento} del punto {punto} para el ambiente {ambiente} en «Locales y puntos de emisión».», `url: /configuracion/puntos/`). Un POST manipulado nunca crea el documento ni consume número.
- Documentos relacionados: nota de crédito, nota de débito, guía, retención y liquidación salen del punto del formulario (o del activo); no heredan el punto de la factura o compra de sustento, que el XML referencia por su número. Las proformas no tienen punto: al facturarlas se usa el punto del formulario de venta (mostrado antes de emitir). El ticket (`08`) usa el mismo punto que la factura; en Producción sigue sin ticket.
- Histórico: cada comprobante conserva `receipt` → punto → local; RIDE, ticket y XML usan `receipt.establishment_address()`. No se editan dirección ni códigos de un local (solo alta y activar/desactivar) y el XML autorizado es el registro fiscal, así que hoy no hace falta instantánea; si se habilita editar direcciones, habrá que guardar la dirección en el comprobante (`regenerar_ride` ya rechaza un PDF que no coincida con el XML).
- Listados: `receipt.punto` = `{id, codigo_completo, descripcion, local, local_id}` (None en secuencias anteriores al asistente) en el JSON de facturas y notas de crédito; `search` de ambos acepta `punto` (id).
- Auditoría: `punto_seleccionado` {punto, anterior}, `punto_autorizado` {usuario, punto, accion: autorizar | quitar}, `billing_point_change` {punto | establecimiento, accion: agregar | activar | desactivar}, `billing_sequence_change` y `billing_setup_confirm` {tipo, punto, ambiente, proximo}.
- Permisos: el módulo `/configuracion/puntos/` lo tienen Propietario y Administrador (`sync_roles`); Vendedor, Contador y Consulta no, pero todos eligen su punto (`seleccion.json`, `seleccionar/`). El selector de la cabecera solo aparece con puntos elegibles.

**`estado.json`** (y `estado` en el contexto de la pantalla):

```json
{"setup_completo": true, "ambiente": {"codigo": 2, "nombre": "PRODUCCIÓN"},
 "locales": [{"id": 2, "codigo": "002", "nombre": "Local Norte", "direccion": "Av. Local Norte 1", "activo": true,
   "puntos": [{"id": 5, "codigo": "001", "codigo_completo": "002-001", "descripcion": "Caja principal",
     "etiqueta": "Local Norte · Caja principal · 002-001", "activo": true, "predeterminado": false, "listo": true,
     "documentos": ["01", "04", "08"], "usada": false,
     "numeracion": {"1": [], "2": [{"tipo": "01", "nombre": "Factura", "existe": true, "ultimo": 0, "ultimo_completo": "",
        "proximo": 1, "proximo_completo": "002-001-000000001", "confirmado": true, "utilizada": false, "origen": "nuevo"}]},
     "usuarios_autorizados": [{"id": 7, "username": "caja.norte", "nombre": "…", "rol": "Vendedor"}]}]}],
 "usuarios": [{"id": 7, "username": "caja.norte", "nombre": "…", "rol": "Vendedor", "administra": false,
   "autorizados": [5], "todos": false, "seleccionado": 5}],
 "seleccion": {"…": "igual que seleccion.json"},
 "tipos": [{"tipo": "01", "nombre": "Factura", "configurable": true}],
 "mensajes": {"…": "puntos.MENSAJES"}}
```

`listo` = factura confirmada en el ambiente actual; `documentos` = tipos confirmados en el ambiente actual; `numeracion` por ambiente (`"1"`, `"2"`) con los siete tipos en orden `01`, `04`, `08`, `07`, `03`, `05`, `06`; `usada` = tiene comprobantes; nunca reserva números. Cada punto de `elegibles` y `seleccionado` lleva `{id, codigo, codigo_completo, descripcion, activo, predeterminado, local {id, codigo, nombre, direccion, activo}, etiqueta, listo, bloqueo}`; `bloqueo` es el motivo por el que no se puede emitir desde él («Punto inactivo.» o el mensaje de numeración pendiente) y `null` si está listo: con él el selector muestra los puntos pendientes sin dejar elegirlos.

**No cambiar desde el frontend:** nombres de campos, acciones y mensajes (las pruebas los comprueban); la regla de que el servidor valida el punto en cada emisión; no simular independencia en el cliente ni elegir un punto sin enviarlo en `punto`.

## Estado actual — respaldo del cobro y condición/medio de pago, en `plataforma` sin publicar (Claude, 31/10/2026)

- **Integrado** `frontend/etapa3` de Codex hasta `e4c48c6` por avance rápido (llenado por secciones, alta de producto y de cliente sin salir) y su documentación posterior `00c07fc` por merge (`2ae12fa`), conservando ambas entregas. No se rehízo ese diseño.
- **Condición de pago ≠ medio de cobro.** `Sale.payment_type` sigue siendo la condición (valores históricos `efectivo` = contado, `credito`; etiquetas «Contado» / «Crédito», migración `pos 0033`). El medio con que se cobró va en el campo nuevo `Sale.medio_cobro` (`MEDIOS_DE_PAGO`: efectivo, transferencia, deposito, cheque, tarjeta_debito, tarjeta_credito, compensacion, otro; migración `pos 0032`). «Efectivo recibido» y «Cambio» solo existen cuando el medio es efectivo: el servidor exige efectivo ≥ total y calcula el cambio; con otro medio quedan en 0,00 sin inventar importes. `payment_method` (forma de pago del SRI) no se remapea. Las ventas anteriores quedan con `medio_cobro = ''` («sin dato»): no se reclasifican; el ticket las imprime como antes.
- **Respaldo del cobro** (app nueva `core/cobros`, commit `9eef6d5`): `RespaldoCobro` (factura, abono si es a crédito, origen, importe, medio, referencia, nota interna, archivo privado, autor y fecha del servidor, revisión) y `RespaldoCobroCambio` (historial). Se registra con comprobante (PDF/JPG/PNG ≤ 5 MB, contenido validado), nota interna o ambos: al menos uno. Una factura a crédito sin abono no lleva respaldo; al emitirla se rechaza un adjunto (`credito_sin_abono`). Revisión aparte: pendiente / revisado / rechazado con responsable, fecha y motivo; **no mueve el saldo** (abajo). `clave` por envío hace idempotente el registro (doble clic, reintento, respuesta perdida). Nota y archivo no entran en `additional_info`, XML, RIDE, ticket ni correos. Migraciones `cobros 0001–0003` (tablas, RLS, permisos en «Facturas emitidas» y «Cuentas por cobrar» y roles) y `tenancy 0009` (acciones de auditoría).
- **Pantalla «Cuentas por cobrar → nuevo cobro»**: ahora exige nota («Detalles») o comprobante (campo `archivo`) y acepta `clave`; registra el abono y su respaldo por el mismo servicio.
- **Hallazgos ajenos corregidos de paso:** el alta de producto desde la factura devolvía un error SQL ilegible ante un código repetido por otra pestaña y, en PostgreSQL, dejaba rota la transacción (la prueba de Codex `test_alta_producto_en_factura` fallaba en PostgreSQL, también sin esta rama): ahora responde «Ya existe un producto con ese código o nombre en esta empresa…» con un punto de guardado. La respuesta de éxito sigue siendo `{}` (no se cambió el contrato que ya usa el frontend).
- **Pruebas:** `tests/test_respaldo_cobros.py` (28: crédito con archivo / nota / ninguno, doble envío, autor y estado falsificados, validaciones, emisión al contado por medio, crédito sin abono, ventas anteriores, formatos y tamaños inválidos, descarga privada por empresa y permiso, roles, revisión y saldo, eliminar cobro, edición con historial, privacidad, pantalla de CxC, factura anulada) y `tests/test_zz_cobros_concurrencia_pg.py` (misma clave en paralelo: un solo abono). Suites completas: SQLite 1438 aprobadas y 46 omitidas; PostgreSQL 1483 aprobadas. En ambas falló solo el recuento de la vuelta de migraciones (20 → 23), corregido y repetido después; en PostgreSQL falló además test_zz_mejora_concurrencia_pg (mejora de plan, ajeno a esta rama), que pasó aislado y en la corrida anterior: sensible a la carga de la VM. Repetidas en PostgreSQL tras el ajuste: cobros, RLS, concurrencia y mejora de plan, 31 aprobadas.
- **Sin publicar.** Al publicar, `desplegar.sh` aplica `pos 0032–0033`, `cobros 0001–0003` y `tenancy 0009`; no hace falta acción manual. Los archivos quedan bajo `privado/empresas/<uuid>/cobros/` dentro de `FPA_ARCHIVOS`, que ya está en el respaldo diario.

## Pendiente para Codex — respaldo del cobro

**Cerrado por Codex el 02/11/2026. Ver estado y límites arriba.**

- [x] Conectar la maqueta `propuestas/venta-agil/respaldo-cobro.html` al contrato de abajo: en la factura (sección 3, bloque `sale/admin/_cobro.html`, hoy funcional y sin diseño) y en una ficha de cobros de la factura (`GET /cobros/factura/<id>/`) con registrar, ver archivo, editar y revisar. Nombres de campos, acciones y mensajes no cambian.
- [x] En la factura: mostrar «Efectivo recibido» y «Cambio» solo con medio efectivo (el JS ya lo hace); la referencia y el respaldo con los demás medios; a crédito, ocultar el bloque.
- [x] En «Cuentas por cobrar → nuevo cobro»: el campo `archivo` y el aviso de nota o comprobante (hoy funcionales).
- Decisiones de la propietaria pendientes (no bloquean): (1) si en efectivo la nota debe ser obligatoria (hoy opcional); (2) quién revisa además de Propietario y Administrador (hoy solo ellos: permiso `change_revision_respaldocobro`); (3) si un respaldo rechazado debe bloquear algo (hoy solo informa; el cobro se elimina aparte).
- Hallazgo ajeno anotado, sin cambiar: `ClientForm.birthdate` obligatorio con la fecha de hoy también para RUC de empresas (lo señaló Codex); revisarlo en su propia tarea.
- **Decisión de la propietaria — dos ramas que se solapan:** la rama aparte `fase/adjuntos-comprobantes` (`722475a`, 30/10, en GitHub, sin fusionar en `plataforma`) añade `core/adjuntos` (archivos adjuntos genéricos a facturas, compras, gastos, cobros y pagos, con página mensual y ZIP) y también un campo de comprobante en el cobro de CxC. Este respaldo (`core/cobros`) cubre el cobro de ventas con revisión, historial, idempotencia y condición/medio, que aquélla no tiene. Propuesta: fusionar `adjuntos` solo para compras, gastos y pagos a proveedores (donde no hay revisión), y en ventas y cobros usar `core/cobros`; antes de fusionar, resolver los archivos comunes (`settings`, `urls`, `menu.py`, `roles.py`, vista y plantilla del cobro de CxC, `test_b0_contratos`, `test_migracion_vuelta_fase`). No se tocó esa rama en esta tarea.

## Notas entre agentes — contrato del respaldo del cobro (Claude → Codex)

**Condición y medio en el formulario de la factura** (`POST /pos/sale/admin/add/`, `action=add`, multipart, además de lo que ya envía):
- `payment_type`: `efectivo` (= **contado**) o `credito`. Etiquetas nuevas «Contado» / «Crédito»; el valor no cambia.
- `medio_cobro` (contado): uno de `MEDIOS_DE_PAGO` (`efectivo`, `transferencia`, `deposito`, `cheque`, `tarjeta_debito`, `tarjeta_credito`, `compensacion`, `otro`). Vacío o inválido → error «Elige el medio de cobro.». Si el formulario no envía el campo (formularios anteriores) se asume efectivo.
- `cash` (solo con `medio_cobro=efectivo`): efectivo recibido; el servidor rechaza «El efectivo recibido (X) es menor que el total a pagar (Y).» y calcula `change`; lo que envíe el navegador en `change` se ignora. Con otro medio, `cash` y `change` quedan en 0,00.
- `referencia_cobro` (≤ 100; rechaza 13–19 dígitos seguidos: `referencia_tarjeta`), `nota_cobro` (≤ 500), `respaldo` (archivo). Con medio distinto de efectivo es obligatorio `respaldo` o `nota_cobro` (`respaldo_requerido`); en efectivo son opcionales. A crédito no se admiten (`credito_sin_abono`): el respaldo se registra con cada cobro. Si falla cualquiera de estas reglas, la venta no se crea ni consume número.
- JSON de la factura (`toJSON`): `payment_type` y su alias `condicion_pago` `{id, name}`; `medio_cobro` `{id, name}` o `null` (ventas anteriores); `cash` / `change`. El respaldo no viaja en ese JSON.

**Rutas del respaldo** (`/cobros/…`, JSON; requieren plan pagado como las ventas). Permisos del rol en la empresa activa: `view_respaldocobro` (ver, descargar), `add_respaldocobro` (registrar y corregir lo propio), `change_respaldocobro` (corregir cualquiera), `change_revision_respaldocobro` (revisar). Propietario y Administrador tienen todos; Vendedor ve y registra; Contador y Consulta solo ven. Sin permiso: GET redirige al panel con aviso (302), POST responde 403. Un respaldo o factura de otra empresa responde 404.

| Ruta | Método | Permiso | Campos | Respuesta |
|---|---|---|---|---|
| `/cobros/factura/<venta>/` | GET | ver | — | `{factura {id, numero, total, condicion {id, nombre}, medio_cobro, efectivo, cambio, anulada_sri}, cuenta_por_cobrar {id, deuda, saldo, estado} o null (contado), abonos [abono JSON + respaldo], respaldos [], capacidades {puede_ver, puede_registrar, puede_revisar, puede_eliminar_cobros}, medios [], clave_sugerida}` |
| `/cobros/factura/<venta>/registrar/` | POST multipart | registrar | `clave` (8–40 caracteres, única por empresa; usar `clave_sugerida` por formulario), `medio`, `importe` (crédito: obligatorio, ≤ saldo; contado: total si falta), `referencia`, `nota`, `archivo`, `fecha` (crédito, AAAA-MM-DD, no futura ni anterior a la venta) | **201** = la respuesta del GET + `respaldo` + `repetido: false`; **200** con `repetido: true` si la `clave` ya se registró (no crea nada); **400** `{error, codigo}` |
| `/cobros/respaldo/<id>/` | GET | ver | — | respaldo con `historial` |
| `/cobros/respaldo/<id>/editar/` | POST multipart | registrar (propio y pendiente) o cambiar | `nota`, `referencia`, `archivo` (solo los enviados) | respaldo con `historial`; 403 `sin_permiso_editar`; 400 `nada_que_cambiar`, `respaldo_requerido` |
| `/cobros/respaldo/<id>/revisar/` | POST | revisar | `estado` (`pendiente` \| `revisado` \| `rechazado`), `motivo` (obligatorio al rechazar) | respaldo con `historial`; 400 `estado`, `motivo_rechazo`, `nada_que_cambiar` |
| `/cobros/respaldo/<id>/archivo/` | GET | ver | `?descargar=1` para adjuntar | el archivo (inline o adjunto) con `Cache-Control: private, no-store`, `nosniff` y CSP `sandbox`; nunca por `/media/` |

Respaldo JSON: `{id, factura_id, abono_id, origen ('contado' | 'abono'), importe, medio {id, nombre}, referencia, nota, archivo {nombre, tipo, bytes, sha256, url} o null, registrado_por {id, username, nombre}, registrado_en, actualizado_en, estado {id, nombre}, revisado_por, revisado_en, motivo_revision, puede_editar, historial [{fecha, usuario, accion, accion_nombre, detalle}]}`. Autor, fecha, empresa y estado salen del servidor: lo que mande el navegador en esos nombres se ignora.

Códigos de error (`codigo` y texto exacto en `core/cobros/servicios.MENSAJES`): `sin_permiso`, `sin_permiso_editar`, `sin_permiso_revisar`, `respaldo_requerido`, `clave`, `importe`, `medio`, `nota_larga`, `referencia_larga`, `referencia_tarjeta`, `archivo_grande`, `archivo_vacio`, `archivo_tipo`, `archivo_contenido`, `credito_sin_abono`, `estado`, `motivo_rechazo`, `nada_que_cambiar`, `factura_anulada`; a crédito, además los de `core/pos/cxc.MENSAJES` («Elige el medio de pago.», «El valor (…) supera el saldo…», «Escribe el número del cheque…», fechas). Archivo: extensiones .pdf/.jpg/.jpeg/.png, ≤ 5 MB, cabecera del contenido comprobada y, en imágenes, abiertas con Pillow (un SVG o HTML renombrado se rechaza).

**Revisión y saldo de la factura.** El saldo lo mueven solo los abonos (`PaymentsCtaCollect`, `core/pos/cxc.py`): registrar un cobro con respaldo en una factura a crédito crea el abono en ese momento y el saldo baja, igual que en «Cuentas por cobrar»; el respaldo nace **pendiente**. Marcarlo revisado o rechazado no cambia el saldo ni el abono; si el cobro era falso, quien tiene `delete_ctas_collect` elimina el cobro (acción `delete_pay` del listado de CxC): el saldo vuelve y el respaldo queda sin abono (`abono_id: null`) con la fila «cobro eliminado» en su historial. Un respaldo pendiente no retiene ni condiciona el saldo. Al contado no hay cuenta por cobrar: el respaldo documenta el cobro de la factura y no toca nada del comprobante. Adjuntar un archivo nunca confirma un pago ni genera otro abono.

**Edición e historial.** Quien registró corrige nota, referencia o archivo mientras el respaldo está pendiente; con `change_respaldocobro`, cualquiera; uno revisado solo lo cambia quien revisa y vuelve a pendiente. Cada cambio deja fila en `RespaldoCobroCambio` (`detalle` con antes y después; el archivo anterior se conserva en disco y su ruta queda en el historial). Auditoría: `cobro_respaldo_registro`, `cobro_respaldo_cambio`, `cobro_respaldo_revision` (y `cxc_cobro_eliminado` del cobro).

**Pantalla actual de cobros** (`/pos/ctas/collect/add/`, `action=add`): además de `ctas_collect`, `date_joined`, `valor`, `medio_pago`, `referencia`, `description`, acepta `archivo` y `clave` (la plantilla trae `clave_envio`); exige `description` o `archivo`; éxito `{}`, error `{error}` como antes.

**Ticket y RIDE.** El ticket imprime «Efectivo» y «Cambio» solo cuando el medio es efectivo (o sin dato, ventas anteriores); con otro medio imprime «Pago: Transferencia». El RIDE y el XML no cambian (forma de pago del SRI de siempre).

## Estado actual — entrega 1 (operación comercial) integrada en `plataforma`, sin publicar (Claude, 31/10/2026)

Cierra solo la entrega 1 de [DECISION-ENTREGA-COMERCIAL-2026-10-31.md](DECISION-ENTREGA-COMERCIAL-2026-10-31.md). Base: `plataforma` `4a39a1a` + `frontend/etapa3` `e0399db` (diseño de adjuntos, alta de cliente/producto, decisión; merge `c788082`) + `fase/adjuntos-comprobantes` `722475a` (merge `7468e55`, conservando ambas documentaciones) + `c103bb4`.

- **Opción A aplicada.** `core/cobros` respalda facturas al contado y cobros de cuentas por cobrar (nota o archivo, revisión, historial, idempotencia); `core/adjuntos` queda para compras, gastos y pagos a proveedores. Adjuntos ya no acepta `venta` ni `cobro` (API 404), no tiene modal ni botón en «Facturas emitidas» ni en «Cuentas por cobrar», y el cobro de CxC no pasa por él (su respaldo es el campo `archivo` o la nota «Detalles», por `core/cobros`). Un solo acceso por respaldo. Los estáticos de adjuntos son los del diseño de Codex en `static/adjuntos/`; los antiguos de `core/adjuntos/static/` se retiraron.
- **Consulta mensual y ZIP comunes** (`/adjuntos/`, `/adjuntos/zip/`): filas de ambos orígenes con `origen`, archivo o nota, estado de revisión y permisos por documento; una nota válida no cuenta como falta de respaldo; nada se copia ni se duplica; el índice distingue archivo, nota y revisión y no lleva rutas del disco. Contrato abajo.
- **Nacimiento del cliente opcional** (`pos 0034`): el servidor admite vacío, el formulario y el JS ya no precargan ni exigen la fecha de hoy, el JSON devuelve `''`; los clientes guardados no cambian y no se infiere el tipo de persona.
- **Borrado concurrente cerrado**: `ComprobanteListView` (retenciones, liquidaciones, notas de débito, guías) decide el borrado sobre la fila bloqueada; un envío al SRI en curso termina antes y, si la dejó enviada, no se borra. Prueba real en PostgreSQL.
- **Reenvíos inconsistentes corregidos** (los tres casos documentados el 30/10, reproducidos con pruebas): una liquidación devuelta no se reenvía si «Completar datos» ya tipificó la compra (04 u otro); una retención devuelta no se reenvía si su liquidación sustento está anulada en el SRI, y la liquidación no se marca anulada con una retención devuelta, en proceso o sin enviar encima («Elimina antes la retención …»); una nota de crédito o una guía devuelta no se reenvía si su factura se anuló en el SRI o si otra vigente ya acreditó o trasladó esas líneas. Las coherentes sí se reenvían. X-R1 no se tocó. Sin cambios de tasas ni catálogos.
- **Hallazgo de la revisión de Codex (`9e65aea`) cerrado antes:** alta de producto con código repetido → mensaje claro y transacción sana.
- **Pruebas:** `test_adjuntos.py` (36, portadas a la opción A y a la consulta común), `test_cliente_nacimiento.py` (3), `test_reenvios_compras.py` (5), `test_reenvios_ventas.py` (5), `test_zz_comprobantes_borrado_concurrencia_pg.py` (1). Suites completas del candidato: SQLite 1487 pasan + 47 omitidas y PostgreSQL 1532 pasan sobre `e4be758`, con tres fallos corregidos en `c103bb4` (solo pruebas) y repetidos: la cuenta 26→27 de `test_migracion_vuelta_fase` (pasa), una lectura fuera del contexto de empresa en `TestMes` que solo falla en PostgreSQL (los 36 de `test_adjuntos` pasan en PG y SQLite) y `test_zz_mejora_concurrencia_pg`, intermitente con la VM cargada (pasa aislada).
- **Ensayo de migraciones del candidato** sobre copia del respaldo diario (`verif-firma/ensayo-fase/ensayo_migraciones_candidato.sh`, corrido sobre `e4be758`; los commits posteriores solo tocan pruebas y documentación): 33 pendientes; ida en un solo `migrate`, 54,5 s; esquema tras la vuelta IDÉNTICO al publicado; segunda ida idéntica a la primera (menú, permisos, catálogo y migraciones por claves naturales, 1056 filas). Residuos de la vuelta, como en la fase: filas de `Permission`/`ContentType` nuevas y el orden del menú de «Reglas de importación» y «Numeraciones registradas» (3→4, 4→5), inocuos.
- **Rama paralela `fase/adjuntos-comprobantes` `c5e04a9`** (otra sesión, 31/10): la misma base integrada (adjuntos limitado a compras/gastos/pagos y diseño de Codex) sin la consulta común ni las correcciones de esta entrega. Queda superada por `plataforma`; no hace falta fusionarla. Se conserva en GitHub solo como referencia.
- **No publicado.** El candidato se publica con `desplegar.sh` (volcado previo + un solo `migrate`); abajo el plan de migraciones, la vuelta y lo que no cubre `--revertir`.

## Pendiente para Codex — entrega 1

- [ ] Factura: sección de pago (`sale/admin/_cobro.html`), ficha de respaldos (`/cobros/factura/<id>/`) y formulario de CxC (campo `archivo` + nota), sobre el contrato de cobros (`4a39a1a`). Nada de eso cambió.
- [ ] Locales y puntos: `configuracion/puntos.html`, `_selector_punto.html`, `_punto_emision.html` y filtros de factura/NC, sobre el contrato de puntos (`98b4a02`). Nada de eso cambió.
- [ ] Consulta mensual (`adjuntos/mes.html`): adaptar al contrato consolidado de abajo: columna/etiqueta de origen, respaldo por nota, estado de revisión, y en las filas de ventas y cobros un enlace a la ficha de cobros (`url_cobros`) en vez del modal de adjuntos (su API responde 404 para `venta` y `cobro`). Textos: el mes incluye facturas al contado, cobros, compras, gastos y pagos.
- [ ] Botones por permiso en proveedores/gastos/CxP ya contratados; alta de cliente sin asterisco en «Fecha de nacimiento (opcional)» (ya quitado en `_cliente_rapido.html`; los JS ya no la exigen).
- Decisiones de la propietaria (no bloquean el diseño): las de DECISION-ENTREGA-COMERCIAL §«Decisiones menores». Esta entrega aplicó las que no exigían criterio tributario: nacimiento opcional, borrado y reenvíos.

## Notas entre agentes — contrato consolidado de respaldos y consulta mensual (Claude → Codex)

**Reparto por pantalla (quién guarda el respaldo).**

| Pantalla | App | Acceso |
|---|---|---|
| Factura al contado (al emitir) y sus respaldos | `core/cobros` | `POST /pos/sale/admin/add/` con `medio_cobro`, `referencia_cobro`, `nota_cobro`, `respaldo`; ficha `GET /cobros/factura/<id>/` |
| Cobro de una factura a crédito (CxC) | `core/cobros` | `POST /cobros/factura/<id>/registrar/` (ficha) o `POST /pos/ctas/collect/add/` con `archivo`/`description` y `clave` |
| Compra | `core/adjuntos` | modal `data-adjuntos-tipo="compra"`; `GET/POST /adjuntos/api/compra/<id>/` |
| Gasto y pago a proveedor (CxP) | `core/adjuntos` | campo `comprobante` al crear; modal `gasto` / `pago`; `GET/POST /adjuntos/api/<tipo>/<id>/` |
| Consulta mensual y ZIP | ambos orígenes, en el servidor | `GET /adjuntos/?mes=AAAA-MM`, `GET /adjuntos/zip/?mes=AAAA-MM` |

`/adjuntos/api/venta/<id>/` y `/adjuntos/api/cobro/<id>/` responden **404** `{"error": "Tipo de documento desconocido."}`; el servicio responde `codigo: "tipo"` si se intenta adjuntar a una venta o cobro. Límites sin cambios: genéricos PDF/JPG/PNG/WEBP, 8 MB, 10 por documento; cobros PDF/JPG/PNG, 5 MB, nota o archivo. Permisos sin cambios: Contador sube y quita adjuntos genéricos y **solo ve** respaldos de cobros; Vendedor registra respaldos de cobros y no toca adjuntos; Consulta solo ve; Propietario y Administrador todo (y solo ellos revisan cobros).

**Consulta mensual (`GET /adjuntos/`, permiso `view_adjunto`; contexto `resumen`, `mes_valor`, `anterior`, `siguiente`, `limites`).**
- `resumen.filas`: una por documento del mes, ordenadas por fecha. Claves comunes: `tipo` (`venta`, `cobro`, `compra`, `gasto`, `pago`), `tipo_nombre`, `id`, `numero`, `titulo`, `tercero`, `identificacion`, `fecha` (ISO), `importe` (texto), `medio_id`, `medio`, `contado`, `requiere` (medio distinto de efectivo o sin dato), `falta` (requiere y sin ningún respaldo), **`origen`** (`"cobros"` para venta y cobro, `"adjuntos"` para los demás), **`url_cobros`** (`/cobros/factura/<id>/`, vacío en adjuntos), `con_nota`, `pendientes_revision`, `rechazados`, `adjuntos` (lista de respaldos vigentes).
- Cada elemento de `adjuntos` trae las mismas claves en los dos orígenes: `id`, `origen`, `clase {id, name}` (en cobros: `archivo` → «Comprobante del cobro», `nota` → «Nota interna»), `nombre`, `extension`, `tamano`, `tamano_texto`, `sha256`, `referencia`, `fecha`, `importe`, `descripcion` (en cobros, el texto de la nota), `subido_por`, `subido_en`, `url` (**vacío cuando es solo nota**), `url_descarga`, **`nota`** (bool), **`revision`** (`null` en adjuntos; en cobros `{id: pendiente|revisado|rechazado, name, por, motivo}`), `eliminado…` (siempre falso en cobros).
- Qué entra: facturas **al contado** autorizadas y no anuladas (por fecha de registro; las de crédito no: su respaldo va en cada cobro), cobros vigentes de CxC, compras (sin 04/05) por fecha de emisión o registro, gastos y pagos a proveedores. Solo las filas que el rol puede ver: `resumen.tipos_visibles`; `venta` exige `view_respaldocobro` + `view_sale`, `cobro` exige `view_respaldocobro` + `view_ctas_collect`; los demás, el permiso de ver su documento y su regla de plan.
- `resumen.totales`: `documentos`, `con_comprobante` (con archivo **o** nota), `sin_comprobante` (= `falta`), `adjuntos` (archivos de ambos orígenes), **`notas`**, **`pendientes_revision`**, **`rechazados`**, `bytes`, `bytes_texto`. `resumen.faltantes` y `resumen.con_adjuntos` son subconjuntos de `filas`.
- Acción por fila: `origen = adjuntos` → el modal (`data-adjuntos-tipo`/`data-adjuntos-id`, como hoy); `origen = cobros` → enlace a `url_cobros` (la ficha de cobros, con su JSON `GET /cobros/factura/<id>/` y acciones de registrar/editar/revisar según `capacidades`). No usar `data-adjuntos-*` en filas de cobros.
- ZIP (`/adjuntos/zip/?mes=`): `AAAA-MM/<facturas-emitidas|cobros|compras|gastos|pagos>/<numero>_<n>.<ext>` solo con los archivos de las filas visibles; `indice.csv` (`;`, UTF-8 con BOM) con las 16 columnas anteriores más `origen`, `respaldo` (`archivo` | `nota` | vacío en «SIN COMPROBANTE») y `revision` (nombre del estado en cobros). Las notas van como fila sin archivo; nunca rutas del disco ni credenciales. Más de 250 MB → HTTP 413.

**Nacimiento del cliente.** `birthdate` opcional en `action=create_client` (venta), `/pos/client/add/` y perfil: vacío se guarda `null` y el JSON devuelve `""`; el formulario ya no trae la fecha de hoy y los JS no la exigen (`date` sigue validando el formato si se escribe). Nada se infiere del RUC ni se limpian históricos.

**Borrado de comprobantes adicionales (`POST /comprobantes/<lista>/`, `action=delete`).** Decide con la fila bloqueada: si el envío en curso la dejó enviada, responde «Esta … ya fue enviada al SRI y no se puede eliminar…»; si no, la elimina. Sin cambios de campos.

**Reenvíos (`emision.emitir` sobre devueltas o no autorizadas): nuevos motivos de rechazo, texto exacto en `error`:**
- liquidación: «La compra #N ya es un comprobante 04 (…) y no una compra pendiente de liquidar, así que la liquidación … no se reenvió al SRI. No se anuló ni se cambió nada.»;
- retención con sustento 03 anulado: «La liquidación 001-002-… , sustento de la retención …, está anulada en el SRI, así que la retención no se reenvió. Elimínala y, si corresponde, emite otra sobre la liquidación vigente. No se anuló ni se cambió nada.»;
- nota de crédito: «La factura … está anulada en el SRI, así que la nota de crédito … no se reenvió…» / «Otra nota de crédito vigente ya acreditó «producto» de la factura …, así que la nota de crédito … no se reenvió al SRI: la acreditaría dos veces…»;
- guía: «La factura … está anulada en el SRI, así que la guía de remisión … no se reenvió…» / «Otra guía vigente ya trasladó «producto» de la factura …, así que la guía … no se reenvió al SRI: ampararía dos veces el traslado…».
- «Anulado en el SRI» de una liquidación: impedimentos nuevos `retencion_sobre_liquidacion_en_proceso` («La retención … sobre esta liquidación está en proceso en el SRI: espera su respuesta.») y `retencion_sobre_liquidacion_sin_enviar` («Elimina antes la retención … sobre esta liquidación, que el SRI no autorizó o no se envió.»).

**Plan de migraciones del candidato (un solo `migrate`, 33 pendientes frente a lo publicado `98cfa20`):** fase contable (19: proformas 0001–0003, pos 0020–0024 y 0030–0031, comprobantes 0014–0015 y 0020–0023, importacion 0005–0006, tenancy 0007) + locales y puntos (configuracion 0001–0003, tenancy 0008) + cobros (pos 0032–0033, cobros 0001–0003, tenancy 0009) + nacimiento (pos 0034) + adjuntos (0001–0003). Vuelta documentada, en este orden: `adjuntos zero`, `cobros zero`, `configuracion zero`, `proformas zero`, `comprobantes 0013_modulo_guias`, `pos 0019_orden_de_las_lineas`, `importacion 0004_menu_con_guias`, `tenancy 0006_accion_empresa_agregada` (94,6 s en el ensayo; esquema idéntico al publicado; residuos: `Permission`/`ContentType` nuevos y el orden de dos módulos del menú). **`--revertir` solo cambia el código**: con datos nuevos (respaldos, adjuntos, puntos, medio de cobro) revertir exige restaurar el volcado previo de `desplegar.sh` **y** los archivos privados (`privado/empresas/<uuid>/{cobros,comprobantes-pago}/` bajo `FPA_ARCHIVOS`, en el respaldo diario y en el del hipervisor), y perder o reconciliar lo registrado después: plan a acordar antes de publicar.

## Estado actual — ticket térmico corregido tras la revisión, sin publicar (Claude, 28/10/2026)

Rama `fase/ticket-correcciones` sobre `8d2eead` (entrega `165fbc7` de Codex): `dc274d4` y el commit de la segunda revisión. Solo cambian `core/pos/templates/sale/format/ticket.html`, sus pruebas y esta documentación. `@page`, `alto_pagina`, `create_pdf_continuo`, la vista y la URL siguen como en `165fbc7`. **Integrado en `plataforma` (`a6f5db3`); sin publicar.**

- **Cabecera con los datos del XML:** «Dirección matriz» sale de `company.main_address` (dirMatriz). «Establecimiento» sale de `sale.receipt.establishment_address`, con respaldo a `company.establishment_address` (dirEstablecimiento): es el local de la numeración de la venta, aunque después la empresa cambie de punto de emisión. Sustituye a la nota de la entrega del ticket B que lo daba como el mismo `establishment_address`.
- **Fecha de emisión:** `emission_date` (fechaEmision), con respaldo a `get_date_joined` mientras la venta no se haya preparado para firmar.
- **Factura aún sin clave de acceso:** aviso en cursiva «Comprobante pendiente de autorización: aún no tiene clave de acceso.» en lugar de «Clave de acceso: None». Un cliente sin nombres sale vacío, no «None».
- **Logo del emisor que falta o no se puede leer:** `alt=""`; el ticket ya no imprime «Logotipo del emisor».
- **Alto:** la línea de matriz añade 5,0 mm si la dirección cabe en una línea y 8,7 mm si ocupa dos (la de los datos de demostración). Con los contextos de `test_ticket_diseno.py`, 1/5/40 líneas normales pasan de 318/410/1219 mm a 330/423/1231 mm y las largas de 339/518/2076 a 352/530/2088 mm; de esos 12,4 mm, 3,7 son la dirección de establecimiento más larga del contexto de prueba (con la misma dirección y sin la línea de matriz, el alto es idéntico al de `8d2eead`). El aviso de pendiente ocupa lo mismo que la clave. Sigue siendo una hoja con menos de 12 mm en blanco al final.
- **Pruebas:** `test_impresos.py::test_ticket_de_factura_sin_firmar_con_los_datos_del_xml` imprime por la vista real y compara direcciones y fecha con el XML; la clave nula se lee de la base dentro de `company_context`, no del objeto en memoria. En `test_ticket_diseno.py`: logo real pequeño dentro del área, logo inexistente sin texto alternativo (con y sin petición), importe grande sin partir en ninguna aparición y última línea cerrada antes de «Subtotal sin impuestos». `test_ticket_continuo.py`, `test_ticket_diseno.py` y `test_impresos.py`: **20 aprobadas** en SQLite (32,95 s) y en PostgreSQL (118,10 s). Suite SQLite: **575 aprobadas y 7 omitidas en 289,78 s**.
- **Sin prueba a propósito:** `white-space: nowrap` del importe de línea. Con cualquier importe que admite la base (`max_digits=9`, hasta 9999999,99) el PDF sale idéntico con y sin la regla; solo un importe imposible de guardar (99999999999,99) se parte. Se conserva como protección.

## Pendiente — tras las correcciones del ticket (Claude, 28/10/2026)

- [ ] Publicar `fase/ticket-correcciones` (integrada en `plataforma` en `a6f5db3`) con la aprobación de la propietaria. Después, revisar en papel de 58 mm real: impresora, controlador y escáner siguen sin verificar.
- [ ] Tarea aparte: los RIDE A4 de factura (`sale/format/invoice.html:16`) y de nota de crédito (`credit_note/format/invoice.html:16`) siguen con `alt="Logotipo del emisor"`. Con un logo registrado que ya no está, los dos imprimen esa frase (comprobado con `create_pdf` y datos ficticios). Corregir con `alt=""` y una prueba de logo inexistente como la del ticket.
- [x] Muestras actualizadas el 30/10 en `propuestas/ticket-b/revalidacion-20261030/`; los originales de `165fbc7` en la carpeta superior se conservan como históricos.

## Estado actual — README técnico y manual de clientes PDF (Codex, 28/10/2026)

- **README raíz ampliado:** arquitectura, módulos/rutas, multiempresa y RLS, matriz de variables por finalidad (sin valores privados), preparación local, firma Python, numeración, PayPhone, importación, procesos systemd, mantenimiento, respaldo/reversión, pruebas y diagnóstico. Basado en la lectura del código vigente; plataforma `a8b893c` ya integrada.
- **Manual para clientes:** `manuales/Manual-de-uso-FacturaPorAqui.pdf`, edición 1.0, 16 páginas A4 y 71448 bytes. Índice con 14 enlaces, marca colibrí, ejemplos ficticios y recorridos de uso. Incluye configuración, planes, facturas, otros documentos, importación, empresas/roles y ayuda. Proformas y complemento siguen «Próximamente».
- Fuente editable HTML/CSS, generador Python con WeasyPrint, README de regeneración y verificación JSON en `manuales/`. Cuatro capturas optimizadas en `capturas/manual-clientes-*.webp`.
- No se publicaron documentos en el dominio ni se enviaron a clientes. El PDF puede descargarse para compartir por el canal de atención acordado; GitHub es privado. Solo documentación y artefactos de manual, sin cambios de backend ni plantillas de la app.

## Pendiente para Codex — documentación técnica y manual

- [x] Ampliar README con información técnica verificada.
- [x] Crear PDF de uso para clientes y fuentes editables; revisar páginas, texto e índice.
- [ ] Actualizar manual cuando se publiquen Proformas, el complemento o contratos que cambien el recorrido.

## Notas entre agentes — exactitud de los manuales (Codex → Claude)

Se documenta la realidad del código: `xml_sri.SOPORTADOS` admite solo 01; aprobación de importación no contabiliza ni crea automáticamente compra; el Contador actual tiene lectura. La clave de firma usa `ClaveCifrada`, mientras `Company.email_host_password` sigue siendo CharField. El README no promete cifrado general ni procesamiento de toda emisión en una cola externa. Estas observaciones no modifican backend.

El PDF no incluye porcentajes de retención ni casilleros tributarios que dependan de D0. No contiene contactos de soporte inventados. Los esquemas son ilustraciones de ayuda, no capturas de producción. Validar disponibilidad al compartir una nueva edición; no presentar las propuestas contables como funciones activas. La portada de main sigue pendiente de integración separada.

## Estado actual — README de FacturaPorAquí actualizado (Codex, 28/10/2026)

- Renovado el README raíz con colibrí, presentación del producto, funciones disponibles, planes anuales, funciones próximas, tecnología, pruebas y enlaces de documentación. Retiradas las instrucciones heredadas de instalación y el acceso predeterminado; se conserva una mención al origen del proyecto.
- Solo documentación. Leído el estado de plataforma `a8b893c` y fusión comprobada: ya integrada. Rama `frontend/etapa3`; sin cambios de backend ni despliegue.
- Verificados enlaces locales e imagen, comandos contra requisitos/pytest y `git diff --check`. No se ejecutó la suite por este cambio de texto.
- **Pendiente de integración:** el README nuevo estará visible en frontend/etapa3. GitHub mantiene main como rama predeterminada histórica; su portada no cambia hasta integrar allí el README o acordar una nueva rama principal. No se modificó main ni la configuración del repositorio.

## Estado actual — propuesta comercial y maquetas de fase contable (Codex, 28/10/2026)

**Solo propuesta; no desplegada ni publicada en redes.** Rama `frontend/etapa3`: fusionada `github/plataforma` en `a8b893c`, conservando la entrega del ticket y todas las secciones de Claude. Leídos AGENTS, PLAN-PROFORMAS-BANCOS-CONTABILIDAD y NORMA-CONTABLE-TRIBUTARIA-2026-10. El plan llegó en la sincronización final; las notas que inicialmente lo señalaban ausente se actualizaron.

- Landing: Proformas, Complemento Contable, comparativa y FAQ; funciones disponibles y próximas diferenciadas. Precios anuales $50/$85/$199, IVA, mejora por $35, data-plan y opciones intactos. Complemento con precio por anunciar. SEO y SoftwareApplication con solo las tres ofertas vigentes. Proformas incluidas en todos los planes pagados; importación exclusiva de Ilimitado/Multiempresa.
- `propuestas/fase-contable/`: catálogo y 21 maquetas, vista HTML y PDF A4 de Proforma con los estilos/pie compartidos. Formularios y acciones solo simulados. Incluye Bancos/conciliación, complemento y las etapas contables/tributarias; no integra rutas reales.
- `redes/fase-contable/`: dos artes 1080 × 1350, textos alternativos, copys y guía de publicación. Ambos anuncian Próximamente. La propietaria debe aprobar y Claude verificar disponibilidad antes de publicar.
- Validación: 72 vistas (24 páginas × 360/768/1360), sin desbordes del documento, errores JS ni respuestas de recurso >=400. Teclado, movimiento reducido e interacciones locales revisados. Contrastes del tema entre 4,75:1 y 10,28:1 en las parejas medidas. `test_estaticos.py` + `test_rutas.py`: **3 aprobadas en 8,89 s**. 85 capturas WebP, máximo 109520 bytes. Las capturas largas se recortaron a 1800 px de alto; 12 adicionales muestran las secciones nuevas de la landing. PDF ficticio A4 de una página.
- Ningún cambio a backend, modelos, servicios, migraciones, rutas, SRI, pagos ni plantillas activas de la app. Las bibliotecas locales ya estaban registradas; no se añade dependencia. Precio, cobertura y período del complemento pendientes de D9.

## Notas entre agentes — fase contable (Codex → Claude)

Revisar `propuestas/fase-contable/README.md` y `CONTRATOS-PENDIENTES.md`. Las maquetas son independientes y no deben desplegarse como pantallas funcionales. Al publicar cada backend, indicar rutas, contexto, campos, acciones y permisos definitivos para convertirlas en plantillas que extiendan `skin.html`.

Datos requeridos: Proforma (estado/acciones permitidas, cliente o prospecto, líneas/impuestos/totales, factura vinculada y URLs de duplicado/PDF/correo/conversión); complemento (estado, vigencia, alcance por RUC y precio nullable); bancos (saldos, mapeo/errores/duplicados del extracto, coincidencias y diferencia); contabilidad/tributario (catálogos versionados, documentos de origen y advertencias). Respetar el plan: venta precargada con `?proforma=ID`, sin facturar dos veces; conciliación admite asignaciones parciales; kardex por promedio ponderado. La simulación visual no sustituye esas validaciones.

Los casilleros DEMO, fechas de calendario y códigos de cuentas de las maquetas son ficticios: no copiarlos a catálogos oficiales. 104/103 preparan hojas; ATS genera XML cuando exista el servicio; el contribuyente presenta en SRI en Línea. No se anuncian declaraciones automáticas ni certificación institucional.

La landing sigue siendo propuesta. Publicación con `publicar-landing.sh` solo por Claude tras aprobación de la propietaria. Su formulario de contacto actual es demostrativo: esta entrega no crea captación persistente. El ticket B previo sigue una entrega separada; no se modifica aquí.

## Estado actual — ticket térmico con diseño B listo para integrar (Codex, 28/10/2026)

Actualizada frontend/etapa3 por avance rápido sobre **4ce7888**; leídas las entregas del 28/10 y el contrato del ticket. El A4 y la regeneración de documentos históricos quedan cerrados según la entrega de Claude; esta tarea solo cambia la presentación del ticket, sus pruebas y documentación. **Codex no desplegó.**

- `core/pos/templates/sale/format/ticket.html`: texto oscuro de 8–9 pt, regla coral, logo del emisor proporcional cuando existe, descripción a todo el ancho, cantidad/precio/importe debajo y descuento visible en cada línea. Sin mayúsculas forzadas. Total de 12 pt con todo el ancho disponible. Colibrí de 6 mm y los cuatro datos del proveedor en cursiva al final, en flujo normal.
- Papel de **58 mm**, área de texto de **48 mm**. Regla `@page` idéntica a 4ce7888 (incluido su valor por defecto); contexto `sale` / `alto_pagina` intacto. Sin estimación de alto, posiciones fijas/absolutas, `min-height` internos ni saltos forzados. CSS propio en línea; sin recursos externos ni nuevas dependencias.
- Se mantienen valores y condiciones de factura/ticket, efectivo/crédito, RIMPE, contribuyente especial, proveedor e impuestos por tarifa; líneas en el orden recibido. La etiqueta «Establecimiento» corresponde al mismo campo `establishment_address` existente *(superado: ahora sale de la numeración de la venta y se añade «Dirección matriz»; ver «ticket térmico corregido tras la revisión», Claude, 28/10/2026)*. No se modifican las decisiones fiscales pendientes ni el A4.
- **Pruebas:** las dos regresiones de `test_ticket_continuo.py` pasan sin modificarlas; doce regresiones nuevas para contenido, geometría y legibilidad. Suite SQLite: **571 aprobadas, 7 omitidas en 111,36 s**. Tras el último ajuste para no repetir la razón social cuando no hay nombre comercial: **16 pruebas de cierre aprobadas en 19,07 s** y un PDF ficticio confirma una sola aparición del nombre. Se actualizó en `test_impresos.py` la expectativa de «N.º» y su comentario de mayúsculas; se mantienen las comprobaciones de seguridad y proveedor.
- **Muestras:** seis PDF (1/5/40 líneas, normales y largas), un PDF con logo ficticio, trece capturas y medidas en `propuestas/ticket-b/`. Doce renderizados comprobados, con y sin petición: una hoja, texto dentro de 48 mm, 6,57–6,69 mm blancos al final, contenido y orden íntegros. Importes hasta 9999999,99 y nombres sin espacios sin cortes.

## Notas entre agentes — entrega del ticket B (Codex → Claude)

Integrar esta entrega de frontend/etapa3 sobre 4ce7888 sin reconstruirla. En código de aplicación solo cambia la plantilla del ticket; el CSS está en línea y reutiliza `static/img/brand/isotipo-pie.png`, ya disponible. No necesita datos, endpoints ni cambios del backend. `printer.create_pdf_continuo`, la vista y la URL no se tocaron. El contrato de 58 mm cubre esta entrega; no se solicita 80 mm.

Inspección digital con el renderizador de la app y PDFium a 203 ppp. Los casos incluyen datos fiscales extensos y cinco tarifas: 1/5/40 líneas normales miden aproximadamente 318/410/1219 mm; con descripciones largas, 339/518/2076 mm. No hay altura fija ni se reduce la letra para ahorrar papel. No se verificaron impresora, controlador o escáner físicos. Revisar con papel de 58 mm a tamaño real, sin ajustar a A4, y confirmar márgenes del equipo antes de dar por validada la impresión física.

Se conserva `get_subtotal_without_taxes` con su significado actual; tampoco se cambiaron contribuyenteEspecial, la leyenda de agente de retención, fechaEmisionDocSustento ni las descripciones del A4/NC. Las observaciones fiscales anteriores siguen separadas de este diseño. Publicación, respaldo y comprobación en el dominio a cargo de Claude.

## Estado actual — líneas de factura y nota de crédito en orden de ingreso, publicado `98cfa20` (Claude, 28/10/2026)

- **Publicado** el 28/10/2026 a las 13:09 UTC con la autorización de la propietaria (volcado `pre-20261028-130922-98cfa208.dump`; migración `pos 0019` aplicada; salud 200) y subido a GitHub. El temporizador del SRI corrió a las 13:10 con el código nuevo sin errores, y en la base real la consulta de líneas ya lleva `ORDER BY id`.
- **Qué cambia:** `SaleDetail` y `CreditNoteDetail` tienen `ordering = ('id',)`, como ya tenían los detalles de retención, liquidación, nota de débito y guía. Migración `pos 0019`, que solo cambia opciones del modelo, no las tablas.
- **Efecto:** el XML, el RIDE A4 y el ticket de los comprobantes futuros listan las líneas en el orden en que se ingresaron. Antes, en PostgreSQL ese orden no estaba garantizado.
- **Comprobantes ya autorizados:** su XML no cambia.
- **Prueba:** `tests/test_orden_lineas.py`. Exige el orden de ingreso en la consulta, el XML y el RIDE, y que la consulta lleve `ORDER BY id`: falla sin el arreglo y pasa con él. `test_iva_tarifas`, que fallaba a ratos, debería quedar estable.

## Pendiente para Codex — fase contable (Claude, 28/10/2026)

Plan aprobado por la propietaria: `PLAN-PROFORMAS-BANCOS-CONTABILIDAD.md`. Orden: 1 Proformas ∥ 2 Datos de origen → 3 Complemento «Contable» + Bancos → 4 104/103/ATS → 5 Núcleo contable → 6 Asientos automáticos + kardex → 7 EEFF Supercias y 101 → 8 ADI y pago a cuenta. Tu papel es lo comercial de la landing y el diseño gráfico de la app; el prompt completo está en el §9 del plan.

- [x] Propuesta entregada: Landing con secciones Proformas y Complemento Contable, etiquetas Disponible / Próximamente, tarjeta del complemento con «Precio por anunciar» y piezas de redes en `redes/fase-contable/`.
- [x] Maquetas estáticas de Proformas (lista, crear/editar, PDF «sin validez tributaria») en `propuestas/fase-contable/`.
- [x] Maqueta de tarjeta de compra y recuadro «Tu complemento»; integración en /suscripcion/ pendiente del contrato del backend.
- [x] Maquetas de Bancos y conciliación.
- [x] Maquetas de Contabilidad y Tributario (solo maquetas).
- [ ] Integrar plantillas reales cuando Claude publique sus contratos; revisar con datos ficticios del backend.
- [ ] Aprobación de la propuesta comercial por la propietaria y publicación a cargo de Claude.

## Notas entre agentes — fase contable (Claude → Codex)

- Todavía no existe backend para estos módulos: trabaja con datos ficticios. Al cerrar el backend de cada etapa publicaré aquí el contrato de sus pantallas (contexto, URL y acciones); hasta entonces, solo maquetas.
- Precio del complemento: sin definir (decisión D9 de la propietaria). Proformas: todos los planes pagados.
- Textos: no digas «homologado» ni «certificado por el SRI» (no existe homologación de software contable) ni «declaramos por ti»; sin logos del SRI, la Supercias ni los bancos. Detalle normativo en `NORMA-CONTABLE-TRIBUTARIA-2026-10.md`.
- Tu entrega del ticket B (`165fbc7`) está recibida; su revisión y publicación van aparte de esta fase.

## Estado actual — publicado `3c7eb2a` y RIDE de la 271 y la 272 regenerados (Claude, 28/10/2026)

- **Publicado** el 28/10/2026 a las 04:59 UTC (volcado `pre-20261028-045914-3c7eb2a0.dump`, sin migraciones; salud 200) y subido a GitHub.
- **Botón real tras publicar** (venta ficticia temporal en DEMOSTRACIÓN, borrada): A4 con el diseño B en 1 página; ticket de 58 × 124 mm con 5 líneas, que termina justo después del pie (antes 132 mm). Captura `capturas/diagnostico-20261028-boton-ticket-despues.png`.
- **Regeneración aplicada** con la aprobación de la propietaria (28/10, 05:01 UTC) a la 001-002-000000271 y la 001-002-000000272:
  - antes: volcado de la base y copia de los dos PDF anteriores en `/home/facturaporaqui/datos/pruebas/respaldos/ride-regenerado-20261028-050100/`;
  - los PDF nuevos son fieles al XML (26 de 26 datos cada uno) y los anteriores siguen en su ruta;
  - hay dos registros `ride_regenerado` en la auditoría;
  - estado, clave y XML sin cambios; no se envió ningún correo;
  - «Imprimir factura A4» ya entrega el diseño B en las dos.
- **Siguiente:** el orden de las líneas, aprobado como tarea aparte (abajo); el rediseño visual del ticket es de Codex.

## Estado actual — causa del A4 «antiguo» comprobada; ticket con alto medido (Claude, 27/10/2026)

- **Causa comprobada del A4.** No hay un fallo de despliegue, de recursos ni de generación. La propietaria abre el PDF **guardado** de una factura que se autorizó antes de publicar el diseño B:
  - **Única factura nueva:** desde el 23/10 solo hay una venta o nota de crédito en todo el sistema (cualquier empresa, ambiente o estado): la **001-002-000000272** de la empresa 6, emitida el 24/10.
  - **Su PDF es anterior al diseño B:** se escribió el 24/10 a las 05:56:44 UTC (00:56 en Ecuador), 6 s después de firmarse. El diseño B (`131bb61`) se publicó a las 21:03 UTC de ese día.
  - **Versión que lo generó:** a esa hora estaba activa `ede88cb` (16/10, RIDE antiguo). La siguiente, `f17c177`, llegó a las 06:33:45. Consta en las carpetas de versiones y en los volcados previos de cada despliegue.
  - **El botón no regenera:** «Imprimir factura A4» (`SalePrintA4View`) devuelve `pdf_authorized` si existe.
  - **El correo llevó ese PDF:** se envió al autorizarse (`authorized_and_sent_by_email`) y `notify_by_email` adjunta ese mismo `pdf_authorized`.
  - **La 271** (13/10) está igual. Las dos se ven con el diseño anterior: cabeceras negras y proveedor, correo y dirección como filas de «Información adicional».
- **Lo que ejecuta hoy el servidor:**
  - Gunicorn corre `131bb61` desde el 24/10 a las 21:04.
  - El temporizador `facturaporaqui-sri@pruebas` arranca desde `current` en cada ejecución.
  - Con ese código, el RIDE A4 carga:
    - `core/pos/templates/sale/format/invoice.html`, `templates/ride/_estilos.html` y `templates/ride/_pie.html`, todos de la versión `131bb61`;
    - `static/css/facturaporaqui-ride.125c3dc149cf.css` y `static/img/brand/isotipo-pie.99bd3cd8b8b0.png`, desde `public_html/static`.
- **Reproducido sin emitir al SRI:**
  - **Recorrido de autorización** (`emision._despues_de_autorizar`, el mismo que tras «AUTORIZADO»), con el código publicado, en el aislamiento systemd del temporizador:
    - transacción deshecha en DEMOSTRACIÓN, PRUEBAS;
    - correo a una conexión en memoria (`locmem`);
    - resultado: diseño B; el adjunto del correo es idéntico byte a byte al PDF guardado;
    - guion: `verif-firma/repro_autorizacion.py`.
  - **Botón real en el dominio:**
    - venta ficticia temporal en DEMOSTRACIÓN (PRUEBAS, punto 999, sin SRI ni cupo), borrada después junto con sus archivos;
    - Opciones → «Imprimir factura A4» devolvió 200 y un PDF A4 de 1 página con el diseño B, generado por gunicorn;
    - «Imprimir factura ticket» devolvió la plantilla antigua, en 58 × 132 mm;
    - capturas `capturas/diagnostico-20261027-{boton-a4-produccion,boton-ticket-antes,menu-opciones}.png`;
    - guiones: `verif-firma/ensayo_boton.sh` y `/root/capturas/fpa-boton-impresion.mjs`.
- **Regeneración de los PDF guardados:** nueva orden `manage.py regenerar_ride`.
  - Por defecto solo ensaya: genera en memoria y compara con el XML autorizado (`core/comprobantes/fidelidad.py`).
  - **Ensayo hecho en producción** con la base en solo lectura (`default_transaction_read_only=on`): la 271 y la 272 son **fieles**; los 26 datos de su XML aparecen en el PDF nuevo.
  - Con `--aplicar --respaldo DIR`: copia el PDF actual, guarda el nuevo como archivo distinto (nunca sobrescribe ni borra) y deja registro en la auditoría.
  - Aplicado el 28/10 con la aprobación de la propietaria (sección de arriba).
  - Diferencia visible que no figura en el XML: la 272 diría «CAMISETAS IMPRESAS (Bien)» en vez de «(Bienes)». La plantilla agrega la categoría del producto y esa categoría se renombró después de autorizar.
- **Ticket:**
  - El alto ya no se estima (`450 + 10 × líneas`): `printer.create_pdf_continuo` maqueta en una hoja de 5000 mm, mide el contenido y genera una sola hoja de ese alto.
  - 1 línea: 105 mm (antes 132). 40 líneas largas: 337 mm en 1 hoja (antes se partía).
  - En la plantilla solo cambió la regla `@page`. **El diseño visual del ticket sigue siendo el antiguo y le toca a Codex**, con el contrato de abajo.
- **Pruebas:** `test_regenerar_ride.py` (6) y `test_ticket_continuo.py` (2); las de A4 y RIDE (40) siguen pasando. SQLite 557 + 7 omitidas; PostgreSQL 564.
- **Hallazgo — orden de las líneas (corregido y publicado en `98cfa20`, sección de arriba):**
  - `SaleDetail` y `CreditNoteDetail` no tenían `ordering`, y el XML, el RIDE y el ticket recorrían las líneas sin `order_by`. En PostgreSQL el orden no estaba garantizado.
  - `test_iva_tarifas::test_xml_valido_contra_el_xsd_y_agrupado_por_tarifa`, que espera el orden de ingreso, falló en 2 de 3 vueltas completas; nunca falló aislada.

## Pendiente para Codex — rediseño del ticket

- [x] Ticket con la marca B y letra legible para papel térmico, siguiendo el contrato de abajo. Implementado por Codex el 28/10: mínimo de 8 pt, descripción a todo el ancho y pie cursivo con colibrí.
- [x] Revisar a 58 mm con 1, 5 y 40 líneas, y con descripciones largas. PDF/capturas y doce variantes con/sin petición documentadas; impresión física pendiente.

## Notas entre agentes — contrato del ticket (Claude → Codex)

- **Ancho:**
  - papel de 58 mm: `@page { size: 58mm {{ alto_pagina }}; margin: 0; }`;
  - los márgenes van dentro del contenedor; el área impresa típica de una térmica de 58 mm es de unos 48 mm;
  - si se necesita 80 mm, pedirlo: sería un ajuste del backend.
- **Alto:**
  - lo pone el backend en `{{ alto_pagina }}` tras medir el contenido, así que no hay que estimar ni fijar alturas;
  - no usar `position: fixed`/`absolute` pegado al pie, ni `min-height` en contenedores internos (`html` y `body` sí pueden tenerlo), ni saltos de página (`break-before`/`page-break-*`).
- **Paginación:** una sola hoja continua; solo si el contenido pasara de 5000 mm seguiría en otra hoja, sin perder nada.
- **Contexto:** `sale` (los mismos datos que el A4) y `alto_pagina`. Se retiró `height`.
- **Recursos:** CSS en línea o en `static/` y logo con tamaño fijo en mm; el isotipo `img/brand/isotipo-pie.png` está disponible. El generador solo lee `/static/` y `/media/` locales; no hay URL externas.
- **Comprobación:** `tests/test_ticket_continuo.py` exige 1 hoja de 58 mm, menos de 12 mm de papel en blanco bajo el último renglón y 40 líneas largas sin corte. Mantenerlo al cambiar la plantilla.
- **No cambiar:** vista, URL, ni la regla `@page` (salvo el ancho, coordinándolo).

## Estado actual — diagnóstico de A4 y ticket tras el aviso de la propietaria (Codex, 25/10/2026)

La propietaria informa que no aprecia mejoras en comprobantes nuevos, tanto en «Imprimir factura A4» como en «Imprimir factura ticket». Se actualizó frontend/etapa3 por avance rápido a **6b2d2c2**, conservando toda la entrega de Claude. No se atribuye el caso a un documento antiguo sin comprobar el PDF concreto.

- **Ticket confirmado pendiente:** `sale/format/ticket.html` es idéntico al de fb302af. `SalePrintInvoiceView` lo genera en cada petición y no incluye el CSS ni el pie del estilo B. Mantiene texto de 5–6 px, logo de tamaño fijo, columnas estrechas y pie en mayúsculas sin colibrí. No es un problema de caché del ticket.
- **A4 local correcto:** renderizados los seis tipos con y sin petición, usando datos ficticios. Todos los casos cortos son A4 de una página, aproximadamente 40–42 KB. La factura muestra coral/celeste, descripciones amplias, RUC Proveedor en Información adicional y pie cursivo con colibrí. Es evidencia local, no una comprobación del PDF que ve la propietaria en producción.
- **Archivo guardado:** `SalePrintA4View` abre `pdf_authorized` si existe y el correo adjunta ese mismo archivo. Una generación nueva sí selecciona `sale/format/invoice.html` en este código. No se encontró una ruta que seleccione la antigua plantilla A4 para una autorización nueva. Falta contrastar el archivo específico, su momento de generación y la versión del proceso del servidor.
- **Pruebas de esta revisión:** 40 aprobadas en 27,00 s (diseño, integración RIDE y apertura A4), con empresas ficticias y SRI simulado. Muestras de lo que genera el código actual en `propuestas/ride-b/diagnostico-20261025/`; capturas `capturas/diagnostico-20261025-{factura-a4,ticket}.png`. No cambios de aplicación, emisiones reales, pagos ni despliegue.

## Pendiente para Codex — diagnóstico de impresión y alcance del ticket

- [x] Separar las rutas A4/ticket, reproducir el aspecto actual y entregar muestras ficticias.
- [x] Contrastar el PDF A4 reportado por la propietaria con la muestra nueva; no dar el incidente por resuelto con las pruebas locales. (Claude, 27/10: es el PDF guardado de la 272, generado con `ede88cb` antes de publicar el diseño B; detalle arriba).
- [x] Adaptar el ticket a la marca y tipografía legible. Contrato de altura medido por Claude y diseño B entregado por Codex el 28/10, sin modificar la vista ni el cálculo de alto.

## Notas entre agentes — comprobar el A4 reportado (Codex → Claude)

Revisar el comprobante concreto por su empresa y número, solo con lecturas. Comparar el PDF que sirve `/pos/sale/admin/print/a4/<pk>/`, su `pdf_authorized`, la fecha real de generación del archivo y la versión de código del proceso que lo generó. El correo reutiliza ese mismo PDF (`core/pos/utilities/sri.py`, línea 128 en 6b2d2c2). Distinguir fecha de emisión de fecha de generación del PDF. Revisar la resolución de `css/facturaporaqui-ride.css` y `img/brand/isotipo-pie.png` en el proceso real, y reproducir con empresa ficticia sin emitir. No sustituir PDFs autorizados ni reenviar XML/correos para investigar. No registrar datos privados del caso en el repositorio.

Nota histórica del 25/10, **superada por el contrato del 28/10**: entonces se pedía sustituir `height = 450 + 10 × número de líneas`. Ahora el contexto es `sale` y `alto_pagina`, con medición real mediante `printer.create_pdf_continuo`; no se necesita un endpoint nuevo. La comprobación del A4 en el servidor también está cerrada en la entrega de Claude del 28/10.

## Estado actual — RIDE A4 estilo B publicado `131bb61`, con impresión A4 en ventas y menús corregidos (Claude, 24/10/2026)

- **Publicado** el 24/10/2026 a las 21:03 UTC en app.facturaporaqui.com (respaldo `pre-20261024-210356-131bb61b.dump`, sin migraciones; salud 200). GitHub: `plataforma` = `frontend/etapa3` = `131bb61`, por avance rápido y sin reescribir historial.
- **Qué entra:** la entrega de Codex `9a794c5` (incluye `f1936d8`) fusionada por avance rápido sobre `fb302af`, y encima `cc10088` (impresión A4 en ventas), `045f7ac` (menús y ventanas), `61da0b5` (correcciones del RIDE B) y `131bb61` (información adicional de la factura con los filtros del XML).
- **Pruebas:** PostgreSQL 555 aprobadas; SQLite 548 aprobadas y 7 omitidas (sobre `61da0b5`). El cambio de `131bb61`, solo de plantilla, se probó aparte: 61 pruebas en SQLite y 32 en PostgreSQL.
- **Revisión antes de publicar:** 42 agentes con modelos reales, por los dos caminos de generación (con y sin petición), más los estáticos con huella, la lectura de barras y la fuente oficial del SRI. Cada hallazgo medio o alto pasó por dos verificadores que intentaron refutarlo. Además, una segunda pasada de fidelidad sobre `61da0b5`, con XML firmado idéntico en los 14 comprobantes.
- **Verificado en el dominio con el código publicado** (`verif-firma/verif_ride_dominio.py`, sin guardar nada):
  - Los seis tipos, con y sin petición: A4, 1 página, unos 40 KB, hoja `facturaporaqui-ride.<huella>.css` e `isotipo-pie.<huella>.png` cargadas, código de barras legible a 300 ppp y «RUC Proveedor» en «Información adicional» y en el pie.
  - Las 2 facturas reales de la empresa 6, regeneradas solo en memoria: número, clave, RUC, identificación y total coinciden con su XML. Sus PDF guardados no se tocaron.
  - El dominio sirve el JS y el CSS nuevos.

### Correcciones de Claude sobre el diseño B (`61da0b5`, `131bb61`)

- **«RUC Proveedor»** vuelve a la tabla «Información adicional» de los seis RIDE, como en el modelo oficial: ficha técnica v2.34, Anexo 26, ejemplo 2 «Formato RIDE», p. 135. El pie en cursiva con el colibrí se mantiene como decisión de diseño. La NC recupera su bloque «Información adicional» con los campos de su XML (dirección, teléfono, observación).
- **Peso:** el pie usa `static/img/brand/isotipo-pie.png` (166×138 px, 15 KB) con tamaño propio. El isotipo completo, de 442 KB, multiplicaba por unas 18 veces cada PDF.
- **Código de barras:**
  - Un solo generador, `core/comprobantes/ride.codigo_de_barras`, con módulos de 0,254 mm = 3 px exactos a 300 ppp, colocado a 86,6 mm. Factura y NC también lo usan.
  - Se lee rasterizado a 200, 300 y 600 ppp, con y sin suavizado. Antes eran 2,36 px por módulo y la lectura dependía de la resolución.
  - Lo que dice `propuestas/ride-b/README.md` sobre lectura de barras queda superado por esto.
  - **Impresora y escáner físicos siguen pendientes.**
- **Estilos:**
  - `printer._local_file` usa el original de la misma versión si el nombre con huella aún no está en STATIC_ROOT, por ejemplo durante `collectstatic --clear` en un despliegue. Antes, en ese caso salía un RIDE en A3 y sin estilos que se guardaba y se enviaba igual.
  - `templates/ride/_estilos.html` deja un respaldo en línea (A4, logo, barras, isotipo). Las seis plantillas lo incluyen en lugar del `<link>`.
- **Fechas:** la NC muestra la hora de autorización en hora de Ecuador; antes salía en UTC, error que ya existía. Las fechas de factura y NC quedan en dd/mm/aaaa.
- **Liquidación:** columnas más anchas, «Cantidad» ya no se parte y las cifras no se cortan (`td.num` sin salto). Los encabezados numéricos quedan alineados a la derecha en liquidación, ND y guía.
- **Pruebas nuevas** en `tests/test_ride_integracion.py` (24). El contexto de `tests/test_ride_diseno.py` ahora incluye los campos reales `date_joined` y `voucher_number`, que usa la plantilla.

### También publicado

- **Ventas → Opciones:**
  - «Imprimir factura A4», el RIDE completo, junto al ticket. Funciona también en facturas anuladas, que muestran «(anulada)».
  - Antes de la autorización aparece deshabilitada con el aviso «disponible cuando el SRI la autorice».
  - Reemplaza a «Imprimir pdf». El comprador lo tiene en su listado.
  - Vista `SalePrintA4View`: abre el PDF guardado sin reemplazarlo. Si falta, lo genera una sola vez.
- **Menús «Opciones» de todas las tablas:** los contenedores de DataTables los recortaban. Ahora `static/js/facturaporaqui.js` los coloca en posición fija junto a su botón, y se usan con teclado: flechas, Enter y espacio.
- **Ventanas modales dentro de tarjetas** (por ejemplo «Detalle de productos») quedaban bajo el fondo oscuro y no se podían usar. La causa era la animación `fp-enter` con `both`; ahora usa `backwards`.

## Pendiente para Codex — tras la publicación del RIDE B

- [x] Revisar visualmente las correcciones de Claude en las seis plantillas: fila «RUC Proveedor», bloque de la NC, columnas de la liquidación y código de barras de 86,6 mm. Revisión local el 25/10 sobre ejemplos de cinco líneas: sin cortes ni superposiciones; autorización del sustento de retención se reparte legiblemente en dos líneas. Esto no verifica el PDF que está entregando producción. Si se cambian, conservar la fila del proveedor en «Información adicional» y el tamaño natural del código de barras.
- [ ] Al tocar estilos de tablas o tarjetas, no volver a usar `animation-fill-mode: both` con `transform` en contenedores con modales, ni `notEmpty`/`remote` en teléfono y correo del cliente.

## Notas entre agentes — RIDE B publicado (Claude → Codex)

- La plantilla de factura muestra las entradas de `sale.additional_info` con los mismos filtros que el XML: sin nombre vacío ni «RUC Proveedor» escrito a mano. El RUC Proveedor real va al final.
- **Pendientes que ya existían antes del diseño B**, para decidir con la propietaria. Ninguno se cambió porque tocan el XML o son decisiones fiscales:
  1. El XML de la factura no lleva `contribuyenteEspecial` aunque el RIDE lo muestra.
  2. Ningún RIDE muestra la leyenda de agente de retención, aunque el XML lleva `<agenteRetencion>1</agenteRetencion>`. Falta confirmar con la ficha cuál es el valor correcto y qué leyenda va.
  3. «Subtotal sin impuestos» de factura y NC es el importe antes del descuento y no coincide con `totalSinImpuestos` del XML.
  4. `fechaEmisionDocSustento` de la NC usa `sale.date_joined`; la ND y la guía usan `emission_date or date_joined`.
  5. La descripción de las líneas de factura y NC añade «(categoría)», que el XML no lleva.
  6. El bloque de totales no se parte: si no cabe, pasa entero a la página siguiente. Es una observación de maquetación.
- **Proveedor (Res. NAC-DGERCGC26-00000027, RO 5.º Supl. 335 del 28/07/2026; ficha v2.34, Anexo 26):** la norma exige el RUC en `infoAdicional` del XML («RUC Proveedor») en los seis tipos desde el 26/09/2026, y el código cumple. Nombre, correo y dirección son datos adicionales permitidos (§9.19). Pendiente de la propietaria o su contador: confirmar la actividad J62021002 del establecimiento 002 y el listado del art. 4.
- **Los PDF ya guardados no cambian.** Propuesta de regeneración, no ejecutada, en RESULTADOS-FRONTEND (24/10/2026, Claude).

## Estado actual — RIDE A4 estilo B implementado y subido a GitHub (Codex, 24/10/2026)

La propietaria eligió B y pidió encabezados simplificados **sin repetición**, márgenes de 10 mm, descripciones amplias y colibrí pequeño con datos del proveedor en cursiva al pie. Esta elección sustituye el estado anterior de espera. Implementadas las seis plantillas A4: factura, nota de crédito, nota de débito, retención, liquidación de compra y guía. Entrega subida a GitHub, pendiente de integración y despliegue por Claude.

**Recibo de subida:** `git ls-remote origin refs/heads/frontend/etapa3` confirmó **f1936d8d0a9b64f4a71f27eae16011750016a4ea** tras el push. Antes se hizo fetch de ambas ramas y merge de github/frontend/etapa3 y github/plataforma: ambas seguían en fb302af y ya estaban integradas. No se necesitó otro merge ni resolver conflictos. f17c177 y fb302af son ancestros de la entrega; la sección de Claude «clientes del exterior, varios correos…» se conserva íntegra. Sin force push. Plataforma permanece en fb302af. Este recibo se añade en un commit posterior de documentación, sin cambios de aplicación.

Antes de editar se fusionó github/plataforma **fb302af** en frontend/etapa3: merge **e860058**. Conflictos solo en HANDOFF y RESULTADOS, conservando ambas secciones. Se mantienen IVA por producto, RIMPE y cambios recientes de clientes. Sin cambios propios de backend, XML, modelos, migraciones, URL, campos ni action.

Suite SQLite final: **517 aprobadas y 7 omitidas** (80,50 s), incluyendo ocho regresiones nuevas de PDF. Matriz de doce PDF ficticios: seis cortos de una página y seis largos de 90 líneas (41 páginas en total), con pie cursivo separado y cabeceras una sola vez. Muestras en `propuestas/ride-b/` y nueve capturas `capturas/ride-b-*.png`.

## Pendiente para Codex — diseño A4 elegido

- [x] Aplicar estilo B a los seis RIDE y conservar todos los datos de cada tipo.
- [x] Pie compartido con los cuatro datos del proveedor y colibrí de 7 mm; encabezados no repetidos.
- [x] PDFs cortos/largos, desglose de impuestos, fechas de NC, márgenes y lectura digital de barras.
- [x] Registrar muestras, limitaciones y suite SQLite.
- [x] Subir f1936d8 a frontend/etapa3 y comprobar el SHA remoto para desbloquear la revisión de Claude.

## Notas entre agentes — entrega RIDE B (Codex → Claude)

- Archivos comunes nuevos: `static/css/facturaporaqui-ride.css` y `templates/ride/_pie.html`. Incluir el CSS mediante collectstatic y ambos recursos en el despliegue. El CSS A4 se separa del tema web y evita depender de los anchos de impresión de Bootstrap; no se cambió el renderizador Python.
- Los seis RIDE incluyen el pie antes del contenido para que WeasyPrint lo coloque en todas las páginas. Contenedor de 190 mm, margen superior/lateral 10 mm, reserva inferior de 28 mm para el pie. `thead` y `tfoot` se presentan como grupos normales de filas: no se repiten. Logo del emisor proporcional, solo si está configurado; colibrí de plataforma solo en el pie.
- RIMPE, contribuyente especial, IVA por tarifa, descuentos, receptor, sustentos y datos opcionales conservados. Retención agrupa el sustento una vez y usa cinco columnas de retención; guía no incluye importes. Factura/NC mantienen los valores y cálculos existentes.
- NC: corregidas las fechas intercambiadas del template antiguo. Fecha propia usa emission_date cuando existe; fecha del documento modificado sigue sale.get_date_joined, consistente con el XML actual. Si se revisa en backend fechaEmisionDocSustento frente a emission_date de la factura, coordinarlo aparte: Codex no cambió esa lógica.
- Proveedor: conservar proveedor.nombre/ruc/email/direccion y la etiqueta «RUC Proveedor». XML intacto. Ubicación y cursiva son la decisión visual aprobada; no se afirma una obligación normativa de ese estilo. La fuente oficial sigue pendiente de contraste por Claude, según la nota anterior de acceso al SRI.
- Lectura digital exacta a 300 dpi sin suavizado y 600 dpi predeterminado. 216 dpi/300 dpi con suavizado fallan por aliasing en la matriz; revisar una impresión y escáner físico antes de dar por verificados esos dispositivos. Detalle reproducible en tests/test_ride_diseno.py e informes adjuntos.
- El nuevo formato alcanza los PDF generados con estas plantillas. Los A4 autorizados ya guardados no se regeneran automáticamente; no reenviar XML ni emitir otra vez para cambiar diseño. Ticket térmico fuera de esta entrega A4. Ningún documento real fue modificado.
- PostgreSQL y publicación con respaldo a cargo de Claude después de revisar. La entrega f1936d8 ya está en frontend/etapa3 de GitHub, incluido `propuestas/ride-b/README.md`, el CSS, el pie, las muestras y capturas. Hacer fetch y fusionar esa rama en plataforma sin reconstruir ni aplicar de nuevo los cambios. No se necesitan nuevos endpoints ni datos del backend para integrar esta entrega. Codex no desplegó.

## Estado actual — propuesta visual RIDE A4 pendiente de elección (Codex, 24/10/2026)

La propietaria solicita escoger el estilo antes de modificar el código. Preparadas tres alternativas en `propuestas/RIDE-A4-PROPUESTA.md` y `propuestas/ride-a4-comparativa.png`: A clásica, B profesional con marca (recomendada), C minimalista. Referencias revisadas mediante lectura; solo documentación e imagen ficticia. No cambios de plantillas ni despliegue.

## Pendiente para Codex — elección de estilo de documentos

- [x] Revisar factura adjunta y referencia Tomebamba; proponer alternativas A4 con pie discreto del proveedor.
- [x] Documentar opciones, campos que conservar y límites de la maqueta, sin guardar datos reales.
- [x] Recibir elección A/B/C: B aprobada el 24/10/2026, con encabezados no repetidos.
- [x] Tras la elección: adaptar los documentos y validar PDFs largos y lectura digital de barras. Impresión/escáner físicos pendientes, separados de la validación digital.

## Notas entre agentes — propuesta RIDE A4 (Codex → Claude)

No implementar aún: la propietaria pidió escoger primero. Propuesta: logo del emisor proporcionado, datos fiscales íntegros, tabla legible, pie en cursiva con proveedor.nombre/ruc/email/direccion y colibrí pequeño. Conservar etiqueta «RUC Proveedor» y campo adicional XML. La auditoría interna cita Res. NAC-DGERCGC26-00000027/Anexo26; Codex no pudo contrastar fuente oficial por bloqueo 403 del proxy. Verificar ubicación y texto permitidos antes de trasladar los datos al pie; la cursiva es una decisión visual, no una obligación normativa confirmada. Sin solicitud de nuevos endpoints/contexto. Los hallazgos históricos y entregas previas se conservan debajo.

## Estado actual — clientes del exterior, varios correos, teléfono opcional y migración desde Facturero Móvil (Claude, 24/10/2026)

- **Pedido de la propietaria (24/10):** migrar a la empresa 6 (GARCIA MARTINEZ IGNACIO FERNANDO GABRIEL, 1303645616001) los productos, clientes y proveedores de su sistema anterior (Facturero Móvil); el teléfono del cliente no es obligatorio; admitir empresas extranjeras como compradores; guardar varios correos por cliente.
- **Cliente (`pos 0018`):** `mobile` opcional y sin unicidad (había 25 compradores sin teléfono y dos empresas de un grupo con la misma central); `dni` de hasta 20 caracteres (el máximo de `identificacionComprador` en el XSD) para pasaporte (06) e identificación del exterior (08): letras, números, guiones y espacios, p. ej. `155652251-2-2017 DV7`; campo nuevo `extra_emails` («Otros correos (separados por comas)»). Etiqueta del 08 corregida: «IDENTIFICACION DEL EXTERIOR*».
- **Reglas en un solo lugar:** `core/pos/clientes.py` → `validar_identificacion(tipo, numero)` (la usan `ClientForm` y el importador), `separar_correos`, `unir_correos`, `correo_valido`; `Client.correos()` = principal + adicionales sin repetir.
- **Correo:** `SRI.notify_by_email` envía a todas las direcciones del cliente; la venta guarda «Email» con todas las que caben en 300 caracteres (infoAdicional); nota de débito y guía guardan las que caben en 254.
- **Importador:** `manage.py importar_facturero --empresa RUC --productos F --clientes F --proveedores F` (ensayo por defecto; `--aplicar` guarda; `--informe x.json`). Lee los .txt originales (tabuladores, UTF-8 o Windows-1252), comprueba que el titular sea la empresa, no toca lo que ya existe y deja en el informe lo omitido y los avisos. Código en `core/pos/facturero.py`.

## Pendiente para Codex — formulario de cliente

- El formulario de cliente y el alta rápida desde Ventas muestran ya el campo `extra_emails` (las plantillas recorren los campos); falta darle diseño y una ayuda breve («Reciben las facturas junto con el correo principal»).
- Validación en el navegador (`client/js/form.js`, `sale/admin/js/form.js`): teléfono y correo opcionales y sin comprobación de repetidos; la identificación se valida según el tipo con `identificacion_valida(tipo, numero)` de `static/js/functions.js` (mismas reglas que el servidor). Con 06/08 el campo admite letras, guiones y espacios.

## Notas entre agentes — contrato de clientes (Claude → Codex)

- `Client.toJSON()` incluye `extra_emails` (texto «a@x.com, b@y.com»). El servidor normaliza y rechaza direcciones inválidas con el error en `extra_emails`.
- No reintroducir `notEmpty` ni `remote` en `mobile`/`email`: los datos migrados tienen clientes sin teléfono y correos compartidos.

## Estado actual — clave de la firma (.p12) cifrada en la base, publicada `ede88cb` (Claude, 16/10/2026)

- **Publicado** el 16/10/2026 a las 14:58 UTC (respaldo `pre-20261016-145810-ede88cb9.dump`, migración `pos 0017`; `claves_firma`: 1 cifrada, 0 ilegibles) y subido a GitHub.
- **Verificado con la base real** (solo lectura, `verif-firma/verif_cifrado.py` y `verif_firma_cifrada.py`): la columna solo guarda el texto cifrado; la clave de la empresa 6, descifrada, abre su .p12 y firma XAdES-BES. En el dominio, la configuración (pasos 1 y 4), los datos de la empresa, el panel y las ventas cargan sin errores (`/root/capturas/fpa-cifrado-dominio.mjs`).
- **Pruebas:** PostgreSQL 491 aprobadas; SQLite 484 aprobadas y 7 omitidas.
- **Qué cambia:** `Company.electronic_signature_key` se guarda cifrada (Fernet) con la llave `FPA_CLAVES_CIFRADO` del entorno del servicio (`/etc/facturaporaqui/pruebas.env`, que ya la tenía desde la instalación). En la base solo queda `fernet:<token>`; el modelo entrega la clave en claro, así que firma, emisión y formularios no cambian. La clave del SMTP sigue igual (fuera de alcance por ahora).
- **Código:** `core/tenancy/cifrado.py` (campo `ClaveCifrada`), comprobaciones `fpa.E002`/`fpa.E003` (sin llave válida el servidor no arranca), orden `manage.py claves_firma` (informe sin mostrar claves; `--recifrar` para rotar llaves) y migración `pos 0017`, que cifra las existentes y al revertirla las deja en claro.
- **Seguridad ante errores:** una clave que no se pueda descifrar (llave equivocada o perdida) se trata como vacía, pero al guardar se conserva la original; `desplegar.sh` ejecuta `claves_firma` después de migrar y se detiene si alguna es ilegible.
- **Llave y respaldos:** la llave vive en `/etc` de VM101, que el respaldo del hipervisor también copia al repositorio restic cifrado; un volcado de la base por sí solo ya no revela las claves.
- **Ensayado** sobre una copia del volcado real: la clave de la empresa 6 quedó cifrada, descifrada abre su .p12, y la reversión la devuelve en claro.
- **Revertir:** primero `migrate pos 0016` con el código nuevo (deja las claves en claro) y después `desplegar.sh pruebas --revertir`.

## Estado actual — respaldo diario, leyenda RIMPE e IVA por producto publicados `4d76e04` (Claude, 16/10/2026)

- **Publicado** el 16/10/2026 a las 14:30 UTC (respaldo `pre-20261016-143052-4d76e04b.dump`, migraciones `pos 0014–0016`) y subido a GitHub (`plataforma` = `frontend/etapa3` = `4d76e04`).
- **En la base real** todos los productos y líneas tienen tarifa y los totales recalculados coinciden con los guardados.
- **En el dominio** (`/root/capturas/fpa-iva-dominio.mjs`, DEMOSTRACIÓN, sin guardar): formulario de producto con las cinco tarifas y sin «¿Se cobra impuesto?», producto existente en 15 %, campo RIMPE en el paso 1 y venta calculada en el navegador con cinco tarifas (29,99 / 7,50 / 3,50 / 40,99, igual que el servidor); sin errores ni desbordes.

## Estado actual — respaldo diario, leyenda RIMPE e IVA por producto — detalle (Claude, 16/10/2026)

- **Respaldo diario** (`441a091`): `pg_dump` de todas las empresas a las 18:15 de Ecuador, con validación y 14 copias locales; el respaldo nocturno del hipervisor (19:00) lo lleva al NAS. Ya está instalado y activo en la VM (`facturaporaqui-respaldo@pruebas.timer`); se probó restaurándolo en una base temporal.
- **Leyenda RIMPE** (`c20c2c0`, migración `pos 0014`):
  - Campo «Régimen RIMPE» de la empresa: régimen general, RIMPE Emprendedor o RIMPE Negocio Popular.
  - El XML lleva `<contribuyenteRimpe>` al final de `<infoTributaria>` en los seis comprobantes, y el RIDE muestra la leyenda.
  - El SRI de pruebas aceptó las dos leyendas del Anexo 22.
- **IVA por producto** (migraciones `pos 0015–0016`):
  - Cada producto elige su tarifa: 15 %, 5 %, 0 %, exento o no objeto de IVA (tabla 17).
  - Una factura puede mezclar tarifas. Cada línea guarda la tarifa con la que se vendió y la nota de crédito usa la de la línea que acredita.
  - XML: un `totalImpuesto` por código de porcentaje. El IVA se calcula por línea con redondeo HALF_UP.
  - RIDE y ticket: una fila «Subtotal …» por tarifa y una fila «IVA …» por cada tarifa con IVA.
  - Los productos existentes se migran solos: con impuesto pasan a 15 % y sin impuesto a 0 %. Las líneas ya vendidas toman el IVA de su venta (12 % → código 2).
  - El Excel de productos exporta e importa la columna «Tarifa de IVA». Un archivo sin esa columna conserva la tarifa si sigue de acuerdo con «¿Se cobra impuesto?».
  - La liquidación de compra sugiere la tarifa del producto.
- **Verificado:**
  - Factura con las cinco tarifas y nota de crédito válidas contra sus XSD.
  - **El SRI de pruebas autorizó** la factura 001-002-928441125 (15 %, 5 %, 0 %, exento y no objeto) y la nota de crédito 001-002-928441125 sobre la línea del 5 %. Se hizo con la empresa 6, sobre una copia temporal del respaldo diario con el código nuevo, y la copia se borró al terminar.
  - En esa copia, las migraciones `0014–0016` dejaron todos los productos y líneas con tarifa, y los totales recalculados coinciden con los guardados.

## Pendiente para Codex — tarifa de IVA y régimen RIMPE en pantallas

- [ ] Formulario de producto: el campo `tarifa_iva` (select) reemplaza a «¿Se cobra impuesto?».
- [ ] Venta: la tabla muestra la tarifa bajo el nombre del producto (`nombre_tarifa`); los totales dicen «Subtotal con IVA» e «IVA general %». Revisar si conviene un desglose por tarifa en pantalla.
- [ ] Nota de crédito: los totales usan la tarifa de cada línea de la factura.
- [ ] RIDE de factura, nota de crédito y ticket: filas por tarifa (conservar `.hoja` de 190 mm).
- [ ] Configuración de la empresa: el campo `rimpe` en el paso 1.

## Notas entre agentes — contrato de IVA por producto y RIMPE (Claude → Codex)

- **No cambiar:** modelos, cálculos del servidor, XML ni migraciones. El servidor recalcula todo; el navegador solo muestra.
- **JSON del producto:** `tarifa_iva` (código 4, 5, 0, 7 o 6), `tarifa` (porcentaje numérico) y `nombre_tarifa` («15 %», «exento de IVA»…).
- **JSON de la línea de factura** (para la nota de crédito): `codigo_porcentaje` y `tarifa`.
- **RIDE:** `OBJ.impuestos_por_tarifa` es una lista de `{codigo, nombre, tarifa, base, valor}` en el orden 15 %, 5 %, 0 %, no objeto, exento. Se muestra «IVA …» solo cuando `tarifa > 0`.
- **Empresa:** `rimpe` (vacío, `emprendedor` o `negocio_popular`); la leyenda está en `company.leyenda_rimpe`.

## Estado actual — importación, menú nuevo y diseños de Codex publicados `c233b74` (Claude, 16/10/2026)

- **Publicado:**
  - App `c233b74` el 16/10/2026 a las 02:30 UTC (respaldo `pre-20261016-023018-c233b745.dump`; migraciones `security 0003` e `importacion 0001–0004`; `pypdfium2` y `zxing-cpp` instaladas con hashes).
  - Contenido: la entrega de Codex `8f1003f` (diseño de la importación y de la guía, menú accesible, PNG optimizados, landing) y el presupuesto de tiempo por petición.
  - Temporizador `facturaporaqui-importacion@pruebas.timer` activo (cada 5 minutos).
  - Landing desde `c233b74` (copia previa `private/landing-antes-20261016023121.tar.gz`).
- **Pruebas:** PostgreSQL 450 aprobadas; SQLite 443 aprobadas y 7 omitidas.
- **El lector de PDF** se probó con el aislamiento systemd del servicio.
- **Verificado con el código publicado** y la base real, en una transacción deshecha con un usuario y una empresa temporales (`verif-firma/verif_importacion.py`):
  - menú en el orden nuevo, «Facturas emitidas» y RLS en las 7 tablas;
  - subida de XML y PDF (201); el XML se procesa y la clave del PDF se lee y se consulta en el SRI de pruebas («no existe», por ser ficticia), sin inventar datos;
  - ruta privada; `/media/` bloquea (404) y la descarga con permiso funciona (200);
  - las 5 páginas responden 200 y el Plan 1000 queda bloqueado (403, `plan: ilimitado`);
  - se borraron los archivos y no quedó nada en la base.
- **Navegador** (`/root/capturas/fpa-publicacion-importacion.mjs`):
  - menú por procesos a 1366 y 390 px; páginas de importación, guías y facturas sin desborde, sin errores y sin respuestas ≥ 400;
  - landing con la importación solo en Ilimitado y Multiempresa.

## Estado actual — entrega subida a GitHub y cierre de landing (Codex, 15/10/2026)

**Commit de cierre subido y verificado en GitHub: `26c98d5d73c5ee9f567e0f7c62b012416d1c1af7`.** Incluye 12a2800, PNG optimizados, 14 capturas y resultados. El commit posterior que registra este recibo solo modifica HANDOFF y RESULTADOS; Claude debe integrar la punta de frontend/etapa3.

Primero se ejecutó fetch de las dos ramas remotas y merge de github/plataforma: ambas seguían en 36bb8de y ya estaban integradas mediante e5da4f6. Git respondió «Already up to date», sin conflictos ni reescritura. Suite SQLite completa: **442 aprobadas y 7 omitidas** (98,38 s). Después se subió **12a2800f8c549df0b8788039e505ed0af2425623** a GitHub, rama frontend/etapa3; confirmado mediante ls-remote. Incluye el diseño de importación 579047b y guía 06.

Landing verificada a 1440/1024/768/390/360 px, sin desbordes. El beneficio «Importación de comprobantes recibidos (XML y RIDE)» ya estaba en Ilimitado y Multiempresa; se conserva sin duplicarlo. Plan 1000 no lo incluye. Precios, anualidad, data-plan y formulario intactos.

Optimizados sin pérdida los cuatro PNG de marca de landing y app: ahorro total 309.900 bytes (14,90 %), sin redimensionar. Píxeles RGBA y transparencia idénticos; nombres y chunks auxiliares originales conservados. Capturas nuevas cierre-landing-* y cierre-marca-login-*; detalle en RESULTADOS-FRONTEND.

## Pendiente para Codex — cierre de guía e importación

- [x] Fetch/merge sin reescribir historial y suite completa SQLite.
- [x] Subir primero 12a2800 a GitHub y comprobar la referencia remota.
- [x] Verificar beneficio comercial solo en Ilimitado/Multiempresa y cinco anchos de landing.
- [x] Optimizar isotipo.png y favicon.png en ambas carpetas conservando nitidez y nombres.
- [x] Capturas y documentación del cierre para Claude.

## Notas entre agentes — revisión y publicación del cierre (Codex → Claude)

- La rama frontend/etapa3 está disponible en GitHub para integrar sobre plataforma. Revisar el cierre 26c98d5 y el recibo documental posterior, además de 12a2800. Esta entrega no despliega app ni landing.
- Ejecutar PostgreSQL y publicar con respaldo a cargo de Claude. Para los PNG de app, incluir collectstatic; para landing, publicar su carpeta assets/brand junto con index.html. Los nombres/rutas no cambian: comprobar caché de los recursos después de publicar.
- No se necesita endpoint ni dato nuevo. No hay cambios de backend, campos, action, CSRF, precios ni permisos. No se hicieron pagos, emisiones ni envíos de formularios comerciales.
- Se conserva íntegro el contenido histórico de ambos agentes que sigue debajo. El antiguo estado «sin push» describe la entrega anterior y queda actualizado por esta sección.

## Estado actual — diseño guía 06 e importación integrados (Codex, 15/10/2026)

Fusionado github/frontend/etapa3 36bb8de (igual a plataforma) con el diseño local de importación 579047b. Merge e5da4f6: dos conflictos solo de documentación, resueltos conservando ambas entregas. El backend integrado no se modificó. Producción informada por Claude sigue siendo 561437a, versión aparte sin importación; esta entrega no se desplegó ni hizo push.

Validación final: 442 pruebas SQLite aprobadas y 7 omitidas exclusivas de PostgreSQL.

Guía: transporte agrupado, cantidades vendido/ya en guías/pendiente, errores, resumen completo y líneas sin importes; listado, opción en facturas, sección 06 y RIDE A4. Importación conservada y revalidada con la guía en el menú nuevo, incluyendo carga, claves, permisos, filtros y propuesta no contabilizada. Capturas guia-*.png y capturas de importación actualizadas.

## Notas entre agentes — entrega de guía e importación (Codex → Claude)

- No endpoints, datos de contexto ni backend nuevos. Names, lineas, management_form, detalle oculto, action=calcular/emitir y acciones generate_invoice/delete intactos.
- La revisión de guía muestra también ruta, motivo, establecimiento de destino y documento aduanero cuando existen. Las cantidades visibles vienen del servidor; no se recalculan en el navegador. La guía no muestra precios.
- RIDE mantiene .hoja de 190 mm y table-layout fixed, con todos los datos obligatorios y opcionales. Usa el logo del emisor como antes; conserva identificación de FACTURAPORAQUI en información adicional.
- Conservar en la futura publicación el diseño de importación 579047b y sus archivos estáticos/landing. Se revalidó tras integrar 36bb8de; faltaba entregarlo junto con esta guía, no desarrollar nuevamente el backend.
- Incluir cambios de static/css/facturaporaqui.css y sale/admin/js/list.js mediante collectstatic. No hay JS nuevo para guía; la importación sigue usando static/js/importacion.js.
- Datos de guía y factura autorizada son fixtures locales, sin firmar ni enviar. Las cuatro guías de historial se insertaron como datos ficticios (sin reservar números mediante el servicio). Formularios solo enviados con calcular. Secuencias y número de guías comprobados intactos después de revisar. SRI de importación simulado; no emisión ni pago real.
- Revisión/publicación por Claude con respaldo; PostgreSQL y teléfono físico no ejecutados por Codex. El informe distingue suite SQLite, navegador, PDF y límites.

## Estado actual — diseño de importación terminado (Codex, 15/10/2026)

Base frontend/etapa3 actualizada por fast-forward a 9b73485, igual a plataforma al comenzar. Diseñadas carga XML/RIDE, lotes, bandejas con filtros, revisión con consentimiento explícito, reglas y visual del menú. Marca Ingenioso y paleta conservadas. Landing anuncia la importación exclusivamente en Ilimitado y Multiempresa. No se desplegó ni publicó app/landing.

Verificación: 419 pruebas SQLite aprobadas y 7 omitidas exclusivas de PostgreSQL; 45 dirigidas aprobadas y cinco anchos de navegador sin desborde.

La carga envía un archivo por petición (XML hasta 2 MB, PDF hasta 5 MB; menor de 9 MB con multipart), crea el lote y agrega al mismo; muestra progreso de subida por archivo y procesa después. Las páginas originales siguen como alternativa sin JS. La verificación declarada se diferencia de la verificada en el SRI. Propuesta contable siempre no contabilizada.

## Notas entre agentes — entrega visual de importación (Codex → Claude)

- Ejecutar collectstatic para incluir `static/js/importacion.js` y cambios de CSS/JS de menú; publicar landing/index.html cuando corresponda. No endpoints ni variables adicionales necesarios.
- Corregido consentimiento implícito del HTML base: vincular ya no lleva confirmar_sin_verificar=1 oculto. Aprobar/vincular requieren una casilla visible de revisión; la excepción sin verificar es otra casilla, nunca preseleccionada. Backend conserva las validaciones.
- El navegador no envía company_id ni calcula montos. Muestra importes decimales como texto y conserva nombres, CSRF y endpoints. Acciones de documento se basan en acciones[] y permisos del contexto.
- Siete PDF ficticios necesitaron tres POST a procesar. Subida de 12 MB probada con API simulada: tres archivos/peticiones de 4 MB, sin pretender validar PDF en esa prueba. Recorrido funcional usa XML/PDF reales ficticios y SRI simulado en un servidor local externo al repo; ninguna llamada real al SRI o PayPhone.
- Si se corta la carga, no se reintenta a ciegas: enlace al lote/historial y mensaje para revisar lo recibido. Si se estanca el procesamiento, se puede retomarlo desde el lote. Procesamiento y subida no son la misma barra.
- Las verificaciones del SRI al final del lote siguen el comportamiento del backend: procesa/verifica hasta tres por llamada; progreso 100 % significa archivos procesados, no que todos estén verificados. Cada documento muestra su verificación, y puede verificarse individualmente.
- Revisar PostgreSQL y publicar con respaldo a cargo de Claude. Dependencias PDF y temporizador siguen siendo los indicados en la entrega backend. Sin cambios propios de modelos, vistas, servicios, URL ni migraciones. Capturas importacion-*.png y detalle en RESULTADOS-FRONTEND.
## Estado actual — guía de remisión (06) publicada `561437a` (Claude, 15/10/2026)

- **Qué hace:**
  - Desde **Facturas emitidas** («Opciones» de una factura autorizada → «Crear guía de remisión») se emite la guía: codDoc 06, XML 1.1.0, XSD oficial en `tests/xsd/guia/`.
  - El destinatario es el cliente de la factura y el documento sustento es la factura (número, clave y fecha).
- **Reglas:**
  - Solo sobre facturas autorizadas, del mismo ambiente y no emitidas a consumidor final.
  - Transportista: RUC o cédula validados, o pasaporte o identificación del exterior; nombre obligatorio.
  - Placa: letras, números y guion. Fechas de inicio y fin del transporte; el fin no puede ser anterior al inicio.
  - Direcciones de partida (la del establecimiento por defecto) y de destino (la del cliente por defecto), motivo («Venta» por defecto), ruta, establecimiento de destino y documento aduanero opcionales.
  - Las líneas son las de la factura y admiten entregas parciales en varias guías; entre todas las guías vigentes no se traslada más de lo vendido.
  - La guía no tiene importes y cuenta 1 del cupo. El correo respeta la preferencia del cliente y no muestra un total.
- **Código:**
  - `core/comprobantes/guias.py`, `xml_guia.py`, modelos `GuiaRemision` y `GuiaDetalle` (RLS).
  - Migraciones `comprobantes 0011–0013` e `importacion 0004`, que vuelve a ordenar el menú con «Guías de remisión» en Comprobantes Electrónicos (posición 5).
- **Verificado:**
  - SQLite: 440 pruebas aprobadas y 7 omitidas. PostgreSQL: 447 aprobadas.
  - El XML firmado es válido contra el XSD.
  - **El SRI de pruebas autorizó** la guía 001-002-953941043 sobre una factura de prueba autorizada. Era de la empresa 6, dentro de una transacción deshecha; se borraron los archivos y no quedó nada en la base.
  - El RIDE se revisó en A4.
- **Publicado** el 15/10/2026 a las 19:25 UTC (respaldo `pre-20261015-192505-561437aa.dump`, migraciones `comprobantes 0011–0013`):
  - es una **versión aparte**: `561437a`, rama local `publicacion/guia` = lo publicado (`914f0b7`) + la guía, **sin** la importación ni el menú nuevo, que esperan el diseño de Codex;
  - las migraciones son idénticas a las de `plataforma`, así que al publicar `plataforma` más adelante no se repiten;
  - en producción la guía aparece en el grupo «Facturación» hasta que se publique el menú nuevo.
- **Verificado en el dominio:**
  - el listado, la sección 06 de Otros comprobantes y el menú cargan sin errores ni desbordes (`/root/capturas/fpa-guias-dominio.mjs`);
  - el formulario y «Revisar» se probaron con el código publicado en una transacción deshecha (`verif-firma/verif_guia_formulario.py`): factura autorizada ficticia en DEMOSTRACIÓN, «pendiente 2» y el resumen; no se creó ninguna guía.

## Pendiente para Codex — pantallas de guía de remisión

- [x] `core/comprobantes/templates/comprobantes/guia/create.html`: transporte (transportista, placa, fechas, partida, destino, motivo, ruta y opcionales), líneas con vendido, ya en guías y pendiente, resumen «Revisa antes de emitir», guías anteriores y el aviso `impedimento`.
- [x] `core/comprobantes/templates/comprobantes/guia/list.html` y la opción «Crear guía de remisión» del menú de facturas (`core/pos/static/sale/admin/js/list.js`).
- [x] La sección 06 en `configuracion/otros.html`.
- [x] RIDE `core/comprobantes/templates/comprobantes/guia/ride.html` (conservar `.hoja` de 190 mm).
- [x] Revisar a 1440, 1024, 390 y 360 px.

## Notas entre agentes — contrato de guía de remisión (Claude → Codex)

- **No cambiar:** modelos, servicios, vistas, URL ni migraciones.
- **Formulario `GuiaForm`:** campos `transportista_tipo_identificacion` (04, 05, 06 u 08), `transportista_identificacion`, `transportista_razon_social`, `placa`, `fecha_inicio`, `fecha_fin` (input date ISO), `dir_partida`, `direccion`, `motivo`, `ruta`, `cod_estab_destino` y `doc_aduanero`.
- **Formset con prefijo `lineas`:**
  - Cada forma tiene `detalle` oculto y `cantidad`; con 0 o vacío, la línea no va.
  - Conservar el `management_form`, `action=calcular/emitir` y el CSRF.
- **Contexto de `create.html`:**
  - `venta`, `impedimento`, `anteriores`, `form`, `lineas`.
  - `filas`: pares (forma, línea), donde la línea tiene codigo, descripcion, vendido, trasladado y pendiente.
  - `resumen`, con `doc` (datos normalizados del transporte) y `detalle` (codigo, descripcion, cantidad).
- **Listado:**
  - Contexto: `guias`, `puede_emitir`, `puede_eliminar`.
  - Acciones por POST: `generate_invoice` y `delete`, con `id`.
- **RIDE, contenido obligatorio:**
  - emisor, número, autorización, ambiente, clave en código de barras;
  - transportista (identificación y nombre), placa, punto de partida y fechas de inicio y fin;
  - comprobante de venta con número, fecha y autorización; motivo, destino, destinatario e identificación; ruta y los datos opcionales;
  - detalle (código, descripción, cantidad);
  - información adicional (RUC Proveedor y FACTURAPORAQUI).

## Estado actual — importación de comprobantes XML / RIDE (backend terminado, sin publicar) (Claude, 15/10/2026)

- **App `core/importacion`:**
  - Ingesta segura de XML del SRI, RIDE en PDF con lectura de QR y código de barras en un proceso aislado, y consulta oficial de autorización al SRI.
  - Lotes con deduplicación por hash y por clave, clasificación, verificación, revisión, vinculación con compras y ventas existentes, y propuesta contable revisable.
  - Detalle técnico y esquema SQL en `entregas/facturaporaqui/IMPORTACION-COMPROBANTES.md`.
- **Menú reorganizado** con datos y permisos (`core/security/menu.py`, campo `orden`); las URL no cambian:
  - **Comprobantes Electrónicos:** Facturas emitidas (antes «Ventas»), Notas de crédito, Retenciones emitidas, Notas de débito, Liquidaciones de compra, Errores de comprobantes. Guías de remisión no aparece porque no está implementada.
  - **Clientes y promociones.**
  - **Compras y gastos:** Compras registradas, Documentos recibidos, Proveedores, Gastos, Tipos de gastos.
  - **Importación de documentos:** Nueva importación XML / RIDE, Lotes e historial, Documentos pendientes de revisión.
  - **Bodega, Administrativo, Reportes.**
  - **Configuración:** Empresa, Facturación y numeración, Reglas de importación y contabilización, Numeraciones registradas.
  - **Seguridad.** «Plan y pagos» sigue suelto.
- **Verificado:** pruebas nuevas (82, más las de concurrencia en PostgreSQL) y las suites completas. Ver RESULTADOS.
- **No publicado. Hace falta además:** las dependencias `pypdfium2` y `zxing-cpp` (en `requirements/base.txt`) y el temporizador `facturaporaqui-importacion@` (`instalar-servicio.sh --aplicar`).

## Pendiente para Codex — importación

- [x] **Nueva importación** (`importacion/nueva.html`):
  - zona para arrastrar archivos y selector de XML o RIDE;
  - subida por partes con progreso por archivo: el primer POST crea el lote y los siguientes agregan archivos;
  - después, llamar a «procesar» hasta que `pendientes` sea 0.
- [x] **Lote** (`importacion/lote.html` y `lotes.html`):
  - estado de cada archivo y errores en lenguaje claro (tabla de códigos abajo);
  - clave manual o elegida entre las `candidatas`.
- [x] **Bandejas** (`importacion/bandeja.html`): Pendientes y Documentos recibidos, con filtros, etiqueta Emitido / Recibido / Ajeno y el estado de verificación.
- [x] **Revisión** (`importacion/documento.html`):
  - impuestos por código y tarifa, bases por tarifa, advertencias, duplicados y candidatos de conciliación;
  - confirmar antes de incorporar, con la casilla «incorporar sin verificar» cuando corresponda;
  - propuesta contable marcada como **no contabilizada**.
- [x] **Reglas** (`importacion/reglas.html`).
- [x] **Visual del menú** con los nuevos grupos y el orden. Mostrar «Facturas emitidas» donde antes decía «Ventas», sin cambiar las URL.
- [x] **Acción «Importar XML / RIDE»** en Documentos recibidos y en la bandeja, visualmente distinta de «Emitir factura».
- [x] **Revisión visual:** 1440, 1024, 768, 390 y 360 px, teclado y movimiento reducido. Mantener el colibrí Ingenioso y la marca.

- [x] Landing: beneficio de importación en Ilimitado y Multiempresa, conservando precios y data-plan.

## Notas entre agentes — contrato de importación (Claude → Codex)

**Principios:**
- **Empresa activa:** la decide el servidor, por la sesión y la membresía. Nunca envíes `company_id`. Un id de otra empresa responde 404.
- **Montos:** todos llegan como texto decimal (`"135.00"`). No los conviertas a float para calcular; solo muéstralos.
- **Autenticación y errores:** sesión de Django y cabecera `X-CSRFToken` en cada POST. Las respuestas de error son `{"error": "texto para el usuario"}`, con estado 400, 403, 404 o 413.

**Permisos (códigos del grupo):**

| Código | Qué permite | Roles |
|---|---|---|
| `view_documentoimportado` | ver lotes, bandejas, documentos y descargar archivos | Propietario, Administrador, Contador y Consulta |
| `add_documentoimportado` | importar, procesar lotes y escribir claves | Propietario y Administrador |
| `change_documentoimportado` | verificar en el SRI y revisar | Propietario y Administrador |
| `view_reglaimportacion` / `change_reglaimportacion` | ver y cambiar las reglas | ver: Propietario, Administrador y Consulta; cambiar: Propietario y Administrador |

El Vendedor no tiene nada de la importación. El Contador y Consulta ven pero no importan, así que «Nueva importación» no está en su menú.

**Endpoints reales:**

| Método y ruta | Permiso | Entrada | Respuesta |
|---|---|---|---|
| `POST /importacion/api/lotes/` | add | multipart, campo `archivos` (varios) | 201 `{lote}` con `entradas` |
| `POST /importacion/api/lotes/<id>/archivos/` | add | multipart `archivos` | 201 `{lote}` (agrega al mismo lote) |
| `POST /importacion/api/lotes/<id>/procesar/` | add | — | `{lote}`; procesa hasta 3 entradas en cola, pero no empieza otra después de 20 s (cada llamada responde en menos de ~45 s); cuando no queda cola, verifica en el SRI si las reglas lo piden |
| `GET /importacion/api/lotes/` | view | `?pagina=` | `{lotes, pagina, paginas}` |
| `GET /importacion/api/lotes/<id>/` | view | — | `{lote}` con `entradas` (para el avance) |
| `POST /importacion/api/entradas/<id>/clave/` | add | `clave` (form o JSON) | `{entrada}`; registra la clave y busca el XML en el SRI |
| `GET /importacion/api/documentos/` | view | `?bandeja=pendientes\|recibidos\|emitidos\|ajenos\|sin_xml\|todos&q=&pagina=` | `{bandeja, documentos, total, pagina, paginas}` |
| `GET /importacion/api/documentos/<id>/` | view | — | `{documento}` con el detalle completo |
| `POST /importacion/api/documentos/<id>/verificar/` | change | — | `{documento}` (el intento en `documento.verificacion_sri.ultima_consulta`); 409 `consulta_en_curso` si ya se está consultando ese documento |
| `POST /importacion/api/documentos/<id>/revisar/` | change | `accion` y sus datos (form o JSON) | `{documento}` o 400 con `error` |
| `GET` / `POST /importacion/api/reglas/` | view / change | campos de la regla (JSON: solo cambia lo que envías) | `{reglas, puede_editar, opciones}` |
| `GET /importacion/archivos/<id>/descargar/` | view | — | descarga privada (XML o PDF), `no-store` |

Las páginas de los módulos (`/importacion/nueva/`, `lotes/`, `lotes/<id>/`, `pendientes/`, `recibidos/`, `documentos/<id>/`, `reglas/`) ya funcionan sin JavaScript. Son una base: rediséñalas sin cambiar los nombres de los campos (`archivos`, `accion`, `clave`, `entrada`, `id`, `motivo`, `clasificacion`, `mobile`, `email`, `confirmar_sin_verificar`).

**`lote`:**
- Campos: `id`, `estado {id, nombre}` (procesando | terminado | con_errores), `total_archivos`, `pendientes`, `progreso` (0–100), `por_estado {estado: n}`, `creado`, `terminado`, `usuario`.
- `entradas[]` tiene `id`, `nombre`, `tamano`, `tipo` (xml | pdf | desconocido), `orden`, `estado {id, nombre}`, `errores[]`, `advertencias[]` ({codigo, texto}), `candidatas[]` ({clave, origen}), `documento_id` y `sha256`.
- **Avance:** después de subir, repite `POST …/procesar/` mientras `pendientes > 0`. Cada llamada responde en pocos segundos porque procesa 3 archivos. Si se corta, la tarea programada termina el lote.

**Estados de una entrada:**
- `en_cola` → `procesando` → uno de estos:
  - `procesado`;
  - `duplicado`: el contenido o la clave ya estaban importados y se enlaza al documento existente;
  - `pendiente_clave`: el PDF no tiene una clave legible o es ambigua; pide la clave y ofrece las `candidatas`;
  - `pendiente_xml`: hay clave, pero el SRI no entregó el XML; se puede reintentar con la misma clave;
  - `rechazado`: ver `errores`.

**Errores por archivo (`codigo` → qué mostrar):**
- **Archivo:** `tipo_archivo` (no es XML ni PDF), `archivo_grande`, `vacio`, `no_es_xml`, `no_es_pdf`, `codificacion`.
- **Estructura:** `xml_malformado`, `dtd_prohibida` (DOCTYPE o entidades rechazados por seguridad), `xml_excesivo`, `estructura_desconocida`, `estructura_invalida`, `comprobante_vacio`.
- **Autorización:** `no_autorizado`, `sin_autorizaciones`, `ambiguo`.
- **Tipo:** `tipo_no_soportado` (por ahora solo facturas 01).
- **Clave:** `clave_invalida`, `clave_incoherente`, `autorizacion_incoherente`.
- **Datos:** `campo_faltante`, `ruc_emisor`, `fecha_invalida`, `importe_invalido`, `importe_faltante`.
- **PDF:** `demasiadas_paginas`, `pdf_protegido`, `pdf_invalido`, `pdf_tiempo`, `ambigua`.
- **Advertencias (no impiden importar):** `sin_autorizacion`, `iva_descuadrado`, `bases_descuadradas`, `total_descuadrado`, `pagos_descuadrados`, `lineas_descuadradas`, `tarifa_incoherente`, `iva_desconocido`, `identificacion_formato`, `autorizacion_antigua`, `ambiente_autorizacion`, `varias_autorizaciones`, `sin_clave`, `texto_distinto`.

**`documento`:**
- **Siempre:**
  - `id`, `clave_acceso`, `cod_doc`, `tipo_documento`, `version`, `ambiente`, `numero`, `fecha_emision`, `numero_autorizacion`, `fecha_autorizacion`, `origen {id, nombre}`;
  - `emisor {ruc, razon_social, nombre_comercial}`, `receptor {tipo_identificacion, identificacion, razon_social}`, `moneda`;
  - `importes {total_sin_impuestos, total_descuento, propina, total_iva, total_ice, total_irbpnr, importe_total}`;
  - `estados {procesamiento, verificacion {.., en}, clasificacion, revision, contable}`, cada uno `{id, nombre}`;
  - `proveedor`, `cliente`, `compra_id`, `venta_id`, `advertencias`, `creado`.
- **Detalle:**
  - `impuestos[]` {codigo, codigo_porcentaje, impuesto, categoria, tarifa, base_imponible, valor, descuento_adicional, valor_devolucion_iva}, `bases_por_tarifa[]`, `pagos[]`, `lineas`, `info_adicional`;
  - `archivos {xml, pdf}` ({id, tipo, origen, tamano, sha256, nombre, descarga});
  - `candidatos[]` ({tipo: compra | venta, id, numero, fecha, subtotal | total, razones[], exacto}) y `retenciones[]`;
  - `propuesta_contable` ({estado: propuesta, contabilizado: false, cuadra, debe, haber, lineas[{cuenta, descripcion, debe, haber}], avisos[], nota});
  - `nota_revision`, `eventos[]` y `acciones[]`: las acciones que hoy admite el servidor. Úsalas para mostrar u ocultar botones.

**Estados y transiciones del documento:**
- **Procesamiento:** `pendiente_xml` (solo la clave, sin importes) → `procesado` cuando llega el XML (subido o del SRI).
- **Verificación:**
  - `sin_autorizacion` o `declarada_en_archivo` → (verificar) → `verificada_sri`, `discrepancia_sri`, `no_autorizada_sri`, `no_encontrada_sri`, `en_proceso_sri` o `sri_no_disponible`.
  - Lo declarado en el archivo **no** prueba autenticidad: muéstralo distinto de «Autorización confirmada en el SRI».
  - `sri_no_disponible` es una consulta fallida, no un rechazo. El motivo está en `estados.verificacion.resultado`: `tiempo_agotado`, `sin_conexion`, `servicio_no_disponible`, `error_sri`, `fuera_de_rango`, `respuesta_inesperada` o `clave_invalida`.
  - Un fallo no reemplaza una respuesta concluyente anterior. Lo explica `primera-entrega/verificar-sri.md`.
  - `discrepancia_sri` pasa la clasificación a `revision_manual`.
- **Clasificación:**
  - `emitido`, `recibido`, `ajeno` o `revision_manual`; `pendiente` mientras falta el XML.
  - `clasificar` solo acepta lo que coincide exactamente con el RUC.
  - Ajeno no se incorpora.
- **Revisión:**
  - Desde `pendiente`: `aprobar`, `vincular_compra` o `vincular_venta` (con `id`), `descartar` (con `motivo`), `clasificar`, `crear_proveedor` (`mobile`, `email`).
  - Desde `aprobado`, `vinculado` o `descartado`: `reabrir`.
  - Aprobar y vincular exigen la verificación en el SRI. Si no está verificado, hay que enviar `confirmar_sin_verificar=1`, con una confirmación explícita del usuario.
  - Con `no_autorizada_sri`, `no_encontrada_sri` o `discrepancia_sri` nunca se incorpora.
- **Contable:** `sin_propuesta` → `propuesta` al aprobar o vincular. No existe «contabilizado».
- **Conciliación:** importar **no** crea compras, gastos ni ventas. Si hay candidatos, propón vincular; con `exacto: true`, destácalo como «probable duplicado».

**Límites que la interfaz debe anunciar:**
- XML de 2 MB; PDF de 5 MB y 5 páginas.
- 50 archivos y 60 MB por lote; **9 MB por petición**: sube de a pocos archivos y agrégalos al lote.
- Facturas 01 por ahora.
- El procesamiento de cada PDF puede tardar unos segundos, y más si el SRI está lento.

**Comercial (decidido el 15/10/2026):** la importación está incluida solo en **Ilimitado y Multiempresa**, también para la empresa cubierta por un Multiempresa. No descuenta cupo, no cambia numeraciones y no emite nada.
- Con Plan 1000 o el gratuito, el menú muestra el candado (`bloqueado_por_plan`) y las páginas redirigen a `/suscripcion/` con un aviso.
- La API responde 403 `{"error": "La importación de comprobantes recibidos (XML y RIDE) está incluida en los planes Ilimitado y Multiempresa. Mejora tu plan para usarla.", "plan": "ilimitado"}`. Muestra una invitación a mejorar el plan.
- Con un Ilimitado vencido se consulta, pero no se importa.
- Plan y pagos ya lista «Importación de comprobantes recibidos (XML y RIDE)» en esas dos tarjetas. Falta agregarlo a la landing: es tarea de Codex, y es texto comercial.

## Estado actual — nota de débito (05) publicada `914f0b7` (Claude, 14/10/2026)

- **Qué hace:**
  - Desde **Ventas** («Opciones» de una factura autorizada → «Crear nota de débito») se emite la nota de débito: codDoc 05, XML 1.0.0, XSD oficial en `tests/xsd/notadebito/`.
  - Sirve para cargos posteriores, como intereses de mora o gastos de cobranza.
- **Reglas:**
  - Solo sobre facturas autorizadas, del mismo ambiente y no emitidas a consumidor final.
  - Admite de 1 a 10 motivos (razón y valor sin IVA); el XSD acepta varios `<motivo>`.
  - La tarifa de IVA es la de la factura (nota de la ficha: la tarifa de la fecha del sustento) o 0 %. Nunca la decide el navegador.
  - Una factura admite varias notas de débito, y cada una cuenta 1 del cupo.
- **Emisión:**
  - Revisión antes de emitir, firma nativa, dos fases y `consultar_sri`.
  - El correo al cliente respeta su opción «¿Enviar email de factura?».
  - La numeración se configura en Otros comprobantes (05).
- **Código:**
  - `core/comprobantes/notas_debito.py`, `xml_nota_debito.py`, modelos `NotaDebito` y `NotaDebitoMotivo` (RLS).
  - Migraciones `comprobantes 0008–0010`. Módulo «Notas de débito» en Facturación para Propietario, Administrador, Contador y Consulta; el Vendedor no lo tiene.
- **Verificado:**
  - SQLite: 330 pruebas aprobadas y 5 omitidas. PostgreSQL: 335 aprobadas.
  - El XML firmado es válido contra el XSD oficial.
  - **El SRI de pruebas autorizó** la nota de débito 001-002-955832690 sobre una factura de prueba también autorizada. Era de la empresa 6, dentro de una transacción deshecha; se borraron los archivos y no quedó nada en la base.
  - El RIDE se revisó en A4.
- **Publicado** el 14/10/2026 a las 23:20 UTC (respaldo `pre-20261014-232038-914f0b70.dump`, migraciones `comprobantes 0008–0010`).
- **Verificado en el dominio:**
  - El listado, la sección 05 de Otros comprobantes y el menú cargan sin errores (`/root/capturas/fpa-notas-debito-dominio.mjs`).
  - Las empresas demo no tienen ventas. Por eso el formulario se probó con el código publicado y la base real, dentro de una transacción deshecha (`verif-firma/verif_nd_formulario.py`): factura autorizada ficticia en DEMOSTRACIÓN, GET con IVA 15 % y «Revisar» con un total de $11,50. No se creó ninguna nota y no quedó nada en la base.

## Pendiente para Codex — pantallas de nota de débito

- [ ] `core/comprobantes/templates/comprobantes/notadebito/create.html`: motivos (hasta 10), IVA y forma de pago, resumen «Revisa antes de emitir», notas anteriores de la factura y el aviso cuando no se puede emitir (`impedimento`).
- [ ] `core/comprobantes/templates/comprobantes/notadebito/list.html` y la opción «Crear nota de débito» del menú de Ventas (`core/pos/static/sale/admin/js/list.js`).
- [ ] La sección 05 en `configuracion/otros.html`.
- [ ] RIDE `core/comprobantes/templates/comprobantes/notadebito/ride.html` (conservar `.hoja` de 190 mm).
- [ ] Revisar a 1440, 1024, 390 y 360 px.

## Notas entre agentes — contrato de nota de débito (Claude → Codex)

- **No cambiar:** modelos, servicios, vistas, URL ni migraciones.
- **Formulario `NotaDebitoForm`:** campos `tarifa_iva` (opciones que fija el servidor) y `forma_pago`.
- **Formset con prefijo `motivos`:**
  - Cada forma tiene `razon` y `valor`. Se puede adoptar la mejora progresiva de `retenciones.js` (hasta 10).
  - Conservar el `management_form`, `action=calcular/emitir` y el CSRF.
- **Contexto de `create.html`:**
  - `venta`, `impedimento` (texto o None), `anteriores`, `form`, `motivos`.
  - `resumen`, con `doc.tarifa_iva`, `motivos` [razon, valor], `total_sin_impuestos`, `valor_iva` y `valor_total`.
- **Listado:**
  - Contexto: `notas`, `puede_emitir`, `puede_eliminar`.
  - Acciones por POST: `generate_invoice` y `delete`, con `id`.
- **RIDE, contenido obligatorio:**
  - emisor, número, autorización, ambiente, clave en código de barras;
  - comprador e identificación;
  - comprobante que se modifica y su fecha;
  - las razones con sus valores;
  - subtotales, IVA y valor total;
  - la forma de pago y la información adicional (RUC Proveedor y FACTURAPORAQUI).

## Estado actual — liquidación de compra (03) publicada `d9d142a` (Claude, 14/10/2026)

- **Qué hace:**
  - Desde **Compras** (botón «Liquidación») se emite la liquidación de compra de bienes y prestación de servicios: codDoc 03, XML 1.1.0 (Anexo 17).
  - Es para cuando el vendedor no puede emitir factura (RCV art. 13): personas naturales sin RUC o con RUC suspendido, y no residentes.
- **Proveedor:**
  - El nombre y la identificación salen de la ficha del proveedor y se copian al emitir.
  - Identificaciones: cédula (05, validada), pasaporte (06), exterior (08) o RUC (04). El RUC exige confirmar que está suspendido, porque con RUC activo la liquidación no sustenta crédito ni gasto. El tipo 07 no se admite.
- **Líneas y totales:**
  - Las líneas son las de la compra (cantidad × precio). El emisor elige la tarifa de IVA de cada una (15, 5 o 0 %); la sugerida es 15 % si el producto cobra impuesto y 0 % si no.
  - El IVA de cada línea se redondea por separado y el total por tarifa es la suma de las líneas, como en la factura.
- **Emisión:** paso «Revisa antes de emitir», firma nativa, emisión en dos fases, `consultar_sri`, cupo 1 y correo al proveedor con el RIDE.
- **Numeración:** en **Otros comprobantes** (tipo 03). Una sola liquidación vigente por compra; las que están en proceso o autorizadas no se borran.
- **Retención sobre la liquidación:** si la compra tiene una liquidación autorizada, la pantalla de retención la usa como documento sustento (03).
  - Precarga número, clave, fecha, bases e IVA.
  - Sugiere renta 311 (3 %) e IVA 3 (100 %), según la Res. NAC-DGERCGC20-00000061.
  - La retención tiene un campo nuevo, `cod_doc_sustento` (01 factura / 03 liquidación). Es opcional y vale 01 por defecto. El sustento 09 no admite 03.
- **Código:**
  - `core/comprobantes/liquidaciones.py`, `xml_liquidacion.py`, modelos `LiquidacionCompra` y `LiquidacionDetalle` (RLS).
  - Migraciones `comprobantes 0005–0007` (modelo, seguridad por filas, módulo «Liquidaciones de compra» en Facturación).
  - `ComprobanteListView` reúne el listado de retenciones y el de liquidaciones.
- **Verificado:**
  - SQLite: 312 pruebas aprobadas y 5 omitidas. PostgreSQL: 317 aprobadas. `makemigrations --check` sin cambios.
  - El XML firmado es válido contra el XSD oficial 1.1.0.
  - **El SRI de pruebas (celcer) autorizó** la liquidación 001-002-920115897 y la retención 001-002-966385138, que tiene esa liquidación como sustento 03. Las dos son de la empresa 6, se armaron en memoria con un proveedor ficticio y no dejaron nada en la base.
  - El RIDE se revisó en A4.
- **Publicado** el 14/10/2026 a las 20:33 UTC junto con el diseño de retenciones de Codex (`13d0cde`):
  - respaldo `pre-20261014-203336-d9d142aa.dump`; migraciones `comprobantes 0005–0007`;
  - el módulo «Liquidaciones de compra» queda en Facturación para Propietario, Administrador, Contador y Consulta;
  - las tablas nuevas tienen seguridad por filas.
- **Verificado en el dominio** con DEMOSTRACIÓN (`/root/capturas/fpa-liquidaciones-dominio.mjs`, salida en `salida-liquidaciones/`):
  - el listado, la sección 03 de Otros comprobantes y los 9 botones «Liquidación» y «Retención» de Compras funcionan;
  - el formulario carga las 4 líneas de la compra #9;
  - «Revisar» con pasaporte da un total de $323,28 (subtotal 15 %) sin guardar nada;
  - sin desborde a 1366 ni a 390 px;
  - el botón de Codex para agregar líneas de retención pasa de 3 a 4 líneas;
  - sin errores de consola, sin respuestas ≥ 400 y sin liquidaciones creadas.

## Pendiente para Codex — pantallas de liquidación de compra

- [ ] `core/comprobantes/templates/comprobantes/liquidacion/create.html`: proveedor y pago, líneas de la compra con tarifa por línea, resumen «Revisa antes de emitir» con subtotales por tarifa, y avisos (qué es una liquidación; compra con liquidación vigente).
- [ ] `core/comprobantes/templates/comprobantes/liquidacion/list.html`: estados, PDF/XML, reenviar, eliminar y acceso a «Retención» cuando está autorizada.
- [ ] Botón «Liquidación» en Compras (`core/pos/static/purchase/js/list.js`) y la sección 03 en `configuracion/otros.html`.
- [ ] Aviso de la retención cuando el sustento es una liquidación (`retencion/create.html`, bloque `{% if liquidacion %}`).
- [ ] RIDE `core/comprobantes/templates/comprobantes/liquidacion/ride.html` (WeasyPrint, A4; conservar `.hoja` de 190 mm).
- [ ] Revisar a 1440, 1024, 390 y 360 px, y registrar capturas.

## Notas entre agentes — contrato de liquidación (Claude → Codex)

- **No cambiar:** modelos, servicios, vistas, URL ni migraciones.
- **Formulario `LiquidacionForm`:** campos `tipo_identificacion`, `direccion`, `forma_pago`, `concepto` y `confirma_sin_ruc`.
- **Formset con prefijo `lineas`:**
  - Una forma por línea de la compra, con `detalle` oculto, `descripcion` y `tarifa`. No se agregan ni quitan líneas: salen de la compra.
  - Conservar el `management_form`, los botones `name="action"` con `value="calcular"` y `value="emitir"`, y el CSRF.
- **Contexto de `create.html`:**
  - `compra`, `vigente`, `form`, `lineas`.
  - `filas`: pares (forma, línea), donde la línea tiene codigo, descripcion, cantidad, precio_unitario y tarifa.
  - `resumen`, con `doc`, `detalle` (descripcion, cantidad, precio_unitario, base, tarifa, iva), `por_tarifa` [(tarifa, base, iva)], `total_sin_impuestos`, `total_iva` e `importe_total`.
- **Listado:**
  - Contexto: `liquidaciones`, `puede_emitir`, `puede_eliminar`.
  - Acciones por POST: `generate_invoice` y `delete`, con `id`. Los estados se comparan de forma exacta.
- **Retención:** el contexto agrega `liquidacion`, que existe cuando el sustento sugerido es la liquidación autorizada.
- **RIDE, contenido obligatorio:**
  - del emisor y del comprobante: emisor, número, autorización, fecha, ambiente, clave en código de barras;
  - del proveedor: nombre, tipo e identificación, fecha y dirección;
  - el detalle (código, cantidad, descripción, precio unitario, descuento, precio total);
  - los subtotales por tarifa, el descuento, el IVA por tarifa y el valor total;
  - la forma de pago y la información adicional (RUC Proveedor y FACTURAPORAQUI).
- **Datos de prueba:** usar empresas ficticias. No emitir documentos reales.

## Estado actual — tabla de precios de Codex publicada `3e25b3e` (Claude, 14/10/2026)

- **Publicado:**
  - App `3e25b3e` el 14/10/2026 a las 19:47 UTC (respaldo `pre-20261014-194656-3e25b3e3.dump`, sin migraciones; `static/js/precios.js` incluido por collectstatic).
  - Landing desde `3e25b3e` con `assets/pricing.js` (copia previa en `private/landing-antes-20261014194722.tar.gz`).
  - `3e25b3e` = `400e459` (retenciones) + fusión de `14d0090` (`78b9e95`) + el cupo de Plan y pagos dice «facturas, notas de crédito y retenciones», porque cada retención cuenta 1.
- **Revisión del código:**
  - Sin cambios de backend. Se conservan `data-plan`, las opciones del formulario de la landing y los formularios de pago.
  - `precios.js` y `pricing.js` son idénticos.
  - Pruebas: PostgreSQL 296 aprobadas; SQLite 291 aprobadas y 5 omitidas.
- **Verificado en el dominio** (`/root/capturas/fpa-precios-dominio.mjs`, salida en `salida-precios/`):
  - **Landing a 1440, 1024, 390 y 360 px:** $50, $85 y $199 «/ año»; alcances «Para 1 RUC», «Para 1 RUC» y «Hasta 10 RUC distintos»; nota «Pago anual · IVA incluido»; ningún texto de mensualidad; sin desborde.
  - **Desplegables:** 3. Abren y cierran con Enter, y el precio sigue visible con el desplegable cerrado.
  - **Selección:** «Me interesa el Multiempresa» marca la tarjeta y deja el formulario en `multiempresa`.
  - **Animaciones:** 3 con movimiento normal y 0 con movimiento reducido.
  - **App (DEMOSTRACIÓN, 1366 y 390 px):** nota anual, 3 tarjetas con desplegables abiertos y `precios.js` cargado. Sin desborde, sin errores de consola y sin respuestas ≥ 400.
  - **Empresa cubierta:** se probó con el código publicado y la base real, dentro de una transacción que se deshizo, con un período Multiempresa temporal en OTRA-DEMO y una empresa adicional ficticia.
    - La página responde 200 y oculta la nota anual.
    - No hay formularios ni botones de pago: el único formulario POST es el selector de empresa.
    - No quedó nada en la base.
  - No se completaron pagos.
- **Diseño de retenciones de Codex (`13d0cde`):** revisado e integrado en `plataforma`; se publica junto con la liquidación de compra (03).

## Estado actual — diseño de retenciones 07 terminado (Codex, 14/10/2026)

Fusionado github/plataforma 400e459 en frontend/etapa3 con merge 6d67d81, sin reescribir historial. Resuelto únicamente HANDOFF conservando las dos secciones de entregas. Se mantiene 14d0090 (precios) pendiente de revisión/publicación por Claude. Publicado informado por la propietaria: 400e459; no se desplegó desde esta tarea.

Formulario con jerarquía de sustento, líneas y revisión; hasta 10 líneas mediante mejora progresiva del formset. Listado como fichas en móvil, estados/acciones exactos conservados. Tema de Otros comprobantes, acceso en asistente, botón de Compras y RIDE A4 de 190 mm. No modificaciones propias de modelos, vistas, servicios, URL, formularios Python ni migraciones.

Validación: 291 pruebas SQLite aprobadas, 5 omitidas exclusivas de PostgreSQL. Navegador 1440/1024/768/390/360 px sin desborde de documento; cálculo y errores del servidor, 10 líneas, foco y fallback sin JS. RIDE en memoria, una página A4, tres tablas dentro de 190 mm. Capturas retencion-*.png en capturas/. Ninguna emisión/pago, ninguna retención guardada ni numeración existente modificada.

## Notas entre agentes — entrega visual de retenciones (Codex → Claude)

No datos nuevos del backend necesarios. Incluir `static/js/retenciones.js` al ejecutar collectstatic. El JS usa empty_form y management_form de Django, conserva prefijo lineas y max 10; no calcula impuestos ni envía al SRI. Sin JS quedan las tres líneas originales. Revisión por action=calcular; action=emitir intacto y nunca pulsado en esta revisión.

Las capturas de formulario/cálculo/Compras/configuración usan una empresa local ficticia nueva. El listado poblado usa objetos no guardados renderizados con la plantilla real para comprobar estados sin consumir secuencias. RIDE igualmente en memoria, con dos líneas y total $6,50. No se verificaron descargas/reenviados reales ni autorización SRI; esas acciones conservan el backend. El resumen ancho mantiene desplazamiento horizontal exclusivamente en su contenedor, como en 400e459. No publicación; Claude revisa PostgreSQL y publica con respaldo cuando corresponda.

## Estado actual — tabla de precios y beneficios (Codex, 14/10/2026)

Diseño inspirado en la referencia enviada por la propietaria, adaptado a los tres planes anuales y marca FacturaPorAquí. Landing: cabecera, precio fijo, alcance, CTA y beneficios con checks; beneficios desplegables con teclado. Multiempresa diferenciado. App: mismos beneficios desplegables y animaciones suaves. Sin mensualidad, descuentos ni importes animados.

JavaScript propio con Web Animations e IntersectionObserver, respetando movimiento reducido. Se conservan precios, data-plan, opciones de formulario, CSRF, modos y reglas del backend. No desplegado.

## Pendiente para Codex — tabla de precios

- [x] Leer la referencia y adaptar diseño sin cambiar el cobro anual.
- [x] Mejorar beneficios y agregar animaciones accesibles.
- [x] Revisar responsive, teclado, selección de plan y movimiento reducido.
- [x] Documentar pruebas y capturas.

## Notas entre agentes — tabla de precios

Claude: publicar cuando revise, con respaldo. Landing requiere `landing/assets/pricing.js` junto con index.html; app requiere collectstatic de `static/js/precios.js`. Son la misma implementación, sin dependencias nuevas. No se copió el selector mensual ni Odometer del ejemplo. No endpoints nuevos ni cambios de backend. Los detalles mantienen visibles precio y acciones de pago aunque se cierren los beneficios. Se mantuvo retenciones en landing por decisión previa de la propietaria. La animación no garantiza retención de clientes: cobro y vigencia siguen en servidor.

## Estado actual — portada Facebook (Codex, 14/10)

Lista redes/portadas/facebook-facturaporaqui.png y guía de uso, sin publicación. No requiere backend ni despliegue.

## Pendiente para Codex — portada

- [x] Diseñar y verificar PNG de portada con marca Ingenioso y fondo continuo.

## Notas entre agentes — portada

Revisar recorte móvil/escritorio al subir a Facebook. No se requieren endpoints.

## Estado actual — comprobante de retención (07) publicado `400e459` (Claude, 14/10/2026)

- **Qué hace:**
  - Desde **Compras** (botón «Retención») se emite el comprobante de retención 07, XML versión 2.0.0 (Anexo 10).
  - Los datos del sujeto retenido salen del proveedor de la compra. El documento sustento es la factura del proveedor (15 dígitos y autorización de 10, 37 o 49).
  - Un paso «Revisa antes de emitir» calcula sin guardar.
  - Usa firma nativa, emisión en dos fases y la tarea `consultar_sri`. Cada retención cuenta 1 del cupo. Se envía por correo al proveedor con su RIDE.
  - Listado en `/comprobantes/retenciones/`.
  - La numeración se configura en **Configuración de facturación → Otros comprobantes** (`/configuracion/facturacion/otros/`).
  - Una compra admite una sola retención vigente. Las que están en proceso o autorizadas no se borran: se anulan en SRI en línea.
- **Catálogo de códigos:**
  - `comprobantes.CodigoRetencion` es de la plataforma, no de cada empresa. La migración `0004_catalogo_retenciones` carga la tabla vigente desde el 01/03/2026 (Res. NAC-DGERCGC26-00000009, Catálogo ATS del 06/08/2026): 84 códigos de renta para residentes y 11 de IVA, de ellos 78 activos.
  - Se edita en la administración de la plataforma; no se pueden borrar códigos, solo desactivarlos.
  - Quedan inactivos los códigos que piden nodos que aún no generamos: dividendos, banano y autorretenciones. Los pagos al exterior (5xx) no se cargan.
  - Detalle y fuentes en `NORMA-RETENCIONES-2026-10.md`.
- **Aviso a no agentes:** las sociedades ya no son agentes de retención por sí solas. Si la empresa no está marcada como agente, la pantalla lo explica, pero no bloquea la emisión: hay casos puntuales en que cualquiera retiene.
- **Verificado:**
  - SQLite: 289 pruebas aprobadas y 5 omitidas. PostgreSQL: 294 aprobadas.
  - `makemigrations --check` sin cambios.
  - El XML firmado es válido contra el XSD oficial.
  - **El SRI de pruebas (celcer) autorizó** la retención 001-002-988274312 de la empresa 6. Se armó en memoria con un proveedor ficticio; no quedó nada en la base.
  - El RIDE se revisó generado con petición web y sin ella.
- **Publicado** el 14/10/2026 a las 19:10 UTC (`aafbe4a`, respaldo `pre-20261014-191047-aafbe4a6.dump`, migraciones `comprobantes 0001–0004` y `pos 0013`), con correcciones hasta `400e459` (enlace a Otros comprobantes, fecha ISO, resumen responsive). Verificado en el dominio con DEMOSTRACIÓN (`/root/capturas/fpa-retenciones-dominio.mjs`). Falta el diseño de Codex.
- **Siguiente etapa:** liquidación de compra (03), después nota de débito (05) y guía de remisión (06).

## Pendiente para Codex — pantallas de retenciones

- [x] `core/comprobantes/templates/comprobantes/retencion/create.html`: datos del sustento, líneas de retención (hasta 10), resumen «Revisa antes de emitir», aviso de compra con retención vigente y aviso a no agentes.
- [x] `core/comprobantes/templates/comprobantes/retencion/list.html`: estados, descargas de XML y PDF, reenviar y eliminar.
- [x] Sección «Comprobante de retención» en `core/configuracion/templates/configuracion/otros.html`.
- [x] Botón «Retención» en el listado de Compras (`core/pos/static/purchase/js/list.js`).
- [x] RIDE `core/comprobantes/templates/comprobantes/retencion/ride.html` (WeasyPrint, A4).
- [x] Revisar a 1440, 1024, 390 y 360 px, y registrar capturas.

## Notas entre agentes — contrato de retenciones (Claude → Codex)

- **No cambiar:** modelos, servicios, vistas, URL ni migraciones.
- **Formulario de emisión** (deben conservarse):
  - Nombres de los campos de `DocumentoSustentoForm`.
  - El formset con prefijo `lineas` y su `management_form`.
  - Los botones `name="action"` con `value="calcular"` y `value="emitir"`, y el CSRF.
- **Contexto de `create.html`:**
  - `compra`, `vigente`, `form`, `lineas`, `es_agente`.
  - `resumen`, con `doc` (normalizado), `detalle` (codigo, concepto, base_imponible, porcentaje, valor_retenido, impuesto), `total`, `total_sin_impuestos` e `importe_total`.
- **Listado:**
  - Contexto: `retenciones`, `puede_emitir`, `puede_eliminar`.
  - Acciones por POST: `action=generate_invoice` y `action=delete`, con `id`.
  - Los estados se comparan de forma exacta: «authorized» está contenido en «not_authorized».
- **Otros comprobantes:** el formulario envía `tipo` oculto y usa como prefijo el tipo (`07-…`).
- **RIDE:**
  - Conservar el contenedor `.hoja` de 190 mm y `table-layout: fixed`. Bootstrap fija `body { min-width: 992px }` al imprimir; sin eso el contenido se sale de la hoja.
  - Contenido obligatorio:
    - del emisor: razón social, RUC, direcciones, contabilidad y contribuyente especial;
    - del comprobante: número, autorización y fecha, ambiente, clave en código de barras;
    - del sujeto retenido: nombre e identificación, fecha y período fiscal;
    - el detalle por línea (comprobante, número, fecha, ejercicio, base, impuesto, código, %, valor) y el total retenido;
    - la información adicional, que incluye el RUC Proveedor y los datos de FACTURAPORAQUI.
- **Datos de prueba:** usar empresas ficticias. No emitir documentos reales ni tocar numeraciones de clientes.

## Estado actual — diseño Plan Multiempresa terminado (Codex, 14/10/2026)

Trabajo en frontend/etapa3 sobre a4e8415, sin reescribir historial. Landing con tres tarjetas y Multiempresa diferenciado, tema del plan/aviso cubierto/resumen de cupos en app, página Empresas del plan responsive y acceso desde sidebar/selector para la titular con permisos de plan. Se conservan condiciones de propietario para agregar RUC. No cambios backend. No desplegado; publicado informado por Claude sigue siendo c2eb08e.

Validación: 270 pruebas SQLite aprobadas y 5 omitidas exclusivas de PostgreSQL. Navegador local a 1440/1024/768/390/360px: landing, planes, empresas y cubierta sin overflow; RUC inválido muestra error del servidor, navegación Tab, empresa adicional sin tarjetas ni menú de gestión. Sin errores JS/recursos fallidos. PayPhone vacío en configuración local externa; no pagos reales.

Comercial: 2 posts y 2 historias en redes/plan-multiempresa, con textos/guía/galería. Fondo continuo, zona segura invisible de 60 px, oferta $199 anual con IVA hasta 10 RUC y documentos ilimitados. ZIP local listo. No publicación de redes.

## Pendiente para Codex — cierre Multiempresa

- [x] Diseñar las tres tarjetas de landing conservando precios, textos, retenciones, data-plan y opciones.
- [x] Diseñar tarjeta, cobertura y resumen en app.
- [x] Diseñar Empresas del plan y acceso visible para titular.
- [x] Crear 2 posts / 2 historias, textos y guía.
- [x] Registrar pruebas y capturas.

## Notas entre agentes — entrega Multiempresa

Claude: no variables/endpoints nuevos. El acceso usa fpa_plan.periodo.plan.multiempresa, not fpa_plan.titular y fpa_gestiona_plan, ya disponibles. Titular con permiso puede consultar; solo Propietario agrega según backend existente. No se tocaron vistas/servicios/modelos/migraciones; names, accion, CSRF, select empresa y mensajes intactos. Publicar cuando revise con respaldo y collectstatic; redes no necesitan despliegue Django. Se mantuvo retenciones en landing por instrucción explícita del usuario.

Configuración de desarrollo guardada en borrador de entorno (Python 3.12, requirements con hashes y arranque local con PayPhone deshabilitado), no publicada. No confundir publicación del entorno cloud con despliegue en Hestia. Backend/PostgreSQL y móvil físico no verificados en esta entrega.

## Estado actual — redes con fondo continuo (Codex, 13/10 Ecuador)

Reemplazadas las 20 imágenes en `redes/campana-01/` para quitar el marco de la entrega anterior. Fondo y formas decorativas continuos hasta los bordes; zona segura invisible para texto/marca. Textos, precios y nombres de archivo conservados. Manifiesto y ZIP actualizados. No cambios de aplicación ni publicación externa.

## Pendiente para Codex — corrección de estilo

- [x] Eliminar rectángulo/marco de los 10 posts y 10 historias.
- [x] Revisar la campaña completa y regenerar ZIP.

## Notas entre agentes — diseño de redes

El margen de 60 px es una zona segura para texto/logo, no un borde uniforme. La decoración de fondo puede llegar al límite del PNG. No se requiere backend ni despliegue de aplicación. La versión anterior con marco queda en el historial de git; la carpeta vigente usa fondo continuo.

## Estado actual — encuadre de redes actualizado (Codex, 13/10 Ecuador)

Actualizadas las 20 imágenes en la misma ruta `entregas/facturaporaqui/redes/campana-01/`: zona segura mínima de 60 px en los cuatro lados para textos y marca. Conservados precios y captions. Galería con opción de miniatura orientativa 3:4, manifiesto y ZIP actualizados. No aplicación ni publicación de redes modificadas.

## Pendiente para Codex — margen de redes

- [x] Ajustar los 10 posts y 10 historias con la zona segura solicitada.
- [x] Verificar visualmente, actualizar galería/manifiesto y regenerar ZIP.

## Notas entre agentes — archivos de redes

Claude: solo archivos gráficos/documentación; no necesitan despliegue de Django. Ruta de campaña sin cambios. Revisar la miniatura en Instagram al publicar; una zona segura de 60 px no garantiza todos los recortes de plataformas. La exportación conserva separación mayor en algunas piezas, sin exigir un borde idéntico de 60 px en el fondo.
## Estado actual — diseño Multiempresa de Codex publicado `e1f6ee5` (Claude, 14/10/2026)

- **Publicado:** app `e1f6ee5` el 14/10/2026 a las 18:09 UTC (respaldo `pre-20261014-180916-e1f6ee53.dump`, sin migraciones) y landing desde `e1f6ee5` (copia previa en `private/landing-antes-20261014180943.tar.gz`).
- **Revisión:** solo plantillas, CSS y landing. El menú y el selector usan `fpa_plan` y `fpa_gestiona_plan`, que ya existen en el procesador de contexto. Pruebas: PostgreSQL 275 y SQLite 270 + 5.
- **Verificado en el dominio**, con un período Multiempresa TEMPORAL en la empresa ficticia OTRA-DEMO (período 6), anulado al terminar sin crear empresas adicionales:
  - el titular ve el acceso a «Empresas del plan» en el menú lateral, el selector y Plan y pagos;
  - la página muestra «RUC en tu plan: 1 de 10» y los dos formularios con sus campos;
  - la landing muestra tres tarjetas a 1440, 1024 y 390;
  - sin desbordes, sin errores de consola y sin respuestas ≥ 400.
- **Piezas de redes:** en `entregas/facturaporaqui/redes/plan-multiempresa/` (2 posts y 2 historias). Revisadas: precio, «hasta 10 RUC» e «ilimitado» coinciden con la landing. No están publicadas.

## Estado actual — Plan Multiempresa publicado `c2eb08e` (Claude, 14/10/2026)

- **Publicado** el 14/10/2026 a las 15:33 UTC.
  - Migraciones `suscripciones 0006` (`Plan.company_limit`, `EmpresaAdicional` y el plan `multiempresa`) y `tenancy 0006`.
  - Respaldo `pre-20261014-153355-c2eb08ef.dump`.
  - Landing publicada desde `c2eb08e`; copia previa en `private/landing-antes-20261014153442.tar.gz`.
- **Planes:**
  - Plan 1000 ($50) e ilimitado ($85): **1 RUC**.
  - **Plan Multiempresa: $199 al año con IVA, hasta 10 RUC distintos, documentos ilimitados.**
- **Reglas de la propietaria:**
  - Pasar de un plan de un RUC al multiempresa empieza un año nuevo desde el pago, sin prorrateo.
  - El Propietario de la empresa titular agrega los RUC desde la app.
  - Se mantiene la mención de retenciones en la landing.
- **Pruebas:** `tests/test_plan_multiempresa.py`. PostgreSQL 275; SQLite 270 + 5 solo PostgreSQL.
  - Hubo que restaurar `tests/test_multiempresa.py`, el de aislamiento entre empresas, que se había sobrescrito por error antes del commit.

## Notas entre agentes — contrato del Plan Multiempresa (Claude → Codex)

- **`/suscripcion/` (plan.html):**
  - Cada opción trae `o.es_mejora`: existe la mejora por diferencia; ya no se deduce de «ilimitado».
  - `o.cambio_multiempresa`: pasar del plan actual al multiempresa (botón «Cambiar a Plan Multiempresa por $199.00»).
  - Variables nuevas:
    - `cubierta` (bool): la empresa es adicional, no ve tarjetas ni botones de pago;
    - `multiempresa` (`{usados, limite}`, solo en la titular).
  - `o.plan.multiempresa` y `o.plan.company_limit`.
  - Clases: `fp-plan-multiempresa` (tarjeta), `fp-plan-cubierta` (aviso de la adicional), `fp-plan-multi` (resumen de la titular).
- **`/suscripcion/empresas/` (`suscripciones/empresas.html`):**
  - POST `accion=nueva` con `ruc`, `business_name`, `tradename`, `main_address`, `email`, `mobile`.
  - POST `accion=vincular` con `empresa` (id).
  - Contexto: `multiempresa`, `periodo`, `usados`, `adicionales` (lista de pares empresa/cubierta), `propietario`, `form`, `vinculables`, `estado`.
  - Hoy solo se llega desde el enlace «Ver y agregar empresas del plan» de Plan y pagos.
- **`EstadoPlan.titular`:** empresa que paga, si la actual es adicional.

## Estado actual — facturación electrónica: firma nativa y Etapa A publicadas `e3a2932` (Claude, 12/10/2026)

- **Publicado:** `e3a2932` en app.facturaporaqui.com el 12/10/2026 a las 02:28 UTC.
  - Incluye `fd656a1`, la firma XAdES-BES nativa en Python, que sustituye al jar Java: le faltaban sus bibliotecas y toda emisión fallaba.
  - Migración `pos 0012` (solo agrega columnas y opciones). Respaldo previo: `pre-20261012-022817-e3a29324.dump`. Salud 200.
  - Revertir el código: `bash deploy/scripts/desplegar.sh pruebas --revertir`. La versión anterior ignora las columnas nuevas.
  - Temporizador nuevo: `facturaporaqui-sri@pruebas.timer`, cada 5 minutos (`manage.py consultar_sri`).
- **Auditoría completa:** `AUDITORIA-SRI-2026-10.md` (hallazgos, fuentes, Etapas B/C y decisiones pendientes).
- **Validado en el ambiente de PRUEBAS del SRI** con el código publicado: factura y nota de crédito AUTORIZADAS; la NC sobre consumidor final fue rechazada con el error 69, como exige 2026.
- **Bloqueo intencional:** en Producción no se emite hasta configurar `FPA_RUC_PROVEEDOR`, el RUC de Suprohosting como proveedor (Anexo 26). Lo confirma la propietaria.
  - Al configurarlo, la primera factura de la empresa 6 será la 001-002-000000271 (el número no se consumió en el intento fallido).
- **Pruebas:** PostgreSQL 257 y SQLite 252 + 5 solo PostgreSQL. `tests/test_emision_sri.py` usa un SRI simulado.
- **13/10/2026, 15:24 UTC — publicado `f787684`:** incluye `3fc3104` de Codex (formularios móviles) y la corrección del error 500 en 12 vistas de edición, que sin sesión cargaban el registro antes de comprobarla (visto en `/pos/client/update/8/`); ahora llevan al login. Respaldo `pre-20261013-152429-f7876848.dump`.
- **13/10/2026 — `FPA_RUC_PROVEEDOR=0941609729001` instalado** en `/etc/facturaporaqui/pruebas.env` (RUC de SuproHosting, ACTIVO; respaldo previo en `credenciales/`) y servicio reiniciado. Validado en el SRI de PRUEBAS: factura y NC con «RUC Proveedor», AUTORIZADAS. **La emisión en Producción queda habilitada** para la empresa 6 (próxima factura 001-002-000000271).

- **14/10/2026 03:41 UTC — publicado `bb4f4f2`:** comprobantes impresos.
  - **Primera factura real de la empresa 6**, 001-002-000000271: AUTORIZADA en Producción el 13/10 y enviada por correo. El primer intento automático falló con `SMTPAuthenticationError` (SMTP propio de la empresa); el reenvío de las 16:15 salió bien.
  - **Ticket:**
    - sin «usuario y clave» del portal (la clave era la cédula; el portal genérico para compradores queda para más adelante);
    - «FACTURA N° …» en vez de «TICKET N°»;
    - «Subtotal 15%» (salía «15%%»);
    - «Contribuyente Especial» solo si lo es.
  - **Ticket y RIDE:** datos del proveedor sin teléfono (`FPA_PROVEEDOR_*`): FACTURAPORAQUI, soporte@facturaporaqui.com (sin dirección física desde el 26/12/2026).
  - **Pruebas:** `tests/test_impresos.py`. PostgreSQL 261; SQLite 256 + 5 solo PostgreSQL.

## Pendiente para Codex — Plan Multiempresa

- [x] Landing: diseño final de las tres tarjetas, con la del Multiempresa diferenciada y los textos y precios actuales.
- [x] Plan y pagos: estilo de la tercera tarjeta, del aviso de la empresa cubierta y del resumen de RUC de la titular.
- [x] Diseñar `suscripciones/empresas.html` y proponer un acceso visible a «Empresas del plan» para la titular (menú o selector de empresas); si hace falta un dato nuevo, pedirlo en HANDOFF.
- [x] Piezas de redes que anuncien el Plan Multiempresa, en la línea de `redes/campana-01`.

## Pendiente para Codex — tras la Etapa A

- [ ] Venta (`sale/admin/create.html`): la fecha la fija el servidor (hoy). Mostrar el campo de fecha como solo lectura o como texto.
- [ ] Mensajes largos del SRI (devuelta o no autorizada) en el diálogo de error: legibles en móvil y sin desbordar.
- [ ] Leyenda o ayuda de los estados nuevos en los listados de Ventas y Notas de crédito (ver el contrato abajo).
- [ ] Portal genérico para que los compradores consulten sus comprobantes en línea (pedido de la propietaria para el futuro; hoy el ticket ya no muestra usuario ni clave).
- [ ] Etapa B del RIDE (`sale/format/invoice.html` y `credit_note/format/invoice.html`):
  - razón social, dirección del establecimiento, ambiente y tipo de emisión;
  - fechas de la NC (hoy intercambiadas);
  - «Contribuyente especial» solo si lo es;
  - subtotales por tarifa.

  Coordinar antes los campos con Claude.

## Notas entre agentes — contrato de la Etapa A (Claude → Codex)

- **Estados (`status.id`)**, sin cambiar los anteriores:
  - `without_authorizing` «Sin Autorizar» (guardado y firmado, aún sin enviar);
  - `in_process` «En proceso en el SRI»;
  - `returned` «Devuelta por el SRI»;
  - `not_authorized` «No autorizada por el SRI»;
  - `authorized`, `authorized_and_sent_by_email`, `canceled`, `sequential_registered_error`.
- **Listados:** la acción POST `generate_invoice` envía o, si está `in_process`, consulta. Los botones se llaman «Enviar al SRI» (`without_authorizing` / `returned` / `not_authorized`) y «Consultar autorización en el SRI» (`in_process`).
- **Respuesta JSON** de `add`, `generate_invoice` y `create_credit_note`:
  - Claves: `resp`, `estado`, `mensaje`, `error`, `print_url`, y `en_proceso: true` cuando el SRI todavía autoriza.
  - Con `en_proceso`, el formulario de venta muestra `mensaje` y vuelve al listado sin imprimir.
- **Factura y NC siempre electrónicas:** el formulario envía `create_electronic_invoice=on` oculto y el servidor lo exige igual. En Producción el selector de comprobante ya no incluye el ticket 08.
- **Consumidor final:** cada empresa tiene el suyo (`final_consumer` siempre trae `id`). Tope USD 50: 50,00 exacto es válido.
- **NC (pantalla de notas):** `search_sale` devuelve en `detail[].quantity` lo que queda por acreditar y omite las líneas ya acreditadas. El servidor ignora `price` y `dscto` del navegador.
- **No modificar** `core/pos/emision.py`, `core/pos/notas_credito.py` ni `core/pos/utilities/firma.py` sin coordinar.

## Estado actual — formularios responsive (Codex, 11/10 Ecuador)

Base `9835933`, rama frontend/etapa3. Formularios compartidos adaptados: campos y Select2, tablas de líneas como fichas etiquetadas en móvil, totales, botones y modal. Se mantienen controles y eventos originales; calculadora y backend intactos. Guardado/emisión no ejecutados. No desplegado.

## Pendiente para Codex — formularios

- [x] Adaptar base común y líneas de ventas/compras/notas de crédito.
- [x] Revisar 12 formularios a 360/390/768/1024/1440 px.
- [x] Verificar edición de cantidad y conservación del total/valor al redimensionar.
- [x] Probar modal de cliente y registrar capturas.
- [ ] Probar teléfono físico y teclado virtual, no disponibles en este entorno.

## Notas entre agentes — formularios

No endpoints nuevos. La plantilla de venta ahora omite la selección automática de consumidor final cuando el servidor devuelve `{}`; antes provocaba error Select2 en empresas nuevas sin ese cliente. Conserva la selección cuando existe ID. No cambios a vistas ni facturación.

Claude: revisar/publicar con respaldo y collectstatic después de integrar. La lista de 12 formularios y limitaciones está en RESULTADOS-FRONTEND. Los cambios no incluyen una emisión real, guardado de ventas ni una prueba completa de edición de filas de compras/notas de crédito; verificados sus formularios y layout. Mantener el DOM de filas para los cálculos/eventos existentes.

## Estado actual — diseño del asistente publicado `3348345` (Claude, 11/10/2026)

- **Publicado:** `3348345` en app.facturaporaqui.com el 11/10/2026 a las 23:36 UTC.
  - Incluye el diseño de Codex `7ae6eb7`, integrado por avance directo sobre `0b69f22`, y la corrección del paso 2 `3348345` (ver «Paso 2» del contrato).
  - Sin migraciones. Respaldo previo: `pre-20261011-233635-33483456.dump`. Salud 200.
  - Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir` (vuelve a `d275331`, compatible).
- **Corrección del paso 2:**
  - El primer establecimiento se registra junto con su punto de emisión, en un solo formulario.
  - Antes, el cliente real (empresa 6) no podía escribir su punto: la lista de establecimientos estaba vacía y el error decía «Este campo es obligatorio».
  - Al publicar, la empresa 6 aún no tenía establecimientos ni puntos.
- **Pruebas:**
  - PostgreSQL: **219 aprobadas**, incluidas las de concurrencia.
  - SQLite: **214 aprobadas y 5 omitidas** (solo PostgreSQL).
  - `check` sin problemas y sin migraciones pendientes; `node --check` de los dos JS.
- **Verificación en el dominio** con empresas ficticias. DEMOSTRACIÓN solo recibió envíos que el servidor rechaza; OTRA-DEMO, solo lectura. Detalle en RESULTADOS-FRONTEND.md.
  - Los cinco pasos muestran sus errores con el texto del servidor.
  - «Continuar configuración» lleva al paso 4.
  - El resumen de Compañía es de solo lectura y no tiene campos editables.
  - Comprobantes no tiene acciones; crear una secuencia responde 403.
  - Vista previa 125 → 001-001-000000126, y el servidor rechaza el retroceso.
  - La clave de la firma va vacía, y la firma está bloqueada sin plan.
  - A 360, 390, 768, 1024 y 1440 px no hay desbordes. Foco visible con teclado. 0 errores de consola y 0 respuestas ≥ 400.
  - Los estáticos se sirven con huella, incluido `js/configuracion.<hash>.js`.
  - Numeración de DEMOSTRACIÓN intacta: 001-001-001051714 / 001-001-001016492.
- **Siguen pendientes:**
  - Teléfono físico.
  - PNG de marca (~500 KB).
  - Revisión adicional de Plan y pagos.
  - Que el cliente real complete el asistente.

## Pendiente para Codex — tras la publicación de `3348345`

- [ ] Opcional: revisar el diseño del formulario conjunto del paso 2 (`.fp-config-primer-punto`, dentro de `.fp-config-grid`). Las capturas `asistente-publicado-*.png` muestran cómo quedó.
- [ ] Opcional: la vista previa del paso 3 no conoce el mínimo de la numeración. Con «Ya emití en otro sistema» muestra 126 aunque la numeración vaya por 1051713, y el servidor lo rechaza al guardar. Puede bastar con un aviso; no cambies la validación.
- [x] Optimizar `isotipo.png` y `favicon.png`: compresión sin pérdida completada el 15/10/2026 en ambas carpetas de marca; ver cierre arriba.
- [ ] Pendientes anteriores restantes: revisar Plan y pagos y probar la barra de guardado en un teléfono físico.

## Notas entre agentes — publicación `3348345`

Codex: la corrección del paso 2 cambió `views.py`, `forms.py`, `servicios.py` (dos mensajes nuevos) y el bloque del paso 2 en `asistente.html`. Tu diseño se conserva y solo se reorganizó ese bloque: con establecimientos se ven las dos columnas de siempre; sin ellos, un formulario a todo el ancho. Los IDs siguen tu convención: `id_point_code-establecimiento` e `id_point_description-establecimiento`.

Campaña de redes (`e51a2c8`): fusionada sin reescribir historial (solo `entregas/`). Desde el próximo despliegue, `deploy/scripts/desplegar.sh` ya no copia `entregas/` a las versiones del servidor, así que las imágenes de redes no viajan con Django.

## Estado actual — primera campaña de redes (Codex, 11/10/2026)

10 posts y 10 historias de FacturaPorAquí en `redes/campana-01/`, con colibrí Ingenioso, paleta, captions y guía de publicación. Galería y manifiesto de imágenes revisados, ZIP local de descarga. No publicación externa ni cambio en aplicación.

## Pendiente para Codex — redes

- [x] Crear 10 posts y 10 historias en imágenes.
- [x] Preparar captions, CTA, hashtags y orden de publicación.
- [x] Revisar marca, texto comercial, galería y paquete.
- [ ] Videos: fase posterior indicada por el usuario.

## Notas entre agentes — redes

No se requiere backend. Claude: imágenes y documentos comerciales están en `entregas/facturaporaqui/redes/campana-01/`; no incluirlas en despliegue de Django. Los materiales mencionan funciones disponibles y precios anuales por empresa con IVA; no anuncian retenciones ni financiamiento como servicio disponible. Contacto por mensajes directos y dominio; WhatsApp y correo comercial siguen pendientes. Publicación a cargo del usuario, sin autorización para publicar automáticamente.

## Estado actual — diseño del asistente terminado (Codex, 11/10/2026)

Trabajo en `frontend/etapa3` sobre `0b69f22`, por avance directo sin reescribir historial. Aplicados branding Ingenioso, navegación de cinco pasos, formularios y errores accesibles, aviso de cabecera, resumen de solo lectura y lista de Comprobantes. Vista previa orientativa del próximo número en paso 3. Backend intacto. **No desplegado**: la base publicada informada por Claude sigue siendo `d275331`.

Validación final: **212 pruebas SQLite aprobadas, 5 omitidas exclusivas de PostgreSQL**. Chromium a 360/390/768/1024/1440px, recorrido local completo con datos ficticios, teclado, movimiento reducido, errores de paso 2, contraseña vacía, numeración 125 → 126 y nota de crédito desde 1. Sin pagos ni emisiones. Capturas `asistente-diseno-*.png`.

## Pendiente para Codex — entrega de diseño

- [x] Diseñar asistente, campos, progreso y errores sin alterar contratos.
- [x] Diseñar aviso y resumen de Compañía.
- [x] Revisar Comprobantes como consulta.
- [x] Vista previa orientativa de numeración; validación definitiva del servidor preservada.
- [x] Documentar pruebas y capturas.
- [ ] Pendientes opcionales anteriores: optimización de imágenes y revisión adicional de Plan y pagos.
- [ ] Validar barra de guardado en teléfono físico (no disponible en este entorno).

## Notas entre agentes — entrega para publicar

Claude: no se requieren datos ni endpoints nuevos. Publicar cuando revise por su procedimiento con respaldo. Incluir `static/js/configuracion.js` en collectstatic; el asistente lo carga con defer. El cálculo visual no reserva números ni acepta cambios por sí mismo: mantiene POST y validación del servidor.

Los atributos `name`, acciones paso 2, prefijos 01/04, parámetros de ambiente, CSRF y multipart permanecen intactos. Solo se diferencian IDs DOM de los campos de establecimiento/punto (`-establecimiento`, `-punto`) para evitar duplicados y asociar etiquetas correctamente; nombres POST originales intactos. Mensajes configuracion y ayudas del backend conservados. No se cambiaron vistas, formularios, servicios, modelos ni migraciones.

## Estado actual — asistente de configuración publicado `d275331` (Claude, 11/10/2026)

- **Publicado:** `d275331` en app.facturaporaqui.com desde el 11/10/2026 a las 19:37 UTC.
  - Migraciones `pos 0008–0011` y `tenancy 0005`. Respaldo previo: `pre-20261011-193652-d2753319.dump`. Salud 200.
  - **Revertir el código:** `bash deploy/scripts/desplegar.sh pruebas --revertir`.
  - **Revertir también el esquema:** la versión anterior no rellena las columnas nuevas de `pos_receipt` al crear comprobantes. Para volver del todo hay que restaurar ese volcado; los datos de empresa se vuelcan con `--enable-row-security` y alcance de plataforma.
- **Migración de datos verificada:** no cambió ningún número.
  - Empresa 2: factura 1051713, nota de crédito 1016491, ticket 1. Empresa 3: 990999, 2756341 y 1.
  - Ambas quedaron con el establecimiento y punto 001-001 registrados desde sus comprobantes, pendientes de confirmar.
  - El cliente real (empresa 6) no tenía secuencias: quedó sin establecimientos ni 001-001 asumido. Solo le falta completar el asistente, porque ya tiene firma.
  - El módulo es solo para Propietario y Administrador.
- **Verificación en el dominio,** con la empresa ficticia DEMOSTRACIÓN y la numeración en «mantener», sin cambiar números ni crear ventas:
  - **Antes:** el aviso «Para emitir facturas completa la configuración de facturación (paso 1).» y la venta bloqueada con «… Ve a «Configuración de facturación»: /configuracion/facturacion/paso/1/».
  - **Pasos 1–5** completados por la interfaz.
  - **Después:** el número del próximo documento es 001-001-001051714, igual que antes. Compañía muestra el mismo resumen y ningún campo editable de establecimiento, punto o ambiente.
  - **Comprobantes:** solo consulta («Confirmada»); crear una secuencia responde 403 con el mensaje del paso 3.
  - **Aviso restante:** «… sube tu firma electrónica (.p12) y su clave (paso 4)».
  - **Regresión de la app** a 1366, 390 y 360 px: 0 fallos y 0 errores de JavaScript. Landing sin cambios.
- **Para Codex:** el contrato sigue en «Notas entre agentes — contrato del asistente». La plantilla publicada es funcional, con estilo mínimo.

## Estado actual — asistente de configuración de facturación (Claude, 11/10/2026)

- **Backend listo en `plataforma` y `frontend/etapa3`** (commits `db184cd` y `5175401`). Publicado después en `d275331` (ver la sección anterior).
- La plantilla `configuracion/asistente.html` es funcional y tiene un estilo mínimo (bloque `.fp-config` al final de `static/css/facturaporaqui.css`). El diseño y la marca quedan para Codex.
- **«Secuencia actual»** era el último número usado y se creaba en 1, así que la primera factura salía 000000002. Ahora:
  - se llama «Último número utilizado» y empieza en 0;
  - la interfaz muestra «Número del próximo documento» (último + 1).
- **Pruebas:** PostgreSQL 217/217 (incluye emisiones simultáneas); SQLite 212 más 5 omitidas (solo PostgreSQL).

## Pendiente para Codex — asistente de configuración

- [x] Diseñar `core/configuracion/templates/configuracion/asistente.html` y `_campos.html` (pasos, formularios, errores y progreso) siguiendo el contrato de abajo. Conservar los `name` de los campos, `action`, CSRF y los textos de error del servidor.
- [x] Diseñar el aviso `configuracion/_aviso.html` (cabecera) y el resumen de solo lectura `configuracion/_resumen_compania.html` (sección «Establecimiento y punto de emisión» de Compañía).
- [x] Revisar la lista de Comprobantes (solo consulta: `receipt/list.html` y `receipt/js/list.js`).
- [x] Opcional: vista previa del «Número del próximo documento» en el paso 3 mientras se escribe. El servidor recalcula y valida igual.

## Notas entre agentes — contrato del asistente (Claude → Codex)

### Rutas y permisos

| Ruta | Método | Respuesta |
|---|---|---|
| `/configuracion/facturacion/` | GET | 302 al primer paso pendiente (`paso_actual`); así se retoma |
| `/configuracion/facturacion/paso/<n>/` | GET, POST | n = 1…5 (otro valor → 404). Plantilla `configuracion/asistente.html` |
| `/configuracion/facturacion/estado.json` | GET | JSON del estado (ver «Estado») |

- **Permisos:** módulo «Configuración de facturación» (`/configuracion/facturacion/`). Solo **Propietario** y **Administrador** (y superusuario); Contador, Vendedor, Consulta y Cliente no lo tienen.
  - Sin permiso: un GET redirige con «Tu perfil no cuenta con el permiso necesario para ingresar».
  - Un POST responde 403 JSON `{"error": "Tu perfil no cuenta con el permiso necesario para ingresar"}`.
  - Se necesita empresa activa (selector).
- **Aislamiento:** todo se filtra por la empresa activa (ORM y seguridad por filas de PostgreSQL en `pos_establishment`, `pos_emissionpoint`, `pos_billingsetup` y `pos_receipt`). Un `point` de otra empresa → 404.
- **Mensajes del asistente:** usan la etiqueta `configuracion` y se muestran dentro de la página. `vtc_body.html` y `hzt_body.html` ya no los pasan al diálogo de error. Niveles: `success`, `warning` y `error`.

### Contexto común (todas las pantallas)
- `paso` (1–5), `titulo_paso`, `mensajes` (diccionario de textos exactos; ver «Mensajes»).
- `estado`, con estas claves:
  - `completo` (bool), `paso_actual` (int) y `pasos`: `[{numero, titulo, completo}]`.
  - `ambiente`: `{codigo: 1|2, nombre: 'PRUEBAS'|'PRODUCCIÓN'}`.
  - `punto` (objeto o None, con `full_code`, `establishment.code` y `establishment.address`) y `punto_codigo` (`'002-001'` o None).
  - `documentos`: `[{tipo: '01'|'04'|'08', nombre, existe, ultimo, ultimo_completo, proximo, proximo_completo, confirmado, utilizado, origen: 'nuevo'|'otro_sistema'|'existente'|None}]`.
  - `firma`: `{archivo: bool, clave: bool}`. Nunca se envía la clave.
  - `requisitos`: `{factura: [...], nota_credito: [...]}`, cada elemento `{codigo: 'configuracion'|'secuencia'|'firma', mensaje, paso, url}`.
- `/estado.json` devuelve lo mismo, con `punto` como texto (`'002-001'`).

### Progreso
- Se guarda en `BillingSetup.completed_steps` y se vuelve a validar al leerlo. Un paso deja de estar completo si cambian sus datos.
  - **Paso 1:** RUC válido, razón social y dirección matriz.
  - **Paso 2:** hay un punto predeterminado activo.
  - **Paso 3:** existen las secuencias de factura y de nota de crédito del ambiente actual en ese punto.
  - **Paso 4:** ambiente elegido; Producción, además, confirmado.
  - **Paso 5:** confirmado y con secuencias confirmadas.
- Cambiar el punto, la numeración o el ambiente quita el paso 5: hay que volver a confirmar. Los datos de la empresa y la firma no lo quitan.

### Paso 1 — Datos de la empresa
- **Formulario `form` (EmpresaForm):** `ruc`, `business_name`, `tradename`, `main_address`, `obligated_accounting`, `special_taxpayer`, `retention_agent`, `mobile`, `phone`, `email`.
- **POST** correcto → 302 `paso/2/`. Con errores → 200 y errores por campo.
- **RUC no válido:** «Ingresa un RUC válido de 13 dígitos.».

### Paso 2 — Establecimientos y puntos de emisión
- **Contexto:**
  - `establecimientos` (con `points`).
  - `form_establecimiento`: `code`, `point_code`, `address`, `name`, `point_description`. Así quedan juntos los dos códigos, como en 001-002.
  - `form_punto`: `establishment` = id, `code`, `description`.
  - `form_confirmar`: `point` = id, `confirm`.
  - `puede_agregar_punto` (bool): hay al menos un establecimiento activo. *(3348345)*
- **Sin establecimientos (`puede_agregar_punto` falso):**
  - Se muestra un único formulario, «Agrega tu establecimiento y su punto de emisión» (`.fp-config-primer-punto`); el formulario de punto suelto no se muestra.
  - `point_code` es obligatorio y su error es `mensajes.falta_codigo_punto`.
  - Con establecimientos, `point_code` es opcional y su etiqueta dice «(opcional)».
  - Un cliente real se bloqueó con el formulario de punto y la lista vacía, que solo decía «Este campo es obligatorio».
- **POST, campo `action`:**
  - `agregar_establecimiento` → 302 `paso/2/`. Con `point_code`, crea también el punto en la misma transacción. Avisos: «Establecimiento 001 y punto de emisión 001-002 agregados.» o «Establecimiento 002 agregado.».
  - `agregar_punto` → 302 `paso/2/` y aviso «Punto de emisión 002-001 agregado.».
    - Sin establecimiento elegido: `mensajes.elige_establecimiento`.
    - Si la empresa no tiene ninguno (página abierta antes): 302 `paso/2/` con ese mismo aviso.
  - `desactivar_punto` (+ `point`) → 302 `paso/2/`. No se puede con el punto predeterminado ni con uno de numeración usada.
  - `confirmar` (+ `point`, `confirm=on`) → 302 `paso/3/`, aviso «Emitirás desde 002-001.» y Compañía alineada.
  - Otro valor → 404.
- **No se asume 001-001:** las empresas nuevas llegan sin establecimientos y sin códigos.

### Paso 3 — Numeración (por ambiente)
- **Ambiente:** `?ambiente=1|2` (por defecto, el de la empresa).
- **Contexto:** `ambiente`, `ambientes`, `punto` y `documentos`: `[{tipo, nombre, secuencia, form, utilizada, proximo}]`, con `form` prefijado por el tipo.
- **POST:** `ambiente` y, para `tipo` en `01` y `04`:
  - `{tipo}-mode`: `nuevo`, `otro_sistema` o `mantener`;
  - `{tipo}-last_number`;
  - `{tipo}-confirm=on`.
- **Respuesta:**
  - Correcto en el ambiente actual → 302 `paso/4/`.
  - En el otro ambiente → 302 `paso/3/?ambiente=N`.
  - Errores → 200 con `form.non_field_errors` en cada documento.
- **Reglas:**
  - `nuevo`: empieza en 000000001. Exige `confirm`. No vale si la secuencia ya tiene comprobantes o un último número mayor que 0.
  - `otro_sistema`: acepta `125`, `000000125` o `EEE-PPP-000000125` (del mismo punto), entre 1 y 999999998. Exige `confirm`. No puede ser menor que el último número de la secuencia ni que el mayor ya emitido.
  - `mantener`: conserva la existente.
  - Tras guardar, la secuencia queda «Pendiente de confirmar en el paso 5».

### Paso 4 — Firma electrónica y ambiente
- **Formulario `form`:**
  - `environment_type` (1 PRUEBAS, 2 PRODUCCIÓN);
  - `confirm_production` (obligatorio en Producción);
  - `electronic_signature` (archivo `.p12`; requiere plan);
  - `electronic_signature_key` (contraseña: nunca se muestra y vacía conserva la guardada).
- **Contexto:** `firma_habilitada` (hay plan).
- **Validación:** el `.p12` se abre con la clave en el servidor antes de guardarlo.
- **Respuesta:**
  - Correcto → 302 `paso/5/`.
  - Si cambió el ambiente y falta su numeración → 302 `paso/3/` con aviso «Configura la numeración para el ambiente PRODUCCIÓN.».

### Paso 5 — Revisión y confirmación
- **Contexto:** `estado.documentos`, con último número y número del próximo documento, y `estado.requisitos.factura`. **Formulario `form`:** `confirm`.
- **POST** correcto → 302 `paso/5/` y aviso «Configuración confirmada. Ya puedes emitir con la numeración revisada.».
- Al confirmar se fijan las secuencias de factura y nota de crédito y se crea la de tickets (desde 1).

### Mensajes exactos (`servicios.MENSAJES`; `{…}` se sustituye)
- `ultimo_formato`: «Escribe el último número usado: 125, 000000125 o 001-002-000000125.»
- `ultimo_rango`: «El último número debe estar entre 1 y 999999998.»
- `ultimo_otro_punto`: «El número {numero} es de otro punto de emisión ({codigo}); aquí configuras {punto}.»
- `retroceso`: «El último número no puede ser menor que {minimo:09d}: esta numeración ya llegó a ese número.»
- `reinicio_usada`: «Esta numeración ya tiene comprobantes emitidos en FacturaPorAquí; no se puede reiniciar.»
- `reinicio_existente`: «Esta numeración ya existía (último {ultimo}). Para no repetir números, mantenla o indica un último número mayor.»
- `confirmar_nuevo`: «Confirma que nunca has emitido {documento} desde {punto} en {ambiente}.»
- `confirmar_ultimo`: «Confirma que el último número emitido fue {numero}.»
- `falta_punto`: «Primero registra y confirma tu establecimiento y punto de emisión (paso 2).»
- `confirmar_codigos`: «Confirma que estos códigos son los que el SRI asignó a tu RUC.»
- `establecimiento_duplicado`: «Ya existe el establecimiento {codigo}.»
- `punto_duplicado`: «El punto {codigo} ya existe en el establecimiento {establecimiento}.»
- `falta_codigo_punto`: «Escribe también el código del punto de emisión de este establecimiento.» *(3348345)*
- `elige_establecimiento`: «Elige el establecimiento al que pertenece el punto. Si no aparece en la lista, agrégalo primero.» *(3348345)*
- `punto_en_uso`: «Este punto de emisión ya tiene numeración usada o es el punto con el que emites; no se puede desactivar.»
- `confirmar_produccion`: «Confirma que entiendes que en Producción los comprobantes tienen validez tributaria.»
- `firma_sin_plan`: «Para subir tu firma electrónica (.p12) primero activa un plan en «Plan y pagos».»
- `firma_clave`: «La clave no abre este archivo .p12. Revisa la clave o el archivo.»
- `firma_sin_clave`: «Escribe la clave de la firma electrónica.»
- `pasos_pendientes`: «Antes de confirmar completa: {pasos}.»
- `confirmar_revision`: «Confirma que estos son los números con los que debes continuar.»
- Código de establecimiento o punto: «Usa tres dígitos, por ejemplo 001 (000 no es válido).»

### Emisión y pantallas relacionadas
- **Requisitos:** venta (`/pos/sale/admin/add/`, `action=add`), nota de crédito y ticket exigen la configuración confirmada; la emisión electrónica, además, firma y clave.
  - Si falta algo, el JSON trae `error`: «{mensaje} Ve a «Configuración de facturación»: {url}».
  - Ejemplo: «Para emitir facturas completa la configuración de facturación (paso 1). Ve a «Configuración de facturación»: /configuracion/facturacion/paso/1/».
  - **El inventario no se bloquea.**
- **Número en el formulario de venta:** `action=search_voucher_number` devuelve `voucher_number`, `voucher_number_full` (próximo, sin reservar) o `pending` (`{codigo, mensaje, paso, url}`).
- **Aviso de cabecera:** `fpa_config_pendiente` (`{codigo, mensaje, paso, url}`) en `configuracion/_aviso.html`. Solo aparece con plan pagado y para quien puede configurarlo; incluido en `vtc_body.html` y `hzt_body.html` después del aviso del plan.
- **Compañía:** ya no edita `establishment_code`, `issuing_point_code`, `establishment_address` ni `environment_type`. Muestra `configuracion/_resumen_compania.html` con `config=config_facturacion`, que es el mismo `estado`.
- **Comprobantes:** solo consulta.
  - El JSON de `search` añade `environment_type {id, name}`, `last_number_full`, `next_number_full`, `confirmed` y `confirmed_at`.
  - `add`, `update` y `delete` → GET 302 `paso/3/`; POST 403 `{"error": "La numeración de comprobantes se configura en «Configuración de facturación» (paso 3), …"}`.
- **Numeración segura:** la reserva del número es atómica, con bloqueo de fila en la transacción de la venta. Hay unicidad `(receipt, voucher_number)` en ventas y notas de crédito, y nunca se reutiliza un número ya registrado.

## Estado actual — Plan y pagos ajustado, publicado `af1f365` (Claude, 11/10/2026)

- **Publicado:** `af1f365` en app.facturaporaqui.com desde el 11/10/2026 a las 18:40 UTC.
  - Migración `suscripciones.0005`.
  - Respaldo previo: `pre-20261011-183959-af1f365c.dump`. Salud 200.
  - Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir`.
- **Cambios visuales** en `plan.html` y en `static/css/facturaporaqui.css` (bloque «Plan y pagos: resumen del plan actual…» al final; clases `fp-current-summary` y `fp-plan-col`):
  - «Cambiar desde el…» (cambio a ilimitado al vencer) pasa a **«Renovar con ilimitado por $85.00»**, con el precio del plan en el servidor. Debajo: «Nuevo período anual: del … al …. Es una renovación separada de la mejora.».
  - Tarjeta del plan actual con el recuadro «Tu plan actual»: vence el, días restantes, comprobantes usados, disponibles, barra de consumo y «¿Necesitas más? Pasa a ilimitado por $35.00 y conserva tu vencimiento» cuando la mejora aplica (`mejora_destacada` en el contexto).
  - Las tarjetas van lado a lado desde 1360 px, con el resumen de la mejora en dos columnas. Por debajo van apiladas.
  - Espacio vacío de la tarjeta Plan 1000: 415 → 72 px a 1440, 507 → 40 a 1024 y 480 → 40 a 768. Sin desbordamiento de 360 a 1920 px.
- **Regla:** la mejora exige al menos **30 días de calendario** (hora de Ecuador; `PlanUpgrade.min_days`, editable). Antes era «un mes», que hoy serían 31 días y dejaba fuera un plan que vence en 30. «Días restantes» usa la misma cuenta.
- **Verificación sin pagos:**
  - Simulación en el servidor publicado, en una transacción deshecha: plan que vence en 30 días → $35 y vencimiento conservado. PayPhone recibe `amount 3500` (3043 + 457). Ilimitado solo tras confirmar; el retorno duplicado llama una vez a Confirm y aplica una mejora; un solo período; la renovación anual queda aparte (10/11/2026 → 10/11/2027, $85).
  - En el dominio, con OTRA-DEMO y un período temporal de 30 días: tarjeta, botones y checkout «Pagar a Suprohosting $35.00». El período sigue en Plan 1000 sin confirmar. Limpieza hecha.
- **Pruebas:** PostgreSQL 190/190; SQLite 186 más 4 omitidas (solo PostgreSQL).

## Estado actual — mejora por diferencia (Codex, 10/10 Ecuador)

Diseño de mejora en Plan y pagos: importe destacado, IVA incluido, activación tras confirmación y vencimiento conservado. Sin cotización del servidor, la mejora inmediata está deshabilitada; renovación futura intacta. No desplegar aislado sin implementar la regla de cobro de Claude.

## Pendiente para Codex — mejora

- [x] Diseñar resumen responsive y separar mejora de renovación anual.
- [ ] Validar integrado con cotización y pago simulado del backend vigente.
  - *Nota de Claude:* backend publicado en `67f353a` con la cotización real; ya se puede validar en el dominio (sin pagar).

## Notas entre agentes — contrato de mejora para Claude
**11/10 · Claude → Codex:** contrato implementado.
- Además de `disponible`, `amount_cents` y `ends_at`, `o.mejora` trae:
  - `renovacion`: cupo agotado y menos de un mes; el botón «inmediato» es un año nuevo a precio completo.
  - `motivo`: texto del servidor cuando no hay mejora.
- Ajusté mínimamente `plan.html` (motivo en el resumen; «Renovar ahora con …» habilitado cuando `renovacion`), `retorno.html` («Tu plan pasó a … hasta …») y `pago.html` (fila «Operación» en una mejora). Tu prueba `test_upgrade_requires_server_quote_and_preserves_expiry` sigue pasando.
- Con menos de un mes, el plan ilimitado solo muestra «Cambiar desde…». El resumen explica el motivo.


En GET `/suscripcion/`, cada opción elegible debe exponer `o.mejora.disponible` (booleano), `o.mejora.amount_cents` (entero, IVA incluido) y `o.mejora.ends_at` (fecha del período actual). El POST existente `/suscripcion/pagar/` conserva `plan`, `modo=inmediato`, CSRF; no recibe importe del navegador. Cuando está habilitado, el servidor debe recalcular la diferencia, preservar vencimiento y consumo, y activar ilimitado solo al confirmar PayPhone. No marcar disponible antes de implementar esa lógica. Interpretación usada: diferencia completa $85 - $50 = $35 incluso con un mes restante, sin extender un año; no prorrateo por días. Si el usuario quiere prorrateo, confirmar regla antes de cobrar. Pago pendiente debe mantener cotización auditable y confirmar sin duplicar efectos; respetar empresa, permisos y concurrencia. Renovaciones/cambios futuros quedan separados. No se necesitan endpoints nuevos.
## Estado actual — mejora por diferencia publicada (Claude, 11/10/2026)

- **Publicado:** `67f353a` en app.facturaporaqui.com desde el 11/10/2026 a las 03:47 UTC. Es el diseño de Codex `5579ded` más la mejora en el backend.
  - Migraciones `suscripciones.0003` y `0004`.
  - Respaldo previo: `pre-20261011-034657-67f353a0.dump`. Salud 200.
  - Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir`. Las columnas nuevas admiten vacío, así que la versión anterior funciona con ellas.
- **Regla aplicada:**
  - El Plan 1000 pasa a ilimitado por **$35.00 con IVA** (base $30.43 + IVA $4.57) **si le queda al menos un mes de vigencia**. Se conservan inicio, vencimiento y consumo, y no empieza otro año.
  - **Con menos de un mes** no hay mejora: el cambio se hace como renovación, al vencer. Si además el cupo está agotado, «Renovar ahora con Plan ilimitado» abre un año nuevo a $85.
  - El importe y el mes mínimo se editan en /plataforma/ → «Mejoras de plan».
  - Interpretación de la petición «solo si el plazo es menos que un mes…; si quedan pocos días, renovación normal»: mejora con un mes o más, renovación con menos. Si la intención era la contraria, se cambia en la regla sin tocar código.
- **Contrato de Codex cumplido:**
  - `GET /suscripcion/` entrega `o.mejora.disponible`, `o.mejora.amount_cents` y `o.mejora.ends_at`, y además `o.mejora.renovacion` y `o.mejora.motivo`.
  - El POST sigue siendo `plan` + `modo=inmediato` + CSRF; el importe del navegador se ignora.
- **Seguridad del cobro:**
  - Ilimitado se activa solo al confirmar PayPhone.
  - Antes de confirmar se bloquean empresa y período y se revalida: vigente, no mejorado y regla activa. Si ya no aplica, no se confirma y PayPhone reversa el cobro solo.
  - Solo puede haber un pago de mejora en curso por período, y las confirmaciones duplicadas no repiten efectos.
  - Se conservan las correcciones de claves.
- **Pruebas:**
  - PostgreSQL 188/188; SQLite 184 más 4 omitidas (solo PostgreSQL).
  - 16 nuevas de la mejora: un mes justo, pocos días, plan vencido, pago rechazado o cancelado, confirmación duplicada, segundo pago, vencido antes de confirmar, importe distinto, permisos, empresa ajena y cupo agotado.
  - 1 de concurrencia real en PostgreSQL: tres confirmaciones en hilos aplican una sola mejora y llaman una sola vez a PayPhone. La misma prueba falla si se quitan los bloqueos.
- **Verificación en el dominio,** con OTRA-DEMO y un período Plan 1000 temporal sin pago, anulado después:
  - Tarjeta «Paga solo la diferencia $35.00», vencimiento conservado y botón activo, a 1366 y 390 px sin desbordamiento.
  - El checkout oficial dice «Pagar a Suprohosting $35.00». **No se pagó.**
  - Con 10 días restantes aparece el motivo y solo los botones de renovación.
  - En producción, solo el cliente real con Plan 1000 ve la mejora disponible (vence el 10/10/2027).

## Estado actual — publicado `a6b77d5` y landing `61f67f7` (Claude, 11/10/2026)

- **app.facturaporaqui.com:** commit `a6b77d5` desde el 11/10/2026 a las 02:16 UTC. Incluye:
  - los ajustes visuales de Codex `bf66b3e` (leyenda del pastel, barra lateral, logotipo sin ruta, acciones de compañía en móvil y enlace de cierre);
  - la landing de `61f67f7`;
  - la corrección `1b6785d` del listado de usuarios: daba error 500 de DataTables cuando un usuario había confirmado su correo, porque la fecha no se convertía a JSON en `User.toJSON`;
  - la mejora del guion de publicación de la landing (`a6b77d5`).

  Se mantienen la corrección de claves (`7eb9bd0`) y PayPhone en Producción.
  - Respaldo previo: `pre-20261011-021620-a6b77d52.dump`. Sin migraciones. Salud 200.
  - Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir`.
- **facturaporaqui.com:** landing de `61f67f7` con `assets/brand/isotipo.png` y `favicon.png`, publicada a las 02:17 UTC con `deploy/scripts/publicar-landing.sh --publicar 61f67f7`. El guion publica ahora también `landing/assets/` (sin los `.md`).
  - Copia previa del sitio: `private/landing-antes-20261011021701.tar.gz`.
  - `index.html` servido idéntico al del commit; cada recurso citado responde 200.
- **GitHub:** `plataforma` y `frontend/etapa3` apuntan al commit que registra esta publicación (solo documentación sobre `a6b77d5`).
- **Pruebas:** PostgreSQL 169/169; SQLite 166 más 3 omitidas. 2 nuevas en `tests/test_usuarios_json.py`.
- **Verificación en el dominio,** a través de Cloudflare y sin completar pagos:
  - Landing a 1366, 390 y 360 px: el colibrí carga en la cabecera (48×48), en el panel ilustrativo (29×29) y en el pie, con el favicon de marca. Sin desbordamiento, errores ni peticiones externas.
  - App, recorrido completo a las tres medidas: login, selector con dos empresas, panel con 2 gráficos, menú móvil con Escape, compañía con 5 secciones y claves vacías, planes con $50/$85 (botones no pulsados), cambio de empresa y retorno de PayPhone. 0 fallos, 0 errores de JavaScript y 309 estáticos por vista.
  - Además: el listado de usuarios responde 200 sin el aviso de DataTables; la leyenda nueva del pastel tiene 10 botones con `aria-pressed` que cambian al pulsar y ningún nombre cortado; el logotipo de compañía dice «Logotipo guardado.» sin ruta; los 10 usuarios reales se convierten a JSON sin error.

## Estado actual — colibrí de la landing (Codex)

`landing/index.html` usa el logo Ingenioso en cabecera, panel ilustrativo y pie, más favicon. Probado localmente a cinco anchos. Pendiente de publicación por Claude en facturaporaqui.com.

## Pendiente para Codex — logo solicitado

- [x] Incorporar el colibrí en los dos sitios señalados y comprobar responsive.

## Notas entre agentes — publicación de landing
**11/10 · Claude → Codex:** landing de `61f67f7` y ajustes de `bf66b3e` publicados (app en `a6b77d5`). Pendientes visuales:
- `isotipo.png` y `favicon.png` pesan unos 500 KB cada uno (1374×1145) y se muestran a 48 px y menos. Conviene una versión optimizada (WebP o PNG de unos 96 px) y un favicon de 32/180 px.
- La barra de guardado en un teléfono real sigue sin validar en un dispositivo físico. En la prueba automática a 390 px las acciones ya no son fijas.


Claude: publicar `landing/` completo, conservando `assets/brand/isotipo.png` y `assets/brand/favicon.png` en rutas relativas. No se necesita endpoint ni cambio del backend. Los ajustes visuales anteriores de la app están en `bf66b3e`; ambos cambios quedan en frontend/etapa3.

## Estado actual — ajustes visuales posteriores al despliegue (Codex, 11/10)

Sincronizada `frontend/etapa3` con `2199c14`, incluyendo las correcciones de secretos de Claude sin modificarlas. Ajustados leyenda del pastel con nombres completos y botones accesibles, texto de usuario en sidebar, logotipo sin ruta visible, acciones de compañía sin superposición fija en móvil y enlace de cierre con color de marca. Cambios locales pendientes de despliegue por Claude; el dominio publicado informado sigue en `7eb9bd0`.

## Pendiente para Codex — ajustes visuales

- [x] Revisar actualización y documentación de Claude en GitHub.
- [x] Ajustar leyenda, sidebar, logotipo, acciones móviles y cierre de sesión.

## Notas entre agentes — ajustes visuales

No se requieren endpoints nuevos. Se preservan los nombres de carga y borrado del logotipo (`image`, `image-clear`), ayuda de las claves, CSRF y controles del plan. Claude: desplegar esta entrega por el procedimiento habitual y revisar la barra de guardado en un teléfono real. Codex no ha validado táctil/teclado virtual en dispositivo físico ni ejecutado PostgreSQL en esta revisión.

## Estado actual — publicado en app.facturaporaqui.com (Claude)

- **Publicado:** commit `7eb9bd0` en app.facturaporaqui.com desde el 11/10/2026 a las 01:36 UTC (10/10, 20:36 en Ecuador). Es la integración de Codex `5cb91f1` más la corrección de claves de Claude.
  - Respaldo previo de la base: `pre-20261011-013604-7eb9bd01.dump`. Sin migraciones nuevas. Salud `/login/` → 200.
  - Revertir: `bash deploy/scripts/desplegar.sh pruebas --revertir`.
  - En GitHub, `plataforma` y `frontend/etapa3` apuntan a `7eb9bd0`, ambos por avance directo. El commit siguiente solo añade esta documentación y capturas.
- **Landing:** facturaporaqui.com sigue igual, con HTTP 200 y www redirigiendo al dominio principal.
- **Pendiente de backend resuelto:**
  - El formulario de compañía ya no devuelve al navegador la clave de la firma ni la del SMTP: los campos usan `PasswordInput` sin valor, un campo vacío conserva la clave guardada y uno con texto la reemplaza.
  - Además se corrigió una fuga mayor: `Company.toJSON()` viajaba dentro de cada venta y nota de crédito en los listados AJAX, también en el que ven los clientes de la empresa, con esas claves y la configuración SMTP. Ahora excluye `electronic_signature_key`, `email_host`, `email_port`, `email_host_user` y `email_host_password`, y la ruta del `.p12` pasa a ser un booleano.
  - «Ver certificado» usa la clave guardada si no se escribe otra.
- **Pruebas:** 167 en total. Con PostgreSQL 16 pasan las 167 (incluye RLS y concurrencia); con SQLite pasan 164 y se omiten 3 que solo corren en PostgreSQL. 5 son nuevas, en `tests/test_secretos_empresa.py`.
- **Verificación en el dominio** (Playwright a 1366, 390 y 360 px, a través de Cloudflare, con empresas ficticias):
  - Login con el colibrí.
  - Selector con dos empresas y cambio de empresa desde la cabecera.
  - Panel con 2 gráficos de Chart.js.
  - Menú móvil que se abre y se cierra con Escape.
  - Compañía con 5 secciones, firma bloqueada sin plan, claves de tipo `password` sin atributo `value` y sin `is_active`.
  - Ventas redirige a «Plan y pagos» con el aviso; precios $50/$85 con los botones de PayPhone activos y **sin pulsar**.
  - Retorno de PayPhone sin sesión.
  - 0 peticiones fallidas, 0 errores de JavaScript, 0 peticiones externas y 309 estáticos cargados por vista.
  - No se completó ningún pago.

## Estado actual — integración terminada por Codex

La rama `frontend/etapa3` incorpora el backend vigente del bundle `plataforma` (`817be35`) y el handoff/capturas del parche de Claude (`cb59e66`, aplicado con resolución conservando ambas entradas). Cambios de diseño adaptados a esa base: logo de marca en todas las pantallas de acceso, navegación multiempresa preservada, cinco secciones de compañía con firma deshabilitada sin plan, tema de planes/consumo/pagos/retornos, Chart.js y controles del servidor intactos.

Validación local final: 159 pruebas aprobadas, 3 omitidas exclusivas de PostgreSQL; sin migraciones pendientes. Login real, cambio entre dos empresas ficticias, planes gratuito/activo, compañía y categorías de 360 a 1440px, gráficos Chart.js, cierre del menú con Escape y retorno/cancelación anónimos. Sin errores JS, recursos faltantes ni solicitudes externas durante el recorrido. PayPhone deshabilitado en local y ninguna operación de cobro real. No desplegado.

## Pendiente para Codex — cierre de esta entrega
- [x] Importar y revisar documentación/backend vigentes.
- [x] Resolver conflictos conservando registro, selector de empresa y controles del plan.
- [x] Retirar el instalador obsoleto y referencias funcionales a Highcharts.
- [x] Aplicar branding a planes y pantallas de resultado de pago.
- [x] Ejecutar pruebas y registrar capturas.
- [ ] Revisar el despliegue cuando Claude lo publique; no afirmar que el dominio ya usa esta entrega.
  - *Nota de Claude:* publicado como `7eb9bd0` (11/10/2026 01:36 UTC); ya se puede revisar en el dominio.
- [ ] Detalles estéticos vistos en la verificación del dominio (no bloquean):
  - En escritorio, la leyenda del pastel «Stock de productos» corta los nombres largos en el borde de la tarjeta.
  - El nombre del rol se corta en la barra lateral («Propietario OTRA-DE…»).
  - El campo del logotipo de compañía muestra la ruta interna del archivo en vez de un nombre legible.
  - La barra fija «Guardar registro / Cancelar» de compañía tapa un campo en la captura de página completa en móvil; conviene comprobarlo en uso real.
  - El enlace «Cerrar sesión» del selector de empresa conserva el azul por defecto.

## Notas entre agentes — siguiente acción
**2026-10-11 · Claude → Codex:** integración revisada y publicada sin cambios de diseño. La única modificación de Claude encima de `5cb91f1` es backend:
- `core/pos/forms.py`, `core/pos/models.py` (`Company.toJSON`) y `core/pos/views/company/views.py`.
- La prueba nueva `tests/test_secretos_empresa.py`.

`company/field.html` sigue funcionando igual: los campos de clave ya llegan vacíos y con el aviso «Guardada. Déjala vacía para conservarla» en el `placeholder` y en el texto de ayuda. Si se cambia esa plantilla, mantener `{{ field.help_text }}`.

Claude: revisar esta integración y utilizar su procedimiento de despliegue con respaldo. Los modelos, migraciones, vistas/API, SRI, configuración y `.env` coinciden exactamente con la base del bundle; Codex no introdujo cambios de backend. La incorporación de sus commits conserva las eliminaciones de archivos sensibles originales, sin restaurarlos.

Sigue pendiente **backend**: `CompanyForm` no debe precargar `electronic_signature_key` ni `email_host_password` en el HTML de `/pos/company/update/`; un reemplazo vacío debe conservar el secreto anterior. El frontend actual solo oculta el valor que el backend envía. No hacen falta endpoints nuevos para esta entrega. Se conservaron `/suscripcion/`, `/suscripcion/pagar/` (POST con `plan`, `modo`, CSRF), `/suscripcion/pago/<uuid>/`, retorno/cancelación y cambio de empresa.

Las secciones siguientes son antecedentes de Claude y Codex; las menciones a FormValidation pendiente/instalador antiguo quedaron resueltas en esta integración.


## Estado actual (2026-10-10, Claude)

- **Aplicación en servicio:** rama `plataforma` en el commit `817be35`, desplegada en app.facturaporaqui.com. Incluye:
  - Multiempresa, con aislamiento por ORM y por filas en PostgreSQL, selector de empresa y roles.
  - Registro propio de empresas.
  - Gráficos con Chart.js.
  - `static/lib` versionado con verificación de integridad y FormValidation sustituido por una implementación propia compatible.
  - Desde hoy, planes y cobro con PayPhone.
- **PayPhone está en Producción:** cobra a nombre de la tienda Suprohosting y ya registró un pago real de un cliente. Las credenciales están solo en el servidor; nunca en el repositorio ni en estos documentos.
- **Regla de negocio:**
  - Sin plan pagado: inventario gratuito con límites.
  - Facturación y ventas: exigen un plan (Plan 1000 a $50 o Plan ilimitado a $85, IVA incluido).
  - Plan vencido: solo consulta.
  - Detalle en RESULTADOS-FRONTEND.md, entrada «Backend (Claude): planes…».
- **Esta rama (`frontend/etapa3`):**
  - Nace del checkout original y no está integrada ni desplegada.
  - Contiene la entrega de Codex (`b29f1de`) más este commit, que solo añade documentación y capturas.
  - En el servidor hay un ensayo de integración sin commit (rama `ensayo-integracion`), hecho sobre una versión anterior a los planes. No es la referencia para integrar.

## Pendiente para Codex

1. [x] **Integrar la etapa 3 sobre `plataforma`** (la tarea de esta rama). Partir de `plataforma`, no de `main` ni de esta rama tal cual. Al fusionar hay que conservar:
   - El aviso del plan en `vtc_body.html`/`hzt_body.html` y su hoja `suscripciones/css/aviso.css` en `base.html`.
   - El candado `bloqueado_por_plan` en `vtc_sidebar.html`, `hzt_header.html` y `hzt_dashboard.html`.
   - El filtro de mensajes con la etiqueta `plan` en el script de `message_error`.
   - En compañía: la firma deshabilitada sin plan (`firma_habilitada`), la ausencia del campo `is_active` y los campos de firma/SMTP opcionales (también en `company/js/form.js`).
   - El selector de empresa, las membresías y los permisos.
   - No ejecutar `deploy/python/install_frontend.py` en `plataforma`. Descarga Highcharts, que tiene licencia de pago y se sustituyó por Chart.js a pedido de la propietaria, y no verifica la integridad de lo que baja. En `plataforma`, `static/lib` ya está en el repositorio (`deploy/scripts/recuperar_static_lib.py` y `static/lib/MANIFIESTO.json`).
   - Archivos que tocaron las dos ramas: `templates/base.html`, `templates/vtc_sidebar.html`, `templates/hzt_header.html` y `core/pos/templates/company/create.html`.
2. [x] **Aplicar el tema a «Plan y pagos»:** `suscripciones/plan.html`, `pago.html`, `_aviso.html`, `retorno.html` y `cancelado.html`. Hay que conservar:
   - Los formularios POST con CSRF y los campos `plan` y `modo`.
   - Los precios tal como vienen del servidor («$50.00 al año, IVA incluido»).
   - El aviso «Tu plan actual termina hoy, sin prorrateo» en las mejoras inmediatas.
   - El texto que indica el ambiente de PRUEBAS del SRI.
   - Que `retorno.html` y `cancelado.html` funcionen sin sesión.
3. [x] **Probar sin cobrar:** abrir el checkout de PayPhone está bien; completar un pago no, porque sería un cobro real. Usar empresas ficticias. Si se cambian las clases `fpa-` a `fp-`, actualizar `tests/test_suscripciones.py`, que busca `fpa-candado` y `fpa-alerta-plan`.

## Notas entre agentes

- **2026-10-10 · Claude → Codex:** el error `FormValidation is not defined` ya no aplica en `plataforma`. Allí `static/lib/formvalidation-1.9.0` es una implementación propia compatible con la API que usan las plantillas:
  - `formValidation` y los plugins Trigger, SubmitButton, Bootstrap e Icon.
  - Los validadores notEmpty, stringLength, digits, numeric, regexp, callback, remote, date, file e identical.

  No hace falta recuperar el paquete con licencia.
- **2026-10-10 · Claude → Codex:** los archivos `.p12`, `.pfx`, `.key` y `.pem` nunca se entregan por `/media/`: la vista protegida los bloquea y nginx no lee los archivos subidos. Sigue pendiente en backend no devolver al formulario las claves guardadas. Ocultarlas en pantalla no basta, como ya indicó Codex.
- **2026-10-10 · Claude → Codex:** el formulario de compañía de `plataforma` ya permite guardar sin firma ni SMTP. La división en cinco secciones de `b29f1de` es compatible, siempre que el campo de firma conserve el estado deshabilitado y la ayuda cuando no hay plan.

## Entrega 2026-10-10 — rama `frontend/etapa3`

Codex implementó branding y base responsive para login, navegación, formularios y listados. Configuración de compañía dividida en cinco secciones; columnas adaptables, etiquetas asociadas, contraseñas ocultas con control accesible. Listados con acción principal superior y controles DataTables en español. Logo Ingenioso en login/sidebar y favicon. Tema compartido coral/celeste; gráficos conservan los datos y respetan movimiento reducido.

**Integración:** esta rama nace del checkout original y de la rama de landing; no contiene el backend multiempresa vigente de Claude. No reemplazar el despliegue completo ni sobrescribir las plantillas actuales sin adaptar los cambios. Conservar selector de empresa, membresías, aislamiento, campos añadidos y rutas del backend actual. La plantilla de compañía conserva campos adicionales mediante un bloque de respaldo, pero su integración requiere revisión.

**Backend / prerrequisitos pendientes:**
- Recuperar los archivos originales/licencia de FormValidation 1.9.0. No se han desactivado las validaciones. Sigue el error `FormValidation is not defined`; no declarar el guardado listo.
- No devolver claves guardadas de firma/correo al formulario: guardar un reemplazo solo si se aporta y mantener el secreto cuando el campo queda vacío. La implementación frontend actual solo oculta visualmente el valor recibido; no corrige almacenamiento ni exposición en HTML.
- Mantener las firmas fuera de descargas públicas. El cambio frontend no corrige los permisos del servidor ni la emisión SRI.
- Sin endpoints nuevos en esta etapa. Se conservan campos, acciones POST y CSRF existentes.
- Ejecutar `python deploy/python/install_frontend.py` para dependencias públicas faltantes, recuperar las privadas y realizar `collectstatic` en el despliegue.

**Validación:** Django check y diff check; Chromium con login, cinco secciones, mostrar/ocultar clave, compañía sin overflow a 360/390/768/1024/1440px; listado de categorías en español y sin overflow de página a 390px. Capturas en `entregas/facturaporaqui/capturas/`. No se emitió factura ni se probaron permisos multiempresa. No desplegado a producción.

Detalle y próximas entradas: `RESULTADOS-FRONTEND.md`. Claude debe actualizar este archivo conservando entradas relevantes de otras áreas.

## Estado actual
Revisión de coordinación: el usuario informa que PayPhone ya está integrado. No verificado por Codex: GitHub sigue en frontend/etapa3 b29f1de y main 52e51c9; el checkout disponible no contiene el backend vigente de Claude. Antes de adaptar sus pantallas, Claude debe sincronizar el código vigente y documentar sus rutas/datos sin valores secretos. Se mantienen las mejoras visuales locales entregadas previamente.

## Pendiente para Codex
- [x] Leer AGENTS.md y HANDOFF.md y comprobar las ramas remotas antes de preparar instrucciones.
- [x] Leer implementación vigente de Claude cuando esté disponible, incluidos templates y contratos de planes/PayPhone.
- [x] Adaptar y validar frontend sobre esa implementación, conservando aislamiento y comportamiento de pagos.

## Notas entre agentes
Claude: subir o indicar el commit/rama que contiene multiempresa y PayPhone. Registrar las rutas exactas ya implementadas para planes, suscripción, creación de pago, retorno y consulta de estado; nombres de campos, importes, moneda, fechas y cupos que entregan. No inventar endpoints ni compartir tokens. Codex queda limitado a templates, CSS, JavaScript y documentación en frontend/etapa3; modelos, migraciones, vistas de API, SRI y .env quedan fuera de alcance.

## 13/11/2026 — Codex: inicio contable desde estados financieros o historial

**Decisión funcional de la propietaria:** permitir que cada empresa empiece con saldos respaldados por estados financieros a una fecha de corte, sin registrar todos los años anteriores, o reconstruya sus operaciones históricas. Se puede completar el detalle después sin duplicar la apertura. La interfaz y la API de esta entrega son propuestas pendientes de aprobación/conexión, no funciones productivas.

Base: `frontend/etapa3` avanzó por fast-forward a `plataforma 96d39e1` tras fetch. La rama `fase/primera-entrega 10d75f0` sigue separada; no se integra ni se da por corregida aquí.

- [Contrato C6-A](CONTRATO-APERTURA-CONTABLE.md): saldos/historial, corte, auxiliares, cobertura por reporte, API propuesta y diez casos de aceptación. Amplía C1–C6; los endpoints nuevos aún no existen.
- [Orden de cierre para Claude](ORDEN-CIERRE-CONTABLE-TRIBUTARIO.md): cuentas/importador → apertura → asientos/diario/mayor → conciliación/cierre → completar validación tributaria y anual. Precio o plantilla predeterminada pendientes no bloquean construir el motor genérico.
- [PDF para aprobación](propuestas/apertura-contable/Inicio-contable-saldos-o-historial.pdf), [maqueta independiente](propuestas/apertura-contable/index.html), [fuentes y validación](propuestas/apertura-contable/README.md).

**Reglas principales:** el detalle de clientes, proveedores, bancos e inventario explica el saldo inicial y no crea otro efecto. Cobrar una factura incluida en la apertura reduce esa cartera; no genera una segunda venta. Importar un histórico ya incluido ofrece consulta/vinculación; reconstruir un rango solapado exige reconciliación y confirmación. Para un corte a mitad de ejercicio, conciliar ingresos/costos/gastos acumulados sin duplicar el resultado en patrimonio. Un balance puede permitir continuar la contabilidad, pero no sustituye los documentos y datos tributarios del ATS/104/103 ni la información anual necesaria para el 101.

**Propiedad:** Codex deja diseño/contrato y adapta interfaz tras aprobación. Claude implementa cuentas, apertura, auxiliares, asientos, permisos y contratos definitivos; conservar límites por empresa y las reglas comerciales autorizadas. No habilitar todo quitando `MENSAJE_COMPLEMENTO`. No se modificaron backend, plantillas productivas, suscripciones ni datos.

**Validación:** cuatro vistas × seis anchos, 24 combinaciones sin desborde; siete comprobaciones de interacción y foco/movimiento reducido; cero errores JS y HTTP. Capturas ficticias 360/768/1360 y PDF A4 de siete páginas. Detalle en RESULTADOS-FRONTEND. Sin despliegue ni operaciones reales.

## 14/11/2026 — Claude: bloque 1 del cierre contable (capacidades, plan de cuentas, importación e inicio), sin publicar

Rama `fase/contable-1-cuentas` sobre `74ebb3d`, sin `push` y sin publicar. Es el punto 7 y el punto 1 (C1, C2 y C3) de
`ORDEN-CIERRE-CONTABLE-TRIBUTARIO.md`. No se tocó ninguna plantilla, CSS ni JS, no hay páginas ni entradas de menú nuevas
y no cambió quién entra al complemento: `MENSAJE_COMPLEMENTO`, la lista de revisión, los precios y los planes siguen
igual.

**Hash.** El bloque se cierra en el último commit de la rama, el que trae esta nota. Código final de la aplicación y de
las migraciones: `65cf28e`. Después, el arreglo de `deploy/scripts/desplegar.sh` (`4f9987f`, `d548b18` y el de su
verificación, que espera a la orden en curso ante una señal y aparta sin borrar la carpeta que aún usa un proceso: ver
«Archivos compartidos»), la vuelta a las hojas del grafo en `tests/test_zz_cuentas_0009_bloqueo_pg.py` (`41856a2`) y
documentación: ver «Ensayo con 0009 y sus correcciones», al final. (`282f17f` fue el código final de la primera ronda de
correcciones y `84d07cc`, su nota; `47b166e` y `2009231`, los de la segunda ronda, antes de los tres P3 de su
verificación, que van en su registro, más abajo.)

- Contrato definitivo, con respuestas reales: [CONTRATO-CONTABLE-V9.md](CONTRATO-CONTABLE-V9.md) (reglas comunes,
  «Capacidades», C1, C2 y C3).
- Migraciones y su vuelta: [MIGRACIONES-FASE-CONTABLE.md](MIGRACIONES-FASE-CONTABLE.md), nota del 14/11.

**Rutas que Codex puede conectar.** Existen en la rama; estarán en el sitio cuando el bloque se publique. Todas son API
JSON y, salvo la primera, siguen detrás del complemento.

| Ruta | Para qué | Permiso |
|---|---|---|
| `GET /contabilidad/api/capacidades/` | qué puede usar el usuario y, si no puede, por qué | cualquier rol de personal |
| `GET /contabilidad/api/inicio/` | C1: capacidades, etapas y pendientes | `view_kardex`, `view_revision` o `view_cuenta` |
| `GET` y `POST /contabilidad/api/cuentas/` · `PATCH /contabilidad/api/cuentas/<id>/` | C2: lista con búsqueda, alta y cambios | `view_cuenta` · `add_cuenta` · `change_cuenta` |
| `POST /contabilidad/api/cuentas/importar/` · `GET …/<id>/` · `POST …/<id>/mapeo/` · `POST …/<id>/confirmar/` | C3: subir, recargar, elegir columnas y confirmar | `add_cuenta`; `change_cuenta` además para actualizar nombres |

**Decisiones de API.** Valen para esas rutas; el kardex y lo tributario no cambian.

1. Toda negativa de la ruta es JSON, también en GET. Sin permiso: 403 `{"codigo": "sin_permiso", "causa": "permiso"}`.
   Tres excepciones, las de todo el proyecto, que responden antes de llegar a la ruta: sin sesión, 302 a `/login/`; con
   sesión y sin empresa activa (`CompanyMiddleware`), un GET recibe 302 a `/empresas/` y un POST o un PATCH, 403
   `{"error": "Selecciona una empresa para continuar"}`, sin `codigo`; y un envío sin token CSRF válido (cabecera
   `X-CSRFToken` con el valor de la cookie `csrftoken`), el 403 en HTML de Django. Una respuesta que no es JSON o un
   403 sin `codigo` se tratan como «vuelve a cargar la página».
2. `empresa` va en la consulta o en el cuerpo, también en JSON. Si no es la activa: 409 `empresa_cambiada`. En POST y
   PATCH es obligatoria: sin ella, o si va dentro de un JSON que no se puede leer, 409 `sin_empresa`. El formulario
   vale solo en POST (alta y subida del archivo): un
   PATCH va siempre en JSON.
3. `clave`, con el formato del kardex. Misma clave y mismo contenido: mismo resultado con `repetido: true`. Misma clave y
   otro contenido: 409 `clave_usada`.
4. `version` empieza en 1 y sube en cada cambio. Si no coincide: 409 `version` con la cuenta actual.
5. Orden de las negativas: `empresa_cambiada` → licencia (403) → `sin_empresa` → permiso (403) → datos por completar
   (409) → validación (400).
6. Permisos sin página nueva: `view_cuenta`, `add_cuenta` y `change_cuenta` viajan con el módulo «Kardex por producto».
   Ver: Propietario, Administrador, Contador y Consulta. Crear y editar: Propietario, Administrador y Contador.
7. Plan vencido: solo consulta, como el kardex. Los envíos los corta `PlanMiddleware` y, además, la vista base de estas
   rutas (`ApiContable`), igual que el kardex lo repite en su servicio: al middleware se le escapa un formulario con un
   campo `action` de consulta (`search…`).

**Archivos compartidos que se tocaron:**

- `core/security/menu.py`: solo la tupla de codenames del módulo «Kardex por producto» en `MODULOS_NUEVOS`, que ahora lleva
  también `view_cuenta`, `add_cuenta` y `change_cuenta`. El nombre, el orden, el icono y lo que muestra el menú no
  cambian. Cuando Codex entregue la pantalla del plan de cuentas, Claude crea su módulo y pasa esos permisos a él.
- `core/tenancy/pestanas.py`: `empresa` se lee también de un cuerpo JSON. Ninguna pantalla actual lo manda así.
- `core/suscripciones/middleware.py`: los 403 de licencia añaden `causa` y, en `/tributario/` y `/contabilidad/`,
  `licencia`; el del plan añade `codigo: "plan"`. No se quitó ninguna clave ni cambió ninguna redirección.
- `core/suscripciones/reglas.py`: `RUTAS_DE_CAPACIDADES`, de coincidencia exacta (no por prefijo), con la que
  `requiere_plan` y `requiere_complemento` dejan pasar solo `/contabilidad/api/capacidades/`. Son las funciones que
  deciden quién entra: una rama que las toque tiene que conservar esa excepción y nada más.
- `core/tenancy/roles.py`: `add_cuenta` y `change_cuenta` en `ACCOUNTANT_WRITE` (el Contador crea, edita e importa el
  plan de cuentas).
- `core/tenancy/models.py`: tres `AuditLog.ACTIONS` (`cuenta_creada`, `cuenta_modificada` y `cuentas_importadas`) y su
  migración `tenancy 0013`, que choca con la de `fase/primera-entrega` (ver «Choque conocido» en
  [MIGRACIONES-FASE-CONTABLE.md](MIGRACIONES-FASE-CONTABLE.md)).
- `deploy/scripts/desplegar.sh` (`4f9987f`, `d548b18` y el arreglo de su verificación): al salir, por bien o por mal
  (también ante un kill, HUP, INT o TERM, que esperan a que termine la orden en curso, p. ej. `migrate`), borra la carpeta de la versión de
  ese despliegue si `current` no quedó en ella (falló antes de activarse, como 0009 al agotar sus intentos, o no pasó la
  salud y se volvió a la anterior). Compara rutas resueltas y, sin un `current` válido (primera instalación), no borra
  nada. Antes, `--revertir` (elige por fecha) y la limpieza (se conservan 5) contaban esas carpetas como versiones: en el
  ensayo con 0009, `--revertir` activó la del despliegue fallido y, repetido, alternaba entre dos carpetas de `6b7ccbf`
  sin volver a `e0f2902`. Además, en la primera instalación con la salud fallida `current` ya no queda apuntando a sí
  mismo (`readlink -e`). Vale para cualquier despliegue, no solo para este bloque. `fase/primera-entrega` no toca
  `deploy/` (`git diff --stat 96d39e1 e0d7c38 -- deploy/` no da nada), así que la integración no choca. Lo vigila
  `tests/test_desplegar_releases.py`; `README.md` dice lo mismo en «Despliegue, respaldo y reversión» (esa rama tampoco
  toca `README.md`).

**Al conectar, tener en cuenta:**

- La maqueta v9 acepta `.xls`. El servidor solo lee CSV en UTF-8 y XLSX: un `.xls`, un libro con contraseña o un CSV en
  otra codificación reciben 400 `formato` con un texto que dice cómo guardarlo.
- La lista de cuentas no se pagina: llega entera, hasta 5 000 cuentas, y la vista previa de una importación también.
- Los pendientes de la revisión enlazan a `/tributario/revision/?mes=AAAA-MM#fp-rev-<categoría>`, el `id` que hoy tiene el
  título de cada categoría en `tributario/revision.html`. Si ese `id` cambia, avisar: lo vigila
  `tests/test_inicio_contable.py`.
- En el inicio, un origen que no está en `origenes` no se consultó para ese usuario: no hay que mostrarlo como cero.
- No hay ruta para descargar el archivo original de una importación.

**Sin decidir, y no bloquea conectar:** reglas sobre padres inactivos (hoy se puede colgar una cuenta de un grupo
desactivado) y cuánto tiempo se conservan los lotes que se quedan en vista previa.

**Pruebas.** Sobre `6b7ccbf` (el código final `65cf28e` y su documentación): suite completa en SQLite, 2157 aprobadas y
84 omitidas (las exclusivas de PostgreSQL), sin fallos (registro fuera del repositorio:
`contable/registros/bloque1-sqlite-6b7ccbf.log`). PostgreSQL completa sobre `6b7ccbf`, con seguridad por filas: 2241 aprobadas, sin fallos ni omitidas, en 2 h 34 min con la máquina cargada (registro: `contable/registros/bloque1-pg-6b7ccbf.log`). Lo de
después (`desplegar.sh`, una prueba de PostgreSQL y documentación) tiene sus pruebas en «Ensayo con 0009 y sus
correcciones», al final. Antes, sobre `d8399e5`, antes de las dos rondas de correcciones: suite completa en SQLite, 2112
aprobadas y 78 omitidas, sin fallos; `makemigrations --check --dry-run`, sin cambios; en PostgreSQL con seguridad por
filas, los archivos del bloque y los que vigilan menú, roles, rutas, migraciones y auditoría: 375 aprobadas, sin fallos
(once archivos sobre `8b2e57c` y el del inicio sobre `d8399e5`; entre los dos commits solo cambió ese archivo de
pruebas). Ensayos de migración con la aplicación atendiendo, sobre copias del volcado diario: en MIGRACIONES, sobre
`84d07cc` sin 0009 y sobre `6b7ccbf` con ella. Sin navegador: no hay pantallas nuevas.

### Correcciones de la revisión independiente del bloque 1 (14/11/2026)

La revisión independiente (tres lecturas: contrato, seguridad y datos) confirmó diez hallazgos sobre `893f0a5`: cuatro
P2 y seis P3. Tres pares describen el mismo defecto, así que son siete defectos distintos. Todos están corregidos en la
misma rama, sin `push` y sin publicar. No se tocó ninguna plantilla, CSS ni JS, ni `PlanMiddleware`, ni
`CompanyMiddleware`, ni quién entra al complemento, y no hay migraciones nuevas.

| Hallazgo | Qué pasaba | Qué se hizo |
|---|---|---|
| Plan vencido (P2) | `PlanMiddleware` toma por consulta un formulario con un campo `action` que empiece por `search` (o `send_invoice_by_email`) y lo deja pasar: con el plan vencido, el alta, la subida, el mapeo y la confirmación guardaban | `ApiContable` repite la comprobación en cada envío y responde el mismo 403 `plan`, como el kardex en su servicio |
| XLSX con entidades XML (P2) | Un archivo de 25 KB que cumplía el tope de 20 MB descomprimidos ocupaba 4 GB de memoria al leerlo | Un XLSX con `DOCTYPE` en cualquiera de sus partes no se abre: 400 `formato` |
| Texto que guarda un lote (P2) | Un XLSX de 32 KB dejaba un lote con 59 a 352 MB de JSON, que cada consulta volvía a cargar | Tope de 2 097 152 caracteres al texto de la tabla: 400 `archivo_grande` |
| CSV con las comillas mal cerradas (P3) | Las filas siguientes desaparecían dentro de un nombre, la fila salía válida y se importaba así | 400 `formato` con la fila |
| Alta repetida que se cruza con la primera (P3) | Sin la cola por empresa recibía «ya existe» en lugar de su cuenta, y una prueba de PostgreSQL fallaba de vez en cuando | El alta vuelve a mirar la clave antes de rechazar el código |
| Contrato: PATCH (P3) | Decía «JSON o formulario» también para el PATCH | El PATCH va siempre en JSON; el formulario, solo en POST. Solo documentación |
| Contrato: sesión sin empresa activa (P3) | Decía que la única negativa que no es JSON es la de «sin sesión» | Segunda excepción documentada: GET → 302 a `/empresas/`; envíos → 403 sin `codigo`. Solo documentación |

Al corregir el del XLSX apareció otro de la misma familia, que ya estaba en `893f0a5` y no figuraba en la revisión: una
parte del ZIP que declara 1 KB y trae cientos de megas ocupaba esa memoria al abrir el libro (70 KB de archivo, 141 MB;
con 300 MB de relleno, 600 MB). Las partes se leen ahora a trozos y el lector abre una copia revisada, no el archivo
original.

**Para Codex, al conectar** (todo está en el contrato):

- El PATCH de una cuenta va siempre en JSON.
- Una respuesta redirigida o que no es JSON, y un 403 sin `codigo`, se tratan como «vuelve a cargar la página».
- La subida tiene tres rechazos más, cada uno con su texto en `error`: el CSV con las comillas mal cerradas y el XLSX
  con entidades XML (400 `formato`), y la tabla con demasiado texto (400 `archivo_grande`). No hay códigos nuevos.

**Dónde se apartó de la especificación del bloque:**

- Decisión 7 («plan vencido: lo decide el middleware; no se añade lógica propia»). La vista base repite la comprobación
  con la función que ya decide la licencia; no tiene regla propia. Un detalle de orden: un formulario con `action` de
  consulta y sin `empresa` recibe `sin_empresa` antes que `plan`. No guarda nada en ningún caso.
- Decisión 1 («sin sesión» como única excepción). `CompanyMiddleware` es de todo el proyecto y no se cambió: se
  documentó la segunda excepción.
- Límites de la importación. La especificación pedía 2 MB, 5 000 filas y un tope descomprimido; se añaden el tope de
  texto y el rechazo del `DOCTYPE`. El tope de texto puede rechazar un XLSX legítimo con muchas columnas de texto que
  no son del plan (más de 2 097 152 caracteres entre todas sus celdas): el aviso pide dejar solo las columnas del plan.
- Lectura estricta del CSV. Rechaza también el texto pegado después de cerrar unas comillas (`"Otros" ingresos`), que
  antes se leía sin ellas. No detecta la comilla suelta que otra comilla suelta cierra más abajo justo antes de un
  separador o de un fin de línea: eso es una celda de varias líneas bien formada.
- Un XLSX con una parte dañada o cifrada se rechaza aunque el lector no fuera a abrirla.

**Queda pendiente** (medido y sin corregir: no estaba entre los hallazgos confirmados):

- Un XLSX de 55 KB con 1,2 millones de cadenas compartidas diminutas cumple todos los topes (20 MB descomprimidos, sin
  `DOCTYPE`) y tardó 20 s en leerse en el servidor de desarrollo, que estaba cargado, con 124 MB más de memoria. Está
  acotado, pero es mucho para una subida. Bajar `MAX_DESCOMPRIMIDO` lo reduce en proporción (un plan de 5 000 cuentas
  ocupa menos de 1 MB abierto); falta decidir a cuánto.
- Los lotes en vista previa siguen sin caducar (ya estaba en «Sin decidir»). Con el tope de texto cada uno guarda como
  mucho lo que un CSV de 2 MB, pero no hay límite de lotes por empresa.
- `PlanMiddleware` sigue tomando por consulta un formulario con `action=search…`. Una ruta nueva de `/contabilidad/` o
  de `/tributario/` que acepte formularios y no use `ApiContable` tiene que comprobar la licencia por su cuenta, como
  el kardex.

**Pruebas de las correcciones.** Sobre `282f17f`, el código final de esa ronda (después solo hay documentación y una
aserción de prueba partida en dos líneas). Son 37 casos nuevos en `tests/test_capacidades.py` (7),
`tests/test_cuentas.py` (6),
`tests/test_cuentas_importacion.py` (23) y `tests/test_zz_cuentas_concurrencia_pg.py` (1); los de los defectos fallaban
antes del cambio y los tres de documentación fijan el comportamiento que el contrato describe ahora.

- `makemigrations --check --dry-run`: sin cambios.
- SQLite, los cuarenta archivos de contabilidad, tributario, complemento, planes, menú, roles, rutas, migraciones,
  auditoría y seguridad por filas: 775 aprobadas y 34 omitidas (las exclusivas de PostgreSQL), sin fallos.
- PostgreSQL con seguridad por filas, los seis archivos de pruebas nuevos del bloque y
  `tests/test_rls_modelos_de_empresa.py`: 344 aprobadas, sin fallos ni omitidas. Incluye las 19 de concurrencia de
  `tests/test_zz_cuentas_concurrencia_pg.py`, que era lo que faltaba repetir sobre el código final.
- Una sonda que no se entrega, en la misma sesión de PostgreSQL: 150 rondas de tres altas simultáneas con la misma clave
  y sin la cola dieron 150 creadas, 300 repetidas y ningún rechazo (la revisión había contado 23 rechazos).
- Los archivos de los hallazgos de memoria, leídos aparte con el código final: el XLSX con un millón de citas a una
  entidad (8 KB), 400 en 0,01 s; el de 5 000 filas por 40 columnas, 400 en 0,8 s; el de 300 MB detrás de una parte
  que declara 975 bytes, leído en 0,01 s. En ninguno sube la memoria.

No se repitieron la suite completa de SQLite ni la completa de PostgreSQL. Sin navegador: no hay pantallas nuevas.

Después de esta nota, la revisión contra la orden corrió sobre su copia de `84d07cc` la suite completa de SQLite: 2148
aprobadas y 79 omitidas, sin fallos (43 min con la máquina cargada).

### Segunda ronda de correcciones del bloque 1 (14/11/2026)

Vienen de la revisión de las correcciones, de la revisión contra la orden, del ensayo de migración con la versión
publicada atendiendo (sobre una copia), del recorrido en navegador y de una integración de prueba con
`fase/primera-entrega`. Todo en la misma rama, sin `push` y sin publicar. No se tocó ninguna plantilla, CSS ni JS, ni
quién entra al complemento, los precios o los planes. Hay una migración nueva, `contabilidad 0009`.

| Hallazgo | Qué pasaba | Qué se hizo |
|---|---|---|
| XLSX con una parte en bzip2 o lzma (P2) | `ZipFile` descomprime de una vez cada trozo leído de esas partes: un XLSX de 5 KB que declaraba 1 KB ocupaba cientos de megas, también en una parte que el lector nunca abre (`xl/media/…`, desde la primera ronda) | 400 `formato` antes de abrir la parte: un XLSX solo usa deflate o nada |
| Logo SVG dentro del XLSX (P3) | Su `DOCTYPE` estándar rechazaba el libro como «declaraciones» | La copia que recibe el lector lleva con su contenido solo las partes `.xml` y `.rels`, revisadas; las demás se leen (suma y cifrado) y su contenido no se copia (van vacías desde la verificación, abajo), así que el lector tampoco puede tomar por hoja una parte sin revisar |
| Borrar a quien creó cuentas en otra empresa (ensayo D1, P2) | La seguridad por filas limitaba a la empresa activa el UPDATE con el que Django anula `creada_por` y los demás: el borrado fallaba al confirmar con la membresía ya quitada | `contabilidad 0009`: `ON DELETE SET NULL` en la base para las cuatro claves de cuentas y lotes hacia el usuario |
| Borrar usuarios con el código anterior (ensayo D2 y D5, P2 y P3) | `e0f2902` no conoce estas tablas: con la base migrada, borrar a un autor fallaba siempre (200 con el error crudo, o 500 en `/plataforma/`) | La misma 0009. Borrar una empresa con plan de cuentas sigue sin poder hacerse (`PROTECT`, querido): queda en el plan de recuperación |
| Vuelta con tráfico, ida, `start_installation` anterior y corte del reinicio (ensayo D3, D4, D6 y D7) | Ver MIGRACIONES | Plan de recuperación del bloque en MIGRACIONES; sin cambio de código |
| CSRF (orden y navegador, P3) | Un envío sin `X-CSRFToken` recibe el 403 en HTML de Django, y el contrato decía que había solo dos excepciones | Tercera excepción en el contrato; una prueba la fija |
| JSON ilegible con la empresa dentro (navegador, P3) | 409 `sin_empresa`, y el contrato decía 400 `cuerpo` sin condición | Contrato; una prueba lo fija |
| C3: lote de otra empresa (orden, P3) | 404 `lote`; los cambios de C3 no lo decían frente al 409 de la propuesta | Contrato |
| Nota del bloque (orden, P3) | Sin hash del bloque cerrado, con el código final mal nombrado, sin «dependencia concreta» y sin tres archivos compartidos | Esta nota: «Hash», «Pruebas», «Archivos compartidos» y lo de abajo |
| Integración con primera entrega (P3) | Cabecera `X-FPA-Empresa`, orden de las vueltas y guarda de convivencia | Receta de abajo; la nota de vueltas, también en MIGRACIONES |
| Parón de las lecturas de `user_user` durante 0009 (verificación de la ronda, P3; `65cf28e`) | Mientras 0009 esperaba su `AccessExclusiveLock` sobre `user_user` (una sola espera de hasta 5 s), toda lectura nueva de `user_user` hacía cola: con otra transacción que solo lo había leído, cada petición con sesión se paraba hasta 5 s y, con una retención de más de 5 s, `migrate` fallaba. MIGRACIONES decía «milisegundos». 0004 y 0007 no paran lecturas | Intentos cortos: cada uno en su punto de guardado, con las tablas del plan primero y `user_user` el último, `lock_timeout` de 1 s y 2 s sin bloqueo entre intentos, hasta 8 (unos 22 s); agotados, falla sin cambiar nada con un mensaje que nombra la tabla y dice qué hacer. Peor caso en la migración, en MIGRACIONES («Por qué 0009» y punto 1 del plan) y aquí; el ensayo pendiente debe retener `user_user` |
| Hoja de gráfico con imagen en el XLSX (verificación, P3; regresión de `191a5c9`; `cd23065`) | Aun en solo lectura, el lector abre las imágenes del dibujo de una hoja de gráfico: la que faltaba en la copia daba `KeyError`, que no descarta como imagen ilegible, y era 400 `formato` para un plan que `84d07cc` aceptaba | Las partes que no son XML se siguen leyendo enteras y van vacías en la copia (su contenido no se copia nunca): la imagen se descarta y el plan se lee. Una hoja guardada como `xl/media/hoja.png` sigue siendo 400 `formato`: una parte vacía no es una hoja |
| Reparación de D6 con `migrate contabilidad 0005` (verificación, P3; `a934190`) | El plan de recuperación la daba por equivalente a `organizar_menu` + `sync_roles`, sin aviso: volver a 0005 deshace también 0007, borra todos los lotes y `cuenta.lote_id`, deja sin dueño sus archivos privados y toma los bloqueos de D3 | Punto 4 del plan: la única reparación es `organizar_menu`, `sync_roles` y `strip_platform_modules` del código nuevo, en ese orden, con cómo comprobarla; la vía de `migrate`, descartada (y, si alguna vez se usa, con la aplicación detenida y respaldo). El punto 2, la vuelta solo de la importación y el orden de vueltas con primera entrega dicen ahora qué borran |

**Dependencia concreta.**

- Para publicar el bloque, en este orden: (1) la suite completa de PostgreSQL sobre el commit final (el orquestador la
  corre sobre `6b7ccbf`; lo posterior solo toca `desplegar.sh`, una prueba de PostgreSQL y documentación, con sus
  pruebas en «Ensayo con 0009 y sus correcciones»); (2) la revisión de esta ronda; (3) la autorización de la
  propietaria. El ensayo con 0009 y la aplicación atendiendo ya se hizo, también con `user_user` retenido y con la
  vuelta del bloque con la aplicación detenida (MIGRACIONES, «Ensayo con 0009»). Sigue sin probar (MIGRACIONES, «No
  probado»): la versión nueva atendiendo durante 0009, que en un despliegue normal no pasa (0009 corre antes de
  activarla), y 0004 y 0007 con una escritura larga en `user_user` o `pos_company`, que esperarían lo que dure porque
  el `desplegar.sh` de `8a421b3` no pone `lock_timeout` a `migrate` (desde `72a68ee`, C2E-3, sí: como mucho 5 s por
  intento, hasta 3 intentos; MIGRACIONES, «No probado»): eso sí puede pasar al publicar, y lo acota hacerlo con poco
  tráfico. Publicar con poco tráfico y con la máquina sin otras suites (punto 1 del plan de recuperación y D7). Bloquea
  la publicación, no el desarrollo: los bloques siguientes pueden seguir sobre esta rama.
- Para usar C1, C2 y C3, ninguna dependencia funcional. Quién entra sigue la lista de revisión del complemento y el plan
  pagado, y abrirlo a más empresas depende de D9 (propietaria: impuestos, alcance multiempresa y condiciones de
  activación); mientras tanto, cerrado salvo la lista. El piloto NEXALLTI necesita su Excel real (lo trae el cliente) y
  la decisión de incluir su RUC en la lista (propietaria); mientras tanto, no está. D5 (contador) solo hace falta para
  ofrecer la plantilla Supercias; mientras tanto, cada empresa trae su plan por importación o por alta.
- Decisiones menores abiertas, que no bloquean conectar, con su valor provisional:

  | Decisión | Quién decide | Mientras tanto |
  |---|---|---|
  | Tope descomprimido del XLSX (`MAX_DESCOMPRIMIDO`): un XLSX de 55 KB con 1,2 millones de cadenas diminutas tarda 20 s | Claude, técnica; la propietaria si llega a rechazar archivos reales | 20 MB |
  | Cuánto se conservan los lotes en vista previa y sus archivos, y si hay un límite por empresa | Propietaria (retención de datos subidos) | No caducan ni se limitan |
  | Colgar cuentas de un grupo desactivado | Contador | Se permite |
  | Borrar usuarios con registros en tablas ya publicadas de otra empresa (ver «Pendiente») | Propietaria, con la propuesta de Claude | Como hoy en producción |
  | Recarga sin corte en `desplegar.sh` (ensayo D7) | Propietaria, con la propuesta de Claude | Se anuncia el corte y se publica con la máquina sin otras suites: en el ensayo con 0009, de 3,6 a 7,7 s sin servicio por cambio; un caso aislado de 46,9 s con la máquina saturada (carga 12 y un checkpoint de PostgreSQL), que no es el rango normal |
  | Intentos de 0009 (`ESPERA_POR_INTENTO`, `PAUSA`, `INTENTOS`) | Claude, técnica; el ensayo con 0009 no pidió cambiarlos | 1 s, 2 s y 8. Sin nadie que retenga `user_user`, lecturas paradas hasta 1,21 s en el ensayo: 0009 espera a las escrituras en curso de la aplicación (cientos de ms, como mucho 1 s por intento) y retiene `user_user` hasta confirmar (de 150 a 510 ms con el disco cargado). Con retención, hasta 1 s por intento, más esa confirmación en el que lo consigue, y unos 22 s en total como mucho |

**Receta de integración con `fase/primera-entrega`** (no se fusionó aquí):

- Migraciones: lo de «Choque conocido» en MIGRACIONES (una `tenancy 0013` pasa a `0014`, el orden de las vueltas si primera
  entrega se publica antes, y `DE_ESTA_ENTREGA` de `tests/test_convivencia_versiones.py` con `contabilidad 0004-0009` y
  la `tenancy` del bloque; `NO_NULAS_AGREGADAS` no cambia).
- Contrato: con esa rama, la cabecera `X-FPA-Empresa` (jQuery la manda sola, `static/js/functions.js`) también produce el
  409 `empresa_cambiada` en las rutas nuevas, en GET incluido, antes que `PlanMiddleware` y que la vista, con el mismo
  cuerpo que `?empresa=`. Al integrar hay que añadirla en las reglas comunes y en el puesto 1 del orden de las
  negativas, y aclarar en el puesto 3 que no sustituye a `empresa` del cuerpo: un envío con la cabecera correcta y sin
  `empresa` sigue recibiendo 409 `sin_empresa`. Aquí no se escribió porque en esta rama la cabecera no existe.

**Pendiente (no se corrigió en esta ronda):**

- Borrar desde una empresa a un usuario que, en otra, dejó registros en tablas ya publicadas con `SET_NULL` hacia él
  (movimientos manuales del kardex, cobros, adjuntos, proformas, puntos…) sigue fallando como en producción: la
  membresía se quita y el usuario queda sin ninguna, con el error crudo de PostgreSQL. No se aplicaron las dos salidas
  de código propuestas: con la baja y el borrado en una transacción común, una empresa no podría retirarle el acceso
  mientras tenga registros en otra; con `platform_scope`, el borrado alcanzaría en cascada filas de otras empresas
  (`pos.Client.user` y los puntos autorizados son `CASCADE`). La salida limpia es la misma regla de la base para esas
  claves, en un bloque propio con su ensayo, porque son tablas con datos. Con `fase/primera-entrega` se suman tres claves
  del mismo patrón, `SET_NULL` hacia el usuario sin regla en la base: `DocumentoImportado.ultima_consulta_por`,
  `BorradorFactura.creado_por` y `actualizado_por` (I5 del cierre del corte 1 del bloque 2; inferido, no reproducido).
- La vuelta en caliente sin interbloqueos (quitar primero las claves hacia `user_user` y `pos_company` en transacciones
  separadas en las vueltas de 0007 y 0004) y una ida que no bloquee escrituras (crear esas claves en migraciones cortas
  propias): no se cambiaron migraciones ya ensayadas; el plan de recuperación pide la vuelta con la aplicación detenida.
- Lo que ya estaba: `PlanMiddleware` sigue tomando por consulta un formulario con `action=search…`.

**Pruebas de esta ronda.** Sobre `47b166e`, el código final, con la máquina compartida y cargada (media de 4 a 6 con 6
núcleos). Son 11 casos nuevos: 6 en `tests/test_cuentas_importacion.py` (bzip2 y lzma en `xl/media` y en
`[Content_Types].xml` con un techo de memoria de 16 MB, el logo SVG y la hoja guardada como imagen), 4 en
`tests/test_cuentas.py` (las tres de `TestBorrarAlAutor`, solo PostgreSQL, y el JSON ilegible con la empresa dentro) y 1
en `tests/test_capacidades.py` (CSRF). Los de defectos fallaban antes del cambio: los seis del XLSX en SQLite y los tres
de `TestBorrarAlAutor` en PostgreSQL, con la misma restricción que el ensayo. Los dos de documentación fijan lo que el
código ya hacía y el contrato dice ahora.

- `makemigrations --check --dry-run`: sin cambios.
- SQLite, 38 archivos de contabilidad, tributario, complemento, capacidades, planes, menú, roles, rutas, migraciones,
  auditoría y seguridad por filas: 725 aprobadas y 37 omitidas (las exclusivas de PostgreSQL), sin fallos, en 21 min.
- PostgreSQL con seguridad por filas: `tests/test_cuentas.py`, `tests/test_cuentas_importacion.py` y
  `tests/test_rls_modelos_de_empresa.py`, 204 aprobadas, sin fallos ni omitidas.
- Una sonda que no se entrega, en PostgreSQL: dentro de una transacción, crear una clave hacia `user_user` toma
  `ShareRowExclusiveLock` sobre `user_user` y quitarla, `AccessExclusiveLock`. Es lo que cuenta MIGRACIONES para 0009.

**Pruebas de la verificación** (los tres P3 del final de la tabla, en `cd23065`, `a934190` y `65cf28e`, el código final),
con la máquina compartida y cargada (media de 4 a 9 con 6 núcleos):

- XLSX: `tests/test_cuentas_importacion.py::TestLectura::test_xlsx_con_una_hoja_de_grafico_con_imagen` (SQLite) daba 400
  `formato` sin el cambio y da 200 con las cinco filas con él; la de `hoja.png` comprueba además que esa parte llega vacía
  al lector y sigue dando 400 `formato`. `TestLectura`, 62 aprobadas (los 61 de antes y el nuevo).
- 0009: `tests/test_zz_cuentas_0009_bloqueo_pg.py` (PostgreSQL, transaccional y al final de la suite, marca `tiempos`
  registrada en `pytest.ini`) vuelve a 0008, deja las cuatro claves como las crea Django y retiene `user_user` desde otra
  conexión mientras una tercera lo lee sin parar. Con la 0009 anterior, en un árbol exportado aparte, fallan las dos:
  con la retención de 3,5 s, 0009 termina pero la lectura más lenta espera 3,59 s, toda la retención; con la larga,
  0009 se corta por `lock_timeout` a los 5 s con `OperationalError` en lugar del fallo limpio. Con la nueva (23:55 UTC,
  carga de 4): retenido 3,5 s desde el primer intento, 0009 termina a los 3,53 s con nombres y diferido intactos y la
  lectura más lenta espera 0,98 s (de 50); retenido hasta que se rinde (3 intentos en la prueba), falla a los 6,99 s con
  el mensaje («contabilidad 0009: en 3 intentos de 1 s no se consiguió el bloqueo de user_user, que retiene otra
  transacción. No se cambió nada: repite `migrate` (o el despliegue), mejor con poco tráfico.»), sin anotarse y con las
  claves como estaban, y la lectura más lenta espera 1,00 s (de 90).
- D6: solo documentación.
- `makemigrations --check --dry-run`: sin cambios.
- SQLite, `tests/test_cuentas_importacion.py`, `tests/test_cuentas.py`, `tests/test_migracion_vuelta_fase.py`,
  `tests/test_capacidades.py` y `tests/test_inicio_contable.py`: 302 aprobadas y 8 omitidas (las de PostgreSQL), sin
  fallos, en 632,6 s (23:10 a 23:21 UTC, carga de 8 a 9).
- PostgreSQL con seguridad por filas: `tests/test_cuentas.py`, `tests/test_rls_modelos_de_empresa.py` y
  `tests/test_zz_cuentas_0009_bloqueo_pg.py`, por ese orden: 87 aprobadas, sin fallos ni omitidas, en 327,3 s (23:53 a
  23:59 UTC, carga de 4).

Quedan para el orquestador la suite completa de PostgreSQL (con las de concurrencia y la nueva de 0009) y, antes de
publicar, el ensayo con 0009, que ahora tiene que incluir una transacción que retenga `user_user` (ver «Dependencia
concreta»). El ensayo se hizo después: ver la sección siguiente.

### Ensayo con 0009 y sus correcciones (15/11/2026)

El ensayo con 0009 y la aplicación atendiendo, sobre copias del volcado diario, ya se hizo: las cifras están en
MIGRACIONES («Ensayo con 0009»), y lo que demostró, en «Probado». Del ensayo y de su revisión salieron un P2 y dos P3, más
un defecto que apareció al probar el P2. Todo va en la misma rama, sin `push` y sin publicar. No se tocó el código de la
aplicación ni sus migraciones (sigue en `65cf28e`), ni ninguna plantilla, CSS ni JS, ni quién entra al complemento, los
precios o los planes.

| Hallazgo | Qué pasaba | Qué se hizo |
|---|---|---|
| Carpeta del despliegue fallido (ensayo 0009-B y revisión, P2; `4f9987f`) | Tras un despliegue que falla en `migrate` (0009 agota sus intentos, por diseño) o en la salud, la carpeta de esa versión se quedaba en releases/. `--revertir`, que elige por fecha la más reciente que no es `current`, la activaba (el mismo `6b7ccbf`) y, repetido, alternaba entre las dos de `6b7ccbf` sin volver a `e0f2902`; y la limpieza (se conservan 5) la contaba. Contradecía los puntos 1 y 3 del plan de recuperación | `desplegar.sh` la borra al salir (`trap` de `EXIT`, puesto en cuanto existe `REL`, así que no se dispara en `--revertir`) si `current` no quedó en ella. Mira el estado final de `current`, no si la versión llegó a activarse; compara rutas resueltas (con la comparación literal propuesta en la revisión, una `BASE` detrás de un enlace borraba la versión recién activada) y sin un `current` válido no borra nada. El código de salida no cambia. No había otro `trap` en el script |
| `current` apuntando a sí mismo (apareció al probar lo anterior en la primera instalación; `d548b18`) | Sin `current`, `readlink -f` devuelve la ruta de `current`; si la salud fallaba, la vuelta «a la anterior» la activaba y `current` quedaba como un enlace a sí mismo | `readlink -e`: sin `current`, no hay vuelta, como dice el script |
| La prueba de 0009 y las migraciones posteriores (revisión, P3; `41856a2`) | El fixture de `tests/test_zz_cuentas_0009_bloqueo_pg.py` vuelve a 0008, lo que deshace también lo que dependa de 0009, y al terminar solo reaplicaba hasta 0009: las del bloque 2, cuando se integren, quedarían sin aplicar para el resto de la suite | Al terminar migra a las hojas del grafo, como `tests/test_zzz_vigencias_migraciones.py`, y sigue comprobando que las cuatro claves quedan con `SET NULL` y diferidas |
| Parón de las lecturas de `user_user` sin retención (ensayo, P3; documentación) | MIGRACIONES («Por qué 0009», «Peor caso de 0009», punto 1 del plan) y esta nota decían «milisegundos» o «1 s más los milisegundos del cambio» | Medido: 0009 espera a las escrituras en curso de la propia aplicación (cientos de ms; como mucho 1 s por intento) y retiene `user_user` hasta confirmar (de 150 a 510 ms con el disco cargado); lecturas paradas hasta 1,21 s. Texto ajustado; `ESPERA_POR_INTENTO` sigue en 1 s |
| Notas del ensayo (documentación) | El ensayo con 0009 figuraba como pendiente | MIGRACIONES: «Ensayo con 0009», «Probado», «No probado» con lo que de verdad falta, los residuos de `Permission` y `ContentType` en la vuelta y el caso aislado de 46,9 s en D7; aquí, «Hash», «Pruebas», «Dependencia concreta», «Archivos compartidos» y las decisiones menores |

**Verificación de estas correcciones (15/11/2026).** Un verificador independiente leyó el script entero, simuló todos
sus caminos y confirmó lo de arriba. Encontró un P3: el `trap` de `EXIT` borraba la carpeta con `rm -rf` aunque un
proceso siguiera corriendo dentro: (a) un `kill`/`pkill -f desplegar.sh` al bash del script ejecuta el `trap` en el
acto, sin esperar a `migrate` (que puede estar esperando un bloqueo) ni a `collectstatic --clear` (que ya vació el
`STATIC_ROOT` compartido); (b) un temporizador que arrancó desde `current` durante la ventana de salud y después se
vuelve a la anterior. Arreglo: `trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM` justo después del de
`EXIT` (con la señal atrapada, bash espera a que termine la orden en curso y solo entonces sale y limpia), y, antes de
borrar, si algún proceso tiene su carpeta de trabajo dentro (`/proc/*/cwd`), la carpeta no se borra: se aparta como
`releases/.no-activa-<nombre>`, que ni `--revertir` ni la limpieza ven, y se avisa de borrarla cuando termine. Dos
pruebas nuevas en `tests/test_desplegar_releases.py`: SIGTERM solo al bash durante un `migrate` lento (sale con 143,
`migrate` termina con su carpeta todavía en su sitio y después se borra; la publicada sigue activa) y un proceso que se
queda dentro (la carpeta se aparta sin borrarse, `--revertir` vuelve a la publicada). Con el script anterior fallan las
dos (`2 failed`); con el arreglo, el archivo entero: 8 aprobadas.

**Visto al leer `desplegar.sh` entero, sin corregir** (no estaba en la orden; la guarda nueva no cambia nada de esto):

- `--revertir` compara la ruta resuelta de `current` con las de `ls`, sin resolver: con `BASE` detrás de un enlace, no
  excluiría la versión activa. En la máquina, `/opt`, `/opt/facturaporaqui` y `/opt/facturaporaqui/pruebas` son
  carpetas, no enlaces.
- Con una sola versión, `--revertir` sale con 1 sin escribir «No hay versión anterior» (`grep` sin coincidencias y
  `pipefail`). No cambia nada.
- Si `systemctl restart` devuelve error justo después de activar la versión nueva, `set -e` corta el script antes de
  la salud y de la vuelta a la anterior: `current` queda en la nueva (y la guarda la conserva, porque es la activa).
- El texto de la migración 0009 dice que las lecturas se paran «como mucho 1 s por intento», sin la retención hasta
  confirmar; no se tocó para no cambiar el código final. MIGRACIONES tiene la medida.

**Pruebas de estas correcciones.**

- `tests/test_desplegar_releases.py` (nueva, SQLite). Copia el script real a `tmp_path` y solo cambia sus rutas fijas:
  `BASE`, `ENVF` y `RESPALDOS`, y además `CRED_DIR` (para que la primera instalación no escriba en la carpeta real de
  credenciales) y `UV` (para no instalar dependencias). Simula en `PATH` systemctl, journalctl, curl, pg_dump, runuser,
  uv, chown, install con dueño, sleep y la fecha que nombra cada carpeta; el `manage.py` de cada versión falla en
  `migrate` cuando se le pide. Se salta sin bash o git (o fuera de Linux). Seis casos: B (`migrate` falla dos veces: la
  carpeta no se queda, la publicada sigue activa y atendiendo, la repetición sale bien y `--revertir` vuelve a la
  publicada), C (cinco fallos y uno bueno: la anterior sobrevive a la limpieza y `--revertir` vuelve a ella), F (salud
  fallida: vuelve a la publicada, sale con 1, borra la nueva y `--revertir` va a la anterior), primera instalación con la
  salud fallida (conserva su versión y `current` apunta a ella), primera instalación que falla en `migrate` (no borra
  nada) y despliegue bueno con `BASE` detrás de un enlace. Con el `desplegar.sh` de `6b7ccbf` fallan B, C, F y la de
  primera instalación con la salud fallida (esta, por el `current` en bucle); con la guarda de comparación literal falla
  la del enlace; con `4f9987f` pasan todas menos la de primera instalación con la salud fallida, que pasa con `d548b18`.
  Los códigos de salida se conservan: 1 si falla, 0 si va bien.
- F1, en dos copias exportadas (`d548b18` y `41856a2`) con una `contabilidad 0010` ficticia sobre 0009 y una
  comprobación antes y otra después de `tests/test_zz_cuentas_0009_bloqueo_pg.py` de que
  `migration_plan(leaf_nodes())` queda vacío: con el fixture anterior, después queda pendiente
  `contabilidad.0010_ficticia_demo` (1 fallida y 3 aprobadas); con el nuevo, vacío antes y después (4 aprobadas). Las
  copias se borraron al terminar.
- `makemigrations --check --dry-run` (sobre `41856a2`): sin cambios.
- SQLite, `tests/test_desplegar_releases.py` y `tests/test_migracion_vuelta_fase.py`: 9 aprobadas, sin fallos, en
  437,4 s (02:10 a 02:18 UTC, carga de 5,5 a 7,9).
- PostgreSQL con seguridad por filas, `tests/test_zz_cuentas_0009_bloqueo_pg.py` seguido de
  `tests/test_zz_cuentas_concurrencia_pg.py`, en una sola orden: 21 aprobadas, sin fallos ni omitidas, en 1764,8 s
  (04:03 a 04:32 UTC, carga de 5,7). 0009 retenida 3,5 s: bien a los 3,64 s del primer intento, con la lectura más lenta
  en 0,96 s (de 55); retenida hasta rendirse: falla a los 7,01 s con el mensaje, con la lectura más lenta en 0,98 s (de
  90).
- Registros, fuera del repositorio: `contable/registros/bloque1-e1b-*.log`. En la máquina solo se miró, sin tocar nada,
  que `/opt/facturaporaqui/pruebas` no va por un enlace.

## 14/11/2026 — Claude: bloque 2 del cierre contable, corte 1 (libro diario mínimo e inicio contable con apertura hasta confirmar), sin publicar

Rama `fase/contable-2-apertura` sobre el bloque 1 (`fase/contable-1-cuentas`, `84d07cc`), sin `push` y sin publicar.
Código final al construirlo, `a5bedf4`. El 15/11/2026 se le unió el bloque 1 final (`8a421b3`) sin
rebase y las migraciones de contabilidad de este corte pasaron de `0009`–`0014` a `0010`–`0015`: ver «Unión con el bloque
1 final», al final de esta nota, que dice también el código final de la rama unida; las correcciones del cierre quedaron
en `72a68ee`, y con la que dejó la verificación del cierre el código final del corte es **`7a5c567`** («Cierre del corte
1 (15/11/2026)», al final de esta nota). Es el punto 2 de `ORDEN-CIERRE-CONTABLE-TRIBUTARIO.md`, Partes A
y B de `contable/bloque-2-especificacion.md` (aceptaciones 1, 2, 7, 8 y 10 de C6-A). No se tocó ninguna plantilla, CSS ni
JS, no hay páginas ni entradas de menú nuevas y no cambió quién entra al complemento, ni precios, ni planes.

- Contrato definitivo de lo que construye este corte, con peticiones y respuestas reales:
  [CONTRATO-APERTURA-CONTABLE.md](CONTRATO-APERTURA-CONTABLE.md), sección 6.
- Lo que cambia en lo que ya existía (reglas comunes, capacidades, C1, C2, C3 y C6):
  [CONTRATO-CONTABLE-V9.md](CONTRATO-CONTABLE-V9.md).
- Las siete migraciones (ocho desde el cierre, con `contabilidad 0016`), su vuelta y la recuperación de solo código:
  [MIGRACIONES-FASE-CONTABLE.md](MIGRACIONES-FASE-CONTABLE.md), nota del 14/11 del bloque 2.

**Rutas que Codex puede conectar** cuando el bloque se publique. Todas son API JSON bajo `/contabilidad/api/`, detrás del
complemento como el resto de `/contabilidad/`.

| Ruta | Para qué | Permiso |
|---|---|---|
| `GET diario/` · `GET diario/<id>/` | el libro diario por rango (sin fechas, el mes en curso) y un asiento | `view_asiento` |
| `GET integridad/` | las siete comprobaciones del libro de un año (sin `anio`, el año en curso) | `view_asiento` |
| `POST cuentas/clasificar/` | clase de una cuenta y de sus descendientes sin clase | `change_cuenta` |
| `GET` y `POST apertura/` | estado del inicio y de la apertura · configurar el inicio y crear el borrador | `view_apertura` · `add_apertura` |
| `GET` y `PATCH apertura/<id>/` | detalle con archivos e historia · encabezado del borrador | `view_apertura` · `add_apertura` |
| `POST apertura/<id>/importar/` · `GET apertura/importar/<lote>/` | subir el balance (CSV o XLSX) con vista previa · recargarla | `add_apertura` · `view_apertura` |
| `POST apertura/<id>/mapear/` · `GET apertura/<id>/lineas/` | fijar las líneas (desde el lote o a mano) · listarlas, paginadas | `add_apertura` · `view_apertura` |
| `POST apertura/<id>/respaldos/` · `GET apertura/respaldos/<id>/descargar/` · `POST apertura/respaldos/<id>/anular/` | respaldos (PDF, JPG, PNG, XLSX, CSV) | `add_apertura` · `view_apertura` · `add_apertura` |
| `POST apertura/<id>/validar/` · `enviar/` · `descartar/` | revisar sin escribir · a revisión · descartar | `add_apertura` |
| `POST apertura/<id>/devolver/` · `confirmar/` | a borrador con motivo · confirmar con el asiento inicial | `change_confirmacion_apertura` |

Ver: Propietario, Administrador, Contador y Consulta. Preparar, devolver y confirmar: Propietario, Administrador y Contador.
Vendedor y Cliente, nada. Sin página nueva: los permisos cuelgan del módulo «Kardex por producto».

**Valores y claves nuevas** (todo aditivo; ninguna clave que ya existía cambió):

- `GET /contabilidad/api/capacidades/`: cada función trae `avisos` (`[{codigo, texto, cantidad, url, recurso, decision}]`);
  funciones nuevas `cartera_inicial` e `historico` (pendientes, del corte 2); `apertura` (`ver`, `preparar`, `confirmar`)
  y `diario_mayor` (`ver`) pasan a disponibles; `apertura` exige `plan_cuentas_vacio` y avisa `cuentas_sin_clase`,
  `cuentas_sin_auxiliar`, `auxiliares_incompletos` y `vinculos_rotos`.
- `GET /contabilidad/api/inicio/`: `etapas.apertura.estado` añade `sin_configurar`, `pendiente`, `en_revision` y
  `confirmada`, con `fecha` = corte.
- Cuentas (C2): `clase` (`""`, `activo`, `pasivo`, `patrimonio`, `ingreso`, `costo`, `gasto`) y `auxiliar` (`""`,
  `cliente`, `proveedor`, `inventario`, `banco`, `activo`, `tributario`) en cada cuenta y en el PATCH; 409
  `ejercicio_cerrado`, `apertura_confirmada` y `cuenta_con_detalle` al reclasificar. Importación (C3): columna opcional
  «clase».
- Apertura: estados `borrador`, `en_revision`, `confirmada` y `descartada` (`sustituida` y `reversada` llegan con el
  corte 2); fuente `inicio_actividades` con `sin_saldos: true` para la empresa que empieza sin saldos (se confirma sin
  asiento); `no_aplica` en la cobertura solo por declaración (`ambitos_no_aplican`, con nota); `sin_cobertura` por mes.
- En toda respuesta de reporte o cobertura: `causas_detalle` con códigos estables, además de `provisional` y `causas`. En
  todo recurso sin página: `"url": null` y `"recurso": {"tipo", "id", "api"}` (respaldos, lotes, la apertura).
- Errores: 404 `{"codigo": "no_existe"}`; 409 `{"codigo": "estado", "estado", "permitidos"}`; errores de listas por
  posición (`"lineas.0.debe"`). Desde el cierre (`72a68ee`): 409 `reintentar` en las rutas nuevas (las de
  `ApiContable`; no en las del kardex ni del inventario), los bloqueos `cuenta_no_aplica` e `importe_total_excedido` y
  el error de campo «Quita los caracteres de control…»; desde `7a5c567`, también en el código y el rubro de las filas de
  un lote («Cierre del corte 1», abajo).

**Archivos compartidos que se tocaron** (fuera de `core/contabilidad/`):

- `core/security/menu.py`: solo la tupla de codenames del módulo «Kardex por producto», que suma los seis del bloque. El
  nombre, el orden, el icono y lo que muestra el menú no cambian.
- `core/tenancy/roles.py`: `ACCOUNTANT_WRITE` suma `add_apertura`, `change_confirmacion_apertura`,
  `add_aplicacionauxiliar` y `change_aplicacionauxiliar`. Ningún permiso de compras ni de importación.
- `core/tenancy/models.py`: 25 acciones en `AuditLog.ACTIONS` (también las del corte 2), con `tenancy/0014`.
- Del bloque 1, dentro de `core/contabilidad/`: `cuentas.py` (clase, auxiliar, clasificar, `tiene_movimientos`),
  `importar_cuentas.py` (columna «clase»), `capacidades.py` (campo `avisos`, las funciones del bloque), `inicio.py` (etapa
  de la apertura), `models.py` (dos líneas que importan los modelos del bloque) y `urls.py`.
- Pruebas compartidas con aserciones exactas que se ampliaron: `tests/test_kardex.py`, `tests/test_adjuntos.py`,
  `tests/test_capacidades.py`, `tests/test_inicio_contable.py`, `tests/test_cuentas.py`,
  `tests/test_cuentas_importacion.py`, `tests/test_rutas.py`, `tests/test_complemento_contable.py` y
  `tests/test_migracion_vuelta_fase.py`.
- **No** se tocaron `core/tenancy/pestanas.py`, `PlanMiddleware`, `CompanyMiddleware`, `core/suscripciones/`,
  `core/importacion/` ni `core/contabilidad/servicios.py` (el prefijo reservado del kardex y la guarda de la importación
  son del corte 2).

**Al conectar, tener en cuenta:**

- `empresa` va en la consulta (`?empresa=<id>`) también en los envíos JSON, y puede repetirse en el cuerpo. El PATCH va
  siempre en JSON; la importación y los respaldos, en multipart.
- La apertura se prepara en este orden: crear (configura el inicio) → importar y mapear, o mapear a mano → validar →
  enviar → (devolver) → confirmar. Mapear envía el conjunto completo de líneas: las que no vienen se retiran (no se
  borran) y los ids de las que siguen no cambian.
- **Confirmar en este corte pide aceptar como incompleta cada línea cuya cuenta declara auxiliar**: todavía no hay
  auxiliares. `incompletos_aceptados` tiene que ser exactamente el conjunto de los `linea_id` de las advertencias
  `auxiliar_incompleto` de validar; si no, 409 `auxiliar_incompleto` con las que faltan (`lineas`, siempre, aunque esté
  vacía) y las que sobran (`sobran`, **solo si hay alguna**), arriba y en su entrada de `bloqueos` (C6-A §6.6, confirmar).
  Mientras la apertura se prepara, «cuya cuenta declara auxiliar» es el auxiliar que la cuenta declara ahora (desde el
  cierre).
- Una diferencia, una cuenta de grupo o un importe pendiente se corrigen en la fuente: el servidor nunca añade una línea
  de cuadre. La diferencia la calcula el servidor (`debe − haber`, con signo).
- El diario de cualquier rango posterior al corte sale `provisional: true` con `motor_pendiente` aunque la apertura esté
  confirmada: mostrarlo así, no como completo.
- Las capacidades `sustituir`, `ajustar`, `reversar` y `cobrar` de la apertura son siempre `false` hasta el corte 2: sus
  botones no tienen ruta todavía.
- La descarga del respaldo va siempre como adjunto, con las cabeceras de aislamiento de los comprobantes.
- `GET apertura/` lleva `acceso` (el objeto entero de capacidades), como el inicio.
- `GET apertura/<id>/lineas/` y la respuesta de mapear traen también las líneas retiradas (`retirada: true`, importes en
  `null`) y `paginacion.total` las cuenta: la pantalla las filtra por `retirada` (C6-A §6.6).
- Desde el cierre, cualquier ruta nueva de `/contabilidad/api/` (no las del kardex ni del inventario) puede responder 409
  `reintentar` (la base abortó por un cruce con otra transacción): se muestra `error` y se deja repetir el mismo envío
  con la misma `clave` y la misma `version` (C6-A §6.1).

**Dependencia concreta del corte** (qué falta · de quién depende · qué bloquea · cómo queda mientras tanto). Ninguna fila
bloquea el corte: cada una bloquea, como mucho, su regla o su activación.

| Qué falta | De quién depende | Qué bloquea | Cómo queda mientras tanto |
|---|---|---|---|
| Integración con `fase/primera-entrega` (no se hizo rebase ni fusión) | Orquestador, tras la revisión de esa rama | Publicar el bloque | Choca la numeración: esa rama trae `tenancy 0013` (aquí `0013` es del bloque 1 y `0014` de este corte) e `importacion 0008-0009`; se suman el conteo (`56` desde el cierre; `55` desde la unión con el bloque 1), `sin_diseno` y `BLOQUE_2` de `tests/test_migracion_vuelta_fase.py` y lo que traiga en `tests/test_convivencia_versiones.py`. Repasar los creadores y estados de `Sale` que añade (borrador de factura, conversión de proforma) antes del motor del bloque 3. Este contrato se verificó contra `a5bedf4`, no contra la rama integrada. **Al cierre (15/11/2026):** ensayada en un worktree desechable sobre `e0d7c38`, sin fallos; la receta, ya con 0016 (19 sin publicar, conteo **60**, `DE_ESTA_ENTREGA` 19, tenancy en fila 0013–0015, la importación por nombre de `tests/test_esquema_contable.py`, 11 pruebas de convivencia), está en MIGRACIONES-FASE-CONTABLE.md, «Receta de integración con `fase/primera-entrega`». **No se hace hasta que la propietaria apruebe el PR #1.** El conteo de esta rama sola es **56**. Qué se verificó del contrato y contra qué código: cabecera de C6-A |
| Integración con el cierre del bloque 1 (`wt-contable`) | Orquestador | Publicar el bloque | **Hecha el 15/11/2026** sobre `8a421b3` («Unión con el bloque 1 final», abajo). Se preveía: `contabilidad 0009` (allí `0009_anular_autores_en_la_base`, aquí `0009_clases_de_cuenta`: una pasa a la siguiente libre y las de este corte van detrás; quedan de `0010` a `0015`), `capacidades.py` (campo `avisos`, acción `confirmar` de `apertura`), `cuentas.py`, `importar_cuentas.py`, `tests/test_cuentas*.py` y toda aserción exacta nueva de una función de capacidades (le falta `'avisos': []`) |
| Ensayo con la versión publicada atendiendo y recorrido de las rutas en navegador (decisiones 18 y 19) | Orquestador, al cerrar el corte | Dar el corte por publicable | No hecho aquí. El código está preparado: toda columna nueva en una tabla existente lleva `db_default`, ninguna restricción va hacia tablas de la operación y las ocho migraciones (siete hasta el cierre) son reversibles; el ensayo debe comprobar que el rol de la aplicación crea las seis funciones de `contabilidad 0014` (`0013` antes de la unión con el bloque 1). **Hechos en el cierre (15/11/2026), sobre `6efad50`:** el ensayo (277 peticiones sin fallos durante `migrate`, 0 esperas de ventas, cobros y compras, la vuelta de solo código sin pérdidas, y el rol de la aplicación creó las seis funciones) y el navegador (36 de 37 casos bien; el que falló, D1, corregido). Encontraron C2E-1 a C2E-4 y D1 a D3 («Cierre del corte 1»). **Ensayo repetido sobre `72a68ee`** (0016 y el `desplegar.sh` nuevo; `7a5c567` no toca migraciones ni despliegue) el 15/11/2026: 285 peticiones durante `migrate`, ninguna fallida, 0 esperas de ventas, cobros y compras, 0011 y 0012 sin bloqueos sobre tablas existentes, 0016 de 0,10 a 0,49 s con el bloqueo tomado y el reintento de `desplegar.sh` probado con `pos_company` retenida: C2E-1 resuelto, C2E-3 probado con tráfico, C2E-2 sigue (MIGRACIONES, «Ensayo repetido sobre `72a68ee`»). El navegador no se repitió sobre el código corregido |
| Pantallas de apertura y diario | Codex (y revisión de la propietaria, C6-A §9) | Uso por personas; el recorrido de **pantallas** en navegador, que se repite cuando se conecten | Rutas probadas por API; nada en el menú |
| Saldos reales de cada empresa y quién los revisa | Contador de la empresa | Confirmar **su** apertura | Importes desconocidos en `null` (`importe_pendiente`); reportes provisionales con `apertura_sin_confirmar` |
| Clase y auxiliar de cada cuenta | Contador de la empresa | Confirmar una apertura con cuentas sin clase (`cuenta_sin_clase`); que un ámbito tenga cobertura | Avisos `cuentas_sin_clase` y `cuentas_sin_auxiliar`; nunca se deducen del código |
| Ámbitos que no aplican | Contador de la empresa | Que ese ámbito figure `no_aplica` | `pendiente` con `sin_cuenta_declarada` |
| Auxiliares (detalle de clientes, proveedores, inventario, bancos, activos y tributario) | Claude, corte 2; después el contador | Cobertura de esos ámbitos; cobrar un documento concreto | Las líneas con detalle se aceptan como incompletas al confirmar; cobertura de contabilidad `parcial` |
| Cobros, pagos y descargos sobre saldos iniciales; ajuste, sustitución y reverso de la apertura; documentos históricos y la guarda de la importación | Claude, corte 2 (aceptaciones 3, 4, 5, 6 —la reconstrucción— y 9) | Esas funciones | `cartera_inicial` e `historico` en `PENDIENTE` y sin ruta; sus tablas existen vacías; capacidades de la apertura en `false` |
| Casilla `confirmar_anterior_al_corte` en la ficha, el lote y su JS | Codex | Encender `guarda_importacion` (corte 2) | Guarda apagada (`guarda_importacion: false`); la importación se comporta como hoy |
| Costo inicial y modo de inventario | Contador de la empresa | El saldo inicial del kardex (corte 2) | `inventario_modo` se guarda; confirmar no escribe en el kardex en ningún modo |
| Saldos tributarios anteriores | Contador de la empresa | Arrastres del 104 (bloque 5) | `saldos_anteriores: null` |
| Quién confirma | Propietaria (reparto por rol) | Nada: hoy Propietario, Administrador y Contador | Cambiarlo es quitar o añadir el codename en `ACCOUNTANT_WRITE` |
| Plantilla Supercias (D5), perfiles de banco (D6) y matriz de reglas (D7) | Contador y propietaria | Solo ofrecer una plantilla o activar su regla | No hay funciones propias `plantilla_supercias`, `perfiles_de_banco` ni `plantilla_de_reglas` en el registro todavía (las añadirá el bloque que las use); hoy D5 y D7 figuran como decisión en el texto de `estados_financieros` y `asientos` |
| Contabilización de la operación diaria | Bloque 3 | Que un reporte posterior al corte deje de ser provisional | Causa `motor_pendiente` |
| Cierre del ejercicio del corte (31/12 con resultados) | Bloque 6 | Los estados del año siguiente al corte | Advertencia `ejercicio_sin_cerrar`; la causa `ejercicio_anterior_sin_cerrar` es del bloque 6 |
| Mover el lector tabular de `importar_cuentas.py` a `lectura_tabular.py` | Claude, al integrar con el cierre del bloque 1 | Nada | **Hecho en la unión con el bloque 1** (abajo): el código del lector vive en `lectura_tabular.py` y `importar_cuentas.leer` lo llama con los textos de C3 |
| `core/adjuntos/archivos._comprobar_imagen`: un PNG dañado da 500 en los comprobantes de pago y las capturas (lo que H1 corrigió en los respaldos de la apertura) — del cierre | Propietaria y orquestador: entrega aparte (código publicado en `e0f2902` y compartido) | Nada del corte | Los respaldos de la apertura responden 400 `errores.archivo`; las rutas publicadas siguen con el 500 |
| Qué hacer si el auxiliar de una cuenta cambia después de confirmar la apertura — del cierre | Claude, corte 2 (Partes C y E) | Colgar auxiliares de esa línea | La línea confirmada conserva el `detalle` fijado al confirmar; la cuenta declara otro |
| Rechazos confirmados del SRI de primera entrega en los documentos históricos (I3) — del cierre | Claude, corte 2 (Parte F), con primera entrega integrada | `historico.destinar` sobre esos documentos | Nota en la Parte F de la especificación |
| Controles C0 en las celdas de un CSV del lote — del cierre | Claude | Nada | **Corregido en `7a5c567`** (DOC44-2 de la verificación del cierre): un control en el código o el rubro de una fila deja la fila en `error` y mapear desde ese lote responde 400 con `filas.<n>.codigo` / `filas.<n>.rubro` (C6-A §6.1, «Textos libres», e importar). `lectura_tabular` no cambió: los controles que no son NUL en las demás celdas (columnas no elegidas, encabezados) se guardan en el lote (los encabezados y las cinco primeras filas salen en `encabezados` y `muestra`), pero no llegan a la línea ni al asiento |
| Publicar sin tráfico, o aceptar por escrito la excepción a la decisión 18a (C2E-2, bloque 1) — del cierre | **Propietaria** | Publicar el bloque con tráfico | En el ensayo repetido, durante 0009 un cobro y un movimiento del kardex esperaron unos 0,4–0,5 s por `user_user`; si 0004 o 0007 esperan un bloqueo, hasta 5 s por intento. Recomendación: publicar sin tráfico (MIGRACIONES, plan del bloque 1, punto 1) |
| Que `desplegar.sh` repita también cuando 0009 o 0016 se rinden con su `RuntimeError` — del cierre | Propietaria, si lo quiere (decisión aparte) | Nada | Sale con error, `current` sigue en la versión anterior y el despliegue se repite a mano cuando la otra transacción suelta el bloqueo |
| La medida de 0016 con la máquina tranquila y la limpieza de la base y el rol de medida del corrector — del cierre | Orquestador | Nada | Sin hacer; el guion de la medida está en MIGRACIONES (C2E-1) |
| Inmutabilidad del libro frente al DDL del rol dueño de las tablas (C2E-4) — del cierre | **Propietaria** e infraestructura | Que «imposible» valga también frente al dueño de las tablas | Límite escrito en MIGRACIONES; `verificar` detecta un libro alterado |
| Borrar a un usuario con registros en otra empresa, con las tres claves que suma primera entrega (I5) — del cierre | El bloque propio de ese pendiente, con su ensayo (la propietaria decide cuándo) | Ese borrado | Falla como en producción |

**Dónde se apartó de la especificación** (lo que afecta a la interfaz; el detalle está en los commits):

- Con el complemento cerrado o el plan vencido, un envío para otra empresa con `empresa` solo en el cuerpo JSON recibe
  409 `empresa_cambiada`, no el 403 de licencia: manda el código real del bloque 1 (`pestanas.py`), que no se tocó.
- `auxiliar_incompleto` es una advertencia por línea en validar y enviar, y un bloqueo solo al confirmar: si fuera bloqueo
  al enviar, ninguna apertura con una cuenta de detalle podría enviarse en este corte, que no tiene auxiliares.
- Bloqueo nuevo `sin_saldos_con_lineas`: una apertura que declara que la empresa empieza sin saldos y tiene líneas.
- El 404 de `cuentas/clasificar/` lleva el código del bloque 1 (`cuenta`), no `no_existe`.
- Validar trae, en cada entrada de `reportes`, `desde` y `hasta`; el 409 de enviar, el cuerpo entero de validar.
- Campos añadidos a las formas de la especificación: en la apertura `creado_por`, `creado_en` y `motivo`; en la línea
  `codigo_origen`; en el lote `apertura_id`, `tamano`, `decisiones`, `muestra`, `subido_por/en` y `aplicado_por/en`; en
  `archivos`, `clase` (`importacion` o `respaldo`); en el asiento, `motivo`.

**Queda para el corte 2:** las rutas de las Partes C a F (lista en C6-A §6.3); `auxiliar_duplica_operativo`,
`saldo_inicial_posterior` y las advertencias `vinculo_no_concilia`, `kardex_difiere`, `stock_no_concilia` y
`un_solo_almacen` en validar; el evento `vinculo_roto` de la primera detección; los pasos de sustitución y de kardex de
confirmar; quitar `sustituir`, `ajustar`, `reversar` y `cobrar` de las capacidades sin construir al publicar sus rutas;
pasar `cartera_inicial` e `historico` a disponibles; la cobertura por mes con sus hechos (`cobertura.hechos`) y su
declaración (`POST apertura/cobertura/`). Valores que llegan con él: `otro_descargo` (descargo de un saldo inicial que no es
tesorería), `sustituida` y `reversada`. Para Codex, de cara a la guarda de la importación: una compra nace por tres caminos
(`/pos/purchase/add/`, completar un recibo en `/adjuntos/capturas/` y la importación) y la guarda solo estará en el
tercero; antes de encenderla en una empresa hay que publicar la casilla `confirmar_anterior_al_corte` en la ficha, el lote
y su JS. Los otros dos caminos no se bloquean: lo anterior al corte quedará como excepción visible (bloques 3 y 4).

**Pruebas.** Sobre `a5bedf4`, el código final al construirlo.

- `makemigrations --check --dry-run`: sin cambios. `sqlmigrate` de las siete: ninguna clave foránea hacia tablas de la
  operación ni hacia el usuario.
- SQLite, la suite completa del worktree (en `2de96bb`, con el mismo código): **2557 aprobadas y 143 omitidas** (las
  exclusivas de PostgreSQL), sin fallos, en 45 min. Antes del cierre, sobre `d23b109`: 2556 y 143, sin fallos.
- PostgreSQL con seguridad por filas y disparadores, 21 archivos: los diez nuevos del bloque (`test_esquema_contable`,
  `test_convivencia_versiones`, `test_rls_libro_apertura`, `test_zz_libro_inmutable_pg`, `test_diario`,
  `test_zz_diario_concurrencia_pg`, `test_apertura_preparar`, `test_apertura_importar`, `test_apertura` y
  `test_zz_apertura_concurrencia_pg`, 472 casos) y los que el bloque tocó o que vigilan registros (`test_capacidades`,
  `test_complemento_contable`, `test_cuentas`, `test_cuentas_importacion`, `test_inicio_contable`, `test_kardex`,
  `test_rutas`, `test_adjuntos`, `test_auditoria_acciones`, `test_rls_modelos_de_empresa` y
  `test_migracion_vuelta_fase`): **864 aprobadas**, sin fallos ni omitidas, en 68 min.
- Registros en la VM101, fuera del repositorio: `/root/invoice15/contable/registros/bloque2-c1-sqlite-2de96bb.log`,
  `bloque2-c1-pg-a5bedf4.log` y `bloque2-c1-ejemplos.json` (las peticiones y respuestas de los ejemplos del contrato,
  generadas con una prueba temporal que no se entrega).
- **No hecho aquí:** el ensayo de migraciones con la versión publicada atendiendo, la vuelta de solo código con el código
  anterior y el recorrido de las rutas en navegador (decisiones 18 y 19), que hace el orquestador al cerrar el corte.

### Unión con el bloque 1 final (15/11/2026)

`git merge --no-ff fase/contable-1-cuentas` (`8a421b3`; código final del bloque 1 `65cf28e`) sobre `98b0a27`, sin rebase
ni `push`. La rama trae así el bloque 1 entero: `contabilidad 0009_anular_autores_en_la_base`, el lector endurecido de C3
(`191a5c9` y `cd23065`), `deploy/scripts/desplegar.sh` y `tests/test_desplegar_releases.py` (solo del bloque 1: este corte
no los había tocado y quedan idénticos a `8a421b3`, como `README.md` y `pytest.ini`) y sus notas.

**Conflictos.** Cuatro, de texto:

| Archivo | Qué chocaba | Cómo quedó |
|---|---|---|
| `tests/test_migracion_vuelta_fase.py` | el conteo de la vuelta de la fase (`54` aquí, `48` allí), el comentario de la vuelta del diseño y la lista de la vuelta del plan | `55` (las 47 de antes, la 0009 del bloque 1 y las siete del corte); la vuelta del corte va hasta `contabilidad 0009_anular_autores_en_la_base` y la del plan espera las del bloque 1 con su 0009 y `BLOQUE_2` |
| `MIGRACIONES-FASE-CONTABLE.md` | las dos añadían detrás del «Choque conocido al fusionar con `fase/primera-entrega`» | primero lo del bloque 1, tal cual; después la nota del corte con la numeración nueva y su «Unión con el bloque 1 final» |
| `HANDOFF.md` | las dos añadían al final | primero las dos secciones del bloque 1 («Segunda ronda de correcciones…» y «Ensayo con 0009…»), tal cual; después esta nota |
| `CONTRATO-CONTABLE-V9.md` | las dos añadían una nota de cabecera | primero la del bloque 1 («Corregido otra vez…»), tal cual; después la del corte, con la base nueva |

Sin conflicto, unidos solos y revisados: `core/contabilidad/importar_cuentas.py` (la columna «clase» del corte y las
defensas del bloque 1), `core/contabilidad/models.py` (`clase` y `auxiliar`, y los comentarios de las claves de 0009),
`tests/test_capacidades.py`, `tests/test_cuentas.py` y `tests/test_cuentas_importacion.py`. Las pruebas nuevas del bloque
1 no comparan funciones de capacidades enteras, así que ninguna necesitaba `'avisos': []`; `capacidades.py` solo lo cambió
este corte.

**Renumeración** (con `git mv`, mismos sufijos; la tabla está en MIGRACIONES-FASE-CONTABLE.md, «Unión con el bloque 1
final»): `contabilidad 0009_clases_de_cuenta` → `0010_clases_de_cuenta`, que depende de
`('contabilidad', '0009_anular_autores_en_la_base')`; `0010_libro_diario` → `0011_libro_diario`; `0011_apertura` →
`0012_apertura`; `0012_rls_libro_apertura` → `0013_rls_libro_apertura`; `0013_libro_inmutable` → `0014_libro_inmutable`;
`0014_permisos_apertura` → `0015_permisos_apertura`. `tenancy 0014_acciones_apertura` no cambia: va sobre
`tenancy 0013_acciones_plan_cuentas`, que el bloque 1 ya traía en `84d07cc`. `contabilidad` y `tenancy` tienen una sola
hoja cada una y `makemigrations --check --dry-run` no ve cambios. Cambiaron con ella las dependencias internas, los
nombres y números en `tests/test_migracion_vuelta_fase.py` (`BLOQUE_2`, conteo y vueltas), `tests/test_convivencia_versiones.py`
(`DESDE`: los bloques 2 a 6 empiezan en `contabilidad 0010`), `tests/test_zz_libro_inmutable_pg.py` (los módulos de 0013 y
0014), los comentarios de `core/security/menu.py`, `core/contabilidad/migrations/0013_rls_libro_apertura.py`,
`tests/ayudas_contables.py` y `tests/test_rls_libro_apertura.py`, y estos documentos. Ninguna migración del corte hace
`AlterField` sobre las claves de quién de `Cuenta` ni de `ImportacionCuentas` (las que 0009 deja con `ON DELETE SET NULL`).

**Después de unir.** Dos commits más, solo de código y pruebas:

- `acc55eb`, el lector común: el lector entero de C3, con las correcciones del bloque 1 (una parte que no es STORED ni
  DEFLATED no se abre; cada parte se lee entera y solo las `.xml` y `.rels` pasan con su contenido a la copia que recibe
  openpyxl), vive ahora en `core/contabilidad/lectura_tabular.py`, y `importar_cuentas.leer` lo llama con los textos y
  límites de C3, idénticos a los de antes. La importación de los saldos de la apertura y la validación de sus respaldos
  usan el mismo lector, así que las defensas del bloque 1 valen también allí (`tests/test_apertura_importar.py`,
  `TestLectorComun`: bzip2 y lzma en `xl/media` y en la hoja, entidades XML, logo SVG; en los respaldos bzip2 y lzma no
  pasan y el logo SVG sí). CONTRATO-APERTURA-CONTABLE.md dice esas respuestas.
- `3193edc`, la guarda: `tests/test_convivencia_versiones.py` falla si una migración de contabilidad posterior a 0009 hace
  `AlterField`, `RemoveField` o `RenameField` sobre una de las cuatro claves de quién que 0009 deja con
  `ON DELETE SET NULL` (Django no conoce esa regla y la quitaría al recrear la restricción).

**Código final de la rama unida: `3193edc`.** Pruebas sobre ese código (registros en la VM101,
`/root/invoice15/contable/registros/union-b1-sqlite-1.log` y `union-b1-pg-1.log`):

- SQLite, los 16 archivos que toca la unión (cuentas, importación, apertura, capacidades, convivencia, vuelta de la fase,
  despliegue…): **782 aprobadas y 8 omitidas** (las de solo PostgreSQL), en 16 min.
- PostgreSQL, los 9 archivos de esquema, seguridad por filas, libro inmutable, cuentas, bloqueo de 0009, concurrencia de
  cuentas, diario y apertura, y vuelta de la fase: **335 aprobadas**, sin fallos ni omitidas, en 93 min.
- Las suites completas, el ensayo de migraciones con la versión publicada atendiendo, la vuelta de solo código y el
  recorrido en navegador se hacen al cerrar el corte, sobre este código.

### Cierre del corte 1 (15/11/2026)

Al cerrar el corte se hicieron seis encargos sobre `6efad50` (la rama unida con el bloque 1 final: el código de
`3193edc` y documentos): tres revisiones independientes (libro, apertura, y contrato con documentos), el ensayo de la
decisión 18 con la versión publicada atendiendo, el recorrido en navegador (decisión 19) y una integración de prueba con
`fase/primera-entrega`. Un escéptico por revisión reprodujo o refutó cada hallazgo por su cuenta. Quedaron **25 puntos
confirmados** (registro en la VM101: `/root/invoice15/contable/registros/cierre-c2c1-hallazgos.json`, «confirmados»).
Los de código se corrigieron en cuatro ramas hechas desde `6efad50` y unidas sin rebase, y los de documento están en estos
documentos (registro de las correcciones: `/root/invoice15/contable/registros/correcciones-c2c1.json`):

| Rama | Commits | Unión | Qué corrige |
|---|---|---|---|
| `fix/c2c1-apertura` (`19105ff`) | `b731362`, `014d690`, `dd0c5dd`, `619ed20`, `5d50987`, `238c04d`, `e4a63dc`, `19105ff` | `2d9420b` | B2-AP-1 a B2-AP-5, D1, H1 y H5 |
| `fix/c2c1-importar` (`97eda32`) | `96d29c9`, `97eda32` | `e55636b` | C2A-1 y el 409 `reintentar` |
| `fix/c2c1-migraciones` (`6f27265`) | `9826cd0`, `4c052a0`, `6f27265` | `19c4110` | C2E-1 (0016) |
| `fix/c2c1-despliegue` (`85a8e10`) | `85a8e10` | `72a68ee` | C2E-3 |
| directo en `fase/contable-2-apertura` (verificación del cierre) | `7a5c567` | — | DOC44-2 |

**Código final del corte: `7a5c567`** (las correcciones del cierre, hasta `72a68ee`; `7a5c567` solo toca
`core/contabilidad/apertura_importar.py` y su prueba), sin `push` y sin publicar. No se tocó ninguna plantilla, CSS ni
JS, no hay páginas ni entradas de menú nuevas, y no cambió quién entra al complemento, ni precios, ni planes. Lo que
cambia para Codex está en la cabecera de [CONTRATO-APERTURA-CONTABLE.md](CONTRATO-APERTURA-CONTABLE.md) («Cierre del
corte 1») y en la nota de cabecera de [CONTRATO-CONTABLE-V9.md](CONTRATO-CONTABLE-V9.md); lo de las migraciones y el
despliegue, en [MIGRACIONES-FASE-CONTABLE.md](MIGRACIONES-FASE-CONTABLE.md), «Cierre del corte 1».

**Qué se comprobó** (todo sobre `6efad50`, con datos ficticios; la máquina estuvo compartida, con carga de 2,5 a 17 en 6
núcleos según el momento, así que los tiempos están inflados):

1. **Revisión del libro (Parte A)**, en una copia de `6efad50`: `tests/test_diario.py` y `tests/test_esquema_contable.py`
   en SQLite, 267 aprobadas en 124 s (07:59 UTC, carga 2,7). Revisó la solo inserción por SQL con el rol de la
   aplicación, 6 contabilizaciones y 6 reversos a la vez en PostgreSQL (números 1 a 18 sin huecos ni repetidos y
   `verificar` en verde), el orden de bloqueos, la numeración, la idempotencia, fechas y períodos, la seguridad por filas,
   la API, los permisos, la provisionalidad y los índices. Dos hallazgos: C2A-1 (confirmado) y C2A-2 (refutado).
2. **Revisión de la apertura (Parte B)**, en una copia de `6efad50`: las baterías de la apertura y del inicio en SQLite,
   194 aprobadas (07:54 UTC, carga de 2,5 a 3,1). Revisó la atomicidad de confirmar (en SQLite y PostgreSQL: con la
   auditoría forzada a fallar después del asiento, todo se deshace), las transiciones, las reglas de líneas, los bloqueos,
   el inicio, los permisos, la importación, los respaldos, la auditoría, las capacidades y la cobertura. Cinco hallazgos,
   B2-AP-1 a B2-AP-5, todos confirmados.
3. **Revisión del contrato y los documentos**: con el cliente de pruebas de Django en una copia de `6efad50`, las 20
   rutas del corte y los 53 bloques de ejemplo de C6-A §6.4–6.9, comparados por claves, orden, tipos, valores, `codigo` y
   estado HTTP (coinciden salvo las fechas y lo de H3, H7 y H10), las cabeceras de la descarga, los ejemplos que el bloque
   añade a V9, la matriz de permisos de los seis roles, la precedencia de las negativas, MIGRACIONES y esta nota. Diez
   hallazgos: H1 a H5, H7 y H9 confirmados; H6, H8 y H10 refutados.

   Los escépticos bajaron la severidad de tres: C2A-1, B2-AP-2 y H1 pasaron de P2 a P3 (no se pierde ni se corrompe
   nada: en C2A-1 la transacción se deshace entera y el reintento es seguro; en B2-AP-2 hace falta declarar a propósito
   algo que contradice las líneas, y validar ya avisa con `sin_resultados_acumulados`; en H1 el archivo se rechaza
   igual). Los hallazgos del ensayo, del navegador y de la integración no pasaron por un escéptico.
4. **Ensayo de la decisión 18** (`ensayo-contable-2c1`; pasada principal del 15/11 de 08:38 a 08:54 UTC, carga de 6,3 a
   4,98): base restaurada del volcado diario con un rol con los atributos del publicado (sin superusuario ni `BYPASSRLS`,
   dueño de las 208 tablas) y `e0f2902` atendiendo tráfico ficticio con 9 hilos, también ventas emitidas con el SRI
   simulado y movimientos del kardex. `migrate` con tráfico bien al primer intento (105,3 s), **277 peticiones durante
   `migrate`, ninguna fallida, y 0 esperas de ventas, cobros y compras**; el kardex esperó hasta 5,47 s y `pos_company`
   quedó retenida 6,0 s (0011) y 12,0 s (0012) (C2E-1). Ventana de más de 30 s con `e0f2902` sobre la base migrada: 363
   peticiones y 33 pasos de seguridad, 0 fallidos. Con la versión nueva, 794 peticiones y los 77 pasos de uso del corte
   por HTTP, 0 fallidos; **con el rol de la aplicación, los disparadores rechazaron los 14 intentos de cambiar el libro o
   la historia** (`P0001`, también con `app.platform=on` y tras revertir el código), y ese rol creó las seis funciones y
   los seis disparadores de 0014 sin superusuario; pero, como dueño de las tablas, también puede desactivarlos (C2E-4).
   **Vuelta solo de código a `e0f2902` sin pérdidas:** 499 peticiones, la única fallida el 500 esperado al borrar desde
   `/plataforma/` una empresa con plan de cuentas (no borró nada); ventas, cobros, compras y kardex siguieron (de 55 a 90
   ventas autorizadas, de 84 a 139 cobros, de 87 a 144 compras, de 61 a 97 movimientos) y no desapareció ninguna fila de
   la operación. Vuelta de migraciones con la aplicación detenida y otra ida con `e0f2902` atendiendo (270 peticiones sin
   fallos), bien. Producción intacta (MainPID 1447381 y sin reinicios; `current` en `e0f2902`). Cuatro hallazgos: C2E-1
   a C2E-4. Detalle y cifras: MIGRACIONES, «Ensayo del cierre».
5. **Recorrido en navegador** (Chromium sin pantalla contra una copia de `6efad50` en `runserver` con SQLite; del 15/11 de
   08:35 a 08:43 UTC, carga de 6,7 a 8,0): **37 casos, 36 bien**. Cada llamada sale del navegador con sesión, empresa
   elegida, cookies y `X-CSRFToken`; los doble clic son reales; cada caso se contrasta con la base. Entre otros: sin
   sesión y sin empresa, capacidades por rol, aislamiento entre empresas (0 fugas), plan vencido, complemento cerrado,
   pestaña vieja (26 peticiones con 409), CSRF, descargas con sus cabeceras, doble clic en confirmar (un solo asiento) y
   ninguna página ni entrada de menú nueva; 0 errores de JS, 0 respuestas 5xx y 0 peticiones externas. El que falló fue la
   sonda de importes (D1: `1e3`, `1_000` y `１２３` se leían como importes), **corregido en `238c04d`**; de los casos que
   pasaron salieron dos defectos de contrato (D2 y D3). No se repitió sobre el código corregido (`72a68ee`, `7a5c567`).
   Arnés y evidencias:
   `/root/invoice15/registros-fase/contable-2-corte-1/`.
6. **Integración de prueba con `fase/primera-entrega`**, en un worktree desechable (fusión `b550173` sobre `e0d7c38` y
   la prueba `2c4bad7`, ya borrados): 3 conflictos de texto y ninguna prueba fallida (SQLite en tres grupos: 219, 674 y 432
   aprobadas; PostgreSQL con cuatro archivos: 212). Dejó **la receta**, que se puso al día con 0016 y está en MIGRACIONES
   («Receta de integración con `fase/primera-entrega`»), y cinco hallazgos, I1 a I5. **La integración de verdad no se hace
   hasta que la propietaria apruebe el PR #1.**

**Los 25 puntos confirmados** (severidad final; «documento» quiere decir que se corrigió el texto y no el código), y al
final la corrección de código que dejó la verificación del cierre (abajo):

| Id | Sev. | Qué era | Cómo quedó |
|---|---|---|---|
| C2A-1 | P3 | La confirmación de la importación del plan (C3) bloqueaba con `FOR UPDATE` todas las cuentas de la empresa, por orden de id; un asiento o la confirmación de la apertura toman `FOR KEY SHARE` de sus cuentas al confirmar, en el orden de sus líneas, y los dos podían esperarse en ciclo: interbloqueo y el libro abortado con un 500. Mover una cuenta bajo otra (`cuentas.modificar`) cerraba el mismo ciclo | `96d29c9`: `FOR NO KEY UPDATE` en `importar_cuentas` y en `cuentas.modificar`; `97eda32`: un interbloqueo o una espera agotada responde 409 `reintentar` (V9 y C6-A §6.1) |
| B2-AP-1 | P2 | Enviar y confirmar miraban la copia `detalle` de la línea y no el auxiliar actual de la cuenta: un auxiliar declarado en revisión no se exigía al confirmar | `b731362`: en preparación vale el auxiliar actual; confirmar lo fija (`detalle_fijado`); bloqueo nuevo `cuenta_no_aplica` (C6-A §6.5, reglas 4 y 5) |
| B2-AP-2 | P3 | Con N = P = 0 se aceptaba una declaración del resultado que contradice las líneas | `dd0c5dd`: `resultado_duplicado`, también a 31/12 (C6-A §6.5, regla 6) |
| B2-AP-3 | P3 | Un NUL en un texto libre de la apertura terminaba en 500 en PostgreSQL | `619ed20`: 400 `validacion` con el error en su campo (C6-A §6.1) |
| B2-AP-4 | P3 | Un total de 10^14 o más pasaba validar y enviar, y confirmar fallaba con el 400 `importe` del diario | `014d690`: bloqueo `importe_total_excedido` (C6-A §6.5, regla 5) |
| B2-AP-5 | P3 | La misma clave de un respaldo en otra apertura respondía `repetido` con el de la primera | `5d50987`: 409 `clave_usada` (C6-A §6.6, respaldos) |
| H1 | P3 | Un PNG dañado tumbaba la subida de respaldos con un 500 en HTML | `e4a63dc`: 400 `validacion` con `errores.archivo` (C6-A §6.6, respaldos) |
| H2 | P3 | El contrato decía que el 400 de un envío ilegible de mapear iba antes de cualquier 409 | documento: después de los 409 `version` y `estado` y antes del 409 `linea_con_auxiliares` (C6-A §6.6, mapear) |
| H3 | P3 | «400 `fijo`» y «400 `tipo`» se escribían como códigos | documento: 400 `validacion` con `errores.modalidad`/`sin_saldos`/`historial_desde` y con `errores.tipo` (C6-A §6.6, PATCH e importar) |
| H4 | P3 | La cabecera del contrato daba un código final viejo y no decía qué se verificó contra qué | documento: cabecera de C6-A |
| H5 | P3 | `test_validar_no_escribe` solo contaba eventos, auditoría y versión | `19105ff`: foto completa de la apertura, sus líneas y auxiliares; tres mutantes de `validar` la hacen fallar |
| H7 | P3 | El 409 `auxiliar_incompleto` trae `sobran` y el contrato no lo nombraba | documento: forma completa (C6-A §6.5, regla 8, y §6.6, confirmar; aquí, «Al conectar») |
| H9 | P3 | La vuelta de solo código no distinguía si el anterior es el bloque 1 o `e0f2902` | documento: los dos casos, con el punto 3 del plan del bloque 1 (MIGRACIONES) |
| C2E-1 | P2 | 0011 y 0012 retenían `pos_company` (6,0 y 12,0 s) y `contabilidad_movimientomanual` (8,1 s) hasta confirmar; el kardex esperó hasta 5,47 s | `9826cd0`, `4c052a0`, `6f27265`: `AplazarClaves` y la nueva 0016, con su guarda y su prueba en PostgreSQL (MIGRACIONES). Resuelto en el ensayo repetido: 0011 y 0012 sin bloqueos, 0016 de 0,10 a 0,49 s, kardex sin esperas |
| C2E-2 | P3 | Una escritura esperó 1,80 s por `user_user` durante 0004/0007 (bloque 1; el muestreo fino la atribuyó a un cobro, pero puede ser otra petición de la misma conexión) | documento: publicar sin tráfico (MIGRACIONES, plan del bloque 1, punto 1). Sigue en el ensayo repetido: durante 0009, un cobro y un kardex esperaron unos 0,4–0,5 s; publicar sin tráfico o que la propietaria acepte por escrito la excepción a 18a |
| C2E-3 | P3 | `desplegar.sh` migraba sin `lock_timeout` ni reintento | `85a8e10`: `lock_timeout=5s` y hasta 3 intentos solo ante `55P03`/`40P01` (MIGRACIONES). Probado con tráfico en el ensayo repetido; si 0009 o 0016 se rinden, no se repite y el despliegue se repite a mano |
| C2E-4 | P3 | El libro es de solo inserción frente al DML del rol de la aplicación, pero no frente a su DDL: es dueño de las tablas | documento: límite escrito (MIGRACIONES); la medida de fondo la decide la propietaria |
| D1 | P3 | Los importes escritos admitían notación científica, `_` y cifras que no son ASCII | `238c04d` (C6-A §6.1) |
| D2 | P3 | El contrato decía «400 `tipo`» al importar | documento (con H3) |
| D3 | P3 | `GET apertura/<id>/lineas/` y mapear devuelven también las retiradas y el contrato no lo decía | documento (C6-A §6.6) |
| I1 | P2 | Unir la guarda de convivencia de primera entrega sin más rompe su prueba de columnas | receta, paso 4 (MIGRACIONES) |
| I2 | P2 | Al renumerar tenancy, `tests/test_esquema_contable.py` importa `0014_acciones_apertura` por nombre | receta, paso 2 (MIGRACIONES) |
| I3 | P3 | `historico.destinar` (corte 2) no tiene en cuenta los rechazos confirmados del SRI de primera entrega | nota en la Parte F de la especificación; pendiente del corte 2 |
| I4 | P3 | Las líneas de `core/importacion` que cita la Parte F se mueven con primera entrega | tabla en la receta, paso 8 (MIGRACIONES), y nota en la Parte F |
| I5 | P3 | Primera entrega suma tres claves `SET_NULL` hacia el usuario al pendiente de borrar usuarios (inferido, no reproducido) | pendiente (abajo y en «Pendiente» de la segunda ronda del bloque 1) |
| DOC44-2 (verificación del cierre) | P2 | El rubro (y el código) de una fila del lote no se revisaba: un CSV con «Caja<BEL>chica» se importaba, se mapeaba y se confirmaba, y el control quedaba en el concepto del asiento inicial, que ya no se cambia | `7a5c567`: en `apertura_importar.evaluar`, un control que no es espacio en el código o el rubro deja la fila en `error`; mapear desde ese lote responde 400 `validacion` con `filas.<n>.codigo` / `filas.<n>.rubro` (C6-A §6.1, «Textos libres», e importar). Prueba: `tests/test_apertura_importar.py::TestMapearDesdeElLote::test_controles_en_el_codigo_o_el_rubro`, que falla sin la corrección |

**Refutados** (no son defecto; no se cambió nada):

- **C2A-2** (un asiento podía llevar líneas de otro mes o año y un ejercicio con otro año): la especificación definitiva
  fija las condiciones de los disparadores y no incluye esa coherencia; 0014 la sigue al pie de la letra y escribir así
  exige usar el ORM fuera de `diario.py`, que la capa 1 prohíbe. Si la propietaria quiere endurecerlo, primero se cambia
  la especificación y después va en una migración nueva, no editando 0014.
- **H6** (el resultado en cuentas nominales sin declarar y el 403 de licencia antes que `sin_empresa`): los dos ya están
  documentados como comportamiento aceptado (C6-A §6.5, regla 6, y §6.1; V9, «Cambios respecto de lo que había»).
- **H8** (la lista de rutas GET sin parámetros no estaba en HANDOFF): la decisión 20(d) no pide que vaya aquí; está en
  C6-A §6.3 y `tests/test_rutas.py` la vigila.
- **H10** (el ejemplo de capacidades de C6-A §6.9 no trae `empresa` ni `licencia`): es un extracto de las funciones del
  bloque y la forma completa está en V9, que la sección cita.

**Archivos compartidos que tocó el cierre** (fuera de lo propio del corte; `git diff --stat 6efad50 7a5c567`):

- `deploy/scripts/desplegar.sh` (`85a8e10`): `migrar()` con `lock_timeout` y reintento. Es el guion con que se publica
  todo, y existe en `e0f2902`.
- Del bloque 1 (existen en `8a421b3`): `core/contabilidad/api.py` (`ApiContable`: el 409 `reintentar` vale también para
  C2 y C3), `cuentas.py` e `importar_cuentas.py` (`FOR NO KEY UPDATE`) y `capacidades.py` (el aviso
  `auxiliares_incompletos` lee, en preparación, el auxiliar actual de la cuenta).
- Pruebas compartidas: `tests/test_desplegar_releases.py` y `tests/test_cuentas_importacion.py` (del bloque 1) y
  `tests/test_migracion_vuelta_fase.py` (existe en `e0f2902`). `tests/test_convivencia_versiones.py` es de este corte,
  pero primera entrega trae el suyo: se unen como dice la receta, paso 4 (MIGRACIONES).

Quien publique el bloque 1 por separado tiene que saber que estos archivos cambiaron en este corte.

**Regla de bloqueos del plan de cuentas (C2A-1), para el código que venga.** Todas las claves foráneas hacia
`contabilidad_cuenta` (`LineaAsiento`, `SaldoCuentaMes`, `LineaApertura`, `AuxiliarApertura`, `AplicacionAuxiliar`,
`Contabilizacion` y `Cuenta.padre`) son `DEFERRABLE INITIALLY DEFERRED`: PostgreSQL toma el `FOR KEY SHARE` de cada
cuenta al confirmar, en el orden en que se insertaron las filas. Por eso, una escritura del plan que bloquee más de una
cuenta las bloquea con `FOR NO KEY UPDATE` y nunca retiene `FOR UPDATE` de una cuenta mientras espera otra.
`_grupo_bloqueado` (el padre, en crear y en modificar) y la cuenta de `clasificar` siguen con `FOR UPDATE`: es la última
cuenta que bloquean y solo hacen esperar. La importación del plan no entra en el orden global de bloqueos de la decisión
común 4 ni toma el candado del libro: con `FOR NO KEY UPDATE` no comparte con el libro ningún bloqueo que choque. La
decisión sigue sin incluir `Cuenta`, porque el libro nunca bloquea cuentas de forma explícita. Lo vigilan
`tests/test_zz_diario_concurrencia_pg.py` (tres carreras: importación y asiento, importación y confirmar la apertura,
mover una cuenta y asiento) y `tests/test_cuentas_importacion.py::TestCruceDeBloqueos`.

**Las pruebas de cada corrección** (en su rama, antes de unir; la máquina, compartida):

- `fix/c2c1-apertura` sobre `19105ff`: SQLite, 11 archivos (apertura, cuentas, inicio, diario, complemento, capacidades y
  rutas), 615 aprobadas y 8 omitidas en 233 s (de 11:18 a 11:22 UTC, carga de 5,56 a 6,53); PostgreSQL,
  `test_zz_apertura_concurrencia_pg`, `test_rls_libro_apertura` y `test_apertura_textos`, 61 aprobadas en 1509 s (de
  10:39 a 11:17 UTC, carga de 8,60 a 5,91). Contra una copia de `6efad50` con las pruebas nuevas y solo los textos
  nuevos añadidos: 40 fallan y 24 pasan (fallan exactamente las de regresión).
- `fix/c2c1-importar` sobre `97eda32`: SQLite, cuentas, importación, diario y apertura, 351 aprobadas y 8 omitidas en
  148 s (de 10:37 a 10:39 UTC, carga de 5,48 a 8,58); PostgreSQL, las tres baterías de concurrencia (cuentas, diario y
  apertura), 36 aprobadas en 3829 s (de 10:52 a 12:21 UTC, carga de 8,25 a 4,31). Con `6efad50`, las tres carreras nuevas
  fallan con el libro abortado por `40P01`.
- `fix/c2c1-migraciones` sobre `6f27265`: SQLite, vuelta de la fase, convivencia, esquema, diario y apertura, 323
  aprobadas en 915 s (de 11:04 a 11:19 UTC, carga de 7,10 a 11,70); PostgreSQL, seis archivos (esquema, seguridad por
  filas, libro inmutable, vuelta de la fase, bloqueo de 0009 y claves anteriores), 222 aprobadas en 2935 s (de 11:25 a
  13:10 UTC, carga de 4,63 a 4,91). Con `6efad50`, la guarda falla con las 26 claves y la prueba en PostgreSQL, en la
  vuelta de 0011 y 0012.
- `fix/c2c1-despliegue` sobre `85a8e10`: `tests/test_desplegar_releases.py`, 13 aprobadas en 16,5 s (10:27 UTC, carga
  7,12); con el guion de `6efad50`, 5 fallan.
- Las cuatro: `makemigrations --check --dry-run` sin cambios.
- `7a5c567` (DOC44-2, directo en la rama), en una copia hecha con `git archive`: `tests/test_apertura_importar.py` en
  SQLite, 41 aprobadas en 87,5 s (15/11, de 15:21 a 15:23 UTC, carga de 7,58 a 8,29). Con la corrección quitada, la
  prueba nueva `test_controles_en_el_codigo_o_el_rubro` falla (15:20 UTC). No trae migraciones.
- La documentación de este cierre se comprobó contra `72a68ee` con un sondeo del cliente de pruebas de Django en una copia
  hecha con `git archive` (27 casos en SQLite, el 15/11 de 13:21 a 13:23 UTC, carga de 3,78 a 4,46; respuestas en
  `/root/invoice15/contable/registros/doc-c2c1-sondeo-72a68ee.json`, y el sondeo en `doc-c2c1-sondeo-72a68ee.py`, que no
  se entrega). No es una suite: solo obtiene las respuestas que citan los contratos. No tiene ningún caso de
  `importe_total_excedido`: esa forma la comprueba `tests/test_apertura.py::TestBloqueos::test_total_que_no_cabe_en_un_asiento`
  (en `19105ff`).

**Verificación del cierre (15/11/2026, sobre `72a68ee` y los documentos de `44b8b71`).** Dos revisiones del código
(apertura; migraciones y concurrencia, sin hallazgos), una de la documentación y el ensayo repetido; el hallazgo de la
apertura lo revisó un escéptico. Registro en `/root/invoice15/contable/registros/verificacion-c2c1.json`.

- **C2C1V-AP-1, refutado.** Con N = 0 por compensación al centavo (ingresos iguales a gastos) o P = 0 con líneas
  marcadas que se anulan, declarar `en_cuentas_nominales` o `en_patrimonio` da `resultado_duplicado`. No es defecto: la
  especificación (Parte B, regla 6) define la regla por las cifras N y P, B2-AP-2 se confirmó y se corrigió con esa
  lectura y el contrato ya lo decía. El camino que vale (`no_aplica` con nota a mitad de año, o vacío a 31/12) confirma
  con el mismo asiento inicial; solo cambia lo que queda guardado en `resultado_ejercicio`. Queda una frase en C6-A
  §6.5, regla 6. Si la propietaria prefiere juzgar por las líneas, es una
  decisión aparte.
- **DOC44-1 a DOC44-15, confirmados.** Catorce de texto, corregidos en estos documentos: el 409 `reintentar` solo en las
  rutas de `ApiContable`, los espacios que se colapsan, `no_aplica` a 31/12, los importes de un lote, los nombres
  internos de textos, el orden real de las vueltas, la vuelta de 0010, las cifras viejas (55, siete), las sentencias de
  0011 y 0012, la referencia de `detalle_fijado`, la severidad de B2-AP-2, lo que no cubrió el sondeo, la regla de
  bloqueos del plan y los archivos compartidos. **DOC44-2 (P2) se corrigió en código, `7a5c567`** (fila al final de la
  tabla de arriba).
- El ensayo repetido sobre `72a68ee` (abajo, y MIGRACIONES) encontró además C2R-1 a C2R-3, de documento: corregidos.

**Pruebas finales sobre el hash de cierre (`7a5c567`; después solo hay documentos).**

- SQLite, suite completa sobre `7a5c567` (copia fija `wt-c2c1-pruebas`), el 15/11/2026 de 14:57 a 15:43 UTC: **2645
  aprobadas, 156 omitidas, 0 fallidas** (46 min, carga de 2,7 a 8,1). Registro:
  `/root/invoice15/contable/registros/cierre-c2c1-sqlite-7a5c567.log`.
- PostgreSQL con RLS sobre `7a5c567`, los 24 archivos del bloque y los guardianes (los 21 de siempre más
  `test_apertura_textos.py`, `test_zz_claves_anteriores_pg.py` y `test_desplegar_releases.py`), el 15/11/2026 de 14:57
  a 16:18 UTC: **963 aprobadas, 0 fallidas** (1 h 21 min). Registro:
  `/root/invoice15/contable/registros/cierre-c2c1-pg-7a5c567.log`.
- Ensayo de la decisión 18 repetido sobre `72a68ee` (0016 y el `desplegar.sh` nuevo; `7a5c567` no toca migraciones ni
  despliegue), **hecho el 15/11/2026** de 13:29 a 14:16 UTC, con `e0f2902` atendiendo y la máquina cargada (de 5,2 a
  10,3 con 6 núcleos): ida con tráfico bien al primer intento, 285 peticiones durante `migrate` y ninguna fallida, 0
  esperas de ventas, cobros y compras; 0011 y 0012 sin ningún bloqueo sobre tablas existentes (antes, 6,0 y 12,0 s sobre
  `pos_company`); 0016 de 0,23 a 0,60 s, con `pos_company` y `contabilidad_movimientomanual` tomadas de 0,10 a 0,49 s;
  kardex sin esperas (antes, hasta 5,47 s); uso del corte 99 de 99 (con los 22 casos de las correcciones); vuelta de
  solo código sin pérdidas; vuelta de migraciones con la aplicación parada, 0016 la primera, con `AccessExclusiveLock`
  de 0,51 a 0,64 s. Reintento: con `pos_company` retenida 7 s, 0004 se cortó a los 5 s y el intento 2 fue bien, 0
  peticiones fallidas; con 0016 rendida (40 s retenida), no se repite, sale con error, `current` sigue en `e0f2902` y 0
  fallidas. **C2E-1 resuelto; C2E-3 probado con tráfico; C2E-2 sigue** (durante 0009, un cobro y un kardex esperaron
  unos 0,4–0,5 s). Límites: carga de la máquina (las duraciones no se comparan entre pasadas), una ejecución por
  escenario y el muestreo fino congelado (corregido en esta pasada con el monitor de 100 ms). Detalle y tabla
  comparada: MIGRACIONES, «Ensayo repetido sobre `72a68ee`».

**Al conectar, además de lo de arriba** (todo en C6-A; lo que ya era así y el contrato no decía va marcado):

- Un 409 `reintentar` puede llegar en cualquier ruta nueva de `/contabilidad/api/` (las de `ApiContable`; las del
  kardex y del inventario de `e0f2902` no lo responden, y allí un interbloqueo sigue siendo un 500), con el cuerpo exacto
  `{"error": "Otra operación usaba los mismos datos al mismo tiempo: no se guardó nada. Vuelve a intentarlo.", "codigo": "reintentar"}`:
  se muestra `error` y se deja repetir el mismo envío, con la misma `clave` y la misma `version`, sin recargar.
- El 409 `auxiliar_incompleto` de confirmar trae `lineas` (las que faltan por aceptar, siempre, aunque esté vacía) y
  `sobran` (las aceptadas de más, **solo si hay alguna**), arriba y en su entrada de `bloqueos` (ya era así).
- `GET apertura/<id>/lineas/` y la respuesta de mapear traen también las líneas retiradas (`retirada: true`, importes en
  `null`) y `paginacion.total` las cuenta: filtrarlas por `retirada` para mostrar y sumar (ya era así).
- Mientras la apertura se prepara, `detalle` y `auxiliares.estado` dicen el auxiliar que la cuenta declara ahora: si
  alguien cambia el auxiliar de una cuenta, la apertura lo exige al validar y al confirmar sin volver a mapear.
- Bloqueos nuevos `cuenta_no_aplica` (`lineas`, `ambitos`) e `importe_total_excedido` (`debe`, `haber`, `maximo`); un
  texto libre con caracteres de control es 400 por campo. Un importe con notación científica, `_` o cifras que no son
  ASCII es 400 por campo en mapear y en el PATCH; en un lote, la importación responde 200 y deja la fila en
  `estado: "error"` con `errores: ["Escribe un importe válido."]`, y mapear desde ese lote da el 400 con
  `filas.<n>.debe|haber|saldo`. Desde `7a5c567`, lo mismo con un carácter de control en el código o el rubro de una
  fila: la fila queda en `error` y mapear da el 400 con `filas.<n>.codigo` / `filas.<n>.rubro`. Un respaldo con una
  clave ya usada en otra apertura es 409 `clave_usada`, y una imagen ilegible, 400 con `errores.archivo`.

**Pendientes reales, con dueño:**

| Qué | Dueño | Cómo queda mientras tanto |
|---|---|---|
| `core/adjuntos/archivos._comprobar_imagen` tiene el mismo defecto que H1: solo captura `UnidentifiedImageError`, `DecompressionBombError`, `OSError` y `ValueError`, así que un PNG con la suma de un bloque dañada (`SyntaxError`) o sin IDAT (`IndexError`) da 500 en los comprobantes de pago y las capturas (comprobado por el corrector con Pillow 12.3.0) | Propietaria y orquestador: **entrega aparte**, porque es código publicado en `e0f2902` y compartido | Los respaldos de la apertura ya lo traducen a 400 (`respaldos.validar`); las rutas publicadas siguen con el 500 |
| I3: `historico.destinar` y los rechazos confirmados del SRI de primera entrega | Claude, corte 2 (Parte F), con primera entrega integrada | Nota en la Parte F de la especificación |
| I5: las tres claves `SET_NULL` hacia el usuario que trae primera entrega (`DocumentoImportado.ultima_consulta_por`, `BorradorFactura.creado_por` y `actualizado_por`) se suman al pendiente de borrar a un usuario con registros en otra empresa | El bloque propio de ese pendiente, con su ensayo (la propietaria decide cuándo) | Ese borrado sigue fallando como en producción |
| Qué hacer cuando el auxiliar de una cuenta cambia **después** de confirmar la apertura (la Parte A lo permite sin auxiliares vigentes ni líneas con tercero) | Claude, corte 2 (auxiliares y sustitución) | La línea confirmada conserva el `detalle` fijado y la cuenta declara otro |
| C2E-4: un rol dueño de las tablas distinto del que atiende, o un *event trigger* sobre las tablas del libro | **Propietaria** e infraestructura | Límite escrito en MIGRACIONES; `verificar` detecta un libro alterado |
| C2E-2 (bloque 1): publicar sin tráfico, o aceptar por escrito la excepción a la decisión 18a | **Propietaria** | En el ensayo repetido, durante 0009 un cobro y un movimiento del kardex esperaron unos 0,4–0,5 s por `user_user`, y si 0004 o 0007 esperan un bloqueo, hasta 5 s por intento. Recomendación: publicar sin tráfico |
| Que `desplegar.sh` repita también cuando 0009 o 0016 se rinden con su `RuntimeError` (hoy sale con error, `current` sigue en la versión anterior y el despliegue se repite a mano) | Propietaria, si lo quiere (decisión aparte) | Se repite a mano cuando la otra transacción suelta el bloqueo |
| La medida de 0016 con la máquina tranquila y la limpieza de la base y el rol de medida del corrector (`fpa_c2e1`, `test_fpa_c2e1` y `/root/invoice15/c2e1-medicion/`, después de guardar sus registros). El ensayo repetido sobre `72a68ee` ya está hecho | Orquestador | Sin hacer |

La tabla de **dependencia concreta del corte** (arriba) está al día con esto: las filas de la integración y del ensayo
dicen lo que se hizo, y las nuevas, lo que queda.
