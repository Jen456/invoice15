#!/bin/bash
# =============================================================================
# FacturaPorAquí — separa el rol de PostgreSQL con el que ATIENDE la aplicación (solo datos) del rol DUEÑO de la base
# y de todos sus objetos, que queda solo para las migraciones (VM101, root).
#
# El rol que hoy usa la aplicación se queda de dueño y pasa a ser el de migraciones; la aplicación pasa a un rol nuevo,
# <dueño>_app, que no es dueño de nada. No cambia el dueño de ningún objeto (ningún ALTER … OWNER, ningún bloqueo de
# tabla): crea el rol, concede privilegios (deploy/sql/privilegios.sql), cambia DATABASE_URL del servicio y lo reinicia.
#
#   bash roles-bd.sh <entorno> [--ensayo]   solo mira y dice en qué estado está y qué haría (por defecto)
#   bash roles-bd.sh <entorno> --preparar   crea <dueño>_app, aplica y comprueba los privilegios, guarda la URL del dueño
#                                           en <entorno>.migraciones.env (root 0600) y la URL nueva de la aplicación en
#                                           <entorno>.rol-app.url (root 0600). No toca lo que está corriendo.
#   bash roles-bd.sh <entorno> --cambiar    copia del .env (0600), sustituye la línea DATABASE_URL por la URL nueva,
#                                           reinicia el servicio y comprueba la salud; si falla, repone y reinicia.
#   bash roles-bd.sh <entorno> --rotar      contraseña nueva del rol dueño (la anterior estuvo en el entorno de la
#                                           aplicación) y actualiza <entorno>.migraciones.env. Solo después de cambiar.
#   bash roles-bd.sh <entorno> --deshacer   vuelve a un solo rol desde cualquier estado: DATABASE_URL del dueño, reinicio,
#                                           REVOKE de todo lo concedido (deploy/sql/retirar-privilegios.sql), DROP ROLE
#                                           y borra los archivos. Nunca DROP OWNED BY.
#
# Mientras exista <entorno>.migraciones.env, desplegar.sh ejecuta migrate y createcachetable con el dueño y todo lo
# demás con el rol de la aplicación; restaurar.sh y probar-restauracion.sh restauran con el dueño y aplican los
# privilegios. Sin ese archivo todo va con un solo rol, como antes.
#
# No imprime URL ni contraseñas: las contraseñas se generan aquí, van a archivos 0600 y al servidor solo llega su
# verificador SCRAM (ni la línea de órdenes, ni la pantalla, ni el registro del servidor las ven).
# Variables opcionales (para ensayar este mismo guion fuera de producción): FPA_ROLES_ETC (carpeta de los .env),
# FPA_ROLES_REINICIAR (orden que reinicia el servicio), FPA_ROLES_SQL (carpeta de los .sql) y FPA_ROLES_ESPERA
# (segundos que --deshacer espera a que terminen las sesiones del rol de la aplicación; 120).
# El plan de aplicación y su reversa: entregas/facturaporaqui/ROLES-BASE-DE-DATOS.md.
# =============================================================================
set -euo pipefail
umask 077

ENTORNO="${1:?Uso: $0 <entorno> [--ensayo|--preparar|--cambiar|--rotar|--deshacer]}"
MODO="${2:---ensayo}"
[[ "$ENTORNO" =~ ^[a-z][a-z0-9_-]*$ ]] || { echo "Entorno no válido: $ENTORNO"; exit 2; }
case "$MODO" in --ensayo|--preparar|--cambiar|--rotar|--deshacer) ;; *) echo "Modo no válido: $MODO"; exit 2;; esac

ETC="${FPA_ROLES_ETC:-/etc/facturaporaqui}"
ENVF="$ETC/$ENTORNO.env"
ENVF_MIGRACIONES="$ETC/$ENTORNO.migraciones.env"   # FPA_DATABASE_URL_MIGRACIONES=<URL del dueño>; solo root
URL_APP="$ETC/$ENTORNO.rol-app.url"                # la URL nueva de la aplicación, entre --preparar y --cambiar
SQL_DIR="${FPA_ROLES_SQL:-$(cd "$(dirname "$0")/../sql" && pwd)}"
ESPERA="${FPA_ROLES_ESPERA:-120}"
TS=$(date -u +%Y%m%d-%H%M%S)
[ -f "$ENVF" ] || { echo "No existe $ENVF"; exit 1; }
for f in privilegios.sql comprobar-privilegios.sql retirar-privilegios.sql; do
  [ -r "$SQL_DIR/$f" ] || { echo "Falta $SQL_DIR/$f"; exit 1; }
done
exec 9< "$ETC"   # exclusión mutua sobre la carpeta de los .env: no deja ningún archivo
flock -n 9 || { echo "Ya hay un roles-bd.sh en curso sobre $ETC."; exit 1; }

# Todo lo que toca una URL o una contraseña pasa por aquí: las lee de archivos y las escribe en archivos; a la salida
# estándar solo van nombres de rol y de base, o el SQL con el verificador SCRAM para psql.
AYUDA=$(cat <<'PY'
import base64, hashlib, hmac, os, secrets, stat, sys
from urllib.parse import quote, unquote, urlsplit, urlunsplit


def valor(ruta, variable):
    """El valor de la única línea VARIABLE=… del archivo, sin comillas."""
    lineas = [l.rstrip('\n') for l in open(ruta, encoding='utf-8') if l.startswith(variable + '=')]
    if len(lineas) != 1:
        sys.exit(f'{ruta}: se esperaba una línea {variable}= y hay {len(lineas)}')
    v = lineas[0].split('=', 1)[1].strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in '\'"':
        v = v[1:-1]
    if not v:
        sys.exit(f'{ruta}: {variable} está vacía')
    return v


def url_de(origen):
    """origen = «archivo:VARIABLE» (un .env) o «archivo» (solo la URL)."""
    ruta, _, variable = origen.partition(':')
    return valor(ruta, variable) if variable else open(ruta, encoding='utf-8').read().strip()


def escribir(ruta, texto, como=None):
    """Escritura atómica; 0600 de root, o el dueño, el grupo y los permisos de `como`."""
    temporal = f'{ruta}.{os.getpid()}.tmp'
    fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(texto)
    if como is not None:
        st = os.stat(como)
        os.chown(temporal, st.st_uid, st.st_gid)
        os.chmod(temporal, stat.S_IMODE(st.st_mode))
    os.replace(temporal, ruta)


def con_rol(url, rol, clave):
    u = urlsplit(url)
    return urlunsplit((u.scheme, f"{quote(rol, safe='')}:{quote(clave, safe='')}@{u.netloc.rsplit('@', 1)[-1]}", u.path, u.query, u.fragment))


def verificador(clave):
    sal, vueltas = os.urandom(16), 4096
    salada = hashlib.pbkdf2_hmac('sha256', clave.encode(), sal, vueltas)
    b64 = lambda b: base64.b64encode(b).decode()
    cliente = hashlib.sha256(hmac.new(salada, b'Client Key', 'sha256').digest()).digest()
    return f"SCRAM-SHA-256${vueltas}:{b64(sal)}${b64(cliente)}:{b64(hmac.new(salada, b'Server Key', 'sha256').digest())}"


orden, args = sys.argv[1], sys.argv[2:]
if orden == 'partes':            # partes <origen> -> usuario|base|máquina|puerto
    u = urlsplit(url_de(args[0]))
    print('|'.join((unquote(u.username or ''), u.path.lstrip('/'), u.hostname or '', str(u.port or 5432))))
elif orden == 'rol-nuevo':       # rol-nuevo <.env> <destino de la URL> <rol> <create|alter> -> SQL para psql
    envf, destino, rol, verbo = args
    clave = secrets.token_urlsafe(32)
    escribir(destino, con_rol(valor(envf, 'DATABASE_URL'), rol, clave) + '\n')
    atributos = 'login nosuperuser nocreatedb nocreaterole noreplication nobypassrls inherit'
    print(f'{verbo} role "{rol}" {atributos} password \'{verificador(clave)}\';')
elif orden == 'copiar-dueno':    # copiar-dueno <.env> <.migraciones.env>
    escribir(args[1], f"FPA_DATABASE_URL_MIGRACIONES={valor(args[0], 'DATABASE_URL')}\n")
elif orden == 'sustituir':       # sustituir <.env> <origen de la URL nueva>: cambia el valor de su única línea DATABASE_URL
    envf, nueva = args[0], url_de(args[1])
    valor(envf, 'DATABASE_URL')
    lineas = open(envf, encoding='utf-8').read().splitlines(keepends=True)
    for i, linea in enumerate(lineas):
        if linea.startswith('DATABASE_URL='):
            viejo = linea.rstrip('\n').split('=', 1)[1].strip()
            comilla = viejo[0] if len(viejo) >= 2 and viejo[0] == viejo[-1] and viejo[0] in '\'"' else ''
            lineas[i] = f'DATABASE_URL={comilla}{nueva}{comilla}\n'
    escribir(envf, ''.join(lineas), como=envf)
elif orden == 'rotar':           # rotar <.migraciones.env> <destino nuevo> <rol> -> SQL para psql
    actual, destino, rol = args
    clave = secrets.token_urlsafe(32)
    escribir(destino, f"FPA_DATABASE_URL_MIGRACIONES={con_rol(valor(actual, 'FPA_DATABASE_URL_MIGRACIONES'), rol, clave)}\n")
    print(f'alter role "{rol}" password \'{verificador(clave)}\';')
elif orden == 'psql':            # psql <origen> [args]: psql con ese rol, por variables PG* (nunca en la línea de órdenes)
    u = urlsplit(url_de(args[0]))
    entorno = dict(os.environ, PGHOST=u.hostname or 'localhost', PGPORT=str(u.port or 5432), PGUSER=unquote(u.username or ''),
                   PGPASSWORD=unquote(u.password or ''), PGDATABASE=u.path.lstrip('/'), PGCONNECT_TIMEOUT='5')
    os.execvpe('psql', ['psql', '-X', '-At', '-v', 'ON_ERROR_STOP=1', *args[1:]], entorno)
else:
    sys.exit(f'orden desconocida: {orden}')
PY
)
ayuda() { python3 -c "$AYUDA" "$@"; }

nombre_valido() { [[ "$1" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; }
psqlp() { runuser -u postgres -- psql -X -At -v ON_ERROR_STOP=1 -p "$PUERTO_BD" "$@"; }
hay_rol() { [ "$(psqlp -d postgres -c "select count(*) from pg_roles where rolname = '$1'")" = 1 ]; }
sesiones() { psqlp -d postgres -c "select count(*) from pg_stat_activity where datname = '$BD' and usename = '$1'"; }
faltas() { psqlp -q -v dueno="$DUENO" -v app="$APP" -d "$BD" < "$SQL_DIR/comprobar-privilegios.sql"; }
entra_como() {  # entra_como <origen de la URL> <rol esperado>: conecta de verdad con esa URL
  [ "$(ayuda psql "$1" -c 'select current_user' 2>/dev/null || true)" = "$2" ]
}
modo_de() { stat -c '%U:%G %a' "$1"; }

salud() {
  local dominio puerto codigo
  dominio=$(sed -n 's/^ALLOWED_HOSTS=\([^,]*\).*/\1/p' "$ENVF"); puerto=$(sed -n 's/^FPA_PUERTO=//p' "$ENVF")
  for _ in $(seq 1 20); do
    codigo=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $dominio" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$puerto/login/" || true)
    [ "$codigo" = "200" ] && { echo "  salud: /login/ → 200"; return 0; }
    sleep 1
  done
  echo "  salud: /login/ → ${codigo:-sin respuesta}"; return 1
}
reiniciar() {  # 9>&-: lo que arranque el reinicio no hereda el candado de este guion
  if [ -n "${FPA_ROLES_REINICIAR:-}" ]; then bash -c "$FPA_ROLES_REINICIAR" 9>&-; else systemctl restart "facturaporaqui@$ENTORNO.service" 9>&-; fi
}
poner_url() {  # poner_url <origen de la URL>: copia 0600 del .env, sustituye DATABASE_URL, reinicia y comprueba; si falla, repone
  local copia="$ENVF.antes-de-roles-$TS" antes
  antes=$(modo_de "$ENVF")
  install -m 600 -o root -g root "$ENVF" "$copia"
  ayuda sustituir "$ENVF" "$1"
  [ "$(modo_de "$ENVF")" = "$antes" ] || { echo "FALLO: $ENVF cambió de dueño o permisos ($antes → $(modo_de "$ENVF"))"; exit 1; }
  echo "  DATABASE_URL de $ENVF sustituida (copia anterior: $copia, 0600); $ENVF sigue $antes"
  reiniciar || echo "  AVISO: la orden de reinicio terminó con error"
  if ! salud; then
    echo "FALLO de salud: se repone $ENVF y se reinicia"
    cp --preserve=mode,ownership "$ENVF" "$ENVF.repuesto.tmp" && cat "$copia" > "$ENVF.repuesto.tmp" && mv -f "$ENVF.repuesto.tmp" "$ENVF"
    rm -f "$copia"
    reiniciar || true
    salud && echo "  repuesto: el servicio atiende otra vez como antes" || echo "  ATENCIÓN: el servicio tampoco responde con el $ENVF repuesto; revísalo (journalctl -u facturaporaqui@$ENTORNO)"
    exit 1
  fi
}

# --- estado -------------------------------------------------------------------------------------------------------
IFS='|' read -r ROL_ENV BD MAQUINA PUERTO_BD < <(ayuda partes "$ENVF:DATABASE_URL")
nombre_valido "$ROL_ENV" && nombre_valido "$BD" || { echo "DATABASE_URL de $ENVF: rol o base con un nombre que este guion no admite"; exit 1; }
case "$MAQUINA" in 127.0.0.1|localhost|::1) ;; *) echo "La base de $ENVF no está en esta máquina: este guion administra el PostgreSQL local"; exit 1;; esac
DUENO=$(psqlp -d postgres -c "select pg_get_userbyid(datdba) from pg_database where datname = '$BD'")
[ -n "$DUENO" ] || { echo "No existe la base $BD"; exit 1; }
nombre_valido "$DUENO" || { echo "El dueño de $BD tiene un nombre que este guion no admite"; exit 1; }
APP="${DUENO}_app"
nombre_valido "$APP" || { echo "$APP no vale como nombre de rol"; exit 1; }
ROL_MIG=""
if [ -f "$ENVF_MIGRACIONES" ]; then
  IFS='|' read -r ROL_MIG BD_MIG _ _ < <(ayuda partes "$ENVF_MIGRACIONES:FPA_DATABASE_URL_MIGRACIONES")
  [ "$BD_MIG" = "$BD" ] || { echo "$ENVF_MIGRACIONES apunta a otra base que $ENVF"; exit 1; }
fi
if [ -z "$ROL_MIG" ] && [ "$ROL_ENV" = "$DUENO" ]; then ESTADO=un-solo-rol
elif [ "$ROL_MIG" = "$DUENO" ] && [ "$ROL_ENV" = "$DUENO" ]; then ESTADO=preparado
elif [ "$ROL_MIG" = "$DUENO" ] && [ "$ROL_ENV" = "$APP" ]; then ESTADO=cambiado
else ESTADO=desconocido
fi

echo "FacturaPorAquí — roles de la base de $ENTORNO — modo $MODO — $(date -Is)"
echo "  base $BD, dueño $DUENO; la aplicación conecta como $ROL_ENV; rol de la aplicación previsto: $APP ($(hay_rol "$APP" && echo existe || echo "no existe"))"
echo "  archivo de migraciones: $([ -f "$ENVF_MIGRACIONES" ] && echo "sí ($(modo_de "$ENVF_MIGRACIONES"), rol $ROL_MIG)" || echo no); URL nueva pendiente: $([ -f "$URL_APP" ] && echo "sí ($(modo_de "$URL_APP"))" || echo no)"
echo "  sesiones abiertas en $BD: $(sesiones "$DUENO") como $DUENO, $(sesiones "$APP") como $APP"
echo "  estado: $ESTADO"
if [ "$ESTADO" = desconocido ]; then
  echo "FALLO: el estado no es ninguno de los tres que este guion conoce (un solo rol; preparado; cambiado). Revisa a mano"
  echo "  quién es el dueño de la base y qué rol nombran $ENVF y $ENVF_MIGRACIONES. No se cambió nada."
  exit 1
fi

listar_faltas() {  # imprime las faltas con sangría; devuelve 0 si no hay ninguna
  local f; f=$(faltas)
  if [ -z "$f" ]; then echo "  comprobación de privilegios: 0 faltas"; return 0; fi
  echo "  comprobación de privilegios: $(printf '%s\n' "$f" | wc -l) falta(s)"; printf '%s\n' "$f" | sed 's/^/    /'; return 1
}

case "$MODO" in
--ensayo)
  if hay_rol "$APP"; then listar_faltas || true; else echo "  comprobación de privilegios: no aplica todavía (el rol $APP no existe)"; fi
  case "$ESTADO" in
    un-solo-rol) echo "RESULTADO DEL ENSAYO: un solo rol. --preparar crearía $APP, le daría solo datos sobre $BD y escribiría"
                 echo "  $ENVF_MIGRACIONES y $URL_APP (root 0600), sin tocar lo que corre." ;;
    preparado)   echo "RESULTADO DEL ENSAYO: preparado. --cambiar pondría la URL de $APP en $ENVF y reiniciaría el servicio;"
                 echo "  --deshacer lo dejaría como estaba." ;;
    cambiado)    echo "RESULTADO DEL ENSAYO: cambiado: la aplicación atiende como $APP. --rotar cambiaría la contraseña de $DUENO;"
                 echo "  --deshacer volvería a un solo rol." ;;
  esac
  ;;

--preparar)
  [ "$ESTADO" = cambiado ] && { echo "Ya está cambiado: la aplicación atiende como $APP. Nada que preparar."; exit 0; }
  echo "== 1. Rol $APP"
  if hay_rol "$APP" && [ -s "$URL_APP" ] && entra_como "$URL_APP" "$APP"; then
    echo "  ya existe y su URL pendiente vale: se conserva"
  else
    verbo=create; hay_rol "$APP" && verbo=alter
    ayuda rol-nuevo "$ENVF" "$URL_APP" "$APP" "$verbo" | psqlp -q -d postgres
    echo "  $([ "$verbo" = create ] && echo creado || echo "ya existía: contraseña nueva") (LOGIN, sin ningún otro atributo ni membresía); URL nueva en $URL_APP ($(modo_de "$URL_APP"))"
  fi
  echo "== 2. Privilegios sobre $BD"
  inicio=$(date +%s.%N)
  psqlp -q -v dueno="$DUENO" -v app="$APP" -d "$BD" < "$SQL_DIR/privilegios.sql"
  echo "  privilegios.sql aplicado en $(python3 -c "import sys, time; print(f'{time.time() - float(sys.argv[1]):.2f}')" "$inicio") s"
  listar_faltas || { echo "FALLO: no se sigue. Corrige las faltas y repite --preparar, o vuelve atrás con --deshacer."; exit 1; }
  echo "== 3. URL del dueño para las migraciones"
  if [ -f "$ENVF_MIGRACIONES" ]; then echo "  $ENVF_MIGRACIONES ya existía: se conserva"
  else ayuda copiar-dueno "$ENVF" "$ENVF_MIGRACIONES"; echo "  $ENVF_MIGRACIONES escrito ($(modo_de "$ENVF_MIGRACIONES"))"
  fi
  echo "== 4. Las dos URL entran"
  entra_como "$URL_APP" "$APP" && echo "  $APP: entra" || { echo "FALLO: $APP no puede entrar con la URL de $URL_APP (¿pg_hba?)"; exit 1; }
  entra_como "$ENVF_MIGRACIONES:FPA_DATABASE_URL_MIGRACIONES" "$DUENO" && echo "  $DUENO: entra" || { echo "FALLO: $DUENO no entra con la URL de $ENVF_MIGRACIONES"; exit 1; }
  echo "RESULTADO: preparado. Lo que corre no cambió (sigue como $DUENO). Siguiente: bash $0 $ENTORNO --cambiar"
  ;;

--cambiar)
  [ "$ESTADO" = cambiado ] && { echo "Ya está cambiado: la aplicación atiende como $APP."; exit 0; }
  [ "$ESTADO" = preparado ] || { echo "FALLO: antes hay que preparar (bash $0 $ENTORNO --preparar)"; exit 1; }
  [ -s "$URL_APP" ] || { echo "FALLO: falta $URL_APP; repite --preparar"; exit 1; }
  listar_faltas || { echo "FALLO: con faltas no se cambia. Repite --preparar."; exit 1; }
  entra_como "$URL_APP" "$APP" || { echo "FALLO: $APP no puede entrar con la URL de $URL_APP; repite --preparar"; exit 1; }
  echo "== Cambio de DATABASE_URL y reinicio"
  poner_url "$URL_APP"
  rm -f "$URL_APP"
  sleep 2
  echo "  sesiones abiertas en $BD: $(sesiones "$DUENO") como $DUENO, $(sesiones "$APP") como $APP"
  echo "  (las de $DUENO que queden son de tareas que arrancaron antes del cambio: terminan solas)"
  echo "RESULTADO: cambiado. La aplicación atiende como $APP. Volver atrás: bash $0 $ENTORNO --deshacer"
  ;;

--rotar)
  [ "$ESTADO" = cambiado ] || { echo "FALLO: solo se rota después de cambiar (la aplicación aún usa la contraseña del dueño)"; exit 1; }
  listar_faltas || { echo "FALLO: con faltas no se rota."; exit 1; }
  n=$(sesiones "$DUENO")
  [ "$n" = 0 ] || { echo "FALLO: hay $n sesión(es) abiertas como $DUENO en $BD (¿un migrate o una tarea anterior al cambio?). Espera a que terminen."; exit 1; }
  echo "== Contraseña nueva de $DUENO"
  install -m 600 -o root -g root "$ENVF_MIGRACIONES" "$ENVF_MIGRACIONES.antes-de-rotar"
  if ! ayuda rotar "$ENVF_MIGRACIONES" "$ENVF_MIGRACIONES.nuevo" "$DUENO" | psqlp -q -d postgres; then
    rm -f "$ENVF_MIGRACIONES.nuevo" "$ENVF_MIGRACIONES.antes-de-rotar"; echo "FALLO: no se cambió la contraseña"; exit 1
  fi
  mv -f "$ENVF_MIGRACIONES.nuevo" "$ENVF_MIGRACIONES"
  echo "  $ENVF_MIGRACIONES actualizado ($(modo_de "$ENVF_MIGRACIONES"))"
  entra_como "$ENVF_MIGRACIONES:FPA_DATABASE_URL_MIGRACIONES" "$DUENO" && echo "  $DUENO entra con la contraseña nueva" \
    || { echo "FALLO: $DUENO no entra con la URL nueva de $ENVF_MIGRACIONES (la anterior queda en $ENVF_MIGRACIONES.antes-de-rotar)"; exit 1; }
  if entra_como "$ENVF_MIGRACIONES.antes-de-rotar:FPA_DATABASE_URL_MIGRACIONES" "$DUENO"; then
    echo "FALLO: la contraseña anterior de $DUENO sigue valiendo"; exit 1
  fi
  echo "  la contraseña anterior ya no entra"
  rm -f "$ENVF_MIGRACIONES.antes-de-rotar" "$ENVF".antes-de-roles-*
  echo "  borradas las copias con la contraseña anterior ($ENVF.antes-de-roles-*)"
  entra_como "$ENVF:DATABASE_URL" "$APP" && echo "  $APP sigue entrando con la suya" || { echo "FALLO: $APP no entra con la URL de $ENVF"; exit 1; }
  echo "RESULTADO: contraseña de $DUENO rotada. La aplicación no la conoce; solo está en $ENVF_MIGRACIONES."
  ;;

--deshacer)
  # Antes de tocar nada: las bases donde el rol tiene algo concedido (esta y las copias que dejan restaurar.sh,
  # <base>_fallida_<fecha>, o una prueba de restauración a medias). Sus nombres pueden llevar guiones: van siempre
  # como argumento o como variable de psql, nunca dentro de una orden.
  BASES=""
  if hay_rol "$APP"; then
    oid=$(psqlp -d postgres -c "select oid from pg_roles where rolname = '$APP'")
    con_algo="d.datname = '$BD' or d.oid in (select dbid from pg_shdepend where refclassid = 'pg_authid'::regclass and refobjid = $oid) or exists (select from aclexplode(d.datacl) x where x.grantee = $oid)"
    BASES=$(psqlp -d postgres -c "select d.datname from pg_database d where $con_algo order by d.datname = '$BD' desc, d.datname")
    cerradas=$(psqlp -d postgres -c "select string_agg(d.datname, ', ') from pg_database d where not d.datallowconn and ($con_algo)")
    [ -z "$cerradas" ] || { echo "FALLO: el rol $APP tiene algo concedido en bases que no admiten conexiones ($cerradas). No se cambió nada."; exit 1; }
  fi
  if [ "$ESTADO" = cambiado ]; then
    echo "== 1. La aplicación vuelve a conectar como $DUENO"
    entra_como "$ENVF_MIGRACIONES:FPA_DATABASE_URL_MIGRACIONES" "$DUENO" || { echo "FALLO: $DUENO no entra con la URL de $ENVF_MIGRACIONES; no se toca nada"; exit 1; }
    poner_url "$ENVF_MIGRACIONES:FPA_DATABASE_URL_MIGRACIONES"
  fi
  if hay_rol "$APP"; then
    echo "== 2. Se retira el rol $APP"
    for _ in $(seq 1 "$ESPERA"); do
      n=$(psqlp -d postgres -c "select count(*) from pg_stat_activity where usename = '$APP'"); [ "$n" = 0 ] && break; sleep 1
    done
    [ "$n" = 0 ] || { echo "FALLO: siguen $n sesión(es) abiertas como $APP (una tarea que arrancó antes). La aplicación ya atiende como $DUENO; repite --deshacer cuando terminen."; exit 1; }
    while IFS= read -r b; do
      [ -n "$b" ] || continue
      d=$(psqlp -d postgres -v base="$b" <<< "select pg_get_userbyid(datdba) from pg_database where datname = :'base'")
      psqlp -q -v dueno="$d" -v app="$APP" -d "$b" < "$SQL_DIR/retirar-privilegios.sql"
      echo "  $b: retirado lo concedido a $APP; PUBLIC vuelve a tener CONNECT y TEMPORARY"
    done <<< "$BASES"
    psqlp -q -d postgres -c "drop role \"$APP\""
    echo "  rol $APP borrado"
  else
    echo "== 2. El rol $APP no existe: nada que retirar"
  fi
  rm -f "$ENVF_MIGRACIONES" "$URL_APP" "$ENVF".antes-de-roles-*
  echo "  borrados $ENVF_MIGRACIONES, $URL_APP y las copias $ENVF.antes-de-roles-*"
  echo "  sesiones abiertas en $BD: $(sesiones "$DUENO") como $DUENO"
  echo "RESULTADO: un solo rol. La aplicación atiende como $DUENO, dueño de la base, y desplegar.sh migra con él."
  ;;
esac
