#!/bin/bash
# =============================================================================
# FacturaPorAquí — publica una versión en VM101 (root).
#
#   bash desplegar.sh <entorno> <ref-git> [--primera-instalacion <correo-admin>]
#   bash desplegar.sh <entorno> --revertir           vuelve a la versión anterior
#
# Pasos: git archive de <ref> → venv con hashes (uv con copias: UV_LINK_MODE=copy) → volcado previo
# de la base → migraciones (con lock_timeout; si no consiguen un bloqueo, hasta 3 intentos) → caché
# → privilegios del rol de la aplicación (solo con dos roles) → estáticos → check --deploy
# → cambio atómico de `current` → reinicio del servicio → comprobación de salud (si falla,
# vuelve a la anterior).
# contabilidad 0018 (módulos del recorrido contable en el menú) sigue al código que queda atendiendo: una
# versión que no la trae no sabe ocultar esos módulos a las empresas sin el complemento. Si el despliegue de
# una versión que la trae no queda activo (sale antes de activarse, por un fallo o una señal, o no pasa la
# salud) y la que sigue atendiendo no la trae, 0018 se deshace con el código nuevo, la haya aplicado ese
# despliegue o no. --revertir la deshace antes de ir a una versión que no la trae y la vuelve a aplicar,
# ya atendiendo, al ir a una que la trae desde una que no. STATIC_ROOT es una sola carpeta para todas las
# versiones: la versión que vuelve a atender, o que sigue atendiendo si la nueva ya recogió los suyos,
# recoge otra vez sus estáticos (collectstatic --clear).
# Las órdenes de Django corren como el usuario facturaporaqui (los archivos que
# crean quedan con su dueño). Conserva las 5 últimas versiones; la de un despliegue que
# no queda activo (falla antes de activarse o no pasa la salud) se borra al salir. La salida
# de migrate queda en $BASE/registros/migrate-<versión>.log (se conservan 30), también si falla.
# Roles de la base: si junto al .env del entorno existe <entorno>.migraciones.env (solo de root, con
# FPA_DATABASE_URL_MIGRACIONES=<URL del rol dueño de la base>; lo crea roles-bd.sh), migrate y
# createcachetable van con ese rol y todo lo demás, con el DATABASE_URL del .env (el rol de la
# aplicación, que no es dueño de nada); después se aplican y se comprueban los privilegios
# (../sql/privilegios.sql y comprobar-privilegios.sql) y, con alguna falta, la versión no se activa.
# Sin ese archivo todo va con un solo rol, como siempre.
# Variables opcionales: FPA_REPO (por defecto /root/invoice15/src),
# FPA_STATIC_LIB (librerías de static/lib que aún no están en el repositorio) y
# FPA_SQL_DIR (los .sql de privilegios; por defecto, ../sql junto a este guion).
# =============================================================================
set -euo pipefail
umask 027

ENTORNO="${1:?Uso: $0 <pruebas|produccion> <ref-git>|--revertir [--primera-instalacion correo]}"
REF="${2:?Falta la referencia git o --revertir}"
case "$ENTORNO" in pruebas|produccion) ;; *) echo "Entorno no válido"; exit 2;; esac

USUARIO=facturaporaqui
BASE=/opt/facturaporaqui/$ENTORNO
ENVF=/etc/facturaporaqui/$ENTORNO.env
ENVF_MIGRACIONES="${ENVF%.env}.migraciones.env"   # URL del rol dueño de la base; sin este archivo, un solo rol
SQL_DIR="${FPA_SQL_DIR:-$(dirname "$0")/../sql}"
REPO="${FPA_REPO:-/root/invoice15/src}"
STATIC_LIB="${FPA_STATIC_LIB:-/root/invoice15/static-lib}"
RESPALDOS=/home/$USUARIO/datos/$ENTORNO/respaldos
CRED_DIR=/root/invoice15/credenciales
UV=/root/.local/bin/uv
SERVICIO="facturaporaqui@$ENTORNO.service"
TS=$(date +%Y%m%d-%H%M%S)
REGISTROS=$BASE/registros   # salida de migrate de cada despliegue: queda aunque se borre la carpeta de la versión
# migrate: lo que espera cada bloqueo, cuántas veces se intenta si no lo consigue y la pausa entre intentos (s)
LOCK_TIMEOUT_MIGRATE=5s; INTENTOS_MIGRATE=3; PAUSA_MIGRATE=10

PUERTO=$(sed -n 's/^FPA_PUERTO=//p' "$ENVF")
DOMINIO=$(sed -n 's/^ALLOWED_HOSTS=\([^,]*\).*/\1/p' "$ENVF")

django() {  # orden de manage.py como facturaporaqui, con las variables del entorno
  local dir="$1"; shift
  runuser -u "$USUARIO" -- env -C "$dir" PGOPTIONS="${PGOPTIONS:-}" bash -c 'set -a; . "$0"; set +a; exec .venv/bin/python manage.py "$@"' "$ENVF" "$@"
}

# Roles de la base (roles-bd.sh). ROL_DUENO queda vacío con un solo rol: sin el archivo de migraciones, o si su URL
# nombra al mismo rol que DATABASE_URL (preparado y sin cambiar). Los nombres salen de las URL sin pasar por la línea de
# órdenes; si el archivo existe y no sirve, el despliegue no empieza (--revertir no lo mira: no toca la base).
ROL_APP=""; ROL_DUENO=""; BD=""; PUERTO_BD=""; FPA_URL_DUENO=""
leer_roles() {
  [ -f "$ENVF_MIGRACIONES" ] || return 0
  local bd_dueno=""
  FPA_URL_DUENO=$(sed -n 's/^FPA_DATABASE_URL_MIGRACIONES=//p' "$ENVF_MIGRACIONES" | tail -1 | sed -e "s/^['\"]//" -e "s/['\"]$//")
  [ -n "$FPA_URL_DUENO" ] || { echo "FALLO: $ENVF_MIGRACIONES existe y no trae FPA_DATABASE_URL_MIGRACIONES. No se despliega."; exit 1; }
  IFS='|' read -r ROL_APP ROL_DUENO BD bd_dueno PUERTO_BD < <(
    set -a; . "$ENVF"; set +a; FPA_URL_DUENO="$FPA_URL_DUENO" python3 -c '
import os
from urllib.parse import unquote, urlsplit
app, dueno = urlsplit(os.environ["DATABASE_URL"]), urlsplit(os.environ["FPA_URL_DUENO"])
print("|".join((unquote(app.username or ""), unquote(dueno.username or ""), app.path.lstrip("/"), dueno.path.lstrip("/"), str(app.port or 5432))))') || true
  [ -n "$ROL_APP" ] && [ -n "$ROL_DUENO" ] && [ -n "$BD" ] && [ "$BD" = "$bd_dueno" ] || {
    echo "FALLO: $ENVF_MIGRACIONES y $ENVF no nombran un rol cada uno y la misma base. No se despliega."; exit 1; }
  if [ "$ROL_APP" = "$ROL_DUENO" ]; then ROL_DUENO=""; return 0; fi
  [ -r "$SQL_DIR/privilegios.sql" ] && [ -r "$SQL_DIR/comprobar-privilegios.sql" ] || {
    echo "FALLO: faltan privilegios.sql o comprobar-privilegios.sql en $SQL_DIR. No se despliega."; exit 1; }
}

django_dueno() {  # como django(), con el rol dueño de la base: solo para migrate y createcachetable
  # return $?, no return: dentro del trap de salida, un return sin número devuelve el estado con que sale el guion
  [ -n "$ROL_DUENO" ] || { django "$@"; return $?; }
  local dir="$1"; shift
  # La URL viaja como variable heredada (no en la línea de órdenes) y se quita antes de arrancar Python.
  FPA_URL_DUENO="$FPA_URL_DUENO" runuser -u "$USUARIO" -- env -C "$dir" PGOPTIONS="${PGOPTIONS:-}" bash -c 'set -a; . "$0"; DATABASE_URL=$FPA_URL_DUENO; set +a; unset FPA_URL_DUENO; exec .venv/bin/python manage.py "$@"' "$ENVF" "$@"
}

# Con dos roles: lo que migrate y createcachetable acaban de crear es del dueño y nace con los privilegios por defecto;
# aquí se repiten (idempotente) y se comprueban como postgres antes de activar. Los .sql van por la entrada estándar:
# postgres no lee la carpeta del repositorio. Con una falta, la versión nueva no se activa.
privilegios() {
  if [ -z "$ROL_DUENO" ]; then
    echo "  un solo rol de base de datos$([ -f "$ENVF_MIGRACIONES" ] && echo " (preparado, sin cambiar)"): sin paso de privilegios"; return 0
  fi
  local faltas
  runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -p "$PUERTO_BD" -v dueno="$ROL_DUENO" -v app="$ROL_APP" -d "$BD" \
      < "$SQL_DIR/privilegios.sql" || { echo "FALLO de privilegios: no se pudo aplicar privilegios.sql; la versión nueva no se activa"; exit 1; }
  faltas=$(runuser -u postgres -- psql -X -At -q -v ON_ERROR_STOP=1 -p "$PUERTO_BD" -v dueno="$ROL_DUENO" -v app="$ROL_APP" -d "$BD" \
      < "$SQL_DIR/comprobar-privilegios.sql") || { echo "FALLO de privilegios: no se pudo comprobar; la versión nueva no se activa"; exit 1; }
  if [ -n "$faltas" ]; then
    echo "FALLO de privilegios: $(printf '%s\n' "$faltas" | wc -l) falta(s) en la separación entre $ROL_DUENO (dueño) y $ROL_APP"
    echo "  (aplicación); la versión nueva no se activa:"
    printf '%s\n' "$faltas" | sed 's/^/    /'
    exit 1
  fi
  echo "  privilegios: migrate con $ROL_DUENO (dueño); la aplicación, como $ROL_APP: aplicados y comprobados, 0 faltas"
}

salud() {
  local codigo
  for _ in $(seq 1 20); do
    codigo=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $DOMINIO" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$PUERTO/login/" || true)
    [ "$codigo" = "200" ] && { echo "  salud: /login/ → 200"; return 0; }
    sleep 1
  done
  echo "  salud: /login/ → ${codigo:-sin respuesta}"; return 1
}

activar() {  # cambio atómico del enlace current
  ln -sfn "$1" "$BASE/current.nuevo" && mv -Tf "$BASE/current.nuevo" "$BASE/current"
}

# Estáticos de la versión que va a atender ($1), antes de su reinicio. STATIC_ROOT (del .env) es una sola carpeta para todas
# las versiones: al volver a una versión sin recogerlos otra vez, esa versión servía el JavaScript de la que se dejaba
# (17/11/2026, vuelta de f2f4e92: la venta y la proforma dejaron de funcionar).
estaticos() {
  local raiz_estaticos
  django "$1" collectstatic --noinput --clear -v 0 || return 1
  raiz_estaticos=$(set -a; . "$ENVF"; printf '%s' "${STATIC_ROOT:-}")
  if [ -n "$raiz_estaticos" ]; then chmod -R a+rX "$raiz_estaticos" || return 1; fi   # nginx (www-data) los lee
}

volver_estaticos() {  # en una vuelta: si no salen, se avisa y la vuelta sigue (el reinicio es lo que importa)
  estaticos "$1" || echo "AVISO: collectstatic de $(basename "$1") falló: repítelo a mano con ese código y reinicia el servicio"
}

# contabilidad 0018 (REV-P0-2): crea los seis módulos del recorrido contable en el menú. El código que la trae los oculta a
# las empresas sin el Complemento Contable; una versión anterior (f2f4e92, e0f2902) no sabe hacerlo y, con 0018 aplicada,
# los muestra a todas, la haya aplicado quien la haya aplicado. Por eso 0018 sigue al código que queda atendiendo: cuando
# va a atender (o sigue atendiendo) una versión que no la trae, se deshace con el código que la trae (la vuelta solo borra
# esas filas del menú y los tres permisos del asiento de los roles; ninguna tabla): al volver por la salud, con --revertir
# y al salir sin activarse (REV-INTEG-1 y 3). Al revés, --revertir a una versión que la trae desde una que no la vuelve a
# aplicar (REV-INTEG-2). Las demás migraciones se quedan: la base no vuelve.
MENU_0018=0018_modulos_del_recorrido; ANTES_0018=0017_funciones_libro_search_path
trae_0018() { [ -f "$1/core/contabilidad/migrations/$MENU_0018.py" ]; }

aplicada_0018() {  # 0 aplicada, 1 sin aplicar, 2 no se pudo leer (con el código de $1, que la trae)
  local estado
  estado=$(django_dueno "$1" showmigrations contabilidad) || return 2
  grep -qE "^ *\[X\] $MENU_0018( |\$)" <<< "$estado"
}

deshacer_0018() {  # con el código de $1, que la trae ($2, la que va a atender, no); si no se puede, se avisa y se sigue
  echo "  contabilidad $MENU_0018: se deshace con el código de $(basename "$1") ($(basename "$2"), que atiende, no la trae)"
  if ( PGOPTIONS="-c app.platform=on -c lock_timeout=$LOCK_TIMEOUT_MIGRATE" \
       django_dueno "$1" migrate contabilidad "$ANTES_0018" --noinput ); then
    echo "  contabilidad $MENU_0018 deshecha: el menú queda sin los módulos del recorrido contable"
  else
    echo "AVISO: contabilidad $MENU_0018 sigue aplicada: deshazla a mano con el código de $(basename "$1")"
    echo "  (migrate contabilidad $ANTES_0018) o todas las empresas verán seis módulos nuevos en el menú"
  fi
}

# $1, la versión que se deja; $2, la que va a atender o sigue atendiendo. Si $1 trae 0018 y $2 no, se deshace si está
# aplicada (la haya aplicado este despliegue o no: $2 la mostraría igual a todas las empresas).
deshacer_0018_si_no_la_trae() {
  trae_0018 "$1" && ! trae_0018 "$2" || return 0
  if aplicada_0018 "$1"; then deshacer_0018 "$1" "$2"
  elif [ $? -eq 2 ]; then
    echo "AVISO: no se pudo leer si contabilidad $MENU_0018 está aplicada: compruébalo con el código de $(basename "$1")"
    echo "  (showmigrations contabilidad) y, si lo está, deshazla (migrate contabilidad $ANTES_0018)"
  fi
}

# --revertir a $1, que trae 0018, desde una versión que no (la vuelta a esa versión la deshizo): con el código de $1 y ya
# atendiendo él, para que la versión que no sabe ocultar los módulos no los muestre ni un momento. Solo si 0017 está
# aplicada, que es lo que deja la vuelta de 0018: si a la base le faltan más migraciones, --revertir no migra (sería
# esquema, no solo el menú) y lo avisa. Si no se puede, se avisa y la vuelta queda hecha.
aplicar_0018_al_volver() {
  local estado
  if ! estado=$(django_dueno "$1" showmigrations contabilidad); then
    echo "AVISO: no se pudo leer si contabilidad $MENU_0018 está aplicada: compruébalo con el código de $(basename "$1")"
    echo "  (showmigrations contabilidad) y, si no lo está, aplícala (migrate contabilidad $MENU_0018)"
    return 0
  fi
  if grep -qE "^ *\[X\] $MENU_0018( |\$)" <<< "$estado"; then return 0; fi
  if ! grep -qE "^ *\[X\] $ANTES_0018( |\$)" <<< "$estado"; then
    echo "AVISO: a la base le faltan más migraciones de contabilidad que $MENU_0018 para el código de $(basename "$1"):"
    echo "  --revertir no migra; vuelve a desplegar esa versión o restaura el volcado previo que corresponda"
    return 0
  fi
  echo "  contabilidad $MENU_0018: se vuelve a aplicar con el código de $(basename "$1") (la versión que se deja no la trae)"
  if ( PGOPTIONS="-c app.platform=on -c lock_timeout=$LOCK_TIMEOUT_MIGRATE" \
       django_dueno "$1" migrate contabilidad "$MENU_0018" --noinput ); then
    echo "  contabilidad $MENU_0018 aplicada: el menú vuelve a tener los módulos del recorrido contable"
  else
    echo "AVISO: contabilidad $MENU_0018 no se volvió a aplicar: hazlo a mano con el código de $(basename "$1")"
    echo "  (migrate contabilidad $MENU_0018); sin ella faltan los módulos del recorrido y la escritura del asiento"
  fi
}

# Al salir sin que `current` haya quedado en la versión de este despliegue (un fallo después de leer 0018 o una señal;
# la vuelta por la salud lo hace ella y lo apaga), antes de borrar la carpeta: 0018, con el criterio de arriba y el código
# nuevo, si este despliegue la trae (VIGILA_0018); y los estáticos de la versión que sigue atendiendo, si la nueva ya
# había recogido los suyos (collectstatic --clear borró los de esa). Sin reinicio: el código que atiende no cambió y
# vuelve a encontrar sus archivos con los mismos nombres con huella.
deshacer_si_no_quedo_activa() {
  [ -n "${REL:-}" ] && [ -d "$REL" ] && [ -d "$BASE/current/" ] || return 0
  local atiende
  atiende=$(readlink -f "$BASE/current")
  [ "$atiende" != "$(readlink -f "$REL")" ] || return 0
  if [ -n "${VIGILA_0018:-}" ]; then deshacer_0018_si_no_la_trae "$REL" "$atiende"; fi
  if [ -n "${ESTATICOS_DE_REL:-}" ]; then volver_estaticos "$atiende"; fi
}

# Al salir, por bien o por mal: si `current` no quedó en la versión de este despliegue, su carpeta se borra. Si se
# quedara, --revertir (que elige por fecha) y la limpieza (se conservan 5) la contarían como una versión más. Compara
# rutas resueltas (BASE podría ir por un enlace) y sin un `current` válido (primera instalación) no borra nada.
borrar_si_no_quedo_activa() {
  if [ -d "$REL" ] && [ -d "$BASE/current/" ] && [ "$(readlink -f "$BASE/current")" != "$(readlink -f "$REL")" ]; then
    # Un proceso que aún trabaja dentro (p. ej. un temporizador que arrancó desde current durante la salud) no se queda
    # sin su código: la carpeta se aparta con un nombre oculto, que ni --revertir ni la limpieza ven, y se borra a mano.
    local real usos aparte
    real=$(readlink -f "$REL")
    usos=$(find /proc/[0-9]*/cwd -maxdepth 0 \( -lname "$real" -o -lname "$real/*" \) -print -quit 2>/dev/null || true)
    if [ -n "$usos" ]; then
      aparte="$BASE/releases/.no-activa-$(basename "$REL")"
      mv -T -- "$REL" "$aparte"
      echo "  $(basename "$REL") no quedó activa y aún la usa un proceso: queda aparte en $aparte (bórrala cuando termine)"
    else
      echo "  se borra $(basename "$REL"): no quedó activa"; rm -rf -- "$REL"
    fi
  fi
}

# ¿Acabó un intento de migrate por lock_timeout (lock_not_available, 55P03) o por un interbloqueo
# (deadlock_detected, 40P01)? Lee su salida y mira la última excepción que imprimió Python, la de la última
# «Traceback (most recent call last):», que puede ir en la línea de «Applying …»: la de la base por su clase
# (psycopg.errors.LockNotAvailable o DeadlockDetected; el texto depende del idioma del servidor, la clase no), o el
# OperationalError con que Django la envuelve si esa es su causa directa. Un corte que solo aparece antes en la cadena
# no cuenta: así acaba contabilidad 0009 cuando agota sus propios intentos (RuntimeError). Un statement_timeout también
# es OperationalError, pero no es un bloqueo.
fallo_por_bloqueo() {
  awk '
    function clase(linea) { sub(/:.*/, "", linea); return linea }
    /Traceback \(most recent call last\):$/ { n++; separador[n] = ultima; excepcion[n] = ""; next }
    n && excepcion[n] == "" && /^[^ \t]/ { excepcion[n] = clase($0) }   # la primera sin sangría tras los marcos
    NF { ultima = $0 }
    END {
      bloqueo = "^psycopg2?\\.errors\\.(LockNotAvailable|DeadlockDetected)$"
      if (n && excepcion[n] ~ bloqueo) exit 0
      if (n > 1 && excepcion[n] == "django.db.utils.OperationalError" && excepcion[n-1] ~ bloqueo &&
          separador[n] == "The above exception was the direct cause of the following exception:") exit 0
      exit 1
    }'
}

# migrate con lock_timeout: una migración que topa con una transacción larga sobre una tabla que necesita no espera
# sin límite, con las escrituras de la aplicación en cola detrás de ella; se corta a los $LOCK_TIMEOUT_MIGRATE y lo que
# esperaba detrás pasa. Solo se repite ese corte o un interbloqueo, tras una pausa sin retener nada: cada migración va
# en su propia transacción (ninguna de core/ tiene atomic = False y las apps de terceros instaladas no migran), así que
# la cortada no deja nada, las anteriores quedan confirmadas y el intento siguiente sigue donde se quedó. Cualquier
# otro fallo para el despliegue, como antes. El SET LOCAL lock_timeout de 1 s de contabilidad 0009 manda en su
# transacción sobre el de la sesión, y si 0009 agota sus 8 intentos tampoco se repite: su mensaje dice qué hacer. La
# salida de cada intento va a $REGISTRO (sin el entorno ni la URL de la base) y, al terminar, a la pantalla.
migrar() {
  local intento estado desde
  for intento in $(seq 1 "$INTENTOS_MIGRATE"); do
    if [ "$intento" -gt 1 ]; then
      echo "  se repite migrate en $PAUSA_MIGRATE s (intento $intento de $INTENTOS_MIGRATE)"; sleep "$PAUSA_MIGRATE"
    fi
    echo "  migrate, intento $intento de $INTENTOS_MIGRATE (su salida, al terminar; mientras, en $REGISTRO)"
    echo "== intento $intento de $INTENTOS_MIGRATE, lock_timeout=$LOCK_TIMEOUT_MIGRATE, $(date -Is)" >> "$REGISTRO"
    desde=$(( $(wc -c < "$REGISTRO") + 1 ))   # el byte donde empieza la salida de este intento
    estado=0
    # app.platform=on: migraciones de datos sobre todas las empresas. Al archivo, no por una tubería con tee: así el
    # guion espera solo a migrate, también cuando llega una señal (ver los trap), y no a quien herede su salida. En una
    # subshell: si llega una señal, su trap corre después, fuera de la redirección, y lo que dice al salir se ve.
    ( PGOPTIONS="-c app.platform=on -c lock_timeout=$LOCK_TIMEOUT_MIGRATE" django_dueno "$REL" migrate --noinput ) \
      >> "$REGISTRO" 2>&1 || estado=$?
    tail -c +"$desde" "$REGISTRO"
    if [ "$estado" -eq 0 ]; then
      echo "  migrate: bien en el intento $intento de $INTENTOS_MIGRATE (salida en $REGISTRO)"; return 0
    fi
    if ! tail -c +"$desde" "$REGISTRO" | fallo_por_bloqueo; then
      echo "FALLO de migrate en el intento $intento de $INTENTOS_MIGRATE; no se repite (solo se repiten un lock_timeout"
      echo "  o un interbloqueo de la base) y la versión nueva no se activa. El error, arriba y en $REGISTRO"
      exit "$estado"
    fi
    echo "  migrate no consiguió un bloqueo en $LOCK_TIMEOUT_MIGRATE o chocó en un interbloqueo" \
         "(intento $intento de $INTENTOS_MIGRATE)"
  done
  echo "FALLO de migrate: en los $INTENTOS_MIGRATE intentos, una migración no consiguió en $LOCK_TIMEOUT_MIGRATE el"
  echo "  bloqueo de una tabla que necesita (o chocó en un interbloqueo). La cortada no cambió nada, las anteriores"
  echo "  quedan aplicadas y la versión nueva no se activa. Qué hacer: mira en pg_stat_activity y pg_locks qué"
  echo "  transacción retiene la tabla (una transacción larga, un respaldo con pg_dump en curso), espera a que termine"
  echo "  y repite el despliegue, mejor con poco tráfico. La salida de cada intento está en $REGISTRO"
  exit "$estado"
}

if [ "$REF" = "--revertir" ]; then
  ACTUAL=$(readlink -f "$BASE/current")
  ANTERIOR=$(ls -1dt "$BASE"/releases/*/ | sed 's:/$::' | grep -vx "$ACTUAL" | head -1)
  [ -n "$ANTERIOR" ] || { echo "No hay versión anterior"; exit 1; }
  echo "Revirtiendo $ENTORNO: $(basename "$ACTUAL") → $(basename "$ANTERIOR")"
  echo "AVISO: el código vuelve atrás; la base NO (si hubo migraciones, restaurar el volcado previo de $RESPALDOS)."
  # Solo con 0018 --revertir toca la base: la deshace antes de ir a una versión que no la trae y la vuelve a aplicar
  # después de ir a una que la trae desde una que no. Si el archivo de roles no sirve, no se toca (se avisa) y la vuelta
  # sigue.
  CAMBIO_0018=""
  if trae_0018 "$ACTUAL" && ! trae_0018 "$ANTERIOR"; then CAMBIO_0018=deshacer
  elif trae_0018 "$ANTERIOR" && ! trae_0018 "$ACTUAL"; then CAMBIO_0018=aplicar; fi
  if [ -n "$CAMBIO_0018" ] && ! ( leer_roles ) > /dev/null 2>&1; then
    if [ "$CAMBIO_0018" = deshacer ]; then
      echo "AVISO: $ENVF_MIGRACIONES no sirve: contabilidad $MENU_0018 no se deshace; hazlo a mano con el código de"
      echo "  $(basename "$ACTUAL") (migrate contabilidad $ANTES_0018)"
    else
      echo "AVISO: $ENVF_MIGRACIONES no sirve: contabilidad $MENU_0018 no se vuelve a aplicar; hazlo a mano con el"
      echo "  código de $(basename "$ANTERIOR") (migrate contabilidad $MENU_0018)"
    fi
    CAMBIO_0018=""
  elif [ -n "$CAMBIO_0018" ]; then
    leer_roles
  fi
  if [ "$CAMBIO_0018" = deshacer ]; then deshacer_0018_si_no_la_trae "$ACTUAL" "$ANTERIOR"; fi
  activar "$ANTERIOR"
  volver_estaticos "$ANTERIOR"
  SALUD=0
  systemctl restart "$SERVICIO"; salud || SALUD=$?
  if [ "$CAMBIO_0018" = aplicar ]; then aplicar_0018_al_volver "$ANTERIOR"; fi
  exit "$SALUD"
fi

PRIMERA=""; CORREO_ADMIN=""
if [ "${3:-}" = "--primera-instalacion" ]; then PRIMERA=1; CORREO_ADMIN="${4:?Falta el correo del administrador}"; fi
leer_roles

COMMIT=$(git -C "$REPO" rev-parse --verify "$REF^{commit}")
CORTO=${COMMIT:0:8}
REL="$BASE/releases/$TS-$CORTO"
VIGILA_0018=""; ESTATICOS_DE_REL=""   # qué tiene que deshacer el trap de salida si la versión no queda activa
# `|| true`: lo que no se pueda deshacer se avisa, y la carpeta se borra (o se aparta) igual
trap 'deshacer_si_no_quedo_activa || true; borrar_si_no_quedo_activa' EXIT
# Con la señal atrapada, bash espera a que termine la orden en curso (migrate, collectstatic --clear…) antes de
# salir y limpiar; sin esto, un kill o pkill al script borraba la carpeta con migrate todavía corriendo dentro.
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
echo "FacturaPorAquí — despliegue $ENTORNO — $CORTO ($(git -C "$REPO" log -1 --format=%s "$COMMIT")) — $(date -Is)"

echo "== 1. Código"
install -d -m 750 -o root -g "$USUARIO" "$REL"
# entregas/ (documentación, capturas y material de redes) no forma parte de la aplicación
git -C "$REPO" archive --format=tar "$COMMIT" | tar -x -C "$REL" --anchored --exclude=entregas
echo "$COMMIT" > "$REL/REVISION"
if [ -d "$STATIC_LIB" ] && [ ! -d "$REL/static/lib" ]; then
  cp -a "$STATIC_LIB" "$REL/static/lib"; echo "  static/lib copiado desde $STATIC_LIB (fuera del repositorio)"
elif [ ! -d "$REL/static/lib" ]; then
  echo "  AVISO: no hay static/lib: las pantallas se verán sin estilos ni JavaScript"
fi

echo "== 2. Entorno virtual (dependencias con hashes)"
# Copias, nunca enlaces duros desde la caché de uv: el chown y el chmod de abajo cambiarían también el dueño y los permisos
# de cualquier .venv que comparta esos inodos (17/11/2026: un ensayo dejó 5.581 archivos del .venv publicado en
# root:root 640 y los temporizadores del SRI y de la importación fallaron 15 horas).
export UV_LINK_MODE=copy
"$UV" venv -q --python /usr/bin/python3.12 "$REL/.venv"
VIRTUAL_ENV="$REL/.venv" "$UV" pip sync -q --require-hashes "$REL/requirements/base.txt"
chown -R root:"$USUARIO" "$REL"; chmod -R g+rX,o-rwx "$REL"

echo "== 3. Volcado previo de la base"
set -a; . "$ENVF"; set +a
install -d -m 700 "$RESPALDOS"
DUMP="$RESPALDOS/pre-$TS-$CORTO.dump"
# Con RLS forzada, pg_dump exige --enable-row-security y app.platform=on para ver todas las filas.
PGOPTIONS="-c app.platform=on" pg_dump --enable-row-security --format=custom --no-owner --file="$DUMP" "$DATABASE_URL"
chmod 600 "$DUMP"; echo "  $DUMP ($(du -h "$DUMP" | cut -f1))"
ls -1t "$RESPALDOS"/pre-*.dump 2>/dev/null | tail -n +31 | xargs -r rm -f   # conserva 30

echo "== 4. Migraciones, caché, estáticos y comprobación"
install -d -m 700 "$REGISTROS"
REGISTRO="$REGISTROS/migrate-$TS-$CORTO.log"; : > "$REGISTRO"
ls -1t "$REGISTROS"/migrate-*.log | tail -n +31 | xargs -r rm -f   # conserva 30
# Si este código trae contabilidad 0018, ¿se puede leer su estado? Si no, no se migra: si la versión no quedara activa,
# no se sabría si deshacerla. Desde aquí, si no queda activa, el trap de salida (o la vuelta por la salud) la deshace
# cuando la versión que sigue atendiendo no la trae.
if trae_0018 "$REL"; then
  if aplicada_0018 "$REL" || [ $? -eq 1 ]; then VIGILA_0018=1
  else echo "FALLO: no se pudo leer qué migraciones de contabilidad están aplicadas; no se migra"; exit 1; fi
fi
migrar
django_dueno "$REL" createcachetable
privilegios
ESTATICOS_DE_REL=1   # collectstatic --clear borra los de la versión que atiende: si esta no queda, se recogen otra vez
estaticos "$REL"
django "$REL" check --deploy --fail-level ERROR
PGOPTIONS="-c app.platform=on" django "$REL" claves_firma   # las claves de firma se descifran con FPA_CLAVES_CIFRADO

if [ -n "$PRIMERA" ]; then
  echo "== 4b. Instalación base (primera vez)"
  TMPD=$(mktemp -d); chown "$USUARIO" "$TMPD"; chmod 700 "$TMPD"
  django "$REL" start_installation --admin-correo "$CORREO_ADMIN" --archivo-credenciales "$TMPD/admin.txt"
  install -d -m 700 "$CRED_DIR"
  install -m 600 -o root -g root "$TMPD/admin.txt" "$CRED_DIR/admin-$ENTORNO-$TS.txt"; rm -rf "$TMPD"
  echo "  credenciales del administrador: $CRED_DIR/admin-$ENTORNO-$TS.txt (0600)"
fi

echo "== 5. Activación"
ANTES=$(readlink -e "$BASE/current" 2>/dev/null || true)   # -e: vacío sin current (con -f, la ruta de current)
activar "$REL"
systemctl restart "$SERVICIO"
if ! salud; then
  echo "FALLO de salud: se restaura la versión anterior"
  journalctl -u "$SERVICIO" -n 30 --no-pager || true
  if [ -n "$ANTES" ] && [ -d "$ANTES" ]; then
    # 0018 sigue a la versión que vuelve a atender (REV-INTEG-3): si la anterior no la trae, se deshace aunque ya
    # estuviera aplicada antes de este despliegue. Hecho aquí, el trap de salida no lo repite.
    deshacer_0018_si_no_la_trae "$REL" "$ANTES"; VIGILA_0018=""
    activar "$ANTES"
    volver_estaticos "$ANTES"; ESTATICOS_DE_REL=""
    systemctl restart "$SERVICIO"; salud || true
  fi
  exit 1
fi

echo "== 6. Limpieza de versiones antiguas (se conservan 5)"
ls -1dt "$BASE"/releases/*/ | tail -n +6 | xargs -r rm -rf
echo "RESULTADO: $ENTORNO en $CORTO. Revertir: bash $0 $ENTORNO --revertir"
