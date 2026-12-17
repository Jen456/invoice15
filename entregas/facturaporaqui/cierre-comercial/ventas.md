# Cierre comercial · paquete «ventas» (rama `cc/ventas`)

Bitácora del paquete: clientes y proveedores, cotizaciones y facturación (backend). La leen Codex (contratos) y el
integrador (tabla final). Estado: **cerrado** (sin migraciones; archivo compartido tocado: `core/pos/models.py`, 2 líneas en
`Product.get_price_promotion`).

## 1. Lectura inicial (decisión por criterio)

Claves: **a** ya existe y funciona (no se toca) · **b** brecha de backend acotada (se hace) · **c** solo interfaz (Codex) ·
**d** pendiente real (decisión externa, validación fiscal o módulo inexistente).

### Clientes y proveedores — «Evitar duplicados, agilizar búsquedas y permitir creación desde las operaciones»

| Punto | Decisión | Evidencia |
|---|---|---|
| Un cliente por identificación y empresa | a | `core/pos/models.py:652` (`client_dni_por_empresa`); el número se normaliza en `core/pos/clientes.py:25` |
| Un proveedor por identificación, razón social, celular y correo | a | `core/pos/models.py:191`; mensajes por campo en `core/pos/forms.py:57` |
| Cliente repetido: respuesta que permita «usar el existente» | b | Alta rápida de la factura: solo el texto, sin el registro (`core/pos/views/sale/views.py:379`). Pantalla de clientes: llega el texto crudo de la base (`core/pos/views/client/views.py:60-90`, `ClientForm.clean` no mira repetidos) |
| Proveedor repetido: respuesta que permita «usar el existente» | b | `ProviderForm.save` devuelve solo los errores (`core/pos/forms.py:70-86`); lo usan la pantalla de proveedores y `create_provider` de compras (`core/pos/views/purchase/views.py:191`) |
| Validación remota de la identificación sin normalizar | b | `core/pos/views/client/views.py:80`, `core/pos/views/sale/views.py:358`, `core/pos/views/provider/views.py:58`: comparan el texto tal cual (espacios, minúsculas) |
| Búsqueda de clientes con límite | a | 10 filas por consulta, acotada a la empresa (`core/pos/views/sale/views.py:333`, `core/proformas/views.py:154`) |
| Búsqueda de clientes: consultas por fila | b (rendimiento) | `Client.toJSON` → usuario y sus grupos (`core/pos/models.py:637`, `core/user/models.py:32`): 3 consultas por cliente |
| Listado de clientes: consultas por fila | b (rendimiento) | `core/pos/views/client/views.py:27` |
| Listado de clientes y proveedores paginado en servidor | c/d | Hoy DataTables recibe la lista entera; paginar en servidor exige cambiar el JS de la pantalla (Codex) y lo mide el encargo de volumen |
| Crear cliente desde la factura | a | `create_client` (`core/pos/views/sale/views.py:365`) |
| Crear proveedor desde la compra | a | `create_provider` (`core/pos/views/purchase/views.py:191`, zona de compras) |
| Crear cliente desde la cotización | b | El editor admite un prospecto escrito a mano (`core/proformas/servicios.py:469`) pero no registrar al cliente; el aviso «registra al cliente antes de emitir» llega al facturar |
| Clientes compartidos entre RUC | d | Piloto por lista `FPA_CLIENTES_COMPARTIDOS`: no se amplía |

### Cotizaciones — «Integrar en Comprobantes emitidos, duplicar, editar, enviar y convertir en factura reutilizando Proformas»

| Punto | Decisión | Evidencia |
|---|---|---|
| Dentro de «Comprobantes emitidos» | a | `tests/test_cotizaciones_en_comprobantes.py`, commit `4dd982b` |
| Duplicar | a | `core/proformas/servicios.py:666`, `core/proformas/views.py:94` |
| Editar | a | `core/proformas/servicios.py:643`, `core/proformas/views.py:213` |
| Enviar por correo (límite por empresa y auditoría) | a | `core/proformas/servicios.py:807`, `core/proformas/views.py:123` |
| Convertir en factura (borrador único, sin SRI, vínculo y «ya facturada») | a | `core/proformas/servicios.py:1105` y `:997`; `tests/test_proformas_conversion.py`, `tests/test_proformas_borrador.py` |
| Listado sin consultas por fila y con tope | a | `core/proformas/servicios.py:1399` (`MAX_FILAS`, `select_related`) |
| Prefijo `PRO-`, textos «Proforma» en PDF y correo, estado desde el que se convierte, orden del menú | d | Decisiones de la propietaria |

### Facturación — «Agilizar ingreso, precios por línea, creación inmediata de productos y clientes, duplicación y respaldos de cobro»

| Punto | Decisión | Evidencia |
|---|---|---|
| Precio y descripción por línea, con permiso | a | `core/pos/lineas_venta.py:1-40`, `tests/test_factura_lineas.py` |
| Selector «Incluye / No incluye IVA» | d | Contradice `CONTRATO-PRECIOS-CON-IVA.md`: decisión pendiente |
| Crear producto sin salir de la factura | a | `sale/admin/_producto_rapido.html` sobre `product_create` (`core/pos/views/product/views.py:174`), `tests/test_alta_producto_en_factura.py` |
| Crear cliente sin salir de la factura | a | `core/pos/views/sale/views.py:365` |
| Duplicar una factura («Usar como base») | a | `core/pos/static/sale/admin/js/list.js:134`, `tests/test_factura_base.py` |
| Respaldo del cobro al emitir | a | Enganche `cobros.registrar_al_emitir` (`core/pos/views/sale/views.py:284`); el interior es de inventario-cartera |
| Buscador de productos de la factura: consultas por fila | b (rendimiento) | `Product.toJSON` → categoría y 3 lecturas de la promoción (`core/pos/models.py:310-321`); con el término vacío devuelve el catálogo entero (`core/pos/views/sale/views.py:310`) |
| Listado de productos: consultas por fila | b (rendimiento) | `core/pos/views/product/views.py:127` |
| «Facturas emitidas»: consultas por fila | b (rendimiento) | `Sale.toJSON` → empresa, cliente, usuario, grupos, vendedor (`core/pos/models.py:1301`, `core/pos/views/sale/views.py:60`) |
| «Facturas emitidas» paginado en servidor | c/d | Igual que los listados de clientes: JS de la pantalla + encargo de volumen |

## 2. Hecho

Todas las brechas **b** de la tabla quedaron cerradas; lo marcado **a** no se tocó.

**Clientes y proveedores**
- Identificación comparada normalizada dentro de la empresa activa, por igualdad sobre el índice único
  (`core/pos/clientes.py` `con_identificacion`, `core/pos/proveedores.py` `con_identificacion`): validación remota y alta
  de la factura, pantalla de clientes (alta y edición), pantalla de proveedores y alta desde la compra. Lo escrito se
  pasa a mayúsculas y se busca sin espacios y con un solo espacio entre palabras, las dos formas en que se guarda: un RUC
  o cédula escrito con espacios encuentra al guardado; un pasaporte escrito «AB 123» encuentra «AB123», pero «AB123» no
  encuentra un «AB 123» guardado (haría falta una columna normalizada; no se añadió). Editar no choca consigo mismo; una
  ficha que no cambia de identificación no se compara (fichas antiguas con el mismo pasaporte con y sin espacio se siguen
  editando); la identificación de otra empresa no cuenta. (`d9b8572`, revisión `074f55e`)
- Repetido: la respuesta lleva `codigo` (`cliente_repetido` / `proveedor_repetido`) y `existente`, para que la pantalla
  ofrezca «usar el existente». La pantalla de clientes ya no muestra el texto de la base de datos; la carrera de dos
  pestañas (IntegrityError) responde igual. Sin permiso sobre la pantalla no se informa del existente. (`d9b8572`)
- Defecto encontrado de paso (pérdida de información): el perfil del cliente en el portal (`client/update/profile/`) no
  recibía su ficha y creaba otro cliente con la identificación vacía; ahora edita la suya y conserva identificación, tipo
  y envío de factura. (`d9b8572`)
- Crear cliente desde la cotización: el editor atiende `validate_client` y `create_client` con la misma alta rápida de la
  factura (movida a `core/pos/clientes.py` `alta_rapida` / `validacion_remota`; la factura responde igual), con permiso
  `add_client` y solo en la empresa en que se abrió el editor. (`cc9bc7d`)
- Listado y buscadores de clientes sin consultas por fila (`core/pos/listados.py`). (`901094b`)

**Cotizaciones** — sin cambios en el módulo (todo **a**); solo el buscador de clientes/productos del editor deja de hacer
consultas por fila y el alta de cliente descrita arriba.

**Facturación**
- Buscador de productos de la factura y de la cotización, listado de productos y «Facturas emitidas» sin consultas por
  fila; la respuesta JSON no cambia (`Product.get_price_promotion` usa el precio de la promoción ya anotado). (`901094b`)
- Sin cambios en totales, IVA, XML, SRI, secuenciales ni en el interior de `core/cobros`.

## 3. Contratos nuevos para Codex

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

## 4. Mediciones

Consultas SQL por petición, con N filas y con 3N (o 5N) filas; SQLite en memoria, datos ficticios
(`tests/test_cc_ventas_consultas.py`). «Antes» = el mismo caso sobre `fase/cierre-comercial` (la revisión volvió a
medirlo y coincide). Se midieron consultas, no tiempos: en SQLite en memoria el tiempo no es representativo; el coste
que crecía con las filas era el número de consultas. La prueba comprueba además que cada fila es exactamente el `toJSON`
del objeto leído sin precargas (también con una promoción inactiva y una segunda promoción vigente).

| Petición | Filas | Antes | Después |
|---|---|---|---|
| Listado de clientes (`/pos/client/`, `search`) | 5 → 15 | 22 → 52 | 8 → 8 |
| Buscador de clientes de la factura | 2 → 10 | 13 → 37 | 8 → 8 |
| Buscador de clientes de la cotización | 2 → 10 | 11 → 27 | 8 → 8 |
| Buscador de productos de la factura (término) | 3 → 9 | 19 → 43 | 7 → 7 |
| Catálogo de productos de la factura (término vacío) | 3 → 9 | 19 → 43 | 7 → 7 |
| Buscador de productos de la cotización | 3 → 9 | 16 → 34 | 7 → 7 |
| Listado de productos (`/pos/product/`, `search`) | 3 → 9 | 17 → 41 | 5 → 5 |
| «Facturas emitidas» (`/pos/sale/admin/`, `search`) | 2 → 6 | 23 → 55 | 9 → 9 |
| Listado de proveedores | 3 → 9 | 5 → 5 (ya constante) | 5 → 5 |

## 5. Pendiente real

| Punto | Tipo | Motivo |
|---|---|---|
| Prefijo `PRO-`, textos «Proforma» en PDF y correo, estado desde el que se convierte, orden del grupo del menú | decisión externa | Decisiones de la propietaria (nota del integrador) |
| Selector «Incluye / No incluye IVA» | decisión externa | Contradice `CONTRATO-PRECIOS-CON-IVA.md` |
| Clientes compartidos entre RUC fuera del piloto | decisión externa | Piloto por lista `FPA_CLIENTES_COMPARTIDOS` |
| Paginación en servidor de clientes, proveedores, productos, «Facturas emitidas» y del catálogo de productos con término vacío | interfaz (Codex) + encargo de volumen | Hoy DataTables pagina en el navegador; ya sin consultas por fila, pero paginar exige cambiar el JS de cada pantalla |
| Botón «Nuevo cliente» en el editor de cotizaciones y botones «Usar / Abrir el existente» | interfaz (Codex) | El backend ya responde (contratos 1–4) |
| Interior de los respaldos de cobro | fuera de alcance | `core/cobros` es del paquete inventario-cartera; la factura solo llama a `cobros.registrar_al_emitir` |

## 6. Pruebas

- Nuevas: `tests/test_cc_ventas_consultas.py` (consultas constantes, misma respuesta, aislamiento entre empresas),
  `tests/test_cc_ventas_duplicados.py` (repetido normalizado en factura, clientes, proveedores y compra; carrera de dos
  pestañas; edición; otra empresa; sin permiso; perfil del portal), `tests/test_cc_ventas_cliente_en_cotizacion.py`
  (alta, repetido, campos, validación, permiso `add_client`, otra empresa, empresa en que se abrió, factura sin cambios).
- Ajustada: `tests/test_revision_flujos.py` (la validación remota ahora además lleva el existente).
- SQLite: las 3 nuevas y las vecinas de la zona (clientes, clientes compartidos, cotizaciones/proformas, factura base y
  líneas, alta de producto, auditoría de ventas, compras, proveedores ATS, multiempresa, vistas sin sesión, recorridos,
  precios con IVA, suscripciones): 466, sin fallos (4 omitidas, propias de PostgreSQL).
- PostgreSQL 16: las 3 nuevas, 31 pruebas, sin fallos (tras la revisión, 34, sin fallos en SQLite y PostgreSQL; vecinas
  de clientes, proveedores, compras, cotizaciones, factura y multiempresa en SQLite sin fallos). `manage.py check` sin problemas y `makemigrations --check` sin
  cambios (el paquete no añade migraciones).

## 7. Revisión

- `074f55e`: el proveedor se guardaba con la comparación exacta mientras su validación remota ya comparaba con o sin
  espacios (un pasaporte «AB 123456» pasaba el guardado aunque la pantalla lo diera por repetido): ahora el guardado
  compara igual. Las fichas que no cambian de identificación no se comparan (clientes y proveedores), para no bloquear la
  edición de fichas antiguas. Pruebas: `TestProveedorRepetido::test_el_guardado_compara_como_la_validacion_remota`,
  `TestFichasAntiguas` y la comparación con `toJSON` en `tests/test_cc_ventas_consultas.py`.
