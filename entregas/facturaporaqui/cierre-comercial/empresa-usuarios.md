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

(en curso)

## Contratos nuevos para Codex

(ninguno por ahora)

## Mediciones

Base (SQLite, datos ficticios: empresa con 2 establecimientos y 3 puntos, dueño con 3 empresas, vendedor con un punto
autorizado; consultas por petición):

| Petición | Antes | Después |
|---|---|---|
| GET /pos/product/ (dueño) | 60 | |
| GET /dashboard/ (dueño) | 64 | |
| GET /user/ (dueño) | 60 | |
| GET /configuracion/puntos/ (dueño) | 109 | |
| GET /pos/product/ (vendedor) | 36 | |

## Pendiente real

(se completa al cerrar)

## Pruebas

(se completa al cerrar)
