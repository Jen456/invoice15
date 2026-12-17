# Cierre comercial · paquete «ventas» (rama `cc/ventas`)

Bitácora del paquete: clientes y proveedores, cotizaciones y facturación (backend). La leen Codex (contratos) y el
integrador (tabla final). Estado: **en curso**.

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

(se completa a medida que se cierra cada punto)

## 3. Contratos nuevos para Codex

(pendiente)

## 4. Mediciones

(pendiente)

## 5. Pendiente real

(pendiente)

## 6. Pruebas

(pendiente)
