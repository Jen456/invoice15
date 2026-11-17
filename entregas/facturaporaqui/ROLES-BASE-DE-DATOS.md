# Roles de la base de datos: la aplicación sin DDL y un rol dueño para las migraciones (C2E-4)

17/11/2026 · paquete P10 de la entrega «recorrido contable» · rama `rec/p10-roles`.
**Preparado y ensayado en una copia restaurada; NO aplicado en producción.** Se aplica en una ventana propia, después de
publicar la entrega y solo con el ensayo en verde (decisión del orquestador del 17/11). Diseño: `/root/invoice15/contable/entrega-recorrido/mapas/roles-bd.md`.
Lo que falta antes de aplicarlo (pruebas de PostgreSQL y el ensayo repetido sobre lo que se publique) está en §10; toda
cifra que todavía no está medida va marcada **por medir en el ensayo**.

**En una frase:** el rol de PostgreSQL que hoy usa la aplicación (`facturaporaqui_pruebas`) se queda de dueño de la base y
pasa a usarse solo para las migraciones; la aplicación pasa a un rol nuevo, `facturaporaqui_pruebas_app`, que no es dueño
de nada y solo puede leer y escribir datos. No se cambia el dueño de ningún objeto (ningún `ALTER … OWNER`, ningún bloqueo
de tabla): se crea un rol, se conceden privilegios, se cambia `DATABASE_URL` del servicio y se reinicia. Con eso el libro
deja de depender de que la aplicación «no quiera» tocar su esquema: no puede.

## 1. Qué cambia y qué no

| Rol | Atributos | Es dueño de | Quién lo usa | Dónde está su URL |
|---|---|---|---|---|
| `facturaporaqui_pruebas` (el de hoy) | como hoy: LOGIN, sin SUPERUSER, CREATEDB, CREATEROLE, REPLICATION ni BYPASSRLS | la base, el esquema `public` (por ser dueño de la base) y todas las tablas, secuencias y funciones | solo `migrate` y `createcachetable` de `desplegar.sh`; `pg_restore --role` de `restaurar.sh` y `probar-restauracion.sh` | `/etc/facturaporaqui/pruebas.migraciones.env` (`root:root 0600`, una línea `FPA_DATABASE_URL_MIGRACIONES=…`) |
| `facturaporaqui_pruebas_app` (nuevo) | LOGIN e INHERIT, nada más; sin membresías | nada | Gunicorn, los temporizadores (`consultar_sri`, `procesar_importaciones`), el volcado diario y el previo, `collectstatic`, `check --deploy`, `claves_firma`, `start_installation` | `/etc/facturaporaqui/pruebas.env` (`root:facturaporaqui 0640`), en la misma línea `DATABASE_URL` de siempre |

Regla de nombres en cualquier entorno: `<rol dueño>_app`.

Lo que el rol de la aplicación tiene, y nada más (`deploy/sql/privilegios.sql`): `CONNECT` a la base; `USAGE` del esquema
`public`; `SELECT`, `INSERT`, `UPDATE` y `DELETE` en todas las tablas (en `django_migrations`, solo `SELECT`: una fila
falsa haría que `migrate` se saltara una migración); `USAGE` y `SELECT` en las secuencias; y los mismos privilegios, por
defecto, en lo que el dueño cree después. No tiene `TRUNCATE`, `REFERENCES`, `TRIGGER`, `CREATE` en el esquema ni en la
base, `TEMPORARY` (una tabla temporal con el nombre de una tabla del libro taparía la que leen sus disparadores) ni
`UPDATE` de secuencias (`setval`). `PUBLIC` pierde `CONNECT` y `TEMPORARY` sobre la base: los otros roles del clúster
(`fpa_dev`, `fpa_c2e1`) dejan de poder entrar en la base publicada.

No cambian: `config/settings.py` (la aplicación no conoce la URL del dueño), las unidades de systemd,
`respaldo-diario.sh`, `respaldo-previo.sh`, `instalar-servicio.sh`, `pg_hba.conf`, ni ningún archivo de `core/`. Las
migraciones siguen igual (las crea y las aplica el dueño; siguen con `app.platform=on` porque el dueño sigue bajo la
seguridad por filas forzada) y sus reintentos también (`lock_timeout` 5 s × 3; 1 s × 8 en 0009 y 0016).

## 2. Piezas

| Archivo | Qué hace |
|---|---|
| `deploy/sql/privilegios.sql` | Concede lo de arriba. Idempotente (retira todo lo del rol y lo vuelve a conceder en una transacción). Lo ejecuta `postgres` conectado a la base; variables `dueno` y `app`. Se niega si los dos roles no existen, son el mismo o la base no es del dueño |
| `deploy/sql/comprobar-privilegios.sql` | Una fila por falta; sin filas = bien. Mira atributos y membresías de los dos roles, la base, los esquemas, los dueños, cada tabla y secuencia, la seguridad por filas (forzada y para todos los roles), los disparadores (ninguno desactivado), los privilegios por defecto y que las funciones de `public` fijen su `search_path` con `pg_temp` al final (lo que hace `contabilidad 0017`) y no sean `SECURITY DEFINER` |
| `deploy/sql/retirar-privilegios.sql` | La reversa: solo `REVOKE` y devuelve a `PUBLIC` `CONNECT` y `TEMPORARY`. Nunca `DROP OWNED BY` |
| `deploy/scripts/roles-bd.sh` | `--ensayo` (por defecto; solo mira), `--preparar`, `--cambiar`, `--rotar`, `--deshacer`. Sabe en cuál de tres estados está el entorno (un solo rol, preparado, cambiado) y se niega si no reconoce ninguno. Las contraseñas se generan dentro, van a archivos `0600` y al servidor solo llega su verificador SCRAM; no imprime URL ni contraseñas |
| `deploy/scripts/desplegar.sh` | Si existe `<entorno>.migraciones.env` y nombra otro rol que `DATABASE_URL`: `migrate` y `createcachetable` con el dueño (la URL viaja como variable heredada, no en la línea de órdenes), y después de ellos y antes de los estáticos, como `postgres`, `privilegios.sql` y `comprobar-privilegios.sql`: con alguna falta la versión no se activa. Si el archivo existe y no sirve (vacío, de otra base, sin rol), el despliegue no empieza. Sin el archivo, o si nombra al mismo rol, todo va con un solo rol como siempre. `--revertir` no lo mira |
| `deploy/scripts/restaurar.sh`, `probar-restauracion.sh` | Con el archivo: `createdb -O <dueño>` y `pg_restore --role=<dueño>`, y sobre la copia `privilegios.sql` y la comprobación (la ACL de la base y los privilegios por defecto son de cada base y el volcado no los trae). Con faltas se detienen: `restaurar.sh`, antes de tocar lo publicado |
| `tests/test_desplegar_releases.py` | 13 casos nuevos del despliegue con dos roles (sin base de datos) |
| `tests/test_roles_bd_guion.py` | 15 casos de `roles-bd.sh` sin base de datos: el guion real con un `psql` simulado que guarda el verificador SCRAM y comprueba contra él cada contraseña |
| `tests/test_zz_privilegios_bd_pg.py` | 7 pruebas: los tres `.sql` contra PostgreSQL con `SET ROLE` al rol de la aplicación (§9: necesita un rol de pruebas en el clúster; sin él se omite y lo dice) |

## 3. Plan de aplicación en producción

Antes de empezar deben cumplirse las cuatro: (a) publicada la entrega que trae este `desplegar.sh`, `restaurar.sh`,
`probar-restauracion.sh` y `contabilidad 0017` (la comprobación da por hecho el `search_path` de las funciones). La entrega
que se publica hoy (PR #1 y «precios con IVA») no los trae: con ella no se empieza; (b) el ensayo de §10 repetido en verde
sobre el commit que esté publicado; (c) nadie desplegando ni restaurando; (d) visto quién más entra en la base (paso 1):
al preparar, `PUBLIC` pierde `CONNECT` y solo entran el dueño, el rol de la aplicación y `postgres`.
Todo se ejecuta como root en VM101, desde el checkout publicado (`/root/invoice15/src`, el de `desplegar.sh`; su `HEAD`
debe ser la `REVISION` publicada).

| # | Qué se ejecuta | Qué hace | Cuánto bloquea (medido en el ensayo, §8) | Cómo se comprueba | Cómo se deshace |
|---|---|---|---|---|---|
| 0 | `bash deploy/scripts/respaldo-previo.sh pruebas` y `bash deploy/scripts/probar-restauracion.sh <carpeta>`; anotar `systemctl show facturaporaqui@pruebas -p MainPID -p NRestarts` y `cat /opt/facturaporaqui/pruebas/current/REVISION` | Respaldo comprobado antes de tocar nada | Nada (un `pg_dump`). En el ensayo, sobre una copia del mismo tamaño y con la máquina cargada: volcado previo 1,3 s, prueba de restauración 206 s; en producción, **por medir en el ensayo** | «conteos por tabla: IDÉNTICOS» y «prueba de restauración: OK» | — |
| 1 | `bash deploy/scripts/roles-bd.sh pruebas` (es `--ensayo`) y, solo metadatos, `runuser -u postgres -- psql -X -At -d postgres -c "select usename, count(*) from pg_stat_activity where datname = 'facturaporaqui_pruebas' group by 1"` | Solo mira: estado, dueño, sesiones por rol, y qué roles entran hoy en la base | Nada | «estado: un-solo-rol»; en la consulta, solo `facturaporaqui_pruebas` (otro rol que aparezca dejaría de entrar al preparar: decidir antes) | — |
| 2 | `bash deploy/scripts/roles-bd.sh pruebas --preparar` | Crea `facturaporaqui_pruebas_app`, aplica `privilegios.sql`, comprueba (0 faltas), escribe `pruebas.migraciones.env` con la URL actual y `pruebas.rol-app.url` con la nueva, y prueba que las dos URL entran. **Lo que corre no cambia**: sigue como el dueño | Ningún bloqueo de tabla ni reinicio: en el ensayo, 4,7 s; 7 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 47); 0 bloqueos de tabla de su sesión (84 tablas); con el esquema de la entrega (105 tablas), 1,4 s; 4 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 14); 0 bloqueos de tabla de su sesión. `privilegios.sql` solo escribe ACL en el catálogo | «comprobación de privilegios: 0 faltas», «RESULTADO: preparado»; `roles-bd.sh pruebas` dice «estado: preparado» | `bash deploy/scripts/roles-bd.sh pruebas --deshacer` (en el ensayo, 4,4 s; 2 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 43); 0 bloqueos de tabla de su sesión; sin reinicio) |
| 3 | `bash deploy/scripts/roles-bd.sh pruebas --cambiar`, en baja actividad: después del volcado de las 18:15 de Ecuador y justo después de una pasada de los temporizadores (`systemctl list-timers 'facturaporaqui-*'`) | Copia `0600` del `.env`, sustituye la línea `DATABASE_URL` (misma línea, mismo dueño y permisos del archivo), reinicia el servicio y comprueba `/login/` | **Un reinicio de Gunicorn, como en cualquier despliegue**: el puerto dejó de escuchar 716 y 894 ms en los dos cambios del ensayo; las peticiones que estaban en cola o llegaron en ese hueco se cortaron o se rechazaron (18 y 19, con 9 hilos de tráfico sobre 2 workers); en producción nginx responde 502 en ese hueco. La orden entera, con la espera de la salud: 13,8 y 8,9 s. En producción (la unidad de systemd con sus `FPA_WORKERS` y nginx delante) el hueco del reinicio: **por medir en el ensayo** (el del ensayo es un Gunicorn propio con 2 workers). Ningún bloqueo en la base | «salud: /login/ → 200», «RESULTADO: cambiado»; sesiones: 0 del dueño (salvo una tarea que arrancó antes) | Automática si falla la salud (repone el `.env` y reinicia). A mano: `--deshacer` |
| 4 | **Observación: 24 horas como mínimo** (propuesta; la decide la propietaria: decisión 5 de `roles-bd.md`), que incluyan un volcado diario (18:15 EC) y su prueba de restauración. Sin operaciones reales de prueba | Nada | Nada | Las siete comprobaciones de §4, todas a cero | `--deshacer` |
| 5 | `bash deploy/scripts/roles-bd.sh pruebas --rotar` | Contraseña nueva del dueño (la anterior estuvo en el entorno de la aplicación y en la copia del `.env`), actualiza `pruebas.migraciones.env`, comprueba que la nueva entra y la anterior no, y borra las copias del `.env` anteriores al cambio | Nada: un `ALTER ROLE`, sin reinicio (en el ensayo, 1,7 s; 7 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 17); 0 bloqueos de tabla de su sesión). Se niega si hay sesiones abiertas del dueño | «la contraseña anterior ya no entra», «RESULTADO: contraseña de … rotada»; `migrate --check` con el dueño (§6) | `--deshacer` sigue valiendo (usa la URL nueva del archivo de migraciones; ensayado después de rotar) |

Los pasos 2 y 3 pueden ir en días distintos: entre uno y otro todo sigue con un solo rol (un `desplegar.sh` en ese estado
lo dice: «un solo rol (preparado, sin cambiar)»).

**Por qué 24 horas antes de rotar.** Rotar no estorba la vuelta atrás (`--deshacer` no usa la contraseña anterior), pero
borra las copias del `.env` y es el momento de dar el cambio por bueno. En 24 horas pasan 288 pasadas de cada temporizador,
el volcado diario, el respaldo nocturno del hipervisor y un día de uso real: lo que no haya dado un error de permisos en
ese tiempo no lo va a dar por el cambio de rol. Mientras no se rote, la contraseña del dueño sigue siendo la que conoció la
aplicación: no dejar pasar más de una semana.

## 4. Cómo se comprueba (paso 4 y después de cualquier despliegue o restauración)

1. `bash deploy/scripts/roles-bd.sh pruebas` → «estado: cambiado» y «comprobación de privilegios: 0 faltas».
2. Errores de permiso de la aplicación en el registro de PostgreSQL, **0**:
   `grep -cE 'facturaporaqui_pruebas_app@facturaporaqui_pruebas (ERROR|FATAL): +(permission denied|must be owner)' /var/log/postgresql/postgresql-16-main.log`
3. Errores de permiso en los registros del servicio y de las tareas, **0**:
   `journalctl -u facturaporaqui@pruebas -u facturaporaqui-sri@pruebas -u facturaporaqui-importacion@pruebas --since '<hora del cambio>' | grep -ciE 'permission denied|must be owner|InsufficientPrivilege'`
4. Las tareas terminan bien: `systemctl list-timers 'facturaporaqui-*'` y
   `systemctl status facturaporaqui-sri@pruebas facturaporaqui-importacion@pruebas` (último resultado `0/SUCCESS`).
5. El volcado diario siguiente trae las mismas tablas que el anterior:
   `journalctl -u facturaporaqui-respaldo@pruebas -n 5` («… · N tablas · …»), y `respaldo-previo.sh` +
   `probar-restauracion.sh` sobre lo publicado dan «IDÉNTICOS», «0 faltas» y «OK».
6. Quién está conectado (solo metadatos):
   `runuser -u postgres -- psql -X -At -d postgres -c "select usename, count(*) from pg_stat_activity where datname = 'facturaporaqui_pruebas' group by 1"`
   → solo `facturaporaqui_pruebas_app` (el dueño aparece solo mientras dura un `migrate`).
7. Ajustes propios del rol de la aplicación, **ninguno** (el rol puede fijárselos él mismo, §7; la comprobación no los mira):
   `runuser -u postgres -- psql -X -At -d postgres -c "select count(*) from pg_db_role_setting where setrole = 'facturaporaqui_pruebas_app'::regrole"`
   → 0. Si no, `ALTER ROLE facturaporaqui_pruebas_app RESET ALL` como `postgres` y averiguar por qué.

## 5. Cómo se deshace

`bash deploy/scripts/roles-bd.sh pruebas --deshacer`, desde cualquier estado y también después de rotar:

1. si la aplicación ya atendía con el rol nuevo: copia del `.env`, `DATABASE_URL` vuelve a ser la del dueño (la del
   archivo de migraciones), reinicio y salud (si la salud falla, repone el `.env` y sale con error sin retirar nada);
2. espera (hasta 120 s; `FPA_ROLES_ESPERA`) a que no queden sesiones del rol de la aplicación (una tarea que arrancó
   antes); si siguen, sale con error y se repite más tarde: la aplicación ya atiende como dueño;
3. en cada base donde el rol tenga algo concedido (la publicada y las copias que dejan `restaurar.sh` —
   `…_fallida_<fecha>`— o una restauración a medias), `retirar-privilegios.sql`; después `DROP ROLE`. Si el rol fuera
   dueño de algo, `DROP ROLE` falla y está bien que falle: no se usa `DROP OWNED BY`;
4. borra `pruebas.migraciones.env`, `pruebas.rol-app.url` y las copias `pruebas.env.antes-de-roles-*`.

Queda exactamente como hoy: un rol, dueño de todo, y la ACL de la base con `CONNECT` y `TEMPORARY` para `PUBLIC`. Coste:
un reinicio (en el ensayo, 9,5 s y 664 ms sin escuchar; 0 peticiones fallidas fuera de ese hueco). A mano, si el guion no estuviera: poner en `DATABASE_URL` de `pruebas.env` la URL de
`pruebas.migraciones.env` y `systemctl restart facturaporaqui@pruebas` (segundos); el rol nuevo puede quedarse, no estorba.

## 6. Después del cambio

- **Despliegues**: igual que siempre, `bash deploy/scripts/desplegar.sh pruebas <ref>`. Dice
  «privilegios: migrate con … (dueño); la aplicación, como …: aplicados y comprobados, 0 faltas». Las tablas que crea
  `migrate` nacen ya utilizables por la versión que está atendiendo (privilegios por defecto).
- **Una orden de `manage.py` con el dueño** (solo para migraciones a mano: `migrate --check`, la vuelta documentada de una
  migración con la aplicación parada). Como root:

  ```bash
  E=pruebas
  ( set -a; . /etc/facturaporaqui/$E.env; . /etc/facturaporaqui/$E.migraciones.env
    DATABASE_URL=$FPA_DATABASE_URL_MIGRACIONES; set +a; unset FPA_DATABASE_URL_MIGRACIONES
    cd /opt/facturaporaqui/$E/current &&
    PGOPTIONS="-c app.platform=on -c lock_timeout=5s" runuser -u facturaporaqui -- .venv/bin/python manage.py migrate --check )
  ```

  Un `migrate` lanzado por error con el rol de la aplicación no cambia nada: falla en la primera orden de esquema con
  `permission denied for schema public` (ensayado, §8).
- **Restauraciones**: solo con `restaurar.sh` y `probar-restauracion.sh` de esta versión o posteriores. Los anteriores
  restaurarían con el rol de la aplicación como dueño, sin avisar.
- **Ramas sin este cambio**: después del paso 3, no desplegar ninguna rama cuyo `deploy/` no traiga estos guiones (la que
  se publica hoy, PR #1 con «precios con IVA», no los trae): su `desplegar.sh` no mira el archivo de migraciones, su
  `migrate` iría con el rol de la aplicación y fallaría en la primera orden de esquema sin publicar (ensayado: tramo d0 de
  §8), y su `restaurar.sh` restauraría con el rol de la aplicación de dueño. Al unir ramas, se conserva el `deploy/` de
  esta.
- **Nunca** poner `FPA_DATABASE_URL_MIGRACIONES` en `pruebas.env` ni en una unidad de systemd: Gunicorn volvería a tener la
  llave del dueño.
- **Quien escriba migraciones**: ninguna función `SECURITY DEFINER`; toda función nueva de `public` con
  `SET search_path = public, pg_temp`; ningún `GRANT` ni `OWNER` dentro de una migración (los nombres de rol cambian por
  entorno y son de `privilegios.sql`). Si una migración lo incumple, `desplegar.sh` lo dice y no activa la versión.
- **Otro entorno** (`produccion`): el mismo guion con su nombre; el rol se llamará `<dueño>_app`.

## 7. Límites que quedan (escritos, no resueltos aquí)

- El dueño, `postgres` y root siguen pudiendo todo: la garantía es frente al rol con que atiende la aplicación.
- `migrate` corre como el usuario del sistema `facturaporaqui` (así los archivos que toca conservan su dueño), el mismo de
  Gunicorn: mientras dura un despliegue, un proceso de ese usuario podría leer el entorno de `migrate`
  (`/proc/<pid>/environ`). Cubre inyección de SQL y errores de la aplicación; no cubre ejecución de código en el servidor
  justo durante un despliegue. Cerrarlo pide otro usuario del sistema para migrar.
- `set_config('app.platform', 'on')` sigue dando al rol de la aplicación visibilidad de todas las empresas (lo necesitan
  `/plataforma/`, las órdenes de gestión y los volcados): la seguridad por filas es la segunda barrera contra olvidos del
  ORM, no contra SQL hostil.
- Con `UPDATE` sobre una tabla, PostgreSQL deja tomar `LOCK TABLE … ACCESS EXCLUSIVE`: el rol puede bloquear, no alterar.
  Y puede fijarse ajustes por defecto a sí mismo (`ALTER ROLE <él mismo> SET …`; ensayado: pasa): valen para todas sus
  sesiones siguientes, es decir, para la aplicación, aunque no le dan ningún privilegio que no tenga. La comprobación no
  los mira; los vigila la comprobación 7 de §4.
- Lo que los disparadores admiten (insertar asientos nuevos) sigue siendo cosa de la aplicación.
- La línea `pg_dump … "$DATABASE_URL"` de `desplegar.sh` (anterior a este cambio) lleva la URL del rol de la aplicación
  en la línea de órdenes mientras dura el volcado previo; `/proc` va con `hidepid`. La del dueño no pasa nunca por ahí.

## 8. Ensayo en copia restaurada (17/11/2026)

Carpeta `/root/invoice15/ensayo-roles-bd/` (`guiones/`, `registros/principal-2/` con `resumen.json`; el veredicto lo da `guiones/veredicto.py`). Base `fpa_ensayo_r`, restaurada del volcado diario `diario-20261116-231634.dump` (150 s) con un rol dueño `fpa_ensayo_r` de los mismos atributos que `facturaporaqui_pruebas`; el rol `fpa_ensayo_r_app` lo crea `roles-bd.sh`. Puerto 8797, SRI simulado, red cerrada, correo en memoria, comercio ficticio. **Los guiones son los reales del commit `59ddd41`** (`desplegar.sh`, `roles-bd.sh`, `restaurar.sh`, `probar-restauracion.sh`, `respaldo-previo.sh`, `respaldo-diario.sh` y los `.sql`), con solo sus rutas fijas cambiadas; `systemctl` es uno del ensayo que para y arranca su Gunicorn. Dos desvíos, escritos: `synchronous_commit=off` en las restauraciones de prueba, y la versión desplegada es el commit de la rama más un sustituto de `contabilidad 0017` (`core/contabilidad/migrations/0017_funciones_libro_search_path.py`, solo en un clon desechable), porque esa migración es del paquete P0 y esta rama no la trae.

Máquina compartida y cargada durante toda la pasada (carga 12.31 10.93 10.94 al empezar y 7.11 7.91 9.11 al terminar, 6 núcleos; otras sesiones corrían suites): los tiempos son de esa máquina, no de producción.

**Veredicto: 163 de 163 comprobaciones se cumplen**.

| Qué | Resultado |
|---|---|
| Punto de partida como producción hoy | Un solo rol, dueño de todo; `comprobar-privilegios.sql` da 1 falta (no hay segundo rol). 39 peticiones en la línea base, 0 fallidas |
| `roles-bd.sh --preparar` con tráfico | 4,7 s; 7 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 47); 0 bloqueos de tabla de su sesión. 0 faltas después. Archivos: `ensayo.env root:root 640;ensayo.migraciones.env root:root 600;ensayo.rol-app.url root:root 600`. La aplicación siguió conectada como el dueño |
| `--deshacer` desde «preparado» y `--preparar` otra vez | 4,4 s; 2 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 43); 0 bloqueos de tabla de su sesión; después, 1 falta (el rol ya no existe) y solo queda `ensayo.env root:root 640`. Segunda preparación: 2,7 s; 6 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 28); 0 bloqueos de tabla de su sesión |
| `--cambiar` con el servicio que no arranca (se simula) | Sale con error a los 34,0 s, repone el `.env` byte a byte (queda `ensayo.env root:root 640;ensayo.migraciones.env root:root 600;ensayo.rol-app.url root:root 600`), reinicia, «salud 200», la aplicación conecta como `fpa_ensayo_r`, estado «preparado» y 12 peticiones atendidas bien en los 10 s siguientes. Durante el hueco (244 peticiones rechazadas) no hubo otro fallo |
| `--cambiar` con tráfico | 13,8 s; 36 peticiones durante la orden, 0 fallidas fuera del reinicio; 0 muestras del monitor con esperas por bloqueo (de 138); 0 bloqueos de tabla de su sesión; 716 ms sin escuchar (18 peticiones cortadas o rechazadas en el reinicio). Después solo hay sesiones de `fpa_ensayo_r_app`. Archivos: `ensayo.env root:root 640;ensayo.env.antes-de-roles-<fecha> root:root 600;ensayo.migraciones.env root:root 600` |
| Lo publicado (`e0f2902`) atendiendo como rol de la aplicación | 230 s: 370 peticiones, 0 fallidas; seguridad 33 pasos, 0 fallidos; 0 errores de permiso en el registro de PostgreSQL |
| Desplegar sin el archivo de migraciones (`migrate` iría como la aplicación) | Falla limpio en la primera orden de esquema (`permission denied for schema public`), no se repite, 0 migraciones aplicadas, 84 tablas, sigue activa `e0f2902` y la versión se borra |
| Desplegar con la URL del dueño mal escrita | `migrate` falla por autenticación en el intento 1 de 3, no se repite, 84 tablas, sigue activa `e0f2902`; la URL no aparece en la salida (0 veces) |
| Desplegar la entrega con dos roles (`desplegar.sh` real) | 173 s; órdenes de esquema solo de `fpa_ensayo_r`; tablas 84 → 105; en 1719 muestras del monitor (cada ~100 ms) el máximo de tablas sin `SELECT/INSERT/UPDATE/DELETE` para la aplicación fue 0: cada tabla nace ya utilizable. 350 peticiones con lo publicado atendiendo como `fpa_ensayo_r_app`, 0 fallidas fuera del reinicio (23 en él, 1039 ms sin escuchar); espera máxima por bloqueo 542 ms (las migraciones, como siempre). `privilegios()`: 0 faltas. Todo lo de `public` es de `fpa_ensayo_r` (105 tablas, 103 secuencias, 6 funciones con `search_path=public, pg_temp`, 75 tablas con seguridad por filas, todas forzadas) |
| La entrega atendiendo como rol de la aplicación | 559 s: 1384 peticiones, 0 fallidas. Uso del corte por HTTP (plan de cuentas, apertura con saldos, importación, respaldo, enviar, devolver, confirmar, asiento inicial, diario, integridad): 99 pasos, 0 fallidos. Asientos por el servicio (`referencias.py`): bien. Seguridad 31 pasos, 0 fallidos. 0 errores de permiso |
| Un despliegue con una falta que `privilegios.sql` no repone (un disparador del libro desactivado) | `FALLO de privilegios: 1 falta(s)`, nombra el disparador, la versión no se activa ni se queda (2 versiones, como antes) y la entrega sigue atendiendo |
| El libro por SQL con el rol de la aplicación (`inmutable.sql` del ensayo anterior, sin cambios) | 13 intentos de `UPDATE`/`DELETE`/`INSERT` rechazados por los disparadores (`P0001`); el `ALTER TABLE … DISABLE TRIGGER`, que con el rol dueño pasaba, ahora da `42501` («must be owner of table contabilidad_asiento»); el asiento sin sellar que se intenta confirmar, rechazado al confirmar |
| Lo que el rol de la aplicación NO puede (`denegado.sql`) | 84 órdenes que debían fallar: 84 con `42501`, 0 pasaron, 0 con otro código. Por grupo: libro 40, esquema 11, temporal 6, base 4, roles 9, migraciones 3, servidor 3, filas 1, otra_tabla 7. Incluye `DISABLE`/`DROP`/`CREATE TRIGGER`, `TRUNCATE`, `DROP`/`ALTER TABLE`, `CREATE OR REPLACE FUNCTION`, políticas, objetos nuevos en `public`, tablas temporales con el nombre de las del libro, `SET ROLE`, `session_replication_role`, `setval`, `django_migrations`, `COPY … PROGRAM`. Los 6 `GRANT`/`REVOKE`/`ANALYZE` de quien no es dueño: sin efecto. La huella del esquema y de los privilegios, idéntica antes y después |
| Límites conocidos, comprobados | `LOCK TABLE contabilidad_asiento IN ACCESS EXCLUSIVE MODE NOWAIT`: pasa; `ALTER ROLE fpa_ensayo_r_app SET search_path = pg_temp`: pasa y cambia sus propios ajustes en el catálogo (se deshizo); `SELECT set_config('app.platform', 'on', true)`: pasa |
| Seguridad por filas con el rol de la aplicación (no es dueño ni tiene `BYPASSRLS`) | 75 tablas con seguridad por filas, 75 forzadas, 75 políticas para todos los roles. Sin empresa ni plataforma: 0 filas visibles en las 75. Con la empresa A: 5294 filas en 41 tablas, 0 de otra empresa; con B: 14 en 5, 0 de otra. `INSERT` para B y `UPDATE` que pasa una fila a B: `42501` por la política; `UPDATE`, `DELETE` y `SELECT` de una fila de B: 0 filas. Con el dueño (seguridad forzada): los mismos resultados (0 filas sin contexto, 0 y 0 ajenas) |
| Una tabla nueva del dueño (privilegios por defecto, sin repetir `privilegios.sql`) | La aplicación inserta, cambia, borra y lee; `TRUNCATE`, `DROP`, `ALTER` y `setval` de su secuencia: denegados; 0 faltas con la tabla creada. `migrate --check` con el dueño y con la aplicación: 0 |
| Tareas periódicas (`consultar_sri`, `procesar_importaciones`), como sus unidades | 108 pasadas (86 como `fpa_ensayo_r_app`, 22 como el dueño en los tramos de un solo rol): 0 con error, 0 con permiso denegado |
| Órdenes de gestión con trabajo pendiente, como rol de la aplicación | `consultar_sri` (SRI simulado): «consultados 1, autorizados 1, en proceso 0, con error 0»; `procesar_importaciones`: «lotes: 1 · reintentos de XML: 0»; `claves_firma`, `check --deploy`, `verificar_libro` y `collectstatic`: salida 0. Ninguna con permiso denegado |
| Respaldos con el rol de la aplicación | `respaldo-diario.sh`: 105 tablas con datos de 105; el volcado previo de `desplegar.sh`: 84 de 84 |
| `probar-restauracion.sh` real | Restaura con el dueño, aplica privilegios, «0 faltas», «conteos por tabla: IDÉNTICOS», «prueba de restauración: OK» (206 s). Control con un disparador desactivado en el volcado: sale con error y lo nombra |
| `roles-bd.sh --rotar` | 1,7 s; 7 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 17); 0 bloqueos de tabla de su sesión. La contraseña anterior del dueño, rechazada; `migrate --check` con la nueva: 0. Quedan `ensayo.env root:root 640;ensayo.migraciones.env root:root 600` |
| Vuelta atrás: `--deshacer` con la entrega atendiendo (ya rotada) | 9,5 s; la aplicación vuelve a conectar como `fpa_ensayo_r`; el rol nuevo, borrado; ACL de la base como al principio; queda `ensayo.env root:root 640`; 1 falta (no hay segundo rol). 125 s con un solo rol: 358 peticiones, 0 fallidas; seguridad 31 pasos, 0 fallidos |
| Otra vez dos roles sobre el esquema de la entrega (el orden previsto: publicar y después separar) | `--preparar`: 1,4 s; 4 peticiones durante la orden, 0 fallidas; 0 muestras del monitor con esperas por bloqueo (de 14); 0 bloqueos de tabla de su sesión. `--cambiar`: 8,9 s; 35 peticiones durante la orden, 0 fallidas fuera del reinicio; 0 muestras del monitor con esperas por bloqueo (de 89); 0 bloqueos de tabla de su sesión. 30 s: 102 peticiones, 0 fallidas; 0 faltas |
| Vuelta de solo código con dos roles (`desplegar.sh --revertir`) y de vuelta | `e0f2902` atiende como rol de la aplicación sobre la base migrada 35 s: 112 peticiones, 0 fallidas |
| `restaurar.sh` real, preparar y `--ejecutar` | La copia se restaura con el dueño, se le aplican los privilegios («0 faltas») y pasa a ser la publicada; versión `e0f2902`, 84 tablas, salud 200, la aplicación conecta como `fpa_ensayo_r_app`, 0 faltas; 30 s: 261 peticiones, 0 fallidas |
| `--deshacer` final, con cosas concedidas en la base publicada y en la que `restaurar.sh` dejó apartada | Salida 0; retirado en 2 bases; roles del ensayo que quedan: fpa_ensayo_r |
| Errores del servidor de los roles del ensayo, por tramo | De permiso: d0 1, g 4 (los únicos intentos sin bloque `EXCEPTION`: `migrate` como la aplicación en d0 y los cuatro sobre la tabla nueva en g); 0 en todos los tramos en que la aplicación atiende. Además, 2 errores de dos carreras que no son de permisos (§ hallazgos) y el asiento sin sellar de `inmutable_diferido.sql` |
| Tráfico de toda la pasada | 3910 peticiones (ventas emitidas con el SRI simulado, cobros, compras, proformas, importación, kardex, sesiones, lecturas); 395 fallidas: 393 cortadas o rechazadas en los 11 reinicios del servicio del ensayo (244 de ellas en el arranque fallido que se simula, con el servicio parado unos 20 s), 2 por la carrera de importación con la tarea y 0 más |
| Producción | `facturaporaqui@pruebas` al empezar y al terminar: `1447381 0 active Sat 2026-11-14 06:53:58 UTC` y `1447381 0 active Sat 2026-11-14 06:53:58 UTC`; `REVISION` `e0f2902`, sin cambio |

### Lo que el ensayo encontró

1. **Un defecto de `roles-bd.sh`, corregido antes de esta pasada.** En la pasada anterior (`registros/principal-1/`, commit
   `4123352`: 161 de 163 comprobaciones), el `--deshacer` final falló a mitad de camino: `restaurar.sh --ejecutar` deja la
   base anterior como `<base>_fallida_<fecha>`, con un guion en el nombre y con lo concedido al rol, y el guion rechazaba
   ese nombre después de haber retirado ya los privilegios de la base publicada (el rol quedaba sin borrar; la aplicación
   ya atendía como dueño). Corregido en `59ddd41` (las bases se calculan antes de tocar nada y sus nombres van como
   argumento o variable de `psql`), con su prueba; el mismo `--deshacer` repetido con el guion corregido sobre el estado que
   dejó aquella pasada terminó bien (`registros/principal-1/recuperacion-deshacer.log`), y esta pasada lo repite entero.
   Otro, en la pasada de prueba: el Gunicorn que arrancaba la orden de reinicio heredaba el candado del guion (en producción
   lo arranca systemd y no pasa); corregido en `4123352`.
2. **Una carrera que ya existía, ajena a los roles, entre `procesar_importaciones` y una subida en curso.** La tarea
   toma los lotes en estado «procesando», también el que una petición de subida acaba de crear y está procesando. El
   documento se importa una sola vez, pero el servidor registra `duplicate key … "documento_importado_unico"` y, según quién
   llegue primero, la entrada del lote queda «duplicado» y eso ve quien subió el archivo. Aquí la tarea pasa cada ~20 s (en
   producción, cada 5 minutos), así que coincide más. Es de `core/importacion`: no se toca en este paquete; queda anotado.
3. **`duplicate key … "fpa_cache_pkey"`**, esporádico (2 veces en la pasada anterior, ninguna en esta): dos procesos
   escriben la misma clave de la caché en base de Django a la vez; Django lo absorbe. Tampoco es de permisos.
4. **Un reinicio corta las peticiones que están en cola**: con 9 hilos de tráfico sobre 2 workers, cada reinicio del
   ensayo cortó o rechazó unas decenas de peticiones (las cifras, en la tabla). Pasa igual en cualquier despliegue de hoy;
   por eso `--cambiar` va en baja actividad.

### Limpieza

La pasada terminó a las 08:58:32 UTC, pero la sesión que la llevaba se cortó por un límite de uso antes de su limpieza
(`guiones/99_limpieza.sh`), así que la base, la copia apartada y el rol dueño del ensayo quedaron hasta las 15:31 UTC.
Entonces se borraron, con 0 sesiones abiertas en cada una, solo las bases `fpa_ensayo_r` y
`fpa_ensayo_r_fallida_20261117-085720` y el rol `fpa_ensayo_r` (el `--deshacer` final de la pasada ya había borrado
`fpa_ensayo_r_app`), y la carpeta `tmp/` entera: el `.env` del ensayo, los archivos, las firmas y los volcados de la copia,
el comercio ficticio, el registro del SRI simulado y el clon del repositorio. Quedan `guiones/`, `registros/` (con
`registros/limpieza-20261117.log`), `dev/` y `rel/` (las versiones desplegadas en el ensayo y sus registros de `migrate`,
sin claves; la limpieza de la próxima pasada la borra). El servicio publicado no se tocó: `MainPID` 1447381 y 0
reinicios al empezar la pasada, al terminarla y después de la limpieza; misma `REVISION`.

## 9. Pruebas automáticas

**SQLite** (17/11, `nice -n 19`, solo los archivos de este paquete y el que lee `deploy/systemd/`; el contenido de
`deploy/` y de estas pruebas es el de `86623dd`):

| Archivo | Casos | Resultado |
|---|---|---|
| `tests/test_roles_bd_guion.py` | 15 | 15 bien |
| `tests/test_desplegar_releases.py` | 26 (13 nuevos) | 26 bien |
| `tests/test_configuracion.py` (lee `deploy/systemd/facturaporaqui@.service`) | 1 | 1 bien |
| `tests/test_zz_privilegios_bd_pg.py` | 7 | 7 omitidas: son de PostgreSQL |

42 bien en 76 s (15:25:51–15:27:07 UTC, carga 9,82 → 8,07); las 7 omitidas, 15:28:59–15:29:02. Cada prueba nueva falla
sin su cambio: con el `desplegar.sh` anterior fallan los 13 casos nuevos de `test_desplegar_releases.py` (`4123352`); con
tres defectos metidos a propósito en `roles-bd.sh`, 7 de los 14 primeros de `test_roles_bd_guion.py` (`d54470a`), y el 15.º
falla con el guion anterior a `59ddd41`.

**PostgreSQL.** `tests/test_zz_privilegios_bd_pg.py` (7 pruebas: privilegios sin faltas e idempotentes; la comprobación ve
19 defectos metidos uno a uno; 44 órdenes de esquema con el rol de la aplicación, todas `42501`; datos y disparadores del
libro con ese rol; seguridad por filas; tabla nueva del dueño; vuelta a un solo rol) corrió una vez, terminando el 17/11 a
las 08:56 UTC tras esperar el candado compartido desde las 07:16 (carga 14,97 → 7,58): **6 bien y 1 mal**. La mala,
`test_una_tabla_nueva_del_dueno_nace_utilizable_por_la_aplicacion`, no por los privilegios: su limpieza hacía `DROP TABLE`
desde otra sesión dentro de la prueba y esperaba hasta el `lock_timeout` el candado de la secuencia, que `nextval` y
`setval` dejan en la transacción de la prueba aunque el punto de guardado se deshaga. Corregido en `86623dd` (la tabla la
crea y la borra un fixture del módulo, cuando la transacción ya terminó). **Sin volver a ejecutar: pendiente (§10)**.
Necesita el rol de pruebas `fpa_dev_app` (NOLOGIN, miembro de `fpa_dev`), que existe en el clúster; sin él se omite y lo
dice. La suite de PostgreSQL entera sigue corriendo con el rol dueño (crea la base y la vacía con `TRUNCATE`): que la
aplicación funciona entera sin ser dueña lo prueba el ensayo de §8, no la suite.

## 10. Lo que falta antes de aplicar en producción

Hoy no se usó PostgreSQL (se publicaba otra entrega en la misma máquina): estas corridas quedan pendientes, por este orden.

1. `tests/test_zz_privilegios_bd_pg.py` en PostgreSQL con el arreglo de `86623dd`: 7 bien. Y la misma prueba con los dos
   defectos de `/root/invoice15/ensayo-roles-bd/dev/sql-mutado/` (`FPA_SQL_DIR`): debe fallar (con ellos, `PUBLIC`
   conserva `CONNECT` y `TEMPORARY` y la comprobación no ve un disparador desactivado).
2. El ensayo de §8 repetido sobre el commit que se vaya a publicar (la rama unida, con la `contabilidad 0017` de verdad del
   paquete P0 y no el sustituto, y con el PR #1 ya dentro), partiendo de lo que esté publicado entonces:
   `bash /root/invoice15/ensayo-roles-bd/guiones/principal.sh <nombre> <commit>` y
   `python3 -I /root/invoice15/ensayo-roles-bd/guiones/veredicto.py /root/invoice15/ensayo-roles-bd/registros/<nombre> --texto`,
   que debe dar todas las comprobaciones. Antes hay que adaptar tres cosas de los guiones del ensayo, que hoy dan por hecho
   lo de esta pasada: `ANTERIOR=e0f2902` en `guiones/comun.sh` (pasa a ser la `REVISION` publicada); `principal.sh` copia
   siempre el sustituto de 0017 (debe hacerlo solo si el commit no trae `core/contabilidad/migrations/0017_*.py`); y
   `veredicto.py` espera `e0f2902` y 84 tablas en la versión anterior. Además, `sembrar.py` usa el ORM de `e0f2902`, y
   `corte.py` y `referencias.py`, las rutas y el ORM del corte 1: revisarlos contra lo publicado y la rama unida. Las cifras de §3 marcadas **por medir en el ensayo** salen de ahí, salvo el
   hueco del reinicio en producción, que se mide en el despliegue publicado siguiente.
3. Después, la limpieza de esa pasada: `bash /root/invoice15/ensayo-roles-bd/guiones/99_limpieza.sh` (bases
   `fpa_ensayo_r*`, los dos roles del ensayo, `rel/` y `tmp/`; también borra los registros de acceso de Gunicorn de todas
   las pasadas: con `--entre-pasadas` no toca `registros/`).

Decisiones que siguen abiertas (`roles-bd.md` §7): las horas de observación antes de rotar (propuesta: 24 h) y si se acepta
que `migrate` corra con el mismo usuario del sistema que Gunicorn (§7). El rol de pruebas `fpa_dev_app` (NOLOGIN, miembro
de `fpa_dev`) ya existe en el clúster.
