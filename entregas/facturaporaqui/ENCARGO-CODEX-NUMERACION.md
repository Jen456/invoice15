# Encargo para Codex — Pulido visual: Numeración, establecimientos del SRI e identidad por establecimiento

**Proyecto:** FacturaPorAquí (repo `Jen456/invoice15`)
**Rama de trabajo:** `fase/identidad-y-numeracion`. Se sube a GitHub cuando el backend termine sus pruebas. Trabaja en una rama propia `codex/pulido-numeracion` creada desde ella.
**Reparto:** Claude hizo la lógica, las rutas, los datos y una interfaz funcional. Tu tarea es **solo el pulido visual y la experiencia de uso**.
**Contrato definitivo:** `entregas/facturaporaqui/HANDOFF.md`, sección «Numeración en una pantalla e identidad por establecimiento (piloto)». Ahí están las rutas, los campos, las respuestas JSON, los estados y los mensajes exactos. Si este encargo y el HANDOFF difieren, manda el HANDOFF.

---

## 1. Contexto: por qué existe esta pantalla

Antes, la numeración de comprobantes se configuraba en tres sitios:
- el asistente, paso 3;
- «Otros comprobantes»;
- un formulario por punto, por tipo de comprobante y por ambiente en «Locales y puntos».

Un RUC con 3 establecimientos necesitaba decenas de envíos, y los usuarios confundían el «último usado» con el «próximo».

Ahora todo está en **una sola tabla**:
- **Filas:** establecimientos y sus puntos de emisión.
- **Columnas:** tipos de comprobante (factura, nota de crédito, retención, liquidación, nota de débito y guía).
- **Interruptor de ambiente:** Producción o Pruebas.
- **Qué escribe el usuario:** el **próximo número a emitir**, solo el número. El prefijo `004-001-` se muestra fijo.
- **Cómo se guarda:** en lote, con una revisión previa («Vas a configurar N numeraciones…») y una confirmación única.

La pantalla está en **piloto**: solo la ven las empresas con RUC en `FPA_NUMERACION_PILOTO`. Fuera del piloto, todo sigue igual que hoy.

## 2. Pantallas y archivos a pulir

| Pantalla | Ruta | Plantilla | Datos para JS |
|---|---|---|---|
| Numeración (tabla) | `/configuracion/numeracion/` | `core/configuracion/templates/configuracion/numeracion.html` | `/configuracion/numeracion/estado.json` |
| Establecimientos del SRI | `/configuracion/numeracion/sri/` | `core/configuracion/templates/configuracion/numeracion_sri.html` | `/configuracion/numeracion/sri.json` |
| Locales y puntos: logo y nombre comercial por establecimiento | `/configuracion/puntos/` | `core/configuracion/templates/configuracion/puntos.html` | `/configuracion/puntos/estado.json` |
| Asistente, paso 2 (enlace a Locales y puntos) y tarjeta «Otros comprobantes» (en el piloto lleva a Numeración) | `/configuracion/facturacion/paso/2/` | `core/configuracion/templates/configuracion/asistente.html` | — |
| Asistente, paso 1: pregunta «¿Es contribuyente especial?» (Sí/No) y resolución | `/configuracion/facturacion/paso/1/` | `asistente.html` + `_campos.html` | — |
| Estilos | — | `static/css/facturaporaqui.css` (clases nuevas: `fp-numeracion*`, `fp-celda*`, `fp-sri-*`, `fp-local-identidad`, `fp-punto-logo*`) | — |

Si quieres añadir JS, créalo en `static/configuracion/js/numeracion.js`, siguiendo el patrón de `puntos.js`. La pantalla **debe seguir funcionando sin JS**, con envío normal del formulario.

## 3. Qué pulir

### 3.1 Tabla de numeración
- **Escritorio (≥1024 px):** tabla compacta, con la primera columna (establecimiento o punto) fija al desplazar horizontalmente.
  - Fila de establecimiento: código y `etiqueta` (nombre comercial propio, nombre o dirección). La tabla no sabe cuál es la matriz (eso solo viene en la lista del SRI); el punto predeterminado trae `predeterminado: true` («Predeterminado»).
  - Debajo, sus puntos con sangría (código completo y `descripcion`).
- **Móvil (390 px):** **no** usar la tabla horizontal. Mostrar cada punto como una tarjeta plegable (`003-001 · Quito`), con un comprobante por renglón: nombre, casilla del próximo número y estado.
- **Estados de cada casilla:** con color **y** con texto o icono; nunca solo color. Contraste mínimo AA.
  - Sin configurar: gris, «Sin configurar».
  - Por confirmar: ámbar, «Por confirmar».
  - Confirmada: verde, «Confirmada».
  - En uso: azul, «En uso», con el último emitido aquí (`ultimo_emitido_completo`, p. ej. 004-001-000000009) y el mínimo (`minimo`).
  - Los textos de estado vienen en `estado_texto` (y el catálogo en `estados`); no los reescribas.
- **Casilla del número:**
  - Prefijo `004-001-` visible y fijo a la izquierda.
  - Solo dígitos (`inputmode="numeric"`).
  - Debajo, en pequeño, la vista del resultado: «Próxima: 004-001-000000010».
  - Si el número queda bajo el mínimo permitido, el error va en la misma casilla con el mensaje del contrato (`revision.errores[campo]`, p. ej. `proximo_retroceso`). Puedes avisar antes en el navegador con `minimo`, pero el servidor decide.
  - Conserva el `name` de cada casilla (`c-<id del punto>-<tipo>`) y el oculto con el valor mostrado (`o-<id del punto>-<tipo>`): el servidor lo usa para no confundir «sin tocar» con un retroceso.
- **Interruptor Producción/Pruebas:** visible arriba. Pruebas con aspecto secundario y la leyenda «Solo para ensayos; no son facturas reales».
- **«Empezar en 1 los vacíos»** por fila: un botón discreto (`<button name="uno_en_vacios" value="<id del punto>">` dentro del formulario de revisión) que solo rellena las casillas sin numeración y sin nada escrito; nunca toca las que ya tienen numeración. Con JS puedes rellenar en el navegador, pero sin JS debe seguir enviando `uno_en_vacios`.
- **Contador fijo abajo:** «3 cambios sin guardar · Revisar y guardar». Avisar si el usuario intenta salir con cambios sin guardar.

### 3.2 Revisión y confirmación
- Mostrar el resumen que devuelve el servidor (`revision.resumen` y `revision.acciones[].texto`, p. ej. «004-001 Factura → próxima 004-001-000000010»; las de solo confirmar dicen «(confirmar, sin cambiar el número)») como lista agrupada por punto (`acciones[].punto`). El origen está en `acciones[].origen` (`nuevo` u `otro_sistema`) si quieres mostrarlo aparte; no cambies el texto. Las notas (`revision.notas`) van debajo.
- Errores por casilla, resaltados y con enlace o foco a la casilla.
- Un solo botón «Confirmar y guardar» (POST `action=aplicar` con `confirmo=on`, las mismas casillas y los `o-` del envío de revisión, que devuelve `revision.originales`). También aparece sin acciones cuando `revision.completa_paso_3` es `true` («usar estos números» para terminar el paso 3 del asistente). Un 409 `envio_simultaneo` pide volver a revisar. Después, aviso de éxito claro y persistente con el mensaje del servidor («Numeración guardada en PRODUCCIÓN: 3 numeraciones.»).
- No inventar estados: lo que se muestra es lo que responde el servidor.

### 3.3 Establecimientos del SRI
- Botón «Traer establecimientos del SRI» (hoy un enlace a `/configuracion/numeracion/sri/`; con JS puedes pedir `sri.json`), con estado de carga. El SRI puede tardar hasta 8 s (corte del servidor).
- Lista con casillas. Cada establecimiento muestra código, nombre comercial del SRI (solo como referencia: **no se copia** al crear; el usuario lo pone luego en «Locales y puntos» si quiere), dirección, etiqueta «Matriz» si aplica, y su estado:
  - **ABIERTO:** marcado por defecto.
  - **CERRADO:** desmarcado, atenuado, con el aviso del servidor (`aviso` = mensaje `sri_cerrado`).
  - **Ya existe:** deshabilitado, con el aviso del servidor (`aviso` = mensaje `sri_existe`).
  - Usa `marcado`, `existe`, `abierto` y `matriz` del JSON; no recalcules.
- Si el SRI no responde, mostrar el mensaje del contrato (`mensaje`, con `codigo` `sri_tiempo`, `sri_conexion`, `sri_respuesta` o `sri_formato`; HTTP 502) con el botón «Reintentar» (`reintentar`). No usar una pantalla de error genérica.
- Al crear (POST `action=crear_desde_sri`, `sri` repetible con los códigos), puedes pedir confirmación en el navegador: «Se crearán 2 establecimientos con su punto 001».

### 3.4 Logo y nombre comercial por establecimiento (Locales y puntos)
- Una tarjeta por establecimiento con:
  - la miniatura del logo, o la del logo de la empresa con la etiqueta «Usa el logo de la empresa»;
  - el campo de nombre comercial (`tradename`, máximo 50; vacío = el nombre comercial de la empresa);
  - los botones «Subir logo», «Cambiar logo» y «Quitar logo».
- Indicar los límites antes de subir: PNG o JPG, máximo 2 MB.
- Recomendar logos livianos: un logo pesado infla el PDF.

### 3.5 Observaciones de la revisión de las capturas del prototipo (01/12)
- A 1366 px la barra lateral abierta **tapa el inicio de la página** (título «Numeración», el botón de ambiente y la primera columna de la tabla). La tabla debe empezar a la derecha de la barra lateral, o la barra debe empujar el contenido en vez de superponerse. Ojo: en las capturas `fullPage` de AdminLTE la barra lateral aparece superpuesta también por un artefacto de la captura; compruébalo en una ventana normal de 1366 px antes de cambiar el diseño.
- El texto de las casillas vacías («sin configurar», hoy el `placeholder`) se corta dentro del input: usa un texto corto («—» o vacío) porque el estado ya se ve arriba de la casilla.
- La columna «Guía de remisión» queda fuera de la pantalla sin aviso: indica que hay desplazamiento horizontal o compacta las columnas.
- «Agregar un punto de emisión» repite un formulario completo por cada establecimiento. Haz **un solo formulario** con un selector de establecimiento, o un botón «+ Punto» en la fila de cada establecimiento de la tabla que abra un formulario pequeño. No cambies los nombres de los campos ni las acciones del contrato (`action=agregar_punto`, `p-establishment`, `p-code`, `p-description`); si quitas el texto «Agregar punto a 002», ajusta `tests/test_numeracion.py::TestTabla::test_la_pantalla_html_funciona_sin_js` en el mismo commit.
- En la celda «En uso», el texto de ayuda («Último emitido aquí… · Otro sistema · mínimo 46») ocupa 4 líneas. Resúmelo en una línea con el detalle en un tooltip accesible.

## 4. Qué NO tocar

- La lógica de Python, los modelos, las migraciones, las vistas, los servicios y las reglas de numeración.
- Los nombres de campos y de acciones (`action=…`), las rutas, las claves del JSON y los **mensajes exactos** del contrato. Si un texto no te convence, propónlo en el informe sin cambiarlo.
- Los PDF o RIDE y sus plantillas: no se rediseñan en este encargo.
- Las pantallas de empresas fuera del piloto: deben verse **idénticas** a hoy.
- No añadir librerías externas ni CDN. Usar Bootstrap y AdminLTE, que ya están en el proyecto.
- No poner botones que simulen guardar sin respuesta real del servidor.

## 5. Cómo probar

1. Ejecuta las pruebas del proyecto. Deben seguir pasando: `tests/test_numeracion.py`, `tests/test_catastro_sri.py`, `tests/test_identidad_establecimiento.py`, `tests/test_puntos_por_usuario.py`, `tests/test_configuracion_facturacion.py`, `tests/test_frontend_*.py` y la suite completa antes de entregar. Algunas pruebas buscan textos y atributos del HTML: `name="c-…" value="…"`, `name="o-…"`, «Revisar cambios», «Empezar en 1 los vacíos», «Confirmar y guardar», «Traer establecimientos del SRI», «Agregar punto a 002», el `name="sri" value="004" id="fp-sri-004" checked`, «Ir a Numeración», «Guardar nombre comercial», `name="tradename"`, «Subir logo», «Quitar logo», `aria-invalid="true"` y los radios `id_es_contribuyente_especial_0/1`. Si cambias uno, ajusta la prueba en el mismo commit y dilo en el informe.
2. Revisa en la vista previa local con datos **ficticios** (nunca datos reales): una empresa con 3 establecimientos, uno con 2 puntos, que tenga casillas en los cuatro estados. En la VM101: `/root/invoice15/herramientas/previa_numeracion.sh` (127.0.0.1:8791, `dueno.demo`, clave en `/root/invoice15/vista-previa-numeracion/dueno.txt`; la lista del SRI sale de la caché de la vista previa, sin llamar al SRI) y las capturas de base con `/root/capturas/fpa-numeracion.mjs` (salida en `/root/invoice15/entregas-numeracion/capturas/`).
3. Saca capturas a **1366 px** y **390 px** de:
   - la tabla;
   - la revisión con un error;
   - la lista del SRI con un establecimiento abierto, uno cerrado y uno ya existente;
   - la tarjeta de logo.
4. Comprueba navegación con teclado, foco visible, etiquetas en las casillas (hoy `<label class="sr-only">Próximo número de Factura en 004-001</label>`; puede ser `aria-label` con el mismo texto) y lectores de pantalla en los estados.

## 6. Entrega esperada

- La rama `codex/pulido-numeracion` con commits pequeños.
- Un informe breve con:
  - qué cambiaste;
  - las capturas antes y después;
  - el resultado de las pruebas;
  - cualquier texto que propongas cambiar.

Claude revisa e integra. La publicación al piloto (empresas de la cuenta pedestaltek) la aprueba SuproHosting.
