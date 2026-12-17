# Cierre comercial · paquete contabilidad (P13 del recorrido contable)

Rama `cc/contabilidad` (desde `fase/cierre-comercial`, punta de partida `6db6c88`). Zona: `core/contabilidad` y sus pruebas.
Criterio de la propietaria: «Apertura mediante saldos o historial, plan de cuentas, asientos, diario, mayor, balances y
trazabilidad.» Todo el recorrido sigue detrás del Complemento Contable (lista de RUC) y de PlanMiddleware; el motor
automático (matriz v4, M1–M37) sigue apagado y sin tocar.

## Lectura (decisión por criterio)

a = ya existe y funciona (no se toca) · b = brecha de backend que se cierra aquí · c = solo interfaz (Codex) · d = pendiente real

| Criterio o punto | Decisión | Sustento |
|---|---|---|
| Apertura mediante saldos | a | `core/contabilidad/apertura.py`, `vistas_apertura.py`, `apertura_importar.py`; `tests/test_apertura*.py` |
| Apertura mediante historial (reconstrucción y documentos anteriores al corte) | a | `historico.py`, `vistas_historico.py` (P11); `tests/test_apertura_historico.py` |
| Plan de cuentas e importación | a | `cuentas.py`, `importar_cuentas.py`; `tests/test_capacidades.py`, `test_paginas_contables.py` |
| Asientos manuales, bandeja y reverso | a | `asientos_manuales.py`, `bandeja.py` (P6/U5); `tests/test_asientos_manuales.py` |
| Asientos por comprobante (motor de reglas) | d | `capacidades.py` función `asientos` con decisión D7; matriz por validar con el contador |
| Diario con paginación en servidor | a | `vistas_diario.py:150-170` (página por `paginacion.tramo`, líneas de la página en una consulta `_con_lineas:81`) |
| Mayor con saldo anterior agregado y paginación | a | `mayor.py:144-233` (`SaldoCuentaMes` por meses enteros + bordes; página con `tramo`) |
| Balance de comprobación con agregados en base | a | `mayor.py:278-313` (acumulados mensuales + bordes por `values().annotate()`) |
| Estados financieros (situación y resultados) | d | `capacidades.py` función `estados_financieros`, decisión D5 (correspondencia con el catálogo de la Superintendencia) |
| Trazabilidad (eventos, auditoría, origen y reverso del asiento) | a | `EventoApertura`, `AuditLog`, `Asiento.reversa_de`; `tests/test_diario.py`, `test_apertura_ajustes.py` |
| Sin complemento no se ve ni se alcanza nada del recorrido | a | `tests/test_complemento_contable.py:100` recorre cada ruta de `core/contabilidad/urls.py` y las páginas |
| P13-1 `ORDEN_BLOQUEOS` sin `producto_no_inventariado` (sale al final) | b | `apertura.py:1188`; nota P2 en puntos-de-extension §P2 |
| P13-2 `_cuentas_sin_auxiliar` no cuenta los detalles fijados de la apertura confirmada | b | `capacidades.py:175`; nota P8 |
| P13-3 `capacidades.sustituir/ajustar/reversar` en `true` con una sustituta ya en preparación | b | `apertura.py:524` frente a `dependientes.py:200` (la ruta responde 409) |
| P13-4 permisos de `historico`: capacidades lee «basta uno» y la API pide todos | b | `capacidades.py:321-325`, `paginas.py:86` frente a `historico.py:366-370` (REV-P0-4) |
| P13-5 textos de los avisos `guarda_importacion_apagada` y `motor_pendiente` | b | `capacidades.py:247-263`; propuesta de la ficha de P7 |
| P13-6 prueba cruzada P4 × P6 sobre un cobro real de la cartera (bandeja, `no_es_manual`, `no_reversable`) | b | §17.3 punto 7 de puntos-de-extension |
| P13-7 MIGRACIONES-FASE-CONTABLE.md (tres migraciones, vuelta de 0018) | a | ya escrito por la unión: `MIGRACIONES-FASE-CONTABLE.md:1272-1301` |
| P13-8 añadidos al contrato V9 | b (documento) | `CONTRATO-CONTABLE-V9.md:265-268` todavía dice que `cartera_inicial` e `historico` están pendientes |
| P13-9 lista única de interfaz con P11, P12, U4, U5 y U6 | c | `INTERFAZ-PENDIENTE-CONTABLE.md` no recoge la Parte E (P12) |
| P13-10 HANDOFF «archivos compartidos que se tocaron» | — | HANDOFF no se edita en este encargo: la lista va abajo, en Notas para el integrador |

## Hecho

**Contabilidad (recorrido, costuras de la ola 3 y pendientes de P13)** — commits `868d056`, `5e10221`, `54ad9bc`, `d1adf7f`:

- `apertura.ORDEN_BLOQUEOS`: `producto_no_inventariado` detrás de `saldo_inicial_posterior` (antes salía al final, como
  un código desconocido).
- `capacidades._cuentas_sin_auxiliar`: cuenta también el detalle fijado en las líneas de la apertura confirmada
  (`LineaApertura.detalle`); ya no dice «ninguna cuenta está declarada como de clientes» cuando la confirmada lo conserva.
  Una consulta más, acotada a la empresa activa.
- `apertura.capacidades_de`: con una sustituta de la vigente en preparación, `sustituir`, `ajustar` y `reversar` en
  falso (antes `true` y la ruta respondía 409). Una consulta, solo si alguna de las tres iba a salir verdadera.
- Permisos de `historico` (REV-P0-4): forma `capacidades.TODOS(...)` (un `frozenset` que `capacidades.tiene` evalúa con
  `all`); la función y la página piden `view_apertura` **y** `view_documentoimportado` (destinar, `add_apertura` y
  `view_documentoimportado`), como su API. Un rol con solo `view_apertura` queda `sin_permiso` y no abre la página.
- Textos de los avisos `guarda_importacion_apagada` (propuesta de la ficha de P7) y `motor_pendiente` (añade «la
  apertura y sus ajustes», que P12 contabiliza).
- Prueba cruzada P4 × P6 con un cobro real registrado por el servicio de la cartera: la bandeja lo muestra sin acciones
  y con el recurso hacia su auxiliar; confirmar, editar y descartar responden `no_es_manual`, el diario `no_reversable`;
  el hecho queda una sola vez (un expediente, un asiento, sin líneas nuevas); otra empresa no lo ve (404).
- Lista única de interfaz (`INTERFAZ-PENDIENTE-CONTABLE.md`): estados del índice tras U4, U5 y U6 y entrada 20 nueva
  (Parte E de P12, sin pantalla).
- Contrato V9: funciones encendidas (`cartera_inicial`, `historico`, `asientos_manuales`), permisos «todos», licencia
  adicional, `url`/`recurso` en `faltan` y `avisos`, causa `pendientes_de_confirmar`, capacidades con sustituta en curso,
  orden de `producto_no_inventariado` y el evento `confirmada` con `respaldos`, `lotes_de_saldos` y `excepcion_respaldo`.
- Ya funcionaba (sin cambios): apertura por saldos e historial, plan de cuentas, asientos manuales, diario, mayor,
  balance de comprobación, trazabilidad y el cierre del recorrido sin complemento (ver la tabla de lectura).

## Contratos nuevos para Codex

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

## Mediciones

Datos ficticios, SQLite de pruebas, `tests/test_cc_contabilidad.py::TestConsultasPorPagina` (también pasa en
PostgreSQL). Consultas por petición, contando sesión y permisos:

| Qué | Con 5 asientos (+5 borradores) | Con 120 asientos (+120 borradores) |
|---|---|---|
| `GET /contabilidad/api/diario/` página 1 | 13 | 13 |
| `GET /contabilidad/api/diario/` página 2 (`por_pagina=2`) | 13 | 13 |
| `GET /contabilidad/api/asientos/?mes=todos` (bandeja) | 15 | 15 |

Mayor y balance: constantes con 10 y con 1 000 asientos (`tests/test_reportes_contables.py::
test_numero_de_consultas_constante_con_10_y_con_1000_asientos`, ya existía). No hubo N+1 que corregir en la zona: el
diario pagina en servidor y trae las líneas de la página en una consulta; mayor y balance agregan en base
(`SaldoCuentaMes` por meses enteros y bordes). Coste de lo nuevo: `_cuentas_sin_auxiliar` +1 consulta;
`capacidades_de` +1 solo con una apertura confirmada y alguna de las tres acciones permitida.

## Pendiente real

| Punto | Tipo | Motivo |
|---|---|---|
| Asientos por comprobante (motor de reglas, matriz v4) | validación contable | espera la validación del contador (M1–M37, D7); el motor sigue apagado |
| Estados financieros | decisión externa | D5: correspondencia con el catálogo de la Superintendencia de Compañías |
| Bancos y conciliación | decisión externa | D6: muestras reales de extractos |
| Cierre y reapertura de mes | decisión externa | decisión n.º 8: qué impide un mes cerrado y quién cierra o reabre |
| Formulario 101 | validación fiscal | numeración de casilleros y fórmula de la conciliación tributaria |
| Pantalla de la Parte E y diseño final de las pantallas de U4, U5 y U6 | interfaz (Codex) | entradas 6–8, 11–14 y 20 de la lista única |
| `documento_dict` con `apertura` en la ficha del documento importado | fuera de la zona | `core/importacion` (entrada 19 de la lista única) |
| REV-P8-1 (salida de `cuenta_con_detalle` hacia la naturaleza del detalle); P1 (desvincular un documento saldado); REV-P3-6 (bajar un mes conciliado pide confirmar) | decisión externa | decisiones abiertas del orquestador o la propietaria (§17.3 de puntos-de-extension) |
| HANDOFF «archivos compartidos que se tocaron» | integrador | HANDOFF no se edita en este encargo: lista abajo |

## Notas para el integrador

- Archivos compartidos que este paquete tocó: ninguno fuera de `core/contabilidad`, sus pruebas y los documentos
  contables (`CONTRATO-CONTABLE-V9.md`, `INTERFAZ-PENDIENTE-CONTABLE.md`). Sin migraciones.
- Para HANDOFF («archivos compartidos que se tocaron» del recorrido, notas P0 y P7): `core/security/menu.py`,
  `core/security/models.py`, `core/tenancy/roles.py`, `core/tenancy/models.py`,
  `core/security/management/commands/start_installation.py`, las tres plantillas de importación,
  `static/js/importacion-masiva.js` (excepción C11) y `core/importacion/{servicios,compras,recibidos,views,forms}.py`.
- Pruebas guardianas ajustadas al cambio de permisos de `historico`: `tests/test_andamiaje_recorrido.py` (la tabla de
  permisos y los codenames, ahora también de `importacion`), `tests/test_paginas_contables.py` (la tabla de páginas) y
  `tests/test_apertura_historico.py::test_ver_pide_tambien_view_documentoimportado` (antes fijaba la desviación).

## Pruebas

- Nuevas: `tests/test_cc_contabilidad.py` (7): orden de bloqueos, detalle fijado y aislamiento, sustituta en curso, cruce
  P4 × P6 con aislamiento, consultas por página. SQLite y PostgreSQL en verde (17/12, 18:51–18:55 UTC, carga 1,2–3,6).
- SQLite en verde: `test_cc_contabilidad`, `test_apertura_historico`, `test_capacidades`, `test_andamiaje_recorrido`,
  `test_apertura_preparar`, `test_apertura_ajustes`, `test_inventario_inicial`, `test_paginas_contables`,
  `test_pagina_historico`, `test_complemento_contable`, `test_cartera_inicial`, `test_asientos_manuales`, `test_diario`,
  `test_reportes_contables`.
- `manage.py check` sin problemas; `makemigrations --check` sin cambios.

## Revisión

Revisión adversarial del cambio completo (`6db6c88..08dc96c`). Sin huecos de permisos ni de aislamiento, sin doble
registro, nada fiscal ni de los pilotos tocado, sin migraciones; el motor sigue apagado. Corregido:

- Contrato para Codex: decía que la pantalla podía fiarse de `capacidades.sustituir|ajustar|reversar` «sin mirar
  `impacto`»; falso (aplicaciones, ajustes, periodos cerrados o sin asiento solo los dice `impacto.puede_*`). Corregido
  arriba; la entrada 20 ya pedía las dos.
- Entrada 20 de la lista única: las respuestas de sustituir (`copiado`, `repetido`, 200 al reintentar), reversar la
  apertura (`repetido`), reversar un ajuste (`apertura`, `conciliacion`, `divergentes`) y el 200 del ajuste repetido.
- Comentario de `apertura.CON_SUSTITUTA_EN_CURSO`: sustituir responde 409 `apertura_existente`, no `sustitucion_en_curso`.
- Pruebas: `_cuentas_sin_auxiliar` no cuenta las líneas de una apertura reversada (nueva; falla si se quita el filtro de
  estado); con la sustituta en curso, reversar la vigente responde 409 `sustitucion_en_curso`; el guardián de páginas
  comprueba que, con `TODOS`, lo que el módulo no da lo da otro módulo del menú (antes bastaba uno).
- Pruebas nuevas del paquete: 8 (no 7).
