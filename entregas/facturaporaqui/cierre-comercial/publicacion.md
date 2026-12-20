# Cierre comercial · publicación en producción

**Publicado el 20/12/2026 a las 02:54 UTC (19/12, 21:54 de Ecuador).** `app.facturaporaqui.com` atiende `18b1a51`
(`18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`) con las 23 migraciones aplicadas. Autorización expresa de SuproHosting para
ese código: publicación inmediata, integración en `plataforma` y validación final parcial de PostgreSQL aceptada.

## 1. Condiciones comprobadas antes de intervenir

| Condición | Resultado |
|---|---|
| Nadie facturando | 0 peticiones a la aplicación en las 2 h 45 min anteriores y 0 envíos de formularios en 8 h; última factura creada 22 h antes; 0 comprobantes en proceso con el SRI; 0 transacciones abiertas |
| Estado de partida | Producción en `73c2523`; `plataforma` era ancestro directo de `18b1a51`; sin suites ni respaldos en marcha |
| Validación parcial de PostgreSQL | De `3b84336` (suite PostgreSQL completa) a `18b1a51` solo cambian `static/js/functions.js` y tres archivos de `tests/`; sobre `18b1a51`, 120 pruebas de PostgreSQL y la suite SQLite completa (4.280) aprobadas |
| Aislamiento de las pruebas frente al SRI real | `tests/test_sin_red_externa.py`: 5 aprobadas (la red se cierra en `socket` desde `tests/conftest.py`). La verificación en producción no emitió ningún comprobante |
| Respaldo nuevo | `respaldos/previo-20261220-024912/` (VM101): base, 85 tablas, y archivos privados con su lista de huellas |
| Integridad del respaldo | Restaurado en una base temporal en 132 s: 85 tablas y 7.167 filas idénticas a la base publicada; 1.398 archivos privados con la misma huella |

## 2. Despliegue

Procedimiento ensayado ([ensayo-migraciones.md](ensayo-migraciones.md), apartado 10), con el `desplegar.sh` de la versión nueva.

| Hora (UTC) | Paso |
|---|---|
| 02:52:12 | Temporizadores del SRI y de importación parados, ninguna tarea suya en marcha y 0 transacciones largas. Empieza `desplegar.sh pruebas 18b1a51…` |
| 02:52 | Código, entorno virtual y volcado previo del despliegue: `respaldos/pre-20261220-025212-18b1a512.dump` |
| 02:52:35 – 02:53:31 | **23 migraciones, al primer intento** (56 s; en el ensayo, 102 s con tráfico artificial) |
| 02:53 | Caché, estáticos, `check --deploy` sin errores y claves de firma: 13 cifradas, **0 ilegibles** |
| 02:53:54 | Activación y reinicio; `/login/` responde 200 |
| 02:54:00 | Fin: 1 min 48 s en total. Un solo rol de base de datos, como siempre |
| 02:55:07 | Temporizadores otra vez en marcha; la consulta al SRI (02:55:28) y la importación (02:57:27) terminan bien con el código nuevo |

Migraciones aplicadas: `comprobantes 0024`; `contabilidad 0004` a `0018`; `pos 0039`, `0040` y `0041`; `proformas 0006`;
`tenancy 0014`, `0015` y `0016`.

## 3. Comprobaciones posteriores

- `REVISION` en servicio: `18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`. `migrate --check` sin pendientes y
  `makemigrations --check` sin cambios. Tablas con seguridad por filas forzada: **76** (las 21 tablas nuevas la tienen).
- **Datos de los clientes intactos:** el volcado previo del despliegue, restaurado en una base temporal, frente a la base
  ya migrada: **43 de 43 tablas fiscales idénticas fila a fila** (facturas, notas, retenciones, guías, compras,
  secuenciales, cartera, kardex) y 73 de 85 en total. Las 12 que difieren: permisos, tipos de contenido, menú y registro
  de migraciones (las cambian las migraciones a propósito); sesiones, accesos y auditoría (los tres inicios de sesión de
  la verificación) y el último acceso de las dos cuentas de demostración.
- **Navegador, en el dominio publicado, solo lectura** (cuentas de demostración, sin enviar formularios de negocio): las
  66 pantallas del menú, sus 15 formularios de alta y el inicio; 97 cargas en total, **0 errores de JavaScript, 0
  respuestas 5xx y 0 peticiones fallidas**. 67 abren, 6 piden plan (la segunda empresa de demostración está en el plan
  gratuito) y 24 redirigen por rol o por candado.
- Lo nuevo responde: el resumen del inicio (indicadores, pendientes y alertas), «Cotizaciones» dentro de «Comprobantes
  emitidos», el listado de facturas con páginas del servidor, la clave del envío en el formulario de factura y el aviso
  «Sin respuesta del servidor» con «Reintentar» en el JavaScript servido. En la base: columna y restricción única de la
  clave del envío en facturas, notas de crédito, notas de débito, guías y gastos.
- **Candados cerrados** para una empresa fuera de las listas: Numeración, las ocho pantallas de Contabilidad, las cinco de
  Tributario y el resumen contable (403). Asientos automáticos apagados: 0 asientos y 0 cuentas en la base.
  `FPA_CLIENTES_COMPARTIDOS` no está definida. El archivo de entorno no se tocó (sin cambios desde el 02/12/2026).

## 4. Supervisión de 30 minutos

De 02:55:20 a 03:25:26 UTC, una muestra por minuto (31 muestras): servicio activo en todas, mismo proceso (0 reinicios), **0 trazas de error, 0 respuestas 5xx y 0 trabajadores caídos** en 279 peticiones atendidas desde la activación; `/login/` respondió 200 en todas (entre 9 y 104 ms en el servidor); memoria de la aplicación entre 303 y 323 MB; las tareas del SRI y de importación (cada 5 minutos) terminaron bien todas las veces.

## 5. Lo que no se pudo verificar en producción

- **Contabilidad, Tributario y Numeración con una empresa habilitada.** Las cuentas de demostración no están en esas
  listas y no se usan cuentas de clientes para probar. En producción solo se comprobó que siguen cerrados fuera de las
  listas; su funcionamiento está cubierto por las suites y por el ensayo sobre la copia del respaldo.
- **Emitir en producción.** No se emitió ninguna factura ni nota (llegaría al SRI). El doble envío con la misma clave se
  probó en las suites, en el navegador sobre la vista previa y en el ensayo; en producción se comprobó que el formulario
  lleva la clave y que la base tiene la restricción.

## 6. Recuperación

- **Sin perder operaciones (preferida): volver solo el código.**
  `bash /root/invoice15/despliegue-18b1a51/deploy/scripts/desplegar.sh pruebas --revertir` con los dos temporizadores
  parados. La base queda migrada y `73c2523` funciona sobre ella (ensayado: 13 s); lo que los clientes hayan registrado
  se conserva. La carpeta de `73c2523` sigue en `releases/`.
- Deshacer también las migraciones o restaurar un volcado: [ensayo-migraciones.md](ensayo-migraciones.md), vueltas V2
  y V3. Restaurar un volcado pierde lo registrado después de tomarlo: solo como último recurso y decidido con SuproHosting.
- Respaldos de esta publicación: `respaldos/previo-20261220-024912/` (base y archivos, restauración probada) y
  `respaldos/pre-20261220-025212-18b1a512.dump`.

## 7. Observaciones

- **«Diseño de factura» ya estaba abierto a todas las empresas** en producción desde el 02/12/2026
  (`FPA_DISENO_FACTURA_PILOTO=*`). Esta publicación no lo cambió; los documentos del cierre lo daban por cerrado en piloto
  y quedan corregidos.
- Al arrancar, gunicorn anota «Control server error … Read-only file system»: ya salía con la versión anterior y no
  afecta al servicio.
- Registros en VM101: `/root/invoice15/cierre-comercial/registros/publicacion-*` y
  `/opt/facturaporaqui/pruebas/registros/migrate-20261220-025212-18b1a512.log`. Guion del recorrido:
  `/root/capturas/fpa-publicacion-18b1a51.mjs`.
