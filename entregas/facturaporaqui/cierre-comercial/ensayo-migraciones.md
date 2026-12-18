# Cierre comercial · respaldo, ensayo de migraciones y restauración

Ensayo de la publicación `73c2523` (lo publicado hoy) → `18b1a51` (`18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`) y
respaldo real de producción con comprobación de restauración. **Nada de esto publicó ni cambió producción:** el servicio
publicado sigue en `73c2523`, sin migraciones nuevas y sin datos modificados.

## 1. Veredicto

**Apta para publicar, con las condiciones del apartado 8.** La pasada completa sobre el commit definitivo terminó sin
fallos: las 23 migraciones se aplican en unos 100 s sin cortar el servicio, el código publicado hoy sigue funcionando
sobre la base ya migrada, la vuelta atrás deja el esquema idéntico al de partida y el volcado previo se restaura completo.
Las tablas fiscales (facturas, notas, retenciones, guías, compras, secuenciales, cartera, kardex) quedaron iguales fila a
fila en todas las comparaciones.

## 2. Qué se hizo y con qué

| Paso | Sobre qué | Cuándo (UTC) |
|---|---|---|
| Ensayo, pasada 1 (máquina cargada: corrían las suites) | copia del respaldo diario, `73c2523` → `3b84336` | 18/12 03:21–03:35 |
| **Ensayo, pasada 2 (completa, la que vale)** | copia del respaldo diario, `73c2523` → `18b1a51` | 18/12 10:17–10:29 |
| **Respaldo real previo** y **prueba de restauración** | producción (solo lectura), guiones de `18b1a51` | 18/12 10:33–10:36 |

- El ensayo trabaja sobre una **copia**: el respaldo diario `diario-20261217-231646.dump` (huella sha256
  `7a0e9791…9aac`, comprobada) restaurado en una base y un rol propios del ensayo, con un servidor de prueba en un puerto
  local. No se conecta a la base publicada ni escribe en las carpetas del servicio.
- Red cerrada, SRI y correo simulados. El recorrido de humo usa solo dos empresas ficticias (DEMOSTRACIÓN y OTRA-DEMO, RUC
  inventados) y usuarios creados para el ensayo.
- De `3b84336` a `18b1a51` no cambian migraciones, `deploy/` ni dependencias (solo `static/js/functions.js` y tres archivos
  de `tests/`), así que la pasada 1 y la 2 ensayan la misma base de datos; la 2 se hizo entera con el commit definitivo.
- Al terminar se borraron la base, el rol, las copias del volcado y los secretos del ensayo (0 apariciones en lo que se
  conserva). Quedan los guiones y los registros en `/root/invoice15/ensayo-cierre-comercial/` (VM101).

## 3. Tiempos

| Medida | Pasada 2 (`18b1a51`, carga 3,4–5,4) | Pasada 1 (`3b84336`, carga 4,6–12) |
|---|---|---|
| Restaurar el respaldo diario en la copia | 77 s | 101 s |
| Volcado previo de la copia | 0,8 s · 1.130.475 bytes | 2,6 s |
| **`migrate`, 23 migraciones** | **102 s, al primer intento** | 111 s, al primer intento |
| Migraciones más lentas | contabilidad 0012: 49 s · 0011: 24 s · 0007: 3,6 s · 0004: 3,6 s · comprobantes 0024: 2,5 s · pos 0039: 2,4 s | 0012: 50 s · 0011: 23 s |
| Resto del paso (caché, estáticos, `check --deploy`, claves de firma) | 7,7 + 7,2 + 6,4 + 3,8 s | 3,7 + 9,4 + 3,6 + 4,0 s |
| Activación: reinicio hasta que `/login/` responde 200 | 4,3 s (puerto cerrado 0,9 s) | 10,7 s (1,1 s) |
| Vuelta de solo código (como `--revertir`) | 4,5 s deshacer 0018 + 8,1 s de reinicio | 7,8 + 11,8 s |
| Vuelta completa de la base (22 migraciones) | 81 s | 89 s |
| Otra vez adelante, con una transacción larga en medio | 119 s en 2 intentos (ver apartado 4) | 109 s |
| **Restaurar el volcado previo** (tiempo de recuperación) | **149 s** | 188 s |

El paso «claves de firma» terminó con aviso en el ensayo porque usa una llave aleatoria y no puede leer las claves reales:
es un efecto del ensayo. En producción, con la llave real, `desplegar.sh` se detiene **antes** de activar si alguna clave
queda ilegible.

## 4. Bloqueos durante la migración

Medidos mientras la versión publicada atendía tráfico ficticio continuo (pasada 2):

- Peticiones durante `migrate`: mediana 1,8 s, percentil 95 de 3,9 s, la más lenta 5,8 s; **0 fallos** en 369 peticiones
  (línea base del servidor de ensayo: mediana 1,0 s, percentil 95 de 2,6 s).
- `contabilidad 0004` y `0007` retienen las tablas de empresas y de usuarios unos 2–2,4 s (crean claves foráneas hacia
  tablas existentes): las escrituras de esos segundos esperan, no fallan.
- `comprobantes 0024` bloquea notas de débito y guías ≈ 2,2 s; `pos 0041` bloquea facturas ≈ 1,2 s, notas de crédito
  ≈ 1,0 s y gastos ≈ 0,8 s; `pos 0039` bloquea los pagos a proveedores ≈ 2,3 s; `pos 0040` (índices) deja leer y hace
  esperar ≈ 1,6 s a las escrituras de facturas.
- **Transacción larga de por medio (probado):** con una lectura de 12 s abierta sobre facturas, `migrate` no consiguió el
  bloqueo en 5 s, se detuvo sin dejar nada a medias, esperó 10 s y terminó al segundo intento (9 s más). Es el
  comportamiento previsto de `desplegar.sh` (`lock_timeout` de 5 s y hasta 3 intentos); no hay que cambiarlo.

## 5. Convivencia de versiones y corte

- **El código publicado hoy (`73c2523`) funciona sobre la base ya migrada:** 29 comprobaciones, 0 fallos (pantallas, alta de
  producto y de cliente, una factura con el SRI simulado y una nota de crédito). Por eso se puede migrar con el servicio
  en marcha.
- Entre `migrate` y el reinicio, el menú del código viejo muestra a todas las empresas 6 módulos nuevos de contabilidad;
  pulsarlos no da error. Dura lo que tarda el resto del paso (≈ 30 s). Tras la vuelta atrás desaparecen (27
  comprobaciones, 0 fallos).
- **El único corte es el reinicio:** el puerto queda cerrado ≈ 0,9 s. Las peticiones que llegan en ese instante se
  rechazan o se cortan (18 en la activación y 20 en la vuelta, con el tráfico artificial del ensayo). Ninguna respuesta
  500 y ninguna traza de error en todo el ensayo.

## 6. Integridad

Suma de control (recuento y huella de las filas reales) de las 85 tablas previas, pasada 2:

| Comparación | Tablas iguales | Fiscales (43) | Lo que difiere y por qué |
|---|---|---|---|
| Antes → migrada | 75 de 85 | **43 de 43** | Menú, permisos, tipos de contenido y registro de migraciones (los cambian las migraciones a propósito); sesiones y caché |
| Antes → tras la vuelta completa | 79 de 85 | **43 de 43** | Permisos y tipos de contenido residuales (Django no los borra), dos tablas del menú, sesiones y caché |
| Antes → otra vez adelante | 75 de 85 | **43 de 43** | Lo mismo que la primera |
| Antes → volcado previo restaurado | 83 de 85 | **43 de 43** | Solo sesiones y caché |

- Esquema (`pg_dump --schema-only`): antes frente a tras la vuelta completa, **0 líneas distintas**; migrada frente a otra
  vez adelante, 0.
- Seguridad por filas: las tablas con seguridad forzada pasan de 55 a 76 (las 21 tablas nuevas la tienen).
- `migrate --check` y `makemigrations --check` con `18b1a51` al final: sin pendientes ni cambios.

## 7. Humo sobre `18b1a51`

65 comprobaciones, **0 fallos, 0 respuestas 500**: las pantallas principales, «Cotizaciones» dentro de «Comprobantes
emitidos», cotización → factura, y el doble envío con la misma clave en factura, factura a crédito (una sola cuenta por
cobrar), nota de crédito, nota de débito, guía y gasto: **un solo documento en cada caso**. Los candados siguen cerrados
para una empresa que no está en sus listas: Numeración, Complemento Contable y asientos automáticos (0 asientos tras
emitir).

## 8. Condiciones para publicar

1. **Usar el `desplegar.sh` de la versión nueva**, extraído con `git archive` (paso 3). El que hay en
   `/root/invoice15/src` es el viejo: no lleva el `lock_timeout` ni deshace `contabilidad 0018` al revertir.
2. **Ventana:** de 03:00 a 10:00 UTC (22:00–05:00 de Ecuador). Nunca de 23:00 a 23:40 UTC (respaldo diario). Sin suites en
   marcha y con los temporizadores del SRI y de importación parados.
3. **Vuelta atrás en el orden ensayado** (apartado 10): primero el código; la base, solo si hace falta, sin tráfico y
   con el `manage.py` de la versión nueva. En la pasada 1 la vuelta completa con tráfico provocó un interbloqueo (una
   compra de prueba abortada); en la pasada 2 no ocurrió, pero la condición se mantiene.
4. Tras una vuelta completa quedan permisos y tipos de contenido residuales, inocuos. No ejecutar
   `remove_stale_contenttypes` sin revisarlo.

## 9. Respaldo real de producción y prueba de restauración (hechos el 18/12)

Con los guiones de `18b1a51` (`deploy/scripts/respaldo-previo.sh` y `probar-restauracion.sh`). Solo leen producción.

- Carpeta: `/home/facturaporaqui/datos/pruebas/respaldos/previo-20261218-103356/` (VM101, permisos 600).
- `base.dump`: 1.128.030 bytes, 85 tablas con datos, sha256 `d6e4c9b2…ec69`. `archivos-privados.tar.gz`: 29.368.218
  bytes (archivos y firmas) con su lista de huellas.
- Restauración en una base temporal: 144 s. **Recuento por tabla idéntico al de la base publicada** (85 tablas, 7.120
  filas) y **1.390 archivos privados restaurados con la misma huella**. La base temporal se borró al terminar.
- El servicio publicado no se tocó: mismo proceso, 0 reinicios, `73c2523`.

El día de la publicación se toma otro respaldo igual (pasos 4 y 5), para que recoja lo emitido hasta ese momento.

## 10. Procedimiento de publicación (no ejecutado; requiere la autorización de SuproHosting)

Como root en VM101. `H=18b1a5122d09d5d0bc42ae453d927fc8cdc552f1`, `D=/root/invoice15/despliegue-18b1a51`.

1. `test ! -e /root/invoice15/cierre-comercial/SUITES && uptime` (sin suites y con carga baja).
2. `systemctl show facturaporaqui@pruebas -p MainPID -p NRestarts -p ActiveState; cat /opt/facturaporaqui/pruebas/current/REVISION` (debe decir `73c2523…`).
3. `rm -rf $D && mkdir -p $D && git -C /root/invoice15/src archive $H deploy | tar -x -C $D`
4. `bash $D/deploy/scripts/respaldo-previo.sh pruebas` (anotar la carpeta que imprime).
5. `bash $D/deploy/scripts/probar-restauracion.sh <carpeta del paso 4> pruebas` (debe terminar en «prueba de restauración: OK»).
6. `systemctl stop facturaporaqui-sri@pruebas.timer facturaporaqui-importacion@pruebas.timer`
7. `until ! systemctl is-active -q facturaporaqui-sri@pruebas.service && ! systemctl is-active -q facturaporaqui-importacion@pruebas.service; do sleep 2; done`
8. `runuser -u postgres -- psql -d facturaporaqui_pruebas -Atc "select count(*) from pg_stat_activity where datname = current_database() and xact_start < now() - interval '5 seconds'"` (debe dar 0).
9. `bash $D/deploy/scripts/desplegar.sh pruebas $H` (esperado: 23 migraciones en 1–2 min, ninguna clave de firma ilegible, salud 200).
10. `cat /opt/facturaporaqui/pruebas/current/REVISION; systemctl show facturaporaqui@pruebas -p MainPID -p NRestarts -p ActiveState`
11. `runuser -u facturaporaqui -- env -C /opt/facturaporaqui/pruebas/current bash -c 'set -a; . /etc/facturaporaqui/pruebas.env; set +a; .venv/bin/python manage.py migrate --check && .venv/bin/python manage.py makemigrations --check --dry-run'`
12. `runuser -u postgres -- psql -d facturaporaqui_pruebas -Atc "select count(*) from pg_class where relkind = 'r' and relrowsecurity and relforcerowsecurity"` (debe dar 76).
13. `journalctl -u facturaporaqui@pruebas --since "-15 min" --no-pager | grep -c Traceback` (debe dar 0) y humo manual **solo con la cuenta de demostración**: Comprobantes emitidos → Cotizaciones; cotización aceptada → factura.
14. `systemctl start facturaporaqui-sri@pruebas.timer facturaporaqui-importacion@pruebas.timer && systemctl list-timers --no-pager | grep facturaporaqui`
15. A los 5–10 min: `systemctl status facturaporaqui-sri@pruebas.service facturaporaqui-importacion@pruebas.service --no-pager | grep -E "Active|status="`

### Vuelta atrás (no ejecutada; en el orden ensayado)

- **V1, solo código** (la base queda migrada; `73c2523` funciona sobre ella): parar los dos temporizadores,
  `bash $D/deploy/scripts/desplegar.sh pruebas --revertir` (con el guion **nuevo**, que deshace `contabilidad 0018` antes
  del cambio) y volver a arrancar los temporizadores. En el ensayo: ≈ 13 s.
- **V2, también la base** (sin tráfico; se pierde lo escrito en plan de cuentas, apertura, libro y claves del envío):
  después de V1, con el `manage.py` de la versión nueva (su carpeta sigue en `releases/`) mientras atiende `73c2523`:
  1. `NUEVA=$(ls -1dt /opt/facturaporaqui/pruebas/releases/*-18b1a512 | head -1)`
  2. `for m in "proformas 0005_precios_con_iva" "contabilidad 0003_modulo_kardex" "pos 0038_identidad_establecimiento" "comprobantes 0023_modulo_retenciones_recibidas" "tenancy 0013_acciones_borrador_factura"; do runuser -u facturaporaqui -- env -C "$NUEVA" PGOPTIONS="-c app.platform=on -c lock_timeout=5s" bash -c 'set -a; . /etc/facturaporaqui/pruebas.env; set +a; exec .venv/bin/python manage.py migrate $0 $1 --noinput' $m || break; done`
  3. `runuser -u facturaporaqui -- env -C /opt/facturaporaqui/pruebas/current bash -c 'set -a; . /etc/facturaporaqui/pruebas.env; set +a; .venv/bin/python manage.py migrate --check'` (debe salir bien). En el ensayo: 81 s.
- **V3, último recurso:** `bash $D/deploy/scripts/restaurar.sh <volcado previo del despliegue> <carpeta de la versión 73c2523 en releases/>`
  prepara y lista lo que se perdería; solo después de decidirlo con SuproHosting, la misma orden con `--ejecutar`. En el
  ensayo, restaurar tardó 149 s.
