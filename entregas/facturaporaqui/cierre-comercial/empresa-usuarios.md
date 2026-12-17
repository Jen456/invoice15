# Cierre comercial — paquete empresa-usuarios (backend)

Rama `cc/empresa-usuarios` (desde `fase/cierre-comercial`). Zona: core/configuracion, core/user, core/security,
core/tenancy, core/login y las vistas de empresa, establecimiento y punto de emisión.

## Lectura (decisión por criterio)

a = ya existe y funciona (no se toca) · b = brecha de backend, se hace ahora · c = solo interfaz (Codex) ·
d = pendiente real (decisión externa, validación fiscal o módulo inexistente).

### Empresa y configuración
- a · Asistente de configuración inicial en 5 pasos con estado y requisitos: `core/configuracion/views.py:83` (PasoView),
  `core/configuracion/servicios.py:126` (estado).
- a · Resolución de contribuyente especial solo si la empresa lo es: `core/configuracion/forms.py:15-53`.
- a · Agregar establecimiento (con o sin punto) y agregar punto dentro de un establecimiento existente:
  `core/configuracion/views.py:425-447`.
- a · Nombre comercial y logo por establecimiento (publicado en 73c2523): `core/configuracion/puntos.py:357-470`,
  `core/configuracion/views.py:461-473`.
- a/d · Numeración: pantalla en piloto por lista de RUC (FPA_NUMERACION_PILOTO) y diseño de factura en su piloto; no se
  abren ni se toca la lógica de secuenciales (protección fiscal).
- c · Simplificar visualmente la configuración inicial: pantallas (Codex); el backend ya ofrece estado.json.

### Usuarios y permisos
- a · Por función (rol): permisos comprobados en `dispatch` para todo método, `core/security/mixins.py:56-81`;
  roles en `core/tenancy/roles.py`.
- a · Por empresa: la empresa activa sale de la membresía validada en cada petición (`core/tenancy/middleware.py:18`);
  usuarios acotados a `company_members` (`core/user/views/user/views.py:118,165`).
- a · Por punto de emisión al emitir: el servidor revalida el punto del formulario (`core/configuracion/puntos.py:136`)
  en factura, ticket, NC, retención, liquidación, ND y guía (`core/pos/views/sale/views.py:214`,
  `core/comprobantes/views.py:201,258,311,374`, `core/pos/views/credit_note/views.py:81`).
- d · Por punto de emisión al consultar (que un usuario con puntos autorizados vea solo los documentos de esos puntos):
  decisión de la propietaria pendiente (HANDOFF «Decisiones de la propietaria pendientes (1)»); hoy los listados
  ofrecen filtro por punto.
- b · Jerarquía de roles al gestionar usuarios: un Administrador (con change_user / delete_user) puede cambiar la clave,
  el usuario o el correo del Propietario, bajarle el rol, desactivarlo o quitarlo de la empresa (toma de la cuenta):
  `core/user/views/user/views.py:34-41,118-119,165-177`, `core/user/forms.py:24-31`.

### Acceso, seguridad y multiempresa
- a · Con varias empresas, todo (también «/») lleva al selector; antes respondía 500: `core/tenancy/middleware.py:9-10`,
  `tests/test_multiempresa.py:124`.
- a · `next` del selector solo interno: `core/tenancy/views.py:13`.
- a · Rutas de plataforma (grupos, módulos, respaldos, accesos) solo superusuario: `core/security/mixins.py:61`,
  `core/tenancy/roles.py:10`.
- a · Archivos subidos solo de la empresa activa: `core/security/views/files.py:43`.
- d · Borrar desde una empresa a un usuario con registros en otra (claves SET_NULL/CASCADE hacia el usuario): pendiente
  documentado en HANDOFF (requiere regla en la base con ensayo propio sobre tablas con datos).

### Rendimiento (por petición)
- b · Menú (barra lateral, cabecera y tablero): 2 consultas por grupo del menú y 2 más por cada lista, unas 28 por página:
  `core/security/models.py:76-83,271-281`.
- b · Aviso «Configura tu facturación» (procesador de contexto): `requisitos_de_emision` repite `secuencia_configurada`
  en cada rama: `core/configuracion/servicios.py:180-197`.
- fuera de zona · `/pos/product/` acción search: consultas por fila (promociones y categoría), paquete del catálogo.

## Hecho

### Usuarios y permisos (commit 2cd6fcb)
- A un Propietario solo lo gestiona otro Propietario o la plataforma (`core/tenancy/users.py`: `gestiona_propietarios`,
  `manageable_members`, `es_propietario_protegido`). Un Administrador ya no puede cambiarle la clave
  (`reset_password`/`update_password` → 403 con `MENSAJE_PROPIETARIO`), ni abrir o guardar su ficha
  (`/user/update/<id>/` → 404, sin bajarle el rol ni desactivarlo), ni quitarlo (`/user/delete/<id>/` → error, la
  membresía queda). El resto de usuarios se gestiona igual que antes.
- La empresa conserva al menos un Propietario activo (`deja_sin_propietario`): el único Propietario no se baja de rol, no
  se desactiva y no se quita (tampoco desde la plataforma); con otro Propietario activo sí.

### Rendimiento (commits 0145e0b y 1edc295)
- Menú del rol (barra lateral, cabecera y tablero): `core/security/models.py` `menu_del_rol` lo arma una vez por
  petición con dos consultas (antes dos por cada grupo del menú y la lista se pedía varias veces). Mismo contenido y
  orden (orden, nombre) y mismos módulos ocultos por empresa (`urls_ocultas`).
- Aviso «Configura tu facturación»: `requisitos_de_emision` lee la secuencia configurada una vez (antes una por rama;
  mismos mensajes y mismo resultado; no cambia ninguna regla de numeración).
- «Locales y puntos de emisión» (`puntos.estado`): las secuencias y los puntos activos se leen una vez (antes una
  consulta por punto y otra por cada Propietario o Administrador).

### Empresa y configuración, acceso, seguridad y multiempresa
- Sin cambios: lo revisado ya funcionaba (ver «Lectura»).

## Contratos nuevos para Codex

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

## Mediciones

Base (SQLite, datos ficticios: empresa con 2 establecimientos y 3 puntos, dueño con 3 empresas, vendedor con un punto
autorizado; consultas por petición):

| Petición | Antes | Después |
|---|---|---|
| GET /pos/product/ (dueño) | 60 | 25 |
| GET /dashboard/ (dueño) | 64 | 29 |
| GET /user/ (dueño) | 60 | 25 |
| GET /configuracion/puntos/ (dueño) | 109 | 67 |
| GET /pos/product/ (vendedor) | 36 | 22 |

Medido con `CaptureQueriesContext` (segunda petición, sesión caliente). El menú pasa de unas 28 consultas a 2 en toda
página con menú; el aviso de configuración, de 10 a 4 cuando falta la numeración. Queda fuera de esta zona y se anota
para su paquete: `POST /pos/product/ action=search` hace consultas por fila (promociones y categoría; 25 con 5 productos).
La prueba `tests/test_cc_menu_consultas.py` fija el techo del menú (≤ 6 consultas de menú por página, sin crecer con los
grupos) y que el contenido y el orden son los de antes.

## Pendiente real

- Permisos por punto de emisión al consultar (listados acotados a los puntos autorizados del usuario): decisión de la
  propietaria pendiente (HANDOFF, decisiones de locales y puntos (1)); al emitir ya se valida en el servidor.
- Borrar desde una empresa a un usuario con registros en otra: requiere la regla en la base para las claves hacia el
  usuario, con ensayo propio sobre tablas con datos (HANDOFF, pendiente ya documentado).
- Caducidad del enlace de recuperación de contraseña: hoy es un uuid4 de un solo uso sin vencimiento; ponerle plazo cambia
  el formato publicado del enlace y la prueba de la pantalla de acceso (`tests/test_login_marca.py`): se deja para
  decidir con la pantalla.
- Numeración (FPA_NUMERACION_PILOTO) y diseño de factura (FPA_DISENO_FACTURA_PILOTO): siguen en sus pilotos; abrirlos o
  mostrar «inicio en 000000001» para series nuevas toca secuenciales (protección fiscal).
- Simplificación visual de la configuración inicial: interfaz (Codex).

## Pruebas

- Nuevas: `tests/test_cc_usuarios_propietario.py` (Administrador frente a Propietario, Propietario frente a Propietario,
  único Propietario, plataforma, aislamiento entre empresas, marca `gestionable`) y `tests/test_cc_menu_consultas.py`
  (mismo menú que antes para cuatro roles, techo de consultas, aviso de configuración).
- Vecinas en SQLite: test_multiempresa, test_usuarios_json, test_seguridad, test_puntos_por_usuario,
  test_configuracion_facturacion, test_numeracion, y las del menú de test_andamiaje_recorrido, test_diseno_factura,
  test_numeracion y test_capacidades; además test_identidad_establecimiento, test_registro, test_login_marca y
  test_diseno_factura completas. Todas aprobadas.
- PostgreSQL: test_cc_usuarios_propietario, test_cc_menu_consultas y test_multiempresa, aprobadas.
- `manage.py check` sin avisos y `makemigrations --check` sin cambios (este paquete no añade migraciones).

## Revisión

- Corregido · Condición de carrera en «la empresa conserva un Propietario activo»: la comprobación se hacía al validar,
  fuera de la transacción, y dos Propietarios que se bajaban o se quitaban a la vez podían dejar la empresa sin ninguno.
  `deja_sin_propietario(..., bloquear=True)` bloquea las membresías de Propietario de la empresa (`select_for_update`,
  solo esa tabla) y el guardado de `UserForm` y el borrado de `UserDeleteView` repiten la comprobación dentro de su
  transacción. El borrado de la membresía y su auditoría quedan en una transacción; el borrado del usuario sin más
  membresías sigue fuera, como antes. En la carrera, el error llega como texto (`{"error": MENSAJE_SIN_PROPIETARIO}`),
  no dentro de `__all__`. Prueba: `test_al_guardar_se_repite_la_comprobacion` (falla sin la corrección).
- Contrato del borrado precisado: `POST /user/delete/<id>/` sobre un Propietario responde HTTP 200 con `{"error": ...}`;
  el 404 es del `GET`.
- Revisado sin cambios: menú (`menu_del_rol`: mismo contenido, orden y módulos ocultos; memo por petición con clave rol
  y empresa), `requisitos_de_emision` (mismas ramas y mensajes, solo una lectura) y `puntos.estado` (mismo resultado).
  Nada fiscal ni de pilotos tocado. Las mediciones de la tabla son del implementador; el revisor no las repitió (el
  techo del menú lo fija la prueba).
- Pruebas del revisor: SQLite, test_cc_usuarios_propietario, test_cc_menu_consultas, test_usuarios_json,
  test_multiempresa, test_seguridad, test_puntos_por_usuario y test_configuracion_facturacion, aprobadas; PostgreSQL,
  test_cc_usuarios_propietario y test_cc_menu_consultas, aprobadas; `check` y `makemigrations --check` sin cambios.
