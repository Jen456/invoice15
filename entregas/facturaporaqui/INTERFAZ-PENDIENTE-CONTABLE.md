# Interfaz pendiente del recorrido contable · lista única

18/11/2026 · rama `fase/contable-3-recorrido`, unión de la ola 2 (`f3d3a91`: P1, P2, P3, P7, P8, P4, P5, P6, U1, U2 y
U3 sobre `5850f67`, que ya traía P0, P9, P10, P14 y lo publicado en `f2f4e92`). Junta, sin repetir, las listas que dejó
cada paquete (`/root/invoice15/contable/entrega-recorrido/interfaz-pendiente/{P1..P8,U1..U3}.md`, fuera del repositorio,
con las respuestas completas y los registros de donde salieron). Hay **una entrada por pantalla**: qué es y de quién,
qué endpoints consume, qué campos usa, un ejemplo de respuesta y lo que todavía falta, separado en «servidor» (una ruta o
un campo que la API no da) y «diseño» (Codex). Cuando dos paquetes describían lo mismo (por ejemplo el aviso
`cuenta_con_detalle`, la marca «Sin respaldo» o la forma del expediente), queda en una sola entrada y las demás la citan.

Los ejemplos son **respuestas reales** de las rutas, sacadas por las pruebas o por el navegador de cada paquete con
datos ficticios (DEMOSTRACIÓN 0990000111001, OTRA-DEMO 0990000222001 y usuarios creados por las pruebas; la apertura
didáctica de C6-A §4: Bancos 5 000, Clientes 3 000, Inventario 2 000; Proveedores 2 500, Capital 6 500, Resultados
acumulados 1 000; corte 31/12/2025). Se recortan con «…». Los id son de cada corrida.

Quién diseña: Codex. Lo que dice «construida» ya funciona con las clases compartidas `fp-work-*` y una hoja propia bajo
`static/contabilidad/css/`; Codex puede rehacer el marcado **sin cambiar** los `name` de los campos, los `data-fp-*`,
`data-panel`/`data-paso`, los contenedores `#fp…` ni las rutas (los vigilan `tests/test_pagina_*.py` y
`tests/test_paginas_contables.py`). Prototipos aprobados: `propuestas/apertura-contable/` (asistente de apertura, ya
portado por U2). Referencia visual: `propuestas/fase-contable/{plan-cuentas,asiento,diario,mayor,balance,kardex}.html`
(datos estáticos; no cubren borradores, referencia, reverso ni auxiliares).

## 0. Reglas comunes (valen para todas las entradas)

- Cliente: `window.FpContable` (`static/contabilidad/js/api.js`); ninguna pantalla llama a `fetch`. `fp.leer`,
  `fp.enviar`, `fp.subir` añaden `?empresa=<id>` a la consulta **y** `empresa` al cuerpo, el `X-CSRFToken` y la `clave`
  del `fp.clavero`.
- `clave` de 8 a 40 caracteres por formulario: la misma en cada reintento del mismo envío (409 `reintentar`, red, 5xx),
  nueva tras un éxito, al abrir otro formulario de alta o al elegir otro archivo. Un 200 con `repetido: true` es el mismo
  envío ya aplicado (doble clic sin duplicar).
- `version` leída y devuelta. 409 `version` trae el recurso de ahora (`r.datos`): mostrarlo y ofrecer recargar, sin
  pisar lo escrito.
- Importes como texto con dos decimales (`fp.formato.importe`; al escribir, `fp.formato.importeEscrito`, nunca un número
  de JavaScript). `null` = desconocido: «pendiente» o «sin dato», **nunca cero**. En el mayor y el balance, saldo con
  signo: positivo deudor, negativo acreedor.
- 400 `validacion` con `errores {campo: [textos]}`, todos a la vez: `fp.pintarErrores` junto a su campo o a su fila
  (`lineas.2.debe`, `filas.7.codigo`, `decisiones.0.motivo`, `auxiliares.0.tercero.identificacion`) y lo escrito se
  conserva. El error de un archivo va **siempre** en `errores.archivo` (P9) y el archivo elegido no se pierde.
- 409 `empresa_cambiada` → «Recargar la empresa activa»; 409 `estado` (`estado`, `permitidos`) → volver a leer;
  409 `datos_por_completar` → enlazar `faltan[].url`; 403 `sin_permiso`, `plan` o `causa: licencia` → su texto, sin
  reintento. Respuesta que no es JSON (413 de nginx, 403 de CSRF, 302 al inicio de sesión) → aviso y, salvo el 413,
  «Volver a cargar la página», sin perder lo escrito.
- `provisional: true` es un aviso con sus `causas`/`causas_detalle` (`motor_pendiente`, `pendientes_de_confirmar`,
  `aplicaciones_sin_contabilizar`…), no un error. Todo rango posterior al corte sale provisional por `motor_pendiente`
  mientras el motor de reglas espera la matriz del contador (D7).
- Los id de `api/asientos/` son **de expediente**; los de `api/diario/`, **de asiento**.
- Acciones: se pintan solo si `fp.pagina.funciones.<función>.acciones.<acción>` **y** las `capacidades` del recurso lo
  dejan. Con el plan vencido (solo consulta) todas son falsas y un envío responde 403 `plan`.
- Marca «Sin respaldo» (P14): se pinta cuando `sin_respaldo === true`, en la lista y en el detalle; `null` no se pinta.
- `url` solo en `faltan[]` y `avisos[]` de capacidades (K9); los recursos sin página propia (lotes, respaldos,
  aplicaciones) llevan `url: null` y `recurso {tipo, id, api}`.
- Sin exportaciones, sin mayor por terceros y sin pantalla del complemento en esta entrega (C12): los botones «Vista
  previa del reporte» y «Exportar» de las maquetas no se pintan.

## 1. Índice

| N.º | Pantalla | URL | Pinta | Estado (cierre contable, ola 3 unida) | API (bajo `/contabilidad/api/`) |
|---|---|---|---|---|---|
| 2 | Inicio contable | `/contabilidad/inicio/` | U3 | construida | `inicio/`, `capacidades/` |
| 3 | Plan de cuentas | `/contabilidad/cuentas/` | U1 | construida | `cuentas/`, `cuentas/<id>/`, `cuentas/clasificar/` |
| 4 | Importar el plan | `/contabilidad/cuentas/importar/` | U1 | construida | `cuentas/importar/…` |
| 5 | Asistente de apertura | `/contabilidad/apertura/` | U2 | construida, sin el panel de auxiliares ni el detalle nuevo de P2, P3, P7 y P8 (5, primera lista) | `apertura/…`, `apertura/guarda-importacion/` |
| 6 | Detalle de la cuenta (auxiliares), dentro del asistente | `#fpAperturaAuxiliares` | U4 | construida funcional (U4, ola 3); diseño de Codex | `apertura/<id>/auxiliares/`, `apertura/auxiliares/<id>/…`, `apertura/partidas/<id>/anular/`, `apertura/<id>/importar/` (`tipo=auxiliares`) |
| 7 | Cartera inicial (cobros y pagos) | `/contabilidad/apertura/cartera/` | U4 | construida funcional (U4, ola 3); diseño de Codex | `apertura/cartera/…` |
| 8 | Documentos anteriores al corte | `/contabilidad/apertura/historico/` | U6 | construida funcional (U6 con P11, ola 3); diseño de Codex | `apertura/cobertura/`, `apertura/guarda-importacion/`, `apertura/historico/…` (P11) |
| 9 | Libro diario | `/contabilidad/diario/` | U3 | construida | `diario/`, `integridad/`, `cuentas/` |
| 10 | Ficha del asiento | `/contabilidad/diario/<id>/` | U3 | construida (reverso con P6) | `diario/<id>/`, `diario/<id>/reversar/` |
| 11 | Libro mayor | `/contabilidad/mayor/` | U5 | construida funcional (U5, ola 3); diseño de Codex | `mayor/` |
| 12 | Balance de comprobación | `/contabilidad/balance/` | U5 | construida funcional (U5, ola 3); diseño de Codex | `balance/` |
| 13 | Borradores y asientos registrados | `/contabilidad/asientos/` | U5 | construida funcional (U5, ola 3); diseño de Codex | `asientos/`, `asientos/<id>/` |
| 14 | Asiento nuevo y edición del borrador | `/contabilidad/asientos/nuevo/` (`?expediente=<id>`) | U5 | construida funcional (U5, ola 3); diseño de Codex | `asientos/manuales/…`, `asientos/<id>/confirmar/` |
| 15 | Kardex por producto | `/contabilidad/kardex/` | Codex (plantilla publicada) | cambio pendiente (P2) | `kardex/movimientos/…` |
| 16 | Ficha de la compra importada | `/importacion/documentos/<id>/compra/` | P7 (excepción C11) | pintada; revisión de Codex | `importacion/api/documentos/<id>/compra/` |
| 17 | Ficha de la retención recibida (07) | `/importacion/documentos/<id>/retencion-recibida/` | P7 (excepción C11) | pintada; revisión de Codex | (formulario de la página) |
| 18 | Incorporar un lote | `/importacion/lotes/<id>/incorporar/` | P7 (excepción C11) | pintada; revisión de Codex | (plan del lote, `importacion-masiva.js`) |
| 19 | Ficha del documento importado y bandejas | `/importacion/documentos/<id>/`, bandejas | Codex | **pendiente** (servidor y diseño) | — |
| 20 | Corregir la apertura confirmada (Parte E) | dentro de `/contabilidad/apertura/` | Codex | **pendiente** (API de P12 hecha y encendida; sin pantalla, H8) | `apertura/<id>/impacto/`, `apertura/<id>/ajustes/`, `apertura/ajustes/<id>/reversar/`, `apertura/<id>/sustituir/`, `apertura/<id>/reversar/` |

## 2. Inicio contable — `/contabilidad/inicio/`

- **Pinta:** U3 (`inicio.html`, `inicio.js`, `libro_comun.js`, `css/libro.css`; `#fpInicio`). **Construida.**
- **Para abrir:** uno de `view_kardex`, `view_revision`, `view_cuenta` (Propietario, Administrador, Contador, Consulta).
- **Endpoint:** `GET api/inicio/` (C1 de V9, sin cambios en esta entrega) y las funciones de `fp.pagina.funciones`
  (`plan_cuentas`, `importar_cuentas`, `apertura`, `diario_mayor`, `cartera_inicial`, `asientos_manuales`, `historico`).
- **Campos:** `empresa.nombre`; `etapas.plan_cuentas {estado: sin_configurar | configurado | importado | no_disponible,
  cuentas, importado_en, causa}`; `etapas.apertura {estado: sin_configurar | pendiente | en_revision | confirmada |
  no_disponible, fecha, causa}`; `etapas.conciliacion {estado, causa}`; `acceso.funciones.<f> {estado, texto, acciones,
  faltan[], avisos[]}`; `pendientes[] {origen, codigo, titulo, cantidad, url}`; `origenes[]`.
- **Lo que pinta:** tres tarjetas de etapa y los **seis pasos de la orden** (plan · cómo empezar y corte · saldos y
  auxiliares · revisar y confirmar · asiento inicial, diario, mayor y balance · operación posterior), cada uno `hecho`,
  `siguiente`, `pendiente` o `no_disponible` (`FpLibro.pasos`), con enlaces solo a lo que el rol abre; avisos y datos por
  completar de esas funciones, sin repetir. Con la apertura confirmada, el paso 5 enlaza «Diario del corte»
  (`/contabilidad/diario/?tipo=apertura&desde=<corte>&hasta=<corte>`). Con P4 y P6 unidos, la operación posterior enlaza
  a la cartera inicial y al asiento manual.
- **Avisos que llegan aquí (y a la cabecera de cada página por `fp_acceso`):** los de `funciones.apertura.avisos[]`;
  desde P8, `detalle_distinto_de_la_cuenta` (una cuenta de la apertura confirmada declara hoy otro auxiliar):

```json
{"codigo": "detalle_distinto_de_la_cuenta",
 "texto": "1 cuenta(s) de la apertura confirmada declaran hoy un auxiliar distinto del detalle que se fijó al confirmarla: la apertura conserva el suyo y el asiento inicial no cambia. Para que la apertura adopte el auxiliar de la cuenta hay que sustituirla.",
 "cantidad": 1, "url": "/contabilidad/apertura/",
 "recurso": {"tipo": "apertura", "id": 1, "api": "/contabilidad/api/apertura/1/lineas/"}, "decision": null}
```

  De `funciones.cartera_inicial.avisos[]` (P4): `aplicaciones_sin_contabilizar` y `aplicaciones_sin_respaldo`, con
  `cantidad` y `url`. Puede salir junto a `cuentas_sin_auxiliar`, que todavía mira solo el plan de hoy (P13).
- **Ejemplo** (`GET api/inicio/`, OTRA-DEMO vacía; `acceso` recortado):

```json
{"empresa": {"id": 2, "ruc": "0990000222001", "nombre": "OTRA-DEMO S.A."},
 "capacidades": {"revision": true, "libros": true, "kardex": true, "plan_cuentas": {"ver": true, "editar": true}},
 "etapas": {"plan_cuentas": {"estado": "sin_configurar", "cuentas": null, "importado_en": null, "causa": null},
            "apertura": {"estado": "sin_configurar", "fecha": null, "causa": null},
            "conciliacion": {"estado": "no_disponible", "causa": "Bancos y conciliación están en construcción. …"}},
 "pendientes": [], "origenes": ["revision", "capturas", "importacion"], "acceso": "…"}
```

- **Falta (servidor):**
  1. `etapas.apertura.modalidad` (`saldos | historial`) y `etapas.apertura.id`: hoy el paso 2 no distingue «saldos
     respaldados por estados financieros» de «reconstrucción histórica».
  2. `etapas.apertura.sin_saldos` y `etapas.apertura.asiento {id, numero}` (null sin saldos): con ellos el paso 5 diría
     «La confirmación registró el asiento inicial N.º …» (enlazado a su ficha) o «La empresa empezó sin saldos: no hay
     asiento inicial» (REV-U3-1). Hoy no afirma el asiento.
  3. `etapas.libro {asientos, borradores, ultimo {id, numero, fecha}}` y `etapas.cartera_inicial {saldo, aplicado}`:
     sin ellos el paso 6 nunca sale `hecho`.
  4. `faltan[].url` y `avisos[].url` de `cartera_inicial`, `asientos_manuales` e `historico` (hoy solo los de `cuentas`
     y `apertura`, K9).
- **Falta (diseño):** el recorrido de pasos (no hay componente «stepper»; hoy `ol.fp-work-list` con borde por estado y
  `fp-work-tag[data-state]`), las tarjetas de etapa (`fp-work-stats`) y la marca del paso siguiente
  (`aria-current="step"`).

## 3. Plan de cuentas — `/contabilidad/cuentas/`

- **Pinta:** U1 (`cuentas.html`, `cuentas.js`, `cuentas_comun.js` = `window.FpCuentas`, `css/cuentas.css`;
  `#fpCuentas`). **Construida.** `?q=` abre con esa búsqueda; **`?cuenta=<id>` abre esa cuenta en el editor** (la usa el
  asistente de apertura para la cuenta sin clase o sin auxiliar: `fp.paginaUrl('cuentas', {}, {cuenta: id})`).
- **Para abrir:** `view_cuenta`; escribir según `funciones.plan_cuentas.acciones` y `capacidades {crear, editar,
  importar}` de `GET cuentas/`.
- **Endpoints:** `GET api/cuentas/` (la lista entera, una vez y tras cada cambio) y `GET api/cuentas/?q=`;
  `POST api/cuentas/` `{clave, codigo, nombre, tipo, padre_id}`; `PATCH api/cuentas/<id>/` `{version, nombre?, tipo?,
  padre_id?, clase?, auxiliar?, activa?, motivo?}` (solo lo que cambió; `motivo` solo con un cambio de auxiliar);
  `POST api/cuentas/clasificar/` `{cuenta_id, version, clase, incluir_descendientes}`.
- **Campos:** `cuentas[] {id, codigo, nombre, padre_id, tipo, activa, clase, auxiliar, hijas, version}`; del PATCH,
  `cuenta` y, **solo si hay algo que avisar**, `avisos[]` (P8; leer `respuesta.avisos || []`).
- **Cambiar el auxiliar tras confirmar la apertura (P8, decisión C5):** se puede, con `motivo` opcional (hasta 300,
  espacios colapsados; 400 en `errores.motivo` si no es texto, pasa de 300 o trae controles). Si la cuenta está en la
  apertura confirmada y su auxiliar nuevo difiere del detalle fijado, el 200 trae el aviso `apertura_conserva_detalle`
  (informativo: el cambio se guardó; enlazar a la apertura) y la apertura anota el evento `auxiliar_de_cuenta_cambiado`
  (entrada 5, historial). El 409 `cuenta_con_detalle` (auxiliares vigentes o líneas con tercero) tiene **una salida**
  desde REV-P8-1: hacia la naturaleza de todo ese detalle; su `error` la nombra y la pantalla lo pinta tal cual.

```json
200 {"cuenta": {"id": 2, "codigo": "1.1.01", "nombre": "Caja", "padre_id": 1, "tipo": "movimiento", "activa": true,
                "clase": "activo", "auxiliar": "cliente", "hijas": 0, "version": 2},
     "avisos": [{"codigo": "apertura_conserva_detalle",
                 "texto": "La apertura confirmada conserva para esta cuenta el detalle que fijó al confirmarse (sin auxiliar); el auxiliar nuevo (clientes) vale desde ahora. El asiento inicial y los asientos anteriores no cambian: para que la apertura adopte el auxiliar nuevo hay que sustituirla.",
                 "apertura_id": 1, "linea_id": 1, "detalle_fijado": ""}]}
409 {"error": "La cuenta tiene detalle que depende de su auxiliar (auxiliares de la apertura o líneas con tercero): el auxiliar no se cambia, salvo para declarar el de ese detalle (clientes).",
     "codigo": "cuenta_con_detalle", "auxiliares": 2, "lineas_con_tercero": 0, "cuenta": {"id": 4, "codigo": "1.1.03", "nombre": "Clientes", "…": "…"}}
409 {"error": "Otra persona cambió esta cuenta mientras la editabas: revisa cómo quedó y vuelve a intentarlo.", "codigo": "version",
     "cuenta": {"id": 21, "codigo": "1.1.02", "nombre": "Bancos (otra persona)", "…": "…", "version": 3}}
409 {"error": "La cuenta está en la apertura confirmada, que se validó con su clase: no puede pasar entre balance y resultados. Corrige la apertura con un ajuste o una sustitución.",
     "codigo": "apertura_confirmada", "cuenta": {"…": "…"}}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion", "errores": {"activa": ["Desactiva primero sus cuentas hijas."]}}
```

- **Falta (servidor):**
  1. `coincide: true` (o la lista de ids que coinciden) en `GET cuentas/?q=`: hoy la búsqueda devuelve lo que coincide y
     sus antepasadas sin distinguirlas, y la pantalla repite la comparación del servidor (`FpCuentas.coincidencias`, como
     `cuentas._plano`); si el servidor cambia cómo busca, hay que cambiar también esa función.
  2. `clase` y `auxiliar` en `POST cuentas/`: hoy el alta son dos envíos (POST y PATCH) y entre uno y otro la cuenta
     existe sin clase.
  3. El rastro de cambios de una cuenta: la auditoría `cuenta_modificada` no tiene lectura. Propuesta:
     `GET cuentas/<id>/historia/` → `cambios[{campo, anterior, nuevo, usuario, fecha, motivo}]`.
  4. `POST cuentas/clasificar/` dice cuántas cambiaron (`clasificadas`), no cuáles: la pantalla relee el plan.
  5. Un filtro `GET cuentas/?tipo=movimiento&activa=1&q=` con paginación: lo piden también el asistente (fila de saldos),
     el diario (selector) y el asiento manual; hoy todos bajan el plan entero.
- **Falta (diseño):** el árbol, las cifras y la tarjeta de cada cuenta a 360 px (hoy `fp-work-cards`, larga con muchas
  cuentas); el formulario de alta y edición con clase, auxiliar y motivo (no está en ninguna maqueta).

## 4. Importar el plan de cuentas — `/contabilidad/cuentas/importar/`

- **Pinta:** U1 (`cuentas_importar.html`, `cuentas_importar.js`; `#fpCuentasImportar`). **Construida.** `?lote=<id>`
  vuelve a abrir un lote.
- **Para abrir:** `add_cuenta`.
- **Endpoints:** `POST api/cuentas/importar/` (multipart `archivo, clave`; anuncia `fp.pagina.limites.tabla.texto`:
  CSV UTF-8 o XLSX, 2 MB y 5 000 filas; más de 2 MB se avisa antes de enviar), `POST api/cuentas/importar/<id>/mapeo/`
  `{codigo, nombre, padre, tipo, clase}` (`null` = sin columna), `GET api/cuentas/importar/<id>/`,
  `POST api/cuentas/importar/<id>/confirmar/` `{clave, duplicadas: omitir | actualizar_nombre}`.
- **Campos:** `lote {id, estado, archivo, columnas, encabezados[], muestra[][], filas[{fila, codigo, nombre, padre, tipo,
  clase, estado, errores[]}], resumen {validas, con_error, duplicadas, faltan_columnas[], texto}}`; al confirmar,
  `{estado: confirmado, duplicadas, creadas, actualizadas, omitidas, confirmado_en}`.

```json
400 {"error": "El CSV no está en UTF-8: en la hoja de cálculo, guárdalo como «CSV UTF-8» o sube el XLSX.", "codigo": "formato",
     "errores": {"archivo": ["El CSV no está en UTF-8: en la hoja de cálculo, guárdalo como «CSV UTF-8» o sube el XLSX."]}}
200 {"lote": {"id": 1, "estado": "vista_previa", "archivo": "plan-con-errores.csv",
              "columnas": {"codigo": "Código", "nombre": "Nombre", "padre": null, "tipo": "Grupo", "clase": "Clase"},
              "encabezados": ["Código", "Nombre", "Grupo", "Clase"], "muestra": [["1", "ACTIVO", "G", "activo"], "…"],
              "filas": [{"fila": 5, "codigo": "1.2.02", "nombre": "Vehículos", "padre": "1.2", "tipo": null, "clase": "activo", "estado": "error",
                         "errores": ["Tipo no reconocido («X»): escribe grupo o movimiento."]}, "…"],
              "resumen": {"validas": 2, "con_error": 3, "duplicadas": 1, "faltan_columnas": [], "texto": null}}}
200 {"lote": {"id": 2, "estado": "confirmado", "archivo": "plan-bueno.csv", "duplicadas": "actualizar_nombre", "creadas": 4,
              "actualizadas": 1, "omitidas": 0, "confirmado_en": "2026-11-18"}, "repetido": false}
```

- **Comportamiento ya resuelto en la pantalla:** con una columna cambiada y sin aplicar, «Crear» queda desactivado con su
  motivo (la confirmación usa el mapeo guardado); sin las columnas obligatorias no se revisa ninguna fila (`filas: []`) y
  se piden; `filas_con_error`, `faltan_columnas` y `plan_cambiado` vuelven a leer el lote.
- **Falta (servidor):** (a) `errores_por_campo {codigo|padre|tipo|clase: [textos]}` en cada fila para marcar la celda;
  (b) una lista de lotes en vista previa (si se pierde `?lote=`, el lote queda sin abrir: hoy no se borran, C3 «sin
  decidir»); (c) una columna `auxiliar` en la importación (H9: hoy el plan importado llega con `auxiliar=''`);
  (d) `total_filas` en `dict_lote` (cuántas filas trae el archivo también cuando faltan columnas); (e) el resultado no
  trae las cuentas creadas.
- **Falta (diseño):** la subida (la maqueta `ux-v9` acepta `.xls`, que el servidor no lee), la tabla de filas a 360 px y
  el resultado. Fuera del alcance de U1 y sin tocar: con el plan vencido, la opción «Omitirlas» de las repetidas sigue
  activa aunque «Crear» está desactivado.

## 5. Asistente de apertura — `/contabilidad/apertura/`

- **Pinta:** U2 (`apertura.html`, `apertura.js`, `apertura_comun.js` = `window.FpApertura`, `css/apertura.css`;
  `#fpApertura`). **Construida**, con el diseño aprobado de `propuestas/apertura-contable/` portado a `.fp-apertura`,
  salvo el panel de auxiliares del paso 3 (entrada 6, U4). Pasos `elegir | saldos | auxiliares | revisar | resultado`.
- **Para abrir:** `view_apertura`; escribir según `funciones.apertura.acciones` (`preparar`, `confirmar`; el `acceso`
  vivo de `GET apertura/`) y `capacidades` de la apertura.
- **Endpoints (C6-A §6.6, existen):** `GET, POST api/apertura/`, `GET, PATCH api/apertura/<id>/`,
  `GET api/apertura/<id>/lineas/`, `POST api/apertura/<id>/{importar,mapear,validar,enviar,devolver,descartar,confirmar,
  respaldos}/`, `GET api/apertura/importar/<lote>/`, `POST api/apertura/respaldos/<id>/anular/`,
  `GET api/apertura/respaldos/<id>/descargar/`; `POST api/apertura/guarda-importacion/` (P7).
- **Lo que el servidor ya da y U2 todavía no pinta** (U2 se construyó sobre `5850f67`, en paralelo con P2, P3, P7 y P8;
  comprobado con `grep` en `apertura.js` y `apertura_comun.js` de `f3d3a91`): hoy esas advertencias y esos bloqueos
  salen con su `texto` general, sin su detalle. Lo puede hacer U2 en una pasada posterior o U4 junto al panel:
  1. las tablas `productos[]` de las advertencias y bloqueos del inventario (P2, 5.4), con «Anular en el kardex» para
     los `movimientos` que no están en `de_otra_apertura`;
  2. `cuentas[]`, `falta` y `sobra` de la cobertura y de `auxiliar_no_concilia` / `auxiliar_incompleto` (P3, 5.3);
  3. la marca «La cuenta declara hoy: …» con `detalle_difiere` y `auxiliar_de_la_cuenta` en las líneas de una apertura
     confirmada, y el texto del evento `auxiliar_de_cuenta_cambiado` en la historia (P8, 5.2 y 5.5);
  4. el interruptor de la guarda de la importación (P7, 5.4), aquí o en la entrada 8;
  5. el texto del detalle `kardex` del evento `confirmada` (P2, 5.5).

### 5.1 Elegir inicio (paso 1)

- **Campos:** `modalidad` (`saldos` / `historial`), `fecha_corte` o `historial_desde` + `historial_hasta`, `fuente`,
  `fuente_detalle`, `sin_saldos?` (solo con «inicio de actividades»). De la respuesta: `configuracion {version,
  modalidad, fecha_corte, contabilidad_desde, operaciones_desde, historial_desde, historial_hasta, guarda_importacion}`,
  `apertura {id, version, estado, sin_saldos, …, excepcion_respaldo}`, `repetido`.

```json
201 {"configuracion": {"version": 1, "modalidad": "historial", "fecha_corte": "2024-12-31", "contabilidad_desde": "2025-01-01",
                       "operaciones_desde": "2025-07-01", "historial_desde": "2025-01-01", "historial_hasta": "2025-06-30",
                       "guarda_importacion": false},
     "apertura": {"id": 2, "version": 1, "estado": "borrador", "fuente": "sistema_anterior", "…": "…", "excepcion_respaldo": null}, "repetido": false}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"fecha_corte": ["La fecha de corte no puede ser futura."], "fuente": ["Elige la fuente de los saldos."]}}
```

- **Falta (servidor):** las listas de valores (fuentes, modalidades, resultado del ejercicio, modo del inventario,
  ámbitos que pueden no aplicar) no se publican: la pantalla las repite del modelo (`FpApertura.FUENTES`…;
  `test_pagina_apertura::TestPlantilla::test_valores_del_modelo` avisa si cambian). Propuesta: `opciones {fuentes:
  [[valor, texto]], resultados, inventario, ambitos}` en `GET apertura/`.
- **Falta (diseño):** el resumen de «ya hay una apertura» y los 409 `apertura_existente`, `apertura_confirmada`,
  `datos_por_completar` y `rango_solapado`; la fecha usa `<input type="date">` (formato del navegador).

### 5.2 Corte y saldos: importar el balance, corregir por fila, capturar a mano y encabezado (paso 2)

- **Campos del lote de saldos:** cifras (`validas`, `sin_cuenta`, `de_grupo`, `duplicadas`, `con_error`, `omitidas`,
  debe, haber, diferencia), `columnas.codigo|rubro|debe|haber|saldo` y, por fila, cuenta de destino, «omitir» con motivo,
  «sumar con la otra fila de esa cuenta» y «es el resultado del ejercicio». Las decisiones viven en la pantalla hasta que
  `mapear` termina bien (C10): `POST apertura/<id>/mapear/` `{version, lote_id, columnas?, decisiones: [{fila,
  cuenta_id?, omitir?, motivo?, agrupar?, es_resultado_ejercicio?}]}` o, a mano, `{version, lineas: [{cuenta_id, rubro,
  debe, haber, es_resultado_ejercicio?}]}` (conjunto completo; lo que se quita se retira). Errores `decisiones.<i>.<campo>`
  a su fila (`FpApertura.erroresDelLote`), `lineas.<i>.<campo>`, `ambitos_no_aplican.<i>.nota|ambito`.
- **Encabezado:** `PATCH apertura/<id>/` con solo lo que cambió: corte o final del historial, fuente, detalle,
  resultado del ejercicio y acumulado, **modo del inventario** y ámbitos que no aplican con su nota.
  - **Modo del inventario (P2):** `inventario_modo` = `solo_conciliar` (por defecto) | `reiniciar_kardex`; el valor llega
    en `apertura.inventario_modo`. Se ofrece solo si una línea va a una cuenta con auxiliar `inventario`. Textos
    propuestos: «Solo conciliar: la apertura no cambia el kardex ni el stock: solo compara el inventario inicial con
    ellos.» / «Reiniciar el kardex: al confirmar, el kardex de cada producto empieza el {contabilidad_desde} con la
    cantidad y el costo del inventario inicial (los almacenes se suman). El stock no cambia.»
- **Líneas:** `GET apertura/<id>/lineas/?pagina=&por_pagina=500`; «Detalle necesario» con `detalle` y
  `auxiliares.estado`; enlace a la cuenta sin clase (`?cuenta=<id>` de la entrada 3). En una apertura que ya no está en
  preparación, cada línea trae además (P8) `auxiliar_de_la_cuenta` (lo que la cuenta declara hoy; `''` sin auxiliar) y
  `detalle_difiere` (la línea no retirada fijó otro detalle): pintar «La cuenta declara hoy: {auxiliar}» junto al
  detalle; el que vale sigue siendo `detalle`; sin botón para adoptarlo (eso es la sustitución, P12).

```json
200 {"apertura": {"id": 2, "version": 2, "estado": "borrador", "debe": "10000.00", "haber": "10000.00", "diferencia": "0.00",
                  "pendientes": {"sin_cuenta": 0, "importe_pendiente": 0, "de_grupo": 0, "sin_clase": 0}},
     "lineas": [{"id": 7, "orden": 1, "cuenta": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos", "clase": "activo"}, "rubro": "Bancos",
                 "codigo_origen": "1.1.02", "debe": "5000.00", "haber": "0.00", "detalle": "banco", "es_resultado_ejercicio": false,
                 "retirada": false, "auxiliares": {"estado": "sin_detalle", "detallado": "0.00", "filas": 0}, "filas_origen": ["…"]}, "…"],
     "retiradas": 0}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"decisiones.0.motivo": ["Escribe por qué se omite la fila (por ejemplo, «subtotal del grupo»)."]}}
409 {"error": "El debe (10000.00) y el haber (9950.00) no cuadran: la diferencia es 50.00. Corrígela en la fuente: no se añade ninguna cuenta para cuadrar.",
     "codigo": "apertura_desbalanceada", "debe": "10000.00", "haber": "9950.00", "diferencia": "50.00", "apertura": {"…": "…"},
     "valida": false, "bloqueos": ["…"], "advertencias": ["…"], "cobertura": {"…": "…"}, "reportes": ["…"]}
```

  (el último, `POST apertura/<id>/enviar/` con el capital a 6 450: la apertura descuadrada no se envía).
- **Falta (servidor):**
  1. Vista previa con otras columnas o decisiones sin guardar: `GET apertura/importar/<lote>/` recalcula solo con lo
     guardado. Propuesta: `POST apertura/importar/<lote>/vista-previa/ {columnas?, decisiones?}` → la misma forma de
     `lote`, sin escribir.
  2. Descartar un lote en vista previa (el estado `descartado` existe): propuesta `POST apertura/importar/<lote>/descartar/`.
     Hoy un archivo cerrado sin llevar queda en `archivos[]` y la pantalla solo ofrece el más reciente de `tipo: saldos`.
  3. `GET apertura/importar/<lote>/` responde también un lote de auxiliares (P1 lo desvía a su `dict_lote`), mientras
     `mapear` lo rechaza con 404: la lectura y el mapeo deberían decir lo mismo.
  4. El filtro de cuentas de movimiento activas (entrada 3, punto 5).
  5. Las etiquetas finas de «Detalle necesario» de la maqueta («Conciliar extracto», «Completar 2 vencimientos»,
     «Distribuir por almacén») salen de `conciliacion[]` y `pendiente[]` de `GET apertura/<id>/auxiliares/` (entrada 6):
     hoy U2 dice el ámbito y su estado.
- **Falta (diseño):** la tabla de filas con sus controles (la maqueta es de solo lectura; a 360 px en tarjetas), la
  captura a mano, el encabezado y los ámbitos. Los botones «Anterior» y «Siguiente» del paginador del lote no tienen id:
  al cambiar de página el foco no se conserva.

### 5.3 Detalle de los saldos (paso 3): cobertura y contrato con U4

- U2 pinta la cobertura por ámbito (contabilidad, clientes, proveedores, inventario, bancos, activos, tributario) y
  muestra `#fpAperturaAuxiliares` **solo en este paso**. El panel es la entrada 6.
- **Contrato por eventos del DOM en `#fpApertura`:** `apertura.js` guarda el último estado en `raiz.fpEstado` y emite
  `fp-apertura:estado` cada vez que lee la apertura y cada vez que cambia de paso: `detail = {apertura, lineas (con las
  retiradas, retirada: true), capacidades, paso, configuracion, vigente, cobertura, archivos}`. U4 emite
  `fp-apertura:cambio` (`detail = {apertura_id}`) al cambiar un auxiliar y U2 vuelve a leer y publica. En `archivos`
  vienen también los lotes de auxiliares (`clase: 'importacion'`, `tipo: 'auxiliares'`): U2 no los ofrece ni los lista
  como saldos; U4 puede listarlos aparte («detallan los saldos»).
- **Cobertura con la diferencia de cada cuenta de control (P3):** en `GET apertura/`, `validar` y el 409 de `enviar`,
  `cobertura.cartera|inventario|bancos|activos|tributario` traen `cuentas[]` y los totales `falta` y `sobra`
  (`tributario` además `saldos_anteriores`; sin líneas tributarias, `cuentas: []` y `falta`/`sobra` en `null`).
  `cuentas[] {linea_id, cuenta {id, codigo, nombre}, ambito, naturaleza, importe (I), ajustes (J), detallado (A),
  diferencia (I + J − A: positiva falta, negativa sobra), filas, estado (sin_detalle | incompleto | conciliada |
  no_concilia | importe_pendiente), efecto (bloqueo | advertencia | aceptada | null), codigo, causas [{codigo,
  cantidad}]}`. Qué pintar por `efecto`: `advertencia` «Falta detallar 1 000,00» (al confirmar hay que aceptarla);
  `bloqueo` «Sobra 500,00»; `aceptada` «Incompleto aceptado al confirmar»; `null` con `incompleto`/`sin_detalle` en una
  confirmada = quedó incompleto después, sin nada que aceptar. Causas con cantidad (regla 8): `vencimiento_faltante`
  (cartera `parcial`), extracto que falta o no explica la diferencia (bancos `parcial`), `vinculo_no_concilia`,
  `kardex_reemplazado`, `detalle_excede`, `detalle_otra_naturaleza`, `tributario_sin_saldos`, `tributario_por_revisar`.

```json
{"cartera": {"estado": "pendiente",
             "causas_detalle": [{"codigo": "detalle_incompleto", "texto": "El detalle de clientes no explica todo el saldo de 1 cuenta(s).", "cantidad": 1},
                                {"codigo": "vencimiento_faltante", "texto": "Faltan los vencimientos de 1 documento(s) de clientes.", "cantidad": 1},
                                {"codigo": "sin_detalle", "texto": "El saldo de proveedores en la apertura todavía no tiene su detalle.", "cantidad": 1}],
             "clientes": {"estado": "parcial", "cuenta": "3000.00", "detallado": "2000.00", "documentos": 1},
             "proveedores": {"estado": "pendiente", "cuenta": "2500.00", "detallado": "0.00", "documentos": 0},
             "falta": "3500.00", "sobra": "0.00",
             "cuentas": [{"linea_id": 2, "cuenta": {"id": 4, "codigo": "1.1.03", "nombre": "Clientes"}, "ambito": "clientes",
                          "naturaleza": "cliente", "importe": "3000.00", "ajustes": "0.00", "detallado": "2000.00",
                          "diferencia": "1000.00", "filas": 1, "estado": "incompleto", "efecto": "advertencia",
                          "codigo": "auxiliar_incompleto", "causas": [{"codigo": "vencimiento_faltante", "cantidad": 1}]}, "…"]},
 "bancos": {"estado": "parcial", "cuenta": "5000.00", "detallado": "5500.00", "falta": "0.00", "sobra": "500.00",
            "cuentas": [{"linea_id": 1, "…": "…", "diferencia": "-500.00", "estado": "no_concilia", "efecto": "bloqueo",
                         "codigo": "auxiliar_no_concilia", "causas": []}]},
 "inventario": {"estado": "conciliada", "…": "…"}}
```

- **Falta (diseño):** cómo convive la cobertura de U2 con el detalle de U4.

### 5.4 Revisar y confirmar (paso 4)

- **Lo que pinta U2:** al entrar valida (`POST validar/`, no escribe): cuadre, revisión, respaldo, cobertura, bloqueos
  (con enlace al plan o a la cuenta, y «Ver líneas»), advertencias (con `sin_respaldo` resaltada) y «Lo que podrás
  reportar» (`reportes[]`). Respaldos con su huella SHA-256, descarga, anular con motivo (y se vuelve a validar) y subir
  (PDF, JPG, PNG, XLSX o CSV, 8 MB); los archivos de saldos importados se listan aparte («son el dato, no su respaldo»).
  Responsables: creada, enviada, revisada y confirmada, por quién y cuándo, y la excepción. Enviar, devolver con motivo,
  descartar con motivo y confirmar: «Revisé…», nota, las cuentas incompletas aceptadas **una por una** y, sin respaldo
  vigente, la casilla `excepcion_respaldo` con `excepcion_motivo` (20 a 500, con contador; P14). La `clave` de confirmar
  se conserva entre reintentos.
- **Lo que añaden los paquetes del servidor a `validar` y a los 409 de `enviar`/`confirmar`** (pintar cada uno con su
  `texto`; los bloqueos impiden enviar y confirmar; en el 409 el primer bloqueo va arriba con su detalle y las listas
  completas en `bloqueos` y `advertencias`):
  - P1: bloqueo `auxiliar_duplica_operativo` `{documentos: [{auxiliar_id, cxc_id | cxp_id, numero}]}` (resolver en el
    panel de la entrada 6: vincular o declarar distinto), advertencia `vinculo_no_concilia` `{auxiliares: [{auxiliar_id,
    saldo_inicial, saldo_operativo_al_corte}]}`, y el bloqueo `vinculo_roto` de siempre (resolver con «Desvincular»).
  - P3: `auxiliar_no_concilia` y `auxiliar_incompleto` llevan `cuentas[]` con la diferencia de cada línea (también
    arriba del 409 de `confirmar`, que no trae `cobertura`).
  - P2 (inventario; advertencias agrupadas, **una por código con `productos[]`**, cada fila con su `texto`; cantidades
    enteras; enlace a `/contabilidad/kardex/?producto=<id>`): `kardex_difiere` y `stock_no_concilia` (en los dos modos;
    la acción que sugiere es el ajuste de stock que ya existe, `/pos/product/stock/adjustment/`), `compra_anterior_al_corte`
    (en los dos modos; `productos[].compras[] {id, numero, fecha_emision, fecha_registro, cantidad}` con enlace a
    `/pos/purchase/complete/<id>/`), `un_solo_almacen` y `producto_no_inventariado` (advertencia con `solo_conciliar`,
    bloqueo con `reiniciar_kardex`). Bloqueo `saldo_inicial_posterior` (solo con `reiniciar_kardex`) `{productos,
    movimientos, de_otra_apertura}`: ofrecer «Anular en el kardex» solo para los `movimientos` que no están en
    `de_otra_apertura`. Dos 409 más que puede dar `confirmar` desde el gancho (deshacen la confirmación entera):
    `producto_no_inventariado {productos}` y `kardex_clave_ocupada {productos}`.

```json
{"codigo": "kardex_difiere",
 "texto": "1 producto(s) del inventario inicial no coinciden con el kardex al 31/12/2025. Con «solo conciliar» la apertura no cambia el kardex: revisa cada uno, o elige «reiniciar el kardex» para que el kardex parta del inventario inicial.",
 "productos": [{"producto": {"id": 1, "codigo": "INV1", "nombre": "PRODUCTO INV1"},
                "apertura": {"cantidad": 10, "valor": "2000.00"}, "kardex": {"cantidad": 8, "valor": "1200.00", "conocido": true},
                "texto": "INV1: la apertura trae 10 unidad(es) por 2000.00 y el kardex al corte 8 unidad(es) por 1200.00."}]}
{"codigo": "compra_anterior_al_corte",
 "texto": "1 producto(s) del inventario inicial tienen compras emitidas hasta el 31/12/2025 y registradas desde el 01/01/2026: el kardex y el stock las cuentan después del corte. Si esa mercadería ya está en el inventario inicial, está contada dos veces: corrige la compra o el inventario inicial antes de confirmar.",
 "productos": [{"producto": {"id": 1, "codigo": "INV1", "nombre": "PRODUCTO INV1"},
                "compras": [{"id": 1, "numero": "001-002-000000101", "fecha_emision": "2025-12-20", "fecha_registro": "2026-11-18", "cantidad": 10}],
                "cantidad": 10, "texto": "INV1: la compra 001-002-000000101 emitida el 20/12/2025 y registrada el 18/11/2026 suma 10 unidad(es) después del corte: …"}]}
{"codigo": "saldo_inicial_posterior",
 "texto": "1 producto(s) del inventario inicial tienen en el kardex un saldo inicial registrado a mano desde el 01/01/2026: el kardex cuenta desde el último, así que el de la apertura no tendría efecto. Anúlalo en el kardex o elige «solo conciliar».",
 "productos": [1], "movimientos": [3], "de_otra_apertura": []}
```

- **Confirmar (ejemplos de U2, con P14):**

```json
409 {"error": "Acepta una por una las cuentas con el detalle incompleto, o completa su detalle antes de confirmar.", "codigo": "auxiliar_incompleto",
     "lineas": [7, 8, 9, 10], "bloqueos": [{"codigo": "auxiliar_incompleto", "…": "…", "lineas": [7, 8, 9, 10]}], "advertencias": ["…", {"codigo": "sin_respaldo", "…": "…"}]}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"excepcion_motivo": ["Escribe por qué se confirma sin respaldo, con al menos 20 caracteres."]}}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"archivo": ["Las imágenes WEBP no se admiten como respaldo contable: guárdala como JPG o PNG. Formatos admitidos: PDF, JPG, PNG, XLSX o CSV."]}}
200 {"apertura": {"id": 3, "version": 6, "estado": "confirmada", "debe": "10000.00", "haber": "10000.00", "diferencia": "0.00",
                  "revisado_por": "dueno.u2", "confirmado_por": "dueno.u2", "confirmado_en": "2026-11-18T13:38:02.904612+00:00",
                  "asiento": {"id": 2, "numero": "2025-000001", "fecha": "2025-12-31", "debe": "10000.00", "haber": "10000.00"},
                  "excepcion_respaldo": null}, "cobertura": {"…": "…"}, "repetido": true}
200 {"apertura": {"…": "…", "excepcion_respaldo": {"motivo": "El contador entrega el balance firmado la próxima semana (ficticio).", "por": "dueno.u2",
                                                  "en": "2026-11-18T13:40:23.455448+00:00"}}, "cobertura": {"…": "…"}, "repetido": false}
```

- **Encender y apagar la guarda de la importación (P7; ninguna pantalla lo pinta todavía):** donde se muestre la
  configuración de la apertura (aquí, en «Revisar y confirmar» o la cabecera) o en la entrada 8. Permiso: `change_confirmacion_apertura`
  (= `funciones.apertura.acciones.confirmar`). `POST api/apertura/guarda-importacion/` `{version: configuracion.version,
  activa: true|false, motivo}` (sin `clave`: la versión hace de candado; `motivo` obligatorio, hasta 300). El aviso
  `guarda_importacion_apagada` de la función `historico` ya trae `recurso.api` hacia esta ruta. Queda en la historia
  (`guarda_importacion_cambiada {activa, motivo, version, fecha_corte}`). Texto sugerido: «Con la guarda encendida, un
  comprobante recibido emitido hasta el corte se marca «Incluido en la apertura» y pide confirmación para crear la
  compra o registrar la retención; uno que respalda la apertura no se incorpora.»

```json
200 {"configuracion": {"version": 2, "modalidad": "saldos", "fecha_corte": "2026-09-19", "contabilidad_desde": "2026-09-20",
                       "operaciones_desde": "2026-09-20", "historial_desde": null, "historial_hasta": null, "guarda_importacion": true},
     "cambiada": true}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"version": ["Falta la versión de la configuración: vuelve a cargar la página e inténtalo de nuevo."],
                 "activa": ["Indica si la guarda queda encendida o apagada: verdadero o falso."], "motivo": ["Escribe el motivo."]}}
409 {"error": "Otra persona cambió la configuración mientras la editabas: revisa cómo quedó y vuelve a intentarlo.",
     "codigo": "version", "configuracion": {"…": "…", "version": 2, "guarda_importacion": true}}
```

  (200 sin cambio: `cambiada: false`, misma versión, nada escrito; 409 `datos_por_completar` con
  `faltan[0].codigo = "inicio_sin_configurar"`.)
- **Falta (servidor):** los bloqueos no traen `url` ni `recurso` (K9): la pantalla arma el enlace al plan para
  `cuenta_de_grupo`, `cuenta_inactiva`, `cuenta_sin_clase` y `cuenta_no_aplica` (`FpApertura.arreglo`).
- **Falta (diseño):** listas de bloqueos y advertencias (con las tablas de productos de P2 y de cuentas de P3),
  respaldos, responsables, el formulario de confirmar con la excepción y el interruptor de la guarda (la maqueta solo
  tiene la lista de estado, la tabla de reportes y dos botones).

### 5.5 Asiento inicial y lo que sigue (paso 5)

- **Lo que pinta U2:** el asiento inicial (número, fecha, debe, haber), «Confirmada sin respaldo por {por} el {en}:
  {motivo}» si hubo excepción, enlaces al asiento (`/contabilidad/diario/<id>/`), al diario, al mayor y al balance del
  corte (`?desde=<corte>&hasta=<corte>`), «Lo que sigue» (cartera inicial, documentos anteriores al corte y asiento
  manual, cada uno con el texto de su función si no está disponible o el rol no puede), cobertura, responsables,
  respaldos y la historia.
- **Historia (`GET apertura/<id>/` → `historial[]`)**, eventos que añade esta ola: de P1 `auxiliares_agregados`,
  `auxiliares_reemplazados`, `auxiliar_anulado`, `auxiliar_vinculado`, `auxiliar_desvinculado` (con `cambios` si se
  declaró distinto), `auxiliar_completado {auxiliar_id, campo, anterior, nuevo, origen}`, `partidas_agregadas`,
  `partida_anulada`, `vinculo_roto` (uno por vínculo); de P7 `guarda_importacion_cambiada`; de P8
  `auxiliar_de_cuenta_cambiado` (no sube la versión de la apertura). El evento `confirmada` lleva además `auxiliares
  {vigentes, lineas, detallado, naturalezas}` (P1) y `kardex` (P2).

```json
{"accion": "auxiliar_de_cuenta_cambiado", "de_estado": "", "a_estado": "", "usuario": "propietario.a", "fecha": "2026-11-18T10:50:01.123456+00:00",
 "detalle": {"cuenta_id": 2, "codigo": "1.1.01", "linea_id": 1, "anterior": "", "nuevo": "cliente", "detalle_fijado": "", "difiere": true,
             "version_cuenta": 2, "motivo": "La caja chica pasa a clientes."}}
{"modo": "reiniciar_kardex", "fecha": "2026-01-01", "productos": 2, "movimientos": 2, "unidades": 15, "valor": "2166.67", "clave": "apertura-12-"}
```

  (el segundo, `detalle.kardex` del evento `confirmada`; con `solo_conciliar`: `{"modo": "solo_conciliar", "productos":
  1, "movimientos": 0}`). Textos propuestos: «{usuario} cambió el auxiliar de la cuenta {codigo} de «{anterior}» a
  «{nuevo}» ({motivo o «sin motivo»}). La apertura conserva «{detalle_fijado}».»; «Se registró el saldo inicial de
  {productos} producto(s) en el kardex con fecha 01/01/2026 ({unidades} unidades, {valor}).» / «Con «solo conciliar» el
  kardex no cambió.»
- **Falta:** corregir una apertura confirmada (sustituir, ajustar, reversar: P12, ola 3) no tiene pantalla (H8): entrada
  20. «Lo que sigue» enlaza a documentos anteriores al corte solo cuando `historico` (P11) esté
  disponible.

### 5.6 Reconstrucción histórica

- Elegir `historial` con su rango; en el paso 2, el aviso de que la apertura es el saldo anterior al historial (corte =
  inicio − 1) y que sin él confirmado no se supone cero (`saldo_anterior_sin_confirmar` de la cobertura); los documentos
  del rango se destinan uno a uno en la entrada 8. Cambiar de modalidad = descartar y crear otra (`PATCH` solo
  `historial_hasta`). Los asientos del rango, a mano (entrada 14) o con el motor del bloque 3 (C6).

## 6. Detalle de la cuenta (auxiliares), dentro del asistente — `#fpAperturaAuxiliares`

- **Pinta:** U4 (`apertura_auxiliares.js`, `css/apertura_auxiliares.css`, todo bajo `.fp-apertura #fpAperturaAuxiliares`;
  lo carga `apertura.html`). **Pendiente**: hoy es el esqueleto que recibe `raiz.fpEstado` y escucha
  `fp-apertura:estado` (contrato en 5.3). Servidor hecho por P1 (y P2 para el inventario).
- **Cuándo se muestra:** por cada línea con `auxiliares.estado` distinto de `sin_declarar` y, en la confirmada, para
  completar lo que quedó incompleto. En revisión, solo lectura. Acciones según `capacidades` de la lista y de cada
  auxiliar.
- **Lectura:** `GET api/apertura/<id>/auxiliares/?linea=&naturaleza=&estado=vigente|anulado|todos&q=&pagina=&por_pagina=`
  (`view_apertura`; `q` busca en identificación, nombre, número, producto, banco, descripción y clave de acceso).
  - `auxiliares[]`: `id, linea_id, naturaleza, estado, tercero, documento, inventario, banco, activo, tributario` (solo
    viene lleno el bloque de su naturaleza), `saldo_inicial, aplicado, saldo, vinculo, documento_importado, linaje {raiz_id,
    antecesor_id, ajuste_id}, pendiente[]` (campos que `completar` puede llenar), `distinto_de_operativo, nota,
    creado_por, creado_en, anulado_por, anulado_en, motivo_anulacion, capacidades {cobrar, anular, vincular, desvincular,
    completar, partidas}`. Inventario: `costo_unitario` con seis decimales, `producto.existe` (falso = se borró del
    catálogo), `movimiento_kardex_id` (con `reiniciar_kardex`); el saldo es `redondear(cantidad × costo_unitario)` a
    centavos, mitad hacia arriba (5 × 33,333333 = 166,67), calculado, no se escribe. Banco: `partidas` y su
    `conciliacion`. Vínculo: `{tipo: cxc|cxp, id, numero, estado: vigente|no_concilia|roto, saldo_operativo_al_corte,
    saldo_al_vincular, url}` (`url` = la página de cuentas por cobrar o por pagar; `null` si está roto).
  - `conciliacion[]` por línea: `{linea_id, cuenta, naturaleza, importe, ajustes, detallado, filas, diferencia, estado:
    sin_detalle | incompleto | conciliada | no_concilia | sin_declarar}` (la barra de conciliación).
  - `capacidades {agregar, reemplazar, importar}`, `paginacion`. `capacidades.cobrar` de un auxiliar es verdadero con la
    apertura confirmada y el documento propio, no roto, con saldo y del lado de su línea (P4 encendido en `f3d3a91`).

```json
{"apertura": {"id": 1, "version": 3, "estado": "borrador"},
 "auxiliares": [{"id": 1, "linea_id": 2, "naturaleza": "cliente", "estado": "vigente",
   "tercero": {"tipo_identificacion": "05", "identificacion": "0912345678", "nombre": "CLIENTE FICTICIO", "cliente_id": null},
   "documento": {"tipo": "01", "numero": "001-001-000000101", "fecha": "2025-11-30", "vencimiento": "2026-01-30", "clave_acceso": "", "total": null},
   "inventario": null, "banco": null, "activo": null, "tributario": null,
   "saldo_inicial": "2000.00", "aplicado": "0.00", "saldo": "2000.00", "vinculo": null, "documento_importado": null,
   "linaje": {"raiz_id": 1, "antecesor_id": null, "ajuste_id": null},
   "pendiente": ["clave_acceso", "documento_total"], "distinto_de_operativo": false, "nota": "",
   "creado_por": "propietario.demo", "creado_en": "2026-11-18T09:06:25.924041+00:00",
   "anulado_por": null, "anulado_en": null, "motivo_anulacion": "",
   "capacidades": {"cobrar": false, "anular": true, "vincular": true, "desvincular": false, "completar": true, "partidas": false}}],
 "conciliacion": [{"linea_id": 2, "cuenta": {"id": 4, "codigo": "1.1.03", "nombre": "Clientes"}, "naturaleza": "cliente",
                   "importe": "3000.00", "ajustes": "0.00", "detallado": "3000.00", "filas": 2, "diferencia": "0.00", "estado": "conciliada"}],
 "capacidades": {"agregar": true, "reemplazar": true, "importar": true},
 "paginacion": {"pagina": 1, "por_pagina": 100, "total": 2, "paginas": 1}}
```

- **Agregar detalle a mano:** `POST api/apertura/<id>/auxiliares/` (`add_apertura`) `{version, clave, linea_id, modo:
  agregar | reemplazar, auxiliares: […]}` (hasta 20 000 por envío; `reemplazar`, que anula el detalle vigente de la
  línea, solo en borrador; `agregar` en borrador y confirmada; nada en revisión: 409 `estado`). Campos por naturaleza:

| Naturaleza | Campos |
|---|---|
| cliente, proveedor | `tercero {identificacion*, nombre*, tipo_identificacion? (04/05/06/07/08; si falta, se deduce de 13 o 10 cifras)}`, `documento {numero, tipo? (01), fecha? (≤ corte), vencimiento? (≥ fecha), clave_acceso? (49 cifras), total? (≥ saldo)}`, `saldo_inicial*`, `cxc_id?` / `cxp_id?`, `distinto_de_operativo?` + `nota*`, `nota?` |
| inventario | `inventario {producto_id*, almacen? ("principal"), cantidad* (entero), costo_unitario* (hasta 6 decimales)}`; productos por `GET api/kardex/productos/?q=` (existe); el mismo producto en el mismo almacén dos veces es 400 por posición |
| banco | `banco {nombre*, numero?, saldo_extracto? (admite negativo), fecha_extracto?}`, `saldo_inicial*` |
| activo | `activo {descripcion*, fecha_adquisicion? (≤ corte), costo?, depreciacion_acumulada?, vida_util_meses?}`, `saldo_inicial*` |
| tributario | `tributario {concepto* (credito_iva_adquisiciones, credito_iva_retenciones, retenciones_renta_por_compensar, iva_por_pagar, retenciones_por_pagar, otro), periodo* (AAAA-MM, ≤ mes del corte), formulario?, casillero?, fuente?}`, `saldo_inicial*` |

  Fechas `AAAA-MM-DD` o `DD/MM/AAAA`; importes `1.234,56`, `1,234.56` o `1234,56`; un número `1-1-102` se guarda
  `001-001-000000102`.

```json
201 {"apertura": {"id": 1, "version": 3, "estado": "borrador"}, "linea_id": 2, "modo": "agregar", "creados": 2, "anulados": 0, "ids": [1, 2],
     "conciliacion": {"linea_id": 2, "…": "…", "detallado": "3000.00", "diferencia": "0.00", "estado": "conciliada"},
     "avisos": [], "lote_id": null, "repetido": false}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"auxiliares.0.saldo_inicial": ["El importe debe ser mayor que cero."],
                 "auxiliares.0.documento.fecha": ["El documento es del 01/02/2026, posterior al corte: no es un saldo inicial."]}}
409 {"error": "El detalle de la cuenta 1.1.03 sumaría 3900.00 y su saldo es 3000.00: el detalle no puede pasar del saldo de la cuenta.",
     "codigo": "auxiliar_no_concilia", "linea_id": 2, "importe": "3000.00", "ajustes": "0.00", "detallado": "3900.00"}
409 {"error": "1 documento(s) de la cartera inicial ya están en la aplicación con su cuenta abierta: vincúlalos (se siguen cobrando por el flujo de siempre) o declara que son distintos, con su nota.",
     "codigo": "auxiliar_duplica_operativo", "documentos": [{"posicion": 0, "cxc_id": 1, "numero": "001-001-000000001"}]}
```

  Con `auxiliar_duplica_operativo`, ofrecer en esa fila «vincular con la cuenta <numero>» (reenviar con `cxc_id`/`cxp_id`)
  o «es distinto» (`distinto_de_operativo` + `nota`). `avisos[].codigo = vinculo_no_concilia` se muestra sin bloquear.
  Otros 409: `auxiliar_no_concilia` con `naturaleza` y `posiciones` (la línea no declara ese detalle),
  `auxiliar_con_aplicaciones`, `clave_usada`. Un `modo` que no es `agregar` ni `reemplazar` (también una lista): 400 en
  `modo`.
- **Importar el detalle por archivo (cartera o inventario):** subir con `POST api/apertura/<id>/importar/` multipart
  `{clave, tipo: auxiliares, linea_id, archivo}` (borrador o confirmada; CSV UTF-8 con `;` o `,`, o XLSX; **5 MB y 20 000
  filas**, que anuncia `fp.pagina.limites.auxiliares`; solo líneas de clientes, proveedores o inventario, otra: 400 en
  `linea_id`); `GET api/apertura/importar/<lote>/` devuelve la vista previa de ahora; aplicar con `POST
  api/apertura/<id>/auxiliares/` `{version, clave, linea_id?, modo, lote_id, columnas?, decisiones?: [{fila, omitir:
  true, motivo}]}` (errores `filas.<n>.…`; con éxito el lote queda `aplicado`, otro intento: 409 `lote_aplicado`).
  `filas` trae solo las filas con error y las omitidas; `validas_muestra`, las 20 primeras válidas; en borrador
  `resumen.en_la_linea` dice cuántas ya están en la línea (no cuentan como repetidas porque `reemplazar` las anularía).
  Columnas: cartera `identificacion*, nombre*, tipo_identificacion, documento_tipo, numero, fecha, vencimiento, saldo*,
  total, clave_acceso`; inventario `codigo` (se busca en el catálogo), `almacen`, `cantidad`, `costo`.

```json
{"lote": {"id": 1, "apertura_id": 1, "estado": "vista_previa", "tipo": "auxiliares", "linea_id": 2, "naturaleza": "cliente",
  "archivo": "cartera.csv", "tamano": 220, "sha256": "0508…074b",
  "encabezados": ["Identificación", "Nombre", "Número", "Fecha", "Vencimiento", "Saldo"],
  "columnas": {"identificacion": "Identificación", "nombre": "Nombre", "tipo_identificacion": null, "documento_tipo": null,
               "numero": "Número", "fecha": "Fecha", "vencimiento": "Vencimiento", "saldo": "Saldo", "total": null, "clave_acceso": null},
  "obligatorias": ["identificacion", "nombre", "saldo"], "decisiones": [],
  "filas": [{"fila": 4, "estado": "error", "errores": ["Escribe la identificación del tercero (RUC, cédula o pasaporte)."],
             "datos": {"identificacion": "", "nombre": "TOTAL", "…": "…", "saldo": "3000.00"}, "saldo_inicial": null}],
  "validas_muestra": [{"fila": 2, "estado": "valida", "errores": [], "datos": {"…": "…"}, "saldo_inicial": "2000.00"}],
  "resumen": {"filas": 3, "validas": 2, "con_error": 1, "omitidas": 0, "saldo": "3000.00", "faltan_columnas": [],
              "en_la_linea": 1, "linea": {"…": "…"}, "errores_generales": []},
  "subido_por": "propietario.demo", "subido_en": "2026-11-18T09:06:26.239309+00:00", "aplicado_por": null, "aplicado_en": null},
 "repetido": false}
```

  **Lote aplicado:** `GET` no lo recalcula: `resumen` es lo que se aplicó `{filas, validas, con_error: 0, omitidas, saldo,
  faltan_columnas: [], linea, errores_generales: [], creados, anulados, modo}` (sin `en_la_linea`), `filas` solo las
  omitidas y `validas_muestra` vacía: pintarlo como hecho («aplicado por … el …: N creados, M omitidas»). **La línea ya
  no admite el lote** (retirada, sin auxiliar u otro): cada fila sale `error` con el texto y el mismo texto en
  `resumen.errores_generales` (pintarlo arriba de la tabla); aplicar responde 400 `linea_id` o 409
  `auxiliar_no_concilia`. Un archivo que no se acepta: 400 con `errores.archivo` (también los tabuladores) y la misma
  clave sirve con el archivo corregido.
- **Acciones sobre un auxiliar** (cuerpo con `version` de la apertura; cada cambio la sube y la devuelve):

| Acción (capacidad) | Endpoint | Cuerpo | Respuesta |
|---|---|---|---|
| Anular (`anular`) | `POST api/apertura/auxiliares/<aux>/anular/` | `{version, motivo}` | 200 `{auxiliar, apertura, conciliacion}`; 409 `auxiliar_con_aplicaciones {aplicado}`, `ya_anulado` |
| Vincular (`vincular`) | `…/<aux>/vincular/` | `{version, cxc_id}` o `{version, cxp_id}` | 200 `{auxiliar, apertura, avisos}`; 400 en `cxc_id`/`cxp_id`; 409 `ya_vinculado` |
| Desvincular (`desvincular`; también un vínculo roto) | `…/<aux>/desvincular/` | `{version, motivo, distinto_de_operativo?, nota?}` | 200 `{auxiliar, apertura}`; 409 `sin_vinculo`; 409 `auxiliar_duplica_operativo {documentos: [{auxiliar_id, cxc_id \| cxp_id, numero}]}` si el vínculo no está roto y la cuenta sigue abierta; 400 en `nota` |
| Completar (`completar`, campos de `pendiente`) | `…/<aux>/completar/` | `{version, campos: {vencimiento?, documento_fecha?, clave_acceso?, documento_total?}}` | 200 `{auxiliar, apertura, cambios: {campo: [anterior, nuevo]}}`; 400 `campo_con_valor` por campo |
| Partidas del banco (`partidas`) | `…/<aux>/partidas/` | `{version, clave, partidas: [{tipo: deposito_transito \| cheque_pendiente \| otra, sentido?, fecha?, referencia?, descripcion?, importe}]}`, hasta 1 000 | 201 `{partidas, auxiliar (con banco.conciliacion), apertura, repetido}`; más de 1 000: 400 en `partidas` |
| Anular partida | `POST api/apertura/partidas/<pid>/anular/` | `{version?, motivo}` | 200 `{partida, auxiliar, apertura}`; 409 `ya_anulado` |

```json
200 {"auxiliar": {"…": "…", "vinculo": {"tipo": "cxc", "id": 2, "numero": "001-001-000000002", "estado": "no_concilia",
                                     "saldo_operativo_al_corte": "600.00", "saldo_al_vincular": "600.00", "url": "/pos/ctas/collect/"}},
     "apertura": {"id": 1, "version": 9, "estado": "borrador"},
     "avisos": [{"codigo": "vinculo_no_concilia", "texto": "El saldo de la cuenta vinculada al corte (600.00) no es el saldo inicial del documento (700.00): revisa cuál de los dos corregir.",
                 "auxiliar_id": 4, "vinculo": {"tipo": "cxc", "id": 2}, "saldo_inicial": "700.00", "saldo_operativo_al_corte": "600.00"}]}
409 {"error": "La cuenta 001-001-000000001 sigue abierta en la aplicación: sin el vínculo, el documento se cobraría o pagaría dos veces (por la aplicación y por la cartera inicial). Déjalo vinculado o, si de verdad es otro documento, declara que es distinto, con su nota.",
     "codigo": "auxiliar_duplica_operativo", "documentos": [{"auxiliar_id": 1, "cxc_id": 1, "numero": "001-001-000000001"}]}
400 {"error": "Solo se completan los campos vacíos: los marcados ya tienen un valor.", "codigo": "campo_con_valor",
     "errores": {"campos.vencimiento": ["Ya tiene un valor (2026-01-30): solo se completa un campo vacío; un cambio es un ajuste."]}}
```

  Con el 409 de desvincular, ofrecer «dejarlo vinculado» o «es otro documento» (casilla `distinto_de_operativo` y `nota`
  obligatoria) y reenviar: el auxiliar queda propio y distinto y el evento lo dice en `cambios`. Un vínculo roto o una
  cuenta ya saldada se desvinculan solo con el motivo.
- **Falta (servidor):** la búsqueda libre de cuentas por cobrar o por pagar para vincular no tiene ruta contable (los
  candidatos llegan en el 409 `auxiliar_duplica_operativo` y en el bloqueo del mismo código de `validar`; hoy solo
  `/pos/ctas/collect/` y `/pos/debts/pay/`, que son páginas).
- **Falta (pantalla, U4):** todo el panel: barra de conciliación por línea, tabla de auxiliares por naturaleza,
  formulario de captura con errores por posición, importación con vista previa y decisiones por fila (en memoria hasta
  aplicar), acciones de la tabla de arriba y los lotes de auxiliares de `archivos` listados aparte.

## 7. Cartera inicial (cobros, pagos y otros descargos) — `/contabilidad/apertura/cartera/`

- **Pinta:** U4 (`cartera.html`, `cartera.js`; `#fpCartera`). **Pendiente**: hoy es el esqueleto. Servidor hecho y
  encendido por P4 (`CONSTRUIDO = ('cartera_inicial', 'cobrar')`): la función `cartera_inicial` sale `disponible` con
  `acciones {ver, cobrar, anular}`.
- **Para abrir:** `view_apertura` (`fp.pagina.funciones.cartera_inicial`); sin apertura confirmada `corte: null` y
  `faltan[].url` hacia `/contabilidad/apertura/` (estado de pantalla, no error).

| Bloque | Endpoint | Permiso / capacidad | Campos |
|---|---|---|---|
| Pestañas Clientes / Proveedores, filtro, búsqueda, paginación | `GET api/apertura/cartera/?tipo=cliente\|proveedor&estado=todas\|pendiente\|saldada&q=&pagina=&por_pagina=` | `view_apertura` | `tipo, estado, q, corte, apertura {id, version, fecha_corte}, cartera[], totales {documentos, saldo_inicial, aplicado, saldo, sin_detalle}` (de toda la cartera del tipo y **solo de su lado**: un documento del lado contrario —un anticipo— sale con `estado=todas` y `cobrar: false`, sin contar en `totales`), `capacidades {cobrar, anular}`, `paginacion` |
| Fila de un documento | (la misma) | «Cobrar»/«Pagar» con `fila.capacidades.cobrar`; «Otro descargo» con `fila.capacidades.descargar_saldo` | `id, naturaleza, estado, raiz, apertura_id, linea.cuenta, tercero, documento, saldo_inicial, aplicado, saldo, aplicaciones_sin_respaldo` («Sin respaldo (n)» si > 0), `vinculo` (null = propio; `{tipo: cxc\|cxp\|documento_importado, id, numero, roto, url}`: con `cxc`/`cxp`, «Se cobra en Cuentas por cobrar» enlazado a `url`; `roto: true`, «Vínculo roto: desvincúlalo en la apertura»), `recurso` |
| Detalle del documento | `GET api/apertura/cartera/<aux>/` | `view_apertura` | `auxiliar` (la fila), `aplicaciones[]` (también las anuladas, de todo el linaje), `apertura {id, estado, fecha_corte}`. Pedido por un id del linaje que ya no vale (la raíz, un antecesor, el de la sustituida), responde el documento **vigente**: casar la fila por `auxiliar.id` o por `raiz` |
| Cobro, pago u otro descargo | `POST api/apertura/cartera/<aux>/aplicaciones/` (JSON; con archivo, `fp.subir`) | `add_aplicacionauxiliar` | `{clave, tipo?, subtipo?, fecha, importe, medio?, referencia?, nota?, cuenta_contrapartida_id?, archivo?}` |
| Contrapartida | `GET api/cuentas/?q=` | `view_cuenta` | de movimiento y activas; en cobros y pagos, caja o bancos (no de resultados; un descargo sí las admite) |
| Contabilizar lo que quedó con excepción | `POST api/apertura/cartera/aplicaciones/<id>/contabilizar/` `{cuenta_contrapartida_id?, fecha?}` | `change_aplicacionauxiliar` (`aplicacion.capacidades.contabilizar`) | como el registro, sin `repetido` |
| Anular | `POST …/aplicaciones/<id>/anular/` `{motivo, fecha?}` | `change_aplicacionauxiliar` (`capacidades.anular`) | `fecha` solo si el período del asiento está cerrado; con `anulacion_pendiente: true`, «Reverso pendiente» y el botón de contabilizar |
| Recontabilizar (tras una sustitución) | `POST …/aplicaciones/<id>/recontabilizar/` `{clave, motivo, fecha?}` | `change_aplicacionauxiliar` (`capacidades.recontabilizar`, solo con `contabilidad.divergente`) | `reverso`, `asiento`, `repetido` |
| Descarga del respaldo | `GET …/aplicaciones/<id>/descargar/` | `view_apertura` | `a[data-fp-download]` con `fp.url(archivo.recurso.api)` |

- **Forma de una aplicación** (en el POST, en `aplicaciones[]` y en anular, contabilizar y recontabilizar): `id,
  auxiliar_id, raiz, tipo, subtipo, fecha, importe, medio, referencia, nota, estado, cuenta_contrapartida {id, codigo,
  nombre}, archivo {nombre, tipo, tamano, sha256, url: null, recurso} | null, sin_respaldo, contabilidad {estado:
  confirmado | con_excepcion | pendiente | anulado, expediente_id, asiento {id, numero}, reverso, divergente,
  anulacion_pendiente, excepciones [{codigo, texto}]}, avisos [{codigo, texto}], registrado_por, registrado_en,
  anulado_por, anulado_en, motivo_anulacion, capacidades {anular, contabilizar, recontabilizar}`. Enlazar el asiento con
  `fp.paginaUrl('asiento', {id})` y el diario de ese cobro con `{origen_tipo: 'aplicacion_auxiliar', origen_id: <id>,
  desde: <fecha>, hasta: <fecha>}` (sin las fechas sale el mes en curso, REV-U3-5). En las respuestas de escritura,
  `auxiliar` y `cartera` son los del documento vigente del linaje.
- **Reglas del formulario:** `tipo` por defecto el de la naturaleza (`cobro` en clientes, `pago` en proveedores);
  `otro_descargo` con `subtipo` `retencion_recibida` (solo clientes), `nota_credito` o `ajuste`, exige `nota` y `archivo`
  y **no** admite `medio`. `fecha` ≥ `contabilidad_desde`, no futura. `medio` obligatorio en cobro y pago (`efectivo`,
  `transferencia`, `deposito`, `cheque` —exige `referencia`—, `tarjeta_debito`, `tarjeta_credito`, `compensacion`,
  `otro`); `subtipo` y `medio` van como texto (un número o un booleano es el mismo 400). Respaldo: `archivo` (PDF, JPG o
  PNG, **5 MB**, `accept=".pdf,.jpg,.jpeg,.png"`) o `referencia` (hasta 100); sin ninguno **se guarda igual** con
  `sin_respaldo: true` (la pantalla puede avisar «Se guardará sin respaldo», no impedirlo). Sin
  `cuenta_contrapartida_id`, desactivada o con el período cerrado: 201 con `contabilidad.estado = con_excepcion` y su
  `excepciones[]` (ofrecer «Contabilizar» con la cuenta).
- **Ejemplos** (`GET apertura/cartera/` tras los cobros, una fila; y el cobro de 500 sobre la factura de 2 000):

```json
{"tipo": "cliente", "estado": "todas", "q": "", "corte": "2025-12-31", "apertura": {"id": 1, "version": 4, "fecha_corte": "2025-12-31"},
 "cartera": [{"id": 1, "naturaleza": "cliente", "estado": "vigente", "raiz": 1, "apertura_id": 1,
              "linea": {"id": 2, "cuenta": {"id": 4, "codigo": "1.1.03", "nombre": "Clientes"}},
              "tercero": {"tipo_identificacion": "05", "identificacion": "0900000001", "nombre": "CLIENTE FICTICIO 1", "id": null},
              "documento": {"tipo": "01", "numero": "001-001-000000001", "fecha": null, "vencimiento": null, "clave_acceso": "", "total": null},
              "saldo_inicial": "2000.00", "aplicado": "520.00", "saldo": "1480.00", "aplicaciones_sin_respaldo": 0,
              "vinculo": null, "url": null, "recurso": {"tipo": "auxiliar_apertura", "id": 1, "api": "/contabilidad/api/apertura/cartera/1/"},
              "capacidades": {"cobrar": true, "descargar_saldo": true}}, "…"],
 "totales": {"documentos": 2, "saldo_inicial": "3000.00", "aplicado": "520.00", "saldo": "2480.00", "sin_detalle": "0.00"},
 "capacidades": {"cobrar": true, "anular": true}, "paginacion": {"pagina": 1, "por_pagina": 100, "total": 2, "paginas": 1}}
201 {"aplicacion": {"id": 1, "auxiliar_id": 1, "raiz": 1, "tipo": "cobro", "subtipo": "", "fecha": "2026-01-15", "importe": "500.00",
                    "medio": "transferencia", "referencia": "TRX-DEMO-1", "nota": "", "estado": "vigente",
                    "cuenta_contrapartida": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos"}, "archivo": null, "sin_respaldo": false,
                    "contabilidad": {"estado": "confirmado", "expediente_id": 1, "asiento": {"id": 2, "numero": "2026-000001"},
                                     "reverso": null, "divergente": false, "anulacion_pendiente": false, "excepciones": []},
                    "avisos": [], "registrado_por": "propietario.demo", "registrado_en": "2026-11-18T14:43:51.105495+00:00",
                    "anulado_por": null, "anulado_en": null, "motivo_anulacion": "",
                    "capacidades": {"anular": true, "contabilizar": false, "recontabilizar": false}},
     "auxiliar": {"id": 1, "saldo_inicial": "2000.00", "aplicado": "500.00", "saldo": "1500.00"},
     "cartera": {"tipo": "cliente", "saldo_inicial": "3000.00", "aplicado": "500.00", "saldo": "2500.00"}, "repetido": false}
```

  Otras respuestas reales (P4.md): el mismo envío otra vez → 200 `repetido: true` con solo `auxiliar`; un cobro sin
  cuenta ni respaldo → 201 con `contabilidad.estado: con_excepcion`, `excepciones: [{codigo: cuenta_sin_configurar,
  texto: "Falta la cuenta de contrapartida (caja, bancos o la que corresponda): elígela para contabilizar."}]` y
  `sin_respaldo: true`; una retención recibida (multipart con su PDF) → 201 con `archivo.recurso.api` y el aviso
  `retencion_sobre_saldo_inicial` («Este descargo no genera el registro tributario de la retención: no entra en el libro
  de retenciones recibidas ni en el formulario 104 (casillero 609). …»); anular → 200 con `contabilidad.estado: anulado`
  y su `reverso {id, numero}`.

```json
400 {"error": "El importe (1600.00) supera el saldo del documento (1500.00).", "codigo": "importe_excede",
     "errores": {"importe": ["El importe (1600.00) supera el saldo del documento (1500.00)."]}, "saldo": "1500.00"}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"importe": ["Escribe el importe, mayor que cero y con dos decimales."], "referencia": ["Escribe el número del cheque en la referencia."],
                 "fecha": ["La fecha es anterior al inicio de la contabilidad (01/01/2026): lo anterior al corte ya está en la apertura."]}}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"archivo": ["Solo se admiten respaldos en PDF, JPG o PNG: este archivo no es ninguno de ellos o está dañado."]}}
409 {"error": "Solo se recontabiliza lo que quedó divergente (la apertura movió su documento a otra cuenta).", "codigo": "estado",
     "estado": "confirmado", "permitidos": ["divergente"]}
```

  Otros: `aplicacion_no_soportada` (400 en `errores.tipo` o `errores.subtipo`), `archivo_grande` (400 en
  `errores.archivo`); 409 `auxiliar_saldado`, `auxiliar_vinculado` (con `vinculo.url`: un documento vinculado se cobra
  por `/pos/ctas/collect/` o `/pos/debts/pay/`), `vinculo_roto`, `apertura_no_vigente`, `estado` → volver a leer.
- **Falta (pantalla, U4):** toda la página. **Falta (servidor):** nada para el recorrido; el aviso
  `retencion_sobre_saldo_inicial` va en la aplicación y la cobertura de la apertura todavía no lo repite (P13).

## 8. Documentos anteriores al corte — `/contabilidad/apertura/historico/`

- **Pinta:** U6 (`historico.html`, `historico.js`; `#fpHistorico`). **Pendiente.** La función `historico` sigue
  `modulo_pendiente`: destinar documentos (`GET api/apertura/historico/`, `POST …/<doc>/destino/`,
  `POST …/vinculos/<id>/anular/`) es de P11 (ola 3) y no está construido. Lo que sí está: la cobertura por mes (P3) y la
  guarda de la importación (P7, cuyo interruptor puede ir aquí o en 5.4).
- **Para abrir:** `view_apertura` (la lista, además `view_documentoimportado`), plan Ilimitado o Multiempresa: sin él la
  función llega `sin_licencia` y la API responde 403 `{plan: ilimitado, codigo: plan, causa: licencia}` (estado de
  pantalla, no error).
- **Cobertura por mes (P3):** `GET api/apertura/cobertura/?anio=` (`view_apertura`; sin `anio`, el año en curso; 200
  también sin inicio, con `periodos: []`) y `POST api/apertura/cobertura/` (`add_apertura`; declarar `conciliada`, o
  bajar de `conciliada` un mes ya declarado, pide además `change_confirmacion_apertura`; el POST espera a una
  confirmación en curso: toma el candado del libro).
  - **GET:** `anio`, `configuracion`, `ambitos` (la cobertura por ámbito de 5.3), `no_aplican [{ambito, nota,
    declarado_por, declarado_en}]`, `periodos [{mes, ambitos {contabilidad, documentos, cartera, inventario, bancos:
    {estado (sin_cobertura | pendiente | parcial | conciliada), fuente_tipo, fuente, causas [texto], hechos {asientos,
    aplicaciones_sin_contabilizar, documentos_reconstruccion, asientos_importados, lotes_sin_terminar, con_error,
    excepciones_pendientes}, contradicen [codigo], declarado_por, declarado_en, version}}}]`, `sin_cobertura [mes]`,
    `capacidades {declarar, conciliar}`. Un hecho `null` = desconocido (`asientos_importados`, `lotes_sin_terminar` y
    `con_error`, hasta que su bloque los registre): «sin dato». `contradicen`: lo que hoy impide declarar el mes
    conciliado (`aplicaciones_sin_contabilizar`, `excepciones_pendientes`, `lotes_sin_terminar`, `con_error`,
    `asientos`, `motor_pendiente`).
  - **POST:** `{version, mes: AAAA-MM, ambito, estado: pendiente | parcial | conciliada, fuente_tipo: aplicacion |
    asientos_importados | asientos_manuales | documentos_importados | otra, fuente? (200), causas? (hasta 20 de 200)}`;
    `version` la del GET (`null` o 0 si el mes no está declarado). 200 `{mes, ambito, declaracion, periodo}` (`periodo`
    = el mes entero, para reemplazar su fila).
  - **Negativas:** 403 `sin_permiso` (`permisos: ["change_confirmacion_apertura"]`; con `capacidades.conciliar` en falso,
    esconder `conciliada` y mostrar de solo lectura los ya conciliados); 409 `datos_por_completar`; 400 `validacion`
    (`mes`, `ambito`, `estado` primero y solas —«El mes 2025-12 termina el día del corte (31/12/2025) o antes: lo que llega
    hasta el corte lo cubre la apertura.»—, después `fuente_tipo`, `fuente`, `causas`, `causas.<i>`, `version`); 409
    `version` con `periodo`; 409 `periodo_con_pendientes` con `hechos`, `contradicen` y `causas_detalle` (el formulario
    se conserva).

```json
{"anio": 2026, "configuracion": {"version": 1, "modalidad": "saldos", "fecha_corte": "2025-12-31", "…": "…", "guarda_importacion": false},
 "ambitos": {"contabilidad": {"estado": "parcial", "causas_detalle": [{"codigo": "detalle_incompleto_aceptado",
             "texto": "La apertura se confirmó aceptando el detalle incompleto de 3 cuenta(s).", "cantidad": 3}]}, "…": "…"},
 "no_aplican": [],
 "periodos": [{"mes": "2026-02", "ambitos": {
   "cartera": {"estado": "sin_cobertura", "fuente_tipo": null, "fuente": null, "causas": [],
               "hechos": {"asientos": 0, "aplicaciones_sin_contabilizar": 1, "documentos_reconstruccion": 0, "asientos_importados": null,
                          "lotes_sin_terminar": null, "con_error": null, "excepciones_pendientes": 0},
               "contradicen": ["aplicaciones_sin_contabilizar"], "declarado_por": null, "declarado_en": null, "version": null},
   "contabilidad": {"estado": "sin_cobertura", "…": "…", "contradicen": ["aplicaciones_sin_contabilizar", "motor_pendiente"]}, "…": "…"}}, "…"],
 "sin_cobertura": ["2026-01", "2026-02", "…", "2026-11"], "capacidades": {"declarar": true, "conciliar": true}}
409 {"error": "Lo registrado en 2026-02 contradice declarar la cartera conciliada: Hay 1 cobro(s), pago(s) o descargo(s) sobre saldos iniciales del mes sin contabilizar.",
     "codigo": "periodo_con_pendientes", "mes": "2026-02", "ambito": "cartera", "hechos": {"…": "…"}, "contradicen": ["aplicaciones_sin_contabilizar"],
     "causas_detalle": [{"codigo": "aplicaciones_sin_contabilizar", "texto": "Hay 1 cobro(s), pago(s) o descargo(s) sobre saldos iniciales del mes sin contabilizar.", "cantidad": 1}]}
```

- **Falta (servidor, P11):** la lista con candidatos, destinar, anular el vínculo y su forma (`documentos[] {destino,
  candidatos[], efectos_previstos, capacidades}`, `guarda_importacion`). **Falta (pantalla, U6):** toda la página: la
  tabla por mes (ámbito, estado declarado, fuente, hechos, qué impide conciliarlo y el formulario para declarar) y, cuando
  llegue P11, los documentos.

## 9. Libro diario — `/contabilidad/diario/`

- **Pinta:** U3 (`diario.html`, `diario.js`, `libro_comun.js` = `window.FpLibro`, `css/libro.css`; `#fpDiario`).
  **Construida.** Lee los filtros de la URL: `?desde=&hasta=&tipo=&cuenta=&origen_tipo=&origen_id=&pagina=` (sin
  fechas, el mes en curso, también con el filtro de origen).
- **Para abrir:** `view_asiento`.
- **Endpoints:** `GET api/diario/?desde=&hasta=&tipo=&cuenta=&origen_tipo=&origen_id=&pagina=&por_pagina=50`,
  `GET api/cuentas/` (selector, solo `tipo: movimiento`; sin `view_cuenta` se oculta), `GET api/integridad/?anio=`.
- **Campos:** `desde, hasta, asientos[] {id, numero, fecha, tipo, concepto, motivo, origen {tipo, id, evento, numero,
  fecha} | null, estado: vigente | reversado | reverso, reversa_de, reversado_por, totales {debe, haber}, lineas[] {orden,
  cuenta {id, codigo, nombre}, concepto, debe, haber, tercero, documento}, creado_por, creado_en, huella}`, `totales
  {debe, haber, asientos}`, `provisional`, `causas_detalle[]`, `paginacion`. Cada causa enlaza donde se resuelve:
  `inicio_sin_configurar` → apertura; `pendientes_de_confirmar` → asientos manuales; `aplicaciones_sin_contabilizar` →
  cartera inicial (si el rol las ve). Las cuentas enlazan al mayor del mismo rango y el pie al balance.

```json
{"desde": "2025-12-31", "hasta": "2025-12-31",
 "asientos": [{"id": 1, "numero": "2025-000001", "fecha": "2025-12-31", "tipo": "apertura", "concepto": "Apertura contable al 31/12/2025", "motivo": "",
   "origen": {"tipo": "apertura", "id": 1, "evento": "confirmacion", "numero": null, "fecha": null}, "estado": "vigente",
   "reversa_de": null, "reversado_por": null, "totales": {"debe": "10000.00", "haber": "10000.00"},
   "lineas": [{"orden": 1, "cuenta": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos"}, "concepto": "", "debe": "5000.00", "haber": "0.00", "tercero": null, "documento": null}, "…"],
   "creado_por": "dueno.u3", "creado_en": "2026-11-18T13:33:17.822836+00:00", "huella": "0bc2080f…e0"}],
 "totales": {"debe": "10000.00", "haber": "10000.00", "asientos": 1}, "provisional": false, "causas": [], "causas_detalle": [],
 "paginacion": {"pagina": 1, "por_pagina": 50, "total": 1, "paginas": 1}}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion", "errores": {"hasta": ["La fecha final no puede ser anterior a la inicial."]}}
```

  `GET api/integridad/?anio=2026` → `{"anio": 2026, "asientos": 61, "comprobaciones": [{"codigo": "cuadre", "ok": true,
  "detalle": []}, … numeracion, huellas, acumulados, acumulados_por_tipo, apertura_unica, sellados]}`.
- **Falta (servidor):**
  1. `asientos[].expediente` (id del expediente de un manual o de un cobro) y `asientos[].sin_respaldo` (P14): la marca
     de un manual hoy solo se ve en la bandeja (entrada 13).
  2. `asientos[].capacidades.reversar`: hoy la pantalla repite la regla de P6 (`FpLibro.reversable`: `vigente`, tipo
     `manual`, `historico` o `ajuste`, `origen: null`), probada contra la ruta; dos copias de una regla pueden divergir.
  3. `origen.url` / `origen.recurso` (hoy `null`): la pantalla enlaza la apertura a `/contabilidad/apertura/` y un cobro a
     la cartera entera (el `origen.id` es el de la aplicación, no el del auxiliar).
  4. El selector de cuentas (entrada 3, punto 5).
- **Falta (diseño):** la tarjeta del asiento con su tabla de líneas (a 360 px las celdas vacías de debe o haber se ven
  como una etiqueta sin valor), la barra de filtros, la paginación, el aviso de provisional con enlaces, la lista de
  comprobaciones y el botón «Ir a la primera página» del aviso de página vacía (hoy `btn btn-outline-secondary btn-sm`).
  Decisión abierta (REV-U3-5): una nota «del mes en curso: elige las fechas del cobro» con el filtro de origen sin
  fechas; hoy el resumen ya muestra el rango aplicado.

## 10. Ficha del asiento — `/contabilidad/diario/<id>/`

- **Pinta:** U3 (`asiento.html`, `asiento.js`; `#fpAsiento`; el id **de asiento** en `fp.pagina.parametros.id`).
  **Construida**, con el reverso de P6 ya unido.
- **Endpoints:** `GET api/diario/<id>/` → `{"asiento": {…}}` (la forma de una fila del diario; 404 `no_existe` con
  enlace al diario) y `POST api/diario/<id>/reversar/` `{clave, motivo (obligatorio, hasta 300), fecha?}`
  (`change_reverso_asiento`; sin `fecha`, la del original).
- **Botón «Reversar»:** solo si `funciones.asientos_manuales.acciones.reversar` **y** el asiento es `vigente`, de tipo
  `manual`, `historico` o `ajuste`, con `origen === null` (`FpLibro.accionesDeLaFicha` → `{boton, texto}`); si el rol
  puede y el asiento no lo admite, se dice por qué (apertura, cobro de la cartera, reverso, reversado, cierre, otro
  origen). Nada se edita ni se borra: el reverso es otro asiento y el expediente del manual pasa a `anulado`.

```json
201 {"reverso": {"id": 63, "numero": "2026-000062", "fecha": "2026-02-01", "tipo": "reverso", "reversa_de": {"id": 7, "numero": "2026-000006"}},
     "asiento": {"id": 7, "numero": "2026-000006", "estado": "reversado", "reversado_por": {"id": 63, "numero": "2026-000062"}},
     "expediente": {"id": 4, "version": 3, "estado": "anulado", "sin_respaldo": true, "…": "el expediente completo (entrada 13)"}, "repetido": false}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion", "errores": {"motivo": ["Indica por qué se reversa el asiento (hasta 300 caracteres)."]}}
400 {"error": "El reverso no puede ser anterior al asiento que reversa (01/02/2026).", "codigo": "fecha_del_reverso"}
409 {"error": "El asiento de apertura no se reversa desde el diario: se corrige con un ajuste o una sustitución de la apertura.",
     "codigo": "no_reversable", "asiento": {"id": 1, "numero": "2025-000001"}}
409 {"error": "Este asiento ya está reversado.", "codigo": "ya_reversado", "reverso": {"id": 3, "numero": "2026-000002"}}
```

  Otros: 400 `fecha_futura`, `fecha`; 409 `periodo_cerrado`, `anterior_al_corte`, `ejercicio_cerrado` (junto a la fecha,
  con el motivo conservado); `no_reversable` de un cobro de la cartera trae además `expediente`; 409 `empresa_cambiada`;
  413; 302 y 403 de CSRF: sin perder el motivo. La misma `clave` vale en el 400 y en el reintento.
- **Falta (servidor):** en `GET api/diario/<id>/`, `expediente {id, estado, referencia, sin_respaldo}` (la ficha no puede
  mostrar la marca «Sin respaldo»), `capacidades {reversar}` y `origen.url`/`recurso` (entrada 9); la auditoría
  `asiento_reversado` no tiene lectura.
- **Falta (diseño):** el diálogo del reverso (hoy un formulario en la sección «Corregir este asiento», con la advertencia
  de que es otro asiento y no se deshace), la cabecera de datos (`dl` de dos columnas, una a 360 px), la nota del asiento
  inicial y la huella (texto largo partido).

## 11. Libro mayor — `/contabilidad/mayor/`

- **Pinta:** U5 (`mayor.html`, `mayor.js`; `#fpMayor`). **Pendiente** (esqueleto). Debe leer de la URL
  `?cuenta=<id>&desde=&hasta=` (así lo enlazan el diario, la ficha del asiento, el balance y el asistente). Servidor de P5.
- **Para abrir:** `view_asiento` (`funciones.diario_mayor.acciones.ver`). No escribe: sin clave, versión ni CSRF.
- **Endpoint:** `GET api/mayor/?cuenta=<id>&desde=&hasta=&tercero_tipo=&tercero_id=&tercero_identificacion=&pagina=&por_pagina=`
  (`cuenta` obligatoria, **de movimiento**, también desactivada con historia; selector por `GET api/cuentas/?q=`;
  sin fechas, el mes en curso; `tercero_tipo` `cliente | proveedor | otro` con `tercero_id` o `tercero_identificacion`
  —los cobros de la cartera inicial llevan la identificación del auxiliar, no un id—; 100 por página, máximo 500).
- **Campos:** `cuenta {id, codigo, nombre, clase, auxiliar, activa}`, `desde`, `hasta`, `fecha_corte`, `tercero`,
  `saldo_anterior`, `apertura {debe, haber, en_rango}`, `movimientos[] {fecha, asiento {id, numero, tipo, estado},
  linea, concepto, origen | null, tercero | null, documento | null, debe, haber, saldo}` (saldo corrido después de la
  línea, sigue de una página a otra), `totales {debe, haber}` de todo el rango, `saldo_final`, `avisos[]`, `provisional`,
  `causas`, `causas_detalle`, `paginacion`.
- **Reglas de lo que se pinta:** el saldo inicial de la apertura es **`apertura.debe − apertura.haber`, nunca
  `apertura.debe` solo** (con una apertura sustituida, `debe` suma las dos aperturas y `haber` lleva el reverso: Bancos
  `{"debe": "10200.00", "haber": "5000.00"}` = 5 200,00). `en_rango: true` = la línea de la apertura está entre los
  movimientos; `false` con `fecha_corte` < `desde` = ya está en el saldo anterior («Saldo inicial de la apertura: 5 000,00
  (incluido en el saldo anterior)»); corte posterior a `hasta` o `null` = sin frase. **Con filtro de tercero**, `apertura`
  va siempre en cero y llega el aviso `tercero_sin_apertura` en lugar de la frase (el asiento de apertura no lleva
  tercero: el saldo inicial de cada cliente o proveedor está en la cartera inicial). Marcar `asiento.estado` reversado o
  reverso; enlazar el número a `/contabilidad/diario/<asiento.id>/`.

```json
{"cuenta": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos", "clase": "activo", "auxiliar": "banco", "activa": true},
 "desde": "2026-01-01", "hasta": "2026-01-31", "tercero": null, "fecha_corte": "2025-12-31",
 "saldo_anterior": "5000.00", "apertura": {"debe": "5000.00", "haber": "0.00", "en_rango": false},
 "movimientos": [
   {"fecha": "2026-01-10", "asiento": {"id": 2, "numero": "2026-000001", "tipo": "origen", "estado": "vigente"}, "linea": 1, "concepto": "Cobro de saldo inicial",
    "origen": {"tipo": "aplicacion_auxiliar", "id": 1, "evento": "registro", "numero": null, "url": null}, "tercero": null, "documento": null,
    "debe": "500.00", "haber": "0.00", "saldo": "5500.00"},
   {"fecha": "2026-01-15", "asiento": {"id": 3, "numero": "2026-000002", "tipo": "manual", "estado": "vigente"}, "linea": 1, "concepto": "Aporte de capital",
    "origen": null, "tercero": null, "documento": null, "debe": "100.00", "haber": "0.00", "saldo": "5600.00"}],
 "totales": {"debe": "600.00", "haber": "0.00"}, "saldo_final": "5600.00", "avisos": [],
 "provisional": true, "causas": ["Los documentos de la operación todavía no se contabilizan."],
 "causas_detalle": [{"codigo": "motor_pendiente", "texto": "Los documentos de la operación todavía no se contabilizan."}],
 "paginacion": {"pagina": 1, "por_pagina": 100, "total": 2, "paginas": 1}}
200 (Clientes con tercero_tipo=cliente&tercero_identificacion=0900000001) {"…": "…", "apertura": {"debe": "0.00", "haber": "0.00", "en_rango": false},
     "avisos": [{"codigo": "tercero_sin_apertura", "texto": "El asiento de apertura no lleva tercero: este mayor no incluye el saldo inicial de cada cliente o proveedor, que está en la cartera inicial."}]}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"cuenta": ["Es una cuenta de grupo: elige una cuenta de movimiento."], "desde": ["Escribe la fecha como AAAA-MM-DD."]}}
```

  (Sin cuenta, 400 `{"cuenta": ["Elige la cuenta del mayor."]}`: la pantalla no pide el mayor hasta que se elige.)
- **Falta (pantalla, U5):** filtros (cuenta, desde, hasta y, opcional, tercero), la tabla con «Saldo anterior» y «Saldo
  final», el aviso de la apertura o `tercero_sin_apertura`, el aviso provisional y la paginación. Desde el asiento
  inicial del diario, el enlace al mayor de cada cuenta con `desde` y `hasta` que incluyan el corte.

## 12. Balance de comprobación — `/contabilidad/balance/`

- **Pinta:** U5 (`balance.html`, `balance.js`; `#fpBalance`). **Pendiente** (esqueleto). Debe leer `?desde=&hasta=` de
  la URL. Servidor de P5.
- **Para abrir:** `view_asiento`.
- **Endpoint:** `GET api/balance/?desde=&hasta=&nivel=&solo_con_saldo=1` (sin fechas, el mes en curso; `nivel` 1 a 99,
  la respuesta trae `niveles` para el selector; `solo_con_saldo` `1|true` o `0|vacío`).
- **Campos:** `desde, hasta, nivel, niveles, solo_con_saldo, fecha_corte`, `filas[]` en orden de árbol `{cuenta {id,
  codigo, nombre, tipo, nivel, clase, padre_id, activa}, saldo_anterior (con signo), apertura_debe, apertura_haber, debe,
  haber (sin la apertura), saldo_deudor, saldo_acreedor}` (un grupo suma a sus descendientes), `totales
  {saldo_anterior_deudor, saldo_anterior_acreedor, apertura_debe, apertura_haber, debe, haber, saldo_deudor,
  saldo_acreedor}` (solo de las cuentas de movimiento, se muestren o no), `cuadra` (comprobación del libro, no
  «contabilizado»), `provisional`, `causas`, `causas_detalle`. Las columnas de apertura solo tienen importe cuando el
  corte cae en el rango (en bruto, con los reversos dentro). Sin cierre de ejercicio (bloque 6), las cuentas de resultados
  arrastran su saldo al año siguiente en el saldo anterior.

```json
{"desde": "2026-01-01", "hasta": "2026-01-31", "nivel": null, "niveles": 2, "solo_con_saldo": true, "fecha_corte": "2025-12-31",
 "filas": [
   {"cuenta": {"id": 1, "codigo": "1", "nombre": "ACTIVO", "tipo": "grupo", "nivel": 1, "clase": "activo", "padre_id": null, "activa": true},
    "saldo_anterior": "10000.00", "apertura_debe": "0.00", "apertura_haber": "0.00", "debe": "600.00", "haber": "500.00", "saldo_deudor": "10100.00", "saldo_acreedor": "0.00"},
   {"cuenta": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos", "tipo": "movimiento", "nivel": 2, "clase": "activo", "padre_id": 1, "activa": true},
    "saldo_anterior": "5000.00", "apertura_debe": "0.00", "apertura_haber": "0.00", "debe": "600.00", "haber": "0.00", "saldo_deudor": "5600.00", "saldo_acreedor": "0.00"},
   {"cuenta": {"id": 4, "codigo": "1.1.03", "nombre": "Clientes", "…": "…"}, "saldo_anterior": "3000.00", "…": "…", "haber": "500.00", "saldo_deudor": "2500.00", "saldo_acreedor": "0.00"},
   "…",
   {"cuenta": {"id": 11, "codigo": "3.1.01", "nombre": "Capital social", "…": "…"}, "saldo_anterior": "-6500.00", "…": "…", "haber": "100.00", "saldo_deudor": "0.00", "saldo_acreedor": "6600.00"}],
 "totales": {"saldo_anterior_deudor": "10000.00", "saldo_anterior_acreedor": "10000.00", "apertura_debe": "0.00", "apertura_haber": "0.00",
             "debe": "600.00", "haber": "600.00", "saldo_deudor": "10100.00", "saldo_acreedor": "10100.00"},
 "cuadra": true, "provisional": true, "causas": ["Los documentos de la operación todavía no se contabilizan."],
 "causas_detalle": [{"codigo": "motor_pendiente", "texto": "Los documentos de la operación todavía no se contabilizan."}]}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"nivel": ["Escribe un nivel entre 1 y 99."], "solo_con_saldo": ["Escribe 1 para ver solo las cuentas con saldo o movimientos, o 0 para verlas todas."]}}
```

  Con un borrador en el rango, `causas_detalle` empieza por `pendientes_de_confirmar` («Hay asientos en borrador sin
  confirmar en el rango: todavía no están en el libro.», `cantidad`).
- **Falta (pantalla, U5):** filtros (desde, hasta, nivel, «solo con saldo»), la tabla con sangría por `nivel` y grupos
  destacados (las columnas de apertura solo si alguna fila tiene importe), el pie con `totales` y `cuadra`, el aviso
  provisional y el enlace de cada cuenta de movimiento a su mayor del mismo rango
  (`fp.paginaUrl('mayor', null, {cuenta: id, desde, hasta})`).

## 13. Borradores y asientos registrados — `/contabilidad/asientos/`

- **Pinta:** U5 (`asientos.html`, `asientos.js`; `#fpAsientos`). **Pendiente** (esqueleto). Servidor de P6, encendido
  (`CONSTRUIDO = ('asientos_manuales',)`: la función `asientos_manuales` sale `disponible` con `acciones {ver,
  registrar, confirmar, reversar}`; `asientos`, la contabilización por comprobante, sigue pendiente con D7).
- **Para abrir:** `view_asiento`.
- **Endpoints:** `GET api/asientos/?mes=AAAA-MM|todos&estado=&evento=&codigo=&origen_tipo=&origen_id=&sin_respaldo=1|0&pagina=&por_pagina=`
  (sin `mes`, el mes en curso) y `GET api/asientos/<expediente>/`.
- **Forma del expediente** (la misma en la lista, en `GET asientos/<id>/`, en el alta, la edición, el descarte, la
  confirmación y el reverso; entrada 14): `id, version, fecha, origen (manual | aplicacion_auxiliar), evento, concepto,
  motivo, referencia, sin_respaldo, documento, tercero, importe, estado (`borrador`, `confirmado`, `anulado`,
  `descartado`; en los de la cartera también `pendiente`, `con_excepcion` o `sin_efecto`), lineas[] {linea, cuenta {id, codigo, nombre}, concepto, debe, haber,
  tercero, selector, dimension, clave, concepto_tributario}, totales {debe, haber, cuadra}, excepciones[], regla,
  asiento {id, numero, fecha} | null, reverso, divergente, anulacion_pendiente, capacidades {resolver, confirmar,
  reprocesar, sin_efecto, editar_lineas, recontabilizar, descartar, reversar}, avisos[], creado_por, creado_en,
  confirmado_por, confirmado_en, descarte {motivo, por, en} | null`. En `GET asientos/<id>/`, además `hecho {concepto,
  referencia}`, `huella_origen`, `tesoreria_cuenta` e `historial[]` (su asiento y su reverso).
- **Lista:** `resumen {por_estado, por_excepcion, sin_respaldo, pendientes (los borradores de todos los meses, por mes:
  «tienes 2 borradores en enero»), sin_expediente, sin_procesar, no_contabilizables, …}`, `motor` (null), `capacidades
  {registrar, confirmar, reversar, procesar: false}`, `paginacion`. `null` en lo que es del motor de reglas (`regla`,
  `sin_expediente`, `sin_procesar`, `no_contabilizables`, `motor`). Los expedientes de los cobros y pagos de la cartera
  inicial (P4) salen también, en solo lectura: capacidades en falso, `sin_respaldo: null` (su marca la da la cartera) y
  `documento.recurso` hacia la cartera; editar, descartar o confirmar uno responde 409 `no_es_manual` con ese recurso.
  Filtros: `codigo` cuenta solo lo pendiente; `sin_respaldo=1|0` cuenta los manuales no descartados
  (`resumen.sin_respaldo` = `paginacion.total` de `sin_respaldo=1`).

```json
{"mes": "2026-01",
 "asientos": [{"id": 1, "version": 1, "fecha": "2026-01-10", "origen": "aplicacion_auxiliar", "evento": "registro", "concepto": "", "motivo": "",
               "referencia": null, "sin_respaldo": null,
               "documento": {"tipo": "aplicacion_auxiliar", "id": 1, "numero": "001-001-000000001", "url": null,
                             "recurso": {"tipo": "auxiliar_apertura", "id": 1, "api": "/contabilidad/api/apertura/cartera/1/"}},
               "tercero": "CLIENTE FICTICIO 1", "importe": "500.00", "estado": "pendiente", "lineas": [],
               "totales": {"debe": "0.00", "haber": "0.00", "cuadra": false}, "excepciones": [], "regla": null, "asiento": null,
               "reverso": null, "divergente": false, "anulacion_pendiente": false,
               "capacidades": {"resolver": false, "confirmar": false, "reprocesar": false, "sin_efecto": false, "editar_lineas": false,
                               "recontabilizar": false, "descartar": false, "reversar": false},
               "avisos": [], "creado_por": "prueba.esquema", "creado_en": "2026-11-18T08:56:21.266456+00:00",
               "confirmado_por": null, "confirmado_en": null, "descarte": null}, "…"],
 "resumen": {"por_estado": {"pendiente": 1, "borrador": 0, "con_excepcion": 0, "confirmado": 0, "anulado": 1, "sin_efecto": 0, "descartado": 1},
             "por_excepcion": [], "sin_respaldo": 0, "pendientes": [], "sin_expediente": null, "sin_procesar": null,
             "no_contabilizables": {"pruebas_o_sin_autorizar": null, "calculado_en": null}},
 "motor": null, "capacidades": {"registrar": true, "confirmar": true, "reversar": true, "procesar": false},
 "paginacion": {"pagina": 1, "por_pagina": 100, "total": 3, "paginas": 1}}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"mes": ["Escribe el mes como AAAA-MM (o «todos»)."], "estado": ["Estado no reconocido."]}}
```

- **Falta (pantalla, U5):** la lista con los estados como etiqueta (`borrador`, `confirmado`, `anulado` = reversado,
  `descartado`; `pendiente` de la cartera, que no se toca desde aquí), la marca «Sin respaldo» (un descartado sin
  referencia sale `sin_respaldo: true` en la lista general aunque ya no cuenta ni aparece en el filtro: decide la
  pantalla si se pinta), el aviso de lo pendiente de otros meses con `resumen.pendientes` (enlace a `?mes=<mes>`), el
  enlace de una fila de la cartera a `documento.recurso.api` y el reverso desde el expediente (`capacidades.reversar`,
  mismo diálogo que la entrada 10).

## 14. Asiento nuevo y edición del borrador — `/contabilidad/asientos/nuevo/` (`?expediente=<id>`)

- **Pinta:** U5 (`asiento_nuevo.html`, `asiento_nuevo.js`; `#fpAsientoNuevo`). **Pendiente** (esqueleto). Editar un
  borrador es la misma página con `?expediente=<id>` (id de **expediente**); no hay otra ruta.
- **Para abrir:** `view_asiento`; guardar `add_asiento` (`funciones.asientos_manuales.acciones.registrar`; en la
  edición, `capacidades.editar_lineas`); confirmar `change_asiento` (`capacidades.confirmar`); descartar
  `capacidades.descartar`.
- **Endpoints:**
  - `POST api/asientos/manuales/` `{clave, tipo: manual | ajuste, fecha, concepto, motivo, referencia?, lineas: [...]}`
    → 201 el expediente (`{"asiento": {…}, "repetido": false}`; 200 `repetido: true` con la misma clave y el mismo
    contenido).
  - `PATCH api/asientos/manuales/<id>/` `{version, tipo?, fecha?, concepto?, motivo?, referencia?, lineas?}` (solo lo
    que cambia; `lineas` sustituye el conjunto; `referencia: ""` la quita; sin cambios, la misma versión).
  - `POST api/asientos/manuales/<id>/descartar/` `{version, motivo}` → `estado: descartado` con `descarte {motivo, por,
    en}`.
  - `POST api/asientos/<id>/confirmar/` `{version, clave}` → 200 el expediente `confirmado` con `asiento {id, numero,
    fecha}`; la misma clave otra vez, `repetido: true` y ningún asiento más. La pantalla puede encadenar guardar y
    confirmar.
- **Campos:** `fecha` no futura y desde el día siguiente al corte; `concepto` y `motivo` obligatorios, hasta 300;
  `referencia` hasta 100, **vacía se guarda igual y el asiento sale `sin_respaldo: true`** (P14; ayuda propuesta: «número
  de acta, factura, transferencia u otro documento que respalda el asiento»); `lineas` de 2 a 500: `cuenta_id` (de
  movimiento, activa; selector `GET api/cuentas/?q=`), `debe`/`haber` (uno solo mayor que cero, el otro `null` o vacío,
  dos decimales como máximo), `concepto?` (200), `tercero?` (`{tipo: cliente|proveedor|otro, identificacion, nombre}`,
  sin `id`), `concepto_tributario?` (vacío o `iva_ventas`, `iva_compras_credito`, `iva_compras_sin_credito`,
  `ret_renta_por_pagar`, `ret_iva_por_pagar`, `ret_renta_recibida`, `ret_iva_recibida`). **Sin `documento` ni
  `componente`** (400). Un borrador que no cuadra **se guarda** con la excepción `asiento_descuadrado` y `totales.cuadra:
  false`; confirmar responde 409 `con_excepciones` hasta que se corrija.
- **Aviso `cuenta_con_detalle` (H7):** el alta, la edición y la confirmación devuelven `avisos[{codigo:
  cuenta_con_detalle, cuenta_id, texto}]` cuando una línea usa una cuenta con auxiliar: mostrarlo junto a esa línea con
  el `texto` del servidor **tal cual** (nombra el detalle por su etiqueta, remite a Cartera inicial solo en Clientes y
  Proveedores y en Inventario dice que el kardex no cambia); no impide guardar ni confirmar.

```json
201 {"asiento": {"id": 2, "version": 1, "fecha": "2026-01-15", "origen": "manual", "evento": "manual", "concepto": "Aporte de capital",
                 "motivo": "Aporte del socio según acta de enero", "referencia": "Acta de junta 01/2026", "sin_respaldo": false,
                 "documento": null, "tercero": "", "importe": "100.00", "estado": "borrador",
                 "lineas": [{"linea": 1, "cuenta": {"id": 3, "codigo": "1.1.02", "nombre": "Bancos"}, "concepto": "Depósito del socio",
                             "debe": "100.00", "haber": "0.00", "tercero": null, "selector": "", "dimension": "", "clave": "", "concepto_tributario": ""},
                            {"linea": 2, "cuenta": {"id": 11, "codigo": "3.1.01", "nombre": "Capital social"}, "concepto": "", "debe": "0.00", "haber": "100.00",
                             "tercero": {"tipo": "otro", "id": null, "identificacion": "0912345678", "nombre": "SOCIO FICTICIO"}, "…": "…"}],
                 "totales": {"debe": "100.00", "haber": "100.00", "cuadra": true}, "excepciones": [], "regla": null, "asiento": null, "reverso": null,
                 "divergente": false, "anulacion_pendiente": false,
                 "capacidades": {"resolver": false, "confirmar": true, "reprocesar": false, "sin_efecto": false, "editar_lineas": true,
                                 "recontabilizar": false, "descartar": true, "reversar": false},
                 "avisos": [{"codigo": "cuenta_con_detalle", "cuenta_id": 3,
                             "texto": "La cuenta 1.1.02 Bancos lleva detalle (Bancos): este asiento cambia su saldo en el libro, pero no el de su detalle."}],
                 "creado_por": "contador.demo", "creado_en": "2026-11-18T08:56:21.304700+00:00",
                 "confirmado_por": null, "confirmado_en": null, "descarte": null},
     "repetido": false}
400 {"error": "Revisa los datos marcados.", "codigo": "validacion",
     "errores": {"tipo": ["Elige el tipo de asiento: manual o de ajuste."],
                 "fecha": ["La fecha es anterior al inicio de la contabilidad (01/01/2026): lo anterior al corte va en la apertura."],
                 "motivo": ["Indica el motivo (hasta 300 caracteres)."], "referencia": ["La referencia es un texto de hasta 100 caracteres."],
                 "lineas.0.documento": ["Un asiento manual no lleva documento: el asiento de un documento lo registra su propio flujo."],
                 "lineas.1.concepto_tributario": ["Elige un concepto tributario de la lista o déjalo vacío."],
                 "lineas.0.debe": ["Escribe el importe con dos decimales como máximo."]}}
409 {"error": "El asiento no se puede confirmar todavía: revisa lo que falta.", "codigo": "con_excepciones",
     "excepciones": [{"codigo": "asiento_descuadrado", "texto": "El asiento no cuadra: el debe suma 45.00 y el haber 40.00.", "linea": null,
                      "nivel": "bloquea", "detalle": {"debe": "45.00", "haber": "40.00", "diferencia": "5.00"}}]}
```

| Respuesta | Qué hace la pantalla |
|---|---|
| 400 `validacion` | `fp.pintarErrores` (líneas bajo `[data-lista="lineas"] [data-fila="N"]`), conservar lo escrito |
| 400 `cuenta_inactiva`, `cuenta_de_grupo`, `importe`… al confirmar | el libro revalida: pintar `errores` y ofrecer editar (sigue en borrador) |
| 409 `clave_usada` con `asiento` | el formulario ya se guardó como ese borrador: abrir `/contabilidad/asientos/nuevo/?expediente=<id>` sin recargar ni escribirlo de nuevo; sin `asiento`, `r.texto` y recargar |
| 409 `version` | el borrador cambió y sigue en borrador: mostrar `r.datos.asiento` y ofrecer recargar |
| 409 `estado` | ya no está en borrador (descartado, anulado, doble clic en descartar); va antes que `version` |
| 409 `ya_confirmado` | confirmar con otra clave, editar o descartar un confirmado (trae `asiento`): mostrarlo; la corrección es reversarlo |
| 409 `con_excepciones` | mostrar la diferencia y volver al formulario |
| 409 `no_es_manual` | un expediente de la cartera: enlazar a `recurso.api` |
| 409 `periodo_cerrado`, `anterior_al_corte`, `ejercicio_cerrado` | `r.texto` |
| 409 `datos_por_completar` | sin inicio contable: enlazar `faltan[].url` |

- **Reglas que tomó P6 y conviene revisar con la propietaria o el contador:** máximo 500 líneas; se rechazan `documento`
  y `componente`; `cuenta_id` en texto de cifras se admite; una edición sin cambios no sube la versión; orden de los
  rechazos al editar 404, `no_es_manual`, `version`, `ya_confirmado`/`estado`, 400. Un doble clic en «Guardar» al editar
  (dos PATCH con la versión 1 y el mismo cambio) sigue respondiendo 409 `version` (el expediente sigue en borrador); la
  salida sería responder 200 sin cambios cuando lo pedido ya es lo guardado.
- **Falta (diseño):** el **editor de líneas** (filas con selector de cuenta por búsqueda, debe, haber, concepto y,
  plegados, tercero y concepto tributario; totales al pie con «cuadra / no cuadra» y la diferencia; añadir y quitar
  filas; errores por fila): no hay componente compartido en `facturaporaqui.css` ni en `fp-contable.js`. El prototipo
  `propuestas/fase-contable/asiento.html` (28/10, estático, sin borrador, referencia ni reverso) no lo cubre.

## 15. Kardex por producto — `/contabilidad/kardex/`

- **Pinta:** Codex (plantilla publicada `contabilidad/kardex.html`). **Cambio pendiente** pedido por P2.
- **Endpoints:** `GET api/kardex/movimientos/?producto=<id>` y la lista de la página: cada movimiento manual trae ahora
  `de_apertura: true | false`, verdadero **solo** con la clave exacta que escribe la apertura,
  `apertura-<apertura>-<producto>` con el producto del movimiento (una clave antigua que solo empieza por `apertura-` es
  `false` y se anula como cualquier otra).
- **Qué cambiar:** con `de_apertura: true`, no pintar «Anular» y etiquetar «Saldo inicial de la apertura contable» (su
  `documento` dice «Apertura contable al 31/12/2025»). Si se intenta igual:

```json
409 {"error": "Este saldo inicial lo registró la apertura contable: no se anula desde el kardex, sino reversando o sustituyendo la apertura.",
     "codigo": "movimiento_de_apertura",
     "movimiento": {"id": 3, "clave": "apertura-7-1", "tipo": {"id": "saldo_inicial", "name": "Saldo inicial"}, "anulado": false, "de_apertura": true, "…": "…"}}
400 {"error": "Las claves que empiezan por «apertura-» son de la apertura contable: vuelve a abrir el formulario e inténtalo de nuevo.", "codigo": "clave"}
```

  (el formulario sin JavaScript de la página ya muestra el texto del 409). Un saldo inicial manual espera al candado del
  libro mientras se confirma una apertura (segundos): no cambia la pantalla.

## 16. Ficha de la compra importada — `/importacion/documentos/<id>/compra/`

- **Pinta:** P7 en `importacion/compra.html` (excepción declarada de C11), funcional con las clases que había; **revisión
  de Codex**. Nada se pinta con la guarda apagada.
- **Endpoint:** `POST /importacion/api/documentos/<id>/compra/` con la casilla `confirmar_anterior_al_corte` (value
  `si`); la propuesta trae `apertura` (forma abajo) solo cuando la guarda detiene el documento y nada más lo bloquea.
- **Marcado:** `div.alert.alert-warning[data-guarda="anterior_al_corte"]` con `<b>{marca}.</b> {texto}` y
  `input[type=checkbox][name=confirmar_anterior_al_corte][value=si]#id_confirmar_anterior_al_corte` con la etiqueta
  `apertura.casilla` (se conserva marcada tras un error). Un documento que respalda la apertura sale como los demás
  bloqueos (`div.alert[data-bloqueo="vinculado_a_la_apertura"]`) y la ficha no ofrece crear.
- **Forma de `apertura`** (propuesta de la compra, ítem del lote y ficha del 07; `null` con la guarda apagada, después del
  corte o en uno bloqueado por otra causa —también `sin_permiso`—, salvo que lo bloquee la propia guarda; la fecha del
  corte cuenta como incluida):

```json
{"codigo": "anterior_al_corte", "motivo": "fecha", "marca": "Incluido en la apertura",
 "texto": "Emitido el 09/09/2026, hasta el corte de la apertura contable (19/09/2026, inclusive): su efecto ya está en los saldos de la apertura. Crear la compra volvería a sumar la cuenta por pagar y el stock. Hazlo solo si la apertura no lo incluye; si lo incluye, déjalo como respaldo en «Documentos anteriores al corte».",
 "fecha_corte": "2026-09-19", "fecha_emision": "2026-09-09", "confirmacion": "confirmar_anterior_al_corte",
 "casilla": "Confirmo que la apertura contable no incluye esta compra (emitida hasta el corte del 19/09/2026)",
 "vinculo": null, "auxiliar": null, "url": "/contabilidad/apertura/historico/"}
{"codigo": "vinculado", "motivo": "vinculo", "marca": "Respalda la apertura",
 "texto": "Este documento respalda la apertura contable (destino «Consulta»): no se incorpora, para no duplicar lo que ya está en los saldos iniciales. Si el vínculo no correspondía, anúlalo en «Documentos anteriores al corte» para incorporarlo.",
 "confirmacion": null, "casilla": null, "vinculo": {"id": 1, "destino": "consulta"}, "auxiliar": null, "…": "…"}
```

  Variantes del texto y de la casilla: 04 («…Registrar la nota de crédito volvería a descontar la cuenta por pagar del
  proveedor…», «…esta nota de crédito…»), 05 («…volvería a sumar la cuenta por pagar…», «…esta nota de débito…»), 07
  (entrada 17). Con `motivo: "auxiliar"` el comprobante está en un auxiliar vigente de la apertura confirmada (por su
  clave, por su id o, en proveedores, por RUC del emisor, tipo y número): `auxiliar {id, cuenta}` y el texto «Este
  comprobante está en el detalle de la apertura contable (cuenta 2.1.01 Proveedores, PROVEEDOR FICTICIO S.A., documento
  001-002-000000801): su saldo ya se registró al abrir la contabilidad y no se incorpora otra vez.»
- **Negativas:** 400 `codigo: "confirmar_anterior_al_corte"` («Este comprobante se emitió hasta el corte de la apertura
  contable (19/09/2026, inclusive) y su efecto ya está en los saldos de la apertura: confirma que la apertura no lo
  incluye para crear la compra, o déjalo como respaldo en «Documentos anteriores al corte».») y `codigo:
  "vinculado_a_la_apertura"` (el texto del bloqueo).
- **Límite que la entrega dice:** una compra anterior al corte hecha por `/pos/purchase/add/` o por capturas no pasa por
  la guarda (regla F5: lo verán los bloques 3 y 4).

## 17. Ficha de la retención recibida (07) — `/importacion/documentos/<id>/retencion-recibida/`

- **Pinta:** P7 en `importacion/retencion_recibida.html` (dos líneas: el aviso y la casilla `form.confirmar_anterior_al_corte`);
  revisión de Codex. Mismo marcado y misma forma de `apertura` que la entrada 16, con el texto «…Registrar la retención
  volvería a descontar la cartera del cliente y a sumar el crédito tributario…», la casilla «Confirmo que la apertura
  contable no incluye esta retención (…)» y la negativa «…para registrar la retención…». Ya registrada
  (`ya_registrada`) o con otro bloqueo: ni aviso ni casilla.

## 18. Incorporar un lote — `/importacion/lotes/<id>/incorporar/`

- **Pinta:** P7 en `importacion/incorporar.html` y `static/js/importacion-masiva.js` (excepción C11); revisión de Codex.
- **Lo que añade:** una cuarta casilla global, debajo de las tres de siempre, solo con `plan.guarda`
  (`div.form-check[data-guarda="anterior_al_corte"] > input[name=confirmar_anterior_al_corte]`); en «Estado», la marca
  (`span.fp-import-tag[data-state="anterior_al_corte"]` «Incluido en la apertura» o `[data-state="vinculado"]`
  «Respalda la apertura»); en «Detalle», el texto y «Requiere: confirmar que la apertura no lo incluye»; el JS envía
  `opciones.confirmar_anterior_al_corte`. Un ítem bloqueado por otra causa (también `sin_permiso`) trae `apertura: null`.
  Negativas en `resultados[]` con los códigos de la entrada 16.

```json
{"activa": true, "fecha_corte": "2026-09-19", "confirmacion": "confirmar_anterior_al_corte",
 "casilla": "Incorporar también las emitidas hasta el corte de la apertura (19/09/2026): solo las que la apertura no incluye (si no, se duplican cuentas por pagar, stock y retenciones)",
 "requiere": "confirmar que la apertura no lo incluye", "url": "/contabilidad/apertura/historico/"}
```

  (`plan.guarda` del lote; `null` si no actúa.)
- **Falta (diseño, Codex):** (1) `span.fp-import-tag[data-state="anterior_al_corte" | "vinculado"]` no tiene color propio
  en `static/css/facturaporaqui.css` (no se tocó); (2) el resumen de la confirmación (`#fpIncorporarResumen`) no dice
  cuántos son anteriores al corte ni si la casilla está marcada (dato: `plan.items[].apertura.codigo`); (3) la casilla es
  global, como las otras tres (decisión de la especificación); por documento haría falta otro contrato de `opciones`.

## 19. Ficha del documento importado y bandejas — `/importacion/documentos/<id>/`, bandejas de importación

- **Pinta:** Codex (`importacion/documento.html`, `bandeja.html`). **Pendiente.** Hoy la marca de la guarda solo sale al
  crear la compra, al registrar el 07 y en el lote.
- **Falta (servidor, pequeño, para P11 o P13):** `documento_dict` con `apertura` (la forma de la entrada 16) leída con
  `historico.lectura_de_lote(company, documentos)` para una página entera (tres consultas).
- **Falta (diseño):** dónde y cómo se ve la marca «Incluido en la apertura» / «Respalda la apertura» en la ficha y en las
  bandejas.

## 20. Corregir la apertura confirmada (Parte E: impacto, ajuste y su reverso, sustituir, reversar) — dentro de `/contabilidad/apertura/`

- **Pinta:** Codex. **Pendiente** (H8 de `mapas/critico.md`: sin página propia). Lo natural es una sección «Corregir la
  apertura confirmada» en el asistente (`#fpApertura`, paso 5), que ya pinta la confirmada y su `historial`. Lista
  completa con respuestas reales: `interfaz-pendiente/P12.md` (fuera del repositorio, en la carpeta del recorrido); aquí,
  lo que hace falta para conectarla. Rutas bajo `/contabilidad/api/` con `?empresa=<id>` y `fp.leer` / `fp.enviar`.

| Bloque | Endpoint | Permiso / capacidad | Envío → respuesta |
|---|---|---|---|
| Impacto (antes de cualquier acción) | `GET apertura/<id>/impacto/` | `view_apertura` | `aplicaciones[]`, `asientos_posteriores`, `primera_fecha`, `periodos_cerrados[]`, `ejercicio_del_corte_cerrado`, `ajustes_vigentes`, `ultimo_ajuste {id, numero, apertura_id, fecha}` o null, `movimientos_kardex`, `auxiliares_vigentes`, `vinculos_historicos`, `divergentes[]`, `dependientes`, `sustitucion_en_curso {id, estado, version, fecha_corte}` o null, `puede_ajustar`, `puede_sustituir`, `puede_reversar`, `motivos[] {codigo, texto, acciones}` |
| Botones | — | `capacidades.ajustar`, `.sustituir`, `.reversar` de `GET apertura/` (rol, estado y licencia; desde el cierre, también en falso con una sustituta en preparación) **y** `impacto.puede_*` | mostrar cada botón con su capacidad; sin ella, el `texto` de `impacto.motivos[]` |
| Ajuste | `POST apertura/<id>/ajustes/` | `change_confirmacion_apertura` | `{empresa, version, clave, motivo, fecha, lineas: [{cuenta_id, debe \| null, haber \| null, concepto?}], auxiliares?: {agregar: [...], anular: [ids]}, incompletos_aceptados?}` → 201 `ajuste`, `apertura {id, version}`, `auxiliares`, `conciliacion[]`, `divergentes[]`, `repetido` (200 con `repetido: true` al reintentar la misma `clave`) |
| Reversar un ajuste (solo el último) | `POST apertura/ajustes/<ajuste>/reversar/` | `change_confirmacion_apertura` | `{empresa, clave, motivo, fecha?, version?}` → `ajuste` (`estado: reversado`, `asiento_reverso`), `apertura {id, version}`, `auxiliares`, `conciliacion`, `divergentes` |
| Sustituir | `POST apertura/<id>/sustituir/` | `change_confirmacion_apertura` (con `copiar_respaldos: true`, además `add_apertura`) | `{empresa, clave, motivo, cambios?: {fecha_corte?}, copiar_respaldos?}` → 201 `apertura` (borrador con `sustituye`), `vigente`, `copiado` (lo copiado de la vigente; con `copiar_respaldos`, `respaldos` y `respaldos_no_disponibles`), `repetido` (200 al reintentar) |
| Reversar la apertura | `POST apertura/<id>/reversar/` | `change_confirmacion_apertura` | `{empresa, version, clave, motivo}` → `apertura` (`estado: reversada`, `asiento_reverso`, `anulados`), `repetido` |

- **Errores que la pantalla muestra (`r.texto`, y el dato que traen):** 400 `validacion` (`errores.lineas.<n>.<campo>`,
  `errores.auxiliares.agregar.<n>.<campo>`, `errores.cambios.<campo>`), 400 `asiento_descuadrado` y `cambio_de_modalidad`
  (sustituir solo cambia el corte: cambiar de modalidad es reversar y crear otra); 409 `sustitucion_en_curso
  {sustituta}`, `apertura_existente`, `sin_asiento`, `auxiliar_no_concilia`, `auxiliar_incompleto {lineas, sobran?}`,
  `auxiliar_con_aplicaciones {documentos}`, `auxiliar_duplica_operativo`, `apertura_con_ajustes {ajustes}`,
  `periodo_cerrado`, `ejercicio_cerrado`, `anterior_al_corte`, `rango_solapado`, `ajuste_fuera_de_orden`,
  `ajuste_de_otra_apertura`, `apertura_reversada`, `version`, `estado`, `clave_usada`. Ciclo de la `clave`: la misma en
  cada reintento del mismo envío; nueva tras un éxito.
- **Historial:** eventos nuevos `ajustada`, `ajuste_reversado`, `sustitucion_iniciada`, `sustituida`, `reversada`; en la
  sustituta confirmada, `confirmada` trae `sustitucion {sustituida, asiento_reverso, auxiliares_anulados,
  kardex_anulados, divergentes[]}`.
- **Falta (diseño):** pintar `apertura.sustituye` («Sustituye a la apertura N») y `apertura.motivo` en el borrador de una
  sustituta; enlazar cada expediente de `impacto.divergentes[]` con su documento en la cartera inicial (entrada 7).
- **Falta (servidor):** nada.
